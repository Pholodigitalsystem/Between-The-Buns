"""Prep Count Sheet rules (Phase 1 Task Management), following the Prep Count Sheet SOP and
Developer Specification, version 1.1. There is no link to a POS system (the SOP leaves which
POS, and what it exchanges, as an open question).

Who can do what:
- staff and supervisors (cooks): only the items of the categories given to them today: the
  Make or Pull quantity (never the par), the final and prepped quantities, waste, notes and
  their own sign-off; On hand only when a manager has allowed them;
- managers: items, shelf life, recipes, pars by day of the week, the Urgent flag, duties, who may
  count On hand, every line, the sheet sign-off and reopening, closed days, settings and reports;
- owners: read everything (pars included) and the reports; changes go through a manager login;
- Corporate (admins): everything.
One sheet a day per location, made automatically. Records are kept 60 days, then removed.
"""
import logging
import math
import os
import re
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import notices
from .checklist import at_local, business_day, clock, local_now, managers_of, owners_of, parse_hhmm, people_at
from .deps import is_admin, my_location_ids
from .models import (Location, LocationModule, PcAuthority, PcDuty, PcItem, PcLine, PcSettings, PcSheet,
                     PcStatus, PcWaste, User, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.prep_count")

MODULE = "prep_count"
KEEP_DAYS = 60
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Kitchen manager",
              "supervisor": "Supervisor", "staff": "Cook / prep staff"}
KINDS = {"prep": "Prep item", "pull": "Freezer pull"}
WASTE_REASONS = {"expired": "Expired", "spoiled": "Spoiled", "dropped": "Dropped",
                 "overprepped": "Over-prepped", "other": "Other"}
FREQUENCIES = {"15": "Every 15 minutes", "30": "Every 30 minutes", "60": "Hourly",
               "120": "Every 2 hours", "end": "Once at the end of the shift", "off": "Off"}
