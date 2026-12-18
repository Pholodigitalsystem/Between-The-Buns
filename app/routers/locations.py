"""Locations of each brand: city or town, address, phone, contact name and email."""
import csv
import io
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import admin_brand_ids, admin_of_brand, current_admin, current_user
from ..models import Brand, Location, User as Admin, utcnow
from .brands import my_brand

router = APIRouter(prefix="/api/locations", tags=["locations"])

PROVINCES = {"AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
             "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories",
             "NU": "Nunavut", "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec",
             "SK": "Saskatchewan", "YT": "Yukon"}
STATUSES = {"open": "Open", "coming_soon": "Coming soon", "temporarily_closed": "Temporarily closed",
            "closed": "Closed"}
FIELDS = ("name", "city", "province", "address", "postal_code", "phone", "contact_name",
          "contact_email", "status", "notes")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
POSTAL_RE = re.compile(r"^[A-Za-z]\d[A-Za-z] ?\d[A-Za-z]\d$")
PHONE_RE = re.compile(r"^(.*?)(?:\s*(?:ext\.?|x)\s*(\d{1,6}))?$", re.IGNORECASE)


def _text(v: str, name: str, max_len: int, required: bool = True) -> str:
    v = " ".join((v or "").split())
    if required and not v:
        raise ValueError(f"{name} is required")
    if len(v) > max_len:
        raise ValueError(f"{name} is too long")
    return v


class LocationIn(BaseModel):
    brand_id: str
    name: str
    city: str
    province: str = "AB"
    address: str
    postal_code: str = ""
    phone: str
    contact_name: str
    contact_email: str
    status: str = "open"
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _text(v, "Location name", 200)

    @field_validator("city")
    @classmethod
    def _city(cls, v):
        return _text(v, "City or town", 120)

    @field_validator("address")
    @classmethod
    def _address(cls, v):
        return _text(v, "Address", 300)

    @field_validator("contact_name")
    @classmethod
    def _contact(cls, v):
        return _text(v, "Contact name", 200)

    @field_validator("province")
    @classmethod
    def _province(cls, v):
        v = (v or "").strip().upper()
        if v not in PROVINCES:
            raise ValueError("Choose a province or territory")
        return v

    @field_validator("postal_code")
    @classmethod
    def _postal(cls, v):
        v = (v or "").strip().upper()
        if not v:
            return ""
        if not POSTAL_RE.match(v):
            raise ValueError("Postal code must look like T2P 1J9")
        v = v.replace(" ", "")
        return v[:3] + " " + v[3:]

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        m = PHONE_RE.match(" ".join((v or "").split()))
        main, ext = m.group(1), m.group(2)
        digits = re.sub(r"\D", "", main)
        if re.search(r"[^\d\s()+\-.]", main) or not (
                len(digits) == 10 or (len(digits) == 11 and digits[0] == "1")):
            raise ValueError("Phone number must have 10 digits, e.g. 403-555-0123")
        d = digits[-10:]  # same format everywhere: (403) 555-0123 ext. 12
        return f"({d[:3]}) {d[3:6]}-{d[6:]}" + (f" ext. {ext}" if ext else "")

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v):
        v = (v or "").strip().lower()
        if not EMAIL_RE.match(v) or len(v) > 200:
            raise ValueError("Enter a valid email address")
        return v

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v not in STATUSES:
            raise ValueError("Unknown status")
        return v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v):
        v = (v or "").strip()
        if len(v) > 5000:
            raise ValueError("Notes are too long")
        return v


def out(loc: Location, brand_name: str = "") -> dict:
    return {"id": loc.id, "brand_id": loc.brand_id, "brand_name": brand_name,
            **{f: getattr(loc, f) for f in FIELDS}, "archived": loc.archived,
            "created_at": loc.created_at, "updated_at": loc.updated_at}


def _brand_names(db: Session) -> dict[str, str]:
    return dict(db.execute(select(Brand.id, Brand.name)).all())


def _snapshot(loc: Location) -> dict:  # brand_id never changes, so it is left out
    return {f: getattr(loc, f) for f in FIELDS} | {"archived": loc.archived}


def _get(db: Session, location_id: str, admin: Admin) -> Location:
    """A location of a brand this admin runs (404 for any other)."""
    loc = db.get(Location, location_id)
    if not loc or not admin_of_brand(db, admin, loc.brand_id):
        raise HTTPException(404, "Location not found")
    return loc


def _check_duplicate(db: Session, body: LocationIn, skip_id: str | None = None) -> None:
    """Two open locations of the same brand cannot share a name."""
    q = select(Location).where(func.lower(Location.name) == body.name.lower(),
                               Location.brand_id == body.brand_id, Location.archived.is_(False))
    if skip_id:
        q = q.where(Location.id != skip_id)
    if db.scalar(q):
        raise HTTPException(409, f"There is already a location called {body.name}")


@router.get("/options")
def options(user: Admin = Depends(current_user)):
    return {"provinces": PROVINCES, "statuses": STATUSES}


