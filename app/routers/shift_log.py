"""Shift Log and Team Chat (Phase 1 Task Management, module 14), following SOP - Shift Log and
Team Chat Module. Who may do what is in app/shiftlog.py.

The shift log has one thread per shift (opening, mid, closing, or the location's own), with
shift notes, the handover note, the manager log, tags, photos and files, the sign-off and the
next shift's acknowledgement. The team chat has channels (All Staff, Managers, Shift Handover,
Announcements and the ones managers add), threads, @mentions, Urgent, pins, read receipts,
Acknowledge and private chats. Any note or message can become a task. Messages, notes and
their history are kept for 1 year.
"""
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import notices
from .. import shiftlog as sl
from ..audit import audit
from ..checklist import as_utc, at_local, business_day, clock, device_time, zone
from ..db import get_db
from ..deps import current_user, is_admin
from ..models import (Brand, Location, RepairItem, SlAnnouncement, SlChannel, SlFile, SlMember,
                      SlMessage, SlPrefs, SlSettings, SlShift, SlTask, User, utcnow)
from ..notify import email_ready, mobile, text_ready
from ..phase1 import is_on
from ..shiftlog import (EDIT_MINUTES, LANGUAGES, MODULE, PARTS, ROLE_NAMES, TAGS, can_post,
                        can_see, channel_people, day_name, dm_allowed, ensure_channels,
                        history_days, location_ids, manages, managers_of, people_at,
                        person_role, role_at, writes_log)

router = APIRouter(prefix="/api/shift-log", tags=["shift log"])

IMAGE_MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
FILE_TYPES = {".pdf": "application/pdf", ".txt": "text/plain", ".csv": "text/csv",
              ".doc": "application/msword",
              ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              ".xls": "application/vnd.ms-excel",
              ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              ".heic": "image/heic", ".mp4": "video/mp4", ".mov": "video/quicktime"}
PAGE = 40


# ----------------------------------------------------------------------------- checks

def _need(ok: bool, what: str) -> None:
    if not ok:
        raise HTTPException(403, what)


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = role_at(db, user, location_id or "")
    if not role:
        raise HTTPException(404, "Location not found, or the Shift Log is not turned on there")
    return db.get(Location, location_id), role


