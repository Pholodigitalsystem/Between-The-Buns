"""Emergency Contact List rules (Phase 1 Task Management, module 9), following SOP - Emergency
Contact List Module: the categories, who sees and changes what, the call order, the service call
log's flags and the alerts.

Who can do what at a location where the module is on:
- staff: the safety steps, the 911 banner and the after-hours list only (no contacts);
- supervisors, and staff the manager assigns as supervisor ("assigned"): the contact list, call,
  text or email a contact and log the call;
- managers: also add, change and reorder the location's contacts, mark one inactive, confirm the
  numbers, see costs and add the job date, cost and invoice photo;
- owners: also the location's own categories, columns, the landlord's responsibilities note and
  the after-hours list;
- admins (Corporate): everything at every location, plus the franchise-wide defaults, categories
  and columns for every location of a brand.
Accountants have no access.
"""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .deps import is_admin, my_location_ids
from .models import (EcAlert, EcCall, EcAttempt, EcCategory, EcContact, EcPlace, EcSettings,
                     EcViewer, Location, User, UserLocation, utcnow)
from .phase1 import is_on, role_may_use

MODULE = "emergency_contacts"
MAX_CONTACTS = 3            # 2 to 3 for each category (SOP section 18)
VERIFY_DAYS = 182           # every 6 months
OVERDUE_DAYS = 14           # then the owner is told as well
FLAG_AFTER = 2              # not reached twice in a row: flagged for review
SEVERAL_LOCATIONS = 2       # a default flagged at this many locations: Corporate is told
RANKS = ["Primary", "Backup 1", "Backup 2"]
OUTCOMES = {"reached": "Reached", "no_answer": "No answer", "booked": "Booked",
            "not_available": "Not available"}
NOT_REACHED = {"no_answer", "not_available"}
METHODS = {"call": "Call", "text": "Text", "email": "Email"}
FIELD_KINDS = {"text": "Text", "phone": "Phone number", "email": "Email", "date": "Date",
               "photo": "Photo"}
ROLE_NAMES = {"admin": "Admin (Corporate)", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "assigned": "Assigned supervisor", "staff": "Staff"}

GROUPS = ["Repairs", "Scheduled services", "Utilities, building and insurance", "Systems",
          "Officials and corporate", "Added categories"]

# (key, name, typical use, group). Sections 4 and 13.
_BUILT_IN = [
    ("plumber", "Plumber", "Leaks, blocked drains, no hot water", 0),
    ("hvac", "HVAC and refrigeration",
     "Heating, cooling, cooler or freezer not holding temperature", 0),
    ("electrician", "Electrician", "Power loss in the building, tripped breakers, equipment wiring", 0),
    ("handyman", "Handyman", "Small repairs, doors, shelves, fixtures", 0),
    ("roofing", "Roofing", "Roof leaks, storm damage", 0),
    ("locksmith", "Locksmith and glass repair", "Lockouts, broken doors and windows after a break-in", 0),
    ("restoration", "Water damage and restoration", "Floods and fire clean-up", 0),
    ("snow", "Snow removal and parking lot", "Locations with a winter contract", 0),
    ("hood_cleaning", "Hood cleaning", "Scheduled cleaning and inspection, urgent grease build-up", 1),
    ("fire_safety", "Fire safety services",
     "Extinguishers, fire suppression system, alarm and annual reports", 1),
    ("grease_trap", "Grease trap cleaning", "Scheduled pump-out, overflow or smell", 1),
    ("used_oil", "Used oil pick up", "Fryer oil collection, full container", 1),
    ("pest_control", "Pest control", "Scheduled service, urgent sighting", 1),
    ("linen", "Linen provider", "Deliveries, missed pick-up, account questions", 1),
    ("garbage", "Garbage and recycling", "Missed pick-up, extra bin, bin repair", 1),
    ("power_utility", "Power utility (outage line)", "Power outage", 2),
    ("gas_utility", "Gas utility (emergency line)", "Gas smell or gas leak", 2),
    ("water_utility", "Water utility", "Water main break, no water", 2),
    ("landlord", "Landlord or property manager",
     "Roof, building structure, parking lot, shared walls, common areas", 2),
    ("insurance", "Insurance claims line", "Report a flood, fire or break-in fast", 2),
    ("internet", "Internet provider", "Outage, slow connection", 3),
    ("phone", "Phone provider", "Phone line not working", 3),
    ("pos", "POS support (MYR)", "POS not working", 3),
    ("debit", "Debit machine support", "Debit machine not working", 3),
    ("delivery", "Delivery platform support", "Uber Eats, Skip The Dishes and DoorDash support lines", 3),
    ("security", "Security system", "Alarm, camera or door sensor problems", 3),
    ("health_inspector", "Public health inspector", "Inspections and food safety questions", 4),
    ("fire_dept", "Fire department (non-emergency)", "Non-emergency questions and inspections", 4),
    ("corporate", "Corporate support", "The franchisor's office number", 4),
]
CATEGORIES = [{"key": k, "name": n, "use": u, "group": GROUPS[g], "custom": False,
               "ranked": k != "delivery"} for k, n, u, g in _BUILT_IN]
