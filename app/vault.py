"""Login Vault rules (SOP - Login Vault Module): encryption, two-step codes, who can see what,
alerts, and the checklist when someone leaves.

Passwords and authenticator keys are encrypted here with AES-GCM, with a key from the VAULT_KEY
setting. They never go into the activity log, alerts or exports.
"""
import base64
import binascii
import hashlib
import hmac
import os
import secrets
import struct
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import audit
from .config import BASE_DIR, ON_VERCEL
from .deps import is_admin, my_location_ids
from .models import (Location, Setting, User, UserLocation, VaultAlert, VaultEntry, VaultLeaver,
                     VaultLeaverItem, VaultSettings, utcnow)
from .phase1 import is_on, role_may_use

MODULE = "login_vault"
UNLOCK_MINUTES = 10          # the vault stays open this long after the last use
MAX_CODE_TRIES = 5           # wrong codes in a row before the vault locks
LOCK_MINUTES = 15
CLIPBOARD_SECONDS = 30

LEVELS = {"owner": "Owner only", "manager": "Manager", "staff": "Assigned staff"}
RANK = {"staff": 0, "manager": 1, "owner": 2}
CATEGORIES = ["Delivery platforms", "POS", "Payments", "Network and security", "Banking",
              "Vendors", "Email", "Codes", "Other"]
PROBLEMS = ["HVAC", "Electrician", "Plumber", "Handyman", "Equipment repair", "Refrigeration",
            "Pest control", "Locksmith", "Other"]
DEVICE_KINDS = ["Tablet", "Debit terminal", "Router", "POS terminal", "Printer", "Camera system",
                "Alarm panel", "Phone", "Other"]

