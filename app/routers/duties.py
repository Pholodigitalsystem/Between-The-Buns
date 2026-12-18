"""Duty Board (part of Task Management at a location).

Before a shift the manager sees everyone at the location and the day's duties, and drags each
duty to a person: checklists, cleaning tasks, temperature reading times, prep categories, and
duties written on the board itself. A duty from another module is moved in that module (with
its own rules and messages), so the person finds it there as usual. Staff see "My duties".
"""
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import checklist as ck
from .. import cleaning as cl
from .. import prep_count as pc
from .. import temperature as tl
from ..audit import audit
from ..checklist import at_local, business_day, clock, parse_hhmm
from ..db import get_db
from ..deps import current_user
from ..models import (CkChecklist, CkRun, ClJob, DtDay, DtDuty, Location, TlRound, User, utcnow)
from ..phase1 import MODULES, is_on
from . import checklist as ck_router
from . import cleaning as cl_router
from . import prep_count as pc_router
from . import temperature as tl_router

router = APIRouter(prefix="/api/duties", tags=["duty board"])

AHEAD_DAYS = 6          # the board plans today and the next 6 days
WORKER_ROLES = ("manager", "supervisor", "staff")
SOURCES = {"checklist": "Checklist", "cleaning": "Cleaning", "temperature_log": "Temperature Log",
           "prep_count": "Prep", "custom": "Duty"}
PAGES = {"checklist": "checklist", "cleaning": "cleaning", "temperature_log": "temperature-log",
         "prep_count": "prep-count"}


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, msg: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, msg)


def has_board(db: Session, location_id: str) -> bool:
    """The board is there wherever a Task Management module is on."""
    return any(is_on(db, location_id, m["key"]) for m in MODULES if m["ready"])


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = ck.role_at(db, user, location_id or "")
    _need(bool(role) and has_board(db, location_id), "Location not found, or Task Management is not on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(ck.manages(role), "Only a manager, the owner or Corporate gives out duties")
    return loc, role


def _day(loc: Location, value: str | None, past_ok: bool = False) -> date:
    today = business_day(loc)
    if not value:
        return today
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "Give the day as YYYY-MM-DD")
    _need(past_ok or d >= today, "Choose today or a later day", 422)
    _need(d <= today + timedelta(days=AHEAD_DAYS), f"Duties can be planned up to {AHEAD_DAYS} days ahead", 422)
    return d


def _hhmm(t) -> str:
    return t.strftime("%H:%M") if t else ""


# ----------------------------------------------------------------------------- the day's duties