BY_KEY = {c["key"]: c for c in CATEGORIES}
# Compliance Folder safety services that show this list's Primary contact (SOP section 10).
COMPLIANCE_SERVICES = {"fire_safety": "fire_safety", "hood_cleaning": "hood_cleaning",
                       "grease_trap": "grease_trap"}


# ----------------------------------------------------------------------------- who can do what

def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on."""
    if not role_may_use(user, MODULE) or user.role == "accountant":
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def assigned_ids(db: Session, location_id: str) -> set[str]:
    return set(db.scalars(select(EcViewer.user_id).where(EcViewer.location_id == location_id)))


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    """ids: the person's location_ids(), when the caller already has them."""
    if location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_admin(user):
        return "admin"
    if user.role in ("owner", "manager", "supervisor"):
        return user.role
    if user.role == "staff":
        return "assigned" if user.id in assigned_ids(db, location_id) else "staff"
    return None


def sees_contacts(role: str | None) -> bool:
    return role in ("admin", "owner", "manager", "supervisor", "assigned")


def edits(role: str | None) -> bool:
    """Add, change and reorder contacts, see costs (managers and up)."""
    return role in ("admin", "owner", "manager")


def owns(role: str | None) -> bool:
    return role in ("admin", "owner")


def people_at(db: Session, location_id: str) -> list[User]:
    return list(db.scalars(select(User).join(UserLocation, UserLocation.user_id == User.id)
                           .where(UserLocation.location_id == location_id, User.active.is_(True))
                           .order_by(User.name)))


# ----------------------------------------------------------------------------- categories

def custom_categories(db: Session, loc: Location) -> list[EcCategory]:
    return list(db.scalars(select(EcCategory).where(
        EcCategory.brand_id == loc.brand_id, EcCategory.active.is_(True),
        (EcCategory.location_id.is_(None)) | (EcCategory.location_id == loc.id))
        .order_by(EcCategory.name)))


def categories_for(db: Session, loc: Location) -> list[dict]:
    out = [dict(c) for c in CATEGORIES]
    for c in custom_categories(db, loc):
        out.append({"key": f"c:{c.id}", "name": c.name, "use": c.use, "group": GROUPS[-1],
                    "custom": True, "ranked": True, "id": c.id,
                    "scope": "location" if c.location_id else "brand"})
    return out


def category_name(db: Session, key: str) -> str:
    if key in BY_KEY:
        return BY_KEY[key]["name"]
    if key.startswith("c:"):
        c = db.get(EcCategory, key[2:])
        if c:
            return c.name
    return key


def valid_category(db: Session, loc: Location, key: str) -> bool:
    if key in BY_KEY:
        return True
    if not key.startswith("c:"):
        return False
    c = db.get(EcCategory, key[2:])
    return bool(c and c.active and c.brand_id == loc.brand_id
                and c.location_id in (None, loc.id))


def ranked_category(key: str) -> bool:
    return BY_KEY.get(key, {}).get("ranked", True)


# ----------------------------------------------------------------------------- call order

