"""Inspection (Phase 1 module 7). The rules are in app/inspection.py.

Locations: in-house inspections (no score), their surprise inspection results once submitted,
corrective actions, rankings as Corporate allows, reports. Corporate (admins) and Corporate
inspectors work by brand: /api/inspection/...?brand_id=..."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import inspection as ins
from .. import inspection_files as files
from .. import notices
from ..audit import audit
from ..checklist import clean_task
from ..checklist import new_id as ck_new_id
from ..db import get_db
from ..deps import admins_of_brand, current_user, is_admin
from ..inspection import (ACTION_STATUSES, ANSWERS, COLORS, LEVELS, NEEDS, PERIODS, PRIORITIES,
                          ROLE_NAMES, STATUSES, USES, VALUES, VIEWS, WHO, InError, nice)
from ..models import (Brand, CkChecklist, InAction, InAnswer, InFile, InInspection, InRanking,
                      InTemplate, InTemplateVersion, Location, MlManual, RepairItem, User, utcnow)
from ..notify import email_ready
from ..phase1 import is_on
from .manuals import manual_link

router = APIRouter(prefix="/api/inspection", tags=["inspection"])

IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PHOTOS = 6


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _fail(e: InError):
    raise HTTPException(422, str(e))


@dataclass
class Scope:
    brand_id: str
    location_id: str | None
    role: str  # admin | inspector | owner | manager | supervisor | staff


def _scope(db: Session, user: User, location_id: str = "", brand_id: str = "") -> Scope:
    """Corporate and its inspectors work by brand; everyone else by location."""
    if brand_id:
        role = ins.brand_role(db, user, brand_id)
        _need(bool(role), "Inspection is not on for this brand", 404)
        return Scope(brand_id, None, role)
    role = ins.role_at(db, user, location_id)
    _need(bool(role), "Inspection is not on at this location", 404)
    return Scope(db.get(Location, location_id).brand_id, location_id, role)


def _corp(s: Scope) -> None:
    _need(s.role == "admin", "Only Corporate can do this")


def _corp_team(s: Scope) -> None:
    _need(s.role in ("admin", "inspector"), "Only Corporate's inspection team can do this")


def _lead(s: Scope) -> None:
    _need(s.role in ("owner", "manager"), "Only the location's managers and owners can do this")


def _loc_name(db: Session, location_id: str | None) -> str:
    loc = db.get(Location, location_id) if location_id else None
    return loc.name if loc else ""


def _file_url(file_id: str | None) -> str | None:
    return f"/api/inspection/files/{file_id}" if file_id else None


def _norm_name(v: str) -> str:
    return re.sub(r"\s+", " ", (v or "").strip().lower())


def _device_at(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo:
        d = (d - (d.utcoffset() or timedelta(0))).replace(tzinfo=None)
    return d


def _my_lead_locations(db: Session, user: User, brand_id: str) -> list[str]:
    """An owner's (or manager's) locations of this brand where Inspection is on."""
    ids = ins.location_ids(db, user)
    return [i for i in ids if db.get(Location, i).brand_id == brand_id
            and ins.role_at(db, user, i, ids) in ("owner", "manager")]


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    brands = [{"id": b, "name": db.get(Brand, b).name} for b in ins.brand_ids(db, user)]
    locs = []
    ids = ins.location_ids(db, user)
    for i in ids:
        loc = db.get(Location, i)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "brand_name": db.get(Brand, loc.brand_id).name, "role": ins.role_at(db, user, i, ids)})
    locs.sort(key=lambda x: (x["brand_name"], x["name"]))
    return {"is_admin": ins.is_corp(user), "is_inspector": ins.is_inspector(user), "brands": brands,
            "locations": locs}


def _meta(db: Session, brand_id: str) -> dict:
    st = ins.settings(db, brand_id)
    return {"answers": ANSWERS, "values": VALUES, "levels": LEVELS, "needs": NEEDS,
            "priorities": PRIORITIES, "statuses": STATUSES, "action_statuses": ACTION_STATUSES,
            "uses": USES, "who": WHO, "views": VIEWS, "periods": PERIODS, "roles": ROLE_NAMES,
            "colors": list(COLORS), "areas": st.areas or [], "scoring": st.scoring,
            "ranking": st.ranking and st.scoring, "ranking_view": st.ranking_view,
            "bands": st.bands or [], "owners_add": st.owners_add, "draft_hours": st.draft_hours,
            "action_days": st.action_days, "email_ready": email_ready()}


def _can(db: Session, s: Scope, user: User) -> dict:
    st = ins.settings(db, s.brand_id)
    corp, lead = s.role == "admin", s.role in ("owner", "manager")
    return {"templates": s.role != "staff", "edit_templates": corp or (s.role == "owner" and st.owners_add),
            "corporate": corp, "surprise": s.role in ("admin", "inspector"), "plan": s.role in ("admin", "inspector"),
            "inspections": s.role != "staff", "actions": s.role != "inspector", "lead": lead,
            "reports": corp or lead,
            "ranking": corp and st.ranking and st.scoring,
            "rankings": (corp or lead) and st.ranking and st.scoring and (corp or st.ranking_view != "none"),
            "settings": corp}


def _month_status(db: Session, loc: Location, t: InTemplate, today: date) -> dict:
    st = ins.settings(db, loc.brand_id)
    first, last = ins.month_bounds(today)
    done = db.scalar(select(InInspection).where(
        InInspection.location_id == loc.id, InInspection.template_id == t.id,
        InInspection.kind == "inhouse", InInspection.status == "submitted",
        InInspection.follow_up_of.is_(None), InInspection.day >= first, InInspection.day <= last)
        .order_by(InInspection.submitted_at.desc()).limit(1))
    due = ins.due_date(st, today)
    return {"monthly": t.monthly, "due": due.isoformat(), "done_id": done.id if done else None,
            "done_day": _iso(done.day) if done else None, "late": bool(t.monthly and not done and today > due)}


@router.get("/home")
def home(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    can = _can(db, s, user)
    out = {"role": s.role, "role_name": ROLE_NAMES.get(s.role, s.role), "can": can,
           "brand": {"id": s.brand_id, "name": db.get(Brand, s.brand_id).name}, **_meta(db, s.brand_id)}
    unread = notices.notices_for(db, user, ins.MODULE, brand_id=s.brand_id if s.role == "admin" else None,
                                 location_id=s.location_id, unread_only=True)
    counts = {"alerts": len(unread)}
    my_actions = list(db.scalars(select(InAction).where(
        InAction.user_id == user.id, InAction.status == "open",
        *( [InAction.location_id == s.location_id] if s.location_id else [InAction.brand_id == s.brand_id]))))
    out["my_actions"] = [action_brief(db, a) for a in my_actions[:30]]
    drafts = list(db.scalars(select(InInspection).where(
        InInspection.started_by == user.id, InInspection.status == "draft",
        InInspection.brand_id == s.brand_id,
        *([InInspection.location_id == s.location_id] if s.location_id else []))
        .order_by(InInspection.started_at.desc())))
    out["drafts"] = [insp_brief(db, i) for i in drafts]
    if s.location_id:
        loc = db.get(Location, s.location_id)
        today = ins.loc_today(db, loc.id)
        out["location"] = {"id": loc.id, "name": loc.name, "city": loc.city}
        out["today"] = today.isoformat()
        out["checklist_on"] = is_on(db, loc.id, "checklist")
        tpls = _templates_for(db, s, user)
        out["inspect"] = [{**template_brief(db, t, s, user), "month": _month_status(db, loc, t, today)}
                          for t in tpls if ins.may_inspect(s.role, t, loc.id)]
        if ins.sees_all(s.role):
            out["due"] = [{"template_id": t.id, "name": t.name, "who": WHO.get(t.who, ""),
                           **_month_status(db, loc, t, today)}
                          for t in tpls if t.use == "inhouse" and t.monthly and t.status == "active"
                          and ins.applies_at(t, loc.id)]
            q = select(InAction).where(InAction.location_id == loc.id, InAction.status.in_(("open", "fixed")))
            acts = list(db.scalars(q))
            counts["actions"] = len(acts)
            counts["overdue"] = sum(1 for a in acts if a.status == "open" and a.due_date and a.due_date < today)
            counts["to_close"] = sum(1 for a in acts if a.status == "fixed")
            counts["unassigned"] = sum(1 for a in acts if a.status == "open" and not a.user_id)
            last = db.scalar(select(InInspection).where(
                InInspection.location_id == loc.id, InInspection.kind == "surprise",
                InInspection.status == "submitted").order_by(InInspection.submitted_at.desc()).limit(1))
            out["last_surprise"] = insp_brief(db, last) if last else None
            if last and last.score is not None:
                out["last_surprise"]["benchmark"] = ins.benchmark(db, last, _names_ok(db, s))
            out["plans"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.location_id == loc.id, InInspection.plan_required.is_(True),
                InInspection.plan.is_(None), InInspection.status == "submitted"))]
            out["recent"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.location_id == loc.id, InInspection.status == "submitted")
                .order_by(InInspection.submitted_at.desc()).limit(6))]
        elif s.role == "supervisor":
            out["recent"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.location_id == loc.id, InInspection.started_by == user.id,
                InInspection.status == "submitted").order_by(InInspection.submitted_at.desc()).limit(6))]
    else:
        out["today"] = ins.brand_today(db, s.brand_id).isoformat()
        locs = ins.brand_locations(db, s.brand_id)
        out["locations"] = [{"id": loc.id, "name": loc.name, "city": loc.city} for loc in locs]
        planned = db.scalars(select(InInspection).where(
            InInspection.brand_id == s.brand_id, InInspection.kind == "surprise",
            InInspection.status == "planned").order_by(InInspection.planned_at))
        out["planned"] = [insp_brief(db, i) for i in planned
                          if s.role == "admin" or not i.inspector_id or i.inspector_id == user.id]
        out["inspectors"] = [{"id": u.id, "name": u.name} for u in _corp_people(db, s.brand_id)]
        out["surprise_templates"] = [template_brief(db, t, s, user) for t in _templates_for(db, s, user)
                                     if t.use == "surprise" and t.status == "active" and not t.owner_id]
        if s.role == "admin":
            out["in_progress"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.brand_id == s.brand_id, InInspection.status == "draft")
                .order_by(InInspection.started_at.desc()).limit(30))]
            out["recent"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.brand_id == s.brand_id, InInspection.status == "submitted")
                .order_by(InInspection.submitted_at.desc()).limit(8))]
            out["side"] = _side_by_side(db, s.brand_id, [loc.id for loc in locs])
            counts["plans"] = len(list(db.scalars(select(InInspection.id).where(
                InInspection.brand_id == s.brand_id, InInspection.plan_required.is_(True),
                InInspection.status == "submitted", InInspection.plan.is_not(None),
                InInspection.submitted_at >= utcnow() - timedelta(days=90)))))
        else:
            out["recent"] = [insp_brief(db, i) for i in db.scalars(select(InInspection).where(
                InInspection.brand_id == s.brand_id, InInspection.kind == "surprise",
                InInspection.started_by == user.id, InInspection.status == "submitted")
                .order_by(InInspection.submitted_at.desc()).limit(8))]
    out["counts"] = counts
    db.commit()
    return out


def _corp_people(db: Session, brand_id: str) -> list[User]:
    """Who can do a surprise inspection: the brand's Corporate inspectors and the admins."""
    admins = admins_of_brand(db, brand_id)
    return ins.inspectors_of(db, brand_id) + admins


def _names_ok(db: Session, s: Scope) -> bool:
    """Whether the benchmark may name the best location: Corporate always; a location when it
    may see other locations' names in the ranking."""
    if s.role in ("admin", "inspector"):
        return True
    st = ins.settings(db, s.brand_id)
    return st.ranking and st.ranking_view in ("full", "top")


# ----------------------------------------------------------------------------- templates

def _templates_for(db: Session, s: Scope, user: User) -> list[InTemplate]:
    ins.settings(db, s.brand_id)  # the ready-made templates, the first time
    rows = db.scalars(select(InTemplate).where(InTemplate.brand_id == s.brand_id)
                      .order_by(InTemplate.status, InTemplate.created_at))
    return [t for t in rows if _template_visible(db, s, t, user)]


