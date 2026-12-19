"""Digital Order Sheet (Phase 1 module 6). The rules are in app/order_sheet.py.

No supplier website is connected (GFS or any other): orders are placed by hand and the
supplier's order number is typed in here. Products and invoice lines can be uploaded from CSV,
Excel or PDF files; invoice photos are kept and their lines typed in."""
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import cleaning as cl
from .. import notices
from .. import order_sheet as os_
from .. import sheet_import as si
from ..audit import audit
from ..checklist import at_local, business_day, local_now, managers_of, owners_of, people_at
from ..checklist_files import _pdf, _table, to_csv
from ..db import get_db
from ..deps import current_user
from ..models import (Location, OsFile, OsInvoice, OsLine, OsOrder, OsPriceAlert, OsProduct, OsRequest, User,
                      utcnow)

router = APIRouter(prefix="/api/order-sheet", tags=["digital order sheet"])

MAX_FILE = 8 * 1024 * 1024
IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _fail(e: Exception):
    raise HTTPException(422, str(e))


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = os_.role_at(db, user, location_id or "")
    _need(bool(role), "Location not found, or the Digital Order Sheet is not turned on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(os_.manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _owner(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(os_.owns(role), "Only the owner or Corporate can do this")
    return loc, role


def _when(loc: Location, dt) -> str:
    return local_now(loc, dt).strftime("%b %d, %I:%M %p").replace(" 0", " ") if dt else ""


def _note(user: User, role: str, body: str) -> dict:
    return {"by": os_.name_of(user), "role": os_.ROLE_NAMES.get(role, role), "text": body, "at": utcnow().isoformat()}


def _file_url(fid: str) -> str:
    return f"/api/order-sheet/files/{fid}"


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = os_.location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        role = os_.role_at(db, user, i, ids)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "role": role,
                     "role_name": os_.ROLE_NAMES.get(role, role)})
    locs.sort(key=lambda x: x["name"].lower())
    return {"locations": locs}


def order_brief(db: Session, loc: Location, o: OsOrder) -> dict:
    lines = os_.lines_of(db, o)
    inv = db.scalar(select(func.count()).select_from(OsInvoice).where(OsInvoice.order_id == o.id)) or 0
    return {"id": o.id, "number": o.number, "status": o.status, "status_name": os_.STATUSES[o.status],
            "started": _when(loc, o.created_at), "started_by": o.started_by_name,
            "submitted": _when(loc, o.submitted_at), "submitted_by": o.submitted_by_name,
            "supplier_order_no": o.supplier_order_no, "delivery_day": o.delivery_day.isoformat() if o.delivery_day else "",
            "received": _when(loc, o.received_at), "received_by": o.received_by_name, "late": os_.is_late(loc, o),
            "lines": len(lines), "counted": sum(ln.on_hand is not None or ln.qty is not None for ln in lines),
            "ordered": sum(1 for ln in lines if (ln.final if o.status != "counting" else os_.order_qty(ln))),
            "short": sum(1 for ln in lines if os_.shortage(ln)), "invoices": inv, "archived": o.archived}


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    cur = os_.open_order(db, loc.id)
    recent = list(db.scalars(select(OsOrder).where(OsOrder.location_id == loc.id, OsOrder.archived.is_(False))
                             .order_by(OsOrder.created_at.desc()).limit(8)))
    st = os_.settings(db, loc.id)
    out = {"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "role": role,
           "role_name": os_.ROLE_NAMES.get(role, role), "manages": os_.manages(role), "owns": os_.owns(role),
           "sees_par": os_.sees_par(role), "my_categories": os_.my_categories(db, user, loc.id),
           "open": order_brief(db, loc, cur) if cur else None,
           "recent": [order_brief(db, loc, o) for o in recent if not cur or o.id != cur.id],
           "has_products": bool(db.scalar(select(OsProduct.id).where(OsProduct.location_id == loc.id).limit(1))),
           "meta": {"specials": os_.SPECIALS, "corrections": os_.CORRECTIONS, "statuses": os_.STATUSES,
                    "channels": os_.CHANNELS, "archive_days": os_.ARCHIVE_DAYS},
           "unread": len(notices.notices_for(db, user, os_.MODULE, location_id=loc.id, unread_only=True))}
    if os_.manages(role):
        out["claims"] = len(os_.claims(db, loc.id))
        out["review"] = db.scalar(select(func.count()).select_from(OsInvoice).where(
            OsInvoice.location_id == loc.id, OsInvoice.review.is_(True), OsInvoice.archived.is_(False))) or 0
        out["requests"] = db.scalar(select(func.count()).select_from(OsRequest).where(
            OsRequest.location_id == loc.id, OsRequest.state == "open")) or 0
        out["low_supplies"] = [{"id": s.id, "product": s.product, "by": s.by_name, "when": _when(loc, s.at)}
                               for s in cl.waiting_supplies(db, loc.id)[:30]]
        out["threshold"] = st.threshold
    if os_.owns(role):
        out["price_alerts"] = db.scalar(select(func.count()).select_from(OsPriceAlert).where(
            OsPriceAlert.location_id == loc.id, OsPriceAlert.state == "open")) or 0
    db.commit()
    return out


# ----------------------------------------------------------------------------- orders

def line_out(loc: Location, ln: OsLine, o: OsOrder, role: str, user: User, counter: bool) -> dict:
    see = os_.sees_par(role)
    sug = os_.suggested(ln)
    return {"id": ln.id, "product_id": ln.product_id, "name": ln.name, "category": ln.category, "code": ln.code,
            "supplier": ln.supplier, "unit": ln.unit, "case_size": ln.case_size, "order_unit": os_.unit_of(ln),
            "par": ln.par if see else None, "on_hand": ln.on_hand, "counted_by": ln.counted_by,
            "counted_when": _when(loc, ln.counted_at), "split": ln.split, "split_reason": ln.split_reason,
            "suggested": sug if see else None, "qty": ln.qty if see else None, "qty_reason": ln.qty_reason if see else "",
            "order_qty": os_.order_qty(ln) if see else None, "final": ln.final if see else None,
            "special": ln.special, "special_name": os_.SPECIALS.get(ln.special, ""),
            "expected_day": ln.expected_day.isoformat() if ln.expected_day else "",
            "received": ln.received, "received_when": _when(loc, ln.received_at), "short": os_.shortage(ln),
            "corrections": [dict(c, photos=[{"id": p, "url": _file_url(p)} for p in c.get("photos", [])])
                            for c in ln.corrections or []],
            "short_before": ln.short_before if see else None, "last": ln.last if see else {},
            "may_count": o.status == "counting" and counter,
            "may_receive": os_.manages(role) and (o.status == "submitted" or (
                o.status == "received" and ln.special != "" and ln.received is None and bool(ln.final)))}


def _order(db: Session, loc: Location, oid: str) -> OsOrder:
    o = db.get(OsOrder, oid)
    _need(bool(o) and o.location_id == loc.id, "Order not found", 404)
    return o


