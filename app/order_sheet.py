"""Digital Order Sheet rules (Phase 1 Task Management, module 6), following the Digital Order
Sheet SOP.

There is NO connection to the supplier's website (GFS or any other) and no link to a POS: the
order is counted and reviewed here, the manager places it by hand with the supplier, then types
the supplier's order number in. A supplier connection can be added later, once there is a
process for it. Invoices are uploaded (PDF or photo, kept with the order); their lines are read
from a CSV, Excel or text PDF file, or typed in. A photo cannot be read: its lines are typed in
and the invoice is flagged for review.

Who can do what:
- staff and supervisors: count the categories given to them (never see pars);
- managers: count everything, set the quantities (with a reason when changed), send the order,
  enter the supplier's order number, receive it, upload invoices, ask for product changes;
- owners and Corporate: everything a manager does, plus the product list (add, rename, remove),
  pars, the price alerts and the comparison of locations.
Orders and invoices are kept: after 3 months they are archived, never deleted.
"""
import logging
import math
import os
import re
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import notices
from .checklist import business_day, managers_of, owners_of
from .deps import is_admin, my_location_ids
from .models import (Location, LocationModule, OsInvoice, OsLine, OsOrder, OsPriceAlert, OsProduct,
                     OsSettings, User, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.order_sheet")

MODULE = "order_sheet"
ARCHIVE_DAYS = 90
INVOICE_HOURS = 48
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
SPECIALS = {"": "Regular", "special": "Special order", "drop_ship": "Drop-ship"}
CORRECTIONS = {"missing": "Missing", "short": "Short", "damaged": "Damaged", "substituted": "Substituted"}
STATUSES = {"counting": "Counting", "submitted": "Sent", "received": "Received"}
CHANNELS = {"app": "In the app", "email": "Email", "text": "Text message"}


class OsError(ValueError):
    """Something the person can fix (shown as it is)."""


# ----------------------------------------------------------------------------- who

def location_ids(db: Session, user: User) -> list[str]:
    if not role_may_use(user, MODULE) or user.role in ("accountant", "social_media", "inspector"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_admin(user):
        return "admin"
    return user.role if user.role in ROLE_NAMES else None


def manages(role: str | None) -> bool:
    """Quantities, sending, receiving and invoices."""
    return role in ("admin", "owner", "manager")


def owns(role: str | None) -> bool:
    """The product list and the price alerts: the owner or Corporate."""
    return role in ("admin", "owner")


def sees_par(role: str | None) -> bool:
    return role in ("admin", "owner", "manager")


def name_of(user: User | None) -> str:
    return (user.name or user.email) if user else ""


def text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def settings(db: Session, location_id: str) -> OsSettings:
    st = db.get(OsSettings, location_id)
    if not st:
        st = OsSettings(location_id=location_id, threshold=5.0, counters={}, tell_owner=False, special_days=14,
                        channels=["app", "email"], updated_at=utcnow())
        db.add(st)
        db.flush()
    return st


def channels(st: OsSettings) -> set:
    return set(st.channels or ["app", "email"])


def counts_category(db: Session, role: str | None, user: User, location_id: str, category: str) -> bool:
    if manages(role):
        return True
    if role not in ("staff", "supervisor"):
        return False
    return user.id in (settings(db, location_id).counters or {}).get(category or "Other", [])


def my_categories(db: Session, user: User, location_id: str) -> list[str]:
    return sorted(c for c, ids in (settings(db, location_id).counters or {}).items() if user.id in ids)


# ----------------------------------------------------------------------------- numbers

def qty(v, what: str = "quantity", blank_ok: bool = True) -> float | None:
    s = str("" if v is None else v).strip().replace(",", ".")
    if s == "":
        if blank_ok:
            return None
        raise OsError(f"Enter the {what}")
    try:
        x = float(s.replace("$", ""))
    except ValueError:
        raise OsError(f"The {what} must be a number, like 2 or 1.5")
    if x < 0 or not math.isfinite(x):
        raise OsError(f"The {what} cannot be below zero")
    if x > 1_000_000:
        raise OsError(f"The {what} is too large")
    return round(x, 2)


def show(x: float | None) -> str:
    if x is None:
        return ""
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def money(x: float | None) -> str:
    return "" if x is None else f"${x:,.2f}"


def suggested(ln: OsLine) -> float | None:
    """Par - On hand, never below 0; whole cases (rounded up), or units when the case is split."""
    if ln.on_hand is None:
        return None
    need = max(0.0, (ln.par or 0) - ln.on_hand)
    if not need:
        return 0.0
    if ln.split:
        return float(math.ceil(round(need, 6)))
    return float(math.ceil(round(need / (ln.case_size or 1), 6)))


def order_qty(ln: OsLine) -> float | None:
    """What goes on the order: the manager's quantity if they changed it, else the suggestion."""
    return ln.qty if ln.qty is not None else suggested(ln)


def unit_of(ln: OsLine) -> str:
    return ln.unit if ln.split or (ln.case_size or 1) == 1 else "case"


def shortage(ln: OsLine) -> float:
    if ln.final is None or ln.received is None:
        return 0.0
    return round(max(0.0, ln.final - ln.received), 2)


def products_of(db: Session, location_id: str, active_only: bool = True) -> list[OsProduct]:
    q = select(OsProduct).where(OsProduct.location_id == location_id)
    if active_only:
        q = q.where(OsProduct.active.is_(True))
    return list(db.scalars(q.order_by(OsProduct.category, OsProduct.sort, func.lower(OsProduct.name))))


def lines_of(db: Session, order: OsOrder) -> list[OsLine]:
    return list(db.scalars(select(OsLine).where(OsLine.order_id == order.id)
                           .order_by(OsLine.category, OsLine.sort, func.lower(OsLine.name))))


def open_order(db: Session, location_id: str) -> OsOrder | None:
    return db.scalar(select(OsOrder).where(OsOrder.location_id == location_id, OsOrder.status == "counting")
                     .order_by(OsOrder.created_at.desc()).limit(1))


def snapshot(ln: OsLine, p: OsProduct) -> None:
    ln.name, ln.category, ln.code, ln.supplier = p.name, p.category or "Other", p.code, p.supplier
    ln.unit, ln.case_size, ln.sort, ln.special = p.unit, p.case_size or 1, p.sort, p.special
    ln.last = {"day": p.last_order_day.isoformat() if p.last_order_day else "", "qty": p.last_order_qty,
               "received": p.last_received_qty, "price": p.last_price}
    if p.last_order_qty is not None and p.last_received_qty is not None and p.last_received_qty < p.last_order_qty:
        ln.short_before = round(p.last_order_qty - p.last_received_qty, 2)


def add_line(db: Session, order: OsOrder, p: OsProduct) -> OsLine:
    ln = OsLine(order_id=order.id, location_id=order.location_id, product_id=p.id, par=p.par, corrections=[],
                history=[], last={})
    snapshot(ln, p)
    db.add(ln)
    return ln


def start_order(db: Session, loc: Location, user: User) -> OsOrder:
    if open_order(db, loc.id):
        raise OsError("An order is already being counted: finish or send it first")
    products = products_of(db, loc.id)
    if not products:
        raise OsError("There are no products on the list yet")
    n = (db.scalar(select(func.max(OsOrder.number)).where(OsOrder.location_id == loc.id)) or 0) + 1
    o = OsOrder(brand_id=loc.brand_id, location_id=loc.id, number=n, status="counting",
                started_by_name=name_of(user), created_at=utcnow(), reopened=[], notes=[], alerts={})
    db.add(o)
    db.flush()
    for p in products:
        add_line(db, o, p)
    db.flush()
    return o


def add_to_open_order(db: Session, p: OsProduct) -> None:
    o = open_order(db, p.location_id)
    if o and p.active and not db.scalar(select(OsLine.id).where(OsLine.order_id == o.id,
                                                                OsLine.product_id == p.id).limit(1)):
        add_line(db, o, p)


def blocking(db: Session, order: OsOrder) -> list[str]:
    """Lines that stop the order being sent: not counted and no quantity set."""
    return [ln.name for ln in lines_of(db, order) if ln.on_hand is None and ln.qty is None]


def submit(db: Session, loc: Location, order: OsOrder, user: User) -> list[OsLine]:
    if order.status != "counting":
        raise OsError("This order has already been sent")
    missing = blocking(db, order)
    if missing:
        raise OsError("Count these first (or set a quantity): " + ", ".join(missing[:8]))
    st = settings(db, loc.id)
    now = utcnow()
    today = business_day(loc, now)
    out = []
    for ln in lines_of(db, order):
        ln.final = order_qty(ln)
        if ln.special and ln.final:
            ln.expected_day = today + timedelta(days=st.special_days or 14)
        if ln.final:
            out.append(ln)
    order.status, order.submitted_by_name, order.submitted_at = "submitted", name_of(user), now
    return out


# ----------------------------------------------------------------------------- receiving

def finish_receiving(db: Session, loc: Location, order: OsOrder, user: User) -> list[OsLine]:
    """Closes the delivery: what was not entered counts as received in full, except special and
    drop-ship items, which stay open until they arrive. Returns the short lines."""
    now = utcnow()
    short = []
    for ln in lines_of(db, order):
        if not ln.final:
            continue
        if ln.received is None and not ln.special:
            ln.received, ln.received_at = ln.final, now
        if ln.received is not None:
            p = db.get(OsProduct, ln.product_id)
            if p:
                p.last_order_day = business_day(loc, order.submitted_at or now)
                p.last_order_qty, p.last_received_qty = ln.final, ln.received
            if shortage(ln):
                short.append(ln)
    order.status, order.received_by_name, order.received_at = "received", name_of(user), now
    return short


def is_late(loc: Location, order: OsOrder) -> bool:
    return bool(order.delivery_day and order.received_at and business_day(loc, order.received_at) > order.delivery_day)


def claims(db: Session, location_id: str) -> list[OsLine]:
    """Short lines not yet credited: the claim list for the supplier."""
    rows = db.scalars(select(OsLine).join(OsOrder, OsOrder.id == OsLine.order_id)
                      .where(OsLine.location_id == location_id, OsOrder.status == "received",
                             OsLine.received.is_not(None), OsLine.final.is_not(None),
                             OsLine.received < OsLine.final)
                      .order_by(OsOrder.created_at.desc()))
    return [ln for ln in rows if not any(c.get("type") == "credited" for c in ln.corrections or [])]


# ----------------------------------------------------------------------------- invoices

def match_invoice(db: Session, loc: Location, inv: OsInvoice, user: User) -> list[OsPriceAlert]:
    """Compares the invoice lines with the order (by item code, else by name), records the
    exceptions and the new prices, and makes price alerts above the threshold."""
    st = settings(db, loc.id)
    order = db.get(OsOrder, inv.order_id) if inv.order_id else None
    lines = lines_of(db, order) if order else []
    by_code = {ln.code.lower(): ln for ln in lines if ln.code}
    by_name = {ln.name.lower(): ln for ln in lines}
    seen = set()
    exc = []
    alerts = []
    today = business_day(loc, utcnow())
    for x in inv.lines or []:
        ln = by_code.get(str(x.get("code") or "").lower()) or by_name.get(str(x.get("name") or "").lower())
        p = db.get(OsProduct, ln.product_id) if ln else db.scalar(
            select(OsProduct).where(OsProduct.location_id == loc.id, OsProduct.code != "",
                                    func.lower(OsProduct.code) == str(x.get("code") or "").lower()).limit(1))
        x["matched"] = bool(ln)
        if not ln:
            if order:
                exc.append({"type": "not_ordered", "name": x.get("name") or x.get("code"),
                            "text": f"{x.get('name') or x.get('code')}: on the invoice, not on the order"})
        else:
            seen.add(ln.id)
            got = ln.received if ln.received is not None else ln.final
            if x.get("qty") is not None and got is not None and abs(float(x["qty"]) - got) > 0.001:
                exc.append({"type": "qty", "name": ln.name,
                            "text": f"{ln.name}: invoice says {show(x['qty'])}, "
                                    f"{'received' if ln.received is not None else 'ordered'} {show(got)}"})
        price = x.get("price")
        if p and price is not None:
            old = p.last_price
            if old and price != old:
                pct = round(100 * (price - old) / old, 1)
                if abs(pct) >= (st.threshold or 5):
                    usual = p.last_order_qty or (ln.final if ln else None)
                    a = OsPriceAlert(location_id=loc.id, product_id=p.id, invoice_id=inv.id, name=p.name, code=p.code,
                                     old=old, new=price, pct=pct, at=utcnow(), state="open",
                                     impact=round((price - old) * usual, 2) if usual else None)
                    db.add(a)
                    alerts.append(a)
            p.prev_price, p.last_price, p.price_day = old, price, inv.day or today
    for ln in lines:
        if ln.final and ln.id not in seen:
            exc.append({"type": "not_invoiced", "name": ln.name, "text": f"{ln.name}: ordered, not on the invoice"})
    inv.exceptions, inv.status, inv.matched_at = exc, "matched", utcnow()
    inv.lines = list(inv.lines or [])
    return alerts


# ----------------------------------------------------------------------------- alerts

def link(location_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("order-sheet", location_id, page, item) if x)


def tell(db: Session, loc: Location, users: list, kind: str, message: str, link_to: str = "",
         key: str | None = None, skip: str | None = None) -> None:
    ch = channels(settings(db, loc.id))
    notices.notify(db, MODULE, loc.brand_id, loc.id, users, kind, message, link=link_to, key=key,
                   email="email" in ch, text="text" in ch, subject=f"Order Sheet: {message[:80]}", skip=skip)


def tell_owners(db: Session, loc: Location, kind: str, message: str, link_to: str = "", key: str | None = None) -> None:
    """The owners of the location and Corporate."""
    tell(db, loc, owners_of(db, loc.id), kind, message, link_to, key)
    notices.notify_corporate(db, MODULE, loc.brand_id, loc.id, kind, message, link=link_to,
                             key=f"{key}:corp" if key else None)


def sweep(db: Session, now: datetime | None = None) -> None:
    """Invoices not uploaded within 48 hours of delivery, and special orders still not received
    two weeks on."""
    now = now or utcnow()
    for (lid,) in db.execute(select(LocationModule.location_id).where(LocationModule.module == MODULE,
                                                                      LocationModule.enabled.is_(True))):
        loc = db.get(Location, lid)
        if not loc or loc.archived:
            continue
        try:
            st = settings(db, loc.id)
            for o in db.scalars(select(OsOrder).where(OsOrder.location_id == loc.id, OsOrder.status == "received",
                                                      OsOrder.archived.is_(False),
                                                      OsOrder.received_at <= now - timedelta(hours=INVOICE_HOURS))):
                has = db.scalar(select(OsInvoice.id).where(OsInvoice.order_id == o.id,
                                                           OsInvoice.status == "matched").limit(1))
                if not has and not (o.alerts or {}).get("invoice"):
                    tell(db, loc, managers_of(db, loc.id), "invoice_missing",
                         f"Order #{o.number}: the invoice has not been uploaded and checked 48 hours after delivery",
                         link(loc.id, "order", o.id), key=f"os:inv:{o.id}")
                    o.alerts = {**(o.alerts or {}), "invoice": now.isoformat()}
            today = business_day(loc, now)
            for ln in db.scalars(select(OsLine).join(OsOrder, OsOrder.id == OsLine.order_id).where(
                    OsLine.location_id == loc.id, OsLine.special != "", OsLine.received.is_(None),
                    OsLine.expected_day.is_not(None), OsLine.expected_day <= today, OsOrder.archived.is_(False))):
                o = db.get(OsOrder, ln.order_id)
                tell(db, loc, managers_of(db, loc.id) + owners_of(db, loc.id), "special_late",
                     f"{ln.name} ({SPECIALS.get(ln.special, 'special order')}, order #{o.number}) has not been received "
                     f"{st.special_days} days after it was ordered", link(loc.id, "order", o.id), key=f"os:sp:{ln.id}")
            db.commit()
        except Exception:  # noqa: BLE001 (one location's problem must not stop the others)
            db.rollback()
            log.exception("Order Sheet sweep failed for %s", lid)
    notices.deliver(db)


def archive(db: Session, now: datetime | None = None) -> int:
    """After 3 months, received orders and their invoices are archived (kept, not deleted)."""
    now = now or utcnow()
    cut = now - timedelta(days=ARCHIVE_DAYS)
    n = 0
    for o in db.scalars(select(OsOrder).where(OsOrder.archived.is_(False), OsOrder.status == "received",
                                              OsOrder.created_at < cut)):
        o.archived = True
        n += 1
    for inv in db.scalars(select(OsInvoice).where(OsInvoice.archived.is_(False), OsInvoice.created_at < cut)):
        inv.archived = True
    notices.purge(db, MODULE, ARCHIVE_DAYS)
    db.commit()
    return n


_last = {"sweep": 0.0, "archive": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    if os.getenv("OS_AUTO_SWEEP", "1") == "0":
        return
    t = _time.monotonic()
    if t - _last["sweep"] < 300:
        return
    _last["sweep"] = t
    from .db import SessionLocal
    try:
        with SessionLocal() as db:
            sweep(db, now)
            if t - _last["archive"] > 3600:
                _last["archive"] = t
                archive(db, now)
    except Exception:  # noqa: BLE001
        log.exception("Order Sheet sweep failed")


def day_of(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise OsError("Dates are like 2026-05-31")
