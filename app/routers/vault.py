"""Login Vault (Phase 1 Task Management, module 10), following SOP - Login Vault Module.

Every location has its own vault. Its owners add and look after the logins and choose who else
may open it: the people they tick can see and copy the logins but not change them. Nobody else
can see a location's vault, except the platform admins, who see every location's.
There is no authenticator: signing in to the app (with the idle sign-out) opens the vault.
"""
import base64
import binascii
import csv
import io
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_user, is_admin
from ..models import (AuditLog, Brand, Location, Photo, ServiceContact, User, VaultAccess,
                      VaultAlert, VaultDevice, VaultEntry, VaultHistory, VaultLeaver,
                      VaultLeaverItem, utcnow)
from ..phase1 import is_on, role_may_use
from .emergency import list_for
from ..vault import (CATEGORIES, CLIPBOARD_SECONDS, DEVICE_KINDS, MODULE, PROBLEMS, STARTER,
                     access_ids, alert, close_finished_leavers, key_problem, manages,
                     mark_changed, people_at, refresh_due, reminder_due, role_at, seal,
                     secret_aad, sees, settings_for, start_leaver, unseal, vault_location_ids,
                     waiting_location_ids)

router = APIRouter(prefix="/api/vault", tags=["login vault"])

MAX_PHOTO_BYTES = 600_000
TRACKED = ["category", "name", "username", "site", "link", "account_email", "account_phone",
           "verification_contact", "verification_holder", "support_contact", "account_number",
           "account_holder", "notes", "remind_months", "renews_on"]
ROLE_NAMES = {"admin": "Admin", "owner": "Owner", "member": "Has access"}
ONLY_OWNER = "Only the location's owner (or an admin) can do this"


# ----------------------------------------------------------------------------- checks

def vault_user(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> User:
    """Signed in, and the vault's key is in place."""
    user = current_user(authorization, db)
    problem = key_problem(db)
    if problem:
        raise HTTPException(503, problem)
    return user


def _role(db: Session, user: User, location_id: str) -> str:
    role = role_at(db, user, location_id)
    if not role:
        raise HTTPException(404, "Location not found, or you do not have access to its "
                                 "Login Vault. Ask the owner.")
    return role


def _manager(db: Session, user: User, location_id: str) -> str:
    role = _role(db, user, location_id)
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
    return role


def _entry(db: Session, user: User, entry_id: str) -> tuple[VaultEntry, str]:
    e = db.get(VaultEntry, entry_id)
    role = role_at(db, user, e.location_id) if e else None
    if not e or not role or not sees(e, role):
        raise HTTPException(404, "Login not found")
    return e, role


def _loc_name(db: Session, location_id: str) -> str:
    loc = db.get(Location, location_id)
    return loc.name if loc else ""


def _locations(db: Session, ids: list[str]) -> list[tuple[Location, str]]:
    if not ids:
        return []
    return db.execute(select(Location, Brand.name).join(Brand, Brand.id == Location.brand_id)
                      .where(Location.id.in_(ids))
                      .order_by(Brand.name, Location.city, Location.name)).all()


# ----------------------------------------------------------------------------- status

@router.get("/status")
def status(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(authorization, db)
    problem = key_problem(db)
    return {"key_ready": not problem, "problem": problem, "clipboard_seconds": CLIPBOARD_SECONDS,
            "is_admin": is_admin(user),
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "brand_name": bn,
                           "brand_id": l.brand_id, "role": role_at(db, user, l.id)}
                          for l, bn in _locations(db, vault_location_ids(db, user))],
            "waiting": [{"id": l.id, "name": l.name, "city": l.city, "brand_name": bn}
                        for l, bn in _locations(db, waiting_location_ids(db, user))]}


# ----------------------------------------------------------------------------- who has access

def _access_people(db: Session, location_id: str) -> list[dict]:
    allowed = access_ids(db, location_id)
    out = []
    for p in people_at(db, location_id):
        if not role_may_use(p, MODULE) or is_admin(p):
            continue
        out.append({"id": p.id, "name": p.name, "email": p.email, "role": p.role,
                    "always": p.role == "owner", "has_access": p.role == "owner" or p.id in allowed})
    return out


