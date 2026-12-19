"""Branding and Corporate Supply Orders (Phase 1 Task Management), following SOP - Branding and
Corporate Supply Orders Module. Who may do what is in app/branding.py.

Locations order the branded and corporate-only items Corporate lists (sizes and options,
pickup or delivery) and follow each order to the door. Corporate approves, changes or rejects
orders, sets the delivery price before shipping, clicks each step (there is no carrier), ships
in parts, answers cancellation requests and problems, keeps the catalog, stock, budgets,
taxes and starter kit, and sees reports. The app does not take payment or issue invoices.
"""
import base64
import csv
import io
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import branding as bo
from .. import corporate as corp
from .. import sheet_import as si
from .. import notices
from ..audit import audit
from ..branding import (CATEGORIES, DONE, LINE_STATES, PART_STEPS, PERIODS, PROBLEMS, ROLE_NAMES,
                        SIZES, STATUSES, STOCK, OrderError, add_step, can_order, compute, derive,
                        location_ids, manages, money, option_name, order_lines, remaining,
                        role_at, sent_qty, settings, stock_key, stock_state)
from ..checklist import local_now
from ..db import get_db
from ..deps import admin_of_brand, current_user, is_admin
from ..models import (Brand, BoBudget, BoFile, BoItem, BoLine, BoOrder, BoRecurring, Location,
                      User, uid, utcnow)
from ..notify import email_ready

router = APIRouter(prefix="/api/branding", tags=["branding orders"])

IMAGE_MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# ----------------------------------------------------------------------------- checks

def _need(ok: bool, what: str) -> None:
    if not ok:
        raise HTTPException(403, what)


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = role_at(db, user, location_id or "")
    if not role:
        raise HTTPException(404, "Location not found, or Branding Orders is not turned on there")
    return db.get(Location, location_id), role


def _corp(db: Session, user: User, brand_id: str) -> Brand:
    _need(bo.is_corp(user), "Only Corporate can do this")
    b = db.get(Brand, brand_id or "")
    if not b or not corp.acts_as_corporate(db, user, bo.MODULE, b.id):
        raise HTTPException(404, "Brand not found")
    return b


def _order(db: Session, user: User, order_id: str) -> tuple[BoOrder, Location, str]:
    o = db.get(BoOrder, order_id)
    role = role_at(db, user, o.location_id) if o else None
    if o and not role and corp.acts_as_corporate(db, user, bo.MODULE, o.brand_id):
        role = "admin"  # Corporate keeps seeing orders of a location where the module was turned off
    if not o or not role or (not bo.sees_all_orders(role) and o.placed_by != user.id):
        raise HTTPException(404, "Order not found")
    return o, db.get(Location, o.location_id), role


def _location_side(role: str) -> None:
    _need(role != "admin", "This is for the location")


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _who(user: User) -> str:
    return user.name or user.email


def _cents(v, what: str = "price", allow_none: bool = False) -> int | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if allow_none:
            return None
        raise HTTPException(422, f"Enter the {what}")
    try:
        s = str(v).replace("$", "").replace(",", "").strip()
        c = round(float(s) * 100)
    except ValueError:
        raise HTTPException(422, f"The {what} must be an amount, for example 12.50")
    if c < 0 or c > 100_000_000:
        raise HTTPException(422, f"The {what} must be between $0 and $1,000,000")
    return c


def _err(e: OrderError):
    raise HTTPException(422, str(e))


# ----------------------------------------------------------------------------- output

def _photo_url(file_id: str | None) -> str | None:
    return f"/api/branding/files/{file_id}" if file_id else None


def item_out(item: BoItem, corporate: bool = False, favs: set | None = None) -> dict:
    stock = [{"choice": c, "size": s, "state": stock_state(item, c, s),
              **({"count": (item.stock or {}).get(stock_key(c, s), 0)} if corporate else {})}
             for c, s in bo.item_keys(item)]
    out = {"id": item.id, "category": item.category, "category_name": CATEGORIES.get(item.category, ""),
           "name": item.name, "code": item.code, "description": item.description,
           "sell_by": item.sell_by, "pack_size": item.pack_size or 1,
           "price_cents": item.price_cents, "price": money(item.price_cents),
           "unit_price": money(round(item.price_cents / (item.pack_size or 1))) if (item.pack_size or 1) > 1 else "",
           "sizes": item.sizes or [], "choice_label": item.choice_label, "choices": item.choices or [],
           "min_qty": item.min_qty, "max_qty": item.max_qty, "stock_state": bo.overall_stock(item),
           "stock": stock, "lead_time": item.lead_time, "notes": item.notes,
           "photo": _photo_url(item.photo_id), "fields": item.fields or [],
           "active": item.active, "favourite": item.id in (favs or set())}
    if corporate:
        out.update({"stock_mode": item.stock_mode, "stock_status": item.stock_status,
                    "low_at": item.low_at, "sort": item.sort})
    return out


def line_out(ln: BoLine, order: BoOrder) -> dict:
    sent = sent_qty(order, ln.id)
    return {"id": ln.id, "item_id": ln.item_id, "category": ln.category, "name": ln.name,
            "code": ln.code, "sell_by": ln.sell_by, "pack_size": ln.pack_size,
            "choice": ln.choice, "size": ln.size, "option": option_name(ln.choice, ln.size),
            "qty": ln.qty, "qty_ok": ln.qty_ok, "state": ln.state,
            "state_name": LINE_STATES.get(ln.state, ""), "price_cents": ln.price_cents,
            "price": money(ln.price_cents),
            "total": money(ln.qty_ok * ln.price_cents) if bo.counted(ln) else money(0),
            "fields": ln.fields or {}, "proof": _photo_url(ln.proof_id), "proof_id": ln.proof_id,
            "proof_state": ln.proof_state, "proof_note": ln.proof_note, "sent": sent,
            "to_come": max(0, ln.qty_ok - sent) if bo.counted(ln) else 0}


def order_out(db: Session, o: BoOrder, user: User, role: str, full: bool = True) -> dict:
    loc = db.get(Location, o.location_id)
    st = settings(db, o.brand_id)
    out = {"id": o.id, "number": o.number, "status": o.status,
           "status_name": STATUSES.get(o.status, o.status), "kind": o.kind,
           "location_id": o.location_id, "location": loc.name if loc else "",
           "city": loc.city if loc else "", "placed_by_name": o.placed_by_name,
           "placed_at": _iso(o.placed_at), "method": o.method, "needed_by": _iso(o.needed_by),
           "total": money(o.total_cents), "total_cents": o.total_cents,
           "over_budget": o.over_budget, "cancel_requested": bool(o.cancel_request and not o.cancel_request.get("answer")),
           "open_problems": sum(1 for p in o.problems or [] if p.get("status") == "open")}
    if not full:
        lines = order_lines(db, o.id)
        out["items"] = sum(ln.qty for ln in lines)
        out["proofs_waiting"] = sum(1 for ln in lines if ln.proof_state == "sent")
        return out
    lines = order_lines(db, o.id)
    rest = remaining(o, lines)
    corporate = role == "admin"
    location_side = not corporate and (bo.sees_all_orders(role) or o.placed_by == user.id)
    is_open = o.status not in DONE
    can = {
        "edit": location_side and o.status == "submitted",
        "cancel": location_side and o.status in ("submitted", "changed"),
        "accept_changes": location_side and o.status == "changed",
        "request_cancel": location_side and o.status in ("approved", "preparing", "backordered")
                          and not o.parts and not (o.cancel_request and not o.cancel_request.get("answer")),
        "receive": location_side and any(not p.get("received_at") for p in o.parts or []),
        "problem": location_side and bool(o.parts),
        "message": is_open or o.status == "closed",
        "review": corporate and o.status == "submitted",
        "process": corporate and o.status in ("approved", "preparing", "backordered", "ready",
                                              "shipped", "out", "delivered"),
        "corp_cancel": corporate and is_open and not o.parts and o.status != "changed",
        "answer_cancel": corporate and bool(o.cancel_request and not o.cancel_request.get("answer")),
        "reorder": location_side and can_order(db, user, role, o.location_id),
    }
    out.update({
        "address": o.address, "notes": o.notes, "province": o.province,
        "pickup_address": st.pickup_address,
        "lines": [line_out(ln, o) for ln in lines],
        "subtotal": money(o.subtotal_cents),
        "delivery": (money(o.delivery_cents) if o.delivery_cents is not None else None)
        if o.method == "delivery" else money(0),
        "delivery_cents": o.delivery_cents, "delivery_shared_at": _iso(o.delivery_shared_at),
        "tax_lines": [{**t, "amount": money(t["cents"])} for t in o.tax_lines or []],
        "change_note": o.change_note, "reason": o.reason, "cancel_request": o.cancel_request,
        "timeline": o.timeline or [], "parts": [{**p, "status_name": STATUSES.get(p["status"], p["status"]),
                                                 "signature": _photo_url(p.get("signature_id")),
                                                 "next": _next_step(o, p)} for p in o.parts or []],
        "to_come": sum(rest.values()), "problems": [
            {**p, "kind_name": PROBLEMS.get(p.get("kind"), ""),
             "photos": [_photo_url(i) for i in p.get("photos") or []]} for p in o.problems or []],
        "messages": o.messages or [], "closed_at": _iso(o.closed_at), "can": can,
        "steps": PART_STEPS[o.method], "role": role,
        "needs_delivery_price": o.method == "delivery" and o.delivery_cents is None,
        "proofs_pending": sum(1 for ln in lines if ln.fields and ln.proof_state != "approved"
                              and bo.counted(ln))})
    return out


def _next_step(o: BoOrder, p: dict) -> str | None:
    steps = PART_STEPS[o.method]
    i = steps.index(p["status"]) if p["status"] in steps else -1
    return steps[i + 1] if 0 <= i < len(steps) - 1 else None


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        brand = db.get(Brand, loc.brand_id)
        role = role_at(db, user, i, ids)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "brand_name": brand.name if brand else "", "role": role,
                     "can_order": can_order(db, user, role, i)})
    locs.sort(key=lambda x: (x["brand_name"], x["name"]))
    brands = []
    if bo.is_corp(user):
        seen = {}
        for l in locs:
            seen.setdefault(l["brand_id"], l["brand_name"])
        brands = [{"id": k, "name": v} for k, v in sorted(seen.items(), key=lambda x: x[1])]
    return {"locations": [] if bo.is_corp(user) else locs, "brands": brands,
            "is_admin": bo.is_corp(user)}


