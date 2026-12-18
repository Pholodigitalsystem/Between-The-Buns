"""Emergency Contact List (Phase 1 Task Management, module 9), following SOP - Emergency Contact
List Module. Who may do what is in app/emergency.py.

Every location has 2 to 3 ranked contacts for each category; Corporate (admins) can set
franchise-wide defaults that show at every location until the location hides them. Calls are
logged with their outcome; an entry stays open until it is resolved and a manager or owner has
closed it. Contacts are never deleted, only marked inactive.
"""
import base64
import binascii
import csv
import io
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import admin_of_brand, current_user, is_admin
from ..emergency import (FIELD_KINDS, MAX_CONTACTS, METHODS, OUTCOMES, OVERDUE_DAYS, ROLE_NAMES,
                         after_attempt, alert, alert_visible, assigned_ids, categories_for,
                         category_name, contact_list, default_changed, edits, location_ids,
                         owns, people_at, place_for, put_new_contact_in_order, rank_name,
                         refresh, role_at, sees_contacts, settings_for, valid_category,
                         verify_due, write_order)
from ..models import (Brand, EcAlert, EcAttempt, EcCall, EcCategory, EcContact, EcField,
                      EcFieldValue, EcPlace, EcViewer, Location, Photo, User, utcnow)
from ..phase1 import is_on

router = APIRouter(prefix="/api/emergency", tags=["emergency contacts"])

MAX_PHOTO_BYTES = 600_000
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
CONTACT_FIELDS = ["company", "contact_name", "phone", "phone_label", "after_hours_phone",
                  "after_hours_label", "email", "hours", "response", "account_number",
                  "service_area", "building_address", "lease_reference", "notes"]


# ----------------------------------------------------------------------------- checks

def _role(db: Session, user: User, location_id: str) -> str:
    role = role_at(db, user, location_id or "")
    if not role:
        raise HTTPException(404, "Location not found, or Emergency Contacts is not turned on there")
    return role


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise HTTPException(403, what)


def _viewer(db, user, location_id) -> str:
    role = _role(db, user, location_id)
    _need(sees_contacts(role), "The contact list is for managers and assigned supervisors. "
                               "The safety steps are on the Emergency tab.")
    return role


def _editor(db, user, location_id) -> str:
    role = _role(db, user, location_id)
    _need(edits(role), "Only the manager, the owner or an admin can do this")
    return role


def _owner(db, user, location_id) -> str:
    role = _role(db, user, location_id)
    _need(owns(role), "Only the owner (or an admin) can do this")
    return role


def _loc(db: Session, location_id: str) -> Location:
    return db.get(Location, location_id)


def _contact_at(db: Session, contact_id: str, loc: Location) -> EcContact:
    c = db.get(EcContact, contact_id)
    if not c or c.brand_id != loc.brand_id or (c.location_id and c.location_id != loc.id):
        raise HTTPException(404, "Contact not found")
    return c


def _may_change(role: str, c: EcContact) -> None:
    if c.location_id:
        _need(edits(role), "Only the manager, the owner or an admin can change this contact")
    else:
        _need(role == "admin", "This is a franchise-wide default: only Corporate (an admin) can "
                               "change it. You can hide it here and add your own.")


def _iso(v) -> str | None:
    return (v.isoformat() if v else None)


def _verify_state(c: EcContact) -> str:
    due = verify_due(c)
    today = date.today()
    if today < due:
        return "ok"
    return "overdue" if (today - due).days >= OVERDUE_DAYS else "due"


def contact_out(db: Session, c: EcContact, place: EcPlace | None = None, rank: str = "") -> dict:
    out = {k: getattr(c, k) for k in CONTACT_FIELDS}
    out.update({"id": c.id, "scope": "location" if c.location_id else "brand",
                "category": c.category, "active": c.active, "inactive_reason": c.inactive_reason,
                "inactive_at": c.inactive_at, "last_used_at": c.last_used_at,
                "last_verified_at": c.last_verified_at, "verified_by_name": c.verified_by_name,
                "verify_due": verify_due(c).isoformat(), "verify_state": _verify_state(c),
                "updated_at": c.updated_at, "updated_by_name": c.updated_by_name,
                "rank": rank, "flagged": bool(place and place.flagged_at),
                "fails": place.fails if place else 0, "hidden": bool(place and place.hidden)})
    return out


def _categories_with_contacts(db: Session, loc: Location, with_hidden: bool) -> list[dict]:
    rows = contact_list(db, loc, include_hidden=True)
    by_cat: dict[str, list] = {}
    for c, p in rows:
        by_cat.setdefault(c.category, []).append((c, p))
    out = []
    for cat in categories_for(db, loc):
        shown = [(c, p) for c, p in by_cat.get(cat["key"], []) if not (p and p.hidden)]
        hidden = [(c, p) for c, p in by_cat.get(cat["key"], []) if p and p.hidden]
        out.append({**cat, "contacts": [contact_out(db, c, p, rank_name(i, cat["key"]))
                                        for i, (c, p) in enumerate(shown)],
                    "hidden_defaults": [contact_out(db, c, p) for c, p in hidden]
                    if with_hidden else []})
    return out


def _fields_at(db: Session, loc: Location) -> list[EcField]:
    rows = db.scalars(select(EcField).where(EcField.brand_id == loc.brand_id,
                                            EcField.active.is_(True))
                      .order_by(EcField.position, EcField.created_at))
    return [f for f in rows if f.location_ids is None or loc.id in (f.location_ids or [])]


def _field_values(db: Session, loc_ids: list[str], field_ids: list[str]) -> dict:
    out: dict = {}
    if not loc_ids or not field_ids:
        return out
    for v in db.scalars(select(EcFieldValue).where(EcFieldValue.location_id.in_(loc_ids),
                                                   EcFieldValue.field_id.in_(field_ids))):
        out.setdefault(v.field_id, {})[v.location_id] = {
            "value": v.value, "has_photo": bool(v.photo_id), "updated_at": v.updated_at,
            "updated_by_name": v.updated_by_name}
    return out