def place_for(db: Session, location_id: str, contact_id: str) -> EcPlace:
    p = db.scalar(select(EcPlace).where(EcPlace.location_id == location_id,
                                        EcPlace.contact_id == contact_id))
    if not p:
        p = EcPlace(location_id=location_id, contact_id=contact_id, hidden=False, fails=0)
        db.add(p)
        db.flush()
    return p


def contact_list(db: Session, loc: Location, category: str | None = None,
                 include_hidden: bool = False) -> list[tuple[EcContact, EcPlace | None]]:
    """The location's active contacts (its own, then the brand's defaults), in call order.
    With no category: every category, each in its own order."""
    q = select(EcContact).where(EcContact.brand_id == loc.brand_id, EcContact.active.is_(True),
                                (EcContact.location_id == loc.id) | (EcContact.location_id.is_(None)))
    if category:
        q = q.where(EcContact.category == category)
    contacts = list(db.scalars(q))
    places = {p.contact_id: p for p in db.scalars(select(EcPlace).where(
        EcPlace.location_id == loc.id, EcPlace.contact_id.in_([c.id for c in contacts] or [""])))}
    rows = [(c, places.get(c.id)) for c in contacts]
    if not include_hidden:
        rows = [(c, p) for c, p in rows if not (p and p.hidden and not c.location_id)]

    def order(cp):
        c, p = cp
        has = p is not None and p.position is not None
        # Positions the owner set come first; then the location's own contacts above defaults.
        return (c.category, 0 if has else 1, p.position if has else 0,
                0 if c.location_id else 1, c.created_at)
    rows.sort(key=order)
    return rows


def write_order(db: Session, location_id: str, contact_ids: list[str]) -> None:
    for n, cid in enumerate(contact_ids):
        place_for(db, location_id, cid).position = n


def put_new_contact_in_order(db: Session, loc: Location, c: EcContact) -> None:
    """A new contact of the location goes right after its other own contacts; with none, above
    the defaults (SOP 6.2). This keeps an order the owner set by hand."""
    listed = contact_list(db, loc, c.category)
    if not any(p for _, p in listed if p and p.position is not None):
        return  # no order set by hand: the natural order already does this
    rows = [x for x, _ in listed if x.id != c.id]
    own = [i for i, x in enumerate(rows) if x.location_id]
    at = own[-1] + 1 if own else 0
    ids = [x.id for x in rows]
    ids.insert(at, c.id)
    write_order(db, loc.id, ids)


def rank_name(i: int, category: str) -> str:
    if not ranked_category(category):
        return ""
    return RANKS[i] if i < len(RANKS) else "Extra"


def primary(db: Session, loc: Location, category: str) -> EcContact | None:
    rows = contact_list(db, loc, category)
    return rows[0][0] if rows else None


# ----------------------------------------------------------------------------- alerts

def alert(db: Session, brand_id: str, location_id: str | None, audience: list[str], kind: str,
          message: str, contact_id: str | None = None, call_id: str | None = None,
          key: str | None = None) -> None:
    if key and db.scalar(select(EcAlert.id).where(EcAlert.key == key)):
        return
    db.add(EcAlert(brand_id=brand_id, location_id=location_id, audience=audience, kind=kind,
                   message=message[:400], contact_id=contact_id, call_id=call_id, key=key,
                   read_by=[]))
    db.flush()


def alert_visible(a: EcAlert, role: str | None) -> bool:
    if role == "admin":
        return True
    if a.location_id is None:
        return False  # for Corporate
    return (role == "owner" and "owner" in a.audience) or \
        (role == "manager" and "manager" in a.audience)


def verify_due(c: EcContact) -> date:
    return (c.last_verified_at or c.created_at).date() + timedelta(days=VERIFY_DAYS)


