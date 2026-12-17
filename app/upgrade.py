"""Data fixes for databases made by older versions. Safe to run on every start."""
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .audit import audit
from .config import FIRST_BRAND
from .models import Brand, Location, User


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