def _visible_fields(db: Session, loc: Location, role: str) -> list[dict]:
    """The location's extra columns: staff see only the ones marked for all staff."""
    fields = [f for f in _fields_at(db, loc) if f.shown and (f.staff_see or sees_contacts(role))]
    vals = _field_values(db, [loc.id], [f.id for f in fields])
    return [{"id": f.id, "name": f.name, "kind": f.kind, "staff_see": f.staff_see,
             **vals.get(f.id, {}).get(loc.id, {"value": "", "has_photo": False})} for f in fields]


def _alerts(db: Session, loc: Location, role: str) -> list[EcAlert]:
    q = select(EcAlert).where((EcAlert.location_id == loc.id) |
                              ((EcAlert.location_id.is_(None)) & (EcAlert.brand_id == loc.brand_id)))
    rows = db.scalars(q.order_by(EcAlert.created_at.desc(), EcAlert.id.desc()).limit(300))
    return [a for a in rows if alert_visible(a, role)]


def _open_calls(db: Session, location_id: str) -> int:
    return len(list(db.scalars(select(EcCall.id).where(EcCall.location_id == location_id,
                                                       EcCall.status != "closed"))))


def _locations(db: Session, ids: list[str]) -> list[tuple[Location, str]]:
    if not ids:
        return []
    return db.execute(select(Location, Brand.name).join(Brand, Brand.id == Location.brand_id)
                      .where(Location.id.in_(ids))
                      .order_by(Brand.name, Location.city, Location.name)).all()


# ----------------------------------------------------------------------------- overview

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = location_ids(db, user)
    return {"is_admin": is_admin(user), "user_id": user.id,
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "brand_id": l.brand_id,
                           "brand_name": bn, "role": role_at(db, user, l.id, ids)}
                          for l, bn in _locations(db, ids)]}


