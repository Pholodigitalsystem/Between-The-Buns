from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .db import get_db
from .models import Admin, AuthSession, utcnow
from .security import token_hash


def current_admin(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> Admin:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not signed in")
    sess = db.get(AuthSession, token_hash(authorization[7:].strip()))
    if not sess or sess.expires_at < utcnow():
        raise HTTPException(401, "Session expired, please sign in again")
    admin = db.get(Admin, sess.admin_id)
    if not admin or not admin.active:
        raise HTTPException(401, "Account disabled")
    return admin
