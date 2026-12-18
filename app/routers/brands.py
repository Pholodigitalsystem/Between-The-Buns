"""Brands on the platform, each in one industry, and each brand's logo. The master admin sees
every brand; an industry admin the brands of their industry; a brand admin their own brand."""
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
from ..deps import admin_brand_ids, admin_of_brand, current_admin, current_user, is_master
from ..models import Brand, Industry, Location, LocationModule, User, utcnow

router = APIRouter(prefix="/api/brands", tags=["brands"])

LOGO_TYPES = {"image/png", "image/jpeg", "image/webp"}  # no SVG: it can carry scripts
MAX_LOGO_BYTES = 400_000
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# How the brand's portal looks; the colours and shapes are set in static/app.js (THEMES).
THEMES = {"classic": "Classic", "fresh": "Fresh", "bold": "Bold", "soft": "Soft", "sharp": "Sharp"}
# Typefaces kept in static/fonts (open font licence); "standard" is the device's own.
FONTS = {"standard": "Standard", "inter": "Modern", "dm-sans": "Clean", "nunito": "Friendly",
         "montserrat": "Strong", "playfair-display": "Elegant", "lora": "Classic", "outfit": "Fresh"}
MAX_COVER_BYTES = 900_000


def _theme(v):
    if v is None:
        return v
    if v not in THEMES:
        raise ValueError("Choose one of the themes")
    return v


class BrandIn(BaseModel):
    name: str
    industry_id: str | None = None
    colour: str = "#e8a317"
    theme: str | None = None          # None: leave as it is (a new brand gets Classic)
    notes: str = ""
    full_package: bool | None = None  # None: leave as it is

    @field_validator("theme")
    @classmethod
    def _t(cls, v):
        return _theme(v)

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


def cover_url(b: Brand) -> str | None:
    return f"/api/brands/{b.id}/cover?v={int(b.updated_at.timestamp())}" if b.cover else None


def look_of(b: Brand) -> dict:
    """What the portal needs to look like the brand (also kept on a device for the sign-in page)."""
    return {"id": b.id, "name": b.name, "colour": b.colour, "theme": b.theme or "classic",
            "font": b.font or "standard", "accent": b.accent or "", "tagline": b.tagline or "",
            "logo_url": logo_url(b), "cover_url": cover_url(b)}


