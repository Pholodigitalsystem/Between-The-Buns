"""Cash Out rules, following the Between the Buns SOP - Cash Out Module (sections 1 to 20):
the sums, each location's set-up, the alerts, the wastage pick list and manager corrections."""
import logging
import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import CASH_VARIANCE_ALERT

log = logging.getLogger("app.cash")
MODULE = "cash_out"

# Every cash out, purchase, wastage entry, staff meal and bill photo is kept for at least this
# long. The app never erases them: "Remove" only hides an entry, and a manager can put it back.
KEEP_YEARS = 2


def kept_until(day: str, created_at: datetime | None = None) -> str:
    """The earliest date an entry may ever be cleared: KEEP_YEARS after its date or entry."""
    start = max(date.fromisoformat(day), created_at.date() if created_at else date.min)
    try:
        return start.replace(year=start.year + KEEP_YEARS).isoformat()
    except ValueError:  # 29 February
        return start.replace(year=start.year + KEEP_YEARS, day=28).isoformat()

# Bills and coins in a Canadian till (no $1/$2 bills; pennies are no longer used).
DENOMINATIONS = [("d100", 100), ("d50", 50), ("d20", 20), ("d10", 10), ("d5", 5), ("d2", 2),
                 ("d1", 1), ("d025", 0.25), ("d010", 0.10), ("d005", 0.05)]
CENTS = {k: round(v * 100) for k, v in DENOMINATIONS}

TYPES = {"shift_changeover": "Shift changeover", "end_of_day": "End of day"}
STATUSES = {"draft": "Draft", "submitted": "Submitted", "approved": "Approved",
            "sent_back": "Sent back"}
PAYMENTS = {"cash": "Cash from the till", "business_card": "Business card"}
WASTE_REASONS = {"dropped": "Dropped", "expired": "Expired", "spoiled": "Spoiled", "overcooked": "Overcooked",
                 "wrong_order": "Wrong order", "returned": "Customer return", "overproduced": "Made too much",
                 "other": "Other"}


def _c(x) -> int:
    """Dollars to cents, so sums never drift."""
    return round(float(x or 0) * 100)


def colour(over_short: float, limit: float | None = None) -> str:
    """SOP 8.2: green at zero; yellow up to the manager's limit ($2); red above it."""
    a = abs(over_short)
    if a < 0.005:
        return "green"
    lim = CASH_VARIANCE_ALERT if limit is None else limit
    return "yellow" if a <= lim + 1e-9 else "red"


def compute(d: dict, cash_purchases: float, limit: float | None = None) -> dict:
    """Fill in the worked-out fields of a cash out (d is changed and returned)."""
    counted = sum(int(d.get("counts", {}).get(k) or 0) * c for k, c in CENTS.items())
    fees = sum(_c(r.get("fees")) for r in d.get("drivers") or [])
    tips = sum(_c(r.get("tips")) for r in d.get("drivers") or [])
    purchases = _c(cash_purchases)
    to_safe = _c(d.get("cash_sales")) - fees - tips - purchases
    expected = _c(d.get("opening_float")) + to_safe
    over_short = counted - expected
    d.update(counted_cash=counted / 100, driver_fees=fees / 100, driver_tips=tips / 100,
             cash_purchases=purchases / 100, cash_to_safe=to_safe / 100,
             expected_cash=expected / 100, over_short=over_short / 100,
             colour=colour(over_short / 100, limit if limit is not None else d.get("limit")),
             limit=limit if limit is not None else d.get("limit", CASH_VARIANCE_ALERT),
             other_counts_ok=all(_c(r.get("expected")) == _c(r.get("counted"))
                                 for r in d.get("other_counts") or []))
    return d


# ----------------------------------------------------------------------------- set-up (SOP 3, 8, 9)

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def defaults() -> dict:
    return {"float": None, "limit": CASH_VARIANCE_ALERT, "owner_alert": False, "second_person": True,
            "approve_hours": 24, "tills": ["Till 1"], "drivers": [], "count_items": [], "duties": {}}