CHANNELS = {"app": "In the app", "email": "Email", "text": "Text message"}
CONTENTS = {"full": "Full status summary", "urgent": "Urgent items only", "overdue": "Overdue tasks only"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DEFAULT_HOURS = ["08:00", "22:00"]
SOON = timedelta(hours=24)


class PcError(ValueError):
    """Something the person can fix (shown as it is)."""


# ----------------------------------------------------------------------------- who

# Hotel pans and the other units a kitchen counts in. Sheets often write them short:
# 1/6 S = a 1/6 shallow pan, 1/9 D = a 1/9 deep pan, por = portion.
UNITS = ["Full shallow pan", "Full deep pan", "1/2 shallow pan", "1/2 deep pan", "1/3 shallow pan",
         "1/3 deep pan", "1/4 shallow pan", "1/4 deep pan", "1/6 shallow pan", "1/6 deep pan",
         "1/9 shallow pan", "1/9 deep pan", "Portion", "Litres", "Cambro", "Quarts", "Each", "Case",
         "Bag", "lbs", "kg"]
_WORDS = {"por": "Portion", "por.": "Portion", "portion": "Portion", "portions": "Portion", "ptn": "Portion",
          "l": "Litres", "lt": "Litres", "ltr": "Litres", "litre": "Litres", "litres": "Litres", "liter": "Litres",
          "liters": "Litres", "cambro": "Cambro", "cambros": "Cambro", "qt": "Quarts", "quart": "Quarts",
          "quarts": "Quarts", "ea": "Each", "each": "Each", "cs": "Case", "case": "Case", "cases": "Case"}
_PAN = re.compile(r"^(full|half|1/1|1/2|1/3|1/4|1/6|1/9)(?:\s*(?:hotel)?\s*(?:pan)?)?\s*"
                  r"(s|sh|shallow|d|dp|deep)?\.?\s*(?:hotel)?\s*(?:pan)?$", re.I)


def nice_unit(v) -> str:
    """1/6 S -> 1/6 shallow pan, 1/9 D -> 1/9 deep pan, 1/3S -> 1/3 shallow pan, por -> Portion.
    Anything else stays as it was written."""
    t = text(v, 40)
    m = _PAN.match(t)
    if m:
        size = {"full": "Full", "1/1": "Full", "half": "1/2"}.get(m.group(1).lower(), m.group(1))
        depth = (m.group(2) or "").lower()
        depth = "shallow " if depth.startswith("s") else "deep " if depth.startswith("d") else ""
        return f"{size} {depth}pan"
    return _WORDS.get(t.lower(), t)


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
    """Pars, urgent flags, items, duties, counting authority and sign-off: a manager login."""
    return role in ("admin", "manager")


def sees_all(role: str | None) -> bool:
    """The whole sheet with the pars: managers, owners and Corporate."""
    return role in ("admin", "owner", "manager")


def name_of(user: User | None) -> str:
    return (user.name or user.email) if user else ""


def text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def may_count(db: Session, role: str | None, user: User, location_id: str) -> bool:
    if manages(role):
        return True
    if role not in ("staff", "supervisor"):
        return False
    return bool(db.scalar(select(PcAuthority.id).where(PcAuthority.location_id == location_id,
                                                       PcAuthority.user_id == user.id,
                                                       PcAuthority.active.is_(True)).limit(1)))


# ----------------------------------------------------------------------------- numbers

def qty(v, what: str = "quantity", blank_ok: bool = True) -> float | None:
    """A quantity of zero or more, at most 2 decimals."""
    s = str("" if v is None else v).strip().replace(",", ".")
    if s == "":
        if blank_ok:
            return None
        raise PcError(f"Enter the {what}")
    try:
        x = float(s)
    except ValueError:
        raise PcError(f"The {what} must be a number, like 2 or 1.5")
    if x < 0 or not math.isfinite(x):
        raise PcError(f"The {what} cannot be below zero")
    if x > 100000:
        raise PcError(f"The {what} is too large")
    return round(x, 2)


def show(x: float | None) -> str:
    if x is None:
        return ""
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def need_of(line: PcLine) -> float | None:
    """Make (prep) or Pull (freezer): Par - On hand, never below 0, rounded up to the batch."""
    if line.on_hand is None:
        return None
    n = max(0.0, (line.par or 0) - line.on_hand)
    if n and line.batch:
        n = math.ceil(round(n / line.batch, 6)) * line.batch
    return round(n, 2)


def todo(line: PcLine) -> float | None:
    """What to make or pull: the final quantity if someone changed it, else Make or Pull."""
    return line.final_qty if line.final_qty is not None else need_of(line)


def line_state(line: PcLine) -> str:
    """not_started / in_progress / done / nothing (counted, nothing to make)."""
    if line.signed_at:
        return "done"
    t = todo(line)
    if t == 0 and line.on_hand is not None:
        return "nothing"
    if line.prepped_qty is not None or line.on_hand is not None:
        return "in_progress"
    return "not_started"


def shelf_text(hours: float | None) -> str:
    if not hours:
        return ""
    if hours >= 24 and float(hours / 24).is_integer():
        d = int(hours / 24)
        return f"{d} day" + ("s" if d != 1 else "")
    return f"{show(hours)} hour" + ("s" if hours != 1 else "")


def parse_shelf(v) -> float | None:
    """3 days, 72 hours, 72h, 2d, or a bare number of hours."""
    s = str(v or "").strip().lower()
    if not s:
        return None
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(d|day|days|h|hr|hrs|hour|hours)?", s)
    if not m:
        raise PcError("Shelf life is like 3 days or 48 hours")
    n = float(m.group(1).replace(",", "."))
    if n <= 0:
        raise PcError("Shelf life must be more than zero")
    return round(n * 24 if (m.group(2) or "h").startswith("d") else n, 2)


def clean_pars(raw) -> list:
    pars = list(raw or [])[:7] + [None] * (7 - len(list(raw or [])[:7]))
    return [qty(p, "par") for p in pars]


def clean_recipe(raw: dict | None) -> dict:
    raw = raw or {}
    ing = []
    for x in (raw.get("ingredients") or [])[:60]:
        name = text((x or {}).get("name"), 120)
        if name:
            ing.append({"name": name, "qty": text((x or {}).get("qty"), 60)})
    return {"ingredients": ing, "method": str(raw.get("method") or "").strip()[:5000],
            "yield": text(raw.get("yield"), 120), "storage": text(raw.get("storage"), 300)}


# ----------------------------------------------------------------------------- settings

def settings(db: Session, location_id: str) -> PcSettings:
    st = db.get(PcSettings, location_id)
    if not st:
        st = PcSettings(location_id=location_id, frequency="60", hours=[list(DEFAULT_HOURS)] * 7,
                        channels=["app"], recipients=[], content="full", event_alerts=False,
                        event_minutes=60, escalate=False, escalate_minutes=120, escalate_to="owners",
                        expiry_alerts=True, warn_multiple=2.0, skip_days=[])
        db.add(st)
        db.flush()
    return st


def window(loc: Location, st: PcSettings, day: date) -> tuple[datetime, datetime] | None:
    """The day's operating window (UTC), or None when closed that day of the week."""
    h = (st.hours or [DEFAULT_HOURS] * 7)[day.weekday()]
    if not h:
        return None
    start, end = at_local(loc, day, h[0]), at_local(loc, day, h[1])
    if end <= start:
        end += timedelta(days=1)
    return start, end


def check_hours(hours: list) -> list:
    if len(hours or []) != 7:
        raise PcError("Give the opening hours for each day of the week")
    out = []
    for h in hours:
        if not h:
            out.append(None)
            continue
        try:
            a, b = str(h[0]).strip(), str(h[1]).strip()
            parse_hhmm(a)
            parse_hhmm(b)
        except (ValueError, IndexError, TypeError):
            raise PcError("Times are like 08:00 or 22:30")
        if a == b:
            raise PcError("The start and end times of a day must differ")
        out.append([a.zfill(5), b.zfill(5)])
    return out


# ----------------------------------------------------------------------------- sheets

def items_of(db: Session, location_id: str, active_only: bool = True) -> list[PcItem]:
    q = select(PcItem).where(PcItem.location_id == location_id)
    if active_only:
        q = q.where(PcItem.active.is_(True))
    return list(db.scalars(q.order_by(PcItem.sort, PcItem.name)))


def people_of(d: PcDuty | None) -> list[dict]:
    """Everyone on a category for the day, the first one first."""
    if not d:
        return []
    return [{"id": d.user_id, "name": d.user_name}] + [h for h in (d.helpers or []) if h.get("id") != d.user_id]


def set_people(d: PcDuty, people: list[dict]) -> None:
    d.user_id, d.user_name = people[0]["id"], people[0]["name"]
    d.helpers = [{"id": p["id"], "name": p["name"]} for p in people[1:]] or None


def is_mine(ln: PcLine, uid: str | None) -> bool:
    """The item is given to this person: alone, or with others on the same category."""
    return bool(uid) and (ln.assigned_to == uid or uid in (ln.shared_with or []))


def assignees(ln: PcLine) -> list[str]:
    return [x for x in [ln.assigned_to, *(ln.shared_with or [])] if x]


def duties_of(db: Session, location_id: str, day: date) -> dict[str, PcDuty]:
    return {d.category: d for d in db.scalars(select(PcDuty).where(PcDuty.location_id == location_id,
                                                                    PcDuty.day == day))}


def carry_duties(db: Session, loc: Location, day: date) -> None:
    """A new day starts with the duties of the last day that had any; the manager changes them."""
    if db.scalar(select(PcDuty.id).where(PcDuty.location_id == loc.id, PcDuty.day == day).limit(1)):
        return
    last = db.scalar(select(PcDuty.day).where(PcDuty.location_id == loc.id, PcDuty.day < day)
                     .order_by(PcDuty.day.desc()).limit(1))
    if not last:
        return
    for d in db.scalars(select(PcDuty).where(PcDuty.location_id == loc.id, PcDuty.day == last)):
        people = [p for p in people_of(d) if (u := db.get(User, p["id"])) and u.active]
        if people:
            x = PcDuty(location_id=loc.id, day=day, category=d.category,
                       by_name="Carried over from " + last.strftime("%b %d"), changed_at=utcnow())
            set_people(x, people)
            db.add(x)
    db.flush()


def _new_line(sheet: PcSheet, it: PcItem, day: date, previous: float | None) -> PcLine:
    par = (it.pars or [None] * 7)[day.weekday()] if len(it.pars or []) == 7 else None
    return PcLine(sheet_id=sheet.id, location_id=sheet.location_id, day=day, item_id=it.id,
                  name=it.name, kind=it.kind, category=it.category, station=it.station, unit=it.unit,
                  batch=it.batch, shelf_hours=it.shelf_hours, sort=it.sort, par=par or 0,
                  urgent=bool(it.urgent), previous=previous, notes=[], history=[], updated_at=utcnow())


def previous_counts(db: Session, location_id: str, day: date) -> dict[str, float]:
    """The last closing count (or On hand) of each item, as a starting reference (SOP 7.7)."""
    sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == location_id, PcSheet.day < day)
                      .order_by(PcSheet.day.desc()).limit(1))
    if not sheet:
        return {}
    out = {}
    for ln in db.scalars(select(PcLine).where(PcLine.sheet_id == sheet.id)):
        v = ln.close_count if ln.close_count is not None else ln.on_hand
        if v is not None:
            out[ln.item_id] = v
    return out


