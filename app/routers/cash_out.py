"""Cash Out module (Phase 1, module 5): cash outs, local purchases, wastage and staff meals.

Who can do what
- Staff: make and submit their own cash outs, accept or question another person's cash out
  at handover, and add purchases, wastage and staff meals (their own can be changed for 24 hours).
- Supervisors: the same as staff (until the Between the Buns SOP says otherwise).
- Owners and managers (at their locations) and admins: all of that, plus approve or send back cash outs,
  give the reason when a purchase has no bill, change and delete entries.
"""
import base64
import binascii
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import cash
from ..audit import audit
from ..config import CASH_VARIANCE_ALERT
from ..db import get_db
from ..deps import can_manage, current_user, is_admin, my_location_ids
from ..models import Brand, Location, Photo, Record, User, utcnow
from ..phase1 import is_on, role_may_use

router = APIRouter(prefix="/api", tags=["cash out"])
MODULE = "cash_out"
KINDS = {"cash_out": "Cash out", "purchase": "Local purchase", "wastage": "Wastage",
         "staff_meal": "Staff meal"}
EDIT_HOURS = 24  # staff may change their own purchases, wastage and meals for this long

Money = Annotated[float, Field(ge=0, le=1_000_000)]
Count = Annotated[int, Field(ge=0, le=100_000)]


def _txt(v, n: int) -> str:
    v = (v or "").strip()
    if len(v) > n:
        raise ValueError(f"Too long (at most {n} characters)")
    return v


class _Base(BaseModel):
    location_id: str
    date: date

    @field_validator("date")
    @classmethod
    def _not_future(cls, v):
        if v > date.today() + timedelta(days=1):
            raise ValueError("The date cannot be in the future")
        if v < date.today() - timedelta(days=400):
            raise ValueError("The date is more than a year ago")
        return v


class Driver(BaseModel):
    name: str = ""
    fees: Money = 0
    tips: Money = 0


class OtherCount(BaseModel):
    item: str = ""
    expected: Money = 0
    counted: Money = 0


class CashOutIn(_Base):
    type: Literal["shift_changeover", "end_of_day"]
    till: str
    opening_float: Money
    counts: dict[str, Count] = {}
    cash_sales: Money
    drivers: list[Driver] = []
    other_counts: list[OtherCount] = []
    over_short_comment: str = ""
    safe_deposit_confirmed: bool = False
    safe_deposit_amount: Money | None = None
    second_person: str = ""
    open_ticket: bool = False
    open_ticket_details: str = ""
    comments: str = ""
    handover_note: str = ""

    @field_validator("till")
    @classmethod
    def _till(cls, v):
        v = _txt(v, 40)
        if not v:
            raise ValueError("Till is required, e.g. Till 1")
        return v

    @field_validator("counts")
    @classmethod
    def _counts(cls, v):
        bad = set(v) - set(cash.CENTS)
        if bad:
            raise ValueError("Unknown bill or coin")
        return {k: int(v.get(k) or 0) for k in cash.CENTS}

    @field_validator("drivers")
    @classmethod
    def _drivers(cls, v):
        rows = [r for r in v if r.name.strip() or r.fees or r.tips]
        if len(rows) > 50:
            raise ValueError("Too many drivers")
        for r in rows:
            r.name = _txt(r.name, 100)
            if not r.name:
                raise ValueError("Driver: add the driver's name")
        return rows

    @field_validator("other_counts")
    @classmethod
    def _other(cls, v):
        rows = [r for r in v if r.item.strip() or r.expected or r.counted]
        if len(rows) > 50:
            raise ValueError("Too many items")
        for r in rows:
            r.item = _txt(r.item, 100)
            if not r.item:
                raise ValueError("Other items to count: name each item")
        return rows

    @field_validator("over_short_comment", "comments", "handover_note", "open_ticket_details")
    @classmethod
    def _long(cls, v):
        return _txt(v, 2000)

    @field_validator("second_person")
    @classmethod
    def _second(cls, v):
        return _txt(v, 100)


class PurchaseIn(_Base):
    till: str = ""
    vendor: str
    description: str = ""
    amount: Annotated[float, Field(gt=0, le=100_000)]
    payment: Literal["cash", "business_card"]
    photo_id: str | None = None
    no_receipt_reason: str = ""

    @field_validator("vendor")
    @classmethod
    def _vendor(cls, v):
        v = _txt(v, 120)
        if not v:
            raise ValueError("Vendor (store) is required")
        return v

    @field_validator("till", "description", "no_receipt_reason")
    @classmethod
    def _t(cls, v):
        return _txt(v, 300)


