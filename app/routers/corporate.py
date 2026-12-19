"""Corporate Panel: head office's workspace for a brand (see app/corporate.py for who may do what)."""
from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import branding as bo
from .. import corporate as co
from .. import marketing as mk
from ..audit import audit
from ..db import get_db
from ..deps import current_user, is_master
from ..models import (Brand, BrandModule, BoItem, BoLine, BoOrder, CoAccessLog, CoDoc, CoFile, CoInspection,
                      CoOpening, CoTemplate, Location, MkPost, MkPromotion, MkRequest, User, utcnow)
from ..security import hash_password

router = APIRouter(prefix="/api/corporate", tags=["corporate panel"])
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
IMAGE_MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
DOC_MAGIC = {b"%PDF": "application/pdf", b"PK\x03\x04": "application/octet-stream"}


class In(BaseModel):
    model_config = ConfigDict(extra="ignore")


def _need(ok: bool, msg: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, msg)


def _brand(db: Session, user: User, brand_id: str, section: str | None = None, need: str = "view") -> Brand:
    _need(brand_id in co.brand_ids(db, user), "Brand not found, or it has not taken the Corporate Panel", 404)
    if section:
        _need(co.can(db, user, brand_id, section, need),
              "You have view-only access here" if co.can(db, user, brand_id, section)
              else "You do not have access to this part of the Corporate Panel")
    return db.get(Brand, brand_id)


def _day(v, what: str = "date", required: bool = False) -> date | None:
    if v in (None, ""):
        _need(not required, f"Enter the {what}", 422)
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise HTTPException(422, f"The {what} is not a valid date")


def _text(v, n: int = 200) -> str:
    return " ".join(str(v or "").split())[:n]


def _locs(db: Session, user: User, brand_id: str) -> dict[str, Location]:
    ids = set(co.location_ids(db, user, brand_id))
    return {loc.id: loc for loc in co.brand_location_list(db, brand_id) if loc.id in ids}


# ----------------------------------------------------------------------------- status and plan
@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    brands = [{"id": b, "name": db.get(Brand, b).name} for b in co.brand_ids(db, user)]
    out = []
    for b in brands:
        out.append({**b, "levels": {k: co.level(db, user, b["id"], k) for k in co.SECTION_KEYS},
                    "editor": co.is_editor(db, user, b["id"])})
    return {"brands": out, "sections": co.SECTIONS, "levels": co.LEVELS, "level_names": co.LEVEL_NAMES,
            "presets": co.ROLE_PRESETS, "can_plan": is_master(user),
            "member": co.access_of(user) if co.is_member(user) else None,
            "stages": co.STAGES, "doc_categories": co.DOC_CATEGORIES, "quick_contacts": co.QUICK_CONTACTS,
            "task_count": co.task_count()}


class PlanIn(In):
    brand_id: str
    taken: bool