def skipped(st: PcSettings, day: date) -> bool:
    return any(s.get("day") == day.isoformat() for s in st.skip_days or [] if isinstance(s, dict))


def ensure_sheet(db: Session, loc: Location, day: date) -> PcSheet | None:
    """Today's sheet, made the first time it is needed, with the active items and that weekday's
    pars. None on a day the manager marked closed, or with no items yet."""
    sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == day))
    if sheet:
        return sheet
    st = settings(db, loc.id)
    items = items_of(db, loc.id)
    if skipped(st, day) or not items:
        return None
    sheet = PcSheet(brand_id=loc.brand_id, location_id=loc.id, day=day, status="open", reopened=[],
                    notes=[], alerts={}, created_at=utcnow())
    db.add(sheet)
    try:
        db.flush()
    except IntegrityError:  # another server instance made it at the same moment
        db.rollback()
        return db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == day))
    prev = previous_counts(db, loc.id, day)
    for it in items:
        db.add(_new_line(sheet, it, day, prev.get(it.id)))
    carry_duties(db, loc, day)
    db.flush()
    apply_duties(db, sheet)
    return sheet


def lines_of(db: Session, sheet: PcSheet) -> list[PcLine]:
    rows = list(db.scalars(select(PcLine).where(PcLine.sheet_id == sheet.id)))
    rows.sort(key=lambda x: (not x.urgent, x.station.lower(), x.sort, x.name.lower()))
    return rows


