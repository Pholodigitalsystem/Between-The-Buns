"""Phase 1 Task Management: which module is turned on at which location (admins only)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import admin_brand_ids, current_admin, current_user, is_admin, my_location_ids
from ..models import BRAND_WIDE_ROLES, Brand, Location, LocationModule, User, utcnow
from .industries import task_management_brand_ids, task_management_industry
from ..phase1 import BY_KEY, PHASES, enabled_map, role_may_use

router = APIRouter(prefix="/api/task-management", tags=["task management"])


class Switch(BaseModel):
    enabled: bool


@router.get("")
def overview(brand_id: str = "", phase: int = 1, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """Admins: one brand at a time (brand_id), every module and where it is on.
    Everyone else: only the modules on at their own locations.
    phase 1: Task Management (14 modules); phase 2: Inventory Management (1 module)."""
    if phase not in PHASES:
        raise HTTPException(404, "Unknown phase")
    ph, phase_modules = PHASES[phase]
    brands = []
    if is_admin(user):
        scope = admin_brand_ids(db, user)
        tm = task_management_brand_ids(db)
        brands = [{"id": b.id, "name": b.name} for b in db.scalars(
            select(Brand).where(Brand.archived.is_(False)).order_by(Brand.name))
            if (scope is None or b.id in scope) and b.id in tm]
        if brand_id not in {b["id"] for b in brands}:
            brand_id = brands[0]["id"] if brands else ""
        ids = my_location_ids(db, user, brand_id) if brand_id else []
    elif user.role in BRAND_WIDE_ROLES:
        # The social media team and Corporate inspectors work for every open location of their
        # brand (in Marketing, or in Inspection, only)
        ids = list(db.scalars(select(Location.id).where(Location.brand_id == user.brand_id,
                                                        Location.archived.is_(False))))
    else:
        ids = my_location_ids(db, user)
    locs = list(db.scalars(select(Location).where(Location.id.in_(ids))
                           .order_by(Location.city, Location.name))) if ids else []
    on = enabled_map(db)
    mods = []
    for m in phase_modules:
        where = sorted(on.get(m["key"], set()) & set(ids))
        if not is_admin(user) and (not where or not role_may_use(user, m["key"])):
            continue
        mods.append({**m, "location_ids": where})
    return {"phase": ph, "can_set_up": is_admin(user), "industry": task_management_industry(db), "modules": mods, "brands": brands,
            "brand_id": brand_id if is_admin(user) else user.brand_id,
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "status": l.status}
                          for l in locs]}


class Switches(BaseModel):
    """Turn several modules on or off at several locations at once."""
    modules: list[str]
    location_ids: list[str]
    enabled: bool


def _set(db: Session, admin: User, module: str, location_id: str, enabled: bool) -> bool:
    """Turn one module on or off at one location. True if something changed."""
    m = BY_KEY.get(module)
    if not m:
        raise HTTPException(404, "Unknown module")
    if not m["ready"]:
        raise HTTPException(409, f"{m['name']} is waiting for its SOP "
                                 "and cannot be turned on yet")
    loc = db.get(Location, location_id)
    if not loc or location_id not in my_location_ids(db, admin):
        raise HTTPException(404, "Location not found")
    if enabled and loc.brand_id not in task_management_brand_ids(db):
        raise HTTPException(409, f"Task Management is for {task_management_industry(db)} brands only. "
                                 "This industry's modules will be built from its own SOPs.")
    row = db.scalar(select(LocationModule).where(LocationModule.location_id == loc.id,
                                                 LocationModule.module == module))
    if row and row.enabled == enabled:
        return False
    if not row:
        if not enabled:
            return False
        row = LocationModule(location_id=loc.id, module=module)
        db.add(row)
    row.enabled, row.changed_at, row.changed_by = enabled, utcnow(), admin.id
    audit(db, admin, "module_on" if enabled else "module_off", "location", loc.id,
          f"{m['name']} turned {'on' if enabled else 'off'} at {loc.name}")
    db.flush()
    return True


@router.put("/switches")
def switches(body: Switches, admin: User = Depends(current_admin), db: Session = Depends(get_db)):
    """A whole brand (every location) or a whole location (every module) in one go."""
    if not body.modules or not body.location_ids:
        raise HTTPException(422, "Choose at least one module and one location")
    if len(body.modules) * len(body.location_ids) > 5000:
        raise HTTPException(422, "Too many at once")
    changed = 0
    for module in dict.fromkeys(body.modules):
        for loc_id in dict.fromkeys(body.location_ids):
            changed += _set(db, admin, module, loc_id, body.enabled)
    db.commit()
    return {"changed": changed, "enabled": body.enabled}


@router.put("/{module}/{location_id}")
def switch(module: str, location_id: str, body: Switch, admin: User = Depends(current_admin),
           db: Session = Depends(get_db)):
    _set(db, admin, module, location_id, body.enabled)
    db.commit()
    return {"module": module, "location_id": location_id, "enabled": body.enabled}
