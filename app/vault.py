"""Login Vault rules: encryption, who can open which location's vault, alerts, and the checklist
when someone leaves.

Each location has its own vault. Its owners (and the platform admins) can always open it and
manage it; anyone else working there can open it only if an owner gives them access, and then
they see and copy its logins but do not change them. Nobody sees another location's vault
unless they own it, have been given access there, or are an admin. There is no authenticator:
the app's own sign-in (with idle sign-out) opens the vault.

Passwords are encrypted here with AES-GCM, with a key from the VAULT_KEY setting. They never go
into the activity log, alerts or exports.
"""
import base64
import binascii
import hashlib
import os
import secrets
from datetime import date, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .audit import audit
from .config import BASE_DIR, ON_VERCEL
from .deps import is_admin, my_location_ids
from .models import (Location, Setting, User, UserLocation, VaultAccess, VaultAlert, VaultEntry,
                     VaultLeaver, VaultLeaverItem, VaultSettings, utcnow)
from .phase1 import is_on, role_may_use

MODULE = "login_vault"
CLIPBOARD_SECONDS = 30

CATEGORIES = ["Delivery platforms", "POS", "Payments", "Network and security", "Banking",
              "Vendors", "Email", "Codes", "Other"]
PROBLEMS = ["HVAC", "Electrician", "Plumber", "Handyman", "Equipment repair", "Refrigeration",
            "Pest control", "Locksmith", "Other"]
DEVICE_KINDS = ["Tablet", "Debit terminal", "Router", "POS terminal", "Printer", "Camera system",
                "Alarm panel", "Phone", "Other"]

# The blank set for a new location, without passwords.
STARTER = [
    ("Delivery platforms", "Uber Eats tablet"),
    ("Delivery platforms", "Uber Eats manager portal"),
    ("Delivery platforms", "Skip The Dishes tablet"),
    ("Delivery platforms", "Skip The Dishes manager portal"),
    ("Delivery platforms", "DoorDash tablet"),
    ("Delivery platforms", "DoorDash manager portal"),
    ("POS", "MYR back office"),
    ("POS", "MYR app"),
    ("Payments", "Debit machine (terminal)"),
    ("Network and security", "Internet: router"),
    ("Network and security", "Internet: provider account"),
    ("Network and security", "Security system (alarm and cameras)"),
    ("Banking", "Online banking"),
    ("Vendors", "GFS ordering portal"),
    ("Email", "Location email"),
    ("Codes", "Gift card activation code"),
]


# ----------------------------------------------------------------------------- encryption

class VaultKeyError(Exception):
    pass


_KEY: bytes | None = None


def _load_key() -> bytes:
    env = os.getenv("VAULT_KEY", "").strip()
    if env:
        if len(env) < 32:
            raise VaultKeyError("VAULT_KEY is too short. Use at least 32 random characters.")
        try:
            key = base64.b64decode(env, validate=True)
        except (binascii.Error, ValueError):
            key = b""
        return key if len(key) == 32 else hashlib.sha256(env.encode()).digest()
    if ON_VERCEL:
        raise VaultKeyError("The vault is not set up yet: the VAULT_KEY setting is missing.")
    path = Path(os.getenv("VAULT_KEY_FILE", BASE_DIR / ".vault_key"))
    if not path.exists():  # on a computer: make a key file once (never uploaded)
        path.write_text(base64.b64encode(secrets.token_bytes(32)).decode())
        path.chmod(0o600)
    return base64.b64decode(path.read_text().strip())


def key() -> bytes:
    global _KEY
    if _KEY is None:
        _KEY = _load_key()
    return _KEY


def seal(text: str, aad: str) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key()).encrypt(nonce, text.encode(), aad.encode())
    return "v1:" + base64.b64encode(nonce + ct).decode()


def unseal(token: str, aad: str) -> str:
    try:
        raw = base64.b64decode(token.removeprefix("v1:"))
        return AESGCM(key()).decrypt(raw[:12], raw[12:], aad.encode()).decode()
    except (InvalidTag, ValueError, binascii.Error):
        raise VaultKeyError("A saved password could not be opened. The VAULT_KEY setting "
                            "may have been changed.")


