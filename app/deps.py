from fastapi import Depends, Header, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import ADMIN_ROLES, AuthSession, Brand, Industry, Location, User, UserLocation, utcnow
from .security import token_hash

# Roles that run a location: approve cash outs, fix and delete entries.
MANAGE_ROLES = {*ADMIN_ROLES, "owner", "manager"}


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
    """Whether this person may sign in: their brand (or industry) is not archived."""
    if is_master(user):
        return True
    if user.role == "industry_admin":
        ind = db.get(Industry, user.industry_id) if user.industry_id else None
        return bool(ind and not ind.archived)
    brand = db.get(Brand, user.brand_id) if user.brand_id else None
    if not brand or brand.archived:
        return False
    ind = db.get(Industry, brand.industry_id) if brand.industry_id else None
    return not (ind and ind.archived)


def is_master(user: User) -> bool:
    """The master admin: the whole platform."""
    return (user.role or "admin") == "admin"


def is_admin(user: User) -> bool:
    """Any admin level (master, industry or brand admin). What they may see is limited by
    admin_brand_ids()."""
    return (user.role or "admin") in ADMIN_ROLES


def admin_brand_ids(db: Session, user: User) -> set[str] | None:
    """The brands an admin runs: None for the master admin (all of them), else a set (empty
    for people who are not admins)."""
    if is_master(user):
        return None
    if user.role == "industry_admin":
        if not user.industry_id:
            return set()
        return set(db.scalars(select(Brand.id).where(Brand.industry_id == user.industry_id)))
    if user.role == "brand_admin":
        return {user.brand_id} if user.brand_id else set()
    return set()


def admin_of_brand(db: Session, user: User, brand_id: str | None) -> bool:
    """Whether this person is an admin over the brand (Corporate for it in every module)."""
    if not is_admin(user) or not brand_id:
        return False
    ids = admin_brand_ids(db, user)
    return ids is None or brand_id in ids


def admin_of_location(db: Session, user: User, location_id: str | None) -> bool:
    loc = db.get(Location, location_id) if location_id else None
    return bool(loc) and admin_of_brand(db, user, loc.brand_id)


def admins_of_brand(db: Session, brand_id: str) -> list[User]:
    """Every active admin over the brand: master admins, its industry's admins and its own
    brand admins."""
    b = db.get(Brand, brand_id) if brand_id else None
    q = select(User).where(User.active.is_(True), User.role.in_(ADMIN_ROLES)).order_by(User.name)
    return [u for u in db.scalars(q) if is_master(u)
            or (b and u.role == "industry_admin" and u.industry_id and u.industry_id == b.industry_id)
            or (b and u.role == "brand_admin" and u.brand_id == b.id)]


def can_manage(user: User) -> bool:
    return (user.role or "admin") in MANAGE_ROLES


def require_admin(user: User = Depends(current_user)) -> User:
    if not is_admin(user):
        raise HTTPException(403, "Only an admin can do this")
    return user


def require_master(user: User = Depends(current_user)) -> User:
    if not is_master(user):
        raise HTTPException(403, "Only the master admin can do this")
    return user


# The admin pages (brands, locations, people, activity, module set-up) use this.
current_admin = require_admin


def my_location_ids(db: Session, user: User, brand_id: str | None = None) -> list[str]:
    """Open locations (not archived, brand not archived) this person may work at.
    Admins: every brand they run, or one brand's when brand_id is given."""
    q = select(Location.id).join(Brand, Brand.id == Location.brand_id) \
        .outerjoin(Industry, Industry.id == Brand.industry_id) \
        .where(Location.archived.is_(False), Brand.archived.is_(False),
               or_(Industry.id.is_(None), Industry.archived.is_(False)))
    if is_admin(user):
        scope = admin_brand_ids(db, user)
        if scope is not None:
            if not scope:
                return []
            q = q.where(Location.brand_id.in_(scope))
    else:
        q = q.join(UserLocation, UserLocation.location_id == Location.id) \
            .where(UserLocation.user_id == user.id, Location.brand_id == user.brand_id)
    if brand_id:
        q = q.where(Location.brand_id == brand_id)
    return list(db.scalars(q))