@router.get("/overview")
def overview(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    loc = _loc(db, location_id)
    if edits(role):
        refresh(db, loc)
        db.commit()
    s = settings_for(db, loc.id)
    db.commit()
    viewer = sees_contacts(role)
    out = {"location": {"id": loc.id, "name": loc.name, "city": loc.city, "address": loc.address,
                        "phone": loc.phone},
           "role": role, "role_name": ROLE_NAMES[role], "sees_contacts": viewer,
           "can_edit": edits(role), "can_own": owns(role), "is_admin": role == "admin",
           "after_hours": s.after_hours or [], "fields": _visible_fields(db, loc, role),
           "insurance_link": is_on(db, loc.id, "compliance") and owns(role),
           "categories": [], "responsibilities": "", "open_calls": 0, "alerts_unread": 0,
           "outcomes": OUTCOMES, "methods": METHODS, "max_contacts": MAX_CONTACTS}
    if viewer:
        out.update(categories=_categories_with_contacts(db, loc, edits(role)),
                   responsibilities=s.responsibilities, open_calls=_open_calls(db, loc.id))
    if edits(role):
        out["alerts_unread"] = sum(1 for a in _alerts(db, loc, role)
                                   if user.id not in (a.read_by or []))
    return out


# ----------------------------------------------------------------------------- contacts

class ContactIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    scope: str = "location"  # location / brand (franchise-wide default, admins only)
    category: str = Field(min_length=1, max_length=60)
    company: str = Field(min_length=1, max_length=200)
    contact_name: str = Field("", max_length=200)
    phone: str = Field("", max_length=40)
    phone_label: str = Field("", max_length=60)
    after_hours_phone: str = Field("", max_length=40)
    after_hours_label: str = Field("", max_length=60)
    email: str = Field("", max_length=200)
    hours: str = Field("", max_length=200)
    response: str = Field("", max_length=200)
    account_number: str = Field("", max_length=100)
    service_area: str = Field("", max_length=200)
    building_address: str = Field("", max_length=300)
    lease_reference: str = Field("", max_length=200)
    notes: str = Field("", max_length=2000)


def _check_contact(body: ContactIn) -> None:
    if not (body.phone or body.after_hours_phone or body.email):
        raise HTTPException(422, "Add at least one phone number or an email")
    if body.email and ("@" not in body.email or " " in body.email):
        raise HTTPException(422, "That email does not look right")


def _room(db: Session, loc: Location, category: str, extra: str = "") -> None:
    n = len(contact_list(db, loc, category))
    if n >= MAX_CONTACTS:
        raise HTTPException(409, f"{category_name(db, category)} already has {MAX_CONTACTS} "
                                 f"contacts at {loc.name}{extra}. Mark one inactive, or hide a "
                                 "franchise-wide default, first.")


@router.post("/contacts")
def add_contact(body: ContactIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _editor(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    if body.scope == "brand":
        _need(role == "admin", "Only Corporate (an admin) sets franchise-wide defaults")
    if not valid_category(db, loc, body.category):
        raise HTTPException(422, "Choose a category")
    if body.scope == "brand" and body.category.startswith("c:"):
        cat = db.get(EcCategory, body.category[2:])
        if cat.location_id:
            raise HTTPException(422, "That category is only for one location")
    _check_contact(body)
    if body.scope == "brand":
        n = len(list(db.scalars(select(EcContact.id).where(
            EcContact.brand_id == loc.brand_id, EcContact.location_id.is_(None),
            EcContact.category == body.category, EcContact.active.is_(True)))))
        if n >= MAX_CONTACTS:
            raise HTTPException(409, f"There are already {MAX_CONTACTS} franchise-wide "
                                     f"{category_name(db, body.category)} contacts.")
    else:
        _room(db, loc, body.category)
    now = utcnow()
    c = EcContact(brand_id=loc.brand_id, location_id=loc.id if body.scope != "brand" else None,
                  category=body.category, **{k: getattr(body, k) for k in CONTACT_FIELDS},
                  active=True, created_at=now, updated_at=now, last_verified_at=now,
                  verified_by_name=user.name, created_by_name=user.name, updated_by_name=user.name)
    db.add(c)
    db.flush()
    cname = category_name(db, c.category)
    if c.location_id:
        put_new_contact_in_order(db, loc, c)
        where = loc.name
    else:
        where = "every location of the brand (franchise-wide default)"
        default_changed(db, c, "added")
    audit(db, user, "create", "ec_contact", c.id, f"Added {cname} contact {c.company} for {where}",
          location_id=c.location_id)
    db.commit()
    return contact_out(db, c)


@router.put("/contacts/{contact_id}")
def edit_contact(contact_id: str, body: ContactIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = _contact_at(db, contact_id, loc)
    _may_change(role, c)
    _check_contact(body)
    if body.category != c.category:
        if not valid_category(db, loc, body.category):
            raise HTTPException(422, "Choose a category")
        if c.location_id:
            _room(db, loc, body.category)
    old = contact_out(db, c)
    for k in CONTACT_FIELDS:
        setattr(c, k, getattr(body, k))
    c.category = body.category
    c.updated_at, c.updated_by_name = utcnow(), user.name
    new = contact_out(db, c)
    keys = [k for k in CONTACT_FIELDS + ["category"] if old[k] != new[k]]
    if not c.location_id and keys:
        default_changed(db, c, "changed")
    audit(db, user, "update", "ec_contact", c.id,
          f"Changed {category_name(db, c.category)} contact {c.company}",
          old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=c.location_id)
    db.commit()
    return new


class InactiveIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    reason: str = Field("", max_length=300)


@router.post("/contacts/{contact_id}/inactive")
def mark_inactive(contact_id: str, body: InactiveIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """SOP 6.4: not deleted, so the history stays. The owner is told (SOP section 11)."""
    role = _role(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = _contact_at(db, contact_id, loc)
    _may_change(role, c)
    if not body.reason:
        raise HTTPException(422, "Say why it no longer works")
    if not c.active:
        return contact_out(db, c)
    c.active, c.inactive_reason, c.inactive_at = False, body.reason, utcnow()
    c.updated_at, c.updated_by_name = c.inactive_at, user.name
    cname = category_name(db, c.category)
    if c.location_id:
        alert(db, c.brand_id, loc.id, ["owner"], "inactive",
              f"{user.name} marked the {cname} contact {c.company} at {loc.name} inactive: "
              f"{body.reason}", c.id)
    else:
        default_changed(db, c, f"marked inactive ({body.reason})")
    audit(db, user, "inactive", "ec_contact", c.id,
          f"Marked {cname} contact {c.company} inactive: {body.reason}", location_id=c.location_id)
    db.commit()
    return contact_out(db, c)


class LocIn(BaseModel):
    location_id: str


@router.post("/contacts/{contact_id}/active")
def mark_active(contact_id: str, body: LocIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = _contact_at(db, contact_id, loc)
    _may_change(role, c)
    if c.active:
        return contact_out(db, c)
    if c.location_id:
        _room(db, loc, c.category)
    c.active, c.inactive_reason, c.inactive_at = True, "", None
    c.updated_at, c.updated_by_name = utcnow(), user.name
    if not c.location_id:
        default_changed(db, c, "brought back")
    audit(db, user, "active", "ec_contact", c.id,
          f"Brought back {category_name(db, c.category)} contact {c.company}",
          location_id=c.location_id)
    db.commit()
    return contact_out(db, c)


@router.post("/contacts/{contact_id}/verify")
def verify(contact_id: str, body: LocIn, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """SOP 9.1: the numbers still work. This also clears a review flag at this location."""
    _editor(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = _contact_at(db, contact_id, loc)
    if not c.active:
        raise HTTPException(409, "This contact is inactive")
    c.last_verified_at, c.verified_by_name = utcnow(), user.name
    p = db.scalar(select(EcPlace).where(EcPlace.location_id == loc.id, EcPlace.contact_id == c.id))
    if p:
        p.fails, p.flagged_at = 0, None
    audit(db, user, "verify", "ec_contact", c.id,
          f"Confirmed the numbers of {category_name(db, c.category)} contact {c.company}"
          f"{'' if c.location_id else ' (franchise-wide)'}", location_id=loc.id)
    db.commit()
    return contact_out(db, c, p)


class HideIn(BaseModel):
    location_id: str
    hidden: bool


@router.post("/contacts/{contact_id}/hide")
def hide_default(contact_id: str, body: HideIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """SOP 6.1: a franchise-wide default shows until the owner or manager replaces it here."""
    _editor(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = _contact_at(db, contact_id, loc)
    if c.location_id:
        raise HTTPException(422, "Only franchise-wide defaults can be hidden. Mark this one "
                                 "inactive instead.")
    p = db.scalar(select(EcPlace).where(EcPlace.location_id == loc.id, EcPlace.contact_id == c.id))
    if not body.hidden and p and p.hidden:
        _room(db, loc, c.category)
    if not p:
        if not body.hidden:
            return {"ok": True}
        p = place_for(db, loc.id, c.id)
    p.hidden = body.hidden
    cname = category_name(db, c.category)
    audit(db, user, "hide" if body.hidden else "show", "ec_contact", c.id,
          f"{'Hid' if body.hidden else 'Showed again'} the franchise-wide {cname} contact "
          f"{c.company} at {loc.name}", location_id=loc.id)
    db.commit()
    return {"ok": True}


class OrderIn(BaseModel):
    location_id: str
    category: str
    ids: list[str]


@router.post("/order")
def set_order(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 6.3: the manager or owner moves a contact up or down the call order."""
    _editor(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    now = [c.id for c, _ in contact_list(db, loc, body.category)]
    if sorted(now) != sorted(body.ids):
        raise HTTPException(409, "The list changed. Open it again and retry.")
    write_order(db, loc.id, body.ids)
    names = {c.id: c.company for c, _ in contact_list(db, loc, body.category)}
    audit(db, user, "order", "ec_contact", body.category,
          f"Changed the call order of {category_name(db, body.category)} at {loc.name}: "
          + ", ".join(names[i] for i in body.ids), location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.get("/inactive")
def inactive(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _editor(db, user, location_id)
    loc = _loc(db, location_id)
    rows = db.scalars(select(EcContact).where(
        EcContact.brand_id == loc.brand_id, EcContact.active.is_(False),
        (EcContact.location_id == loc.id) | (EcContact.location_id.is_(None)))
        .order_by(EcContact.inactive_at.desc()))
    return [{**contact_out(db, c), "category_name": category_name(db, c.category)} for c in rows]


# ----------------------------------------------------------------------------- categories

class CategoryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    scope: str = "location"
    name: str = Field(min_length=1, max_length=80)
    use: str = Field("", max_length=200)


@router.post("/categories")
def add_category(body: CategoryIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """SOP section 4: Corporate and the owner can add categories."""
    role = _owner(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    if body.scope == "brand":
        _need(role == "admin", "Only Corporate (an admin) adds a category for every location")
    names = {c["name"].lower() for c in categories_for(db, loc)}
    if body.name.lower() in names:
        raise HTTPException(409, "There is already a category with that name")
    c = EcCategory(brand_id=loc.brand_id, location_id=None if body.scope == "brand" else loc.id,
                   name=body.name, use=body.use, active=True, created_by_name=user.name)
    db.add(c)
    db.flush()
    audit(db, user, "create", "ec_category", c.id,
          f"Added the category {c.name} for "
          f"{'every location of the brand' if body.scope == 'brand' else loc.name}",
          location_id=c.location_id)
    db.commit()
    return {"key": f"c:{c.id}", "name": c.name}


@router.post("/categories/{category_id}/remove")
def remove_category(category_id: str, body: LocIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    role = _owner(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    c = db.get(EcCategory, category_id)
    if not c or not c.active or c.brand_id != loc.brand_id or c.location_id not in (None, loc.id):
        raise HTTPException(404, "Category not found")
    if not c.location_id:
        _need(role == "admin", "Only Corporate (an admin) removes a category of every location")
    key = f"c:{c.id}"
    if db.scalar(select(EcContact.id).where(EcContact.category == key, EcContact.active.is_(True))):
        raise HTTPException(409, "Mark its contacts inactive (or move them) first")
    c.active = False
    audit(db, user, "remove", "ec_category", c.id, f"Removed the category {c.name}",
          location_id=c.location_id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- service call log

def _call_out(db: Session, c: EcCall, role: str, tries: list[EcAttempt] | None = None) -> dict:
    if tries is None:
        tries = list(db.scalars(select(EcAttempt).where(EcAttempt.call_id == c.id)
                                .order_by(EcAttempt.at, EcAttempt.id)))
    out = {"id": c.id, "location_id": c.location_id, "category": c.category,
           "category_name": category_name(db, c.category), "problem": c.problem,
           "status": c.status, "all_failed": c.all_failed, "created_at": c.created_at,
           "created_by_name": c.created_by_name, "resolved_at": c.resolved_at,
           "resolved_by_name": c.resolved_by_name, "resolution": c.resolution,
           "closed_at": c.closed_at, "closed_by_name": c.closed_by_name,
           "attempts": [{"id": t.id, "contact_id": t.contact_id, "company": t.company,
                         "method": t.method, "outcome": t.outcome,
                         "outcome_name": OUTCOMES.get(t.outcome, t.outcome), "note": t.note,
                         "at": t.at, "by_name": t.by_name} for t in tries],
           "job_date": c.job_date}
    if edits(role):  # SOP 18: the manager and the owner see the costs
        out.update(cost=None if c.cost_cents is None else c.cost_cents / 100,
                   has_photo=bool(c.photo_id), work_note=c.work_note)
    return out


def _call(db: Session, user: User, call_id: str) -> tuple[EcCall, str, Location]:
    c = db.get(EcCall, call_id)
    role = role_at(db, user, c.location_id) if c else None
    if not c or not sees_contacts(role):
        raise HTTPException(404, "Service call not found")
    return c, role, _loc(db, c.location_id)


@router.get("/calls")
def calls(location_id: str, category: str = "", status: str = "open",
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _viewer(db, user, location_id)
    q = select(EcCall).where(EcCall.location_id == location_id)
    if category:
        q = q.where(EcCall.category == category)
    if status == "open":
        q = q.where(EcCall.status != "closed")
    elif status == "closed":
        q = q.where(EcCall.status == "closed")
    rows = list(db.scalars(q.order_by(EcCall.created_at.desc()).limit(300)))
    tries: dict[str, list] = {}
    for t in db.scalars(select(EcAttempt).where(EcAttempt.call_id.in_([r.id for r in rows] or [""]))
                        .order_by(EcAttempt.at, EcAttempt.id)):
        tries.setdefault(t.call_id, []).append(t)
    return {"calls": [_call_out(db, r, role, tries.get(r.id, [])) for r in rows],
            "sees_costs": edits(role)}


class AttemptIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    category: str
    call_id: str = ""
    contact_id: str = ""
    company: str = Field("", max_length=200)  # when the company is not in the list
    method: str = "call"
    outcome: str
    problem: str = Field("", max_length=2000)
    note: str = Field("", max_length=500)


@router.post("/attempts")
def add_attempt(body: AttemptIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 7.4 and section 8: every call, text or email and its outcome goes in the log. The
    first one about a problem opens a log entry; the next ones join it."""
    role = _viewer(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    if body.outcome not in OUTCOMES:
        raise HTTPException(422, "Choose an outcome")
    if body.method not in METHODS:
        raise HTTPException(422, "Choose call, text or email")
    if not valid_category(db, loc, body.category):
        raise HTTPException(422, "Choose a category")
    company = body.company
    if body.contact_id:
        listed = {c.id: c for c, _ in contact_list(db, loc, body.category, include_hidden=True)}
        if body.contact_id not in listed:
            raise HTTPException(404, "That contact is not in this category here")
        company = listed[body.contact_id].company
    elif not company:
        raise HTTPException(422, "Choose the contact, or type the company's name")
    now = utcnow()
    call = None
    if body.call_id:
        call = db.get(EcCall, body.call_id)
        if not call or call.location_id != loc.id or call.category != body.category \
                or call.status == "closed":
            call = None  # the entry was closed meanwhile: start a new one
    new_call = call is None
    if new_call:
        call = EcCall(location_id=loc.id, category=body.category, problem=body.problem,
                      status="open", created_at=now, created_by=user.id,
                      created_by_name=user.name)
        db.add(call)
        db.flush()
    elif body.problem and not call.problem:
        call.problem = body.problem
    att = EcAttempt(call_id=call.id, contact_id=body.contact_id or None, company=company,
                    method=body.method, outcome=body.outcome, note=body.note, at=now,
                    by_id=user.id, by_name=user.name)
    db.add(att)
    db.flush()
    after_attempt(db, loc, call, att)
    cname = category_name(db, call.category)
    if new_call and not edits(role):
        alert(db, loc.brand_id, loc.id, ["manager", "owner"], "new_call",
              f"{user.name} logged a {cname} call at {loc.name}"
              f"{': ' + call.problem[:150] if call.problem else ''}. It stays open until it is "
              "resolved and closed by a manager or owner.", call_id=call.id, key=f"call:{call.id}")
    audit(db, user, "call", "ec_call", call.id,
          f"{METHODS[body.method]} to {company} ({cname}) at {loc.name}: "
          f"{OUTCOMES[body.outcome]}", location_id=loc.id)
    db.commit()
    return _call_out(db, call, role)


class WorkIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    job_date: str = ""
    cost: float | None = Field(None, ge=0, le=1_000_000)
    photo_id: str | None = None  # None: keep the saved photo; "": remove it
    work_note: str = Field("", max_length=2000)
    problem: str | None = Field(None, max_length=2000)


@router.put("/calls/{call_id}")
def save_work(call_id: str, body: WorkIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """SOP 8.2: after the work is done, the manager adds the job date, cost and a photo."""
    call, role, loc = _call(db, user, call_id)
    _need(edits(role), "Only the manager, the owner or an admin adds the job details")
    if body.job_date:
        try:
            date.fromisoformat(body.job_date)
        except ValueError:
            raise HTTPException(422, "Choose the job date")
    if body.photo_id and body.photo_id != call.photo_id:
        p = db.get(Photo, body.photo_id)
        if not p or p.location_id != loc.id or p.purpose != "emergency":
            raise HTTPException(422, "That photo could not be found")
    if body.photo_id is not None:
        call.photo_id = body.photo_id or None
    old = {"job_date": call.job_date, "cost": None if call.cost_cents is None
           else call.cost_cents / 100}
    call.job_date = body.job_date or None
    call.cost_cents = None if body.cost is None else round(body.cost * 100)
    call.work_note = body.work_note
    if body.problem is not None:
        call.problem = body.problem
    new = {"job_date": call.job_date, "cost": body.cost}
    audit(db, user, "update", "ec_call", call.id,
          f"Added the job details of the {category_name(db, call.category)} call at {loc.name}",
          old=old, new=new, location_id=loc.id)
    db.commit()
    return _call_out(db, call, role)


class ResolveIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    resolution: str = Field("", max_length=2000)


@router.post("/calls/{call_id}/resolve")
def resolve(call_id: str, body: ResolveIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """SOP 8.4: an entry stays open until the problem is resolved and the manager or owner has
    been told. A manager, owner or admin resolving it closes it; anyone else's waits for them."""
    call, role, loc = _call(db, user, call_id)
    if call.status == "closed":
        return _call_out(db, call, role)
    now = utcnow()
    if call.status == "open":
        call.resolved_at, call.resolved_by_name, call.resolution = now, user.name, body.resolution
    cname = category_name(db, call.category)
    if edits(role):
        call.status, call.closed_at, call.closed_by_name = "closed", now, user.name
        if body.resolution and not call.resolution:
            call.resolution = body.resolution
        summary = f"Closed the {cname} call at {loc.name}"
    else:
        call.status = "resolved"
        alert(db, loc.brand_id, loc.id, ["manager", "owner"], "resolved",
              f"{user.name} marked the {cname} call at {loc.name} resolved"
              f"{': ' + body.resolution[:150] if body.resolution else ''}. Check it and close it.",
              call_id=call.id, key=f"resolved:{call.id}")
        summary = f"Marked the {cname} call at {loc.name} resolved"
    audit(db, user, "resolve", "ec_call", call.id, summary, location_id=loc.id)
    db.commit()
    return _call_out(db, call, role)


@router.post("/calls/{call_id}/reopen")
def reopen(call_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    call, role, loc = _call(db, user, call_id)
    _need(edits(role), "Only the manager, the owner or an admin can open it again")
    call.status, call.closed_at, call.closed_by_name = "open", None, ""
    call.resolved_at, call.resolved_by_name = None, ""
    audit(db, user, "reopen", "ec_call", call.id,
          f"Opened the {category_name(db, call.category)} call at {loc.name} again",
          location_id=loc.id)
    db.commit()
    return _call_out(db, call, role)


class PhotoIn(BaseModel):
    location_id: str
    data_url: str = Field(max_length=900_000)


@router.post("/photos")
def add_photo(body: PhotoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _editor(db, user, body.location_id)
    try:
        head, b64 = body.data_url.split(",", 1)
        ctype = head.removeprefix("data:").split(";")[0]
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "That photo could not be read")
    if ctype not in PHOTO_TYPES:
        raise HTTPException(422, "Use a photo (JPEG, PNG or WebP)")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "The photo is too large")
    p = Photo(location_id=body.location_id, content_type=ctype, content=raw, created_by=user.id,
              purpose="emergency")
    db.add(p)
    db.commit()
    return {"id": p.id}


def _photo(db: Session, photo_id: str | None, location_id: str) -> Response:
    p = db.get(Photo, photo_id) if photo_id else None
    if not p or p.location_id != location_id or p.purpose != "emergency":
        raise HTTPException(404, "No photo")
    return Response(p.content, media_type=p.content_type, headers={"Cache-Control": "no-store"})


@router.get("/calls/{call_id}/photo")
def call_photo(call_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    call, role, _ = _call(db, user, call_id)
    _need(edits(role), "Only the manager, the owner or an admin sees the invoice")
    return _photo(db, call.photo_id, call.location_id)


# ----------------------------------------------------------------------------- exports

def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _csv(rows: list[list], name: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow([_csv_cell(x) for x in r])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "Cache-Control": "no-store"})


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in s.lower()).strip("-")


@router.get("/export/contacts.csv")
def export_contacts(location_id: str, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    _editor(db, user, location_id)
    loc = _loc(db, location_id)
    rows = [["Location", "Category", "Rank", "Company", "Contact person", "Phone", "Phone label",
             "After-hours phone", "After-hours label", "Email", "Hours", "Response",
             "Account or policy number", "Service area", "Building address and unit",
             "Lease reference", "Notes", "Franchise-wide default", "Last used", "Last verified"]]
    for cat in _categories_with_contacts(db, loc, False):
        for c in cat["contacts"]:
            rows.append([loc.name, cat["name"], c["rank"]] + [c[k] for k in CONTACT_FIELDS]
                        + ["Yes" if c["scope"] == "brand" else "No",
                           _iso(c["last_used_at"]), _iso(c["last_verified_at"])])
    audit(db, user, "export", "ec_contact", loc.id, f"Exported the contact list of {loc.name}",
          location_id=loc.id)
    db.commit()
    return _csv(rows, f"emergency-contacts-{_slug(loc.name)}.csv")


@router.get("/export/calls.csv")
def export_calls(location_id: str, category: str = "", user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    _editor(db, user, location_id)
    loc = _loc(db, location_id)
    q = select(EcCall).where(EcCall.location_id == loc.id)
    if category:
        q = q.where(EcCall.category == category)
    rows = [["Location", "Category", "Problem", "Opened", "Opened by", "Calls (company, outcome, "
             "who, when)", "Status", "Resolved by", "Resolution", "Closed by", "Job date", "Cost",
             "Work note"]]
    for c in db.scalars(q.order_by(EcCall.created_at)):
        tries = db.scalars(select(EcAttempt).where(EcAttempt.call_id == c.id)
                           .order_by(EcAttempt.at, EcAttempt.id))
        rows.append([loc.name, category_name(db, c.category), c.problem, _iso(c.created_at),
                     c.created_by_name,
                     "; ".join(f"{t.company}: {OUTCOMES.get(t.outcome, t.outcome)} "
                               f"({METHODS.get(t.method, t.method)} by {t.by_name}, "
                               f"{t.at:%Y-%m-%d %H:%M} UTC)" for t in tries),
                     {"open": "Open", "resolved": "Resolved, waiting for the manager",
                      "closed": "Closed"}.get(c.status, c.status),
                     c.resolved_by_name, c.resolution, c.closed_by_name, c.job_date or "",
                     "" if c.cost_cents is None else f"{c.cost_cents / 100:.2f}", c.work_note])
    audit(db, user, "export", "ec_call", loc.id, f"Exported the service call log of {loc.name}",
          location_id=loc.id)
    db.commit()
    return _csv(rows, f"service-calls-{_slug(loc.name)}.csv")


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _editor(db, user, location_id)
    loc = _loc(db, location_id)
    refresh(db, loc)
    db.commit()
    return [{"id": a.id, "kind": a.kind, "message": a.message, "contact_id": a.contact_id,
             "call_id": a.call_id, "corporate": a.location_id is None,
             "created_at": a.created_at, "read": user.id in (a.read_by or [])}
            for a in _alerts(db, loc, role)]


@router.post("/alerts/read")
def alerts_read(body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _editor(db, user, body.location_id)
    for a in _alerts(db, _loc(db, body.location_id), role):
        if user.id not in (a.read_by or []):
            a.read_by = [*(a.read_by or []), user.id]
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- settings

class AfterHoursRow(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    when: str = Field("", max_length=120)
    who: str = Field("", max_length=120)
    phone: str = Field("", max_length=40)


class SettingsIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    responsibilities: str = Field("", max_length=4000)
    after_hours: list[AfterHoursRow] = Field(default_factory=list, max_length=20)


@router.put("/settings/{location_id}")
def save_settings(location_id: str, body: SettingsIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """The landlord's responsibilities (SOP 14.2) and the after-hours "who to call first" list
    (SOP 13.11), both set by the owner."""
    _owner(db, user, location_id)
    loc = _loc(db, location_id)
    s = settings_for(db, loc.id)
    rows = [r.model_dump() for r in body.after_hours if r.when or r.who or r.phone]
    old = {"responsibilities": s.responsibilities, "after_hours": s.after_hours}
    s.responsibilities, s.after_hours = body.responsibilities, rows
    s.updated_at, s.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "ec_settings", loc.id,
          f"Changed the landlord note and after-hours list of {loc.name}", old=old,
          new={"responsibilities": s.responsibilities, "after_hours": rows}, location_id=loc.id)
    db.commit()
    return {"responsibilities": s.responsibilities, "after_hours": s.after_hours}


@router.get("/viewers")
def viewers(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Staff of the location, and which of them the manager assigned as supervisor."""
    _editor(db, user, location_id)
    chosen = assigned_ids(db, location_id)
    return [{"id": p.id, "name": p.name, "role": p.role,
             "always": p.role in ("owner", "manager", "supervisor"),
             "assigned": p.role in ("owner", "manager", "supervisor") or p.id in chosen}
            for p in people_at(db, location_id) if p.role in ("owner", "manager", "supervisor",
                                                              "staff")]


class ViewersIn(BaseModel):
    user_ids: list[str] = []


@router.put("/viewers/{location_id}")
def set_viewers(location_id: str, body: ViewersIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    _editor(db, user, location_id)
    loc = _loc(db, location_id)
    staff = {p.id: p for p in people_at(db, location_id) if p.role == "staff"}
    want = {i for i in body.user_ids if i in staff}
    have = assigned_ids(db, location_id)
    for i in want - have:
        db.add(EcViewer(location_id=loc.id, user_id=i, granted_by_name=user.name))
    if have - want:
        db.execute(delete(EcViewer).where(EcViewer.location_id == loc.id,
                                          EcViewer.user_id.in_(list(have - want))))
    if want != have:
        added = ", ".join(sorted(staff[i].name for i in want - have)) or "nobody"
        removed = ", ".join(sorted(staff[i].name for i in (have - want) if i in staff)) or "nobody"
        audit(db, user, "update", "ec_viewer", loc.id,
              f"Assigned supervisors at {loc.name}: added {added}; removed {removed}",
              location_id=loc.id)
    db.commit()
    return {"user_ids": sorted(want)}


# ----------------------------------------------------------------------------- locations table

def _field_rights(db: Session, user: User, f: EcField) -> bool:
    """Admins change every column of their brands; an owner the ones for their own locations."""
    if is_admin(user):
        return admin_of_brand(db, user, f.brand_id)
    if f.location_ids is None or user.role != "owner":
        return False
    mine = set(location_ids(db, user))
    return bool(f.location_ids) and set(f.location_ids) <= mine


@router.get("/table")
def table(brand_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP section 16: a column for each location, to compare them side by side."""
    ids_all = location_ids(db, user)
    roles = {i: role_at(db, user, i, ids_all) for i in ids_all}
    locs = [(l, bn) for l, bn in _locations(db, ids_all) if sees_contacts(roles[l.id])]
    brands = []
    for l, bn in locs:
        if not any(b["id"] == l.brand_id for b in brands):
            brands.append({"id": l.brand_id, "name": bn})
    if brands and brand_id not in {b["id"] for b in brands}:
        brand_id = brands[0]["id"]
    locs = [l for l, _ in locs if l.brand_id == brand_id]
    cats, primary = [], {}
    for l in locs:
        for cat in _categories_with_contacts(db, l, False):
            if not any(c["key"] == cat["key"] for c in cats):
                cats.append({"key": cat["key"], "name": cat["name"], "group": cat["group"]})
            if cat["contacts"]:
                p = cat["contacts"][0]
                primary.setdefault(l.id, {})[cat["key"]] = {
                    "company": p["company"], "phone": p["phone"] or p["after_hours_phone"],
                    "scope": p["scope"], "count": len(cat["contacts"])}
    fields = list(db.scalars(select(EcField).where(EcField.brand_id == brand_id,
                                                   EcField.active.is_(True))
                             .order_by(EcField.position, EcField.created_at))) if brand_id else []
    ids = {l.id for l in locs}
    fields = [f for f in fields if f.location_ids is None or ids & set(f.location_ids or [])]
    return {"brands": brands, "brand_id": brand_id,
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "role": roles[l.id],
                           "can_edit": edits(roles[l.id])} for l in locs],
            "categories": cats, "primary": primary, "field_kinds": FIELD_KINDS,
            "fields": [{"id": f.id, "name": f.name, "kind": f.kind, "staff_see": f.staff_see,
                        "shown": f.shown, "brand_wide": f.location_ids is None,
                        "location_ids": f.location_ids, "created_by_name": f.created_by_name,
                        "can_change": _field_rights(db, user, f)} for f in fields],
            "values": _field_values(db, list(ids), [f.id for f in fields]),
            "can_add": any(owns(r) for r in roles.values()),
            "can_add_brand": is_admin(user)}


class FieldIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    brand_id: str = ""
    name: str = Field(min_length=1, max_length=80)
    kind: str = "text"
    staff_see: bool = False
    shown: bool = True
    location_ids: list[str] | None = None  # None: every location of the brand (admins)


@router.post("/fields")
def add_field(body: FieldIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.kind not in FIELD_KINDS:
        raise HTTPException(422, "Choose the kind of column")
    if body.location_ids is None:
        _need(is_admin(user), "Only Corporate (an admin) adds a column for every location")
        brand = db.get(Brand, body.brand_id)
        if not brand or not admin_of_brand(db, user, brand.id):
            raise HTTPException(404, "Brand not found")
        brand_id = brand.id
    else:
        if not body.location_ids:
            raise HTTPException(422, "Choose at least one location")
        brand_id = None
        for i in body.location_ids:
            _owner(db, user, i)
            loc = _loc(db, i)
            if brand_id and loc.brand_id != brand_id:
                raise HTTPException(422, "Choose locations of one brand")
            brand_id = loc.brand_id
    last = db.scalar(select(EcField.position).where(EcField.brand_id == brand_id)
                     .order_by(EcField.position.desc()).limit(1))
    f = EcField(brand_id=brand_id, location_ids=sorted(set(body.location_ids))
                if body.location_ids is not None else None, name=body.name, kind=body.kind,
                staff_see=body.staff_see, shown=body.shown, position=(last or 0) + 1,
                active=True, created_by=user.id, created_by_name=user.name)
    db.add(f)
    db.flush()
    audit(db, user, "create", "ec_field", f.id,
          f"Added the column {f.name} ({FIELD_KINDS[f.kind]}) for "
          f"{'every location' if f.location_ids is None else f'{len(f.location_ids)} location(s)'}")
    db.commit()
    return {"id": f.id}


def _field(db: Session, user: User, field_id: str) -> EcField:
    f = db.get(EcField, field_id)
    if not f or not f.active:
        raise HTTPException(404, "Column not found")
    _need(_field_rights(db, user, f), "Only Corporate or the owner who added it can change "
                                      "this column")
    return f


class FieldEditIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    staff_see: bool = False
    shown: bool = True


@router.put("/fields/{field_id}")
def edit_field(field_id: str, body: FieldEditIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    f = _field(db, user, field_id)
    old = {"name": f.name, "staff_see": f.staff_see, "shown": f.shown}
    f.name, f.staff_see, f.shown = body.name, body.staff_see, body.shown
    audit(db, user, "update", "ec_field", f.id, f"Changed the column {f.name}", old=old,
          new=body.model_dump())
    db.commit()
    return {"ok": True}


class MoveIn(BaseModel):
    up: bool


@router.post("/fields/{field_id}/move")
def move_field(field_id: str, body: MoveIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    f = _field(db, user, field_id)
    rows = list(db.scalars(select(EcField).where(EcField.brand_id == f.brand_id,
                                                 EcField.active.is_(True))
                           .order_by(EcField.position, EcField.created_at)))
    i = rows.index(f)
    j = i - 1 if body.up else i + 1
    if 0 <= j < len(rows):
        rows[i], rows[j] = rows[j], rows[i]
        for n, r in enumerate(rows, 1):
            r.position = n
        db.commit()
    return {"ok": True}


@router.post("/fields/{field_id}/remove")
def remove_field(field_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _field(db, user, field_id)
    f.active = False
    audit(db, user, "remove", "ec_field", f.id, f"Removed the column {f.name}")
    db.commit()
    return {"ok": True}


class ValueIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    field_id: str
    location_id: str
    value: str = Field("", max_length=1000)
    photo_id: str | None = None  # None: keep the saved photo; "": remove it


@router.put("/field-values")
def set_value(body: ValueIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _editor(db, user, body.location_id)
    loc = _loc(db, body.location_id)
    f = db.get(EcField, body.field_id)
    if not f or not f.active or f not in _fields_at(db, loc):
        raise HTTPException(404, "Column not found")
    if f.kind == "date" and body.value:
        try:
            date.fromisoformat(body.value)
        except ValueError:
            raise HTTPException(422, "Choose a date")
    if f.kind == "email" and body.value and "@" not in body.value:
        raise HTTPException(422, "That email does not look right")
    v = db.scalar(select(EcFieldValue).where(EcFieldValue.field_id == f.id,
                                             EcFieldValue.location_id == loc.id))
    if not v:
        v = EcFieldValue(field_id=f.id, location_id=loc.id, value="")
        db.add(v)
    if f.kind == "photo" and body.photo_id and body.photo_id != v.photo_id:
        p = db.get(Photo, body.photo_id)
        if not p or p.location_id != loc.id or p.purpose != "emergency":
            raise HTTPException(422, "That photo could not be found")
    old = v.value
    v.value = body.value
    if f.kind == "photo" and body.photo_id is not None:
        v.photo_id = body.photo_id or None
    v.updated_at, v.updated_by_name = utcnow(), user.name
    audit(db, user, "update", "ec_field", f.id, f"Set {f.name} for {loc.name}",
          old={"value": old}, new={"value": v.value}, location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.get("/fields/{field_id}/photo")
def field_photo(field_id: str, location_id: str, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    loc = _loc(db, location_id)
    if field_id not in {f["id"] for f in _visible_fields(db, loc, role)}:
        raise HTTPException(404, "No photo")
    v = db.scalar(select(EcFieldValue).where(EcFieldValue.field_id == field_id,
                                             EcFieldValue.location_id == loc.id))
    return _photo(db, v.photo_id if v else None, loc.id)


# ----------------------------------------------------------------------------- offline copy

@router.get("/offline")
def offline(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What this person may see, to keep on the device for when the internet is down
    (SOP 17 and 18). No costs, no call log."""
    out = []
    ids = location_ids(db, user)
    for l, bn in _locations(db, ids):
        role = role_at(db, user, l.id, ids)
        s = settings_for(db, l.id)
        row = {"id": l.id, "name": l.name, "city": l.city, "address": l.address,
               "brand_name": bn, "role": role, "sees_contacts": sees_contacts(role),
               "after_hours": s.after_hours or [],
               "fields": [{k: f[k] for k in ("name", "kind", "value")}
                          for f in _visible_fields(db, l, role) if f["kind"] != "photo"],
               "categories": [], "responsibilities": ""}
        if sees_contacts(role):
            row["responsibilities"] = s.responsibilities
            row["categories"] = [
                {"key": c["key"], "name": c["name"], "group": c["group"], "ranked": c["ranked"],
                 "contacts": [{k: x[k] for k in CONTACT_FIELDS + ["id", "rank", "scope"]}
                              for x in c["contacts"]]}
                for c in _categories_with_contacts(db, l, False) if c["contacts"]]
        out.append(row)
    db.commit()
    return {"user_id": user.id, "saved_at": utcnow(), "locations": out}


# ----------------------------------------------------------------------------- for other modules

def primary_for(db: Session, user: User, location_id: str, category: str) -> dict | None:
    """The Primary contact of a category, for another module's screen (e.g. the Compliance
    Folder's safety services), when this person may see the contact list there."""
    if not sees_contacts(role_at(db, user, location_id)):
        return None
    loc = _loc(db, location_id)
    rows = contact_list(db, loc, category)
    if not rows:
        return {"category": category, "company": "", "count": 0}
    c = rows[0][0]
    return {"category": category, "company": c.company, "contact_name": c.contact_name,
            "phone": c.phone, "after_hours_phone": c.after_hours_phone, "email": c.email,
            "account_number": c.account_number, "count": len(rows)}


def list_for(db: Session, user: User, location_id: str) -> list[dict] | None:
    """Every category that has contacts, for the Login Vault's Service contacts tab."""
    if not sees_contacts(role_at(db, user, location_id)):
        return None
    return [{"key": c["key"], "name": c["name"],
             "contacts": [{k: x[k] for k in CONTACT_FIELDS + ["rank", "scope"]}
                          for x in c["contacts"]]}
            for c in _categories_with_contacts(db, _loc(db, location_id), False) if c["contacts"]]
