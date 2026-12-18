"""Data fixes for databases made by older versions. Safe to run on every start."""
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .audit import audit
from .config import FIRST_BRAND
from .models import Brand, BrandModule, Location, LocationModule, User


def upgrade_data(db: Session) -> str | None:
    """Before brands existed, every location and every manager/staff member was Between the
    Buns. Put them in that brand (made if needed). Returns the brand's id when it moved anything."""
    loose_locs = db.scalar(select(func.count()).select_from(Location)
                           .where(Location.brand_id.is_(None)))
    loose_people = db.scalar(select(func.count()).select_from(User)
                             .where(User.brand_id.is_(None), User.role != "admin"))
    if not loose_locs and not loose_people:
        return None
    brand = db.scalar(select(Brand).where(func.lower(Brand.name) == FIRST_BRAND.lower()))
    if not brand:
        brand = Brand(name=FIRST_BRAND)
        db.add(brand)
        try:
            db.flush()
        except IntegrityError:  # another server made it at the same moment
            db.rollback()
            return upgrade_data(db)
    db.execute(update(Location).where(Location.brand_id.is_(None)).values(brand_id=brand.id))
    db.execute(update(User).where(User.brand_id.is_(None), User.role != "admin")
               .values(brand_id=brand.id))
    audit(db, None, "upgrade", "brand", brand.id,
          f"Existing locations and people were put in the brand {brand.name}")
    db.commit()
    return brand.id


def backfill_brand_plans(db: Session) -> int:
    """Brands that used modules before brand plans existed keep them: every module turned on at
    one of a brand's locations is marked as taken by the brand (only where the brand has no
    choice saved for that module yet)."""
    have = {(b, m) for b, m in db.execute(select(BrandModule.brand_id, BrandModule.module))}
    want = {(b, m) for b, m in db.execute(
        select(Location.brand_id, LocationModule.module).join(Location, Location.id == LocationModule.location_id)
        .where(LocationModule.enabled.is_(True), Location.brand_id.is_not(None)).distinct())}
    new = sorted(want - have)
    for b, m in new:
        db.add(BrandModule(brand_id=b, module=m, taken=True))
    if new:
        try:
            db.commit()
        except IntegrityError:  # another server copy did it at the same moment
            db.rollback()
            return 0
    return len(new)