def _template_visible(db: Session, s: Scope, t: InTemplate, user: User) -> bool:
    if t.brand_id != s.brand_id:
        return False
    if s.role == "admin":
        return True
    if s.role == "inspector":
        return t.use == "surprise" and t.status == "active" and not t.owner_id
    if s.role == "owner" and t.owner_id == user.id:
        return True
    if t.status != "active":
        return False
    if s.role == "owner":
        return not t.owner_id or ins.applies_at(t, s.location_id)
    if s.role == "manager":
        return t.use in ("inhouse", "surprise") and ins.applies_at(t, s.location_id)
    if s.role == "supervisor":
        return ins.may_inspect(s.role, t, s.location_id)
    return False


def _may_edit_template(db: Session, s: Scope, t: InTemplate, user: User) -> bool:
    if s.role == "admin":
        return True
    return s.role == "owner" and t.owner_id == user.id and ins.settings(db, s.brand_id).owners_add


def _may_copy(db: Session, s: Scope, t: InTemplate, user: User) -> bool:
    if s.role == "admin":
        return True
    return s.role == "owner" and ins.settings(db, s.brand_id).owners_add and (not t.locked or t.owner_id == user.id)


def template_brief(db: Session, t: InTemplate, s: Scope, user: User) -> dict:
    owner = db.get(User, t.owner_id) if t.owner_id else None
    return {"id": t.id, "name": t.name, "about": t.about, "use": t.use, "use_name": USES.get(t.use, ""),
            "who": t.who, "who_name": WHO.get(t.who, ""), "monthly": t.monthly, "locked": t.locked,
            "photo_on_fail": t.photo_on_fail, "critical_rule": t.critical_rule, "cap_pct": t.cap_pct,
            "status": t.status, "version": t.version, "builtin": t.builtin,
            "owner": ins.who_name(owner) if owner else None, "location_ids": t.location_ids or [],
            "locations": [_loc_name(db, i) for i in t.location_ids or []],
            "points": ins.point_count(t.content), "areas": [a["name"] for a in t.content.get("areas", [])],
            "critical": sum(1 for a in t.content.get("areas", []) for p in a["points"] if p.get("critical")),
            "updated_at": _iso(t.updated_at), "updated_by_name": t.updated_by_name,
            "can": {"edit": _may_edit_template(db, s, t, user), "copy": _may_copy(db, s, t, user),
                    "inspect": bool(s.location_id) and ins.may_inspect(s.role, t, s.location_id),
                    "plan": s.role in ("admin", "inspector") and t.use == "surprise" and t.status == "active"
                    and not t.owner_id}}


def _content_out(db: Session, content: dict) -> dict:
    out = {"areas": []}
    for a in content.get("areas", []):
        pts = []
        for p in a.get("points", []):
            q = dict(p)
            q["good_photo_url"] = _file_url(p.get("good_photo_id"))
            if p.get("manual_id"):
                m = db.get(MlManual, p["manual_id"])
                q["manual_title"] = m.title if m else "(manual removed)"
            pts.append(q)
        out["areas"].append({**a, "points": pts})
    return out


def _template(db: Session, user: User, tid: str, location_id: str, brand_id: str) -> tuple[InTemplate, Scope]:
    s = _scope(db, user, location_id, brand_id)
    t = db.get(InTemplate, tid)
    _need(bool(t) and _template_visible(db, s, t, user), "Template not found", 404)
    return t, s


@router.get("/templates")
def list_templates(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role != "staff", "Staff have no access to inspections")
    out = [template_brief(db, t, s, user) for t in _templates_for(db, s, user)]
    db.commit()
    return out


@router.get("/templates/{tid}")
def get_template(tid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, brand_id)
    out = template_brief(db, t, s, user)
    out["content"] = _content_out(db, t.content)
    out["copied_from"] = t.copied_from
    if s.location_id:
        out["can"]["checklist"] = (s.role in ("owner", "manager") and t.use == "inhouse"
                                   and is_on(db, s.location_id, "checklist"))
    return out


class TemplateIn(In):
    name: str = Field(..., min_length=1, max_length=160)
    about: str = Field("", max_length=500)
    use: str = "reference"
    who: str = "either"
    monthly: bool = False
    photo_on_fail: bool = False
    critical_rule: str = "cap"
    cap_pct: int = Field(79, ge=0, le=100)
    locked: bool = False
    location_ids: list[str] = []
    content: dict = {}


def _owner_locations(db: Session, s: Scope, user: User, ids: list[str]) -> list[str]:
    mine = [i for i in _my_lead_locations(db, user, s.brand_id)
            if ins.role_at(db, user, i) == "owner"]
    ids = [i for i in dict.fromkeys(ids or []) if i]
    if not ids:
        return [s.location_id]
    _need(set(ids) <= set(mine), "Choose your own locations only", 422)
    return ids


def _good_photos(db: Session, s: Scope, user: User, content: dict, before: dict | None) -> None:
    """Example photos of what good looks like: uploaded by this person, or already on the
    template."""
    had = {p.get("good_photo_id") for p in ins.points_of(before or {}).values()}
    for p in ins.points_of(content).values():
        fid = p.get("good_photo_id")
        if not fid or fid in had:
            continue
        f = db.get(InFile, fid)
        if not f or f.brand_id != s.brand_id or f.kind != "good" or (not f.used and f.created_by != user.id):
            raise HTTPException(422, "Add the example photo again")
        f.used = True


def _apply_template(db: Session, s: Scope, user: User, t: InTemplate, body: TemplateIn,
                    before: dict | None) -> None:
    owner = s.role != "admin"
    use = "inhouse" if owner else body.use
    _need(use in USES, "Choose how the template is used", 422)
    _need(body.who in WHO, "Choose who may do it", 422)
    _need(body.critical_rule in ("cap", "fail"), "Choose the critical point rule", 422)
    try:
        content = ins.clean_content(body.content, use=use)
    except InError as e:
        _fail(e)
    # Only Corporate locks, and only critical points (SOP 7.5)
    locked_before = {k for k, p in ins.points_of(before or {}).items() if p.get("locked")}
    for a in content["areas"]:
        for p in a["points"]:
            if owner:
                p["locked"] = p["id"] in locked_before
            else:
                p["locked"] = bool(p["locked"] and p["critical"])
    if owner:
        problems = ins.locked_problems(before or {}, content)
        _need(not problems, problems[0] if problems else "", 422)
    for p in ins.points_of(content).values():
        if p.get("manual_id") and not db.get(MlManual, p["manual_id"]):
            raise HTTPException(422, "A linked manual was not found")
    _good_photos(db, s, user, content, before)
    t.name, t.about, t.use, t.who = body.name, body.about, use, body.who
    t.monthly = bool(body.monthly) and use == "inhouse"
    t.photo_on_fail, t.critical_rule, t.cap_pct = body.photo_on_fail, body.critical_rule, body.cap_pct
    t.locked = bool(body.locked) and not owner
    if owner:
        t.location_ids = _owner_locations(db, s, user, body.location_ids)
    else:
        valid = {loc.id for loc in db.scalars(select(Location).where(Location.brand_id == s.brand_id))}
        ids = [i for i in dict.fromkeys(body.location_ids or []) if i]
        _need(set(ids) <= valid, "Choose locations of this brand", 422)
        t.location_ids = ids
    t.content = content


def _new_version(db: Session, t: InTemplate, user: User, content_before: dict | None, rules_before: dict | None) -> None:
    changes = ins.describe_changes(content_before, t.content, rules_before, ins.rules_of(t))
    db.add(InTemplateVersion(template_id=t.id, number=t.version, name=t.name, rules=ins.rules_of(t),
                             content=t.content, changes=changes, by_name=ins.who_name(user)))


@router.post("/templates")
def add_template(body: TemplateIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    st = ins.settings(db, s.brand_id)
    _need(s.role == "admin" or (s.role == "owner" and st.owners_add),
          "Only Corporate adds templates" + ("" if s.role != "owner" else ", unless it allows owners to"))
    t = InTemplate(brand_id=s.brand_id, owner_id=user.id if s.role == "owner" else None, version=1,
                   created_by_name=ins.who_name(user), updated_by_name=ins.who_name(user))
    _apply_template(db, s, user, t, body, None)
    db.add(t)
    db.flush()
    _new_version(db, t, user, None, None)
    audit(db, user, "create", "inspection_template", t.id, f"Inspection template {t.name} ({USES[t.use]})",
          location_id=s.location_id)
    db.commit()
    return get_template(t.id, location_id, brand_id, user, db)


@router.put("/templates/{tid}")
def edit_template(tid: str, body: TemplateIn, location_id: str = "", brand_id: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every change is a new version; past inspections keep the version they used (SOP 7.6)."""
    t, s = _template(db, user, tid, location_id, brand_id)
    _need(_may_edit_template(db, s, t, user), "You cannot change this template")
    before, rules_before = t.content, ins.rules_of(t)
    snapshot = (t.name, t.about, t.locked, list(t.location_ids or []))
    _apply_template(db, s, user, t, body, before)
    if t.content == before and ins.rules_of(t) == rules_before and snapshot == (t.name, t.about, t.locked, t.location_ids):
        return get_template(t.id, location_id, brand_id, user, db)
    t.version += 1
    t.updated_at, t.updated_by_name = utcnow(), ins.who_name(user)
    _new_version(db, t, user, before, rules_before)
    audit(db, user, "update", "inspection_template", t.id, f"Inspection template {t.name}: version {t.version}",
          location_id=s.location_id)
    db.commit()
    return get_template(t.id, location_id, brand_id, user, db)


class CopyIn(In):
    name: str = Field("", max_length=160)
    location_ids: list[str] = []


@router.post("/templates/{tid}/copy")
def copy_template(tid: str, body: CopyIn, location_id: str = "", brand_id: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Copy and edit (SOP 7.2). An owner's copy is an in-house template for their locations:
    answers other than Pass, Needs attention or Fail become those, and locked points stay
    locked."""
    t, s = _template(db, user, tid, location_id, brand_id)
    _need(_may_copy(db, s, t, user), "This template is locked by Corporate" if t.locked else "You cannot copy templates")
    owner = s.role != "admin"
    content = {"areas": [{**a, "points": [dict(p) for p in a["points"]]} for a in t.content.get("areas", [])]}
    changed = 0
    if owner:
        for a in content["areas"]:
            for p in a["points"]:
                if p.get("answer") != "pnf":
                    p.update(answer="pnf", min=None, max=None, unit="")
                    changed += 1
    c = InTemplate(brand_id=s.brand_id, owner_id=user.id if owner else None,
                   name=(body.name or f"{t.name} (copy)")[:160], about=t.about,
                   use="inhouse" if owner else t.use,
                   who=t.who, monthly=False, photo_on_fail=t.photo_on_fail, critical_rule=t.critical_rule,
                   cap_pct=t.cap_pct, locked=False, content=content, version=1, copied_from=t.id,
                   location_ids=_owner_locations(db, s, user, body.location_ids) if owner else list(t.location_ids or []),
                   created_by_name=ins.who_name(user), updated_by_name=ins.who_name(user))
    db.add(c)
    db.flush()
    db.add(InTemplateVersion(template_id=c.id, number=1, name=c.name, rules=ins.rules_of(c), content=c.content,
                             changes=[f"Copied from {t.name} (version {t.version})"], by_name=ins.who_name(user)))
    audit(db, user, "create", "inspection_template", c.id, f"Inspection template {c.name}, copied from {t.name}",
          location_id=s.location_id)
    db.commit()
    out = get_template(c.id, location_id, brand_id, user, db)
    out["changed_answers"] = changed
    return out


class ArchiveIn(In):
    archived: bool = True


@router.post("/templates/{tid}/archive")
def archive_template(tid: str, body: ArchiveIn, location_id: str = "", brand_id: str = "",
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, brand_id)
    _need(_may_edit_template(db, s, t, user), "You cannot change this template")
    t.status = "archived" if body.archived else "active"
    t.updated_at, t.updated_by_name = utcnow(), ins.who_name(user)
    audit(db, user, "update", "inspection_template", t.id,
          f"Inspection template {t.name} {'put away' if body.archived else 'brought back'}", location_id=s.location_id)
    db.commit()
    return get_template(t.id, location_id, brand_id, user, db)


@router.get("/templates/{tid}/versions")
def template_versions(tid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, brand_id)
    rows = db.scalars(select(InTemplateVersion).where(InTemplateVersion.template_id == t.id)
                      .order_by(InTemplateVersion.number.desc()))
    return [{"number": v.number, "name": v.name, "at": _iso(v.at), "by": v.by_name, "changes": v.changes or [],
             "points": ins.point_count(v.content)} for v in rows]


@router.get("/templates/{tid}/versions/{number}")
def template_version(tid: str, number: int, location_id: str = "", brand_id: str = "",
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, brand_id)
    v = db.scalar(select(InTemplateVersion).where(InTemplateVersion.template_id == t.id,
                                                  InTemplateVersion.number == number))
    _need(bool(v), "Version not found", 404)
    return {"number": v.number, "name": v.name, "at": _iso(v.at), "by": v.by_name, "changes": v.changes or [],
            "rules": v.rules, "content": _content_out(db, v.content)}


def _download(data: bytes, name: str, ctype: str) -> Response:
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "", name).strip() or "file"
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "no-store"})


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/templates/{tid}/export")
def export_template(tid: str, format: str = "xlsx", location_id: str = "", brand_id: str = "",
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, brand_id)
    base = re.sub(r"\s+", "-", t.name.lower())[:60]
    if format == "csv":
        return _download(files.template_csv(t.content), f"{base}.csv", "text/csv; charset=utf-8")
    if format == "pdf":
        sub = f"{USES[t.use]} - version {t.version}" + (f" - {WHO[t.who]}" if t.use == "inhouse" else "")
        return _download(files.pdf_template(t.name, sub, t.content, t.use == "surprise"), f"{base}.pdf",
                         "application/pdf")
    return _download(files.template_xlsx(t.name, t.content), f"{base}.xlsx", XLSX)


