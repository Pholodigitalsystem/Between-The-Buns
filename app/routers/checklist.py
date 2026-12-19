"""Checklist (Phase 1 Task Management, module 1), following SOP - Checklist Module (Opening,
Closing and Mid-Shift). Who may do what, the times, statuses and alerts are in app/checklist.py;
reading and writing files in app/checklist_files.py.

A checklist is built (or imported, or copied from a franchise template), saved as a draft and
published. People are given it on the days it repeats; each day makes a "run" for each of them,
which they complete task by task (Done or Not done, photos and comments) and submit. Managers
review and sign off. Records, photos and comments are kept for 30 days.
"""
import base64
import binascii
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import checklist as ck_rules
from ..audit import audit
from ..checklist import (DAY_NAMES, KINDS, LINKS, METHODS, REVIEW_NAMES, ROLE_NAMES, STATUS_NAMES,
                         TYPES, answers_of, business_day, check_answer, check_times,
                         clean_content, clock, copy_content, current_version, deliver,
                         describe_changes, device_time, ensure_runs, fill_run, location_ids,
                         locked_changes, make_run, manages, managers_of, merge_template, notify,
                         notify_corporate, oversees, people_at, range_text, refresh_run, role_at,
                         run_counts, run_status, task_count, tasks_of, values)
from ..checklist_files import (ImportProblem, checklist_rows, COLUMNS, pdf_checklist, pdf_run,
                               pdf_table, read_import, template_csv, template_xlsx, to_csv, to_xlsx)
from ..db import get_db
from ..deps import admin_brand_ids, admin_of_brand, admins_of_brand, current_user, is_admin
from ..models import (Brand, CkAlert, CkAnswer, CkAssignment, CkChecklist, CkOverride, CkRun,
                      CkSettings, CkVersion, Location, Photo, RepairItem, User, utcnow)
from ..notify import email_ready, mobile, text_ready
from ..phase1 import BY_KEY, is_on
from .manuals import manual_link

router = APIRouter(prefix="/api/checklists", tags=["checklist"])

MAX_PHOTO_BYTES = 600_000
MAX_PHOTOS = 6  # per task
PHOTO_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}
FORMATS = {"csv": "text/csv; charset=utf-8",
           "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
           "pdf": "application/pdf"}


# ----------------------------------------------------------------------------- checks

def _need(ok: bool, what: str) -> None:
    if not ok:
        raise HTTPException(403, what)


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = role_at(db, user, location_id or "")
    if not role:
        raise HTTPException(404, "Location not found, or the Checklist is not turned on there")
    return db.get(Location, location_id), role


def _manager(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _loc_name(loc: Location) -> str:
    return f"{loc.name}{f' ({loc.city})' if loc.city and loc.city not in loc.name else ''}"


def _checklist(db: Session, checklist_id: str, loc: Location) -> CkChecklist:
    c = db.get(CkChecklist, checklist_id)
    if not c or c.brand_id != loc.brand_id or (c.location_id and c.location_id != loc.id):
        raise HTTPException(404, "Checklist not found")
    return c


def _may_edit(c: CkChecklist, role: str) -> None:
    if c.location_id is None:
        _need(role == "admin", "Franchise templates are changed by Corporate (an admin). Copy "
                               "it to your location to add your own tasks.")
    else:
        _need(manages(role), "Only a manager, the owner or Corporate can change checklists")


def _days(days: list[int]) -> list[int]:
    out = sorted({int(d) for d in days if 0 <= int(d) <= 6})
    return out


def _days_text(days: list[int]) -> str:
    days = sorted(days or [])
    if days == list(range(7)):
        return "every day"
    if days == list(range(5)):
        return "weekdays"
    if days == [5, 6]:
        return "weekends"
    return ", ".join(DAY_NAMES[d] for d in days) or "no days"


def _hhmm(v: str) -> str:
    v = (v or "").strip()
    if not v:
        return ""
    t = ck_rules.parse_hhmm(v)
    return t.strftime("%H:%M")


def _hm12(v: str) -> str:
    """ "23:00" -> "11:00 PM", for messages people read."""
    try:
        h, m = (int(x) for x in v.split(":"))
    except (AttributeError, ValueError):
        return v or ""
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _guess_kind(name: str) -> str:
    n = (name or "").lower()
    for word, kind in (("open", "opening"), ("clos", "closing"), ("mid", "mid_shift"),
                       ("inspect", "inspection")):
        if word in n:
            return kind
    return "other"


def _decode_image(data: str) -> tuple[bytes, str]:
    raw = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        content = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "That photo could not be read")
    kind = next((t for magic, t in PHOTO_TYPES.items() if content.startswith(magic)), None)
    if not kind or (kind == "image/webp" and content[8:12] != b"WEBP"):
        raise HTTPException(422, "Use a photo (JPEG, PNG or WebP)")
    if len(content) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "The photo is too large")
    return content, kind


def _file(data: bytes, fmt: str, name: str) -> Response:
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "", name).strip() or "checklist"
    return Response(data, media_type=FORMATS[fmt], headers={
        "Content-Disposition": f'attachment; filename="{safe}.{fmt}"',
        "Cache-Control": "private, no-store"})


def _fmt(fmt: str) -> str:
    if fmt not in FORMATS:
        raise HTTPException(404, "Use csv, xlsx or pdf")
    return fmt


# ----------------------------------------------------------------------------- shapes

def checklist_out(db: Session, c: CkChecklist, loc: Location | None = None) -> dict:
    tpl = db.get(CkChecklist, c.template_id) if c.template_id else None
    assigned = list(db.scalars(select(CkAssignment).where(CkAssignment.checklist_id == c.id,
                                                          CkAssignment.active.is_(True))))
    names = []
    for a in assigned:
        u = db.get(User, a.user_id)
        if u and u.name not in names:
            names.append(u.name)
    return {"id": c.id, "name": c.name, "kind": c.kind, "kind_name": TYPES.get(c.kind, c.kind),
            "template": c.location_id is None, "location_id": c.location_id,
            "status": c.status, "version": c.version, "days": c.days or [],
            "days_text": _days_text(c.days or []), "start_time": c.start_time,
            "due_time": c.due_time, "remind_before": c.remind_before,
            "remind_again": c.remind_again, "owner_after": c.owner_after,
            "owner_repeat": c.owner_repeat, "links": c.links or [],
            "tasks": task_count(c.draft), "people": names,
            "template_id": c.template_id, "template_name": tpl.name if tpl else "",
            "template_version": c.template_version,
            "template_update": bool(tpl and tpl.status == "active"
                                    and tpl.version > (c.template_version or 0)),
            "has_changes": _has_changes(db, c), "updated_at": _iso(c.updated_at),
            "updated_by_name": c.updated_by_name, "published_at": _iso(c.published_at),
            "published_by_name": c.published_by_name}


def _has_changes(db: Session, c: CkChecklist) -> bool:
    v = current_version(db, c)
    if not v:
        return True
    return ((c.draft or {}).get("sections") != (v.content or {}).get("sections")
            or bool((c.draft or {}).get("pending")))


def run_out(db: Session, run: CkRun, loc: Location, now: datetime | None = None) -> dict:
    now = now or utcnow()
    status = run_status(run, now)
    c = run.counts or {}
    return {"id": run.id, "name": run.name, "kind": run.kind, "kind_name": TYPES.get(run.kind, run.kind),
            "day": run.day.isoformat(), "location_id": run.location_id,
            "location_name": _loc_name(loc), "checklist_id": run.checklist_id,
            "user_id": run.user_id, "user_name": run.user_name, "status": status,
            "assignment_id": run.assignment_id,
            "status_name": STATUS_NAMES[status],
            "review": run.review, "review_name": REVIEW_NAMES.get(run.review, "")
            if run.submitted_at or run.review else "",
            "start": clock(loc, run.start_at), "due": clock(loc, run.due_at),
            "start_at": _iso(run.start_at), "due_at": _iso(run.due_at),
            "missed_at": _iso(run.missed_at), "started_at": _iso(run.started_at),
            "submitted_at": _iso(run.submitted_at), "submitted": clock(loc, run.submitted_at),
            "submitted_by_name": run.submitted_by_name,
            "late": bool(run.submitted_at and run.submitted_at > run.due_at),
            "reviewed_at": _iso(run.reviewed_at), "reviewed_by_name": run.reviewed_by_name,
            "review_note": run.review_note, "counts": c, "issues": run.issues,
            "sections": [s["name"] for s in (run.content or {}).get("sections", [])],
            "reassigned_by_name": run.reassigned_by_name, "version": run.version}


def answer_out(a: CkAnswer, loc: Location) -> dict:
    offline = bool(a.device_at and a.answered_at and a.answered_at - a.device_at > timedelta(minutes=2))
    return {"result": a.result, "value": a.value, "comment": a.comment, "repair": a.repair,
            "out_of_range": a.out_of_range, "photos": a.photos or [],
            "answered_at": _iso(a.answered_at), "at": clock(loc, a.answered_at),
            "device_at": _iso(a.device_at), "offline": offline,
            "done_at": clock(loc, a.device_at if offline else a.answered_at),
            "by_name": a.by_name,
            "history": [{**h, "at_clock": h.get("at_clock", "")} for h in a.history or []]}


def _editable(run: CkRun, now: datetime | None = None) -> bool:
    now = now or utcnow()
    if run.review == "sent_back":
        return True
    return not run.submitted_at and now < run.missed_at


def _links(db: Session, run: CkRun) -> list[dict]:
    out = []
    for key in run.links or []:
        info = LINKS.get(key)
        if info and BY_KEY.get(info["module"], {}).get("ready") and \
                is_on(db, run.location_id, info["module"]):
            item = {"key": key, "name": info["name"],
                    "page": info["page"].replace("{loc}", run.location_id)}
            if key == "cleaning_today":
                from ..models import ClJob
                jobs = list(db.scalars(select(ClJob).where(ClJob.location_id == run.location_id,
                                                           ClJob.day == run.day)))
                item["name"] = (f"Cleaning tasks done today: "
                                f"{sum(1 for j in jobs if j.result == 'done')} of {len(jobs)}")
            out.append(item)
    return out