class WastageIn(_Base):
    item: str
    qty: Annotated[float, Field(gt=0, le=100_000)]
    unit: str = ""
    unit_cost: Money | None = None
    reason: Literal["expired", "spoiled", "dropped", "overproduced", "returned", "other"]
    note: str = ""

    @field_validator("item")
    @classmethod
    def _item(cls, v):
        v = _txt(v, 120)
        if not v:
            raise ValueError("Item is required")
        return v

    @field_validator("unit", "note")
    @classmethod
    def _t(cls, v):
        return _txt(v, 300)


class StaffMealIn(_Base):
    employee: str
    items: str
    cost: Money | None = None

    @field_validator("employee", "items")
    @classmethod
    def _req(cls, v, info):
        v = _txt(v, 300)
        if not v:
            raise ValueError(f"{info.field_name.capitalize()} is required")
        return v


MODELS = {"cash_out": CashOutIn, "purchase": PurchaseIn, "wastage": WastageIn,
          "staff_meal": StaffMealIn}


class Review(BaseModel):
    decision: Literal["approve", "send_back"]
    note: str = ""


class Handover(BaseModel):
    status: Literal["accepted", "disagreed"]
    comment: str = ""


class PhotoIn(BaseModel):
    location_id: str
    data_url: str


# ----------------------------------------------------------------------------- helpers

def _location(db: Session, user: User, location_id: str) -> Location:
    loc = db.get(Location, location_id)
    if not loc or location_id not in my_location_ids(db, user) or not role_may_use(user, MODULE):
        raise HTTPException(404, "Location not found")
    if not is_on(db, loc.id, MODULE):
        raise HTTPException(403, f"Cash Out is not turned on for {loc.name}. "
                                 "An admin can turn it on in Task Management.")
    return loc


def _is_manager(user: User) -> bool:
    return can_manage(user)


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise HTTPException(404, "Unknown list")
    return kind


def _record(db: Session, user: User, kind: str, record_id: str,
            removed: bool = False) -> tuple[Record, Location]:
    r = db.get(Record, record_id)
    if not r or r.deleted != removed or r.module != MODULE or r.kind != kind:
        raise HTTPException(404, "Not found")
    return r, _location(db, user, r.location_id)


def _cash_purchases(db: Session, location_id: str, day: str, till: str) -> float:
    rows = db.scalars(select(Record).where(
        Record.module == MODULE, Record.kind == "purchase", Record.location_id == location_id,
        Record.day == day, Record.deleted.is_(False)))
    return round(sum(float(r.data.get("amount") or 0) for r in rows
                     if r.data.get("payment") == "cash"
                     and (not r.data.get("till") or r.data["till"].lower() == till.lower())), 2)


def _refresh_open_cash_outs(db: Session, location_id: str, day: str) -> None:
    """Cash purchases changed: update the sums of cash outs that are not submitted yet."""
    for r in db.scalars(select(Record).where(
            Record.module == MODULE, Record.kind == "cash_out", Record.location_id == location_id,
            Record.day == day, Record.deleted.is_(False),
            Record.status.in_(("draft", "sent_back")))):
        d = dict(r.data)
        r.data = cash.compute(d, _cash_purchases(db, location_id, day, d.get("till", "")))


def out(r: Record) -> dict:
    d = dict(r.data)
    if r.kind == "purchase":
        d["has_photo"] = bool(d.get("photo_id"))
    return {"id": r.id, "kind": r.kind, "location_id": r.location_id, "date": r.day,
            "status": r.status, **d, "created_at": r.created_at, "created_by": r.created_by,
            "created_by_name": r.created_by_name, "updated_at": r.updated_at,
            "removed": r.deleted, "removed_at": r.removed_at,
            "removed_by_name": r.removed_by_name or "", "removed_reason": r.removed_reason or "",
            "kept_until": cash.kept_until(r.day, r.created_at)}


def _label(r: Record, loc: Location) -> str:
    d = r.data
    if r.kind == "cash_out":
        return f"cash out {loc.name} {r.day} {d.get('till', '')}"
    if r.kind == "purchase":
        return f"local purchase {loc.name} {r.day} {d.get('vendor')} ${d.get('amount', 0):.2f}"
    if r.kind == "wastage":
        return f"wastage {loc.name} {r.day} {d.get('qty'):g} {d.get('unit', '')} {d.get('item')}"
    return f"staff meal {loc.name} {r.day} {d.get('employee')}"