@router.get("/plan")
def get_plan(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _need(is_master(user), "Only the main admin chooses what a brand has taken")
    b = db.get(Brand, brand_id)
    _need(bool(b), "Brand not found", 404)
    return {"brand_id": b.id, "taken": co.taken(db, b.id)}


@router.put("/plan")
def set_plan(body: PlanIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The main admin adds the Corporate Panel to a brand's plan (or takes it away)."""
    _need(is_master(user), "Only the main admin chooses what a brand has taken")
    b = db.get(Brand, body.brand_id)
    _need(bool(b), "Brand not found", 404)
    row = db.scalar(select(BrandModule).where(BrandModule.brand_id == b.id, BrandModule.module == co.MODULE))
    if not row:
        row = BrandModule(brand_id=b.id, module=co.MODULE, taken=body.taken, changed_by=user.id)
        db.add(row)
    elif row.taken != body.taken:
        row.taken, row.changed_at, row.changed_by = body.taken, utcnow(), user.id
    audit(db, user, "update", "brand", b.id,
          f"{b.name}: Corporate Panel {'taken' if body.taken else 'not taken'}")
    db.commit()
    return {"brand_id": b.id, "taken": body.taken}


# ----------------------------------------------------------------------------- overview
def _latest(db: Session, brand_id: str, loc_ids: set[str]) -> dict[str, CoInspection]:
    out: dict[str, CoInspection] = {}
    for i in db.scalars(select(CoInspection).where(CoInspection.brand_id == brand_id,
                                                  CoInspection.status == "submitted")
                        .order_by(CoInspection.day, CoInspection.submitted_at)):
        if i.location_id in loc_ids:
            out[i.location_id] = i
    return out


@router.get("/overview")
def overview(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id)
    locs = _locs(db, user, b.id)
    can = lambda s: co.can(db, user, b.id, s)  # noqa: E731
    today = date.today()
    out: dict = {"brand": {"id": b.id, "name": b.name}, "locations": len(locs)}
    if can("inspections"):
        latest = _latest(db, b.id, set(locs))
        scored = [i.score for i in latest.values() if i.score is not None]
        since = today - timedelta(days=90)
        out["network_score"] = round(sum(scored) / len(scored), 1) if scored else None
        out["recent"] = db.scalar(select(func.count(CoInspection.id)).where(
            CoInspection.brand_id == b.id, CoInspection.status == "submitted", CoInspection.day >= since,
            CoInspection.location_id.in_(list(locs) or [""]))) or 0
        out["leaderboard"] = sorted(({"location": locs[k].name, "score": i.score, "critical": i.critical,
                                      "grade": co.grade(i.score, i.critical)} for k, i in latest.items()),
                                    key=lambda x: -(x["score"] or 0))
        out["due"] = [{"location": l.name, "last": latest[k].day.isoformat() if k in latest else None}
                      for k, l in locs.items() if l.status == "open" and (k not in latest or latest[k].day < since)]
    if can("orders"):
        orders = list(db.scalars(select(BoOrder).where(BoOrder.brand_id == b.id, BoOrder.status.notin_(bo.DONE),
                                                       BoOrder.location_id.in_(list(locs) or [""]))))
        out["orders_new"] = sum(1 for o in orders if o.status == "submitted")
        out["orders_cancel"] = sum(1 for o in orders if o.cancel_request and not o.cancel_request.get("answer"))
    if can("inventory"):
        out["low_stock"] = [it.name for it in db.scalars(select(BoItem).where(BoItem.brand_id == b.id,
                                                                              BoItem.active.is_(True)))
                            if bo.overall_stock(it) in ("low", "out")]
    if can("marketing"):
        reqs = list(db.scalars(select(MkRequest).where(MkRequest.brand_id == b.id,
                                                       MkRequest.status.in_(mk.REQUEST_OPEN),
                                                       MkRequest.location_id.in_(list(locs) or [""]))))
        out["requests"] = len(reqs)
        out["requests_late"] = sum(1 for r in reqs if r.answer_by and r.answer_by < today)
        out["posts_review"] = db.scalar(select(func.count(MkPost.id)).where(
            MkPost.brand_id == b.id, MkPost.status == "review")) or 0
    if can("openings"):
        ops = list(db.scalars(select(CoOpening).where(CoOpening.brand_id == b.id, CoOpening.stage != "opened")))
        out["openings"] = len(ops)
        tasks = [{"opening": o.name, "opening_id": o.id, "title": t["title"], "due": t["due"]}
                 for o in ops for t in o.tasks or [] if not t.get("done") and t.get("due")]
        out["milestones"] = sorted(tasks, key=lambda t: t["due"])[:8]
    if can("library"):
        out["renewals"] = [{"id": d.id, "title": d.title, "renewal": d.renewal.isoformat()}
                           for d in _docs(db, user, b.id)
                           if d.renewal and (d.renewal - today).days <= co.renewal_window(d.category)]
    return out


# ----------------------------------------------------------------------------- locations
@router.get("/locations")
def locations(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "locations")
    locs = _locs(db, user, b.id)
    latest = _latest(db, b.id, set(locs))
    return [{"id": l.id, "name": l.name, "city": l.city, "province": l.province, "address": l.address,
             "phone": l.phone, "contact_name": l.contact_name, "contact_email": l.contact_email,
             "status": l.status, "score": latest[l.id].score if l.id in latest else None,
             "grade": co.grade(latest[l.id].score, latest[l.id].critical) if l.id in latest else None}
            for l in sorted(locs.values(), key=lambda x: (x.province, x.name))]


# ----------------------------------------------------------------------------- team and access
def _member_out(db: Session, u: User) -> dict:
    a = co.access_of(u)
    names = {l.id: l.name for l in co.brand_location_list(db, u.brand_id)} if u.brand_id else {}
    return {"id": u.id, "name": u.name, "email": u.email, "active": u.active and a["active"], **a,
            "location_names": [names[i] for i in a["locs"] if i in names]}


@router.get("/team")
def team(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id)
    _need(co.is_editor(db, user, b.id), "Only a corporate editor (the brand's admin) manages the team")
    rows = db.scalars(select(User).where(User.brand_id == b.id, User.role == "corporate").order_by(User.name))
    return {"members": [_member_out(db, u) for u in rows],
            "locations": [{"id": l.id, "name": l.name, "province": l.province} for l in co.brand_location_list(db, b.id)],
            "log": [{"at": r.at.isoformat(), "by": r.by_name, "change": r.change, "user_id": r.user_id}
                    for r in db.scalars(select(CoAccessLog).where(CoAccessLog.brand_id == b.id)
                                        .order_by(CoAccessLog.at.desc()).limit(50))]}


class AccessIn(In):
    title: str = "Custom"
    levels: dict = {}
    locs: list[str] = []
    active: bool = True


class MemberIn(AccessIn):
    brand_id: str
    name: str
    email: str
    password: str


def _describe(db: Session, a: dict) -> str:
    lv = ", ".join(f"{dict(co.SECTIONS)[k]} {v}" for k, v in a["levels"].items() if v != "none") or "no sections"
    where = "all locations" if not a["locs"] else ", ".join(
        db.scalars(select(Location.name).where(Location.id.in_(a["locs"])).order_by(Location.name)))
    return f"{a['title']}; {lv}; {where}; {'active' if a['active'] else 'paused'}"


def _check_access(db: Session, brand_id: str, body: AccessIn) -> dict:
    a = co.clean_access(body.model_dump())
    ok = {l.id for l in co.brand_location_list(db, brand_id)}
    _need(set(a["locs"]) <= ok, "Choose open locations of this brand only", 422)
    return a


@router.post("/team")
def add_member(body: MemberIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, body.brand_id)
    _need(co.is_editor(db, user, b.id), "Only a corporate editor (the brand's admin) manages the team")
    email, name = body.email.strip().lower(), _text(body.name)
    _need(bool(EMAIL_RE.match(email)), "Enter a valid email address", 422)
    _need(bool(name), "Name is required", 422)
    _need(not db.scalar(select(User).where(func.lower(User.email) == email)),
          "There is already a person with that email", 409)
    a = _check_access(db, b.id, body)
    try:
        u = User(email=email, name=name, role="corporate", brand_id=b.id, corp_access=a,
                 password_hash=hash_password(body.password))
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.add(u)
    db.flush()
    change = f"Added {name} to the Corporate team: {_describe(db, a)}"
    db.add(CoAccessLog(brand_id=b.id, user_id=u.id, by_name=user.name, change=change))
    audit(db, user, "create", "person", u.id, f"{b.name}: {change}")
    db.commit()
    return _member_out(db, u)


@router.put("/team/{member_id}")
def set_access(member_id: str, body: AccessIn, brand_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id)
    _need(co.is_editor(db, user, b.id), "Only a corporate editor (the brand's admin) manages the team")
    u = db.get(User, member_id)
    _need(bool(u) and u.role == "corporate" and u.brand_id == b.id, "Team member not found", 404)
    before = co.access_of(u)
    a = _check_access(db, b.id, body)
    if a == before:
        return _member_out(db, u)
    u.corp_access = a
    change = f"{u.name}: {_describe(db, before)} → {_describe(db, a)}"
    db.add(CoAccessLog(brand_id=b.id, user_id=u.id, by_name=user.name, change=change))
    audit(db, user, "update", "person", u.id, f"{b.name}: Corporate access {change}")
    db.commit()
    return _member_out(db, u)


# ----------------------------------------------------------------------------- files
@router.post("/files")
async def upload(request: Request, brand_id: str, kind: str = "photo", name: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    _need(kind in ("photo", "doc"), "Unknown kind of file", 422)
    section, need = ("inspections", "edit") if kind == "photo" else ("library", "full")
    b = await run_in_threadpool(_brand, db, user, brand_id, section, need)
    data = await request.body()
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= co.MAX_FILE_BYTES, "The file is larger than 15 MB", 413)
    ctype = next((t for magic, t in IMAGE_MAGIC.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if kind == "photo":
        _need(bool(ctype), "Send a photo", 422)
    else:
        sent = (request.headers.get("content-type") or "").split(";")[0].strip()
        ctype = ctype or next((t for magic, t in DOC_MAGIC.items() if data.startswith(magic)), None)
        if ctype == "application/octet-stream" and sent.startswith("application/vnd."):
            ctype = sent  # Word, Excel or PowerPoint (a zip inside)
        if not ctype and sent.startswith("video/"):
            ctype = sent
        _need(bool(ctype), "Send a PDF, a Word or Excel file, a photo or a video", 422)
    name = re.sub(r"[\\/\x00-\x1f]+", "", name or "").strip()[:200] or "file"
    f = CoFile(brand_id=b.id, kind=kind, name=name, content_type=ctype, size=len(data), content=data,
               created_by=user.id)
    db.add(f)
    db.commit()
    return {"id": f.id, "name": f.name, "type": f.content_type, "size": f.size, "url": f"/api/corporate/files/{f.id}"}


@router.get("/files/{file_id}")
def get_file(file_id: str, download: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    f = db.get(CoFile, file_id)
    _need(bool(f), "File not found", 404)
    section = "inspections" if f.kind == "photo" else "library"
    _need(f.brand_id in co.brand_ids(db, user) and co.can(db, user, f.brand_id, section), "File not found", 404)
    if f.kind == "doc":
        d = db.scalar(select(CoDoc).where((CoDoc.file_id == f.id) | (CoDoc.previous_file_id == f.id)))
        _need(f.created_by == user.id or (d is not None and d.id in {x.id for x in _docs(db, user, f.brand_id)}),
              "File not found", 404)
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "", f.name).strip() or "file"
    return Response(f.content, media_type=f.content_type, headers={
        "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{safe}"',
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


# ----------------------------------------------------------------------------- inspections
def _template(db: Session, brand_id: str) -> dict:
    t = db.get(CoTemplate, brand_id)
    return t.content if t and t.content.get("sections") else co.default_template()


@router.get("/template")
def get_template(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "inspections")
    t = db.get(CoTemplate, b.id)
    return {"template": _template(db, b.id), "default": co.default_template(),
            "updated_at": t.updated_at.isoformat() if t else None, "updated_by": t.updated_by_name if t else ""}


class TemplateIn(In):
    brand_id: str
    template: dict


@router.put("/template")
def put_template(body: TemplateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, body.brand_id, "inspections", "full")
    try:
        content = co.clean_template(body.template)
    except ValueError as e:
        raise HTTPException(422, str(e))
    t = db.get(CoTemplate, b.id)
    if not t:
        t = CoTemplate(brand_id=b.id)
        db.add(t)
    t.content, t.updated_at, t.updated_by_name = content, utcnow(), user.name
    audit(db, user, "update", "corporate_template", b.id, f"{b.name}: inspection checklist changed")
    db.commit()
    return {"template": content}


def _insp_out(i: CoInspection, loc: Location | None, full: bool = True) -> dict:
    r = co.score(i.tpl, i.answers or {})
    out = {"id": i.id, "location_id": i.location_id, "location": loc.name if loc else "", "day": i.day.isoformat(),
           "kind": i.kind, "inspector": i.inspector, "manager_on_duty": i.manager_on_duty, "status": i.status,
           "score": i.score if i.status == "submitted" else r["score"], "fails": r["fails"],
           "critical": r["critical"], "grade": r["grade"], "sections": r["sections"],
           "answered": r["answered"], "total": r["total"],
           "submitted_at": i.submitted_at.isoformat() if i.submitted_at else None}
    if full:
        out.update({"email": i.email, "tpl": i.tpl, "answers": i.answers or {}, "sc": i.sc or {},
                    "notes": i.notes, "reinspect": i.reinspect.isoformat() if i.reinspect else ""})
    return out


@router.get("/inspections")
def list_inspections(brand_id: str, location_id: str = "", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "inspections")
    locs = _locs(db, user, b.id)
    q = select(CoInspection).where(CoInspection.brand_id == b.id).order_by(CoInspection.day.desc(),
                                                                           CoInspection.updated_at.desc())
    rows = [i for i in db.scalars(q) if i.location_id in locs and (not location_id or i.location_id == location_id)]
    latest = {k: v.id for k, v in _latest(db, b.id, set(locs)).items()}
    return [{**_insp_out(i, locs.get(i.location_id), full=False), "latest": latest.get(i.location_id) == i.id}
            for i in rows]


def _insp(db: Session, user: User, insp_id: str, need: str = "view") -> tuple[CoInspection, Location]:
    i = db.get(CoInspection, insp_id)
    _need(bool(i), "Inspection not found", 404)
    _brand(db, user, i.brand_id, "inspections", need)
    locs = _locs(db, user, i.brand_id)
    _need(i.location_id in locs, "Inspection not found", 404)
    return i, locs[i.location_id]


@router.get("/inspections/{insp_id}")
def get_inspection(insp_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    i, loc = _insp(db, user, insp_id)
    return _insp_out(i, loc)


class InspectionIn(In):
    brand_id: str
    location_id: str
    day: str
    kind: str = "Surprise"
    inspector: str = ""
    manager_on_duty: str = ""
    email: str = ""
    answers: dict = {}
    sc: dict = {}
    notes: str = ""
    reinspect: str = ""
    submit: bool = False


def _clean_answers(tpl: dict, raw: dict, brand_id: str, db: Session) -> dict:
    ids = {p["id"] for s in tpl.get("sections", []) for p in s.get("points", [])}
    out = {}
    for k, v in (raw or {}).items():
        if k not in ids or not isinstance(v, dict):
            continue
        r = v.get("r") if v.get("r") in ("yes", "no", "na") else ""
        ph = [str(x) for x in (v.get("ph") or [])][:6]
        if ph:
            have = set(db.scalars(select(CoFile.id).where(CoFile.id.in_(ph), CoFile.brand_id == brand_id,
                                                          CoFile.kind == "photo")))
            ph = [x for x in ph if x in have]
        if r or v.get("n") or ph:
            out[k] = {"r": r, "n": str(v.get("n") or "")[:1000], "ph": ph}
    return out


def _save_inspection(db: Session, user: User, i: CoInspection, body: InspectionIn, loc: Location) -> dict:
    _need(body.kind in ("Surprise", "Scheduled", "Follow-up", "Pre-opening"), "Choose the visit type", 422)
    i.location_id, i.day = loc.id, _day(body.day, "inspection date", True)
    i.kind, i.inspector = body.kind, _text(body.inspector)
    i.manager_on_duty, i.email = _text(body.manager_on_duty), _text(body.email)
    i.answers = _clean_answers(i.tpl, body.answers, i.brand_id, db)
    sec_ids = {s["id"] for s in i.tpl.get("sections", [])}
    i.sc = {k: str(v)[:2000] for k, v in (body.sc or {}).items() if k in sec_ids and str(v).strip()}
    i.notes, i.reinspect = str(body.notes or "")[:4000], _day(body.reinspect, "re-inspection date")
    r = co.score(i.tpl, i.answers)
    if body.submit:
        _need(bool(i.inspector), "Enter the inspector's name", 422)
        _need(not i.email or bool(EMAIL_RE.match(i.email)), "The email for a copy is not valid", 422)
        miss = co.missing_required(i.tpl, i.answers, i.sc)
        _need(not miss, "Required before submitting: " + " · ".join(miss[:4]), 422)
        _need(r["answered"] > 0, "Answer at least one point", 422)
        first = i.status != "submitted"
        i.status, i.submitted_at = "submitted", i.submitted_at or utcnow()
        audit(db, user, "submit" if first else "update", "corporate_inspection", i.id,
              f"{loc.name}: corporate inspection {r['score']}% ({(r['grade'] or {}).get('name', '')})")
    i.score, i.sections, i.fails, i.critical = r["score"], r["sections"], r["fails"], r["critical"]
    i.updated_at = utcnow()
    db.commit()
    return _insp_out(i, loc)


@router.post("/inspections")
def new_inspection(body: InspectionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, body.brand_id, "inspections", "edit")
    locs = _locs(db, user, b.id)
    _need(body.location_id in locs, "Choose a location", 422)
    i = CoInspection(brand_id=b.id, location_id=body.location_id, day=date.today(),
                     tpl=_template(db, b.id), created_by=user.id)
    db.add(i)
    return _save_inspection(db, user, i, body, locs[body.location_id])


@router.put("/inspections/{insp_id}")
def save_inspection(insp_id: str, body: InspectionIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    i, _loc = _insp(db, user, insp_id, "edit")
    locs = _locs(db, user, i.brand_id)
    _need(body.location_id in locs, "Choose a location", 422)
    return _save_inspection(db, user, i, body, locs[body.location_id])


@router.delete("/inspections/{insp_id}")
def delete_inspection(insp_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    i, loc = _insp(db, user, insp_id, "edit")
    audit(db, user, "delete", "corporate_inspection", i.id, f"{loc.name}: corporate inspection of {i.day} deleted")
    db.delete(i)
    db.commit()
    return {"ok": True}


def _csv(rows: list[list], name: str) -> Response:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/inspections.csv")
def inspections_csv(brand_id: str, location_id: str = "", user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "inspections")
    locs = _locs(db, user, b.id)
    rows = [i for i in db.scalars(select(CoInspection).where(CoInspection.brand_id == b.id,
                                                            CoInspection.status == "submitted")
                                  .order_by(CoInspection.day))
            if i.location_id in locs and (not location_id or i.location_id == location_id)]
    names = list(dict.fromkeys(s["name"] for i in rows for s in i.sections or []))
    out = [["Date", "Location", "Type", "Inspector", "Manager on duty", *[n + " %" for n in names], "Overall %",
            "Grade", "Fails", "Critical fails", "Notes"]]
    for i in rows:
        secs = {s["name"]: s["pct"] for s in i.sections or []}
        out.append([i.day.isoformat(), locs[i.location_id].name, i.kind, i.inspector, i.manager_on_duty,
                    *[secs.get(n, "") if secs.get(n) is not None else "N/A" for n in names], i.score,
                    (co.grade(i.score, i.critical) or {}).get("name", ""), i.fails, i.critical, i.notes])
    return _csv(out, f"corporate-inspections-{date.today().isoformat()}.csv")


@router.get("/inspections/{insp_id}/csv")
def inspection_csv(insp_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    i, loc = _insp(db, user, insp_id)
    out = [["Date", "Location", "Inspector", "Section", "Point", "Weight", "Answer", "Comment", "Photos"]]
    names = {"yes": "Yes", "no": "No", "na": "N/A"}
    for s in i.tpl.get("sections", []):
        for p in s["points"]:
            a = (i.answers or {}).get(p["id"]) or {}
            out.append([i.day.isoformat(), loc.name, i.inspector, s["name"], p["text"], p["weight"],
                        names.get(a.get("r"), ""), a.get("n", ""), len(a.get("ph") or [])])
    for s in i.sections or []:
        out.append([i.day.isoformat(), loc.name, i.inspector, s["name"], "SECTION SCORE", "",
                    "N/A" if s["pct"] is None else f"{s['pct']}%", (i.sc or {}).get(s.get("id", ""), ""), ""])
    out.append([i.day.isoformat(), loc.name, i.inspector, "Overall", "OVERALL SCORE", "",
                f"{i.score}%" if i.score is not None else "", i.notes, ""])
    safe = re.sub(r"\W+", "-", loc.name).strip("-")
    return _csv(out, f"inspection-{safe}-{i.day.isoformat()}.csv")


# ----------------------------------------------------------------------------- inventory and orders
@router.get("/inventory")
def inventory(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Head office's stock of corporate-only items (the Branding Orders catalog and stock)."""
    b = _brand(db, user, brand_id, "inventory")
    items = []
    for it in db.scalars(select(BoItem).where(BoItem.brand_id == b.id).order_by(BoItem.category, BoItem.name)):
        options = [{"option": bo.option_name(c, s), "count": (it.stock or {}).get(bo.stock_key(c, s), 0)
                    if it.stock_mode == "count" else None, "state": bo.stock_state(it, c, s)}
                   for c, s in bo.item_keys(it)]
        counted = it.stock_mode == "count"
        total = sum(o["count"] or 0 for o in options) if counted else None
        items.append({"id": it.id, "name": it.name, "code": it.code, "category": bo.CATEGORIES.get(it.category, "Other"),
                      "sell_by": it.sell_by, "price": it.price_cents / 100, "counted": counted, "total": total,
                      "value": round(total * it.price_cents / 100, 2) if counted else None,
                      "low_at": it.low_at, "state": bo.overall_stock(it), "options": options, "active": it.active})
    return {"items": items, "states": bo.STOCK,
            "manage": bo.is_corp(user) and co.acts_as_corporate(db, user, bo.MODULE, b.id)}


def _order_lines(db: Session, o: BoOrder) -> list[dict]:
    return [{"name": l.name, "option": bo.option_name(l.choice, l.size), "qty": l.qty, "price": l.price_cents / 100,
             "state": bo.LINE_STATES.get(l.state, "")}
            for l in db.scalars(select(BoLine).where(BoLine.order_id == o.id).order_by(BoLine.sort))]


@router.get("/orders")
def orders(brand_id: str, show: str = "open", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The brand's orders from its locations (Branding Orders), for the locations this person covers."""
    b = _brand(db, user, brand_id, "orders")
    locs = _locs(db, user, b.id)
    q = select(BoOrder).where(BoOrder.brand_id == b.id, BoOrder.location_id.in_(list(locs) or [""]))
    if show == "open":
        q = q.where(BoOrder.status.notin_(bo.DONE))
    elif show == "approve":
        q = q.where(BoOrder.status == "submitted")
    elif show == "cancel":
        q = q.where(BoOrder.status.notin_(bo.DONE))
    rows = list(db.scalars(q.order_by(BoOrder.placed_at.desc()).limit(300)))
    if show == "cancel":
        rows = [o for o in rows if o.cancel_request and not o.cancel_request.get("answer")]
    return {"orders": [{"id": o.id, "number": o.number, "location": locs[o.location_id].name, "status": o.status,
                        "status_name": bo.STATUSES.get(o.status, o.status), "placed_at": o.placed_at.isoformat(),
                        "placed_by": o.placed_by_name, "method": o.method,
                        "needed_by": o.needed_by.isoformat() if o.needed_by else None,
                        "total": o.total_cents / 100, "over_budget": bool(o.over_budget),
                        "cancel_request": bool(o.cancel_request and not o.cancel_request.get("answer")),
                        "lines": _order_lines(db, o)} for o in rows],
            "manage": co.acts_as_corporate(db, user, bo.MODULE, b.id)}


# ----------------------------------------------------------------------------- marketing
@router.get("/marketing")
def marketing(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The next 3 months of promotions and posts, location requests and posts to approve
    (Marketing and Social Media)."""
    b = _brand(db, user, brand_id, "marketing")
    locs = _locs(db, user, b.id)
    today = date.today()
    end = date(today.year + (today.month + 2) // 12, (today.month + 2) % 12 + 1, 1) - timedelta(days=1)
    first = today.replace(day=1)
    promos = [{"id": p.id, "name": p.name, "kind": p.kind, "start": p.start_date.isoformat(),
               "end": p.end_date.isoformat(), "published": p.published,
               "where": "All locations" if not p.location_ids else ", ".join(
                   locs[i].name for i in p.location_ids if i in locs)}
              for p in db.scalars(select(MkPromotion).where(MkPromotion.brand_id == b.id,
                                                            MkPromotion.end_date >= first,
                                                            MkPromotion.start_date <= end)
                                  .order_by(MkPromotion.start_date))
              if not p.location_ids or set(p.location_ids) & set(locs)]
    posts = [{"id": p.id, "date": p.post_date.isoformat(), "platform": p.platform, "status": p.status,
              "status_name": mk.POST_STATUSES.get(p.status, p.status), "caption": (p.caption or "")[:140]}
             for p in db.scalars(select(MkPost).where(MkPost.brand_id == b.id, MkPost.post_date >= first,
                                                      MkPost.post_date <= end).order_by(MkPost.post_date))
             if not p.location_id or p.location_id in locs]
    reqs = [{"id": r.id, "number": r.number, "name": r.name, "location": locs[r.location_id].name,
             "start": r.start_date.isoformat(), "end": r.end_date.isoformat(), "status": r.status,
             "status_name": mk.REQUEST_STATUSES.get(r.status, r.status),
             "answer_by": r.answer_by.isoformat() if r.answer_by else None,
             "late": bool(r.answer_by and r.answer_by < today and r.status in mk.REQUEST_OPEN),
             "prints": [f"{x.get('qty', '')} × {x.get('name', '')}" for x in r.prints or []]}
            for r in db.scalars(select(MkRequest).where(MkRequest.brand_id == b.id,
                                                        MkRequest.location_id.in_(list(locs) or [""]))
                                .order_by(MkRequest.status.notin_(mk.REQUEST_OPEN), MkRequest.start_date.desc())
                                .limit(200))]
    return {"from": first.isoformat(), "to": end.isoformat(), "promotions": promos, "posts": posts,
            "requests": reqs, "manage": co.acts_as_corporate(db, user, mk.MODULE, b.id)}


# ----------------------------------------------------------------------------- openings
def _opening_out(o: CoOpening, full: bool = True) -> dict:
    tasks = o.tasks or []
    today = date.today().isoformat()
    done = sum(1 for t in tasks if t.get("done"))
    out = {"id": o.id, "name": o.name, "stage": o.stage, "target": o.target.isoformat() if o.target else "",
           "details": o.details or {}, "progress": round(done / len(tasks) * 100) if tasks else 0,
           "done": done, "total": len(tasks),
           "overdue": sum(1 for t in tasks if not t.get("done") and t.get("due") and t["due"] < today),
           "contacts_saved": sum(1 for t in tasks if t.get("company") or t.get("contact") or t.get("phone"))
           + len(o.contacts or [])}
    if full:
        out.update({"targets": o.targets or {}, "tasks": tasks, "contacts": o.contacts or []})
    return out


def _opening(db: Session, user: User, oid: str, need: str = "view") -> CoOpening:
    o = db.get(CoOpening, oid)
    _need(bool(o), "Opening not found", 404)
    _brand(db, user, o.brand_id, "openings", need)
    return o


@router.get("/openings")
def list_openings(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "openings")
    rows = db.scalars(select(CoOpening).where(CoOpening.brand_id == b.id)
                      .order_by(CoOpening.stage == "opened", CoOpening.target))
    return [_opening_out(o, full=False) for o in rows]


@router.get("/openings/{oid}")
def get_opening(oid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _opening_out(_opening(db, user, oid))


DETAIL_KEYS = ("brand_name", "city", "province", "address", "franchisee", "franchisee_phone", "franchisee_email",
               "landlord", "landlord_phone", "landlord_email", "notes")
TARGET_KEYS = ("lease", "possession", "equipment", "hiring", "training", "soft_opening", "budget",
               "weekly_sales", "staff")


class OpeningIn(In):
    brand_id: str = ""
    name: str
    stage: str = "planning"
    target: str = ""
    details: dict = {}
    targets: dict = {}
    move_dates: bool = False


def _fill_opening(o: CoOpening, body: OpeningIn) -> int:
    name = _text(body.name)
    _need(bool(name), "Give the location a name", 422)
    _need(body.stage in co.STAGES, "Choose the stage", 422)
    o.name, o.stage = name, body.stage
    o.details = {k: str((body.details or {}).get(k) or "")[:2000 if k == "notes" else 200] for k in DETAIL_KEYS}
    o.targets = {k: str((body.targets or {}).get(k) or "")[:40] for k in TARGET_KEYS}
    target = _day(body.target, "opening date")
    moved = 0
    if target and o.target != target and body.move_dates and o.tasks:
        o.tasks, moved = co.move_dates(o.tasks, target)
    o.target = target
    o.updated_at = utcnow()
    return moved


@router.post("/openings")
def new_opening(body: OpeningIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, body.brand_id, "openings", "edit")
    o = CoOpening(brand_id=b.id, name="", created_by=user.id)
    _fill_opening(o, body)
    o.tasks = co.build_tasks(o.target)
    db.add(o)
    db.flush()
    audit(db, user, "create", "opening", o.id, f"{b.name}: new location opening {o.name} ({len(o.tasks)} tasks)")
    db.commit()
    return _opening_out(o)


@router.put("/openings/{oid}")
def save_opening(oid: str, body: OpeningIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "edit")
    moved = _fill_opening(o, body)
    db.commit()
    return {**_opening_out(o), "moved": moved}


@router.post("/openings/{oid}/checklist")
def build_checklist(oid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Creates the opening checklist for an opening that has none yet."""
    o = _opening(db, user, oid, "edit")
    _need(not o.tasks, "This opening already has its checklist", 409)
    o.tasks, o.updated_at = co.build_tasks(o.target), utcnow()
    db.commit()
    return _opening_out(o)


@router.delete("/openings/{oid}")
def delete_opening(oid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "full")
    audit(db, user, "delete", "opening", o.id, f"Location opening {o.name} deleted")
    db.delete(o)
    db.commit()
    return {"ok": True}


class TaskIn(In):
    done: bool | None = None
    company: str | None = None
    contact: str | None = None
    phone: str | None = None
    email: str | None = None
    due: str | None = None
    done_by: str | None = None
    notes: str | None = None


@router.put("/openings/{oid}/tasks/{tid}")
def save_task(oid: str, tid: str, body: TaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "edit")
    tasks = [dict(t) for t in o.tasks or []]
    t = next((x for x in tasks if x["id"] == tid), None)
    _need(bool(t), "Task not found", 404)
    for k in co.TASK_FIELDS:
        v = getattr(body, k)
        if v is None:
            continue
        if k == "due":
            d = _day(v, "deadline")
            t["due"] = d.isoformat() if d else ""
        else:
            t[k] = str(v)[:2000 if k == "notes" else 200]
    if body.done is not None and body.done != t.get("done"):
        t["done"] = body.done
        t["done_on"] = date.today().isoformat() if body.done else ""
        if body.done and not t.get("done_by"):
            t["done_by"] = user.name
    o.tasks, o.updated_at = tasks, utcnow()
    db.commit()
    return {"task": t, **{k: v for k, v in _opening_out(o, full=False).items() if k != "details"}}


class NewTaskIn(In):
    section: str
    title: str
    hint: str = ""


@router.post("/openings/{oid}/tasks")
def add_task(oid: str, body: NewTaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "edit")
    title = _text(body.title)
    _need(bool(title), "Type the task", 422)
    sections = list(dict.fromkeys(t["section"] for t in o.tasks or []))
    _need(body.section in sections, "Choose a section", 422)
    t = {"id": uuid.uuid4().hex[:12], "section": body.section, "title": title, "hint": _text(body.hint),
         "offset": None, "due": "", "done": False, "done_on": "", "done_by": "", "company": "", "contact": "",
         "phone": "", "email": "", "notes": "", "custom": True}
    o.tasks, o.updated_at = [*(o.tasks or []), t], utcnow()
    db.commit()
    return _opening_out(o)


@router.delete("/openings/{oid}/tasks/{tid}")
def remove_task(oid: str, tid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "edit")
    t = next((x for x in o.tasks or [] if x["id"] == tid), None)
    _need(bool(t), "Task not found", 404)
    _need(bool(t.get("custom")), "Only items added to the checklist can be removed", 422)
    o.tasks, o.updated_at = [x for x in o.tasks if x["id"] != tid], utcnow()
    db.commit()
    return _opening_out(o)


class ContactsIn(In):
    contacts: list[dict]


@router.put("/openings/{oid}/contacts")
def save_contacts(oid: str, body: ContactsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = _opening(db, user, oid, "edit")
    keys = ("what", "company", "contact", "phone", "email", "notes")
    o.contacts = [{"id": str(c.get("id") or uuid.uuid4().hex[:10])[:20], **{k: str(c.get(k) or "")[:300] for k in keys}}
                  for c in body.contacts[:200]]
    o.updated_at = utcnow()
    db.commit()
    return _opening_out(o)


# ----------------------------------------------------------------------------- library
def _docs(db: Session, user: User, brand_id: str) -> list[CoDoc]:
    locs = set(co.location_ids(db, user, brand_id))
    return [d for d in db.scalars(select(CoDoc).where(CoDoc.brand_id == brand_id).order_by(CoDoc.title))
            if not d.location_id or d.location_id in locs]


def _doc_out(db: Session, d: CoDoc) -> dict:
    f = db.get(CoFile, d.file_id)
    loc = db.get(Location, d.location_id) if d.location_id else None
    today = date.today()
    return {"id": d.id, "title": d.title, "category": d.category,
            "category_name": co.DOC_CATEGORIES.get(d.category, "Other"), "location_id": d.location_id or "",
            "location": loc.name if loc else "All locations", "version": d.version,
            "effective": d.effective.isoformat() if d.effective else "",
            "renewal": d.renewal.isoformat() if d.renewal else "", "notes": d.notes,
            "renewal_state": None if not d.renewal else "expired" if d.renewal < today
            else "soon" if (d.renewal - today).days <= co.renewal_window(d.category) else "ok",
            "file": {"id": f.id, "name": f.name, "size": f.size, "type": f.content_type,
                     "url": f"/api/corporate/files/{f.id}"} if f else None,
            "previous_file_id": d.previous_file_id, "by": d.created_by_name,
            "updated_at": d.updated_at.isoformat()}


@router.get("/docs")
def list_docs(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, brand_id, "library")
    return [_doc_out(db, d) for d in _docs(db, user, b.id)]


class DocIn(In):
    brand_id: str = ""
    title: str
    category: str = "other"
    location_id: str = ""
    version: str = ""
    effective: str = ""
    renewal: str = ""
    notes: str = ""
    file_id: str = ""


def _fill_doc(db: Session, user: User, d: CoDoc, body: DocIn) -> None:
    title = _text(body.title)
    _need(bool(title), "Give the document a title", 422)
    _need(body.category in co.DOC_CATEGORIES, "Choose a category", 422)
    if body.location_id:
        _need(body.location_id in co.location_ids(db, user, d.brand_id), "Choose a location", 422)
    d.title, d.category, d.location_id = title, body.category, body.location_id or None
    d.version, d.notes = _text(body.version, 40), str(body.notes or "")[:4000]
    d.effective, d.renewal = _day(body.effective, "effective date"), _day(body.renewal, "renewal date")
    if body.file_id and body.file_id != d.file_id:
        f = db.get(CoFile, body.file_id)
        _need(bool(f) and f.kind == "doc" and f.brand_id == d.brand_id and f.created_by == user.id,
              "Upload the file again", 422)
        if d.file_id:
            old = db.get(CoFile, d.previous_file_id) if d.previous_file_id else None
            if old:
                db.delete(old)  # only the last previous version is kept
            d.previous_file_id = d.file_id
        d.file_id = f.id
    _need(bool(d.file_id), "Choose a file", 422)
    d.updated_at = utcnow()


@router.post("/docs")
def add_doc(body: DocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _brand(db, user, body.brand_id, "library", "full")
    d = CoDoc(brand_id=b.id, title="", file_id="", created_by_name=user.name)
    _fill_doc(db, user, d, body)
    db.add(d)
    db.flush()
    audit(db, user, "create", "corporate_doc", d.id, f"{b.name}: document {d.title} added")
    db.commit()
    return _doc_out(db, d)


@router.put("/docs/{doc_id}")
def save_doc(doc_id: str, body: DocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(CoDoc, doc_id)
    _need(bool(d), "Document not found", 404)
    _brand(db, user, d.brand_id, "library", "full")
    _need(d.id in {x.id for x in _docs(db, user, d.brand_id)}, "Document not found", 404)
    _fill_doc(db, user, d, body)
    db.commit()
    return _doc_out(db, d)


@router.delete("/docs/{doc_id}")
def delete_doc(doc_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(CoDoc, doc_id)
    _need(bool(d), "Document not found", 404)
    _brand(db, user, d.brand_id, "library", "full")
    _need(d.id in {x.id for x in _docs(db, user, d.brand_id)}, "Document not found", 404)
    for fid in (d.file_id, d.previous_file_id):
        f = db.get(CoFile, fid) if fid else None
        if f:
            db.delete(f)
    audit(db, user, "delete", "corporate_doc", d.id, f"Document {d.title} deleted")
    db.delete(d)
    db.commit()
    return {"ok": True}