def brand_out(db: Session, b: Brand) -> dict:
    locs = db.scalar(select(func.count()).select_from(Location)
                     .where(Location.brand_id == b.id, Location.archived.is_(False)))
    people = db.scalar(select(func.count()).select_from(User).where(User.brand_id == b.id))
    ind = db.get(Industry, b.industry_id) if b.industry_id else None
    return {"id": b.id, "name": b.name, "colour": b.colour, "theme": b.theme or "classic", "notes": b.notes,
            "industry_id": b.industry_id, "industry_name": ind.name if ind else "",
            "archived": b.archived, "logo_url": logo_url(b), "locations": locs, "people": people,
            "full_package": bool(b.full_package),
            # the rest of its look, so admin pages can show each brand in its own colours and photo
            "font": b.font or "standard", "accent": b.accent or "", "tagline": b.tagline or "", "cover_url": cover_url(b),
            # Task Management (the 14 modules) is part of the Restaurants industry only
            "task_management": bool(ind and ind.task_management),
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


def can_found(user: User) -> bool:
    """Who adds, archives and restores brands: the master admin and industry admins."""
    return is_master(user) or user.role == "industry_admin"


def my_brand(db: Session, user: User, brand_id: str, open_only: bool = False) -> Brand:
    """A brand this admin runs (404 for any other)."""
    if not admin_of_brand(db, user, brand_id):
        raise HTTPException(404, "Brand not found")
    return get_brand(db, brand_id, open_only)


def _industry_for(db: Session, user: User, industry_id: str | None) -> str:
    """The industry a new or moved brand goes in: an industry admin's own; the master admin
    chooses."""
    if user.role == "industry_admin":
        if industry_id and industry_id != user.industry_id:
            raise HTTPException(403, "You can only add brands to your own industry")
        industry_id = user.industry_id
    if not industry_id:  # not chosen: Restaurants, where the platform started
        from .industries import ensure_industries
        ensure_industries(db)
        home = db.scalar(select(Industry).where(func.lower(Industry.name) == "restaurants",
                                                Industry.archived.is_(False)))
        industry_id = home.id if home else None
    i = db.get(Industry, industry_id) if industry_id else None
    if not i:
        raise HTTPException(422, "Choose the industry")
    if i.archived:
        raise HTTPException(409, f"{i.name} is archived; restore it first")
    return i.id


@router.get("")
def list_brands(archived: bool = False, industry_id: str = "", admin: User = Depends(current_admin),
                db: Session = Depends(get_db)):
    scope = admin_brand_ids(db, admin)
    q = select(Brand).where(Brand.archived == archived).order_by(Brand.name)
    if industry_id:
        q = q.where(Brand.industry_id == industry_id)
    return [brand_out(db, b) for b in db.scalars(q) if scope is None or b.id in scope]


@router.post("")
def create_brand(body: BrandIn, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    if not can_found(admin):
        raise HTTPException(403, "Only the master admin or an industry admin adds brands")
    _check_duplicate(db, body.name)
    data = body.model_dump()
    data.update(full_package=bool(body.full_package), industry_id=_industry_for(db, admin, body.industry_id),
                theme=body.theme or "classic")
    b = Brand(**data)
    db.add(b)
    db.flush()
    audit(db, admin, "create", "brand", b.id, f"Added the brand {b.name} ({db.get(Industry, b.industry_id).name})")
    db.commit()
    return brand_out(db, b)


@router.get("/{brand_id}")
def read_brand(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    return brand_out(db, my_brand(db, admin, brand_id))


@router.put("/{brand_id}")
def update_brand(brand_id: str, body: BrandIn, admin: User = Depends(current_admin),
                 db: Session = Depends(get_db)):
    b = my_brand(db, admin, brand_id)
    _check_duplicate(db, body.name, b.id)
    old = {"name": b.name, "colour": b.colour, "theme": b.theme or "classic", "notes": b.notes,
           "full_package": bool(b.full_package), "industry_id": b.industry_id}
    new = {k: v for k, v in body.model_dump().items() if v is not None}
    if "industry_id" in new and new["industry_id"] != b.industry_id:
        if not is_master(admin):
            raise HTTPException(403, "Only the master admin moves a brand to another industry")
        new["industry_id"] = _industry_for(db, admin, new["industry_id"])
        _keep_task_management(db, b, new["industry_id"])
    if "full_package" in new and new["full_package"] != old["full_package"] and not can_found(admin):
        raise HTTPException(403, "The full package is changed by the master admin or the industry admin")
    changed = [k for k in new if new[k] != old[k]]
    for k in changed:
        setattr(b, k, new[k])
    if changed:
        b.updated_at = utcnow()
        audit(db, admin, "update", "brand", b.id, f"Changed the brand {b.name}: " + ", ".join(
            c.replace("_id", "") for c in changed),
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
    db.commit()
    return brand_out(db, b)


def _keep_task_management(db: Session, b: Brand, industry_id: str) -> None:
    """A brand that has used Task Management (a module was ever turned on) stays under
    Restaurants, with all its Task Management data."""
    from .industries import task_management_brand_ids
    if b.id not in task_management_brand_ids(db):
        return
    if db.get(Industry, industry_id).task_management:
        return
    on = db.scalar(select(func.count()).select_from(LocationModule).join(
        Location, Location.id == LocationModule.location_id).where(
        Location.brand_id == b.id))
    if on:
        raise HTTPException(409, f"{b.name} uses Task Management, which stays with Restaurants. "
                                 "It cannot be moved to another industry.")


def read_logo(data_url: str, limit: int = MAX_LOGO_BYTES, what: str = "logo") -> tuple[bytes, str]:
    try:
        head, b64 = data_url.split(",", 1)
        ctype = head.removeprefix("data:").split(";")[0]
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, f"That {what} could not be read")
    if ctype not in LOGO_TYPES:
        raise HTTPException(422, f"Use a PNG, JPEG or WebP picture for the {what}")
    if len(raw) > limit:
        raise HTTPException(413, f"The {what} is too large")
    return raw, ctype


@router.put("/{brand_id}/logo")
def set_logo(brand_id: str, body: LogoIn, admin: User = Depends(current_admin),
             db: Session = Depends(get_db)):
    b = my_brand(db, admin, brand_id)
    raw, ctype = read_logo(body.data_url)
    b.logo, b.logo_type, b.updated_at = raw, ctype, utcnow()
    audit(db, admin, "update", "brand", b.id, f"New logo for {b.name}")
    db.commit()
    return brand_out(db, b)


@router.delete("/{brand_id}/logo")
def remove_logo(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    b = my_brand(db, admin, brand_id)
    b.logo, b.logo_type, b.updated_at = None, None, utcnow()
    audit(db, admin, "update", "brand", b.id, f"Removed the logo of {b.name}")
    db.commit()
    return brand_out(db, b)


@router.get("/{brand_id}/cover", include_in_schema=False)
def show_cover(brand_id: str, db: Session = Depends(get_db)):
    """Public like the logo: it is shown on the brand's sign-in page."""
    b = db.get(Brand, brand_id)
    if not b or not b.cover:
        raise HTTPException(404, "No cover photo")
    return Response(b.cover, media_type=b.cover_type, headers={
        "Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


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
    if not can_found(admin):
        raise HTTPException(403, "Only the master admin or an industry admin archives or restores a brand")
    b = my_brand(db, admin, brand_id)
    b.archived, b.updated_at = True, utcnow()
    audit(db, admin, "archive", "brand", b.id, f"Archived the brand {b.name}")
    db.commit()
    return brand_out(db, b)


@router.post("/{brand_id}/restore")
def restore_brand(brand_id: str, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    if not can_found(admin):
        raise HTTPException(403, "Only the master admin or an industry admin archives or restores a brand")
    b = my_brand(db, admin, brand_id)
    b.archived, b.updated_at = False, utcnow()
    audit(db, admin, "restore", "brand", b.id, f"Restored the brand {b.name}")
    db.commit()
    return brand_out(db, b)


# ----------------------------------------------------------------------------- the brand's own look
# A brand's owner sets its logo, colour and theme from the brand's portal (admins use the routes above).
look_router = APIRouter(prefix="/api/brand-look", tags=["brands"])


class LookIn(BaseModel):
    colour: str
    theme: str
    font: str = "standard"
    accent: str = ""          # empty: none
    tagline: str = ""

    @field_validator("font")
    @classmethod
    def _font(cls, v):
        if v not in FONTS:
            raise ValueError("Choose one of the fonts")
        return v

    @field_validator("accent")
    @classmethod
    def _accent(cls, v):
        if v and not COLOUR_RE.match(v):
            raise ValueError("Choose the second colour")
        return (v or "").lower()

    @field_validator("tagline")
    @classmethod
    def _tagline(cls, v):
        v = " ".join((v or "").split())
        if len(v) > 120:
            raise ValueError("The tagline is too long (120 letters at most)")
        return v

    @field_validator("colour")
    @classmethod
    def _colour(cls, v):
        if not COLOUR_RE.match(v or ""):
            raise ValueError("Choose a colour")
        return v.lower()

    @field_validator("theme")
    @classmethod
    def _t(cls, v):
        return _theme(v)


def _own_brand(db: Session, user: User) -> Brand:
    if user.role not in ("owner", "brand_admin") or not user.brand_id:
        raise HTTPException(403, "Only the brand's owner changes how its portal looks")
    return get_brand(db, user.brand_id, open_only=True)


def _look_out(b: Brand) -> dict:
    return {**look_of(b), "themes": THEMES, "fonts": FONTS}


@look_router.get("")
def read_look(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _look_out(_own_brand(db, user))


@look_router.put("")
def save_look(body: LookIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _own_brand(db, user)
    old = {"colour": b.colour, "theme": b.theme or "classic", "font": b.font or "standard",
           "second colour": b.accent or "", "tagline": b.tagline or ""}
    new = {"colour": body.colour, "theme": body.theme, "font": body.font, "second colour": body.accent,
           "tagline": body.tagline}
    changed = [k for k in new if new[k] != old[k]]
    if changed:
        b.colour, b.theme, b.font = body.colour, body.theme, body.font
        b.accent, b.tagline, b.updated_at = body.accent or None, body.tagline or None, utcnow()
        what = ", ".join(changed[:-1]) + (" and " if len(changed) > 1 else "") + changed[-1]
        audit(db, user, "update", "brand", b.id, f"Changed the look of {b.name}: {what}",
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
        db.commit()
    return _look_out(b)


@look_router.put("/logo")
def save_look_logo(body: LogoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _own_brand(db, user)
    b.logo, b.logo_type = read_logo(body.data_url)
    b.updated_at = utcnow()
    audit(db, user, "update", "brand", b.id, f"New logo for {b.name}")
    db.commit()
    return _look_out(b)


@look_router.delete("/logo")
def remove_look_logo(user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _own_brand(db, user)
    b.logo, b.logo_type, b.updated_at = None, None, utcnow()
    audit(db, user, "update", "brand", b.id, f"Removed the logo of {b.name}")
    db.commit()
    return _look_out(b)


@look_router.put("/cover")
def save_look_cover(body: LogoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _own_brand(db, user)
    b.cover, b.cover_type = read_logo(body.data_url, MAX_COVER_BYTES, "cover photo")
    b.updated_at = utcnow()
    audit(db, user, "update", "brand", b.id, f"New cover photo for {b.name}")
    db.commit()
    return _look_out(b)


@look_router.delete("/cover")
def remove_look_cover(user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = _own_brand(db, user)
    b.cover, b.cover_type, b.updated_at = None, None, utcnow()
    audit(db, user, "update", "brand", b.id, f"Removed the cover photo of {b.name}")
    db.commit()
    return _look_out(b)