def refresh(db: Session, loc: Location) -> None:
    """Make the verification alerts that have come due (there is no timer: this runs when the
    module is opened). The location's own contacts go to its manager, then also its owner when
    overdue; the brand's defaults go to Corporate."""
    today = date.today()
    for c, _ in contact_list(db, loc):
        due = verify_due(c)
        if due > today:
            continue
        what = f"{c.company} ({category_name(db, c.category)})"
        if c.location_id:
            alert(db, c.brand_id, loc.id, ["manager"], "verify",
                  f"Verification due at {loc.name}: {what}. Check that the numbers still work and "
                  f"confirm.", c.id, key=f"verify:{c.id}:{due}")
            if today >= due + timedelta(days=OVERDUE_DAYS):
                alert(db, c.brand_id, loc.id, ["manager", "owner"], "overdue",
                      f"Overdue for verification at {loc.name}: {what}, due {due}.", c.id,
                      key=f"overdue:{c.id}:{due}")
        else:
            alert(db, c.brand_id, None, ["admin"], "verify",
                  f"Verification due for the franchise-wide default {what}. Check that the "
                  f"numbers still work and confirm.", c.id, key=f"verify:{c.id}:{due}")


def affected_locations(db: Session, c: EcContact) -> list[Location]:
    """For a franchise-wide default: the brand's open locations where the module is on and the
    default is not hidden."""
    hidden = set(db.scalars(select(EcPlace.location_id).where(EcPlace.contact_id == c.id,
                                                              EcPlace.hidden.is_(True))))
    locs = db.scalars(select(Location).where(Location.brand_id == c.brand_id,
                                             Location.archived.is_(False)))
    return [l for l in locs if l.id not in hidden and is_on(db, l.id, MODULE)]


def default_changed(db: Session, c: EcContact, what: str) -> None:
    """SOP section 11: owners of the affected locations are told."""
    for l in affected_locations(db, c):
        alert(db, c.brand_id, l.id, ["owner"], "default_changed",
              f"Corporate {what} the franchise-wide {category_name(db, c.category)} contact "
              f"{c.company}. It shows at {l.name}.", c.id)


def after_attempt(db: Session, loc: Location, call: EcCall, att: EcAttempt) -> None:
    """Keep the contact's not-reached count, flag it for review, and tell the manager and the
    owner when every contact in the category was tried and none was reached."""
    c = db.get(EcContact, att.contact_id) if att.contact_id else None
    cname = category_name(db, call.category)
    if c:
        c.last_used_at = att.at
        p = place_for(db, loc.id, c.id)
        if att.outcome in NOT_REACHED:
            p.fails = (p.fails or 0) + 1
            if p.fails >= FLAG_AFTER and not p.flagged_at:
                p.flagged_at = utcnow()
                alert(db, loc.brand_id, loc.id, ["manager", "owner"], "flagged",
                      f"Flagged for review at {loc.name}: {c.company} ({cname}) was not reached "
                      f"{p.fails} times in a row.", c.id, call.id)
                if not c.location_id:
                    flagged = len(list(db.scalars(select(EcPlace.id).where(
                        EcPlace.contact_id == c.id, EcPlace.flagged_at.is_not(None)))))
                    if flagged >= SEVERAL_LOCATIONS:
                        alert(db, loc.brand_id, None, ["admin"], "default_flagged",
                              f"The franchise-wide {cname} contact {c.company} is flagged for "
                              f"review at {flagged} locations.", c.id,
                              key=f"default_flagged:{c.id}:{flagged}")
        else:
            p.fails = 0
    if call.all_failed or not ranked_category(call.category):
        return
    tries = list(db.scalars(select(EcAttempt).where(EcAttempt.call_id == call.id)))
    if any(t.outcome not in NOT_REACHED for t in tries):
        return
    tried = {t.contact_id for t in tries}
    listed = [x.id for x, _ in contact_list(db, loc, call.category)]
    if listed and all(i in tried for i in listed):
        call.all_failed = True
        alert(db, loc.brand_id, loc.id, ["manager", "owner"], "all_failed",
              f"No {cname} contact could be reached at {loc.name}"
              f"{': ' + call.problem[:120] if call.problem else ''}. All {len(listed)} were tried.",
              call_id=call.id, key=f"all_failed:{call.id}")


def settings_for(db: Session, location_id: str) -> EcSettings:
    s = db.get(EcSettings, location_id)
    if not s:
        s = EcSettings(location_id=location_id, responsibilities="", after_hours=[])
        db.add(s)
        db.flush()
    return s
