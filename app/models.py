"""Database tables."""
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# "admin" runs the platform (every brand). The others belong to one brand and work at the
# locations they are given.
# The platform's three admin levels. "admin" is the master admin (the whole platform: every
# industry, brand and location). An industry admin runs one industry: its brands, their
# locations and people. A brand admin runs one brand. Inside the modules each of them is
# "Corporate" for the brands they run.
ADMIN_ROLES = ("admin", "industry_admin", "brand_admin")
ROLES = {"admin": "Master admin", "industry_admin": "Industry admin", "brand_admin": "Brand admin",
         "owner": "Owner", "manager": "Manager", "supervisor": "Supervisor",
         "staff": "Staff", "accountant": "Accountant", "social_media": "Social media team",
         "inspector": "Corporate inspector", "corporate": "Corporate team"}
BRAND_ROLES = ("owner", "manager", "supervisor", "staff", "accountant", "social_media", "inspector",
               "corporate")
# Roles that belong to the brand as a whole and are given no locations: the social media team
# (an outside agency) works on every location's marketing and sees nothing else; a Corporate
# inspector does surprise inspections at every location and sees nothing else.
# A Corporate team member (area manager, director...) works for head office in the Corporate
# Panel; a brand admin sets which modules and which locations they reach (User.corp_access).
BRAND_WIDE_ROLES = ("social_media", "inspector", "corporate")


class Industry(Base):
    """A kind of business on the platform (Restaurants, Realtors, Barber shops...). Each has
    its own brands, and can have its own industry admins."""
    __tablename__ = "industries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    # Task Management (the Phase 1 modules, built from restaurant SOPs) is for this industry's
    # brands: Restaurants. Other industries get their own modules from their own SOPs.
    task_management: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Brand(Base):
    """A brand on the platform, e.g. Between the Buns, in one industry. Its people see its
    name, logo and colour after they sign in."""
    __tablename__ = "brands"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    industry_id: Mapped[Optional[str]] = mapped_column(ForeignKey("industries.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    colour: Mapped[str] = mapped_column(String(7), default="#e8a317")
    theme: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, default="classic")  # THEMES in brands.py; empty: Classic
    logo: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    logo_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    # More of the brand's look, set on the Brand look page (empty: the standard choice)
    font: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)        # FONTS in brands.py
    accent: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)       # a second colour
    tagline: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)    # e.g. "Fresh burgers, made right"
    cover: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)    # the photo on home and sign-in
    cover_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The "full package": an outside accountant may be given the Compliance Tax Filings folder.
    full_package: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=False)


