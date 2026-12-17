from sqlalchemy.orm import Session

from .models import AuditLog


def audit(db: Session, admin, action: str, entity: str, entity_id: str = "", summary: str = "",
          old: dict | None = None, new: dict | None = None, location_id: str | None = None) -> None:
    """Record who did what (caller commits). Never pass passwords here. The log has no way
    to be changed or deleted from the app."""
    db.add(AuditLog(admin_id=getattr(admin, "id", None), admin_name=getattr(admin, "name", "") or "",
                    action=action, entity=entity, entity_id=str(entity_id), summary=summary[:300],
                    old=old, new=new, location_id=location_id))
