"""Checklist rules (Phase 1 Task Management, module 1), following SOP - Checklist Module
(Opening, Closing and Mid-Shift): checklists and their versions, critical items locked by
Corporate, who does which checklist when, the status of each one, notifications, reminders and
escalation, and the 30-day records.

Who can do what at a location where the module is on:
- staff and supervisors: see and complete the checklists given to them, with photos and comments;
- managers: also build, import, export and publish the location's checklists, mark critical
  items, change a critical item locked by Corporate (only with a written reason), give
  checklists to people, review and sign off, and correct an entry with a reason;
- owners: everything a manager can do, at all their locations, and the dashboards;
- admins (Corporate): franchise templates with locked critical items, every location.
Accountants have no access.

Times: each location keeps its own clock (from its province). A business day ends at 4 AM, so a
closing checklist finished after midnight still counts for its night.
"""
import logging
import os
import re
import secrets
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .deps import is_admin, my_location_ids
from .models import (CkAlert, CkAnswer, CkAssignment, CkChecklist, CkRun, CkSettings, CkVersion,
                     Location, LocationModule, Photo, RepairItem, User, UserLocation, utcnow)
from .notify import app_url, email_ready, mobile, send_email, send_text, text_ready
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.checklist")

MODULE = "checklist"
KEEP_DAYS = 30               # records, photos and comments (SOP 13.4)
DAY_ENDS = time(4, 0)        # a business day ends at 4 AM (then it is Missed)
MAX_SECTIONS = 40
MAX_TASKS = 400
MAX_REMINDERS = 12           # "remind again" stops after this many

TYPES = {"opening": "Opening", "closing": "Closing", "mid_shift": "Mid-shift", "other": "Other",
         "inspection": "Inspection"}
KINDS = {"tick": "Tick", "number": "Number", "yesno": "Yes or No", "choice": "Choice from a list"}
STATUS_NAMES = {"not_started": "Not started", "in_progress": "In progress", "complete": "Complete",
                "issues": "Complete with issues", "overdue": "Overdue", "missed": "Missed",
                "sent_back": "Sent back"}
REVIEW_NAMES = {"": "Waiting for review", "approved": "Signed off", "sent_back": "Sent back"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
METHODS = {"email": "Email", "text": "Text message"}
DEFAULT_METHODS = ["email", "text"]      # SOP 9.5 and 18: both, and always in the app
ROLE_NAMES = {"admin": "Admin (Corporate)", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
# Other modules a checklist can open (SOP 16.3). Shown when that module is on at the location.
LINKS = {
    "cash_out": {"name": "Cash Out", "module": "cash_out", "page": "cash-out/cash_out"},
    "wastage": {"name": "Wastage Sheet", "module": "cash_out", "page": "cash-out/wastage"},
    "temperature_log": {"name": "Temperature Log", "module": "temperature_log",
                        "page": "temperature-log/{loc}"},
    "handover": {"name": "Previous shift's handover note", "module": "shift_log",
                 "page": "shift-log"},
    "cleaning_problem": {"name": "Report a problem with equipment", "module": "cleaning",
                         "page": "cleaning/{loc}/report"},
    "cleaning_today": {"name": "Today's cleaning tasks", "module": "cleaning",
                       "page": "cleaning/{loc}/today"},
}
PROVINCE_TZ = {"AB": "America/Edmonton", "BC": "America/Vancouver", "SK": "America/Regina",
               "MB": "America/Winnipeg", "ON": "America/Toronto", "QC": "America/Toronto",
               "NB": "America/Halifax", "NS": "America/Halifax", "PE": "America/Halifax",
               "NL": "America/St_Johns", "YT": "America/Whitehorse", "NT": "America/Yellowknife",
               "NU": "America/Iqaluit"}
TASK_FIELDS = ("text", "kind", "choices", "unit", "min", "max", "critical", "photo_required",
               "comment_required", "instructions", "points", "manual_id", "cleaning_id",
               "cleaning_due")
FIELD_NAMES = {"text": "wording", "kind": "answer type", "choices": "choices", "unit": "unit",
               "min": "lowest", "max": "highest", "critical": "critical", "photo_required":
               "photo required", "comment_required": "comment required",
               "instructions": "instructions", "points": "points", "manual_id": "manual",
               "cleaning_id": "cleaning task", "cleaning_due": "cleaning due time"}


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
    """Build, assign, review and correct (SOP 3)."""
    return role in ("admin", "owner", "manager")


def oversees(role: str | None) -> bool:
    """Dashboards across locations (SOP 13.2)."""
    return role in ("admin", "owner")


def people_at(db: Session, location_id: str, roles: tuple | list | None = None) -> list[User]:
    q = (select(User).join(UserLocation, UserLocation.user_id == User.id)
         .where(UserLocation.location_id == location_id, User.active.is_(True))
         .order_by(User.name))
    if roles:
        q = q.where(User.role.in_(list(roles)))
    return list(db.scalars(q))


def managers_of(db: Session, location_id: str) -> list[User]:
    """Who hears about overdue and critical items first: the managers (else the owners)."""
    return people_at(db, location_id, ("manager",)) or people_at(db, location_id, ("owner",))


def owners_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("owner",))


# ----------------------------------------------------------------------------- time

_ZONES: dict = {}


def zone(loc: Location) -> ZoneInfo:
    """The location's time zone. The rules come from the tzdata package (requirements.txt), which
    is current on every deploy; the server's own copy can be older (Alberta and BC changed theirs
    in 2026)."""
    name = PROVINCE_TZ.get((loc.province or "").upper(), "America/Edmonton")
    if name not in _ZONES:
        try:
            import importlib.resources
            with importlib.resources.files("tzdata.zoneinfo").joinpath(name).open("rb") as f:
                _ZONES[name] = ZoneInfo.from_file(f, key=name)
        except (ImportError, OSError, ValueError):
            _ZONES[name] = ZoneInfo(name)
    return _ZONES[name]


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc)