class User(Base):
    """A person who can sign in. Admins run the platform and see every brand; everyone else
    belongs to one brand and sees only the locations they are given. (The table is still
    called "admins" because the first version had admins only.)"""
    __tablename__ = "admins"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, default="admin")
    brand_id: Mapped[Optional[str]] = mapped_column(ForeignKey("brands.id"), nullable=True, index=True)
    # Industry admins: the industry they run.
    industry_id: Mapped[Optional[str]] = mapped_column(ForeignKey("industries.id"), nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Two-step sign-in for the Login Vault: no longer used (the vault has no authenticator since
    # the owner chooses who can open it). Kept so older databases need no change.
    totp_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_pending: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_on_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    totp_last_step: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vault_fails: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vault_locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Checklist notifications (SOP 9): the mobile number for text messages, and how this person
    # wants to be told (None: the location's choice; else a list of "email", "text").
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    notify: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    # Corporate team members only: {"title": "Area manager", "levels": {section: none|view|edit|full},
    # "locs": [location ids] (empty: every location), "active": true}. Set in the Corporate Panel.
    corp_access: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class UserLocation(Base):
    """Which locations a manager or staff member works at."""
    __tablename__ = "user_locations"
    user_id: Mapped[str] = mapped_column(ForeignKey("admins.id", ondelete="CASCADE"), primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id", ondelete="CASCADE"),
                                             primary_key=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("admins.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    vault_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # unused


class Location(Base):
    """A restaurant of a brand."""
    __tablename__ = "locations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[Optional[str]] = mapped_column(ForeignKey("brands.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(120), index=True)  # city or town
    province: Mapped[str] = mapped_column(String(2), default="AB")
    address: Mapped[str] = mapped_column(String(300))
    postal_code: Mapped[str] = mapped_column(String(10), default="")
    phone: Mapped[str] = mapped_column(String(40))
    contact_name: Mapped[str] = mapped_column(String(200))
    contact_email: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open")
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # The company (legal entity) that holds this location; used by the Compliance Folder.
    entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class LocationModule(Base):
    """A Task Management module turned on (or off) at a location. Only admins change this."""
    __tablename__ = "location_modules"
    __table_args__ = (UniqueConstraint("location_id", "module"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id", ondelete="CASCADE"), index=True)
    module: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    changed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class BrandModule(Base):
    """A module a brand has taken (its plan): the whole of a phase, or only some modules. Only
    the main admin changes it. A location can turn on only what its brand has taken."""
    __tablename__ = "brand_modules"
    __table_args__ = (UniqueConstraint("brand_id", "module"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)
    module: Mapped[str] = mapped_column(String(40))
    taken: Mapped[bool] = mapped_column(Boolean, default=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    changed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class Record(Base):
    """One entry in a module, e.g. a cash out or a local purchase. The fields live in `data`,
    so a module can follow its SOP without database changes."""
    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    module: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)  # the business date, YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(20), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    # "Removed" entries are only hidden: they stay here (see cash.KEEP_YEARS) and can be put back.
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    removed_by_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    removed_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class Photo(Base):
    """A small photo (e.g. a receipt), made smaller on the phone before it is sent."""
    __tablename__ = "photos"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    content_type: Mapped[str] = mapped_column(String(40))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # "vault": a Login Vault photo, shown only through the vault's own checks.
    purpose: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)


class AuditLog(Base):
    """Who changed what, and when, with the old and new values."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    admin_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    admin_name: Mapped[str] = mapped_column(String(200), default="")
    action: Mapped[str] = mapped_column(String(40))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60), default="")
    summary: Mapped[str] = mapped_column(String(300), default="")
    old: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    new: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # The brand the change was about, so industry and brand admins see their own activity.
    brand_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)


class Setting(Base):
    """Small system values, e.g. the check that the vault key has not changed."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


# ----------------------------------------------------------------------------- Login Vault

class VaultEntry(Base):
    """One login, code or account of a location. The password is encrypted by the app
    (app/vault.py) and is only ever sent to a screen through Reveal/Copy. Everyone the owner lets
    into the location's vault sees every login there; the level, otp and access-control columns
    are from the earlier design and are no longer used."""
    __tablename__ = "vault_entries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    category: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200))
    level: Mapped[str] = mapped_column(String(10), default="manager")  # owner / manager / staff
    username: Mapped[str] = mapped_column(String(300), default="")
    secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    site: Mapped[str] = mapped_column(String(200), default="")
    link: Mapped[str] = mapped_column(String(500), default="")
    account_email: Mapped[str] = mapped_column(String(200), default="")
    account_phone: Mapped[str] = mapped_column(String(40), default="")
    verification_contact: Mapped[str] = mapped_column(String(200), default="")
    verification_holder: Mapped[str] = mapped_column(String(200), default="")
    support_contact: Mapped[str] = mapped_column(String(300), default="")
    account_number: Mapped[str] = mapped_column(String(100), default="")
    account_holder: Mapped[str] = mapped_column(String(200), default="")
    otp_note: Mapped[str] = mapped_column(Text, default="")
    otp_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # Owner Access Control
    managers_on: Mapped[bool] = mapped_column(Boolean, default=True)
    manager_ids: Mapped[list] = mapped_column(JSON, default=list)  # empty: every manager
    staff_ids: Mapped[list] = mapped_column(JSON, default=list)
    managers_can_assign: Mapped[bool] = mapped_column(Boolean, default=True)
    shared_with_corporate: Mapped[bool] = mapped_column(Boolean, default=False)
    confirm_each_time: Mapped[bool] = mapped_column(Boolean, default=False)
    # Reminders
    remind_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    renews_on: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class VaultHistory(Base):
    """An old password, kept hidden so it can be checked later."""
    __tablename__ = "vault_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("vault_entries.id", ondelete="CASCADE"),
                                          index=True)
    field: Mapped[str] = mapped_column(String(10), default="password")
    secret: Mapped[str] = mapped_column(Text)
    replaced_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    replaced_by_name: Mapped[str] = mapped_column(String(200), default="")


class VaultSettings(Base):
    """The Owner's vault settings for one location."""
    __tablename__ = "vault_settings"
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), primary_key=True)
    emergency_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    staff_see_contacts: Mapped[bool] = mapped_column(Boolean, default=False)
    leaver_hours: Mapped[int] = mapped_column(Integer, default=24)


class VaultAccess(Base):
    """Someone the owner lets open the Login Vault of one location. Owners of the location and
    admins can always open it; nobody else can, and only for the locations listed here."""
    __tablename__ = "vault_access"
    __table_args__ = (UniqueConstraint("location_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("admins.id"), index=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    granted_by_name: Mapped[str] = mapped_column(String(200), default="")


class ServiceContact(Base):
    """A recommended company to call when something stops working (HVAC, plumber...).
    location_id empty: for every location of the brand (set by Corporate)."""
    __tablename__ = "vault_contacts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(ForeignKey("locations.id"), nullable=True,
                                                       index=True)
    problem: Mapped[str] = mapped_column(String(60))
    company: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    account_number: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class VaultDevice(Base):
    """A tablet, terminal, router... with the logins that go with it."""
    __tablename__ = "vault_devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    model: Mapped[str] = mapped_column(String(200), default="")
    serial: Mapped[str] = mapped_column(String(200), default="")
    place: Mapped[str] = mapped_column(String(200), default="")
    entry_ids: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class VaultAlert(Base):
    """An alert in the vault, for the location's owners (and admins). key stops the same
    reminder being made twice."""
    __tablename__ = "vault_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    audience: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(String(300))
    entry_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    key: Mapped[Optional[str]] = mapped_column(String(160), nullable=True, unique=True)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class VaultLeaver(Base):
    """The checklist when someone leaves or changes role (SOP section 11)."""
    __tablename__ = "vault_leavers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    person_id: Mapped[str] = mapped_column(String(36))
    person_name: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(300), default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_by_name: Mapped[str] = mapped_column(String(200), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime)
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    alerted: Mapped[bool] = mapped_column(Boolean, default=False)


class VaultLeaverItem(Base):
    __tablename__ = "vault_leaver_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    leaver_id: Mapped[str] = mapped_column(ForeignKey("vault_leavers.id"), index=True)
    entry_id: Mapped[str] = mapped_column(String(36))
    entry_name: Mapped[str] = mapped_column(String(200))
    check_verification: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open / done / not_needed
    note: Mapped[str] = mapped_column(String(300), default="")
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    done_by_name: Mapped[str] = mapped_column(String(200), default="")


# ----------------------------------------------------------------------------- Compliance Folder
# Module 8, following SOP - Compliance Folder Module. Dates are text, YYYY-MM-DD.

class LegalEntity(Base):
    """A company (corporation) that holds one or more locations. Tax filings, the year-end and
    the corporate registry belong to it."""
    __tablename__ = "legal_entities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    operating_name: Mapped[str] = mapped_column(String(200), default="")
    corporation_number: Mapped[str] = mapped_column(String(60), default="")
    business_number: Mapped[str] = mapped_column(String(40), default="")  # CRA business number
    registered_with: Mapped[str] = mapped_column(String(80), default="")  # e.g. Alberta, Federal
    registered_office: Mapped[str] = mapped_column(Text, default="")
    directors: Mapped[str] = mapped_column(Text, default="")
    officers: Mapped[str] = mapped_column(Text, default="")
    fiscal_year_end: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)  # MM-DD
    accountant_name: Mapped[str] = mapped_column(String(200), default="")
    accountant_contact: Mapped[str] = mapped_column(String(300), default="")
    lead_days: Mapped[dict] = mapped_column(JSON, default=dict)  # the owner's reminder lead times
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ComplianceFile(Base):
    """An uploaded file (PDF or photo). Only reachable through the document that uses it."""
    __tablename__ = "compliance_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    content_type: Mapped[str] = mapped_column(String(60))
    filename: Mapped[str] = mapped_column(String(200), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class ComplianceItem(Base):
    """One thing that must stay current: a staff certificate, a license, a recurring service,
    an insurance policy, a tax filing period, a year-end (and its filings) or a registry filing."""
    __tablename__ = "compliance_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    folder: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    person_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    number: Mapped[str] = mapped_column(String(120), default="")
    issue_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    due_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # expiry / due / next
    done_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # filed / last service
    status: Mapped[str] = mapped_column(String(20), default="open")  # open/filed/done/replaced/archived
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ComplianceDoc(Base):
    """One uploaded document (one version). Never deleted: a replaced or removed one is archived."""
    __tablename__ = "compliance_docs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    doc_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200), default="")
    number: Mapped[str] = mapped_column(String(120), default="")
    issue_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    expiry_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    current: Mapped[bool] = mapped_column(Boolean, default=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    archived_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    archived_by_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    uploaded_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    uploaded_by_name: Mapped[str] = mapped_column(String(200), default="")


class InsuranceCoverage(Base):
    """One coverage line of a policy: limit, deductible, conditions, who to call, claim steps.
    Lines the system read from the policy stay Unconfirmed until the owner confirms them."""
    __tablename__ = "compliance_coverages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(120))
    limit_text: Mapped[str] = mapped_column(String(120), default="")
    deductible_text: Mapped[str] = mapped_column(String(120), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    who_to_call: Mapped[str] = mapped_column(Text, default="")
    claim_steps: Mapped[str] = mapped_column(Text, default="")
    doc_ids: Mapped[list] = mapped_column(JSON, default=list)
    suggested: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    source_text: Mapped[str] = mapped_column(Text, default="")
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class TaxSetup(Base):
    """GST or PST filing for one location, linked to its company. The system makes one filing
    period after another from the frequency and the first period end."""
    __tablename__ = "compliance_tax_setups"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    tax: Mapped[str] = mapped_column(String(10))  # gst / pst
    frequency: Mapped[str] = mapped_column(String(12))  # monthly / quarterly / annual
    period_end: Mapped[str] = mapped_column(String(10))  # the end of the first period to track
    due_months: Mapped[int] = mapped_column(Integer, default=1)  # due this many months after
    due_day: Mapped[int] = mapped_column(Integer, default=0)  # on this day (0 = last day)
    account_number: Mapped[str] = mapped_column(String(60), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ComplianceSettings(Base):
    """The owner's settings for a location: reminder lead times, who sees the restricted
    folders, and which staff certificates are required."""
    __tablename__ = "compliance_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    lead_days: Mapped[dict] = mapped_column(JSON, default=dict)
    managers_see_insurance: Mapped[bool] = mapped_column(Boolean, default=True)
    tax_people: Mapped[list] = mapped_column(JSON, default=list)
    registry_people: Mapped[list] = mapped_column(JSON, default=list)
    required_certs: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ComplianceReminder(Base):
    """A reminder shown in the app to the people it is for (SOP section 14)."""
    __tablename__ = "compliance_reminders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    person_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    audience: Mapped[list] = mapped_column(JSON, default=list)  # owner / manager / person
    folder: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(200), unique=True)
    message: Mapped[str] = mapped_column(String(400))
    due_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ComplianceTask(Base):
    """An open item given to a named person with a date (SOP section 16, monthly check)."""
    __tablename__ = "compliance_tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    flag_key: Mapped[str] = mapped_column(String(200), index=True)
    folder: Mapped[str] = mapped_column(String(20), default="")
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    assigned_to: Mapped[str] = mapped_column(String(36), index=True)
    assigned_name: Mapped[str] = mapped_column(String(200))
    due: Mapped[str] = mapped_column(String(10))
    note: Mapped[str] = mapped_column(Text, default="")
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class ComplianceCheck(Base):
    """The monthly compliance check: the manager's for a location, the owner's review."""
    __tablename__ = "compliance_checks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    kind: Mapped[str] = mapped_column(String(10))  # manager / owner
    open_count: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    done_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    done_by_name: Mapped[str] = mapped_column(String(200), default="")


# ----------------------------------------------------------------------------- Emergency Contacts
# Module 9, following SOP - Emergency Contact List Module.

class EcCategory(Base):
    """A category added by an admin (Corporate) for every location of the brand (location_id
    empty), or by an owner for one location. The SOP's own categories are built in."""
    __tablename__ = "ec_categories"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(ForeignKey("locations.id"), nullable=True,
                                                       index=True)
    name: Mapped[str] = mapped_column(String(80))
    use: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcContact(Base):
    """A company or person to call. location_id empty: a franchise-wide default the admin set,
    shown at every location of the brand until a location hides it. Never deleted: a contact
    that stops working is marked inactive with a reason."""
    __tablename__ = "ec_contacts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(ForeignKey("locations.id"), nullable=True,
                                                       index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    company: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    phone_label: Mapped[str] = mapped_column(String(60), default="")
    after_hours_phone: Mapped[str] = mapped_column(String(40), default="")
    after_hours_label: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    hours: Mapped[str] = mapped_column(String(200), default="")
    response: Mapped[str] = mapped_column(String(200), default="")
    account_number: Mapped[str] = mapped_column(String(100), default="")
    service_area: Mapped[str] = mapped_column(String(200), default="")
    building_address: Mapped[str] = mapped_column(String(300), default="")  # landlord only
    lease_reference: Mapped[str] = mapped_column(String(200), default="")  # landlord only
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    inactive_reason: Mapped[str] = mapped_column(String(300), default="")
    inactive_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    verified_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcPlace(Base):
    """A contact's place in one location's call order: its position, whether a franchise-wide
    default is hidden (replaced) there, and the not-reached count that flags it for review."""
    __tablename__ = "ec_places"
    __table_args__ = (UniqueConstraint("location_id", "contact_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    contact_id: Mapped[str] = mapped_column(ForeignKey("ec_contacts.id"), index=True)
    position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    fails: Mapped[int] = mapped_column(Integer, default=0)
    flagged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class EcViewer(Base):
    """A staff member the manager assigns as a supervisor for Emergency Contacts: they see the
    contact list, call and log calls."""
    __tablename__ = "ec_viewers"
    __table_args__ = (UniqueConstraint("location_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("admins.id"), index=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    granted_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcSettings(Base):
    """The owner's notes for one location: what the landlord looks after, and who is called
    first after hours."""
    __tablename__ = "ec_settings"
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), primary_key=True)
    responsibilities: Mapped[str] = mapped_column(Text, default="")
    after_hours: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcCall(Base):
    """A service call log entry: one problem at one location, with every call made about it.
    It stays open until it is resolved and a manager or owner has closed it."""
    __tablename__ = "ec_calls"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    problem: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="open")  # open / resolved / closed
    all_failed: Mapped[bool] = mapped_column(Boolean, default=False)
    job_date: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    cost_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    photo_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    work_note: Mapped[str] = mapped_column(Text, default="")
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_by_name: Mapped[str] = mapped_column(String(200), default="")
    resolution: Mapped[str] = mapped_column(Text, default="")
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcAttempt(Base):
    """One call, text or email to a contact about a service call, and how it went."""
    __tablename__ = "ec_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(ForeignKey("ec_calls.id"), index=True)
    contact_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    company: Mapped[str] = mapped_column(String(200), default="")
    method: Mapped[str] = mapped_column(String(10), default="call")  # call / text / email
    outcome: Mapped[str] = mapped_column(String(20))  # reached / no_answer / booked / not_available
    note: Mapped[str] = mapped_column(String(500), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")


class EcField(Base):
    """An extra column for the locations table (SOP section 16), e.g. gas shut-off location.
    location_ids empty: every location of the brand (added by an admin)."""
    __tablename__ = "ec_fields"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    location_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(10), default="text")  # text/phone/email/date/photo
    staff_see: Mapped[bool] = mapped_column(Boolean, default=False)
    shown: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcFieldValue(Base):
    __tablename__ = "ec_field_values"
    __table_args__ = (UniqueConstraint("field_id", "location_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    field_id: Mapped[str] = mapped_column(ForeignKey("ec_fields.id"), index=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"), index=True)
    value: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class EcAlert(Base):
    """An Emergency Contacts alert. audience: who at the location sees it (manager, owner);
    admins see every one. location_id empty: an alert for Corporate (admins) about the brand."""
    __tablename__ = "ec_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    audience: Mapped[list] = mapped_column(JSON, default=list)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(String(400))
    contact_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    call_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, unique=True)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Manuals Library
# Module 11, following SOP - Manuals and Training Library Module.

class MlFolder(Base):
    """A folder added by an admin (Corporate) for every location of the brand (location_ids
    empty), or by an owner for their own locations. The SOP's eight folders are built in.
    parent: "" (top level), a built-in folder's key or another folder's id."""
    __tablename__ = "ml_folders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    parent: Mapped[str] = mapped_column(String(36), default="")
    name: Mapped[str] = mapped_column(String(80))
    location_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class MlManual(Base):
    """A manual. corporate: added by an admin; only admins change it. Otherwise it was added at
    a location by a manager or owner and staff see it only once Corporate approves it
    (status pending -> live, or declined)."""
    __tablename__ = "ml_manuals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    folder: Mapped[str] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    all_locations: Mapped[bool] = mapped_column(Boolean, default=False)
    location_ids: Mapped[list] = mapped_column(JSON, default=list)
    roles: Mapped[list] = mapped_column(JSON, default=list)
    print_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    corporate: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="live")
    decline_reason: Mapped[str] = mapped_column(String(400), default="")
    live_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    version_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    approved_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class MlVersion(Base):
    """A version of a manual. state: current (what staff open), previous (the one before; only
    one is kept), pending (sent to Corporate) or declined."""
    __tablename__ = "ml_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    manual_id: Mapped[str] = mapped_column(ForeignKey("ml_manuals.id"), index=True)
    number: Mapped[str] = mapped_column(String(30))
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    state: Mapped[str] = mapped_column(String(12))
    note: Mapped[str] = mapped_column(String(400), default="")
    notice: Mapped[str] = mapped_column(String(400), default="")  # sent to staff when it goes live
    decline_reason: Mapped[str] = mapped_column(String(400), default="")
    live_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class MlBlob(Base):
    """The bytes of an uploaded file. Two versions can share one (a file kept in a new version)."""
    __tablename__ = "ml_blobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MlFile(Base):
    """One part of a version: an uploaded file (pdf, image, word, video) or a link. version_id
    empty: uploaded but not saved with a manual yet (cleared after a day). text: the words, for
    search (PDF pages separated by a form feed). doc: a Word file's paragraphs, for reading."""
    __tablename__ = "ml_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10))
    label: Mapped[str] = mapped_column(String(120), default="")
    language: Mapped[str] = mapped_column(String(40), default="English")
    position: Mapped[int] = mapped_column(Integer, default=0)
    filename: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(80), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    url: Mapped[str] = mapped_column(String(500), default="")
    blob_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="", deferred=True)
    doc: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class MlPin(Base):
    """A favourite: a manual someone pinned to the top of their library."""
    __tablename__ = "ml_pins"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    manual_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MlOpen(Base):
    """When someone last opened a manual (recently opened manuals show at the top)."""
    __tablename__ = "ml_opens"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    manual_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MlNotice(Base):
    """A short notice to the staff a manual applies to, when it is added or updated."""
    __tablename__ = "ml_notices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    manual_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # new, updated
    message: Mapped[str] = mapped_column(String(400), default="")
    version: Mapped[str] = mapped_column(String(30), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class MlNoticeRead(Base):
    __tablename__ = "ml_notice_reads"
    notice_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MlPrint(Base):
    """The print log (SOP 7): who printed what, and when. The printed pages carry no name."""
    __tablename__ = "ml_prints"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    manual_id: Mapped[str] = mapped_column(String(36), index=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(30), default="")
    what: Mapped[str] = mapped_column(String(160), default="")
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    printed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Checklist
# Module 1, following SOP - Checklist Module (Opening, Closing and Mid-Shift).

class CkChecklist(Base):
    """A checklist of a location, or a franchise template of Corporate (location_id empty).
    draft is the working copy: {"sections": [{"id", "name", "tasks": [...]}], "pending": {...}};
    staff get the last published version (CkVersion)."""
    __tablename__ = "ck_checklists"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(20), default="opening")
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft / active / archived
    draft: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=0)  # 0: never published
    days: Mapped[list] = mapped_column(JSON, default=list)    # 0 = Monday
    start_time: Mapped[str] = mapped_column(String(5), default="")
    due_time: Mapped[str] = mapped_column(String(5), default="")
    remind_before: Mapped[int] = mapped_column(Integer, default=30)   # minutes before the due time
    remind_again: Mapped[int] = mapped_column(Integer, default=0)     # minutes, while not started
    owner_after: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=60)
    owner_repeat: Mapped[int] = mapped_column(Integer, default=0)     # 0: once
    links: Mapped[list] = mapped_column(JSON, default=list)
    template_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    template_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    published_by_name: Mapped[str] = mapped_column(String(200), default="")
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class CkVersion(Base):
    """A published version of a checklist. Every version is kept (SOP 14)."""
    __tablename__ = "ck_versions"
    __table_args__ = (UniqueConstraint("checklist_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    checklist_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(160), default="")
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    published_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    published_by_name: Mapped[str] = mapped_column(String(200), default="")


class CkOverride(Base):
    """A manager changed or removed a critical item locked by Corporate, with a reason (SOP 7.4).
    Shown to Corporate."""
    __tablename__ = "ck_overrides"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    checklist_id: Mapped[str] = mapped_column(String(36), index=True)
    checklist_name: Mapped[str] = mapped_column(String(160), default="")
    task_id: Mapped[str] = mapped_column(String(20), default="")
    task_text: Mapped[str] = mapped_column(String(300), default="")
    what: Mapped[str] = mapped_column(String(300), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    old: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    new: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class CkAssignment(Base):
    """A checklist given to a person on some days, with the time to start and the due time.
    sections None: the whole checklist; else only these sections (a split by section)."""
    __tablename__ = "ck_assignments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    checklist_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    sections: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    days: Mapped[list] = mapped_column(JSON, default=list)
    start_time: Mapped[str] = mapped_column(String(5), default="")
    due_time: Mapped[str] = mapped_column(String(5), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CkRun(Base):
    """One checklist to do on one business day by one person (from an assignment). content is
    the sections and tasks as they were published. Kept for 30 days (SOP 13.4)."""
    __tablename__ = "ck_runs"
    __table_args__ = (UniqueConstraint("assignment_id", "day"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    checklist_id: Mapped[str] = mapped_column(String(36), index=True)
    assignment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(160), default="")
    kind: Mapped[str] = mapped_column(String(20), default="")
    day: Mapped[date] = mapped_column(Date, index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    links: Mapped[list] = mapped_column(JSON, default=list)
    start_at: Mapped[datetime] = mapped_column(DateTime)
    due_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    missed_at: Mapped[datetime] = mapped_column(DateTime)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    submitted_by_name: Mapped[str] = mapped_column(String(200), default="")
    submit_device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    initials: Mapped[str] = mapped_column(String(10), default="")
    signature_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    review: Mapped[str] = mapped_column(String(12), default="")  # "" / approved / sent_back
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reviewed_by_name: Mapped[str] = mapped_column(String(200), default="")
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    issues: Mapped[int] = mapped_column(Integer, default=0)
    reminders: Mapped[int] = mapped_column(Integer, default=0)
    reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    overdue_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    owner_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    missed_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reassigned_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CkAnswer(Base):
    """A task of a run: Done or Not done, the answer (a number, Yes or No, a choice), the
    comment and photos, stamped by the system. history: the manager's corrections."""
    __tablename__ = "ck_answers"
    __table_args__ = (UniqueConstraint("run_id", "task_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(String(20))
    result: Mapped[str] = mapped_column(String(10), default="")  # "" / done / not_done
    value: Mapped[str] = mapped_column(String(200), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    repair: Mapped[bool] = mapped_column(Boolean, default=False)
    out_of_range: Mapped[bool] = mapped_column(Boolean, default=False)
    photos: Mapped[list] = mapped_column(JSON, default=list)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    history: Mapped[list] = mapped_column(JSON, default=list)


class CkAlert(Base):
    """A checklist notification for one person (user_id), or for Corporate (user_id empty: every
    admin sees it). Always in the app; also by email and text when those are set up."""
    __tablename__ = "ck_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(String(500))
    run_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    checklist_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, unique=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
    email_state: Mapped[str] = mapped_column(String(20), default="")
    text_state: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class CkSettings(Base):
    """A location's checklist settings: how staff are told, unless they chose themselves."""
    __tablename__ = "ck_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    methods: Mapped[list] = mapped_column(JSON, default=lambda: ["email", "text"])
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class RepairItem(Base):
    """The Repair List: something to fix, added from a checklist comment tagged Repair needed
    (SOP 16.4). Other modules (the Temperature Log) can add to it later."""
    __tablename__ = "repair_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    source: Mapped[str] = mapped_column(String(30), default="checklist")
    source_id: Mapped[str] = mapped_column(String(36), default="")
    source_key: Mapped[Optional[str]] = mapped_column(String(80), nullable=True, unique=True)
    source_name: Mapped[str] = mapped_column(String(200), default="")
    what: Mapped[str] = mapped_column(String(300), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    photos: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open / fixed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    fixed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    fixed_by_name: Mapped[str] = mapped_column(String(200), default="")
    fixed_note: Mapped[str] = mapped_column(Text, default="")
    # Added with the Cleaning Schedule: the kind of company to call (Login Vault problem type),
    # who was called and when, the service report or invoice photo, and the AI help findings.
    problem_type: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    calls: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    fixed_photos: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    ai_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    late_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


# ----------------------------------------------------------------------------- notices
# Shared by the newer modules (Shift Log and Team Chat, Branding Orders, Marketing).

class Notice(Base):
    """A notification for one person (user_id), or for Corporate (user_id empty: every admin of
    the brand sees it). Always in the app; also by email and text when those are set up."""
    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    module: Mapped[str] = mapped_column(String(40), index=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(String(600))
    link: Mapped[str] = mapped_column(String(300), default="")  # the app page, e.g. shift-log/<loc>/chat/<id>
    key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, unique=True)
    email_to: Mapped[str] = mapped_column(String(600), default="")  # addresses, when not a person's
    subject: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text, default="")             # a longer email than the message
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
    email_state: Mapped[str] = mapped_column(String(20), default="")
    text_state: Mapped[str] = mapped_column(String(20), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Shift Log and Team Chat

class SlSettings(Base):
    """A location's shifts (SOP 3: opening, mid, closing, or shifts the manager names), with the
    time each one ends (for "shift log not completed by shift end")."""
    __tablename__ = "sl_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    shifts: Mapped[list] = mapped_column(JSON, default=list)  # [{key, name, end "HH:MM"}]
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class SlShift(Base):
    """One shift's log at a location on a business day: its notes, the sign-off, and who
    acknowledged its handover."""
    __tablename__ = "sl_shifts"
    __table_args__ = (UniqueConstraint("location_id", "day", "shift_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    shift_key: Mapped[str] = mapped_column(String(30))
    shift_name: Mapped[str] = mapped_column(String(60))
    end_time: Mapped[str] = mapped_column(String(5), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    completed_by_name: Mapped[str] = mapped_column(String(200), default="")
    reopened: Mapped[list] = mapped_column(JSON, default=list)  # [{at, by_name, reason}]
    acks: Mapped[list] = mapped_column(JSON, default=list)      # [{user_id, name, at}]
    late_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SlChannel(Base):
    """A team chat channel of a location. mode: "all" (everyone at the location), "managers"
    (managers and owners), "members" (the people added), "dm" (a private chat of two), or
    "announce" (one-way Corporate and owner announcements)."""
    __tablename__ = "sl_channels"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(10), default="members")
    default_key: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dm_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, unique=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    last_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)


class SlMember(Base):
    """Who is in a "members" channel or a private chat, and how far each person has read in
    every channel (read receipts and unread counts)."""
    __tablename__ = "sl_members"
    channel_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
    member: Mapped[bool] = mapped_column(Boolean, default=True)  # False: only the read mark
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SlMessage(Base):
    """A chat message (channel_id) or a shift log note (shift_id, with part "log", "handover"
    or "manager"). Replies have parent_id. Nothing is ever really deleted before the year is
    up: a removed message keeps its history."""
    __tablename__ = "sl_messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    channel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    shift_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    part: Mapped[str] = mapped_column(String(10), default="")
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    announcement_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    user_role: Mapped[str] = mapped_column(String(20), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    files: Mapped[list] = mapped_column(JSON, default=list)       # [{id, name, type, size}]
    mentions: Mapped[list] = mapped_column(JSON, default=list)    # user ids
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_ack: Mapped[bool] = mapped_column(Boolean, default=False)
    acks: Mapped[list] = mapped_column(JSON, default=list)        # [{user_id, name, at}]
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)  # for the manager
    flag_done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    flag_done_by_name: Mapped[str] = mapped_column(String(200), default="")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    pinned_by_name: Mapped[str] = mapped_column(String(200), default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    link: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # {module, id, label}
    task_ids: Mapped[list] = mapped_column(JSON, default=list)
    replies: Mapped[int] = mapped_column(Integer, default=0)
    translations: Mapped[dict] = mapped_column(JSON, default=dict)
    client_id: Mapped[Optional[str]] = mapped_column(String(60), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    history: Mapped[list] = mapped_column(JSON, default=list)     # [{at, by_name, action, text, reason}]
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)


class SlFile(Base):
    """A photo or file on a message or note (photos are made smaller on the phone first)."""
    __tablename__ = "sl_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    message_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SlTask(Base):
    """A note or message turned into a task for one person (SOP 5)."""
    __tablename__ = "sl_tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    message_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open / done
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    done_by_name: Mapped[str] = mapped_column(String(200), default="")
    done_note: Mapped[str] = mapped_column(Text, default="")
    overdue_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class SlAnnouncement(Base):
    """A Corporate or owner announcement to one, several or all locations (SOP 4)."""
    __tablename__ = "sl_announcements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_ids: Mapped[list] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text, default="")
    needs_ack: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(30), default="")  # e.g. "marketing"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")


class SlPrefs(Base):
    """One person's chat settings: quiet hours, the language to translate into, texts for
    urgent messages and email for announcements."""
    __tablename__ = "sl_prefs"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    quiet_start: Mapped[str] = mapped_column(String(5), default="")
    quiet_end: Mapped[str] = mapped_column(String(5), default="")
    language: Mapped[str] = mapped_column(String(10), default="")
    urgent_text: Mapped[bool] = mapped_column(Boolean, default=True)
    announce_email: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ----------------------------------------------------------------------------- Branding Orders
# Phase 1 module: Branding and Corporate Supply Orders. Money is kept in cents.

class BoSettings(Base):
    """Corporate's settings for one brand: who gets the order emails, the head office pickup
    address, GST and PST by province, the starter kit and the next order number."""
    __tablename__ = "bo_settings"
    brand_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    emails: Mapped[list] = mapped_column(JSON, default=list)
    pickup_address: Mapped[str] = mapped_column(Text, default="")
    taxes: Mapped[dict] = mapped_column(JSON, default=dict)      # province -> [{name, rate, on_delivery}]
    confirm_days: Mapped[int] = mapped_column(Integer, default=3)
    starter_kit: Mapped[list] = mapped_column(JSON, default=list)  # [{item_id, choice, size, qty}]
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class BoItem(Base):
    """A catalog item only Corporate supplies. sizes: the size grid (a quantity for each);
    choices: one colour or style to pick. stock: the count for each "choice|size" when Corporate
    counts stock. fields: what a location fills in on a custom flyer (then a proof is needed)."""
    __tablename__ = "bo_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    category: Mapped[str] = mapped_column(String(20), default="other")
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(60), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    sell_by: Mapped[str] = mapped_column(String(80), default="each")
    pack_size: Mapped[int] = mapped_column(Integer, default=1)
    price_cents: Mapped[int] = mapped_column(Integer, default=0)
    sizes: Mapped[list] = mapped_column(JSON, default=list)
    choice_label: Mapped[str] = mapped_column(String(40), default="")
    choices: Mapped[list] = mapped_column(JSON, default=list)
    min_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    stock_mode: Mapped[str] = mapped_column(String(10), default="status")   # status | count
    stock_status: Mapped[str] = mapped_column(String(20), default="in_stock")
    stock: Mapped[dict] = mapped_column(JSON, default=dict)
    low_at: Mapped[int] = mapped_column(Integer, default=0)
    lead_time: Mapped[str] = mapped_column(String(80), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    photo_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    fields: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class BoFile(Base):
    """An item photo, a flyer proof, a problem photo or a receiving signature."""
    __tablename__ = "bo_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    order_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="photo")
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class BoOrder(Base):
    """An order from a location to Corporate. Prices and taxes are copied in when it is
    submitted, so a later price change does not touch it. timeline: every status with its date
    and time. parts: each shipment or pickup with its own status (an order can ship in parts)."""
    __tablename__ = "bo_orders"
    __table_args__ = (UniqueConstraint("brand_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)
    kind: Mapped[str] = mapped_column(String(20), default="order")  # order | starter | repeat
    placed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    placed_by_name: Mapped[str] = mapped_column(String(200), default="")
    placed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    method: Mapped[str] = mapped_column(String(10), default="delivery")  # pickup | delivery
    address: Mapped[str] = mapped_column(Text, default="")
    needed_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    province: Mapped[str] = mapped_column(String(2), default="AB")
    taxes: Mapped[list] = mapped_column(JSON, default=list)
    delivery_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    delivery_shared_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    tax_lines: Mapped[list] = mapped_column(JSON, default=list)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)
    over_budget: Mapped[str] = mapped_column(Text, default="")
    change_note: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")  # why it was rejected or cancelled
    cancel_request: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    parts: Mapped[list] = mapped_column(JSON, default=list)
    problems: Mapped[list] = mapped_column(JSON, default=list)
    messages: Mapped[list] = mapped_column(JSON, default=list)
    recurring_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    unconfirmed_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BoLine(Base):
    """One line of an order: an item with its colour or style and size. qty_ok is what Corporate
    approved; state: ok, backordered, out (not available) or cancelled."""
    __tablename__ = "bo_lines"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(20), default="other")
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(60), default="")
    sell_by: Mapped[str] = mapped_column(String(80), default="each")
    pack_size: Mapped[int] = mapped_column(Integer, default=1)
    choice: Mapped[str] = mapped_column(String(60), default="")
    size: Mapped[str] = mapped_column(String(20), default="")
    qty: Mapped[int] = mapped_column(Integer, default=1)
    qty_ok: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(20), default="ok")
    price_cents: Mapped[int] = mapped_column(Integer, default=0)
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    proof_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    proof_state: Mapped[str] = mapped_column(String(20), default="")  # "", sent, changes, approved
    proof_note: Mapped[str] = mapped_column(Text, default="")
    sort: Mapped[int] = mapped_column(Integer, default=0)


class BoLocation(Base):
    """A location's own setup: the staff the manager lets order, and saved size lists."""
    __tablename__ = "bo_locations"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    staff_ids: Mapped[list] = mapped_column(JSON, default=list)
    size_lists: Mapped[list] = mapped_column(JSON, default=list)  # [{id, name, people: [{name, size}]}]
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BoPrefs(Base):
    """A person's favourite items, and whether an owner is copied on status changes."""
    __tablename__ = "bo_prefs"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    favourites: Mapped[list] = mapped_column(JSON, default=list)
    copy_me: Mapped[bool] = mapped_column(Boolean, default=False)


class BoBudget(Base):
    """A spending limit Corporate sets: for one location or all, one category or all."""
    __tablename__ = "bo_budgets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    category: Mapped[str] = mapped_column(String(20), default="")
    period: Mapped[str] = mapped_column(String(10), default="month")  # month | quarter | year
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BoRecurring(Base):
    """An order that repeats, for example gift card envelopes every quarter. On next_date it is
    placed again with the prices of that day."""
    __tablename__ = "bo_recurring"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{item_id, choice, size, qty}]
    method: Mapped[str] = mapped_column(String(10), default="delivery")
    address: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    every_months: Mapped[int] = mapped_column(Integer, default=3)
    next_date: Mapped[date] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    paused_reason: Mapped[str] = mapped_column(Text, default="")
    last_order_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ----------------------------------------------------------------------------- Marketing and Social Media
# Corporate (admins) plan the promotions and approve every post and request; the social media
# team (an outside agency, role "social_media") sees only this module; locations see what is
# published for them. Records are kept for 1 year (app/marketing.py).

class MkSettings(Base):
    __tablename__ = "mk_settings"
    brand_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    emails: Mapped[list] = mapped_column(JSON, default=list)  # Corporate addresses for requests
    local_days: Mapped[list] = mapped_column(JSON, default=list)  # 0 = Monday: days for location posts
    lead_months: Mapped[int] = mapped_column(Integer, default=1)
    answer_days: Mapped[int] = mapped_column(Integer, default=2)  # business days
    start_days: Mapped[int] = mapped_column(Integer, default=3)  # "about to start" this many days before
    types: Mapped[list] = mapped_column(JSON, default=list)  # promotion types to filter by
    brand_check: Mapped[list] = mapped_column(JSON, default=list)  # the brand check list
    next_request: Mapped[int] = mapped_column(Integer, default=1)
    next_print: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(200), default="")


class MkFile(Base):
    """A photo, video, PDF or design file (up to 4 MB), kept in the database."""
    __tablename__ = "mk_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="photo")
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkPromotion(Base):
    """A promotion on the 3-month calendar, or a holiday, local event or blackout date Corporate
    adds. location_ids empty: every location of the brand."""
    __tablename__ = "mk_promotions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="promotion")  # promotion/holiday/event/blackout
    name: Mapped[str] = mapped_column(String(200))
    ptype: Mapped[str] = mapped_column(String(60), default="")
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    offer: Mapped[str] = mapped_column(Text, default="")
    items: Mapped[str] = mapped_column(Text, default="")  # items and prices
    rules: Mapped[str] = mapped_column(Text, default="")
    exclusions: Mapped[str] = mapped_column(Text, default="")
    location_ids: Mapped[list] = mapped_column(JSON, default=list)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    review_link: Mapped[str] = mapped_column(String(500), default="")  # Google review cards
    stock_items: Mapped[str] = mapped_column(Text, default="")  # to order enough of (Order Sheet)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkDisplay(Base):
    """The in-store display checklist of one promotion at one location: put up on the start
    date, taken down on the end date, with photos."""
    __tablename__ = "mk_displays"
    __table_args__ = (UniqueConstraint("promotion_id", "location_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    promotion_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    up_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    up_by: Mapped[str] = mapped_column(String(200), default="")
    down_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    down_by: Mapped[str] = mapped_column(String(200), default="")
    photo_ids: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(Text, default="")


class MkResult(Base):
    """How a promotion went at one location, entered by the manager after it ends."""
    __tablename__ = "mk_results"
    __table_args__ = (UniqueConstraint("promotion_id", "location_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    promotion_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    redeemed: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkCost(Base):
    """Money spent on a promotion (the marketing budget tracker). location_id empty: Corporate's
    own spend for every location."""
    __tablename__ = "mk_costs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    promotion_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    what: Mapped[str] = mapped_column(String(200), default="")
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    paid_by: Mapped[str] = mapped_column(String(12), default="location")  # location | corporate
    spent_on: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), default="")  # "" | print
    source_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkPost(Base):
    """A social media post: by the social media team (kind "brand") or a location's own post on
    a location day (kind "local"). Corporate approves every post first."""
    __tablename__ = "mk_posts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="brand")
    platform: Mapped[str] = mapped_column(String(20), default="facebook")
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    promotion_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    post_date: Mapped[date] = mapped_column(Date, index=True)
    post_time: Mapped[str] = mapped_column(String(5), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[str] = mapped_column(Text, default="")
    media: Mapped[list] = mapped_column(JSON, default=list)  # [{file_id} or {link}]
    status: Mapped[str] = mapped_column(String(12), default="draft")
    check: Mapped[dict] = mapped_column(JSON, default=dict)  # brand check: {item: true}, by, at
    has_people: Mapped[bool] = mapped_column(Boolean, default=False)
    consent: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)  # [{by, role, at, text, change}]
    change_open: Mapped[bool] = mapped_column(Boolean, default=False)
    results: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkCaption(Base):
    """An approved caption template with places for the offer and dates."""
    __tablename__ = "mk_captions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text, default="")
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkAsset(Base):
    """One version of a file in the asset library. All versions share group_id; the newest is
    current and the older ones are marked replaced."""
    __tablename__ = "mk_assets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    group_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    current: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[str] = mapped_column(String(20), default="other")
    season: Mapped[str] = mapped_column(String(60), default="")
    promotion_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(300), default="")
    file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    link: Mapped[str] = mapped_column(String(500), default="")
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str] = mapped_column(String(200), default="")
    has_people: Mapped[bool] = mapped_column(Boolean, default=False)
    consent: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    replaced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class MkPrintItem(Base):
    """The print and signage catalog: each size with its price, lead time, artwork rules and
    template. how: "order" (through Branding Orders) or "quote" (Corporate quotes first)."""
    __tablename__ = "mk_print_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    size: Mapped[str] = mapped_column(String(120), default="")
    use: Mapped[str] = mapped_column(String(300), default="")
    price: Mapped[str] = mapped_column(String(120), default="")  # "$45 per 100", "Quote"
    lead_time: Mapped[str] = mapped_column(String(80), default="")
    rules: Mapped[str] = mapped_column(Text, default="")  # artwork rules
    photo_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    template_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    fields: Mapped[list] = mapped_column(JSON, default=list)  # what the location fills in
    how: Mapped[str] = mapped_column(String(10), default="quote")
    bo_item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    site_check: Mapped[bool] = mapped_column(Boolean, default=False)  # channel letter signage
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class MkPrintJob(Base):
    """Large format and signage requested here: a quote, the cost approval, a proof, production,
    pickup, delivery or installation, and the location's receipt."""
    __tablename__ = "mk_print_jobs"
    __table_args__ = (UniqueConstraint("brand_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    number: Mapped[str] = mapped_column(String(30))
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    item_name: Mapped[str] = mapped_column(String(200), default="")
    size: Mapped[str] = mapped_column(String(120), default="")
    qty: Mapped[int] = mapped_column(Integer, default=1)
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    promotion_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    needed_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    method: Mapped[str] = mapped_column(String(10), default="delivery")  # pickup/delivery/install
    address: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="requested", index=True)
    quote_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    quote_note: Mapped[str] = mapped_column(Text, default="")
    quote_file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    cost_ok_by: Mapped[str] = mapped_column(String(200), default="")
    cost_ok_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    proof_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    proof_state: Mapped[str] = mapped_column(String(10), default="")  # sent/checked/changes/approved
    proof_note: Mapped[str] = mapped_column(Text, default="")
    check: Mapped[dict] = mapped_column(JSON, default=dict)  # brand check of the proof
    site_check_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    install_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    permit: Mapped[str] = mapped_column(String(12), default="")  # "", needed, applied, approved, none
    signed_name: Mapped[str] = mapped_column(String(120), default="")
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    messages: Mapped[list] = mapped_column(JSON, default=list)
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkRequest(Base):
    """A location's own special promotion, asked for at least a month ahead. Only that location,
    Corporate and (once approved) the social media team see it."""
    __tablename__ = "mk_requests"
    __table_args__ = (UniqueConstraint("brand_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    number: Mapped[str] = mapped_column(String(30))
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    offer: Mapped[str] = mapped_column(Text, default="")
    products: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    audience: Mapped[str] = mapped_column(Text, default="")
    posts: Mapped[list] = mapped_column(JSON, default=list)  # [{platform, count, note}]
    prints: Mapped[list] = mapped_column(JSON, default=list)  # [{item_id, name, size, qty, note}]
    budget_cents: Mapped[int] = mapped_column(Integer, default=0)
    file_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(12), default="submitted", index=True)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    answer_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    owner_ok: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # {by, at}
    answer_note: Mapped[str] = mapped_column(Text, default="")
    resubmitted: Mapped[bool] = mapped_column(Boolean, default=False)  # a change to an approved one
    promotion_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    messages: Mapped[list] = mapped_column(JSON, default=list)
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MkLoginShare(Base):
    """A login of the location's Login Vault that its owner shares with the social media team."""
    __tablename__ = "mk_login_shares"
    __table_args__ = (UniqueConstraint("entry_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    entry_id: Mapped[str] = mapped_column(String(36))
    shared_by: Mapped[str] = mapped_column(String(200), default="")
    shared_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ----------------------------------------------------------------------------- Inspection
# Module 7, following SOP - Inspection Module (In-House and Corporate Surprise Inspections).
# In-house inspections (a manager or supervisor of the location) have no score; Corporate's
# surprise inspections are scored and ranked when Corporate turns that on.

class InSettings(Base):
    """A brand's inspection settings (Corporate): areas, scoring, grade bands, ranking, the
    monthly in-house schedule and the surprise inspection frequency."""
    __tablename__ = "in_settings"
    brand_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    areas: Mapped[list] = mapped_column(JSON, default=list)          # the area names templates start with
    scoring: Mapped[bool] = mapped_column(Boolean, default=True)
    bands: Mapped[list] = mapped_column(JSON, default=list)          # [{min, name, color}] high to low
    ranking: Mapped[bool] = mapped_column(Boolean, default=False)
    ranking_period: Mapped[str] = mapped_column(String(10), default="quarter")  # month / quarter / year
    ranking_min: Mapped[int] = mapped_column(Integer, default=0)     # 0: no minimum
    ranking_view: Mapped[str] = mapped_column(String(10), default="own")  # full / own / top / none
    ranking_top: Mapped[int] = mapped_column(Integer, default=3)
    ranking_publish: Mapped[str] = mapped_column(String(10), default="manual")  # manual / period
    reward: Mapped[str] = mapped_column(String(300), default="")     # for the top location (optional)
    surprise_months: Mapped[int] = mapped_column(Integer, default=0)  # 0: no set frequency
    owners_add: Mapped[bool] = mapped_column(Boolean, default=False)  # owners may add in-house templates
    due_day: Mapped[int] = mapped_column(Integer, default=0)         # day of the month; 0: the last day
    remind_days: Mapped[int] = mapped_column(Integer, default=7)
    draft_hours: Mapped[int] = mapped_column(Integer, default=24)    # a draft is finished within this
    plan_below: Mapped[int] = mapped_column(Integer, default=70)     # action plan needed below this score
    action_days: Mapped[int] = mapped_column(Integer, default=7)     # default due date of an action
    emails: Mapped[list] = mapped_column(JSON, default=list)         # Corporate's alert emails
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    seeded: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class InTemplate(Base):
    """An inspection template: areas, each with its points. Corporate's (owner_id empty) are for
    every location or the chosen ones; an owner's own in-house template is for their chosen
    locations. use: reference (kept to pick from), inhouse or surprise. Every change is a new
    version (InTemplateVersion); an inspection keeps the version it used."""
    __tablename__ = "in_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    owner_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    location_ids: Mapped[list] = mapped_column(JSON, default=list)   # empty: every location
    name: Mapped[str] = mapped_column(String(160))
    about: Mapped[str] = mapped_column(String(500), default="")
    use: Mapped[str] = mapped_column(String(10), default="reference")
    who: Mapped[str] = mapped_column(String(12), default="either")   # manager / supervisor / either
    monthly: Mapped[bool] = mapped_column(Boolean, default=False)    # in-house: due every month
    photo_on_fail: Mapped[bool] = mapped_column(Boolean, default=False)
    critical_rule: Mapped[str] = mapped_column(String(6), default="cap")  # cap / fail
    cap_pct: Mapped[int] = mapped_column(Integer, default=79)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)     # locations cannot copy it
    content: Mapped[dict] = mapped_column(JSON, default=dict)        # {"areas": [{id, name, weight, points}]}
    version: Mapped[int] = mapped_column(Integer, default=1)
    builtin: Mapped[str] = mapped_column(String(40), default="")     # a ready-made template's key
    copied_from: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active / archived
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class InTemplateVersion(Base):
    """Every version of a template is kept (SOP 7.6)."""
    __tablename__ = "in_template_versions"
    __table_args__ = (UniqueConstraint("template_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(160), default="")
    rules: Mapped[dict] = mapped_column(JSON, default=dict)          # use, who, critical rule...
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    by_name: Mapped[str] = mapped_column(String(200), default="")


class InInspection(Base):
    """One inspection of a location. kind: inhouse or surprise. status: planned (a surprise
    inspection Corporate planned: never shown to the location), draft, submitted, expired (a
    draft not finished in time) or cancelled. content: the template's areas and points as they
    were. A submitted inspection is never changed, except by a correction with a reason."""
    __tablename__ = "in_inspections"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    number: Mapped[str] = mapped_column(String(30), default="", index=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)
    status: Mapped[str] = mapped_column(String(10), default="draft", index=True)
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    template_version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(160), default="")
    rules: Mapped[dict] = mapped_column(JSON, default=dict)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    follow_up_of: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    planned_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    inspector_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    inspector_name: Mapped[str] = mapped_column(String(200), default="")
    planned_by_name: Mapped[str] = mapped_column(String(200), default="")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    started_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    started_by_name: Mapped[str] = mapped_column(String(200), default="")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    submitted_by_name: Mapped[str] = mapped_column(String(200), default="")
    confirm_name: Mapped[str] = mapped_column(String(200), default="")
    day: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)  # the location's date
    notes: Mapped[str] = mapped_column(Text, default="")
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    raw_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    area_scores: Mapped[dict] = mapped_column(JSON, default=dict)
    band: Mapped[str] = mapped_column(String(40), default="")
    band_color: Mapped[str] = mapped_column(String(10), default="")
    failed: Mapped[bool] = mapped_column(Boolean, default=False)
    summary: Mapped[str] = mapped_column(Text, default="")
    corrections: Mapped[list] = mapped_column(JSON, default=list)
    plan_required: Mapped[bool] = mapped_column(Boolean, default=False)
    plan: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # {text, follow_up, by, at}
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InAnswer(Base):
    """A point of an inspection: the answer, the comment and the photos (time-stamped, never
    deleted). point_id stays the same through a template's versions, for the photo comparison."""
    __tablename__ = "in_answers"
    __table_args__ = (UniqueConstraint("inspection_id", "point_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspection_id: Mapped[str] = mapped_column(String(36), index=True)
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    point_id: Mapped[str] = mapped_column(String(20), index=True)
    value: Mapped[str] = mapped_column(String(20), default="")
    level: Mapped[str] = mapped_column(String(10), default="")  # ok / attention / fail / na
    comment: Mapped[str] = mapped_column(Text, default="")
    photos: Mapped[list] = mapped_column(JSON, default=list)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")


class InFile(Base):
    """A photo (time-stamped when it reached the server; the device's time too when taken
    offline) or an example photo of what good looks like. Inspection photos are never deleted
    by anyone; they go with the inspection after 2 years."""
    __tablename__ = "in_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    inspection_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="photo")  # photo / good / after
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class InAction(Base):
    """A corrective action from a point marked Needs attention or Fail (SOP 10). status: open,
    fixed (the person added a comment and an after photo) or closed (the manager closed it)."""
    __tablename__ = "in_actions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    inspection_id: Mapped[str] = mapped_column(String(36), index=True)
    point_id: Mapped[str] = mapped_column(String(20), default="")
    point_text: Mapped[str] = mapped_column(String(300), default="")
    area: Mapped[str] = mapped_column(String(80), default="")
    level: Mapped[str] = mapped_column(String(10), default="fail")
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    priority: Mapped[str] = mapped_column(String(8), default="normal")  # low / normal / high / urgent
    status: Mapped[str] = mapped_column(String(8), default="open", index=True)
    fix_comment: Mapped[str] = mapped_column(Text, default="")
    fix_photos: Mapped[list] = mapped_column(JSON, default=list)
    fixed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    fixed_by_name: Mapped[str] = mapped_column(String(200), default="")
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_by_name: Mapped[str] = mapped_column(String(200), default="")
    repair_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    checklist: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # {id, name}
    history: Mapped[list] = mapped_column(JSON, default=list)
    overdue_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InRanking(Base):
    """A ranking Corporate published (SOP 13): the locations by their surprise inspection
    scores with one template over a period. Locations see it as Corporate set."""
    __tablename__ = "in_rankings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    template_id: Mapped[str] = mapped_column(String(36), index=True)
    template_name: Mapped[str] = mapped_column(String(160), default="")
    period: Mapped[str] = mapped_column(String(20), default="")      # 2026-Q4, 2026, 2026-11
    label: Mapped[str] = mapped_column(String(60), default="")
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    extras: Mapped[dict] = mapped_column(JSON, default=dict)          # most improved, best score, by area
    reward: Mapped[str] = mapped_column(String(300), default="")
    published_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    published_by_name: Mapped[str] = mapped_column(String(200), default="")


# ----------------------------------------------------------------------------- Cleaning Schedule

class ClSettings(Base):
    """A location's Cleaning Schedule settings (reminders, escalation, AI help)."""
    __tablename__ = "cl_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    remind_before: Mapped[int] = mapped_column(Integer, default=30)    # minutes before due
    remind_again: Mapped[int] = mapped_column(Integer, default=0)      # minutes, while not done
    owner_after: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=120)
    owner_repeat: Mapped[int] = mapped_column(Integer, default=0)      # 0: once
    repair_days: Mapped[int] = mapped_column(Integer, default=3)
    ai_on: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ClEquipment(Base):
    """A piece of equipment or an area to clean. Never deleted: deactivated."""
    __tablename__ = "cl_equipment"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(30), default="other")
    area: Mapped[str] = mapped_column(String(160), default="")
    make: Mapped[str] = mapped_column(String(120), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    plate_photo: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    manual_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ClTask(Base):
    """A cleaning task of a location, or a franchise-wide template of Corporate (location_id
    empty; equipment_kind says which kind of equipment it is for)."""
    __tablename__ = "cl_tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    template_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    equipment_kind: Mapped[str] = mapped_column(String(30), default="")
    name: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str] = mapped_column(Text, default="")
    product: Mapped[str] = mapped_column(String(200), default="")
    example_photo: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    video_file: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    video_url: Mapped[str] = mapped_column(String(500), default="")
    video_by_name: Mapped[str] = mapped_column(String(200), default="")
    repeat: Mapped[str] = mapped_column(String(12), default="daily")
    days: Mapped[list] = mapped_column(JSON, default=list)        # 0 = Monday
    month_day: Mapped[int] = mapped_column(Integer, default=1)
    every_days: Mapped[int] = mapped_column(Integer, default=1)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    due_time: Mapped[str] = mapped_column(String(5), default="22:00")
    before_photo: Mapped[str] = mapped_column(String(10), default="optional")  # required/optional/none
    after_photo: Mapped[str] = mapped_column(String(10), default="required")
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    assignee_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ClJob(Base):
    """One cleaning task to do on one business day by one person. rules: the task's photo
    rules, instructions and critical flag as they were that day. Kept for 30 days."""
    __tablename__ = "cl_jobs"
    __table_args__ = (UniqueConstraint("task_id", "day"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(String(36), index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    equipment_name: Mapped[str] = mapped_column(String(160), default="")
    rules: Mapped[dict] = mapped_column(JSON, default=dict)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    reassigned_by_name: Mapped[str] = mapped_column(String(200), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    due_from: Mapped[str] = mapped_column(String(10), default="task")  # task / checklist
    missed_at: Mapped[datetime] = mapped_column(DateTime)
    result: Mapped[str] = mapped_column(String(10), default="")  # "" / done / not_done
    before_photos: Mapped[list] = mapped_column(JSON, default=list)
    after_photos: Mapped[list] = mapped_column(JSON, default=list)
    comment: Mapped[str] = mapped_column(Text, default="")
    low_supply: Mapped[str] = mapped_column(String(200), default="")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    done_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    done_by_name: Mapped[str] = mapped_column(String(200), default="")
    review: Mapped[str] = mapped_column(String(12), default="")  # "" / approved / sent_back
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reviewed_by_name: Mapped[str] = mapped_column(String(200), default="")
    history: Mapped[list] = mapped_column(JSON, default=list)
    reminders: Mapped[int] = mapped_column(Integer, default=0)
    reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    overdue_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    owner_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    missed_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ClProblem(Base):
    """A problem reported on equipment, with the AI help conversation (ai_messages: what is
    sent back to the AI service; ai_log: what people see) and where it ended up."""
    __tablename__ = "cl_problems"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    equipment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    equipment_name: Mapped[str] = mapped_column(String(160), default="")
    job_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    urgency: Mapped[str] = mapped_column(String(10), default="normal")  # low / normal / urgent
    food_risk: Mapped[bool] = mapped_column(Boolean, default=False)
    files: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open / fixed / repair / closed
    ai_state: Mapped[str] = mapped_column(String(12), default="")  # "" requested approved denied active done
    ai_result: Mapped[str] = mapped_column(String(10), default="")  # "" / fixed / not_fixed
    ai_messages: Mapped[list] = mapped_column(JSON, default=list)
    ai_log: Mapped[list] = mapped_column(JSON, default=list)
    ai_pending: Mapped[str] = mapped_column(String(80), default="")  # tool_use id waiting for staff
    repair_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    closed_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class ClSupply(Base):
    """Low supplies noticed while cleaning: kept for the Digital Order Sheet."""
    __tablename__ = "cl_supplies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    product: Mapped[str] = mapped_column(String(200))
    job_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    state: Mapped[str] = mapped_column(String(12), default="waiting")  # waiting / ordered / dismissed


class ClFile(Base):
    """A photo or short video: before, after, problem, example (what clean looks like),
    plate (equipment data plate), video (how-to), report (service report or invoice).
    Never deleted by anyone; job photos go after 30 days (not those of an open repair)."""
    __tablename__ = "cl_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="after")
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    device_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Temperature Log
# SOP - Temperature Log Module, sections 1 to 17. Readings are entered by hand (no connected
# devices: no Bluetooth probes, sensors or label printers). Everything is kept 90 days.

class TlSettings(Base):
    """A location's Temperature Log settings: the three reading times, the window to do them,
    the temperature ranges by equipment type (the owner's), and alerts."""
    __tablename__ = "tl_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    times: Mapped[list] = mapped_column(JSON, default=list)        # ["08:00", "14:00", "21:00"]
    names: Mapped[list] = mapped_column(JSON, default=list)        # ["Opening", ...]
    window: Mapped[int] = mapped_column(Integer, default=30)       # minutes to complete a reading
    recheck: Mapped[int] = mapped_column(Integer, default=30)      # minutes before a yellow re-check
    ranges: Mapped[dict] = mapped_column(JSON, default=dict)       # "type:cold" -> range (owner)
    custom_types: Mapped[list] = mapped_column(JSON, default=list)  # [{"key", "name"}]
    owner_red: Mapped[bool] = mapped_column(Boolean, default=False)  # also tell the owner of a red
    repair_days: Mapped[int] = mapped_column(Integer, default=3)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class TlUnit(Base):
    """A cooler or freezer. Never deleted: deactivated, so its history stays."""
    __tablename__ = "tl_units"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    type: Mapped[str] = mapped_column(String(60), default="single_door")
    cold: Mapped[str] = mapped_column(String(10), default="cooler")  # cooler / freezer
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class TlStation(Base):
    """A sanitizer station (three-compartment sink, bucket, spray bottle...). Never deleted."""
    __tablename__ = "tl_stations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(40), default="sink")
    sanitizer: Mapped[str] = mapped_column(String(160), default="")
    safe_ppm: Mapped[int] = mapped_column(Integer, default=200)
    warn_ppm: Mapped[int] = mapped_column(Integer, default=150)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class TlDuty(Base):
    """Who does a reading time (slot 0, 1 or 2) on a day of the week, and which units and
    sanitizer stations they check."""
    __tablename__ = "tl_duties"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    slot: Mapped[int] = mapped_column(Integer, default=0)
    weekday: Mapped[int] = mapped_column(Integer, default=0)       # 0 Monday ... 6 Sunday
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    unit_ids: Mapped[list] = mapped_column(JSON, default=list)
    station_ids: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TlRound(Base):
    """One reading time on one day (made from the duty): who, what, and its window."""
    __tablename__ = "tl_rounds"
    __table_args__ = (UniqueConstraint("location_id", "day", "slot"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    slot: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(80), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime)              # the reading time (UTC)
    closes_at: Mapped[datetime] = mapped_column(DateTime)           # end of the window
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    unit_ids: Mapped[list] = mapped_column(JSON, default=list)
    station_ids: Mapped[list] = mapped_column(JSON, default=list)
    reassigned_by_name: Mapped[str] = mapped_column(String(200), default="")
    missed_alerted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)         # the manager's follow-up
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TlReading(Base):
    """A temperature (°C, one decimal) or a sanitizer test (ppm). Read-only once saved: only a
    manager corrects it, with a reason, and the original value stays."""
    __tablename__ = "tl_readings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    round_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    item: Mapped[str] = mapped_column(String(10), default="unit")   # unit / station
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    item_name: Mapped[str] = mapped_column(String(160), default="")
    value: Mapped[float] = mapped_column(Float)
    colour: Mapped[str] = mapped_column(String(10), default="green")  # green / yellow / red
    limits: Mapped[dict] = mapped_column(JSON, default=dict)          # the range used
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    recheck_of: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    recheck_due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    rechecked_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)  # the re-check
    recheck_reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    tag: Mapped[str] = mapped_column(String(20), default="")          # repair / proof / corrective / other
    photos: Mapped[list] = mapped_column(JSON, default=list)
    repair_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)  # set by the system
    corrections: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[list] = mapped_column(JSON, default=list)           # the manager's follow-up


class TlFile(Base):
    """A photo with a reading, or of a service report or invoice for a repair."""
    __tablename__ = "tl_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="reading")  # reading / report
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class TlReport(Base):
    """Each Food Inspector Report made: who, when and what it covered."""
    __tablename__ = "tl_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    items: Mapped[int] = mapped_column(Integer, default=0)
    readings: Mapped[int] = mapped_column(Integer, default=0)


# ----------------------------------------------------------------------------- Prep Count Sheet

class PcSettings(Base):
    """A location's Prep Count Sheet settings: status notifications (how often, when, how, to
    whom, what), event alerts, escalation, the On hand typo check and closed days."""
    __tablename__ = "pc_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    frequency: Mapped[str] = mapped_column(String(10), default="60")   # 15 / 30 / 60 / 120 / end / off
    hours: Mapped[list] = mapped_column(JSON, default=list)            # 7 x ["08:00", "22:00"] or None (closed)
    channels: Mapped[list] = mapped_column(JSON, default=list)         # app / email / text
    recipients: Mapped[list] = mapped_column(JSON, default=list)       # user ids; empty: every manager
    content: Mapped[str] = mapped_column(String(10), default="full")   # full / urgent / overdue
    event_alerts: Mapped[bool] = mapped_column(Boolean, default=False)
    event_minutes: Mapped[int] = mapped_column(Integer, default=60)
    escalate: Mapped[bool] = mapped_column(Boolean, default=False)
    escalate_minutes: Mapped[int] = mapped_column(Integer, default=120)
    escalate_to: Mapped[str] = mapped_column(String(36), default="owners")  # a user id, or owners
    expiry_alerts: Mapped[bool] = mapped_column(Boolean, default=True)
    warn_multiple: Mapped[float] = mapped_column(Float, default=2.0)
    skip_days: Mapped[list] = mapped_column(JSON, default=list)        # ISO dates with no sheet
    last_status_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcItem(Base):
    """A prep item or a freezer pull item. Never deleted: deactivated, so past sheets keep it."""
    __tablename__ = "pc_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(6), default="prep")        # prep / pull
    category: Mapped[str] = mapped_column(String(80), default="")
    station: Mapped[str] = mapped_column(String(80), default="")
    unit: Mapped[str] = mapped_column(String(40), default="")
    alt_unit: Mapped[str] = mapped_column(String(40), default="")      # e.g. pans, counted instead
    alt_factor: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 1 alt_unit = this many units
    batch: Mapped[Optional[float]] = mapped_column(Float, nullable=True)       # round Make up to this
    shelf_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pars: Mapped[list] = mapped_column(JSON, default=list)              # Mon..Sun
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    recipe: Mapped[dict] = mapped_column(JSON, default=dict)            # ingredients, method, yield, storage
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcDuty(Base):
    """A prep category given to a staff member for one day."""
    __tablename__ = "pc_duties"
    __table_args__ = (UniqueConstraint("location_id", "day", "category"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    category: Mapped[str] = mapped_column(String(80))
    user_id: Mapped[str] = mapped_column(String(36))
    user_name: Mapped[str] = mapped_column(String(200), default="")
    # more people on the same category (Produce to Sam and Kim): [{"id": ..., "name": ...}]
    helpers: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcAuthority(Base):
    """Staff a manager allowed to count On hand. Removing it keeps the row."""
    __tablename__ = "pc_authority"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    removed_by_name: Mapped[str] = mapped_column(String(200), default="")
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class PcSheet(Base):
    """One day's prep count sheet at a location."""
    __tablename__ = "pc_sheets"
    __table_args__ = (UniqueConstraint("location_id", "day"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10), default="open")     # open / signed
    signed_by_name: Mapped[str] = mapped_column(String(200), default="")
    signed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reopened: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[list] = mapped_column(JSON, default=list)             # the comment thread
    alerts: Mapped[dict] = mapped_column(JSON, default=dict)            # event alerts already sent
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcLine(Base):
    """An item on a day's sheet. The par is copied when the sheet is made."""
    __tablename__ = "pc_lines"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    sheet_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(6), default="prep")
    category: Mapped[str] = mapped_column(String(80), default="")
    station: Mapped[str] = mapped_column(String(80), default="")
    unit: Mapped[str] = mapped_column(String(40), default="")
    batch: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    shelf_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    par: Mapped[float] = mapped_column(Float, default=0)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    previous: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # last closing count
    on_hand: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    on_hand_by: Mapped[str] = mapped_column(String(200), default="")
    on_hand_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    not_counted: Mapped[str] = mapped_column(String(300), default="")  # the manager's reason
    final_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    final_reason: Mapped[str] = mapped_column(String(300), default="")
    prepped_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    assigned_to: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    assigned_name: Mapped[str] = mapped_column(String(200), default="")
    shared_with: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)   # the others on the category
    signed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    signed_by_name: Mapped[str] = mapped_column(String(200), default="")
    signed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    prepared_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expiry_alerted: Mapped[str] = mapped_column(String(8), default="")  # "" / soon / expired
    expiry_cleared_by: Mapped[str] = mapped_column(String(200), default="")
    expiry_cleared_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    close_count: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    history: Mapped[list] = mapped_column(JSON, default=list)          # reopenings, par edits
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcWaste(Base):
    """Discarded prepped product."""
    __tablename__ = "pc_waste"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    line_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)               # the day it was thrown out
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(160))
    unit: Mapped[str] = mapped_column(String(40), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    reason: Mapped[str] = mapped_column(String(12), default="other")
    note: Mapped[str] = mapped_column(String(300), default="")
    by_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PcStatus(Base):
    """A status update sent to the managers: the counts at that moment, by staff member."""
    __tablename__ = "pc_status"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    channels: Mapped[list] = mapped_column(JSON, default=list)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)


# ----------------------------------------------------------------------------- Digital Order Sheet

class OsSettings(Base):
    """A location's order sheet settings: the price alert threshold, who counts which
    categories, and whether the owner hears about each order sent."""
    __tablename__ = "os_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    threshold: Mapped[float] = mapped_column(Float, default=5.0)
    counters: Mapped[dict] = mapped_column(JSON, default=dict)          # category -> [user ids]
    tell_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    special_days: Mapped[int] = mapped_column(Integer, default=14)
    channels: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)   # app / email / text
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OsProduct(Base):
    """A product on the master list. Only the owner or Corporate adds, renames or removes one;
    removing deactivates it, so past orders keep it."""
    __tablename__ = "os_products"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80), default="")
    code: Mapped[str] = mapped_column(String(40), default="", index=True)   # the supplier's item code
    supplier: Mapped[str] = mapped_column(String(80), default="GFS")
    unit: Mapped[str] = mapped_column(String(40), default="case")      # what is counted
    case_size: Mapped[float] = mapped_column(Float, default=1)         # units in one case
    split_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    special: Mapped[str] = mapped_column(String(10), default="")       # "" / special / drop_ship
    par: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_order_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    last_order_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # cases (or units, split)
    last_received_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)       # last paid
    prev_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)       # the invoice before
    price_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OsRequest(Base):
    """A manager's request to add, rename or remove a product (SOP 4.3)."""
    __tablename__ = "os_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    text: Mapped[str] = mapped_column(String(600))
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    state: Mapped[str] = mapped_column(String(10), default="open")     # open / done / declined
    answer: Mapped[str] = mapped_column(String(300), default="")
    done_by_name: Mapped[str] = mapped_column(String(200), default="")
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class OsOrder(Base):
    """One order: counted, reviewed, sent (placed by hand on the supplier's website), received.
    Never deleted: after 3 months it is archived."""
    __tablename__ = "os_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(10), default="counting")  # counting / submitted / received
    started_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    submitted_by_name: Mapped[str] = mapped_column(String(200), default="")
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    supplier_order_no: Mapped[str] = mapped_column(String(60), default="")
    placed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    delivery_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    received_by_name: Mapped[str] = mapped_column(String(200), default="")
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reopened: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    alerts: Mapped[dict] = mapped_column(JSON, default=dict)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class OsLine(Base):
    """A product on an order. The product's details are copied, so the order stays as sent."""
    __tablename__ = "os_lines"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    product_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80), default="")
    code: Mapped[str] = mapped_column(String(40), default="")
    supplier: Mapped[str] = mapped_column(String(80), default="")
    unit: Mapped[str] = mapped_column(String(40), default="")
    case_size: Mapped[float] = mapped_column(Float, default=1)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    par: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    on_hand: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    counted_by: Mapped[str] = mapped_column(String(200), default="")
    counted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    split: Mapped[bool] = mapped_column(Boolean, default=False)
    split_reason: Mapped[str] = mapped_column(String(300), default="")
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # the manager's change (cases, or units if split)
    qty_reason: Mapped[str] = mapped_column(String(300), default="")
    special: Mapped[str] = mapped_column(String(10), default="")
    expected_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    final: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # what was sent
    received: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    corrections: Mapped[list] = mapped_column(JSON, default=list)
    short_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # short on the last order
    last: Mapped[dict] = mapped_column(JSON, default=dict)             # last order date, qty, received, price
    history: Mapped[list] = mapped_column(JSON, default=list)


class OsInvoice(Base):
    """A supplier invoice uploaded on the day of delivery, its lines (read from the file or
    typed in) and how they matched the order."""
    __tablename__ = "os_invoices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    order_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    number: Mapped[str] = mapped_column(String(60), default="")
    day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    files: Mapped[list] = mapped_column(JSON, default=list)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    read_from: Mapped[str] = mapped_column(String(10), default="")      # csv / excel / pdf / typed
    status: Mapped[str] = mapped_column(String(10), default="uploaded")  # uploaded / matched
    review: Mapped[bool] = mapped_column(Boolean, default=False)       # flagged for review
    exceptions: Mapped[list] = mapped_column(JSON, default=list)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    matched_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class OsPriceAlert(Base):
    """A price that moved more than the threshold between two invoices."""
    __tablename__ = "os_price_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    product_id: Mapped[str] = mapped_column(String(36), index=True)
    invoice_id: Mapped[str] = mapped_column(String(36), default="")
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(40), default="")
    old: Mapped[float] = mapped_column(Float)
    new: Mapped[float] = mapped_column(Float)
    pct: Mapped[float] = mapped_column(Float)
    impact: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # $ a week at usual use
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    state: Mapped[str] = mapped_column(String(10), default="open")      # open / approved
    done_by_name: Mapped[str] = mapped_column(String(200), default="")
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")


class OsFile(Base):
    """An invoice (PDF or photo) or a photo with a correction. Kept with the order."""
    __tablename__ = "os_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="photo")      # photo / invoice
    name: Mapped[str] = mapped_column(String(200), default="")
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Phase 2: Inventory Management
# Inventory Management and Food Cost (Phase 2 SOP). Vendor platforms and POS systems are not
# connected yet: invoices and sales are typed in or uploaded. A brand-wide row has location_id
# None (set by Corporate); a location's own row has its location_id.

class IvSettings(Base):
    """Settings for a brand (scope "brand", set by Corporate) or one location (scope "location").
    A location setting left empty (None) uses the brand's."""
    __tablename__ = "iv_settings"
    scope_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scope: Mapped[str] = mapped_column(String(10), default="brand")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvVendor(Base):
    """A supplier (Sysco, GFS, Pratts, a local store...). connection: how invoices and orders
    reach the System. Only "manual" (typed in or uploaded) works today; the others are for the
    vendor connections added later."""
    __tablename__ = "iv_vendors"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    contact: Mapped[str] = mapped_column(String(160), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    accounts: Mapped[dict] = mapped_column(JSON, default=dict)          # location id -> account number
    order_days: Mapped[list] = mapped_column(JSON, default=list)        # 0 (Mon) .. 6 (Sun)
    cutoff: Mapped[str] = mapped_column(String(5), default="")          # HH:MM
    delivery_days: Mapped[list] = mapped_column(JSON, default=list)
    min_order: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    terms: Mapped[str] = mapped_column(String(120), default="")
    connection: Mapped[str] = mapped_column(String(12), default="manual")
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvProduct(Base):
    """A product with its units and price. Quantities are kept in the base unit (g, mL or each):
    one purchase unit (a case) holds per_purchase base units, one count unit per_count."""
    __tablename__ = "iv_products"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80), default="")
    storage: Mapped[str] = mapped_column(String(80), default="")       # Dry Storage, Cooler, Freezer...
    sort: Mapped[int] = mapped_column(Integer, default=0)
    vendor_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)  # preferred
    code: Mapped[str] = mapped_column(String(40), default="", index=True)   # the vendor's item code
    other_vendors: Mapped[list] = mapped_column(JSON, default=list)    # [{vendor_id, code, price}]
    purchase_unit: Mapped[str] = mapped_column(String(30), default="case")
    count_unit: Mapped[str] = mapped_column(String(30), default="each")
    base_unit: Mapped[str] = mapped_column(String(6), default="each")  # g / mL / each
    per_purchase: Mapped[float] = mapped_column(Float, default=1)
    per_count: Mapped[float] = mapped_column(Float, default=1)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # per purchase unit
    price_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    price_source: Mapped[str] = mapped_column(String(10), default="")
    contract_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    contract_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    contract_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    high_cost: Mapped[bool] = mapped_column(Boolean, default=False)
    alert_abs: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # own price alert limit
    alert_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    usage_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # own extra-use limit
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvLocProduct(Base):
    """A location's own settings for a product: critical here, pars by weekday, safety stock."""
    __tablename__ = "iv_loc_products"
    __table_args__ = (UniqueConstraint("location_id", "product_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    product_id: Mapped[str] = mapped_column(String(36), index=True)
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    pars: Mapped[list] = mapped_column(JSON, default=list)              # Mon..Sun, count units
    safety: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class IvPrice(Base):
    """A price change: old, new, percent and where it came from (manual, import or invoice)."""
    __tablename__ = "iv_prices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    vendor_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    old: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    new: Mapped[float] = mapped_column(Float)
    pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="manual")
    ref: Mapped[str] = mapped_column(String(80), default="")
    day: Mapped[date] = mapped_column(Date, index=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvFile(Base):
    """A certificate copy, an invoice (PDF or photo) or a photo."""
    __tablename__ = "iv_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(12), default="photo")
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvCert(Base):
    """A certification of a vendor or a single product (halal, kosher, organic...)."""
    __tablename__ = "iv_certs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    owner_type: Mapped[str] = mapped_column(String(8))                  # vendor / product
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(40))
    number: Mapped[str] = mapped_column(String(80), default="")
    issuer: Mapped[str] = mapped_column(String(160), default="")
    issued: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expires: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class IvRecipe(Base):
    """A prep recipe (sauce, diced produce...) or a menu recipe (a menu item). lines:
    [{kind: product|recipe, id, qty, unit, trim}]. Each change saves a new IvRecipeVersion; reports
    use the version in force on the day sold."""
    __tablename__ = "iv_recipes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)   # a local variation of
    kind: Mapped[str] = mapped_column(String(6), default="menu")        # prep / menu
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80), default="")
    code: Mapped[str] = mapped_column(String(40), default="")           # the POS or sales report code
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)        # menu selling price
    yield_qty: Mapped[float] = mapped_column(Float, default=1)
    yield_unit: Mapped[str] = mapped_column(String(30), default="portion")
    pc_item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)  # Prep Count item
    certified: Mapped[list] = mapped_column(JSON, default=list)          # e.g. ["halal"]
    lines: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvRecipeVersion(Base):
    __tablename__ = "iv_recipe_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON, default=dict)              # name, lines, yield, price
    effective_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    note: Mapped[str] = mapped_column(String(300), default="")


