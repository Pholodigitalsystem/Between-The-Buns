"""Industries on the platform (Restaurants, Realtors, Barber shops...). Each holds brands. The
master admin adds and changes them; industry and brand admins see their own."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_admin, is_master, require_master
from ..models import Brand, Industry, Location, Setting, User, utcnow

router = APIRouter(prefix="/api/industries", tags=["industries"])

DEFAULT_INDUSTRIES = (
    "Restaurants", "Realtors", "Convenience Stores", "Barber Shops", "Tradespeople",
    # added December 2026
    "Hotels", "Gas Stations", "Banks", "Motels", "Grocery Stores", "Retail Stores", "Cannabis Stores",
    "Liquor Stores", "Coffee Shops", "Clinics", "Daycare Centres", "Pharmacy", "Car Wash",
    "Gyms and Fitness Centres", "Dealerships", "Warehouses", "Property Management",
    "Cleaning Companies", "Logistics & Transportation", "Senior Care Facilities",
    "Schools and Colleges", "Casinos", "Auto Repair & Service Centres", "Dental Clinics",
    "Veterinary Clinics", "Construction Companies", "Manufacturing Plants", "Agriculture & Farms",
    "Laundromats", "Self-Storage Facilities", "Salons & Spas", "Event Venues & Banquet Halls",
    "Catering Companies", "Security Guard Companies", "Golf Courses & Country Clubs",
    "Sports Complexes & Recreation Centres", "Parking Management Companies",
    "Marinas & Boat Storage Facilities", "Funeral Homes", "Home Care Agencies",
    "Churches & Religious Facilities", "Municipal Facilities & Recreation Departments",
    "Public Transportation Companies", "Waste Management & Recycling Companies",
    "Child Activity & Learning Centres", "Distribution Centres", "Printing & Packaging Companies",
)
# Raise this when names are added to the list above: each server adds the missing ones once, so
# an industry the master admin renames later is not added again.
INDUSTRY_LIST_VERSION = "2"


class IndustryIn(BaseModel):
    name: str
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = " ".join((v or "").split())
        if not v:
            raise ValueError("Industry name is required")
        if len(v) > 120:
            raise ValueError("Industry name is too long")
        return v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v):
        v = (v or "").strip()
        if len(v) > 5000:
            raise ValueError("Notes are too long")
        return v


def industry_out(db: Session, i: Industry) -> dict:
    brand_ids = list(db.scalars(select(Brand.id).where(Brand.industry_id == i.id, Brand.archived.is_(False))))
    locs = db.scalar(select(func.count()).select_from(Location).where(
        Location.brand_id.in_(brand_ids), Location.archived.is_(False))) if brand_ids else 0
    admins = db.scalar(select(func.count()).select_from(User).where(
        User.role == "industry_admin", User.industry_id == i.id, User.active.is_(True)))
    return {"id": i.id, "name": i.name, "notes": i.notes, "archived": i.archived,
            "task_management": bool(i.task_management),
            "brands": len(brand_ids), "locations": locs, "admins": admins, "created_at": i.created_at}


def my_industry_ids(db: Session, user: User) -> set[str] | None:
    """None: every industry (master admin)."""
    if is_master(user):
        return None
    if user.role == "industry_admin":
        return {user.industry_id} if user.industry_id else set()
    b = db.get(Brand, user.brand_id) if user.brand_id else None
    return {b.industry_id} if b and b.industry_id else set()


def get_industry(db: Session, industry_id: str, open_only: bool = False) -> Industry:
    i = db.get(Industry, industry_id) if industry_id else None
    if not i:
        raise HTTPException(404, "Industry not found")
    if open_only and i.archived:
        raise HTTPException(409, f"{i.name} is archived; restore it first")
    return i


def ensure_industries(db: Session) -> None:
    """The first time: the starting industries, and every brand without one in Restaurants
    (the platform began with restaurants). Safe to run on every start."""
    changed = False
    mark = db.get(Setting, "industry_list")
    if not mark or mark.value != INDUSTRY_LIST_VERSION:
        have = {n.lower() for n in db.scalars(select(Industry.name))}
        for n in DEFAULT_INDUSTRIES:
            if n.lower() not in have:
                db.add(Industry(name=n))
        if mark:
            mark.value = INDUSTRY_LIST_VERSION
        else:
            db.add(Setting(key="industry_list", value=INDUSTRY_LIST_VERSION))
        try:
            db.flush()
        except IntegrityError:  # another server instance did it at the same moment
            db.rollback()
            return  # that instance finishes the rest
        changed = True
    home = db.scalar(select(Industry).where(Industry.task_management.is_(True))) or \
        db.scalar(select(Industry).where(func.lower(Industry.name) == "restaurants")) or \
        db.scalar(select(Industry).order_by(Industry.created_at))
    if not home.task_management:
        home.task_management = True  # Task Management, and all its data, stays with Restaurants
        changed = True
    if db.scalar(select(func.count()).select_from(Brand).where(Brand.industry_id.is_(None))):
        for b in db.scalars(select(Brand).where(Brand.industry_id.is_(None))):
            b.industry_id = home.id
        changed = True
    if changed:
        db.commit()


def task_management_brand_ids(db: Session) -> set[str]:
    """The brands that have Task Management: those of the Restaurants industry."""
    return set(db.scalars(select(Brand.id).join(Industry, Industry.id == Brand.industry_id)
                          .where(Industry.task_management.is_(True))))


def task_management_industry(db: Session) -> str:
    i = db.scalar(select(Industry).where(Industry.task_management.is_(True)))
    return i.name if i else "Restaurants"


def _check_duplicate(db: Session, name: str, skip_id: str | None = None) -> None:
    q = select(Industry).where(func.lower(Industry.name) == name.lower())
    if skip_id:
        q = q.where(Industry.id != skip_id)
    if db.scalar(q):
        raise HTTPException(409, f"There is already an industry called {name}")


@router.get("")
def list_industries(archived: bool = False, admin: User = Depends(current_admin),
                    db: Session = Depends(get_db)):
    ids = my_industry_ids(db, admin)
    q = select(Industry).where(Industry.archived == archived).order_by(Industry.name)
    return [industry_out(db, i) for i in db.scalars(q) if ids is None or i.id in ids]


@router.post("")
def create_industry(body: IndustryIn, admin: User = Depends(require_master), db: Session = Depends(get_db)):
    _check_duplicate(db, body.name)
    i = Industry(name=body.name, notes=body.notes)
    db.add(i)
    db.flush()
    audit(db, admin, "create", "industry", i.id, f"Added the industry {i.name}")
    db.commit()
    return industry_out(db, i)


@router.get("/{industry_id}")
def read_industry(industry_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    ids = my_industry_ids(db, admin)
    if ids is not None and industry_id not in ids:
        raise HTTPException(404, "Industry not found")
    return industry_out(db, get_industry(db, industry_id))


@router.put("/{industry_id}")
def update_industry(industry_id: str, body: IndustryIn, admin: User = Depends(require_master),
                    db: Session = Depends(get_db)):
    i = get_industry(db, industry_id)
    _check_duplicate(db, body.name, i.id)
    old = {"name": i.name, "notes": i.notes}
    new = {"name": body.name, "notes": body.notes}
    changed = [k for k in new if new[k] != old[k]]
    if changed:
        i.name, i.notes, i.updated_at = body.name, body.notes, utcnow()
        audit(db, admin, "update", "industry", i.id, f"Changed the industry {i.name}: " + ", ".join(changed),
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
    db.commit()
    return industry_out(db, i)


@router.post("/{industry_id}/archive")
def archive_industry(industry_id: str, admin: User = Depends(require_master), db: Session = Depends(get_db)):
    """Turn an industry off: its admins, brands and their people cannot sign in. Nothing is deleted."""
    i = get_industry(db, industry_id)
    i.archived, i.updated_at = True, utcnow()
    audit(db, admin, "archive", "industry", i.id, f"Archived the industry {i.name}")
    db.commit()
    return industry_out(db, i)


@router.post("/{industry_id}/restore")
def restore_industry(industry_id: str, admin: User = Depends(require_master), db: Session = Depends(get_db)):
    i = get_industry(db, industry_id)
    i.archived, i.updated_at = False, utcnow()
    audit(db, admin, "restore", "industry", i.id, f"Restored the industry {i.name}")
    db.commit()
    return industry_out(db, i)