def local_now(loc: Location, now: datetime | None = None) -> datetime:
    return as_utc(now or utcnow()).astimezone(zone(loc))


def business_day(loc: Location, now: datetime | None = None) -> date:
    here = local_now(loc, now)
    return here.date() if here.time() >= DAY_ENDS else here.date() - timedelta(days=1)


def parse_hhmm(value: str) -> time:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", (value or "").strip())
    if not m:
        raise ValueError("Times are like 07:30 or 22:00")
    return time(int(m.group(1)), int(m.group(2)))


def _night_order(t: time) -> tuple:
    return (t < DAY_ENDS, t)  # 1 AM comes after 11 PM on the same business day


def check_times(start: str, due: str) -> None:
    if _night_order(parse_hhmm(due)) <= _night_order(parse_hhmm(start)):
        raise ValueError("The due time must be after the time to start (times after midnight "
                         "and before 4 AM count as the same night)")


def at_local(loc: Location, day: date, hhmm: str) -> datetime:
    """The UTC moment of a time on a business day of the location."""
    t = parse_hhmm(hhmm)
    d = day + timedelta(days=1) if t < DAY_ENDS else day
    return datetime.combine(d, t, tzinfo=zone(loc)).astimezone(timezone.utc).replace(tzinfo=None)


def day_end(loc: Location, day: date) -> datetime:
    """4 AM the next morning: after this a checklist of the day is Missed."""
    return at_local(loc, day + timedelta(days=1), DAY_ENDS.strftime("%H:%M"))


def clock(loc: Location, dt: datetime | None) -> str:
    """7:30 AM, at the location."""
    if not dt:
        return ""
    return as_utc(dt).astimezone(zone(loc)).strftime("%I:%M %p").lstrip("0")


def device_time(value, now: datetime | None = None) -> datetime | None:
    """When a phone says it did something (offline work is uploaded later). Never in the
    future; the system's own time stamp is kept next to it."""
    if value in (None, ""):
        return None
    try:
        dt = datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    now = now or utcnow()
    return min(dt, now) if now - dt < timedelta(days=2) else None


# ----------------------------------------------------------------------------- content

_ID = re.compile(r"^[a-z0-9]{4,20}$")


def new_id() -> str:
    return secrets.token_hex(5)