class IvItemMap(Base):
    """A sold item (or a modifier such as extra cheese), as it appears in sales, mapped once to a
    recipe. Unmapped items are listed and kept out of the theoretical cost until mapped."""
    __tablename__ = "iv_item_maps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    key: Mapped[str] = mapped_column(String(240), index=True)           # normalised code or name
    label: Mapped[str] = mapped_column(String(240), default="")
    modifier: Mapped[bool] = mapped_column(Boolean, default=False)
    recipe_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    ignore: Mapped[bool] = mapped_column(Boolean, default=False)        # not food (gift card, delivery fee)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvSale(Base):
    """Sales for a day: one row per menu item sold (kind item) or the day's total only (kind
    total). source: manual, upload, or pos (when a POS is connected later)."""
    __tablename__ = "iv_sales"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(6), default="item")
    name: Mapped[str] = mapped_column(String(200), default="")
    code: Mapped[str] = mapped_column(String(40), default="")
    category: Mapped[str] = mapped_column(String(80), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    gross: Mapped[float] = mapped_column(Float, default=0)
    discounts: Mapped[float] = mapped_column(Float, default=0)
    voids: Mapped[float] = mapped_column(Float, default=0)
    net: Mapped[float] = mapped_column(Float, default=0)
    channel: Mapped[str] = mapped_column(String(30), default="")
    modifiers: Mapped[str] = mapped_column(String(400), default="")
    source: Mapped[str] = mapped_column(String(8), default="manual")
    batch_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvInvoice(Base):
    """A vendor invoice: typed in, or read from an uploaded file and checked by a manager. Lines:
    [{product_id, name, code, qty, unit_price, amount, check, received, arrived, note, substitute,
    sub_state, price_action}]. Posted to Purchases only after the delivery check."""
    __tablename__ = "iv_invoices"
    __table_args__ = (UniqueConstraint("vendor_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    vendor_id: Mapped[str] = mapped_column(String(36), index=True)
    number: Mapped[str] = mapped_column(String(60))
    day: Mapped[date] = mapped_column(Date, index=True)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    tax: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="typed")    # typed / pdf / csv / excel / photo
    files: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="draft")    # draft / posted
    review: Mapped[bool] = mapped_column(Boolean, default=False)
    disputed: Mapped[bool] = mapped_column(Boolean, default=False)
    credit: Mapped[list] = mapped_column(JSON, default=list)            # the credit request lines
    credit_state: Mapped[str] = mapped_column(String(10), default="")   # "" / requested / received
    notes: Mapped[str] = mapped_column(Text, default="")
    by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    posted_by_name: Mapped[str] = mapped_column(String(200), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    history: Mapped[list] = mapped_column(JSON, default=list)


class IvPurchase(Base):
    """Food bought: from a posted invoice, a Cash Out local purchase assigned to a category, or
    typed in. cost is before sales tax."""
    __tablename__ = "iv_purchases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    category: Mapped[str] = mapped_column(String(80), default="")
    product_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    vendor_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # base units
    cost: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(8), default="invoice")   # invoice / local / manual
    ref_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvLink(Base):
    """A Cash Out entry (a local purchase or a wastage line or staff meal) linked to a product or
    a recipe, with a category and quantity, so Phase 2 can use it. kind: purchase / waste."""
    __tablename__ = "iv_links"
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    category: Mapped[str] = mapped_column(String(80), default="")
    item_kind: Mapped[str] = mapped_column(String(8), default="")       # product / recipe / "" (category only)
    item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(30), default="")
    auto: Mapped[bool] = mapped_column(Boolean, default=False)          # matched by name
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvTransfer(Base):
    """Stock sent from one location to another. lines: [{product_id, name, qty, unit, unit_cost,
    received}] in count units."""
    __tablename__ = "iv_transfers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    from_id: Mapped[str] = mapped_column(String(36), index=True)
    to_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    lines: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="in_transit")   # in_transit / received
    note: Mapped[str] = mapped_column(String(500), default="")
    sent_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    received_day: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    received_by_name: Mapped[str] = mapped_column(String(200), default="")
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    difference: Mapped[bool] = mapped_column(Boolean, default=False)


