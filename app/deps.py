from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuthSession, Brand, Location, User, UserLocation, utcnow
from .security import token_hash

# Roles that run a location: approve cash outs, fix and delete entries.
MANAGE_ROLES = {"admin", "owner", "manager"}


def current_user(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not signed in")
    sess = db.get(AuthSession, token_hash(authorization[7:].strip()))
    if not sess or sess.expires_at < utcnow():
        raise HTTPException(401, "Session expired, please sign in again")
    user = db.get(User, sess.admin_id)
    if not user or not user.active:
        raise HTTPException(401, "Account disabled")
    if not brand_open(db, user):
        raise HTTPException(401, "Your brand's account is turned off. Contact your administrator.")
    return user


def brand_open(db: Session, user: User) -> bool:
    if is_admin(user):
        return True
    brand = db.get(Brand, user.brand_id) if user.brand_id else None
    return bool(brand and not brand.archived)


def is_admin(user: User) -> bool:
    return (user.role or "admin") == "admin"


def can_manage(user: User) -> bool:
    return (user.role or "admin") in MANAGE_ROLES


def require_admin(user: User = Depends(current_user)) -> User:
    if not is_admin(user):
        raise HTTPException(403, "Only an admin can do this")
    return user


# The admin pages (brands, locations, people, activity, module set-up) use this.
current_admin = require_admin


def my_location_ids(db: Session, user: User, brand_id: str | None = None) -> list[str]:
    """Open locations (not archived, brand not archived) this person may work at.
    Admins: every brand's, or one brand's when brand_id is given."""
    q = select(Location.id).join(Brand, Brand.id == Location.brand_id) \
        .where(Location.archived.is_(False), Brand.archived.is_(False))
    if not is_admin(user):
        q = q.join(UserLocation, UserLocation.location_id == Location.id) \
            .where(UserLocation.user_id == user.id, Location.brand_id == user.brand_id)
    if brand_id:
        q = q.where(Location.brand_id == brand_id)
    return list(db.scalars(q))
