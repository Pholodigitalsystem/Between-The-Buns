"""Brands on the platform (admins only), and each brand's logo."""
import base64
import binascii
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_admin
from ..models import Brand, Location, User, utcnow

router = APIRouter(prefix="/api/brands", tags=["brands"])

LOGO_TYPES = {"image/png", "image/jpeg", "image/webp"}  # no SVG: it can carry scripts
MAX_LOGO_BYTES = 400_000
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class BrandIn(BaseModel):
    name: str
    colour: str = "#e8a317"
    notes: str = ""
    full_package: bool | None = None  # None: leave as it is

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = " ".join((v or "").split())
        if not v:
            raise ValueError("Brand name is required")
        if len(v) > 120:
            raise ValueError("Brand name is too long")
        return v

    @field_validator("colour")
    @classmethod
    def _colour(cls, v):
        if not COLOUR_RE.match(v or ""):
            raise ValueError("Choose a colour")
        return v.lower()

    @field_validator("notes")
    @classmethod
    def _notes(cls, v):
        v = (v or "").strip()
        if len(v) > 5000:
            raise ValueError("Notes are too long")
        return v


class LogoIn(BaseModel):
    data_url: str


def logo_url(b: Brand) -> str | None:
    return f"/api/brands/{b.id}/logo?v={int(b.updated_at.timestamp())}" if b.logo else None


def brand_out(db: Session, b: Brand) -> dict:
    locs = db.scalar(select(func.count()).select_from(Location)
                     .where(Location.brand_id == b.id, Location.archived.is_(False)))
    people = db.scalar(select(func.count()).select_from(User).where(User.brand_id == b.id))
    return {"id": b.id, "name": b.name, "colour": b.colour, "notes": b.notes,
            "archived": b.archived, "logo_url": logo_url(b), "locations": locs, "people": people,
            "full_package": bool(b.full_package),
            "created_at": b.created_at}


def get_brand(db: Session, brand_id: str, open_only: bool = False) -> Brand:
    b = db.get(Brand, brand_id) if brand_id else None
    if not b or (open_only and b.archived):
        raise HTTPException(404 if not b else 409,
                            "Brand not found" if not b else f"{b.name} is archived; restore it first")
    return b


def _check_duplicate(db: Session, name: str, skip_id: str | None = None) -> None:
    q = select(Brand).where(func.lower(Brand.name) == name.lower())
    if skip_id:
        q = q.where(Brand.id != skip_id)
    if db.scalar(q):
        raise HTTPException(409, f"There is already a brand called {name}")


@router.get("")
def list_brands(archived: bool = False, admin: User = Depends(current_admin),
                db: Session = Depends(get_db)):
    rows = db.scalars(select(Brand).where(Brand.archived == archived).order_by(Brand.name))
    return [brand_out(db, b) for b in rows]


@router.post("")
def create_brand(body: BrandIn, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    _check_duplicate(db, body.name)
    b = Brand(**{**body.model_dump(), "full_package": bool(body.full_package)})
    db.add(b)
    db.flush()
    audit(db, admin, "create", "brand", b.id, f"Added the brand {b.name}")
    db.commit()
    return brand_out(db, b)


@router.get("/{brand_id}")
def read_brand(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    return brand_out(db, get_brand(db, brand_id))


@router.put("/{brand_id}")
def update_brand(brand_id: str, body: BrandIn, admin: User = Depends(current_admin),
                 db: Session = Depends(get_db)):
    b = get_brand(db, brand_id)
    _check_duplicate(db, body.name, b.id)
    old = {"name": b.name, "colour": b.colour, "notes": b.notes,
           "full_package": bool(b.full_package)}
    new = {k: v for k, v in body.model_dump().items() if v is not None}
    changed = [k for k in new if new[k] != old[k]]
    for k in changed:
        setattr(b, k, new[k])
    if changed:
        b.updated_at = utcnow()
        audit(db, admin, "update", "brand", b.id, f"Changed the brand {b.name}: " + ", ".join(changed),
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
    db.commit()
    return brand_out(db, b)


@router.put("/{brand_id}/logo")
def set_logo(brand_id: str, body: LogoIn, admin: User = Depends(current_admin),
             db: Session = Depends(get_db)):
    b = get_brand(db, brand_id)
    try:
        head, b64 = body.data_url.split(",", 1)
        ctype = head.removeprefix("data:").split(";")[0]
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "That logo could not be read")
    if ctype not in LOGO_TYPES:
        raise HTTPException(422, "Use a PNG, JPEG or WebP picture for the logo")
    if len(raw) > MAX_LOGO_BYTES:
        raise HTTPException(413, "The logo is too large")
    b.logo, b.logo_type, b.updated_at = raw, ctype, utcnow()
    audit(db, admin, "update", "brand", b.id, f"New logo for {b.name}")
    db.commit()
    return brand_out(db, b)


@router.delete("/{brand_id}/logo")
def remove_logo(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    b = get_brand(db, brand_id)
    b.logo, b.logo_type, b.updated_at = None, None, utcnow()
    audit(db, admin, "update", "brand", b.id, f"Removed the logo of {b.name}")
    db.commit()
    return brand_out(db, b)


@router.get("/{brand_id}/logo", include_in_schema=False)
def show_logo(brand_id: str, db: Session = Depends(get_db)):
    """Public, so it can be used in <img>. Logos are not secret; the id cannot be guessed."""
    b = db.get(Brand, brand_id)
    if not b or not b.logo:
        raise HTTPException(404, "No logo")
    return Response(b.logo, media_type=b.logo_type, headers={
        "Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


@router.post("/{brand_id}/archive")
def archive_brand(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    """Turn a brand off: its people cannot sign in and its locations are hidden. Nothing is deleted."""
    b = get_brand(db, brand_id)
    b.archived, b.updated_at = True, utcnow()
    audit(db, admin, "archive", "brand", b.id, f"Archived the brand {b.name}")
    db.commit()
    return brand_out(db, b)


@router.post("/{brand_id}/restore")
def restore_brand(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    b = get_brand(db, brand_id)
    b.archived, b.updated_at = False, utcnow()
    audit(db, admin, "restore", "brand", b.id, f"Restored the brand {b.name}")
    db.commit()
    return brand_out(db, b)