class IvCount(Base):
    """An inventory count. Staff and managers enter lines; the manager checks and submits; the
    location Manager or Owner approves. Locked once submitted: corrections keep the old value."""
    __tablename__ = "iv_counts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="monthly")    # weekly / monthly / quarterly
    day: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10), default="draft")    # draft / submitted / approved
    started_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    second_counter: Mapped[str] = mapped_column(String(200), default="")
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(String(500), default="")
    submitted_by_name: Mapped[str] = mapped_column(String(200), default="")
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    approved_by_name: Mapped[str] = mapped_column(String(200), default="")
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)            # value and food cost when submitted


class IvCountLine(Base):
    __tablename__ = "iv_count_lines"
    __table_args__ = (UniqueConstraint("count_id", "item_kind", "item_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    count_id: Mapped[str] = mapped_column(String(36), index=True)
    item_kind: Mapped[str] = mapped_column(String(8), default="product")    # product / recipe (prep)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # count unit (prep: yield unit)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    history: Mapped[list] = mapped_column(JSON, default=list)           # corrections after submitting


class IvTarget(Base):
    """A food cost target: the brand's, a location's, a category's or a menu item's."""
    __tablename__ = "iv_targets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    category: Mapped[str] = mapped_column(String(80), default="")
    recipe_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    pct: Mapped[float] = mapped_column(Float)
    warn: Mapped[float] = mapped_column(Float, default=1)               # points over target: warning
    urgent: Mapped[float] = mapped_column(Float, default=2)
    history: Mapped[list] = mapped_column(JSON, default=list)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvEvent(Base):
    """Something recorded by hand: an extra ingredient used on purpose (kind extra), a batch's
    actual yield (kind yield)."""
    __tablename__ = "iv_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    day: Mapped[date] = mapped_column(Date, index=True)
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(30), default="")
    batches: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(300), default="")
    by_name: Mapped[str] = mapped_column(String(200), default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IvAlert(Base):
    """An alert: who saw it, who acted and the reason or note they added."""
    __tablename__ = "iv_alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str] = mapped_column(String(600))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    link: Mapped[str] = mapped_column(String(200), default="")
    state: Mapped[str] = mapped_column(String(8), default="open")       # open / done
    seen_by: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(String(30), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    acted_by_name: Mapped[str] = mapped_column(String(200), default="")
    acted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ----------------------------------------------------------------------------- Duty Board
# Part of Task Management at a location: the manager gives the day's duties to people by name
# (drag and drop). Checklists, cleaning tasks, temperature reading times and prep categories
# stay in their own modules; the board moves them there. Duties of its own are kept here.

class DtDuty(Base):
    """A duty written on the Duty Board (one not in another module), for one business day."""
    __tablename__ = "dt_duties"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    title: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text, default="")
    time: Mapped[str] = mapped_column(String(5), default="")     # by when, HH:MM (optional)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    user_name: Mapped[str] = mapped_column(String(200), default="")
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    done_by_name: Mapped[str] = mapped_column(String(200), default="")
    by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DtDay(Base):
    """Who is working at a location on a business day (the manager ticks them on the board)."""
    __tablename__ = "dt_days"
    __table_args__ = (UniqueConstraint("location_id", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    working: Mapped[list] = mapped_column(JSON, default=list)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CoSettings(Base):
    """Cash Out set-up for one location (SOP sections 3, 8, 9 and 16), chosen by a manager:
    data = {float, limit, owner_alert, second_person, approve_hours, tills, drivers,
    count_items: [{name, expected}], duties: {weekday: {shift_changeover|end_of_day: user_id}}}."""
    __tablename__ = "co_settings"
    location_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ----------------------------------------------------------------------------- Website enquiries

class Enquiry(Base):
    """A "Book a demo" request sent from the public website. Only the master admin sees them."""
    __tablename__ = "enquiries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    name: Mapped[str] = mapped_column(String(120))
    business: Mapped[str] = mapped_column(String(160), default="")
    email: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(40), default="")
    industry: Mapped[str] = mapped_column(String(120), default="")
    locations: Mapped[str] = mapped_column(String(20), default="")
    plan: Mapped[str] = mapped_column(String(40), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="new")
    # A one-way code of the sender's internet address, only to stop floods of requests.
    sender: Mapped[str] = mapped_column(String(64), default="", index=True)
    # The email alert: sent, failed or not set up (the email settings are not in Vercel yet).
    alert: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)


# ----------------------------------------------------------------------------- Corporate Panel
class CoTemplate(Base):
    """The brand's corporate inspection checklist (one per brand): sections, points, weights,
    required and critical flags, the scoring method and the critical-fail rule."""
    __tablename__ = "co_templates"
    brand_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(200), default="")