def _issues(run: CkRun, answers: dict) -> list[dict]:
    """Not done, out of range and repairs: at the top of the review (SOP 11.3)."""
    out = []
    for t in ck_rules.tasks_of(run.content).values():
        a = answers.get(t["id"])
        if not a:
            continue
        what = []
        if a.result == "not_done":
            what.append("Not done")
        if a.out_of_range:
            what.append(f"{a.value} {t.get('unit') or ''} is outside {range_text(t)}".strip())
        if a.repair:
            what.append("Repair needed")
        if what:
            out.append({"task_id": t["id"], "text": t["text"], "section": t["section"],
                        "critical": t["critical"], "what": what, "comment": a.comment})
    out.sort(key=lambda i: (not i["critical"], "Not done" not in i["what"]))
    return out


def run_detail(db: Session, run: CkRun, loc: Location, user: User, role: str) -> dict:
    now = utcnow()
    answers = answers_of(db, run.id)
    sections = []
    for s in (run.content or {}).get("sections", []):
        tasks = []
        for t in s["tasks"]:
            a = answers.get(t["id"])
            manual = manual_link(db, user, loc.id, t["manual_id"]) if t.get("manual_id") else None
            tasks.append({**t, "range": range_text(t) if t["kind"] == "number" and
                          (t.get("min") is not None or t.get("max") is not None) else "",
                          "answer": answer_out(a, loc) if a else None, "manual": manual})
        sections.append({"id": s["id"], "name": s["name"], "tasks": tasks})
    mine = run.user_id == user.id
    edit = _editable(run, now)
    return {**run_out(db, run, loc, now), "content": {"sections": sections},
            "links": _links(db, run), "issues": _issues(run, answers),
            "initials": run.initials, "has_signature": bool(run.signature_id),
            "signature_id": run.signature_id,
            "can": {"answer": mine and edit, "submit": mine and edit,
                    "review": manages(role) and bool(run.submitted_at) and run.review != "approved",
                    "correct": manages(role) and bool(run.submitted_at),
                    "reassign": manages(role) and not run.submitted_at and edit}}


def _run_for(db: Session, user: User, run_id: str) -> tuple[CkRun, Location, str]:
    run = db.get(CkRun, run_id)
    role = role_at(db, user, run.location_id) if run else None
    if not run or not role or (run.user_id != user.id and not manages(role)):
        raise HTTPException(404, "Checklist not found")
    return run, db.get(Location, run.location_id), role


def _recount(db: Session, run: CkRun) -> None:
    run.counts = run_counts(run, answers_of(db, run.id))
    run.issues = run.counts["not_done"]
    run.updated_at = utcnow()


def _repair_tag(db: Session, run: CkRun, loc: Location, task: dict, a: CkAnswer,
                user: User) -> None:
    """A comment tagged Repair needed adds an item to the Repair List (SOP 16.4)."""
    key = f"{run.id}:{task['id']}"
    item = db.scalar(select(RepairItem).where(RepairItem.source_key == key))
    if a.repair:
        if not item:
            item = RepairItem(brand_id=loc.brand_id, location_id=loc.id, source="checklist",
                              source_id=run.id, source_key=key, created_by=user.id,
                              created_by_name=user.name)
            db.add(item)
            notify(db, loc, managers_of(db, loc.id), "repair",
                   f"Repair needed ({run.name}): {task['text']}. {a.comment}".strip(),
                   run=run, key=f"repair:{key}")
        item.source_name, item.what = run.name, task["text"][:300]
        item.note, item.photos = a.comment, list(a.photos or [])
    elif item and item.status == "open" and not item.fixed_at:
        db.delete(item)


# ----------------------------------------------------------------------------- status and home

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


def _my_runs(db: Session, user: User, loc: Location, day: date, now: datetime) -> list[CkRun]:
    rows = db.scalars(select(CkRun).where(CkRun.location_id == loc.id, CkRun.user_id == user.id,
                                          CkRun.day >= day - timedelta(days=KEEP_LOOKBACK))
                      .order_by(CkRun.due_at))
    out = []
    for r in rows:
        if r.day == day or r.review == "sent_back" or (not r.submitted_at and now < r.missed_at):
            out.append(r)
    return out


KEEP_LOOKBACK = 31


def _alerts_for(db: Session, user: User, loc: Location | None, unread_only: bool = False,
                limit: int = 100) -> list[CkAlert]:
    q = select(CkAlert).where(CkAlert.created_at >= utcnow() - timedelta(days=ck_rules.KEEP_DAYS))
    if is_admin(user):
        q = q.where((CkAlert.user_id == user.id) | (CkAlert.user_id.is_(None)))
        if loc:
            q = q.where(CkAlert.brand_id == loc.brand_id)
        scope = admin_brand_ids(db, user)
        if scope is not None:
            q = q.where(CkAlert.brand_id.in_(scope or {""}))
    else:
        q = q.where(CkAlert.user_id == user.id)
    if loc and not is_admin(user):
        q = q.where(CkAlert.location_id == loc.id)
    rows = list(db.scalars(q.order_by(CkAlert.created_at.desc(), CkAlert.id.desc()).limit(300)))
    if unread_only:
        rows = [a for a in rows if not _read(a, user)]
    return rows[:limit]


def _read(a: CkAlert, user: User) -> bool:
    return bool(a.read_at) if a.user_id else user.id in (a.read_by or [])


def alert_out(a: CkAlert, user: User) -> dict:
    return {"id": a.id, "kind": a.kind, "message": a.message, "run_id": a.run_id,
            "checklist_id": a.checklist_id, "location_id": a.location_id,
            "created_at": _iso(a.created_at), "read": _read(a, user),
            "corporate": a.user_id is None, "email": a.email_state, "text": a.text_state}


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    now = utcnow()
    day = business_day(loc, now)
    ensure_runs(db, loc, day, now)
    mine = _my_runs(db, user, loc, day, now)
    review = 0
    repairs = 0
    overrides = 0
    if manages(role):
        review = len(list(db.scalars(select(CkRun.id).where(
            CkRun.location_id == loc.id, CkRun.submitted_at.is_not(None), CkRun.review == ""))))
        repairs = len(list(db.scalars(select(RepairItem.id).where(
            RepairItem.location_id == loc.id, RepairItem.status == "open"))))
    unread = _alerts_for(db, user, loc, unread_only=True, limit=20)
    updates = [c for c in db.scalars(select(CkChecklist).where(
        CkChecklist.location_id == loc.id, CkChecklist.template_id.is_not(None),
        CkChecklist.status != "archived")) if checklist_out(db, c)["template_update"]] \
        if manages(role) else []
    if role == "admin":
        overrides = len(list(db.scalars(select(CkOverride.id).where(
            CkOverride.brand_id == loc.brand_id, CkOverride.at >= now - timedelta(days=30)))))
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city,
                         "brand_id": loc.brand_id},
            "role": role, "role_name": ROLE_NAMES[role], "day": day.isoformat(),
            "day_name": f"{day:%A, %B} {day.day}",
            "can": {"manage": manages(role), "oversee": oversees(role), "admin": role == "admin"},
            "my_runs": [run_out(db, r, loc, now) for r in mine],
            "counts": {"review": review, "repairs": repairs, "alerts": len(unread),
                       "overrides": overrides, "template_updates": len(updates)},
            "alerts": [alert_out(a, user) for a in unread],
            "types": TYPES, "kinds": KINDS, "day_names": DAY_NAMES, "methods": METHODS,
            "links": {k: {"name": v["name"], "ready": bool(BY_KEY.get(v["module"], {}).get("ready")),
                          "on": is_on(db, loc.id, v["module"])} for k, v in LINKS.items()},
            "manuals": bool(BY_KEY.get("manuals", {}).get("ready")) and is_on(db, loc.id, "manuals"),
            "email_ready": email_ready(), "text_ready": text_ready()}