def apply_duties(db: Session, sheet: PcSheet) -> list[str]:
    """Give each unsigned line to the person who has its category today. Returns the ids of the
    people whose items changed."""
    duties = duties_of(db, sheet.location_id, sheet.day)
    changed = set()
    for ln in db.scalars(select(PcLine).where(PcLine.sheet_id == sheet.id)):
        if ln.signed_at:
            continue
        people = people_of(duties.get(ln.category))
        ids = [p["id"] for p in people]
        if assignees(ln) != ids:
            changed.update(set(assignees(ln)) ^ set(ids))
            ln.assigned_to = ids[0] if ids else None
            ln.shared_with = ids[1:] or None
            ln.assigned_name = " & ".join(p["name"] for p in people)
    return sorted(changed)


def add_to_open_sheet(db: Session, loc: Location, it: PcItem, now: datetime) -> PcLine | None:
    """A new item added during the day goes on today's open sheet at once (SOP 12)."""
    sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id,
                                            PcSheet.day == business_day(loc, now)))
    if not sheet or sheet.status != "open" or not it.active:
        return None
    if db.scalar(select(PcLine.id).where(PcLine.sheet_id == sheet.id, PcLine.item_id == it.id)):
        return None
    ln = _new_line(sheet, it, sheet.day, previous_counts(db, loc.id, sheet.day).get(it.id))
    db.add(ln)
    db.flush()
    apply_duties(db, sheet)
    return ln


def expiry_state(line: PcLine, now: datetime) -> str:
    """"" / soon (within 24 hours) / expired, until a waste entry or 'used up' clears it."""
    if not line.expires_at or line.expiry_cleared_at:
        return ""
    if now >= line.expires_at:
        return "expired"
    if now >= line.expires_at - SOON:
        return "soon"
    return ""


def counts(db: Session, loc: Location, st: PcSettings, sheet: PcSheet, now: datetime) -> dict:
    """Done, pending, urgent pending, not started, overdue and below par: in total and by person."""
    start = (window(loc, st, sheet.day) or (sheet.created_at, None))[0]
    overdue_at = start + timedelta(minutes=st.event_minutes or 60)
    total = {"done": 0, "pending": 0, "urgent_pending": 0, "not_started": 0, "overdue": 0, "below_par": 0}
    people: dict[str, dict] = {}
    for ln in lines_of(db, sheet):
        state = line_state(ln)
        if state == "nothing":
            continue
        who = ln.assigned_name or "Not given to anyone"
        p = people.setdefault(who, {"name": who, **{k: 0 for k in total}})
        keys = []
        if state == "done":
            keys.append("done")
        else:
            keys.append("pending")
            if ln.urgent:
                keys.append("urgent_pending")
            if state == "not_started":
                keys.append("not_started")
            if now >= overdue_at:
                keys.append("overdue")
        if ln.on_hand is not None and ln.on_hand < (ln.par or 0):
            keys.append("below_par")
        for k in keys:
            total[k] += 1
            p[k] += 1
    return {**total, "people": sorted(people.values(), key=lambda x: x["name"].lower())}