def key_problem(db: Session) -> str:
    """'' when the vault can be used. The first use stores a check, so a changed key is noticed
    before anything is saved with it."""
    try:
        key()
    except VaultKeyError as e:
        return str(e)
    row = db.get(Setting, "vault_check")
    if not row:
        db.add(Setting(key="vault_check", value=seal("vault-ok", "check")))
        db.commit()
        return ""
    try:
        unseal(row.value, "check")
    except VaultKeyError:
        return ("The VAULT_KEY setting is not the key the vault was locked with. Put the "
                "original key back in Vercel and redeploy. Do not save anything until then.")
    return ""


def secret_aad(entry_id: str, field: str) -> str:
    return f"entry:{entry_id}:{field}"


# ----------------------------------------------------------------------------- who can open what

def _vault_on(db: Session, user: User) -> list[str]:
    """The person's locations where the Login Vault is turned on."""
    if not role_may_use(user, MODULE):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def access_ids(db: Session, location_id: str) -> set[str]:
    return set(db.scalars(select(VaultAccess.user_id).where(VaultAccess.location_id == location_id)))


def role_at(db: Session, user: User, location_id: str) -> str | None:
    """"admin", "owner" or "member" (given access by an owner) at this location; None when this
    person cannot open the location's vault."""
    if location_id not in _vault_on(db, user):
        return None
    if is_admin(user):
        return "admin"
    if user.role == "owner":
        return "owner"
    if db.scalar(select(VaultAccess.id).where(VaultAccess.location_id == location_id,
                                              VaultAccess.user_id == user.id)):
        return "member"
    return None


def vault_location_ids(db: Session, user: User) -> list[str]:
    """The locations whose vault this person can open."""
    return [i for i in _vault_on(db, user) if role_at(db, user, i)]


def waiting_location_ids(db: Session, user: User) -> list[str]:
    """Locations where the vault is on and the person works, but no owner has let them in."""
    return [i for i in _vault_on(db, user) if not role_at(db, user, i)]


def manages(role: str | None) -> bool:
    return role in ("owner", "admin")


def sees(e: VaultEntry, role: str) -> bool:
    """Everyone let into the location's vault sees its logins; turned-off ones only the owner and
    admins."""
    return bool(role) and (e.active or manages(role))


def settings_for(db: Session, location_id: str) -> VaultSettings:
    s = db.get(VaultSettings, location_id)
    if not s:
        s = VaultSettings(location_id=location_id, staff_see_contacts=False, leaver_hours=24)
        db.add(s)
        db.flush()
    return s


def people_at(db: Session, location_id: str) -> list[User]:
    """The brand people who work at a location (not admins)."""
    return list(db.scalars(select(User).join(UserLocation, UserLocation.user_id == User.id)
                           .where(UserLocation.location_id == location_id, User.active.is_(True))
                           .order_by(User.name)))


# ----------------------------------------------------------------------------- alerts

def alert(db: Session, location_id: str, kind: str, message: str, entry_id: str | None = None,
          key: str | None = None) -> None:
    """An alert for the location's owners (admins see them too)."""
    if key and db.scalar(select(VaultAlert.id).where(VaultAlert.key == key)):
        return
    db.add(VaultAlert(location_id=location_id, audience="owner", kind=kind, message=message[:300],
                      entry_id=entry_id, key=key, read_by=[]))


def refresh_due(db: Session, location_id: str) -> None:
    """Make reminder alerts that have come due (there is no timer, so this runs when the vault
    is opened)."""
    today = date.today()
    loc = db.get(Location, location_id)
    for e in db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id,
                                                 VaultEntry.active.is_(True))):
        due = reminder_due(e)
        if due and due <= today.isoformat():
            alert(db, location_id, "reminder",
                  f"Password change reminder: {e.name} ({loc.name}) was due on {due}",
                  e.id, f"remind:{e.id}:{due}")
        if e.renews_on and e.renews_on <= (today + timedelta(days=30)).isoformat():
            alert(db, location_id, "renewal",
                  f"Renewal: {e.name} ({loc.name}) renews or expires on {e.renews_on}",
                  e.id, f"renew:{e.id}:{e.renews_on}")
    for lv in db.scalars(select(VaultLeaver).where(VaultLeaver.location_id == location_id,
                                                   VaultLeaver.done_at.is_(None),
                                                   VaultLeaver.alerted.is_(False),
                                                   VaultLeaver.due_at < utcnow())):
        alert(db, location_id, "leaver_late",
              f"The leaving checklist for {lv.person_name} ({loc.name}) is not finished "
              f"and was due {lv.due_at:%Y-%m-%d %H:%M} UTC", key=f"leaver:{lv.id}")
        lv.alerted = True