@router.get("/today")
def today(location_id: str, day: date | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """The manager dashboard: the day's checklists and their status (SOP 13.1)."""
    loc, role = _manager(db, user, location_id)
    now = utcnow()
    today_ = business_day(loc, now)
    day = day or today_
    if day == today_:
        ensure_runs(db, loc, day, now)
    runs = list(db.scalars(select(CkRun).where(CkRun.location_id == loc.id, CkRun.day == day)
                          .order_by(CkRun.due_at, CkRun.name)))
    out = [run_out(db, r, loc, now) for r in runs]
    counts: dict = {}
    for r in out:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    waiting = list(db.scalars(select(CkRun).where(
        CkRun.location_id == loc.id, CkRun.submitted_at.is_not(None), CkRun.review == "")
        .order_by(CkRun.submitted_at.desc()).limit(50)))
    return {"day": day.isoformat(), "today": today_.isoformat(), "runs": out, "counts": counts,
            "waiting": [run_out(db, r, loc, now) for r in waiting]}


# ----------------------------------------------------------------------------- doing a checklist

class AnswerIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    result: str = ""
    value: str = Field("", max_length=200)
    comment: str = Field("", max_length=2000)
    repair: bool = False
    device_at: float | None = None


class PhotoIn(BaseModel):
    data: str = Field(max_length=900_000)
    device_at: float | None = None


class SubmitIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    initials: str = Field("", max_length=5)
    signature: str | None = Field(None, max_length=400_000)
    device_at: float | None = None


@router.get("/runs/{run_id}")
def get_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    run, loc, role = _run_for(db, user, run_id)
    refresh_run(db, run)
    return run_detail(db, run, loc, user, role)


def _own_open(db: Session, user: User, run_id: str) -> tuple[CkRun, Location, str]:
    run, loc, role = _run_for(db, user, run_id)
    if run.user_id != user.id:
        raise HTTPException(403, f"This checklist is {run.user_name}'s. Only they can fill it in; "
                                 "a manager can correct it after it is submitted.")
    if not _editable(run):
        if run.submitted_at:
            raise HTTPException(409, "This checklist was submitted and is read-only. Ask a manager "
                                     "to correct an entry.")
        raise HTTPException(409, "Missed: the day is over, so this checklist can no longer be "
                                 "filled in.")
    return run, loc, role


def _start(run: CkRun, now: datetime) -> None:
    if not run.started_at:
        run.started_at = now


@router.post("/runs/{run_id}/start")
def start_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    run, loc, _ = _run_for(db, user, run_id)
    if run.user_id == user.id and _editable(run) and not run.started_at:
        refresh_run(db, run)
        _start(run, utcnow())
        db.commit()
    return {"started_at": _iso(run.started_at)}


def _task(run: CkRun, task_id: str) -> dict:
    t = ck_rules.tasks_of(run.content).get(task_id)
    if not t:
        raise HTTPException(404, "That task is not on this checklist (it may have been updated). "
                                 "Open the checklist again.")
    return t


@router.put("/runs/{run_id}/answers/{task_id}")
def answer(run_id: str, task_id: str, body: AnswerIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    run, loc, _ = _own_open(db, user, run_id)
    task = _task(run, task_id)
    if task.get("cleaning_id"):
        raise HTTPException(409, "This is a Cleaning Schedule task: open it and finish it there, "
                                 "with its photos. It then shows as done here too.")
    now = utcnow()
    a = db.scalar(select(CkAnswer).where(CkAnswer.run_id == run.id, CkAnswer.task_id == task_id))
    if not a:
        a = CkAnswer(run_id=run.id, task_id=task_id, photos=[], history=[])
        db.add(a)
    was = a.result
    if body.result == "":
        a.result, a.value, a.out_of_range = "", "", False
        a.comment, a.repair = body.comment, body.repair and bool(body.comment)
    else:
        value, out_of_range = check_answer(task, body.result, body.value, body.comment,
                                           a.photos or [])
        a.result, a.value, a.out_of_range = body.result, value, out_of_range
        a.comment = body.comment
        if body.repair and not body.comment:
            raise HTTPException(422, "Write what needs repairing in the comment")
        a.repair = body.repair
    a.answered_at, a.device_at = now, device_time(body.device_at, now)
    a.by_id, a.by_name = user.id, user.name
    _start(run, now)
    db.flush()
    _repair_tag(db, run, loc, task, a, user)
    _recount(db, run)
    urgent = []
    if a.result == "not_done" and task["critical"] and was != "not_done":
        urgent = notify(db, loc, managers_of(db, loc.id), "critical",
                        f"Critical item not done ({run.name}, {user.name}): {task['text']}. "
                        f"Comment: {a.comment}", run=run, key=f"crit:{run.id}:{task_id}")
    db.commit()
    if urgent:
        deliver(db)  # SOP 7.3 and 9.4: right away
    return {"answer": answer_out(a, loc), "counts": run.counts,
            "status": run_status(run), "started_at": _iso(run.started_at)}


@router.post("/runs/{run_id}/answers/{task_id}/photos")
def add_photo(run_id: str, task_id: str, body: PhotoIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    run, loc, _ = _own_open(db, user, run_id)
    task = _task(run, task_id)
    content, kind = _decode_image(body.data)
    a = db.scalar(select(CkAnswer).where(CkAnswer.run_id == run.id, CkAnswer.task_id == task_id))
    if not a:
        a = CkAnswer(run_id=run.id, task_id=task_id, photos=[], history=[], by_id=user.id,
                     by_name=user.name)
        db.add(a)
    if len(a.photos or []) >= MAX_PHOTOS:
        raise HTTPException(422, f"A task can have up to {MAX_PHOTOS} photos")
    p = Photo(location_id=loc.id, content_type=kind, content=content, created_by=user.id,
              purpose="checklist")
    db.add(p)
    db.flush()
    a.photos = list(a.photos or []) + [p.id]
    _start(run, utcnow())
    if a.repair:
        _repair_tag(db, run, loc, task, a, user)
    db.commit()
    return {"photo_id": p.id, "photos": a.photos}


@router.get("/runs/{run_id}/photos/{photo_id}")
def run_photo(run_id: str, photo_id: str, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    run, _, _ = _run_for(db, user, run_id)
    ids = {run.signature_id} | {p for a in answers_of(db, run.id).values() for p in a.photos or []}
    p = db.get(Photo, photo_id) if photo_id in ids else None
    if not p:
        raise HTTPException(404, "No photo")
    return Response(p.content, media_type=p.content_type,
                    headers={"Cache-Control": "private, max-age=86400"})


@router.post("/runs/{run_id}/submit")
def submit(run_id: str, body: SubmitIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    run, loc, _ = _own_open(db, user, run_id)
    answers = answers_of(db, run.id)
    missing, problems = [], []
    tasks = ck_rules.tasks_of(run.content)
    # Critical items are checked first (SOP 10.4).
    for t in sorted(tasks.values(), key=lambda t: not t["critical"]):
        a = answers.get(t["id"])
        if not a or not a.result:
            missing.append(("Critical: " if t["critical"] else "") + t["text"])
            continue
        try:
            check_answer(t, a.result, a.value, a.comment, a.photos or [])
        except ValueError as e:
            problems.append(str(e))
    if missing:
        raise HTTPException(422, f"Mark every task Done or Not done first. {len(missing)} "
                                 f"left: " + "; ".join(missing[:5]) + ("..." if len(missing) > 5 else ""))
    if problems:
        raise HTTPException(422, problems[0])
    initials = re.sub(r"[^A-Za-z]", "", body.initials or "").upper()[:4]
    if not initials and not body.signature:
        raise HTTPException(422, "Add your initials or sign at the end of the checklist")
    now = utcnow()
    if body.signature:
        content, kind = _decode_image(body.signature)
        p = Photo(location_id=loc.id, content_type=kind, content=content, created_by=user.id,
                  purpose="checklist")
        db.add(p)
        db.flush()
        run.signature_id = p.id
    was_sent_back = run.review == "sent_back"
    run.initials = initials
    run.submitted_at, run.submitted_by_name = now, user.name
    run.submit_device_at = device_time(body.device_at, now)
    run.review = ""
    _start(run, now)
    _recount(db, run)
    if run.issues:
        notify(db, loc, managers_of(db, loc.id), "issues",
               f"{run.name} ({user.name}) was submitted with {run.issues} task"
               f"{'s' if run.issues != 1 else ''} not done.", run=run,
               key=f"issues:{run.id}:{now:%Y%m%d%H%M%S}")
    audit(db, user, "submit", "checklist_run", run.id,
          f"{run.name} ({run.day}) submitted{' again' if was_sent_back else ''}: "
          f"{run.counts['done']} done, {run.counts['not_done']} not done", location_id=loc.id)
    db.commit()
    return run_detail(db, run, loc, user, role_at(db, user, loc.id))


# ----------------------------------------------------------------------------- review

class ReviewIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    note: str = Field("", max_length=1000)


class SendBackIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=1000)


class CorrectIn(AnswerIn):
    reason: str = Field(min_length=1, max_length=500)


def _reviewable(db: Session, user: User, run_id: str) -> tuple[CkRun, Location, str]:
    run, loc, role = _run_for(db, user, run_id)
    _need(manages(role), "Only a manager, the owner or Corporate can review checklists")
    if not run.submitted_at:
        raise HTTPException(409, "This checklist has not been submitted")
    return run, loc, role


@router.post("/runs/{run_id}/approve")
def approve(run_id: str, body: ReviewIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    run, loc, role = _reviewable(db, user, run_id)
    run.review, run.review_note = "approved", body.note
    run.reviewed_at, run.reviewed_by_name = utcnow(), user.name
    audit(db, user, "approve", "checklist_run", run.id,
          f"{run.name} ({run.day}, {run.user_name}) signed off", location_id=loc.id)
    db.commit()
    return run_detail(db, run, loc, user, role)


@router.post("/runs/{run_id}/send-back")
def send_back(run_id: str, body: SendBackIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    run, loc, role = _reviewable(db, user, run_id)
    now = utcnow()
    run.review, run.review_note = "sent_back", body.reason
    run.reviewed_at, run.reviewed_by_name = now, user.name
    run.submitted_at = None
    notify(db, loc, [db.get(User, run.user_id)], "sent_back",
           f"Sent back: {run.name} ({run.day:%a %b %d}). {body.reason}", run=run,
           key=f"back:{run.id}:{now:%Y%m%d%H%M%S}")
    audit(db, user, "send_back", "checklist_run", run.id,
          f"{run.name} ({run.day}, {run.user_name}) sent back: {body.reason}", location_id=loc.id)
    db.commit()
    deliver(db)
    return run_detail(db, run, loc, user, role)


@router.put("/runs/{run_id}/answers/{task_id}/correct")
def correct(run_id: str, task_id: str, body: CorrectIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Only a manager corrects a submitted entry, with a reason (SOP 11.4)."""
    run, loc, role = _reviewable(db, user, run_id)
    task = _task(run, task_id)
    a = db.scalar(select(CkAnswer).where(CkAnswer.run_id == run.id, CkAnswer.task_id == task_id))
    if not a:
        raise HTTPException(404, "That task has no entry")
    value, out_of_range = check_answer(task, body.result, body.value, body.comment, a.photos or [])
    old = {"result": a.result, "value": a.value, "comment": a.comment, "repair": a.repair}
    now = utcnow()
    a.history = list(a.history or []) + [{
        "at": now.isoformat(), "at_clock": clock(loc, now), "by": user.name,
        "reason": body.reason, "old": old}]
    a.result, a.value, a.out_of_range = body.result, value, out_of_range
    a.comment, a.repair = body.comment, body.repair and bool(body.comment)
    _repair_tag(db, run, loc, task, a, user)
    _recount(db, run)
    audit(db, user, "correct", "checklist_run", run.id,
          f"{run.name} ({run.day}): \"{task['text'][:80]}\" corrected. Reason: {body.reason}",
          old=old, new={"result": a.result, "value": a.value, "comment": a.comment,
                        "repair": a.repair}, location_id=loc.id)
    db.commit()
    return run_detail(db, run, loc, user, role)


# ----------------------------------------------------------------------------- building checklists

class ChecklistIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    template: bool = False
    name: str = Field(min_length=1, max_length=160)
    kind: str = "opening"
    days: list[int] = []
    start_time: str = ""
    due_time: str = ""
    remind_before: int = Field(30, ge=0, le=1440)
    remind_again: int = Field(0, ge=0, le=1440)
    owner_after: int | None = Field(60, ge=0, le=2880)
    owner_repeat: int = Field(0, ge=0, le=10080)
    links: list[str] = []
    content: dict = {}
    reasons: dict[str, str] = {}
    check: bool = False   # only list the locked items that need a reason; save nothing


def _settings_from(c: CkChecklist, body: ChecklistIn) -> None:
    if body.kind not in TYPES:
        raise HTTPException(422, "Choose a type: opening, closing, mid-shift, other or inspection")
    start, due = _hhmm(body.start_time), _hhmm(body.due_time)
    if start and due:
        check_times(start, due)
    elif start or due:
        raise HTTPException(422, "Set both the time to start and the due time")
    c.name, c.kind = body.name, body.kind
    c.days, c.start_time, c.due_time = _days(body.days), start, due
    c.remind_before, c.remind_again = body.remind_before, body.remind_again
    c.owner_after, c.owner_repeat = body.owner_after, body.owner_repeat
    c.links = [k for k in body.links if k in LINKS]


@router.get("/checklists")
def list_checklists(location_id: str, archived: bool = False, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    loc, role = _manager(db, user, location_id)
    q = select(CkChecklist).where(CkChecklist.brand_id == loc.brand_id)
    rows = list(db.scalars(q.order_by(CkChecklist.kind, CkChecklist.name)))
    mine = [c for c in rows if c.location_id == loc.id and (archived or c.status != "archived")]
    templates = [c for c in rows if c.location_id is None and c.status != "archived"
                 and (role == "admin" or c.version > 0)]
    copied = {c.template_id for c in mine if c.template_id}
    return {"checklists": [checklist_out(db, c) for c in mine],
            "templates": [{**checklist_out(db, c), "copied_here": c.id in copied}
                          for c in templates]}


@router.post("/checklists")
def create_checklist(body: ChecklistIn, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    loc, role = _manager(db, user, body.location_id)
    if body.template:
        _need(role == "admin", "Only Corporate (an admin) makes franchise templates")
    c = CkChecklist(brand_id=loc.brand_id, location_id=None if body.template else loc.id,
                    status="draft", created_by=user.id, created_by_name=user.name,
                    updated_by_name=user.name)
    _settings_from(c, body)
    c.draft = clean_content(body.content, admin=role == "admin")
    db.add(c)
    db.flush()
    audit(db, user, "create", "checklist", c.id,
          f"{'Franchise template' if body.template else 'Checklist'} {c.name} created as a draft "
          f"({task_count(c.draft)} tasks)", location_id=c.location_id)
    db.commit()
    return checklist_out(db, c)


def _versions(db: Session, c: CkChecklist) -> list[CkVersion]:
    return list(db.scalars(select(CkVersion).where(CkVersion.checklist_id == c.id)
                           .order_by(CkVersion.number.desc())))


def _assignment_out(db: Session, a: CkAssignment, c: CkChecklist, loc: Location) -> dict:
    u = db.get(User, a.user_id)
    names = {s["id"]: s["name"] for s in (c.draft or {}).get("sections", [])}
    v = current_version(db, c)
    if v:
        names.update({s["id"]: s["name"] for s in v.content.get("sections", [])})
    return {"id": a.id, "user_id": a.user_id, "user_name": u.name if u else "(removed)",
            "user_active": bool(u and u.active), "sections": a.sections,
            "section_names": [names.get(s, "?") for s in a.sections] if a.sections else [],
            "days": a.days, "days_text": _days_text(a.days), "start_time": a.start_time,
            "due_time": a.due_time, "created_by_name": a.created_by_name}


@router.get("/checklists/{checklist_id}")
def get_checklist(checklist_id: str, location_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    loc, role = _manager(db, user, location_id)
    c = _checklist(db, checklist_id, loc)
    v = current_version(db, c)
    assignments = list(db.scalars(select(CkAssignment).where(
        CkAssignment.checklist_id == c.id, CkAssignment.active.is_(True))
        .order_by(CkAssignment.created_at)))
    tpl = db.get(CkChecklist, c.template_id) if c.template_id else None
    copies = []
    if c.location_id is None:
        for cp in db.scalars(select(CkChecklist).where(CkChecklist.template_id == c.id,
                                                       CkChecklist.status != "archived")):
            cl = db.get(Location, cp.location_id)
            copies.append({"id": cp.id, "location_id": cp.location_id,
                           "location_name": _loc_name(cl) if cl else "?", "version": cp.version,
                           "template_version": cp.template_version, "status": cp.status})
    pending = (c.draft or {}).get("pending") or {}
    return {**checklist_out(db, c), "draft": {"sections": (c.draft or {}).get("sections", [])},
            "pending": [{"id": k, **{f: p.get(f) for f in ("text", "what", "reason", "by")}}
                        for k, p in pending.items()],
            "published": v.content if v else None,
            "versions": [{"number": x.number, "published_at": _iso(x.published_at),
                          "published_by_name": x.published_by_name, "changes": x.changes}
                         for x in _versions(db, c)],
            "assignments": [_assignment_out(db, a, c, loc) for a in assignments],
            "template_locked": sum(1 for t in tasks_of(c.draft).values() if t.get("locked")),
            "template_of": {"id": tpl.id, "name": tpl.name, "version": tpl.version} if tpl else None,
            "copies": copies,
            "can": {"edit": role == "admin" or (c.location_id is not None and manages(role)),
                    "lock": role == "admin", "assign": c.location_id is not None and
                    c.status == "active", "send": role == "admin" and c.location_id is None}}


@router.put("/checklists/{checklist_id}")
def save_checklist(checklist_id: str, body: ChecklistIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Save the settings and the draft. Changing or removing a critical item locked by Corporate
    needs a reason (SOP 7.4); it is logged and shown to Corporate when published."""
    loc, role = _manager(db, user, body.location_id)
    c = _checklist(db, checklist_id, loc)
    _may_edit(c, role)
    if c.status == "archived":
        raise HTTPException(409, "This checklist was removed")
    before = dict(c.draft or {})
    new = clean_content(body.content, admin=role == "admin", before=before)
    pending = dict(before.get("pending") or {})
    if body.check:
        need = locked_changes(before, new) if role != "admin" and c.location_id else []
        return {"need_reasons": [{"id": p["id"], "text": p["text"], "what": p["what"]}
                                 for p in need if not (body.reasons.get(p["id"]) or "").strip()]}
    if role != "admin" and c.location_id:
        for p in locked_changes(before, new):
            reason = (body.reasons.get(p["id"]) or "").strip()
            if not reason:
                raise HTTPException(422, f'"{p["text"][:80]}" is a critical item locked by '
                                         "Corporate. Give a reason to change or remove it.")
            pending[p["id"]] = {**p, "reason": reason[:500], "values": p["new"],
                                "removed": p["new"] is None, "by": user.name, "by_id": user.id,
                                "at": utcnow().isoformat()}
        now_tasks = tasks_of(new)
        for tid in list(pending):
            t = now_tasks.get(tid)
            if t and t.get("lock") and values(t) == t["lock"]:
                del pending[tid]  # changed back: nothing to override
    old_settings = {"name": c.name, "kind": c.kind, "days": c.days, "start": c.start_time,
                    "due": c.due_time}
    _settings_from(c, body)
    c.draft = {"sections": new["sections"], "pending": pending,
               "removed_origins": before.get("removed_origins") or []}
    c.updated_at, c.updated_by_name = utcnow(), user.name
    new_settings = {"name": c.name, "kind": c.kind, "days": c.days, "start": c.start_time,
                    "due": c.due_time}
    audit(db, user, "update", "checklist", c.id, f"{c.name}: draft saved "
          f"({task_count(c.draft)} tasks)", old=old_settings if old_settings != new_settings
          else None, new=new_settings if old_settings != new_settings else None,
          location_id=c.location_id)
    db.commit()
    return get_checklist(c.id, loc.id, user, db)


class LocIn(BaseModel):
    location_id: str


@router.post("/checklists/{checklist_id}/publish")
def publish(checklist_id: str, body: LocIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """The draft becomes the version staff use (SOP 5.A.3). Every version is kept."""
    loc, role = _manager(db, user, body.location_id)
    c = _checklist(db, checklist_id, loc)
    _may_edit(c, role)
    if c.status == "archived":
        raise HTTPException(409, "This checklist was removed")
    return _publish(db, c, loc, user)


def _publish(db: Session, c: CkChecklist, loc: Location, user: User) -> dict:
    draft = dict(c.draft or {})
    sections = [s for s in draft.get("sections", []) if s.get("tasks")]
    if not sections:
        raise HTTPException(422, "Add at least one task before publishing")
    if c.location_id and not (c.days and c.start_time and c.due_time):
        raise HTTPException(422, "Set the days it repeats, the time to start and the due time "
                                 "before publishing")
    now = utcnow()
    pending = draft.get("pending") or {}
    removed_origins = list(draft.get("removed_origins") or [])
    before_tasks = tasks_of(draft)
    for tid, p in pending.items():
        t = before_tasks.get(tid)
        if t:
            t_ref = next(x for s in sections for x in s["tasks"] if x["id"] == tid)
            t_ref["override"] = {"reason": p["reason"], "by": p.get("by", ""),
                                 "at": now.isoformat(), "values": values(t_ref)}
        if not t and p.get("origin"):
            removed_origins.append(p["origin"])  # a template update will not bring it back
        db.add(CkOverride(brand_id=c.brand_id, location_id=c.location_id, checklist_id=c.id,
                          checklist_name=c.name, task_id=tid, task_text=p.get("text", "")[:300],
                          what=p.get("what", "")[:300], reason=p["reason"], old=p.get("old"),
                          new=p.get("new"), by_id=p.get("by_id"), by_name=p.get("by", "")))
        notify_corporate(db, c.brand_id, c.location_id, "override",
                         f'{_loc_name(loc)}: {p.get("by", "")} {p.get("what", "changed")} the '
                         f'locked critical item "{p.get("text", "")[:120]}" in {c.name}. '
                         f'Reason: {p["reason"]}', checklist_id=c.id,
                         key=f"ovr:{c.id}:{tid}:{c.version + 1}")
    prev = current_version(db, c)
    content = {"sections": sections}
    changes = describe_changes(prev.content if prev else None, content)
    c.version += 1
    db.add(CkVersion(checklist_id=c.id, number=c.version, name=c.name, content=content,
                     changes=changes, published_by=user.id, published_by_name=user.name))
    c.status = "active"
    c.published_at, c.published_by_name = now, user.name
    c.updated_at, c.updated_by_name = now, user.name
    c.draft = {"sections": sections, "removed_origins": sorted(set(removed_origins))}
    if c.location_id is None:  # a template: tell the locations that copied it
        for cp in db.scalars(select(CkChecklist).where(CkChecklist.template_id == c.id,
                                                       CkChecklist.status != "archived")):
            cl = db.get(Location, cp.location_id)
            if cl and not cl.archived:
                notify(db, cl, managers_of(db, cl.id), "template",
                       f"Corporate updated the template {c.name} (version {c.version}). Open "
                       f"your checklist {cp.name} to bring in the changes.", checklist_id=cp.id,
                       key=f"tpl:{cp.id}:{c.version}")
    audit(db, user, "publish", "checklist", c.id, f"{c.name}: version {c.version} published. "
          + "; ".join(changes)[:200], location_id=c.location_id)
    db.commit()
    return get_checklist(c.id, loc.id, user, db)


@router.post("/checklists/{checklist_id}/discard")
def discard(checklist_id: str, body: LocIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Undo the unpublished changes."""
    loc, role = _manager(db, user, body.location_id)
    c = _checklist(db, checklist_id, loc)
    _may_edit(c, role)
    v = current_version(db, c)
    if not v:
        raise HTTPException(409, "This checklist has never been published: remove it instead")
    c.draft = {"sections": v.content.get("sections", []),
               "removed_origins": (c.draft or {}).get("removed_origins") or []}
    c.updated_at, c.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "checklist", c.id, f"{c.name}: unpublished changes undone",
          location_id=c.location_id)
    db.commit()
    return get_checklist(c.id, loc.id, user, db)


@router.get("/checklists/{checklist_id}/versions/{number}")
def get_version(checklist_id: str, number: int, location_id: str,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    c = _checklist(db, checklist_id, loc)
    v = db.scalar(select(CkVersion).where(CkVersion.checklist_id == c.id, CkVersion.number == number))
    if not v:
        raise HTTPException(404, "Version not found")
    return {"number": v.number, "name": v.name or c.name, "content": v.content,
            "changes": v.changes, "published_at": _iso(v.published_at),
            "published_by_name": v.published_by_name}


@router.delete("/checklists/{checklist_id}")
def remove_checklist(checklist_id: str, location_id: str, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """A draft never published is deleted. A published checklist is removed from use; its
    versions and records stay."""
    loc, role = _manager(db, user, location_id)
    c = _checklist(db, checklist_id, loc)
    _may_edit(c, role)
    now = utcnow()
    if not c.version:
        audit(db, user, "delete", "checklist", c.id, f"Draft {c.name} deleted",
              location_id=c.location_id)
        db.delete(c)
        db.commit()
        return {"ok": True, "deleted": True}
    c.status, c.archived_at = "archived", now
    for a in db.scalars(select(CkAssignment).where(CkAssignment.checklist_id == c.id,
                                                   CkAssignment.active.is_(True))):
        a.active = False
        _drop_future_runs(db, a, now)
    audit(db, user, "archive", "checklist", c.id, f"{c.name} removed from use (records kept)",
          location_id=c.location_id)
    db.commit()
    return {"ok": True, "deleted": False}


class CopyIn(BaseModel):
    location_id: str
    location_ids: list[str] = []
    publish: bool = False


@router.post("/checklists/{checklist_id}/copy")
def copy_template(checklist_id: str, body: CopyIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """Copy a franchise template to a location (SOP 5.C). A manager copies it to their location
    as a draft; Corporate can send it to several locations, published at once."""
    loc, role = _manager(db, user, body.location_id)
    tpl = _checklist(db, checklist_id, loc)
    if tpl.location_id is not None:
        raise HTTPException(422, "Only franchise templates are copied")
    v = current_version(db, tpl)
    if not v:
        raise HTTPException(409, "Publish the template first")
    targets = [loc]
    if body.location_ids:
        _need(role == "admin", "Only Corporate sends a template to other locations")
        ids = location_ids(db, user)
        targets = [db.get(Location, i) for i in body.location_ids if i in ids]
        targets = [t for t in targets if t and t.brand_id == tpl.brand_id]
        if not targets:
            raise HTTPException(422, "Choose locations of this brand where the Checklist is on")
    made = []
    for t in targets:
        c = CkChecklist(brand_id=tpl.brand_id, location_id=t.id, name=tpl.name, kind=tpl.kind,
                        days=list(tpl.days or []), start_time=tpl.start_time,
                        due_time=tpl.due_time, remind_before=tpl.remind_before,
                        remind_again=tpl.remind_again, owner_after=tpl.owner_after,
                        owner_repeat=tpl.owner_repeat, links=list(tpl.links or []),
                        template_id=tpl.id, template_version=tpl.version,
                        draft=copy_content(v.content), status="draft", created_by=user.id,
                        created_by_name=user.name, updated_by_name=user.name)
        db.add(c)
        db.flush()
        audit(db, user, "create", "checklist", c.id, f"{c.name} copied from the franchise "
              f"template (version {tpl.version})", location_id=t.id)
        made.append((c, t))
    db.commit()
    if body.publish and role == "admin":
        for c, t in made:
            if c.days and c.start_time and c.due_time:
                _publish(db, c, t, user)
    return {"made": [{"id": c.id, "location_id": t.id, "location_name": _loc_name(t),
                      "status": c.status} for c, t in made]}


@router.post("/checklists/{checklist_id}/update-from-template")
def update_from_template(checklist_id: str, body: LocIn, user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    loc, role = _manager(db, user, body.location_id)
    c = _checklist(db, checklist_id, loc)
    _may_edit(c, role)
    tpl = db.get(CkChecklist, c.template_id) if c.template_id else None
    v = current_version(db, tpl) if tpl else None
    if not v:
        raise HTTPException(409, "This checklist is not a copy of a template")
    c.draft = merge_template(c.draft or {}, v.content)
    c.template_version = tpl.version
    c.updated_at, c.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "checklist", c.id, f"{c.name}: changes from the template "
          f"(version {tpl.version}) brought in; publish to use them", location_id=c.location_id)
    db.commit()
    return get_checklist(c.id, loc.id, user, db)


# ----------------------------------------------------------------------------- import and export

@router.post("/import")
async def import_file(request: Request, location_id: str, filename: str = "",
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read a file for the preview screen (SOP 5.B). Nothing is saved until the manager
    confirms."""
    await run_in_threadpool(_manager, db, user, location_id)
    data = await request.body()
    try:
        out = await run_in_threadpool(read_import, filename, data)
    except ImportProblem as e:
        raise HTTPException(422, str(e))
    out["kind"] = _guess_kind(out.get("name", "") or filename)
    return out


@router.get("/import-template.{fmt}")
def import_template(fmt: str, kind: str = "opening", user: User = Depends(current_user)):
    """An example to fill in: an opening or a closing checklist with made-up tasks."""
    from ..checklist_files import example_pdf, example_rows
    kind = kind if kind in ("opening", "closing") else "opening"
    title = example_rows(kind)[0] + " example"
    if fmt == "csv":
        return _file(template_csv(kind), "csv", title)
    if fmt == "xlsx":
        return _file(template_xlsx(kind), "xlsx", title)
    if fmt == "pdf":
        return _file(example_pdf(kind), "pdf", title)
    raise HTTPException(404, "Use csv, xlsx or pdf")


@router.get("/checklists/{checklist_id}/export.{fmt}")
def export_checklist(checklist_id: str, fmt: str, location_id: str, version: int | None = None,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    c = _checklist(db, checklist_id, loc)
    _fmt(fmt)
    if version:
        v = db.scalar(select(CkVersion).where(CkVersion.checklist_id == c.id,
                                              CkVersion.number == version))
        content, label = (v.content, f"version {v.number}") if v else (None, "")
    else:
        v = current_version(db, c)
        content, label = (v.content, f"version {v.number}") if v else (c.draft, "draft")
    if content is None:
        raise HTTPException(404, "Version not found")
    where = "Franchise template" if c.location_id is None else _loc_name(loc)
    sub = (f"{TYPES.get(c.kind, c.kind)} checklist - {where} - {label} - "
           f"{_days_text(c.days or [])}" + (f", start {c.start_time}, due {c.due_time}"
                                            if c.start_time else ""))
    if fmt == "pdf":
        return _file(pdf_checklist(c.name, sub, content), fmt, c.name)
    rows = checklist_rows(content)
    if fmt == "csv":
        return _file(to_csv(COLUMNS, rows), fmt, c.name)
    return _file(to_xlsx([("Checklist", COLUMNS, rows)]), fmt, c.name)


# ----------------------------------------------------------------------------- assigning duties

class AssignIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    checklist_id: str = ""
    user_id: str
    sections: list[str] | None = None
    days: list[int]
    start_time: str
    due_time: str


class CoverIn(BaseModel):
    location_id: str
    day: date
    user_id: str


def _assignee(db: Session, loc: Location, user_id: str, c: CkChecklist) -> User:
    u = db.get(User, user_id)
    ok = u and u.active and u.role != "accountant" and (
        any(p.id == u.id for p in people_at(db, loc.id))
        or (c.kind == "inspection" and admin_of_brand(db, u, loc.brand_id)))
    if not ok:
        raise HTTPException(422, "Choose someone from this location's staff list")
    return u


def _check_assignment(db: Session, c: CkChecklist, body: AssignIn) -> tuple:
    if c.status != "active" or not c.version:
        raise HTTPException(409, "Publish the checklist before giving it to people")
    days = _days(body.days)
    if not days:
        raise HTTPException(422, "Choose the days it repeats")
    start, due = _hhmm(body.start_time), _hhmm(body.due_time)
    if not start or not due:
        raise HTTPException(422, "Set the time to start and the due time")
    check_times(start, due)
    sections = None
    if body.sections is not None:
        v = current_version(db, c)
        have = [s["id"] for s in v.content.get("sections", [])]
        sections = [s for s in have if s in set(body.sections)]
        if not sections:
            raise HTTPException(422, "Choose at least one section")
        if len(sections) == len(have):
            sections = None
    return days, start, due, sections


def _drop_future_runs(db: Session, a: CkAssignment, now: datetime) -> None:
    db.execute(delete(CkRun).where(CkRun.assignment_id == a.id, CkRun.started_at.is_(None),
                                   CkRun.submitted_at.is_(None), CkRun.due_at > now))


@router.get("/people")
def people(location_id: str, checklist_id: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """The location's staff list, to give checklists to by name (SOP 8.2)."""
    loc, _ = _manager(db, user, location_id)
    rows = [p for p in people_at(db, loc.id) if p.role != "accountant"]
    c = db.get(CkChecklist, checklist_id) if checklist_id else None
    if c and c.kind == "inspection":
        rows += admins_of_brand(db, loc.brand_id)
    return [{"id": p.id, "name": p.name, "role": p.role or "admin",
             "role_name": ROLE_NAMES.get(p.role or "admin", p.role), "email": p.email,
             "phone": p.phone or "", "notify": p.notify} for p in rows]


@router.post("/assignments")
def add_assignment(body: AssignIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, body.location_id)
    c = _checklist(db, body.checklist_id, loc)
    if c.location_id is None:
        raise HTTPException(422, "Copy the template to the location first")
    person = _assignee(db, loc, body.user_id, c)
    days, start, due, sections = _check_assignment(db, c, body)
    a = CkAssignment(checklist_id=c.id, location_id=loc.id, user_id=person.id,
                     sections=sections, days=days, start_time=start, due_time=due,
                     created_by_name=user.name)
    db.add(a)
    db.flush()
    part = "" if sections is None else " (" + ", ".join(
        s["name"] for s in current_version(db, c).content["sections"] if s["id"] in sections) + ")"
    notify(db, loc, [person], "assigned", f"{c.name}{part} is yours {_days_text(days)}: start "
           f"{_hm12(start)}, due by {_hm12(due)}, at {loc.name}.", checklist_id=c.id, key=f"assigned:{a.id}")
    audit(db, user, "assign", "checklist", c.id, f"{c.name}{part} given to {person.name}, "
          f"{_days_text(days)}, {start} to {due}", location_id=loc.id)
    db.commit()
    ensure_runs(db, loc, business_day(loc))
    deliver(db)
    return _assignment_out(db, a, c, loc)


@router.put("/assignments/{assignment_id}")
def change_assignment(assignment_id: str, body: AssignIn, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, body.location_id)
    a = db.get(CkAssignment, assignment_id)
    if not a or a.location_id != loc.id or not a.active:
        raise HTTPException(404, "Not found")
    c = _checklist(db, a.checklist_id, loc)
    person = _assignee(db, loc, body.user_id, c)
    days, start, due, sections = _check_assignment(db, c, body)
    old_user = a.user_id
    a.user_id, a.sections, a.days, a.start_time, a.due_time = person.id, sections, days, start, due
    a.updated_at = utcnow()
    now = utcnow()
    v = current_version(db, c)
    for run in db.scalars(select(CkRun).where(CkRun.assignment_id == a.id,
                                              CkRun.started_at.is_(None),
                                              CkRun.submitted_at.is_(None), CkRun.due_at > now)):
        if run.day.weekday() in days:
            fill_run(db, run, loc, a, c, v, person)
        else:
            db.delete(run)
    if old_user != person.id:
        notify(db, loc, [person], "assigned", f"{c.name} is yours {_days_text(days)}: start "
               f"{_hm12(start)}, due by {_hm12(due)}, at {loc.name}.", checklist_id=c.id,
               key=f"assigned:{a.id}:{person.id}:{now:%Y%m%d%H%M}")
    audit(db, user, "update", "checklist_assignment", a.id, f"{c.name}: now {person.name}, "
          f"{_days_text(days)}, {start} to {due}", location_id=loc.id)
    db.commit()
    ensure_runs(db, loc, business_day(loc))
    deliver(db)
    return _assignment_out(db, a, c, loc)


@router.delete("/assignments/{assignment_id}")
def remove_assignment(assignment_id: str, location_id: str, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    a = db.get(CkAssignment, assignment_id)
    if not a or a.location_id != loc.id or not a.active:
        raise HTTPException(404, "Not found")
    c = db.get(CkChecklist, a.checklist_id)
    u = db.get(User, a.user_id)
    a.active = False
    _drop_future_runs(db, a, utcnow())
    audit(db, user, "delete", "checklist_assignment", a.id,
          f"{c.name if c else 'Checklist'} no longer given to {u.name if u else '?'}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.post("/assignments/{assignment_id}/cover")
def cover(assignment_id: str, body: CoverIn, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """Someone is away: the manager gives that day's checklist to someone else (SOP 8.5)."""
    loc, _ = _manager(db, user, body.location_id)
    a = db.get(CkAssignment, assignment_id)
    if not a or a.location_id != loc.id or not a.active:
        raise HTTPException(404, "Not found")
    c = _checklist(db, a.checklist_id, loc)
    person = _assignee(db, loc, body.user_id, c)
    today_ = business_day(loc)
    if body.day < today_:
        raise HTTPException(422, "Choose today or a later day")
    if body.day.weekday() not in (a.days or []):
        raise HTTPException(422, f"{c.name} does not repeat on {body.day:%A}s")
    run = db.scalar(select(CkRun).where(CkRun.assignment_id == a.id, CkRun.day == body.day))
    if not run:
        run = make_run(db, loc, a, body.day)  # the usual person's, then given to the new one
        if not run:
            raise HTTPException(409, "This checklist is not published")
        db.flush()
    if run.submitted_at:
        raise HTTPException(409, "That day's checklist was already submitted")
    old = db.get(User, run.user_id)
    run.user_id, run.user_name, run.reassigned_by_name = person.id, person.name, user.name
    run.updated_at = utcnow()
    notify(db, loc, [person], "assigned", f"{run.name} on {body.day:%a %b %d} is yours "
           f"(instead of {old.name if old else 'someone else'}): due by {clock(loc, run.due_at)}.",
           run=run, key=f"cover:{run.id}:{person.id}")
    if old and old.id != person.id:
        notify(db, loc, [old], "unassigned", f"{run.name} on {body.day:%a %b %d} was given to "
               f"{person.name}.", run=run, key=f"uncover:{run.id}:{old.id}:{person.id}")
    audit(db, user, "reassign", "checklist_run", run.id, f"{run.name} on {body.day}: "
          f"{old.name if old else '?'} -> {person.name}", location_id=loc.id)
    db.commit()
    deliver(db)
    return run_out(db, run, loc)


# ----------------------------------------------------------------------------- records and dashboards

def _record_locations(db: Session, user: User, location_id: str) -> list[Location]:
    """One location, or (owners and Corporate, location_id "all") all of theirs."""
    ids = location_ids(db, user)
    if location_id == "all":
        roles = {i: role_at(db, user, i, ids) for i in ids}
        locs = [db.get(Location, i) for i in ids if oversees(roles[i])]
        if not locs:
            raise HTTPException(403, "Only owners and Corporate see every location")
        return locs
    _manager(db, user, location_id)
    return [db.get(Location, location_id)]


def _record_rows(db: Session, user: User, location_id: str, checklist_id: str, user_id: str,
                 date_from: date | None, date_to: date | None, status: str,
                 review: str) -> list[tuple[CkRun, Location]]:
    locs = {loc.id: loc for loc in _record_locations(db, user, location_id)}
    first = min(business_day(loc) for loc in locs.values())
    date_to = date_to or first
    date_from = date_from or date_to - timedelta(days=6)
    q = select(CkRun).where(CkRun.location_id.in_(list(locs)), CkRun.day >= date_from,
                            CkRun.day <= date_to)
    if checklist_id:
        q = q.where(CkRun.checklist_id == checklist_id)
    if user_id:
        q = q.where(CkRun.user_id == user_id)
    rows = []
    now = utcnow()
    for r in db.scalars(q.order_by(CkRun.day.desc(), CkRun.due_at).limit(3000)):
        if status and run_status(r, now) != status:
            continue
        if review and (not r.submitted_at or r.review != ("" if review == "waiting" else review)):
            continue
        rows.append((r, locs[r.location_id]))
    return rows


@router.get("/records")
def records(location_id: str, checklist_id: str = "", user_id: str = "",
            date_from: date | None = None, date_to: date | None = None, status: str = "",
            review: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Records by location, checklist, person, date and status (SOP 13.3), kept 30 days."""
    rows = _record_rows(db, user, location_id, checklist_id, user_id, date_from, date_to,
                        status, review)
    now = utcnow()
    people_, lists = {}, {}
    for r, _ in rows:
        people_[r.user_id] = r.user_name
        lists[r.checklist_id] = r.name
    return {"rows": [run_out(db, r, loc, now) for r, loc in rows[:1000]],
            "people": sorted([{"id": k, "name": v} for k, v in people_.items()],
                             key=lambda p: p["name"]),
            "checklists": sorted([{"id": k, "name": v} for k, v in lists.items()],
                                 key=lambda p: p["name"]),
            "statuses": STATUS_NAMES, "keep_days": ck_rules.KEEP_DAYS}


RECORD_COLUMNS = ["Date", "Location", "Checklist", "Type", "Person", "Sections", "Start", "Due",
                  "Status", "Submitted", "Late", "Done", "Not done", "Critical done",
                  "Critical not done", "Score", "Review", "Reviewed by", "Note"]


def _record_line(db: Session, r: CkRun, loc: Location) -> list:
    o = run_out(db, r, loc)
    c = o["counts"] or {}
    score = (f"{c.get('score')}/{c.get('max_score')}" if c.get("max_score") else "")
    return [o["day"], _loc_name(loc), r.name, o["kind_name"], r.user_name, ", ".join(o["sections"]),
            o["start"], o["due"], o["status_name"],
            f"{o['submitted']} {r.submitted_by_name}".strip() if r.submitted_at else "",
            "Yes" if o["late"] else "", c.get("done", 0), c.get("not_done", 0),
            c.get("critical_done", 0), c.get("critical_not_done", 0), score,
            o["review_name"], r.reviewed_by_name, r.review_note]


@router.get("/records/export.{fmt}")
def export_records(fmt: str, location_id: str, checklist_id: str = "", user_id: str = "",
                   date_from: date | None = None, date_to: date | None = None, status: str = "",
                   review: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    _fmt(fmt)
    rows = _record_rows(db, user, location_id, checklist_id, user_id, date_from, date_to,
                        status, review)
    lines = [_record_line(db, r, loc) for r, loc in rows]
    where = "All locations" if location_id == "all" else _loc_name(db.get(Location, location_id))
    days = sorted({r.day for r, _ in rows})
    span = f"{days[0]} to {days[-1]}" if days else ""
    name = f"Checklist records {where} {span}".strip()
    if fmt == "csv":
        return _file(to_csv(RECORD_COLUMNS, lines), fmt, name)
    if fmt == "xlsx":
        return _file(to_xlsx([("Records", RECORD_COLUMNS, lines)]), fmt, name)
    short = [[x[0], x[1], x[2], x[4], x[7], x[8], x[9], f"{x[11]}/{x[12]}", f"{x[13]}/{x[14]}",
              x[15], x[16]] for x in lines]
    return _file(pdf_table("Checklist records", f"{where} - {span}",
                           ["Date", "Location", "Checklist", "Person", "Due", "Status",
                            "Submitted", "Done / not done", "Critical done / not",
                            "Score", "Review"], short,
                           [20, 32, 38, 28, 16, 25, 30, 20, 22, 13, 21]), fmt, name)


def _run_lines(db: Session, run: CkRun, loc: Location) -> list[dict]:
    answers = answers_of(db, run.id)
    out = []
    for s in (run.content or {}).get("sections", []):
        tasks = []
        for t in s["tasks"]:
            a = answers.get(t["id"])
            if a and a.result:
                o = answer_out(a, loc)
                res = "Done" if a.result == "done" else "NOT DONE"
                line = f"{res}{': ' + a.value + (' ' + t.get('unit', '') if t['kind'] == 'number' else '') if a.value else ''}"
                if a.out_of_range:
                    line += f" (outside {range_text(t)})"
                line += f" - {a.by_name}, {o['done_at']}"
                if o["offline"]:
                    line += f" (offline; uploaded {o['at']})"
                if a.repair:
                    line += " - REPAIR NEEDED"
                for h in a.history or []:
                    line += f" - corrected by {h.get('by')} at {h.get('at_clock')}: {h.get('reason')}"
            else:
                line, a = "Not answered", None
            tasks.append({"text": t["text"], "critical": t["critical"], "line": line,
                          "comment": a.comment if a else "", "photos": a.photos if a else [],
                          "result": a.result if a else "", "value": a.value if a else "",
                          "repair": bool(a and a.repair), "at": answer_out(a, loc)["done_at"] if a else "",
                          "by": a.by_name if a else "",
                          "corrected": "; ".join(h.get("reason", "") for h in (a.history or []))
                          if a else ""})
        out.append({"name": s["name"], "tasks": tasks})
    return out


@router.get("/runs/{run_id}/export.{fmt}")
def export_run(run_id: str, fmt: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """A completed checklist record (SOP 5 Export)."""
    run, loc, _ = _run_for(db, user, run_id)
    _fmt(fmt)
    o = run_out(db, run, loc)
    sections = _run_lines(db, run, loc)
    name = f"{run.name} {run.day} {run.user_name}"
    if fmt in ("csv", "xlsx"):
        header = ["Section", "Task", "Critical", "Result", "Answer", "Comment", "Repair needed",
                  "Photos", "Done at", "By", "Corrected"]
        rows = [[s["name"], t["text"], "Yes" if t["critical"] else "",
                 {"done": "Done", "not_done": "Not done"}.get(t["result"], ""), t["value"],
                 t["comment"], "Yes" if t["repair"] else "", len(t["photos"]), t["at"], t["by"],
                 t["corrected"]] for s in sections for t in s["tasks"]]
        if fmt == "csv":
            return _file(to_csv(header, rows), fmt, name)
        return _file(to_xlsx([("Checklist", header, rows)]), fmt, name)
    photos = {}
    ids = [p for s in sections for t in s["tasks"] for p in t["photos"]]
    for p in db.scalars(select(Photo).where(Photo.id.in_(ids))) if ids else []:
        photos[p.id] = p.content
    sig = db.get(Photo, run.signature_id) if run.signature_id else None
    c = o["counts"] or {}
    sub = (f"{_loc_name(loc)} - {run.day:%A, %B %d, %Y} - {run.user_name} - due {o['due']} - "
           f"{o['status_name']}" + (f" - {o['review_name']}" if o["review_name"] else "")
           + f" - {c.get('done', 0)} done, {c.get('not_done', 0)} not done, critical "
           f"{c.get('critical_done', 0)}/{c.get('critical', 0)} done"
           + (f" - score {c['score']}/{c['max_score']}" if c.get("max_score") else ""))
    signoff = (f"Submitted by {run.submitted_by_name} at {o['submitted']}"
               + (f", initials {run.initials}" if run.initials else "")
               if run.submitted_at else "Not submitted")
    if run.reviewed_by_name:
        signoff += (f". {o['review_name']} by {run.reviewed_by_name}"
                    + (f": {run.review_note}" if run.review_note else ""))
    return _file(pdf_run(f"{run.name} ({TYPES.get(run.kind, run.kind)})", sub, sections, signoff,
                         photos, sig.content if sig else None), fmt, name)


def _stats(runs: list[CkRun], now: datetime) -> dict:
    s = {"due": 0, "submitted": 0, "complete": 0, "issues": 0, "missed": 0, "overdue": 0,
         "late": 0, "critical_not_done": 0, "critical_missed": 0, "score": 0, "max_score": 0,
         "waiting_review": 0}
    for r in runs:
        st = run_status(r, now)
        c = r.counts or {}
        if r.due_at > now and not r.submitted_at:
            continue
        s["due"] += 1
        if st in ("complete", "issues"):
            s["submitted"] += 1
            s[st] += 1
            s["late"] += r.submitted_at > r.due_at
            s["critical_not_done"] += c.get("critical_not_done", 0)
            s["waiting_review"] += r.review == ""
            if c.get("max_score"):
                s["score"] += c.get("score") or 0
                s["max_score"] += c["max_score"]
        elif st == "missed":
            s["missed"] += 1
            s["critical_missed"] += c.get("critical", 0) - c.get("critical_done", 0)
        elif st in ("overdue", "sent_back"):
            s["overdue"] += 1
    s["rate"] = round(100 * s["submitted"] / s["due"]) if s["due"] else None
    s["on_time"] = round(100 * (s["submitted"] - s["late"]) / s["due"]) if s["due"] else None
    s["score_pct"] = round(100 * s["score"] / s["max_score"]) if s["max_score"] else None
    s["critical_total"] = s["critical_not_done"] + s["critical_missed"]
    return s


@router.get("/dashboard")
def dashboard(location_id: str = "all", date_from: date | None = None,
              date_to: date | None = None, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """Owner and Corporate: completion rate and critical items missed for each location and
    each checklist (SOP 13.2)."""
    locs = _record_locations(db, user, location_id)
    now = utcnow()
    date_to = date_to or max(business_day(loc) for loc in locs)
    date_from = date_from or date_to - timedelta(days=6)
    out_locs, out_lists = [], []
    for loc in locs:
        if date_to >= business_day(loc):
            ensure_runs(db, loc, business_day(loc), now)
        runs = list(db.scalars(select(CkRun).where(CkRun.location_id == loc.id,
                                                   CkRun.day >= date_from, CkRun.day <= date_to)))
        brand = db.get(Brand, loc.brand_id)
        out_locs.append({"id": loc.id, "name": _loc_name(loc), "brand_name": brand.name if brand else "",
                         **_stats(runs, now)})
        by_list: dict = {}
        for r in runs:
            by_list.setdefault(r.checklist_id, []).append(r)
        for cid, rs in by_list.items():
            out_lists.append({"checklist_id": cid, "name": rs[-1].name, "kind": rs[-1].kind,
                              "location_id": loc.id, "location_name": _loc_name(loc),
                              **_stats(rs, now)})
    out_lists.sort(key=lambda x: (x["location_name"], x["name"]))
    return {"date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
            "locations": out_locs, "checklists": out_lists, "total": _stats(
                [r for loc in locs for r in db.scalars(select(CkRun).where(
                    CkRun.location_id == loc.id, CkRun.day >= date_from,
                    CkRun.day <= date_to))], now),
            "keep_days": ck_rules.KEEP_DAYS}


# ----------------------------------------------------------------------------- repairs

class RepairPatch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    status: str
    note: str = Field("", max_length=1000)


def repair_out(r: RepairItem) -> dict:
    return {"id": r.id, "source": r.source, "source_id": r.source_id, "source_name": r.source_name,
            "what": r.what, "note": r.note, "photos": r.photos or [], "status": r.status,
            "created_at": _iso(r.created_at), "created_by_name": r.created_by_name,
            "fixed_at": _iso(r.fixed_at), "fixed_by_name": r.fixed_by_name,
            "fixed_note": r.fixed_note}


@router.get("/repairs")
def repairs(location_id: str, status: str = "open", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    q = select(RepairItem).where(RepairItem.location_id == loc.id)
    if status in ("open", "fixed"):
        q = q.where(RepairItem.status == status)
    return [repair_out(r) for r in db.scalars(q.order_by(RepairItem.created_at.desc()).limit(300))]


@router.put("/repairs/{repair_id}")
def change_repair(repair_id: str, body: RepairPatch, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, body.location_id)
    r = db.get(RepairItem, repair_id)
    if not r or r.location_id != loc.id:
        raise HTTPException(404, "Not found")
    if body.status not in ("open", "fixed"):
        raise HTTPException(422, "Choose open or fixed")
    r.status = body.status
    if body.status == "fixed":
        r.fixed_at, r.fixed_by_name, r.fixed_note = utcnow(), user.name, body.note
    else:
        r.fixed_at, r.fixed_by_name, r.fixed_note = None, "", ""
    audit(db, user, "update", "repair", r.id, f"Repair \"{r.what[:80]}\": {body.status}"
          + (f" ({body.note})" if body.note else ""), location_id=loc.id)
    db.commit()
    return repair_out(r)


@router.get("/repairs/{repair_id}/photos/{photo_id}")
def repair_photo(repair_id: str, photo_id: str, location_id: str,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    r = db.get(RepairItem, repair_id)
    p = db.get(Photo, photo_id) if r and r.location_id == loc.id and photo_id in (r.photos or []) \
        else None
    if not p:
        raise HTTPException(404, "No photo")
    return Response(p.content, media_type=p.content_type,
                    headers={"Cache-Control": "private, max-age=86400"})


# ----------------------------------------------------------------------------- alerts and overrides

class ReadIn(BaseModel):
    location_id: str = ""
    ids: list[int] = []
    all: bool = False


@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [alert_out(a, user) for a in _alerts_for(db, user, loc)]


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc = _ctx(db, user, body.location_id)[0] if body.location_id else None
    rows = _alerts_for(db, user, loc, unread_only=True, limit=300)
    now = utcnow()
    for a in rows:
        if body.all or a.id in body.ids:
            if a.user_id:
                a.read_at = now
            else:
                a.read_by = list(a.read_by or []) + [user.id]
    db.commit()
    return {"ok": True}


@router.get("/overrides")
def overrides(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Locked items changed at a location, with the reason (SOP 7.4): every location for
    Corporate, the location's own for its managers."""
    loc, role = _manager(db, user, location_id)
    q = select(CkOverride).where(CkOverride.brand_id == loc.brand_id)
    if role != "admin":
        q = q.where(CkOverride.location_id == loc.id)
    out = []
    for o in db.scalars(q.order_by(CkOverride.at.desc()).limit(300)):
        ol = db.get(Location, o.location_id)
        out.append({"id": o.id, "location_name": _loc_name(ol) if ol else "?",
                    "checklist_id": o.checklist_id, "checklist_name": o.checklist_name,
                    "task_text": o.task_text, "what": o.what, "reason": o.reason,
                    "by_name": o.by_name, "at": _iso(o.at)})
    return out


# ----------------------------------------------------------------------------- notification settings

class SettingsIn(BaseModel):
    location_id: str
    methods: list[str]


class ContactIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str = ""
    phone: str = Field("", max_length=40)
    notify: list[str] | None = None


def _contact_out(db: Session, u: User, location_id: str | None) -> dict:
    return {"id": u.id, "name": u.name, "role": u.role or "admin",
            "role_name": ROLE_NAMES.get(u.role or "admin", u.role), "email": u.email,
            "phone": u.phone or "", "notify": u.notify,
            "methods": ck_rules.methods_for(db, u, location_id),
            "text_ok": bool(mobile(u.phone or ""))}


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    loc, _ = _manager(db, user, location_id)
    s = db.get(CkSettings, loc.id)
    return {"methods": list(s.methods) if s else list(ck_rules.DEFAULT_METHODS),
            "updated_by_name": s.updated_by_name if s else "",
            "people": [_contact_out(db, p, loc.id) for p in people_at(db, loc.id)
                       if p.role != "accountant"],
            "email_ready": email_ready(), "text_ready": text_ready(), "all_methods": METHODS}


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """How the location's staff are told, unless they chose themselves (SOP 9.5)."""
    loc, _ = _manager(db, user, body.location_id)
    s = db.get(CkSettings, loc.id)
    if not s:
        s = CkSettings(location_id=loc.id)
        db.add(s)
    old = list(s.methods or [])
    s.methods = [m for m in METHODS if m in body.methods]
    s.updated_at, s.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "checklist_settings", loc.id, "Checklist notifications: "
          + (", ".join(METHODS[m] for m in s.methods) or "in the app only"),
          old={"methods": old}, new={"methods": s.methods}, location_id=loc.id)
    db.commit()
    return get_settings(loc.id, user, db)


def _set_contact(db: Session, actor: User, u: User, body: ContactIn) -> dict:
    phone = body.phone.strip()
    if phone and not mobile(phone):
        raise HTTPException(422, "Enter a 10-digit mobile number, for example 403-555-0123")
    old = {"phone": u.phone, "notify": u.notify}
    u.phone = phone or None
    u.notify = None if body.notify is None else [m for m in METHODS if m in body.notify]
    audit(db, actor, "update", "person", u.id, f"{u.name}: checklist notifications "
          + ("as the location chose" if u.notify is None else
             (", ".join(METHODS[m] for m in u.notify) or "in the app only")),
          old=old, new={"phone": u.phone, "notify": u.notify},
          location_id=body.location_id or None)
    db.commit()
    return _contact_out(db, u, body.location_id or None)


@router.get("/me/contact")
def my_contact(location_id: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    return _contact_out(db, user, location_id or None)


@router.put("/me/contact")
def set_my_contact(body: ContactIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Each person chooses how they are told (SOP 9.5)."""
    return _set_contact(db, user, user, body)


@router.put("/people/{user_id}/contact")
def set_contact(user_id: str, body: ContactIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """A manager fixes a staff member's mobile number or notification choice."""
    loc, role = _manager(db, user, body.location_id)
    u = db.get(User, user_id)
    if not u or not any(p.id == u.id for p in people_at(db, loc.id)):
        raise HTTPException(404, "Not found")
    rank = ["staff", "supervisor", "manager", "owner"]
    if role != "admin" and u.id != user.id and \
            rank.index(u.role if u.role in rank else "owner") >= rank.index(role):
        raise HTTPException(403, "You can change the details of the people below you")
    return _set_contact(db, user, u, body)


# ----------------------------------------------------------------------------- the clock

@router.api_route("/tick", methods=["GET", "POST"])
def tick(key: str = "", authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """Reminders, overdue alerts and Missed also run when nobody has the app open: a scheduler
    (for example cron-job.org) can call this every few minutes. With CRON_SECRET set, the call
    needs it (?key= or "Authorization: Bearer ...")."""
    import os
    import secrets as _secrets
    secret = os.getenv("CRON_SECRET", "")
    given = key or ((authorization or "")[7:] if (authorization or "").lower().startswith("bearer ")
                    else "")
    if secret and not _secrets.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401, "Wrong key")
    ck_rules.sweep(db)
    ck_rules.purge(db)
    from .. import shiftlog  # the other modules' reminders and alerts run on the same call
    shiftlog.sweep(db)
    shiftlog.purge(db)
    from .. import branding
    branding.sweep(db)
    branding.purge(db)
    from .. import marketing
    marketing.sweep(db)
    marketing.purge(db)
    from .. import inspection
    inspection.sweep(db)
    inspection.purge(db)
    from .. import cleaning
    cleaning.sweep(db)
    cleaning.purge(db)
    from .. import temperature
    temperature.sweep(db)
    temperature.purge(db)
    from .. import prep_count
    prep_count.sweep(db)
    prep_count.purge(db)
    from .. import order_sheet
    order_sheet.sweep(db)
    order_sheet.archive(db)
    from .. import inventory
    inventory.sweep(db)
    from .. import cash
    cash.sweep(db)
    return {"ok": True}