# ----------------------------------------------------------------------------- alerts

def link(location_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("prep-count", location_id, page, item) if x)


def recipients(db: Session, loc: Location, st: PcSettings) -> list[User]:
    chosen = [db.get(User, i) for i in st.recipients or []]
    chosen = [u for u in chosen if u and u.active]
    return chosen or managers_of(db, loc.id)


def tell(db: Session, loc: Location, users: list, kind: str, message: str, link_to: str = "",
         key: str | None = None, st: PcSettings | None = None) -> None:
    """In the app always; by email and text when the location's settings choose them."""
    st = st or settings(db, loc.id)
    ch = set(st.channels or ["app"])
    notices.notify(db, MODULE, loc.brand_id, loc.id, users, kind, message, link=link_to, key=key,
                   email="email" in ch, text="text" in ch, subject=f"Prep Count Sheet: {message[:80]}")


def tell_staff(db: Session, loc: Location, user_ids: list[str], message: str, skip: str | None = None) -> None:
    """Affected staff are told when their items or duties change during the day (SOP 4.4.4)."""
    users = [db.get(User, i) for i in user_ids if i and i != skip]
    notices.notify(db, MODULE, loc.brand_id, loc.id, [u for u in users if u], "duty", message,
                   link=link(loc.id))


def status_message(c: dict, content: str) -> str:
    if content == "urgent":
        head = f"Urgent items still pending: {c['urgent_pending']}."
        who = [f"{p['name']} {p['urgent_pending']}" for p in c["people"] if p["urgent_pending"]]
    elif content == "overdue":
        head = f"Overdue tasks: {c['overdue']}."
        who = [f"{p['name']} {p['overdue']}" for p in c["people"] if p["overdue"]]
    else:
        head = (f"Done {c['done']}, pending {c['pending']} (urgent {c['urgent_pending']}), "
                f"not started {c['not_started']}.")
        who = [f"{p['name']}: {p['done']} done, {p['pending']} pending" for p in c["people"]]
    return (head + (" " + "; ".join(who) if who else ""))[:590]


def _status(db: Session, loc: Location, st: PcSettings, sheet: PcSheet, now: datetime) -> None:
    if st.frequency == "off":
        return
    w = window(loc, st, sheet.day)
    if not w or now < w[0]:
        return
    if st.frequency == "end":
        if now < w[1] or sheet.alerts.get("end_status"):
            return
        sheet.alerts = {**(sheet.alerts or {}), "end_status": now.isoformat()}
    else:
        if now > w[1]:
            return
        every = timedelta(minutes=int(st.frequency))
        if st.last_status_at and now - st.last_status_at < every:
            return
    c = counts(db, loc, st, sheet, now)
    if st.content == "urgent" and not c["urgent_pending"]:
        st.last_status_at = now
        return
    if st.content == "overdue" and not c["overdue"]:
        st.last_status_at = now
        return
    st.last_status_at = now
    tell(db, loc, recipients(db, loc, st), "status", "Prep status: " + status_message(c, st.content),
         link(loc.id, "dashboard"), st=st)
    db.add(PcStatus(location_id=loc.id, sent_at=now, channels=list(st.channels or ["app"]), counts=c))


