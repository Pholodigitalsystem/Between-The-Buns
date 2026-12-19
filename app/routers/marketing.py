"""Marketing and Social Media (Phase 1 module 13). The rules are in app/marketing.py.

Locations: the 3-month promotion calendar, the post calendar, the print and signage catalog,
special promotion requests, in-store displays, results and the budget tracker. Corporate (admins)
and the social media team work by brand: /api/marketing/...?brand_id=..."""
import csv
import io
import re
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import marketing as mk
from .. import notices
from ..audit import audit
from ..db import get_db
from ..deps import current_user, is_admin
from ..marketing import (ASSET_KINDS, DAY_NAMES, JOB_DONE, JOB_STATUSES, JOB_STEPS, KINDS, PERMITS,
                         PLATFORMS, POST_STATUSES, REQUEST_APPROVED, REQUEST_OPEN, REQUEST_STATUSES,
                         ROLE_NAMES, MkError, leads, money, nice, parse_money, step)
from ..models import (Brand, BoItem, Location, MkAsset, MkCaption, MkCost, MkDisplay, MkFile,
                      MkLoginShare, MkPost, MkPrintItem, MkPrintJob, MkPromotion, MkRequest,
                      MkResult, User, VaultEntry, uid, utcnow)
from ..notify import email_ready
from ..phase1 import is_on

router = APIRouter(prefix="/api/marketing", tags=["marketing"])

MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif",
         b"%PDF": "application/pdf"}
INLINE = ("image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf", "video/mp4",
          "video/quicktime")
FILE_KINDS = ("photo", "media", "asset", "template", "proof", "quote", "consent", "request",
              "display")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LINK = re.compile(r"^https?://\S+$", re.I)


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _fail(e: MkError):
    raise HTTPException(422, str(e))


@dataclass
class Scope:
    brand_id: str
    location_id: str | None
    role: str  # admin | social | owner | manager | supervisor | staff


def _scope(db: Session, user: User, location_id: str = "", brand_id: str = "") -> Scope:
    """Corporate and the social media team work by brand; everyone else by location."""
    if brand_id:
        role = mk.brand_role(db, user, brand_id)
        _need(bool(role), "Marketing is not on for this brand", 404)
        return Scope(brand_id, None, role)
    role = mk.role_at(db, user, location_id)
    _need(bool(role), "Marketing is not on at this location", 404)
    return Scope(db.get(Location, location_id).brand_id, location_id, role)


def _corp(s: Scope) -> None:
    _need(s.role == "admin", "Only Corporate can do this")


def _brand_side(s: Scope) -> None:
    _need(s.role in ("admin", "social"), "Only Corporate and the social media team can do this")


def _lead(s: Scope) -> None:
    _need(leads(s.role), "Only the location's managers and owners can do this")


def _loc_name(db: Session, location_id: str | None) -> str:
    loc = db.get(Location, location_id) if location_id else None
    return loc.name if loc else "All locations"


def _file_url(file_id: str | None) -> str | None:
    return f"/api/marketing/files/{file_id}" if file_id else None


def _use_files(db: Session, user: User, ids: list[str], brand_id: str, kinds: tuple | None = None) -> list[str]:
    """Files someone uploaded become part of a post, request, asset...; only the uploader's own,
    from the same brand."""
    out = []
    for i in list(dict.fromkeys(ids or []))[:12]:
        f = db.get(MkFile, i)
        if not f or f.brand_id != brand_id or (not f.used and f.created_by != user.id):
            raise HTTPException(422, "Upload the file again")
        if kinds and f.kind not in kinds:
            raise HTTPException(422, "That file cannot be used here")
        f.used = True
        out.append(f.id)
    return out


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    brands = [{"id": b, "name": db.get(Brand, b).name} for b in mk.brand_ids(db, user)]
    locs = []
    for i in mk.location_ids(db, user):
        loc = db.get(Location, i)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "brand_name": db.get(Brand, loc.brand_id).name, "role": mk.role_at(db, user, i)})
    locs.sort(key=lambda x: (x["brand_name"], x["name"]))
    return {"is_admin": mk.is_corp(user), "is_team": mk.is_team(user), "brands": brands,
            "locations": locs}


def _meta(db: Session, brand_id: str) -> dict:
    st = mk.settings(db, brand_id)
    return {"kinds": KINDS, "platforms": PLATFORMS, "post_statuses": POST_STATUSES,
            "request_statuses": REQUEST_STATUSES, "job_statuses": JOB_STATUSES, "permits": PERMITS,
            "asset_kinds": ASSET_KINDS, "types": st.types or [], "day_names": DAY_NAMES,
            "local_days": st.local_days or [], "brand_check": st.brand_check or [],
            "lead_months": st.lead_months, "answer_days": st.answer_days,
            "roles": ROLE_NAMES, "email_ready": email_ready()}


def _can(s: Scope, db: Session, user: User) -> dict:
    corp, team, lead = s.role == "admin", s.role == "social", leads(s.role)
    owner = s.role == "owner"
    approver = bool(s.location_id) and lead and user.id in {u.id for u in mk.cost_approvers(db, s.location_id)}
    return {"plan": corp, "posts": corp or team or lead, "make_posts": corp or team,
            "local_posts": lead, "print": corp or lead, "request": lead, "requests": corp or team or lead,
            "assets": corp or team or lead, "add_assets": corp or team, "costs": corp or owner,
            "results": corp or owner, "enter_results": lead, "reports": corp or owner,
            "settings": corp, "logins": owner or team, "approve_costs": approver}


