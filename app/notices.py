"""Notifications for the newer modules (Shift Log and Team Chat, Branding Orders, Marketing).

A notice is always shown in the app. It also goes by email and by text message when the caller
asks for it and those are set up (app/notify.py). Emails and texts are sent a little later, by
deliver(), which runs from the sweep (at most once a minute) and /api/tick.
"""
import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .deps import admin_brand_ids, is_admin
from .models import Notice, User, utcnow
from .notify import app_url, email_ready, mobile, send_email, send_text, text_ready

log = logging.getLogger("app.notices")

MODULE_NAMES = {"shift_log": "Shift Log", "branding_orders": "Branding Orders",
                "marketing": "Marketing", "inspection": "Inspection", "cleaning": "Cleaning Schedule",
                "temperature_log": "Temperature Log", "prep_count": "Prep Count Sheet",
                "order_sheet": "Digital Order Sheet"}


def _short(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",.:;") + "..."


def notify(db: Session, module: str, brand_id: str, location_id: str | None, users: list,
           kind: str, message: str, *, link: str = "", key: str | None = None,
           email: bool = False, text: bool = False, subject: str = "",
           body: str = "", skip: str | None = None) -> list[Notice]:
    """Tell these people. The caller commits. key: the same notice is never made twice for a
    person. skip: a user id not to tell (the person who did it)."""
    made, seen = [], set()
    for u in users:
        if not u or not u.active or u.id == skip or u.id in seen:
            continue
        seen.add(u.id)
        k = f"{key}:{u.id}" if key else None
        if k and db.scalar(select(Notice.id).where(Notice.key == k)):
            continue
        e = ("pending" if email_ready() else "not set up") if email and u.email else ""
        t = ""
        if text:
            t = ("no number" if not mobile(u.phone or "")
                 else "pending" if text_ready() else "not set up")
        n = Notice(module=module, brand_id=brand_id, location_id=location_id, user_id=u.id,
                   kind=kind, message=message[:600], link=link, key=k, email_state=e,
                   text_state=t, read_by=[], subject=subject[:200], body=body,
                   created_at=utcnow())
        db.add(n)
        made.append(n)
    return made


def notify_corporate(db: Session, module: str, brand_id: str, location_id: str | None,
                     kind: str, message: str, *, link: str = "", key: str | None = None,
                     email_to: list[str] | None = None, subject: str = "",
                     body: str = "") -> Notice | None:
    """For Corporate: every admin sees it in the app; email_to: the Corporate addresses."""
    if key and db.scalar(select(Notice.id).where(Notice.key == key)):
        return None
    to = ", ".join(a for a in (email_to or []) if a)
    n = Notice(module=module, brand_id=brand_id, location_id=location_id, user_id=None,
               kind=kind, message=message[:600], link=link, key=key, read_by=[],
               email_to=to, email_state=("pending" if email_ready() else "not set up") if to
               else "", subject=subject[:200], body=body, created_at=utcnow())
    db.add(n)
    return n


def email_addresses(db: Session, module: str, brand_id: str, location_id: str | None,
                    addresses: list[str], kind: str, subject: str, body: str,
                    key: str | None = None) -> Notice | None:
    """An email to addresses that are not people of the app (e.g. a location's own email). It
    is not shown in anyone's notices: read_by holds "*" so it never counts as unread."""
    to = ", ".join(a for a in addresses if a)
    if not to or (key and db.scalar(select(Notice.id).where(Notice.key == key))):
        return None
    n = Notice(module=module, brand_id=brand_id, location_id=location_id, user_id="-",
               kind=kind, message=subject[:600], key=key, read_by=["*"], email_to=to,
               email_state="pending" if email_ready() else "not set up", subject=subject[:200],
               body=body, created_at=utcnow())
    db.add(n)
    return n


def deliver(db: Session, limit: int = 40) -> int:
    """Send the emails and texts that are waiting. A failure is noted on the notice."""
    if not (email_ready() or text_ready()):
        return 0
    since = utcnow() - timedelta(hours=12)
    rows = list(db.scalars(select(Notice).where(
        Notice.created_at >= since,
        (Notice.email_state == "pending") | (Notice.text_state == "pending"))
        .order_by(Notice.id).limit(limit)))
    sent = 0
    for n in rows:
        u = db.get(User, n.user_id) if n.user_id and n.user_id != "-" else None
        url = app_url()
        link = f"{url}/#{n.link}" if url and n.link else url
        body = (n.body or n.message) + (f"\n\nOpen the app: {link}" if link else "")
        name = MODULE_NAMES.get(n.module, "Digital System")
        if n.email_state == "pending":
            to = n.email_to or (u.email if u else "")
            try:
                if not to:
                    raise ValueError("no address")
                send_email(to, n.subject or f"{name}: {_short(n.message, 80)}", body)
                n.email_state = "sent"
                sent += 1
            except Exception as e:  # noqa: BLE001
                log.warning("%s email not sent: %s", name, type(e).__name__)
                n.email_state = "failed"
        if n.text_state == "pending":
            try:
                send_text(mobile(u.phone or "") if u else "", f"{name}: {n.message}"
                          + (f" {link}" if link else ""))
                n.text_state = "sent"
                sent += 1
            except Exception as e:  # noqa: BLE001
                log.warning("%s text not sent: %s", name, type(e).__name__)
                n.text_state = "failed"
        db.commit()
    return sent


def _read(n: Notice, user: User) -> bool:
    return bool(n.read_at) if n.user_id else user.id in (n.read_by or [])


def notices_for(db: Session, user: User, module: str, brand_id: str | None = None,
                location_id: str | None = None, unread_only: bool = False,
                limit: int = 100, days: int = 60) -> list[Notice]:
    q = select(Notice).where(Notice.module == module,
                             Notice.created_at >= utcnow() - timedelta(days=days))
    if is_admin(user):
        q = q.where((Notice.user_id == user.id) | (Notice.user_id.is_(None)))
        if brand_id:
            q = q.where(Notice.brand_id == brand_id)
        scope = admin_brand_ids(db, user)
        if scope is not None:
            q = q.where(Notice.brand_id.in_(scope or {""}))
    else:
        q = q.where(Notice.user_id == user.id)
        if location_id:
            q = q.where((Notice.location_id == location_id) | (Notice.location_id.is_(None)))
    rows = list(db.scalars(q.order_by(Notice.created_at.desc(), Notice.id.desc()).limit(300)))
    if unread_only:
        rows = [n for n in rows if not _read(n, user)]
    return rows[:limit]


def notice_out(n: Notice, user: User) -> dict:
    return {"id": n.id, "kind": n.kind, "message": n.message, "link": n.link,
            "location_id": n.location_id, "created_at": n.created_at.isoformat(),
            "read": _read(n, user), "corporate": n.user_id is None,
            "email": n.email_state, "text": n.text_state}


def mark_read(db: Session, user: User, module: str, ids: list[int] | None,
              brand_id: str | None = None, location_id: str | None = None) -> int:
    rows = notices_for(db, user, module, brand_id, location_id, unread_only=True, limit=300)
    if ids is not None:
        rows = [n for n in rows if n.id in set(ids)]
    now = utcnow()
    for n in rows:
        if n.user_id:
            n.read_at = now
        else:
            n.read_by = list(n.read_by or []) + [user.id]
    db.commit()
    return len(rows)


def purge(db: Session, module: str, days: int) -> None:
    db.execute(delete(Notice).where(Notice.module == module,
                                    Notice.created_at < utcnow() - timedelta(days=days)))