def _leader(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _txt(v: str, n: int) -> str:
    return (v or "").strip()[:n]


def _tags(tags: list[str]) -> list[str]:
    return [t for t in TAGS if t in set(tags or [])]


def _who(user: User) -> str:
    return user.name or user.email


def _today(loc: Location) -> date:
    return business_day(loc, utcnow())


def _channel(db: Session, user: User, channel_id: str) -> tuple[SlChannel, Location, str]:
    ch = db.get(SlChannel, channel_id)
    role = role_at(db, user, ch.location_id) if ch else None
    if not ch or not can_see(db, user, role, ch):
        raise HTTPException(404, "Channel not found")
    return ch, db.get(Location, ch.location_id), role


def _shift_visible(sh: SlShift, loc: Location, role: str) -> bool:
    days = history_days(role)
    return days is None or sh.day >= _today(loc) - timedelta(days=days)


def _message(db: Session, user: User, message_id: str) -> tuple[SlMessage, Location, str, SlChannel | None, SlShift | None]:
    m = db.get(SlMessage, message_id)
    role = role_at(db, user, m.location_id) if m else None
    if not m or not role:
        raise HTTPException(404, "Message not found")
    loc = db.get(Location, m.location_id)
    ch = db.get(SlChannel, m.channel_id) if m.channel_id else None
    sh = db.get(SlShift, m.shift_id) if m.shift_id else None
    if ch and not can_see(db, user, role, ch):
        raise HTTPException(404, "Message not found")
    if sh and (not _shift_visible(sh, loc, role) or (m.part == "manager" and not manages(role))):
        raise HTTPException(404, "Message not found")
    if not ch and not sh:
        raise HTTPException(404, "Message not found")
    return m, loc, role, ch, sh


def _files(db: Session, user: User, loc: Location, ids: list[str]) -> list[dict]:
    out = []
    for i in (ids or [])[:sl.MAX_FILES]:
        f = db.get(SlFile, i)
        if not f or f.location_id != loc.id or (f.message_id is None and f.created_by != user.id):
            raise HTTPException(422, "A photo or file could not be found. Add it again.")
        out.append({"id": f.id, "name": f.name, "type": f.content_type, "size": f.size})
    return out


def _attach(db: Session, files: list[dict], m: SlMessage) -> None:
    for f in files:
        row = db.get(SlFile, f["id"])
        if row and row.message_id is None:
            row.message_id = m.id


def _can_edit(m: SlMessage, user: User, role: str, sh: SlShift | None) -> str:
    """"own": the author's 15 minutes; "reason": a manager, with a reason; "": not allowed."""
    if m.deleted or m.announcement_id and not manages(role):
        return ""
    fresh = utcnow() - m.created_at <= timedelta(minutes=EDIT_MINUTES)
    if m.user_id == user.id and fresh and not (sh and sh.completed_at):
        return "own"
    return "reason" if manages(role) else ""


def msg_out(db: Session, m: SlMessage, user: User, role: str, sh: SlShift | None = None,
            names: dict | None = None) -> dict:
    lang = sl.prefs(db, user.id).language
    acks = m.acks or []
    names = names or {}
    return {"id": m.id, "channel_id": m.channel_id, "shift_id": m.shift_id, "part": m.part,
            "parent_id": m.parent_id, "announcement": bool(m.announcement_id),
            "user_id": m.user_id, "user_name": m.user_name,
            "user_role": ROLE_NAMES.get(m.user_role, m.user_role.title() if m.user_role else ""),
            "text": "" if m.deleted else m.text, "deleted": m.deleted,
            "tags": m.tags or [], "files": [] if m.deleted else (m.files or []),
            "mentions": [{"id": i, "name": names.get(i) or (db.get(User, i).name if db.get(User, i) else "")}
                         for i in (m.mentions or [])],
            "urgent": m.urgent, "needs_ack": m.needs_ack, "ack_count": len(acks),
            "acked": any(a.get("user_id") == user.id for a in acks),
            "flagged": m.flagged, "flag_done": bool(m.flag_done_at),
            "flag_done_by_name": m.flag_done_by_name,
            "pinned": m.pinned, "pinned_by_name": m.pinned_by_name, "archived": m.archived,
            "link": m.link, "tasks": len(m.task_ids or []), "replies": m.replies,
            "created_at": _iso(m.created_at), "device_at": _iso(m.device_at),
            "edited_at": _iso(m.edited_at), "history": len(m.history or []),
            "mine": m.user_id == user.id, "can_edit": _can_edit(m, user, role, sh),
            "can_delete": manages(role) and not m.deleted,
            "translated": (m.translations or {}).get(lang) if lang else None,
            "client_id": m.client_id}


def _history(m: SlMessage, user: User, action: str, reason: str = "") -> None:
    h = list(m.history or [])
    h.append({"at": utcnow().isoformat(), "by_name": _who(user), "action": action,
              "text": m.text, "tags": m.tags or [], "reason": reason})
    m.history = h


def _mentions(db: Session, user: User, loc: Location, ids: list[str], ch: SlChannel | None,
              manager_only: bool) -> list[User]:
    out = []
    for i in dict.fromkeys(ids or []):
        u = db.get(User, i)
        r = sl.person_role(db, u, loc.id) if u else None
        if not r or u.id == user.id:
            continue
        if ch and not can_see(db, u, r, ch):
            continue
        if manager_only and not manages(r):
            continue
        out.append(u)
    return out[:20]


def _link_for(loc: Location, m: SlMessage) -> str:
    if m.channel_id:
        return f"shift-log/{loc.id}/chat/{m.channel_id}" + (f"/{m.parent_id}" if m.parent_id else "")
    return f"shift-log/{loc.id}/log"


def _preview(text: str, n: int = 140) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def _tell_urgent(db: Session, loc: Location, people: list[User], user: User, m: SlMessage,
                 where: str) -> None:
    """Urgent: everyone in the channel, in the app and by text where they chose it (SOP 8).
    Urgent and Safety messages always notify, even in quiet hours (SOP 7)."""
    texted = [u for u in people if sl.prefs(db, u.id).urgent_text and mobile(u.phone or "")]
    other = [u for u in people if u not in texted]
    msg = f"URGENT from {_who(user)} in {where}: {_preview(m.text)}"
    for group, text in ((texted, True), (other, False)):
        notices.notify(db, MODULE, loc.brand_id, loc.id, group, "urgent", msg,
                       link=_link_for(loc, m), key=f"sl-urgent:{m.id}", text=text, skip=user.id)


def _tell_message(db: Session, loc: Location, user: User, m: SlMessage, where: str,
                  people: list[User], mentioned: list[User]) -> None:
    if m.urgent or "safety" in (m.tags or []):
        _tell_urgent(db, loc, people, user, m, where)
    notices.notify(db, MODULE, loc.brand_id, loc.id, mentioned, "mention",
                   f"{_who(user)} mentioned you in {where}: {_preview(m.text)}",
                   link=_link_for(loc, m), key=f"sl-mention:{m.id}", skip=user.id)
    if m.parent_id:
        parent = db.get(SlMessage, m.parent_id)
        author = db.get(User, parent.user_id) if parent and parent.user_id else None
        if author and author not in mentioned:
            notices.notify(db, MODULE, loc.brand_id, loc.id, [author], "reply",
                           f"{_who(user)} replied to your message in {where}: {_preview(m.text)}",
                           link=_link_for(loc, m), key=f"sl-reply:{m.id}", skip=user.id)


# ----------------------------------------------------------------------------- the start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        brand = db.get(Brand, loc.brand_id)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "brand_name": brand.name if brand else "", "role": role_at(db, user, i, ids)})
    locs.sort(key=lambda x: (x["brand_name"], x["name"]))
    return {"locations": locs, "is_admin": is_admin(user)}


def _unread(db: Session, ch: SlChannel, user: User) -> int:
    m = db.get(SlMember, (ch.id, user.id))
    q = select(func.count(SlMessage.id)).where(
        SlMessage.channel_id == ch.id, SlMessage.deleted.is_(False),
        (SlMessage.user_id != user.id) | SlMessage.user_id.is_(None))
    if m and m.read_at:
        q = q.where(SlMessage.created_at > m.read_at)
    elif m is None or not m.read_at:
        q = q.where(SlMessage.created_at > max(ch.created_at, utcnow() - timedelta(days=14)))
    return db.scalar(q) or 0


def _dm_other(db: Session, ch: SlChannel, user: User) -> User | None:
    ids = db.scalars(select(SlMember.user_id).where(SlMember.channel_id == ch.id,
                                                    SlMember.member.is_(True)))
    for i in ids:
        if i != user.id:
            return db.get(User, i)
    return None


def channel_out(db: Session, ch: SlChannel, user: User, role: str, unread: bool = True) -> dict:
    title = ch.name
    other = None
    if ch.mode == "dm":
        o = _dm_other(db, ch, user)
        title = o.name if o else "Private chat"
        other = {"id": o.id, "name": o.name, "role": ROLE_NAMES.get(
            sl.person_role(db, o, ch.location_id) or "", "")} if o else None
    last = db.scalar(select(SlMessage).where(SlMessage.channel_id == ch.id,
                                             SlMessage.deleted.is_(False))
                     .order_by(SlMessage.created_at.desc()).limit(1))
    return {"id": ch.id, "name": title, "mode": ch.mode, "mode_name": sl.MODES[ch.mode],
            "default": ch.default_key, "archived": ch.archived, "other": other,
            "can_post": can_post(db, user, role, ch),
            "can_manage": manages(role) and ch.mode == "members",
            "unread": _unread(db, ch, user) if unread else 0,
            "last_at": _iso(ch.last_at),
            "last": {"user_name": last.user_name, "text": _preview(last.text, 80),
                     "at": _iso(last.created_at)} if last else None}


def _channels(db: Session, user: User, role: str, loc: Location, archived: bool = False) -> list[SlChannel]:
    ensure_channels(db, loc)
    rows = db.scalars(select(SlChannel).where(SlChannel.location_id == loc.id)
                      .order_by(SlChannel.created_at))
    out = [c for c in rows if can_see(db, user, role, c) and (c.archived == archived)]
    order = {k: i for i, (k, _, _) in enumerate(sl.DEFAULT_CHANNELS)}
    out.sort(key=lambda c: (c.mode == "dm", order.get(c.default_key or "", 9),
                            -(c.last_at or c.created_at).timestamp()))
    return out


def _last_handover(db: Session, loc: Location, user: User, role: str) -> dict | None:
    """The newest signed-off shift with a handover note (SOP 6: the next shift reads and
    acknowledges it)."""
    rows = db.scalars(select(SlShift).where(SlShift.location_id == loc.id,
                                            SlShift.completed_at.is_not(None),
                                            SlShift.day >= _today(loc) - timedelta(days=3))
                      .order_by(SlShift.completed_at.desc()).limit(6))
    for sh in rows:
        notes = list(db.scalars(select(SlMessage).where(
            SlMessage.shift_id == sh.id, SlMessage.part == "handover",
            SlMessage.parent_id.is_(None), SlMessage.deleted.is_(False),
            SlMessage.archived.is_(False)).order_by(SlMessage.created_at)))
        if not notes:
            continue
        return {"shift": shift_out(db, loc, sh, user, role, notes=False),
                "notes": [msg_out(db, n, user, role, sh) for n in notes]}
    return None


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    chans = _channels(db, user, role, loc)
    p = sl.prefs(db, user.id)
    unread_alerts = notices.notices_for(db, user, MODULE, loc.brand_id, loc.id, unread_only=True,
                                        limit=50)
    flagged = len(_flagged(db, loc, user, role)) if manages(role) else 0
    my_tasks = db.scalar(select(func.count(SlTask.id)).where(
        SlTask.location_id == loc.id, SlTask.user_id == user.id, SlTask.status == "open")) or 0
    open_tasks = (db.scalar(select(func.count(SlTask.id)).where(
        SlTask.location_id == loc.id, SlTask.status == "open")) or 0) if manages(role) else my_tasks
    hand = _last_handover(db, loc, user, role)
    people = [{"id": u.id, "name": u.name, "role": u.role, "role_name": ROLE_NAMES.get(u.role, ""),
               "can_dm": dm_allowed(role, u.role) and u.id != user.id}
              for u in people_at(db, loc.id)]
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city,
                         "brand_id": loc.brand_id},
            "me": {"id": user.id, "name": user.name},
            "role": role, "role_name": ROLE_NAMES[role], "day": _today(loc).isoformat(),
            "day_name": day_name(_today(loc)),
            "can": {"manage": manages(role), "write_log": writes_log(role),
                    "announce": role in ("admin", "owner"), "admin": role == "admin",
                    "repairs": is_on(db, loc.id, "checklist"),
                    "emergency": is_on(db, loc.id, "emergency_contacts")},
            "history_days": history_days(role),
            "shift_key": sl.current_shift_key(db, loc), "shifts": sl.shifts_for(db, loc.id),
            "channels": [channel_out(db, c, user, role) for c in chans],
            "counts": {"alerts": len(unread_alerts), "flagged": flagged, "my_tasks": my_tasks,
                       "tasks": open_tasks,
                       "unread": sum(1 for c in chans if _unread(db, c, user)),
                       "handover": 1 if hand and not hand["shift"]["acked"]
                       and hand["shift"]["completed_by_id"] != user.id else 0},
            "last_handover": hand, "people": people,
            "tags": TAGS, "parts": PARTS, "languages": LANGUAGES, "edit_minutes": EDIT_MINUTES,
            "prefs": prefs_out(db, user), "translate_ready": sl.translate_ready(),
            "email_ready": email_ready(), "text_ready": text_ready(),
            "has_language": bool(p.language)}


# ----------------------------------------------------------------------------- the shift log