def reminder_due(e: VaultEntry) -> str | None:
    if not e.remind_months:
        return None
    start = (e.password_changed_at or e.created_at).date()
    m = start.month - 1 + e.remind_months
    y, m = start.year + m // 12, m % 12 + 1
    day = min(start.day, 28)
    return date(y, m, day).isoformat()


# ----------------------------------------------------------------------------- leaving

def start_leaver(db: Session, person: User, location_ids: list[str], actor: User,
                 reason: str) -> list[VaultLeaver]:
    """Someone leaves, changes role or loses access: their access to these locations' vaults
    ends now, and every login they could see is listed so its password is changed (or marked
    not needed). Caller commits."""
    made = []
    now = utcnow()
    name_l, email_l = person.name.lower(), person.email.lower()
    for loc_id in location_ids:
        loc = db.get(Location, loc_id)
        if not loc:
            continue
        had_access = person.role == "owner" or person.id in access_ids(db, loc_id)
        db.execute(delete(VaultAccess).where(VaultAccess.location_id == loc_id,
                                             VaultAccess.user_id == person.id))
        items = []
        for e in db.scalars(select(VaultEntry).where(VaultEntry.location_id == loc_id,
                                                     VaultEntry.active.is_(True))
                            .order_by(VaultEntry.name)):
            verification = bool(e.verification_holder) and (
                name_l in e.verification_holder.lower() or email_l in e.verification_holder.lower()
                or e.verification_contact.lower() == email_l)
            if (had_access and e.secret) or verification:  # blank logins: nothing to change
                items.append((e, verification))
        if not items:
            continue
        if db.scalar(select(VaultLeaver.id).where(VaultLeaver.location_id == loc_id,
                                                  VaultLeaver.person_id == person.id,
                                                  VaultLeaver.done_at.is_(None))):
            continue  # one open checklist per person and location
        s = settings_for(db, loc_id)
        lv = VaultLeaver(location_id=loc_id, person_id=person.id, person_name=person.name,
                         reason=reason[:300], started_at=now, started_by_name=actor.name,
                         due_at=now + timedelta(hours=s.leaver_hours or 24), alerted=False)
        db.add(lv)
        db.flush()
        for e, verification in items:
            db.add(VaultLeaverItem(leaver_id=lv.id, entry_id=e.id, entry_name=e.name,
                                   check_verification=verification, status="open"))
        alert(db, loc_id, "leaver",
              f"{person.name} no longer has vault access at {loc.name} ({reason}). "
              f"{len(items)} login(s) to change within {s.leaver_hours or 24} hours.")
        audit(db, actor, "leaver", "vault_leaver", lv.id,
              f"Started the leaving checklist for {person.name} at {loc.name}: {len(items)} "
              f"login(s) ({reason})", location_id=loc_id)
        made.append(lv)
    return made


def mark_changed(db: Session, entry: VaultEntry, actor: User) -> None:
    """A password was changed: tick it on any open leaving checklist."""
    now = utcnow()
    rows = db.scalars(select(VaultLeaverItem).join(VaultLeaver, VaultLeaver.id ==
                                                   VaultLeaverItem.leaver_id)
                      .where(VaultLeaverItem.entry_id == entry.id,
                             VaultLeaverItem.status == "open", VaultLeaver.done_at.is_(None)))
    for it in rows:
        it.status, it.note, it.done_at, it.done_by_name = "done", "Password changed", now, actor.name
    db.flush()
    close_finished_leavers(db, entry.location_id)


def close_finished_leavers(db: Session, location_id: str) -> None:
    for lv in db.scalars(select(VaultLeaver).where(VaultLeaver.location_id == location_id,
                                                   VaultLeaver.done_at.is_(None))):
        if not db.scalar(select(VaultLeaverItem.id).where(VaultLeaverItem.leaver_id == lv.id,
                                                          VaultLeaverItem.status == "open")):
            lv.done_at = utcnow()


def rank_of_role(role: str | None) -> int:
    return {"admin": 4, "industry_admin": 4, "brand_admin": 4, "owner": 3, "manager": 2}.get(role or "", 1)