@router.get("/home")
def home(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    can = _can(s, db, user)
    counts = {"alerts": len(notices.notices_for(db, user, mk.MODULE, brand_id=s.brand_id if not s.location_id else None,
                                                location_id=s.location_id, unread_only=True))}
    if s.role == "admin":
        counts["requests"] = len(list(db.scalars(select(MkRequest.id).where(
            MkRequest.brand_id == s.brand_id, MkRequest.status.in_(REQUEST_OPEN)))))
        counts["review"] = len(list(db.scalars(select(MkPost.id).where(
            MkPost.brand_id == s.brand_id, MkPost.status == "review"))))
        counts["changes"] = len(list(db.scalars(select(MkPost.id).where(
            MkPost.brand_id == s.brand_id, MkPost.change_open.is_(True)))))
        counts["print"] = len(list(db.scalars(select(MkPrintJob.id).where(
            MkPrintJob.brand_id == s.brand_id, MkPrintJob.status.in_(("requested", "cost_ok"))))))
        counts["assets"] = len(list(db.scalars(select(MkAsset.id).where(
            MkAsset.brand_id == s.brand_id, MkAsset.current.is_(True), MkAsset.approved.is_(False)))))
    elif s.role == "social":
        counts["drafts"] = len(list(db.scalars(select(MkPost.id).where(
            MkPost.brand_id == s.brand_id, MkPost.kind == "brand",
            MkPost.status.in_(("draft", "approved"))))))
        counts["changes"] = len(list(db.scalars(select(MkPost.id).where(
            MkPost.brand_id == s.brand_id, MkPost.change_open.is_(True)))))
    elif leads(s.role):
        counts["print"] = len(list(db.scalars(select(MkPrintJob.id).where(
            MkPrintJob.location_id == s.location_id, MkPrintJob.status.in_(("quoted",)))))) \
            if can["approve_costs"] else 0
        counts["requests"] = len(list(db.scalars(select(MkRequest.id).where(
            MkRequest.location_id == s.location_id, MkRequest.status == "review"))))
    out = {"role": s.role, "role_name": ROLE_NAMES.get(s.role, s.role), "can": can,
           "counts": counts, "brand": {"id": s.brand_id, "name": db.get(Brand, s.brand_id).name},
           **_meta(db, s.brand_id)}
    if s.location_id:
        loc = db.get(Location, s.location_id)
        out["location"] = {"id": loc.id, "name": loc.name, "city": loc.city,
                           "address": ", ".join(x for x in (loc.address, loc.city, loc.province) if x)}
        out["today"] = mk.loc_today(db, loc.id).isoformat()
        out["vault_on"] = is_on(db, loc.id, "login_vault")
        out["branding_on"] = is_on(db, loc.id, "branding_orders")
    else:
        out["locations"] = [{"id": loc.id, "name": loc.name, "city": loc.city}
                            for loc in mk.brand_locations(db, s.brand_id)]
        out["today"] = mk.brand_today(db, s.brand_id).isoformat()
    db.commit()
    return out


# ----------------------------------------------------------------------------- promotions

def promo_brief(p: MkPromotion, db: Session) -> dict:
    return {"id": p.id, "kind": p.kind, "kind_name": KINDS.get(p.kind, ""), "name": p.name,
            "type": p.ptype, "start_date": _iso(p.start_date), "end_date": _iso(p.end_date),
            "offer": p.offer, "published": p.published, "request_id": p.request_id,
            "location_ids": p.location_ids or [],
            "where": "All locations" if not p.location_ids else
            ", ".join(_loc_name(db, i) for i in p.location_ids)}


def _promos(db: Session, s: Scope, start: date | None = None, end: date | None = None,
            kinds: tuple = ("promotion", "holiday", "event", "blackout")) -> list[MkPromotion]:
    q = select(MkPromotion).where(MkPromotion.brand_id == s.brand_id, MkPromotion.kind.in_(kinds))
    if start:
        q = q.where(MkPromotion.end_date >= start)
    if end:
        q = q.where(MkPromotion.start_date <= end)
    rows = db.scalars(q.order_by(MkPromotion.start_date, MkPromotion.name))
    if s.role in ("staff", "supervisor"):
        return [p for p in rows if p.kind == "promotion" and mk.promotion_visible(p, s.role, s.location_id)]
    return [p for p in rows if mk.promotion_visible(p, s.role, s.location_id)]


@router.get("/calendar")
def calendar(start: date, end: date, location_id: str = "", brand_id: str = "",
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The 3-month promotion calendar and the post calendar, with holidays and the location days
    (SOP 4 and 5). Staff see the promotions only."""
    s = _scope(db, user, location_id, brand_id)
    _need((end - start).days <= 400, "Choose up to a year", 422)
    out = {"promotions": [promo_brief(p, db) for p in _promos(db, s, start, end)],
           "holidays": mk.holidays_between(start, end), "posts": [],
           "local_days": mk.settings(db, s.brand_id).local_days or []}
    if s.role not in ("staff", "supervisor"):
        q = select(MkPost).where(MkPost.brand_id == s.brand_id, MkPost.post_date >= start,
                                 MkPost.post_date <= end).order_by(MkPost.post_date, MkPost.post_time)
        out["posts"] = [post_brief(p, db) for p in db.scalars(q) if mk.post_visible(p, s.role, s.location_id)]
    return out


@router.get("/promotions")
def list_promotions(location_id: str = "", brand_id: str = "", show: str = "upcoming",
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    today = mk.loc_today(db, s.location_id) if s.location_id else mk.brand_today(db, s.brand_id)
    rows = _promos(db, s, kinds=("promotion",))
    if show == "current":
        rows = [p for p in rows if p.start_date <= today <= p.end_date]
    elif show == "upcoming":
        rows = [p for p in rows if p.end_date >= today]
    elif show == "past":
        rows = [p for p in rows if p.end_date < today][::-1]
    elif show == "draft":
        rows = [p for p in rows if not p.published]
    return [promo_brief(p, db) for p in rows]


def _display_out(d: MkDisplay | None) -> dict | None:
    if not d:
        return None
    return {"location_id": d.location_id, "up_at": _iso(d.up_at), "up_by": d.up_by,
            "down_at": _iso(d.down_at), "down_by": d.down_by, "note": d.note,
            "photos": [_file_url(i) for i in d.photo_ids or []]}


def _cost_out(db: Session, c: MkCost) -> dict:
    p = db.get(MkPromotion, c.promotion_id) if c.promotion_id else None
    return {"id": c.id, "promotion_id": c.promotion_id, "promotion": p.name if p else "",
            "location_id": c.location_id, "location": _loc_name(db, c.location_id), "what": c.what,
            "amount": money(c.amount_cents), "amount_cents": c.amount_cents, "paid_by": c.paid_by,
            "spent_on": _iso(c.spent_on), "source": c.source, "by": c.created_by_name}


def promo_out(db: Session, p: MkPromotion, s: Scope) -> dict:
    out = {**promo_brief(p, db), "items": p.items, "rules": p.rules, "exclusions": p.exclusions,
           "review_link": p.review_link, "stock_items": p.stock_items, "notes": p.notes,
           "published_at": _iso(p.published_at), "created_by_name": p.created_by_name}
    if s.role in ("staff", "supervisor") or p.kind != "promotion":
        return out
    posts = db.scalars(select(MkPost).where(MkPost.promotion_id == p.id).order_by(MkPost.post_date))
    out["posts"] = [post_brief(x, db) for x in posts if mk.post_visible(x, s.role, s.location_id)]
    if s.role == "admin" or leads(s.role):
        q = select(MkPrintJob).where(MkPrintJob.promotion_id == p.id)
        if s.location_id:
            q = q.where(MkPrintJob.location_id == s.location_id)
        out["print_jobs"] = [job_brief(db, j) for j in db.scalars(q)]
        dq = select(MkDisplay).where(MkDisplay.promotion_id == p.id)
        rq = select(MkResult).where(MkResult.promotion_id == p.id)
        if s.location_id:
            dq, rq = dq.where(MkDisplay.location_id == s.location_id), rq.where(MkResult.location_id == s.location_id)
        out["displays"] = [{**_display_out(d), "location": _loc_name(db, d.location_id)} for d in db.scalars(dq)]
        out["results"] = [{"location_id": r.location_id, "location": _loc_name(db, r.location_id),
                           "redeemed": r.redeemed, "note": r.note, "by": r.by_name, "at": _iso(r.at)}
                          for r in db.scalars(rq)]
    if s.role in ("admin", "owner"):
        cq = select(MkCost).where(MkCost.promotion_id == p.id)
        if s.role == "owner":
            cq = cq.where(MkCost.location_id == s.location_id)
        costs = list(db.scalars(cq.order_by(MkCost.spent_on)))
        out["costs"] = [_cost_out(db, c) for c in costs]
        out["spent"] = money(sum(c.amount_cents for c in costs))
    if p.request_id:
        r = db.get(MkRequest, p.request_id)
        if r and mk.request_visible(r, s.role, s.location_id):
            out["request"] = {"id": r.id, "number": r.number, "status": r.status}
    if s.role == "admin":
        out["clashes"] = mk.clashes(db, p.brand_id, p.start_date, p.end_date, p.location_ids or [], exclude=p.id)
        out["shift_log_on"] = any(is_on(db, loc.id, "shift_log") for loc in mk.brand_locations(db, p.brand_id)
                                  if mk.for_location(p, loc.id))
    return out


def _promo(db: Session, user: User, pid: str, location_id: str, brand_id: str) -> tuple[MkPromotion, Scope]:
    s = _scope(db, user, location_id, brand_id)
    p = db.get(MkPromotion, pid)
    _need(bool(p) and p.brand_id == s.brand_id and mk.promotion_visible(p, s.role, s.location_id)
          and not (s.role in ("staff", "supervisor") and p.kind != "promotion"), "Promotion not found", 404)
    return p, s


@router.get("/promotions/{pid}")
def get_promotion(pid: str, location_id: str = "", brand_id: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, s = _promo(db, user, pid, location_id, brand_id)
    return promo_out(db, p, s)


class PromoIn(In):
    kind: str = "promotion"
    name: str = Field(min_length=1, max_length=200)
    ptype: str = Field("", max_length=60)
    start_date: date
    end_date: date
    offer: str = Field("", max_length=2000)
    items: str = Field("", max_length=4000)
    rules: str = Field("", max_length=4000)
    exclusions: str = Field("", max_length=2000)
    location_ids: list[str] = []
    review_link: str = Field("", max_length=500)
    stock_items: str = Field("", max_length=2000)
    notes: str = Field("", max_length=4000)


def _apply_promo(db: Session, p: MkPromotion, body: PromoIn, brand_id: str) -> None:
    if body.kind not in KINDS:
        raise HTTPException(422, "Choose what it is")
    if body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    if body.review_link and not LINK.match(body.review_link):
        raise HTTPException(422, "The review link must start with https://")
    ok = {loc.id for loc in mk.brand_locations(db, brand_id)}
    ids = list(dict.fromkeys(body.location_ids))
    if any(i not in ok for i in ids):
        raise HTTPException(422, "Choose locations where Marketing is on")
    for k in ("kind", "name", "ptype", "start_date", "end_date", "offer", "items", "rules",
              "exclusions", "review_link", "stock_items", "notes"):
        setattr(p, k, getattr(body, k))
    p.location_ids = ids
    p.updated_at = utcnow()


@router.post("/promotions")
def add_promotion(body: PromoIn, brand_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    p = MkPromotion(brand_id=s.brand_id, created_by=user.id, created_by_name=mk.who(user),
                    published=body.kind != "promotion")
    _apply_promo(db, p, body, s.brand_id)
    if p.published:
        p.published_at = utcnow()
    db.add(p)
    db.flush()
    audit(db, user, "create", "mk_promotion", p.id, f"{KINDS[p.kind]} added: {p.name}")
    db.commit()
    return promo_out(db, p, s)


@router.put("/promotions/{pid}")
def edit_promotion(pid: str, body: PromoIn, brand_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    p, s = _promo(db, user, pid, "", brand_id)
    _corp(s)
    before = {"name": p.name, "dates": f"{p.start_date} to {p.end_date}", "offer": p.offer}
    _apply_promo(db, p, body, s.brand_id)
    audit(db, user, "update", "mk_promotion", p.id, f"{KINDS[p.kind]} changed: {p.name}", old=before,
          new={"name": p.name, "dates": f"{p.start_date} to {p.end_date}", "offer": p.offer})
    if p.published and p.kind == "promotion":
        for loc in mk.brand_locations(db, p.brand_id):
            if mk.for_location(p, loc.id):
                mk.tell(db, p.brand_id, loc.id, mk.managers_of(db, loc.id), "promotion",
                        f"{p.name} was changed by Corporate ({nice(p.start_date)} to {nice(p.end_date)}).",
                        mk.link_loc(loc.id, "promotion", p.id))
    db.commit()
    return promo_out(db, p, s)


class PublishIn(In):
    on: bool = True
    announce: bool = False


@router.post("/promotions/{pid}/publish")
def publish(pid: str, body: PublishIn, brand_id: str, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Locations see a promotion only once Corporate publishes it (SOP 4.5). It can also go to the
    Announcements channel of the Shift Log, where that is on."""
    p, s = _promo(db, user, pid, "", brand_id)
    _corp(s)
    _need(p.kind == "promotion", "Only promotions are published", 422)
    p.published = body.on
    p.published_at = utcnow() if body.on else None
    p.updated_at = utcnow()
    locs = [loc for loc in mk.brand_locations(db, p.brand_id) if mk.for_location(p, loc.id)]
    if body.on:
        when = f"{nice(p.start_date)} to {nice(p.end_date)}"
        for loc in locs:
            mk.tell(db, p.brand_id, loc.id, mk.managers_of(db, loc.id) + mk.owners_of(db, loc.id),
                    "promotion", f"New on the promotion calendar: {p.name}, {when}. {p.offer}".strip(),
                    mk.link_loc(loc.id, "promotion", p.id), key=f"mk-pub:{p.id}:{loc.id}")
        mk.tell(db, p.brand_id, None, mk.team_of(db, p.brand_id), "promotion",
                f"New on the promotion calendar: {p.name}, {when}.",
                mk.link_brand(p.brand_id, "promotion", p.id), key=f"mk-pub:{p.id}:team")
        shift = [loc.id for loc in locs if is_on(db, loc.id, "shift_log")]
        if body.announce and shift:
            from .shift_log import announce
            announce(db, user, p.brand_id, shift,
                     f"New promotion: {p.name}\n{when}\n{p.offer}\n{p.rules}".strip(), True,
                     source="marketing")
    audit(db, user, "publish" if body.on else "unpublish", "mk_promotion", p.id,
          f"{'Published' if body.on else 'Taken off the calendar'}: {p.name}")
    db.commit()
    return promo_out(db, p, s)


@router.delete("/promotions/{pid}")
def delete_promotion(pid: str, brand_id: str, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    p, s = _promo(db, user, pid, "", brand_id)
    _corp(s)
    _need(not (p.kind == "promotion" and p.published), "Take it off the calendar first", 409)
    _need(not p.request_id, "This promotion comes from a location's request", 409)
    for post in db.scalars(select(MkPost).where(MkPost.promotion_id == p.id)):
        post.promotion_id = None
    db.query(MkDisplay).filter(MkDisplay.promotion_id == p.id).delete()
    db.query(MkResult).filter(MkResult.promotion_id == p.id).delete()
    audit(db, user, "delete", "mk_promotion", p.id, f"{KINDS[p.kind]} removed: {p.name}")
    db.delete(p)
    db.commit()
    return {"ok": True}


class DisplayIn(In):
    step: str  # up | down
    photo_ids: list[str] = []
    note: str = Field("", max_length=1000)


@router.post("/promotions/{pid}/display")
def display(pid: str, body: DisplayIn, location_id: str, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """The in-store display checklist: materials up on the start date and down on the end date,
    with photos for Corporate (SOP 10.5 and 14.4)."""
    p, s = _promo(db, user, pid, location_id, "")
    _lead(s)
    _need(p.kind == "promotion", "Not a promotion", 422)
    d = db.scalar(select(MkDisplay).where(MkDisplay.promotion_id == p.id, MkDisplay.location_id == s.location_id))
    if not d:
        d = MkDisplay(promotion_id=p.id, location_id=s.location_id, photo_ids=[])
        db.add(d)
    now = utcnow()
    if body.step == "up":
        d.up_at, d.up_by = now, mk.who(user)
    elif body.step == "down":
        _need(bool(d.up_at), "Tick that the materials were put up first", 409)
        d.down_at, d.down_by = now, mk.who(user)
    elif body.step != "photo":
        raise HTTPException(422, "Unknown step")
    d.photo_ids = list(d.photo_ids or []) + _use_files(db, user, body.photo_ids, s.brand_id, ("display", "photo"))
    if body.note:
        d.note = body.note
    if body.photo_ids:
        mk.tell_corporate(db, s.brand_id, s.location_id, "display",
                          f"{_loc_name(db, s.location_id)} added {len(body.photo_ids)} display photo(s) for {p.name}.",
                          mk.link_brand(s.brand_id, "promotion", p.id))
    db.commit()
    return promo_out(db, p, s)


class ResultIn(In):
    redeemed: int | None = Field(None, ge=0, le=10_000_000)
    note: str = Field("", max_length=2000)


@router.put("/promotions/{pid}/result")
def result(pid: str, body: ResultIn, location_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """After a promotion, the manager enters how it went (SOP 11.1)."""
    p, s = _promo(db, user, pid, location_id, "")
    _lead(s)
    _need(p.start_date <= mk.loc_today(db, s.location_id), "Enter the results once it has started", 409)
    r = db.scalar(select(MkResult).where(MkResult.promotion_id == p.id, MkResult.location_id == s.location_id))
    if not r:
        r = MkResult(promotion_id=p.id, location_id=s.location_id)
        db.add(r)
    r.redeemed, r.note, r.by_name, r.at = body.redeemed, body.note, mk.who(user), utcnow()
    db.commit()
    return promo_out(db, p, s)


# ----------------------------------------------------------------------------- costs

class CostIn(In):
    promotion_id: str | None = None
    location_id: str | None = None
    what: str = Field(min_length=1, max_length=200)
    amount: str
    paid_by: str = "location"
    spent_on: date | None = None


@router.get("/costs")
def list_costs(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """The marketing budget tracker: Corporate sees every location, an owner their locations
    (SOP 14.6)."""
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner"), "Only Corporate and owners see the spending")
    q = select(MkCost).where(MkCost.brand_id == s.brand_id)
    if s.role == "owner":
        q = q.where(MkCost.location_id == s.location_id)
    rows = list(db.scalars(q.order_by(MkCost.spent_on.desc())))
    by_promo: dict[str, dict] = {}
    for c in rows:
        p = db.get(MkPromotion, c.promotion_id) if c.promotion_id else None
        key = c.promotion_id or ""
        r = by_promo.setdefault(key, {"promotion_id": c.promotion_id, "promotion": p.name if p else "Not linked to a promotion",
                                      "location": 0, "corporate": 0})
        r["corporate" if c.paid_by == "corporate" else "location"] += c.amount_cents
    return {"rows": [_cost_out(db, c) for c in rows],
            "by_promotion": [{**r, "location": money(r["location"]), "corporate": money(r["corporate"]),
                              "total": money(r["location"] + r["corporate"])} for r in by_promo.values()],
            "total": money(sum(c.amount_cents for c in rows))}


@router.post("/costs")
def add_cost(body: CostIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner"), "Only Corporate and owners add spending")
    try:
        cents = parse_money(body.amount)
    except MkError as e:
        _fail(e)
    target = s.location_id if s.role == "owner" else body.location_id
    if target:
        loc = db.get(Location, target)
        _need(bool(loc) and loc.brand_id == s.brand_id, "Location not found", 404)
    if body.promotion_id:
        p = db.get(MkPromotion, body.promotion_id)
        _need(bool(p) and p.brand_id == s.brand_id and mk.promotion_visible(p, s.role, s.location_id),
              "Promotion not found", 404)
    c = MkCost(brand_id=s.brand_id, promotion_id=body.promotion_id, location_id=target, what=body.what,
               amount_cents=cents, paid_by="corporate" if s.role == "admin" and body.paid_by == "corporate" else "location",
               spent_on=body.spent_on or utcnow().date(), created_by_name=mk.who(user))
    db.add(c)
    db.flush()
    audit(db, user, "create", "mk_cost", c.id, f"Marketing spend {money(cents)}: {body.what}", location_id=target)
    db.commit()
    return _cost_out(db, c)


@router.delete("/costs/{cid}")
def delete_cost(cid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    c = db.get(MkCost, cid)
    _need(bool(c) and c.brand_id == s.brand_id, "Not found", 404)
    _need(s.role == "admin" or (s.role == "owner" and c.location_id == s.location_id and not c.source),
          "Only Corporate can remove this")
    audit(db, user, "delete", "mk_cost", c.id, f"Marketing spend removed: {c.what} {money(c.amount_cents)}",
          location_id=c.location_id)
    db.delete(c)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- posts

def post_brief(p: MkPost, db: Session) -> dict:
    promo = db.get(MkPromotion, p.promotion_id) if p.promotion_id else None
    media = p.media or []
    first = next((m for m in media if m.get("file_id")), None)
    return {"id": p.id, "kind": p.kind, "platform": p.platform, "platform_name": PLATFORMS.get(p.platform, ""),
            "post_date": _iso(p.post_date), "post_time": p.post_time, "status": p.status,
            "status_name": POST_STATUSES.get(p.status, p.status), "caption": p.caption[:160],
            "location_id": p.location_id, "location": _loc_name(db, p.location_id),
            "promotion_id": p.promotion_id, "promotion": promo.name if promo else "",
            "change_open": p.change_open, "thumb": _file_url(first["file_id"]) if first else None,
            "media_count": len(media)}


def _post_editor(s: Scope, p: MkPost) -> bool:
    if s.role == "admin":
        return True
    if p.kind == "brand":
        return s.role == "social"
    return leads(s.role) and p.location_id == s.location_id


def post_out(db: Session, p: MkPost, s: Scope) -> dict:
    editor = _post_editor(s, p)
    corp, team = s.role == "admin", s.role == "social"
    check_items = mk.settings(db, p.brand_id).brand_check or []
    return {**post_brief(p, db), "caption": p.caption, "hashtags": p.hashtags,
            "media": [{"file_id": m.get("file_id"), "url": _file_url(m.get("file_id")), "link": m.get("link", ""),
                       "type": m.get("type", "")} for m in p.media or []],
            "check": p.check or {}, "check_items": check_items, "has_people": p.has_people,
            "consent": {**p.consent, "file": _file_url(p.consent.get("file_id"))} if p.consent else None,
            "notes": p.notes or [], "results": p.results, "timeline": p.timeline or [],
            "created_by_name": p.created_by_name,
            "can": {"edit": editor and p.status != "posted",
                    "review": editor and p.status == "draft",
                    "approve": corp and p.status == "review",
                    "send_back": corp and p.status in ("review", "approved", "scheduled"),
                    "schedule": (corp or team) and p.kind == "brand" and p.status == "approved",
                    "posted": ((corp or team) and p.kind == "brand" and p.status in ("approved", "scheduled"))
                    or (p.kind == "local" and editor and p.status == "approved"),
                    "note": s.role in ("admin", "social") or leads(s.role),
                    "change_done": (corp or team) and p.change_open,
                    "results": (corp or team or (p.kind == "local" and editor)) and p.status == "posted",
                    "delete": editor and p.status == "draft"}}


def _post(db: Session, user: User, pid: str, location_id: str, brand_id: str) -> tuple[MkPost, Scope]:
    s = _scope(db, user, location_id, brand_id)
    p = db.get(MkPost, pid)
    _need(bool(p) and p.brand_id == s.brand_id and mk.post_visible(p, s.role, s.location_id), "Post not found", 404)
    return p, s


@router.get("/posts")
def list_posts(location_id: str = "", brand_id: str = "", date_from: date | None = None,
               date_to: date | None = None, status: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    q = select(MkPost).where(MkPost.brand_id == s.brand_id)
    if date_from:
        q = q.where(MkPost.post_date >= date_from)
    if date_to:
        q = q.where(MkPost.post_date <= date_to)
    if status == "changes":
        q = q.where(MkPost.change_open.is_(True))
    elif status:
        q = q.where(MkPost.status == status)
    rows = db.scalars(q.order_by(MkPost.post_date, MkPost.post_time).limit(500))
    return [post_brief(p, db) for p in rows if mk.post_visible(p, s.role, s.location_id)]


@router.get("/posts/{pid}")
def get_post(pid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    p, s = _post(db, user, pid, location_id, brand_id)
    return post_out(db, p, s)


class Media(In):
    file_id: str | None = None
    link: str = Field("", max_length=500)


class PostIn(In):
    platform: str = "facebook"
    location_id: str | None = None  # for the team: one location, or all
    promotion_id: str | None = None
    post_date: date
    post_time: str = Field("", max_length=5)
    caption: str = Field("", max_length=5000)
    hashtags: str = Field("", max_length=1000)
    media: list[Media] = Field(default_factory=list, max_length=10)
    has_people: bool = False


def _apply_post(db: Session, user: User, p: MkPost, body: PostIn, s: Scope) -> None:
    if body.platform not in PLATFORMS:
        raise HTTPException(422, "Choose the platform")
    if body.post_time and not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", body.post_time):
        raise HTTPException(422, "Write the time as 09:30")
    if p.kind == "local":
        days = mk.settings(db, s.brand_id).local_days or []
        _need(body.post_date.weekday() in days,
              "Locations post their own content on the location days only: "
              + (", ".join(DAY_NAMES[d] for d in days) or "Corporate has not chosen any yet"), 422)
    else:
        target = body.location_id or None
        if target:
            _need(target in {loc.id for loc in mk.brand_locations(db, s.brand_id)}, "Location not found", 422)
        p.location_id = target
    if body.promotion_id:
        promo = db.get(MkPromotion, body.promotion_id)
        _need(bool(promo) and promo.brand_id == s.brand_id and mk.promotion_visible(promo, s.role, s.location_id),
              "Promotion not found", 422)
    media = []
    for m in body.media:
        if m.file_id:
            f = db.get(MkFile, m.file_id)
            _need(bool(f) and f.brand_id == s.brand_id, "Upload the picture again", 422)
            if not f.used:
                _use_files(db, user, [f.id], s.brand_id)
            media.append({"file_id": f.id, "type": f.content_type})
        elif m.link:
            _need(bool(LINK.match(m.link)), "A video link must start with https://", 422)
            media.append({"link": m.link, "type": "link"})
    p.platform, p.promotion_id, p.post_date, p.post_time = body.platform, body.promotion_id, body.post_date, body.post_time
    p.caption, p.hashtags, p.media, p.has_people = body.caption, body.hashtags, media, body.has_people
    p.updated_at = utcnow()


@router.post("/posts")
def add_post(body: PostIn, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """The social media team (and Corporate) make the brand's posts; a manager or owner makes
    their location's own post for a location day (SOP 5)."""
    s = _scope(db, user, location_id, brand_id)
    if s.role in ("admin", "social"):
        p = MkPost(brand_id=s.brand_id, kind="brand")
    else:
        _lead(s)
        p = MkPost(brand_id=s.brand_id, kind="local", location_id=s.location_id)
    p.created_by, p.created_by_name, p.status = user.id, mk.who(user), "draft"
    _apply_post(db, user, p, body, s)
    step(p, "draft", user, "Made")
    db.add(p)
    db.flush()
    audit(db, user, "create", "mk_post", p.id, f"{PLATFORMS[p.platform]} post for {p.post_date} made",
          location_id=p.location_id)
    db.commit()
    return post_out(db, p, s)


@router.put("/posts/{pid}")
def edit_post(pid: str, body: PostIn, location_id: str = "", brand_id: str = "",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, s = _post(db, user, pid, location_id, brand_id)
    _need(_post_editor(s, p), "You cannot change this post")
    _need(p.status != "posted", "It is posted already", 409)
    was = p.status
    _apply_post(db, user, p, body, s)
    if was in ("approved", "scheduled") and s.role != "admin":
        # A change after approval needs Corporate's approval again
        p.status = "review"
        p.check = {}
        step(p, "review", user, "Changed after approval: needs approval again")
        mk.tell_corporate(db, p.brand_id, p.location_id, "post_review",
                          f"A {PLATFORMS[p.platform]} post for {nice(p.post_date)} was changed and needs approval again.",
                          mk.link_brand(p.brand_id, "post", p.id))
    audit(db, user, "update", "mk_post", p.id, f"{PLATFORMS[p.platform]} post for {p.post_date} changed",
          location_id=p.location_id)
    db.commit()
    return post_out(db, p, s)


class PostStep(In):
    status: str
    note: str = Field("", max_length=2000)
    check: dict[str, bool] = {}


@router.post("/posts/{pid}/status")
def post_status(pid: str, body: PostStep, location_id: str = "", brand_id: str = "",
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Draft → In review → Approved (Corporate, after the brand check) → Scheduled → Posted
    (SOP 5.3 and 5.4)."""
    p, s = _post(db, user, pid, location_id, brand_id)
    c = post_out(db, p, s)["can"]
    to = body.status
    what = f"{PLATFORMS[p.platform]} post for {nice(p.post_date)}"
    link_corp = mk.link_brand(p.brand_id, "post", p.id)
    link_loc = mk.link_loc(p.location_id, "post", p.id) if p.location_id else link_corp
    if to == "review":
        _need(c["review"], "It cannot be sent for review now", 409)
        _need(bool(p.caption.strip() or p.media), "Add the caption or a picture first", 422)
        mk.tell_corporate(db, p.brand_id, p.location_id, "post_review",
                          f"Ready for review: {what}" + (f" from {_loc_name(db, p.location_id)}" if p.kind == "local" else "")
                          + ".", link_corp)
    elif to == "approved":
        _need(c["approve"], "It is not waiting for approval", 409)
        items = mk.settings(db, p.brand_id).brand_check or []
        missing = [i for i in items if not body.check.get(i)]
        _need(not missing, "Tick every line of the brand check: " + "; ".join(missing), 422)
        _need(not p.has_people or bool(p.consent), "People are in the picture: record their consent first", 422)
        p.check = {**{i: True for i in items}, "_by": mk.who(user), "_at": utcnow().isoformat()}
        users = mk.team_of(db, p.brand_id) if p.kind == "brand" else mk.people_at(db, p.location_id, ("owner", "manager"))
        mk.tell(db, p.brand_id, p.location_id, users, "post_approved",
                f"Approved by Corporate: {what}." + (" Post it on your page on the day." if p.kind == "local" else ""),
                link_corp if p.kind == "brand" else link_loc)
    elif to == "draft":
        _need(c["send_back"], "It cannot be sent back now", 409)
        _need(bool(body.note), "Write what needs to change", 422)
        p.check = {}
        users = mk.team_of(db, p.brand_id) if p.kind == "brand" else mk.people_at(db, p.location_id, ("owner", "manager"))
        mk.tell(db, p.brand_id, p.location_id, users, "post_back", f"Sent back by Corporate: {what}. {body.note}",
                link_corp if p.kind == "brand" else link_loc)
    elif to == "scheduled":
        _need(c["schedule"], "It must be approved first", 409)
        if p.promotion_id:
            promo = db.get(MkPromotion, p.promotion_id)
            r = db.get(MkRequest, promo.request_id) if promo and promo.request_id else None
            if r and r.status in ("approved", "changed"):
                r.status = "scheduled"
                step(r, "scheduled", user, "A post is scheduled")
    elif to == "posted":
        _need(c["posted"], "It must be approved first", 409)
    else:
        raise HTTPException(422, "Unknown status")
    p.status = to
    p.updated_at = utcnow()
    step(p, to, user, body.note)
    audit(db, user, "status", "mk_post", p.id, f"{what}: {POST_STATUSES[to]}", location_id=p.location_id)
    db.commit()
    return post_out(db, p, s)


class NoteIn(In):
    text: str = Field(min_length=1, max_length=2000)
    change: bool = False


@router.post("/posts/{pid}/notes")
def post_note(pid: str, body: NoteIn, location_id: str = "", brand_id: str = "",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Locations add notes or ask for a change, for example a wrong offer (SOP 5.5)."""
    p, s = _post(db, user, pid, location_id, brand_id)
    _need(post_out(db, p, s)["can"]["note"], "You cannot add notes here")
    p.notes = list(p.notes or []) + [{"by": mk.who(user), "role": ROLE_NAMES.get(s.role, s.role),
                                      "location": _loc_name(db, s.location_id) if s.location_id else "",
                                      "at": utcnow().isoformat(), "text": body.text, "change": body.change}]
    what = f"{PLATFORMS[p.platform]} post for {nice(p.post_date)}"
    if body.change:
        p.change_open = True
        msg = f"Change asked on the {what}" + (f" by {_loc_name(db, s.location_id)}" if s.location_id else "") + f": {body.text}"
        mk.tell_corporate(db, p.brand_id, s.location_id, "post_change", msg, mk.link_brand(p.brand_id, "post", p.id))
        if p.kind == "brand":
            mk.tell(db, p.brand_id, None, mk.team_of(db, p.brand_id), "post_change", msg,
                    mk.link_brand(p.brand_id, "post", p.id), skip=user.id)
    db.commit()
    return post_out(db, p, s)


@router.post("/posts/{pid}/change-done")
def change_done(pid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, s = _post(db, user, pid, "", brand_id)
    _brand_side(s)
    p.change_open = False
    p.notes = list(p.notes or []) + [{"by": mk.who(user), "role": ROLE_NAMES[s.role], "at": utcnow().isoformat(),
                                      "text": "The change is done", "change": False}]
    db.commit()
    return post_out(db, p, s)


class ConsentIn(In):
    has_people: bool = True
    names: str = Field("", max_length=1000)
    how: str = Field("", max_length=200)
    given_on: date | None = None
    file_id: str | None = None


def _consent(db: Session, user: User, body: ConsentIn, brand_id: str) -> dict | None:
    """Photo consent: a record that the people in a photo agreed, before it is posted (SOP 14.7)."""
    if not body.has_people:
        return None
    _need(bool(body.names and body.how), "Write who is in the photo and how they agreed", 422)
    fid = _use_files(db, user, [body.file_id], brand_id)[0] if body.file_id else None
    return {"names": body.names, "how": body.how, "given_on": _iso(body.given_on), "file_id": fid,
            "by": mk.who(user), "at": utcnow().isoformat()}


@router.post("/posts/{pid}/consent")
def post_consent(pid: str, body: ConsentIn, location_id: str = "", brand_id: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, s = _post(db, user, pid, location_id, brand_id)
    _need(_post_editor(s, p), "You cannot change this post")
    p.has_people = body.has_people
    p.consent = _consent(db, user, body, s.brand_id)
    audit(db, user, "consent", "mk_post", p.id, f"Photo consent recorded: {body.names}"[:250] if p.consent
          else "No people in the photos", location_id=p.location_id)
    db.commit()
    return post_out(db, p, s)


class PostResults(In):
    reach: int | None = Field(None, ge=0)
    likes: int | None = Field(None, ge=0)
    comments: int | None = Field(None, ge=0)
    shares: int | None = Field(None, ge=0)
    clicks: int | None = Field(None, ge=0)
    note: str = Field("", max_length=1000)


@router.post("/posts/{pid}/results")
def post_results(pid: str, body: PostResults, location_id: str = "", brand_id: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The social media team enters reach, likes, comments, shares and clicks (SOP 11.2)."""
    p, s = _post(db, user, pid, location_id, brand_id)
    _need(post_out(db, p, s)["can"]["results"], "Results are entered once it is posted", 409)
    p.results = {**body.model_dump(), "by": mk.who(user), "at": utcnow().isoformat()}
    db.commit()
    return post_out(db, p, s)


@router.delete("/posts/{pid}")
def delete_post(pid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    p, s = _post(db, user, pid, location_id, brand_id)
    _need(post_out(db, p, s)["can"]["delete"], "Only a draft can be removed", 409)
    audit(db, user, "delete", "mk_post", p.id, f"{PLATFORMS[p.platform]} post for {p.post_date} removed",
          location_id=p.location_id)
    db.delete(p)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- caption templates

class CaptionIn(In):
    name: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=5000)


@router.get("/captions")
def list_captions(location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "social") or leads(s.role), "Not for your role")
    return [{"id": c.id, "name": c.name, "text": c.text, "updated_by": c.updated_by}
            for c in db.scalars(select(MkCaption).where(MkCaption.brand_id == s.brand_id).order_by(MkCaption.name))]


@router.post("/captions")
def add_caption(body: CaptionIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    c = MkCaption(brand_id=s.brand_id, name=body.name, text=body.text, updated_by=mk.who(user))
    db.add(c)
    db.commit()
    return {"id": c.id}


@router.put("/captions/{cid}")
def edit_caption(cid: str, body: CaptionIn, brand_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    c = db.get(MkCaption, cid)
    _need(bool(c) and c.brand_id == s.brand_id, "Not found", 404)
    c.name, c.text, c.updated_by, c.updated_at = body.name, body.text, mk.who(user), utcnow()
    db.commit()
    return {"id": c.id}


@router.delete("/captions/{cid}")
def delete_caption(cid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    c = db.get(MkCaption, cid)
    _need(bool(c) and c.brand_id == s.brand_id, "Not found", 404)
    db.delete(c)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload(request: Request, kind: str = "photo", location_id: str = "", brand_id: str = "",
                 name: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A picture, a short video, a PDF or a design file, up to 4 MB."""
    _need(kind in FILE_KINDS, "Unknown kind of file", 422)
    s = await run_in_threadpool(_scope, db, user, location_id, brand_id)
    _need(s.role not in ("staff", "supervisor"), "Not for your role")
    data = await request.body()
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= mk.MAX_FILE_BYTES, "The file is larger than 4 MB. For a video, add a link instead", 413)
    ctype = next((t for magic, t in MAGIC.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if not ctype and data[4:8] == b"ftyp":
        ctype = "video/quicktime" if data[8:10] == b"qt" else "video/mp4"
    if not ctype:
        _need(kind in ("asset", "template", "quote"), "Send a picture, a video or a PDF", 422)
        ctype = "application/octet-stream"
    name = re.sub(r"[\\/\x00-\x1f]+", "", name or "").strip()[:200] or "file"
    f = MkFile(brand_id=s.brand_id, location_id=s.location_id, kind=kind, name=name, content_type=ctype,
               size=len(data), content=data, created_by=user.id)
    db.add(f)
    db.commit()
    return {"id": f.id, "name": f.name, "type": f.content_type, "size": f.size, "url": _file_url(f.id)}


@router.get("/files/{file_id}")
def get_file(file_id: str, download: bool = False, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    f = db.get(MkFile, file_id)
    _need(bool(f), "File not found", 404)
    _need(f.used or f.created_by == user.id, "File not found", 404)
    if mk.is_corp(user):
        ok = mk.brand_role(db, user, f.brand_id) is not None
    elif mk.is_team(user):
        # the team: the brand's files, but not a location's quotes, and a request's files only
        # once it is approved
        ok = mk.brand_role(db, user, f.brand_id) is not None and f.kind != "quote"
        if ok and f.kind == "request":
            ok = any(f.id in (r.file_ids or []) for r in db.scalars(select(MkRequest).where(
                MkRequest.brand_id == f.brand_id, MkRequest.status.in_(REQUEST_APPROVED))))
    else:
        # managers and owners: the brand's files and their own location's
        ids = mk.location_ids(db, user)
        mine = [i for i in ids if db.get(Location, i).brand_id == f.brand_id and leads(mk.role_at(db, user, i, ids))]
        ok = bool(mine) and (not f.location_id or f.location_id in mine)
    _need(ok, "File not found", 404)
    safe = re.sub(r'[^A-Za-z0-9._ -]+', "", f.name).strip() or "file"
    inline = f.content_type in INLINE and not download
    return Response(f.content, media_type=f.content_type, headers={
        "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{safe}"',
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


# ----------------------------------------------------------------------------- asset library

def asset_out(db: Session, a: MkAsset) -> dict:
    p = db.get(MkPromotion, a.promotion_id) if a.promotion_id else None
    f = db.get(MkFile, a.file_id) if a.file_id else None
    return {"id": a.id, "group_id": a.group_id, "version": a.version, "current": a.current,
            "kind": a.kind, "kind_name": ASSET_KINDS.get(a.kind, ""), "season": a.season,
            "promotion_id": a.promotion_id, "promotion": p.name if p else "", "name": a.name,
            "description": a.description, "tags": a.tags, "file": _file_url(a.file_id),
            "file_name": f.name if f else "", "file_type": f.content_type if f else "",
            "size": f.size if f else 0, "link": a.link, "approved": a.approved,
            "approved_by": a.approved_by, "has_people": a.has_people, "consent": a.consent,
            "created_by_name": a.created_by_name, "created_at": _iso(a.created_at),
            "replaced_at": _iso(a.replaced_at)}


@router.get("/assets")
def list_assets(location_id: str = "", brand_id: str = "", q: str = "", kind: str = "", season: str = "",
                promotion_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Logos, brand rules, menu and food photos, approved captions, print templates; grouped by
    promotion, season and type, and searchable (SOP 10). Locations see approved files only."""
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "social") or leads(s.role), "Not for your role")
    sel = select(MkAsset).where(MkAsset.brand_id == s.brand_id, MkAsset.current.is_(True))
    if s.role not in ("admin", "social"):
        sel = sel.where(MkAsset.approved.is_(True))
    if kind:
        sel = sel.where(MkAsset.kind == kind)
    if season:
        sel = sel.where(MkAsset.season == season)
    if promotion_id:
        sel = sel.where(MkAsset.promotion_id == promotion_id)
    if q:
        like = f"%{q.strip()[:60]}%"
        sel = sel.where(MkAsset.name.ilike(like) | MkAsset.description.ilike(like) | MkAsset.tags.ilike(like)
                        | MkAsset.season.ilike(like))
    rows = list(db.scalars(sel.order_by(MkAsset.kind, MkAsset.name)))
    if s.location_id:
        def shown(a: MkAsset) -> bool:
            p = db.get(MkPromotion, a.promotion_id) if a.promotion_id else None
            return not p or mk.promotion_visible(p, s.role, s.location_id)
        rows = [a for a in rows if shown(a)]
    seasons = sorted({a.season for a in db.scalars(select(MkAsset).where(MkAsset.brand_id == s.brand_id)) if a.season})
    return {"assets": [asset_out(db, a) for a in rows], "seasons": seasons}


class AssetIn(In):
    kind: str = "other"
    season: str = Field("", max_length=60)
    promotion_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=2000)
    tags: str = Field("", max_length=300)
    file_id: str | None = None
    link: str = Field("", max_length=500)
    consent: ConsentIn | None = None


def _asset_source(db: Session, user: User, body, brand_id: str) -> tuple[str | None, str]:
    if body.file_id:
        return _use_files(db, user, [body.file_id], brand_id)[0], ""
    _need(bool(body.link), "Upload a file or add a link", 422)
    _need(bool(LINK.match(body.link)), "The link must start with https://", 422)
    return None, body.link


@router.post("/assets")
def add_asset(body: AssetIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only Corporate and the social media team add files; the team's wait for Corporate's
    approval before locations see them (SOP 10.3)."""
    s = _scope(db, user, "", brand_id)
    _brand_side(s)
    _need(body.kind in ASSET_KINDS, "Choose the type", 422)
    fid, link = _asset_source(db, user, body, s.brand_id)
    a = MkAsset(brand_id=s.brand_id, group_id=uid(), version=1, current=True, kind=body.kind,
                season=body.season, promotion_id=body.promotion_id, name=body.name, description=body.description,
                tags=body.tags, file_id=fid, link=link, approved=s.role == "admin",
                approved_by=mk.who(user) if s.role == "admin" else "", created_by=user.id,
                created_by_name=mk.who(user))
    if body.consent:
        a.has_people = body.consent.has_people
        a.consent = _consent(db, user, body.consent, s.brand_id)
    db.add(a)
    db.flush()
    if s.role == "social":
        mk.tell_corporate(db, s.brand_id, None, "asset", f"New file from the social media team to approve: {a.name}.",
                          mk.link_brand(s.brand_id, "assets"))
    audit(db, user, "create", "mk_asset", a.id, f"Asset added: {a.name}")
    db.commit()
    return asset_out(db, a)


def _asset(db: Session, user: User, aid: str, brand_id: str) -> tuple[MkAsset, Scope]:
    s = _scope(db, user, "", brand_id)
    _brand_side(s)
    a = db.get(MkAsset, aid)
    _need(bool(a) and a.brand_id == s.brand_id, "File not found", 404)
    return a, s


class AssetEdit(In):
    kind: str = "other"
    season: str = Field("", max_length=60)
    promotion_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=2000)
    tags: str = Field("", max_length=300)


@router.put("/assets/{aid}")
def edit_asset(aid: str, body: AssetEdit, brand_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    a, s = _asset(db, user, aid, brand_id)
    _need(s.role == "admin" or not a.approved, "Corporate changes approved files")
    _need(body.kind in ASSET_KINDS, "Choose the type", 422)
    for x in db.scalars(select(MkAsset).where(MkAsset.group_id == a.group_id)):
        x.kind, x.season, x.promotion_id, x.name, x.description, x.tags = (
            body.kind, body.season, body.promotion_id, body.name, body.description, body.tags)
    db.commit()
    return asset_out(db, a)


class VersionIn(In):
    file_id: str | None = None
    link: str = Field("", max_length=500)
    note: str = Field("", max_length=500)


@router.post("/assets/{aid}/version")
def new_version(aid: str, body: VersionIn, brand_id: str, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """A new version: the old one is kept and marked replaced (SOP 10.4)."""
    a, s = _asset(db, user, aid, brand_id)
    _need(a.current, "Add the new version to the current one", 409)
    fid, link = _asset_source(db, user, body, s.brand_id)
    corp = s.role == "admin"
    b = MkAsset(brand_id=a.brand_id, group_id=a.group_id, version=a.version + 1, current=True, kind=a.kind,
                season=a.season, promotion_id=a.promotion_id, name=a.name,
                description=(body.note or a.description), tags=a.tags, file_id=fid, link=link,
                approved=corp, approved_by=mk.who(user) if corp else "", has_people=a.has_people,
                consent=a.consent, created_by=user.id, created_by_name=mk.who(user))
    if corp:
        a.current, a.replaced_at = False, utcnow()
    db.add(b)
    db.flush()
    if not corp:
        # the new version waits for approval; the approved one stays in use until then
        mk.tell_corporate(db, s.brand_id, None, "asset", f"New version of {a.name} to approve.",
                          mk.link_brand(s.brand_id, "assets"))
    audit(db, user, "update", "mk_asset", b.id, f"New version {b.version} of {a.name}")
    db.commit()
    return asset_out(db, b)


@router.post("/assets/{aid}/approve")
def approve_asset(aid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a, s = _asset(db, user, aid, brand_id)
    _corp(s)
    a.approved, a.approved_by, a.current = True, mk.who(user), True
    for x in db.scalars(select(MkAsset).where(MkAsset.group_id == a.group_id, MkAsset.id != a.id,
                                              MkAsset.current.is_(True))):
        x.current, x.replaced_at = False, utcnow()
    audit(db, user, "approve", "mk_asset", a.id, f"Asset approved: {a.name} (version {a.version})")
    db.commit()
    return asset_out(db, a)


@router.get("/assets/{aid}/versions")
def versions(aid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a, s = _asset(db, user, aid, brand_id)
    return [asset_out(db, x) for x in db.scalars(select(MkAsset).where(MkAsset.group_id == a.group_id)
                                                  .order_by(MkAsset.version.desc()))]


@router.delete("/assets/{aid}")
def delete_asset(aid: str, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Corporate removes a file and all its versions; the team can remove its own unapproved one."""
    a, s = _asset(db, user, aid, brand_id)
    _need(s.role == "admin" or (not a.approved and a.created_by == user.id), "Only Corporate can remove this")
    rows = [a] if s.role != "admin" else list(db.scalars(select(MkAsset).where(MkAsset.group_id == a.group_id)))
    for x in rows:
        if x.file_id:
            db.query(MkFile).filter(MkFile.id == x.file_id).delete()
        db.delete(x)
    audit(db, user, "delete", "mk_asset", a.id, f"Asset removed: {a.name}")
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- print and signage

def item_out(db: Session, i: MkPrintItem) -> dict:
    bo = db.get(BoItem, i.bo_item_id) if i.bo_item_id else None
    return {"id": i.id, "name": i.name, "size": i.size, "use": i.use, "price": i.price,
            "lead_time": i.lead_time, "rules": i.rules, "photo": _file_url(i.photo_id), "photo_id": i.photo_id,
            "template": _file_url(i.template_id), "template_id": i.template_id, "fields": i.fields or [],
            "how": i.how, "bo_item_id": i.bo_item_id if bo and bo.active else None,
            "bo_item_name": bo.name if bo else "", "site_check": i.site_check, "active": i.active, "sort": i.sort}


@router.get("/print-items")
def print_items(location_id: str = "", brand_id: str = "", all: bool = False,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role == "admin" or leads(s.role), "Not for your role")
    mk.settings(db, s.brand_id)
    q = select(MkPrintItem).where(MkPrintItem.brand_id == s.brand_id)
    if not (all and s.role == "admin"):
        q = q.where(MkPrintItem.active.is_(True))
    rows = [item_out(db, i) for i in db.scalars(q.order_by(MkPrintItem.sort, MkPrintItem.name))]
    db.commit()
    return rows


class PrintItemIn(In):
    name: str = Field(min_length=1, max_length=200)
    size: str = Field("", max_length=120)
    use: str = Field("", max_length=300)
    price: str = Field("", max_length=120)
    lead_time: str = Field("", max_length=80)
    rules: str = Field("", max_length=4000)
    photo_id: str | None = None
    template_id: str | None = None
    fields: list[str] = []
    how: str = "quote"
    bo_item_id: str | None = None
    site_check: bool = False
    active: bool = True
    sort: int = 0


def _apply_item(db: Session, user: User, i: MkPrintItem, body: PrintItemIn, brand_id: str) -> None:
    _need(body.how in ("order", "quote"), "Choose how it is ordered", 422)
    if body.bo_item_id:
        bo = db.get(BoItem, body.bo_item_id)
        _need(bool(bo) and bo.brand_id == brand_id, "Choose an item of the Branding Orders catalog", 422)
    for k in ("name", "size", "use", "price", "lead_time", "rules", "how", "site_check", "active", "sort"):
        setattr(i, k, getattr(body, k))
    i.bo_item_id = body.bo_item_id if body.how == "order" else None
    i.fields = [f.strip()[:60] for f in body.fields if f.strip()][:12]
    for attr in ("photo_id", "template_id"):
        new = getattr(body, attr)
        if new and new != getattr(i, attr):
            _use_files(db, user, [new], brand_id)
        setattr(i, attr, new)


@router.post("/print-items")
def add_print_item(body: PrintItemIn, brand_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    i = MkPrintItem(brand_id=s.brand_id)
    _apply_item(db, user, i, body, s.brand_id)
    db.add(i)
    db.commit()
    return item_out(db, i)


@router.put("/print-items/{iid}")
def edit_print_item(iid: str, body: PrintItemIn, brand_id: str, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    s = _scope(db, user, "", brand_id)
    _corp(s)
    i = db.get(MkPrintItem, iid)
    _need(bool(i) and i.brand_id == s.brand_id, "Not found", 404)
    _apply_item(db, user, i, body, s.brand_id)
    db.commit()
    return item_out(db, i)


def job_brief(db: Session, j: MkPrintJob) -> dict:
    return {"id": j.id, "number": j.number, "item_name": j.item_name, "size": j.size, "qty": j.qty,
            "location_id": j.location_id, "location": _loc_name(db, j.location_id), "status": j.status,
            "status_name": JOB_STATUSES.get(j.status, j.status), "quote": money(j.quote_cents),
            "proof_state": j.proof_state, "needed_by": _iso(j.needed_by), "created_by_name": j.created_by_name,
            "created_at": _iso(j.created_at)}


def job_out(db: Session, j: MkPrintJob, s: Scope, user: User) -> dict:
    corp = s.role == "admin"
    item = db.get(MkPrintItem, j.item_id) if j.item_id else None
    approver = user.id in {u.id for u in mk.cost_approvers(db, j.location_id)}
    lead = leads(s.role) and s.location_id == j.location_id
    steps = JOB_STEPS.get(j.method, JOB_STEPS["delivery"])
    nxt = None
    if j.status == "cost_ok":
        nxt = steps[0]
    elif j.status in steps and steps.index(j.status) < len(steps) - 1:
        nxt = steps[steps.index(j.status) + 1]
    promo = db.get(MkPromotion, j.promotion_id) if j.promotion_id else None
    return {**job_brief(db, j), "fields": j.fields or {}, "notes": j.notes, "method": j.method,
            "address": j.address, "quote_cents": j.quote_cents, "quote_note": j.quote_note,
            "quote_file": _file_url(j.quote_file_id), "cost_ok_by": j.cost_ok_by, "cost_ok_at": _iso(j.cost_ok_at),
            "proof": _file_url(j.proof_id), "proof_note": j.proof_note, "check": j.check or {},
            "check_items": mk.settings(db, j.brand_id).brand_check or [],
            "site_check": bool(item and item.site_check), "site_check_date": _iso(j.site_check_date),
            "install_date": _iso(j.install_date), "permit": j.permit, "signed_name": j.signed_name,
            "received_at": _iso(j.received_at), "reason": j.reason, "messages": j.messages or [],
            "timeline": j.timeline or [], "promotion": promo.name if promo else "", "promotion_id": j.promotion_id,
            "rules": item.rules if item else "", "template": _file_url(item.template_id) if item else None,
            "next": nxt,
            "can": {"quote": corp and j.status in ("requested", "quoted"),
                    "approve_cost": lead and approver and j.status == "quoted",
                    "proof": corp and j.status == "cost_ok" and j.proof_state != "approved",
                    "check_proof": lead and j.proof_state == "sent",
                    "approve_proof": corp and j.proof_state == "checked" and bool(j.proof_id),
                    "site": corp and bool(item and item.site_check) and j.status not in JOB_DONE,
                    "step": corp and bool(nxt),
                    "receive": lead and j.status == steps[-1],
                    "decline": corp and j.status in ("requested", "quoted", "cost_ok"),
                    "cancel": lead and j.status in ("requested", "quoted"),
                    "message": corp or lead}}


def _job(db: Session, user: User, jid: str, location_id: str, brand_id: str) -> tuple[MkPrintJob, Scope]:
    s = _scope(db, user, location_id, brand_id)
    j = db.get(MkPrintJob, jid)
    ok = bool(j) and j.brand_id == s.brand_id and (s.role == "admin" or (leads(s.role) and j.location_id == s.location_id))
    _need(ok, "Not found", 404)
    return j, s


@router.get("/print-jobs")
def list_jobs(location_id: str = "", brand_id: str = "", show: str = "open", user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role == "admin" or leads(s.role), "Not for your role")
    q = select(MkPrintJob).where(MkPrintJob.brand_id == s.brand_id)
    if s.location_id:
        q = q.where(MkPrintJob.location_id == s.location_id)
    if show == "open":
        q = q.where(MkPrintJob.status.notin_(JOB_DONE))
    elif show == "done":
        q = q.where(MkPrintJob.status.in_(JOB_DONE))
    return [job_brief(db, j) for j in db.scalars(q.order_by(MkPrintJob.created_at.desc()).limit(300))]


@router.get("/print-jobs/{jid}")
def get_job(jid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, location_id, brand_id)
    return job_out(db, j, s, user)


class JobIn(In):
    item_id: str
    size: str = Field("", max_length=120)
    qty: int = Field(1, ge=1, le=100000)
    fields: dict[str, str] = {}
    notes: str = Field("", max_length=2000)
    promotion_id: str | None = None
    needed_by: date | None = None
    method: str = "delivery"
    address: str = Field("", max_length=500)


def _tell_job(db: Session, j: MkPrintJob, msg: str, users: list | None = None, email: bool = False) -> None:
    people = users if users is not None else (mk.managers_of(db, j.location_id)
                                              + [u for u in [db.get(User, j.created_by)] if u])
    mk.tell(db, j.brand_id, j.location_id, people, "print", msg, mk.link_loc(j.location_id, "print", j.id),
            email=email)


@router.post("/print-jobs")
def add_job(body: JobIn, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Large formats and signage are requested here; Corporate sends a quote before any work
    (SOP 6.3)."""
    s = _scope(db, user, location_id, "")
    _lead(s)
    item = db.get(MkPrintItem, body.item_id)
    _need(bool(item) and item.brand_id == s.brand_id and item.active, "Choose an item of the print catalog", 422)
    _need(item.how == "quote", "This item is ordered through Branding Orders", 422)
    _need(body.method in JOB_STEPS, "Choose pickup, delivery or installation", 422)
    missing = [f for f in item.fields or [] if not (body.fields.get(f) or "").strip()]
    _need(not missing, "Fill in: " + ", ".join(missing), 422)
    if body.promotion_id:
        p = db.get(MkPromotion, body.promotion_id)
        _need(bool(p) and mk.promotion_visible(p, s.role, s.location_id), "Promotion not found", 422)
    loc = db.get(Location, s.location_id)
    j = MkPrintJob(number=mk.next_print_number(db, s.brand_id), brand_id=s.brand_id, location_id=loc.id,
                   item_id=item.id, item_name=item.name, size=body.size or item.size, qty=body.qty,
                   fields={k: v.strip()[:500] for k, v in body.fields.items() if k in (item.fields or [])},
                   notes=body.notes, promotion_id=body.promotion_id, needed_by=body.needed_by, method=body.method,
                   address=body.address or ", ".join(x for x in (loc.address, loc.city, loc.province) if x),
                   status="requested", created_by=user.id, created_by_name=mk.who(user))
    step(j, "requested", user, body.notes)
    db.add(j)
    db.flush()
    mk.tell_corporate(db, s.brand_id, loc.id, "print",
                      f"{loc.name} asks for a quote: {j.qty} × {j.item_name} ({j.size}), {j.number}.",
                      mk.link_brand(s.brand_id, "print", j.id), email=True,
                      subject=f"Quote request {j.number} from {loc.name}",
                      body=f"{loc.name} asks for a quote.\n\nItem: {j.item_name} ({j.size})\nQuantity: {j.qty}\n"
                      + "".join(f"{k}: {v}\n" for k, v in j.fields.items())
                      + f"Needed by: {nice(j.needed_by, True) or '—'}\nNotes: {j.notes or '—'}\n"
                      f"Requested by: {j.created_by_name}")
    audit(db, user, "create", "mk_print_job", j.id, f"Quote request {j.number}: {j.item_name}", location_id=loc.id)
    db.commit()
    return job_out(db, j, s, user)


class QuoteIn(In):
    price: str
    note: str = Field("", max_length=2000)
    file_id: str | None = None


@router.post("/print-jobs/{jid}/quote")
def quote(jid: str, body: QuoteIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, "", brand_id)
    _need(job_out(db, j, s, user)["can"]["quote"], "A quote cannot be sent now", 409)
    try:
        j.quote_cents = parse_money(body.price, "quote")
    except MkError as e:
        _fail(e)
    j.quote_note = body.note
    if body.file_id:
        j.quote_file_id = _use_files(db, user, [body.file_id], s.brand_id)[0]
        db.get(MkFile, j.quote_file_id).location_id = j.location_id  # only that location sees it
    j.status = "quoted"
    j.updated_at = utcnow()
    step(j, "quoted", user, f"{money(j.quote_cents)}. {body.note}".strip(". "))
    who_ok = mk.cost_approvers(db, j.location_id)
    _tell_job(db, j, f"Quote for {j.number} ({j.item_name}): {money(j.quote_cents)}. "
              f"{'The owner' if mk.owners_of(db, j.location_id) else 'The manager'} approves the cost before work starts.",
              who_ok + mk.managers_of(db, j.location_id), email=True)
    db.commit()
    return job_out(db, j, s, user)


class OkIn(In):
    ok: bool
    note: str = Field("", max_length=1000)
    check: dict[str, bool] = {}


@router.post("/print-jobs/{jid}/cost")
def approve_cost(jid: str, body: OkIn, location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """The owner approves the cost before it is ordered (SOP 3 and 6.5)."""
    j, s = _job(db, user, jid, location_id, "")
    _need(job_out(db, j, s, user)["can"]["approve_cost"], "Only the owner approves the cost", 403)
    now = utcnow()
    if body.ok:
        j.status, j.cost_ok_by, j.cost_ok_at = "cost_ok", mk.who(user), now
        db.add(MkCost(brand_id=j.brand_id, promotion_id=j.promotion_id, location_id=j.location_id,
                      what=f"{j.item_name} ({j.number})", amount_cents=j.quote_cents or 0, paid_by="location",
                      spent_on=now.date(), source="print", source_id=j.id, created_by_name=mk.who(user)))
        step(j, "cost_ok", user, body.note)
        msg = f"{_loc_name(db, j.location_id)} approved the quote for {j.number} ({money(j.quote_cents)})."
    else:
        j.status, j.reason = "cancelled", body.note or "The quote was not approved"
        step(j, "cancelled", user, j.reason)
        msg = f"{_loc_name(db, j.location_id)} did not approve the quote for {j.number}: {j.reason}"
    j.updated_at = now
    mk.tell_corporate(db, j.brand_id, j.location_id, "print", msg, mk.link_brand(j.brand_id, "print", j.id))
    audit(db, user, "approve" if body.ok else "decline", "mk_print_job", j.id, msg[:250], location_id=j.location_id)
    db.commit()
    return job_out(db, j, s, user)


class FileIn(In):
    file_id: str
    note: str = Field("", max_length=1000)


@router.post("/print-jobs/{jid}/proof")
def job_proof(jid: str, body: FileIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, "", brand_id)
    _need(job_out(db, j, s, user)["can"]["proof"], "A proof is sent once the cost is approved", 409)
    j.proof_id = _use_files(db, user, [body.file_id], s.brand_id)[0]
    db.get(MkFile, j.proof_id).location_id = j.location_id  # only that location sees it
    j.proof_state, j.proof_note, j.check = "sent", "", {}
    step(j, j.status, user, "Proof sent to the location")
    _tell_job(db, j, f"Proof ready to check for {j.number} ({j.item_name}).")
    db.commit()
    return job_out(db, j, s, user)


@router.post("/print-jobs/{jid}/proof-answer")
def job_proof_answer(jid: str, body: OkIn, location_id: str = "", brand_id: str = "",
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The location checks its details on the proof; Corporate approves it, after the brand
    check, before printing (SOP 6.2 and 14.8)."""
    j, s = _job(db, user, jid, location_id, brand_id)
    can = job_out(db, j, s, user)["can"]
    if s.role == "admin":
        _need(can["approve_proof"], "There is no proof to approve", 409)
        items = mk.settings(db, j.brand_id).brand_check or []
        missing = [i for i in items if not body.check.get(i)]
        _need(not missing, "Tick every line of the brand check: " + "; ".join(missing), 422)
        j.proof_state = "approved"
        j.check = {**{i: True for i in items}, "_by": mk.who(user), "_at": utcnow().isoformat()}
        step(j, j.status, user, "Proof approved for printing")
        _tell_job(db, j, f"Proof approved for printing: {j.number} ({j.item_name}).")
    else:
        _need(can["check_proof"], "There is no proof to check", 409)
        _need(body.ok or bool(body.note), "Write what should change", 422)
        j.proof_state, j.proof_note = ("checked", "") if body.ok else ("changes", body.note)
        step(j, j.status, user, "Proof checked by the location" if body.ok else f"Change asked: {body.note}")
        mk.tell_corporate(db, j.brand_id, j.location_id, "print",
                          f"{_loc_name(db, j.location_id)} {'checked' if body.ok else 'asks for a change on'} the proof of "
                          f"{j.number}" + (f": {body.note}" if body.note else "."), mk.link_brand(j.brand_id, "print", j.id))
    j.updated_at = utcnow()
    db.commit()
    return job_out(db, j, s, user)


class SiteIn(In):
    site_check_date: date | None = None
    install_date: date | None = None
    permit: str = ""


@router.put("/print-jobs/{jid}/site")
def job_site(jid: str, body: SiteIn, brand_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Channel letter signage: the site check, the installation date and the permits (SOP 6.5)."""
    j, s = _job(db, user, jid, "", brand_id)
    _need(job_out(db, j, s, user)["can"]["site"], "Not for this item", 409)
    _need(body.permit in PERMITS, "Choose the permit status", 422)
    j.site_check_date, j.install_date, j.permit = body.site_check_date, body.install_date, body.permit
    j.updated_at = utcnow()
    step(j, j.status, user, f"Site check {nice(j.site_check_date) or '—'}, installation {nice(j.install_date) or '—'}, "
                            f"permits: {PERMITS[j.permit]}")
    _tell_job(db, j, f"{j.number}: site check {nice(j.site_check_date) or 'to be set'}, installation "
                     f"{nice(j.install_date) or 'to be set'}, permits {PERMITS[j.permit].lower()}.")
    db.commit()
    return job_out(db, j, s, user)


class JobStep(In):
    status: str
    note: str = Field("", max_length=1000)


@router.post("/print-jobs/{jid}/status")
def job_status(jid: str, body: JobStep, brand_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, "", brand_id)
    out = job_out(db, j, s, user)
    _need(out["can"]["step"] and body.status == out["next"], "That is not the next step", 409)
    if body.status == "production":
        _need(j.proof_state == "approved", "Approve the proof first", 409)
        if out["site_check"]:
            _need(bool(j.install_date) and j.permit in ("approved", "none"),
                  "Set the installation date and the permits first", 409)
    j.status = body.status
    j.updated_at = utcnow()
    step(j, j.status, user, body.note)
    _tell_job(db, j, f"{j.number} ({j.item_name}): {JOB_STATUSES[j.status]}." + (f" {body.note}" if body.note else ""))
    audit(db, user, "status", "mk_print_job", j.id, f"{j.number}: {JOB_STATUSES[j.status]}", location_id=j.location_id)
    db.commit()
    return job_out(db, j, s, user)


class ReceiveIn(In):
    signed_name: str = Field(min_length=1, max_length=120)
    note: str = Field("", max_length=1000)


@router.post("/print-jobs/{jid}/receive")
def job_receive(jid: str, body: ReceiveIn, location_id: str, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, location_id, "")
    _need(job_out(db, j, s, user)["can"]["receive"], "It has not arrived yet", 409)
    j.status, j.signed_name, j.received_at = "received", body.signed_name, utcnow()
    j.updated_at = utcnow()
    step(j, "received", user, f"Signed by {body.signed_name}. {body.note}".strip(". "))
    mk.tell_corporate(db, j.brand_id, j.location_id, "print",
                      f"{_loc_name(db, j.location_id)} confirmed receipt of {j.number} ({j.item_name}).",
                      mk.link_brand(j.brand_id, "print", j.id))
    db.commit()
    return job_out(db, j, s, user)


class ReasonIn(In):
    reason: str = Field("", max_length=1000)


@router.post("/print-jobs/{jid}/decline")
def job_decline(jid: str, body: ReasonIn, brand_id: str, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, "", brand_id)
    _need(job_out(db, j, s, user)["can"]["decline"], "It cannot be declined now", 409)
    _need(bool(body.reason), "Write the reason", 422)
    j.status, j.reason, j.updated_at = "declined", body.reason, utcnow()
    step(j, "declined", user, body.reason)
    db.query(MkCost).filter(MkCost.source == "print", MkCost.source_id == j.id).delete()
    _tell_job(db, j, f"{j.number} ({j.item_name}) was declined by Corporate: {body.reason}", email=True)
    db.commit()
    return job_out(db, j, s, user)


@router.post("/print-jobs/{jid}/cancel")
def job_cancel(jid: str, body: ReasonIn, location_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, location_id, "")
    _need(job_out(db, j, s, user)["can"]["cancel"], "Ask Corporate to stop it", 409)
    j.status, j.reason, j.updated_at = "cancelled", body.reason or "Cancelled by the location", utcnow()
    step(j, "cancelled", user, j.reason)
    mk.tell_corporate(db, j.brand_id, j.location_id, "print",
                      f"{_loc_name(db, j.location_id)} cancelled {j.number}: {j.reason}", mk.link_brand(j.brand_id, "print", j.id))
    db.commit()
    return job_out(db, j, s, user)


class MessageIn(In):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/print-jobs/{jid}/messages")
def job_message(jid: str, body: MessageIn, location_id: str = "", brand_id: str = "",
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    j, s = _job(db, user, jid, location_id, brand_id)
    corp = s.role == "admin"
    j.messages = list(j.messages or []) + [{"by": mk.who(user), "corporate": corp, "at": utcnow().isoformat(),
                                            "text": body.text}]
    if corp:
        _tell_job(db, j, f"Corporate about {j.number}: {body.text}")
    else:
        mk.tell_corporate(db, j.brand_id, j.location_id, "message",
                          f"{_loc_name(db, j.location_id)} about {j.number}: {body.text}", mk.link_brand(j.brand_id, "print", j.id))
    db.commit()
    return job_out(db, j, s, user)


# ----------------------------------------------------------------------------- special promotion requests

def request_brief(db: Session, r: MkRequest) -> dict:
    return {"id": r.id, "number": r.number, "name": r.name, "location_id": r.location_id,
            "location": _loc_name(db, r.location_id), "start_date": _iso(r.start_date),
            "end_date": _iso(r.end_date), "status": r.status, "status_name": REQUEST_STATUSES.get(r.status, r.status),
            "late": r.late, "answer_by": _iso(r.answer_by), "resubmitted": r.resubmitted,
            "created_by_name": r.created_by_name, "created_at": _iso(r.created_at),
            "needs_owner": bool(r.budget_cents and not r.owner_ok)}


def request_out(db: Session, r: MkRequest, s: Scope, user: User) -> dict:
    corp, team = s.role == "admin", s.role == "social"
    lead = leads(s.role) and r.location_id == s.location_id
    approver = lead and user.id in {u.id for u in mk.cost_approvers(db, r.location_id)}
    out = {**request_brief(db, r), "offer": r.offer, "products": r.products, "reason": r.reason,
           "audience": r.audience, "posts": r.posts or [], "prints": r.prints or [],
           "files": [{"id": i, "url": _file_url(i), "name": (db.get(MkFile, i).name if db.get(MkFile, i) else "file")}
                     for i in r.file_ids or []],
           "answer_note": r.answer_note, "promotion_id": r.promotion_id, "messages": r.messages or [],
           "timeline": r.timeline or [], "owner_ok": r.owner_ok,
           "can": {"edit": lead and r.status in ("submitted", "review", "declined", "approved", "changed", "scheduled"),
                   "withdraw": lead and r.status in REQUEST_OPEN,
                   "owner_ok": approver and bool(r.budget_cents) and not r.owner_ok and r.status in REQUEST_OPEN,
                   "answer": corp and r.status in REQUEST_OPEN,
                   "message": (corp or lead) and r.status not in ("withdrawn",)}}
    if not team:
        out["budget"] = money(r.budget_cents)
        out["budget_cents"] = r.budget_cents
    if corp and r.status in REQUEST_OPEN:
        out["clashes"] = mk.clashes(db, r.brand_id, r.start_date, r.end_date, [r.location_id],
                                    exclude=r.promotion_id)
    return out


def _request(db: Session, user: User, rid: str, location_id: str, brand_id: str) -> tuple[MkRequest, Scope]:
    s = _scope(db, user, location_id, brand_id)
    r = db.get(MkRequest, rid)
    _need(bool(r) and r.brand_id == s.brand_id and mk.request_visible(r, s.role, s.location_id), "Request not found", 404)
    return r, s


@router.get("/requests")
def list_requests(location_id: str = "", brand_id: str = "", show: str = "open", user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "social") or leads(s.role), "Not for your role")
    q = select(MkRequest).where(MkRequest.brand_id == s.brand_id)
    if s.location_id:
        q = q.where(MkRequest.location_id == s.location_id)
    rows = [r for r in db.scalars(q.order_by(MkRequest.created_at.desc()).limit(300))
            if mk.request_visible(r, s.role, s.location_id)]
    if show == "open":
        rows = [r for r in rows if r.status in REQUEST_OPEN + ("approved", "changed", "scheduled", "live")]
    elif show == "waiting":
        rows = [r for r in rows if r.status in REQUEST_OPEN]
    elif show == "done":
        rows = [r for r in rows if r.status in ("completed", "declined", "withdrawn")]
    return [request_brief(db, r) for r in rows]


@router.get("/requests/{rid}")
def get_request(rid: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    r, s = _request(db, user, rid, location_id, brand_id)
    return request_out(db, r, s, user)


class PostNeed(In):
    platform: str = "facebook"
    count: int = Field(1, ge=1, le=30)
    note: str = Field("", max_length=300)


class PrintNeed(In):
    item_id: str
    size: str = Field("", max_length=120)
    qty: int = Field(1, ge=1, le=100000)
    note: str = Field("", max_length=300)


class RequestIn(In):
    name: str = Field(min_length=1, max_length=200)
    start_date: date
    end_date: date
    offer: str = Field(min_length=1, max_length=2000)
    products: str = Field("", max_length=4000)
    reason: str = Field("", max_length=2000)
    audience: str = Field("", max_length=1000)
    posts: list[PostNeed] = Field(default_factory=list, max_length=10)
    prints: list[PrintNeed] = Field(default_factory=list, max_length=20)
    budget: str = ""
    file_ids: list[str] = Field(default_factory=list, max_length=10)
    late_ok: bool = False


def _apply_request(db: Session, user: User, r: MkRequest, body: RequestIn, s: Scope) -> None:
    st = mk.settings(db, s.brand_id)
    today = mk.loc_today(db, s.location_id)
    _need(body.end_date >= body.start_date, "The end date is before the start date", 422)
    _need(body.start_date > today, "The start date has passed", 422)
    earliest = mk.add_months(today, st.lead_months or 1)
    late = body.start_date < earliest
    _need(not late or body.late_ok, f"Ask at least {st.lead_months} month{'s' if st.lead_months != 1 else ''} ahead: "
          f"start on {nice(earliest)} or later. Or tick that Corporate decides if it can still run", 422)
    for p in body.posts:
        _need(p.platform in PLATFORMS and p.platform != "google", "Posts are on Facebook and Instagram", 422)
    prints = []
    for x in body.prints:
        item = db.get(MkPrintItem, x.item_id)
        _need(bool(item) and item.brand_id == s.brand_id and item.active, "Choose items of the print catalog", 422)
        prints.append({"item_id": item.id, "name": item.name, "size": x.size or item.size, "qty": x.qty,
                       "note": x.note, "how": item.how})
    try:
        budget = parse_money(body.budget or "0", "budget")
    except MkError as e:
        _fail(e)
    if budget != r.budget_cents:
        r.owner_ok = None
    for k in ("name", "start_date", "end_date", "offer", "products", "reason", "audience"):
        setattr(r, k, getattr(body, k))
    r.posts = [p.model_dump() for p in body.posts]
    r.prints = prints
    r.budget_cents = budget
    keep = [i for i in r.file_ids or [] if i in body.file_ids]
    r.file_ids = keep + _use_files(db, user, [i for i in body.file_ids if i not in keep], s.brand_id)
    r.late = late
    r.answer_by = mk.business_days_after(today, st.answer_days or 2)
    if not budget:
        r.owner_ok = None
    elif user.id in {u.id for u in mk.cost_approvers(db, s.location_id)}:
        r.owner_ok = {"by": mk.who(user), "at": utcnow().isoformat()}
    r.updated_at = utcnow()


def _tell_submitted(db: Session, r: MkRequest, user: User, again: bool) -> None:
    loc = db.get(Location, r.location_id)
    what = "changed and sent again" if again else "submitted"
    text = mk.request_text(db, r)
    mk.tell_corporate(db, r.brand_id, r.location_id, "request",
                      f"Special promotion request {r.number} {what} by {loc.name}: {r.name}"
                      + (" (less than the lead time ahead)" if r.late else "") + ".",
                      mk.link_brand(r.brand_id, "request", r.id), email=True,
                      subject=f"Special promotion request {r.number} from {loc.name}", body=text)
    mk.tell(db, r.brand_id, r.location_id, [user], "request",
            f"Your request {r.number} ({r.name}) was {what}. Corporate answers by {nice(r.answer_by)}.",
            mk.link_loc(r.location_id, "request", r.id), email=True,
            subject=f"Request {r.number} received", body=text)
    if r.budget_cents and not r.owner_ok:
        mk.tell(db, r.brand_id, r.location_id, mk.cost_approvers(db, r.location_id), "request",
                f"Request {r.number} ({r.name}) has a budget of {money(r.budget_cents)}: approve the cost.",
                mk.link_loc(r.location_id, "request", r.id), skip=user.id)


@router.post("/requests")
def add_request(body: RequestIn, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A location asks for its own promotion, at least a month ahead (SOP 7)."""
    s = _scope(db, user, location_id, "")
    _lead(s)
    r = MkRequest(number=mk.next_request_number(db, s.brand_id), brand_id=s.brand_id, location_id=s.location_id,
                  status="submitted", created_by=user.id, created_by_name=mk.who(user), file_ids=[], budget_cents=0)
    _apply_request(db, user, r, body, s)
    step(r, "submitted", user, "Less than the lead time ahead: Corporate decides" if r.late else "")
    db.add(r)
    db.flush()
    _tell_submitted(db, r, user, False)
    audit(db, user, "create", "mk_request", r.id, f"Special promotion request {r.number}: {r.name}",
          location_id=r.location_id)
    db.commit()
    return request_out(db, r, s, user)


@router.put("/requests/{rid}")
def edit_request(rid: str, body: RequestIn, location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """Change a request. A declined one is sent again; a change to an approved one needs
    Corporate's approval again (SOP 8.5 and 13)."""
    r, s = _request(db, user, rid, location_id, "")
    _need(request_out(db, r, s, user)["can"]["edit"], "It cannot be changed now", 409)
    again = r.status not in REQUEST_OPEN
    if r.status in ("approved", "changed", "scheduled"):
        r.resubmitted = True
    _apply_request(db, user, r, body, s)
    if again:
        r.status = "submitted"
    step(r, "submitted", user, "Changed and sent again" if again else "Changed")
    _tell_submitted(db, r, user, True)
    db.commit()
    return request_out(db, r, s, user)


@router.post("/requests/{rid}/owner-ok")
def request_owner_ok(rid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The location pays for its special promotions: the owner approves the cost (SOP 3)."""
    r, s = _request(db, user, rid, location_id, "")
    _need(request_out(db, r, s, user)["can"]["owner_ok"], "Only the owner approves the cost")
    r.owner_ok = {"by": mk.who(user), "at": utcnow().isoformat()}
    step(r, r.status, user, f"Cost of {money(r.budget_cents)} approved by the owner")
    mk.tell_corporate(db, r.brand_id, r.location_id, "request",
                      f"The owner approved the cost of request {r.number} ({money(r.budget_cents)}).",
                      mk.link_brand(r.brand_id, "request", r.id))
    db.commit()
    return request_out(db, r, s, user)


class AnswerIn(In):
    action: str  # review | question | approve | change | decline
    note: str = Field("", max_length=2000)
    name: str | None = Field(None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    offer: str | None = Field(None, max_length=2000)
    products: str | None = Field(None, max_length=4000)


def _make_promotion(db: Session, r: MkRequest, user: User) -> MkPromotion:
    """An approved request goes on the 3-month calendar for its location, with its posts and
    print items (SOP 8.4)."""
    first = not r.promotion_id
    p = db.get(MkPromotion, r.promotion_id) if r.promotion_id else None
    if not p:
        p = MkPromotion(brand_id=r.brand_id, kind="promotion", ptype="Local", request_id=r.id,
                        created_by=user.id, created_by_name=mk.who(user))
        db.add(p)
    p.name, p.start_date, p.end_date, p.offer, p.items = r.name, r.start_date, r.end_date, r.offer, r.products
    p.location_ids, p.published, p.published_at, p.updated_at = [r.location_id], True, utcnow(), utcnow()
    p.notes = f"Special promotion request {r.number}. {r.reason}".strip()
    db.flush()
    r.promotion_id = p.id
    if first:
        for need in r.posts or []:
            for _ in range(int(need.get("count") or 1)):
                db.add(MkPost(brand_id=r.brand_id, kind="brand", platform=need.get("platform") or "facebook",
                              location_id=r.location_id, promotion_id=p.id, post_date=r.start_date, status="draft",
                              caption="", hashtags="", media=[], notes=[{"by": "Request " + r.number, "role": "",
                                                                         "at": utcnow().isoformat(),
                                                                         "text": need.get("note") or "From the request",
                                                                         "change": False}],
                              timeline=[], created_by=user.id, created_by_name=mk.who(user)))
        loc = db.get(Location, r.location_id)
        for need in r.prints or []:
            item = db.get(MkPrintItem, need.get("item_id") or "")
            if not item or item.how != "quote":
                continue
            j = MkPrintJob(number=mk.next_print_number(db, r.brand_id), brand_id=r.brand_id, location_id=r.location_id,
                           item_id=item.id, item_name=item.name, size=need.get("size") or item.size,
                           qty=int(need.get("qty") or 1), fields={}, notes=need.get("note") or "",
                           promotion_id=p.id, request_id=r.id, needed_by=r.start_date, method="delivery",
                           address=", ".join(x for x in (loc.address, loc.city, loc.province) if x),
                           status="requested", created_by=r.created_by, created_by_name=r.created_by_name)
            step(j, "requested", user, f"From request {r.number}")
            db.add(j)
    return p


@router.post("/requests/{rid}/answer")
def answer_request(rid: str, body: AnswerIn, brand_id: str, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Corporate approves, approves with changes, asks a question or declines, with a comment.
    Nothing is posted, printed or ordered before (SOP 7.8 and 8)."""
    r, s = _request(db, user, rid, "", brand_id)
    _need(request_out(db, r, s, user)["can"]["answer"], "It is not waiting for an answer", 409)
    a = body.action
    link = mk.link_loc(r.location_id, "request", r.id)
    loc_people = mk.people_at(db, r.location_id, ("owner", "manager")) + [u for u in [db.get(User, r.created_by)] if u]
    if a == "review":
        r.status = "review"
        step(r, "review", user, body.note)
        mk.tell(db, r.brand_id, r.location_id, loc_people, "request", f"Corporate is reviewing request {r.number}.", link)
    elif a == "question":
        _need(bool(body.note), "Write the question", 422)
        r.status = "review"
        r.messages = list(r.messages or []) + [{"by": mk.who(user), "corporate": True, "at": utcnow().isoformat(),
                                                "text": body.note, "question": True}]
        step(r, "review", user, f"Question: {body.note}")
        mk.tell(db, r.brand_id, r.location_id, loc_people, "request",
                f"Corporate has a question about request {r.number}: {body.note}", link, email=True)
    elif a in ("approve", "change"):
        _need(not r.budget_cents or bool(r.owner_ok) or not mk.cost_approvers(db, r.location_id),
              "Waiting for the owner to approve the cost", 409)
        changes = []
        if a == "change":
            _need(bool(body.note), "Write what was changed and why", 422)
            for k in ("name", "start_date", "end_date", "offer", "products"):
                v = getattr(body, k)
                if v not in (None, "") and v != getattr(r, k):
                    changes.append(f"{k.replace('_', ' ')}: {getattr(r, k)} → {v}")
                    setattr(r, k, v)
            _need(r.end_date >= r.start_date, "The end date is before the start date", 422)
        r.status = "approved" if a == "approve" else "changed"
        r.answer_note, r.resubmitted = body.note, False
        _make_promotion(db, r, user)
        step(r, r.status, user, "; ".join([body.note] + changes).strip("; "))
        word = "approved" if a == "approve" else "approved with changes"
        mk.tell(db, r.brand_id, r.location_id, loc_people, "request",
                f"Request {r.number} ({r.name}) was {word} by Corporate." + (f" {body.note}" if body.note else "")
                + " It is on your promotion calendar.", link, email=True)
        mk.tell(db, r.brand_id, None, mk.team_of(db, r.brand_id), "request",
                f"Approved: {r.name} at {_loc_name(db, r.location_id)}, {nice(r.start_date)} to {nice(r.end_date)}. "
                f"Its posts are on your calendar.", mk.link_brand(r.brand_id, "request", r.id), email=True)
        audit(db, user, "approve", "mk_request", r.id, f"Request {r.number} {word}", location_id=r.location_id)
    elif a == "decline":
        _need(bool(body.note), "Write the reason", 422)
        r.status, r.answer_note = "declined", body.note
        step(r, "declined", user, body.note)
        mk.tell(db, r.brand_id, r.location_id, loc_people, "request",
                f"Request {r.number} ({r.name}) was declined: {body.note}. You can change it and send it again.",
                link, email=True)
        audit(db, user, "decline", "mk_request", r.id, f"Request {r.number} declined", location_id=r.location_id)
    else:
        raise HTTPException(422, "Unknown answer")
    r.updated_at = utcnow()
    db.commit()
    return request_out(db, r, s, user)


@router.post("/requests/{rid}/messages")
def request_message(rid: str, body: MessageIn, location_id: str = "", brand_id: str = "",
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    r, s = _request(db, user, rid, location_id, brand_id)
    _need(request_out(db, r, s, user)["can"]["message"], "Not for your role")
    corp = s.role == "admin"
    r.messages = list(r.messages or []) + [{"by": mk.who(user), "corporate": corp, "at": utcnow().isoformat(),
                                            "text": body.text}]
    if corp:
        mk.tell(db, r.brand_id, r.location_id, mk.people_at(db, r.location_id, ("owner", "manager")), "message",
                f"Corporate about request {r.number}: {body.text}", mk.link_loc(r.location_id, "request", r.id))
    else:
        mk.tell_corporate(db, r.brand_id, r.location_id, "message",
                          f"{_loc_name(db, r.location_id)} about request {r.number}: {body.text}",
                          mk.link_brand(r.brand_id, "request", r.id))
    db.commit()
    return request_out(db, r, s, user)


@router.post("/requests/{rid}/withdraw")
def withdraw(rid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r, s = _request(db, user, rid, location_id, "")
    _need(request_out(db, r, s, user)["can"]["withdraw"], "It cannot be withdrawn now", 409)
    r.status = "withdrawn"
    step(r, "withdrawn", user)
    mk.tell_corporate(db, r.brand_id, r.location_id, "request",
                      f"{_loc_name(db, r.location_id)} withdrew request {r.number}.", mk.link_brand(r.brand_id, "request", r.id))
    db.commit()
    return request_out(db, r, s, user)


# ----------------------------------------------------------------------------- settings

class SettingsIn(In):
    emails: list[str] = []
    local_days: list[int] = []
    lead_months: int = Field(1, ge=0, le=6)
    answer_days: int = Field(2, ge=1, le=20)
    start_days: int = Field(3, ge=1, le=30)
    types: list[str] = []
    brand_check: list[str] = []


def _settings_out(db: Session, brand_id: str) -> dict:
    st = mk.settings(db, brand_id)
    return {"emails": st.emails or [], "local_days": st.local_days or [], "lead_months": st.lead_months,
            "answer_days": st.answer_days, "start_days": st.start_days, "types": st.types or [],
            "brand_check": st.brand_check or [], "email_ready": email_ready(), "day_names": DAY_NAMES,
            "team": [{"id": u.id, "name": u.name, "email": u.email} for u in mk.team_of(db, brand_id)]}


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
    st = mk.settings(db, s.brand_id)
    emails = list(dict.fromkeys(e.strip().lower() for e in body.emails if e.strip()))[:10]
    bad = [e for e in emails if not EMAIL.match(e)]
    _need(not bad, f"Not an email address: {', '.join(bad)}", 422)
    old = {"emails": st.emails, "local_days": st.local_days}
    st.emails = emails
    st.local_days = sorted({d for d in body.local_days if 0 <= d <= 6})
    st.lead_months, st.answer_days, st.start_days = body.lead_months, body.answer_days, body.start_days
    st.types = [t.strip()[:60] for t in body.types if t.strip()][:30]
    st.brand_check = [t.strip()[:200] for t in body.brand_check if t.strip()][:20]
    st.updated_at, st.updated_by = utcnow(), mk.who(user)
    audit(db, user, "update", "mk_settings", s.brand_id, "Marketing settings changed", old=old,
          new={"emails": st.emails, "local_days": st.local_days})
    db.commit()
    return _settings_out(db, s.brand_id)


# ----------------------------------------------------------------------------- logins for the team

@router.get("/logins")
def logins(location_id: str = "", brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The platform logins are kept in the Login Vault. An owner chooses which of the location's
    logins the social media team may use (SOP 5.6); the team sees only those."""
    s = _scope(db, user, location_id, brand_id)
    if s.role == "owner":
        _need(is_on(db, s.location_id, "login_vault"), "The Login Vault is not on at this location", 409)
        shared = {x.entry_id: x for x in db.scalars(select(MkLoginShare).where(MkLoginShare.location_id == s.location_id))}
        rows = db.scalars(select(VaultEntry).where(VaultEntry.location_id == s.location_id, VaultEntry.active.is_(True))
                          .order_by(VaultEntry.category, VaultEntry.name))
        return [{"entry_id": e.id, "name": e.name, "category": e.category, "username": e.username, "site": e.site,
                 "shared": e.id in shared, "shared_by": shared[e.id].shared_by if e.id in shared else ""} for e in rows]
    _need(s.role == "social", "Only owners and the social media team")
    out = []
    for x in db.scalars(select(MkLoginShare).where(MkLoginShare.brand_id == s.brand_id)):
        e = db.get(VaultEntry, x.entry_id)
        if not e or not e.active or not is_on(db, x.location_id, "login_vault"):
            continue
        out.append({"id": x.id, "name": e.name, "category": e.category, "username": e.username, "site": e.site,
                    "link": e.link, "location": _loc_name(db, x.location_id), "has_password": bool(e.secret),
                    "shared_by": x.shared_by, "shared_at": _iso(x.shared_at)})
    return sorted(out, key=lambda r: (r["location"], r["name"]))


class ShareIn(In):
    entry_id: str
    on: bool


@router.post("/logins/share")
def share_login(body: ShareIn, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, "")
    _need(s.role == "owner", "Only the owner shares logins with the social media team")
    e = db.get(VaultEntry, body.entry_id)
    _need(bool(e) and e.location_id == s.location_id, "Login not found", 404)
    x = db.scalar(select(MkLoginShare).where(MkLoginShare.entry_id == e.id))
    if body.on and not x:
        db.add(MkLoginShare(brand_id=s.brand_id, location_id=s.location_id, entry_id=e.id, shared_by=mk.who(user)))
        mk.tell(db, s.brand_id, None, mk.team_of(db, s.brand_id), "login",
                f"{_loc_name(db, s.location_id)} shared the login {e.name} with the social media team.",
                mk.link_brand(s.brand_id, "logins"))
    elif not body.on and x:
        db.delete(x)
    audit(db, user, "share" if body.on else "unshare", "vault_entry", e.id,
          f"{'Shared' if body.on else 'Stopped sharing'} {e.name} with the social media team", location_id=s.location_id)
    db.commit()
    return {"shared": body.on}


class SecretIn(In):
    action: str = "reveal"


@router.post("/logins/{share_id}/secret")
def login_secret(share_id: str, body: SecretIn, response: Response, brand_id: str,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The password, to the team member's own screen, logged with their name (SOP 9.5)."""
    from ..vault import key_problem, secret_aad, unseal
    s = _scope(db, user, "", brand_id)
    _need(s.role == "social", "Only for the social media team")
    x = db.get(MkLoginShare, share_id)
    _need(bool(x) and x.brand_id == s.brand_id and is_on(db, x.location_id, "login_vault"), "Login not found", 404)
    e = db.get(VaultEntry, x.entry_id)
    _need(bool(e) and e.active and bool(e.secret), "No password is saved for this login", 404)
    problem = key_problem(db)
    _need(not problem, problem, 503)
    value = unseal(e.secret, secret_aad(e.id, "password"))
    verb = "Copied" if body.action == "copy" else "Revealed"
    audit(db, user, body.action if body.action in ("reveal", "copy") else "reveal", "vault_entry", e.id,
          f"{verb} the password of {e.name} ({_loc_name(db, e.location_id)}) as the social media team",
          location_id=e.location_id)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"value": value, "clear_after": 30}


# ----------------------------------------------------------------------------- reports

def _month(month: str) -> tuple[date, date]:
    try:
        y, m = (int(x) for x in month.split("-"))
        start = date(y, m, 1)
    except (ValueError, TypeError):
        raise HTTPException(422, "Choose the month") from None
    return start, mk.add_months(start, 1) - timedelta(days=1)


def _report(db: Session, s: Scope, user: User, month: str) -> dict:
    """The monthly performance report: promotions, posts and results for each location
    (SOP 11 and 14.9)."""
    start, end = _month(month)
    locs = mk.brand_locations(db, s.brand_id)
    if s.role == "owner":
        locs = [loc for loc in locs if loc.id == s.location_id]
    promos = [p for p in db.scalars(select(MkPromotion).where(
        MkPromotion.brand_id == s.brand_id, MkPromotion.kind == "promotion", MkPromotion.published.is_(True),
        MkPromotion.start_date <= end, MkPromotion.end_date >= start).order_by(MkPromotion.start_date))]
    posts = list(db.scalars(select(MkPost).where(MkPost.brand_id == s.brand_id, MkPost.status == "posted",
                                                 MkPost.post_date >= start, MkPost.post_date <= end)))
    costs = list(db.scalars(select(MkCost).where(MkCost.brand_id == s.brand_id, MkCost.spent_on >= start,
                                                 MkCost.spent_on <= end)))
    keys = ("reach", "likes", "comments", "shares", "clicks")

    def sums(rows):
        out = {k: 0 for k in keys}
        for p in rows:
            for k in keys:
                out[k] += int((p.results or {}).get(k) or 0)
        return out

    by_loc = []
    for loc in locs:
        lp = [p for p in promos if mk.for_location(p, loc.id)]
        res = {r.promotion_id: r for r in db.scalars(select(MkResult).where(
            MkResult.location_id == loc.id, MkResult.promotion_id.in_([p.id for p in lp])))} if lp else {}
        lposts = [p for p in posts if p.location_id in (None, loc.id)]
        spend = sum(c.amount_cents for c in costs if c.location_id == loc.id)
        by_loc.append({"location": loc.name, "location_id": loc.id, "promotions": [
            {"name": p.name, "start_date": _iso(p.start_date), "end_date": _iso(p.end_date),
             "redeemed": res[p.id].redeemed if p.id in res else None, "note": res[p.id].note if p.id in res else ""}
            for p in lp], "posts": len(lposts), "local_posts": sum(1 for p in lposts if p.kind == "local"),
            **sums(lposts), "spend": money(spend)})
    by_promo = []
    for p in promos:
        rs = list(db.scalars(select(MkResult).where(MkResult.promotion_id == p.id)))
        if s.role == "owner":
            rs = [r for r in rs if r.location_id in {loc.id for loc in locs}]
        pp = [x for x in posts if x.promotion_id == p.id]
        spent = sum(c.amount_cents for c in costs if c.promotion_id == p.id
                    and (s.role == "admin" or c.location_id in {loc.id for loc in locs}))
        by_promo.append({"name": p.name, "id": p.id, "start_date": _iso(p.start_date), "end_date": _iso(p.end_date),
                         "where": promo_brief(p, db)["where"], "redeemed": sum(r.redeemed or 0 for r in rs),
                         "results": len(rs), "posts": len(pp), **sums(pp), "spend": money(spent)})
    shown = [c for c in costs if s.role == "admin" or c.location_id in {loc.id for loc in locs}]
    return {"month": month, "from": start.isoformat(), "to": end.isoformat(), "locations": by_loc,
            "promotions": by_promo, "totals": {"promotions": len(promos), "posts": len(posts), **sums(posts),
                                               "spend": money(sum(c.amount_cents for c in shown))}}


@router.get("/reports")
def reports(month: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner"), "Only Corporate and owners see the reports")
    return _report(db, s, user, month)


@router.get("/reports.csv")
def reports_csv(month: str, location_id: str = "", brand_id: str = "", user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    _need(s.role in ("admin", "owner"), "Only Corporate and owners see the reports")
    rep = _report(db, s, user, month)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Location", "Promotion", "Start", "End", "Redeemed", "Note"])
    for loc in rep["locations"]:
        for p in loc["promotions"] or [{"name": "", "start_date": "", "end_date": "", "redeemed": "", "note": ""}]:
            w.writerow([loc["location"], p["name"], p["start_date"], p["end_date"],
                        "" if p["redeemed"] is None else p["redeemed"], p["note"]])
    w.writerow([])
    w.writerow(["Location", "Posts", "Location posts", "Reach", "Likes", "Comments", "Shares", "Clicks", "Spend"])
    for loc in rep["locations"]:
        w.writerow([loc["location"], loc["posts"], loc["local_posts"], loc["reach"], loc["likes"], loc["comments"],
                    loc["shares"], loc["clicks"], loc["spend"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="marketing-report-{month}.csv"'})


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str = "", brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, location_id, brand_id)
    rows = notices.notices_for(db, user, mk.MODULE, brand_id=s.brand_id if s.role == "admin" else None,
                               location_id=s.location_id)
    return [notices.notice_out(n, user) for n in rows]


class ReadIn(In):
    location_id: str = ""
    brand_id: str = ""
    ids: list[int] | None = None


@router.post("/alerts/read")
def alerts_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = _scope(db, user, body.location_id, body.brand_id)
    n = notices.mark_read(db, user, mk.MODULE, body.ids, brand_id=s.brand_id if s.role == "admin" else None,
                          location_id=s.location_id)
    return {"read": n}