def settings(db: Session, location_id: str) -> dict:
    from .models import CoSettings
    row = db.get(CoSettings, location_id)
    return {**defaults(), **((row.data or {}) if row else {})}


def _names(v, what: str, n: int = 40, most: int = 50) -> list[str]:
    out, seen = [], set()
    for x in v or []:
        t = re.sub(r"\s+", " ", str(x or "")).strip()
        if not t:
            continue
        if len(t) > n:
            raise ValueError(f"{what}: {t[:20]}… is too long")
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    if len(out) > most:
        raise ValueError(f"At most {most} {what.lower()}")
    return out


def clean_settings(raw: dict, staff_ids: set[str]) -> dict:
    """A manager's set-up, checked. ValueError: shown as it is."""
    out = defaults()
    fl = raw.get("float")
    if fl not in (None, ""):
        fl = round(float(fl), 2)
        if not 0 <= fl <= 100_000:
            raise ValueError("The float must be between $0 and $100,000")
        out["float"] = fl
    lim = round(float(raw.get("limit") if raw.get("limit") not in (None, "") else CASH_VARIANCE_ALERT), 2)
    if not 0 <= lim <= 1000:
        raise ValueError("The over or short limit must be between $0 and $1,000")
    out["limit"] = lim
    hours = int(raw.get("approve_hours") if raw.get("approve_hours") not in (None, "") else 24)
    if not 1 <= hours <= 168:
        raise ValueError("Approval reminder: between 1 and 168 hours")
    out["approve_hours"] = hours
    out["owner_alert"] = bool(raw.get("owner_alert"))
    out["second_person"] = bool(raw.get("second_person", True))
    out["tills"] = _names(raw.get("tills"), "Tills", 40, 20) or ["Till 1"]
    out["drivers"] = _names(raw.get("drivers"), "Drivers", 100)
    items, seen = [], set()
    for x in raw.get("count_items") or []:
        name = re.sub(r"\s+", " ", str((x or {}).get("name") or "")).strip()
        if not name:
            continue
        if len(name) > 100:
            raise ValueError("An item to count has a name that is too long")
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        exp = x.get("expected")
        if exp not in (None, ""):
            exp = float(exp)
            if not 0 <= exp <= 100_000:
                raise ValueError(f"{name}: the expected number is out of range")
        else:
            exp = None
        items.append({"name": name, "expected": exp})
    if len(items) > 50:
        raise ValueError("At most 50 items to count")
    out["count_items"] = items
    duties = {}
    for wd, by_type in (raw.get("duties") or {}).items():
        if str(wd) not in [str(i) for i in range(7)]:
            raise ValueError("Unknown day of the week")
        row = {}
        for t, uid_ in (by_type or {}).items():
            if t not in TYPES:
                raise ValueError("Unknown cash out type")
            if uid_:
                if uid_ not in staff_ids:
                    raise ValueError("Give each cash out to someone who works at this location")
                row[t] = uid_
        if row:
            duties[str(wd)] = row
    out["duties"] = duties
    return out


def duty_for(st: dict, day: date, type_: str) -> str | None:
    return ((st.get("duties") or {}).get(str(day.weekday())) or {}).get(type_)


# ----------------------------------------------------------------------------- corrections (SOP 17)

COMPUTED = {"counted_cash", "driver_fees", "driver_tips", "cash_purchases", "cash_to_safe", "expected_cash",
            "over_short", "colour", "other_counts_ok", "limit", "status", "corrections", "submitted_at",
            "submitted_by", "reviewed_at", "reviewed_by", "review_note", "handover_status", "handover_comment",
            "handover_by", "handover_at", "deposit_by", "deposit_at", "second_by", "second_at", "ticket_closed",
            "ticket_closed_by", "ticket_closed_at", "ticket_note", "no_receipt", "cost", "has_photo"}
