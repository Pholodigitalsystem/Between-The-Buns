"""The public website (/site): what it shows about the platform, and its "Book a demo" form.
Requests are kept for the master admin, who sees them on the Enquiries page."""
import hashlib
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import PLATFORM_NAME
from ..db import get_db
from ..deps import require_master
from ..models import Enquiry, Industry, User, utcnow

router = APIRouter(tags=["website"])

STATUSES = {"new": "New", "contacted": "Contacted", "won": "Signed up", "closed": "Closed"}
PER_HOUR = 5          # requests from one internet address in an hour
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.get("/api/public/site")
def site(db: Session = Depends(get_db)):
    """The industries on the platform (not the archived ones), for the website's list. ready: its
    modules can be used today (Restaurants: Task Management and Inventory)."""
    rows = db.execute(select(Industry.name, Industry.task_management).where(Industry.archived.is_(False))
                      .order_by(Industry.name)).all()
    return {"platform": PLATFORM_NAME, "industries": [{"name": n, "ready": bool(t)} for n, t in rows]}


class EnquiryIn(BaseModel):
    name: str
    business: str = ""
    email: str
    phone: str = ""
    industry: str = ""
    locations: str = ""
    plan: str = ""
    message: str = ""
    website: str = ""       # left empty by people; filled in by robots that fill every box

    @field_validator("name", "business", "email", "phone", "industry", "locations", "plan", "message", "website")
    @classmethod
    def _trim(cls, v):
        return (v or "").strip()


def _sender(request: Request) -> str:
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or \
        (request.client.host if request.client else "")
    return hashlib.sha256(f"enquiry:{ip}".encode()).hexdigest()


@router.post("/api/public/enquiries")
def send(body: EnquiryIn, request: Request, db: Session = Depends(get_db)):
    if body.website:                      # a robot: say thank you and keep nothing
        return {"ok": True}
    if not body.name or len(body.name) > 120:
        raise HTTPException(422, "Please enter your name")
    if not EMAIL.match(body.email) or len(body.email) > 200:
        raise HTTPException(422, "Please enter a valid email address")
    if len(body.message) > 3000:
        raise HTTPException(422, "The message is too long (3000 letters at most)")
    who = _sender(request)
    recent = db.scalar(select(func.count()).select_from(Enquiry).where(
        Enquiry.sender == who, Enquiry.created_at >= utcnow() - timedelta(hours=1)))
    if recent >= PER_HOUR:
        raise HTTPException(429, "Thank you, we already have your request. Please try again later.")
    db.add(Enquiry(name=body.name, business=body.business[:160], email=body.email.lower(),
                   phone=body.phone[:40], industry=body.industry[:120], locations=body.locations[:20],
                   plan=body.plan[:40], message=body.message, sender=who))
    db.commit()
    return {"ok": True}


def _out(e: Enquiry) -> dict:
    return {"id": e.id, "at": e.created_at, "name": e.name, "business": e.business, "email": e.email,
            "phone": e.phone, "industry": e.industry, "locations": e.locations, "plan": e.plan,
            "message": e.message, "status": e.status}


@router.get("/api/enquiries")
def list_enquiries(user: User = Depends(require_master), db: Session = Depends(get_db)):
    rows = db.scalars(select(Enquiry).order_by(Enquiry.created_at.desc()).limit(500))
    return {"statuses": STATUSES, "enquiries": [_out(e) for e in rows]}


class StatusIn(BaseModel):
    status: str


@router.put("/api/enquiries/{enquiry_id}")
def set_status(enquiry_id: str, body: StatusIn, user: User = Depends(require_master), db: Session = Depends(get_db)):
    e = db.get(Enquiry, enquiry_id)
    if not e:
        raise HTTPException(404, "Enquiry not found")
    if body.status not in STATUSES:
        raise HTTPException(422, "Unknown status")
    old = e.status
    e.status = body.status
    audit(db, user, "update", "enquiry", e.id, f"Website enquiry from {e.name}: {STATUSES[body.status]}",
          {"status": old}, {"status": body.status})
    db.commit()
    return _out(e)