def day_duties(db: Session, loc: Location, day: date, make: bool = True) -> list[dict]:
    """Every duty of the day at the location, from the modules that are on, and the board's own.
    make: create the day's checklists, cleaning tasks, reading times and prep duties first (as
    the modules do themselves on the day)."""
    now = utcnow()
    out: list[dict] = []
    local = lambda dt: ck.local_now(loc, dt) if dt else None  # noqa: E731

    if is_on(db, loc.id, "checklist"):
        if make:
            ck.ensure_runs(db, loc, day, now)
        scheduled = set()
        for r in db.scalars(select(CkRun).where(CkRun.location_id == loc.id, CkRun.day == day)):
            scheduled.add(r.checklist_id)
            st = ck.run_status(r, now)
            out.append({"key": f"checklist:run:{r.id}", "source": "checklist", "title": r.name,
                        "detail": f"{ck.KINDS.get(r.kind, r.kind)} checklist, due by {clock(loc, r.due_at)}",
                        "time": _hhmm(local(r.due_at)), "user_id": r.user_id, "user_name": r.user_name,
                        "state": st, "done": st in ("complete", "issues"),
                        "locked": bool(r.submitted_at) or st == "missed",
                        "one_off": not r.assignment_id, "reassigned_by": r.reassigned_by_name})
        for c in db.scalars(select(CkChecklist).where(CkChecklist.location_id == loc.id,
                                                      CkChecklist.status == "active", CkChecklist.version > 0)):
            if c.id in scheduled:
                continue
            out.append({"key": f"checklist:new:{c.id}", "source": "checklist", "title": c.name,
                        "detail": f"{ck.KINDS.get(c.kind, c.kind)} checklist, not given to anyone this day",
                        "time": c.due_time or "", "start_time": c.start_time or "", "due_time": c.due_time or "",
                        "user_id": None, "user_name": "", "state": "not_given", "done": False, "locked": False,
                        "needs_times": True})

    if is_on(db, loc.id, "cleaning"):
        if make:
            cl.ensure_jobs(db, loc, day)
        for j in db.scalars(select(ClJob).where(ClJob.location_id == loc.id, ClJob.day == day)):
            st = cl.job_status(j, now)
            out.append({"key": f"cleaning:{j.id}", "source": "cleaning",
                        "title": j.name + (f" ({j.equipment_name})" if j.equipment_name else ""),
                        "detail": f"Cleaning, due by {clock(loc, j.due_at)}" +
                                  (" · critical" if (j.rules or {}).get("critical") else ""),
                        "time": _hhmm(local(j.due_at)), "user_id": j.user_id, "user_name": j.user_name,
                        "state": st, "done": st == "done", "locked": bool(j.result) or st == "missed",
                        "reassigned_by": j.reassigned_by_name})

    if is_on(db, loc.id, "temperature_log"):
        if make:
            tl.ensure_rounds(db, loc, day)
        for r in db.scalars(select(TlRound).where(TlRound.location_id == loc.id, TlRound.day == day)
                            .order_by(TlRound.slot)):
            s = tl.round_state(db, r, now)
            n = len(r.unit_ids or []) + len(r.station_ids or [])
            out.append({"key": f"temperature_log:{r.id}", "source": "temperature_log",
                        "title": f"{r.name} temperatures",
                        "detail": f"Temperature Log at {clock(loc, r.due_at)}: {n} unit(s) and station(s)",
                        "time": _hhmm(local(r.due_at)), "user_id": r.user_id, "user_name": r.user_name,
                        "state": s["state"], "done": s["state"] == "done",
                        "locked": s["state"] in ("done", "missed"), "reassigned_by": r.reassigned_by_name})

    if is_on(db, loc.id, "prep_count"):
        if make:
            pc.carry_duties(db, loc, day)
        duties = pc.duties_of(db, loc.id, day)
        for c in sorted({it.category or "Other" for it in pc.items_of(db, loc.id)}, key=str.lower):
            d = duties.get(c)
            out.append({"key": f"prep_count:{c}", "source": "prep_count", "title": f"Prep: {c}",
                        "detail": "Prep Count Sheet category", "time": "", "user_id": d.user_id if d else None,
                        "user_name": d.user_name if d else "", "state": "given" if d else "not_given",
                        "done": False, "locked": False, "may_unassign": True})

    for x in db.scalars(select(DtDuty).where(DtDuty.location_id == loc.id, DtDuty.day == day)
                        .order_by(DtDuty.created_at)):
        out.append({"key": f"custom:{x.id}", "source": "custom", "title": x.title, "detail": x.note,
                    "time": x.time, "user_id": x.user_id, "user_name": x.user_name,
                    "state": "done" if x.done_at else "to_do", "done": bool(x.done_at),
                    "done_by": x.done_by_name, "locked": False, "may_unassign": True, "may_delete": True,
                    "id": x.id})
    if make:
        db.commit()
    for o in out:
        o["source_name"] = SOURCES[o["source"]]
        o["page"] = PAGES.get(o["source"], "")
    out.sort(key=lambda o: (o["time"] or "99:99", o["source"], o["title"].lower()))
    return out


def people_of(db: Session, loc: Location) -> list[User]:
    return ck.people_at(db, loc.id, WORKER_ROLES)


