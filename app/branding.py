"""Branding and Corporate Supply Orders rules (Phase 1 Task Management), following SOP -
Branding and Corporate Supply Orders Module.

Who can do what at a location where the module is on:
- staff and supervisors: order only when the manager lets them, and see their own orders;
- managers: order for their location, see its orders, confirm receipt, report a problem, ask
  Corporate to cancel; choose which staff may order, keep size lists and repeat orders;
- owners: everything a manager does at their locations, plus the spending report, and they can
  ask to be copied on every status change;
- admins (Corporate): the catalog, prices, stock, budgets, taxes, the order emails and the
  starter kit; approve, change or reject orders, set the delivery price, update the status,
  answer cancellation requests and problems; reports and exports.
Accountants have no access. One location never sees another location's orders.

Money is kept in cents. Prices and taxes are copied into an order when it is submitted, so a
later price change does not touch it (SOP 12). Orders are kept for 7 years (SOP 17).
"""
import calendar
import logging
import os
import time as _time
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import notices
from .checklist import local_now
from . import corporate as corp
from .deps import is_admin, my_location_ids
from .models import (Brand, BoBudget, BoFile, BoItem, BoLine, BoLocation, BoOrder, BoPrefs,
                     BoRecurring, BoSettings, Location, LocationModule, User, UserLocation, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.branding")

MODULE = "branding_orders"
KEEP_DAYS = 7 * 366          # orders and their records: 7 years
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_LINES = 200
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
LEADERS = ("admin", "owner", "manager")
CATEGORIES = {"packaging": "Packaging", "equipment": "Equipment", "gift_cards": "Gift cards",
              "uniforms": "Uniforms", "printed": "Printed marketing", "other": "Other"}
STOCK = {"in_stock": "In stock", "low": "Low stock", "out": "Out of stock",
         "made_to_order": "Made to order"}
STATUSES = {"submitted": "Submitted", "changed": "Changed by Corporate", "approved": "Approved",
            "preparing": "Preparing", "ready": "Ready for pickup", "shipped": "Shipped",
            "out": "Out for delivery", "delivered": "Delivered", "closed": "Closed",
            "backordered": "Backordered", "rejected": "Rejected", "cancelled": "Cancelled"}
DONE = ("closed", "rejected", "cancelled")
LINE_STATES = {"ok": "", "backordered": "Backordered", "out": "Out of stock",
               "cancelled": "Cancelled"}
PART_STEPS = {"pickup": ["ready", "delivered"], "delivery": ["shipped", "out", "delivered"]}
PROBLEMS = {"missing": "Missing", "wrong": "Wrong item", "damaged": "Damaged",
            "return": "Return"}
PERIODS = {"month": "Month", "quarter": "Quarter", "year": "Year"}
SIZES = ["XS", "S", "M", "L", "XL", "2XL", "3XL"]
# GST/HST and PST by province, as of 2026. Corporate checks and changes them under Settings.
DEFAULT_TAXES = {
    "AB": [("GST", "5")], "NT": [("GST", "5")], "NU": [("GST", "5")], "YT": [("GST", "5")],
    "BC": [("GST", "5"), ("PST", "7")], "MB": [("GST", "5"), ("PST", "7")],
    "SK": [("GST", "5"), ("PST", "6")], "QC": [("GST", "5"), ("QST", "9.975")],
    "ON": [("HST", "13")], "NS": [("HST", "14")], "NB": [("HST", "15")],
    "NL": [("HST", "15")], "PE": [("HST", "15")]}


def default_taxes() -> dict:
    # PST is not charged on the delivery price; GST, HST and QST are.
    return {p: [{"name": n, "rate": r, "on_delivery": n != "PST"} for n, r in rows]
            for p, rows in DEFAULT_TAXES.items()}


# ----------------------------------------------------------------------------- who

def is_corp(user: User) -> bool:
    """Corporate here: an admin, or a Corporate team member given Full in the Corporate Panel."""
    return is_admin(user) or corp.module_role(user, MODULE) == "admin"


def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on."""
    if corp.module_role(user, MODULE) == "admin":
        return [i for i in corp.member_locations(db, user) if is_on(db, i, MODULE)]
    if not role_may_use(user, MODULE) or user.role in ("accountant", "corporate"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_corp(user):
        return "admin"
    return user.role if user.role in ROLE_NAMES else None


def manages(role: str | None) -> bool:
    return role in LEADERS


def loc_setup(db: Session, location_id: str, create: bool = False) -> BoLocation | None:
    s = db.get(BoLocation, location_id)
    if not s and create:
        s = BoLocation(location_id=location_id, staff_ids=[], size_lists=[])
        db.add(s)
    return s


def can_order(db: Session, user: User, role: str | None, location_id: str) -> bool:
    """Managers and owners, and the staff the manager lets order (SOP 3). Corporate manages
    the orders; it does not place them."""
    if role in ("owner", "manager"):
        return True
    if role in ("staff", "supervisor"):
        s = loc_setup(db, location_id)
        return bool(s and user.id in (s.staff_ids or []))
    return False


def sees_all_orders(role: str | None) -> bool:
    return role in LEADERS


def people_at(db: Session, location_id: str, roles: tuple | None = None) -> list[User]:
    q = (select(User).join(UserLocation, UserLocation.user_id == User.id)
         .where(UserLocation.location_id == location_id, User.active.is_(True),
                User.role != "accountant").order_by(User.name))
    if roles:
        q = q.where(User.role.in_(list(roles)))
    return list(db.scalars(q))


def prefs(db: Session, user_id: str) -> BoPrefs:
    p = db.get(BoPrefs, user_id)
    if not p:
        p = BoPrefs(user_id=user_id, favourites=[], copy_me=False)
        db.add(p)
        db.flush()
    return p


def people_to_tell(db: Session, order: BoOrder) -> list[User]:
    """Status changes go to the person who placed the order; the location's managers when staff
    placed it (they confirm receipt); and owners who asked to be copied (SOP 8)."""
    out = []
    placer = db.get(User, order.placed_by) if order.placed_by else None
    if placer and placer.active:
        out.append(placer)
    if not placer or placer.role not in ("manager", "owner"):
        out += people_at(db, order.location_id, ("manager",)) or people_at(db, order.location_id, ("owner",))
    for o in people_at(db, order.location_id, ("owner",)):
        p = db.get(BoPrefs, o.id)
        if p and p.copy_me:
            out.append(o)
    return out


# ----------------------------------------------------------------------------- settings

def settings(db: Session, brand_id: str) -> BoSettings:
    st = db.get(BoSettings, brand_id)
    if not st:
        st = BoSettings(brand_id=brand_id, emails=[], pickup_address="", taxes=default_taxes(),
                        confirm_days=3, starter_kit=[], next_number=1)
        db.add(st)
        db.flush()
    return st


def taxes_for(st: BoSettings, province: str) -> list[dict]:
    rows = (st.taxes or {}).get((province or "AB").upper())
    if rows is None:
        rows = default_taxes().get((province or "AB").upper(), [])
    return [{"name": r["name"], "rate": str(r["rate"]), "on_delivery": bool(r.get("on_delivery"))}
            for r in rows]


def prefix(db: Session, brand_id: str) -> str:
    b = db.get(Brand, brand_id)
    words = [w for w in (b.name if b else "").replace("-", " ").split() if w[:1].isalnum()]
    p = "".join(w[0] for w in words).upper()[:4]
    return p or "ORD"


def next_number(db: Session, brand_id: str) -> str:
    settings(db, brand_id)
    n = db.execute(update(BoSettings).where(BoSettings.brand_id == brand_id)
                   .values(next_number=BoSettings.next_number + 1)
                   .returning(BoSettings.next_number)).scalar_one() - 1
    return f"{prefix(db, brand_id)}-{n:05d}"


# ----------------------------------------------------------------------------- money

def money(cents: int | None) -> str:
    if cents is None:
        return ""
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def _round(x: Decimal) -> int:
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def counted(line: BoLine) -> bool:
    return line.state in ("ok", "backordered")


def compute(order: BoOrder, lines: list[BoLine]) -> None:
    """Item totals, the delivery price, GST and PST, and the total (SOP 12)."""
    sub = sum(ln.qty_ok * ln.price_cents for ln in lines if counted(ln))
    delivery = (order.delivery_cents or 0) if order.method == "delivery" else 0
    out = []
    for t in order.taxes or []:
        base = sub + (delivery if t.get("on_delivery") else 0)
        out.append({"name": t["name"], "rate": str(t["rate"]),
                    "cents": _round(Decimal(base) * Decimal(str(t["rate"])) / 100)})
    order.subtotal_cents = sub
    order.tax_lines = out
    order.total_cents = sub + delivery + sum(t["cents"] for t in out)


# ----------------------------------------------------------------------------- stock

def stock_key(choice: str = "", size: str = "") -> str:
    return f"{choice or ''}|{size or ''}"


def stock_state(item: BoItem, choice: str = "", size: str = "") -> str:
    """In stock, low stock, out of stock or made to order (SOP 5). When Corporate counts
    stock, it follows the count; otherwise the status Corporate sets."""
    if item.stock_mode != "count":
        return item.stock_status or "in_stock"
    n = (item.stock or {}).get(stock_key(choice, size), 0)
    if n <= 0:
        return "out"
    return "low" if n <= (item.low_at or 0) else "in_stock"


def item_keys(item: BoItem) -> list[tuple[str, str]]:
    return [(c, s) for c in (item.choices or [""]) for s in (item.sizes or [""])]


def overall_stock(item: BoItem) -> str:
    if item.stock_mode != "count":
        return item.stock_status or "in_stock"
    states = {stock_state(item, c, s) for c, s in item_keys(item)}
    if states == {"out"}:
        return "out"
    return "low" if states & {"low", "out"} else "in_stock"


def option_name(choice: str, size: str) -> str:
    return " · ".join(x for x in (choice, size) if x)


def change_stock(db: Session, item: BoItem, key: str, delta: int, why: str) -> None:
    """Add to or take from the count; Corporate is told when it gets low or runs out."""
    if item.stock_mode != "count":
        return
    stock = dict(item.stock or {})
    before = stock.get(key, 0)
    after = max(0, before + delta)
    stock[key] = after
    item.stock = stock
    low = item.low_at or 0
    choice, size = (key.split("|", 1) + [""])[:2]
    what = item.name + (f" ({option_name(choice, size)})" if option_name(choice, size) else "")
    if after <= 0 < before:
        state = "out"
    elif after <= low < before:
        state = "low"
    else:
        return
    st = settings(db, item.brand_id)
    msg = (f"{what} is out of stock" if state == "out" else f"{what} is low: {after} left") + \
        f" ({why})."
    notices.notify_corporate(db, MODULE, item.brand_id, None, "stock", msg,
                             link=f"branding-orders/c/{item.brand_id}/stock",
                             email_to=st.emails, subject=f"Branding Orders: {msg}", body=msg)


# ----------------------------------------------------------------------------- orders

def add_step(order: BoOrder, status: str, user: User | None, note: str = "",
             when: datetime | None = None) -> None:
    order.timeline = list(order.timeline or []) + [{
        "status": status, "at": (when or utcnow()).isoformat(),
        "by": (user.name or user.email) if user else "", "note": note[:1000]}]


def remaining(order: BoOrder, lines: list[BoLine]) -> dict[str, int]:
    """What is still to come for each line, after the parts sent so far (SOP 11)."""
    sent: dict[str, int] = {}
    for p in order.parts or []:
        for lid, q in (p.get("lines") or {}).items():
            sent[lid] = sent.get(lid, 0) + int(q)
    return {ln.id: max(0, ln.qty_ok - sent.get(ln.id, 0)) for ln in lines if counted(ln)}


def sent_qty(order: BoOrder, line_id: str) -> int:
    return sum(int((p.get("lines") or {}).get(line_id, 0)) for p in order.parts or [])


RANK = {"ready": 1, "shipped": 1, "out": 2, "delivered": 3}


def derive(order: BoOrder, lines: list[BoLine], user: User | None = None) -> None:
    """The order's status once parts are on their way: the part furthest behind, Backordered
    while the rest waits, and Closed once everything has come and receipt is confirmed."""
    if order.status in ("submitted", "changed") + DONE or not order.parts:
        return
    left = remaining(order, lines)
    rest = sum(left.values())
    parts = order.parts
    proofing = all(ln.fields and ln.proof_state != "approved" for ln in lines if left.get(ln.id))
    if rest == 0 and all(p.get("received_at") for p in parts):
        new = "closed"
    elif rest > 0 and all(p["status"] == "delivered" for p in parts):
        # What is left is not available yet (SOP: Backordered), unless it is only custom flyers
        # waiting for their proof to be approved, which are still being prepared.
        new = "preparing" if proofing else "backordered"
    else:
        new = min(parts, key=lambda p: RANK.get(p["status"], 0))["status"]
    if new != order.status:
        order.status = new
        if new == "closed":
            order.closed_at = utcnow()
            add_step(order, "closed", user, "Everything arrived and receipt was confirmed")
        elif new == "backordered":
            add_step(order, "backordered", None, "The rest of the order is still to come")
        elif new == "preparing" and rest:
            add_step(order, "preparing", None, "The rest of the order is still to come")


def order_lines(db: Session, order_id: str) -> list[BoLine]:
    return list(db.scalars(select(BoLine).where(BoLine.order_id == order_id)
                           .order_by(BoLine.sort, BoLine.id)))


class OrderError(ValueError):
    """A problem with an order that the person can fix (shown as it is)."""


def clean_lines(db: Session, brand_id: str, rows: list[dict], keep_prices: dict | None = None) -> list[BoLine]:
    """Check what was ordered against the catalog (SOP 5 and 6) and price it. keep_prices:
    item id -> price already on the order (an edit keeps the price it was submitted with)."""
    if not rows:
        raise OrderError("Add at least one item")
    if len(rows) > MAX_LINES:
        raise OrderError(f"An order can have up to {MAX_LINES} lines")
    merged: dict[tuple, dict] = {}
    for r in rows:
        item = db.get(BoItem, str(r.get("item_id") or ""))
        if not item or item.brand_id != brand_id or not item.active:
            raise OrderError("An item is no longer in the catalog. Remove it and try again")
        choice = str(r.get("choice") or "").strip()
        size = str(r.get("size") or "").strip()
        if item.choices and choice not in item.choices:
            raise OrderError(f"Choose the {(item.choice_label or 'option').lower()} for {item.name}")
        if not item.choices:
            choice = ""
        if item.sizes and size not in item.sizes:
            raise OrderError(f"Choose a size for {item.name}")
        if not item.sizes:
            size = ""
        try:
            qty = int(r.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        if qty <= 0:
            continue
        if qty > 100000:
            raise OrderError(f"The quantity of {item.name} is too large")
        fields = {}
        for f in item.fields or []:
            v = str((r.get("fields") or {}).get(f) or "").strip()[:500]
            if not v:
                raise OrderError(f"Fill in {f} for {item.name}")
            fields[f] = v
        key = (item.id, choice, size, tuple(sorted(fields.items())))
        if key in merged:
            merged[key]["qty"] += qty
        else:
            merged[key] = {"item": item, "choice": choice, "size": size, "qty": qty,
                           "fields": fields}
    if not merged:
        raise OrderError("Enter a quantity for at least one item")
    per_item: dict[str, int] = {}
    for m in merged.values():
        per_item[m["item"].id] = per_item.get(m["item"].id, 0) + m["qty"]
    for item_id, total in per_item.items():
        item = db.get(BoItem, item_id)
        if item.min_qty and total < item.min_qty:
            raise OrderError(f"{item.name}: the smallest order is {item.min_qty} ({item.sell_by})")
        if item.max_qty and total > item.max_qty:
            raise OrderError(f"{item.name}: the largest order is {item.max_qty} ({item.sell_by})")
    out = []
    for i, m in enumerate(merged.values()):
        item = m["item"]
        price = (keep_prices or {}).get(item.id, item.price_cents)
        out.append(BoLine(item_id=item.id, category=item.category, name=item.name, code=item.code,
                          sell_by=item.sell_by, pack_size=item.pack_size or 1,
                          choice=m["choice"], size=m["size"], qty=m["qty"], qty_ok=m["qty"],
                          state="ok", price_cents=price, fields=m["fields"], proof_state="",
                          sort=i))
    return out


def warnings_for(db: Session, lines: list[BoLine]) -> list[str]:
    """Items that are out of stock or low: the location can still order and accept a backorder
    (SOP 15)."""
    out = []
    for ln in lines:
        item = db.get(BoItem, ln.item_id) if ln.item_id else None
        if not item:
            continue
        s = stock_state(item, ln.choice, ln.size)
        what = ln.name + (f" ({option_name(ln.choice, ln.size)})" if option_name(ln.choice, ln.size) else "")
        if s == "out":
            out.append(f"{what} is out of stock: Corporate may put it on backorder.")
        elif s == "low" and item.stock_mode == "count":
            have = (item.stock or {}).get(stock_key(ln.choice, ln.size), 0)
            if ln.qty > have:
                out.append(f"{what}: only {have} left; the rest may be backordered.")
    return out


def period_range(period: str, day: date) -> tuple[date, date]:
    if period == "year":
        return date(day.year, 1, 1), date(day.year, 12, 31)
    if period == "quarter":
        q0 = 3 * ((day.month - 1) // 3) + 1
        end_m = q0 + 2
        return date(day.year, q0, 1), date(day.year, end_m, calendar.monthrange(day.year, end_m)[1])
    return date(day.year, day.month, 1), date(day.year, day.month,
                                             calendar.monthrange(day.year, day.month)[1])


def spent(db: Session, brand_id: str, location_id: str | None, category: str, start: date,
          end: date, loc_zone_of: Location, exclude: str | None = None) -> int:
    """Items ordered (before delivery and tax) in the period, by orders not rejected or cancelled."""
    q = (select(func.coalesce(func.sum(BoLine.qty_ok * BoLine.price_cents), 0))
         .join(BoOrder, BoOrder.id == BoLine.order_id)
         .where(BoOrder.brand_id == brand_id, BoOrder.status.notin_(("rejected", "cancelled")),
                BoLine.state.in_(("ok", "backordered")),
                BoOrder.placed_at >= datetime.combine(start, datetime.min.time()) - timedelta(days=1),
                BoOrder.placed_at < datetime.combine(end, datetime.min.time()) + timedelta(days=2)))
    if location_id:
        q = q.where(BoOrder.location_id == location_id)
    if category:
        q = q.where(BoLine.category == category)
    if exclude:
        q = q.where(BoOrder.id != exclude)
    return int(db.scalar(q) or 0)


def budget_warnings(db: Session, loc: Location, lines: list[BoLine], exclude: str | None = None,
                    now: datetime | None = None) -> list[str]:
    """Spending limits Corporate set for this location (or every location), for a category or
    all of them (SOP 16). An order over the limit can still be sent; Corporate sees it."""
    today = local_now(loc, now).date()
    out = []
    rows = db.scalars(select(BoBudget).where(
        BoBudget.brand_id == loc.brand_id,
        (BoBudget.location_id == loc.id) | BoBudget.location_id.is_(None)))
    for b in rows:
        mine = sum(ln.qty_ok * ln.price_cents for ln in lines
                   if counted(ln) and (not b.category or ln.category == b.category))
        if not mine:
            continue
        start, end = period_range(b.period, today)
        before = spent(db, loc.brand_id, loc.id, b.category, start, end, loc, exclude)
        if before + mine > b.amount_cents:
            what = CATEGORIES.get(b.category, "") or "all items"
            out.append(f"Over the {PERIODS.get(b.period, '').lower()}ly limit for {what}: "
                       f"{money(b.amount_cents)} (already {money(before)}, this order "
                       f"{money(mine)}).")
    return out


def default_address(loc: Location) -> str:
    return ", ".join(x for x in (loc.address, loc.city, f"{loc.province} {loc.postal_code}".strip()) if x)


def place(db: Session, loc: Location, user: User | None, rows: list[dict], *, method: str,
          address: str = "", needed_by: date | None = None, notes: str = "", kind: str = "order",
          over_budget_ok: bool = False, recurring_id: str | None = None,
          placed_by_name: str = "", now: datetime | None = None) -> tuple[BoOrder, list[BoLine]]:
    """Submit an order (SOP 7): it gets its number and the status Submitted; Corporate and the
    person who placed it are told by email (SOP 8)."""
    now = now or utcnow()
    if method not in ("pickup", "delivery"):
        raise OrderError("Choose Pickup from head office or Delivery")
    if needed_by and needed_by < local_now(loc, now).date():
        raise OrderError("The needed-by date has passed")
    lines = clean_lines(db, loc.brand_id, rows)
    over = budget_warnings(db, loc, lines, now=now)
    if over and not over_budget_ok:
        raise OrderError("This order is over a spending limit Corporate set: " + " ".join(over)
                         + " Tick “Send it anyway” to send it for Corporate's approval.")
    st = settings(db, loc.brand_id)
    order = BoOrder(brand_id=loc.brand_id, location_id=loc.id, number=next_number(db, loc.brand_id),
                    status="submitted", kind=kind, placed_by=user.id if user else None,
                    placed_by_name=placed_by_name or ((user.name or user.email) if user else ""),
                    placed_at=now, method=method,
                    address=(address.strip()[:500] or default_address(loc)) if method == "delivery" else "",
                    needed_by=needed_by, notes=(notes or "").strip()[:2000],
                    province=(loc.province or "AB").upper(), taxes=taxes_for(st, loc.province),
                    delivery_cents=0 if method == "pickup" else None,
                    over_budget=" ".join(over), timeline=[], parts=[], problems=[], messages=[],
                    recurring_id=recurring_id, updated_at=now)
    db.add(order)
    db.flush()
    for ln in lines:
        ln.order_id = order.id
        db.add(ln)
    compute(order, lines)
    add_step(order, "submitted", user, "Repeat order" if kind == "repeat" else "", when=now)
    tell_submitted(db, order, lines, loc, user)
    return order, lines


def order_text(db: Session, order: BoOrder, lines: list[BoLine], loc: Location) -> str:
    """Everything Corporate needs, for the email (SOP 8)."""
    st = settings(db, order.brand_id)
    rows = []
    for ln in lines:
        opt = option_name(ln.choice, ln.size)
        extra = "".join(f"\n      {k}: {v}" for k, v in (ln.fields or {}).items())
        rows.append(f"  - {ln.qty} x {ln.name}{f' ({opt})' if opt else ''}"
                    f"{f' [{ln.code}]' if ln.code else ''}, {ln.sell_by}, "
                    f"{money(ln.price_cents)} each = {money(ln.qty * ln.price_cents)}{extra}")
    taxes = "\n".join(f"{t['name']} ({t['rate']}%): {money(t['cents'])}" for t in order.tax_lines or [])
    how = (f"Pickup from head office{f' ({st.pickup_address})' if st.pickup_address else ''}"
           if order.method == "pickup" else f"Delivery to {order.address}")
    delivery = ("" if order.method == "pickup" else
                f"Delivery price: {money(order.delivery_cents) if order.delivery_cents is not None else 'to be set by Corporate'}\n")
    return (f"Order {order.number}\nLocation: {loc.name} ({loc.city})\n"
            f"Ordered by: {order.placed_by_name}\nWhen: {order.placed_at:%Y-%m-%d %H:%M} UTC\n"
            f"{how}\nNeeded by: {order.needed_by.isoformat() if order.needed_by else 'not given'}\n"
            f"Notes: {order.notes or 'none'}\n\nItems:\n" + "\n".join(rows) +
            f"\n\nItems total: {money(order.subtotal_cents)}\n{delivery}{taxes}\n"
            f"Total: {money(order.total_cents)}"
            + (f"\n\nNOTE: {order.over_budget}" if order.over_budget else ""))


def link_for(order: BoOrder, corporate: bool = False) -> str:
    if corporate:
        return f"branding-orders/c/{order.brand_id}/order/{order.id}"
    return f"branding-orders/{order.location_id}/order/{order.id}"


def tell_submitted(db: Session, order: BoOrder, lines: list[BoLine], loc: Location,
                   user: User | None) -> None:
    st = settings(db, order.brand_id)
    body = order_text(db, order, lines, loc)
    who = order.placed_by_name or "a repeat order"
    notices.notify_corporate(
        db, MODULE, order.brand_id, loc.id, "new",
        f"New order {order.number} from {loc.name} ({who}): {money(order.total_cents)}",
        link=link_for(order, True), key=f"bo-new:{order.id}", email_to=st.emails,
        subject=f"New order {order.number} from {loc.name}", body=body)
    people = [user] if user else people_to_tell(db, order)
    sent = notices.notify(db, MODULE, order.brand_id, loc.id, people, "submitted",
                          f"Order {order.number} was sent to Corporate for approval.",
                          link=link_for(order), key=f"bo-sub:{order.id}", email=True,
                          subject=f"Order {order.number} sent to Corporate", body=body)
    told = {(u.email or "").lower() for u in people if u}
    if loc.contact_email and loc.contact_email.lower() not in told:
        notices.email_addresses(db, MODULE, order.brand_id, loc.id, [loc.contact_email],
                                "submitted", f"Order {order.number} sent to Corporate", body,
                                key=f"bo-loc:{order.id}")
    return sent


def tell_location(db: Session, order: BoOrder, kind: str, message: str, *, key: str | None = None,
                  skip: str | None = None, email: bool = True) -> None:
    notices.notify(db, MODULE, order.brand_id, order.location_id, people_to_tell(db, order), kind,
                   message, link=link_for(order), key=key, email=email, skip=skip,
                   subject=message[:150], body=message)


def tell_corporate(db: Session, order: BoOrder, kind: str, message: str, *, key: str | None = None,
                   email: bool = True, body: str = "") -> None:
    st = settings(db, order.brand_id)
    notices.notify_corporate(db, MODULE, order.brand_id, order.location_id, kind, message,
                             link=link_for(order, True), key=key,
                             email_to=st.emails if email else None, subject=message[:150],
                             body=body or message)


# ----------------------------------------------------------------------------- repeat orders

def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _run_recurring(db: Session, r: BoRecurring, now: datetime) -> None:
    loc = db.get(Location, r.location_id)
    if not loc or loc.archived or not is_on(db, loc.id, MODULE):
        return
    today = local_now(loc, now).date()
    if r.next_date > today:
        return
    user = db.get(User, r.created_by) if r.created_by else None
    role = None
    if user and user.active:
        role = "admin" if is_admin(user) else (user.role if user.role in ROLE_NAMES else None)
        here = db.scalar(select(UserLocation.user_id).where(UserLocation.user_id == user.id,
                                                            UserLocation.location_id == loc.id))
        if not here:
            role = None
    if not role or not can_order(db, user, role, loc.id):
        r.active = False
        r.paused_reason = "The person who set it up can no longer order for this location."
        notices.notify(db, MODULE, loc.brand_id, loc.id, people_at(db, loc.id, ("manager", "owner")),
                       "repeat", f"Repeat order “{r.name}” at {loc.name} was paused: "
                       f"{r.paused_reason} Open it to start it again.",
                       link=f"branding-orders/{loc.id}/repeat", key=f"bo-rpause:{r.id}:{today}")
        return
    rows = [x for x in r.lines or []
            if (it := db.get(BoItem, x.get("item_id") or "")) and it.active]
    r.next_date = add_months(r.next_date, r.every_months or 3)
    while r.next_date <= today:
        r.next_date = add_months(r.next_date, r.every_months or 3)
    try:
        order, _ = place(db, loc, user, rows, method=r.method, address=r.address, notes=r.notes,
                         kind="repeat", over_budget_ok=True, recurring_id=r.id, now=now)
    except OrderError as e:
        notices.notify(db, MODULE, loc.brand_id, loc.id, [user], "repeat",
                       f"Repeat order “{r.name}” could not be placed: {e}",
                       link=f"branding-orders/{loc.id}/repeat", key=f"bo-rfail:{r.id}:{today}")
        return
    r.last_order_id = order.id


# ----------------------------------------------------------------------------- sweep

def _unconfirmed(db: Session, now: datetime) -> None:
    """Delivered but not confirmed after a set number of days: the manager is told (SOP 14)."""
    rows = db.scalars(select(BoOrder).where(BoOrder.status.in_(("delivered", "backordered", "preparing",
                                                                 "out", "shipped", "ready"))))
    for o in rows:
        days = settings(db, o.brand_id).confirm_days or 3
        for p in o.parts or []:
            if p.get("received_at") or p["status"] != "delivered":
                continue
            at = next((t["at"] for t in reversed(p.get("timeline") or []) if t["status"] == "delivered"), None)
            if at and datetime.fromisoformat(at) <= now - timedelta(days=days):
                part = f" (part {p['n']})" if len(o.parts) > 1 else ""
                tell_location(db, o, "confirm",
                              f"Order {o.number}{part} was delivered {days} or more days ago. "
                              "Please confirm receipt or report a problem.",
                              key=f"bo-unconf:{o.id}:{p['n']}")


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    on = {r for r, in db.execute(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))).all()}
    if on:
        for r in list(db.scalars(select(BoRecurring).where(BoRecurring.active.is_(True),
                                                             BoRecurring.location_id.in_(on)))):
            try:
                _run_recurring(db, r, now)
                db.commit()
            except Exception:  # noqa: BLE001 (one bad repeat order must not stop the others)
                db.rollback()
                log.exception("Repeat order %s failed", r.id)
        try:
            _unconfirmed(db, now)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("Unconfirmed-delivery check failed")
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """Orders and their records are kept for 7 years (SOP 17)."""
    now = now or utcnow()
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = list(db.scalars(select(BoOrder.id).where(BoOrder.placed_at < cutoff,
                                                   BoOrder.status.in_(DONE)).limit(2000)))
    if old:
        db.execute(delete(BoLine).where(BoLine.order_id.in_(old)))
        db.execute(delete(BoFile).where(BoFile.order_id.in_(old)))
        db.execute(delete(BoOrder).where(BoOrder.id.in_(old)))
    # uploads never attached to an order or item
    used = set(db.scalars(select(BoItem.photo_id).where(BoItem.photo_id.is_not(None))))
    for f in db.scalars(select(BoFile).where(BoFile.order_id.is_(None),
                                             BoFile.created_at < now - timedelta(days=2))):
        if f.id not in used:
            db.delete(f)
    notices.purge(db, MODULE, 366)
    db.commit()
    return len(old)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("BO_AUTO_SWEEP", "1") == "0":
        return
    t = _time.monotonic()
    if t - _last["sweep"] < 60:
        return
    _last["sweep"] = t
    from .db import SessionLocal
    try:
        with SessionLocal() as db:
            sweep(db, now)
            if t - _last["purge"] > 3600:
                _last["purge"] = t
                purge(db, now)
    except Exception:  # noqa: BLE001 (a sweep problem must never stop the request)
        log.exception("Branding Orders sweep failed")
