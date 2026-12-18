from sqlalchemy.orm import Session

from .models import AuditLog, Location, User


def _brand_of(db: Session, admin, entity: str, entity_id: str, location_id: str | None) -> str | None:
    """The brand a change was about, so industry and brand admins see their own activity."""
    try:
        if location_id or entity == "location":
            loc = db.get(Location, location_id or entity_id) if (location_id or entity_id) else None
            if loc:
                return loc.brand_id
        if entity == "brand" and entity_id:
            return entity_id
        if entity == "person" and entity_id:
            u = db.get(User, entity_id)
            if u and u.brand_id:
                return u.brand_id
    except Exception:  # noqa: BLE001 - the log must never stop the change itself
        return None
    role = getattr(admin, "role", None)
    if role not in (None, "admin", "industry_admin"):
        return getattr(admin, "brand_id", None)
    return None


def audit(db: Session, admin, action: str, entity: str, entity_id: str = "", summary: str = "",
          old: dict | None = None, new: dict | None = None, location_id: str | None = None,
          brand_id: str | None = None) -> None:
    """Record who did what (caller commits). Never pass passwords here. The log has no way
    to be changed or deleted from the app."""
    db.add(AuditLog(admin_id=getattr(admin, "id", None), admin_name=getattr(admin, "name", "") or "",
                    action=action, entity=entity, entity_id=str(entity_id), summary=summary[:300],
                    old=old, new=new, location_id=location_id,
                    brand_id=brand_id or _brand_of(db, admin, entity, str(entity_id), location_id)))