class CoInspection(Base):
    """A scored corporate inspection of one location. tpl: the checklist as it was used;
    answers: {point id: {r: yes|no|na, n: comment, ph: [file ids]}}; sc: {section id: comment}."""
    __tablename__ = "co_inspections"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    location_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="Surprise")
    inspector: Mapped[str] = mapped_column(String(200), default="")
    manager_on_duty: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    tpl: Mapped[dict] = mapped_column(JSON, default=dict)
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    sc: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    reinspect: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)  # draft | submitted
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sections: Mapped[list] = mapped_column(JSON, default=list)  # [{name, pct}]
    fails: Mapped[int] = mapped_column(Integer, default=0)
    critical: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CoFile(Base):
    """An inspection photo, or a document in the Agreements and manuals library."""
    __tablename__ = "co_files"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="photo")  # photo | doc
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class CoOpening(Base):
    """A new location being opened: its details, targets, the opening checklist (tasks, each
    with its vendor contact) and other contacts."""
    __tablename__ = "co_openings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(20), default="planning")
    target: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)   # town, province, address, franchisee, landlord...
    targets: Mapped[dict] = mapped_column(JSON, default=dict)   # dates and numbers to reach
    tasks: Mapped[list] = mapped_column(JSON, default=list)
    contacts: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CoDoc(Base):
    """A franchise agreement, manual or other corporate document, with its renewal date."""
    __tablename__ = "co_docs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40), default="other")
    location_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    version: Mapped[str] = mapped_column(String(40), default="")
    effective: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    renewal: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    file_id: Mapped[str] = mapped_column(String(36))
    previous_file_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CoAccessLog(Base):
    """Every change to a Corporate team member's access: who, whose, what, when (kept)."""
    __tablename__ = "co_access_log"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    brand_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    by_name: Mapped[str] = mapped_column(String(200), default="")
    change: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
