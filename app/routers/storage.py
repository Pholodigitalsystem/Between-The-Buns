"""How much room the saved data takes, so admins know before the database plan is full.
Nothing is ever cleared to make room: Cash Out is kept for at least cash.KEEP_YEARS."""
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..cash import KEEP_YEARS
from ..config import STORAGE_LIMIT_MB
from ..db import engine, get_db
from ..deps import require_master
from ..models import (BoFile, ClFile, ComplianceFile, InFile, MkFile, MlBlob, Photo, Record, SlFile, User,
                      utcnow)

router = APIRouter(prefix="/api", tags=["storage"])

MB = 1024 * 1024
ROW_BYTES = 4096  # a rough size for one entry with its indexes; photos are counted exactly


def database_bytes(db: Session) -> int:
    if engine.dialect.name == "postgresql":
        return int(db.scalar(text("SELECT pg_database_size(current_database())")) or 0)
    if engine.dialect.name == "sqlite":
        pages = db.scalar(text("PRAGMA page_count")) or 0
        return int(pages * (db.scalar(text("PRAGMA page_size")) or 0))
    return 0


@router.get("/storage")
def storage(admin: User = Depends(require_master), db: Session = Depends(get_db)):
    now = utcnow()
    since = now - timedelta(days=30)
    used = database_bytes(db)
    photos, photo_bytes = db.execute(select(
        func.count(Photo.id), func.coalesce(func.sum(func.length(Photo.content)), 0))).one()
    files, file_bytes = db.execute(select(
        func.count(ComplianceFile.id), func.coalesce(func.sum(ComplianceFile.size), 0))).one()
    manuals, manual_bytes = db.execute(select(
        func.count(MlBlob.id), func.coalesce(func.sum(MlBlob.size), 0))).one()
    chat, chat_bytes = db.execute(select(
        func.count(SlFile.id), func.coalesce(func.sum(SlFile.size), 0))).one()
    orders, order_bytes = db.execute(select(
        func.count(BoFile.id), func.coalesce(func.sum(BoFile.size), 0))).one()
    marketing, marketing_bytes = db.execute(select(
        func.count(MkFile.id), func.coalesce(func.sum(MkFile.size), 0))).one()
    inspection, inspection_bytes = db.execute(select(
        func.count(InFile.id), func.coalesce(func.sum(InFile.size), 0))).one()
    cleaning, cleaning_bytes = db.execute(select(
        func.count(ClFile.id), func.coalesce(func.sum(ClFile.size), 0))).one()
    photos = photos + files + manuals + chat + orders + marketing + inspection + cleaning
    photo_bytes = (photo_bytes + file_bytes + manual_bytes + chat_bytes + order_bytes + marketing_bytes
                   + inspection_bytes + cleaning_bytes)
    records = db.scalar(select(func.count(Record.id))) or 0
    first = min([t for t in (db.scalar(select(func.min(Photo.created_at))),
                             db.scalar(select(func.min(Record.created_at)))) if t] or [now])
    days = min(30.0, (now - first).total_seconds() / 86400)
    per_month = None
    if days >= 7:  # a week or more of use: estimate how fast it grows
        recent = db.scalar(select(func.coalesce(func.sum(func.length(Photo.content)), 0))
                           .where(Photo.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(ComplianceFile.size), 0))
                            .where(ComplianceFile.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(MlBlob.size), 0))
                            .where(MlBlob.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(SlFile.size), 0))
                            .where(SlFile.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(BoFile.size), 0))
                            .where(BoFile.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(MkFile.size), 0))
                            .where(MkFile.created_at >= since)) or 0
        recent += db.scalar(select(func.coalesce(func.sum(InFile.size), 0))
                            .where(InFile.created_at >= since)) or 0
        recent += (db.scalar(select(func.count(Record.id)).where(Record.created_at >= since))
                   or 0) * ROW_BYTES
        per_month = recent * 30 / days
    limit = STORAGE_LIMIT_MB * MB
    months_left = None
    if per_month:
        months_left = max(0.0, (limit - used) / per_month)
    return {"used_mb": round(used / MB, 1), "limit_mb": STORAGE_LIMIT_MB,
            "photos": photos, "photos_mb": round(photo_bytes / MB, 1), "entries": records,
            "per_month_mb": round(per_month / MB, 1) if per_month is not None else None,
            "months_left": round(months_left) if months_left is not None else None,
            "keep_years": KEEP_YEARS,
            # True/False once there is enough use to tell; None before that.
            "fits_keep_years": (months_left >= KEEP_YEARS * 12) if months_left is not None
            else None,
            "nearly_full": used >= limit * 0.8}