def _flag(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("yes", "y", "true", "1", "x", "✓", "critical")
    return bool(v)


def _number(v, text: str):
    if v in (None, ""):
        return None
    try:
        n = float(str(v).replace(",", "."))
    except ValueError:
        raise ValueError(f'"{text[:60]}": the lowest and highest values must be numbers')
    return int(n) if n == int(n) else round(n, 2)


def values(t: dict) -> dict:
    """The parts of a task that matter (to compare with a lock)."""
    return {f: t.get(f) for f in TASK_FIELDS}


def clean_task(raw: dict, prev: dict | None, *, admin: bool, ids: set) -> dict:
    text = re.sub(r"\s+", " ", str(raw.get("text") or "")).strip()[:300]
    if not text:
        return {}
    tid = str(raw.get("id") or "")
    if not _ID.match(tid) or tid in ids:
        tid = new_id()
    ids.add(tid)
    kind = raw.get("kind") if raw.get("kind") in KINDS else "tick"
    t = {"id": tid, "text": text, "kind": kind, "choices": [], "unit": "", "min": None, "max": None,
         "critical": _flag(raw.get("critical")), "photo_required": _flag(raw.get("photo_required")),
         "comment_required": _flag(raw.get("comment_required")),
         "instructions": str(raw.get("instructions") or "").strip()[:1000],
         "points": 1, "manual_id": (str(raw.get("manual_id") or "")[:36] or None),
         "cleaning_id": (str(raw.get("cleaning_id") or "")[:36] or None), "cleaning_due": None}
    if t["cleaning_id"]:
        # A Cleaning Schedule task: done there, with its own photo rules and instructions;
        # the due time follows the cleaning task or this checklist, as the manager chose.
        t["kind"], t["photo_required"] = "tick", False
        t["cleaning_due"] = "checklist" if raw.get("cleaning_due") == "checklist" else "task"
        kind = "tick"
    if kind == "choice":
        seen, choices = set(), []
        for c in raw.get("choices") or []:
            c = str(c).strip()[:60]
            if c and c.lower() not in seen:
                seen.add(c.lower())
                choices.append(c)
        if len(choices) < 2:
            raise ValueError(f'"{text[:60]}": a choice from a list needs at least 2 choices')
        t["choices"] = choices[:12]
    if kind == "number":
        t["unit"] = str(raw.get("unit") or "").strip()[:12]
        t["min"], t["max"] = _number(raw.get("min"), text), _number(raw.get("max"), text)
        if t["min"] is not None and t["max"] is not None and t["min"] > t["max"]:
            raise ValueError(f'"{text[:60]}": the lowest value is above the highest')
    try:
        t["points"] = max(0, min(100, int(float(raw.get("points") if raw.get("points")
                                                      not in (None, "") else 1))))
    except (TypeError, ValueError):
        raise ValueError(f'"{text[:60]}": points must be a whole number')
    # Who can lock: only Corporate. A locked item stays locked at the location; changing it is
    # an override with a reason (checked when the draft is saved).
    if prev and prev.get("origin"):
        t["origin"] = prev["origin"]
    if admin:
        if _flag(raw.get("locked")) and t["critical"]:
            t["locked"], t["lock"] = True, values(t)
    elif prev and prev.get("locked"):
        t["locked"], t["lock"] = True, prev.get("lock") or values(prev)
        if prev.get("override"):
            t["override"] = prev["override"]
    return t


def clean_content(raw: dict, *, admin: bool, before: dict | None = None) -> dict:
    """Check the sections and tasks from the builder or an import."""
    prev = {t["id"]: t for s in (before or {}).get("sections", []) for t in s.get("tasks", [])}
    prev_sections = {s["id"]: s for s in (before or {}).get("sections", [])}
    ids: set = set()
    sections = []
    count = 0
    for s in (raw or {}).get("sections") or []:
        sid = str(s.get("id") or "")
        if not _ID.match(sid) or sid in ids:
            sid = new_id()
        ids.add(sid)
        sec = {"id": sid, "name": re.sub(r"\s+", " ", str(s.get("name") or "")).strip()[:80]
               or "Tasks", "tasks": []}
        if prev_sections.get(sid, {}).get("origin"):
            sec["origin"] = prev_sections[sid]["origin"]
        for raw_t in s.get("tasks") or []:
            t = clean_task(raw_t, prev.get(str(raw_t.get("id") or "")), admin=admin, ids=ids)
            if t:
                sec["tasks"].append(t)
                count += 1
        sections.append(sec)
    if len(sections) > MAX_SECTIONS:
        raise ValueError(f"A checklist can have up to {MAX_SECTIONS} sections")
    if count > MAX_TASKS:
        raise ValueError(f"A checklist can have up to {MAX_TASKS} tasks")
    return {"sections": sections}


def tasks_of(content: dict) -> dict[str, dict]:
    return {t["id"]: {**t, "section": s["name"]} for s in (content or {}).get("sections", [])
            for t in s.get("tasks", [])}


def task_count(content: dict) -> int:
    return sum(len(s.get("tasks", [])) for s in (content or {}).get("sections", []))


def locked_changes(before: dict, after: dict) -> list[dict]:
    """Locked items a manager changed or removed (SOP 7.4) that still need a reason."""
    pending = (before or {}).get("pending") or {}
    new = tasks_of(after)
    out = []
    for tid, t in tasks_of(before).items():
        if not t.get("locked"):
            continue
        lock = t.get("lock") or values(t)
        if tid not in new:
            if not (pending.get(tid) or {}).get("removed"):
                out.append({"id": tid, "text": t["text"], "what": "removed", "old": lock,
                            "new": None, "origin": t.get("origin")})
            continue
        now = values(new[tid])
        if now == lock:
            continue
        if (t.get("override") or {}).get("values") == now:
            continue
        if (pending.get(tid) or {}).get("values") == now:
            continue
        changed = [FIELD_NAMES[f] for f in TASK_FIELDS if now.get(f) != lock.get(f)]
        out.append({"id": tid, "text": t["text"], "what": "changed: " + ", ".join(changed),
                    "old": lock, "new": now, "origin": t.get("origin")})
    return out


def describe_changes(old: dict | None, new: dict) -> list[str]:
    """What changed between two versions, for the version history (SOP 14)."""
    if not old:
        return [f"First version: {task_count(new)} tasks"]
    a, b = tasks_of(old), tasks_of(new)
    out = []
    for tid, t in b.items():
        if tid not in a:
            out.append(f'Added "{t["text"]}" ({t["section"]})')
    for tid, t in a.items():
        if tid not in b:
            out.append(f'Removed "{t["text"]}"')
    for tid, t in b.items():
        if tid in a:
            diff = [FIELD_NAMES[f] for f in TASK_FIELDS if values(a[tid]).get(f) != values(t).get(f)]
            if a[tid]["section"] != t["section"]:
                diff.append("section")
            if diff:
                out.append(f'Changed "{t["text"]}": {", ".join(diff)}')
    old_secs = [s["name"] for s in old.get("sections", [])]
    new_secs = [s["name"] for s in new.get("sections", [])]
    for n in new_secs:
        if n not in old_secs:
            out.append(f'Section "{n}" added')
    for n in old_secs:
        if n not in new_secs:
            out.append(f'Section "{n}" removed')
    if not out and [t for t in a] != [t for t in b]:
        out.append("Order changed")
    return out or ["No changes to the tasks"]


def copy_content(template: dict) -> dict:
    """A location's copy of a franchise template: locked items stay locked (SOP 16.1)."""
    sections = []
    for s in template.get("sections", []):
        sec = {"id": new_id(), "name": s["name"], "origin": s["id"], "tasks": []}
        for t in s.get("tasks", []):
            c = {**values(t), "id": new_id(), "origin": t["id"]}
            if t.get("locked"):
                c["locked"], c["lock"] = True, values(t)
            sec["tasks"].append(c)
        sections.append(sec)
    return {"sections": sections}


def merge_template(copy: dict, template: dict) -> dict:
    """Bring a location's copy up to the template's latest version. The template's tasks are
    replaced by Corporate's, except the ones the location overrode with a reason; the location's
    own tasks and sections stay."""
    removed = set(copy.get("removed_origins") or [])
    by_origin = {t["origin"]: t for s in copy.get("sections", []) for t in s.get("tasks", [])
                 if t.get("origin")}
    sec_by_origin = {s["origin"]: s for s in copy.get("sections", []) if s.get("origin")}
    sections = []
    used = set()
    for ts in template.get("sections", []):
        old = sec_by_origin.get(ts["id"])
        sec = {"id": old["id"] if old else new_id(), "name": ts["name"], "origin": ts["id"],
               "tasks": []}
        for tt in ts.get("tasks", []):
            if tt["id"] in removed:
                continue
            have = by_origin.get(tt["id"])
            if have and have.get("override"):
                sec["tasks"].append(have)
                continue
            t = {**values(tt), "id": have["id"] if have else new_id(), "origin": tt["id"]}
            if tt.get("locked"):
                t["locked"], t["lock"] = True, values(tt)
            sec["tasks"].append(t)
        if old:
            used.add(old["id"])
            sec["tasks"] += [t for t in old.get("tasks", []) if not t.get("origin")]
        sections.append(sec)
    for s in copy.get("sections", []):
        if s["id"] in used:
            continue
        own = [t for t in s.get("tasks", []) if not t.get("origin")]
        if own or not s.get("origin"):
            sections.append({"id": s["id"], "name": s["name"], "tasks": own})
    return {"sections": sections, "removed_origins": sorted(removed)}


def run_content(content: dict, sections: list | None = None) -> dict:
    """What a person gets to do: the sections given to them, critical items at the top of
    each section (SOP 7.1)."""
    out = []
    for s in (content or {}).get("sections", []):
        if sections is not None and s["id"] not in sections:
            continue
        tasks = [{**values(t), "id": t["id"], "locked": bool(t.get("locked"))}
                 for t in s.get("tasks", [])]
        tasks.sort(key=lambda t: not t["critical"])
        if tasks:
            out.append({"id": s["id"], "name": s["name"], "tasks": tasks})
    return {"sections": out}


# ----------------------------------------------------------------------------- answers

def check_answer(task: dict, result: str, value: str, comment: str, photos: list) -> tuple:
    """Done or Not done (no Not applicable, SOP 6.5). Returns (value, out of range)."""
    if result not in ("done", "not_done"):
        raise ValueError("Mark the task Done or Not done")
    comment = (comment or "").strip()
    value = (value or "").strip()[:200]
    if result == "not_done":
        if not comment:
            raise ValueError("A task marked Not done needs a comment")
        return value, False
    out_of_range = False
    if task["kind"] == "number":
        try:
            n = float(value.replace(",", "."))
        except ValueError:
            raise ValueError(f'"{task["text"][:60]}": enter a number')
        value = (str(int(n)) if n == int(n) else str(round(n, 2)))
        lo, hi = task.get("min"), task.get("max")
        out_of_range = (lo is not None and n < lo) or (hi is not None and n > hi)
        if out_of_range and not comment:
            raise ValueError(f"{value} is outside {range_text(task)}: add a comment on what "
                             "was done")
    elif task["kind"] == "yesno":
        if value.lower() not in ("yes", "no"):
            raise ValueError(f'"{task["text"][:60]}": answer Yes or No')
        value = value.capitalize()
    elif task["kind"] == "choice":
        match = [c for c in task.get("choices") or [] if c.lower() == value.lower()]
        if not match:
            raise ValueError(f'"{task["text"][:60]}": choose one of the answers')
        value = match[0]
    else:
        value = ""
    if task.get("photo_required") and not photos:
        raise ValueError(f'"{task["text"][:60]}" needs a photo before it can be marked done')
    if task.get("comment_required") and not comment:
        raise ValueError(f'"{task["text"][:60]}" needs a comment before it can be marked done')
    return value, out_of_range


def range_text(task: dict) -> str:
    lo, hi, unit = task.get("min"), task.get("max"), task.get("unit") or ""
    if lo is not None and hi is not None:
        return f"{lo} to {hi} {unit}".strip()
    if lo is not None:
        return f"at least {lo} {unit}".strip()
    return f"at most {hi} {unit}".strip()


def answers_of(db: Session, run_id: str) -> dict[str, CkAnswer]:
    return {a.task_id: a for a in db.scalars(select(CkAnswer).where(CkAnswer.run_id == run_id))}


def run_counts(run: CkRun, answers: dict[str, CkAnswer]) -> dict:
    c = {"total": 0, "answered": 0, "done": 0, "not_done": 0, "critical": 0, "critical_done": 0,
         "critical_not_done": 0, "out_of_range": 0, "repairs": 0, "score": 0, "max_score": 0}
    for t in tasks_of(run.content).values():
        a = answers.get(t["id"])
        c["total"] += 1
        c["critical"] += t["critical"]
        c["max_score"] += t.get("points") or 0
        if not a or not a.result:
            continue
        c["answered"] += 1
        c[a.result] += 1
        if t["critical"]:
            c["critical_" + a.result] += 1
        c["out_of_range"] += a.out_of_range
        c["repairs"] += a.repair
        if a.result == "done":
            c["score"] += t.get("points") or 0
    if run.kind != "inspection":
        c["score"] = c["max_score"] = None
    return c


def run_status(run: CkRun, now: datetime | None = None) -> str:
    now = now or utcnow()
    if run.review == "sent_back":
        return "sent_back"
    if run.submitted_at:
        return "issues" if run.issues else "complete"
    if now >= run.missed_at:
        return "missed"
    if now >= run.due_at:
        return "overdue"
    return "in_progress" if run.started_at else "not_started"


# ----------------------------------------------------------------------------- runs

def current_version(db: Session, ck: CkChecklist) -> CkVersion | None:
    if not ck.version:
        return None
    return db.scalar(select(CkVersion).where(CkVersion.checklist_id == ck.id,
                                             CkVersion.number == ck.version))


def fill_run(db: Session, run: CkRun, loc: Location, a: CkAssignment, ck: CkChecklist,
             v: CkVersion, user: User) -> None:
    run.checklist_id, run.assignment_id, run.version = ck.id, a.id, v.number
    run.name, run.kind, run.links = ck.name, ck.kind, list(ck.links or [])
    run.user_id, run.user_name = user.id, user.name
    run.content = run_content(v.content, a.sections)
    run.start_at = at_local(loc, run.day, a.start_time)
    run.due_at = at_local(loc, run.day, a.due_time)
    run.missed_at = max(day_end(loc, run.day), run.due_at + timedelta(minutes=1))
    run.counts, run.issues = run_counts(run, {}), 0
    run.updated_at = utcnow()


def make_run(db: Session, loc: Location, a: CkAssignment, day: date, user: User | None = None):
    ck = db.get(CkChecklist, a.checklist_id)
    v = current_version(db, ck) if ck and ck.status == "active" else None
    user = user or db.get(User, a.user_id)
    if not v or not user:
        return None
    run = CkRun(brand_id=loc.brand_id, location_id=loc.id, day=day)
    fill_run(db, run, loc, a, ck, v, user)
    db.add(run)
    return run


def ensure_runs(db: Session, loc: Location, day: date, now: datetime | None = None) -> int:
    """Make the day's checklists from the assignments (SOP 8). A checklist given after its due
    time starts on the next day it repeats."""
    now = now or utcnow()
    have = set(db.scalars(select(CkRun.assignment_id).where(CkRun.location_id == loc.id,
                                                            CkRun.day == day)))
    made = []
    for a in db.scalars(select(CkAssignment).where(CkAssignment.location_id == loc.id,
                                                   CkAssignment.active.is_(True))):
        if a.id in have or day.weekday() not in (a.days or []):
            continue
        try:
            due = at_local(loc, day, a.due_time)
        except ValueError:
            continue
        if a.created_at > due:
            continue
        user = db.get(User, a.user_id)
        if not user or not user.active:
            continue
        run = make_run(db, loc, a, day, user)
        if run:
            made.append(run)
    if not made:
        return 0
    try:
        db.commit()
    except IntegrityError:  # another server made them at the same moment
        db.rollback()
        return 0
    return len(made)


def refresh_run(db: Session, run: CkRun) -> None:
    """A run nobody has started yet gets the newest version of its checklist."""
    if run.started_at or run.submitted_at or not run.assignment_id:
        return
    ck = db.get(CkChecklist, run.checklist_id)
    a = db.get(CkAssignment, run.assignment_id)
    if not ck or not a or ck.status != "active" or ck.version == run.version:
        return
    v = current_version(db, ck)
    loc = db.get(Location, run.location_id)
    user = db.get(User, run.user_id)
    if v and loc and user:
        fill_run(db, run, loc, a, ck, v, user)
        db.commit()


# ----------------------------------------------------------------------------- notifications

def methods_for(db: Session, user: User, location_id: str | None) -> list[str]:
    if user.notify is not None:
        return [m for m in user.notify if m in METHODS]
    s = db.get(CkSettings, location_id) if location_id else None
    return list(s.methods) if s else list(DEFAULT_METHODS)


def notify(db: Session, loc: Location, users: list, kind: str, message: str, *,
           run: CkRun | None = None, checklist_id: str | None = None, key: str | None = None,
           send: bool = True) -> list[CkAlert]:
    """Tell these people (in the app, and by email and text as they chose, SOP 9). The caller
    commits. key: the same alert is never made twice."""
    made = []
    for u in users:
        if not u or not u.active:
            continue
        k = f"{key}:{u.id}" if key else None
        if k and db.scalar(select(CkAlert.id).where(CkAlert.key == k)):
            continue
        how = methods_for(db, u, loc.id) if send else []
        email = ("pending" if email_ready() else "not set up") if "email" in how and u.email else ""
        text = ""
        if "text" in how:
            text = ("no number" if not mobile(u.phone or "")
                    else "pending" if text_ready() else "not set up")
        a = CkAlert(brand_id=loc.brand_id, location_id=loc.id, user_id=u.id, kind=kind,
                    message=message[:500], run_id=run.id if run else None, created_at=utcnow(),
                    checklist_id=checklist_id or (run.checklist_id if run else None), key=k,
                    email_state=email, text_state=text, read_by=[])
        db.add(a)
        made.append(a)
    return made


def notify_corporate(db: Session, brand_id: str, location_id: str | None, kind: str,
                     message: str, *, checklist_id: str | None = None,
                     key: str | None = None) -> None:
    if key and db.scalar(select(CkAlert.id).where(CkAlert.key == key)):
        return
    db.add(CkAlert(brand_id=brand_id, location_id=location_id, user_id=None, kind=kind,
                   message=message[:500], checklist_id=checklist_id, key=key, read_by=[],
                   created_at=utcnow()))


def _short(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",.:;") + "..."


def deliver(db: Session, limit: int = 40) -> int:
    """Send the emails and texts that are waiting. Failures are noted on the alert."""
    if not (email_ready() or text_ready()):
        return 0
    since = utcnow() - timedelta(hours=6)
    rows = list(db.scalars(select(CkAlert).where(
        CkAlert.created_at >= since,
        (CkAlert.email_state == "pending") | (CkAlert.text_state == "pending"))
        .order_by(CkAlert.id).limit(limit)))
    sent = 0
    for a in rows:
        u = db.get(User, a.user_id) if a.user_id else None
        link = app_url()
        if link and a.location_id:
            link += f"/#checklist/{a.location_id}" + (f"/run/{a.run_id}" if a.run_id else "")
        body = a.message + (f"\n\nOpen the app: {link}" if link else "")
        if a.email_state == "pending":
            try:
                send_email(u.email, "Checklist: " + _short(a.message, 80), body)
                a.email_state = "sent"
                sent += 1
            except Exception as e:  # noqa: BLE001
                log.warning("Checklist email not sent: %s", type(e).__name__)
                a.email_state = "failed"
        if a.text_state == "pending":
            try:
                send_text(mobile(u.phone or ""), body)
                a.text_state = "sent"
                sent += 1
            except Exception as e:  # noqa: BLE001
                log.warning("Checklist text not sent: %s", type(e).__name__)
                a.text_state = "failed"
        db.commit()
    return sent


# ----------------------------------------------------------------------------- the sweep

def _due_reminders(db: Session, loc: Location, run: CkRun, ck: CkChecklist | None,
                   now: datetime) -> None:
    """Reminders, overdue alerts and the escalation to the owner (SOP 9.2, 9.3, 16.5)."""
    status = run_status(run, now)
    if status in ("complete", "issues", "sent_back"):
        return
    staff = db.get(User, run.user_id)
    when = clock(loc, run.due_at)
    before = ck.remind_before if ck else 30
    again = ck.remind_again if ck else 0
    if status == "missed":
        if not run.missed_alerted_at:
            run.missed_alerted_at = now
            notify(db, loc, managers_of(db, loc.id), "missed",
                   f"Missed: {run.name} ({run.user_name}) was not submitted on "
                   f"{run.day:%a %b %d}.", run=run, key=f"missed:{run.id}")
        return
    if before and run.due_at - timedelta(minutes=before) <= now < run.due_at:
        notify(db, loc, [staff], "reminder", f"Reminder: {run.name} is due by {when}.",
               run=run, key=f"remind-before:{run.id}")  # once (the key)
    if again and not run.started_at and now >= run.start_at and run.reminders < MAX_REMINDERS \
            and (not run.reminded_at or now - run.reminded_at >= timedelta(minutes=again)):
        run.reminders += 1
        run.reminded_at = now
        notify(db, loc, [staff], "reminder", f"Reminder: {run.name} has not been started. "
               f"It is due by {when}.", run=run, key=f"remind:{run.id}:{run.reminders}")
    if status == "overdue" and not run.overdue_alerted_at:
        run.overdue_alerted_at = now
        notify(db, loc, managers_of(db, loc.id), "overdue",
               f"Overdue: {run.name} ({run.user_name}) was due by {when}.", run=run,
               key=f"overdue:{run.id}")
        notify(db, loc, [staff], "overdue", f"Overdue: {run.name} was due by {when}.", run=run,
               key=f"overdue-staff:{run.id}")
    owner_after = ck.owner_after if ck else 60
    if status == "overdue" and owner_after is not None \
            and now >= run.due_at + timedelta(minutes=owner_after):
        repeat = ck.owner_repeat if ck else 0
        if not run.owner_alerted_at or (repeat and now - run.owner_alerted_at
                                        >= timedelta(minutes=repeat)):
            n = int((now - run.due_at).total_seconds() // 60)
            run.owner_alerted_at = now
            notify(db, loc, owners_of(db, loc.id), "owner_overdue",
                   f"Still not done: {run.name} ({run.user_name}) at {loc.name} was due by "
                   f"{when}, {n // 60} h {n % 60} min ago.", run=run,
                   key=f"owner:{run.id}:{now:%Y%m%d%H%M}")


def purge(db: Session, now: datetime | None = None) -> int:
    """Records, photos and comments are kept for 30 days (SOP 13.4). A photo on a repair that
    is still open stays until the repair is fixed."""
    now = now or utcnow()
    cutoff = (now - timedelta(days=KEEP_DAYS + 1)).date()
    old = list(db.scalars(select(CkRun).where(CkRun.day < cutoff).limit(500)))
    keep = set()
    for r in db.scalars(select(RepairItem).where(RepairItem.status == "open")):
        keep.update(r.photos or [])
    photo_ids = []
    for run in old:
        for a in answers_of(db, run.id).values():
            photo_ids += [p for p in a.photos or [] if p not in keep]
        if run.signature_id:
            photo_ids.append(run.signature_id)
    if old:
        ids = [r.id for r in old]
        db.execute(delete(CkAnswer).where(CkAnswer.run_id.in_(ids)))
        db.execute(delete(CkRun).where(CkRun.id.in_(ids)))
    for r in db.scalars(select(RepairItem).where(RepairItem.status == "fixed",
                                                 RepairItem.fixed_at < now - timedelta(days=KEEP_DAYS))):
        photo_ids += r.photos or []
        r.photos = []
    if photo_ids:
        db.execute(delete(Photo).where(Photo.id.in_(photo_ids), Photo.purpose == "checklist"))
    db.execute(delete(CkAlert).where(CkAlert.created_at < now - timedelta(days=KEEP_DAYS)))
    db.commit()
    return len(old)


def sweep(db: Session, now: datetime | None = None) -> None:
    """Make today's checklists, send reminders and alerts, mark Missed, clear old records.
    Runs when anyone uses the app (at most once a minute) and from /api/checklists/tick."""
    now = now or utcnow()
    loc_ids = list(db.scalars(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))))
    for loc in (db.get(Location, i) for i in loc_ids):
        if not loc or loc.archived:
            continue
        ensure_runs(db, loc, business_day(loc, now), now)
        open_runs = db.scalars(select(CkRun).where(
            CkRun.location_id == loc.id, CkRun.submitted_at.is_(None),
            CkRun.missed_at > now - timedelta(days=2)))
        checklists: dict = {}
        for run in open_runs:
            if run.checklist_id not in checklists:
                checklists[run.checklist_id] = db.get(CkChecklist, run.checklist_id)
            _due_reminders(db, loc, run, checklists[run.checklist_id], now)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    deliver(db)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("CK_AUTO_SWEEP", "1") == "0":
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
    except Exception:  # noqa: BLE001  (never break the request that triggered it)
        log.exception("Checklist sweep failed")