@router.get("/access")
def get_access(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    """The people of this location, and who of them may open its vault."""
    _manager(db, user, location_id)
    granted = {a.user_id: a for a in db.scalars(select(VaultAccess)
                                                .where(VaultAccess.location_id == location_id))}
    people = _access_people(db, location_id)
    for p in people:
        a = granted.get(p["id"])
        p["granted_at"] = a.granted_at if a and not p["always"] else None
        p["granted_by_name"] = a.granted_by_name if a and not p["always"] else ""
    return {"people": people, "settings": {"leaver_hours": settings_for(db, location_id)
                                           .leaver_hours}}


class AccessIn(BaseModel):
    user_ids: list[str]
    checklist: bool = True   # people who lose access: list the logins to change


@router.put("/access/{location_id}")
def set_access(location_id: str, body: AccessIn, user: User = Depends(vault_user),
               db: Session = Depends(get_db)):
    """The owner ticks who else may open this location's vault. Applies at once."""
    _manager(db, user, location_id)
    people = {p["id"]: p for p in _access_people(db, location_id)}
    want = set(body.user_ids)
    if any(i not in people for i in want):
        raise HTTPException(422, "Choose people who work at this location")
    want = {i for i in want if not people[i]["always"]}
    have = access_ids(db, location_id) & set(people)
    gone_elsewhere = access_ids(db, location_id) - set(people)  # left the location: tidy up
    by_name = lambda ids: sorted(ids, key=lambda i: people[i]["name"].lower())  # noqa: E731
    added, removed = by_name(want - have), by_name(have - want)
    loc = _loc_name(db, location_id)
    for i in added:
        db.add(VaultAccess(location_id=location_id, user_id=i, granted_by_name=user.name))
    for i in removed:
        person = db.get(User, i)
        if body.checklist:
            start_leaver(db, person, [location_id], user, "Login Vault access removed")
        db.execute(delete(VaultAccess).where(VaultAccess.location_id == location_id,
                                             VaultAccess.user_id == i))
    if gone_elsewhere:
        db.execute(delete(VaultAccess).where(VaultAccess.location_id == location_id,
                                             VaultAccess.user_id.in_(gone_elsewhere)))
    if added or removed:
        names = lambda ids: ", ".join(people[i]["name"] for i in ids)  # noqa: E731
        parts = ([f"given to {names(added)}"] if added else []) + \
            ([f"taken from {names(removed)}"] if removed else [])
        msg = f"Login Vault access at {loc}: {'; '.join(parts)} by {user.name}"
        alert(db, location_id, "access", msg)
        audit(db, user, "access", "vault_access", location_id, msg,
              old={"access": [people[i]["name"] for i in removed]},
              new={"access": [people[i]["name"] for i in added]}, location_id=location_id)
    db.commit()
    return get_access(location_id, user, db)


class SettingsIn(BaseModel):
    leaver_hours: Annotated[int, Field(ge=1, le=168)] = 24


@router.put("/settings/{location_id}")
def save_settings(location_id: str, body: SettingsIn, user: User = Depends(vault_user),
                  db: Session = Depends(get_db)):
    _manager(db, user, location_id)
    s = settings_for(db, location_id)
    if s.leaver_hours != body.leaver_hours:
        audit(db, user, "settings", "vault_settings", location_id,
              f"Vault settings changed at {_loc_name(db, location_id)}",
              old={"leaver_hours": s.leaver_hours}, new={"leaver_hours": body.leaver_hours},
              location_id=location_id)
        s.leaver_hours = body.leaver_hours
    db.commit()
    return {"leaver_hours": s.leaver_hours}


# ----------------------------------------------------------------------------- entries

def entry_out(e: VaultEntry, role: str) -> dict:
    return {"id": e.id, "location_id": e.location_id, "category": e.category, "name": e.name,
            "username": e.username, "site": e.site, "link": e.link,
            "account_email": e.account_email, "account_phone": e.account_phone,
            "verification_contact": e.verification_contact,
            "verification_holder": e.verification_holder, "support_contact": e.support_contact,
            "account_number": e.account_number, "account_holder": e.account_holder,
            "notes": e.notes, "has_password": bool(e.secret), "has_photo": bool(e.photo_id),
            "photo_id": e.photo_id, "remind_months": e.remind_months,
            "reminder_due": reminder_due(e), "renews_on": e.renews_on,
            "password_changed_at": e.password_changed_at, "active": e.active,
            "created_at": e.created_at, "created_by_name": e.created_by_name,
            "updated_at": e.updated_at, "updated_by_name": e.updated_by_name,
            "can_edit": manages(role)}


class EntryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    category: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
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
    notes: str = Field("", max_length=5000)
    photo_id: str | None = None
    remind_months: Annotated[int, Field(ge=1, le=36)] | None = None
    renews_on: date | None = None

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


FIELDS = ("category", "name", "username", "site", "link", "account_email", "account_phone",
          "verification_contact", "verification_holder", "support_contact", "account_number",
          "account_holder", "notes", "remind_months")


@router.post("/entries")
def create_entry(body: EntryIn, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    role = _manager(db, user, body.location_id)
    now = utcnow()
    e = VaultEntry(location_id=body.location_id, **{k: getattr(body, k) for k in FIELDS},
                   photo_id=_check_photo(db, body.photo_id, body.location_id),
                   renews_on=body.renews_on.isoformat() if body.renews_on else None,
                   created_at=now, created_by_name=user.name, updated_at=now,
                   updated_by_name=user.name)
    db.add(e)
    db.flush()
    if body.password:
        e.secret, e.password_changed_at = seal(body.password, secret_aad(e.id, "password")), now
    audit(db, user, "create", "vault_entry", e.id,
          f"Added login {e.name} at {_loc_name(db, e.location_id)}"
          f"{'' if e.secret else ', no password yet'}", new=_snapshot(e), location_id=e.location_id)
    db.commit()
    return entry_out(e, role)


@router.put("/entries/{entry_id}")
def update_entry(entry_id: str, body: EntryIn, user: User = Depends(vault_user),
                 db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
    if not e.active:
        raise HTTPException(409, "This login is turned off. Turn it back on first.")
    if body.location_id != e.location_id:
        raise HTTPException(422, "A login cannot be moved to another location")
    now = utcnow()
    old = _snapshot(e)
    for k in FIELDS:
        setattr(e, k, getattr(body, k))
    e.renews_on = body.renews_on.isoformat() if body.renews_on else None
    e.photo_id = _check_photo(db, body.photo_id, e.location_id) if body.photo_id else None
    if body.password:
        if e.secret:
            db.add(VaultHistory(entry_id=e.id, field="password", secret=e.secret,
                                replaced_at=now, replaced_by_name=user.name))
        e.secret, e.password_changed_at = seal(body.password, secret_aad(e.id, "password")), now
    e.updated_at, e.updated_by_name = now, user.name
    before, after = _diff(old, _snapshot(e))
    if body.password:
        before["password"], after["password"] = "(hidden)", "(changed)"
    if before or after:
        audit(db, user, "update", "vault_entry", e.id,
              f"Changed login {e.name} at {_loc_name(db, e.location_id)}", old=before, new=after,
              location_id=e.location_id)
    if body.password:
        alert(db, e.location_id, "password_changed",
              f"The password of {e.name} ({_loc_name(db, e.location_id)}) was changed by "
              f"{user.name}", e.id)
        mark_changed(db, e, user)
    db.commit()
    return entry_out(e, role)


@router.post("/entries/{entry_id}/deactivate")
def deactivate(entry_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
    e.active, e.updated_at, e.updated_by_name = False, utcnow(), user.name
    audit(db, user, "deactivate", "vault_entry", e.id,
          f"Turned off login {e.name} at {_loc_name(db, e.location_id)}", location_id=e.location_id)
    db.commit()
    return {"ok": True}


@router.post("/entries/{entry_id}/activate")
def activate(entry_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
    e.active, e.updated_at, e.updated_by_name = True, utcnow(), user.name
    audit(db, user, "activate", "vault_entry", e.id,
          f"Turned on login {e.name} at {_loc_name(db, e.location_id)}", location_id=e.location_id)
    db.commit()
    return {"ok": True}


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: str, confirm: str = "", user: User = Depends(vault_user),
                 db: Session = Depends(get_db)):
    """Owner or admin, typing the login's name to confirm. The activity log keeps the record."""
    e, role = _entry(db, user, entry_id)
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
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
    history_id: int | None = None


@router.post("/entries/{entry_id}/secret")
def get_secret(entry_id: str, body: SecretIn, response: Response,
               user: User = Depends(vault_user), db: Session = Depends(get_db)):
    """The only way a password leaves the vault: to the person's own screen, logged."""
    e, role = _entry(db, user, entry_id)
    if not e.active:
        raise HTTPException(409, "This login is turned off")
    if body.history_id is not None:
        if not manages(role):
            raise HTTPException(403, "Only the owner can see old passwords")
        h = db.get(VaultHistory, body.history_id)
        if not h or h.entry_id != e.id or h.field != "password":
            raise HTTPException(404, "Old password not found")
        value, what = unseal(h.secret, secret_aad(e.id, "password")), "an old password"
    else:
        if not e.secret:
            raise HTTPException(404, "No password is saved for this login")
        value, what = unseal(e.secret, secret_aad(e.id, "password")), "the password"
    verb = "Revealed" if body.action == "reveal" else "Copied"
    audit(db, user, body.action, "vault_entry", e.id,
          f"{verb} {what} of {e.name} ({_loc_name(db, e.location_id)})",
          location_id=e.location_id)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"value": value, "clear_after": CLIPBOARD_SECONDS}


@router.get("/entries/{entry_id}/history")
def history(entry_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    e, role = _entry(db, user, entry_id)
    if not manages(role):
        raise HTTPException(403, "Only the owner can see the history")
    rows = db.scalars(select(VaultHistory).where(VaultHistory.entry_id == e.id,
                                                 VaultHistory.field == "password")
                      .order_by(VaultHistory.replaced_at.desc()))
    return [{"id": h.id, "field": h.field, "replaced_at": h.replaced_at,
             "replaced_by_name": h.replaced_by_name} for h in rows]


# ----------------------------------------------------------------------------- overview

@router.get("/overview")
def overview(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    boss = manages(role)
    if boss:
        refresh_due(db, location_id)
    rows = list(db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id)
                           .order_by(VaultEntry.category, VaultEntry.name)))
    s = settings_for(db, location_id)
    db.commit()
    cats = list(dict.fromkeys(CATEGORIES + sorted({e.category for e in rows})))
    return {"role": role, "role_name": ROLE_NAMES[role], "can_manage": boss,
            "entries": [entry_out(e, role) for e in rows if sees(e, role)],
            "categories": cats,
            "settings": {"leaver_hours": s.leaver_hours} if boss else {},
            "access_count": len(access_ids(db, location_id) &
                                {p["id"] for p in _access_people(db, location_id)})
            if boss else 0,
            "alerts_unread": _unread(db, user, role, location_id),
            "open_leavers": db.scalar(select(func.count(VaultLeaver.id)).where(
                VaultLeaver.location_id == location_id, VaultLeaver.done_at.is_(None)))
            if boss else 0}


@router.post("/starter")
def starter(body: dict, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    """Franchise onboarding: the blank set of logins, without passwords."""
    location_id = str(body.get("location_id", ""))
    _manager(db, user, location_id)
    have = {n.lower() for n in db.scalars(select(VaultEntry.name)
                                          .where(VaultEntry.location_id == location_id))}
    now, added = utcnow(), 0
    for cat, name in STARTER:
        if name.lower() in have:
            continue
        db.add(VaultEntry(location_id=location_id, category=cat, name=name, created_at=now,
                          created_by_name=user.name, updated_at=now, updated_by_name=user.name))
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
def export_csv(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    """The list of logins WITHOUT passwords (SOP section 13)."""
    _manager(db, user, location_id)
    loc = db.get(Location, location_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Location", "Category", "Login", "Username", "Website or app", "Link",
                "Account email", "Account phone", "Verification contact", "Who has it",
                "Support contact", "Account number", "Account holder", "Notes",
                "Password reminder (months)", "Renews on", "Last password change", "On",
                "Added by"])
    for e in db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id)
                        .order_by(VaultEntry.category, VaultEntry.name)):
        w.writerow([_csv_cell(x) for x in (
            loc.name, e.category, e.name, e.username, e.site, e.link, e.account_email,
            e.account_phone, e.verification_contact, e.verification_holder, e.support_contact,
            e.account_number, e.account_holder, e.notes, e.remind_months or "",
            e.renews_on or "",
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
def add_photo(body: PhotoIn, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    _manager(db, user, body.location_id)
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
def entry_photo(entry_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    e, _ = _entry(db, user, entry_id)
    p = db.get(Photo, e.photo_id) if e.photo_id else None
    if not p or p.location_id != e.location_id:
        raise HTTPException(404, "No photo")
    return Response(p.content, media_type=p.content_type, headers={"Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- alerts, activity

def _visible_alerts(db: Session, role: str, location_id: str):
    if not manages(role):
        return []
    return list(db.scalars(select(VaultAlert).where(VaultAlert.location_id == location_id)
                           .order_by(VaultAlert.created_at.desc()).limit(300)))


def _unread(db: Session, user: User, role: str, location_id: str) -> int:
    return sum(1 for a in _visible_alerts(db, role, location_id)
               if user.id not in (a.read_by or []))


@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    role = _manager(db, user, location_id)
    refresh_due(db, location_id)
    db.commit()
    return [{"id": a.id, "kind": a.kind, "message": a.message, "entry_id": a.entry_id,
             "created_at": a.created_at, "read": user.id in (a.read_by or [])}
            for a in _visible_alerts(db, role, location_id)]


@router.post("/alerts/read")
def alerts_read(body: dict, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    location_id = str(body.get("location_id", ""))
    role = _manager(db, user, location_id)
    for a in _visible_alerts(db, role, location_id):
        if user.id not in (a.read_by or []):
            a.read_by = list(a.read_by or []) + [user.id]
    db.commit()
    return {"ok": True}


@router.get("/activity")
def activity(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    """The vault's own log for the owner. Nobody can change or delete it."""
    _manager(db, user, location_id)
    rows = db.scalars(select(AuditLog).where(AuditLog.location_id == location_id,
                                             AuditLog.entity.like("vault%"))
                      .order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(500))
    return [{"at": r.at, "who": r.admin_name, "summary": r.summary, "old": r.old, "new": r.new}
            for r in rows]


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
    if scope == "brand" and role != "admin":
        raise HTTPException(403, "Only an admin sets companies for every location of the brand")
    if scope == "location" and not manages(role):
        raise HTTPException(403, "Only the owner sets a company for this location")


def _contact_at(db: Session, contact_id: str, location_id: str) -> ServiceContact:
    c = db.get(ServiceContact, contact_id)
    loc = db.get(Location, location_id)
    if not c or not loc or c.brand_id != loc.brand_id or \
            (c.location_id and c.location_id != loc.id):
        raise HTTPException(404, "Contact not found")
    return c


@router.get("/contacts")
def contacts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who to call when something stops working: this location's own companies, then the ones
    the admin set for every location of the brand."""
    role = _role(db, user, location_id)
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
    # Emergency Contacts on here: its list is the one list of companies (its SOP, 6.5), so
    # new companies are added there and shown here.
    ec_on = is_on(db, location_id, "emergency_contacts")
    return {"contacts": rows, "problems": PROBLEMS, "role": role, "emergency_on": ec_on,
            "emergency": list_for(db, user, location_id) if ec_on else None}


@router.post("/contacts")
def add_contact(body: ContactIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    role = _role(db, user, body.location_id)
    _contact_rights(role, body.scope)
    if is_on(db, body.location_id, "emergency_contacts"):
        raise HTTPException(409, "Emergency Contacts is on at this location: add the company "
                                 "there, and it shows here too.")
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
    role = _role(db, user, body.location_id)
    c = _contact_at(db, contact_id, body.location_id)
    _contact_rights(role, "location" if c.location_id else "brand")
    old = _contact_out(c)
    for k, v in body.model_dump(exclude={"location_id", "scope"}).items():
        setattr(c, k, v)
    c.updated_at, c.updated_by_name = utcnow(), user.name
    new = _contact_out(c)
    keys = [k for k in ("problem", "company", "contact_name", "phone", "email",
                        "account_number", "notes") if old[k] != new[k]]
    audit(db, user, "update", "vault_contact", c.id, f"Changed {c.problem} company {c.company}",
          old={k: old[k] for k in keys}, new={k: new[k] for k in keys},
          location_id=body.location_id)
    db.commit()
    return new


@router.post("/contacts/{contact_id}/remove")
def remove_contact(contact_id: str, body: dict, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    location_id = str(body.get("location_id", ""))
    role = _role(db, user, location_id)
    c = _contact_at(db, contact_id, location_id)
    _contact_rights(role, "location" if c.location_id else "brand")
    c.active, c.updated_at, c.updated_by_name = False, utcnow(), user.name
    audit(db, user, "remove", "vault_contact", c.id, f"Removed {c.problem} company {c.company}",
          location_id=location_id)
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


def _visible_entries(db: Session, role: str, location_id: str) -> dict[str, str]:
    return {e.id: e.name for e in db.scalars(select(VaultEntry).where(
        VaultEntry.location_id == location_id)) if sees(e, role)}


@router.get("/devices")
def devices(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role = _role(db, user, location_id)
    visible = _visible_entries(db, role, location_id)
    rows = db.scalars(select(VaultDevice).where(VaultDevice.location_id == location_id,
                                                VaultDevice.active.is_(True))
                      .order_by(VaultDevice.kind, VaultDevice.name))
    return {"devices": [_device_out(d, visible) for d in rows], "kinds": DEVICE_KINDS,
            "can_edit": manages(role)}


def _save_device(db: Session, user: User, d: VaultDevice | None, body: DeviceIn) -> VaultDevice:
    role = _manager(db, user, body.location_id)
    visible = _visible_entries(db, role, body.location_id)
    if any(i not in visible for i in body.entry_ids):
        raise HTTPException(422, "Choose logins of this location")
    fields = body.model_dump(exclude={"location_id", "entry_ids"})
    if d is None:
        d = VaultDevice(location_id=body.location_id, **fields)
        db.add(d)
    else:
        for k, v in fields.items():
            setattr(d, k, v)
    d.entry_ids = list(dict.fromkeys(body.entry_ids))
    d.updated_at, d.updated_by_name = utcnow(), user.name
    db.flush()
    audit(db, user, "save", "vault_device", d.id, f"Saved device {d.kind}: {d.name}",
          location_id=body.location_id)
    db.commit()
    return d


@router.post("/devices")
def add_device(body: DeviceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = _save_device(db, user, None, body)
    return _device_out(d, _visible_entries(db, "owner", body.location_id))


@router.put("/devices/{device_id}")
def edit_device(device_id: str, body: DeviceIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    d = db.get(VaultDevice, device_id)
    if not d or d.location_id != body.location_id:
        raise HTTPException(404, "Device not found")
    d = _save_device(db, user, d, body)
    return _device_out(d, _visible_entries(db, "owner", body.location_id))


@router.post("/devices/{device_id}/remove")
def remove_device(device_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    d = db.get(VaultDevice, device_id)
    role = role_at(db, user, d.location_id) if d else None
    if not d or not role:
        raise HTTPException(404, "Device not found")
    if not manages(role):
        raise HTTPException(403, ONLY_OWNER)
    d.active, d.updated_at, d.updated_by_name = False, utcnow(), user.name
    audit(db, user, "remove", "vault_device", d.id, f"Removed device {d.kind}: {d.name}",
          location_id=d.location_id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- someone leaves

def _leaver_out(db: Session, lv: VaultLeaver) -> dict:
    items = []
    for it in db.scalars(select(VaultLeaverItem).where(VaultLeaverItem.leaver_id == lv.id)
                         .order_by(VaultLeaverItem.entry_name)):
        e = db.get(VaultEntry, it.entry_id)
        items.append({"id": it.id, "entry_id": it.entry_id, "entry_name": it.entry_name,
                      "check_verification": it.check_verification, "status": it.status,
                      "note": it.note, "done_at": it.done_at, "done_by_name": it.done_by_name,
                      "entry_exists": bool(e and e.active)})
    return {"id": lv.id, "person_name": lv.person_name, "reason": lv.reason,
            "started_at": lv.started_at, "started_by_name": lv.started_by_name,
            "due_at": lv.due_at, "done_at": lv.done_at,
            "late": not lv.done_at and lv.due_at < utcnow(), "items": items}


@router.get("/leavers")
def leavers(location_id: str, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    _manager(db, user, location_id)
    rows = db.scalars(select(VaultLeaver).where(VaultLeaver.location_id == location_id)
                      .order_by(VaultLeaver.done_at.is_not(None), VaultLeaver.started_at.desc())
                      .limit(40))
    return [_leaver_out(db, lv) for lv in rows]


class LeaverIn(BaseModel):
    location_id: str
    person_id: str
    reason: str = Field("Left or changed role", max_length=300)


@router.post("/leavers")
def add_leaver(body: LeaverIn, user: User = Depends(vault_user), db: Session = Depends(get_db)):
    _manager(db, user, body.location_id)
    person = next((p for p in people_at(db, body.location_id) if p.id == body.person_id), None)
    if not person or person.id == user.id:
        raise HTTPException(422, "Choose someone who works at this location")
    made = start_leaver(db, person, [body.location_id], user, " ".join(body.reason.split()))
    db.commit()
    return {"made": len(made)}


class ItemIn(BaseModel):
    status: Literal["done", "not_needed"]
    note: str = Field("", max_length=300)


@router.put("/leaver-items/{item_id}")
def leaver_item(item_id: int, body: ItemIn, user: User = Depends(vault_user),
                db: Session = Depends(get_db)):
    it = db.get(VaultLeaverItem, item_id)
    lv = db.get(VaultLeaver, it.leaver_id) if it else None
    role = role_at(db, user, lv.location_id) if lv else None
    if not lv or not manages(role):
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
    return _leaver_out(db, lv)


@router.get("/options")
def options():
    return {"categories": CATEGORIES, "problems": PROBLEMS, "device_kinds": DEVICE_KINDS}
