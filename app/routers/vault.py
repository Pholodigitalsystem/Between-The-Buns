"""Login Vault (Phase 1 Task Management, module 10), following SOP - Login Vault Module.

Who is who here: the location's Owner(s), Managers, Staff (supervisors count as staff), and
Corporate (the platform admins), who see only what an owner shares with Corporate.
Everything except service contacts and devices needs the vault to be open: two-step sign-in
with an authenticator app, which stays open for UNLOCK_MINUTES after the last use.
"""
import base64
import binascii
import csv
import io
from datetime import date, timedelta
from typing import Annotated, Literal

import segno
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import PLATFORM_NAME
from ..db import get_db
from ..deps import current_admin, current_user, is_admin
from ..models import (AuditLog, AuthSession, Brand, Location, Photo, ServiceContact, User,
                      VaultAlert, VaultDevice, VaultEntry, VaultHistory, VaultLeaver,
                      VaultLeaverItem, VaultSettings, utcnow)
from ..security import token_hash
from ..vault import (CATEGORIES, CLIPBOARD_SECONDS, DEVICE_KINDS, LEVELS, LOCK_MINUTES, PROBLEMS,
                     RANK, STARTER, UNLOCK_MINUTES, alert, clean_totp_secret,
                     close_finished_leavers, failed_code, is_emergency_person, key_problem,
                     mark_changed, new_totp_secret, otpauth_uri, people_at, refresh_due,
                     reminder_due, role_at, role_of, seal, secret_aad, sees, settings_for,
                     start_leaver, totp_check, totp_now, unseal, vault_location_ids)

router = APIRouter(prefix="/api/vault", tags=["login vault"])

MAX_PHOTO_BYTES = 600_000
SECRET_FIELDS = {"secret", "otp_secret"}
TRACKED = ["category", "name", "level", "username", "site", "link", "account_email",
           "account_phone", "verification_contact", "verification_holder", "support_contact",
           "account_number", "account_holder", "otp_note", "notes", "remind_months", "renews_on"]


# ----------------------------------------------------------------------------- sign-in checks

def _who(authorization: str | None, db: Session) -> tuple[User, AuthSession]:
    user = current_user(authorization, db)
    return user, db.get(AuthSession, token_hash(authorization[7:].strip()))


def _need_key(db: Session) -> None:
    problem = key_problem(db)
    if problem:
        raise HTTPException(503, problem)