LABELS = {"cash_sales": "Cash sales", "opening_float": "Float", "till": "Till", "type": "Type", "date": "Date",
          "drivers": "Drivers", "other_counts": "Other items counted", "over_short_comment": "Over/short comment",
          "open_ticket": "Open ticket", "open_ticket_details": "Open ticket details", "comments": "Comments",
          "handover_note": "Handover note", "safe_deposit_confirmed": "Put in the safe",
          "safe_deposit_amount": "Safe deposit amount", "second_person": "Second person", "vendor": "Store",
          "amount": "Amount", "payment": "Paid with", "description": "What was bought", "bought_by": "Bought by",
          "item": "Item", "qty": "Quantity", "unit": "Unit", "unit_cost": "Cost of one", "reason": "Reason",
          "note": "Note", "employee": "Employee", "items": "Items", "photo_id": "Bill photo",
          "no_receipt_reason": "No-bill reason", "photos": "Photos", "comment_photos": "Comment photos",
          "handover_photos": "Handover photos"}


def _show(v) -> str:
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if v is None or v == "":
        return "—"
    if isinstance(v, list):
        if v and isinstance(v[0], dict):
            return "; ".join(", ".join(f"{k} {x[k]}" for k in x if x[k] not in (None, "", 0)) for x in v) or "—"
        return f"{len(v)}"
    if isinstance(v, float):
        return f"{v:.0f}" if v == int(v) else f"{v:.2f}"
    return str(v)


def changes(old: dict, new: dict) -> list[dict]:
    """What a manager's correction changed, with the original value kept (SOP 17)."""
    out = []
    for k in sorted(set(old) | set(new)):
        if k in COMPUTED or k.startswith("source"):
            continue
        a, b = old.get(k), new.get(k)
        if k == "counts":
            for key, value in DENOMINATIONS:
                x, y = int((a or {}).get(key) or 0), int((b or {}).get(key) or 0)
                if x != y:
                    name = f"${value:g}" if value >= 1 else f"{round(value * 100)}¢"
                    out.append({"field": f"counts.{key}", "label": f"Number of {name}", "old": x, "new": y})
            continue
        if (a in (None, "", [], {}) and b in (None, "", [], {})) or a == b:
            continue
        try:
            if a is not None and b is not None and float(a) == float(b):
                continue
        except (TypeError, ValueError):
            pass
        out.append({"field": k, "label": LABELS.get(k, k.replace("_", " ").capitalize()),
                    "old": _show(a), "new": _show(b)})
    return out


# ----------------------------------------------------------------------------- the wastage pick list (SOP 13)

def waste_items(db: Session, loc) -> list[dict]:
    """Items to choose from: the Order Sheet product list (last paid price) and the menu (cost when
    one is set), plus the Inventory product list where Inventory Management is on."""
    from .models import OsProduct
    from .phase1 import is_on
    out = []
    if is_on(db, loc.id, "order_sheet"):
        for p in db.scalars(select(OsProduct).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True))
                            .order_by(OsProduct.name)):
            out.append({"key": f"order_sheet:{p.id}", "group": "Order Sheet products", "name": p.name,
                        "unit": p.unit or "", "cost": round(p.last_price, 2) if p.last_price is not None else None})
    if is_on(db, loc.id, "inventory"):
        from . import inventory as iv
        ctx = iv.Ctx(db, loc)
        have = {x["name"].lower() for x in out}
        for p in iv.products_for(db, loc):
            if p.name.lower() in have:
                continue
            c = ctx.cost(p.id)
            out.append({"key": f"product:{p.id}", "group": "Products", "name": p.name, "unit": p.count_unit or "",
                        "cost": round(c * (p.per_count or 1), 2) if c is not None else None})
        for r in iv.recipes_for(db, loc, "menu"):
            try:
                total, _ = ctx.recipe_cost(r.id)
                cost = round(total / (r.yield_qty or 1), 2)
            except Exception:  # noqa: BLE001 - a recipe that cannot be costed has no cost shown
                cost = None
            out.append({"key": f"menu:{r.id}", "group": "Menu", "name": r.name, "unit": r.yield_unit or "portion",
                        "cost": cost or None})
    return out


# ----------------------------------------------------------------------------- alerts (SOP 16)