class LocIn(In):
    location_id: str


@router.post("/orders")
def start(body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A new order: every active product, with its par and the last order shown."""
    loc, _ = _mgr(db, user, body.location_id)
    try:
        o = os_.start_order(db, loc, user)
    except os_.OsError as e:
        _fail(e)
    audit(db, user, "create", "order", o.id, f"Order Sheet: order #{o.number} started", location_id=loc.id)
    counters = {i for ids in (os_.settings(db, loc.id).counters or {}).values() for i in ids}
    os_.tell(db, loc, [db.get(User, i) for i in counters], "count", f"Order #{o.number}: please count your categories",
             os_.link(loc.id, "order", o.id), key=f"os:count:{o.id}", skip=user.id)
    db.commit()
    return {"id": o.id, "number": o.number}


@router.get("/orders/{oid}")
def get_order(oid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    o = _order(db, loc, oid)
    mine = set(os_.my_categories(db, user, loc.id))
    see_all = os_.sees_par(role)
    lines = [ln for ln in os_.lines_of(db, o) if see_all or ln.category in mine]
    counter = {c: os_.counts_category(db, role, user, loc.id, c) for c in {ln.category for ln in lines}}
    invoices = list(db.scalars(select(OsInvoice).where(OsInvoice.order_id == o.id).order_by(OsInvoice.created_at)))
    return {**order_brief(db, loc, o), "notes": o.notes or [], "reopened": o.reopened or [],
            "lines": [line_out(loc, ln, o, role, user, counter[ln.category]) for ln in lines],
            "blocking": os_.blocking(db, o)[:20] if o.status == "counting" else [],
            "invoices": [invoice_brief(loc, i) for i in invoices] if see_all else [],
            "may_submit": os_.manages(role) and o.status == "counting",
            "may_place": os_.manages(role) and o.status in ("submitted", "received"),
            "may_receive": os_.manages(role) and o.status == "submitted",
            "may_reopen": os_.manages(role) and o.status == "submitted"}


class LineIn(In):
    location_id: str
    fields: list[str] = []
    on_hand: str | None = None
    split: bool = False
    split_reason: str = Field("", max_length=300)
    qty: str | None = None
    qty_reason: str = Field("", max_length=300)


def _line(db: Session, loc: Location, lid: str) -> tuple[OsLine, OsOrder]:
    ln = db.get(OsLine, lid)
    _need(bool(ln) and ln.location_id == loc.id, "Line not found", 404)
    return ln, db.get(OsOrder, ln.order_id)


@router.put("/lines/{lid}")
def edit_line(lid: str, body: LineIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A count (staff of that category, or a manager), a split case or a changed quantity
    (managers, with a reason)."""
    loc, role = _ctx(db, user, body.location_id)
    ln, o = _line(db, loc, lid)
    _need(o.status == "counting", "This order has been sent: a manager must reopen it first", 409)
    f = set(body.fields)
    _need(bool(f), "Nothing to save", 422)
    now = utcnow()
    changes = []
    try:
        if "on_hand" in f:
            _need(os_.counts_category(db, role, user, loc.id, ln.category), "This category is not given to you")
            v = os_.qty(body.on_hand, "count")
            if v != ln.on_hand:
                changes.append(("On hand", ln.on_hand, v))
                ln.on_hand, ln.counted_by, ln.counted_at = v, os_.name_of(user), now
        if "split" in f:
            _need(os_.manages(role), "Only a manager changes the order")
            p = db.get(OsProduct, ln.product_id)
            if body.split:
                if not (p and p.split_ok):
                    raise os_.OsError("This product cannot be ordered as a split case")
                if not body.split_reason:
                    raise os_.OsError("Give a reason for the split case")
            if body.split != ln.split:
                changes.append(("Split case", ln.split, body.split))
                ln.qty, ln.qty_reason = None, ""    # cases or units: the quantity is worked out again
            ln.split, ln.split_reason = body.split, os_.text(body.split_reason, 300) if body.split else ""
        if "qty" in f:
            _need(os_.manages(role), "Only a manager changes the quantity")
            v = os_.qty(body.qty, "quantity")
            if v is not None and v != os_.suggested(ln) and not body.qty_reason:
                raise os_.OsError("Give a reason for changing the quantity")
            if v != ln.qty:
                changes.append(("Quantity", ln.qty, v))
            ln.qty = v
            ln.qty_reason = os_.text(body.qty_reason, 300) if v is not None else ""
    except os_.OsError as e:
        _fail(e)
    for what, old, new in changes:
        ln.history = list(ln.history or []) + [{"what": what, "was": old, "now": new, "by": os_.name_of(user),
                                                "at": now.isoformat()}]
        audit(db, user, "update", "order_line", ln.id, f"Order Sheet: #{o.number} {ln.name} {what} {old} -> {new}"
              + (f": {ln.qty_reason}" if what == "Quantity" and ln.qty_reason else ""), location_id=loc.id)
    db.commit()
    return line_out(loc, ln, o, role, user, os_.counts_category(db, role, user, loc.id, ln.category))


@router.post("/orders/{oid}/submit")
def submit(oid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sending locks the order. The manager then places it by hand with the supplier."""
    loc, role = _mgr(db, user, body.location_id)
    o = _order(db, loc, oid)
    try:
        lines = os_.submit(db, loc, o, user)
    except os_.OsError as e:
        _fail(e)
    audit(db, user, "update", "order", o.id, f"Order Sheet: order #{o.number} sent ({len(lines)} products)",
          location_id=loc.id)
    st = os_.settings(db, loc.id)
    to = managers_of(db, loc.id) + (owners_of(db, loc.id) if st.tell_owner else [])
    os_.tell(db, loc, to, "submitted", f"Order #{o.number} was sent by {os_.name_of(user)}: {len(lines)} products. "
             "Place it with the supplier and enter their order number.", os_.link(loc.id, "order", o.id),
             key=f"os:sub:{o.id}:{len(o.reopened or [])}", skip=user.id)
    db.commit()
    return {"ok": True, "products": len(lines)}


class PlacedIn(In):
    location_id: str
    supplier_order_no: str = Field("", max_length=60)
    delivery_day: str | None = None


@router.put("/orders/{oid}/placed")
def placed(oid: str, body: PlacedIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The supplier's order number and delivery day, typed in after placing the order by hand."""
    loc, _ = _mgr(db, user, body.location_id)
    o = _order(db, loc, oid)
    _need(o.status in ("submitted", "received"), "Send the order first", 409)
    _need(bool(body.supplier_order_no), "Enter the supplier's order number", 422)
    try:
        d = os_.day_of(body.delivery_day)
    except os_.OsError as e:
        _fail(e)
    old = o.supplier_order_no
    o.supplier_order_no, o.delivery_day = os_.text(body.supplier_order_no, 60), d
    o.placed_at = o.placed_at or utcnow()
    audit(db, user, "update", "order", o.id, f"Order Sheet: #{o.number} supplier order number "
          f"{old or 'blank'} -> {o.supplier_order_no}", location_id=loc.id)
    db.commit()
    return {"ok": True}


class ReasonIn(In):
    location_id: str
    reason: str = Field("", max_length=300)


@router.post("/orders/{oid}/reopen")
def reopen(oid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only a manager, the owner or Corporate, with a reason; not once it is received."""
    loc, role = _mgr(db, user, body.location_id)
    o = _order(db, loc, oid)
    _need(o.status == "submitted", "Only a sent order that is not received can be reopened", 409)
    _need(bool(body.reason), "Give the reason", 422)
    _need(not os_.open_order(db, loc.id), "Another order is being counted: send it first", 409)
    for ln in os_.lines_of(db, o):
        ln.final, ln.expected_day = None, None
    o.status = "counting"
    o.reopened = list(o.reopened or []) + [{"by": os_.name_of(user), "role": os_.ROLE_NAMES.get(role, role),
                                            "reason": body.reason, "at": utcnow().isoformat()}]
    audit(db, user, "update", "order", o.id, f"Order Sheet: #{o.number} reopened: {body.reason}", location_id=loc.id)
    db.commit()
    return {"ok": True}


class NoteIn(In):
    location_id: str
    text: str = Field(min_length=1, max_length=1000)


@router.post("/orders/{oid}/note")
def order_note(oid: str, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    o = _order(db, loc, oid)
    o.notes = list(o.notes or []) + [_note(user, role, body.text)]
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- receiving

class ReceiveIn(In):
    location_id: str
    received: str | None = None
    correction: str = ""            # missing / short / damaged / substituted
    note: str = Field("", max_length=300)
    photos: list[str] = []


@router.put("/lines/{lid}/receive")
def receive_line(lid: str, body: ReceiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    ln, o = _line(db, loc, lid)
    late_special = o.status == "received" and ln.special and ln.received is None and ln.final
    _need(o.status == "submitted" or bool(late_special), "This delivery is closed", 409)
    try:
        v = os_.qty(body.received, "quantity received", blank_ok=False)
    except os_.OsError as e:
        _fail(e)
    _need(not body.correction or body.correction in os_.CORRECTIONS, "Choose what was wrong", 422)
    _need(bool(body.correction) or v == (ln.final or 0) or bool(body.note),
          "The quantity is different from the order: say what was wrong", 422)
    photos = []
    for fid in body.photos[:6]:
        f = db.get(OsFile, fid)
        _need(bool(f) and f.location_id == loc.id, "A photo was not found: take it again", 422)
        f.used = True
        photos.append(fid)
    ln.received, ln.received_at = v, utcnow()
    if body.correction or body.note or photos:
        ln.corrections = list(ln.corrections or []) + [{
            "type": body.correction, "type_name": os_.CORRECTIONS.get(body.correction, "Note"), "note": body.note,
            "photos": photos, "by": os_.name_of(user), "at": utcnow().isoformat()}]
    if late_special:
        p = db.get(OsProduct, ln.product_id)
        if p:
            p.last_order_qty, p.last_received_qty = ln.final, v
    audit(db, user, "update", "order_line", ln.id, f"Order Sheet: #{o.number} {ln.name} received {os_.show(v)}"
          + (f" ({os_.CORRECTIONS[body.correction]})" if body.correction else ""), location_id=loc.id)
    if late_special and os_.shortage(ln):
        os_.tell_owners(db, loc, "shortage", f"Order #{o.number}: {ln.name} short by {os_.show(os_.shortage(ln))}",
                        os_.link(loc.id, "order", o.id), key=f"os:short:{ln.id}")
    db.commit()
    return line_out(loc, ln, o, role, user, False)


@router.post("/orders/{oid}/received")
def received(oid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Closes the delivery. Shortages go to the owner and Corporate, and on the claim list."""
    loc, _ = _mgr(db, user, body.location_id)
    o = _order(db, loc, oid)
    _need(o.status == "submitted", "Only a sent order can be received", 409)
    short = os_.finish_receiving(db, loc, o, user)
    audit(db, user, "update", "order", o.id, f"Order Sheet: #{o.number} received ({len(short)} short)",
          location_id=loc.id)
    if short:
        os_.tell_owners(db, loc, "shortage", f"Order #{o.number} was received short: " + ", ".join(
            f"{ln.name} ({os_.show(os_.shortage(ln))} {os_.unit_of(ln)})" for ln in short)[:500],
            os_.link(loc.id, "order", o.id), key=f"os:short:{o.id}")
    db.commit()
    return {"ok": True, "short": len(short), "late": os_.is_late(loc, o)}


@router.get("/claims")
def claim_list(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    out = []
    for ln in os_.claims(db, loc.id):
        o = db.get(OsOrder, ln.order_id)
        out.append({"id": ln.id, "order_id": o.id, "number": o.number, "supplier_order_no": o.supplier_order_no,
                    "name": ln.name, "code": ln.code, "ordered": ln.final, "received": ln.received,
                    "short": os_.shortage(ln), "unit": os_.unit_of(ln), "received_when": _when(loc, o.received_at),
                    "corrections": ln.corrections or [], "price": (ln.last or {}).get("price")})
    return out


@router.post("/lines/{lid}/credited")
def credited(lid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The supplier gave the credit (or it is closed): off the claim list."""
    loc, _ = _mgr(db, user, body.location_id)
    ln, o = _line(db, loc, lid)
    ln.corrections = list(ln.corrections or []) + [{"type": "credited", "type_name": "Credit received",
                                                     "note": body.reason, "photos": [], "by": os_.name_of(user),
                                                     "at": utcnow().isoformat()}]
    audit(db, user, "update", "order_line", ln.id, f"Order Sheet: #{o.number} {ln.name} credit received",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- print and export

def _final_rows(db: Session, o: OsOrder) -> list[OsLine]:
    return sorted([ln for ln in os_.lines_of(db, o) if (ln.final if o.status != "counting" else os_.order_qty(ln))],
                  key=lambda ln: (ln.code or "~", ln.name.lower()))


@router.get("/orders/{oid}/pdf")
def order_pdf(oid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The final order list, by item code, to place the order by hand."""
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners print the order")
    o = _order(db, loc, oid)
    pdf = _pdf(f"Order #{o.number} - {loc.name}", f"{loc.name}, {loc.city}. {os_.STATUSES[o.status]}"
               + (f" by {o.submitted_by_name} {_when(loc, o.submitted_at)}" if o.submitted_at else "")
               + (f". Supplier order no. {o.supplier_order_no}" if o.supplier_order_no else "") + ".")
    rows = [[ln.code, ln.name, ln.supplier, os_.show(ln.final if o.status != "counting" else os_.order_qty(ln)),
             os_.unit_of(ln) + (" (split)" if ln.split else ""), os_.SPECIALS.get(ln.special, "") if ln.special else "",
             os_.show(ln.received)] for ln in _final_rows(db, o)]
    _table(pdf, ["Item code", "Product", "Supplier", "Qty", "Unit", "Special", "Received"], rows,
           [24, 70, 22, 12, 24, 22, 16], size=8)
    return Response(bytes(pdf.output()), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="order-{o.number}.pdf"'})


@router.get("/orders/{oid}/csv")
def order_csv(oid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners export the order")
    o = _order(db, loc, oid)
    rows = [[ln.code, ln.name, ln.category, ln.supplier, os_.show(ln.final if o.status != "counting" else os_.order_qty(ln)),
             os_.unit_of(ln), "Yes" if ln.split else "", ln.split_reason, os_.SPECIALS.get(ln.special, ""),
             os_.show(ln.received), os_.show(os_.shortage(ln)) if os_.shortage(ln) else ""] for ln in _final_rows(db, o)]
    return Response(to_csv(["Item code", "Product", "Category", "Supplier", "Quantity", "Unit", "Split case",
                            "Split reason", "Type", "Received", "Short"], rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="order-{o.number}.csv"'})


def _range(loc: Location, start: str | None, end: str | None) -> tuple[date, date]:
    today = business_day(loc, utcnow())
    try:
        d2 = os_.day_of(end) or today
        d1 = os_.day_of(start) or d2 - timedelta(days=30)
    except os_.OsError as e:
        _fail(e)
    _need(d1 <= d2, "The first date must be before the last", 422)
    return d1, d2


@router.get("/history")
def history(location_id: str, start: str | None = None, end: str | None = None, archived: bool = False,
            product: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Orders by date; the last 3 months, or the archive too."""
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners see past orders")
    d1, d2 = _range(loc, start, end)
    q = select(OsOrder).where(OsOrder.location_id == loc.id, OsOrder.created_at >= _utc(loc, d1),
                              OsOrder.created_at < _utc(loc, d2 + timedelta(days=1)))
    if not archived:
        q = q.where(OsOrder.archived.is_(False))
    out = []
    for o in db.scalars(q.order_by(OsOrder.created_at.desc())):
        if product and not db.scalar(select(OsLine.id).where(OsLine.order_id == o.id, OsLine.final > 0,
                                                             func.lower(OsLine.name).contains(product.lower())).limit(1)):
            continue
        out.append(order_brief(db, loc, o))
    return {"start": d1.isoformat(), "end": d2.isoformat(), "orders": out}


def _utc(loc: Location, d: date):
    return at_local(loc, d, "04:00")


@router.get("/export")
def export(location_id: str, start: str | None = None, end: str | None = None, archived: bool = True,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners export")
    d1, d2 = _range(loc, start, end)
    rows = []
    q = select(OsOrder).where(OsOrder.location_id == loc.id, OsOrder.created_at >= _utc(loc, d1),
                              OsOrder.created_at < _utc(loc, d2 + timedelta(days=1)))
    if not archived:
        q = q.where(OsOrder.archived.is_(False))
    for o in db.scalars(q.order_by(OsOrder.created_at)):
        for ln in os_.lines_of(db, o):
            rows.append([o.number, _when(loc, o.created_at), os_.STATUSES[o.status], o.supplier_order_no, ln.code,
                         ln.name, ln.category, os_.show(ln.par), os_.show(ln.on_hand), os_.show(os_.suggested(ln)),
                         os_.show(ln.final), os_.unit_of(ln), ln.qty_reason, ln.split_reason, os_.show(ln.received),
                         os_.show(os_.shortage(ln)) if os_.shortage(ln) else "", "Yes" if o.archived else ""])
    return Response(to_csv(["Order", "Started", "Status", "Supplier order no.", "Item code", "Product", "Category",
                            "Par", "On hand", "Suggested", "Ordered", "Unit", "Reason for change", "Split reason",
                            "Received", "Short", "Archived"], rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="orders-{d1}-{d2}.csv"'})


# ----------------------------------------------------------------------------- products

def product_out(p: OsProduct, role: str) -> dict:
    return {"id": p.id, "name": p.name, "category": p.category, "code": p.code, "supplier": p.supplier,
            "unit": p.unit, "case_size": p.case_size, "split_ok": p.split_ok, "special": p.special,
            "special_name": os_.SPECIALS.get(p.special, ""), "par": p.par if os_.sees_par(role) else None,
            "active": p.active, "sort": p.sort,
            "last_order_day": p.last_order_day.isoformat() if p.last_order_day else "",
            "last_order_qty": p.last_order_qty, "last_received_qty": p.last_received_qty,
            "last_price": p.last_price if os_.sees_par(role) else None,
            "prev_price": p.prev_price if os_.sees_par(role) else None,
            "updated_by_name": p.updated_by_name}


@router.get("/products")
def products(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners see the product list")
    return [product_out(p, role) for p in os_.products_of(db, loc.id, active_only=False)]


class ProductIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=200)
    category: str = Field("", max_length=80)
    code: str = Field("", max_length=40)
    supplier: str = Field("GFS", max_length=80)
    unit: str = Field("case", max_length=40)
    case_size: str | float | None = 1
    split_ok: bool = False
    special: str = ""
    par: str | float | None = None


def _clean_product(db: Session, loc: Location, body: ProductIn, own: OsProduct | None) -> dict:
    _need(body.special in os_.SPECIALS, "Choose regular, special order or drop-ship", 422)
    try:
        size = os_.qty(body.case_size, "case size") or 1
        par = os_.qty(body.par, "par")
    except os_.OsError as e:
        _fail(e)
    out = {"name": os_.text(body.name, 200), "category": os_.text(body.category, 80) or "Other",
           "code": os_.text(body.code, 40), "supplier": os_.text(body.supplier, 80) or "GFS",
           "unit": os_.text(body.unit, 40) or "case", "case_size": size, "split_ok": bool(body.split_ok),
           "special": body.special, "par": par}
    same = select(OsProduct.id).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True),
                                      OsProduct.id != (own.id if own else ""))
    _need(not db.scalar(same.where(func.lower(OsProduct.name) == out["name"].lower()).limit(1)),
          "There is already a product with this name", 409)
    if out["code"]:
        _need(not db.scalar(same.where(func.lower(OsProduct.code) == out["code"].lower()).limit(1)),
              "Another product has this item code", 409)
    return out


@router.post("/products")
def add_product(body: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _owner(db, user, body.location_id)
    data = _clean_product(db, loc, body, None)
    top = db.scalar(select(func.max(OsProduct.sort)).where(OsProduct.location_id == loc.id)) or 0
    p = OsProduct(brand_id=loc.brand_id, location_id=loc.id, sort=top + 10, active=True,
                  updated_by_name=os_.name_of(user), created_at=utcnow(), updated_at=utcnow(), **data)
    db.add(p)
    db.flush()
    os_.add_to_open_order(db, p)
    audit(db, user, "create", "order_product", p.id, f"Order Sheet: product {p.name} added", location_id=loc.id)
    db.commit()
    return product_out(p, "owner")


def _product(db: Session, loc: Location, pid: str) -> OsProduct:
    p = db.get(OsProduct, pid)
    _need(bool(p) and p.location_id == loc.id, "Product not found", 404)
    return p


@router.put("/products/{pid}")
def edit_product(pid: str, body: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _owner(db, user, body.location_id)
    p = _product(db, loc, pid)
    data = _clean_product(db, loc, body, p)
    old = product_out(p, role)
    for k, v in data.items():
        setattr(p, k, v)
    p.updated_by_name, p.updated_at = os_.name_of(user), utcnow()
    changed = [k for k in data if old.get(k) != data[k]]
    audit(db, user, "update", "order_product", p.id, f"Order Sheet: product {p.name} changed ({', '.join(changed)})",
          old={k: old.get(k) for k in changed}, new={k: data[k] for k in changed}, location_id=loc.id)
    db.commit()
    return product_out(p, role)


class ParIn(In):
    location_id: str
    par: str | None = None


@router.put("/products/{pid}/par")
def set_par(pid: str, body: ParIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Managers, the owner and Corporate set pars. The open order keeps the par it started with."""
    loc, role = _mgr(db, user, body.location_id)
    p = _product(db, loc, pid)
    try:
        v = os_.qty(body.par, "par")
    except os_.OsError as e:
        _fail(e)
    audit(db, user, "update", "order_product", p.id, f"Order Sheet: par of {p.name} {os_.show(p.par) or 'blank'} -> "
          f"{os_.show(v) or 'blank'}", old={"par": p.par}, new={"par": v}, location_id=loc.id)
    p.par, p.updated_by_name, p.updated_at = v, os_.name_of(user), utcnow()
    db.commit()
    return {"ok": True}


class ActiveIn(In):
    location_id: str
    active: bool


@router.post("/products/{pid}/active")
def product_active(pid: str, body: ActiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Removing a product deactivates it: past orders keep it."""
    loc, _ = _owner(db, user, body.location_id)
    p = _product(db, loc, pid)
    if body.active and not p.active:
        _need(not db.scalar(select(OsProduct.id).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True),
                                                       func.lower(OsProduct.name) == p.name.lower()).limit(1)),
              "An active product already has this name", 409)
    p.active, p.updated_by_name, p.updated_at = body.active, os_.name_of(user), utcnow()
    if body.active:
        os_.add_to_open_order(db, p)
    audit(db, user, "update", "order_product", p.id,
          f"Order Sheet: product {p.name} {'brought back' if body.active else 'removed'}", location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- requests

class RequestIn(In):
    location_id: str
    text: str = Field(min_length=3, max_length=600)


@router.get("/requests")
def requests(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    return [{"id": r.id, "text": r.text, "by": r.by_name, "when": _when(loc, r.at), "state": r.state,
             "answer": r.answer, "done_by": r.done_by_name, "done_when": _when(loc, r.done_at)}
            for r in db.scalars(select(OsRequest).where(OsRequest.location_id == loc.id)
                                .order_by(OsRequest.at.desc()).limit(100))]


@router.post("/requests")
def add_request(body: RequestIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A manager asks the owner to add, rename or remove a product."""
    loc, _ = _mgr(db, user, body.location_id)
    r = OsRequest(location_id=loc.id, text=body.text, by_name=os_.name_of(user), at=utcnow(), state="open")
    db.add(r)
    db.flush()
    os_.tell_owners(db, loc, "request", f"Product request from {os_.name_of(user)}: {body.text}"[:500],
                    os_.link(loc.id, "products"), key=f"os:req:{r.id}")
    db.commit()
    return {"id": r.id}


class AnswerIn(In):
    location_id: str
    state: str
    answer: str = Field("", max_length=300)


@router.post("/requests/{rid}")
def answer_request(rid: int, body: AnswerIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _owner(db, user, body.location_id)
    r = db.get(OsRequest, rid)
    _need(bool(r) and r.location_id == loc.id, "Request not found", 404)
    _need(body.state in ("done", "declined"), "Choose done or declined", 422)
    r.state, r.answer, r.done_by_name, r.done_at = body.state, body.answer, os_.name_of(user), utcnow()
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- product import

COLUMNS = {
    "name": ("Product", "Product name", "Item", "Item name", "Description", "Name"),
    "category": ("Category", "Group", "Section"),
    "code": ("Item code", "Code", "Product code", "Item #", "Item no", "Item number", "SKU", "GFS code",
             "Item No."),
    "supplier": ("Supplier", "Vendor"),
    "unit": ("Unit", "Count unit", "UOM", "Unit of measure", "Pack"),
    "case_size": ("Case size", "Units per case", "Per case", "Case qty", "Pack size"),
    "split_ok": ("Split", "Split case", "Split OK", "Can split"),
    "special": ("Special", "Type", "Special order", "Drop ship"),
    "par": ("Par", "Par level"),
}
KNOWN = {si.norm(s) for names in COLUMNS.values() for s in names}
TEMPLATE = ["Product", "Category", "Item code", "Supplier", "Unit", "Case size", "Split", "Special", "Par"]
SAMPLES = [["Burger buns 4in", "Bakery", "100001", "GFS", "case", 1, "", "", 6],
           ["Ketchup portion cups", "Dry goods", "100002", "GFS", "case", 1, "", "", 2],
           ["Cheddar slices", "Dairy", "100003", "GFS", "pack", 4, "Yes", "", 8]]


def _special(v: str) -> str:
    n = si.norm(v)
    if "drop" in n:
        return "drop_ship"
    return "special" if n in ("special", "special order", "yes", "y", "x") else ""


def _check_product(db: Session, loc: Location, raw: dict) -> dict:
    row = {"name": os_.text(raw.get("name"), 200), "category": os_.text(raw.get("category"), 80) or "Other",
           "code": os_.text(raw.get("code"), 40), "supplier": os_.text(raw.get("supplier"), 80) or "GFS",
           "unit": os_.text(raw.get("unit"), 40) or "case",
           "split_ok": raw["split_ok"] if isinstance(raw.get("split_ok"), bool) else si.yes(raw.get("split_ok")),
           "special": raw["special"] if raw.get("special") in os_.SPECIALS else _special(raw.get("special") or ""),
           "case_size": "", "par": "", "problem": ""}
    try:
        row["case_size"] = os_.show(os_.qty(raw.get("case_size"), "case size") or 1)
        row["par"] = os_.show(os_.qty(raw.get("par"), "par"))
        if not row["name"]:
            raise os_.OsError("The product name is missing")
    except os_.OsError as e:
        row["problem"] = str(e)
    q = select(OsProduct.id).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True))
    row["exists"] = bool(row["name"] and (
        (row["code"] and db.scalar(q.where(func.lower(OsProduct.code) == row["code"].lower()).limit(1)))
        or db.scalar(q.where(func.lower(OsProduct.name) == row["name"].lower()).limit(1))))
    return row


def _product_rows(rows: list[list[str]], source: str) -> tuple[list[dict], list[str]]:
    start, cols = si.find_header(rows, COLUMNS)
    warnings = []
    out = []
    if start >= 0 and "name" in cols.values():
        category = ""
        for d in si.by_header(rows, start, cols):
            if not d.get("name"):
                continue
            if sum(bool(v) for v in d.values()) == 1 and si.is_heading([d["name"]]):
                category = si.is_heading([d["name"]])
                continue
            out.append({**d, "category": d.get("category") or category})
    elif source == "pdf":
        warnings.append("No column titles were found in the PDF: each line was read as an item code, the product "
                        "name and a par. Check every row.")
        category = ""
        for cells in rows:
            head = si.is_heading(cells)
            if head:
                category = head
                continue
            words = " ".join(cells).split()
            code = words.pop(0) if words and words[0].isdigit() and len(words[0]) >= 4 else ""
            par = words.pop() if len(words) > 1 and si.NUM.match(words[-1]) else ""
            if words:
                out.append({"name": " ".join(words), "code": code, "par": par, "category": category})
    else:
        raise si.ImportProblem("No column titles were found. The first row needs titles like Product, Category, "
                               "Item code, Unit and Par: download the template.")
    if source == "pdf":
        warnings.append("Read from a PDF: a PDF can read differently from the original. Check every row.")
    return out, warnings


@router.post("/import/preview")
async def import_preview(request: Request, location_id: str, filename: str = "", user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    """Read a product list from CSV, Excel or PDF. Nothing is saved until the rows are checked."""
    loc, _ = await run_in_threadpool(_owner, db, user, location_id)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, KNOWN)
        items, warnings = _product_rows(rows, source)
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(items), "No products were found in the file", 422)
    if len(items) > 1000:
        warnings.append("Only the first 1000 rows were read.")
    return {"source": source, "rows": [_check_product(db, loc, r) for r in items[:1000]], "warnings": warnings}


class ImportIn(In):
    location_id: str
    rows: list[dict]
    update_existing: bool = True


@router.post("/import")
def import_products(body: ImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _owner(db, user, body.location_id)
    _need(0 < len(body.rows) <= 1000, "Send between 1 and 1000 rows", 422)
    rows = [_check_product(db, loc, r) for r in body.rows]
    bad = [f"Row {i + 1} ({r['name'] or 'no name'}): {r['problem']}" for i, r in enumerate(rows) if r["problem"]]
    _need(not bad, "Fix these rows first: " + "; ".join(bad[:5]), 422)
    names = [r["name"].lower() for r in rows]
    _need(len(names) == len(set(names)), "The same product name is in the file twice", 422)
    added = updated = 0
    top = db.scalar(select(func.max(OsProduct.sort)).where(OsProduct.location_id == loc.id)) or 0
    for r in rows:
        data = {"name": r["name"], "category": r["category"], "code": r["code"], "supplier": r["supplier"],
                "unit": r["unit"], "case_size": float(r["case_size"] or 1), "split_ok": r["split_ok"],
                "special": r["special"], "par": float(r["par"]) if r["par"] != "" else None}
        q = select(OsProduct).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True))
        p = (r["code"] and db.scalar(q.where(func.lower(OsProduct.code) == r["code"].lower()))) or \
            db.scalar(q.where(func.lower(OsProduct.name) == r["name"].lower()))
        if p:
            if not body.update_existing:
                continue
            for k, v in data.items():
                setattr(p, k, v)
            p.updated_by_name, p.updated_at = os_.name_of(user), utcnow()
            updated += 1
        else:
            top += 10
            p = OsProduct(brand_id=loc.brand_id, location_id=loc.id, sort=top, active=True,
                          updated_by_name=os_.name_of(user), created_at=utcnow(), updated_at=utcnow(), **data)
            db.add(p)
            db.flush()
            os_.add_to_open_order(db, p)
            added += 1
    audit(db, user, "create", "order_product", loc.id,
          f"Order Sheet: imported {added} new and {updated} changed products", location_id=loc.id)
    db.commit()
    return {"added": added, "updated": updated}


@router.get("/template")
def template(location_id: str, format: str = "xlsx", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The blank product list (three made-up examples), or the current products."""
    loc, role = _ctx(db, user, location_id)
    _need(os_.sees_par(role), "Only managers and owners do this")
    rows = [[p.name, p.category, p.code, p.supplier, p.unit, os_.show(p.case_size), "Yes" if p.split_ok else "",
             os_.SPECIALS[p.special] if p.special else "", os_.show(p.par)] for p in os_.products_of(db, loc.id)] or SAMPLES
    return _sheet_file(TEMPLATE, rows, "order-products", format)


def _sheet_file(header: list, rows: list, name: str, format: str) -> Response:
    if format == "pdf":
        from ..examples import example_pdf, pdf_response
        return pdf_response(example_pdf(name.replace("-", " ").capitalize(), header, rows), name)
    if format == "csv":
        return Response(to_csv(header, rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    for i, _ in enumerate(header):
        ws.column_dimensions[chr(65 + i)].width = 30 if i == 0 else 14
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload(request: Request, location_id: str, kind: str = "photo", name: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An invoice (PDF or photo) or a photo with a delivery correction."""
    _need(kind in ("photo", "invoice"), "Unknown kind of file", 422)
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= MAX_FILE, "The file is larger than 8 MB", 413)
    ctype = next((t for magic, t in IMAGES.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if not ctype and kind == "invoice" and data[:4] == b"%PDF":
        ctype = "application/pdf"
    _need(bool(ctype), "Send a PDF or a photo" if kind == "invoice" else "Send a photo", 422)
    f = OsFile(brand_id=loc.brand_id, location_id=loc.id, kind=kind, name=os_.text(name, 200), used=False,
               content_type=ctype, size=len(data), content=data, created_by_name=os_.name_of(user), created_at=utcnow())
    db.add(f)
    db.commit()
    return {"id": f.id, "url": _file_url(f.id), "kind": kind, "content_type": ctype, "name": f.name}


@router.get("/files/{fid}")
def get_file(fid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(OsFile, fid)
    _need(bool(f) and bool(os_.role_at(db, user, f.location_id)), "File not found", 404)
    return Response(f.content, media_type=f.content_type, headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="{(f.name or "file").replace(chr(34), "")}"'})


# ----------------------------------------------------------------------------- invoices

def invoice_brief(loc: Location, inv: OsInvoice) -> dict:
    return {"id": inv.id, "order_id": inv.order_id, "number": inv.number, "day": inv.day.isoformat() if inv.day else "",
            "status": inv.status, "review": inv.review, "read_from": inv.read_from, "by": inv.by_name,
            "when": _when(loc, inv.created_at), "lines": len(inv.lines or []), "exceptions": len(inv.exceptions or []),
            "total": round(sum((x.get("qty") or 0) * (x.get("price") or 0) for x in inv.lines or []), 2),
            "archived": inv.archived}


def invoice_out(db: Session, loc: Location, inv: OsInvoice) -> dict:
    o = db.get(OsOrder, inv.order_id) if inv.order_id else None
    return {**invoice_brief(loc, inv), "order_number": o.number if o else None,
            "files": [{"id": fid, "url": _file_url(fid), "name": (f.name if f else ""),
                       "content_type": f.content_type if f else ""}
                      for fid in inv.files or [] for f in [db.get(OsFile, fid)]],
            "invoice_lines": inv.lines or [], "exception_list": inv.exceptions or [],
            "alerts": [{"name": a.name, "old": a.old, "new": a.new, "pct": a.pct, "impact": a.impact}
                       for a in db.scalars(select(OsPriceAlert).where(OsPriceAlert.invoice_id == inv.id))]}


@router.get("/invoices")
def invoices(location_id: str, archived: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    q = select(OsInvoice).where(OsInvoice.location_id == loc.id)
    if not archived:
        q = q.where(OsInvoice.archived.is_(False))
    return [dict(invoice_brief(loc, i), order_number=(db.get(OsOrder, i.order_id).number if i.order_id else None))
            for i in db.scalars(q.order_by(OsInvoice.created_at.desc()).limit(300))]


class InvoiceIn(In):
    location_id: str
    order_id: str | None = None
    number: str = Field("", max_length=60)
    day: str | None = None
    files: list[str] = []


@router.post("/invoices")
def add_invoice(body: InvoiceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The invoice uploaded on the day of delivery, kept with its order."""
    loc, _ = _mgr(db, user, body.location_id)
    if body.order_id:
        _order(db, loc, body.order_id)
    _need(bool(body.files), "Upload the invoice (a PDF or a photo)", 422)
    files = []
    for fid in body.files[:10]:
        f = db.get(OsFile, fid)
        _need(bool(f) and f.location_id == loc.id and f.kind == "invoice", "A file was not found: upload it again", 422)
        f.used = True
        files.append(fid)
    try:
        d = os_.day_of(body.day) or business_day(loc, utcnow())
    except os_.OsError as e:
        _fail(e)
    inv = OsInvoice(brand_id=loc.brand_id, location_id=loc.id, order_id=body.order_id or None, number=body.number,
                    day=d, files=files, lines=[], status="uploaded", review=False, exceptions=[],
                    by_name=os_.name_of(user), created_at=utcnow())
    db.add(inv)
    db.flush()
    audit(db, user, "create", "order_invoice", inv.id, f"Order Sheet: invoice {inv.number or ''} uploaded",
          location_id=loc.id)
    db.commit()
    return invoice_out(db, loc, inv)


def _invoice(db: Session, loc: Location, iid: str) -> OsInvoice:
    inv = db.get(OsInvoice, iid)
    _need(bool(inv) and inv.location_id == loc.id, "Invoice not found", 404)
    return inv


@router.get("/invoices/{iid}")
def get_invoice(iid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    return invoice_out(db, loc, _invoice(db, loc, iid))


INVOICE_COLUMNS = {
    "code": ("Item code", "Code", "Item #", "Item no", "Item No.", "Item number", "Product code", "SKU", "Item"),
    "name": ("Description", "Product", "Product description", "Item description", "Name"),
    "qty": ("Qty", "Quantity", "Qty shipped", "Shipped", "Qty ship", "Cases", "Qty Shp"),
    "price": ("Unit price", "Price", "Case price", "Unit cost", "Cost"),
    "amount": ("Amount", "Extension", "Ext price", "Total", "Line total", "Extended"),
}
INVOICE_KNOWN = {si.norm(s) for names in INVOICE_COLUMNS.values() for s in names}


def _invoice_rows(rows: list[list[str]], source: str) -> tuple[list[dict], list[str]]:
    start, cols = si.find_header(rows, INVOICE_COLUMNS)
    warnings = []
    out = []
    if start >= 0 and ("name" in cols.values() or "code" in cols.values()):
        raw = si.by_header(rows, start, cols)
    elif source == "pdf":
        warnings.append("No column titles were found: each line with an item code, a description and numbers "
                        "was read as code, description, quantity and price. Check every row.")
        raw = []
        for cells in rows:
            words = " ".join(cells).split()
            nums = []
            while words and si.NUM.match(words[-1]):
                nums.insert(0, words.pop())
            if len(nums) >= 2 and words and words[0].isdigit():
                raw.append({"code": words[0], "name": " ".join(words[1:]), "qty": nums[0], "price": nums[1],
                            "amount": nums[2] if len(nums) > 2 else ""})
    else:
        raise si.ImportProblem("No column titles were found. The first row needs titles like Item code, "
                               "Description, Quantity and Unit price.")
    for d in raw:
        if not (d.get("code") or d.get("name")):
            continue
        row = {"code": os_.text(d.get("code"), 40), "name": os_.text(d.get("name"), 200), "qty": None, "price": None,
               "problem": ""}
        try:
            row["qty"] = si.number(d.get("qty"), "quantity")
            row["price"] = si.number(d.get("price"), "price")
            amount = si.number(d.get("amount"), "amount")
            if row["price"] is None and amount is not None and row["qty"]:
                row["price"] = round(amount / row["qty"], 2)
        except si.ImportProblem as e:
            row["problem"] = str(e)
        if row["qty"] is None and row["price"] is None and not row["problem"]:
            continue    # a heading or a total line
        out.append(row)
    if source == "pdf":
        warnings.append("Read from a PDF: check every line against the invoice.")
    return out, warnings


@router.post("/invoices/lines/preview")
async def invoice_preview(request: Request, location_id: str, filename: str = "", user: User = Depends(current_user),
                          db: Session = Depends(get_db)):
    """The invoice lines from a CSV, Excel or text PDF file. Nothing is saved."""
    await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, INVOICE_KNOWN)
        lines, warnings = _invoice_rows(rows, source)
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(lines), "No invoice lines were found in the file: type them in", 422)
    return {"source": source, "rows": lines[:500], "warnings": warnings}


@router.post("/invoices/{iid}/read")
def read_invoice_file(iid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read the lines of the uploaded invoice PDF itself (a text PDF only, not a scan or a photo)."""
    loc, _ = _mgr(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    pdfs = [f for fid in inv.files or [] for f in [db.get(OsFile, fid)] if f and f.content_type == "application/pdf"]
    _need(bool(pdfs), "This invoice is a photo: a photo cannot be read. Type the lines in.", 422)
    lines, warnings = [], []
    try:
        for f in pdfs:
            rows, source = si.read_rows("invoice.pdf", f.content, INVOICE_KNOWN)
            got, w = _invoice_rows(rows, source)
            lines += got
            warnings += [x for x in w if x not in warnings]
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(lines), "No invoice lines were found in the PDF: type them in", 422)
    return {"source": "pdf", "rows": lines[:500], "warnings": warnings}


class InvoiceLinesIn(In):
    location_id: str
    lines: list[dict]
    read_from: str = "typed"       # csv / excel / pdf / typed
    number: str | None = None
    order_id: str | None = None


@router.put("/invoices/{iid}/lines")
def save_invoice_lines(iid: str, body: InvoiceLinesIn, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    """Saves the lines and checks them against the order: quantities, items not ordered or not
    invoiced, and prices. Typed lines are flagged for review."""
    loc, _ = _mgr(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    _need(body.read_from in ("csv", "excel", "pdf", "typed"), "Unknown source", 422)
    _need(0 < len(body.lines) <= 500, "Add at least one line", 422)
    if body.order_id is not None:
        if body.order_id:
            _order(db, loc, body.order_id)
        inv.order_id = body.order_id or None
    if body.number is not None:
        inv.number = os_.text(body.number, 60)
    clean = []
    for i, x in enumerate(body.lines):
        try:
            row = {"code": os_.text(x.get("code"), 40), "name": os_.text(x.get("name"), 200),
                   "qty": os_.qty(x.get("qty"), "quantity"), "price": os_.qty(x.get("price"), "price")}
        except os_.OsError as e:
            _fail(os_.OsError(f"Line {i + 1}: {e}"))
        _need(bool(row["code"] or row["name"]), f"Line {i + 1}: give the item code or the description", 422)
        clean.append(row)
    db.execute(OsPriceAlert.__table__.delete().where(OsPriceAlert.invoice_id == inv.id))
    inv.lines, inv.read_from = clean, body.read_from
    inv.review = inv.review or body.read_from == "typed"
    alerts = os_.match_invoice(db, loc, inv, user)
    audit(db, user, "update", "order_invoice", inv.id, f"Order Sheet: invoice {inv.number} checked: "
          f"{len(inv.exceptions)} exceptions, {len(alerts)} price changes", location_id=loc.id)
    db.flush()
    for a in alerts:
        os_.tell_owners(db, loc, "price", f"Price change: {a.name} {os_.money(a.old)} -> {os_.money(a.new)} "
                        f"({a.pct:+.1f}%)" + (f", about {os_.money(a.impact)} an order" if a.impact else ""),
                        os_.link(loc.id, "prices"), key=f"os:price:{a.id}")
    db.commit()
    return invoice_out(db, loc, inv)


@router.post("/invoices/{iid}/reviewed")
def reviewed(iid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    _need(inv.status == "matched", "Enter the lines first", 409)
    inv.review = False
    audit(db, user, "update", "order_invoice", inv.id, f"Order Sheet: invoice {inv.number} reviewed", location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- prices

@router.get("/price-alerts")
def price_alerts(location_id: str, all: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _owner(db, user, location_id)
    q = select(OsPriceAlert).where(OsPriceAlert.location_id == loc.id)
    if not all:
        q = q.where(OsPriceAlert.state == "open")
    return [{"id": a.id, "name": a.name, "code": a.code, "old": a.old, "new": a.new, "pct": a.pct, "impact": a.impact,
             "when": _when(loc, a.at), "state": a.state, "by": a.done_by_name, "note": a.note}
            for a in db.scalars(q.order_by(OsPriceAlert.at.desc()).limit(200))]


@router.post("/price-alerts/{aid}")
def approve_price(aid: int, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _owner(db, user, body.location_id)
    a = db.get(OsPriceAlert, aid)
    _need(bool(a) and a.location_id == loc.id, "Not found", 404)
    a.state, a.done_by_name, a.done_at, a.note = "approved", os_.name_of(user), utcnow(), body.reason
    audit(db, user, "update", "order_price", str(a.id), f"Order Sheet: price of {a.name} accepted", location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- settings

@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, location_id)
    st = os_.settings(db, loc.id)
    cats = sorted({p.category or "Other" for p in os_.products_of(db, loc.id)}, key=str.lower)
    staff = people_at(db, loc.id, ("supervisor", "staff"))
    out = {"threshold": st.threshold, "tell_owner": st.tell_owner, "special_days": st.special_days,
           "channels": sorted(os_.channels(st)), "counters": {c: (st.counters or {}).get(c, []) for c in cats},
           "people": [{"id": u.id, "name": os_.name_of(u)} for u in staff], "updated_by_name": st.updated_by_name,
           "may_threshold": os_.owns(role)}
    db.commit()
    return out


class SettingsIn(In):
    location_id: str
    threshold: float | None = Field(None, ge=0.5, le=100)
    tell_owner: bool = False
    special_days: int = Field(14, ge=1, le=90)
    channels: list[str] = ["app", "email"]
    counters: dict[str, list[str]] = {}


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who counts each category, the owner's copy of each order, and (owner only) the price alert threshold."""
    loc, role = _mgr(db, user, body.location_id)
    st = os_.settings(db, loc.id)
    staff = {u.id for u in people_at(db, loc.id, ("supervisor", "staff"))}
    _need(all(i in staff for ids in body.counters.values() for i in ids), "Choose staff of this location", 422)
    ch = [c for c in os_.CHANNELS if c in body.channels]
    _need("app" in ch, "Alerts always show in the app", 422)
    if body.threshold is not None and body.threshold != st.threshold:
        _need(os_.owns(role), "Only the owner or Corporate changes the price alert threshold")
        st.threshold = round(body.threshold, 1)
    st.tell_owner, st.special_days, st.channels = body.tell_owner, body.special_days, ch
    st.counters = {os_.text(c, 80): list(dict.fromkeys(ids)) for c, ids in body.counters.items() if ids}
    st.updated_by_name, st.updated_at = os_.name_of(user), utcnow()
    audit(db, user, "update", "order_settings", loc.id, "Order Sheet: settings changed", location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- locations compared

@router.get("/overview")
def overview(days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Owners and Corporate: each location's orders, shortages, late deliveries, invoices and prices."""
    ids = os_.location_ids(db, user)
    out = []
    since = utcnow() - timedelta(days=max(1, min(days, 90)))
    for i in ids:
        role = os_.role_at(db, user, i, ids)
        if not os_.owns(role):
            continue
        loc = db.get(Location, i)
        orders = list(db.scalars(select(OsOrder).where(OsOrder.location_id == i, OsOrder.created_at >= since)))
        out.append({"id": i, "name": loc.name, "city": loc.city, "orders": len(orders),
                    "received": sum(o.status == "received" for o in orders),
                    "late": sum(os_.is_late(loc, o) for o in orders),
                    "short_lines": sum(1 for o in orders for ln in os_.lines_of(db, o) if os_.shortage(ln)),
                    "claims": len(os_.claims(db, i)),
                    "no_invoice": sum(1 for o in orders if o.status == "received" and not db.scalar(
                        select(OsInvoice.id).where(OsInvoice.order_id == o.id).limit(1))),
                    "price_alerts": db.scalar(select(func.count()).select_from(OsPriceAlert).where(
                        OsPriceAlert.location_id == i, OsPriceAlert.state == "open")) or 0})
    out.sort(key=lambda x: x["name"].lower())
    return {"days": days, "locations": out}


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [notices.notice_out(n, user) for n in notices.notices_for(db, user, os_.MODULE, location_id=loc.id)]


class ReadIn(In):
    location_id: str
    ids: list[int] | None = None


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, os_.MODULE, body.ids, location_id=loc.id)}
