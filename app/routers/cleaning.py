"""Cleaning Schedule (Phase 1 module 2). The rules are in app/cleaning.py; AI help in
app/cleaning_ai.py.

Locations work by location_id: equipment and areas, cleaning tasks, today's tasks ("My Cleaning
Tasks"), review, problems and AI help, the Repair List, low supplies, settings and alerts.
Corporate (admins) also keep franchise-wide task templates by brand_id."""
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import cleaning as cl
from .. import cleaning_ai as ai
from .. import notices
from ..audit import audit
from ..checklist import business_day, clock, device_time, local_now
from ..checklist_files import pdf_table, to_csv, to_xlsx
from ..db import get_db
from ..deps import admin_brand_ids, admin_of_brand, current_user, is_admin
from ..models import (Brand, ClEquipment, ClFile, ClJob, ClProblem, ClSupply, ClTask, Location,
                      MlManual, Photo, RepairItem, TlFile, User, utcnow)
from ..phase1 import is_on
from ..vault import PROBLEMS

router = APIRouter(prefix="/api/cleaning", tags=["cleaning"])

IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
FILE_KINDS = ("before", "after", "problem", "example", "plate", "video", "report")
MAX_PHOTOS = 4


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = cl.role_at(db, user, location_id or "")
    _need(bool(role), "Location not found, or the Cleaning Schedule is not turned on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(cl.manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _brands(db: Session, user: User) -> list[Brand]:
    """Corporate's brands where the Cleaning Schedule is on somewhere."""
    if not is_admin(user):
        return []
    out = []
    scope = admin_brand_ids(db, user)
    for b in db.scalars(select(Brand).where(Brand.archived.is_(False)).order_by(Brand.name)):
        if (scope is None or b.id in scope) and any(is_on(db, loc.id, cl.MODULE) for loc in db.scalars(
                select(Location).where(Location.brand_id == b.id, Location.archived.is_(False)))):
            out.append(b)
    return out


def _corp(db: Session, user: User, brand_id: str) -> Brand:
    _need(is_admin(user), "Only Corporate keeps the franchise-wide task templates")
    b = db.get(Brand, brand_id)
    _need(bool(b) and not b.archived and admin_of_brand(db, user, b.id), "Brand not found", 404)
    return b


def _file_url(fid: str | None) -> str | None:
    return f"/api/cleaning/files/{fid}" if fid else None


def _fail(e: Exception):
    raise HTTPException(422, str(e))


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = cl.location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        role = cl.role_at(db, user, i, ids)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "role": role, "role_name": cl.ROLE_NAMES.get(role, role)})
    locs.sort(key=lambda x: x["name"].lower())
    return {"locations": locs, "brands": [{"id": b.id, "name": b.name} for b in _brands(db, user)],
            "corporate": is_admin(user), "ai_ready": ai.ready()}


def _meta() -> dict:
    return {"kinds": cl.KINDS, "repeats": cl.REPEATS, "photo_rules": cl.PHOTO_RULES,
            "urgency": cl.URGENCY, "statuses": cl.STATUS_NAMES, "problem_statuses": cl.PROBLEM_STATUS,
            "days": cl.DAY_NAMES, "cold": list(cl.COLD), "food_risk_text": cl.FOOD_RISK_TEXT}


def _today(db: Session, loc: Location) -> date:
    day = business_day(loc)
    cl.ensure_jobs(db, loc, day)
    db.commit()
    return day


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    day = _today(db, loc)
    now = utcnow()
    st = cl.settings(db, loc.id)
    jobs = list(db.scalars(select(ClJob).where(ClJob.location_id == loc.id, ClJob.day == day)
                           .order_by(ClJob.due_at, ClJob.name)))
    mine = [job_brief(db, j, loc, now) for j in jobs if j.user_id == user.id]
    out = {"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "role": role,
           "role_name": cl.ROLE_NAMES.get(role, role), "day": day.isoformat(),
           "now": local_now(loc).strftime("%I:%M %p").lstrip("0"), "mine": mine,
           "manages": cl.manages(role), "oversees": cl.oversees(role),
           "videos": cl.adds_videos(role), "meta": _meta(),
           "ai": {"ready": ai.ready(), "on": st.ai_on, "approval": st.ai_approval},
           "unread": len(notices.notices_for(db, user, cl.MODULE, location_id=loc.id,
                                             unread_only=True))}
    if cl.manages(role) or role == "supervisor":
        board = {k: 0 for k in ("not_started", "in_progress", "done", "not_done", "overdue",
                                "missed", "sent_back")}
        rows = []
        for j in jobs:
            b = job_brief(db, j, loc, now)
            board[b["status"]] = board.get(b["status"], 0) + 1
            rows.append(b)
        order = {"not_done": 0, "missed": 1, "overdue": 2, "sent_back": 3}
        rows.sort(key=lambda b: (order.get(b["status"], 9), b["due_at"]))
        out["board"], out["today"] = board, rows
        out["review"] = sum(1 for j in jobs if j.result == "done" and not j.review)
        out["problems"] = len(list(db.scalars(select(ClProblem.id).where(
            ClProblem.location_id == loc.id, ClProblem.status == "open"))))
        out["ai_waiting"] = len(list(db.scalars(select(ClProblem.id).where(
            ClProblem.location_id == loc.id, ClProblem.ai_state == "requested"))))
        out["repairs"] = len(list(db.scalars(select(RepairItem.id).where(
            RepairItem.location_id == loc.id, RepairItem.status == "open"))))
        out["supplies"] = len(cl.waiting_supplies(db, loc.id))
    return out


def _stats(db: Session, loc: Location, day: date, now: datetime) -> dict:
    cl.ensure_jobs(db, loc, day)
    jobs = list(db.scalars(select(ClJob).where(ClJob.location_id == loc.id, ClJob.day == day)))
    week = list(db.scalars(select(ClJob).where(ClJob.location_id == loc.id,
                                               ClJob.day > day - timedelta(days=7),
                                               ClJob.day <= day)))
    counts = {k: 0 for k in cl.STATUS_NAMES}
    for j in jobs:
        counts[cl.job_status(j, now)] += 1
    ended = [j for j in week if j.result or now >= j.missed_at]
    rate = round(100 * sum(1 for j in ended if j.result == "done") / len(ended), 1) if ended else None
    return {"id": loc.id, "name": loc.name, "city": loc.city, "today": counts, "total": len(jobs),
            "rate_7d": rate,
            "problems": len(list(db.scalars(select(ClProblem.id).where(
                ClProblem.location_id == loc.id, ClProblem.status == "open")))),
            "repairs": len(list(db.scalars(select(RepairItem.id).where(
                RepairItem.location_id == loc.id, RepairItem.status == "open"))))}