def _meta() -> dict:
    return {"categories": CATEGORIES, "statuses": STATUSES, "stock_names": STOCK,
            "line_states": LINE_STATES, "problems": PROBLEMS, "periods": PERIODS,
            "sizes": SIZES, "roles": ROLE_NAMES}


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _location_side(role)
    st = settings(db, loc.brand_id)
    mine = BoOrder.placed_by == user.id
    q = select(BoOrder).where(BoOrder.location_id == loc.id, BoOrder.status.notin_(DONE))
    if not bo.sees_all_orders(role):
        q = q.where(mine)
    open_orders = list(db.scalars(q))
    waiting = 0
    for o in open_orders:
        if o.status == "changed" or any(not p.get("received_at") for p in o.parts or []):
            waiting += 1
        elif any(ln.proof_state == "sent" for ln in order_lines(db, o.id)):
            waiting += 1
    alerts = len(notices.notices_for(db, user, bo.MODULE, location_id=loc.id, unread_only=True))
    setup = bo.loc_setup(db, loc.id)
    p = db.get(bo.BoPrefs, user.id)
    db.commit()
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city,
                         "province": loc.province, "address": bo.default_address(loc)},
            "role": role, "role_name": ROLE_NAMES.get(role, role),
            "can": {"order": can_order(db, user, role, loc.id), "manage": manages(role),
                    "owner": role == "owner"},
            "counts": {"open": len(open_orders), "waiting": waiting, "alerts": alerts},
            "pickup_address": st.pickup_address, "taxes": bo.taxes_for(st, loc.province),
            "starter_kit": bool(st.starter_kit),
            "size_lists": (setup.size_lists or []) if setup else [],
            "copy_me": bool(p and p.copy_me), "email_ready": email_ready(), **_meta()}