def _changes(old: dict, new: dict) -> tuple[dict, dict]:
    keys = [k for k in new if new.get(k) != old.get(k)]
    return {k: old.get(k) for k in keys}, {k: new.get(k) for k in keys}


def _one_end_of_day(db: Session, loc: Location, data: dict, rec_id: str | None) -> None:
    """One end-of-day cash out per till per day."""
    if data.get("type") != "end_of_day":
        return
    q = select(Record).where(Record.module == MODULE, Record.kind == "cash_out",
                             Record.location_id == loc.id, Record.day == data["date"],
                             Record.deleted.is_(False))
    for r in db.scalars(q):
        if r.id != rec_id and r.data.get("type") == "end_of_day" \
                and r.data.get("till", "").lower() == data["till"].lower():
            raise HTTPException(409, f"There is already an end-of-day cash out for "
                                     f"{data['till']} on {data['date']}")


def _check_data(db: Session, user: User, kind: str, loc: Location, data: dict, old: dict | None,
                rec_id: str | None = None) -> dict:
    """Rules from the SOP; fills in the worked-out fields."""
    if kind == "cash_out":
        if data["open_ticket"] and not data["open_ticket_details"]:
            raise HTTPException(422, "Open ticket: add the details")
        _one_end_of_day(db, loc, data, rec_id)
        keep = {k: (old or {}).get(k) for k in (
            "submitted_at", "submitted_by", "reviewed_at", "reviewed_by", "review_note",
            "handover_status", "handover_comment", "handover_by", "handover_at")}
        data.update({k: v for k, v in keep.items() if v is not None})
        return cash.compute(data, _cash_purchases(db, loc.id, data["date"], data["till"]))
    if kind == "purchase":
        old_reason = (old or {}).get("no_receipt_reason", "")
        if data["no_receipt_reason"] != old_reason and not _is_manager(user):
            raise HTTPException(403, "Only a manager can give the reason for a missing bill")
        if data["photo_id"]:
            p = db.get(Photo, data["photo_id"])
            if not p or p.location_id != loc.id or p.purpose == "vault":
                raise HTTPException(422, "The bill photo was not found; add it again")
        elif not data["no_receipt_reason"]:
            raise HTTPException(422, "Add a photo of the bill. If there is no bill, a manager "
                                     "must give the reason.")
        data["no_receipt"] = not data["photo_id"]
        return data
    if kind == "wastage":
        data["cost"] = round(data["qty"] * data["unit_cost"], 2) \
            if data.get("unit_cost") is not None else None
    return data


def _may_change(user: User, r: Record) -> None:
    if _is_manager(user):
        return
    if r.created_by != user.id:
        raise HTTPException(403, "Only the person who entered this, or a manager, can change it")
    if r.kind != "cash_out" and utcnow() - r.created_at > timedelta(hours=EDIT_HOURS):
        raise HTTPException(403, f"After {EDIT_HOURS} hours only a manager can change this")


# ----------------------------------------------------------------------------- routes

@router.get("/cash-out/locations")
def cash_out_locations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)] \
        if role_may_use(user, MODULE) else []
    rows = db.execute(select(Location, Brand.name).join(Brand, Brand.id == Location.brand_id)
                      .where(Location.id.in_(ids))
                      .order_by(Brand.name, Location.city, Location.name)).all() if ids else []
    return {"locations": [{"id": l.id, "name": l.name, "city": l.city, "brand_name": bn}
                          for l, bn in rows],
            "is_manager": _is_manager(user), "user_id": user.id, "keep_years": cash.KEEP_YEARS,
            "variance_alert": CASH_VARIANCE_ALERT, "edit_hours": EDIT_HOURS,
            "denominations": [{"key": k, "value": v} for k, v in cash.DENOMINATIONS],
            "types": cash.TYPES, "statuses": cash.STATUSES, "payments": cash.PAYMENTS,
            "waste_reasons": cash.WASTE_REASONS}


