"""People who can sign in, their role, brand and locations, and the activity log. Admins only,
each for what they run: the master admin everyone; an industry admin the people of their
industry's brands (and its other industry admins); a brand admin the people of their brand."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import admin_brand_ids, admin_of_brand, current_admin, is_master
from ..models import (ADMIN_ROLES, BRAND_WIDE_ROLES, ROLES, AuditLog, AuthSession, Brand, Industry, Location,
                     User, UserLocation)
from ..compliance import archive_person_certs
from ..vault import rank_of_role, start_leaver
from .brands import my_brand
from .industries import get_industry
from ..security import hash_password
from .locations import EMAIL_RE

router = APIRouter(prefix="/api", tags=["people"])


class PersonIn(BaseModel):
    email: str
    name: str
    role: str = "staff"
    brand_id: str | None = None
    industry_id: str | None = None
    location_ids: list[str] = []
    password: str


class PersonPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    brand_id: str | None = None
    industry_id: str | None = None
    location_ids: list[str] | None = None
    active: bool | None = None
    password: str | None = None  # reset by an admin


def _location_ids(db: Session, user_id: str) -> list[str]:
    return list(db.scalars(select(UserLocation.location_id).where(UserLocation.user_id == user_id)))


def person_out(db: Session, a: User) -> dict:
    role = a.role or "admin"
    brand = db.get(Brand, a.brand_id) if a.brand_id else None
    ind = db.get(Industry, a.industry_id) if a.industry_id else None
    return {"id": a.id, "email": a.email, "name": a.name, "role": role,
            "role_name": ROLES.get(role, role), "active": a.active,
            "brand_id": a.brand_id, "brand_name": brand.name if brand else "",
            "industry_id": a.industry_id, "industry_name": ind.name if ind else "",
            "location_ids": [] if role in ADMIN_ROLES else _location_ids(db, a.id),
            "last_login_at": a.last_login_at, "created_at": a.created_at}


def may_handle(db: Session, admin: User, a: User) -> bool:
    """Whether this admin may see and change this person."""
    if is_master(admin):
        return True
    role = a.role or "admin"
    if role == "admin":
        return False
    if role == "industry_admin":
        return admin.role == "industry_admin" and a.industry_id == admin.industry_id
    return admin_of_brand(db, admin, a.brand_id)


def _check_role(db: Session, admin: User, role: str, brand_id: str | None, industry_id: str | None,
                location_ids: list[str]) -> tuple[str | None, str | None, list[str]]:
    """Returns the brand, industry and locations to keep for this role, for what this admin
    may give."""
    if role not in ROLES:
        raise HTTPException(422, "Choose a role")
    if role == "admin":
        if not is_master(admin):
            raise HTTPException(403, "Only the master admin adds another master admin")
        return None, None, []  # the whole platform
    if role == "industry_admin":
        if admin.role == "industry_admin":
            industry_id = admin.industry_id
        elif not is_master(admin):
            raise HTTPException(403, "Industry admins are added by the master admin")
        if not industry_id:
            raise HTTPException(422, "Choose the industry this admin runs")
        return None, get_industry(db, industry_id, open_only=True).id, []
    if not brand_id:
        raise HTTPException(422, "Choose the brand this person works for")
    brand = my_brand(db, admin, brand_id, open_only=True)
    if role == "brand_admin":
        return brand.id, None, []  # the whole brand
    if role == "accountant" and not brand.full_package:
        raise HTTPException(422, f"An accountant can only be added when {brand.name} has the "
                                 "full package. Turn it on when you edit the brand.")
    if role in BRAND_WIDE_ROLES:
        return brand.id, None, []  # every location of the brand, in one module only
    ids = list(dict.fromkeys(location_ids))
    if not ids:
        raise HTTPException(422, "Choose at least one location for this person")
    found = set(db.scalars(select(Location.id).where(
        Location.id.in_(ids), Location.brand_id == brand.id, Location.archived.is_(False))))
    if found != set(ids):
        raise HTTPException(422, f"Choose open locations of {brand.name} only")
    return brand.id, None, ids


def _set_locations(db: Session, user_id: str, ids: list[str]) -> None:
    db.execute(delete(UserLocation).where(UserLocation.user_id == user_id))
    for lid in ids:
        db.add(UserLocation(user_id=user_id, location_id=lid))


def _names(db: Session, ids: list[str]) -> str:
    if not ids:
        return "all locations"
    return ", ".join(db.scalars(select(Location.name).where(Location.id.in_(ids))
                                .order_by(Location.name)))


@router.get("/people")
def list_people(brand_id: str = "", industry_id: str = "", admin: User = Depends(current_admin),
                db: Session = Depends(get_db)):
    q = select(User).order_by(User.name)
    if brand_id:
        q = q.where(User.brand_id == brand_id)
    rows = [a for a in db.scalars(q) if may_handle(db, admin, a)]
    if industry_id:
        brands = set(db.scalars(select(Brand.id).where(Brand.industry_id == industry_id)))
        rows = [a for a in rows if a.industry_id == industry_id or a.brand_id in brands]
    return [person_out(db, a) for a in rows]


def _where(db: Session, brand_id: str | None, industry_id: str | None, ids: list[str]) -> str:
    if brand_id:
        return f"{db.get(Brand, brand_id).name}: {_names(db, ids)}"
    if industry_id:
        return f"the industry {db.get(Industry, industry_id).name}"
    return "the whole platform"


@router.post("/people")
def add_person(body: PersonIn, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    email, name = body.email.strip().lower(), " ".join(body.name.split())
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address")
    if not name:
        raise HTTPException(422, "Name is required")
    brand_id, industry_id, ids = _check_role(db, admin, body.role, body.brand_id, body.industry_id,
                                             body.location_ids)
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(409, "There is already a person with that email")
    try:
        a = User(email=email, name=name, role=body.role, brand_id=brand_id, industry_id=industry_id,
                 password_hash=hash_password(body.password))
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.add(a)
    db.flush()
    _set_locations(db, a.id, ids)
    audit(db, admin, "create", "person", a.id,
          f"Added {ROLES[body.role]} {name} ({email}) for {_where(db, brand_id, industry_id, ids)}")
    db.commit()
    return person_out(db, a)


@router.patch("/people/{person_id}")
def update_person(person_id: str, body: PersonPatch, admin: User = Depends(current_admin),
                  db: Session = Depends(get_db)):
    a = db.get(User, person_id)
    if not a or not may_handle(db, admin, a):
        raise HTTPException(404, "Person not found")
    if a.id == admin.id and body.active is False:
        raise HTTPException(422, "You cannot turn off your own account")
    if a.id == admin.id and (body.role not in (None, a.role) or body.brand_id not in (None, a.brand_id)
                             or body.industry_id not in (None, a.industry_id)):
        raise HTTPException(422, "You cannot change your own admin role")
    notes = []
    was = a.role or "admin"
    if body.active is False and a.active and was not in ADMIN_ROLES:
        # Login Vault: their access ends now, and the logins they knew go on a checklist.
        start_leaver(db, a, _location_ids(db, a.id), admin, "account turned off")
    if body.name is not None and " ".join(body.name.split()) and \
            " ".join(body.name.split()) != a.name:
        a.name = " ".join(body.name.split())
        notes.append("name")
    if body.role is not None or body.location_ids is not None or body.brand_id is not None \
            or body.industry_id is not None:
        role = body.role or a.role or "admin"
        old_ids = _location_ids(db, a.id)
        brand_id, industry_id, ids = _check_role(
            db, admin, role, body.brand_id or a.brand_id, body.industry_id or a.industry_id,
            body.location_ids if body.location_ids is not None else old_ids)
        old_brand = db.get(Brand, a.brand_id) if a.brand_id else None
        still_over = role == "admin" or (role == "brand_admin" and brand_id == a.brand_id) or (
            role == "industry_admin" and old_brand is not None and old_brand.industry_id == industry_id)
        if was not in ADMIN_ROLES and not still_over:
            leave, why = [i for i in old_ids if i not in ids], "no longer works there"
            if brand_id != a.brand_id:
                leave, why = old_ids, "moved to another brand"
            elif rank_of_role(role) < rank_of_role(was):
                leave, why = old_ids, f"role changed to {ROLES[role]}"
            if leave:
                start_leaver(db, a, leave, admin, why)
        if role != (a.role or "admin"):
            notes.append(f"role {ROLES.get(a.role or 'admin')} → {ROLES[role]}")
            a.role = role
        if brand_id != a.brand_id:
            notes.append(f"brand {db.get(Brand, brand_id).name if brand_id else 'none'}")
            a.brand_id = brand_id
        if industry_id != a.industry_id:
            notes.append(f"industry {db.get(Industry, industry_id).name if industry_id else 'none'}")
            a.industry_id = industry_id
        if set(ids) != set(old_ids):
            _set_locations(db, a.id, ids)
            notes.append(f"locations: {_names(db, ids)}")
    if body.active is not None and body.active != a.active:
        a.active = body.active
        archive_person_certs(db, a, body.active)  # Compliance: archived, never deleted
        notes.append("turned on" if body.active else "turned off")
    if body.password:
        try:
            a.password_hash = hash_password(body.password)
        except ValueError as e:
            raise HTTPException(422, str(e))
        a.failed_logins, a.locked_until = 0, None
        notes.append("password reset")
    if body.active is False or body.password:
        db.execute(delete(AuthSession).where(AuthSession.admin_id == a.id))  # sign them out
    if notes:
        audit(db, admin, "update", "person", a.id, f"{a.name}: " + "; ".join(notes))
    db.commit()
    return person_out(db, a)


@router.get("/audit")
def audit_log(limit: int = 200, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    """The master admin: everything. Industry and brand admins: what happened in their brands."""
    q = select(AuditLog).order_by(AuditLog.id.desc())
    scope = admin_brand_ids(db, admin)
    if scope is not None:
        q = q.where(AuditLog.brand_id.in_(scope or {""}))
    rows = db.scalars(q.limit(min(max(limit, 1), 1000)))
    return [{"id": r.id, "at": r.at, "admin_name": r.admin_name, "action": r.action,
             "entity": r.entity, "summary": r.summary, "old": r.old, "new": r.new} for r in rows]