@router.get("/corp")
def corp_home(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    st = settings(db, b.id)
    count = lambda *w: db.scalar(select(func.count(BoOrder.id)).where(BoOrder.brand_id == b.id, *w)) or 0  # noqa: E731
    orders = list(db.scalars(select(BoOrder).where(BoOrder.brand_id == b.id,
                                                   BoOrder.status.notin_(DONE))))
    low = 0
    for it in db.scalars(select(BoItem).where(BoItem.brand_id == b.id, BoItem.active.is_(True))):
        if bo.overall_stock(it) in ("low", "out"):
            low += 1
    locs = [{"id": i, "name": db.get(Location, i).name}
            for i in location_ids(db, user) if db.get(Location, i).brand_id == b.id]
    db.commit()
    return {"brand": {"id": b.id, "name": b.name}, "locations": sorted(locs, key=lambda x: x["name"]),
            "counts": {"new": count(BoOrder.status == "submitted"),
                       "open": len(orders),
                       "cancel": sum(1 for o in orders if o.cancel_request and not o.cancel_request.get("answer")),
                       "problems": sum(1 for o in db.scalars(select(BoOrder).where(BoOrder.brand_id == b.id))
                                       for p in o.problems or [] if p.get("status") == "open"),
                       "low_stock": low,
                       "alerts": len(notices.notices_for(db, user, bo.MODULE, brand_id=b.id, unread_only=True))},
            "emails": st.emails, "email_ready": email_ready(), **_meta()}


# ----------------------------------------------------------------------------- catalog

@router.get("/catalog")
def catalog(location_id: str = "", brand_id: str = "", all: bool = False,
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    if brand_id:
        b = _corp(db, user, brand_id)
        q = select(BoItem).where(BoItem.brand_id == b.id)
        if not all:
            q = q.where(BoItem.active.is_(True))
        rows = db.scalars(q.order_by(BoItem.category, BoItem.sort, BoItem.name))
        return [item_out(i, corporate=True) for i in rows]
    loc, role = _ctx(db, user, location_id)
    favs = set(db.get(bo.BoPrefs, user.id).favourites or []) if db.get(bo.BoPrefs, user.id) else set()
    rows = db.scalars(select(BoItem).where(BoItem.brand_id == loc.brand_id, BoItem.active.is_(True))
                      .order_by(BoItem.category, BoItem.sort, BoItem.name))
    return [item_out(i, favs=favs) for i in rows]


class ItemIn(In):
    category: str = "other"
    name: str = Field(min_length=1, max_length=200)
    code: str = Field("", max_length=60)
    description: str = Field("", max_length=4000)
    sell_by: str = Field("each", max_length=80)
    pack_size: int = Field(1, ge=1, le=100000)
    price: str = ""
    sizes: list[str] = []
    choice_label: str = Field("", max_length=40)
    choices: list[str] = []
    min_qty: int | None = Field(None, ge=1, le=100000)
    max_qty: int | None = Field(None, ge=1, le=100000)
    stock_mode: str = "status"
    stock_status: str = "in_stock"
    low_at: int = Field(0, ge=0, le=1000000)
    lead_time: str = Field("", max_length=80)
    notes: str = Field("", max_length=2000)
    fields: list[str] = []
    photo_id: str | None = None
    active: bool = True
    sort: int = 0


def _clean_list(v: list[str], n: int, size: int) -> list[str]:
    out = []
    for x in v or []:
        x = (x or "").strip()[:size]
        if x and x not in out:
            out.append(x)
    return out[:n]


def _apply_item(db: Session, item: BoItem, body: ItemIn, user: User) -> None:
    if body.category not in CATEGORIES:
        raise HTTPException(422, "Choose a category")
    if body.stock_mode not in ("status", "count") or body.stock_status not in STOCK:
        raise HTTPException(422, "Choose how stock is shown")
    if body.min_qty and body.max_qty and body.min_qty > body.max_qty:
        raise HTTPException(422, "The smallest order is more than the largest")
    item.category = body.category
    item.name = body.name
    item.code = body.code
    item.description = body.description
    item.sell_by = body.sell_by or "each"
    item.pack_size = body.pack_size
    item.price_cents = _cents(body.price)
    item.sizes = _clean_list(body.sizes, 20, 20)
    item.choices = _clean_list(body.choices, 30, 60)
    item.choice_label = body.choice_label if item.choices else ""
    if item.choices and not item.choice_label:
        item.choice_label = "Colour or style"
    item.min_qty, item.max_qty = body.min_qty, body.max_qty
    item.stock_mode, item.stock_status, item.low_at = body.stock_mode, body.stock_status, body.low_at
    item.lead_time, item.notes = body.lead_time, body.notes
    item.fields = _clean_list(body.fields, 12, 60)
    item.active, item.sort = body.active, body.sort
    if body.photo_id != item.photo_id:
        old = db.get(BoFile, item.photo_id) if item.photo_id else None
        if body.photo_id:
            f = db.get(BoFile, body.photo_id)
            if not f or f.created_by != user.id or f.order_id or not f.content_type.startswith("image/"):
                raise HTTPException(422, "Upload the photo again")
            f.brand_id = item.brand_id
        item.photo_id = body.photo_id
        if old:
            db.delete(old)
    item.updated_at, item.updated_by = utcnow(), user.id


@router.post("/items")
def add_item(brand_id: str, body: ItemIn, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    item = BoItem(brand_id=b.id, name=body.name, stock={})
    _apply_item(db, item, body, user)
    db.add(item)
    db.flush()
    audit(db, user, "create", "branding_item", item.id, f"Catalog item {item.name} ({money(item.price_cents)}) added")
    db.commit()
    return item_out(item, corporate=True)


@router.put("/items/{item_id}")
def edit_item(item_id: str, body: ItemIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    item = db.get(BoItem, item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    _corp(db, user, item.brand_id)
    old = {"name": item.name, "price": money(item.price_cents), "active": item.active}
    _apply_item(db, item, body, user)
    new = {"name": item.name, "price": money(item.price_cents), "active": item.active}
    if old != new:
        audit(db, user, "update", "branding_item", item.id, f"Catalog item {item.name} changed",
              old=old, new=new)
    db.commit()
    return item_out(item, corporate=True)


# ----------------------------------------------------------------------------- catalog import
# Corporate uploads the whole catalog (everything head office carries) from Excel, CSV or PDF.
CATALOG_COLUMNS = {
    "name": ("Item", "Item name", "Product", "Product name", "Name", "Inventory"),
    "category": ("Category", "Group", "Type"),
    "code": ("Item code", "Code", "SKU", "Item no", "Item number", "Product code"),
    "description": ("Description", "Details"),
    "sell_by": ("Sold by", "Sell by", "Unit", "UOM", "Pack"),
    "pack_size": ("Units in it", "Pack size", "Units", "Per pack"),
    "price": ("Price", "Price to locations", "Cost", "Unit price"),
    "sizes": ("Sizes", "Size"),
    "choices": ("Colours", "Colors", "Options", "Styles", "Colour", "Color"),
    "stock": ("Stock", "In stock", "On hand", "Quantity", "Qty", "Count"),
    "low_at": ("Low at", "Reorder at", "Low stock at", "Reorder level"),
    "lead_time": ("Lead time",),
    "notes": ("Notes",),
}
CATALOG_TEMPLATE = ["Item", "Category", "Item code", "Sold by", "Price", "Sizes", "Colours", "Stock", "Low at", "Lead time",
                    "Description"]
CATALOG_SAMPLES = [["BTB t-shirt", "Uniforms", "TS-01", "each", 15, "S, M, L, XL", "Black", "", 5, "1 week", "Crew t-shirt"],
                   ["Gift cards", "Gift cards", "GC-01", "pack of 50", 25, "", "", 400, 100, "", ""],
                   ["Receipt printer", "Equipment", "RP-01", "each", 320, "", "", 3, 1, "2 weeks", "Thermal, for MYR POS"]]
_CAT_WORDS = [("gift_cards", ("gift card", "gift-card", "voucher")),
              ("uniforms", ("uniform", "shirt", "t-shirt", "tshirt", "hat", "cap", "apron", "hoodie", "jacket", "visor")),
              ("printed", ("print", "poster", "flyer", "coupon", "menu", "sticker", "decal", "banner", "frame", "table tent",
                           "envelope", "card stock", "brochure")),
              ("equipment", ("equipment", "machine", "mixer", "blender", "printer", "ipad", "tablet", "stand", "modem",
                             "router", "gateway", "vpn", "network", "pos", "scanner", "caddy", "table number")),
              ("packaging", ("packag", "tray", "liner", "cup", "lid", "bag", "box", "straw", "napkin", "wrap", "container"))]
_SIZE_WORDS = {"xs": "XS", "x-small": "XS", "extra small": "XS", "s": "S", "small": "S", "sm": "S", "m": "M", "medium": "M",
               "med": "M", "l": "L", "large": "L", "lg": "L", "xl": "XL", "x-large": "XL", "extra large": "XL",
               "xxl": "2XL", "2xl": "2XL", "2x": "2XL", "xxxl": "3XL", "3xl": "3XL", "3x": "3XL"}
CATALOG_KNOWN = {si.norm(s) for names in CATALOG_COLUMNS.values() for s in names}


def _must(ok: bool, what: str, code: int = 422) -> None:
    if not ok:
        raise HTTPException(code, what)


def _guess_category(text: str, name: str) -> str:
    t = si.norm(text)
    for k, v in CATEGORIES.items():
        if t and t in (si.norm(k), si.norm(v)):
            return k
    hay = f"{t} {si.norm(name)}"
    for k, words in _CAT_WORDS:
        if any(w in hay for w in words):
            return k
    return "other"


def _sizes(text: str) -> tuple[list[str], str]:
    """S, M, L, XL — or a range: S to XL, Small - XL, XS-3XL."""
    t = (text or "").strip()
    if not t or si.norm(t) in ("one size", "n/a", "na", "-"):
        return [], ""
    m = re.match(r"^\s*([\w-]+(?: [a-z]+)?)\s*(?:to|-|–|through|thru)\s*([\w-]+(?: [a-z]+)?)\s*$", t, re.I)
    if m:
        a, b = _SIZE_WORDS.get(m.group(1).lower()), _SIZE_WORDS.get(m.group(2).lower())
        if a and b and SIZES.index(a) <= SIZES.index(b):
            return SIZES[SIZES.index(a):SIZES.index(b) + 1], ""
    out = []
    for part in re.split(r"[,/;|]+|\s{2,}", t):
        p = part.strip()
        if p:
            out.append(_SIZE_WORDS.get(p.lower(), p.upper() if len(p) <= 4 else p))
    return list(dict.fromkeys(out))[:20], ""


def _check_catalog_row(db: Session, brand_id: str, raw: dict) -> dict:
    name = " ".join(str(raw.get("name") or "").split())[:200]
    if name and name == name.lower():  # "vpn gateway" -> "VPN gateway", "ipad stand" -> "iPad stand"
        name = " ".join({"vpn": "VPN", "ipad": "iPad", "pos": "POS", "btb": "BTB"}.get(w, w) for w in name.split())
        name = name[0].upper() + name[1:]
    sizes, _ = _sizes(raw["sizes"]) if isinstance(raw.get("sizes"), str) else (raw.get("sizes") or [], "")
    choices = raw["choices"] if isinstance(raw.get("choices"), list) else \
        [c.strip() for c in re.split(r"[,/;|]+", str(raw.get("choices") or "")) if c.strip()]
    row = {"name": name, "category": raw.get("category") if raw.get("category") in CATEGORIES
           else _guess_category(str(raw.get("category") or ""), name),
           "code": str(raw.get("code") or "").strip()[:60], "description": str(raw.get("description") or "").strip()[:4000],
           "sell_by": str(raw.get("sell_by") or "").strip()[:80] or "each", "pack_size": 1, "price": "",
           "sizes": [str(x)[:20] for x in sizes][:20], "choices": [str(x)[:60] for x in choices][:30], "stock": "", "low_at": 0,
           "lead_time": str(raw.get("lead_time") or "").strip()[:80], "notes": str(raw.get("notes") or "").strip()[:2000],
           "problem": "", "warning": ""}
    try:
        if not name:
            raise si.ImportProblem("The item name is missing")
        pk = si.number(raw.get("pack_size"), "units in it")
        row["pack_size"] = max(1, int(pk)) if pk else 1
        price = si.number(raw.get("price"), "price")
        row["price"] = f"{price:.2f}" if price is not None else ""
        st = si.number(raw.get("stock"), "stock")
        row["stock"] = "" if st is None else int(st)
        low = si.number(raw.get("low_at"), "low at")
        row["low_at"] = int(low) if low is not None else 0
    except si.ImportProblem as e:
        row["problem"] = str(e)
    if not row["problem"]:
        notes = []
        if row["price"] == "":
            notes.append("no price yet: set it before locations order")
        if row["stock"] != "" and (row["sizes"] or row["choices"]):
            notes.append("stock is for one count: count each size under Stock")
        row["warning"] = "; ".join(notes)
    q = select(BoItem.id).where(BoItem.brand_id == brand_id)
    row["exists"] = bool(name and ((row["code"] and db.scalar(q.where(func.lower(BoItem.code) == row["code"].lower()).limit(1)))
                                   or db.scalar(q.where(func.lower(BoItem.name) == name.lower()).limit(1))))
    return row


def _catalog_rows(rows: list[list[str]], source: str) -> tuple[list[dict], list[str]]:
    start, cols = si.find_header(rows, CATALOG_COLUMNS)
    out, warnings = [], []
    if start >= 0 and "name" in cols.values():
        category = ""
        for d in si.by_header(rows, start, cols):
            if not d.get("name"):
                continue
            if sum(bool(v) for v in d.values()) == 1 and si.is_heading([d["name"]]):
                category = si.is_heading([d["name"]])
                continue
            out.append({**d, "category": d.get("category") or category})
    else:
        # No column titles: a plain list, one item per line ("- Meat mixer", "T shirt from size small to XL").
        category = ""
        for cells in rows:
            line = " ".join(c for c in cells if c).strip()
            line = re.sub(r"^[\s\-–•*·\u2060]+", "", line).strip()
            if not line:
                continue
            head = si.is_heading([line])
            if head and len(rows) > 1 and line.endswith(":"):
                category = head
                continue
            sizes = ""
            m = re.search(r"\b(?:from\s+)?sizes?\s+(.+)$", line, re.I)
            if m:
                sizes, line = m.group(1), line[:m.start()].strip()
            out.append({"name": line.rstrip(" -:"), "sizes": sizes, "category": category})
        warnings.append("No column titles were found: each line was read as one item. Add prices, stock and "
                        "categories after, or use the example file.")
    if source == "pdf":
        warnings.append("Read from a PDF: a PDF can read differently from the original. Check every row.")
    return out, warnings


@router.post("/items/import/preview")
async def catalog_import_preview(request: Request, brand_id: str, filename: str = "",
                                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read the catalog from Excel, CSV, PDF or a plain text list. Nothing is saved until the rows are checked."""
    b = await run_in_threadpool(_corp, db, user, brand_id)
    data = await request.body()
    _must(bool(data), "The file is empty", 422)
    _must(len(data) <= 4_000_000, "The file is larger than 4 MB", 413)
    try:
        if filename.lower().endswith(".txt"):
            rows, source = [[ln] for ln in data.decode("utf-8", "replace").splitlines()], "text"
        else:
            rows, source = await run_in_threadpool(si.read_rows, filename, data, CATALOG_KNOWN)
        items, warnings = _catalog_rows(rows, source)
    except si.ImportProblem as e:
        raise HTTPException(422, str(e))
    _must(bool(items), "No items were found in the file", 422)
    if len(items) > 500:
        warnings.append("Only the first 500 rows were read.")
    return {"source": source, "rows": [_check_catalog_row(db, b.id, r) for r in items[:500]], "warnings": warnings}


class CatalogImportIn(In):
    brand_id: str
    rows: list[dict]
    update_existing: bool = True


@router.post("/items/import")
def catalog_import(body: CatalogImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _corp(db, user, body.brand_id)
    _must(0 < len(body.rows) <= 500, "Send between 1 and 500 rows", 422)
    rows = [_check_catalog_row(db, b.id, r) for r in body.rows]
    bad = [f"Row {i + 1} ({r['name'] or 'no name'}): {r['problem']}" for i, r in enumerate(rows) if r["problem"]]
    _must(not bad, "Fix these rows first: " + "; ".join(bad[:5]), 422)
    names = [r["name"].lower() for r in rows]
    _must(len(names) == len(set(names)), "The same item is in the file twice", 422)
    added = updated = 0
    for r in rows:
        q = select(BoItem).where(BoItem.brand_id == b.id)
        item = (r["code"] and db.scalar(q.where(func.lower(BoItem.code) == r["code"].lower()))) or \
            db.scalar(q.where(func.lower(BoItem.name) == r["name"].lower()))
        if item and not body.update_existing:
            continue
        new = item is None
        if new:
            item = BoItem(brand_id=b.id, name=r["name"], stock={}, active=True)
            db.add(item)
        item.name, item.category, item.code, item.description = r["name"], r["category"], r["code"], r["description"]
        item.sell_by, item.pack_size, item.lead_time = r["sell_by"], r["pack_size"], r["lead_time"]
        if r["notes"]:
            item.notes = r["notes"]
        if r["price"] != "" or new:
            item.price_cents = _cents(r["price"] or "0")
        item.sizes, item.choices = r["sizes"], r["choices"]
        item.choice_label = (item.choice_label or "Colour or style") if item.choices else ""
        item.low_at = r["low_at"]
        if r["stock"] != "":
            item.stock_mode = "count"
            if not item.sizes and not item.choices:
                item.stock = {bo.stock_key(): int(r["stock"])}
        item.updated_at, item.updated_by = utcnow(), user.id
        added, updated = added + new, updated + (not new)
    audit(db, user, "create", "branding_item", b.id, f"{b.name}: catalog imported, {added} new and {updated} changed items")
    db.commit()
    return {"added": added, "updated": updated}


@router.get("/items/template")
def catalog_template(brand_id: str, format: str = "xlsx", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """The blank catalog (three made-up examples), or the catalog as it is now."""
    b = _corp(db, user, brand_id)
    rows = [[i.name, CATEGORIES.get(i.category, "Other"), i.code, i.sell_by, f"{i.price_cents / 100:.2f}",
             ", ".join(i.sizes or []), ", ".join(i.choices or []),
             sum((i.stock or {}).values()) if i.stock_mode == "count" else "", i.low_at or "", i.lead_time, i.description]
            for i in db.scalars(select(BoItem).where(BoItem.brand_id == b.id).order_by(BoItem.category, BoItem.name))]
    return _sheet(CATALOG_TEMPLATE, rows or CATALOG_SAMPLES, "branding-catalog", format)


def _sheet(header: list, rows: list, name: str, format: str) -> Response:
    if format == "pdf":
        from ..examples import example_pdf, pdf_response
        return pdf_response(example_pdf("Branding catalog", header, rows), name)
    if format == "csv":
        buf = io.StringIO()
        csv.writer(buf).writerows([header, *rows])
        return Response(buf.getvalue(), media_type="text/csv",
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
        ws.column_dimensions[chr(65 + i)].width = 28 if i in (0, len(header) - 1) else 14
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


@router.post("/items/{item_id}/favourite")
def favourite(item_id: str, on: bool = True, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    item = db.get(BoItem, item_id)
    if not item or not any(db.get(Location, i).brand_id == item.brand_id for i in location_ids(db, user)):
        raise HTTPException(404, "Item not found")
    p = bo.prefs(db, user.id)
    favs = [f for f in p.favourites or [] if f != item_id]
    p.favourites = favs + ([item_id] if on else [])
    db.commit()
    return {"favourite": on}


class StockIn(In):
    counts: dict[str, int] = {}
    add: dict[str, int] = {}
    note: str = Field("", max_length=200)


@router.post("/items/{item_id}/stock")
def stock(item_id: str, body: StockIn, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """Corporate counts stock (set the count) or receives it from a supplier (add)."""
    item = db.get(BoItem, item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    _corp(db, user, item.brand_id)
    _need(item.stock_mode == "count", "Turn on stock counting for this item first")
    keys = {stock_key(c, s) for c, s in bo.item_keys(item)}
    changes = []
    for k, v in body.counts.items():
        if k in keys and 0 <= v <= 10_000_000:
            before = (item.stock or {}).get(k, 0)
            if v != before:
                bo.change_stock(db, item, k, v - before, body.note or "stock count")
                changes.append(f"{option_name(*k.split('|', 1)) or 'count'}: {before} → {v}")
    for k, v in body.add.items():
        if k in keys and v and -10_000_000 <= v <= 10_000_000:
            before = (item.stock or {}).get(k, 0)
            bo.change_stock(db, item, k, v, body.note or "received")
            changes.append(f"{option_name(*k.split('|', 1)) or 'count'}: {before} → {item.stock.get(k, 0)}")
    if changes:
        audit(db, user, "stock", "branding_item", item.id, f"Stock of {item.name}: " + "; ".join(changes)[:250])
    db.commit()
    return item_out(item, corporate=True)


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload(request: Request, kind: str = "photo", location_id: str = "", brand_id: str = "",
                 name: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A photo (made smaller on the phone first) or, for a flyer proof, a PDF; up to 4 MB."""
    if kind not in ("photo", "problem", "proof"):
        raise HTTPException(422, "Unknown kind of file")
    if brand_id:
        b = await run_in_threadpool(_corp, db, user, brand_id)
        loc_id, brand = None, b.id
    else:
        loc, _role = await run_in_threadpool(_ctx, db, user, location_id)
        loc_id, brand = loc.id, loc.brand_id
    data = await request.body()
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > bo.MAX_FILE_BYTES:
        raise HTTPException(413, "The file is larger than 4 MB")
    ctype = next((t for magic, t in IMAGE_MAGIC.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if not ctype and kind == "proof" and data.startswith(b"%PDF"):
        ctype = "application/pdf"
    if not ctype:
        raise HTTPException(422, "Send a photo" + (" or a PDF" if kind == "proof" else ""))
    name = re.sub(r"[\\/\x00-\x1f]+", "", name or "").strip()[:200] or "file"
    f = BoFile(brand_id=brand, location_id=loc_id, kind=kind, name=name, content_type=ctype,
               size=len(data), content=data, created_by=user.id)
    db.add(f)
    db.commit()
    return {"id": f.id, "name": f.name, "type": f.content_type, "size": f.size,
            "url": _photo_url(f.id)}


@router.get("/files/{file_id}")
def get_file(file_id: str, download: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    f = db.get(BoFile, file_id)
    if not f:
        raise HTTPException(404, "File not found")
    if f.order_id:
        _order(db, user, f.order_id)
    elif f.created_by != user.id:
        item = db.scalar(select(BoItem).where(BoItem.photo_id == f.id))
        brands = {db.get(Location, i).brand_id for i in location_ids(db, user)}
        if not item or (item.brand_id not in brands and not corp.acts_as_corporate(db, user, bo.MODULE, item.brand_id)):
            raise HTTPException(404, "File not found")
    safe = re.sub(r'[^A-Za-z0-9._ -]+', "", f.name).strip() or "file"
    return Response(f.content, media_type=f.content_type, headers={
        "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{safe}"',
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


def _take_files(db: Session, user: User, ids: list[str], order: BoOrder, kind: str) -> list[str]:
    out = []
    for i in (ids or [])[:8]:
        f = db.get(BoFile, i)
        if not f or f.created_by != user.id or f.order_id or f.kind != kind:
            raise HTTPException(422, "Upload the photo again")
        f.order_id = order.id
        out.append(f.id)
    return out


# ----------------------------------------------------------------------------- placing orders

class LineIn(In):
    item_id: str
    choice: str = ""
    size: str = ""
    qty: int = 0
    fields: dict[str, str] = {}


class OrderIn(In):
    location_id: str
    lines: list[LineIn] = Field(default_factory=list, max_length=bo.MAX_LINES)
    method: str = "delivery"
    address: str = Field("", max_length=500)
    needed_by: date | None = None
    notes: str = Field("", max_length=2000)
    kind: str = "order"
    over_budget_ok: bool = False


def _rows(body) -> list[dict]:
    return [ln.model_dump() for ln in body.lines]


@router.post("/orders/preview")
def preview(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The review step (SOP 7): each line, the item total, GST and PST, stock and budget notes."""
    loc, role = _ctx(db, user, body.location_id)
    _need(can_order(db, user, role, loc.id), "Your manager has not set you up to order")
    try:
        lines = bo.clean_lines(db, loc.brand_id, _rows(body))
    except OrderError as e:
        _err(e)
    st = settings(db, loc.brand_id)
    o = BoOrder(method=body.method, delivery_cents=0 if body.method == "pickup" else None,
                taxes=bo.taxes_for(st, loc.province))
    compute(o, lines)
    out = {"lines": [{"item_id": ln.item_id, "name": ln.name, "option": option_name(ln.choice, ln.size),
                      "qty": ln.qty, "price": money(ln.price_cents),
                      "total": money(ln.qty * ln.price_cents)} for ln in lines],
           "subtotal": money(o.subtotal_cents),
           "tax_lines": [{**t, "amount": money(t["cents"])} for t in o.tax_lines],
           "total": money(o.total_cents),
           "delivery_note": "The delivery price is set by Corporate and shared with you before "
                            "the order ships." if body.method == "delivery" else "",
           "stock": bo.warnings_for(db, lines),
           "budget": bo.budget_warnings(db, loc, lines)}
    db.commit()
    return out


@router.post("/orders")
def submit(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    _need(can_order(db, user, role, loc.id), "Your manager has not set you up to order")
    try:
        o, lines = bo.place(db, loc, user, _rows(body), method=body.method, address=body.address,
                            needed_by=body.needed_by, notes=body.notes,
                            kind="starter" if body.kind == "starter" else "order",
                            over_budget_ok=body.over_budget_ok)
    except OrderError as e:
        db.rollback()
        _err(e)
    audit(db, user, "create", "branding_order", o.id,
          f"Order {o.number} submitted ({money(o.total_cents)})", location_id=loc.id)
    db.commit()
    return order_out(db, o, user, role)


@router.get("/orders")
def list_orders(location_id: str = "", brand_id: str = "", show: str = "open", q: str = "",
                limit: int = 100, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if brand_id:
        b = _corp(db, user, brand_id)
        sel = select(BoOrder).where(BoOrder.brand_id == b.id)
        if location_id:
            sel = sel.where(BoOrder.location_id == location_id)
        role = "admin"
    else:
        loc, role = _ctx(db, user, location_id)
        sel = select(BoOrder).where(BoOrder.location_id == loc.id)
        if not bo.sees_all_orders(role):
            sel = sel.where(BoOrder.placed_by == user.id)
    if show == "open":
        sel = sel.where(BoOrder.status.notin_(DONE))
    elif show == "done":
        sel = sel.where(BoOrder.status.in_(DONE))
    elif show in STATUSES:
        sel = sel.where(BoOrder.status == show)
    elif show == "attention":
        sel = sel.where(BoOrder.status.notin_(DONE))
    if q:
        like = f"%{q.strip()[:60]}%"
        sel = sel.where(BoOrder.number.ilike(like) | BoOrder.id.in_(
            select(BoLine.order_id).where(BoLine.name.ilike(like) | BoLine.code.ilike(like))))
    rows = list(db.scalars(sel.order_by(BoOrder.placed_at.desc()).limit(min(max(limit, 1), 500))))
    out = [order_out(db, o, user, role, full=False) for o in rows]
    if show == "attention":
        out = [o for o in out if o["status"] == "submitted" or o["cancel_requested"] or o["open_problems"]]
    return out


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o, _loc, role = _order(db, user, order_id)
    return order_out(db, o, user, role)


class EditIn(In):
    lines: list[LineIn] = Field(default_factory=list, max_length=bo.MAX_LINES)
    method: str = "delivery"
    address: str = Field("", max_length=500)
    needed_by: date | None = None
    notes: str = Field("", max_length=2000)
    over_budget_ok: bool = False


@router.put("/orders/{order_id}")
def edit_order(order_id: str, body: EditIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """Only while it is still Submitted (SOP 9). Items already on it keep their price."""
    o, loc, role = _order(db, user, order_id)
    _location_side(role)
    if o.status != "submitted":
        raise HTTPException(409, "Corporate has already looked at this order. Use Request "
                                 "Cancellation, or message Corporate from the order")
    if body.method not in ("pickup", "delivery"):
        raise HTTPException(422, "Choose Pickup from head office or Delivery")
    old = order_lines(db, o.id)
    keep = {ln.item_id: ln.price_cents for ln in old}
    try:
        lines = bo.clean_lines(db, loc.brand_id, _rows(body), keep_prices=keep)
    except OrderError as e:
        _err(e)
    over = bo.budget_warnings(db, loc, lines, exclude=o.id)
    if over and not body.over_budget_ok:
        raise HTTPException(422, "This order is over a spending limit Corporate set: " + " ".join(over)
                            + " Tick “Send it anyway” to send it for Corporate's approval.")
    for ln in old:
        db.delete(ln)
    db.flush()
    for ln in lines:
        ln.order_id = o.id
        db.add(ln)
    o.method = body.method
    o.address = (body.address or bo.default_address(loc)) if body.method == "delivery" else ""
    o.delivery_cents = 0 if body.method == "pickup" else None
    o.needed_by, o.notes, o.over_budget = body.needed_by, body.notes, " ".join(over)
    compute(o, lines)
    add_step(o, "submitted", user, "Order changed by the location")
    o.updated_at = utcnow()
    bo.tell_corporate(db, o, "changed", f"Order {o.number} from {loc.name} was changed by "
                      f"{_who(user)} before approval: {money(o.total_cents)}",
                      body=bo.order_text(db, o, lines, loc))
    audit(db, user, "update", "branding_order", o.id, f"Order {o.number} changed before approval",
          location_id=loc.id)
    db.commit()
    return order_out(db, o, user, role)


class ReasonIn(In):
    reason: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, body: ReasonIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """The location cancels while it is Submitted, or instead of accepting Corporate's changes.
    Corporate cancels before anything is packed or shipped (SOP 9)."""
    o, loc, role = _order(db, user, order_id)
    if role == "admin":
        if o.status in DONE or o.parts:
            raise HTTPException(409, "This order can no longer be cancelled")
        if not body.reason:
            raise HTTPException(422, "Write the reason")
    elif o.status not in ("submitted", "changed"):
        raise HTTPException(409, "After approval only Corporate can cancel. Use Request Cancellation")
    o.status = "cancelled"
    o.reason = body.reason
    add_step(o, "cancelled", user, body.reason or "Cancelled by the location")
    o.updated_at = utcnow()
    if role == "admin":
        bo.tell_location(db, o, "cancelled", f"Order {o.number} was cancelled by Corporate: {body.reason}")
    else:
        bo.tell_corporate(db, o, "cancelled", f"Order {o.number} from {loc.name} was cancelled by "
                          f"{_who(user)}{f': {body.reason}' if body.reason else ''}")
    audit(db, user, "cancel", "branding_order", o.id, f"Order {o.number} cancelled", location_id=loc.id)
    db.commit()
    return order_out(db, o, user, role)


@router.post("/orders/{order_id}/cancel-request")
def cancel_request(order_id: str, body: ReasonIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    o, loc, role = _order(db, user, order_id)
    _location_side(role)
    if o.status not in ("approved", "preparing", "backordered") or o.parts:
        raise HTTPException(409, "This order can no longer be cancelled" if o.parts or o.status in DONE
                            else "Cancel it with the Cancel button")
    if o.cancel_request and not o.cancel_request.get("answer"):
        raise HTTPException(409, "A cancellation request is already waiting for Corporate")
    if not body.reason:
        raise HTTPException(422, "Write the reason")
    o.cancel_request = {"by": _who(user), "by_id": user.id, "at": utcnow().isoformat(),
                        "reason": body.reason}
    add_step(o, o.status, user, f"Cancellation requested: {body.reason}")
    bo.tell_corporate(db, o, "cancel_request", f"Cancellation requested for order {o.number} "
                      f"({loc.name}) by {_who(user)}: {body.reason}")
    db.commit()
    return order_out(db, o, user, role)


class CancelAnswerIn(In):
    accept: bool
    note: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/cancel-answer")
def cancel_answer(order_id: str, body: CancelAnswerIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate answers a cancellation request")
    req = dict(o.cancel_request or {})
    if not req or req.get("answer"):
        raise HTTPException(409, "There is no cancellation request waiting")
    if body.accept and o.parts:
        raise HTTPException(409, "Part of the order has already left. Decline the request")
    req.update({"answer": "accepted" if body.accept else "declined", "note": body.note,
                "answered_at": utcnow().isoformat(), "answered_by": _who(user)})
    o.cancel_request = req
    if body.accept:
        o.status, o.reason = "cancelled", req.get("reason", "")
        add_step(o, "cancelled", user, "Cancellation request accepted" + (f": {body.note}" if body.note else ""))
    else:
        add_step(o, o.status, user, "Cancellation request declined" + (f": {body.note}" if body.note else ""))
    bo.tell_location(db, o, "cancel_answer", f"Corporate {'accepted' if body.accept else 'declined'} "
                     f"the cancellation of order {o.number}{f': {body.note}' if body.note else ''}")
    audit(db, user, "cancel_answer", "branding_order", o.id,
          f"Cancellation of {o.number} {'accepted' if body.accept else 'declined'}", location_id=loc.id)
    db.commit()
    return order_out(db, o, user, role)


# ----------------------------------------------------------------------------- Corporate review

class ReviewLine(In):
    id: str
    qty_ok: int = Field(ge=0, le=100000)
    state: str = "ok"


class ReviewIn(In):
    action: str  # approve | reject
    lines: list[ReviewLine] = []
    note: str = Field("", max_length=2000)
    reason: str = Field("", max_length=1000)
    delivery: str | None = None


@router.post("/orders/{order_id}/review")
def review(order_id: str, body: ReviewIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """Approve it, change a quantity, mark a line out of stock or on backorder, or reject it with
    a reason (SOP 9). When anything changes, the location accepts or cancels."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate approves orders")
    if o.status != "submitted":
        raise HTTPException(409, "This order has already been reviewed")
    if body.action == "reject":
        if not body.reason:
            raise HTTPException(422, "Write the reason")
        o.status, o.reason = "rejected", body.reason
        add_step(o, "rejected", user, body.reason)
        bo.tell_location(db, o, "rejected", f"Order {o.number} was rejected by Corporate: {body.reason}")
        audit(db, user, "reject", "branding_order", o.id, f"Order {o.number} rejected", location_id=loc.id)
        db.commit()
        return order_out(db, o, user, role)
    if body.action != "approve":
        raise HTTPException(422, "Approve or reject")
    lines = {ln.id: ln for ln in order_lines(db, o.id)}
    changes = []
    for r in body.lines:
        ln = lines.get(r.id)
        if not ln:
            continue
        if r.state not in ("ok", "backordered", "out"):
            raise HTTPException(422, "Unknown line state")
        qty = 0 if r.state == "out" else r.qty_ok
        if r.state != "out" and qty == 0:
            r.state = "out"
        what = ln.name + (f" ({option_name(ln.choice, ln.size)})" if option_name(ln.choice, ln.size) else "")
        if qty != ln.qty:
            changes.append(f"{what}: {ln.qty} → {qty}")
        if r.state != "ok":
            changes.append(f"{what}: {LINE_STATES[r.state].lower()}")
        ln.qty_ok, ln.state = qty, r.state
    if body.delivery is not None and o.method == "delivery":
        _set_delivery(o, _cents(body.delivery, "delivery price", allow_none=True), user)
    compute(o, list(lines.values()))
    if changes:
        o.status = "changed"
        o.change_note = "; ".join(changes) + (f". {body.note}" if body.note else "")
        add_step(o, "changed", user, o.change_note)
        bo.tell_location(db, o, "changed", f"Corporate changed order {o.number}: {o.change_note}. "
                         "Open it to accept the changes or cancel.")
    else:
        _approved(o, list(lines.values()), user, body.note)
        bo.tell_location(db, o, "approved", f"Order {o.number} was approved by Corporate"
                         + (f": {body.note}" if body.note else "."))
    audit(db, user, "approve", "branding_order", o.id,
          f"Order {o.number} {'changed' if changes else 'approved'}", location_id=loc.id)
    o.updated_at = utcnow()
    db.commit()
    return order_out(db, o, user, role)


def _approved(o: BoOrder, lines: list[BoLine], user: User, note: str = "") -> None:
    live = [ln for ln in lines if bo.counted(ln)]
    if not live:
        o.status, o.reason = "cancelled", "Nothing on the order is available"
        add_step(o, "cancelled", user, o.reason)
        return
    o.status = "backordered" if all(ln.state == "backordered" for ln in live) else "approved"
    add_step(o, "approved", user, note)
    if o.status == "backordered":
        add_step(o, "backordered", user, "Everything on the order is on backorder")


def _set_delivery(o: BoOrder, cents: int | None, user: User) -> None:
    if cents is None or cents == o.delivery_cents:
        return
    o.delivery_cents = cents
    o.delivery_shared_at = utcnow()
    add_step(o, o.status, user, f"Delivery price: {money(cents)}")


@router.post("/orders/{order_id}/accept")
def accept_changes(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o, loc, role = _order(db, user, order_id)
    _location_side(role)
    if o.status != "changed":
        raise HTTPException(409, "There are no changes waiting")
    lines = order_lines(db, o.id)
    _approved(o, lines, user, "The location accepted Corporate's changes")
    bo.tell_corporate(db, o, "accepted", f"{loc.name} accepted the changes to order {o.number}",
                      email=False)
    db.commit()
    return order_out(db, o, user, role)


class DeliveryIn(In):
    price: str


@router.post("/orders/{order_id}/delivery")
def set_delivery(order_id: str, body: DeliveryIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """Corporate decides the delivery price and shares it before the order ships (SOP 10)."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate sets the delivery price")
    if o.method != "delivery" or o.status in DONE:
        raise HTTPException(409, "This order has no delivery price to set")
    if any(p["status"] != "ready" for p in o.parts or []) and o.delivery_cents is not None:
        raise HTTPException(409, "The order has already shipped")
    _set_delivery(o, _cents(body.price, "delivery price"), user)
    compute(o, order_lines(db, o.id))
    bo.tell_location(db, o, "delivery_price", f"Delivery price for order {o.number}: "
                     f"{money(o.delivery_cents)}. New total {money(o.total_cents)}.")
    db.commit()
    return order_out(db, o, user, role)


class StepIn(In):
    status: str
    note: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/status")
def set_status(order_id: str, body: StepIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """Preparing: Corporate is packing or printing it (the other steps are on each part)."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate updates the status")
    if body.status != "preparing" or o.status not in ("approved", "backordered"):
        raise HTTPException(409, "That step is not possible now")
    o.status = "preparing"
    add_step(o, "preparing", user, body.note)
    bo.tell_location(db, o, "status", f"Order {o.number} is being prepared.")
    db.commit()
    return order_out(db, o, user, role)


class PartIn(In):
    lines: dict[str, int] = {}
    note: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/parts")
def add_part(order_id: str, body: PartIn, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """Ready for pickup, or Shipped: all that is left, or a part of it (SOP 11). The stock count
    goes down when it leaves."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate updates the status")
    if o.status not in ("approved", "preparing", "backordered", "ready", "shipped", "out", "delivered"):
        raise HTTPException(409, "This order is not approved")
    if o.method == "delivery" and o.delivery_cents is None:
        raise HTTPException(409, "Set and share the delivery price first")
    lines = {ln.id: ln for ln in order_lines(db, o.id)}
    rest = remaining(o, list(lines.values()))
    take = {}
    for lid, q in body.lines.items():
        if lid in rest and q > 0:
            if q > rest[lid]:
                raise HTTPException(422, f"Only {rest[lid]} of {lines[lid].name} is left to send")
            ln = lines[lid]
            if ln.fields and ln.proof_state != "approved":
                raise HTTPException(409, f"Approve the proof of {ln.name} before printing it")
            take[lid] = q
    if not take:
        raise HTTPException(422, "Choose what is in this part")
    status = PART_STEPS[o.method][0]
    n = len(o.parts or []) + 1
    now = utcnow()
    o.parts = list(o.parts or []) + [{"n": n, "status": status, "lines": take, "note": body.note,
                                      "timeline": [{"status": status, "at": now.isoformat(),
                                                    "by": _who(user)}]}]
    for lid, q in take.items():
        ln = lines[lid]
        if ln.state == "backordered" and q >= rest[lid]:
            ln.state = "ok"
        item = db.get(BoItem, ln.item_id) if ln.item_id else None
        if item:
            bo.change_stock(db, item, stock_key(ln.choice, ln.size), -q, f"order {o.number}")
    left = sum(remaining(o, list(lines.values())).values())
    label = f"part {n}" if n > 1 or left else ""
    add_step(o, status, user, (f"Part {n}" if label else "") + (f": {body.note}" if body.note else "")
             + (f" ({left} still to come)" if left else ""))
    o.status = status
    derive(o, list(lines.values()), user)
    msg = (f"Order {o.number}{f' ({label})' if label else ''} is ready for pickup at head office."
           if status == "ready" else f"Order {o.number}{f' ({label})' if label else ''} has shipped.")
    bo.tell_location(db, o, "status", msg + (f" {left} still to come." if left else ""))
    o.updated_at = now
    db.commit()
    return order_out(db, o, user, role)


@router.post("/orders/{order_id}/parts/{n}/status")
def part_status(order_id: str, n: int, body: StepIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """One click per step: Shipped, Out for delivery, Delivered (SOP 11)."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate updates the status")
    parts = [dict(p) for p in o.parts or []]
    p = next((x for x in parts if x["n"] == n), None)
    if not p:
        raise HTTPException(404, "Part not found")
    steps = PART_STEPS[o.method]
    if body.status not in steps or steps.index(body.status) <= steps.index(p["status"]):
        raise HTTPException(409, "That step is not possible now")
    now = utcnow()
    p["status"] = body.status
    p["timeline"] = list(p.get("timeline") or []) + [{"status": body.status, "at": now.isoformat(),
                                                      "by": _who(user)}]
    o.parts = parts
    label = f" (part {n})" if len(parts) > 1 else ""
    add_step(o, body.status, user, (f"Part {n}" if label else "") + (f": {body.note}" if body.note else ""))
    o.status = body.status
    derive(o, order_lines(db, o.id), user)
    words = {"shipped": "has shipped", "out": "is out for delivery today",
             "delivered": "was delivered. Please confirm receipt, or report a problem"}
    bo.tell_location(db, o, "status", f"Order {o.number}{label} {words[body.status]}.")
    o.updated_at = now
    db.commit()
    return order_out(db, o, user, role)


class ReceiveIn(In):
    signed_name: str = Field(min_length=1, max_length=120)
    signature: str | None = None
    note: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/parts/{n}/receive")
def receive(order_id: str, n: int, body: ReceiveIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """The person receiving (or picking up) signs for it in the app (SOP 10 and 16). The order is
    Closed once everything has arrived."""
    o, loc, role = _order(db, user, order_id)
    _location_side(role)
    parts = [dict(p) for p in o.parts or []]
    p = next((x for x in parts if x["n"] == n), None)
    if not p:
        raise HTTPException(404, "Part not found")
    if p.get("received_at"):
        raise HTTPException(409, "Receipt is already confirmed")
    now = utcnow()
    if body.signature:
        m = re.fullmatch(r"data:image/png;base64,([A-Za-z0-9+/=]+)", body.signature)
        raw = base64.b64decode(m.group(1)) if m else b""
        if not raw.startswith(b"\x89PNG") or len(raw) > 500_000:
            raise HTTPException(422, "The signature could not be read. Sign again")
        f = BoFile(brand_id=o.brand_id, location_id=o.location_id, order_id=o.id, kind="signature",
                   name=f"signature-{o.number}-{n}.png", content_type="image/png", size=len(raw),
                   content=raw, created_by=user.id)
        db.add(f)
        db.flush()
        p["signature_id"] = f.id
    if p["status"] != "delivered":
        p["status"] = "delivered"
        p["timeline"] = list(p.get("timeline") or []) + [{"status": "delivered", "at": now.isoformat(),
                                                          "by": _who(user)}]
    p.update({"received_at": now.isoformat(), "received_by": _who(user),
              "signed_name": body.signed_name, "receive_note": body.note})
    o.parts = parts
    label = f"Part {n} " if len(parts) > 1 else ""
    add_step(o, "delivered", user, f"{label}received, signed by {body.signed_name}"
             + (f": {body.note}" if body.note else ""))
    o.status = "delivered"
    derive(o, order_lines(db, o.id), user)
    bo.tell_corporate(db, o, "received", f"{loc.name} confirmed receipt of order {o.number}"
                      f"{f' (part {n})' if len(parts) > 1 else ''}.", email=False)
    o.updated_at = now
    db.commit()
    return order_out(db, o, user, role)


@router.post("/orders/{order_id}/lines/{line_id}/cancel-rest")
def cancel_rest(order_id: str, line_id: str, body: ReasonIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """Corporate will not send the rest of a backordered line after all."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate can do this")
    lines = order_lines(db, o.id)
    ln = next((x for x in lines if x.id == line_id), None)
    if not ln or not bo.counted(ln) or o.status in DONE:
        raise HTTPException(404, "Line not found")
    sent = sent_qty(o, ln.id)
    left = ln.qty_ok - sent
    if left <= 0:
        raise HTTPException(409, "Nothing is left to send on this line")
    ln.qty_ok = sent
    ln.state = "ok" if sent else "cancelled"
    compute(o, lines)
    add_step(o, o.status, user, f"{ln.name}: the {left} still to come will not be sent"
             + (f" ({body.reason})" if body.reason else ""))
    if not any(bo.counted(x) for x in lines):
        o.status, o.reason = "cancelled", body.reason or "Nothing on the order is available"
        add_step(o, "cancelled", user, o.reason)
    else:
        derive(o, lines, user)
    bo.tell_location(db, o, "changed", f"Order {o.number}: {left} of {ln.name} will not be sent"
                     + (f" ({body.reason})" if body.reason else "") + f". New total {money(o.total_cents)}.")
    db.commit()
    return order_out(db, o, user, role)


# ----------------------------------------------------------------------------- flyer proofs

class ProofIn(In):
    file_id: str


@router.post("/orders/{order_id}/lines/{line_id}/proof")
def send_proof(order_id: str, line_id: str, body: ProofIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """Corporate sends the proof of a custom flyer for the location to check (SOP 16)."""
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate sends proofs")
    ln = db.get(BoLine, line_id)
    if not ln or ln.order_id != o.id or not ln.fields:
        raise HTTPException(404, "Line not found")
    _take_files(db, user, [body.file_id], o, "proof")
    ln.proof_id, ln.proof_state, ln.proof_note = body.file_id, "sent", ""
    add_step(o, o.status, user, f"Proof of {ln.name} sent to the location")
    bo.tell_location(db, o, "proof", f"The proof of {ln.name} on order {o.number} is ready to check.")
    db.commit()
    return order_out(db, o, user, role)


class ProofAnswer(In):
    ok: bool
    note: str = Field("", max_length=1000)


@router.post("/orders/{order_id}/lines/{line_id}/proof-answer")
def proof_answer(order_id: str, line_id: str, body: ProofAnswer, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    o, loc, role = _order(db, user, order_id)
    ln = db.get(BoLine, line_id)
    if not ln or ln.order_id != o.id or not ln.proof_id:
        raise HTTPException(404, "Line not found")
    if role == "admin":
        _need(body.ok, "Send a new proof instead")
        ln.proof_state = "approved"
        add_step(o, o.status, user, f"Proof of {ln.name} approved for printing")
        bo.tell_location(db, o, "proof", f"The proof of {ln.name} on order {o.number} is approved "
                         "and goes to print.")
    else:
        if ln.proof_state not in ("sent", "changes"):
            raise HTTPException(409, "There is no proof waiting")
        if not body.ok and not body.note:
            raise HTTPException(422, "Write what should change")
        ln.proof_state = "checked" if body.ok else "changes"
        ln.proof_note = body.note
        add_step(o, o.status, user, f"Proof of {ln.name}: " + ("looks right" if body.ok else f"change: {body.note}"))
        bo.tell_corporate(db, o, "proof", f"{loc.name} {'checked' if body.ok else 'asked for a change to'} "
                          f"the proof of {ln.name} (order {o.number}){f': {body.note}' if body.note else ''}")
    db.commit()
    return order_out(db, o, user, role)


# ----------------------------------------------------------------------------- problems and messages

class ProblemIn(In):
    kind: str
    text: str = Field(min_length=1, max_length=2000)
    line_ids: list[str] = []
    photos: list[str] = []


@router.post("/orders/{order_id}/problems")
def report_problem(order_id: str, body: ProblemIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Missing, wrong or damaged items, or a return, with photos (SOP 11 and 16)."""
    o, loc, role = _order(db, user, order_id)
    _location_side(role)
    if body.kind not in PROBLEMS:
        raise HTTPException(422, "Choose what is wrong")
    if not o.parts:
        raise HTTPException(409, "Nothing has arrived yet. Message Corporate from the order")
    names = {ln.id: ln.name + (f" ({option_name(ln.choice, ln.size)})" if option_name(ln.choice, ln.size) else "")
             for ln in order_lines(db, o.id)}
    photos = _take_files(db, user, body.photos, o, "problem")
    pid = f"p{len(o.problems or []) + 1}"
    items = [names[i] for i in body.line_ids if i in names]
    o.problems = list(o.problems or []) + [{
        "id": pid, "kind": body.kind, "text": body.text, "items": items, "photos": photos,
        "by": _who(user), "at": utcnow().isoformat(), "status": "open"}]
    add_step(o, o.status, user, f"Problem reported ({PROBLEMS[body.kind].lower()}): {body.text}")
    bo.tell_corporate(db, o, "problem", f"Problem on order {o.number} from {loc.name} "
                      f"({PROBLEMS[body.kind].lower()}): {body.text}"
                      + (f" Items: {', '.join(items)}." if items else "")
                      + (f" {len(photos)} photo(s) in the app." if photos else ""))
    db.commit()
    return order_out(db, o, user, role)


class ProblemAnswer(In):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/orders/{order_id}/problems/{pid}/answer")
def answer_problem(order_id: str, pid: str, body: ProblemAnswer, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    o, loc, role = _order(db, user, order_id)
    _need(role == "admin", "Only Corporate answers a problem")
    probs = [dict(p) for p in o.problems or []]
    p = next((x for x in probs if x["id"] == pid), None)
    if not p:
        raise HTTPException(404, "Problem not found")
    p.update({"status": "resolved", "answer": body.text, "answered_by": _who(user),
              "answered_at": utcnow().isoformat()})
    o.problems = probs
    add_step(o, o.status, user, f"Problem answered: {body.text}")
    bo.tell_location(db, o, "problem", f"Corporate answered the problem on order {o.number}: {body.text}")
    db.commit()
    return order_out(db, o, user, role)


class MessageIn(In):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/orders/{order_id}/messages")
def message(order_id: str, body: MessageIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Message Corporate from the order, and Corporate's answer (SOP 15)."""
    o, loc, role = _order(db, user, order_id)
    o.messages = list(o.messages or []) + [{"by": _who(user), "corporate": role == "admin",
                                            "text": body.text, "at": utcnow().isoformat()}]
    if role == "admin":
        bo.tell_location(db, o, "message", f"Corporate about order {o.number}: {body.text}")
    else:
        bo.tell_corporate(db, o, "message", f"{_who(user)} ({loc.name}) about order {o.number}: {body.text}")
    db.commit()
    return order_out(db, o, user, role)


# ----------------------------------------------------------------------------- reorder, starter kit

def _cart_rows(db: Session, brand_id: str, rows: list[dict]) -> tuple[list[dict], list[str]]:
    out, skipped = [], []
    for r in rows:
        item = db.get(BoItem, r.get("item_id") or "")
        if not item or not item.active or item.brand_id != brand_id:
            skipped.append(r.get("name") or "An item no longer in the catalog")
            continue
        if (r.get("choice") or "") and r["choice"] not in (item.choices or []) or \
                (r.get("size") or "") and r["size"] not in (item.sizes or []):
            skipped.append(f"{item.name} ({option_name(r.get('choice', ''), r.get('size', ''))})")
            continue
        out.append({"item_id": item.id, "choice": r.get("choice") or "", "size": r.get("size") or "",
                    "qty": int(r.get("qty") or 0), "fields": r.get("fields") or {}})
    return out, skipped


@router.get("/orders/{order_id}/reorder")
def reorder(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A past order copied into a new one, with today's prices (SOP 13)."""
    o, loc, role = _order(db, user, order_id)
    _need(can_order(db, user, role, loc.id), "Your manager has not set you up to order")
    rows = [{"item_id": ln.item_id, "choice": ln.choice, "size": ln.size, "qty": ln.qty,
             "fields": ln.fields, "name": ln.name} for ln in order_lines(db, o.id)]
    lines, skipped = _cart_rows(db, loc.brand_id, rows)
    return {"lines": lines, "skipped": skipped, "method": o.method}


@router.get("/starter-kit")
def starter_kit(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The standard opening set (SOP 16): it goes into the order to check, sizes and all."""
    loc, role = _ctx(db, user, location_id)
    _need(can_order(db, user, role, loc.id), "Your manager has not set you up to order")
    lines, skipped = _cart_rows(db, loc.brand_id, settings(db, loc.brand_id).starter_kit or [])
    db.commit()
    return {"lines": lines, "skipped": skipped}


# ----------------------------------------------------------------------------- location setup

class SizeList(In):
    id: str = ""
    name: str = Field(min_length=1, max_length=80)
    people: list[dict] = []


class SetupIn(In):
    staff_ids: list[str] | None = None
    size_lists: list[SizeList] | None = None


@router.get("/setup")
def get_setup(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _location_side(role)
    s = bo.loc_setup(db, loc.id)
    staff = [{"id": u.id, "name": u.name or u.email, "role": u.role,
              "role_name": ROLE_NAMES.get(u.role, u.role)}
             for u in bo.people_at(db, loc.id, ("staff", "supervisor"))]
    return {"staff": staff, "staff_ids": (s.staff_ids or []) if s else [],
            "size_lists": (s.size_lists or []) if s else [], "can_manage": manages(role)}


@router.put("/setup")
def put_setup(location_id: str, body: SetupIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """The manager chooses which staff may order, and keeps size lists (SOP 3 and 6)."""
    loc, role = _ctx(db, user, location_id)
    _location_side(role)
    _need(manages(role), "Only the manager or owner changes this")
    s = bo.loc_setup(db, loc.id, create=True)
    if body.staff_ids is not None:
        allowed = {u.id: u for u in bo.people_at(db, loc.id, ("staff", "supervisor"))}
        ids = [i for i in dict.fromkeys(body.staff_ids) if i in allowed]
        added = set(ids) - set(s.staff_ids or [])
        s.staff_ids = ids
        if added:
            notices.notify(db, bo.MODULE, loc.brand_id, loc.id, [allowed[i] for i in added], "setup",
                           f"You can now place Branding Orders for {loc.name}.",
                           link=f"branding-orders/{loc.id}", key=None)
        audit(db, user, "update", "branding_setup", loc.id, f"Staff who may order at {loc.name}: "
              + (", ".join(allowed[i].name or allowed[i].email for i in ids) or "none")[:250],
              location_id=loc.id)
    if body.size_lists is not None:
        lists = []
        for sl in body.size_lists[:30]:
            people = []
            for p in sl.people[:200]:
                name = str(p.get("name") or "").strip()[:80]
                size = str(p.get("size") or "").strip()[:20]
                if name and size:
                    people.append({"name": name, "size": size})
            lists.append({"id": sl.id or uid(),
                          "name": sl.name, "people": people})
        s.size_lists = lists
    s.updated_at = utcnow()
    db.commit()
    return get_setup(location_id, user, db)


class PrefsIn(In):
    copy_me: bool = False


@router.put("/me/prefs")
def put_prefs(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = bo.prefs(db, user.id)
    p.copy_me = body.copy_me and user.role == "owner"
    db.commit()
    return {"copy_me": p.copy_me}


# ----------------------------------------------------------------------------- repeat orders

class RecurringIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=120)
    lines: list[LineIn] = Field(default_factory=list, max_length=bo.MAX_LINES)
    method: str = "delivery"
    address: str = Field("", max_length=500)
    notes: str = Field("", max_length=2000)
    every_months: int = Field(3, ge=1, le=12)
    next_date: date


def _rec_out(db: Session, r: BoRecurring) -> dict:
    names = []
    for x in r.lines or []:
        it = db.get(BoItem, x.get("item_id") or "")
        opt = option_name(x.get("choice", ""), x.get("size", ""))
        names.append(f"{x.get('qty')} × {it.name if it else 'removed item'}{f' ({opt})' if opt else ''}")
    return {"id": r.id, "name": r.name, "lines": r.lines, "items": names, "method": r.method,
            "address": r.address, "notes": r.notes, "every_months": r.every_months,
            "next_date": _iso(r.next_date), "active": r.active, "paused_reason": r.paused_reason,
            "created_by_name": r.created_by_name, "last_order_id": r.last_order_id}


@router.get("/recurring")
def list_recurring(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _location_side(role)
    q = select(BoRecurring).where(BoRecurring.location_id == loc.id)
    if not manages(role):
        q = q.where(BoRecurring.created_by == user.id)
    return [_rec_out(db, r) for r in db.scalars(q.order_by(BoRecurring.next_date))]


@router.post("/recurring")
def add_recurring(body: RecurringIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An order that repeats, for example gift card envelopes every quarter (SOP 16)."""
    loc, role = _ctx(db, user, body.location_id)
    _need(can_order(db, user, role, loc.id), "Your manager has not set you up to order")
    if body.method not in ("pickup", "delivery"):
        raise HTTPException(422, "Choose Pickup from head office or Delivery")
    if body.next_date <= local_now(loc).date():
        raise HTTPException(422, "Choose a first date after today")
    try:
        lines = bo.clean_lines(db, loc.brand_id, _rows(body))
    except OrderError as e:
        _err(e)
    r = BoRecurring(brand_id=loc.brand_id, location_id=loc.id, name=body.name,
                    lines=[{"item_id": ln.item_id, "choice": ln.choice, "size": ln.size,
                            "qty": ln.qty, "fields": ln.fields} for ln in lines],
                    method=body.method, address=body.address, notes=body.notes,
                    every_months=body.every_months, next_date=body.next_date, active=True,
                    created_by=user.id, created_by_name=_who(user))
    db.add(r)
    audit(db, user, "create", "branding_repeat", r.id, f"Repeat order {body.name} every "
          f"{body.every_months} month(s) from {body.next_date}", location_id=loc.id)
    db.commit()
    return _rec_out(db, r)


class RecurringEdit(In):
    active: bool | None = None
    next_date: date | None = None
    every_months: int | None = Field(None, ge=1, le=12)


@router.put("/recurring/{rid}")
def edit_recurring(rid: str, body: RecurringEdit, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    r = db.get(BoRecurring, rid)
    role = role_at(db, user, r.location_id) if r else None
    if not r or not role or role == "admin" or (not manages(role) and r.created_by != user.id):
        raise HTTPException(404, "Repeat order not found")
    loc = db.get(Location, r.location_id)
    if body.next_date is not None:
        if body.next_date <= local_now(loc).date():
            raise HTTPException(422, "Choose a date after today")
        r.next_date = body.next_date
    if body.every_months is not None:
        r.every_months = body.every_months
    if body.active is not None:
        if body.active and not can_order(db, user, role, loc.id):
            raise HTTPException(403, "Your manager has not set you up to order")
        r.active = body.active
        if body.active:
            r.paused_reason = ""
            r.created_by, r.created_by_name = user.id, _who(user)
            if r.next_date <= local_now(loc).date():
                r.next_date = local_now(loc).date() + timedelta(days=1)
    db.commit()
    return _rec_out(db, r)


@router.delete("/recurring/{rid}")
def delete_recurring(rid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(BoRecurring, rid)
    role = role_at(db, user, r.location_id) if r else None
    if not r or not role or role == "admin" or (not manages(role) and r.created_by != user.id):
        raise HTTPException(404, "Repeat order not found")
    audit(db, user, "delete", "branding_repeat", r.id, f"Repeat order {r.name} removed",
          location_id=r.location_id)
    db.delete(r)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- Corporate settings

class TaxRow(In):
    name: str = Field(min_length=1, max_length=10)
    rate: str
    on_delivery: bool = True


class KitLine(In):
    item_id: str
    choice: str = ""
    size: str = ""
    qty: int = Field(1, ge=1, le=100000)


class SettingsIn(In):
    emails: list[str] = []
    pickup_address: str = Field("", max_length=500)
    taxes: dict[str, list[TaxRow]] = {}
    confirm_days: int = Field(3, ge=1, le=60)
    starter_kit: list[KitLine] = []


def _settings_out(db: Session, brand_id: str) -> dict:
    st = settings(db, brand_id)
    kit = []
    for k in st.starter_kit or []:
        it = db.get(BoItem, k.get("item_id") or "")
        kit.append({**k, "name": it.name if it else "Removed item", "active": bool(it and it.active)})
    return {"emails": st.emails or [], "pickup_address": st.pickup_address,
            "taxes": {p: bo.taxes_for(st, p) for p in sorted(bo.DEFAULT_TAXES)},
            "confirm_days": st.confirm_days, "starter_kit": kit, "email_ready": email_ready()}


@router.get("/settings")
def get_settings(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    out = _settings_out(db, b.id)
    db.commit()
    return out


@router.put("/settings")
def put_settings(brand_id: str, body: SettingsIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    st = settings(db, b.id)
    emails = []
    for e in body.emails[:10]:
        e = e.strip().lower()
        if not e:
            continue
        if not EMAIL.match(e):
            raise HTTPException(422, f"{e} is not an email address")
        if e not in emails:
            emails.append(e)
    taxes = {}
    for prov, rows in body.taxes.items():
        prov = prov.upper()[:2]
        if prov not in bo.DEFAULT_TAXES:
            continue
        clean = []
        for r in rows[:3]:
            try:
                rate = float(r.rate)
            except ValueError:
                raise HTTPException(422, f"{prov}: the {r.name} rate must be a number, for example 5")
            if not 0 <= rate <= 30:
                raise HTTPException(422, f"{prov}: the {r.name} rate must be between 0 and 30")
            clean.append({"name": r.name.upper(), "rate": r.rate.strip(), "on_delivery": r.on_delivery})
        taxes[prov] = clean
    kit = []
    for k in body.starter_kit[:100]:
        it = db.get(BoItem, k.item_id)
        if not it or it.brand_id != b.id:
            raise HTTPException(422, "A starter kit item is not in the catalog")
        kit.append({"item_id": it.id, "choice": k.choice if k.choice in (it.choices or []) else "",
                    "size": k.size if k.size in (it.sizes or []) else "", "qty": k.qty})
    old = {"emails": st.emails, "taxes": st.taxes}
    st.emails, st.pickup_address, st.confirm_days, st.starter_kit = emails, body.pickup_address, body.confirm_days, kit
    st.taxes = {**(st.taxes or {}), **taxes} if taxes else st.taxes
    st.updated_at, st.updated_by = utcnow(), user.id
    audit(db, user, "update", "branding_settings", b.id, f"Branding Orders settings for {b.name} changed",
          old=old, new={"emails": st.emails, "taxes": st.taxes})
    db.commit()
    return _settings_out(db, b.id)


class BudgetIn(In):
    location_id: str | None = None
    category: str = ""
    period: str = "month"
    amount: str


def _budget_out(db: Session, b: BoBudget) -> dict:
    loc = db.get(Location, b.location_id) if b.location_id else None
    return {"id": b.id, "location_id": b.location_id, "location": loc.name if loc else "All locations",
            "category": b.category, "category_name": CATEGORIES.get(b.category, "All items"),
            "period": b.period, "period_name": PERIODS.get(b.period, ""),
            "amount": money(b.amount_cents), "amount_cents": b.amount_cents}


@router.get("/budgets")
def list_budgets(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    rows = db.scalars(select(BoBudget).where(BoBudget.brand_id == b.id).order_by(BoBudget.created_at))
    return [_budget_out(db, x) for x in rows]


@router.post("/budgets")
def add_budget(brand_id: str, body: BudgetIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """A spending limit for a location (or every location) and a category (or all) (SOP 16)."""
    b = _corp(db, user, brand_id)
    if body.location_id:
        loc = db.get(Location, body.location_id)
        if not loc or loc.brand_id != b.id:
            raise HTTPException(422, "Choose a location of this brand")
    if body.category and body.category not in CATEGORIES:
        raise HTTPException(422, "Choose a category")
    if body.period not in PERIODS:
        raise HTTPException(422, "Choose month, quarter or year")
    x = BoBudget(brand_id=b.id, location_id=body.location_id or None, category=body.category,
                 period=body.period, amount_cents=_cents(body.amount, "limit"))
    db.add(x)
    audit(db, user, "create", "branding_budget", x.id, f"Spending limit {money(x.amount_cents)} per "
          f"{body.period} added")
    db.commit()
    return _budget_out(db, x)


@router.delete("/budgets/{bid}")
def delete_budget(bid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    x = db.get(BoBudget, bid)
    if not x:
        raise HTTPException(404, "Limit not found")
    _corp(db, user, x.brand_id)
    audit(db, user, "delete", "branding_budget", x.id, f"Spending limit {money(x.amount_cents)} removed")
    db.delete(x)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- reports and export

def _scope(db: Session, user: User, brand_id: str, location_id: str,
           every: bool = False) -> tuple[str, list[str]]:
    """Corporate: the brand (or one location of it). Owners: one location, or all of theirs
    (every). Managers: their location."""
    if bo.is_corp(user):
        b = _corp(db, user, brand_id or (db.get(Location, location_id).brand_id if location_id and db.get(Location, location_id) else ""))
        ids = [i for i in location_ids(db, user) if db.get(Location, i).brand_id == b.id]
        all_ids = list(db.scalars(select(Location.id).where(Location.brand_id == b.id)))
        ids = sorted(set(ids) | set(all_ids))
        if location_id:
            _need(location_id in ids, "Location not found")
            ids = [location_id]
        return b.id, ids
    loc, role = _ctx(db, user, location_id)
    _need(manages(role), "Only managers, owners and Corporate see reports")
    ids = [loc.id]
    if role == "owner" and every:
        ids = [i for i in location_ids(db, user) if db.get(Location, i).brand_id == loc.brand_id]
    return loc.brand_id, ids


def _range(date_from: date | None, date_to: date | None) -> tuple[datetime, datetime, date, date]:
    today = utcnow().date()
    d1 = date_from or date(today.year, 1, 1)
    d2 = date_to or today
    if d2 < d1:
        d1, d2 = d2, d1
    return (datetime.combine(d1, datetime.min.time()), datetime.combine(d2 + timedelta(days=1),
                                                                        datetime.min.time()), d1, d2)


def _orders_in(db: Session, brand_id: str, ids: list[str], start: datetime, end: datetime,
               counted_only: bool = True) -> list[BoOrder]:
    q = select(BoOrder).where(BoOrder.brand_id == brand_id, BoOrder.location_id.in_(ids),
                              BoOrder.placed_at >= start, BoOrder.placed_at < end)
    if counted_only:
        q = q.where(BoOrder.status.notin_(("rejected", "cancelled")))
    return list(db.scalars(q.order_by(BoOrder.placed_at)))


@router.get("/reports")
def reports(brand_id: str = "", location_id: str = "", date_from: date | None = None,
            date_to: date | None = None, all_locations: bool = False,
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What each location orders, how much it spends, and which items go fastest (SOP 16)."""
    b_id, ids = _scope(db, user, brand_id, location_id, all_locations)
    start, end, d1, d2 = _range(date_from, date_to)
    orders = _orders_in(db, b_id, ids, start, end)
    by_loc: dict[str, dict] = {}
    by_item: dict[str, dict] = {}
    by_cat: dict[str, int] = {}
    for o in orders:
        loc = db.get(Location, o.location_id)
        r = by_loc.setdefault(o.location_id, {"location": loc.name if loc else "", "orders": 0,
                                              "items": 0, "delivery": 0, "tax": 0, "total": 0})
        r["orders"] += 1
        r["items"] += o.subtotal_cents
        r["delivery"] += (o.delivery_cents or 0) if o.method == "delivery" else 0
        r["tax"] += sum(t["cents"] for t in o.tax_lines or [])
        r["total"] += o.total_cents
        for ln in order_lines(db, o.id):
            if not bo.counted(ln):
                continue
            key = ln.item_id or ln.name
            it = by_item.setdefault(key, {"name": ln.name, "code": ln.code, "sell_by": ln.sell_by,
                                          "qty": 0, "spend": 0, "locations": set()})
            it["qty"] += ln.qty_ok
            it["spend"] += ln.qty_ok * ln.price_cents
            it["locations"].add(o.location_id)
            by_cat[ln.category] = by_cat.get(ln.category, 0) + ln.qty_ok * ln.price_cents
    locs = sorted(by_loc.values(), key=lambda x: -x["total"])
    items = sorted(by_item.values(), key=lambda x: (-x["qty"], x["name"]))
    return {"from": d1.isoformat(), "to": d2.isoformat(),
            "totals": {"orders": len(orders), "items": money(sum(x["items"] for x in locs)),
                       "delivery": money(sum(x["delivery"] for x in locs)),
                       "tax": money(sum(x["tax"] for x in locs)),
                       "total": money(sum(x["total"] for x in locs))},
            "locations": [{**x, "items": money(x["items"]), "delivery": money(x["delivery"]),
                           "tax": money(x["tax"]), "total": money(x["total"])} for x in locs],
            "items": [{**x, "spend": money(x["spend"]), "locations": len(x["locations"])} for x in items[:100]],
            "categories": [{"category": CATEGORIES.get(k, k), "spend": money(v)}
                           for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]}


@router.get("/orders.csv")
def export(brand_id: str = "", location_id: str = "", date_from: date | None = None,
           date_to: date | None = None, all_locations: bool = False,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every order line, for Corporate's billing system or a spreadsheet (SOP 17)."""
    b_id, ids = _scope(db, user, brand_id, location_id, all_locations)
    start, end, d1, d2 = _range(date_from, date_to)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Order", "Placed (UTC)", "Location", "Ordered by", "Status", "Pickup or delivery",
                "Item", "Code", "Option", "Sold by", "Qty ordered", "Qty approved", "Line state",
                "Price", "Line total", "Delivery price", "Taxes", "Order total"])
    for o in _orders_in(db, b_id, ids, start, end, counted_only=False):
        loc = db.get(Location, o.location_id)
        taxes = "; ".join(f"{t['name']} {money(t['cents'])}" for t in o.tax_lines or [])
        for ln in order_lines(db, o.id):
            w.writerow([o.number, f"{o.placed_at:%Y-%m-%d %H:%M}", loc.name if loc else "",
                        o.placed_by_name, STATUSES.get(o.status, o.status),
                        "Pickup" if o.method == "pickup" else "Delivery", ln.name, ln.code,
                        option_name(ln.choice, ln.size), ln.sell_by, ln.qty, ln.qty_ok,
                        LINE_STATES.get(ln.state, "") or "OK", f"{ln.price_cents / 100:.2f}",
                        f"{(ln.qty_ok * ln.price_cents if bo.counted(ln) else 0) / 100:.2f}",
                        "" if o.delivery_cents is None else f"{o.delivery_cents / 100:.2f}",
                        taxes, f"{o.total_cents / 100:.2f}"])
    name = f"branding-orders-{d1.isoformat()}-to-{d2.isoformat()}.csv"
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    if brand_id:
        _corp(db, user, brand_id)
        rows = notices.notices_for(db, user, bo.MODULE, brand_id=brand_id)
    else:
        loc, _role = _ctx(db, user, location_id)
        rows = notices.notices_for(db, user, bo.MODULE, location_id=loc.id)
    return [notices.notice_out(n, user) for n in rows]


class ReadIn(In):
    location_id: str = ""
    brand_id: str = ""
    ids: list[int] | None = None


@router.post("/alerts/read")
def alerts_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.brand_id:
        _corp(db, user, body.brand_id)
    else:
        _ctx(db, user, body.location_id)
    n = notices.mark_read(db, user, bo.MODULE, body.ids, brand_id=body.brand_id or None,
                          location_id=body.location_id or None)
    return {"read": n}