def shift_out(db: Session, loc: Location, sh: SlShift | None, user: User, role: str,
              conf: dict | None = None, day: date | None = None, notes: bool = True,
              archived: bool = False) -> dict:
    now = utcnow()
    if sh:
        end = sl.shift_end(loc, sh)
        acks = sh.acks or []
        out = {"id": sh.id, "key": sh.shift_key, "name": sh.shift_name, "day": sh.day.isoformat(),
               "day_name": day_name(sh.day), "end": sh.end_time,
               "end_label": clock(loc, end) if end else "",
               "completed": bool(sh.completed_at), "completed_at": _iso(sh.completed_at),
               "completed_by_name": sh.completed_by_name, "completed_by_id": sh.completed_by,
               "late": bool(end and now > end and not sh.completed_at),
               "acks": [{"name": a.get("name"), "at": a.get("at")} for a in acks],
               "acked": any(a.get("user_id") == user.id for a in acks),
               "reopened": sh.reopened or []}
    else:
        end = sl.shift_end(loc, conf, day)
        out = {"id": None, "key": conf["key"], "name": conf["name"], "day": day.isoformat(),
               "day_name": day_name(day), "end": conf.get("end", ""),
               "end_label": clock(loc, end) if end else "", "completed": False,
               "completed_at": None, "completed_by_name": "", "completed_by_id": None,
               "late": bool(end and now > end), "acks": [], "acked": False, "reopened": []}
    if notes:
        rows = []
        if sh:
            q = select(SlMessage).where(SlMessage.shift_id == sh.id, SlMessage.parent_id.is_(None))
            if not manages(role):
                q = q.where(SlMessage.part != "manager", SlMessage.archived.is_(False))
            elif not archived:
                q = q.where(SlMessage.archived.is_(False))
            rows = list(db.scalars(q.order_by(SlMessage.created_at)))
        out["notes"] = [msg_out(db, m, user, role, sh) for m in rows]
        out["can_write"] = writes_log(role) and (not out["completed"] or manages(role))
        out["can_sign_off"] = writes_log(role) and not out["completed"]
    return out