@router.get("/blank")
def blank(format: str = "xlsx", location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    _scope(db, user, location_id, brand_id)
    if format == "csv":
        return _download(files.blank_csv(), "inspection-template.csv", "text/csv; charset=utf-8")
    if format == "pdf":
        return _download(files.blank_pdf(), "inspection-template.pdf", "application/pdf")
    return _download(files.blank_xlsx(), "inspection-template.xlsx", XLSX)


@router.post("/templates/import")
async def import_template(request: Request, name: str = "", location_id: str = "", brand_id: str = "",
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Excel, CSV or PDF: the preview with the rows that have a problem (SOP 7.3). Nothing is saved
    until the person checks it and saves."""
    s = await run_in_threadpool(_scope, db, user, location_id, brand_id)
    st = await run_in_threadpool(ins.settings, db, s.brand_id)
    _need(s.role == "admin" or (s.role == "owner" and st.owners_add), "You cannot add templates")
    data = await request.body()
    try:
        out = await run_in_threadpool(files.read_import, name, data)
    except InError as e:
        raise HTTPException(422, str(e)) from None
    return out


@router.get("/manuals")
def manuals(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Manuals a point can link to (SOP 17.7): the brand's live manuals."""
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner"), "Not for your role")
    rows = db.scalars(select(MlManual).where(MlManual.brand_id == s.brand_id, MlManual.status == "live")
                      .order_by(MlManual.title))
    return [{"id": m.id, "title": m.title} for m in rows
            if s.role == "admin" or m.all_locations or s.location_id in (m.location_ids or [])]


class ToChecklistIn(In):
    checklist_id: str


def _add_to_checklist(db: Session, user: User, location_id: str, checklist_id: str, text: str,
                      instructions: str) -> CkChecklist:
    """Adds a task to a checklist of the location, in a section "From inspections". The manager
    publishes it in the Checklist module (SOP 10.5 and 17.8)."""
    _need(is_on(db, location_id, "checklist"), "The Checklist module is not on at this location", 422)
    c = db.get(CkChecklist, checklist_id)
    _need(bool(c) and c.location_id == location_id and c.status != "archived", "Checklist not found", 404)
    draft = dict(c.draft or {})
    sections = [dict(x, tasks=list(x.get("tasks") or [])) for x in draft.get("sections") or []]
    ids = {t["id"] for x in sections for t in x["tasks"]}
    sec = next((x for x in sections if x.get("name") == "From inspections"), None)
    if not sec:
        sec = {"id": ck_new_id(), "name": "From inspections", "tasks": []}
        sections.append(sec)
    if any(t.get("text") == text[:300] for t in sec["tasks"]):
        raise HTTPException(409, "This is already a task on that checklist")
    sec["tasks"].append(clean_task({"text": text, "instructions": instructions}, None, admin=False, ids=ids))
    draft["sections"] = sections
    c.draft = draft
    c.updated_at, c.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "checklist", c.id, f"{c.name}: task added from Inspection: {text[:120]}",
          location_id=location_id)
    return c


@router.get("/checklists")
def checklists(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id)
    _lead(s)
    if not is_on(db, location_id, "checklist"):
        return []
    return [{"id": c.id, "name": c.name, "status": c.status} for c in db.scalars(
        select(CkChecklist).where(CkChecklist.location_id == location_id, CkChecklist.status != "archived")
        .order_by(CkChecklist.name))]


@router.post("/templates/{tid}/checklist")
def template_to_checklist(tid: str, body: ToChecklistIn, location_id: str, user: User = Depends(current_user),
                          db: Session = Depends(get_db)):
    t, s = _template(db, user, tid, location_id, "")
    _lead(s)
    _need(t.use == "inhouse", "Only an in-house inspection can be a checklist task", 422)
    c = _add_to_checklist(db, user, location_id, body.checklist_id, f"Do the in-house inspection: {t.name}",
                          f"Open Inspection, choose {t.name} and start it. Answer every point, then submit.")
    db.commit()
    return {"checklist": {"id": c.id, "name": c.name}}


# ----------------------------------------------------------------------------- inspections

def _insp_visible(s: Scope, i: InInspection, user: User) -> bool:
    """A location never sees a planned surprise inspection (SOP 11.8); its result once
    submitted. Supervisors see their own inspections."""
    if i.brand_id != s.brand_id:
        return False
    if s.role == "admin":
        return True
    if s.role == "inspector":
        return i.kind == "surprise"
    if i.location_id != s.location_id:
        return False
    if i.kind == "surprise":
        return s.role in ("owner", "manager") and i.status == "submitted"
    if s.role in ("owner", "manager"):
        return i.status != "planned"
    return s.role == "supervisor" and i.started_by == user.id


def insp_brief(db: Session, i: InInspection) -> dict:
    return {"id": i.id, "number": i.number, "kind": i.kind, "status": i.status,
            "status_name": STATUSES.get(i.status, i.status), "name": i.name, "template_id": i.template_id,
            "version": i.template_version, "location_id": i.location_id, "location": _loc_name(db, i.location_id),
            "day": _iso(i.day), "started_at": _iso(i.started_at), "started_by_name": i.started_by_name,
            "submitted_at": _iso(i.submitted_at), "submitted_by_name": i.submitted_by_name,
            "expires_at": _iso(i.expires_at), "planned_at": _iso(i.planned_at),
            "inspector_id": i.inspector_id, "inspector_name": i.inspector_name, "counts": i.counts or {},
            "score": i.score, "band": i.band, "band_color": i.band_color, "failed": i.failed,
            "follow_up_of": i.follow_up_of, "plan_required": i.plan_required, "has_plan": bool(i.plan),
            "corrections": len(i.corrections or [])}


def _answers(db: Session, inspection_id: str) -> dict[str, InAnswer]:
    return {a.point_id: a for a in db.scalars(select(InAnswer).where(InAnswer.inspection_id == inspection_id))}


def _answer_dicts(rows: dict[str, InAnswer]) -> dict[str, dict]:
    return {k: {"value": a.value, "comment": a.comment, "photos": a.photos or []} for k, a in rows.items()}


def _photo_out(f: InFile | None) -> dict | None:
    if not f:
        return None
    return {"id": f.id, "url": _file_url(f.id), "at": _iso(f.created_at), "device_at": _iso(f.device_at),
            "by": f.created_by_name}


def _can_insp(db: Session, s: Scope, i: InInspection, user: User) -> dict:
    mine = i.started_by == user.id
    draft = i.status == "draft"
    sub = i.status == "submitted"
    lead = s.role in ("owner", "manager")
    t = db.get(InTemplate, i.template_id)
    if i.kind == "inhouse":
        follow = bool(s.location_id) and t is not None and ins.may_inspect(s.role, t, s.location_id)
    else:
        follow = s.role in ("admin", "inspector")
    actions = sub and (s.role == "admin" or lead)
    return {"answer": draft and mine, "submit": draft and mine,
            "start": i.status == "planned" and s.role in ("admin", "inspector"),
            "cancel": (i.status == "planned" and s.role in ("admin", "inspector"))
            or (draft and (mine or (i.kind == "surprise" and s.role == "admin") or (i.kind == "inhouse" and lead))),
            "correct": sub and (s.role == "admin" or (i.kind == "inhouse" and lead)),
            "require_plan": sub and i.kind == "surprise" and s.role == "admin",
            "write_plan": sub and i.plan_required and lead,
            "follow_up": sub and follow and any((v or 0) for k, v in (i.counts or {}).items() if k in ("fail", "attention")),
            "actions": actions, "pdf": sub or draft}


def insp_out(db: Session, i: InInspection, s: Scope, user: User) -> dict:
    out = insp_brief(db, i)
    rows = _answers(db, i.id)
    can = _can_insp(db, s, i, user)
    photo_ids = [p for a in rows.values() for p in a.photos or []]
    photos = {f.id: f for f in db.scalars(select(InFile).where(InFile.id.in_(photo_ids)))} if photo_ids else {}
    acts = {a.point_id: a for a in db.scalars(select(InAction).where(InAction.inspection_id == i.id))}
    rules = i.rules or {}
    show_actions = s.role in ("admin", "owner", "manager")
    links: dict[str, dict | None] = {}
    areas = []
    for a in i.content.get("areas", []):
        pts = []
        for p in a.get("points", []):
            ans = rows.get(p["id"])
            v = ans.value if ans else ""
            q = {k: p.get(k) for k in ("id", "text", "answer", "critical", "photo", "comment", "good",
                                        "points", "weight", "min", "max", "unit")}
            q["good_photo_url"] = _file_url(p.get("good_photo_id"))
            q["value"], q["level"] = v, ins.level_of(p, v)
            q["value_text"] = ins.value_text(p, v)
            q["note"] = ans.comment if ans else ""
            q["photos"] = [x for x in (_photo_out(photos.get(f)) for f in (ans.photos if ans else [])) if x]
            q["answered_at"], q["by_name"] = (_iso(ans.answered_at), ans.by_name) if ans and v else (None, "")
            q["device_at"] = _iso(ans.device_at) if ans else None
            q["missing"] = ins.missing(p, v, ans.comment if ans else "", ans.photos if ans else [],
                                       rules.get("photo_on_fail", False))
            if p.get("manual_id") and s.location_id:
                if p["manual_id"] not in links:
                    links[p["manual_id"]] = manual_link(db, user, s.location_id, p["manual_id"])
                q["manual"] = links[p["manual_id"]]
            elif p.get("manual_id"):
                m = db.get(MlManual, p["manual_id"])
                q["manual"] = {"id": m.id, "title": m.title, "link": None} if m else None
            act = acts.get(p["id"])
            q["action"] = action_brief(db, act) if act and show_actions else None
            pts.append(q)
        areas.append({"id": a["id"], "name": a["name"], "weight": a.get("weight", 1),
                      "score": (i.area_scores or {}).get(a["id"]), "points": pts})
    out.update(areas=areas, notes=i.notes, summary=i.summary, corrections=i.corrections or [],
               plan=i.plan, raw_score=i.raw_score, confirm_name=i.confirm_name, rules=rules,
               scored=i.kind == "surprise" and bool(rules.get("scoring")),
               planned_by_name=i.planned_by_name, can=can, user_name=user.name)
    if i.score is not None:
        out["benchmark"] = ins.benchmark(db, i, _names_ok(db, s))
    if i.follow_up_of:
        src = db.get(InInspection, i.follow_up_of)
        out["follow_up_of_number"] = src.number if src else ""
    out["follow_ups"] = [{"id": f.id, "number": f.number, "status": f.status} for f in db.scalars(
        select(InInspection).where(InInspection.follow_up_of == i.id, InInspection.status != "cancelled"))
        if _insp_visible(s, f, user)]
    if can["actions"]:
        out["people"] = _people(db, i.location_id)
    return out


def _people(db: Session, location_id: str) -> list[dict]:
    return [{"id": u.id, "name": u.name, "role": u.role} for u in
            ins.people_at(db, location_id, ("owner", "manager", "supervisor", "staff"))]


def _insp(db: Session, user: User, iid: str, location_id: str, brand_id: str) -> tuple[InInspection, Scope]:
    s = _scope(db, user, location_id, brand_id)
    i = db.get(InInspection, iid)
    _need(bool(i) and _insp_visible(s, i, user), "Inspection not found", 404)
    return i, s


def _filtered(db: Session, s: Scope, user: User, kind: str, status: str, template_id: str, loc: str,
              date_from: date | None, date_to: date | None, limit: int = 300) -> list[InInspection]:
    q = select(InInspection).where(InInspection.brand_id == s.brand_id)
    if s.location_id:
        q = q.where(InInspection.location_id == s.location_id)
    elif loc:
        q = q.where(InInspection.location_id == loc)
    if kind in ("inhouse", "surprise"):
        q = q.where(InInspection.kind == kind)
    if status in STATUSES:
        q = q.where(InInspection.status == status)
    elif status == "open":
        q = q.where(InInspection.status.in_(("planned", "draft")))
    if template_id:
        q = q.where(InInspection.template_id == template_id)
    if date_from:
        q = q.where(InInspection.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        q = q.where(InInspection.created_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
    rows = db.scalars(q.order_by(InInspection.created_at.desc()).limit(limit * 3))
    return [i for i in rows if _insp_visible(s, i, user)][:limit]


@router.get("/inspections")
def list_inspections(location_id: str = "", brand_id: str = "", kind: str = "", status: str = "",
                     template_id: str = "", loc: str = "", date_from: date | None = None,
                     date_to: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role != "staff", "Staff have no access to inspections")
    return [insp_brief(db, i) for i in _filtered(db, s, user, kind, status, template_id, loc, date_from, date_to)]


@router.get("/inspections/export")
def export_inspections(format: str = "xlsx", location_id: str = "", brand_id: str = "", kind: str = "",
                       status: str = "", template_id: str = "", loc: str = "", date_from: date | None = None,
                       date_to: date | None = None, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role != "staff", "Staff have no access to inspections")
    rows = []
    for i in _filtered(db, s, user, kind, status, template_id, loc, date_from, date_to, 2000):
        c = i.counts or {}
        rows.append([i.number, _loc_name(db, i.location_id), "Surprise" if i.kind == "surprise" else "In-house",
                     i.name, i.template_version, STATUSES.get(i.status, i.status), _iso(i.day) or "",
                     i.started_by_name, c.get("ok", ""), c.get("attention", ""), c.get("fail", ""), c.get("na", ""),
                     "" if i.score is None else i.score, i.band, "Yes" if i.failed else "",
                     "Yes" if i.follow_up_of else "", len(i.corrections or [])])
    head = ["Number", "Location", "Type", "Template", "Version", "Status", "Date", "Inspector", "Pass",
            "Needs attention", "Fail", "Not applicable", "Score %", "Band", "Failed on a critical point",
            "Follow-up", "Corrections"]
    if format == "csv":
        return _download(files.to_csv(head, rows), "inspections.csv", "text/csv; charset=utf-8")
    return _download(files.to_xlsx([("Inspections", head, rows)]), "inspections.xlsx", XLSX)


class StartIn(In):
    template_id: str = ""
    follow_up_of: str = ""
    location_id: str = ""          # Corporate: the location of a surprise inspection
    planned_at: str = ""           # Corporate: the planned date and time (location's time)
    inspector_id: str = ""
    now: bool = True               # Corporate: start now, or plan it


def _start(db: Session, i: InInspection, user: User) -> None:
    st = ins.settings(db, i.brand_id)
    now = utcnow()
    i.status, i.started_at, i.started_by, i.started_by_name = "draft", now, user.id, ins.who_name(user)
    i.expires_at = now + timedelta(hours=max(1, st.draft_hours or 24))
    i.rules = {**(i.rules or {}), "scoring": bool(st.scoring), "bands": st.bands or []}
    i.updated_at = now


def _follow_content(db: Session, src: InInspection) -> dict:
    rows = _answers(db, src.id)
    areas = []
    for a in src.content.get("areas", []):
        pts = [p for p in a["points"] if ins.level_of(p, rows[p["id"]].value if p["id"] in rows else "")
               in ("fail", "attention")]
        if pts:
            areas.append({**a, "points": pts})
    return {"areas": areas}


@router.post("/inspections")
def start_inspection(body: StartIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """In-house: an allowed manager or supervisor at their own location (SOP 8). Surprise:
    Corporate's team chooses the location, the template and the time, with no notice to the
    location (SOP 11). A follow-up covers just the points that failed or needed attention."""
    s = _scope(db, user, location_id, brand_id)
    src = None
    if body.follow_up_of:
        src = db.get(InInspection, body.follow_up_of)
        _need(bool(src) and _insp_visible(s, src, user) and src.status == "submitted", "Inspection not found", 404)
    t = db.get(InTemplate, src.template_id if src else body.template_id)
    _need(bool(t) and t.brand_id == s.brand_id, "Choose a template", 422)
    if s.location_id:
        loc_id = s.location_id
        _need(not src or src.kind == "inhouse", "Only Corporate does surprise inspections")
        _need(ins.may_inspect(s.role, t, loc_id),
              "You are not allowed to do this inspection here. Ask Corporate")
        kind = "inhouse"
    else:
        _corp_team(s)
        kind = "surprise"
        loc_id = src.location_id if src else body.location_id
        _need(loc_id in {loc.id for loc in ins.brand_locations(db, s.brand_id)}, "Choose a location", 422)
        _need(src is not None or (t.use == "surprise" and t.status == "active" and not t.owner_id),
              "Choose a surprise inspection template", 422)
        _need(not src or src.kind == "surprise", "Choose a surprise inspection", 422)
    existing = db.scalar(select(InInspection).where(
        InInspection.started_by == user.id, InInspection.status == "draft", InInspection.location_id == loc_id,
        InInspection.template_id == t.id, InInspection.kind == kind,
        (InInspection.follow_up_of == src.id) if src else InInspection.follow_up_of.is_(None)).limit(1))
    if existing and (s.location_id or body.now):
        return insp_out(db, existing, s, user)
    content = _follow_content(db, src) if src else t.content
    _need(bool(content.get("areas")), "Nothing failed or needed attention", 422)
    i = InInspection(brand_id=s.brand_id, location_id=loc_id, kind=kind, template_id=t.id,
                     template_version=src.template_version if src else t.version,
                     name=(src.name if src else t.name)[:160] if not src else f"Follow-up: {src.name}"[:160],
                     rules=dict(src.rules or {}) if src else ins.rules_of(t), content=content,
                     follow_up_of=src.id if src else None, number=ins.next_number(db, s.brand_id))
    i.counts = ins.compute(content, {}, i.rules or {}, False, [])["counts"]
    if kind == "surprise" and not body.now:
        try:
            i.planned_at = datetime.fromisoformat(body.planned_at)
        except ValueError:
            raise HTTPException(422, "Choose the date and time of the visit") from None
        who = db.get(User, body.inspector_id) if body.inspector_id else None
        if who:
            _need(who.id in {u.id for u in _corp_people(db, s.brand_id)}, "Choose an inspector", 422)
        i.inspector_id, i.inspector_name = (who.id, ins.who_name(who)) if who else (None, "")
        i.status, i.planned_by_name = "planned", ins.who_name(user)
        db.add(i)
        db.flush()
        if who and who.id != user.id:
            ins.tell(db, s.brand_id, None, [who], "planned",
                     f"Surprise inspection {i.number} planned for you: {_loc_name(db, loc_id)}, {t.name}, "
                     f"{i.planned_at:%a %b} {i.planned_at.day} at {i.planned_at:%H:%M}.",
                     ins.link_brand(s.brand_id, "inspection", i.id), key=f"in-planned:{i.id}", email=True)
        audit(db, user, "create", "inspection", i.id, f"Surprise inspection {i.number} planned", location_id=None)
    else:
        db.add(i)
        _start(db, i, user)
        db.flush()
        audit(db, user, "create", "inspection", i.id, f"{'Surprise' if kind == 'surprise' else 'In-house'} "
              f"inspection {i.number} started ({i.name})", location_id=loc_id if kind == "inhouse" else None)
    db.commit()
    return insp_out(db, i, s, user)


@router.get("/inspections/{iid}")
def get_inspection(iid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    i, s = _insp(db, user, iid, location_id, brand_id)
    if i.status == "draft" and i.expires_at and i.expires_at < utcnow():
        ins.sweep(db)
        db.refresh(i)
    return insp_out(db, i, s, user)


@router.post("/inspections/{iid}/start")
def start_planned(iid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    i, s = _insp(db, user, iid, "", brand_id)
    _corp_team(s)
    _need(i.status == "planned", "This inspection is not waiting to start", 409)
    _start(db, i, user)
    audit(db, user, "update", "inspection", i.id, f"Surprise inspection {i.number} started")
    db.commit()
    return insp_out(db, i, s, user)


def _draft_of(db: Session, i: InInspection, user: User) -> None:
    _need(i.started_by == user.id, "Only the person who started the inspection can fill it in")
    if i.status == "draft" and i.expires_at and i.expires_at < utcnow():
        ins.sweep(db)
        raise HTTPException(409, "This draft was not finished in time and has closed. Start a new one.")
    _need(i.status == "draft", "This inspection was submitted and cannot be changed. "
                               "Add a correction note instead", 409)


class AnswerIn(In):
    point_id: str
    value: str = ""
    comment: str | None = Field(None, max_length=2000)
    device_at: str = ""


class AnswersIn(In):
    answers: list[AnswerIn] = Field(default_factory=list, max_length=300)


@router.put("/inspections/{iid}/answers")
def save_answers(iid: str, body: AnswersIn, location_id: str = "", brand_id: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Saved as a draft as the inspector goes (also what was done offline). The time is the
    server's: entries cannot be back-dated (SOP 9.8)."""
    i, s = _insp(db, user, iid, location_id, brand_id)
    _draft_of(db, i, user)
    pts = ins.points_of(i.content)
    rows = _answers(db, i.id)
    now = utcnow()
    for a in body.answers:
        p = pts.get(a.point_id)
        if not p:
            continue
        try:
            v = ins.valid_value(p, a.value)
        except InError as e:
            _fail(e)
        row = rows.get(p["id"])
        if not row:
            row = InAnswer(inspection_id=i.id, template_id=i.template_id, location_id=i.location_id,
                           point_id=p["id"], photos=[])
            db.add(row)
            rows[p["id"]] = row
        if v != row.value:
            row.value, row.level = v, ins.level_of(p, v)
            row.answered_at, row.by_name = (now, ins.who_name(user)) if v else (None, "")
            row.device_at = _device_at(a.device_at)
        if a.comment is not None:
            row.comment = a.comment
    i.counts = ins.compute(i.content, _answer_dicts(rows), i.rules or {}, False, [])["counts"]
    i.updated_at = now
    db.commit()
    return {"counts": i.counts, "saved_at": _iso(now)}


@router.post("/inspections/{iid}/photos")
async def add_photo(iid: str, request: Request, point_id: str, device_at: str = "", location_id: str = "",
                    brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A photo of a point: time-stamped and never deleted (SOP 9.9)."""
    i, s = await run_in_threadpool(_insp, db, user, iid, location_id, brand_id)
    await run_in_threadpool(_draft_of, db, i, user)
    p = ins.points_of(i.content).get(point_id)
    _need(bool(p), "Point not found", 404)
    data = await request.body()
    ctype = _image_type(data)
    row = db.scalar(select(InAnswer).where(InAnswer.inspection_id == i.id, InAnswer.point_id == point_id))
    if not row:
        row = InAnswer(inspection_id=i.id, template_id=i.template_id, location_id=i.location_id,
                       point_id=point_id, photos=[], value="", comment="")
        db.add(row)
    _need(len(row.photos or []) < MAX_PHOTOS, f"At most {MAX_PHOTOS} photos on a point", 422)
    f = InFile(brand_id=i.brand_id, location_id=i.location_id, inspection_id=i.id, kind="photo", used=True,
               name=f"{i.number}-{point_id}.jpg", content_type=ctype, size=len(data), content=data,
               device_at=_device_at(device_at), created_by=user.id, created_by_name=ins.who_name(user))
    db.add(f)
    db.flush()
    row.photos = list(row.photos or []) + [f.id]
    i.updated_at = utcnow()
    db.commit()
    return _photo_out(f)


def _image_type(data: bytes) -> str:
    _need(bool(data), "The photo is empty", 422)
    _need(len(data) <= ins.MAX_FILE_BYTES, "The photo is larger than 4 MB", 413)
    ctype = next((t for magic, t in IMAGES.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    _need(bool(ctype), "Send a photo (JPEG, PNG, GIF or WebP)", 422)
    return ctype


class SubmitIn(In):
    notes: str = Field("", max_length=5000)
    confirm_name: str = Field(..., max_length=200)


@router.post("/inspections/{iid}/submit")
def submit(iid: str, body: SubmitIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """Every point answered (Not applicable counts), the photos and comments the template asks
    for, overall notes, and the inspector's name to confirm. Then it is never edited (SOP 9)."""
    i, s = _insp(db, user, iid, location_id, brand_id)
    _draft_of(db, i, user)
    rows = _answers(db, i.id)
    rules = i.rules or {}
    problems = []
    for p in ins.points_of(i.content).values():
        a = rows.get(p["id"])
        need = ins.missing(p, a.value if a else "", a.comment if a else "", a.photos if a else [],
                           rules.get("photo_on_fail", False))
        if need:
            problems.append(f'"{p["text"][:70]}" needs {" and ".join(need)}')
    if problems:
        raise HTTPException(422, f"{len(problems)} point{'s' if len(problems) != 1 else ''} still need"
                                 f"{'s' if len(problems) == 1 else ''} something: " + "; ".join(problems[:4])
                                 + ("..." if len(problems) > 4 else ""))
    _need(_norm_name(body.confirm_name) in {_norm_name(user.name), _norm_name(user.email)},
          f"Type your name as it is on your account ({user.name}) to confirm", 422)
    st = ins.settings(db, i.brand_id)
    scored = i.kind == "surprise" and bool(rules.get("scoring"))
    rules["bands"] = st.bands or ins.DEFAULT_BANDS
    i.rules = dict(rules)
    res = ins.compute(i.content, _answer_dicts(rows), rules, scored, rules["bands"])
    now = utcnow()
    i.counts, i.area_scores, i.score, i.raw_score = res["counts"], res["area_scores"], res["score"], res["raw_score"]
    i.band, i.band_color, i.failed = res["band"], res["band_color"], res["failed"]
    i.status, i.submitted_at, i.submitted_by_name = "submitted", now, ins.who_name(user)
    i.confirm_name, i.notes = body.confirm_name[:200], body.notes
    i.day = ins.loc_today(db, i.location_id)
    i.summary = ins.summary(i, _answer_dicts(rows))
    i.updated_at = now
    loc = db.get(Location, i.location_id)
    leaders = ins.leaders_of(db, loc.id)
    link = ins.link_loc(loc.id, "inspection", i.id)
    corp_link = ins.link_brand(i.brand_id, "inspection", i.id)
    c = i.counts
    tally = f"{c['ok']} pass, {c['attention']} need attention, {c['fail']} fail"
    if i.kind == "surprise":
        # Failed points create corrective actions for the location (SOP 11.6)
        pts = ins.points_of(i.content)
        for pid, a in rows.items():
            p = pts.get(pid)
            if p and ins.level_of(p, a.value) == "fail":
                db.add(InAction(brand_id=i.brand_id, location_id=loc.id, inspection_id=i.id, point_id=pid,
                                point_text=p["text"][:300], area=p["area"][:80], level="fail",
                                critical=bool(p.get("critical")), description=(a.comment or p["text"])[:2000],
                                due_date=i.day + timedelta(days=st.action_days or 7),
                                priority="high" if p.get("critical") else "normal",
                                created_by_name=f"Surprise inspection {i.number}",
                                history=[{"at": now.isoformat(), "by": ins.who_name(user), "what": "Made from a failed point"}]))
        result = f"score {i.score:g}% ({i.band})" if i.score is not None else tally
        msg = f"Surprise inspection {i.number} at {loc.name} ({i.name}) was submitted: {result}."
        ins.tell(db, i.brand_id, loc.id, leaders, "surprise", msg, link, key=f"in-sub:{i.id}", email=True)
        ins.tell_corporate(db, i.brand_id, loc.id, "surprise", msg, corp_link, key=f"in-sub:{i.id}")
        if scored and (i.failed or (st.plan_below and i.score is not None and i.score < st.plan_below)):
            i.plan_required = True
            ins.tell(db, i.brand_id, loc.id, leaders, "plan",
                     f"Corporate needs an action plan with a follow-up date for inspection {i.number}.",
                     link, key=f"in-planreq:{i.id}", email=True)
        if scored and ins.is_failing(i):
            fmsg = f"Inspection {i.number} at {loc.name} is in the {i.band} band" + (
                " (a critical point failed)" if i.failed else f" ({i.score:g}%)") + "."
            ins.tell(db, i.brand_id, loc.id, leaders, "failing", fmsg, link, key=f"in-failing:{i.id}", email=True)
            ins.tell_corporate(db, i.brand_id, loc.id, "failing", fmsg, corp_link, key=f"in-failing:{i.id}", email=True)
    else:
        ins.tell(db, i.brand_id, loc.id, leaders, "inhouse",
                 f"In-house inspection {i.number} ({i.name}) submitted by {i.submitted_by_name}: {tally}.",
                 link, key=f"in-sub:{i.id}", skip=user.id)
    if c.get("critical_fail"):
        pts = ins.points_of(i.content)
        names = [pts[pid]["text"][:80] for pid, a in rows.items()
                 if pid in pts and pts[pid].get("critical") and ins.level_of(pts[pid], a.value) == "fail"]
        cmsg = (f"Critical point{'s' if len(names) != 1 else ''} failed at {loc.name} ({i.number}, {i.name}): "
                + "; ".join(names[:4]) + ".")
        ins.tell(db, i.brand_id, loc.id, leaders, "critical", cmsg, link, key=f"in-crit:{i.id}", email=True)
        ins.tell_corporate(db, i.brand_id, loc.id, "critical", cmsg, corp_link, key=f"in-crit:{i.id}", email=True)
    audit(db, user, "update", "inspection", i.id, f"Inspection {i.number} submitted ({tally}"
          + (f", {i.score:g}%" if i.score is not None else "") + ")", location_id=loc.id if i.kind == "inhouse" else None)
    db.commit()
    notices.deliver(db)
    return insp_out(db, i, s, user)


@router.post("/inspections/{iid}/cancel")
def cancel(iid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    i, s = _insp(db, user, iid, location_id, brand_id)
    _need(_can_insp(db, s, i, user)["cancel"], "You cannot cancel this inspection")
    i.status, i.updated_at = "cancelled", utcnow()
    audit(db, user, "update", "inspection", i.id, f"Inspection {i.number} cancelled",
          location_id=i.location_id if i.kind == "inhouse" else None)
    db.commit()
    return insp_out(db, i, s, user)


class CorrectionIn(In):
    reason: str = Field(..., min_length=3, max_length=1000)
    note: str = Field("", max_length=2000)
    point_id: str = ""
    value: str = ""


@router.post("/inspections/{iid}/corrections")
def correction(iid: str, body: CorrectionIn, location_id: str = "", brand_id: str = "",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A submitted inspection is never edited: a manager (in-house) or Corporate adds a
    correction note with a reason, and can correct one point's answer; the old answer stays
    in the note (SOP 9.8 and 11.4)."""
    i, s = _insp(db, user, iid, location_id, brand_id)
    _need(_can_insp(db, s, i, user)["correct"], "Only a manager or Corporate can add a correction")
    entry = {"at": utcnow().isoformat(), "by": ins.who_name(user), "role": ROLE_NAMES.get(s.role, s.role),
             "reason": body.reason, "note": body.note}
    if body.point_id:
        p = ins.points_of(i.content).get(body.point_id)
        _need(bool(p), "Point not found", 404)
        try:
            v = ins.valid_value(p, body.value)
        except InError as e:
            _fail(e)
        _need(bool(v), "Choose the corrected answer", 422)
        rows = _answers(db, i.id)
        row = rows.get(p["id"])
        old = row.value if row else ""
        if v != old:
            if not row:
                row = InAnswer(inspection_id=i.id, template_id=i.template_id, location_id=i.location_id,
                               point_id=p["id"], photos=[], comment="")
                db.add(row)
                rows[p["id"]] = row
            row.value, row.level = v, ins.level_of(p, v)
            entry.update(point_id=p["id"], point=p["text"][:300], old=ins.value_text(p, old), new=ins.value_text(p, v))
            before = (i.score, i.band)
            res = ins.compute(i.content, _answer_dicts(rows), i.rules or {}, i.score is not None or
                              (i.kind == "surprise" and bool((i.rules or {}).get("scoring"))),
                              (i.rules or {}).get("bands") or ins.DEFAULT_BANDS)
            i.counts, i.area_scores, i.score, i.raw_score = res["counts"], res["area_scores"], res["score"], res["raw_score"]
            i.band, i.band_color, i.failed = res["band"], res["band_color"], res["failed"]
            i.summary = ins.summary(i, _answer_dicts(rows))
            if before != (i.score, i.band) and i.score is not None:
                entry["score"] = f"{before[0]:g}% ({before[1]}) to {i.score:g}% ({i.band})" if before[0] is not None else ""
    i.corrections = list(i.corrections or []) + [entry]
    i.updated_at = utcnow()
    msg = f"{entry['by']} added a correction to inspection {i.number}: {body.reason}"
    ins.tell(db, i.brand_id, i.location_id, ins.leaders_of(db, i.location_id), "correction", msg,
             ins.link_loc(i.location_id, "inspection", i.id), key=f"in-cor:{i.id}:{len(i.corrections)}", skip=user.id)
    if s.role != "admin":
        ins.tell_corporate(db, i.brand_id, i.location_id, "correction", msg,
                           ins.link_brand(i.brand_id, "inspection", i.id), key=f"in-cor:{i.id}:{len(i.corrections)}")
    audit(db, user, "update", "inspection", i.id, f"Inspection {i.number}: correction ({body.reason[:100]})",
          location_id=i.location_id if i.kind == "inhouse" else None)
    db.commit()
    return insp_out(db, i, s, user)


class RequirePlanIn(In):
    on: bool = True


@router.post("/inspections/{iid}/require-plan")
def require_plan(iid: str, body: RequirePlanIn, brand_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """After a poor surprise inspection Corporate can require an action plan and a follow-up
    date (SOP 17.6)."""
    i, s = _insp(db, user, iid, "", brand_id)
    _need(_can_insp(db, s, i, user)["require_plan"], "Only Corporate can do this")
    i.plan_required = body.on
    if body.on:
        ins.tell(db, i.brand_id, i.location_id, ins.leaders_of(db, i.location_id), "plan",
                 f"Corporate needs an action plan with a follow-up date for inspection {i.number}.",
                 ins.link_loc(i.location_id, "inspection", i.id), key=f"in-planreq:{i.id}", email=True)
    audit(db, user, "update", "inspection", i.id, f"Inspection {i.number}: action plan "
          f"{'required' if body.on else 'not required'}")
    db.commit()
    return insp_out(db, i, s, user)


class PlanIn(In):
    text: str = Field(..., min_length=3, max_length=5000)
    follow_up: date


@router.put("/inspections/{iid}/plan")
def write_plan(iid: str, body: PlanIn, location_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    i, s = _insp(db, user, iid, location_id, "")
    _need(_can_insp(db, s, i, user)["write_plan"], "Only the location's managers and owners write the plan")
    _need(body.follow_up >= ins.loc_today(db, i.location_id), "The follow-up date cannot be in the past", 422)
    i.plan = {"text": body.text, "follow_up": body.follow_up.isoformat(), "by": ins.who_name(user),
              "at": utcnow().isoformat()}
    ins.tell_corporate(db, i.brand_id, i.location_id, "plan",
                       f"{_loc_name(db, i.location_id)} sent the action plan for inspection {i.number}, "
                       f"follow-up {nice(body.follow_up, True)}.",
                       ins.link_brand(i.brand_id, "inspection", i.id), key=f"in-plan-in:{i.id}:{utcnow():%Y%m%d%H%M%S}")
    audit(db, user, "update", "inspection", i.id, f"Inspection {i.number}: action plan sent", location_id=i.location_id)
    db.commit()
    return insp_out(db, i, s, user)


@router.get("/inspections/{iid}/history")
def point_history(iid: str, point_id: str, location_id: str = "", brand_id: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Photo comparison (SOP 17.2): the same point at the same location over time."""
    i, s = _insp(db, user, iid, location_id, brand_id)
    rows = list(db.scalars(select(InAnswer).where(
        InAnswer.template_id == i.template_id, InAnswer.point_id == point_id,
        InAnswer.location_id == i.location_id).order_by(InAnswer.id.desc()).limit(80)))
    out = []
    ids = {r.inspection_id for r in rows}
    insps = {x.id: x for x in db.scalars(select(InInspection).where(InInspection.id.in_(ids)))} if ids else {}
    for r in rows:
        x = insps.get(r.inspection_id)
        if not x or (x.id != i.id and (x.status != "submitted" or not _insp_visible(s, x, user))):
            continue
        p = ins.points_of(x.content).get(point_id) or {}
        files_ = {f.id: f for f in db.scalars(select(InFile).where(InFile.id.in_(r.photos or [])))} if r.photos else {}
        out.append({"inspection_id": x.id, "number": x.number, "kind": x.kind, "day": _iso(x.day),
                    "started_at": _iso(x.started_at), "status": x.status, "value_text": ins.value_text(p, r.value),
                    "level": ins.level_of(p, r.value) if p else "", "comment": r.comment,
                    "photos": [_photo_out(files_.get(f)) for f in r.photos or [] if files_.get(f)]})
        if len(out) >= 12:
            break
    return out


@router.get("/inspections/{iid}/pdf")
def inspection_pdf(iid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    i, s = _insp(db, user, iid, location_id, brand_id)
    d = insp_out(db, i, s, user)
    ids = [ph["id"] for a in d["areas"] for p in a["points"] for ph in p["photos"]][:80]
    photos = {f.id: f.content for f in db.scalars(select(InFile).where(InFile.id.in_(ids)))} if ids else {}
    c = i.counts or {}
    head = [f"{'Corporate surprise inspection' if i.kind == 'surprise' else 'In-house inspection'} {i.number} - "
            f"{d['location']}", f"Template: {i.name} (version {i.template_version})",
            f"Status: {STATUSES.get(i.status, i.status)}",
            f"Inspector: {i.started_by_name}, started {_when(db, i.location_id, i.started_at)}"
            + (f", submitted {_when(db, i.location_id, i.submitted_at)}; confirmed as \"{i.confirm_name}\"" if i.submitted_at else ""),
            f"Points: {c.get('ok', 0)} pass, {c.get('attention', 0)} need attention, {c.get('fail', 0)} fail, "
            f"{c.get('na', 0)} not applicable"]
    if i.score is not None:
        head.append(f"Score: {i.score:g}% - {i.band}" + (" - failed on a critical point" if i.failed else "")
                    + (f" (before the critical point rule: {i.raw_score:g}%)" if i.raw_score not in (None, i.score) else ""))
        if d.get("benchmark"):
            b = d["benchmark"]
            head.append(f"Franchise average {b['average']:g}%, best {b['best']:g}%"
                        + (f" ({b['best_location']})" if b.get("best_location") else ""))
    elif i.kind == "inhouse":
        head.append("In-house inspections have no score.")
    if i.notes:
        head.append(f"Overall notes: {i.notes}")
    areas = []
    for a in d["areas"]:
        pts = []
        for p in a["points"]:
            pts.append({"text": p["text"], "critical": p["critical"], "level": p["level"], "comment": p["note"],
                        "photos": [ph["id"] for ph in p["photos"]],
                        "line": files.point_line(p, p["value"], _when(db, i.location_id, _dt(p["answered_at"])), p["by_name"])
                        + (f"  -  {len(p['photos'])} photo(s)" if p["photos"] else "")})
        areas.append({"name": a["name"], "score": a["score"], "points": pts})
    tail = [("Corrections", [f"{x['at'][:16].replace('T', ' ')} UTC - {x['by']}: {x['reason']}"
                             + (f" - {x.get('point', '')}: {x.get('old', '')} to {x.get('new', '')}" if x.get("point") else "")
                             + (f" - {x['note']}" if x.get("note") else "") for x in i.corrections or []])]
    if i.plan:
        tail.append(("Action plan", [i.plan["text"], f"Follow-up date: {i.plan['follow_up']} - {i.plan['by']}"]))
    acts = list(db.scalars(select(InAction).where(InAction.inspection_id == i.id)))
    if acts and s.role in ("admin", "owner", "manager"):
        tail.append(("Corrective actions", [f"{ACTION_STATUSES[a.status]} - {a.point_text[:80]}: {a.description[:200]}"
                                            + (f" - {a.user_name}" if a.user_name else "")
                                            + (f", due {a.due_date}" if a.due_date else "") for a in acts]))
    pdf = files.pdf_inspection(f"Inspection {i.number}", f"{d['location']} - {i.name}",
                               {"head": head, "summary": i.summary, "areas": areas, "tail": tail}, photos)
    return _download(pdf, f"inspection-{i.number}.pdf", "application/pdf")


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def _when(db: Session, location_id: str, at: datetime | None) -> str:
    if not at:
        return ""
    loc = db.get(Location, location_id)
    t = ins.local_now(loc, at) if loc else at
    return f"{t:%Y-%m-%d %H:%M}"


# ----------------------------------------------------------------------------- corrective actions

def action_brief(db: Session, a: InAction) -> dict:
    today = ins.loc_today(db, a.location_id)
    return {"id": a.id, "inspection_id": a.inspection_id, "point_id": a.point_id, "point_text": a.point_text,
            "area": a.area, "level": a.level, "critical": a.critical, "description": a.description,
            "user_id": a.user_id, "user_name": a.user_name, "due_date": _iso(a.due_date), "priority": a.priority,
            "status": a.status, "status_name": ACTION_STATUSES.get(a.status, a.status),
            "overdue": a.status == "open" and bool(a.due_date) and a.due_date < today,
            "location_id": a.location_id, "location": _loc_name(db, a.location_id),
            "created_at": _iso(a.created_at), "fixed_at": _iso(a.fixed_at), "closed_at": _iso(a.closed_at)}


def _action_visible(s: Scope, a: InAction, user: User) -> bool:
    if a.brand_id != s.brand_id:
        return False
    if s.role == "admin":
        return True
    if s.role == "inspector" or a.location_id != s.location_id:
        return False
    return s.role in ("owner", "manager") or a.user_id == user.id


def action_out(db: Session, a: InAction, s: Scope, user: User) -> dict:
    out = action_brief(db, a)
    i = db.get(InInspection, a.inspection_id)
    lead = s.role in ("admin", "owner", "manager")
    out.update(fix_comment=a.fix_comment, fixed_by_name=a.fixed_by_name, closed_by_name=a.closed_by_name,
               created_by_name=a.created_by_name, history=a.history or [], repair_id=a.repair_id,
               checklist=a.checklist,
               fix_photos=[x for x in (_photo_out(db.get(InFile, f)) for f in a.fix_photos or []) if x],
               inspection={"id": i.id, "number": i.number, "name": i.name, "kind": i.kind,
                           "visible": _insp_visible(s, i, user)} if i else None)
    ans = db.scalar(select(InAnswer).where(InAnswer.inspection_id == a.inspection_id, InAnswer.point_id == a.point_id))
    if ans and (lead or a.user_id == user.id):
        p = ins.points_of(i.content).get(a.point_id, {}) if i else {}
        out["finding"] = {"value_text": ins.value_text(p, ans.value), "comment": ans.comment,
                          "photos": [x for x in (_photo_out(db.get(InFile, f)) for f in ans.photos or []) if x]}
    checklist_on = is_on(db, a.location_id, "checklist")
    out["can"] = {"edit": lead and a.status != "closed", "fix": a.status == "open" and (lead or a.user_id == user.id),
                  "close": lead and a.status in ("open", "fixed"), "reopen": lead and a.status in ("fixed", "closed"),
                  "repair": lead and checklist_on and not a.repair_id,
                  "checklist": s.role in ("owner", "manager") and checklist_on}
    if lead:
        out["people"] = _people(db, a.location_id)
    return out


def _action(db: Session, user: User, aid: str, location_id: str, brand_id: str) -> tuple[InAction, Scope]:
    s = _scope(db, user, location_id, brand_id)
    a = db.get(InAction, aid)
    _need(bool(a) and _action_visible(s, a, user), "Action not found", 404)
    return a, s


def _lead_or_corp(s: Scope) -> None:
    _need(s.role in ("admin", "owner", "manager"), "Only a manager, an owner or Corporate can do this")


def _actions_q(db: Session, s: Scope, user: User, status: str, loc: str, mine: bool) -> list[InAction]:
    q = select(InAction).where(InAction.brand_id == s.brand_id)
    if s.location_id:
        q = q.where(InAction.location_id == s.location_id)
        if s.role not in ("owner", "manager") or mine:
            q = q.where(InAction.user_id == user.id)
    elif loc:
        q = q.where(InAction.location_id == loc)
    if status in ACTION_STATUSES:
        q = q.where(InAction.status == status)
    elif status != "all":
        q = q.where(InAction.status.in_(("open", "fixed")))
    rows = db.scalars(q.order_by(InAction.due_date.is_(None), InAction.due_date, InAction.created_at).limit(1000))
    return [a for a in rows if _action_visible(s, a, user)]


@router.get("/actions")
def list_actions(location_id: str = "", brand_id: str = "", status: str = "", loc: str = "", mine: bool = False,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role != "inspector", "Not for your role")
    return [action_brief(db, a) for a in _actions_q(db, s, user, status, loc, mine)]


@router.get("/actions/export")
def export_actions(format: str = "xlsx", location_id: str = "", brand_id: str = "", status: str = "all",
                   loc: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _lead_or_corp(s)
    rows = []
    for a in _actions_q(db, s, user, status, loc, False):
        i = db.get(InInspection, a.inspection_id)
        rows.append([_loc_name(db, a.location_id), i.number if i else "", a.area, a.point_text,
                     "Yes" if a.critical else "", a.description, a.user_name, _iso(a.due_date) or "",
                     PRIORITIES.get(a.priority, a.priority), ACTION_STATUSES.get(a.status, a.status),
                     a.fix_comment, a.fixed_by_name, a.closed_by_name])
    head = ["Location", "Inspection", "Area", "Point", "Critical", "Action", "Given to", "Due", "Priority",
            "Status", "Fix comment", "Fixed by", "Closed by"]
    if format == "csv":
        return _download(files.to_csv(head, rows), "corrective-actions.csv", "text/csv; charset=utf-8")
    return _download(files.to_xlsx([("Corrective actions", head, rows)]), "corrective-actions.xlsx", XLSX)


@router.get("/actions/{aid}")
def get_action(aid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    a, s = _action(db, user, aid, location_id, brand_id)
    return action_out(db, a, s, user)


class ActionIn(In):
    inspection_id: str = ""
    point_id: str = ""
    description: str = Field(..., min_length=2, max_length=2000)
    user_id: str = ""
    due_date: date | None = None
    priority: str = "normal"


def _assignee(db: Session, location_id: str, user_id: str) -> User | None:
    if not user_id:
        return None
    u = db.get(User, user_id)
    _need(bool(u) and u.id in {p.id for p in ins.people_at(db, location_id, ("owner", "manager", "supervisor", "staff"))},
          "Choose a person of this location", 422)
    return u


def _tell_assigned(db: Session, a: InAction, who: User, by: User) -> None:
    ins.tell(db, a.brand_id, a.location_id, [who], "assigned",
             f"Corrective action for you: {a.description[:200]}" + (f" (due {nice(a.due_date)})" if a.due_date else ""),
             ins.link_loc(a.location_id, "action", a.id), key=f"in-asg:{a.id}:{who.id}:{len(a.history or [])}",
             email=True, skip=by.id)


@router.post("/actions")
def add_action(body: ActionIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """From a point marked Needs attention or Fail (SOP 10.1): a description, the person who
    does it, a due date and a priority."""
    s = _scope(db, user, location_id, brand_id)
    _lead_or_corp(s)
    i = db.get(InInspection, body.inspection_id)
    _need(bool(i) and _insp_visible(s, i, user) and i.status == "submitted", "Inspection not found", 404)
    p = ins.points_of(i.content).get(body.point_id)
    ans = db.scalar(select(InAnswer).where(InAnswer.inspection_id == i.id, InAnswer.point_id == body.point_id))
    _need(bool(p) and bool(ans) and ins.level_of(p, ans.value) in ("attention", "fail"),
          "Only a point marked Needs attention or Fail can have an action", 422)
    _need(not db.scalar(select(InAction.id).where(InAction.inspection_id == i.id, InAction.point_id == p["id"])),
          "This point already has an action", 409)
    _need(body.priority in PRIORITIES, "Choose the priority", 422)
    who = _assignee(db, i.location_id, body.user_id)
    a = InAction(brand_id=i.brand_id, location_id=i.location_id, inspection_id=i.id, point_id=p["id"],
                 point_text=p["text"][:300], area=p["area"][:80], level=ins.level_of(p, ans.value),
                 critical=bool(p.get("critical")), description=body.description, due_date=body.due_date,
                 priority=body.priority, user_id=who.id if who else None, user_name=ins.who_name(who) if who else "",
                 created_by_name=ins.who_name(user),
                 history=[{"at": utcnow().isoformat(), "by": ins.who_name(user), "what": "Made"
                           + (f", given to {ins.who_name(who)}" if who else "")}])
    db.add(a)
    db.flush()
    if who:
        _tell_assigned(db, a, who, user)
    audit(db, user, "create", "inspection_action", a.id, f"Corrective action for {i.number}: {body.description[:100]}",
          location_id=i.location_id)
    db.commit()
    return action_out(db, a, s, user)


@router.put("/actions/{aid}")
def edit_action(aid: str, body: ActionIn, location_id: str = "", brand_id: str = "",
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager gives the action to a named person, who is told (SOP 10.2)."""
    a, s = _action(db, user, aid, location_id, brand_id)
    _lead_or_corp(s)
    _need(a.status != "closed", "This action is closed. Reopen it first", 409)
    _need(body.priority in PRIORITIES, "Choose the priority", 422)
    who = _assignee(db, a.location_id, body.user_id)
    changed = []
    if (who.id if who else None) != a.user_id:
        changed.append(f"given to {ins.who_name(who)}" if who else "no one assigned")
    if body.due_date != a.due_date:
        changed.append(f"due {body.due_date or 'no date'}")
        a.overdue_at = None
    if body.priority != a.priority:
        changed.append(f"priority {PRIORITIES[body.priority].lower()}")
    if body.description != a.description:
        changed.append("description changed")
    new_person = who and who.id != a.user_id
    a.description, a.due_date, a.priority = body.description, body.due_date, body.priority
    a.user_id, a.user_name = (who.id, ins.who_name(who)) if who else (None, "")
    if changed:
        a.history = list(a.history or []) + [{"at": utcnow().isoformat(), "by": ins.who_name(user),
                                              "what": "; ".join(changed).capitalize()}]
    a.updated_at = utcnow()
    if new_person:
        _tell_assigned(db, a, who, user)
    audit(db, user, "update", "inspection_action", a.id, f"Corrective action: {'; '.join(changed) or 'saved'}",
          location_id=a.location_id)
    db.commit()
    return action_out(db, a, s, user)


class FixIn(In):
    comment: str = Field(..., min_length=2, max_length=2000)
    photo_ids: list[str] = Field(default_factory=list, max_length=6)


@router.post("/actions/{aid}/fix")
def fix_action(aid: str, body: FixIn, location_id: str = "", brand_id: str = "",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The person adds a comment and an after photo; the manager then closes it (SOP 10.3)."""
    a, s = _action(db, user, aid, location_id, brand_id)
    _need(action_out(db, a, s, user)["can"]["fix"], "Only the person it was given to, or a manager, can do this")
    _need(bool(body.photo_ids), "Add an after photo", 422)
    ids = []
    for fid in dict.fromkeys(body.photo_ids):
        f = db.get(InFile, fid)
        _need(bool(f) and f.kind == "after" and f.location_id == a.location_id and f.created_by == user.id
              and not f.used, "Add the after photo again", 422)
        f.used, f.inspection_id = True, a.inspection_id
        ids.append(f.id)
    now = utcnow()
    a.status, a.fix_comment, a.fix_photos = "fixed", body.comment, ids
    a.fixed_at, a.fixed_by_name, a.updated_at = now, ins.who_name(user), now
    a.history = list(a.history or []) + [{"at": now.isoformat(), "by": ins.who_name(user), "what": "Fixed: " + body.comment[:200]}]
    ins.tell(db, a.brand_id, a.location_id, ins.managers_of(db, a.location_id) or ins.owners_of(db, a.location_id),
             "fixed", f"{ins.who_name(user)} fixed a corrective action: {a.description[:160]}. Check it and close it.",
             ins.link_loc(a.location_id, "action", a.id), key=f"in-fixed:{a.id}:{len(a.history)}", skip=user.id)
    audit(db, user, "update", "inspection_action", a.id, f"Corrective action fixed: {body.comment[:100]}",
          location_id=a.location_id)
    db.commit()
    return action_out(db, a, s, user)


class NoteIn(In):
    note: str = Field("", max_length=1000)


@router.post("/actions/{aid}/close")
def close_action(aid: str, body: NoteIn, location_id: str = "", brand_id: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    a, s = _action(db, user, aid, location_id, brand_id)
    _lead_or_corp(s)
    _need(a.status in ("open", "fixed"), "This action is already closed", 409)
    now = utcnow()
    a.status, a.closed_at, a.closed_by_name, a.updated_at = "closed", now, ins.who_name(user), now
    a.history = list(a.history or []) + [{"at": now.isoformat(), "by": ins.who_name(user),
                                          "what": "Closed" + (f": {body.note}" if body.note else "")}]
    audit(db, user, "update", "inspection_action", a.id, "Corrective action closed", location_id=a.location_id)
    db.commit()
    return action_out(db, a, s, user)


@router.post("/actions/{aid}/reopen")
def reopen_action(aid: str, body: NoteIn, location_id: str = "", brand_id: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    a, s = _action(db, user, aid, location_id, brand_id)
    _lead_or_corp(s)
    _need(a.status in ("fixed", "closed"), "This action is open", 409)
    now = utcnow()
    a.status, a.closed_at, a.closed_by_name, a.overdue_at, a.updated_at = "open", None, "", None, now
    a.history = list(a.history or []) + [{"at": now.isoformat(), "by": ins.who_name(user),
                                          "what": "Reopened" + (f": {body.note}" if body.note else "")}]
    if a.user_id:
        who = db.get(User, a.user_id)
        if who:
            ins.tell(db, a.brand_id, a.location_id, [who], "reopened",
                     f"A corrective action was reopened: {a.description[:160]}" + (f". {body.note}" if body.note else ""),
                     ins.link_loc(a.location_id, "action", a.id), key=f"in-reopen:{a.id}:{len(a.history)}", skip=user.id)
    audit(db, user, "update", "inspection_action", a.id, "Corrective action reopened", location_id=a.location_id)
    db.commit()
    return action_out(db, a, s, user)


@router.post("/actions/{aid}/repair")
def action_to_repair(aid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """An equipment problem goes to the Repair List of the Checklist module (SOP 10.5)."""
    a, s = _action(db, user, aid, location_id, brand_id)
    _lead_or_corp(s)
    _need(is_on(db, a.location_id, "checklist"), "The Repair List is in the Checklist module, which is not on "
                                                 "at this location", 422)
    if not a.repair_id:
        i = db.get(InInspection, a.inspection_id)
        key = f"in:{a.id}"
        item = db.scalar(select(RepairItem).where(RepairItem.source_key == key))
        if not item:
            item = RepairItem(brand_id=a.brand_id, location_id=a.location_id, source="inspection", source_id=a.id,
                              source_key=key, source_name=f"Inspection {i.number if i else ''}".strip(),
                              what=a.point_text[:300], note=a.description[:2000], photos=[],
                              created_by=user.id, created_by_name=ins.who_name(user))
            db.add(item)
            db.flush()
        a.repair_id = item.id
        a.history = list(a.history or []) + [{"at": utcnow().isoformat(), "by": ins.who_name(user),
                                              "what": "Sent to the Repair List"}]
        audit(db, user, "create", "repair_item", item.id, f"Repair from an inspection: {a.point_text[:100]}",
              location_id=a.location_id)
    db.commit()
    return action_out(db, a, s, user)


@router.post("/actions/{aid}/checklist")
def action_to_checklist(aid: str, body: ToChecklistIn, location_id: str, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    """A recurring problem becomes a checklist task (SOP 10.5)."""
    a, s = _action(db, user, aid, location_id, "")
    _lead(s)
    i = db.get(InInspection, a.inspection_id)
    c = _add_to_checklist(db, user, a.location_id, body.checklist_id, a.point_text,
                          f"From inspection {i.number if i else ''}: {a.description}".strip())
    a.checklist = {"id": c.id, "name": c.name}
    a.history = list(a.history or []) + [{"at": utcnow().isoformat(), "by": ins.who_name(user),
                                          "what": f"Added to the checklist {c.name}"}]
    db.commit()
    return action_out(db, a, s, user)


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload(request: Request, kind: str = "after", location_id: str = "", brand_id: str = "",
                 device_at: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An example photo of what good looks like (template editors) or an after photo of a
    corrective action. Inspection photos go to /inspections/{id}/photos."""
    _need(kind in ("good", "after"), "Unknown kind of photo", 422)
    s = await run_in_threadpool(_scope, db, user, location_id, brand_id)
    if kind == "good":
        st = await run_in_threadpool(ins.settings, db, s.brand_id)
        _need(s.role == "admin" or (s.role == "owner" and st.owners_add), "Not for your role")
    else:
        _need(bool(s.location_id), "Open the location first", 422)
    data = await request.body()
    ctype = _image_type(data)
    f = InFile(brand_id=s.brand_id, location_id=s.location_id, kind=kind, name=f"{kind}.jpg", content_type=ctype,
               size=len(data), content=data, device_at=_device_at(device_at), created_by=user.id,
               created_by_name=ins.who_name(user))
    db.add(f)
    db.commit()
    return _photo_out(f)


def _may_see_file(db: Session, user: User, f: InFile) -> bool:
    if not f.used:
        return f.created_by == user.id
    if ins.is_corp(user):
        return ins.brand_role(db, user, f.brand_id) is not None
    if ins.is_inspector(user):
        if ins.brand_role(db, user, f.brand_id) is None:
            return False
        if f.kind == "good":
            return True
        i = db.get(InInspection, f.inspection_id) if f.inspection_id else None
        return bool(i) and i.kind == "surprise"
    ids = ins.location_ids(db, user)
    if f.kind == "good":
        return any(db.get(Location, x).brand_id == f.brand_id and ins.role_at(db, user, x, ids) != "staff" for x in ids)
    if f.location_id not in ids:
        return False
    s = Scope(f.brand_id, f.location_id, ins.role_at(db, user, f.location_id, ids))
    i = db.get(InInspection, f.inspection_id) if f.inspection_id else None
    if i and _insp_visible(s, i, user):
        return True
    # an action's finding and after photos: the person it was given to
    return any(f.id in (a.fix_photos or []) or _finding_has(db, a, f.id)
               for a in db.scalars(select(InAction).where(InAction.location_id == f.location_id,
                                                          InAction.user_id == user.id)))


def _finding_has(db: Session, a: InAction, file_id: str) -> bool:
    ans = db.scalar(select(InAnswer).where(InAnswer.inspection_id == a.inspection_id, InAnswer.point_id == a.point_id))
    return bool(ans) and file_id in (ans.photos or [])


@router.get("/files/{file_id}")
def get_file(file_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(InFile, file_id)
    _need(bool(f) and _may_see_file(db, user, f), "Photo not found", 404)
    return Response(f.content, media_type=f.content_type, headers={
        "Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]+", "", f.name) or "photo.jpg"}"',
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


# ----------------------------------------------------------------------------- rankings

def _period_day(v: str, today: date) -> date:
    if not v:
        return today
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise HTTPException(422, "Choose the period") from None


@router.get("/ranking")
def live_ranking(brand_id: str, template_id: str = "", day: str = "", period: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Corporate's live ranking from surprise inspections only (SOP 13)."""
    s = _scope(db, user, "", brand_id)
    _corp(s)
    st = ins.settings(db, s.brand_id)
    tpls = [t for t in db.scalars(select(InTemplate).where(InTemplate.brand_id == s.brand_id,
                                                           InTemplate.use == "surprise", InTemplate.owner_id.is_(None))
                                  .order_by(InTemplate.created_at))]
    if not tpls:
        return {"templates": [], "ranking": None, "on": st.ranking and st.scoring}
    t = next((x for x in tpls if x.id == template_id), tpls[0])
    kind = period if period in PERIODS else st.ranking_period
    data = ins.ranking(db, s.brand_id, t.id, kind, _period_day(day, ins.brand_today(db, s.brand_id)))
    pub = db.scalar(select(InRanking).where(InRanking.brand_id == s.brand_id, InRanking.template_id == t.id,
                                            InRanking.period == data["period"]))
    return {"templates": [{"id": x.id, "name": x.name, "status": x.status} for x in tpls], "ranking": data,
            "on": st.ranking and st.scoring, "view": st.ranking_view, "published_at": _iso(pub.published_at) if pub else None,
            "published_by_name": pub.published_by_name if pub else "", "can_publish": kind == st.ranking_period}


class PublishIn(In):
    template_id: str
    day: str = ""


@router.post("/ranking/publish")
def publish(body: PublishIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    st = ins.settings(db, s.brand_id)
    _need(st.ranking and st.scoring, "Turn on scoring and ranking in Settings first", 422)
    t = db.get(InTemplate, body.template_id)
    _need(bool(t) and t.brand_id == s.brand_id and t.use == "surprise", "Choose a surprise template", 422)
    r = ins.publish_ranking(db, s.brand_id, t.id, _period_day(body.day, ins.brand_today(db, s.brand_id)), ins.who_name(user))
    _need(r is not None, "No location is ranked in this period yet", 422)
    audit(db, user, "create", "inspection_ranking", r.id, f"Ranking published: {r.template_name}, {r.label}")
    db.commit()
    return {"id": r.id, "published_at": _iso(r.published_at)}


@router.get("/rankings")
def rankings(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """Published rankings, as Corporate set what each location sees (SOP 13.6)."""
    s = _scope(db, user, location_id, brand_id)
    st = ins.settings(db, s.brand_id)
    rows = list(db.scalars(select(InRanking).where(InRanking.brand_id == s.brand_id)
                           .order_by(InRanking.published_at.desc()).limit(12)))
    out = []
    if s.role == "admin":
        for r in rows:
            out.append({"id": r.id, "template_name": r.template_name, "period": r.period, "label": r.label,
                        "start": _iso(r.start), "end": _iso(r.end), "rows": r.rows, **(r.extras or {}),
                        "reward": r.reward, "published_at": _iso(r.published_at),
                        "published_by_name": r.published_by_name, "view": "full"})
        return {"rankings": out, "view": st.ranking_view}
    _lead(s)
    if not (st.ranking and st.scoring) or st.ranking_view == "none":
        return {"rankings": [], "view": "none"}
    mine = set(_my_lead_locations(db, user, s.brand_id)) | {s.location_id}
    for r in rows:
        data = {"id": r.id, "template_name": r.template_name, "period": r.period, "label": r.label,
                "start": _iso(r.start), "end": _iso(r.end), "rows": r.rows, "reward": r.reward,
                "published_at": _iso(r.published_at), **(r.extras or {})}
        v = ins.view_of_ranking(data, st.ranking_view, st.ranking_top, mine)
        if v:
            v["top_is_mine"] = bool(r.rows) and r.rows[0]["location_id"] in mine
            out.append(v)
    return {"rankings": out, "view": st.ranking_view, "mine": sorted(mine)}


# ----------------------------------------------------------------------------- reports

def _side_by_side(db: Session, brand_id: str, loc_ids: list[str]) -> list[dict]:
    st = ins.settings(db, brand_id)
    out = []
    monthly = [t for t in db.scalars(select(InTemplate).where(
        InTemplate.brand_id == brand_id, InTemplate.use == "inhouse", InTemplate.monthly.is_(True),
        InTemplate.status == "active"))]
    for lid in loc_ids:
        loc = db.get(Location, lid)
        today = ins.loc_today(db, lid)
        last_s = db.scalar(select(InInspection).where(
            InInspection.location_id == lid, InInspection.kind == "surprise", InInspection.status == "submitted",
            InInspection.follow_up_of.is_(None)).order_by(InInspection.submitted_at.desc()).limit(1))
        last_i = db.scalar(select(InInspection).where(
            InInspection.location_id == lid, InInspection.kind == "inhouse", InInspection.status == "submitted")
            .order_by(InInspection.submitted_at.desc()).limit(1))
        acts = list(db.scalars(select(InAction).where(InAction.location_id == lid, InAction.status.in_(("open", "fixed")))))
        due = [t for t in monthly if ins.applies_at(t, lid)]
        done = sum(1 for t in due if _month_status(db, loc, t, today)["done_id"])
        out.append({"location_id": lid, "name": loc.name, "city": loc.city,
                    "surprise": {"id": last_s.id, "number": last_s.number, "day": _iso(last_s.day), "score": last_s.score,
                                 "band": last_s.band, "band_color": last_s.band_color, "failed": last_s.failed,
                                 "areas": {a["name"]: last_s.area_scores.get(a["id"]) for a in last_s.content.get("areas", [])
                                           if a["id"] in (last_s.area_scores or {})}} if last_s else None,
                    "inhouse": {"id": last_i.id, "number": last_i.number, "day": _iso(last_i.day),
                                "counts": last_i.counts} if last_i else None,
                    "month_due": len(due), "month_done": done,
                    "month_late": len(due) > done and today > ins.due_date(st, today),
                    "actions": len(acts), "overdue": sum(1 for a in acts if a.status == "open" and a.due_date
                                                         and a.due_date < today)})
    return out


@router.get("/reports")
def reports(location_id: str = "", brand_id: str = "", months: int = 12, template_id: str = "",
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Trend charts and all locations side by side (SOP 14): surprise scores and each area
    over time; in-house inspections show how many points needed attention, with no score."""
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner", "manager"), "Only managers, owners and Corporate see the reports")
    if s.role == "admin":
        loc_ids = [loc.id for loc in ins.brand_locations(db, s.brand_id)]
    elif s.role == "owner":
        loc_ids = [i for i in _my_lead_locations(db, user, s.brand_id) if ins.role_at(db, user, i) == "owner"] or [s.location_id]
    else:
        loc_ids = [s.location_id]
    months = max(1, min(24, months))
    today = ins.brand_today(db, s.brand_id) if not s.location_id else ins.loc_today(db, s.location_id)
    since = ins.month_bounds(today)[0]
    for _ in range(months - 1):
        since = ins.month_bounds(since - timedelta(days=1))[0]
    insps = list(db.scalars(select(InInspection).where(
        InInspection.brand_id == s.brand_id, InInspection.location_id.in_(loc_ids),
        InInspection.status == "submitted", InInspection.day >= since).order_by(InInspection.day)))
    tpls = {t.id: t.name for t in db.scalars(select(InTemplate).where(InTemplate.brand_id == s.brand_id))}
    surprise_tpls = sorted({i.template_id for i in insps if i.kind == "surprise" and i.score is not None},
                           key=lambda x: tpls.get(x, ""))
    tid = template_id if template_id in surprise_tpls else (surprise_tpls[0] if surprise_tpls else "")
    names = {lid: _loc_name(db, lid) for lid in loc_ids}
    surprise = []
    for i in insps:
        if i.kind == "surprise" and i.score is not None and i.template_id == tid and not i.follow_up_of:
            surprise.append({"id": i.id, "number": i.number, "location_id": i.location_id, "location": names[i.location_id],
                             "day": _iso(i.day), "score": i.score, "band": i.band, "band_color": i.band_color,
                             "areas": {a["name"]: i.area_scores.get(a["id"]) for a in i.content.get("areas", [])
                                       if a["id"] in (i.area_scores or {})}})
    month_keys = []
    m = since
    while m <= today:
        month_keys.append(f"{m:%Y-%m}")
        m = ins.month_bounds(m)[1] + timedelta(days=1)
    inhouse = {lid: {k: {"needing": 0, "inspections": 0} for k in month_keys} for lid in loc_ids}
    for i in insps:
        if i.kind == "inhouse":
            cell = inhouse[i.location_id].get(f"{i.day:%Y-%m}")
            if cell is not None:
                c = i.counts or {}
                cell["needing"] += (c.get("attention") or 0) + (c.get("fail") or 0)
                cell["inspections"] += 1
    return {"locations": [{"id": lid, "name": names[lid]} for lid in loc_ids], "months": month_keys,
            "templates": [{"id": x, "name": tpls.get(x, "")} for x in surprise_tpls], "template_id": tid,
            "surprise": surprise, "inhouse": [{"location_id": lid, "location": names[lid],
                                               "months": [{"month": k, **inhouse[lid][k]} for k in month_keys]}
                                              for lid in loc_ids],
            "side": _side_by_side(db, s.brand_id, loc_ids), "bands": ins.settings(db, s.brand_id).bands}


# ----------------------------------------------------------------------------- settings

class BandIn(In):
    min: int = Field(0, ge=0, le=100)
    name: str = Field(..., max_length=40)
    color: str = "yellow"


class SettingsIn(In):
    areas: list[str] = Field(default_factory=list, max_length=20)
    scoring: bool = True
    bands: list[BandIn] = Field(default_factory=list, max_length=8)
    ranking: bool = False
    ranking_period: str = "quarter"
    ranking_min: int = Field(0, ge=0, le=50)
    ranking_view: str = "own"
    ranking_top: int = Field(3, ge=1, le=20)
    ranking_publish: str = "manual"
    reward: str = Field("", max_length=300)
    surprise_months: int = Field(0, ge=0, le=24)
    owners_add: bool = False
    due_day: int = Field(0, ge=0, le=28)
    remind_days: int = Field(7, ge=0, le=27)
    draft_hours: int = Field(24, ge=1, le=168)
    plan_below: int = Field(70, ge=0, le=100)
    action_days: int = Field(7, ge=1, le=90)
    emails: list[str] = Field(default_factory=list, max_length=10)


def _settings_out(db: Session, brand_id: str) -> dict:
    st = ins.settings(db, brand_id)
    return {k: getattr(st, k) for k in SettingsIn.model_fields} | {
        "updated_at": _iso(st.updated_at), "updated_by_name": st.updated_by_name}


@router.get("/settings")
def get_settings(brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    out = _settings_out(db, s.brand_id)
    db.commit()
    return out


@router.put("/settings")
def put_settings(body: SettingsIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    st = ins.settings(db, s.brand_id)
    _need(body.ranking_period in PERIODS and body.ranking_view in VIEWS and body.ranking_publish in ("manual", "period"),
          "Check the ranking settings", 422)
    areas = []
    for a in body.areas:
        a = re.sub(r"\s+", " ", a).strip()[:80]
        if a and a.lower() not in {x.lower() for x in areas}:
            areas.append(a)
    _need(bool(areas), "Keep at least one area", 422)
    try:
        bands = ins.clean_bands([b.model_dump() for b in body.bands])
    except InError as e:
        _fail(e)
    emails = [e.strip() for e in body.emails if e.strip()]
    bad = [e for e in emails if not EMAIL.match(e)]
    _need(not bad, f"Check the email address {bad[0] if bad else ''}", 422)
    old = _settings_out(db, s.brand_id)
    for k in SettingsIn.model_fields:
        setattr(st, k, getattr(body, k))
    st.areas, st.bands, st.emails = areas, bands, emails
    st.updated_at, st.updated_by_name = utcnow(), ins.who_name(user)
    new = _settings_out(db, s.brand_id)
    changed = [k for k in SettingsIn.model_fields if old.get(k) != new.get(k)]
    audit(db, user, "update", "inspection_settings", s.brand_id,
          "Inspection settings: " + (", ".join(k.replace("_", " ") for k in changed) or "saved"))
    db.commit()
    return new


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str = "", brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    rows = notices.notices_for(db, user, ins.MODULE, brand_id=s.brand_id if s.role == "admin" else None,
                               location_id=s.location_id)
    return [notices.notice_out(n, user) for n in rows]


class ReadIn(In):
    location_id: str = ""
    brand_id: str = ""
    ids: list[int] | None = None


@router.post("/alerts/read")
def alerts_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, body.location_id, body.brand_id)
    n = notices.mark_read(db, user, ins.MODULE, body.ids, brand_id=s.brand_id if s.role == "admin" else None,
                          location_id=s.location_id)
    return {"read": n}
