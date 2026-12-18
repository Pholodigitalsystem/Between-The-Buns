"""Cleaning Schedule rules (Phase 1 Task Management), following SOP - Cleaning Schedule Module.

Who can do what:
- staff (and supervisors): do the cleaning tasks given to them by name, with before and after
  photos and a comment, report a problem with equipment and use AI help to try a basic fix;
- managers: add equipment and areas, add and import tasks, assign people, due times and days,
  move a task to someone else for one day, review (approve or send back), correct a completed
  task with a reason, handle problems and the Repair List, and choose the reminder times and
  whether AI help is on and needs their approval;
- owners: everything a manager does at their locations, add how-to videos, and the dashboards
  of all their locations;
- Corporate (admins): franchise-wide task templates and their how-to videos, and every location.
Records and photos are kept 30 days and cleared daily, except what belongs to an open repair.
The system stamps every time; nobody can back-date. Photos are never deleted by anyone.
"""
import calendar
import logging
import os
import re
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import notices
from .checklist import (at_local, business_day, clock, day_end, managers_of, methods_for,
                        owners_of, parse_hhmm, people_at)
from .deps import is_admin, my_location_ids
from .models import (CkAnswer, CkRun, ClEquipment, ClFile, ClJob, ClProblem, ClSettings, ClSupply,
                     ClTask, Location, LocationModule, Photo, RepairItem, ServiceContact, User,
                     utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.cleaning")

MODULE = "cleaning"
KEEP_DAYS = 30
MAX_REMINDERS = 12
MAX_FILE_BYTES = 4 * 1024 * 1024
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
# Equipment and areas (SOP: grill, fryer, hot plate, cooler, freezer, hood, prep table, floor,
# drains). Coolers and freezers are shared with the Temperature Log.
KINDS = {"grill": "Grill", "fryer": "Fryer", "hot_plate": "Hot plate or flat-top",
         "cooler": "Cooler (walk-in or reach-in)", "freezer": "Freezer", "hood": "Hood and filters",
         "prep_table": "Prep table", "floor": "Floor", "drain": "Drains",
         "dish_machine": "Dish machine", "ice_machine": "Ice machine", "sink": "Sinks",
         "washroom": "Washroom", "dining": "Dining room", "other": "Other"}
COLD = ("cooler", "freezer")
# The kind of company to call (the Login Vault's problem types) for each kind of equipment.
PROBLEM_FOR = {"grill": "Equipment repair", "fryer": "Equipment repair",
               "hot_plate": "Equipment repair", "cooler": "Refrigeration",
               "freezer": "Refrigeration", "hood": "HVAC", "prep_table": "Handyman",
               "floor": "Handyman", "drain": "Plumber", "dish_machine": "Equipment repair",
               "ice_machine": "Refrigeration", "sink": "Plumber", "washroom": "Plumber",
               "dining": "Handyman", "other": "Equipment repair"}
# ... and the Emergency Contacts category to show as a backup.
EMERGENCY_FOR = {"Refrigeration": "hvac", "HVAC": "hvac", "Plumber": "plumber",
                 "Electrician": "electrician", "Handyman": "handyman",
                 "Equipment repair": "handyman"}
REPEATS = {"daily": "Every day", "weekdays": "On chosen days", "weekly": "Once a week",
           "monthly": "Once a month", "quarterly": "Every 3 months", "custom": "Every few days"}
PHOTO_RULES = {"required": "Required", "optional": "Optional", "none": "Not needed"}
URGENCY = {"low": "Can wait", "normal": "Soon", "urgent": "Urgent"}
STATUS_NAMES = {"not_started": "Not started", "in_progress": "In progress", "done": "Done",
                "not_done": "Not done", "overdue": "Overdue", "missed": "Missed",
                "sent_back": "Sent back"}
PROBLEM_STATUS = {"open": "Open", "fixed": "Fixed", "repair": "On the Repair List",
                  "closed": "Closed"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FOOD_RISK_TEXT = ("Food safety risk. Protect the food now: keep the doors closed, check the "
                  "temperature with a probe thermometer, and if a cooler is above 4 °C or a "
                  "freezer above -18 °C move the food to another unit that is working. Write "
                  "the temperatures down (Temperature Log) and tell the manager.")


class ClError(ValueError):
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
    return role in ("admin", "owner", "manager")


def oversees(role: str | None) -> bool:
    return role in ("admin", "owner")


def adds_videos(role: str | None) -> bool:
    """How-to videos: the owner or Corporate (SOP)."""
    return role in ("admin", "owner")


def name_of(user: User | None) -> str:
    return (user.name or user.email) if user else ""


# ----------------------------------------------------------------------------- settings

def settings(db: Session, location_id: str) -> ClSettings:
    st = db.get(ClSettings, location_id)
    if not st:
        st = ClSettings(location_id=location_id, remind_before=30, remind_again=0,
                        owner_after=120, owner_repeat=0, repair_days=3, ai_on=True,
                        ai_approval=False)
        db.add(st)
        db.flush()
    return st


# ----------------------------------------------------------------------------- tasks and schedules

def _text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def clean_schedule(raw: dict) -> dict:
    """The repeat, days and due time of a task, checked."""
    repeat = raw.get("repeat") if raw.get("repeat") in REPEATS else "daily"
    days = sorted({int(d) for d in raw.get("days") or [] if str(d).isdigit() and 0 <= int(d) <= 6})
    out = {"repeat": repeat, "days": [], "month_day": 1, "every_days": 1, "start_date": None,
           "due_time": ""}
    due = str(raw.get("due_time") or "").strip()
    try:
        parse_hhmm(due)
    except ValueError:
        raise ClError("Choose the time it is due, like 22:00")
    out["due_time"] = due if len(due) == 5 else "0" + due
    if repeat == "weekdays":
        if not days:
            raise ClError("Choose at least one day of the week")
        out["days"] = days
    elif repeat == "weekly":
        if len(days) != 1:
            raise ClError("Choose the one day of the week it is done")
        out["days"] = days
    elif repeat in ("monthly", "quarterly"):
        try:
            md = int(raw.get("month_day") or 1)
        except (TypeError, ValueError):
            md = 0
        if not 1 <= md <= 31:
            raise ClError("Choose the day of the month (1 to 31)")
        out["month_day"] = md
    if repeat in ("quarterly", "custom"):
        sd = raw.get("start_date")
        try:
            out["start_date"] = sd if isinstance(sd, date) else date.fromisoformat(str(sd))
        except ValueError:
            raise ClError("Choose the date it starts from")
    if repeat == "custom":
        try:
            n = int(raw.get("every_days") or 0)
        except (TypeError, ValueError):
            n = 0
        if not 2 <= n <= 365:
            raise ClError("Every few days: choose a number of days from 2 to 365")
        out["every_days"] = n
    return out


def due_on(t: ClTask, d: date) -> bool:
    """Is the task to do on this business day?"""
    if t.repeat == "daily":
        return True
    if t.repeat in ("weekdays", "weekly"):
        return d.weekday() in (t.days or [])
    if t.repeat in ("monthly", "quarterly"):
        if t.repeat == "quarterly":
            start = t.start_date or d
            if d < start.replace(day=1) or (d.month - start.month) % 3:
                return False
        last = calendar.monthrange(d.year, d.month)[1]
        return d.day == min(t.month_day or 1, last)
    if t.repeat == "custom":
        start = t.start_date or d
        return d >= start and (d - start).days % max(1, t.every_days or 1) == 0
    return False


def schedule_text(t: ClTask) -> str:
    if t.repeat == "weekdays":
        when = ", ".join(DAY_NAMES[d] for d in t.days or [])
    elif t.repeat == "weekly":
        when = "every " + (DAY_NAMES[t.days[0]] if t.days else "week")
    elif t.repeat == "monthly":
        when = f"day {t.month_day} of each month"
    elif t.repeat == "quarterly":
        when = f"day {t.month_day} every 3 months"
    elif t.repeat == "custom":
        when = f"every {t.every_days} days"
    else:
        when = "every day"
    return f"{when}, due by {t.due_time}"


def rules_of(t: ClTask) -> dict:
    return {"before_photo": t.before_photo, "after_photo": t.after_photo,
            "critical": bool(t.critical), "instructions": t.instructions, "product": t.product}


def template_of(db: Session, t: ClTask) -> ClTask | None:
    return db.get(ClTask, t.template_id) if t.template_id else None


def video_of(db: Session, t: ClTask) -> dict | None:
    """The task's own how-to video, else the one Corporate put on its template."""
    for src in (t, template_of(db, t)):
        if src and (src.video_file or src.video_url):
            return {"file": src.video_file, "url": src.video_url, "by": src.video_by_name,
                    "corporate": src.location_id is None}
    return None


# ----------------------------------------------------------------------------- jobs

def job_status(j: ClJob, now: datetime | None = None) -> str:
    now = now or utcnow()
    if j.result:
        return j.result
    if j.review == "sent_back":
        return "sent_back" if now < j.missed_at else "missed"
    if now >= j.missed_at:
        return "missed"
    if now >= j.due_at:
        return "overdue"
    return "in_progress" if j.started_at else "not_started"


def make_job(db: Session, loc: Location, t: ClTask, day: date, user: User | None = None) -> ClJob:
    eq = db.get(ClEquipment, t.equipment_id) if t.equipment_id else None
    who = user or (db.get(User, t.assignee_id) if t.assignee_id else None)
    if who and not who.active:
        who = None
    j = ClJob(brand_id=loc.brand_id, location_id=loc.id, task_id=t.id, equipment_id=t.equipment_id,
              day=day, name=t.name, equipment_name=eq.name if eq else "", rules=rules_of(t),
              user_id=who.id if who else None, user_name=name_of(who),
              due_at=at_local(loc, day, t.due_time), missed_at=day_end(loc, day),
              before_photos=[], after_photos=[], history=[], created_at=utcnow(),
              updated_at=utcnow())
    db.add(j)
    return j


def ensure_jobs(db: Session, loc: Location, day: date) -> int:
    """Today's cleaning tasks for the location (once a day per task)."""
    have = set(db.scalars(select(ClJob.task_id).where(ClJob.location_id == loc.id, ClJob.day == day)))
    made = 0
    for t in db.scalars(select(ClTask).where(ClTask.location_id == loc.id, ClTask.active.is_(True))):
        if t.id in have or not due_on(t, day):
            continue
        if t.equipment_id:
            eq = db.get(ClEquipment, t.equipment_id)
            if eq and not eq.active:
                continue
        make_job(db, loc, t, day)
        made += 1
    if made:
        db.flush()
    _from_checklists(db, loc, day)
    return made


def _from_checklists(db: Session, loc: Location, day: date) -> None:
    """A cleaning task added to a checklist (SOP: Checklist link): it is done that day by the
    person doing the checklist, and when the manager chose so, by the checklist's due time."""
    if not is_on(db, loc.id, "checklist"):
        return
    for run in db.scalars(select(CkRun).where(CkRun.location_id == loc.id, CkRun.day == day)):
        for s in (run.content or {}).get("sections", []):
            for task in s.get("tasks", []):
                cid = task.get("cleaning_id")
                if not cid:
                    continue
                t = db.get(ClTask, cid)
                if not t or t.location_id != loc.id or not t.active:
                    continue
                j = db.scalar(select(ClJob).where(ClJob.task_id == t.id, ClJob.day == day))
                if not j:
                    j = make_job(db, loc, t, day, db.get(User, run.user_id))
                    db.flush()
                if task.get("cleaning_due") == "checklist" and not j.result \
                        and j.due_from != "checklist":
                    j.due_at, j.due_from = run.due_at, "checklist"


def sync_checklists(db: Session, j: ClJob) -> None:
    """Done in one place is done in both (one record): the checklist item that links this
    cleaning task shows the same result, comment and photos."""
    from .checklist import answers_of, run_counts
    runs = db.scalars(select(CkRun).where(CkRun.location_id == j.location_id, CkRun.day == j.day,
                                          CkRun.submitted_at.is_(None)))
    for run in runs:
        touched = False
        for s in (run.content or {}).get("sections", []):
            for task in s.get("tasks", []):
                if task.get("cleaning_id") != j.task_id:
                    continue
                a = db.scalar(select(CkAnswer).where(CkAnswer.run_id == run.id,
                                                     CkAnswer.task_id == task["id"]))
                if not a:
                    a = CkAnswer(run_id=run.id, task_id=task["id"], history=[], photos=[])
                    db.add(a)
                a.result = j.result
                a.comment = (f"Cleaning Schedule: {j.comment}" if j.comment else "Cleaning Schedule")[:2000]
                a.answered_at = j.done_at
                a.device_at = j.device_at
                a.by_id, a.by_name = j.done_by, j.done_by_name
                touched = True
                if j.result and not run.started_at:
                    run.started_at = j.done_at
        if touched:
            db.flush()
            run.counts = run_counts(run, answers_of(db, run.id))
            run.issues = run.counts["not_done"]
            run.updated_at = utcnow()


def check_done(j: ClJob, before: list, after: list) -> None:
    rules = j.rules or {}
    if rules.get("before_photo") == "required" and not before:
        raise ClError("Take the before photo first: this task needs one")
    if rules.get("after_photo") == "required" and not after:
        raise ClError("Take the after photo: this task needs one before it can be marked done")


# ----------------------------------------------------------------------------- telling people

def tell(db: Session, loc: Location, users: list, kind: str, message: str, link: str = "",
         key: str | None = None, skip: str | None = None) -> None:
    """In the app always; by email and text as the person (or the Checklist settings of the
    location) chose. The caller commits."""
    for u in users:
        if not u or not u.active or u.id == skip:
            continue
        how = methods_for(db, u, loc.id)
        notices.notify(db, MODULE, loc.brand_id, loc.id, [u], kind, message, link=link, key=key,
                       email="email" in how, text="text" in how,
                       subject=f"Cleaning: {message[:80]}")


def link(location_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("cleaning", location_id, page, item) if x)


def leaders(db: Session, location_id: str) -> list[User]:
    return managers_of(db, location_id)


# ----------------------------------------------------------------------------- repairs

def recommended(db: Session, loc: Location, problem_type: str) -> dict:
    """Who to call: the location's own company for this kind of problem, else the brand's
    (Login Vault), with the Emergency Contacts list as a backup."""
    rows = list(db.scalars(select(ServiceContact).where(
        ServiceContact.brand_id == loc.brand_id, ServiceContact.active.is_(True),
        (ServiceContact.location_id == loc.id) | (ServiceContact.location_id.is_(None)))))
    match = [c for c in rows if c.problem.lower() == (problem_type or "").lower()]
    match.sort(key=lambda c: (c.location_id is None, c.company.lower()))
    companies = [{"company": c.company, "contact_name": c.contact_name, "phone": c.phone,
                  "email": c.email, "account_number": c.account_number, "notes": c.notes,
                  "from": "Login Vault"} for c in match]
    backup = []
    cat = EMERGENCY_FOR.get(problem_type)
    if cat and is_on(db, loc.id, "emergency_contacts"):
        from .emergency import contact_list
        for c, _p in contact_list(db, loc, cat)[:3]:
            backup.append({"company": c.company, "contact_name": c.contact_name,
                           "phone": c.phone, "after_hours_phone": c.after_hours_phone,
                           "email": c.email, "account_number": c.account_number,
                           "from": "Emergency Contacts"})
    return {"problem_type": problem_type, "companies": companies, "backup": backup}


def to_photo(db: Session, f: ClFile, location_id: str) -> str | None:
    """A copy of a cleaning photo in the shared photo table, so the Checklist's Repair List
    shows it too."""
    if not f or not f.content_type.startswith("image/"):
        return None
    p = Photo(location_id=location_id, content_type=f.content_type, content=f.content,
              created_by=f.created_by, purpose="cleaning")
    db.add(p)
    db.flush()
    return p.id


def add_repair(db: Session, loc: Location, p: ClProblem, by: User | None, ai_notes: str = "") -> RepairItem:
    """The problem goes on the Repair List (the same list as the Checklist's), status Open."""
    if p.repair_id:
        r = db.get(RepairItem, p.repair_id)
        if r:
            if ai_notes:
                r.ai_notes = ai_notes
            return r
    eq = db.get(ClEquipment, p.equipment_id) if p.equipment_id else None
    photos = []
    for fid in p.files or []:
        f = db.get(ClFile, fid)
        pid = to_photo(db, f, loc.id) if f else None
        if pid:
            photos.append(pid)
    what = f"{p.equipment_name}: {p.description}" if p.equipment_name else p.description
    r = RepairItem(brand_id=loc.brand_id, location_id=loc.id, source="cleaning", source_id=p.id,
                   source_key=f"cleaning:{p.id}", source_name="Cleaning Schedule problem",
                   what=what[:300], note=(("Food safety risk. " if p.food_risk else "")
                                          + f"Urgency: {URGENCY.get(p.urgency, p.urgency)}."),
                   photos=photos, status="open", created_by=by.id if by else None,
                   created_by_name=name_of(by) or p.created_by_name,
                   problem_type=PROBLEM_FOR.get(eq.kind if eq else "other", "Equipment repair"),
                   calls=[], fixed_photos=[], ai_notes=ai_notes or None, created_at=utcnow())
    db.add(r)
    db.flush()
    p.repair_id, p.status = r.id, "repair"
    return r


# ----------------------------------------------------------------------------- the sweep

def _job_alerts(db: Session, loc: Location, st: ClSettings, j: ClJob, now: datetime) -> None:
    status = job_status(j, now)
    if status in ("done", "not_done"):
        return
    staff = db.get(User, j.user_id) if j.user_id else None
    when = clock(loc, j.due_at)
    where = link(loc.id, "job", j.id)
    who = j.user_name or "no one assigned"
    if status == "missed":
        if not j.missed_alerted_at:
            j.missed_alerted_at = now
            tell(db, loc, leaders(db, loc.id), "missed",
                 f"Missed: {j.name} ({who}) was not done on {j.day:%a %b %d}.", where,
                 key=f"missed:{j.id}")
        return
    if st.remind_before and j.due_at - timedelta(minutes=st.remind_before) <= now < j.due_at:
        tell(db, loc, [staff], "reminder", f"Reminder: {j.name} is due by {when}.", where,
             key=f"remind-before:{j.id}")
    if st.remind_again and now < j.due_at + timedelta(hours=6) and j.reminders < MAX_REMINDERS \
            and now >= j.due_at - timedelta(minutes=st.remind_before or 0) \
            and (not j.reminded_at or now - j.reminded_at >= timedelta(minutes=st.remind_again)):
        j.reminders += 1
        j.reminded_at = now
        tell(db, loc, [staff], "reminder", f"Reminder: {j.name} is not done yet. Due by {when}.",
             where, key=f"remind:{j.id}:{j.reminders}")
    if status == "overdue" and not j.overdue_alerted_at:
        j.overdue_alerted_at = now
        tell(db, loc, leaders(db, loc.id), "overdue",
             f"Overdue: {j.name} ({who}) was due by {when}.", where, key=f"overdue:{j.id}")
        tell(db, loc, [staff], "overdue", f"Overdue: {j.name} was due by {when}.", where,
             key=f"overdue-staff:{j.id}")
    if status == "overdue" and st.owner_after is not None \
            and now >= j.due_at + timedelta(minutes=st.owner_after):
        if not j.owner_alerted_at or (st.owner_repeat and now - j.owner_alerted_at
                                      >= timedelta(minutes=st.owner_repeat)):
            n = int((now - j.due_at).total_seconds() // 60)
            j.owner_alerted_at = now
            tell(db, loc, owners_of(db, loc.id), "owner_overdue",
                 f"Still not done: {j.name} ({who}) at {loc.name} was due by {when}, "
                 f"{n // 60} h {n % 60} min ago.", where, key=f"owner:{j.id}:{now:%Y%m%d%H%M}")


def _repair_alerts(db: Session, loc: Location, st: ClSettings, now: datetime) -> None:
    """A repair still Open after the set days (3 by default): the manager and the owner."""
    days = max(1, st.repair_days or 3)
    for r in db.scalars(select(RepairItem).where(
            RepairItem.location_id == loc.id, RepairItem.status == "open",
            RepairItem.created_at < now - timedelta(days=days),
            RepairItem.late_alerted_at.is_(None))):
        r.late_alerted_at = now
        people = {u.id: u for u in leaders(db, loc.id) + owners_of(db, loc.id)}
        tell(db, loc, list(people.values()), "repair_late",
             f"Repair still open after {days} days: {r.what[:160]}", link(loc.id, "repairs"),
             key=f"repair-late:{r.id}")


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    loc_ids = list(db.scalars(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))))
    for loc in (db.get(Location, i) for i in loc_ids):
        if not loc or loc.archived:
            continue
        try:
            ensure_jobs(db, loc, business_day(loc, now))
            st = settings(db, loc.id)
            for j in db.scalars(select(ClJob).where(ClJob.location_id == loc.id,
                                                    ClJob.result == "",
                                                    ClJob.missed_at > now - timedelta(days=2))):
                _job_alerts(db, loc, st, j, now)
            _repair_alerts(db, loc, st, now)
            db.commit()
        except IntegrityError:
            db.rollback()
        except Exception:  # noqa: BLE001 (one location must not stop the others)
            db.rollback()
            log.exception("Cleaning sweep failed for a location")
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """Records, photos and comments are kept 30 days, then cleared (daily). What belongs to a
    repair that is still open stays until it is resolved."""
    now = now or utcnow()
    cutoff = now - timedelta(days=KEEP_DAYS)
    open_problems = set(db.scalars(select(RepairItem.source_id).where(
        RepairItem.status == "open", RepairItem.source == "cleaning")))
    keep: set[str] = set()
    for p in db.scalars(select(ClProblem).where(ClProblem.id.in_(open_problems or {""}))):
        keep.update(p.files or [])
    old_jobs = list(db.scalars(select(ClJob).where(ClJob.day < (cutoff - timedelta(days=1)).date())
                               .limit(1000)))
    file_ids = []
    for j in old_jobs:
        file_ids += list(j.before_photos or []) + list(j.after_photos or [])
    if old_jobs:
        db.execute(delete(ClJob).where(ClJob.id.in_([j.id for j in old_jobs])))
    old_problems = list(db.scalars(select(ClProblem).where(
        ClProblem.created_at < cutoff, ClProblem.id.not_in(open_problems or {""}))))
    for p in old_problems:
        file_ids += list(p.files or [])
    if old_problems:
        db.execute(delete(ClProblem).where(ClProblem.id.in_([p.id for p in old_problems])))
    for r in db.scalars(select(RepairItem).where(RepairItem.source == "cleaning",
                                                 RepairItem.status == "fixed",
                                                 RepairItem.fixed_at < cutoff)):
        file_ids += list(r.fixed_photos or [])
        if r.photos:
            db.execute(delete(Photo).where(Photo.id.in_(r.photos), Photo.purpose == "cleaning"))
        r.photos, r.fixed_photos = [], []
    file_ids = [f for f in file_ids if f not in keep]
    if file_ids:
        db.execute(delete(ClFile).where(ClFile.id.in_(file_ids),
                                        ClFile.kind.in_(("before", "after", "problem", "report"))))
    # uploads that were never used (a photo taken and not saved)
    db.execute(delete(ClFile).where(ClFile.used.is_(False), ClFile.created_at < now - timedelta(days=2)))
    db.execute(delete(ClSupply).where(ClSupply.at < cutoff, ClSupply.state != "waiting"))
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return len(old_jobs)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("CL_AUTO_SWEEP", "1") == "0":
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
        log.exception("Cleaning sweep failed")


# ----------------------------------------------------------------------------- for other modules

def cold_units(db: Session, location_id: str) -> list[dict]:
    """The coolers and freezers of a location, by the same names, for the Temperature Log."""
    return [{"id": e.id, "name": e.name, "kind": e.kind}
            for e in db.scalars(select(ClEquipment).where(
                ClEquipment.location_id == location_id, ClEquipment.active.is_(True),
                ClEquipment.kind.in_(COLD)).order_by(ClEquipment.name))]


def waiting_supplies(db: Session, location_id: str) -> list[ClSupply]:
    """Low supplies waiting to be ordered, for the Digital Order Sheet."""
    return list(db.scalars(select(ClSupply).where(ClSupply.location_id == location_id,
                                                  ClSupply.state == "waiting")
                           .order_by(ClSupply.at.desc())))


def people_for(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("owner", "manager", "supervisor", "staff"))