@router.get("/log")
def get_log(location_id: str, day: date | None = None, archived: bool = False,
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    today = _today(loc)
    day = day or today
    if day > today:
        raise HTTPException(422, "That day has not started yet")
    days = history_days(role)
    if days is not None and day < today - timedelta(days=days):
        raise HTTPException(403, f"Staff and supervisors see the last {days} days of the shift log")
    conf = sl.shifts_for(db, loc.id)
    have = {s.shift_key: s for s in db.scalars(select(SlShift).where(
        SlShift.location_id == loc.id, SlShift.day == day))}
    shifts = []
    for c in conf:
        shifts.append(shift_out(db, loc, have.pop(c["key"], None), user, role, c, day,
                                archived=archived and manages(role)))
    for sh in sorted(have.values(), key=lambda s: s.position):  # a shift that was renamed since
        shifts.append(shift_out(db, loc, sh, user, role, archived=archived and manages(role)))
    pinned = []
    q = select(SlMessage).where(SlMessage.location_id == loc.id, SlMessage.shift_id.is_not(None),
                                SlMessage.pinned.is_(True), SlMessage.deleted.is_(False),
                                SlMessage.archived.is_(False))
    if not manages(role):
        q = q.where(SlMessage.part != "manager")
    for m in db.scalars(q.order_by(SlMessage.created_at.desc()).limit(20)):
        sh = db.get(SlShift, m.shift_id)
        if sh and _shift_visible(sh, loc, role):
            pinned.append({**msg_out(db, m, user, role, sh), "shift_name": sh.shift_name,
                           "day_name": day_name(sh.day)})
    oldest = today - timedelta(days=days) if days is not None else today - timedelta(days=sl.KEEP_DAYS)
    return {"day": day.isoformat(), "day_name": day_name(day), "today": today.isoformat(),
            "prev": (day - timedelta(days=1)).isoformat() if day > oldest else None,
            "next": (day + timedelta(days=1)).isoformat() if day < today else None,
            "shifts": shifts, "pinned": pinned,
            "current": sl.current_shift_key(db, loc) if day == today else None}


class NoteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    day: date | None = None
    shift_key: str = Field("", max_length=30)  # not needed for a reply: it goes on the note's shift
    part: str = "log"
    text: str = Field("", max_length=4000)
    tags: list[str] = []
    files: list[str] = []
    mentions: list[str] = []
    flagged: bool = False
    urgent: bool = False
    needs_ack: bool = False
    parent_id: str | None = None
    client_id: str | None = Field(None, max_length=60)
    device_at: float | None = None


def _existing(db: Session, client_id: str | None, user: User) -> SlMessage | None:
    if not client_id:
        return None
    m = db.scalar(select(SlMessage).where(SlMessage.client_id == client_id))
    if m and m.user_id != user.id:
        raise HTTPException(409, "Send it again")
    return m


@router.post("/log/notes")
def add_note(body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    done = _existing(db, body.client_id, user)
    if done:
        return msg_out(db, done, user, role, db.get(SlShift, done.shift_id))
    _need(writes_log(role), "Staff read the shift log. Post in the team chat, or ask a "
                            "supervisor or manager to add it.")
    parent = None
    if body.parent_id:  # a reply goes on the note's own shift
        parent, _, _, _, sh = _message(db, user, body.parent_id)
        if not sh or parent.parent_id or parent.location_id != loc.id:
            raise HTTPException(404, "Note not found")
        day = sh.day
    else:
        if body.part not in PARTS:
            raise HTTPException(422, "Choose shift note, handover note or manager log")
        if body.part == "manager":
            _need(manages(role), "Only managers, owners and Corporate write the manager log")
        day = body.day or _today(loc)
        try:
            sh = sl.get_shift(db, loc, day, body.shift_key)
        except ValueError as e:
            raise HTTPException(422, str(e))
    today = _today(loc)
    if day > today or (not manages(role) and day < today - timedelta(days=1)):
        raise HTTPException(422, "Notes go on today's log" + (" or yesterday's" if not manages(role) else ""))
    if not body.text and not body.files:
        raise HTTPException(422, "Write the note, or add a photo")
    if sh.completed_at and not manages(role):
        raise HTTPException(409, f"The {sh.shift_name} shift log is signed off. A manager can "
                                 "still add to it.")
    files = _files(db, user, loc, body.files)
    now = utcnow()
    part = parent.part if parent else body.part
    m = SlMessage(brand_id=loc.brand_id, location_id=loc.id, shift_id=sh.id, part=part,
                  parent_id=parent.id if parent else None, user_id=user.id, user_name=_who(user),
                  user_role=role, text=body.text, tags=_tags(body.tags), files=files,
                  mentions=[], urgent=body.urgent, needs_ack=body.needs_ack, acks=[],
                  flagged=body.flagged and not parent, history=[], task_ids=[], translations={},
                  client_id=body.client_id, created_at=now,
                  device_at=device_time(body.device_at, now))
    mentioned = _mentions(db, user, loc, body.mentions, None, part == "manager")
    m.mentions = [u.id for u in mentioned]
    db.add(m)
    db.flush()
    _attach(db, files, m)
    if parent:
        parent.replies = (parent.replies or 0) + 1
    where = f"the {PARTS[part].lower()} ({sh.shift_name}, {day_name(day)})"
    readers = people_at(db, loc.id, ("manager", "owner")) if part == "manager" else people_at(db, loc.id)
    _tell_message(db, loc, user, m, where, readers, mentioned)
    if part == "handover" and not parent:
        notices.notify(db, MODULE, loc.brand_id, loc.id,
                       people_at(db, loc.id, ("manager", "owner", "supervisor")), "handover",
                       f"New handover note from {_who(user)} ({sh.shift_name}, {day_name(day)}): "
                       f"{_preview(m.text)}", link=f"shift-log/{loc.id}/log",
                       key=f"sl-handover:{m.id}", skip=user.id)
    if m.flagged:
        notices.notify(db, MODULE, loc.brand_id, loc.id, managers_of(db, loc.id), "flag",
                       f"Flagged for the manager by {_who(user)} ({sh.shift_name}): "
                       f"{_preview(m.text)}", link=f"shift-log/{loc.id}/flagged",
                       key=f"sl-flag:{m.id}", skip=user.id)
    db.commit()
    return msg_out(db, m, user, role, sh)


class SignOffIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    day: date | None = None
    shift_key: str = Field(min_length=1, max_length=30)
    handover: str = Field("", max_length=4000)


@router.post("/log/sign-off")
def sign_off(body: SignOffIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The person closing the shift marks the log complete (SOP 3 and 6)."""
    loc, role = _ctx(db, user, body.location_id)
    _need(writes_log(role), "A supervisor or manager signs off the shift log")
    today = _today(loc)
    day = body.day or today
    if day > today or day < today - timedelta(days=1):
        raise HTTPException(422, "Sign off today's or yesterday's shifts")
    try:
        sh = sl.get_shift(db, loc, day, body.shift_key)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if sh.completed_at:
        raise HTTPException(409, f"The {sh.shift_name} shift log is already signed off")
    now = utcnow()
    if body.handover:
        db.add(SlMessage(brand_id=loc.brand_id, location_id=loc.id, shift_id=sh.id,
                         part="handover", user_id=user.id, user_name=_who(user), user_role=role,
                         text=body.handover, tags=[], files=[], mentions=[], acks=[], history=[],
                         task_ids=[], translations={}, created_at=now))
        db.flush()
    handovers = list(db.scalars(select(SlMessage).where(
        SlMessage.shift_id == sh.id, SlMessage.part == "handover", SlMessage.parent_id.is_(None),
        SlMessage.deleted.is_(False), SlMessage.archived.is_(False)).order_by(SlMessage.created_at)))
    sh.completed_at, sh.completed_by, sh.completed_by_name = now, user.id, _who(user)
    text = "\n\n".join(h.text for h in handovers if h.text)
    ensure_channels(db, loc)
    ch = db.scalar(select(SlChannel).where(SlChannel.location_id == loc.id,
                                           SlChannel.default_key == "handover"))
    if ch and handovers:
        db.add(SlMessage(brand_id=loc.brand_id, location_id=loc.id, channel_id=ch.id,
                         user_id=user.id, user_name=_who(user), user_role=role,
                         text=f"Handover from the {sh.shift_name} shift ({day_name(day)}):\n{text}",
                         tags=[], files=[], mentions=[], acks=[], history=[], task_ids=[],
                         translations={}, link={"module": "shift_log", "id": sh.id,
                                                "label": f"{sh.shift_name} shift log"},
                         created_at=now))
        sl.touch_channel(db, ch.id, now)
    notices.notify(db, MODULE, loc.brand_id, loc.id,
                   people_at(db, loc.id, ("manager", "owner", "supervisor")), "handover",
                   f"{sh.shift_name} shift log signed off by {_who(user)} ({day_name(day)})."
                   + (f" Handover: {_preview(text)}" if text else " No handover note."),
                   link=f"shift-log/{loc.id}/log", key=f"sl-signoff:{sh.id}:{now:%H%M%S}",
                   skip=user.id)
    audit(db, user, "sign_off", "shift_log", sh.id,
          f"{sh.shift_name} shift log signed off ({day_name(day)})", location_id=loc.id)
    db.commit()
    return shift_out(db, loc, sh, user, role)


class ReasonIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


def _shift(db: Session, user: User, shift_id: str) -> tuple[SlShift, Location, str]:
    sh = db.get(SlShift, shift_id)
    role = role_at(db, user, sh.location_id) if sh else None
    if not sh or not role:
        raise HTTPException(404, "Shift not found")
    loc = db.get(Location, sh.location_id)
    if not _shift_visible(sh, loc, role):
        raise HTTPException(404, "Shift not found")
    return sh, loc, role


@router.post("/log/shifts/{shift_id}/reopen")
def reopen(shift_id: str, body: ReasonIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    sh, loc, role = _shift(db, user, shift_id)
    _need(manages(role), "Only a manager can open a signed-off shift log again")
    if not sh.completed_at:
        raise HTTPException(409, "This shift log is not signed off")
    sh.reopened = list(sh.reopened or []) + [{"at": utcnow().isoformat(), "by_name": _who(user),
                                              "reason": body.reason,
                                              "was_by": sh.completed_by_name}]
    sh.completed_at, sh.completed_by, sh.completed_by_name = None, None, ""
    audit(db, user, "reopen", "shift_log", sh.id, f"{sh.shift_name} shift log ({day_name(sh.day)}) "
          f"opened again: {body.reason}", location_id=loc.id)
    db.commit()
    return shift_out(db, loc, sh, user, role)


@router.post("/log/shifts/{shift_id}/ack")
def ack_shift(shift_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The next shift acknowledges the handover (SOP 6)."""
    sh, loc, role = _shift(db, user, shift_id)
    if not sh.completed_at:
        raise HTTPException(409, "The shift log is acknowledged once it is signed off")
    acks = list(sh.acks or [])
    if not any(a.get("user_id") == user.id for a in acks):
        acks.append({"user_id": user.id, "name": _who(user), "at": utcnow().isoformat()})
        sh.acks = acks
        db.commit()
    return shift_out(db, loc, sh, user, role)


def _flagged(db: Session, loc: Location, user: User, role: str) -> list[SlMessage]:
    rows = db.scalars(select(SlMessage).where(
        SlMessage.location_id == loc.id, SlMessage.flagged.is_(True),
        SlMessage.flag_done_at.is_(None), SlMessage.deleted.is_(False))
        .order_by(SlMessage.created_at.desc()).limit(200))
    out = []
    for m in rows:
        ch = db.get(SlChannel, m.channel_id) if m.channel_id else None
        if ch and not can_see(db, user, role, ch):
            continue
        out.append(m)
    return out


def _where(db: Session, m: SlMessage) -> str:
    if m.channel_id:
        ch = db.get(SlChannel, m.channel_id)
        return f"#{ch.name}" if ch and ch.mode != "dm" else "Private chat"
    sh = db.get(SlShift, m.shift_id)
    return f"{PARTS.get(m.part, 'Note')}, {sh.shift_name} {day_name(sh.day)}" if sh else ""


@router.get("/flagged")
def flagged(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _leader(db, user, location_id)
    return [{**msg_out(db, m, user, role), "where": _where(db, m)}
            for m in _flagged(db, loc, user, role)]


class FlagIn(BaseModel):
    flagged: bool = True


@router.post("/messages/{message_id}/flag")
def flag(message_id: str, body: FlagIn, user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    """Supervisors flag items for the manager; the manager marks them done (SOP 2 and 6)."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(writes_log(role), "A supervisor or manager flags items for the manager")
    if m.deleted:
        raise HTTPException(409, "This message was removed")
    if body.flagged:
        if not m.flagged or m.flag_done_at:
            m.flagged, m.flag_done_at, m.flag_done_by_name = True, None, ""
            notices.notify(db, MODULE, loc.brand_id, loc.id, managers_of(db, loc.id), "flag",
                           f"Flagged for the manager by {_who(user)} ({_where(db, m)}): "
                           f"{_preview(m.text)}", link=f"shift-log/{loc.id}/flagged",
                           key=f"sl-flag:{m.id}:{utcnow():%Y%m%d%H%M%S}", skip=user.id)
    else:
        _need(manages(role), "The manager marks a flagged item done")
        m.flag_done_at, m.flag_done_by_name = utcnow(), _who(user)
    db.commit()
    return msg_out(db, m, user, role, sh)


# ----------------------------------------------------------------------------- the team chat

@router.get("/channels")
def channels(location_id: str, archived: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    if archived:
        _need(manages(role), "Archived channels are for managers and Corporate")
    return [channel_out(db, c, user, role) for c in _channels(db, user, role, loc, archived)]


class ChannelIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    name: str = Field(min_length=1, max_length=60)
    member_ids: list[str] = []


def _members(db: Session, loc: Location, ids: list[str]) -> list[User]:
    out = []
    for i in dict.fromkeys(ids):
        u = db.get(User, i)
        if not u or not person_role(db, u, loc.id) or is_admin(u):
            raise HTTPException(422, "Add people who work at this location")
        out.append(u)
    return out


def _name_free(db: Session, loc: Location, name: str, but: str | None = None) -> str:
    name = " ".join(name.lstrip("#").split())
    if not name:
        raise HTTPException(422, "Give the channel a name")
    for c in db.scalars(select(SlChannel).where(SlChannel.location_id == loc.id,
                                                SlChannel.mode != "dm")):
        if c.id != but and c.name.lower() == name.lower():
            raise HTTPException(409, f"There is already a channel called {c.name}")
    return name


@router.post("/channels")
def add_channel(body: ChannelIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only managers add channels (SOP 4), e.g. Kitchen, Front Counter, Delivery."""
    loc, role = _leader(db, user, body.location_id)
    ensure_channels(db, loc)
    name = _name_free(db, loc, body.name)
    members = _members(db, loc, body.member_ids)
    ch = SlChannel(brand_id=loc.brand_id, location_id=loc.id, name=name, mode="members",
                   created_by_name=_who(user))
    db.add(ch)
    db.flush()
    for u in members:
        db.add(SlMember(channel_id=ch.id, user_id=u.id, member=True))
    audit(db, user, "create", "chat_channel", ch.id, f"Channel #{name} made with "
          f"{len(members)} people", location_id=loc.id)
    db.commit()
    return channel_out(db, ch, user, role)


class ChannelEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str | None = Field(None, max_length=60)
    member_ids: list[str] | None = None
    archived: bool | None = None


@router.get("/channels/{channel_id}")
def channel_detail(channel_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ch, loc, role = _channel(db, user, channel_id)
    people = channel_people(db, ch)
    return {**channel_out(db, ch, user, role, unread=False),
            "members": [{"id": u.id, "name": u.name, "role_name": ROLE_NAMES.get(
                person_role(db, u, loc.id) or "", "")} for u in people],
            "pinned": [msg_out(db, m, user, role) for m in db.scalars(select(SlMessage).where(
                SlMessage.channel_id == ch.id, SlMessage.pinned.is_(True),
                SlMessage.deleted.is_(False)).order_by(SlMessage.created_at.desc()))]}


@router.put("/channels/{channel_id}")
def edit_channel(channel_id: str, body: ChannelEdit, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    ch, loc, role = _channel(db, user, channel_id)
    _need(manages(role), "Only a manager changes channels")
    if ch.mode == "dm" or ch.default_key:
        raise HTTPException(409, "The location's own channels and private chats cannot be changed")
    what = []
    if body.name is not None and body.name.strip() != ch.name:
        ch.name = _name_free(db, loc, body.name, ch.id)
        what.append(f"renamed #{ch.name}")
    if body.member_ids is not None:
        new = {u.id for u in _members(db, loc, body.member_ids)}
        rows = {m.user_id: m for m in db.scalars(select(SlMember).where(SlMember.channel_id == ch.id))}
        for uid_, m in rows.items():
            if m.member and uid_ not in new:
                m.member = False
        for uid_ in new:
            if uid_ in rows:
                rows[uid_].member = True
            else:
                db.add(SlMember(channel_id=ch.id, user_id=uid_, member=True))
        what.append(f"{len(new)} people")
    if body.archived is not None and body.archived != ch.archived:
        ch.archived = body.archived
        what.append("archived" if ch.archived else "brought back")
    if what:
        audit(db, user, "update", "chat_channel", ch.id, f"Channel #{ch.name}: " + ", ".join(what),
              location_id=loc.id)
    db.commit()
    return channel_detail(ch.id, user, db)


@router.get("/channels/{channel_id}/messages")
def messages(channel_id: str, before: datetime | None = None, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    ch, loc, role = _channel(db, user, channel_id)
    q = select(SlMessage).where(SlMessage.channel_id == ch.id, SlMessage.parent_id.is_(None))
    if before:
        q = q.where(SlMessage.created_at < before)
    rows = list(db.scalars(q.order_by(SlMessage.created_at.desc()).limit(PAGE + 1)))
    more = len(rows) > PAGE
    rows = list(reversed(rows[:PAGE]))
    if not before:
        sl.mark_read(db, ch, user)
        db.commit()
    names = {u.id: u.name for u in people_at(db, loc.id)}
    return {"channel": channel_out(db, ch, user, role, unread=False), "more": more,
            "messages": [msg_out(db, m, user, role, names=names) for m in rows],
            "now": utcnow().isoformat()}


@router.get("/poll")
def poll(location_id: str, channel_id: str | None = None, after: datetime | None = None,
         user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every few seconds while the chat is open: new or changed messages in the open channel,
    unread counts and the alerts count."""
    loc, role = _ctx(db, user, location_id)
    now = utcnow()
    out = {"now": now.isoformat(), "messages": [], "replies": []}
    if channel_id:
        ch, _, _ = _channel(db, user, channel_id)
        if ch.location_id != loc.id:
            raise HTTPException(404, "Channel not found")
        after = after or now - timedelta(minutes=2)
        rows = db.scalars(select(SlMessage).where(
            SlMessage.channel_id == ch.id,
            (SlMessage.created_at > after) | (SlMessage.edited_at > after))
            .order_by(SlMessage.created_at).limit(200))
        names = {u.id: u.name for u in people_at(db, loc.id)}
        for m in rows:
            (out["replies"] if m.parent_id else out["messages"]).append(
                msg_out(db, m, user, role, names=names))
        sl.mark_read(db, ch, user, now)
        db.commit()
    chans = _channels(db, user, role, loc)
    out["channels"] = [{"id": c.id, "unread": _unread(db, c, user), "last_at": _iso(c.last_at)}
                       for c in chans]
    out["alerts"] = len(notices.notices_for(db, user, MODULE, loc.brand_id, loc.id,
                                            unread_only=True, limit=50))
    return out


@router.get("/messages/{message_id}/thread")
def thread(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, loc, role, ch, sh = _message(db, user, message_id)
    if m.parent_id:
        m, loc, role, ch, sh = _message(db, user, m.parent_id)
    names = {u.id: u.name for u in people_at(db, loc.id)}
    replies = db.scalars(select(SlMessage).where(SlMessage.parent_id == m.id)
                         .order_by(SlMessage.created_at))
    return {"message": msg_out(db, m, user, role, sh, names),
            "replies": [msg_out(db, r, user, role, sh, names) for r in replies],
            "where": _where(db, m),
            "can_reply": (can_post(db, user, role, ch) and ch.mode != "announce") if ch
            else writes_log(role) and (not sh.completed_at or manages(role))}


class MessageIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field("", max_length=4000)
    parent_id: str | None = None
    urgent: bool = False
    needs_ack: bool = False
    tags: list[str] = []
    files: list[str] = []
    mentions: list[str] = []
    client_id: str | None = Field(None, max_length=60)
    device_at: float | None = None


@router.post("/channels/{channel_id}/messages")
def post_message(channel_id: str, body: MessageIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    ch, loc, role = _channel(db, user, channel_id)
    done = _existing(db, body.client_id, user)
    if done:
        return msg_out(db, done, user, role)
    if ch.archived:
        raise HTTPException(409, "This channel is archived")
    if ch.mode == "announce":
        _need(role in ("admin", "owner") and not body.parent_id,
              "Announcements are one-way: tap Acknowledge to say you have read it")
    _need(can_post(db, user, role, ch), "You are not in this channel")
    if not body.text and not body.files:
        raise HTTPException(422, "Write a message, or add a photo or file")
    parent = None
    if body.parent_id:
        parent = db.get(SlMessage, body.parent_id)
        if not parent or parent.channel_id != ch.id or parent.parent_id:
            raise HTTPException(404, "Message not found")
    files = _files(db, user, loc, body.files)
    now = utcnow()
    mentioned = _mentions(db, user, loc, body.mentions, ch, False)
    m = SlMessage(brand_id=loc.brand_id, location_id=loc.id, channel_id=ch.id,
                  parent_id=parent.id if parent else None, user_id=user.id, user_name=_who(user),
                  user_role=role, text=body.text, tags=_tags(body.tags), files=files,
                  mentions=[u.id for u in mentioned], urgent=body.urgent,
                  needs_ack=body.needs_ack or ch.mode == "announce", acks=[], history=[],
                  task_ids=[], translations={}, client_id=body.client_id, created_at=now,
                  device_at=device_time(body.device_at, now))
    db.add(m)
    db.flush()
    _attach(db, files, m)
    if parent:
        parent.replies = (parent.replies or 0) + 1  # the poll sends the reply; the screen counts it
    sl.touch_channel(db, ch.id, now)
    sl.mark_read(db, ch, user, now)
    where = "a private chat" if ch.mode == "dm" else f"#{ch.name}"
    _tell_message(db, loc, user, m, where, channel_people(db, ch), mentioned)
    db.commit()
    return msg_out(db, m, user, role)


class DmIn(BaseModel):
    location_id: str
    user_id: str


@router.post("/dm")
def open_dm(body: DmIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A private chat (SOP 4 and 7): never between two staff members."""
    loc, role = _ctx(db, user, body.location_id)
    other = db.get(User, body.user_id)
    other_role = person_role(db, other, loc.id) if other else None
    if not other_role or other.id == user.id:
        raise HTTPException(404, "Person not found at this location")
    _need(dm_allowed(role, other_role), "Private chats are between managers and owners, or a "
                                        "manager or owner and a staff member. Use a channel.")
    key = sl.dm_key(loc.id, user.id, other.id)
    ch = db.scalar(select(SlChannel).where(SlChannel.dm_key == key))
    if not ch:
        ch = SlChannel(brand_id=loc.brand_id, location_id=loc.id, name="Private chat", mode="dm",
                       dm_key=key, created_by_name=_who(user))
        db.add(ch)
        db.flush()
        db.add(SlMember(channel_id=ch.id, user_id=user.id, member=True))
        db.add(SlMember(channel_id=ch.id, user_id=other.id, member=True))
        db.commit()
    return channel_out(db, ch, user, role)


# ----------------------------------------------------------------------------- message actions

class EditIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field("", max_length=4000)
    tags: list[str] | None = None
    reason: str = Field("", max_length=500)


@router.put("/messages/{message_id}")
def edit_message(message_id: str, body: EditIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """People edit their own message for 15 minutes; after that, or after the shift is signed
    off, only a manager can, with a reason (SOP 7). The history keeps every version."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    how = _can_edit(m, user, role, sh)
    if not how:
        raise HTTPException(403, f"You can change your own message for {EDIT_MINUTES} minutes"
                            + (" (and only until the shift is signed off)" if sh else "")
                            + ". After that, ask a manager.")
    if how == "reason" and not body.reason:
        raise HTTPException(422, "Write why it is being changed")
    if not body.text and not m.files:
        raise HTTPException(422, "The message cannot be empty. A manager can remove it.")
    if body.text == m.text and (body.tags is None or _tags(body.tags) == (m.tags or [])):
        return msg_out(db, m, user, role, sh)
    _history(m, user, "edited", body.reason)
    m.text = body.text
    if body.tags is not None:
        m.tags = _tags(body.tags)
    m.edited_at, m.translations = utcnow(), {}
    if how == "reason":
        audit(db, user, "update", "chat_message", m.id, f"Changed a message by {m.user_name} "
              f"({_where(db, m)}): {body.reason}", location_id=loc.id)
    db.commit()
    return msg_out(db, m, user, role, sh)


@router.delete("/messages/{message_id}")
def delete_message(message_id: str, reason: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Staff cannot delete messages; a manager removes one with a reason, and it shows in the
    history (SOP 7)."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(manages(role), "Only a manager can remove a message. You can change your own for "
                         f"{EDIT_MINUTES} minutes.")
    reason = reason.strip()[:500]
    if not reason:
        raise HTTPException(422, "Write why it is being removed")
    if m.deleted:
        return msg_out(db, m, user, role, sh)
    _history(m, user, "removed", reason)
    m.deleted, m.edited_at, m.pinned = True, utcnow(), False
    audit(db, user, "delete", "chat_message", m.id, f"Removed a message by {m.user_name} "
          f"({_where(db, m)}): {reason}", location_id=loc.id)
    db.commit()
    return msg_out(db, m, user, role, sh)


@router.get("/messages/{message_id}/history")
def history(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(manages(role) or m.user_id == user.id, "Managers see the history of a message")
    return {"current": "" if m.deleted else m.text, "deleted": m.deleted,
            "history": list(reversed(m.history or []))}


class PinIn(BaseModel):
    pinned: bool = True


@router.post("/messages/{message_id}/pin")
def pin(message_id: str, body: PinIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(manages(role), "A manager pins messages")
    if m.parent_id:
        raise HTTPException(422, "Pin the first message of a thread")
    m.pinned = body.pinned and not m.deleted
    m.pinned_by_name = _who(user) if m.pinned else ""
    db.commit()
    return msg_out(db, m, user, role, sh)


class ArchiveIn(BaseModel):
    archived: bool = True


@router.post("/messages/{message_id}/archive")
def archive(message_id: str, body: ArchiveIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """A manager archives a note: it leaves the log but stays searchable (SOP 2 and 9)."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(manages(role), "A manager archives notes")
    m.archived = body.archived
    if m.archived:
        m.pinned = False
    audit(db, user, "archive" if m.archived else "restore", "chat_message", m.id,
          f"{'Archived' if m.archived else 'Brought back'} a note by {m.user_name} ({_where(db, m)})",
          location_id=loc.id)
    db.commit()
    return msg_out(db, m, user, role, sh)


@router.post("/messages/{message_id}/ack")
def ack(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, loc, role, ch, sh = _message(db, user, message_id)
    if m.deleted:
        raise HTTPException(409, "This message was removed")
    acks = list(m.acks or [])
    if not any(a.get("user_id") == user.id for a in acks):
        acks.append({"user_id": user.id, "name": _who(user), "at": utcnow().isoformat()})
        m.acks = acks
        db.commit()
    return msg_out(db, m, user, role, sh)


@router.get("/messages/{message_id}/seen")
def seen(message_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read receipts: who has seen it, who acknowledged it (SOP 4)."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    acks = {a.get("user_id"): a for a in (m.acks or [])}
    out_seen, out_not = [], []
    if ch:
        for u in channel_people(db, ch):
            if u.id == m.user_id:
                continue
            r = db.get(SlMember, (ch.id, u.id))
            row = {"name": u.name, "at": _iso(r.read_at) if r and r.read_at else None,
                   "acked_at": acks.get(u.id, {}).get("at")}
            (out_seen if r and r.read_at and r.read_at >= m.created_at else out_not).append(row)
    else:
        out_seen = [{"name": a.get("name"), "at": a.get("at"), "acked_at": a.get("at")}
                    for a in acks.values()]
    return {"seen": out_seen, "not_seen": out_not, "needs_ack": m.needs_ack,
            "acks": [{"name": a.get("name"), "at": a.get("at")} for a in acks.values()]}


class TranslateIn(BaseModel):
    language: str | None = None


@router.post("/messages/{message_id}/translate")
def translate(message_id: str, body: TranslateIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """Show a message in the reader's language (SOP 4), when translation is set up."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    lang = body.language or sl.prefs(db, user.id).language
    if lang not in LANGUAGES:
        raise HTTPException(422, "Choose your language first, under My settings")
    if not sl.translate_ready():
        raise HTTPException(409, "Translation is not set up yet. Whoever looks after the app "
                                 "adds GOOGLE_TRANSLATE_KEY in Vercel.")
    if m.deleted or not m.text:
        raise HTTPException(409, "Nothing to translate")
    cached = (m.translations or {}).get(lang)
    if not cached:
        try:
            cached = sl.translate(m.text, lang)
        except Exception as e:  # noqa: BLE001
            sl.log.warning("Translation failed: %s", type(e).__name__)
            raise HTTPException(502, "The translation service did not answer. Try again later.")
        m.translations = {**(m.translations or {}), lang: cached}
        db.commit()
    return {"language": lang, "language_name": LANGUAGES[lang], "text": cached}


# ----------------------------------------------------------------------------- tasks

class TaskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str = "task"          # task / repair
    user_id: str | None = None
    due: str = ""               # "YYYY-MM-DDTHH:MM", at the location
    text: str = Field(min_length=1, max_length=1000)


def task_out(db: Session, t: SlTask, loc: Location, user: User, role: str) -> dict:
    now = utcnow()
    return {"id": t.id, "text": t.text, "user_id": t.user_id, "user_name": t.user_name,
            "due_at": _iso(t.due_at),
            "due_label": _local_label(loc, t.due_at) if t.due_at else "",
            "status": t.status, "overdue": bool(t.status == "open" and t.due_at and now > t.due_at),
            "done_at": _iso(t.done_at), "done_by_name": t.done_by_name, "done_note": t.done_note,
            "message_id": t.message_id, "created_at": _iso(t.created_at),
            "created_by_name": t.created_by_name,
            "can_close": t.user_id == user.id or manages(role)}


def _local_label(loc: Location, dt: datetime) -> str:
    here = as_utc(dt).astimezone(zone(loc))
    return f"{here:%a %b} {here.day}, {here:%I:%M %p}".replace(" 0", " ")


@router.post("/messages/{message_id}/task")
def make_task(message_id: str, body: TaskIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """Turn a note or message into a task in one click (SOP 5): a task for a person with a due
    time, or an item on the Repair List (Checklist module)."""
    m, loc, role, ch, sh = _message(db, user, message_id)
    _need(manages(role), "A manager turns notes into tasks")
    now = utcnow()
    if body.kind == "repair":
        _need(is_on(db, loc.id, "checklist"), "The Repair List is in the Checklist module, "
                                              "which is not on at this location")
        key = f"sl:{m.id}"
        item = db.scalar(select(RepairItem).where(RepairItem.source_key == key))
        if not item:
            item = RepairItem(brand_id=loc.brand_id, location_id=loc.id, source="shift_log",
                              source_id=m.id, source_key=key, source_name=_where(db, m),
                              what=body.text[:300], note=m.text[:2000],
                              photos=[], created_by=user.id, created_by_name=_who(user))
            db.add(item)
            db.flush()
        m.task_ids = list(m.task_ids or []) + [f"repair:{item.id}"]
        audit(db, user, "create", "repair_item", item.id, f"Repair from the shift log: {body.text}",
              location_id=loc.id)
        db.commit()
        return {"kind": "repair", "id": item.id, "message": msg_out(db, m, user, role, sh)}
    if body.kind != "task":
        raise HTTPException(422, "Choose a task or the Repair List")
    who = db.get(User, body.user_id or "")
    if not who or not person_role(db, who, loc.id) or is_admin(who):
        raise HTTPException(422, "Choose who does it")
    due = None
    if body.due:
        try:
            d, t = body.due.split("T")
            due = at_local(loc, date.fromisoformat(d), t[:5])
            if t[:5] < "04:00":  # at_local counts 1 AM as the night of the day before
                due -= timedelta(days=1)
        except (ValueError, TypeError):
            raise HTTPException(422, "Choose the date and time it is due")
    t = SlTask(brand_id=loc.brand_id, location_id=loc.id, message_id=m.id, text=body.text,
               user_id=who.id, user_name=who.name, due_at=due, created_by_name=_who(user),
               created_at=now)
    db.add(t)
    db.flush()
    m.task_ids = list(m.task_ids or []) + [t.id]
    notices.notify(db, MODULE, loc.brand_id, loc.id, [who], "task",
                   f"New task from {_who(user)}: {_preview(body.text)}"
                   + (f" (due {_local_label(loc, due)})" if due else ""),
                   link=f"shift-log/{loc.id}/tasks", key=f"sl-task:{t.id}")
    audit(db, user, "create", "chat_task", t.id, f"Task for {who.name}: {body.text}",
          location_id=loc.id)
    db.commit()
    return {"kind": "task", "id": t.id, "task": task_out(db, t, loc, user, role),
            "message": msg_out(db, m, user, role, sh)}


@router.get("/tasks")
def tasks(location_id: str, mine: bool = False, done: bool = False,
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    q = select(SlTask).where(SlTask.location_id == loc.id,
                             SlTask.status == ("done" if done else "open"))
    if mine or not manages(role):
        q = q.where(SlTask.user_id == user.id)
    if done:
        q = q.where(SlTask.done_at >= utcnow() - timedelta(days=30))
    rows = db.scalars(q.order_by(SlTask.due_at.is_(None), SlTask.due_at, SlTask.created_at.desc())
                      .limit(300))
    return [task_out(db, t, loc, user, role) for t in rows]


class TaskDoneIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    status: str = "done"
    note: str = Field("", max_length=1000)


@router.put("/tasks/{task_id}")
def close_task(task_id: str, body: TaskDoneIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    t = db.get(SlTask, task_id)
    role = role_at(db, user, t.location_id) if t else None
    if not t or not role or (t.user_id != user.id and not manages(role)):
        raise HTTPException(404, "Task not found")
    loc = db.get(Location, t.location_id)
    if body.status == "done":
        t.status, t.done_at, t.done_by_name, t.done_note = "done", utcnow(), _who(user), body.note
    elif body.status == "open":
        t.status, t.done_at, t.done_by_name = "open", None, ""
    else:
        raise HTTPException(422, "Mark it done or open")
    db.commit()
    return task_out(db, t, loc, user, role)


# ----------------------------------------------------------------------------- announcements

class AnnounceIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    brand_id: str | None = None
    location_ids: list[str] = Field(min_length=1)
    text: str = Field(min_length=1, max_length=4000)
    needs_ack: bool = True


def announce(db: Session, user: User | None, brand_id: str, location_ids: list[str], text: str,
             needs_ack: bool = True, source: str = "") -> SlAnnouncement:
    """One message in each location's Announcements channel; everyone there is told in the app
    and by email (SOP 4 and 8). Also used by the Marketing module. The caller commits."""
    now = utcnow()
    by_name = _who(user) if user else "Corporate"
    a = SlAnnouncement(brand_id=brand_id, location_ids=location_ids, text=text,
                       needs_ack=needs_ack, source=source, created_by=user.id if user else None,
                       created_by_name=by_name, created_at=now)
    db.add(a)
    db.flush()
    for lid in location_ids:
        loc = db.get(Location, lid)
        ensure_channels(db, loc)
        ch = db.scalar(select(SlChannel).where(SlChannel.location_id == lid,
                                               SlChannel.default_key == "announcements"))
        db.add(SlMessage(brand_id=brand_id, location_id=lid, channel_id=ch.id,
                         announcement_id=a.id, user_id=user.id if user else None,
                         user_name=by_name,
                         user_role=("admin" if user and is_admin(user) else user.role) if user else "admin",
                         text=text, tags=[], files=[], mentions=[], needs_ack=needs_ack, acks=[],
                         history=[], task_ids=[], translations={}, created_at=now))
        sl.touch_channel(db, ch.id, now)
        people = people_at(db, lid)
        emailed = [u for u in people if sl.prefs(db, u.id).announce_email]
        rest = [u for u in people if u not in emailed]
        msg = f"Announcement from {by_name}: {_preview(text, 300)}"
        for group, email in ((emailed, True), (rest, False)):
            notices.notify(db, MODULE, brand_id, lid, group, "announcement", msg,
                           link=f"shift-log/{lid}/chat/{ch.id}", key=f"sl-ann:{a.id}:{lid}",
                           email=email, subject=f"Announcement: {_preview(text, 60)}",
                           body=f"Announcement from {by_name} to {loc.name}:\n\n{text}",
                           skip=user.id if user else None)
    return a


@router.post("/announcements")
def post_announcement(body: AnnounceIn, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    """Corporate and owners post to one, several or all of their locations (SOP 2)."""
    ids = location_ids(db, user)
    chosen = list(dict.fromkeys(body.location_ids))
    brands = set()
    for lid in chosen:
        role = role_at(db, user, lid, ids)
        _need(role in ("admin", "owner"), "Corporate and owners post announcements")
        brands.add(db.get(Location, lid).brand_id)
    if len(brands) != 1:
        raise HTTPException(422, "Choose locations of one brand")
    a = announce(db, user, brands.pop(), chosen, body.text, body.needs_ack)
    audit(db, user, "create", "announcement", a.id, f"Announcement to {len(chosen)} location"
          f"{'s' if len(chosen) != 1 else ''}: {_preview(body.text, 120)}")
    db.commit()
    return {"id": a.id, "locations": len(chosen)}


@router.get("/announcements")
def list_announcements(location_id: str, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    """Who has acknowledged each announcement, location by location (Corporate and owners)."""
    loc, role = _ctx(db, user, location_id)
    _need(role in ("admin", "owner"), "Corporate and owners see the announcements report")
    ids = set(location_ids(db, user))
    rows = db.scalars(select(SlAnnouncement).where(SlAnnouncement.brand_id == loc.brand_id)
                      .order_by(SlAnnouncement.created_at.desc()).limit(50))
    out = []
    for a in rows:
        mine = [lid for lid in a.location_ids if lid in ids]
        if not mine:
            continue
        per = []
        for lid in mine:
            l2 = db.get(Location, lid)
            m = db.scalar(select(SlMessage).where(SlMessage.announcement_id == a.id,
                                                  SlMessage.location_id == lid))
            acked = {x.get("user_id"): x for x in (m.acks or [])} if m else {}
            # The person who posted it does not need to acknowledge it.
            people = [u for u in people_at(db, lid) if u.id != a.created_by]
            per.append({"location": l2.name if l2 else "", "people": len(people),
                        "acked": [{"name": u.name, "at": acked[u.id].get("at")}
                                  for u in people if u.id in acked],
                        "waiting": [u.name for u in people if u.id not in acked]})
        out.append({"id": a.id, "text": a.text, "created_at": _iso(a.created_at),
                    "by": a.created_by_name, "needs_ack": a.needs_ack, "source": a.source,
                    "locations": per})
    choices = [{"id": i, "name": db.get(Location, i).name} for i in location_ids(db, user)
               if role_at(db, user, i) in ("admin", "owner")
               and db.get(Location, i).brand_id == loc.brand_id]
    return {"announcements": out, "locations": sorted(choices, key=lambda x: x["name"])}


# ----------------------------------------------------------------------------- photos and files

@router.post("/files")
async def upload(request: Request, location_id: str, name: str = "",
                 content_type: str | None = Header(None), user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """A photo (made smaller on the phone first) or a file, up to 4 MB. It is kept with the
    message it is sent with."""
    loc, role = await run_in_threadpool(_ctx, db, user, location_id)
    data = await request.body()
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > sl.MAX_FILE_BYTES:
        raise HTTPException(413, "The file is larger than 4 MB")
    name = re.sub(r"[\\/\x00-\x1f]+", "", name or "").strip()[:200] or "file"
    kind = next((t for magic, t in IMAGE_MAGIC.items() if data.startswith(magic)), None)
    if not kind and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = "image/webp"
    if not kind:
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        kind = FILE_TYPES.get(ext)
        if not kind:
            raise HTTPException(422, "Send a photo, a PDF, a Word or Excel file, a short video "
                                     "or a text file")
        if ext == ".pdf" and not data.startswith(b"%PDF"):
            raise HTTPException(422, "That PDF could not be read")
    f = SlFile(brand_id=loc.brand_id, location_id=loc.id, name=name, content_type=kind,
               size=len(data), content=data, created_by=user.id)
    db.add(f)
    db.commit()
    return {"id": f.id, "name": f.name, "type": f.content_type, "size": f.size}


@router.get("/files/{file_id}")
def get_file(file_id: str, download: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    f = db.get(SlFile, file_id)
    if not f:
        raise HTTPException(404, "File not found")
    if f.message_id:
        _message(db, user, f.message_id)  # the same checks as the message
    elif f.created_by != user.id:
        raise HTTPException(404, "File not found")
    inline = f.content_type.startswith("image/") or f.content_type == "application/pdf"
    safe = re.sub(r'[^A-Za-z0-9._ -]+', "", f.name).strip() or "file"
    return Response(f.content, media_type=f.content_type, headers={
        "Content-Disposition": f'{"attachment" if download or not inline else "inline"}; filename="{safe}"',
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


# ----------------------------------------------------------------------------- search

@router.get("/search")
def search(location_id: str, q: str = "", person: str = "", tag: str = "",
           date_from: date | None = None, date_to: date | None = None, where: str = "all",
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """By word, person, date or tag (SOP 4). Archived channels stay searchable for managers
    and Corporate (SOP 9)."""
    loc, role = _ctx(db, user, location_id)
    q, person = q.strip()[:100], person.strip()
    if not (q or person or tag or date_from or date_to):
        raise HTTPException(422, "Type a word, or choose a person, a tag or dates")
    query = select(SlMessage).where(SlMessage.location_id == loc.id, SlMessage.deleted.is_(False))
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(SlMessage.text.ilike(like, escape="\\"))
    if person:
        query = query.where(SlMessage.user_id == person)
    if date_from:
        query = query.where(SlMessage.created_at >= at_local(loc, date_from, "04:00"))
    if date_to:
        query = query.where(SlMessage.created_at < at_local(loc, date_to + timedelta(days=1), "04:00"))
    if where == "chat":
        query = query.where(SlMessage.channel_id.is_not(None))
    elif where == "log":
        query = query.where(SlMessage.shift_id.is_not(None))
    seen_ch: dict = {}
    seen_sh: dict = {}
    out = []
    for m in db.scalars(query.order_by(SlMessage.created_at.desc()).limit(600)):
        if tag and tag not in (m.tags or []):
            continue
        if m.channel_id:
            if m.channel_id not in seen_ch:
                ch = db.get(SlChannel, m.channel_id)
                ok = bool(ch and can_see(db, user, role, ch) and (not ch.archived or manages(role)))
                seen_ch[m.channel_id] = ok
            if not seen_ch[m.channel_id]:
                continue
        else:
            if m.part == "manager" and not manages(role):
                continue
            if m.shift_id not in seen_sh:
                sh = db.get(SlShift, m.shift_id)
                seen_sh[m.shift_id] = bool(sh and _shift_visible(sh, loc, role))
            if not seen_sh[m.shift_id] or (m.archived and not manages(role)):
                continue
        out.append({**msg_out(db, m, user, role), "where": _where(db, m),
                    "page": _link_for(loc, m) if m.channel_id else
                    f"shift-log/{loc.id}/log/{db.get(SlShift, m.shift_id).day.isoformat()}"})
        if len(out) >= 100:
            break
    return out


# ----------------------------------------------------------------------------- alerts and settings

@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    return [notices.notice_out(n, user) for n in
            notices.notices_for(db, user, MODULE, loc.brand_id, loc.id, limit=200)]


class ReadIn(BaseModel):
    location_id: str
    ids: list[int] | None = None


@router.post("/alerts/read")
def alerts_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, MODULE, body.ids, loc.brand_id, loc.id)}


def prefs_out(db: Session, user: User) -> dict:
    p = sl.prefs(db, user.id)
    return {"quiet_start": p.quiet_start, "quiet_end": p.quiet_end, "language": p.language,
            "urgent_text": p.urgent_text, "announce_email": p.announce_email,
            "phone": user.phone or "", "email": user.email}


class PrefsIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    quiet_start: str = ""
    quiet_end: str = ""
    language: str = ""
    urgent_text: bool = True
    announce_email: bool = True
    phone: str = Field("", max_length=40)


@router.get("/me/prefs")
def get_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return prefs_out(db, user)


@router.put("/me/prefs")
def put_prefs(body: PrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Quiet hours (Urgent and Safety messages still come), the language to translate into,
    and how this person is told (SOP 4, 7 and 8)."""
    if bool(body.quiet_start) != bool(body.quiet_end):
        raise HTTPException(422, "Set when quiet hours start and end, or neither")
    try:
        qs = sl.parse_hhmm(body.quiet_start).strftime("%H:%M") if body.quiet_start else ""
        qe = sl.parse_hhmm(body.quiet_end).strftime("%H:%M") if body.quiet_end else ""
    except ValueError as e:
        raise HTTPException(422, str(e))
    if body.language and body.language not in LANGUAGES:
        raise HTTPException(422, "Choose a language from the list")
    if body.phone and not mobile(body.phone):
        raise HTTPException(422, "Enter a 10-digit mobile number, for example 403-555-0123")
    p = db.get(SlPrefs, user.id)
    if not p:
        p = SlPrefs(user_id=user.id)
        db.add(p)
    p.quiet_start, p.quiet_end, p.language = qs, qe, body.language
    p.urgent_text, p.announce_email, p.updated_at = body.urgent_text, body.announce_email, utcnow()
    user.phone = body.phone or None
    db.commit()
    return prefs_out(db, user)


class SettingsIn(BaseModel):
    location_id: str
    shifts: list[dict]


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _leader(db, user, location_id)
    s = db.get(SlSettings, loc.id)
    return {"shifts": sl.shifts_for(db, loc.id), "updated_by_name": s.updated_by_name if s else "",
            "translate_ready": sl.translate_ready(), "email_ready": email_ready(),
            "text_ready": text_ready()}


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The location's shifts and when each one ends (the manager names them, SOP 3)."""
    loc, role = _leader(db, user, body.location_id)
    try:
        shifts = sl.clean_shifts(body.shifts)
    except ValueError as e:
        raise HTTPException(422, str(e))
    s = db.get(SlSettings, loc.id)
    if not s:
        s = SlSettings(location_id=loc.id)
        db.add(s)
    old = list(s.shifts or [])
    s.shifts, s.updated_at, s.updated_by_name = shifts, utcnow(), _who(user)
    audit(db, user, "update", "shift_log_settings", loc.id, "Shifts: " + ", ".join(
        f"{x['name']} (ends {x['end'] or '-'})" for x in shifts), old={"shifts": old},
        new={"shifts": shifts}, location_id=loc.id)
    db.commit()
    return get_settings(loc.id, user, db)

