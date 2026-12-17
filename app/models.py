"""Database tables."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (JSON, Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def uid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# "admin" runs the platform (every brand). The others belong to one brand and work at the
# locations they are given.
ROLES = {"admin": "Admin", "owner": "Owner", "manager": "Manager", "supervisor": "Supervisor",
         "staff": "Staff"}
BRAND_ROLES = ("owner", "manager", "supervisor", "staff")


class Brand(Base):
    """A restaurant brand on the platform, e.g. Between the Buns. Its people see its name,
    logo and colour after they sign in."""
    __tablename__ = "brands"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    colour: Mapped[str] = mapped_column(String(7), default="#e8a317")
    logo: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    logo_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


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
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Two-step sign-in for the Login Vault (an authenticator app). Secrets are encrypted.
    totp_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_pending: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    totp_on_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    totp_last_step: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vault_fails: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vault_locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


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
    vault_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # vault open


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


class Setting(Base):
    """Small system values, e.g. the check that the vault key has not changed."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


# ----------------------------------------------------------------------------- Login Vault

class VaultEntry(Base):
    """One login, code or account of a location. The password and any authenticator key are
    encrypted by the app (app/vault.py) and are only ever sent to a screen through Reveal/Copy."""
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
    """An old password (or authenticator key), kept hidden so it can be checked later."""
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
    """An alert in the vault. audience "owner": the location's owners; "managers": its
    managers and owners. key stops the same reminder being made twice."""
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