@router.get("")
def board(location_id: str, day: str | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    d = _day(loc, day, past_ok=True)
    _need(d >= business_day(loc) - timedelta(days=7), "The board shows the last 7 days", 422)
    duties = day_duties(db, loc, d, make=d >= business_day(loc))
    people = people_of(db, loc)
    row = db.scalar(select(DtDay).where(DtDay.location_id == loc.id, DtDay.day == d))
    today = business_day(loc)
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "day": d.isoformat(),
            "today": today.isoformat(), "last_day": (today + timedelta(days=AHEAD_DAYS)).isoformat(),
            "past": d < today, "working": (row.working if row else []) or [],
            "people": [{"id": u.id, "name": u.name or u.email, "role": u.role} for u in people],
            "duties": duties, "sources": SOURCES,
            "modules": [k for k in ("checklist", "cleaning", "temperature_log", "prep_count") if is_on(db, loc.id, k)]}


# ----------------------------------------------------------------------------- moving a duty

class MoveIn(In):
    location_id: str
    day: str | None = None
    key: str = Field(min_length=3, max_length=160)
    user_id: str | None = None        # None: back to "not given"
    start_time: str = ""              # a checklist given for this day only
    due_time: str = ""


def _person(db: Session, loc: Location, user_id: str) -> User:
    u = db.get(User, user_id)
    _need(bool(u) and u.active and u.id in {p.id for p in people_of(db, loc)},
          "Choose someone who works at this location", 422)
    return u


def _one_off_run(db: Session, loc: Location, user: User, day: date, c: CkChecklist, person: User,
                 start: str, due: str) -> CkRun:
    """A checklist given to someone for this day only (it has no weekly schedule that day)."""
    v = ck.current_version(db, c)
    _need(bool(v) and c.status == "active", "This checklist is not published", 409)
    try:
        parse_hhmm(start)
        parse_hhmm(due)
    except (ValueError, TypeError):
        raise HTTPException(422, "Give the start time and the due time")
    a = SimpleNamespace(id=None, start_time=start, due_time=due, sections=None)
    _need(at_local(loc, day, due) > utcnow(), "That due time has already passed", 422)
    run = CkRun(brand_id=loc.brand_id, location_id=loc.id, day=day)
    ck.fill_run(db, run, loc, a, c, v, person)
    run.reassigned_by_name = user.name
    db.add(run)
    db.flush()
    ck.notify(db, loc, [person], "assigned", f"{run.name} on {day:%a %b %d} is yours: due by "
              f"{clock(loc, run.due_at)}.", run=run, key=f"duty:{run.id}:{person.id}")
    audit(db, user, "create", "checklist_run", run.id, f"Duty Board: {run.name} on {day} given to {person.name}",
          location_id=loc.id)
    return run


