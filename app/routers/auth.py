"""Sign in, sign out, and your own account."""
from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import LOCK_MINUTES, MAX_FAILED_LOGINS, SESSION_HOURS
from ..db import get_db
from ..deps import current_admin
from ..models import Admin, AuthSession, utcnow
from ..security import hash_password, new_token, token_hash, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def me_out(a: Admin) -> dict:
    return {"id": a.id, "email": a.email, "name": a.name}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    admin = db.scalar(select(Admin).where(func.lower(Admin.email) == email))
    now = utcnow()
    if admin and admin.locked_until and admin.locked_until > now:
        mins = int((admin.locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(429, f"Too many wrong passwords. Try again in {mins} minute(s).")
    if not admin or not admin.active or not verify_password(body.password, admin.password_hash):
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
    return {"token": token, "admin": me_out(admin)}


@router.post("/logout")
def logout(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """End this sign-in only (other devices stay signed in)."""
    if authorization and authorization.lower().startswith("bearer "):
        db.execute(delete(AuthSession).where(
            AuthSession.token_hash == token_hash(authorization[7:].strip())))
        db.commit()
    return {"ok": True}


@router.get("/me")
def me(admin: Admin = Depends(current_admin)):
    return me_out(admin)


@router.post("/password")
def change_password(body: PasswordIn, admin: Admin = Depends(current_admin),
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
