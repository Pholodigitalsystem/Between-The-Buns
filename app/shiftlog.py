"""Shift Log and Team Chat rules (Phase 1 Task Management, module 14), following SOP - Shift Log
and Team Chat Module.

Who can do what at a location where the module is on:
- staff: read the shift log (the last 7 days), post and reply in the channels they are in,
  acknowledge notes;
- supervisors: also write shift log entries and handover notes, sign off a shift, and flag
  items for the manager;
- managers: also write the manager log, post and reply everywhere in the location, make
  channels and add people, pin, archive, correct or remove (with a reason), and turn notes into
  tasks;
- owners: everything a manager does at their locations, every manager log, announcements;
- admins (Corporate): every location, announcements to one, several or all locations, and a
  private chat with a location's manager.
Accountants have no access. One location never sees another location's log or chat.

Times follow the Checklist: each location keeps its own clock and a business day ends at 4 AM.
"""
import json
import logging
import os
import time as _time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import notices
from .checklist import at_local, business_day, clock, local_now, parse_hhmm
from .deps import admin_of_location, is_admin, my_location_ids
from .models import (Location, LocationModule, SlAnnouncement, SlChannel, SlFile, SlMember,
                     SlMessage, SlPrefs, SlSettings, SlShift, SlTask, User, UserLocation, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.shiftlog")

MODULE = "shift_log"
KEEP_DAYS = 366          # logs, chat, photos and history (SOP 9)
STAFF_DAYS = 7           # staff see the last 7 days of the shift log (SOP 7)
EDIT_MINUTES = 15        # people edit their own message for 15 minutes (SOP 7)
MAX_FILE_BYTES = 4_000_000
MAX_FILES = 6
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
TAGS = {"equipment": "Equipment", "stock": "Stock", "customer": "Customer", "staff": "Staff",
        "safety": "Safety", "cleaning": "Cleaning", "other": "Other"}
PARTS = {"log": "Shift note", "handover": "Handover note", "manager": "Manager log"}
DEFAULT_SHIFTS = [{"key": "opening", "name": "Opening", "end": "11:00"},
                  {"key": "mid", "name": "Mid", "end": "16:00"},
                  {"key": "closing", "name": "Closing", "end": "23:00"}]
DEFAULT_CHANNELS = [("all_staff", "All Staff", "all"), ("managers", "Managers", "managers"),
                    ("handover", "Shift Handover", "all"),
                    ("announcements", "Announcements", "announce")]
MODES = {"all": "Everyone at the location", "managers": "Managers and owners",
         "members": "The people added", "dm": "Private chat", "announce": "Announcements"}
# Languages a message can be shown in (SOP 4: "where that language is available").
LANGUAGES = {"en": "English", "fr": "French", "es": "Spanish", "pa": "Punjabi", "hi": "Hindi",
             "gu": "Gujarati", "ur": "Urdu", "tl": "Tagalog", "zh": "Chinese (Simplified)",
             "vi": "Vietnamese", "ar": "Arabic", "uk": "Ukrainian", "ko": "Korean",
             "pt": "Portuguese", "ru": "Russian", "fa": "Persian"}
LEADERS = ("admin", "owner", "manager")


# ----------------------------------------------------------------------------- who

def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on."""
    if not role_may_use(user, MODULE) or user.role == "accountant":
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_admin(user):
        return "admin"
    return user.role if user.role in ROLE_NAMES else None


def manages(role: str | None) -> bool:
    return role in LEADERS


def writes_log(role: str | None) -> bool:
    """Shift log entries, handover notes and the sign-off (SOP 2)."""
    return role in LEADERS + ("supervisor",)


def history_days(role: str | None) -> int | None:
    """How far back the shift log goes for this role (None: the whole year)."""
    return None if manages(role) else STAFF_DAYS


def dm_allowed(a: str | None, b: str | None) -> bool:
    """Private chats (SOP 4 and 7): managers and owners with each other, Corporate with a
    location's manager or owner, and a manager or owner with a staff member. Never staff with
    staff."""
    leaders = ("owner", "manager")
    if a == "admin" or b == "admin":
        other = b if a == "admin" else a
        return other in leaders
    if a in leaders and b in leaders:
        return True
    return (a in leaders and b in ("staff", "supervisor")) or (b in leaders and a in ("staff", "supervisor"))


def people_at(db: Session, location_id: str, roles: tuple | list | None = None) -> list[User]:
    q = (select(User).join(UserLocation, UserLocation.user_id == User.id)
         .where(UserLocation.location_id == location_id, User.active.is_(True),
                User.role != "accountant")
         .order_by(User.name))
    if roles:
        q = q.where(User.role.in_(list(roles)))
    return list(db.scalars(q))


def managers_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("manager",)) or people_at(db, location_id, ("owner",))


def person_role(db: Session, u: User, location_id: str) -> str | None:
    """The role someone has at a location (Corporate: "admin"), or None when they are not there."""
    if not u or not u.active:
        return None
    if is_admin(u):
        return "admin" if admin_of_location(db, u, location_id) else None
    if u.role not in ROLE_NAMES:
        return None
    here = db.scalar(select(UserLocation.user_id).where(UserLocation.user_id == u.id,
                                                        UserLocation.location_id == location_id))
    return u.role if here else None


# ----------------------------------------------------------------------------- channels

def ensure_channels(db: Session, loc: Location) -> None:
    """Every location has All Staff, Managers, Shift Handover and Announcements (SOP 4)."""
    have = set(db.scalars(select(SlChannel.default_key).where(
        SlChannel.location_id == loc.id, SlChannel.default_key.is_not(None))))
    added = False
    for key, name, mode in DEFAULT_CHANNELS:
        if key not in have:
            db.add(SlChannel(brand_id=loc.brand_id, location_id=loc.id, name=name, mode=mode,
                             default_key=key, created_by_name="System"))
            added = True
    if added:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def is_member(db: Session, ch: SlChannel, user_id: str) -> bool:
    m = db.get(SlMember, (ch.id, user_id))
    return bool(m and m.member)


def can_see(db: Session, user: User, role: str | None, ch: SlChannel) -> bool:
    if not role or not ch:
        return False
    if ch.mode in ("all", "announce"):
        return True
    if ch.mode == "managers":
        return manages(role)
    if ch.mode == "dm":
        return is_member(db, ch, user.id)
    # "members": the people added, and the location's leaders (SOP 2: managers post everywhere)
    return manages(role) or is_member(db, ch, user.id)


def can_post(db: Session, user: User, role: str | None, ch: SlChannel) -> bool:
    if ch.archived or not can_see(db, user, role, ch):
        return False
    if ch.mode == "announce":
        return role in ("admin", "owner")
    return True


def channel_people(db: Session, ch: SlChannel) -> list[User]:
    """Who a message in this channel is for (notifications)."""
    if ch.mode in ("all", "announce"):
        return people_at(db, ch.location_id)
    if ch.mode == "managers":
        return people_at(db, ch.location_id, ("manager", "owner"))
    ids = list(db.scalars(select(SlMember.user_id).where(SlMember.channel_id == ch.id,
                                                         SlMember.member.is_(True))))
    return [u for u in (db.get(User, i) for i in ids) if u and u.active]


def dm_key(location_id: str, a: str, b: str) -> str:
    x, y = sorted([a, b])
    return f"{location_id[:8]}:{x}:{y}"


def mark_read(db: Session, ch: SlChannel, user: User, when: datetime | None = None) -> None:
    m = db.get(SlMember, (ch.id, user.id))
    when = when or utcnow()
    if not m:
        db.add(SlMember(channel_id=ch.id, user_id=user.id, member=False, read_at=when))
    elif not m.read_at or m.read_at < when:
        m.read_at = when


# ----------------------------------------------------------------------------- shifts

def shifts_for(db: Session, location_id: str) -> list[dict]:
    s = db.get(SlSettings, location_id)
    return list(s.shifts) if s and s.shifts else [dict(x) for x in DEFAULT_SHIFTS]


def clean_shifts(rows: list[dict]) -> list[dict]:
    out, keys = [], set()
    for i, r in enumerate(rows):
        name = " ".join(str(r.get("name", "")).split())[:40]
        if not name:
            continue
        key = "".join(c for c in (r.get("key") or name).lower() if c.isalnum())[:20] or f"s{i}"
        while key in keys:
            key += "x"
        keys.add(key)
        end = str(r.get("end") or "").strip()
        if end:
            end = parse_hhmm(end).strftime("%H:%M")
        out.append({"key": key, "name": name, "end": end})
    if not out:
        raise ValueError("Add at least one shift")
    if len(out) > 8:
        raise ValueError("Up to 8 shifts a day")
    return out


def get_shift(db: Session, loc: Location, day: date, key: str, create: bool = True) -> SlShift | None:
    sh = db.scalar(select(SlShift).where(SlShift.location_id == loc.id, SlShift.day == day,
                                         SlShift.shift_key == key))
    if sh or not create:
        return sh
    conf = {s["key"]: (i, s) for i, s in enumerate(shifts_for(db, loc.id))}
    if key not in conf:
        raise ValueError("That shift is not one of the location's shifts")
    i, s = conf[key]
    sh = SlShift(brand_id=loc.brand_id, location_id=loc.id, day=day, shift_key=key,
                 shift_name=s["name"], end_time=s.get("end", ""), position=i, acks=[],
                 reopened=[])
    db.add(sh)
    try:
        db.flush()
    except IntegrityError:  # made at the same moment by someone else
        db.rollback()
        sh = db.scalar(select(SlShift).where(SlShift.location_id == loc.id, SlShift.day == day,
                                             SlShift.shift_key == key))
    return sh


def shift_end(loc: Location, sh: SlShift | dict, day: date | None = None) -> datetime | None:
    end = sh.end_time if isinstance(sh, SlShift) else sh.get("end")
    d = sh.day if isinstance(sh, SlShift) else day
    return at_local(loc, d, end) if end else None


def current_shift_key(db: Session, loc: Location, now: datetime | None = None) -> str:
    """The shift that is on now: the first one whose end has not passed."""
    now = now or utcnow()
    day = business_day(loc, now)
    shifts = shifts_for(db, loc.id)
    for s in shifts:
        end = shift_end(loc, s, day)
        if end and now < end:
            return s["key"]
    return shifts[-1]["key"]


def day_name(d: date) -> str:
    return f"{d:%a %b} {d.day}"


# ----------------------------------------------------------------------------- people's settings

def prefs(db: Session, user_id: str) -> SlPrefs:
    p = db.get(SlPrefs, user_id)
    return p or SlPrefs(user_id=user_id, quiet_start="", quiet_end="", language="",
                        urgent_text=True, announce_email=True)


def in_quiet_hours(p: SlPrefs, loc: Location, now: datetime | None = None) -> bool:
    if not p.quiet_start or not p.quiet_end:
        return False
    t = local_now(loc, now).time()
    a, b = parse_hhmm(p.quiet_start), parse_hhmm(p.quiet_end)
    return a <= t < b if a < b else (t >= a or t < b)


# ----------------------------------------------------------------------------- translation

def translate_ready() -> bool:
    return bool(os.getenv("GOOGLE_TRANSLATE_KEY"))


def translate(text: str, target: str) -> str:
    """Google Cloud Translation (basic). Only the message text is sent, never names."""
    data = urllib.parse.urlencode({"q": text, "target": target, "format": "text"}).encode()
    req = urllib.request.Request(
        "https://translation.googleapis.com/language/translate/v2?key="
        + urllib.parse.quote(os.environ["GOOGLE_TRANSLATE_KEY"]), data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as res:  # noqa: S310 (fixed https host)
        out = json.loads(res.read().decode())
    import html
    return html.unescape(out["data"]["translations"][0]["translatedText"])


# ----------------------------------------------------------------------------- links from other modules

def post_manager_log(db: Session, loc: Location, text: str, *, by: User | None = None,
                     link: dict | None = None, tags: list | None = None) -> SlMessage | None:
    """A note in today's Manager log from another module (SOP 10, e.g. a Cash Out shortage).
    Nothing happens when the Shift Log is not on at the location. The caller commits."""
    if not is_on(db, loc.id, MODULE):
        return None
    now = utcnow()
    day = business_day(loc, now)
    sh = get_shift(db, loc, day, current_shift_key(db, loc, now))
    m = SlMessage(brand_id=loc.brand_id, location_id=loc.id, shift_id=sh.id, part="manager",
                  user_id=by.id if by else None, user_name=by.name if by else "System",
                  user_role=(("admin" if is_admin(by) else by.role) if by else ""),
                  text=text[:4000], tags=tags or [], link=link, files=[], mentions=[], acks=[],
                  history=[], task_ids=[], translations={}, created_at=now)
    db.add(m)
    return m


# ----------------------------------------------------------------------------- the sweep

def _alert_late_shifts(db: Session, loc: Location, now: datetime, since: datetime) -> None:
    """Shift log not completed by shift end: the manager is told (SOP 8)."""
    today = business_day(loc, now)
    for day in (today - timedelta(days=1), today):
        for s in shifts_for(db, loc.id):
            end = shift_end(loc, s, day)
            if not end or end > now or end < since:
                continue
            sh = get_shift(db, loc, day, s["key"], create=False)
            if sh and (sh.completed_at or sh.late_alerted_at):
                continue
            sh = sh or get_shift(db, loc, day, s["key"])
            sh.late_alerted_at = now
            notices.notify(db, MODULE, loc.brand_id, loc.id, managers_of(db, loc.id), "late",
                           f"Shift log not completed: {sh.shift_name} shift on {day_name(day)} "
                           f"at {loc.name} ended at {clock(loc, end)}.",
                           link=f"shift-log/{loc.id}/log/{day.isoformat()}",
                           key=f"sl-late:{sh.id}")


def purge(db: Session, now: datetime | None = None) -> int:
    """Shift logs, chat, photos and history are kept for 1 year (SOP 9)."""
    now = now or utcnow()
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = list(db.scalars(select(SlMessage.id).where(SlMessage.created_at < cutoff).limit(2000)))
    if old:
        db.execute(delete(SlFile).where(SlFile.message_id.in_(old)))
        db.execute(delete(SlMessage).where(SlMessage.id.in_(old)))
    db.execute(delete(SlFile).where(SlFile.message_id.is_(None),
                                    SlFile.created_at < now - timedelta(days=2)))  # never sent
    db.execute(delete(SlShift).where(SlShift.day < (cutoff.date())))
    db.execute(delete(SlTask).where(SlTask.created_at < cutoff))
    db.execute(delete(SlAnnouncement).where(SlAnnouncement.created_at < cutoff))
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return len(old)


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    rows = db.execute(select(LocationModule.location_id, LocationModule.changed_at).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))).all()
    for loc_id, on_since in rows:
        loc = db.get(Location, loc_id)
        if not loc or loc.archived:
            continue
        since = max(on_since or now, now - timedelta(hours=12))
        try:
            _alert_late_shifts(db, loc, now, since)
            db.commit()
        except IntegrityError:
            db.rollback()
    notices.deliver(db)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("SL_AUTO_SWEEP", "1") == "0":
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
        log.exception("Shift log sweep failed")


def touch_channel(db: Session, ch_id: str, when: datetime) -> None:
    db.execute(update(SlChannel).where(SlChannel.id == ch_id).values(last_at=when))