@router.get("")
def list_locations(q: str = "", status: str = "", archived: bool = False, brand_id: str = "",
                   admin: Admin = Depends(current_admin), db: Session = Depends(get_db)):
    query = select(Location).where(Location.archived == archived) \
        .order_by(Location.province, Location.city, Location.name)
    scope = admin_brand_ids(db, admin)
    if scope is not None:
        query = query.where(Location.brand_id.in_(scope or {""}))
    if brand_id:
        query = query.where(Location.brand_id == brand_id)
    if status:
        query = query.where(Location.status == status)
    rows = list(db.scalars(query))
    if q.strip():
        words = q.lower().split()
        rows = [r for r in rows if all(w in " ".join(str(getattr(r, f)) for f in FIELDS).lower()
                                       for w in words)]
    names = _brand_names(db)
    return [out(r, names.get(r.brand_id, "")) for r in rows]


@router.get("/export.csv")
def export_csv(brand_id: str = "", admin: Admin = Depends(current_admin),
               db: Session = Depends(get_db)):
    names = _brand_names(db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Brand", "Location", "City or town", "Province", "Address", "Postal code", "Phone",
                "Contact name", "Contact email", "Status", "Notes"])
    q = select(Location).where(Location.archived.is_(False))
    scope = admin_brand_ids(db, admin)
    if scope is not None:
        q = q.where(Location.brand_id.in_(scope or {""}))
    if brand_id:
        q = q.where(Location.brand_id == brand_id)
    rows = sorted(db.scalars(q), key=lambda r: (names.get(r.brand_id, ""), r.province, r.city, r.name))
    for r in rows:
        w.writerow([names.get(r.brand_id, ""), r.name, r.city, r.province, r.address, r.postal_code,
                    r.phone, r.contact_name, r.contact_email, STATUSES.get(r.status, r.status), r.notes])
    which = names.get(brand_id, "") if brand_id else "all my brands"
    audit(db, admin, "export", "location", "", f"Exported the location list ({which})")
    db.commit()
    slug = re.sub(r"[^a-z0-9]+", "-", (which or "locations").lower()).strip("-")
    return Response(buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{slug}-locations.csv"'})


@router.post("")
def create_location(body: LocationIn, admin: Admin = Depends(current_admin),
                    db: Session = Depends(get_db)):
    brand = my_brand(db, admin, body.brand_id, open_only=True)
    _check_duplicate(db, body)
    loc = Location(**body.model_dump(), created_by=admin.id, updated_by=admin.id)
    db.add(loc)
    db.flush()
    audit(db, admin, "create", "location", loc.id, f"Added {loc.name} ({loc.city}) to {brand.name}",
          new=_snapshot(loc))
    db.commit()
    return out(loc)


@router.get("/{location_id}")
def get_location(location_id: str, admin: Admin = Depends(current_admin),
                 db: Session = Depends(get_db)):
    return out(_get(db, location_id, admin))


@router.put("/{location_id}")
def update_location(location_id: str, body: LocationIn, admin: Admin = Depends(current_admin),
                    db: Session = Depends(get_db)):
    loc = _get(db, location_id, admin)
    if loc.archived:
        raise HTTPException(409, "Restore this location before changing it")
    if body.brand_id != loc.brand_id:
        raise HTTPException(422, "A location cannot be moved to another brand")
    _check_duplicate(db, body, loc.id)
    old = _snapshot(loc)
    for k, v in body.model_dump().items():
        setattr(loc, k, v)
    loc.updated_at, loc.updated_by = utcnow(), admin.id
    new = _snapshot(loc)
    changed = {k for k in new if new[k] != old[k]}
    if changed:
        audit(db, admin, "update", "location", loc.id,
              f"Changed {loc.name}: " + ", ".join(sorted(c.replace("_", " ") for c in changed)),
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
    db.commit()
    return out(loc)


@router.post("/{location_id}/archive")
def archive_location(location_id: str, admin: Admin = Depends(current_admin),
                     db: Session = Depends(get_db)):
    """Hide a location from the list. Nothing is deleted; it can be restored."""
    loc = _get(db, location_id, admin)
    loc.archived, loc.updated_at, loc.updated_by = True, utcnow(), admin.id
    audit(db, admin, "archive", "location", loc.id, f"Archived {loc.name}")
    db.commit()
    return out(loc)


@router.post("/{location_id}/restore")
def restore_location(location_id: str, admin: Admin = Depends(current_admin),
                     db: Session = Depends(get_db)):
    loc = _get(db, location_id, admin)
    if db.scalar(select(Location).where(func.lower(Location.name) == loc.name.lower(),
                                        Location.brand_id == loc.brand_id,
                                        Location.archived.is_(False), Location.id != loc.id)):
        raise HTTPException(409, f"There is already a location called {loc.name}; rename one first")
    loc.archived, loc.updated_at, loc.updated_by = False, utcnow(), admin.id
    audit(db, admin, "restore", "location", loc.id, f"Restored {loc.name}")
    db.commit()
    return out(loc)