def tell(db: Session, loc, users: list, kind: str, message: str, key: str, skip: str | None = None) -> None:
    from . import notices
    try:
        notices.notify(db, MODULE, loc.brand_id, loc.id, users, kind, message[:400], link="cash-out/cash_out",
                       key=key, skip=skip, subject=f"Cash Out: {message[:80]}")
    except Exception:  # noqa: BLE001 - an alert never stops the cash out being saved
        log.exception("cash out alert")


def alert_submitted(db: Session, loc, rec, by) -> None:
    from .checklist import managers_of, owners_of
    d, st = rec.data, settings(db, loc.id)
    label = f"{d.get('till', '')} on {rec.day}"
    if d.get("colour") == "red":
        people = managers_of(db, loc.id) + (owners_of(db, loc.id) if st.get("owner_alert") else [])
        tell(db, loc, people, "over_short",
             f"{'Over' if d['over_short'] > 0 else 'Short'} by ${abs(d['over_short']):.2f}: {label} "
             f"({rec.created_by_name}). {d.get('over_short_comment', '')}", f"co-red:{rec.id}", skip=by.id)
    if d.get("open_ticket"):
        tell(db, loc, managers_of(db, loc.id), "open_ticket",
             f"Open ticket: {label} ({rec.created_by_name}). {d.get('open_ticket_details', '')}",
             f"co-ticket:{rec.id}", skip=by.id)


def alert_disagreed(db: Session, loc, rec, by) -> None:
    from .checklist import managers_of
    tell(db, loc, managers_of(db, loc.id), "handover",
         f"{by.name} does not agree with the till count of {rec.data.get('till', '')} on {rec.day} "
         f"(counted by {rec.created_by_name}): {rec.data.get('handover_comment', '')}",
         f"co-disagree:{rec.id}", skip=by.id)


def sweep(db: Session, now: datetime | None = None) -> None:
    """Not submitted by the end of the day: the manager. Not approved after 24 hours (the
    manager's setting): the owner."""
    from .checklist import business_day, managers_of, owners_of
    from .models import Location, LocationModule, Record, utcnow
    now = now or utcnow()
    rows = db.execute(select(Location, LocationModule.changed_at).join(
        LocationModule, LocationModule.location_id == Location.id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))).all()
    for loc, since in rows:
        try:
            st = settings(db, loc.id)
            day = business_day(loc, now) - timedelta(days=1)       # the day that has ended
            if since and day >= since.date():
                done = {str(r.data.get("till", "")).lower() for r in db.scalars(select(Record).where(
                    Record.module == MODULE, Record.kind == "cash_out", Record.location_id == loc.id,
                    Record.day == day.isoformat(), Record.deleted.is_(False),
                    Record.status.in_(("submitted", "approved")))) if r.data.get("type") == "end_of_day"}
                for till in st["tills"]:
                    if till.lower() not in done:
                        tell(db, loc, managers_of(db, loc.id), "not_submitted",
                             f"No end-of-day cash out was submitted for {till} on {day:%a %b %d}.",
                             f"co-missing:{loc.id}:{day}:{till.lower()}")
            limit = now - timedelta(hours=st["approve_hours"])
            for r in db.scalars(select(Record).where(
                    Record.module == MODULE, Record.kind == "cash_out", Record.location_id == loc.id,
                    Record.status == "submitted", Record.deleted.is_(False),
                    Record.day >= (now - timedelta(days=14)).date().isoformat())):
                at = r.data.get("submitted_at")
                if at and datetime.fromisoformat(at) <= limit:
                    tell(db, loc, owners_of(db, loc.id) or managers_of(db, loc.id), "not_approved",
                         f"Not approved after {st['approve_hours']} hours: the cash out of "
                         f"{r.data.get('till', '')} on {r.day} ({r.created_by_name}).", f"co-late:{r.id}")
            db.commit()
        except Exception:  # noqa: BLE001 - one location's problem does not stop the others
            db.rollback()
            log.exception("cash out sweep %s", loc.id)