# The blank set for a new location (SOP sections 4 and 5), without passwords.
STARTER = [
    ("Delivery platforms", "Uber Eats tablet", "staff"),
    ("Delivery platforms", "Uber Eats manager portal", "manager"),
    ("Delivery platforms", "Skip The Dishes tablet", "staff"),
    ("Delivery platforms", "Skip The Dishes manager portal", "manager"),
    ("Delivery platforms", "DoorDash tablet", "staff"),
    ("Delivery platforms", "DoorDash manager portal", "manager"),
    ("POS", "MYR back office", "manager"),
    ("POS", "MYR app", "staff"),
    ("Payments", "Debit machine (terminal)", "staff"),
    ("Network and security", "Internet: router", "manager"),
    ("Network and security", "Internet: provider account", "manager"),
    ("Network and security", "Security system (alarm and cameras)", "manager"),
    ("Banking", "Online banking", "owner"),
    ("Vendors", "GFS ordering portal", "manager"),
    ("Email", "Location email", "manager"),
    ("Codes", "Gift card activation code", "staff"),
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


# ----------------------------------------------------------------------------- two-step codes

def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def clean_totp_secret(value: str) -> str:
    """An authenticator key typed or pasted (base32, or an otpauth:// link). '' if not valid."""
    value = (value or "").strip()
    if value.lower().startswith("otpauth://"):
        value = parse_qs(urlparse(value).query).get("secret", [""])[0]
    value = value.replace(" ", "").replace("-", "").upper().rstrip("=")
    try:
        if len(value) < 16 or not base64.b32decode(value + "=" * (-len(value) % 8)):
            return ""
    except (binascii.Error, ValueError):
        return ""
    return value


def totp_at(secret_b32: str, step: int) -> str:
    k = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    h = hmac.new(k, struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_now(secret_b32: str) -> tuple[str, int]:
    """The current code and the seconds it is still good for."""
    t = time.time()
    return totp_at(secret_b32, int(t // 30)), 30 - int(t % 30)


def totp_check(secret_b32: str, code: str, last_step: int | None) -> int | None:
    """The time step the code belongs to, or None. A code older than one already used fails."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6:
        return None
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        if last_step is not None and step < last_step:
            continue
        if hmac.compare_digest(totp_at(secret_b32, step), code):
            return step
    return None


def otpauth_uri(secret_b32: str, account: str, issuer: str) -> str:
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}&digits=6&period=30"


# ----------------------------------------------------------------------------- who sees what

def vault_location_ids(db: Session, user: User) -> list[str]:
    if not role_may_use(user, MODULE):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str) -> str | None:
    """owner / manager / staff / corporate at this location, or None if not theirs."""
    if location_id not in vault_location_ids(db, user):
        return None
    if is_admin(user):
        return "corporate"
    return {"owner": "owner", "manager": "manager"}.get(user.role or "", "staff")


def settings_for(db: Session, location_id: str) -> VaultSettings:
    s = db.get(VaultSettings, location_id)
    if not s:
        s = VaultSettings(location_id=location_id, staff_see_contacts=False, leaver_hours=24)
        db.add(s)
        db.flush()
    return s


def sees(e: VaultEntry, user: User, role: str) -> bool:
    """SOP section 5. People who cannot see an entry do not see that it exists."""
    if role == "owner":
        return True
    if role == "corporate":
        ok = e.shared_with_corporate
    elif role == "manager":
        ok = e.level != "owner" and e.managers_on and (not e.manager_ids
                                                         or user.id in e.manager_ids)
    else:
        ok = e.level == "staff" and user.id in (e.staff_ids or []) and e.active
    return bool(ok) and (e.active or role in ("owner", "manager"))


def is_emergency_person(db: Session, user: User, location_id: str) -> bool:
    s = db.get(VaultSettings, location_id)
    return bool(s and s.emergency_user_id == user.id)


def people_at(db: Session, location_id: str) -> list[User]:
    """The brand people who work at a location (not admins)."""
    return list(db.scalars(select(User).join(UserLocation, UserLocation.user_id == User.id)
                           .where(UserLocation.location_id == location_id, User.active.is_(True))
                           .order_by(User.name)))


def role_of(user: User) -> str:
    return {"owner": "owner", "manager": "manager"}.get(user.role or "", "staff")


# ----------------------------------------------------------------------------- alerts

def alert(db: Session, location_id: str, audience: str, kind: str, message: str,
          entry_id: str | None = None, key: str | None = None) -> None:
    """audience: "owner" (the location's owners) or "managers" (its managers and owners)."""
    if key and db.scalar(select(VaultAlert.id).where(VaultAlert.key == key)):
        return
    db.add(VaultAlert(location_id=location_id, audience=audience, kind=kind, message=message[:300],
                      entry_id=entry_id, key=key, read_by=[]))


def refresh_due(db: Session, location_id: str) -> None:
    """Make reminder alerts that have come due (there is no timer, so this runs when the vault
    is opened)."""
    today = date.today()
    loc = db.get(Location, location_id)
    for e in db.scalars(select(VaultEntry).where(VaultEntry.location_id == location_id,
                                                 VaultEntry.active.is_(True))):
        who = "owner" if e.level == "owner" else "managers"
        due = reminder_due(e)
        if due and due <= today.isoformat():
            alert(db, location_id, who, "reminder",
                  f"Password change reminder: {e.name} ({loc.name}) was due on {due}",
                  e.id, f"remind:{e.id}:{due}")
        if e.renews_on and e.renews_on <= (today + timedelta(days=30)).isoformat():
            alert(db, location_id, who, "renewal",
                  f"Renewal: {e.name} ({loc.name}) renews or expires on {e.renews_on}",
                  e.id, f"renew:{e.id}:{e.renews_on}")
    for lv in db.scalars(select(VaultLeaver).where(VaultLeaver.location_id == location_id,
                                                   VaultLeaver.done_at.is_(None),
                                                   VaultLeaver.alerted.is_(False),
                                                   VaultLeaver.due_at < utcnow())):
        alert(db, location_id, "owner", "leaver_late",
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


def failed_code(db: Session, user: User) -> str:
    """Count a wrong code; lock the vault and alert owners after MAX_CODE_TRIES."""
    user.vault_fails = (user.vault_fails or 0) + 1
    if user.vault_fails >= MAX_CODE_TRIES:
        user.vault_fails = 0
        user.vault_locked_until = utcnow() + timedelta(minutes=LOCK_MINUTES)
        for loc_id in vault_location_ids(db, user):
            loc = db.get(Location, loc_id)
            alert(db, loc_id, "owner", "failed_codes",
                  f"{MAX_CODE_TRIES} wrong codes in a row for {user.name}. Their vault is locked "
                  f"for {LOCK_MINUTES} minutes ({loc.name}).")
        audit(db, user, "vault_locked", "vault", user.id,
              f"Vault locked for {user.name} after {MAX_CODE_TRIES} wrong codes")
        db.commit()
        return f"Too many wrong codes. The vault is locked for {LOCK_MINUTES} minutes."
    db.commit()
    return "That code is not right. Use the newest code in your authenticator app."


# ----------------------------------------------------------------------------- leaving

def start_leaver(db: Session, person: User, location_ids: list[str], actor: User,
                 reason: str) -> list[VaultLeaver]:
    """SOP section 11: end their access at once and list every login they could see, so each
    password is changed (or marked not needed). Caller commits."""
    made = []
    now = utcnow()
    name_l, email_l = person.name.lower(), person.email.lower()
    for loc_id in location_ids:
        loc = db.get(Location, loc_id)
        if not loc:
            continue
        entries = list(db.scalars(select(VaultEntry).where(VaultEntry.location_id == loc_id,
                                                           VaultEntry.active.is_(True))))
        role = role_of(person)
        items = []
        for e in entries:
            verification = bool(e.verification_holder) and (
                name_l in e.verification_holder.lower() or email_l in e.verification_holder.lower()
                or e.verification_contact.lower() == email_l)
            if sees(e, person, role) or verification:
                items.append((e, verification))
            # Their assignments end now.
            if person.id in (e.staff_ids or []):
                e.staff_ids = [i for i in e.staff_ids if i != person.id]
            if person.id in (e.manager_ids or []):
                e.manager_ids = [i for i in e.manager_ids if i != person.id]
                if not e.manager_ids:  # never widen: no named managers left means off
                    e.managers_on = False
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
        alert(db, loc_id, "managers", "leaver",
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
    return {"admin": 4, "owner": 3, "manager": 2}.get(role or "", 1)