@router.post("/move")
def move(body: MoveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Give a duty to a person (or take it back), in the module it belongs to."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    source, _, ref = body.key.partition(":")
    _need(source in SOURCES, "Unknown duty", 404)
    if source != "custom":
        _need(is_on(db, loc.id, source), f"{SOURCES[source]} is not on at this location", 404)
    person = _person(db, loc, body.user_id) if body.user_id else None

    if source == "checklist":
        kind, _, cid = ref.partition(":")
        if kind == "new":
            c = db.get(CkChecklist, cid)
            _need(bool(c) and c.location_id == loc.id, "Checklist not found", 404)
            _need(bool(person), "Drop it on a person to give it to them", 422)
            ck_router._assignee(db, loc, person.id, c)
            _one_off_run(db, loc, user, d, c, person, body.start_time or c.start_time,
                         body.due_time or c.due_time)
            db.commit()
            ck.deliver(db)
            return {"ok": True}
        run = db.get(CkRun, cid)
        _need(bool(run) and run.location_id == loc.id and run.day == d, "Checklist not found", 404)
        _need(not run.submitted_at, "That checklist was already submitted", 409)
        if not person:
            _need(not run.assignment_id, "A scheduled checklist always has someone: drop it on another person", 422)
            _need(not run.started_at, "It was already started", 409)
            audit(db, user, "delete", "checklist_run", run.id, f"Duty Board: {run.name} on {d} taken back",
                  location_id=loc.id)
            db.delete(run)
            db.commit()
            return {"ok": True}
        if run.assignment_id:
            ck_router.cover(run.assignment_id, ck_router.CoverIn(location_id=loc.id, day=d, user_id=person.id),
                            user, db)
            return {"ok": True}
        c = db.get(CkChecklist, run.checklist_id)
        ck_router._assignee(db, loc, person.id, c)
        old = run.user_name
        run.user_id, run.user_name, run.reassigned_by_name, run.updated_at = person.id, person.name, user.name, utcnow()
        ck.notify(db, loc, [person], "assigned", f"{run.name} on {d:%a %b %d} is yours: due by "
                  f"{clock(loc, run.due_at)}.", run=run, key=f"duty:{run.id}:{person.id}")
        audit(db, user, "reassign", "checklist_run", run.id, f"Duty Board: {run.name} on {d}: {old} -> {person.name}",
              location_id=loc.id)
        db.commit()
        ck.deliver(db)
        return {"ok": True}

    if source == "cleaning":
        _need(bool(person), "A cleaning task always has someone: drop it on another person", 422)
        j = db.get(ClJob, ref)
        _need(bool(j) and j.location_id == loc.id and j.day == d, "Cleaning task not found", 404)
        cl_router.reassign(j.id, cl_router.ReassignIn(location_id=loc.id, user_id=person.id), user, db)
        return {"ok": True}

    if source == "temperature_log":
        _need(bool(person), "A reading time always has someone: drop it on another person", 422)
        r = db.get(TlRound, ref)
        _need(bool(r) and r.location_id == loc.id and r.day == d, "Reading time not found", 404)
        _need(tl.round_state(db, r, utcnow())["state"] not in ("done", "missed"), "That reading time is over", 409)
        tl_router.reassign(r.id, tl_router.ReassignIn(location_id=loc.id, user_id=person.id), user, db)
        return {"ok": True}

    if source == "prep_count":
        pc_router.set_duty(pc_router.DutyIn(location_id=loc.id, day=d.isoformat(), category=ref,
                                            user_id=person.id if person else None), user, db)
        return {"ok": True}

    x = db.get(DtDuty, ref)
    _need(bool(x) and x.location_id == loc.id and x.day == d, "Duty not found", 404)
    old = x.user_name or "nobody"
    x.user_id, x.user_name, x.updated_at = (person.id, person.name, utcnow()) if person else (None, "", utcnow())
    audit(db, user, "update", "duty", x.id, f"Duty Board: {x.title} on {d}: {old} -> {x.user_name or 'nobody'}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- the board's own duties

class DutyIn(In):
    location_id: str
    day: str | None = None
    title: str = Field(min_length=1, max_length=200)
    note: str = Field("", max_length=1000)
    time: str = ""
    user_id: str | None = None


def _time(v: str) -> str:
    if not v:
        return ""
    try:
        return parse_hhmm(v).strftime("%H:%M")
    except (ValueError, TypeError):
        raise HTTPException(422, "Give the time as HH:MM")


@router.post("/custom")
def add_duty(body: DutyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    person = _person(db, loc, body.user_id) if body.user_id else None
    x = DtDuty(brand_id=loc.brand_id, location_id=loc.id, day=d, title=body.title, note=body.note,
               time=_time(body.time), user_id=person.id if person else None,
               user_name=person.name if person else "", by_name=user.name)
    db.add(x)
    audit(db, user, "create", "duty", x.id, f"Duty Board: {x.title} on {d}", location_id=loc.id)
    db.commit()
    return {"id": x.id}


@router.put("/custom/{did}")
def edit_duty(did: str, body: DutyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    x = db.get(DtDuty, did)
    _need(bool(x) and x.location_id == loc.id, "Duty not found", 404)
    x.title, x.note, x.time, x.updated_at = body.title, body.note, _time(body.time), utcnow()
    db.commit()
    return {"ok": True}


@router.delete("/custom/{did}")
def delete_duty(did: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    x = db.get(DtDuty, did)
    _need(bool(x) and x.location_id == loc.id, "Duty not found", 404)
    audit(db, user, "delete", "duty", x.id, f"Duty Board: {x.title} on {x.day} removed", location_id=loc.id)
    db.delete(x)
    db.commit()
    return {"ok": True}


class DoneIn(In):
    location_id: str
    done: bool = True


@router.post("/custom/{did}/done")
def duty_done(did: str, body: DoneIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The person ticks their duty done (or a manager does)."""
    loc, role = _ctx(db, user, body.location_id)
    x = db.get(DtDuty, did)
    _need(bool(x) and x.location_id == loc.id, "Duty not found", 404)
    _need(ck.manages(role) or x.user_id == user.id, "This duty is someone else's")
    x.done_at, x.done_by_name = (utcnow(), user.name) if body.done else (None, "")
    x.updated_at = utcnow()
    db.commit()
    return {"ok": True}


class CopyIn(In):
    location_id: str
    day: str | None = None
    from_day: str


@router.post("/custom/copy")
def copy_duties(body: CopyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The board's own duties of another day, copied (with the same people) to this day."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    src = _day(loc, body.from_day, past_ok=True)
    _need(src != d, "Choose another day to copy from", 422)
    have = {x.title.lower() for x in db.scalars(select(DtDuty).where(DtDuty.location_id == loc.id, DtDuty.day == d))}
    staff = {p.id for p in people_of(db, loc)}
    n = 0
    for x in db.scalars(select(DtDuty).where(DtDuty.location_id == loc.id, DtDuty.day == src)):
        if x.title.lower() in have:
            continue
        keep = x.user_id in staff
        db.add(DtDuty(brand_id=loc.brand_id, location_id=loc.id, day=d, title=x.title, note=x.note, time=x.time,
                      user_id=x.user_id if keep else None, user_name=x.user_name if keep else "",
                      by_name=user.name))
        n += 1
    db.commit()
    return {"copied": n}


class WorkingIn(In):
    location_id: str
    day: str | None = None
    user_ids: list[str]


@router.put("/working")
def set_working(body: WorkingIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who is working that day: the board shows them first."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    staff = {p.id for p in people_of(db, loc)}
    ids = [i for i in dict.fromkeys(body.user_ids) if i in staff]
    row = db.scalar(select(DtDay).where(DtDay.location_id == loc.id, DtDay.day == d))
    if not row:
        row = DtDay(location_id=loc.id, day=d)
        db.add(row)
    row.working, row.by_name, row.updated_at = ids, user.name, utcnow()
    db.commit()
    return {"working": ids}


# ----------------------------------------------------------------------------- my duties

@router.get("/mine")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Today's duties given to me, at each of my locations."""
    out = []
    for lid in ck.location_ids(db, user):
        if not has_board(db, lid):
            continue
        loc = db.get(Location, lid)
        if not loc or user.id not in {p.id for p in people_of(db, loc)}:
            continue
        d = business_day(loc)
        mine_ = [x for x in day_duties(db, loc, d) if x["user_id"] == user.id]
        if mine_:
            out.append({"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "day": d.isoformat(),
                        "duties": mine_})
    return {"locations": out}


@router.get("/where")
def where(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The locations where this person can open the Duty Board."""
    out = []
    for lid in ck.location_ids(db, user):
        role = ck.role_at(db, user, lid)
        if ck.manages(role) and has_board(db, lid):
            loc = db.get(Location, lid)
            out.append({"id": loc.id, "name": loc.name, "city": loc.city})
    return {"locations": sorted(out, key=lambda x: (x["city"] or "", x["name"]))}