@router.get("/overview")
def overview(brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Owners and Corporate: completion rate, overdue, problems and repairs by location."""
    ids = cl.location_ids(db, user)
    now = utcnow()
    rows = []
    for i in ids:
        if not cl.oversees(cl.role_at(db, user, i, ids)):
            continue
        loc = db.get(Location, i)
        if brand_id and loc.brand_id != brand_id:
            continue
        rows.append(_stats(db, loc, business_day(loc, now), now))
    db.commit()
    _need(bool(rows) or is_admin(user) or user.role == "owner", "Only owners and Corporate see this")
    rows.sort(key=lambda r: r["name"].lower())
    return {"locations": rows, "statuses": cl.STATUS_NAMES}


# ----------------------------------------------------------------------------- files

def _file_type(data: bytes, video_ok: bool) -> str:
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= cl.MAX_FILE_BYTES, "The file is larger than 4 MB. Take a shorter video "
                                          "or a smaller photo.", 413)
    ctype = next((t for magic, t in IMAGES.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if not ctype and video_ok and data[4:8] == b"ftyp":
        ctype = "video/quicktime" if data[8:10] == b"qt" else "video/mp4"
    if not ctype and video_ok and data[:4] == b"\x1a\x45\xdf\xa3":
        ctype = "video/webm"
    _need(bool(ctype), "Send a photo (JPEG, PNG, GIF or WebP)" + (" or a short video (MP4, MOV "
                                                                 "or WebM)" if video_ok else ""), 422)
    return ctype


@router.post("/files")
async def upload(request: Request, kind: str, location_id: str = "", brand_id: str = "",
                 device_at: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A photo or short video, time-stamped by the system when it arrives (the phone's time is
    kept too when it was taken offline). Never deleted by anyone."""
    _need(kind in FILE_KINDS, "Unknown kind of file", 422)
    if brand_id and not location_id:
        b = await run_in_threadpool(_corp, db, user, brand_id)
        bid, lid = b.id, None
        _need(kind in ("example", "video"), "Only example photos and videos for templates", 422)
    else:
        loc, role = await run_in_threadpool(_ctx, db, user, location_id)
        bid, lid = loc.brand_id, loc.id
        if kind in ("example", "plate", "report"):
            _need(cl.manages(role), "Only a manager, the owner or Corporate can add this")
        if kind == "video":
            _need(cl.adds_videos(role), "How-to videos are added by the owner or Corporate")
    data = await request.body()
    ctype = _file_type(data, kind in ("problem", "video"))
    f = ClFile(brand_id=bid, location_id=lid, kind=kind, used=False, content_type=ctype,
               size=len(data), content=data, device_at=device_time(device_at),
               created_by=user.id, created_by_name=cl.name_of(user), created_at=utcnow())
    db.add(f)
    db.commit()
    return {"id": f.id, "url": _file_url(f.id), "kind": kind, "content_type": ctype,
            "at": _iso(f.created_at)}


def _may_see_file(db: Session, user: User, f: ClFile) -> bool:
    if admin_of_brand(db, user, f.brand_id):
        return True
    if f.location_id:
        return bool(cl.role_at(db, user, f.location_id))
    # a Corporate template's example photo or video: everyone at the brand's locations
    return any(db.get(Location, i).brand_id == f.brand_id for i in cl.location_ids(db, user))


@router.get("/files/{file_id}")
def get_file(file_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(ClFile, file_id)
    _need(bool(f) and _may_see_file(db, user, f), "File not found", 404)
    return Response(f.content, media_type=f.content_type, headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


def _use_files(db: Session, ids: list[str], loc_id: str | None, brand_id: str, kinds: tuple,
               user: User | None = None, limit: int = MAX_PHOTOS) -> list[str]:
    """Check files sent with a form: theirs, of this place and kind. Marks them as used."""
    out = []
    for fid in ids or []:
        f = db.get(ClFile, fid)
        _need(bool(f) and f.brand_id == brand_id and f.location_id == loc_id and f.kind in kinds,
              "A photo was not found: take it again", 422)
        if fid not in out:
            f.used = True
            out.append(fid)
    _need(len(out) <= limit, f"At most {limit} photos", 422)
    return out


# ----------------------------------------------------------------------------- equipment

class EquipmentIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=160)
    kind: str = "other"
    area: str = Field("", max_length=160)
    make: str = Field("", max_length=120)
    model: str = Field("", max_length=120)
    plate_photo: str | None = None
    manual_id: str | None = None


def equipment_out(e: ClEquipment, db: Session) -> dict:
    m = db.get(MlManual, e.manual_id) if e.manual_id else None
    return {"id": e.id, "name": e.name, "kind": e.kind, "kind_name": cl.KINDS.get(e.kind, e.kind),
            "area": e.area, "make": e.make, "model": e.model, "plate_photo": _file_url(e.plate_photo),
            "plate_photo_id": e.plate_photo, "manual_id": e.manual_id,
            "manual_name": m.title if m else "",
            "active": e.active, "temperature_log": e.kind in cl.COLD,
            "updated_at": _iso(e.updated_at), "updated_by_name": e.updated_by_name}


@router.get("/equipment")
def list_equipment(location_id: str, all: bool = False, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    q = select(ClEquipment).where(ClEquipment.location_id == loc.id)
    if not all:
        q = q.where(ClEquipment.active.is_(True))
    return [equipment_out(e, db) for e in db.scalars(q.order_by(ClEquipment.name))]


def _apply_equipment(db: Session, e: ClEquipment, body: EquipmentIn, loc: Location) -> None:
    _need(body.kind in cl.KINDS, "Choose the type", 422)
    same = db.scalar(select(ClEquipment.id).where(
        ClEquipment.location_id == loc.id, ClEquipment.active.is_(True), ClEquipment.id != (e.id or ""),
        ClEquipment.name.ilike(body.name)))
    _need(not same, f'There is already "{body.name}" here. Give each one its own name '
                    '(like "Walk-in cooler 1").', 422)
    e.name, e.kind, e.area, e.make, e.model = body.name, body.kind, body.area, body.make, body.model
    if body.plate_photo != e.plate_photo:
        e.plate_photo = (_use_files(db, [body.plate_photo], loc.id, loc.brand_id, ("plate",))[0]
                         if body.plate_photo else None)
    if body.manual_id:
        m = db.get(MlManual, body.manual_id)
        _need(bool(m) and m.brand_id == loc.brand_id, "Manual not found", 422)
    e.manual_id = body.manual_id or None


@router.post("/equipment")
def add_equipment(body: EquipmentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    e = ClEquipment(brand_id=loc.brand_id, location_id=loc.id, active=True,
                    created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user))
    _apply_equipment(db, e, body, loc)
    db.add(e)
    db.flush()
    audit(db, user, "create", "cleaning_equipment", e.id, f"Added equipment {e.name}", location_id=loc.id)
    db.commit()
    return equipment_out(e, db)


def _equipment(db: Session, loc: Location, eid: str) -> ClEquipment:
    e = db.get(ClEquipment, eid)
    _need(bool(e) and e.location_id == loc.id, "Equipment not found", 404)
    return e


@router.put("/equipment/{eid}")
def edit_equipment(eid: str, body: EquipmentIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    e = _equipment(db, loc, eid)
    old = equipment_out(e, db)
    _apply_equipment(db, e, body, loc)
    e.updated_at, e.updated_by_name = utcnow(), cl.name_of(user)
    new = equipment_out(e, db)
    keys = [k for k in ("name", "kind", "area", "make", "model", "plate_photo_id", "manual_id") if old[k] != new[k]]
    audit(db, user, "update", "cleaning_equipment", e.id, f"Changed equipment {e.name}",
          old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    db.commit()
    return new


class ActiveIn(In):
    location_id: str = ""
    active: bool


@router.post("/equipment/{eid}/active")
def equipment_active(eid: str, body: ActiveIn, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """Deactivate, never delete: its records stay."""
    loc, _ = _mgr(db, user, body.location_id)
    e = _equipment(db, loc, eid)
    e.active, e.updated_at, e.updated_by_name = body.active, utcnow(), cl.name_of(user)
    audit(db, user, "update", "cleaning_equipment", e.id,
          f"{'Reactivated' if body.active else 'Deactivated'} equipment {e.name}", location_id=loc.id)
    db.commit()
    return equipment_out(e, db)


@router.get("/cold-units")
def cold_units(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The coolers and freezers by name, shared with the Temperature Log."""
    loc, _ = _ctx(db, user, location_id)
    return cl.cold_units(db, loc.id)


# ----------------------------------------------------------------------------- tasks

class TaskIn(In):
    location_id: str = ""
    equipment_id: str | None = None
    equipment_kind: str = ""
    name: str = Field(min_length=1, max_length=200)
    instructions: str = Field("", max_length=4000)
    product: str = Field("", max_length=200)
    example_photo: str | None = None
    repeat: str = "daily"
    days: list[int] = []
    month_day: int = 1
    every_days: int = 1
    start_date: str | None = None
    due_time: str = "22:00"
    before_photo: str = "optional"
    after_photo: str = "required"
    critical: bool = False
    assignee_id: str | None = None


TASK_KEYS = ("name", "equipment", "instructions", "product", "schedule", "before_photo",
             "after_photo", "critical", "assigned", "example_photo")


def task_out(db: Session, t: ClTask) -> dict:
    eq = db.get(ClEquipment, t.equipment_id) if t.equipment_id else None
    who = db.get(User, t.assignee_id) if t.assignee_id else None
    tpl = cl.template_of(db, t)
    video = cl.video_of(db, t)
    example = t.example_photo or (tpl.example_photo if tpl else None)
    return {"id": t.id, "location_id": t.location_id, "template_id": t.template_id,
            "template_name": tpl.name if tpl else "", "equipment_id": t.equipment_id,
            "equipment": eq.name if eq else "", "equipment_kind": t.equipment_kind or (eq.kind if eq else ""),
            "name": t.name, "instructions": t.instructions, "product": t.product,
            "example_photo": _file_url(example), "example_photo_id": t.example_photo,
            "video": ({**video, "file": _file_url(video["file"])} if video else None),
            "own_video": bool(t.video_file or t.video_url),
            "repeat": t.repeat, "days": t.days or [], "month_day": t.month_day,
            "every_days": t.every_days, "start_date": _iso(t.start_date), "due_time": t.due_time,
            "schedule": cl.schedule_text(t), "before_photo": t.before_photo,
            "after_photo": t.after_photo, "critical": t.critical, "assignee_id": t.assignee_id,
            "assignee": cl.name_of(who), "active": t.active, "updated_at": _iso(t.updated_at),
            "updated_by_name": t.updated_by_name}


def _apply_task(db: Session, t: ClTask, body: TaskIn, loc: Location | None, brand_id: str) -> None:
    try:
        sched = cl.clean_schedule(body.model_dump())
    except cl.ClError as e:
        _fail(e)
    _need(body.before_photo in cl.PHOTO_RULES and body.after_photo in cl.PHOTO_RULES,
          "Choose the photo rules", 422)
    t.name, t.instructions, t.product = body.name, body.instructions, body.product
    for k, v in sched.items():
        setattr(t, k, v)
    t.before_photo, t.after_photo, t.critical = body.before_photo, body.after_photo, body.critical
    if loc:
        if body.equipment_id:
            e = db.get(ClEquipment, body.equipment_id)
            _need(bool(e) and e.location_id == loc.id, "Equipment not found", 422)
            t.equipment_kind = e.kind
        t.equipment_id = body.equipment_id or None
        if body.assignee_id:
            ok = any(u.id == body.assignee_id for u in cl.people_for(db, loc.id))
            _need(ok, "Choose someone who works at this location", 422)
        t.assignee_id = body.assignee_id or None
    else:
        _need(not body.equipment_kind or body.equipment_kind in cl.KINDS, "Choose the type", 422)
        t.equipment_kind = body.equipment_kind
    if body.example_photo != t.example_photo:
        t.example_photo = (_use_files(db, [body.example_photo], loc.id if loc else None, brand_id,
                                      ("example",))[0] if body.example_photo else None)


def _task_summary(db: Session, t: ClTask) -> dict:
    o = task_out(db, t)
    return {"name": o["name"], "equipment": o["equipment"], "instructions": o["instructions"],
            "product": o["product"], "schedule": o["schedule"], "before_photo": o["before_photo"],
            "after_photo": o["after_photo"], "critical": o["critical"], "assigned": o["assignee"],
            "example_photo": o["example_photo_id"]}


def _log_task(db: Session, user: User, t: ClTask, old: dict | None, what: str) -> None:
    new = _task_summary(db, t)
    if old is None:
        audit(db, user, "create", "cleaning_task", t.id, f"{what} {t.name}", new=new,
              location_id=t.location_id)
        return
    keys = [k for k in TASK_KEYS if old.get(k) != new.get(k)]
    if keys:
        audit(db, user, "update", "cleaning_task", t.id, f"{what} {t.name}: " + ", ".join(keys),
              old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=t.location_id)


def _refresh_today(db: Session, loc: Location, t: ClTask) -> None:
    """Today's not-yet-done job follows the task's new rules, time and person."""
    day = business_day(loc)
    j = db.scalar(select(ClJob).where(ClJob.task_id == t.id, ClJob.day == day))
    if j and not j.result and not j.started_at:
        if not cl.due_on(t, day) or not t.active:
            db.delete(j)
            return
        fresh = cl.make_job(db, loc, t, day)
        db.expunge(fresh)
        j.name, j.rules, j.equipment_name = fresh.name, fresh.rules, fresh.equipment_name
        if j.due_from == "task":
            j.due_at = fresh.due_at
        if not j.reassigned_by_name:
            j.user_id, j.user_name = fresh.user_id, fresh.user_name
    elif not j and t.active:
        cl.ensure_jobs(db, loc, day)


@router.get("/tasks")
def list_tasks(location_id: str, all: bool = False, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    q = select(ClTask).where(ClTask.location_id == loc.id)
    if not all:
        q = q.where(ClTask.active.is_(True))
    rows = [task_out(db, t) for t in db.scalars(q.order_by(ClTask.name))]
    if not cl.manages(role):
        rows = [r for r in rows if r["assignee_id"] == user.id]
    return {"tasks": rows, "people": [{"id": u.id, "name": cl.name_of(u), "role": u.role}
                                      for u in cl.people_for(db, loc.id)] if cl.manages(role) else []}


@router.post("/tasks")
def add_task(body: TaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    t = ClTask(brand_id=loc.brand_id, location_id=loc.id, active=True, days=[],
               created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user))
    _apply_task(db, t, body, loc, loc.brand_id)
    db.add(t)
    db.flush()
    _log_task(db, user, t, None, "Added cleaning task")
    _refresh_today(db, loc, t)
    db.commit()
    return task_out(db, t)


def _task(db: Session, loc: Location, tid: str) -> ClTask:
    t = db.get(ClTask, tid)
    _need(bool(t) and t.location_id == loc.id, "Task not found", 404)
    return t


@router.get("/tasks/{tid}")
def get_task(tid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return task_out(db, _task(db, loc, tid))


@router.put("/tasks/{tid}")
def edit_task(tid: str, body: TaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    t = _task(db, loc, tid)
    old = _task_summary(db, t)
    _apply_task(db, t, body, loc, loc.brand_id)
    t.updated_at, t.updated_by_name = utcnow(), cl.name_of(user)
    _log_task(db, user, t, old, "Changed cleaning task")
    _refresh_today(db, loc, t)
    db.commit()
    return task_out(db, t)


@router.post("/tasks/{tid}/active")
def task_active(tid: str, body: ActiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    t = _task(db, loc, tid)
    t.active, t.updated_at, t.updated_by_name = body.active, utcnow(), cl.name_of(user)
    audit(db, user, "update", "cleaning_task", t.id,
          f"{'Turned back on' if body.active else 'Turned off'} cleaning task {t.name}", location_id=loc.id)
    _refresh_today(db, loc, t)
    db.commit()
    return task_out(db, t)


class VideoIn(In):
    location_id: str = ""
    file_id: str | None = None
    url: str = Field("", max_length=500)


def _set_video(db: Session, user: User, t: ClTask, body: VideoIn, loc_id: str | None) -> None:
    if body.url:
        _need(bool(re.match(r"^https://\S+$", body.url)), "A video link starts with https://", 422)
    if body.file_id:
        _use_files(db, [body.file_id], loc_id, t.brand_id, ("video",), limit=1)
    t.video_file, t.video_url = body.file_id or None, body.url if not body.file_id else ""
    t.video_by_name = cl.name_of(user) if (t.video_file or t.video_url) else ""
    t.updated_at, t.updated_by_name = utcnow(), cl.name_of(user)
    audit(db, user, "update", "cleaning_task", t.id,
          f"{'How-to video set' if t.video_file or t.video_url else 'How-to video removed'} on {t.name}",
          location_id=t.location_id)


@router.post("/tasks/{tid}/video")
def task_video(tid: str, body: VideoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    _need(cl.adds_videos(role), "How-to videos are added by the owner or Corporate")
    t = _task(db, loc, tid)
    _set_video(db, user, t, body, loc.id)
    db.commit()
    return task_out(db, t)


@router.get("/tasks-for-checklist")
def tasks_for_checklist(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The cleaning tasks a manager can add to a checklist."""
    loc, _ = _mgr(db, user, location_id)
    return [{"id": t.id, "name": t.name, "schedule": cl.schedule_text(t),
             "before_photo": t.before_photo, "after_photo": t.after_photo, "critical": t.critical,
             "instructions": t.instructions}
            for t in db.scalars(select(ClTask).where(ClTask.location_id == loc.id,
                                                     ClTask.active.is_(True)).order_by(ClTask.name))]


# ----------------------------------------------------------------------------- import

COLUMNS = ["Equipment or area", "Task", "Instructions", "Product", "Repeat", "Days", "Day of month",
           "Every how many days", "Start date", "Due time", "Before photo", "After photo",
           "Critical", "Assigned to"]
_HEAD = {"equipment": "equipment", "equipmentorarea": "equipment", "area": "equipment",
         "task": "name", "tasks": "name", "name": "name", "instructions": "instructions",
         "howto": "instructions", "product": "product", "chemical": "product",
         "repeat": "repeat", "frequency": "repeat", "days": "days", "dayofmonth": "month_day",
         "everyhowmanydays": "every_days", "every": "every_days", "startdate": "start_date",
         "duetime": "due_time", "due": "due_time", "time": "due_time",
         "beforephoto": "before_photo", "afterphoto": "after_photo", "critical": "critical",
         "assignedto": "assignee", "assigned": "assignee", "who": "assignee"}
_REPEAT = {"daily": "daily", "everyday": "daily", "day": "daily", "weekdays": "weekdays",
           "chosendays": "weekdays", "ondays": "weekdays", "weekly": "weekly", "week": "weekly",
           "onceaweek": "weekly", "monthly": "monthly", "month": "monthly", "onceamonth": "monthly",
           "quarterly": "quarterly", "every3months": "quarterly", "custom": "custom",
           "everyfewdays": "custom"}
_DAYS = {d.lower(): n for n, d in enumerate(cl.DAY_NAMES)}


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _photo_rule(v, default: str) -> str:
    n = _norm(v)
    if n in ("yes", "y", "required", "true", "1", "x"):
        return "required"
    if n in ("optional", "maybe"):
        return "optional"
    if n in ("no", "n", "none", "notneeded", "false", "0"):
        return "none"
    return default


def parse_import(rows: list[list], db: Session, loc: Location, notes: list | None = None) -> tuple[list[dict], list[str]]:
    """The tasks of the file and the problems to fix. Equipment that is not on the list yet is
    added with the tasks (said in notes), so a new location can start from the file."""
    notes = notes if notes is not None else []
    if not rows:
        return [], ["The file is empty"]
    head = [_HEAD.get(_norm(h), "") for h in rows[0]]
    if "name" not in head:
        return [], ['The first row needs the column names, with at least "Task"']
    equipment = {e.name.lower(): e for e in db.scalars(select(ClEquipment).where(
        ClEquipment.location_id == loc.id, ClEquipment.active.is_(True)))}
    people = cl.people_for(db, loc.id)
    out, problems = [], []
    for n, row in enumerate(rows[1:], start=2):
        r = {head[i]: str(v if v is not None else "").strip() for i, v in enumerate(row)
             if i < len(head) and head[i]}
        if not r.get("name"):
            continue
        days = []
        for part in re.split(r"[,;/ ]+", r.get("days", "")):
            if part[:3].lower() in _DAYS:
                days.append(_DAYS[part[:3].lower()])
        raw = {"name": r["name"][:200], "instructions": r.get("instructions", "")[:4000],
               "product": r.get("product", "")[:200], "repeat": _REPEAT.get(_norm(r.get("repeat")), "daily"),
               "days": days, "month_day": r.get("month_day") or 1, "every_days": r.get("every_days") or 1,
               "start_date": (r.get("start_date") or "")[:10] or date.today().isoformat(),
               "due_time": (r.get("due_time") or "22:00")[:5],
               "before_photo": _photo_rule(r.get("before_photo"), "optional"),
               "after_photo": _photo_rule(r.get("after_photo"), "required"),
               "critical": _norm(r.get("critical")) in ("yes", "y", "true", "1", "x", "critical")}
        try:
            cl.clean_schedule(raw)
        except cl.ClError as e:
            problems.append(f"Row {n} ({r['name'][:40]}): {e}")
            continue
        eq_name = r.get("equipment", "")
        e = equipment.get(eq_name.lower()) if eq_name else None
        if eq_name and not e:
            raw["new_equipment"] = eq_name[:160]
            msg = f'"{eq_name[:160]}" is added to the equipment list.'
            if msg not in notes:
                notes.append(msg)
        who = r.get("assignee", "").lower()
        u = next((p for p in people if who and who in ((p.email or "").lower(), (p.name or "").lower())), None)
        if who and not u:
            problems.append(f'Row {n}: "{r.get("assignee")}" does not work at this location; '
                            "assign the task after the import.")
        raw.update(equipment_id=e.id if e else None, equipment=e.name if e else eq_name[:160],
                   assignee_id=u.id if u else None, assignee=cl.name_of(u))
        out.append(raw)
    if not out and not problems:
        problems.append("No tasks were found in the file")
    return out, problems


class _Known:
    """Column titles the PDF table reader looks for: any title the import knows."""
    def __contains__(self, v) -> bool:
        return _norm(v) in _HEAD


def _repeat_heading(name: str) -> str:
    """DAILY, Weekly tasks, Monthly cleaning: the repeat of the tasks under it, else ""."""
    words = [w for w in re.split(r"\s+", name.lower()) if w not in ("tasks", "task", "cleaning", "jobs", "schedule")]
    return _REPEAT.get(_norm(" ".join(words)), "")


def pdf_rows(data: bytes, notes: list) -> list[list]:
    """A PDF as rows for parse_import. A table with column titles (like the example file) is read
    column by column; any other PDF is read as a list: headings are the equipment or area (or
    the repeat, for headings like Daily or Weekly) and each line under them is a task."""
    from .. import sheet_import as si
    from ..checklist_files import ImportProblem, read_pdf
    try:
        grid = si.pdf_grid(data, _Known())
    except Exception:  # noqa: BLE001
        grid = None
    if grid:
        for i, row in enumerate(grid):
            if any(_HEAD.get(_norm(v)) == "name" for v in row):
                notes.append("Read from a PDF: check every task before saving.")
                return grid[i:]
    try:
        content, _, _ = read_pdf(data, ("checklist", "cleaning", "schedule", "list"))
    except ImportProblem as e:
        raise HTTPException(422, str(e).replace("Excel template", "example Excel file"))
    rows = [["Equipment or area", "Task", "Repeat", "Days", "Critical"]]
    for sec in content["sections"]:
        repeat = _repeat_heading(sec["name"])
        area = "" if repeat or sec["name"] == "Tasks" else sec["name"]
        for t in sec["tasks"]:
            rows.append([area, t["text"], repeat or "Daily", "Mon" if repeat == "weekly" else "",
                         "Yes" if t.get("critical") else "No"])
    notes.append("Read from a list PDF: tasks without a Daily, Weekly or Monthly heading are set to "
                 "Daily; weekly ones to Monday and monthly ones to the 1st; all due at 22:00 with an "
                 "after photo. Check the repeat and times before saving, or use the example file to set them.")
    return rows


@router.post("/tasks/import")
async def import_tasks(request: Request, location_id: str, name: str = "", save: bool = False,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Excel, CSV or PDF like the Checklist import: a preview first, then save."""
    from ..checklist_files import read_csv, read_xlsx
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    _need(bool(data) and len(data) <= 4_000_000, "Send an Excel, CSV or PDF file under 4 MB", 422)
    notes: list[str] = []
    if data[:4] == b"%PDF":
        rows = await run_in_threadpool(pdf_rows, data, notes)
    else:
        try:
            rows = read_xlsx(data) if data[:2] == b"PK" else read_csv(data)
        except Exception:  # noqa: BLE001
            raise HTTPException(422, "This file could not be read. Use the example Excel or CSV file.")
    tasks, problems = parse_import(rows, db, loc, notes)
    if not save:
        return {"tasks": tasks, "problems": problems, "notes": notes}
    made = 0
    added: dict[str, ClEquipment] = {}
    for raw in tasks:
        if raw.get("new_equipment"):
            key = raw["new_equipment"].lower()
            if key not in added:
                added[key] = ClEquipment(brand_id=loc.brand_id, location_id=loc.id, name=raw["new_equipment"],
                                         active=True)
                db.add(added[key])
                db.flush()
            raw["equipment_id"] = added[key].id
        body = TaskIn(location_id=loc.id, **{k: v for k, v in raw.items() if k in TaskIn.model_fields})
        t = ClTask(brand_id=loc.brand_id, location_id=loc.id, active=True, days=[],
                   created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user))
        _apply_task(db, t, body, loc, loc.brand_id)
        db.add(t)
        db.flush()
        _log_task(db, user, t, None, f"Imported cleaning task ({name or 'file'})")
        made += 1
    cl.ensure_jobs(db, loc, business_day(loc))
    db.commit()
    return {"added": made, "problems": problems, "equipment_added": len(added)}


@router.get("/tasks-blank")
def blank(format: str = "xlsx", location_id: str = "", user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    _mgr(db, user, location_id)
    example = [["Fryer 1", "Boil out the fryer", "Drain when cool, boil out with cleaner, rinse, dry", "Fryer cleaner", "Weekly", "Sun", "", "",
                "", "22:00", "Optional", "Required", "No", ""],
               ["Walk-in cooler", "Wipe shelves and door gasket", "", "Sanitizer", "Chosen days",
                "Mon, Thu", "", "", "", "15:00", "None", "Required", "No", ""],
               ["Kitchen floor", "Sweep and mop under the line", "Move the carts out first", "Floor cleaner",
                "Daily", "", "", "", "", "23:00", "None", "Required", "No", ""],
               ["Hood filters", "Soak and degrease the hood filters", "", "Degreaser", "Monthly", "", "1", "",
                "", "10:00", "Required", "Required", "Yes", ""],
               ["Ice machine", "Clean and sanitize the ice machine", "Empty the bin first", "Ice machine cleaner",
                "Every few days", "", "", "14", "", "09:00", "Optional", "Required", "Yes", ""]]
    if format == "csv":
        return _download(to_csv(COLUMNS, example), "cleaning-tasks.csv", "text/csv")
    if format == "pdf":
        from ..examples import example_pdf
        return _download(example_pdf("Cleaning schedule", COLUMNS, example), "cleaning-tasks.pdf",
                         "application/pdf")
    return _download(to_xlsx([("Cleaning tasks", COLUMNS, example)]), "cleaning-tasks.xlsx",
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _download(data: bytes, name: str, ctype: str) -> Response:
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- Corporate templates

@router.get("/templates")
def list_templates(brand_id: str = "", location_id: str = "", all: bool = False,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Corporate's templates: Corporate by brand; managers see them to copy."""
    if location_id:
        loc, _ = _mgr(db, user, location_id)
        bid = loc.brand_id
    else:
        bid = _corp(db, user, brand_id).id
    q = select(ClTask).where(ClTask.brand_id == bid, ClTask.location_id.is_(None))
    if not all or location_id:
        q = q.where(ClTask.active.is_(True))
    rows = []
    for t in db.scalars(q.order_by(ClTask.name)):
        o = task_out(db, t)
        o["used_at"] = len(list(db.scalars(select(ClTask.id).where(ClTask.template_id == t.id,
                                                                    ClTask.active.is_(True)))))
        rows.append(o)
    return rows


def _template(db: Session, user: User, tid: str, brand_id: str) -> ClTask:
    b = _corp(db, user, brand_id)
    t = db.get(ClTask, tid)
    _need(bool(t) and t.brand_id == b.id and t.location_id is None, "Template not found", 404)
    return t


@router.post("/templates")
def add_template(body: TaskIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _corp(db, user, brand_id)
    t = ClTask(brand_id=b.id, location_id=None, active=True, days=[],
               created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user))
    _apply_task(db, t, body, None, b.id)
    db.add(t)
    db.flush()
    _log_task(db, user, t, None, "Added cleaning template")
    db.commit()
    return task_out(db, t)


@router.put("/templates/{tid}")
def edit_template(tid: str, body: TaskIn, brand_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    t = _template(db, user, tid, brand_id)
    old = _task_summary(db, t)
    _apply_task(db, t, body, None, t.brand_id)
    t.updated_at, t.updated_by_name = utcnow(), cl.name_of(user)
    _log_task(db, user, t, old, "Changed cleaning template")
    db.commit()
    return task_out(db, t)


@router.post("/templates/{tid}/active")
def template_active(tid: str, body: ActiveIn, brand_id: str, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    t = _template(db, user, tid, brand_id)
    t.active, t.updated_at, t.updated_by_name = body.active, utcnow(), cl.name_of(user)
    audit(db, user, "update", "cleaning_task", t.id,
          f"{'Turned back on' if body.active else 'Turned off'} cleaning template {t.name}")
    db.commit()
    return task_out(db, t)


@router.post("/templates/{tid}/video")
def template_video(tid: str, body: VideoIn, brand_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """A Corporate video shows wherever the template is used."""
    t = _template(db, user, tid, brand_id)
    _set_video(db, user, t, body, None)
    db.commit()
    return task_out(db, t)


class CopyIn(In):
    location_id: str
    equipment_id: str | None = None
    assignee_id: str | None = None
    due_time: str = ""


@router.post("/templates/{tid}/copy")
def copy_template(tid: str, body: CopyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A location's own copy of a Corporate template (it keeps the link for the video)."""
    loc, _ = _mgr(db, user, body.location_id)
    src = db.get(ClTask, tid)
    _need(bool(src) and src.location_id is None and src.brand_id == loc.brand_id and src.active,
          "Template not found", 404)
    raw = task_out(db, src)
    raw.update(location_id=loc.id, equipment_id=body.equipment_id, assignee_id=body.assignee_id,
               example_photo=None, due_time=body.due_time or src.due_time,
               start_date=raw["start_date"] or business_day(loc).isoformat())
    t = ClTask(brand_id=loc.brand_id, location_id=loc.id, template_id=src.id, active=True, days=[],
               created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user))
    _apply_task(db, t, TaskIn(**{k: v for k, v in raw.items() if k in TaskIn.model_fields}), loc, loc.brand_id)
    db.add(t)
    db.flush()
    _log_task(db, user, t, None, f"Copied Corporate template {src.name} as")
    _refresh_today(db, loc, t)
    db.commit()
    return task_out(db, t)


# ----------------------------------------------------------------------------- jobs

def _files(ids: list) -> list[dict]:
    return [{"id": f, "url": _file_url(f)} for f in ids or []]


def job_brief(db: Session, j: ClJob, loc: Location, now: datetime | None = None) -> dict:
    s = cl.job_status(j, now)
    return {"id": j.id, "task_id": j.task_id, "name": j.name, "equipment": j.equipment_name,
            "day": j.day.isoformat(), "due_at": _iso(j.due_at), "due": clock(loc, j.due_at),
            "due_from": j.due_from, "status": s, "status_name": cl.STATUS_NAMES[s],
            "user_id": j.user_id, "user_name": j.user_name or "No one assigned",
            "critical": bool((j.rules or {}).get("critical")), "review": j.review,
            "done_at": clock(loc, j.done_at), "done_by_name": j.done_by_name,
            "photos": len(j.before_photos or []) + len(j.after_photos or []),
            "low_supply": j.low_supply}


def _can_do(role: str, j: ClJob, user: User) -> bool:
    return j.user_id == user.id or role in ("supervisor", "manager", "owner", "admin") \
        or (role == "staff" and j.due_from == "checklist")


def job_out(db: Session, j: ClJob, loc: Location, role: str, user: User) -> dict:
    t = db.get(ClTask, j.task_id)
    o = job_brief(db, j, loc)
    rules = j.rules or {}
    video = cl.video_of(db, t) if t else None
    tpl = cl.template_of(db, t) if t else None
    example = (t.example_photo if t else None) or (tpl.example_photo if tpl else None)
    o.update(rules=rules, instructions=rules.get("instructions", ""), product=rules.get("product", ""),
             video={**video, "file": _file_url(video["file"])} if video else None,
             example_photo=_file_url(example), equipment_id=j.equipment_id,
             before=_files(j.before_photos), after=_files(j.after_photos), comment=j.comment,
             done_device_at=_iso(j.device_at), done_at_iso=_iso(j.done_at),
             review_note=j.review_note, reviewed_by_name=j.reviewed_by_name,
             reviewed_at=clock(loc, j.reviewed_at), history=j.history or [],
             reassigned_by_name=j.reassigned_by_name, started_at=clock(loc, j.started_at))
    status = o["status"]
    o["can"] = {"do": status not in ("done", "not_done", "missed") and _can_do(role, j, user),
                "review": cl.manages(role) and j.result == "done" and not j.review,
                "correct": cl.manages(role) and bool(j.result),
                "reassign": cl.manages(role) and not j.result and status != "missed"}
    return o


def _on_my_checklist(db: Session, user: User, j: ClJob) -> bool:
    """The cleaning task is on a checklist this person is doing that day."""
    from ..models import CkRun
    for run in db.scalars(select(CkRun).where(CkRun.location_id == j.location_id, CkRun.day == j.day,
                                              CkRun.user_id == user.id)):
        for s in (run.content or {}).get("sections", []):
            if any(t.get("cleaning_id") == j.task_id for t in s.get("tasks", [])):
                return True
    return False


def _job(db: Session, user: User, jid: str, location_id: str) -> tuple[ClJob, Location, str]:
    loc, role = _ctx(db, user, location_id)
    j = db.get(ClJob, jid)
    _need(bool(j) and j.location_id == loc.id, "Cleaning task not found", 404)
    _need(j.user_id == user.id or role in ("supervisor", "manager", "owner", "admin")
          or _on_my_checklist(db, user, j), "This cleaning task is someone else's", 404)
    return j, loc, role


def _filtered(db: Session, loc: Location, user: User, role: str, day: str, status: str,
              user_id: str, equipment_id: str, start: str, end: str) -> list[ClJob]:
    q = select(ClJob).where(ClJob.location_id == loc.id)
    try:
        if day:
            q = q.where(ClJob.day == date.fromisoformat(day))
        if start:
            q = q.where(ClJob.day >= date.fromisoformat(start))
        if end:
            q = q.where(ClJob.day <= date.fromisoformat(end))
    except ValueError:
        raise HTTPException(422, "Choose the dates again") from None
    if role in ("staff",):
        q = q.where(ClJob.user_id == user.id)
    elif user_id:
        q = q.where(ClJob.user_id == user_id)
    if equipment_id:
        q = q.where(ClJob.equipment_id == equipment_id)
    rows = list(db.scalars(q.order_by(ClJob.day.desc(), ClJob.due_at).limit(2000)))
    if status:
        now = utcnow()
        rows = [j for j in rows if cl.job_status(j, now) == status
                or (status == "to_review" and j.result == "done" and not j.review)]
    return rows


@router.get("/jobs")
def list_jobs(location_id: str, day: str = "", status: str = "", user_id: str = "",
              equipment_id: str = "", start: str = "", end: str = "",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    rows = _filtered(db, loc, user, role, day, status, user_id, equipment_id, start, end)
    order = {"not_done": 0, "missed": 1, "overdue": 2, "sent_back": 3}
    now = utcnow()
    out = [job_brief(db, j, loc, now) for j in rows[:500]]
    out.sort(key=lambda b: (b["day"], -order.get(b["status"], 9)), reverse=True)
    return out


@router.get("/jobs/export")
def export_jobs(location_id: str, format: str = "xlsx", day: str = "", status: str = "",
                user_id: str = "", equipment_id: str = "", start: str = "", end: str = "",
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, location_id)
    now = utcnow()
    header = ["Day", "Task", "Equipment", "Assigned to", "Due", "Status", "Done at", "Done by",
              "Comment", "Photos", "Low supplies", "Review"]
    rows = []
    for j in _filtered(db, loc, user, role, day, status, user_id, equipment_id, start, end):
        b = job_brief(db, j, loc, now)
        rows.append([j.day.isoformat(), j.name, j.equipment_name, b["user_name"], b["due"],
                     b["status_name"], b["done_at"], j.done_by_name, j.comment, b["photos"],
                     j.low_supply, {"approved": "Approved", "sent_back": "Sent back"}.get(j.review, "")])
    name = f"cleaning-{loc.name}-{business_day(loc):%Y-%m-%d}".replace(" ", "-").lower()
    name = re.sub(r"[^a-z0-9._-]", "", name)
    if format == "csv":
        return _download(to_csv(header, rows), name + ".csv", "text/csv")
    if format == "pdf":
        data = pdf_table(f"Cleaning Schedule - {loc.name}", f"{len(rows)} tasks", header, rows,
                         [18, 34, 26, 24, 14, 18, 14, 22, 50, 10, 22, 16], landscape=True)
        return _download(data, name + ".pdf", "application/pdf")
    return _download(to_xlsx([("Cleaning", header, rows)]), name + ".xlsx",
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/jobs/today/{task_id}")
def job_today(task_id: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Today's job of a cleaning task (opened from a checklist)."""
    loc, _ = _ctx(db, user, location_id)
    day = _today(db, loc)
    j = db.scalar(select(ClJob).where(ClJob.task_id == task_id, ClJob.location_id == loc.id, ClJob.day == day))
    _need(bool(j), "This cleaning task is not on today's schedule", 404)
    _job(db, user, j.id, location_id)
    return {"id": j.id}


@router.get("/jobs/{jid}")
def get_job(jid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j, loc, role = _job(db, user, jid, location_id)
    return job_out(db, j, loc, role, user)


class PhotosIn(In):
    location_id: str
    before: list[str] = []
    after: list[str] = []


@router.put("/jobs/{jid}/photos")
def save_photos(jid: str, body: PhotosIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Before and after photos are saved as they are taken (the task is then In progress)."""
    j, loc, role = _job(db, user, jid, body.location_id)
    _need(job_out(db, j, loc, role, user)["can"]["do"], "This cleaning task can no longer be changed", 409)
    keep_b = [f for f in j.before_photos or [] if f in body.before]
    keep_a = [f for f in j.after_photos or [] if f in body.after]
    # photos are never deleted: one taken stays on the record even if it is not used
    new_b = _use_files(db, [f for f in body.before if f not in keep_b], loc.id, loc.brand_id, ("before",))
    new_a = _use_files(db, [f for f in body.after if f not in keep_a], loc.id, loc.brand_id, ("after",))
    j.before_photos = (keep_b + new_b)[:MAX_PHOTOS]
    j.after_photos = (keep_a + new_a)[:MAX_PHOTOS]
    if (j.before_photos or j.after_photos) and not j.started_at:
        j.started_at = utcnow()
    j.updated_at = utcnow()
    db.commit()
    return job_out(db, j, loc, role, user)


class DoneIn(In):
    location_id: str
    result: str
    before: list[str] = []
    after: list[str] = []
    comment: str = Field("", max_length=2000)
    low_supply: str = Field("", max_length=200)
    device_at: str | None = None


def _low_supply(db: Session, loc: Location, j: ClJob, product: str, user: User) -> None:
    """Low supplies: kept for the Digital Order Sheet, and the manager is told."""
    j.low_supply = product
    db.add(ClSupply(brand_id=loc.brand_id, location_id=loc.id, product=product, job_id=j.id,
                    by_name=cl.name_of(user), at=utcnow(), state="waiting"))
    cl.tell(db, loc, cl.leaders(db, loc.id), "low_supply",
            f"Low supplies: {product} (noticed by {cl.name_of(user)} while doing {j.name}).",
            cl.link(loc.id, "supplies"), key=f"low:{j.id}", skip=user.id)


@router.post("/jobs/{jid}/done")
def finish_job(jid: str, body: DoneIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Done (needs the required photos) or Not done (needs a comment). The system stamps the
    time; nobody can back-date. Done here is done on the checklist too."""
    j, loc, role = _job(db, user, jid, body.location_id)
    _need(job_out(db, j, loc, role, user)["can"]["do"], "This cleaning task is already finished, or "
          "the day is over", 409)
    _need(body.result in ("done", "not_done"), "Mark it Done or Not done", 422)
    before = list(dict.fromkeys((j.before_photos or []) + _use_files(
        db, [f for f in body.before if f not in (j.before_photos or [])], loc.id, loc.brand_id, ("before",))))
    after = list(dict.fromkeys((j.after_photos or []) + _use_files(
        db, [f for f in body.after if f not in (j.after_photos or [])], loc.id, loc.brand_id, ("after",))))
    if body.result == "done":
        try:
            cl.check_done(j, before, after)
        except cl.ClError as e:
            _fail(e)
    else:
        _need(bool(body.comment), "Write why it was not done", 422)
    now = utcnow()
    j.before_photos, j.after_photos = before[:MAX_PHOTOS], after[:MAX_PHOTOS]
    j.result, j.comment = body.result, body.comment
    j.done_at, j.device_at = now, device_time(body.device_at, now)
    j.done_by, j.done_by_name = user.id, cl.name_of(user)
    j.started_at = j.started_at or now
    if j.review == "sent_back":
        j.history = list(j.history or []) + [{"what": "Done again after it was sent back",
                                              "by": cl.name_of(user), "at": now.isoformat()}]
    j.review, j.updated_at = "", now
    if body.low_supply:
        _low_supply(db, loc, j, body.low_supply, user)
    where = cl.link(loc.id, "job", j.id)
    if body.result == "not_done":
        critical = bool((j.rules or {}).get("critical"))
        cl.tell(db, loc, cl.leaders(db, loc.id), "critical" if critical else "not_done",
                f"{'CRITICAL not done' if critical else 'Not done'}: {j.name} "
                f"({cl.name_of(user)}): {body.comment}", where, key=f"notdone:{j.id}:{now:%H%M%S}",
                skip=user.id)
    cl.sync_checklists(db, j)
    audit(db, user, "update", "cleaning_job", j.id, f"{j.name} marked {cl.STATUS_NAMES[body.result]}",
          location_id=loc.id)
    db.commit()
    return job_out(db, j, loc, role, user)


class ReassignIn(In):
    location_id: str
    user_id: str


@router.post("/jobs/{jid}/reassign")
def reassign(jid: str, body: ReassignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Someone else does it today only (the task keeps its usual person)."""
    j, loc, role = _job(db, user, jid, body.location_id)
    _need(job_out(db, j, loc, role, user)["can"]["reassign"], "Only a manager can move a task "
          "that is not finished yet")
    who = next((u for u in cl.people_for(db, loc.id) if u.id == body.user_id), None)
    _need(bool(who), "Choose someone who works at this location", 422)
    old = j.user_name or "no one"
    j.user_id, j.user_name, j.reassigned_by_name = who.id, cl.name_of(who), cl.name_of(user)
    j.overdue_alerted_at = j.owner_alerted_at = None
    j.history = list(j.history or []) + [{"what": f"Moved from {old} to {j.user_name} for today",
                                          "by": cl.name_of(user), "at": utcnow().isoformat()}]
    cl.tell(db, loc, [who], "assigned", f"{cl.name_of(user)} gave you a cleaning task for today: "
            f"{j.name}, due by {clock(loc, j.due_at)}.", cl.link(loc.id, "job", j.id),
            key=f"reassign:{j.id}:{who.id}", skip=user.id)
    audit(db, user, "update", "cleaning_job", j.id, f"{j.name} on {j.day}: moved from {old} to {j.user_name}",
          location_id=loc.id)
    db.commit()
    return job_out(db, j, loc, role, user)


class ReviewIn(In):
    location_id: str
    action: str
    note: str = Field("", max_length=1000)


@router.post("/jobs/{jid}/review")
def review(jid: str, body: ReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j, loc, role = _job(db, user, jid, body.location_id)
    _need(job_out(db, j, loc, role, user)["can"]["review"], "This task is not waiting for review", 409)
    _need(body.action in ("approve", "send_back"), "Approve or send back", 422)
    now = utcnow()
    if body.action == "send_back":
        _need(bool(body.note), "Write why it is sent back", 422)
        _need(now < j.missed_at, "The day is over: it can no longer be done again", 409)
        j.history = list(j.history or []) + [{"what": f"Sent back: {body.note}", "by": cl.name_of(user),
                                              "at": now.isoformat(), "was": {"result": j.result,
                                                                             "comment": j.comment,
                                                                             "done_by": j.done_by_name}}]
        j.result, j.review = "", "sent_back"
        doer = db.get(User, j.done_by) if j.done_by else None
        cl.tell(db, loc, [doer, db.get(User, j.user_id) if j.user_id else None], "sent_back",
                f"Sent back: {j.name}. {body.note}", cl.link(loc.id, "job", j.id),
                key=f"sentback:{j.id}:{now:%H%M%S}", skip=user.id)
    else:
        j.review = "approved"
    j.review_note, j.reviewed_at, j.reviewed_by_name = body.note, now, cl.name_of(user)
    cl.sync_checklists(db, j)
    audit(db, user, "update", "cleaning_job", j.id,
          f"{j.name}: {'approved' if body.action == 'approve' else 'sent back'}", location_id=loc.id)
    db.commit()
    return job_out(db, j, loc, role, user)


class CorrectIn(In):
    location_id: str
    result: str
    comment: str = Field("", max_length=2000)
    reason: str = Field(min_length=1, max_length=1000)


@router.post("/jobs/{jid}/correct")
def correct(jid: str, body: CorrectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Completed tasks are read-only; only a manager corrects one, with a reason (kept)."""
    j, loc, role = _job(db, user, jid, body.location_id)
    _need(job_out(db, j, loc, role, user)["can"]["correct"], "Only a manager can correct a finished task")
    _need(body.result in ("done", "not_done"), "Choose Done or Not done", 422)
    now = utcnow()
    j.history = list(j.history or []) + [{"what": f"Corrected: {body.reason}", "by": cl.name_of(user),
                                          "at": now.isoformat(),
                                          "was": {"result": j.result, "comment": j.comment},
                                          "now": {"result": body.result, "comment": body.comment}}]
    j.result, j.comment, j.updated_at = body.result, body.comment, now
    cl.sync_checklists(db, j)
    audit(db, user, "update", "cleaning_job", j.id, f"{j.name} on {j.day} corrected: {body.reason}",
          location_id=loc.id)
    db.commit()
    return job_out(db, j, loc, role, user)


# ----------------------------------------------------------------------------- problems and AI help

class ProblemIn(In):
    location_id: str
    equipment_id: str | None = None
    job_id: str | None = None
    description: str = Field(min_length=3, max_length=3000)
    urgency: str = "normal"
    not_cooling: bool = False
    files: list[str] = []


def _ai_allowed(st, p: ClProblem) -> str:
    """What the AI help button does now: start | request | wait | off | none."""
    if not ai.ready() or not st.ai_on:
        return "off"
    if p.status != "open":
        return "none"
    if p.ai_state in ("active", "done", "denied"):
        return "none" if p.ai_state != "active" else "active"
    if st.ai_approval and p.ai_state != "approved":
        return "wait" if p.ai_state == "requested" else "request"
    return "start"


def problem_out(db: Session, p: ClProblem, loc: Location, role: str, user: User) -> dict:
    st = cl.settings(db, loc.id)
    r = db.get(RepairItem, p.repair_id) if p.repair_id else None
    eq = db.get(ClEquipment, p.equipment_id) if p.equipment_id else None
    ptype = cl.PROBLEM_FOR.get(eq.kind if eq else "other", "Equipment repair")
    mine = p.created_by == user.id
    return {"id": p.id, "equipment_id": p.equipment_id, "equipment": p.equipment_name,
            "description": p.description, "urgency": p.urgency,
            "urgency_name": cl.URGENCY.get(p.urgency, p.urgency), "food_risk": p.food_risk,
            "food_risk_text": cl.FOOD_RISK_TEXT if p.food_risk else "",
            "files": [{"id": f, "url": _file_url(f)} for f in p.files or []],
            "status": p.status, "status_name": cl.PROBLEM_STATUS.get(p.status, p.status),
            "ai_state": p.ai_state, "ai_result": p.ai_result, "ai_log": p.ai_log or [],
            "ai": _ai_allowed(st, p), "ai_waiting": bool(p.ai_pending),
            "repair_id": p.repair_id, "repair_status": r.status if r else "",
            "closed_note": p.closed_note, "created_at": _iso(p.created_at),
            "created": clock(loc, p.created_at), "day": local_now(loc, p.created_at).date().isoformat(),
            "created_by_name": p.created_by_name, "updated_by_name": p.updated_by_name,
            "company": cl.recommended(db, loc, ptype),
            "can": {"manage": cl.manages(role), "use_ai": mine or cl.manages(role),
                    "approve_ai": cl.manages(role) and p.ai_state == "requested",
                    "repair": (mine or cl.manages(role)) and p.status == "open",
                    "close": cl.manages(role) and p.status in ("open", "fixed")}}


def _problem(db: Session, user: User, pid: str, location_id: str) -> tuple[ClProblem, Location, str]:
    loc, role = _ctx(db, user, location_id)
    p = db.get(ClProblem, pid)
    _need(bool(p) and p.location_id == loc.id, "Problem not found", 404)
    _need(p.created_by == user.id or role in ("supervisor", "manager", "owner", "admin"),
          "Problem not found", 404)
    return p, loc, role


@router.get("/problems")
def list_problems(location_id: str, status: str = "open", user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    q = select(ClProblem).where(ClProblem.location_id == loc.id)
    if status in cl.PROBLEM_STATUS:
        q = q.where(ClProblem.status == status)
    if role == "staff":
        q = q.where(ClProblem.created_by == user.id)
    return [{k: v for k, v in problem_out(db, p, loc, role, user).items() if k not in ("ai_log", "company")}
            for p in db.scalars(q.order_by(ClProblem.created_at.desc()).limit(300))]


@router.post("/problems")
def report_problem(body: ProblemIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A problem is reported: the manager hears right away. A cooler or freezer that is not
    cooling is a food safety risk."""
    loc, role = _ctx(db, user, body.location_id)
    _need(body.urgency in cl.URGENCY, "Choose how urgent it is", 422)
    eq = _equipment(db, loc, body.equipment_id) if body.equipment_id else None
    if body.job_id:
        j = db.get(ClJob, body.job_id)
        _need(bool(j) and j.location_id == loc.id, "Cleaning task not found", 422)
    food = bool(body.not_cooling and eq and eq.kind in cl.COLD)
    p = ClProblem(brand_id=loc.brand_id, location_id=loc.id, equipment_id=eq.id if eq else None,
                  equipment_name=eq.name if eq else "", job_id=body.job_id or None,
                  description=body.description, urgency="urgent" if food else body.urgency,
                  food_risk=food, files=_use_files(db, body.files, loc.id, loc.brand_id, ("problem",)),
                  status="open", ai_messages=[], ai_log=[], created_by=user.id,
                  created_by_name=cl.name_of(user), updated_by_name=cl.name_of(user), created_at=utcnow())
    db.add(p)
    db.flush()
    what = f"{p.equipment_name}: " if p.equipment_name else ""
    cl.tell(db, loc, cl.leaders(db, loc.id), "food_risk" if food else "problem",
            f"{'FOOD SAFETY RISK - ' if food else ''}Problem reported by {cl.name_of(user)}: "
            f"{what}{p.description[:300]} ({cl.URGENCY[p.urgency]})", cl.link(loc.id, "problem", p.id),
            key=f"problem:{p.id}", skip=user.id)
    audit(db, user, "create", "cleaning_problem", p.id, f"Problem reported: {what}{p.description[:120]}",
          location_id=loc.id)
    db.commit()
    return problem_out(db, p, loc, role, user)


@router.get("/problems/{pid}")
def get_problem(pid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, loc, role = _problem(db, user, pid, location_id)
    return problem_out(db, p, loc, role, user)


class AiIn(In):
    location_id: str
    action: str  # request | approve | deny | start | answer
    answer: str = ""  # worked | not_worked | cant | stop
    note: str = Field("", max_length=1000)


def _ai_end(db: Session, loc: Location, p: ClProblem, user: User, step_kind: str) -> None:
    """The AI said it is fixed, to stop, or to call the company."""
    p.ai_state = "done"
    if step_kind == "fixed":
        p.ai_result, p.status = "fixed", "fixed"
        cl.tell(db, loc, cl.leaders(db, loc.id), "ai_fixed",
                f"Fixed with AI help: {p.equipment_name or 'a problem'} ({cl.name_of(user)}).",
                cl.link(loc.id, "problem", p.id), key=f"aifixed:{p.id}", skip=user.id)
        return
    p.ai_result = "not_fixed"
    notes = "\n".join(f"{'AI' if e['who'] == 'ai' else e.get('by', 'Staff')}: {e['text']}"
                      for e in p.ai_log or [])[-4000:]
    cl.add_repair(db, loc, p, user, ai_notes=notes)
    danger = step_kind == "stop_danger"
    cl.tell(db, loc, cl.leaders(db, loc.id), "ai_not_fixed",
            f"{'STOPPED FOR SAFETY - ' if danger else ''}AI help did not fix it: "
            f"{p.equipment_name or 'a problem'}. It is on the Repair List.",
            cl.link(loc.id, "problem", p.id), key=f"ainotfixed:{p.id}")


@router.post("/problems/{pid}/ai")
def ai_help(pid: str, body: AiIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Try to fix it with AI: one safe step at a time. Every message is saved for the manager."""
    p, loc, role = _problem(db, user, pid, body.location_id)
    out = problem_out(db, p, loc, role, user)
    now = utcnow()
    who = cl.name_of(user)
    if body.action in ("approve", "deny"):
        _need(out["can"]["approve_ai"], "Only a manager approves AI help, when it was asked for")
        p.ai_state = "approved" if body.action == "approve" else "denied"
        p.ai_log = list(p.ai_log or []) + [{"who": "manager", "by": who, "text":
                                            f"AI help {'approved' if body.action == 'approve' else 'not approved'}"
                                            + (f": {body.note}" if body.note else ""), "at": now.isoformat()}]
        reporter = db.get(User, p.created_by) if p.created_by else None
        cl.tell(db, loc, [reporter], "ai_approved" if body.action == "approve" else "ai_denied",
                f"AI help {'approved' if body.action == 'approve' else 'not approved'} for "
                f"{p.equipment_name or 'your problem report'}.", cl.link(loc.id, "problem", p.id),
                key=f"ai{body.action}:{p.id}", skip=user.id)
    elif body.action == "request":
        _need(out["can"]["use_ai"] and out["ai"] == "request", "AI help cannot be asked for now", 409)
        p.ai_state = "requested"
        p.ai_log = list(p.ai_log or []) + [{"who": "staff", "by": who, "text": "Asked to use AI help",
                                            "at": now.isoformat()}]
        cl.tell(db, loc, cl.leaders(db, loc.id), "ai_request",
                f"{who} asks to use AI help on {p.equipment_name or 'a problem'}: {p.description[:160]}",
                cl.link(loc.id, "problem", p.id), key=f"aireq:{p.id}", skip=user.id)
    elif body.action == "start":
        _need(out["can"]["use_ai"] and out["ai"] == "start", "AI help cannot be started now", 409)
        p.ai_log = list(p.ai_log or []) + [{"who": "staff", "by": who, "text": "Started AI help",
                                            "at": now.isoformat()}]
        try:
            step = ai.start(db, p)
        except ai.AiError as e:
            db.rollback()
            raise HTTPException(503, str(e))
        p.ai_state = "active"
        if step["kind"] != "step":
            _ai_end(db, loc, p, user, step["kind"])
    elif body.action == "answer":
        _need(out["can"]["use_ai"] and p.ai_state == "active", "AI help is not running on this problem", 409)
        _need(body.answer in ("worked", "not_worked", "cant", "stop"), "Say if it worked", 422)
        said = {"worked": "It worked", "not_worked": "It did not work", "cant": "I could not do this step",
                "stop": "Stop: send it to the Repair List"}[body.answer]
        p.ai_log = list(p.ai_log or []) + [{"who": "staff", "by": who, "text": said + (f". {body.note}" if body.note else ""),
                                            "at": now.isoformat()}]
        if body.answer == "worked":
            _ai_end(db, loc, p, user, "fixed")
        elif body.answer == "stop":
            _ai_end(db, loc, p, user, "call_company")
        else:
            try:
                step = ai.reply(db, p, body.answer, body.note, who)
            except ai.AiError as e:
                db.rollback()
                raise HTTPException(503, str(e))
            if step["kind"] != "step":
                _ai_end(db, loc, p, user, step["kind"])
    else:
        raise HTTPException(422, "Unknown action")
    p.updated_at, p.updated_by_name = now, who
    db.commit()
    return problem_out(db, p, loc, role, user)


class LocIn(In):
    location_id: str


@router.post("/problems/{pid}/repair")
def problem_to_repair(pid: str, body: LocIn, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    p, loc, role = _problem(db, user, pid, body.location_id)
    _need(problem_out(db, p, loc, role, user)["can"]["repair"], "This problem is not open", 409)
    notes = "\n".join(f"{'AI' if e['who'] == 'ai' else e.get('by', '')}: {e['text']}"
                      for e in p.ai_log or [])[-4000:]
    cl.add_repair(db, loc, p, user, ai_notes=notes)
    if p.ai_state == "active":
        p.ai_state, p.ai_result = "done", "not_fixed"
    p.updated_at, p.updated_by_name = utcnow(), cl.name_of(user)
    cl.tell(db, loc, cl.leaders(db, loc.id), "repair", f"On the Repair List: {p.equipment_name or ''} "
            f"{p.description[:160]}".strip(), cl.link(loc.id, "repairs"), key=f"torepair:{p.id}", skip=user.id)
    audit(db, user, "update", "cleaning_problem", p.id, "Problem added to the Repair List", location_id=loc.id)
    db.commit()
    return problem_out(db, p, loc, role, user)


class CloseIn(In):
    location_id: str
    note: str = Field(min_length=1, max_length=1000)


@router.post("/problems/{pid}/close")
def close_problem(pid: str, body: CloseIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, loc, role = _problem(db, user, pid, body.location_id)
    _need(problem_out(db, p, loc, role, user)["can"]["close"], "Only a manager closes a problem")
    p.status, p.closed_note = "closed", body.note
    if p.ai_state == "active":
        p.ai_state = "done"
    p.updated_at, p.updated_by_name = utcnow(), cl.name_of(user)
    audit(db, user, "update", "cleaning_problem", p.id, f"Problem closed: {body.note}", location_id=loc.id)
    db.commit()
    return problem_out(db, p, loc, role, user)


# ----------------------------------------------------------------------------- Repair List

def repair_out(db: Session, r: RepairItem, loc: Location) -> dict:
    ptype = r.problem_type or "Equipment repair"
    return {"id": r.id, "source": r.source, "source_id": r.source_id, "source_name": r.source_name,
            "what": r.what, "note": r.note, "photos": r.photos or [], "status": r.status,
            "problem_type": ptype, "calls": r.calls or [], "ai_notes": r.ai_notes or "",
            "fixed_photos": [{"id": f, "url": f"/api/temperature/files/{f}" if db.get(TlFile, f)
                              else _file_url(f)} for f in r.fixed_photos or []],
            "created_at": _iso(r.created_at), "created": local_now(loc, r.created_at).strftime("%b %d, %I:%M %p"),
            "days_open": (utcnow() - r.created_at).days, "created_by_name": r.created_by_name,
            "fixed_at": _iso(r.fixed_at), "fixed_by_name": r.fixed_by_name, "fixed_note": r.fixed_note,
            "company": cl.recommended(db, loc, ptype)}


@router.get("/repairs")
def repairs(location_id: str, status: str = "open", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """The Repair List: the same list as the Checklist's (and later the Temperature Log's)."""
    loc, _ = _mgr(db, user, location_id)
    q = select(RepairItem).where(RepairItem.location_id == loc.id)
    if status in ("open", "fixed"):
        q = q.where(RepairItem.status == status)
    return {"repairs": [repair_out(db, r, loc) for r in db.scalars(q.order_by(RepairItem.created_at.desc()).limit(300))],
            "problem_types": PROBLEMS}


def _repair(db: Session, loc: Location, rid: str) -> RepairItem:
    r = db.get(RepairItem, rid)
    _need(bool(r) and r.location_id == loc.id, "Repair not found", 404)
    return r


class CallIn(In):
    location_id: str
    company: str = Field(min_length=1, max_length=200)
    note: str = Field("", max_length=1000)
    problem_type: str = Field("", max_length=60)


@router.post("/repairs/{rid}/call")
def record_call(rid: str, body: CallIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who was called and when (the system's time)."""
    loc, _ = _mgr(db, user, body.location_id)
    r = _repair(db, loc, rid)
    _need(r.status == "open", "This repair is already resolved", 409)
    r.calls = list(r.calls or []) + [{"company": body.company, "note": body.note, "by": cl.name_of(user),
                                      "at": utcnow().isoformat(),
                                      "when": local_now(loc).strftime("%b %d, %I:%M %p")}]
    if body.problem_type:
        r.problem_type = body.problem_type
    audit(db, user, "update", "repair", r.id, f"Called {body.company} about \"{r.what[:80]}\"", location_id=loc.id)
    db.commit()
    return repair_out(db, r, loc)


class ResolveIn(In):
    location_id: str
    note: str = Field(min_length=1, max_length=1000)
    files: list[str] = []


@router.post("/repairs/{rid}/resolve")
def resolve(rid: str, body: ResolveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Resolved with a comment and a photo of the service report or invoice."""
    loc, _ = _mgr(db, user, body.location_id)
    r = _repair(db, loc, rid)
    _need(r.status == "open", "This repair is already resolved", 409)
    r.fixed_photos = _use_files(db, body.files, loc.id, loc.brand_id, ("report",))
    r.status, r.fixed_at, r.fixed_by_name, r.fixed_note = "fixed", utcnow(), cl.name_of(user), body.note
    if r.source == "cleaning":
        p = db.get(ClProblem, r.source_id)
        if p and p.status == "repair":
            p.status, p.closed_note = "closed", f"Repaired: {body.note}"
    audit(db, user, "update", "repair", r.id, f"Repair \"{r.what[:80]}\" resolved: {body.note}", location_id=loc.id)
    db.commit()
    return repair_out(db, r, loc)


@router.get("/repairs/{rid}/photos/{pid}")
def repair_photo(rid: str, pid: str, location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    r = _repair(db, loc, rid)
    p = db.get(Photo, pid) if pid in (r.photos or []) else None
    _need(bool(p), "No photo", 404)
    return Response(p.content, media_type=p.content_type, headers={"Cache-Control": "private, max-age=86400"})


# ----------------------------------------------------------------------------- supplies

@router.get("/supplies")
def supplies(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    rows = db.scalars(select(ClSupply).where(ClSupply.location_id == loc.id)
                      .order_by(ClSupply.at.desc()).limit(200))
    return {"order_sheet": is_on(db, loc.id, "order_sheet"),
            "supplies": [{"id": s.id, "product": s.product, "by_name": s.by_name, "state": s.state,
                          "at": local_now(loc, s.at).strftime("%b %d, %I:%M %p")} for s in rows]}


class SupplyIn(In):
    location_id: str
    state: str


@router.post("/supplies/{sid}")
def supply_state(sid: int, body: SupplyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    s = db.get(ClSupply, sid)
    _need(bool(s) and s.location_id == loc.id, "Not found", 404)
    _need(body.state in ("waiting", "ordered", "dismissed"), "Choose ordered or not needed", 422)
    s.state = body.state
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- settings and alerts

class SettingsIn(In):
    location_id: str
    remind_before: int = Field(30, ge=0, le=720)
    remind_again: int = Field(0, ge=0, le=720)
    owner_after: int | None = Field(120, ge=0, le=2880)
    owner_repeat: int = Field(0, ge=0, le=1440)
    repair_days: int = Field(3, ge=1, le=60)
    ai_on: bool = True
    ai_approval: bool = False


def settings_out(st) -> dict:
    return {"remind_before": st.remind_before, "remind_again": st.remind_again,
            "owner_after": st.owner_after, "owner_repeat": st.owner_repeat,
            "repair_days": st.repair_days, "ai_on": st.ai_on, "ai_approval": st.ai_approval,
            "ai_ready": ai.ready(), "updated_at": _iso(st.updated_at), "updated_by_name": st.updated_by_name}


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    st = cl.settings(db, loc.id)
    db.commit()
    return settings_out(st)


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    st = cl.settings(db, loc.id)
    old = settings_out(st)
    for k in ("remind_before", "remind_again", "owner_after", "owner_repeat", "repair_days", "ai_on",
              "ai_approval"):
        setattr(st, k, getattr(body, k))
    st.updated_at, st.updated_by_name = utcnow(), cl.name_of(user)
    new = settings_out(st)
    keys = [k for k in old if k in SettingsIn.model_fields and old[k] != new[k]]
    audit(db, user, "update", "cleaning_settings", loc.id, "Cleaning Schedule settings changed",
          old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    db.commit()
    return new


@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [notices.notice_out(n, user) for n in notices.notices_for(db, user, cl.MODULE, location_id=loc.id)]


class ReadIn(In):
    location_id: str
    ids: list[int] | None = None


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, cl.MODULE, body.ids, location_id=loc.id)}