def _events(db: Session, loc: Location, st: PcSettings, sheet: PcSheet, now: datetime) -> None:
    """Event alerts and escalation, each once a day (off by default)."""
    w = window(loc, st, sheet.day)
    if not w or sheet.status != "open":
        return
    sent = dict(sheet.alerts or {})
    lines = lines_of(db, sheet)
    pending = [ln for ln in lines if line_state(ln) not in ("done", "nothing")]
    if st.event_alerts:
        late = w[0] + timedelta(minutes=st.event_minutes or 60)
        if now >= late and not sent.get("urgent"):
            urgent = [ln.name for ln in pending if ln.urgent and line_state(ln) == "not_started"]
            if urgent:
                sent["urgent"] = now.isoformat()
                tell(db, loc, recipients(db, loc, st), "urgent_late",
                     f"Urgent items not started yet: {', '.join(urgent)[:400]}", link(loc.id), st=st)
        if now >= late and not sent.get("overdue") and pending:
            sent["overdue"] = now.isoformat()
            tell(db, loc, recipients(db, loc, st), "overdue",
                 f"{len(pending)} prep tasks are overdue: {', '.join(ln.name for ln in pending)[:400]}",
                 link(loc.id), st=st)
        if now >= w[1] and not sent.get("unsigned"):
            sent["unsigned"] = now.isoformat()
            tell(db, loc, recipients(db, loc, st), "not_signed",
                 f"The prep sheet of {sheet.day:%b %d} is not signed off and the kitchen is closing.",
                 link(loc.id), st=st)
    if st.escalate and pending and not sent.get("escalated") and \
            now >= w[0] + timedelta(minutes=st.escalate_minutes or 120):
        sent["escalated"] = now.isoformat()
        to = owners_of(db, loc.id) if st.escalate_to == "owners" else [db.get(User, st.escalate_to)]
        tell(db, loc, [u for u in to if u], "escalation",
             f"{len(pending)} prep tasks are still pending at {clock(loc, now)}: "
             f"{', '.join(ln.name for ln in pending)[:380]}", link(loc.id, "dashboard"), st=st)
    if sent != (sheet.alerts or {}):
        sheet.alerts = sent


def _expiry(db: Session, loc: Location, st: PcSettings, now: datetime) -> None:
    """24 hours before an item expires, and again when it expires (on by default)."""
    if not st.expiry_alerts:
        return
    rows = db.scalars(select(PcLine).where(PcLine.location_id == loc.id, PcLine.expires_at.is_not(None),
                                           PcLine.expiry_cleared_at.is_(None),
                                           PcLine.expires_at <= now + SOON))
    for ln in rows:
        state = expiry_state(ln, now)
        if not state or ln.expiry_alerted == state:
            continue
        ln.expiry_alerted = state
        when = local_now(loc, ln.expires_at).strftime("%b %d %I:%M %p").replace(" 0", " ")
        msg = (f"{ln.name} prepped {ln.day:%b %d} has expired ({when}): record it as waste."
               if state == "expired" else f"{ln.name} prepped {ln.day:%b %d} expires {when}.")
        tell(db, loc, recipients(db, loc, st), f"expiry_{state}", msg, link(loc.id, "line", ln.id),
             key=f"pc:{ln.id}:{state}", st=st)


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    for (lid,) in db.execute(select(LocationModule.location_id).where(LocationModule.module == MODULE,
                                                                      LocationModule.enabled.is_(True))):
        loc = db.get(Location, lid)
        if not loc or loc.archived:
            continue
        try:
            st = settings(db, loc.id)
            day = business_day(loc, now)
            w = window(loc, st, day)
            sheet = ensure_sheet(db, loc, day) if (w and now >= w[0] - timedelta(hours=2)) else \
                db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == day))
            if sheet and sheet.status == "open":
                _status(db, loc, st, sheet, now)
                _events(db, loc, st, sheet, now)
            _expiry(db, loc, st, now)
            db.commit()
        except Exception:  # noqa: BLE001 (one location's problem must not stop the others)
            db.rollback()
            log.exception("Prep Count sweep failed for %s", lid)
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """SOP 7: records of the last 60 days stay; older ones are removed."""
    now = now or utcnow()
    cut = (now - timedelta(days=KEEP_DAYS)).date()
    old = list(db.scalars(select(PcSheet.id).where(PcSheet.day < cut)))
    if old:
        db.execute(delete(PcLine).where(PcLine.sheet_id.in_(old)))
        db.execute(delete(PcSheet).where(PcSheet.id.in_(old)))
    db.execute(delete(PcLine).where(PcLine.day < cut))
    db.execute(delete(PcWaste).where(PcWaste.day < cut))
    db.execute(delete(PcDuty).where(PcDuty.day < cut))
    db.execute(delete(PcStatus).where(PcStatus.sent_at < now - timedelta(days=KEEP_DAYS)))
    for st in db.scalars(select(PcSettings)):
        keep = [s for s in st.skip_days or [] if isinstance(s, dict) and s.get("day", "") >= cut.isoformat()]
        if keep != (st.skip_days or []):
            st.skip_days = keep
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return len(old)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("PC_AUTO_SWEEP", "1") == "0":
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
        log.exception("Prep Count sweep failed")


def staff_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("manager", "supervisor", "staff"))