def vault_open(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    """Signed in, two-step set up, and the vault opened with a code recently."""
    user, sess = _who(authorization, db)
    _need_key(db)
    now = utcnow()
    if not user.totp_on_at:
        raise HTTPException(423, "Set up two-step sign-in to open the vault")
    if not sess.vault_until or sess.vault_until < now:
        raise HTTPException(423, "The vault is locked. Enter the code from your authenticator app.")
    sess.vault_until = min(now + timedelta(minutes=UNLOCK_MINUTES), sess.expires_at)
    db.commit()
    return user


def _check_code(db: Session, user: User, code: str, pending: bool = False) -> None:
    now = utcnow()
    if user.vault_locked_until and user.vault_locked_until > now:
        mins = int((user.vault_locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(429, f"Too many wrong codes. Try again in {mins} minute(s).")
    if pending:
        seed = unseal(user.totp_pending, f"user:{user.id}:pending")
        step = totp_check(seed, code, None)
    else:
        seed = unseal(user.totp_secret, f"user:{user.id}:totp")
        step = totp_check(seed, code, user.totp_last_step)
    if step is None:
        raise HTTPException(403, failed_code(db, user))
    user.totp_last_step, user.vault_fails = step, 0


def _role(db: Session, user: User, location_id: str) -> str:
    role = role_at(db, user, location_id)
    if not role:
        raise HTTPException(404, "Location not found, or the Login Vault is not turned on there")
    return role


def _need(role: str, allowed: tuple, what: str) -> None:
    if role not in allowed:
        raise HTTPException(403, what)


def _entry(db: Session, user: User, entry_id: str) -> tuple[VaultEntry, str]:
    e = db.get(VaultEntry, entry_id)
    role = role_at(db, user, e.location_id) if e else None
    if not e or not role or not sees(e, user, role):
        raise HTTPException(404, "Login not found")
    return e, role


def _loc_name(db: Session, location_id: str) -> str:
    loc = db.get(Location, location_id)
    return loc.name if loc else ""


# ----------------------------------------------------------------------------- status, two-step

@router.get("/status")
def status(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user, sess = _who(authorization, db)
    problem = key_problem(db)
    now = utcnow()
    ids = vault_location_ids(db, user)
    rows = db.execute(select(Location, Brand.name).join(Brand, Brand.id == Location.brand_id)
                      .where(Location.id.in_(ids)).order_by(Brand.name, Location.city,
                                                            Location.name)).all() if ids else []
    locked = user.vault_locked_until if user.vault_locked_until and \
        user.vault_locked_until > now else None
    return {"key_ready": not problem, "problem": problem, "two_step_on": bool(user.totp_on_at),
            "open": bool(sess.vault_until and sess.vault_until > now and user.totp_on_at),
            "locked_minutes": int((locked - now).total_seconds() // 60) + 1 if locked else 0,
            "unlock_minutes": UNLOCK_MINUTES, "clipboard_seconds": CLIPBOARD_SECONDS,
            "is_admin": is_admin(user),
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "brand_name": bn,
                           "brand_id": l.brand_id, "role": role_at(db, user, l.id)}
                          for l, bn in rows]}


@router.post("/two-step/start")
def two_step_start(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user, _ = _who(authorization, db)
    _need_key(db)
    if user.totp_on_at:
        raise HTTPException(409, "Two-step sign-in is already set up. If you lost your phone, "
                                 "ask an admin to reset it.")
    secret = new_totp_secret()
    user.totp_pending = seal(secret, f"user:{user.id}:pending")
    db.commit()
    uri = otpauth_uri(secret, user.email, PLATFORM_NAME)
    resp = {"key": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "uri": uri,
            "qr": segno.make(uri, error="m").svg_inline(scale=5, border=2)}
    return resp


class CodeIn(BaseModel):
    code: str = Field("", max_length=20)


@router.post("/two-step/confirm")
def two_step_confirm(body: CodeIn, authorization: str | None = Header(None),
                     db: Session = Depends(get_db)):
    user, sess = _who(authorization, db)
    _need_key(db)
    if user.totp_on_at:
        raise HTTPException(409, "Two-step sign-in is already set up")
    if not user.totp_pending:
        raise HTTPException(409, "Start the set-up first")
    _check_code(db, user, body.code, pending=True)
    seed = unseal(user.totp_pending, f"user:{user.id}:pending")
    user.totp_secret = seal(seed, f"user:{user.id}:totp")
    user.totp_pending, user.totp_on_at = None, utcnow()
    sess.vault_until = min(utcnow() + timedelta(minutes=UNLOCK_MINUTES), sess.expires_at)
    audit(db, user, "two_step_on", "vault", user.id, f"{user.name} set up two-step sign-in")
    db.commit()
    return {"ok": True}


@router.post("/unlock")
def unlock(body: CodeIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user, sess = _who(authorization, db)
    _need_key(db)
    if not user.totp_on_at:
        raise HTTPException(423, "Set up two-step sign-in first")
    _check_code(db, user, body.code)
    sess.vault_until = min(utcnow() + timedelta(minutes=UNLOCK_MINUTES), sess.expires_at)
    audit(db, user, "vault_open", "vault", user.id, f"{user.name} opened the Login Vault")
    db.commit()
    return {"ok": True}


@router.post("/lock")
def lock(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    _, sess = _who(authorization, db)
    sess.vault_until = None
    db.commit()
    return {"ok": True}


@router.post("/reset-two-step/{user_id}")
def reset_two_step(user_id: str, admin: User = Depends(current_admin),
                   db: Session = Depends(get_db)):
    """For a lost phone. They set it up again the next time they open the vault."""
    p = db.get(User, user_id)
    if not p:
        raise HTTPException(404, "Person not found")
    if p.id == admin.id:
        raise HTTPException(403, "Ask another admin to reset your own two-step sign-in")
    p.totp_secret = p.totp_pending = p.totp_on_at = p.totp_last_step = None
    p.vault_fails, p.vault_locked_until = 0, None
    db.execute(update(AuthSession).where(AuthSession.admin_id == p.id).values(vault_until=None))
    for loc_id in vault_location_ids(db, p):
        alert(db, loc_id, "owner", "two_step_reset",
              f"{admin.name} reset the two-step sign-in of {p.name}")
    audit(db, admin, "two_step_reset", "vault", p.id, f"Reset the two-step sign-in of {p.name}")
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- entries

def _names(db: Session, location_id: str) -> dict[str, str]:
    return {p.id: p.name for p in people_at(db, location_id)}


def entry_out(e: VaultEntry, user: User, role: str, names: dict[str, str]) -> dict:
    d = {"id": e.id, "location_id": e.location_id, "category": e.category, "name": e.name,
         "level": e.level, "level_name": LEVELS.get(e.level, e.level), "username": e.username,
         "site": e.site, "link": e.link, "account_email": e.account_email,
         "account_phone": e.account_phone, "verification_contact": e.verification_contact,
         "verification_holder": e.verification_holder, "support_contact": e.support_contact,
         "account_number": e.account_number, "account_holder": e.account_holder,
         "otp_note": e.otp_note, "notes": e.notes, "has_password": bool(e.secret),
         "has_otp": bool(e.otp_secret), "has_photo": bool(e.photo_id), "photo_id": e.photo_id,
         "remind_months": e.remind_months, "reminder_due": reminder_due(e),
         "renews_on": e.renews_on, "password_changed_at": e.password_changed_at,
         "active": e.active, "created_at": e.created_at, "created_by_name": e.created_by_name,
         "updated_at": e.updated_at, "updated_by_name": e.updated_by_name,
         "needs_code": e.level == "owner" or e.confirm_each_time, "emergency": False,
         "can_edit": role in ("owner", "manager") and (role == "owner" or e.level != "owner"),
         "can_assign": e.level == "staff" and (role == "owner" or (
             role == "manager" and e.managers_can_assign))}
    if role in ("owner", "manager"):
        d["staff"] = [{"id": i, "name": names.get(i, "(no longer here)")} for i in e.staff_ids or []]
    if role == "owner":
        d.update(managers_on=e.managers_on, manager_ids=list(e.manager_ids or []),
                 managers_can_assign=e.managers_can_assign,
                 shared_with_corporate=e.shared_with_corporate,
                 confirm_each_time=e.confirm_each_time)
    return d


def _emergency_out(e: VaultEntry) -> dict:
    return {"id": e.id, "location_id": e.location_id, "category": e.category, "name": e.name,
            "level": e.level, "level_name": LEVELS["owner"], "has_password": bool(e.secret),
            "has_otp": bool(e.otp_secret), "needs_code": True, "emergency": True,
            "active": True, "can_edit": False, "can_assign": False}


class EntryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    category: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    level: Literal["owner", "manager", "staff"] = "manager"
    username: str = Field("", max_length=300)
    password: str = Field("", max_length=500)   # "" when editing: keep the saved one
    site: str = Field("", max_length=200)
    link: str = Field("", max_length=500)
    account_email: str = Field("", max_length=200)
    account_phone: str = Field("", max_length=40)
    verification_contact: str = Field("", max_length=200)
    verification_holder: str = Field("", max_length=200)
    support_contact: str = Field("", max_length=300)
    account_number: str = Field("", max_length=100)
    account_holder: str = Field("", max_length=200)
    otp_note: str = Field("", max_length=2000)
    otp_secret: str = Field("", max_length=500)  # owner only; "" keeps the saved one
    remove_otp: bool = False
    notes: str = Field("", max_length=5000)
    photo_id: str | None = None
    remind_months: Annotated[int, Field(ge=1, le=36)] | None = None
    renews_on: date | None = None
    staff_ids: list[str] | None = None
    confirm_each_time: bool | None = None

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        if not v:
            return v
        if " " in v:
            raise ValueError("The link cannot have spaces")
        if "://" not in v:
            v = "https://" + v
        if not v.lower().startswith(("https://", "http://")):
            raise ValueError("The link must be a web address starting with https://")
        return v

    @field_validator("category", "name")
    @classmethod
    def _one_line(cls, v: str) -> str:
        return " ".join(v.split())


def _snapshot(e: VaultEntry) -> dict:
    return {k: getattr(e, k) for k in TRACKED}


def _diff(old: dict, new: dict) -> tuple[dict, dict]:
    keys = [k for k in new if new[k] != old.get(k)]
    return {k: old.get(k) for k in keys}, {k: new[k] for k in keys}


def _check_photo(db: Session, photo_id: str | None, location_id: str) -> str | None:
    if not photo_id:
        return None
    p = db.get(Photo, photo_id)
    if not p or p.location_id != location_id or p.purpose != "vault":
        raise HTTPException(422, "The photo was not found; add it again")
    return p.id


def _set_staff(db: Session, user: User, role: str, e: VaultEntry, ids: list[str]) -> None:
    ids = list(dict.fromkeys(ids))
    old = list(e.staff_ids or [])
    if ids == old:
        return
    if role not in ("owner", "manager"):
        raise HTTPException(403, "Only a manager or owner can assign staff")
    if ids and e.level != "staff":
        raise HTTPException(422, "Staff can only be given logins with the access level "
                                 "Assigned staff")
    if role == "manager" and not e.managers_can_assign:
        raise HTTPException(403, "The owner does not let managers assign staff to this login")
    people = {p.id: p for p in people_at(db, e.location_id)}
    if any(i not in old and (i not in people or role_of(people[i]) != "staff") for i in ids):
        raise HTTPException(422, "Choose staff who work at this location")
    names = {i: p.name for i, p in people.items()}
    added = [names.get(i, "?") for i in ids if i not in old]
    removed = [names.get(i, "(no longer here)") for i in old if i not in ids]
    e.staff_ids = ids
    parts = ([f"given to {', '.join(added)}"] if added else []) + \
        ([f"taken from {', '.join(removed)}"] if removed else [])
    msg = f"{e.name} ({_loc_name(db, e.location_id)}): {'; '.join(parts)} by {user.name}"
    alert(db, e.location_id, "managers", "staff_access", msg, e.id)
    audit(db, user, "assign", "vault_entry", e.id, "Staff access: " + msg,
          old={"staff": removed}, new={"staff": added}, location_id=e.location_id)


def _password_changed(db: Session, user: User, e: VaultEntry, what: str) -> None:
    who = "owner" if e.level == "owner" else "managers"
    alert(db, e.location_id, who, "password_changed",
          f"The {what} of {e.name} ({_loc_name(db, e.location_id)}) was changed by {user.name}",
          e.id)


@router.post("/entries")
def create_entry(body: EntryIn, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can add logins")
    if role != "owner" and body.otp_secret:
        raise HTTPException(403, "Only the owner can store an authenticator key")
    otp = clean_totp_secret(body.otp_secret) if body.otp_secret else ""
    if body.otp_secret and not otp:
        raise HTTPException(422, "That authenticator key is not valid")
    now = utcnow()
    e = VaultEntry(location_id=body.location_id, category=body.category, name=body.name,
                   level=body.level, username=body.username, site=body.site, link=body.link,
                   account_email=body.account_email, account_phone=body.account_phone,
                   verification_contact=body.verification_contact,
                   verification_holder=body.verification_holder,
                   support_contact=body.support_contact, account_number=body.account_number,
                   account_holder=body.account_holder, otp_note=body.otp_note, notes=body.notes,
                   photo_id=_check_photo(db, body.photo_id, body.location_id),
                   remind_months=body.remind_months,
                   renews_on=body.renews_on.isoformat() if body.renews_on else None,
                   managers_on=True, manager_ids=[], staff_ids=[], managers_can_assign=True,
                   shared_with_corporate=False,
                   confirm_each_time=bool(body.confirm_each_time) if role == "owner" else False,
                   created_at=now, created_by_name=user.name, updated_at=now,
                   updated_by_name=user.name)
    db.add(e)
    db.flush()
    if body.password:
        e.secret, e.password_changed_at = seal(body.password, secret_aad(e.id, "password")), now
    if otp:
        e.otp_secret = seal(otp, secret_aad(e.id, "otp"))
    audit(db, user, "create", "vault_entry", e.id,
          f"Added login {e.name} ({LEVELS[e.level]}) at {_loc_name(db, e.location_id)}"
          f"{'' if e.secret else ', no password yet'}", new=_snapshot(e), location_id=e.location_id)
    if body.staff_ids:
        _set_staff(db, user, role, e, body.staff_ids)
    db.commit()
    return entry_out(e, user, role, _names(db, e.location_id))


@router.put("/entries/{entry_id}")
def update_entry(entry_id: str, body: EntryIn, user: User = Depends(vault_open),
                 db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can change logins")
    if role == "manager" and e.level == "owner":
        raise HTTPException(403, "Only the owner can change this login")
    if not e.active:
        raise HTTPException(409, "This login is turned off. Turn it back on first.")
    if body.location_id != e.location_id:
        raise HTTPException(422, "A login cannot be moved to another location")
    if role == "manager" and RANK[body.level] < RANK[e.level]:
        raise HTTPException(403, "A manager cannot lower a login's access level")
    if role != "owner" and (body.otp_secret or body.remove_otp):
        raise HTTPException(403, "Only the owner can store or remove an authenticator key")
    otp = clean_totp_secret(body.otp_secret) if body.otp_secret else ""
    if body.otp_secret and not otp:
        raise HTTPException(422, "That authenticator key is not valid")
    now = utcnow()
    old = _snapshot(e)
    for k in ("category", "name", "level", "username", "site", "link", "account_email",
              "account_phone", "verification_contact", "verification_holder", "support_contact",
              "account_number", "account_holder", "otp_note", "notes", "remind_months"):
        setattr(e, k, getattr(body, k))
    e.renews_on = body.renews_on.isoformat() if body.renews_on else None
    e.photo_id = _check_photo(db, body.photo_id, e.location_id) if body.photo_id else None
    if role == "owner" and body.confirm_each_time is not None:
        e.confirm_each_time = body.confirm_each_time
    if e.level != "staff" and e.staff_ids:  # staff only see "Assigned staff" logins
        names = _names(db, e.location_id)
        alert(db, e.location_id, "managers", "staff_access",
              f"{e.name} ({_loc_name(db, e.location_id)}) is now {LEVELS[e.level]}: taken from "
              f"{', '.join(names.get(i, '?') for i in e.staff_ids)} by {user.name}", e.id)
        e.staff_ids = []
    changed = []
    if body.password:
        if e.secret:
            db.add(VaultHistory(entry_id=e.id, field="password", secret=e.secret,
                                replaced_at=now, replaced_by_name=user.name))
        e.secret, e.password_changed_at = seal(body.password, secret_aad(e.id, "password")), now
        changed.append("password")
    if otp or body.remove_otp:
        if e.otp_secret:
            db.add(VaultHistory(entry_id=e.id, field="otp", secret=e.otp_secret,
                                replaced_at=now, replaced_by_name=user.name))
        e.otp_secret = seal(otp, secret_aad(e.id, "otp")) if otp else None
        changed.append("authenticator key")
    e.updated_at, e.updated_by_name = now, user.name
    before, after = _diff(old, _snapshot(e))
    for c in changed:
        before[c], after[c] = "(hidden)", "(changed)"
    if before or after:
        audit(db, user, "update", "vault_entry", e.id,
              f"Changed login {e.name} at {_loc_name(db, e.location_id)}", old=before, new=after,
              location_id=e.location_id)
    if body.staff_ids is not None and e.level == "staff":
        _set_staff(db, user, role, e, body.staff_ids)
    for c in changed:
        _password_changed(db, user, e, c)
    if "password" in changed:
        mark_changed(db, e, user)
    db.commit()
    return entry_out(e, user, role, _names(db, e.location_id))


class StaffIn(BaseModel):
    staff_ids: list[str]


@router.put("/entries/{entry_id}/staff")
def assign_staff(entry_id: str, body: StaffIn, user: User = Depends(vault_open),
                 db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    _set_staff(db, user, role, e, body.staff_ids)
    db.commit()
    return entry_out(e, user, role, _names(db, e.location_id))


class AccessIn(BaseModel):
    level: Literal["owner", "manager", "staff"] | None = None
    managers_on: bool | None = None
    manager_ids: list[str] | None = None
    managers_can_assign: bool | None = None
    shared_with_corporate: bool | None = None
    confirm_each_time: bool | None = None
    staff_ids: list[str] | None = None


def _apply_access(db: Session, user: User, e: VaultEntry, body: AccessIn,
                  managers: set[str]) -> dict:
    changes = {}
    if body.manager_ids is not None:
        ids = list(dict.fromkeys(body.manager_ids))
        if any(i not in managers for i in ids):
            raise HTTPException(422, "Choose managers who work at this location")
        if ids != list(e.manager_ids or []):
            changes["named managers"] = len(ids) or "all"
            e.manager_ids = ids
    for k in ("level", "managers_on", "managers_can_assign", "shared_with_corporate",
              "confirm_each_time"):
        v = getattr(body, k)
        if v is not None and v != getattr(e, k):
            changes[k.replace("_", " ")] = v
            setattr(e, k, v)
    if e.level != "staff" and e.staff_ids:
        changes["staff"] = "removed (not an Assigned staff login)"
        e.staff_ids = []
    return changes


@router.put("/entries/{entry_id}/access")
def set_access(entry_id: str, body: AccessIn, user: User = Depends(vault_open),
               db: Session = Depends(get_db)):
    """Owner Access Control (SOP section 5): who sees this login. Applies at once."""
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner",), "Only the owner sets who can see a login")
    managers = {p.id for p in people_at(db, e.location_id) if role_of(p) == "manager"}
    changes = _apply_access(db, user, e, body, managers)
    if changes:
        audit(db, user, "access", "vault_entry", e.id,
              f"Access changed for {e.name} at {_loc_name(db, e.location_id)}",
              new={k: str(v) for k, v in changes.items()}, location_id=e.location_id)
    if body.staff_ids is not None:
        _set_staff(db, user, role, e, body.staff_ids)
    db.commit()
    return entry_out(e, user, role, _names(db, e.location_id))


class CategoryAccessIn(BaseModel):
    location_id: str
    category: str
    managers_on: bool | None = None
    managers_can_assign: bool | None = None
    shared_with_corporate: bool | None = None
    confirm_each_time: bool | None = None


@router.post("/access/category")
def set_category_access(body: CategoryAccessIn, user: User = Depends(vault_open),
                        db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _need(role, ("owner",), "Only the owner sets who can see logins")
    rows = list(db.scalars(select(VaultEntry).where(VaultEntry.location_id == body.location_id,
                                                    VaultEntry.category == body.category)))
    access = AccessIn(managers_on=body.managers_on, managers_can_assign=body.managers_can_assign,
                      shared_with_corporate=body.shared_with_corporate,
                      confirm_each_time=body.confirm_each_time)
    n = sum(1 for e in rows if _apply_access(db, user, e, access, set()))
    settings = {k: v for k, v in access.model_dump().items() if v is not None}
    audit(db, user, "access", "vault_category", body.category,
          f"Access changed for all {body.category} logins at "
          f"{_loc_name(db, body.location_id)} ({n} changed)",
          new={k.replace("_", " "): str(v) for k, v in settings.items()},
          location_id=body.location_id)
    db.commit()
    return {"changed": n}


@router.post("/entries/{entry_id}/deactivate")
def deactivate(entry_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can turn logins off")
    if role == "manager" and e.level == "owner":
        raise HTTPException(403, "Only the owner can change this login")
    e.active, e.updated_at, e.updated_by_name = False, utcnow(), user.name
    audit(db, user, "deactivate", "vault_entry", e.id,
          f"Turned off login {e.name} at {_loc_name(db, e.location_id)}", location_id=e.location_id)
    db.commit()
    return {"ok": True}


@router.post("/entries/{entry_id}/activate")
def activate(entry_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can turn logins on")
    e.active, e.updated_at, e.updated_by_name = True, utcnow(), user.name
    audit(db, user, "activate", "vault_entry", e.id,
          f"Turned on login {e.name} at {_loc_name(db, e.location_id)}", location_id=e.location_id)
    db.commit()
    return {"ok": True}


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: str, confirm: str = "", user: User = Depends(vault_open),
                 db: Session = Depends(get_db)):
    """Owner only, typing the login's name to confirm. The activity log keeps the record."""
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner",), "Only the owner can delete a login for good")
    if " ".join(confirm.split()).lower() != e.name.lower():
        raise HTTPException(422, f'Type the name "{e.name}" to confirm')
    loc = e.location_id
    for d in db.scalars(select(VaultDevice).where(VaultDevice.location_id == loc)):
        if e.id in (d.entry_ids or []):
            d.entry_ids = [i for i in d.entry_ids if i != e.id]
    db.execute(delete(VaultHistory).where(VaultHistory.entry_id == e.id))
    if e.photo_id:
        db.execute(delete(Photo).where(Photo.id == e.photo_id, Photo.purpose == "vault"))
    audit(db, user, "delete", "vault_entry", e.id,
          f"Deleted login {e.name} at {_loc_name(db, loc)} for good", old=_snapshot(e),
          location_id=loc)
    db.delete(e)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- reveal and copy

class SecretIn(BaseModel):
    action: Literal["reveal", "copy"] = "reveal"
    field: Literal["password", "otp"] = "password"
    history_id: int | None = None
    code: str = Field("", max_length=20)
    reason: str = Field("", max_length=300)


@router.post("/entries/{entry_id}/secret")
def get_secret(entry_id: str, body: SecretIn, response: Response,
               user: User = Depends(vault_open), db: Session = Depends(get_db)):
    """The only way a password leaves the vault: to the person's own screen, logged."""
    e = db.get(VaultEntry, entry_id)
    role = role_at(db, user, e.location_id) if e else None
    if not e or not role:
        raise HTTPException(404, "Login not found")
    emergency = False
    if not sees(e, user, role):
        if e.level == "owner" and e.active and role != "owner" and \
                is_emergency_person(db, user, e.location_id):
            emergency = True
        else:
            raise HTTPException(404, "Login not found")
    if not e.active:
        raise HTTPException(409, "This login is turned off")
    reason = " ".join(body.reason.split())
    if emergency and len(reason) < 5:
        raise HTTPException(422, "Emergency access: say why you need this login")
    if body.history_id is not None and (role not in ("owner", "manager") or emergency):
        raise HTTPException(403, "Only a manager or owner can see old passwords")
    if e.level == "owner" or e.confirm_each_time or emergency:
        if not body.code:
            raise HTTPException(428, "Enter the code from your authenticator app")
        _check_code(db, user, body.code)
    seconds = None
    if body.history_id is not None:
        h = db.get(VaultHistory, body.history_id)
        if not h or h.entry_id != e.id:
            raise HTTPException(404, "Old password not found")
        value = unseal(h.secret, secret_aad(e.id, h.field))
        what = f"an old {'password' if h.field == 'password' else 'authenticator key'}"
    elif body.field == "password":
        if not e.secret:
            raise HTTPException(404, "No password is saved for this login")
        value, what = unseal(e.secret, secret_aad(e.id, "password")), "the password"
    else:
        if not e.otp_secret:
            raise HTTPException(404, "No authenticator key is saved for this login")
        value, seconds = totp_now(unseal(e.otp_secret, secret_aad(e.id, "otp")))
        what = "a sign-in code"
    loc = _loc_name(db, e.location_id)
    verb = "Revealed" if body.action == "reveal" else "Copied"
    note = f" with EMERGENCY ACCESS: {reason}" if emergency else ""
    audit(db, user, body.action, "vault_entry", e.id, f"{verb} {what} of {e.name} ({loc}){note}",
          location_id=e.location_id)
    if emergency:
        alert(db, e.location_id, "owner", "emergency",
              f"Emergency access: {user.name} opened {e.name} ({loc}). Reason: {reason}", e.id)
    elif e.level == "owner" and role != "owner":
        alert(db, e.location_id, "owner", "owner_reveal",
              f"{user.name} ({'Corporate' if role == 'corporate' else role}) "
              f"{verb.lower()} {what} of {e.name} ({loc})", e.id)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"value": value, "seconds": seconds, "clear_after": CLIPBOARD_SECONDS}


@router.get("/entries/{entry_id}/history")
def history(entry_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can see the history")
    rows = db.scalars(select(VaultHistory).where(VaultHistory.entry_id == e.id)
                      .order_by(VaultHistory.replaced_at.desc()))
    return [{"id": h.id, "field": h.field, "replaced_at": h.replaced_at,
             "replaced_by_name": h.replaced_by_name} for h in rows]


# ----------------------------------------------------------------------------- overview

@router.get("/overview")
def overview(location_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    if role in ("owner", "manager"):
        refresh_due(db, location_id)
        db.commit()
    names = _names(db, location_id)
    rows = list(db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id)
                           .order_by(VaultEntry.category, VaultEntry.name)))
    emergency = role not in ("owner",) and is_emergency_person(db, user, location_id)
    entries = [entry_out(e, user, role, names) for e in rows if sees(e, user, role)]
    if emergency:
        entries += [_emergency_out(e) for e in rows
                    if e.level == "owner" and e.active and not sees(e, user, role)]
    s = settings_for(db, location_id)
    db.commit()
    people = [{"id": p.id, "name": p.name, "role": role_of(p), "role_name": p.role}
              for p in people_at(db, location_id)] if role in ("owner", "manager") else []
    cats = list(dict.fromkeys(CATEGORIES + sorted({e.category for e in rows})))
    return {"role": role, "emergency": emergency, "entries": entries, "people": people,
            "categories": cats, "levels": LEVELS,
            "settings": {"emergency_user_id": s.emergency_user_id,
                         "staff_see_contacts": s.staff_see_contacts,
                         "leaver_hours": s.leaver_hours} if role == "owner" else
            {"staff_see_contacts": s.staff_see_contacts},
            "alerts_unread": _unread(db, user, role, location_id),
            "open_leavers": db.scalar(select(func.count(VaultLeaver.id)).where(
                VaultLeaver.location_id == location_id, VaultLeaver.done_at.is_(None)))
            if role in ("owner", "manager") else 0}


@router.post("/starter")
def starter(body: dict, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    """Franchise onboarding: the blank set of logins, without passwords."""
    location_id = str(body.get("location_id", ""))
    role = _role(db, user, location_id)
    _need(role, ("owner", "manager", "corporate"), "Only a manager, owner or Corporate can do this")
    have = {n.lower() for n in db.scalars(select(VaultEntry.name)
                                          .where(VaultEntry.location_id == location_id))}
    now, added = utcnow(), 0
    for cat, name, level in STARTER:
        if name.lower() in have:
            continue
        db.add(VaultEntry(location_id=location_id, category=cat, name=name, level=level,
                          managers_on=True, manager_ids=[], staff_ids=[],
                          managers_can_assign=True, shared_with_corporate=False,
                          confirm_each_time=False, created_at=now, created_by_name=user.name,
                          updated_at=now, updated_by_name=user.name))
        added += 1
    if added:
        audit(db, user, "starter", "vault", location_id,
              f"Added {added} blank logins (the starter set) at {_loc_name(db, location_id)}",
              location_id=location_id)
    db.commit()
    return {"added": added}


def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/export.csv")
def export_csv(location_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    """The list of logins WITHOUT passwords or authenticator keys (SOP section 13)."""
    role = _role(db, user, location_id)
    _need(role, ("owner", "manager", "corporate"), "Only a manager, owner or Corporate can export")
    names = _names(db, location_id)
    loc = db.get(Location, location_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Location", "Category", "Login", "Access level", "Assigned staff", "Username",
                "Website or app", "Link", "Account email", "Account phone",
                "Verification contact", "Who has it", "Support contact", "Account number",
                "Account holder", "Authenticator note", "Authenticator key saved", "Notes",
                "Password reminder (months)", "Renews on", "Last password change", "On",
                "Added by"])
    for e in db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id)
                        .order_by(VaultEntry.category, VaultEntry.name)):
        if not sees(e, user, role):
            continue
        w.writerow([_csv_cell(x) for x in (
            loc.name, e.category, e.name, LEVELS.get(e.level), ", ".join(
                names.get(i, "") for i in e.staff_ids or []), e.username, e.site, e.link,
            e.account_email, e.account_phone, e.verification_contact, e.verification_holder,
            e.support_contact, e.account_number, e.account_holder, e.otp_note,
            "Yes" if e.otp_secret else "No", e.notes, e.remind_months or "", e.renews_on or "",
            e.password_changed_at.date().isoformat() if e.password_changed_at else "",
            "Yes" if e.active else "No", e.created_by_name)])
    audit(db, user, "export", "vault", location_id,
          f"Exported the login list of {loc.name} (no passwords)", location_id=location_id)
    db.commit()
    slug = "".join(c if c.isalnum() else "-" for c in loc.name.lower()).strip("-")
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="vault-{slug}.csv"',
                             "Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- photos

class PhotoIn(BaseModel):
    location_id: str
    data_url: str = Field(max_length=900_000)


@router.post("/photos")
def add_photo(body: PhotoIn, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can add photos")
    try:
        head, b64 = body.data_url.split(",", 1)
        ctype = head.removeprefix("data:").split(";")[0]
        raw = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "That photo could not be read")
    if ctype not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(422, "Use a photo (JPEG, PNG or WebP)")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "The photo is too large")
    p = Photo(location_id=body.location_id, content_type=ctype, content=raw, created_by=user.id,
              purpose="vault")
    db.add(p)
    db.commit()
    return {"id": p.id}


@router.get("/entries/{entry_id}/photo")
def entry_photo(entry_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    e, _ = _entry(db, user, entry_id)
    p = db.get(Photo, e.photo_id) if e.photo_id else None
    if not p:
        raise HTTPException(404, "No photo")
    return Response(p.content, media_type=p.content_type, headers={"Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- alerts, activity

def _visible_alerts(db: Session, user: User, role: str, location_id: str):
    if role not in ("owner", "manager"):
        return []
    rows = db.scalars(select(VaultAlert).where(VaultAlert.location_id == location_id)
                      .order_by(VaultAlert.created_at.desc()).limit(300))
    out = []
    for a in rows:
        if a.audience == "owner" and role != "owner":
            continue
        if role == "manager" and a.entry_id:
            e = db.get(VaultEntry, a.entry_id)
            if not e or not sees(e, user, role):
                continue
        out.append(a)
    return out


def _unread(db: Session, user: User, role: str, location_id: str) -> int:
    return sum(1 for a in _visible_alerts(db, user, role, location_id)
               if user.id not in (a.read_by or []))


@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    if role in ("owner", "manager"):
        refresh_due(db, location_id)
        db.commit()
    return [{"id": a.id, "kind": a.kind, "message": a.message, "entry_id": a.entry_id,
             "created_at": a.created_at, "read": user.id in (a.read_by or [])}
            for a in _visible_alerts(db, user, role, location_id)]


@router.post("/alerts/read")
def alerts_read(body: dict, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    location_id = str(body.get("location_id", ""))
    role = _role(db, user, location_id)
    for a in _visible_alerts(db, user, role, location_id):
        if user.id not in (a.read_by or []):
            a.read_by = list(a.read_by or []) + [user.id]
    db.commit()
    return {"ok": True}


@router.get("/activity")
def activity(location_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    """The vault's own log for the Owner. Nobody can change or delete it."""
    role = _role(db, user, location_id)
    _need(role, ("owner",), "Only the owner can see the vault's activity")
    rows = db.scalars(select(AuditLog).where(AuditLog.location_id == location_id,
                                             AuditLog.entity.like("vault%"))
                      .order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(500))
    return [{"at": r.at, "who": r.admin_name, "summary": r.summary, "old": r.old, "new": r.new}
            for r in rows]


# ----------------------------------------------------------------------------- owner settings

class SettingsIn(BaseModel):
    emergency_user_id: str | None = None
    staff_see_contacts: bool = False
    leaver_hours: Annotated[int, Field(ge=1, le=168)] = 24


@router.put("/settings/{location_id}")
def save_settings(location_id: str, body: SettingsIn, user: User = Depends(vault_open),
                  db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    _need(role, ("owner",), "Only the owner can change these settings")
    if body.emergency_user_id:
        p = next((p for p in people_at(db, location_id) if p.id == body.emergency_user_id), None)
        if not p or role_of(p) not in ("manager", "owner") or p.id == user.id:
            raise HTTPException(422, "Choose a manager or another owner of this location")
    s = settings_for(db, location_id)
    old = {"emergency": s.emergency_user_id, "staff_see_contacts": s.staff_see_contacts,
           "leaver_hours": s.leaver_hours}
    s.emergency_user_id = body.emergency_user_id or None
    s.staff_see_contacts, s.leaver_hours = body.staff_see_contacts, body.leaver_hours
    new = {"emergency": s.emergency_user_id, "staff_see_contacts": s.staff_see_contacts,
           "leaver_hours": s.leaver_hours}
    names = _names(db, location_id)
    if old != new:
        audit(db, user, "settings", "vault_settings", location_id,
              f"Vault settings changed at {_loc_name(db, location_id)}",
              old={**old, "emergency": names.get(old["emergency"], old["emergency"])},
              new={**new, "emergency": names.get(new["emergency"], new["emergency"])},
              location_id=location_id)
    db.commit()
    return new


# ----------------------------------------------------------------------------- service contacts

class ContactIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    scope: Literal["location", "brand"] = "location"
    problem: str = Field(min_length=1, max_length=60)
    company: str = Field(min_length=1, max_length=200)
    contact_name: str = Field("", max_length=200)
    phone: str = Field("", max_length=40)
    email: str = Field("", max_length=200)
    account_number: str = Field("", max_length=100)
    notes: str = Field("", max_length=2000)


def _contact_out(c: ServiceContact, overridden: bool = False) -> dict:
    return {"id": c.id, "scope": "location" if c.location_id else "brand", "problem": c.problem,
            "company": c.company, "contact_name": c.contact_name, "phone": c.phone,
            "email": c.email, "account_number": c.account_number, "notes": c.notes,
            "updated_at": c.updated_at, "updated_by_name": c.updated_by_name,
            "overridden": overridden}


def _contact_rights(role: str, scope: str) -> None:
    if scope == "brand" and role != "corporate":
        raise HTTPException(403, "Only Corporate (an admin) sets companies for every location")
    if scope == "location" and role != "owner":
        raise HTTPException(403, "Only the owner sets a company for this location")


@router.get("/contacts")
def contacts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who to call when something stops working. Not passwords: Managers and above see them,
    and staff too if the owner allows it."""
    role = _role(db, user, location_id)
    s = db.get(VaultSettings, location_id)
    if role == "staff" and not (s and s.staff_see_contacts):
        raise HTTPException(403, "Ask your manager for the service contacts")
    loc = db.get(Location, location_id)
    own = list(db.scalars(select(ServiceContact).where(ServiceContact.location_id == location_id,
                                                       ServiceContact.active.is_(True))))
    wide = list(db.scalars(select(ServiceContact).where(ServiceContact.brand_id == loc.brand_id,
                                                        ServiceContact.location_id.is_(None),
                                                        ServiceContact.active.is_(True))))
    mine = {c.problem.lower() for c in own}
    rows = [_contact_out(c) for c in own] + \
        [_contact_out(c, c.problem.lower() in mine) for c in wide]
    rows.sort(key=lambda c: (c["problem"].lower(), c["overridden"], c["company"].lower()))
    return {"contacts": rows, "problems": PROBLEMS, "role": role}


@router.post("/contacts")
def add_contact(body: ContactIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _contact_rights(role, body.scope)
    loc = db.get(Location, body.location_id)
    c = ServiceContact(brand_id=loc.brand_id,
                       location_id=loc.id if body.scope == "location" else None,
                       **body.model_dump(exclude={"location_id", "scope"}),
                       updated_by_name=user.name)
    db.add(c)
    db.flush()
    where = loc.name if body.scope == "location" else "every location of the brand"
    audit(db, user, "create", "vault_contact", c.id,
          f"Added {c.problem} company {c.company} for {where}", location_id=loc.id)
    db.commit()
    return _contact_out(c)


@router.put("/contacts/{contact_id}")
def edit_contact(contact_id: str, body: ContactIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    c = db.get(ServiceContact, contact_id)
    role = _role(db, user, body.location_id)
    loc = db.get(Location, body.location_id)
    if not c or c.brand_id != loc.brand_id or (c.location_id and c.location_id != loc.id):
        raise HTTPException(404, "Contact not found")
    _contact_rights(role, "location" if c.location_id else "brand")
    old = _contact_out(c)
    for k, v in body.model_dump(exclude={"location_id", "scope"}).items():
        setattr(c, k, v)
    c.updated_at, c.updated_by_name = utcnow(), user.name
    new = _contact_out(c)
    keys = [k for k in ("problem", "company", "contact_name", "phone", "email",
                        "account_number", "notes") if old[k] != new[k]]
    audit(db, user, "update", "vault_contact", c.id, f"Changed {c.problem} company {c.company}",
          old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    db.commit()
    return new


@router.post("/contacts/{contact_id}/remove")
def remove_contact(contact_id: str, body: dict, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    location_id = str(body.get("location_id", ""))
    c = db.get(ServiceContact, contact_id)
    role = _role(db, user, location_id)
    loc = db.get(Location, location_id)
    if not c or c.brand_id != loc.brand_id or (c.location_id and c.location_id != loc.id):
        raise HTTPException(404, "Contact not found")
    _contact_rights(role, "location" if c.location_id else "brand")
    c.active, c.updated_at, c.updated_by_name = False, utcnow(), user.name
    audit(db, user, "remove", "vault_contact", c.id, f"Removed {c.problem} company {c.company}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- devices

class DeviceIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    kind: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    model: str = Field("", max_length=200)
    serial: str = Field("", max_length=200)
    place: str = Field("", max_length=200)
    entry_ids: list[str] = []
    notes: str = Field("", max_length=2000)


def _device_out(d: VaultDevice, visible: dict[str, str]) -> dict:
    return {"id": d.id, "kind": d.kind, "name": d.name, "model": d.model, "serial": d.serial,
            "place": d.place, "notes": d.notes, "updated_at": d.updated_at,
            "updated_by_name": d.updated_by_name,
            "entries": [{"id": i, "name": visible[i]} for i in d.entry_ids or [] if i in visible]}


def _visible_entries(db: Session, user: User, role: str, location_id: str) -> dict[str, str]:
    return {e.id: e.name for e in db.scalars(select(VaultEntry).where(
        VaultEntry.location_id == location_id)) if sees(e, user, role)}


@router.get("/devices")
def devices(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can see the device list")
    visible = _visible_entries(db, user, role, location_id)
    rows = db.scalars(select(VaultDevice).where(VaultDevice.location_id == location_id,
                                                VaultDevice.active.is_(True))
                      .order_by(VaultDevice.kind, VaultDevice.name))
    return {"devices": [_device_out(d, visible) for d in rows], "kinds": DEVICE_KINDS}


def _save_device(db: Session, user: User, d: VaultDevice | None, body: DeviceIn) -> VaultDevice:
    role = _role(db, user, body.location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can change the device list")
    visible = _visible_entries(db, user, role, body.location_id)
    if any(i not in visible for i in body.entry_ids):
        raise HTTPException(422, "Choose logins of this location")
    hidden = [i for i in (d.entry_ids if d else []) or [] if i not in visible]  # keep owner's
    fields = body.model_dump(exclude={"location_id", "entry_ids"})
    if d is None:
        d = VaultDevice(location_id=body.location_id, **fields)
        db.add(d)
    else:
        for k, v in fields.items():
            setattr(d, k, v)
    d.entry_ids = list(dict.fromkeys(body.entry_ids + hidden))
    d.updated_at, d.updated_by_name = utcnow(), user.name
    db.flush()
    audit(db, user, "save", "vault_device", d.id, f"Saved device {d.kind}: {d.name}",
          location_id=body.location_id)
    db.commit()
    return d


@router.post("/devices")
def add_device(body: DeviceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = _save_device(db, user, None, body)
    return _device_out(d, _visible_entries(db, user, _role(db, user, body.location_id),
                                           body.location_id))


@router.put("/devices/{device_id}")
def edit_device(device_id: str, body: DeviceIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    d = db.get(VaultDevice, device_id)
    if not d or d.location_id != body.location_id:
        raise HTTPException(404, "Device not found")
    d = _save_device(db, user, d, body)
    return _device_out(d, _visible_entries(db, user, _role(db, user, body.location_id),
                                           body.location_id))


@router.post("/devices/{device_id}/remove")
def remove_device(device_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    d = db.get(VaultDevice, device_id)
    role = role_at(db, user, d.location_id) if d else None
    if not d or role not in ("owner", "manager"):
        raise HTTPException(404, "Device not found")
    d.active, d.updated_at, d.updated_by_name = False, utcnow(), user.name
    audit(db, user, "remove", "vault_device", d.id, f"Removed device {d.kind}: {d.name}",
          location_id=d.location_id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- someone leaves

def _leaver_out(db: Session, lv: VaultLeaver, user: User, role: str) -> dict:
    items = []
    for it in db.scalars(select(VaultLeaverItem).where(VaultLeaverItem.leaver_id == lv.id)
                         .order_by(VaultLeaverItem.entry_name)):
        e = db.get(VaultEntry, it.entry_id)
        if role != "owner" and (not e or not sees(e, user, role)):
            continue
        items.append({"id": it.id, "entry_id": it.entry_id, "entry_name": it.entry_name,
                      "check_verification": it.check_verification, "status": it.status,
                      "note": it.note, "done_at": it.done_at, "done_by_name": it.done_by_name,
                      "entry_exists": bool(e and e.active)})
    return {"id": lv.id, "person_name": lv.person_name, "reason": lv.reason,
            "started_at": lv.started_at, "started_by_name": lv.started_by_name,
            "due_at": lv.due_at, "done_at": lv.done_at,
            "late": not lv.done_at and lv.due_at < utcnow(), "items": items}


@router.get("/leavers")
def leavers(location_id: str, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can see the leaving checklists")
    rows = db.scalars(select(VaultLeaver).where(VaultLeaver.location_id == location_id)
                      .order_by(VaultLeaver.done_at.is_not(None), VaultLeaver.started_at.desc())
                      .limit(40))
    return [_leaver_out(db, lv, user, role) for lv in rows]


class LeaverIn(BaseModel):
    location_id: str
    person_id: str
    reason: str = Field("Left or changed role", max_length=300)


@router.post("/leavers")
def add_leaver(body: LeaverIn, user: User = Depends(vault_open), db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _need(role, ("owner", "manager"), "Only a manager or owner can do this")
    person = next((p for p in people_at(db, body.location_id) if p.id == body.person_id), None)
    if not person or person.id == user.id:
        raise HTTPException(422, "Choose someone who works at this location")
    if role == "manager" and role_of(person) == "owner":
        raise HTTPException(403, "A manager cannot start this for an owner")
    made = start_leaver(db, person, [body.location_id], user, " ".join(body.reason.split()))
    db.commit()
    return {"made": len(made)}


class ItemIn(BaseModel):
    status: Literal["done", "not_needed"]
    note: str = Field("", max_length=300)


@router.put("/leaver-items/{item_id}")
def leaver_item(item_id: int, body: ItemIn, user: User = Depends(vault_open),
                db: Session = Depends(get_db)):
    it = db.get(VaultLeaverItem, item_id)
    lv = db.get(VaultLeaver, it.leaver_id) if it else None
    role = role_at(db, user, lv.location_id) if lv else None
    e = db.get(VaultEntry, it.entry_id) if it else None
    if not lv or role not in ("owner", "manager") or (
            role != "owner" and (not e or not sees(e, user, role))):
        raise HTTPException(404, "Not found")
    note = " ".join(body.note.split())
    if body.status == "not_needed" and len(note) < 3:
        raise HTTPException(422, "Say why the password does not need to change")
    it.status, it.note, it.done_at, it.done_by_name = body.status, note, utcnow(), user.name
    audit(db, user, "leaver_item", "vault_leaver", lv.id,
          f"Leaving checklist for {lv.person_name}: {it.entry_name} "
          f"{'done' if body.status == 'done' else 'not needed: ' + note}",
          location_id=lv.location_id)
    db.flush()
    close_finished_leavers(db, lv.location_id)
    db.commit()
    return _leaver_out(db, lv, user, role)


@router.get("/options")
def options():
    return {"levels": LEVELS, "categories": CATEGORIES, "problems": PROBLEMS,
            "device_kinds": DEVICE_KINDS, "lock_minutes": LOCK_MINUTES}

