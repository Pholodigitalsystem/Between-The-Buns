from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuthSession, Location, User, UserLocation, utcnow
from .security import token_hash


def current_user(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not signed in")
    sess = db.get(AuthSession, token_hash(authorization[7:].strip()))
    if not sess or sess.expires_at < utcnow():
        raise HTTPException(401, "Session expired, please sign in again")
    user = db.get(User, sess.admin_id)
    if not user or not user.active:
        raise HTTPException(401, "Account disabled")
    return user


def is_admin(user: User) -> bool:
    return (user.role or "admin") == "admin"


def require_admin(user: User = Depends(current_user)) -> User:
    if not is_admin(user):
        raise HTTPException(403, "Only an admin can do this")
    return user


# The admin pages (locations, people, activity, module set-up) use this.
current_admin = require_admin


def my_location_ids(db: Session, user: User) -> list[str]:
    """Open (not archived) locations this person may work at. Admins: all."""
    q = select(Location.id).where(Location.archived.is_(False))
    if not is_admin(user):
        q = q.join(UserLocation, UserLocation.location_id == Location.id) \
            .where(UserLocation.user_id == user.id)
    return list(db.scalars(q))
