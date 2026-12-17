"""People who can use the admin portal, and the activity log."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_admin
from ..models import Admin, AuditLog, AuthSession
from ..security import hash_password
from .locations import EMAIL_RE

router = APIRouter(prefix="/api", tags=["admins"])


class AdminIn(BaseModel):
    email: str
    name: str
    password: str


class AdminPatch(BaseModel):
    name: str | None = None
    active: bool | None = None
    password: str | None = None  # reset by another admin


def admin_out(a: Admin) -> dict:
    return {"id": a.id, "email": a.email, "name": a.name, "active": a.active,
            "last_login_at": a.last_login_at, "created_at": a.created_at}


@router.get("/admins")
def list_admins(admin: Admin = Depends(current_admin), db: Session = Depends(get_db)):
    return [admin_out(a) for a in db.scalars(select(Admin).order_by(Admin.name))]


@router.post("/admins")
def add_admin(body: AdminIn, admin: Admin = Depends(current_admin), db: Session = Depends(get_db)):
    email, name = body.email.strip().lower(), " ".join(body.name.split())
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address")
    if not name:
        raise HTTPException(422, "Name is required")
    if db.scalar(select(Admin).where(func.lower(Admin.email) == email)):
        raise HTTPException(409, "There is already an admin with that email")
    try:
        a = Admin(email=email, name=name, password_hash=hash_password(body.password))
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.add(a)
    db.flush()
    audit(db, admin, "create", "admin", a.id, f"Added admin {name} ({email})")
    db.commit()
    return admin_out(a)


@router.patch("/admins/{admin_id}")
def update_admin(admin_id: str, body: AdminPatch, admin: Admin = Depends(current_admin),
                 db: Session = Depends(get_db)):
    a = db.get(Admin, admin_id)
    if not a:
        raise HTTPException(404, "Admin not found")
    if body.active is False and a.id == admin.id:
        raise HTTPException(422, "You cannot turn off your own account")
    notes = []
    if body.name is not None and " ".join(body.name.split()):
        a.name = " ".join(body.name.split())
        notes.append("name")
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
        audit(db, admin, "update", "admin", a.id, f"Admin {a.name}: " + ", ".join(notes))
    db.commit()
    return admin_out(a)


@router.get("/audit")
def audit_log(limit: int = 200, admin: Admin = Depends(current_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(max(limit, 1), 1000)))
    return [{"id": r.id, "at": r.at, "admin_name": r.admin_name, "action": r.action,
             "entity": r.entity, "summary": r.summary, "old": r.old, "new": r.new} for r in rows]