@router.get("/cash-out/{kind}")
def list_records(kind: str, location_id: str, date_from: date | None = None,
                 date_to: date | None = None, removed: bool = False,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The entries between two dates. removed=true: the removed ones (managers only)."""
    _kind(kind)
    loc = _location(db, user, location_id)
    if removed and not _is_manager(user):
        raise HTTPException(403, "Only a manager can see removed entries")
    date_to = date_to or date.today() + timedelta(days=1)
    date_from = date_from or date_to - timedelta(days=31)
    rows = db.scalars(select(Record).where(
        Record.module == MODULE, Record.kind == kind, Record.location_id == loc.id,
        Record.deleted.is_(removed), Record.day >= date_from.isoformat(),
        Record.day <= date_to.isoformat()).order_by(Record.day.desc(), Record.created_at.desc()))
    return [out(r) for r in rows]


@router.get("/cash-out/{kind}/{record_id}")
def get_record(kind: str, record_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    r, _ = _record(db, user, _kind(kind), record_id)
    return out(r)


@router.post("/cash-out/{kind}")
def create_record(kind: str, body: dict, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    model = MODELS[_kind(kind)].model_validate(body)
    loc = _location(db, user, model.location_id)
    data = model.model_dump(mode="json", exclude={"location_id"})
    if kind == "cash_out":
        data["status"] = "draft"
    data = _check_data(db, user, kind, loc, data, None)
    r = Record(module=MODULE, kind=kind, location_id=loc.id, day=data["date"],
               status=data.get("status", ""), data=data, created_by=user.id,
               created_by_name=user.name, updated_by=user.id)
    db.add(r)
    db.flush()
    if kind == "purchase":
        _refresh_open_cash_outs(db, loc.id, r.day)
    audit(db, user, "create", kind, r.id, f"Added {_label(r, loc)}")
    db.commit()
    return out(r)


@router.put("/cash-out/{kind}/{record_id}")
def update_record(kind: str, record_id: str, body: dict, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    r, loc = _record(db, user, _kind(kind), record_id)
    model = MODELS[kind].model_validate(body)
    if model.location_id != r.location_id:
        raise HTTPException(422, "An entry cannot be moved to another location")
    if kind == "cash_out" and r.status not in ("draft", "sent_back"):
        raise HTTPException(423, "This cash out is submitted and locked")
    _may_change(user, r)
    old = dict(r.data)
    data = model.model_dump(mode="json", exclude={"location_id"})
    if kind == "cash_out":
        data["status"] = r.status
    data = _check_data(db, user, kind, loc, data, old, r.id)
    old_day = r.day
    r.data, r.day, r.updated_at, r.updated_by = data, data["date"], utcnow(), user.id
    if kind == "purchase":
        db.flush()
        _refresh_open_cash_outs(db, loc.id, r.day)
        if old_day != r.day:
            _refresh_open_cash_outs(db, loc.id, old_day)
    before, after = _changes(old, data)
    if before or after:
        audit(db, user, "update", kind, r.id, f"Changed {_label(r, loc)}", old=before, new=after)
    db.commit()
    return out(r)


@router.delete("/cash-out/{kind}/{record_id}")
def remove_record(kind: str, record_id: str, reason: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Hide an entry from the lists and totals. It is not erased: it is kept for at least
    KEEP_YEARS, and a manager can put it back."""
    r, loc = _record(db, user, _kind(kind), record_id)
    if not _is_manager(user):
        raise HTTPException(403, "Only a manager can remove entries")
    if kind == "cash_out" and r.status == "approved" and not is_admin(user):
        raise HTTPException(423, "An approved cash out can only be removed by an admin")
    reason = " ".join(reason.split())[:500]
    if len(reason) < 3:
        raise HTTPException(422, "Say why it is being removed")
    now = utcnow()
    r.deleted, r.updated_at, r.updated_by = True, now, user.id
    r.removed_at, r.removed_by_name, r.removed_reason = now, user.name, reason
    if kind == "purchase":
        db.flush()
        _refresh_open_cash_outs(db, loc.id, r.day)
    audit(db, user, "remove", kind, r.id, f"Removed {_label(r, loc)}: {reason}", old=dict(r.data))
    db.commit()
    return {"ok": True, "kept_until": cash.kept_until(r.day, r.created_at)}


@router.post("/cash-out/{kind}/{record_id}/restore")
def restore_record(kind: str, record_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Put a removed entry back."""
    r, loc = _record(db, user, _kind(kind), record_id, removed=True)
    if not _is_manager(user):
        raise HTTPException(403, "Only a manager can put entries back")
    if kind == "cash_out":
        _one_end_of_day(db, loc, {**r.data, "date": r.day}, r.id)
    r.deleted, r.updated_at, r.updated_by = False, utcnow(), user.id
    r.removed_at = r.removed_by_name = r.removed_reason = None
    db.flush()
    if kind in ("purchase", "cash_out"):
        _refresh_open_cash_outs(db, loc.id, r.day)
    audit(db, user, "restore", kind, r.id, f"Put back {_label(r, loc)}")
    db.commit()
    return out(r)


@router.post("/cash-out/cash_out/{record_id}/submit")
def submit(record_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r, loc = _record(db, user, "cash_out", record_id)
    if r.status not in ("draft", "sent_back"):
        raise HTTPException(409, "This cash out is already submitted")
    _may_change(user, r)
    d = cash.compute(dict(r.data), _cash_purchases(db, loc.id, r.day, r.data.get("till", "")))
    if d["colour"] == "red" and not d.get("over_short_comment"):
        raise HTTPException(422, f"Over or short by more than ${CASH_VARIANCE_ALERT:.2f}: "
                                 "add a comment saying why")
    d.update(status="submitted", submitted_at=utcnow().isoformat(), submitted_by=user.name,
             handover_status=d.get("handover_status") or "pending")
    r.data, r.status, r.updated_at, r.updated_by = d, "submitted", utcnow(), user.id
    audit(db, user, "submit", "cash_out", r.id,
          f"Submitted {_label(r, loc)}: over/short {d['over_short']:+.2f} ({d['colour']})")
    if d["colour"] == "red":  # the shortage comment goes to the Manager log (Shift Log SOP 10)
        from ..shiftlog import post_manager_log
        post_manager_log(db, loc, f"Cash out {'over' if d['over_short'] > 0 else 'short'} by "
                         f"${abs(d['over_short']):.2f} ({_label(r, loc)}): "
                         f"{d.get('over_short_comment', '')}", by=user,
                         link={"module": "cash_out", "id": r.id, "label": "Open the cash out",
                               "page": "cash-out/cash_out"})
    db.commit()
    return out(r)


@router.post("/cash-out/cash_out/{record_id}/review")
def review(record_id: str, body: Review, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    r, loc = _record(db, user, "cash_out", record_id)
    if not _is_manager(user):
        raise HTTPException(403, "Only a manager approves or sends back a cash out")
    if r.status != "submitted":
        raise HTTPException(409, "Only a submitted cash out can be approved or sent back")
    note = _txt(body.note, 1000)
    if body.decision == "send_back" and not note:
        raise HTTPException(422, "Say what needs fixing")
    st = "approved" if body.decision == "approve" else "sent_back"
    d = dict(r.data)
    d.update(status=st, reviewed_at=utcnow().isoformat(), reviewed_by=user.name, review_note=note)
    r.data, r.status, r.updated_at, r.updated_by = d, st, utcnow(), user.id
    audit(db, user, "approve" if st == "approved" else "send_back", "cash_out", r.id,
          f"{'Approved' if st == 'approved' else 'Sent back'} {_label(r, loc)}"
          + (f": {note}" if note else ""))
    db.commit()
    return out(r)


@router.post("/cash-out/cash_out/{record_id}/handover")
def handover(record_id: str, body: Handover, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    r, loc = _record(db, user, "cash_out", record_id)
    if r.status not in ("submitted", "approved"):
        raise HTTPException(409, "The cash out must be submitted first")
    if r.created_by == user.id:
        raise HTTPException(403, "The incoming person, not the one who counted, confirms the handover")
    if r.data.get("handover_status") in ("accepted", "disagreed"):
        raise HTTPException(409, "The handover is already confirmed")
    comment = _txt(body.comment, 1000)
    if body.status == "disagreed" and not comment:
        raise HTTPException(422, "Say why you disagree")
    d = dict(r.data)
    d.update(handover_status=body.status, handover_comment=comment, handover_by=user.name,
             handover_at=utcnow().isoformat())
    r.data, r.updated_at = d, utcnow()
    audit(db, user, "handover", "cash_out", r.id,
          f"Handover {body.status} for {_label(r, loc)}" + (f": {comment}" if comment else ""))
    db.commit()
    return out(r)


# ----------------------------------------------------------------------------- photos

PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 600_000


@router.post("/photos")
def add_photo(body: PhotoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc = _location(db, user, body.location_id)
    try:
        head, b64 = body.data_url.split(",", 1)
        ctype = head.removeprefix("data:").split(";")[0]
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "That photo could not be read")
    if ctype not in PHOTO_TYPES:
        raise HTTPException(422, "Use a photo (JPEG, PNG or WebP)")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "The photo is too large")
    p = Photo(location_id=loc.id, content_type=ctype, content=raw, created_by=user.id)
    db.add(p)
    db.commit()
    return {"id": p.id}


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Photo, photo_id)
    if not p or p.purpose == "vault" or p.location_id not in my_location_ids(db, user) \
            or not role_may_use(user, MODULE):
        raise HTTPException(404, "Photo not found")  # vault photos only through the vault
    return Response(p.content, media_type=p.content_type,
                    headers={"Cache-Control": "private, max-age=86400"})
