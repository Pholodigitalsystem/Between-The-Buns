"""Sign in, sign out, and your own account."""
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import LOCK_MINUTES, MAX_FAILED_LOGINS, SESSION_HOURS
from ..db import get_db
from ..deps import brand_open, can_manage, current_user, is_admin, is_master, my_location_ids
from ..config import IDLE_MINUTES, PLATFORM_NAME
from ..models import ROLES, AuthSession, Brand, Industry, Location, User, utcnow
from ..phase1 import ALL_MODULES, enabled_map
from .brands import logo_url
from ..security import hash_password, new_token, token_hash, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def me_out(db: Session, a: User) -> dict:
    """Who is signed in, their locations, and the modules they can open there."""
    ids = my_location_ids(db, a)
    locs = db.scalars(select(Location).where(Location.id.in_(ids))
                      .order_by(Location.city, Location.name)) if ids else []
    on = enabled_map(db)
    role = a.role or "admin"
    brand = db.get(Brand, a.brand_id) if a.brand_id and role not in ("admin", "industry_admin") else None
    ind = db.get(Industry, a.industry_id) if role == "industry_admin" and a.industry_id else None
    return {"id": a.id, "email": a.email, "name": a.name, "role": role,
            "role_name": ROLES.get(role, role), "is_admin": is_admin(a), "is_master": is_master(a),
            "industry": {"id": ind.id, "name": ind.name} if ind else None,
            "can_manage": can_manage(a), "platform": PLATFORM_NAME, "idle_minutes": IDLE_MINUTES,
            "brand": {"id": brand.id, "name": brand.name, "colour": brand.colour, "theme": brand.theme or "classic",
                      "logo_url": logo_url(brand)} if brand else None,
            "locations": [{"id": l.id, "name": l.name, "city": l.city,
                           "modules": [m["key"] for m in ALL_MODULES if l.id in on.get(m["key"], ())]}
                          for l in locs]}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    admin = db.scalar(select(User).where(func.lower(User.email) == email))
    now = utcnow()
    if admin and admin.locked_until and admin.locked_until > now:
        mins = int((admin.locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(429, f"Too many wrong passwords. Try again in {mins} minute(s).")
    if not admin or not admin.active or not verify_password(body.password, admin.password_hash) \
            or not brand_open(db, admin):
        if admin:
            admin.failed_logins = (admin.failed_logins or 0) + 1
            if admin.failed_logins >= MAX_FAILED_LOGINS:
                admin.failed_logins = 0
                admin.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                audit(db, admin, "locked", "admin", admin.id, "Locked after wrong passwords")
            db.commit()
        raise HTTPException(401, "Wrong email or password")
    admin.failed_logins, admin.locked_until, admin.last_login_at = 0, None, now
    token = new_token()
    db.execute(delete(AuthSession).where(AuthSession.expires_at < now))
    db.add(AuthSession(token_hash=token_hash(token), admin_id=admin.id,
                       expires_at=now + timedelta(hours=SESSION_HOURS)))
    audit(db, admin, "sign_in", "admin", admin.id, f"{admin.name} signed in")
    db.commit()
    return {"token": token, "admin": me_out(db, admin)}


@router.post("/logout")
def logout(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """End this sign-in only (other devices stay signed in)."""
    if authorization and authorization.lower().startswith("bearer "):
        db.execute(delete(AuthSession).where(
            AuthSession.token_hash == token_hash(authorization[7:].strip())))
        db.commit()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return me_out(db, user)


@router.post("/password")
def change_password(body: PasswordIn, admin: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, admin.password_hash):
        raise HTTPException(422, "Your current password is not right")
    try:
        admin.password_hash = hash_password(body.new_password)
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(db, admin, "change_password", "admin", admin.id, f"{admin.name} changed their password")
    db.commit()
    return {"ok": True}
