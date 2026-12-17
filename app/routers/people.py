"""People who can sign in (admins, managers, staff), and the activity log. Admins only."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_admin
from ..models import ROLES, AuditLog, AuthSession, Location, User, UserLocation
from ..security import hash_password
from .locations import EMAIL_RE

router = APIRouter(prefix="/api", tags=["people"])


class PersonIn(BaseModel):
    email: str
    name: str
    role: str = "staff"
    location_ids: list[str] = []
    password: str


class PersonPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    location_ids: list[str] | None = None
    active: bool | None = None
    password: str | None = None  # reset by an admin


def _location_ids(db: Session, user_id: str) -> list[str]:
    return list(db.scalars(select(UserLocation.location_id).where(UserLocation.user_id == user_id)))


def person_out(db: Session, a: User) -> dict:
    role = a.role or "admin"
    return {"id": a.id, "email": a.email, "name": a.name, "role": role,
            "role_name": ROLES.get(role, role), "active": a.active,
            "location_ids": [] if role == "admin" else _location_ids(db, a.id),
            "last_login_at": a.last_login_at, "created_at": a.created_at}


def _check_role_and_locations(db: Session, role: str, location_ids: list[str]) -> list[str]:
    if role not in ROLES:
        raise HTTPException(422, "Choose a role: Admin, Manager or Staff")
    if role == "admin":
        return []  # admins see every location
    ids = list(dict.fromkeys(location_ids))
    if not ids:
        raise HTTPException(422, "Choose at least one location for a manager or staff member")
    found = set(db.scalars(select(Location.id).where(Location.id.in_(ids),
                                                     Location.archived.is_(False))))
    if found != set(ids):
        raise HTTPException(422, "One of the chosen locations does not exist or is archived")
    return ids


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
def list_people(admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).order_by(User.name))
    return [person_out(db, a) for a in rows]


@router.post("/people")
def add_person(body: PersonIn, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    email, name = body.email.strip().lower(), " ".join(body.name.split())
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address")
    if not name:
        raise HTTPException(422, "Name is required")
    ids = _check_role_and_locations(db, body.role, body.location_ids)
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(409, "There is already a person with that email")
    try:
        a = User(email=email, name=name, role=body.role, password_hash=hash_password(body.password))
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.add(a)
    db.flush()
    _set_locations(db, a.id, ids)
    audit(db, admin, "create", "person", a.id,
          f"Added {ROLES[body.role]} {name} ({email}) for {_names(db, ids)}")
    db.commit()
    return person_out(db, a)


@router.patch("/people/{person_id}")
def update_person(person_id: str, body: PersonPatch, admin: User = Depends(current_admin),
                  db: Session = Depends(get_db)):
    a = db.get(User, person_id)
    if not a:
        raise HTTPException(404, "Person not found")
    if a.id == admin.id and body.active is False:
        raise HTTPException(422, "You cannot turn off your own account")
    if a.id == admin.id and body.role not in (None, "admin"):
        raise HTTPException(422, "You cannot remove your own admin role")
    notes = []
    if body.name is not None and " ".join(body.name.split()) and \
            " ".join(body.name.split()) != a.name:
        a.name = " ".join(body.name.split())
        notes.append("name")
    if body.role is not None or body.location_ids is not None:
        role = body.role or a.role or "admin"
        old_ids = _location_ids(db, a.id)
        ids = _check_role_and_locations(
            db, role, body.location_ids if body.location_ids is not None else old_ids)
        if role != (a.role or "admin"):
            notes.append(f"role {ROLES.get(a.role or 'admin')} → {ROLES[role]}")
            a.role = role
        if set(ids) != set(old_ids):
            _set_locations(db, a.id, ids)
            notes.append(f"locations: {_names(db, ids)}")
    if body.active is not None and body.active != a.active:
        a.active = body.active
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
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(max(limit, 1), 1000)))
    return [{"id": r.id, "at": r.at, "admin_name": r.admin_name, "action": r.action,
             "entity": r.entity, "summary": r.summary, "old": r.old, "new": r.new} for r in rows]
