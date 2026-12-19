"""Inspection rules (Phase 1 Task Management), following SOP - Inspection Module: In-House and
Corporate Surprise Inspections.

Who can do what (SOP 4):
- staff: no access to inspections; they only see the corrective actions given to them by name;
- supervisors: do in-house inspections when Corporate allows it for the template, and see their
  own inspections (and actions given to them);
- managers: do in-house inspections when allowed, see every inspection and action of their
  location, assign corrective actions and add a correction note to an in-house inspection;
- owners: see every inspection, result and ranking of their locations, and add their own
  in-house templates when Corporate allows it;
- Corporate (admins): templates and locking, who may do each in-house template, surprise
  inspections, scoring, ranking and every setting; every location's results;
- Corporate inspectors (role "inspector", one login each): do the surprise inspections of their
  brand and enter the scores. Nothing else.
A location never sees a planned surprise inspection and cannot start or delete one. In-house
inspections have no score and never count in the ranking. Records and photos: 2 years (SOP 14.5).
"""
import calendar
import logging
import os
import re
import secrets
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from . import notices
from .branding import prefix
from .checklist import local_now
from . import corporate as corp
from .deps import admin_brand_ids, is_admin, my_location_ids
from .models import (Brand, InAction, InAnswer, InFile, InInspection, InRanking, InSettings,
                     InTemplate, InTemplateVersion, Location, LocationModule, User,
                     UserLocation, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.inspection")

MODULE = "inspection"
KEEP_DAYS = 731
MAX_FILE_BYTES = 4 * 1024 * 1024
ROLE_NAMES = {"admin": "Corporate", "inspector": "Corporate inspector", "owner": "Owner",
              "manager": "Manager", "supervisor": "Supervisor", "staff": "Staff"}
USES = {"reference": "Kept for reference", "inhouse": "In-house inspection",
        "surprise": "Corporate surprise inspection"}
WHO = {"manager": "Managers only", "supervisor": "Supervisors only",
       "either": "Managers or supervisors"}
ANSWERS = {"pnf": "Pass, Needs attention or Fail", "ypn": "Yes, Partial or No",
           "rating": "Rating from 1 to 5", "number": "A number"}
VALUES = {"pnf": {"pass": "Pass", "attention": "Needs attention", "fail": "Fail"},
          "ypn": {"yes": "Yes", "partial": "Partial", "no": "No"},
          "rating": {str(n): str(n) for n in range(1, 6)}}
LEVELS = {"ok": "Pass", "attention": "Needs attention", "fail": "Fail", "na": "Not applicable"}
NEEDS = {"required": "Required", "optional": "Optional", "none": "Not needed"}
PRIORITIES = {"low": "Low", "normal": "Normal", "high": "High", "urgent": "Urgent"}
STATUSES = {"planned": "Planned", "draft": "In progress", "submitted": "Submitted",
            "expired": "Not finished in time", "cancelled": "Cancelled"}
ACTION_STATUSES = {"open": "Open", "fixed": "Fixed, waiting for the manager", "closed": "Closed"}
VIEWS = {"full": "The full ranking", "own": "Only its own position",
         "top": "Only the top locations", "none": "Nothing"}
PERIODS = {"month": "Month", "quarter": "Quarter", "year": "Year"}
COLORS = ("green", "yellow", "red")
DEFAULT_AREAS = ["Environment", "Product", "Service", "Management"]
DEFAULT_BANDS = [{"min": 90, "name": "Excellent", "color": "green"},
                 {"min": 80, "name": "Good", "color": "green"},
                 {"min": 70, "name": "Needs improvement", "color": "yellow"},
                 {"min": 0, "name": "Failing", "color": "red"}]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
_ID = re.compile(r"^[a-z0-9]{4,20}$")


class InError(ValueError):
    """Something the person can fix (shown as it is)."""


# ----------------------------------------------------------------------------- ready-made templates
# SOP 5: kept for reference and to pick from. (area, point, critical, what good looks like)

_E, _P, _S, _M = DEFAULT_AREAS
BUILTIN = [
    ("full", "Full restaurant inspection", "All four areas", "surprise", [
        (_E, "Exterior, parking lot and entrance are clean and free of litter", False, ""),
        (_E, "Signage is lit, clean and undamaged", False, ""),
        (_E, "Dining room tables, chairs and floors are clean", False, ""),
        (_E, "Restrooms are clean, stocked and checked on schedule", False, "Soap, paper and a signed check sheet"),
        (_E, "Kitchen surfaces, floors and walls are clean", False, ""),
        (_E, "No sign of pests inside or outside", True, "No droppings, live or dead insects; pest log up to date"),
        (_E, "Equipment is in good repair and working", False, ""),
        (_E, "Lighting, music and room temperature are right for guests", False, ""),
        (_P, "Food looks, tastes and is portioned to the brand standard", False, "Plated as shown in the manual"),
        (_P, "Hot food is held at 60 °C or above, cold food at 4 °C or below", True, ""),
        (_P, "All food is labelled and dated, nothing past its date", True, ""),
        (_P, "Storage: raw below ready-to-eat, off the floor, first in first out", True, ""),
        (_P, "Allergen information is available and allergen orders are handled safely", True, ""),
        (_S, "Guests are greeted within 30 seconds", False, ""),
        (_S, "Orders are accurate and served within the target time", False, ""),
        (_S, "Staff are friendly, in uniform and well groomed", False, ""),
        (_S, "Staff suggest add-ons and promotions", False, ""),
        (_S, "Complaints are handled politely and quickly", False, ""),
        (_M, "The schedule is posted and the shift is staffed to plan", False, ""),
        (_M, "Today's checklists are done", False, ""),
        (_M, "Temperature and cash out logs are complete", True, ""),
        (_M, "Compliance documents are current (licences, food safety certificates)", True, ""),
        (_M, "Staff training records are up to date", False, ""),
        (_M, "Ordering and waste are tracked", False, ""),
    ]),
    ("food_safety", "Food safety and cleanliness", "Storage, temperatures, labels, sanitizing, pests",
     "inhouse", [
         (_P, "Walk-in and reach-in coolers are at 4 °C or below", True, ""),
         (_P, "Freezers are at -18 °C or below", True, ""),
         (_P, "Hot holding is at 60 °C or above", True, ""),
         (_P, "Every item is labelled with the product and the date", True, "Label: item, prep date, use-by date"),
         (_P, "Nothing is past its use-by date", True, ""),
         (_P, "Raw meat is stored below ready-to-eat food", True, ""),
         (_P, "Food is stored off the floor and covered", False, ""),
         (_E, "Sanitizer buckets are at the right strength (test strip checked)", True, ""),
         (_E, "Hand sinks are stocked with soap and paper towels, and not blocked", True, ""),
         (_E, "Cutting boards and utensils are clean and in good condition", False, ""),
         (_E, "Dish machine reaches the right temperature or sanitizer level", False, ""),
         (_E, "No sign of pests; pest control log up to date", True, ""),
         (_E, "Garbage area is clean and bins are closed", False, ""),
     ]),
    ("kitchen", "Kitchen and back of house", "Equipment, prep, plating, line standards", "reference", [
        (_E, "Grill, fryers and flat-top are clean and working", False, ""),
        (_E, "Hood filters are clean", False, ""),
        (_E, "Fryer oil is changed on schedule", False, ""),
        (_E, "Small equipment is clean and stored properly", False, ""),
        (_P, "Prep is done to the prep list and recipes", False, ""),
        (_P, "Burgers are cooked to the safe internal temperature", True, ""),
        (_P, "Plating matches the manual", False, "As in the plating guide"),
        (_P, "The line is stocked and organized before the rush", False, ""),
        (_P, "Gloves and utensils are used for ready-to-eat food", True, ""),
    ]),
    ("foh", "Dining room and front of house", "Cleanliness, ambience, service, restrooms", "reference", [
        (_E, "Entrance doors and windows are clean", False, ""),
        (_E, "Tables, chairs and booths are clean and wiped", False, ""),
        (_E, "Floors are clean and dry", False, ""),
        (_E, "Condiment and drink station is clean and stocked", False, ""),
        (_E, "Restrooms are clean and stocked", False, ""),
        (_E, "Music volume, lighting and temperature are right", False, ""),
        (_S, "Menu boards and promotions are current", False, ""),
        (_S, "Staff check on guests and clear tables quickly", False, ""),
    ]),
    ("guest", "Guest experience (service check)", "Greeting, speed, accuracy, friendliness, upsell",
     "reference", [
         (_S, "Greeted within 30 seconds of arriving", False, ""),
         (_S, "Order taken in a friendly, clear way", False, ""),
         (_S, "Add-on or promotion suggested", False, ""),
         (_S, "Order ready within the target time", False, ""),
         (_S, "Order was accurate", False, ""),
         (_S, "Food was hot, fresh and looked like the menu", False, ""),
         (_S, "Thanked and invited back", False, ""),
     ]),
    ("delivery", "Delivery and takeout", "Packaging, order accuracy, handoff, tablets", "reference", [
        (_S, "Orders are packed in branded, sealed packaging", False, "Sealed bag with a tamper sticker"),
        (_S, "Orders are checked against the ticket before they leave", False, ""),
        (_P, "Hot and cold items are packed apart", False, ""),
        (_S, "Sauces, cutlery and napkins are included as ordered", False, ""),
        (_S, "Drivers and guests are handed orders quickly at the pickup area", False, ""),
        (_M, "Delivery tablets are on, charged and accepting orders", False, ""),
        (_M, "Menu items out of stock are turned off on the apps", False, ""),
    ]),
    ("management", "Management and paperwork", "Schedules, logs, checklists, records, training",
     "reference", [
         (_M, "The schedule is posted at least a week ahead", False, ""),
         (_M, "Opening, mid-shift and closing checklists are done and reviewed", False, ""),
         (_M, "Temperature logs are complete", True, ""),
         (_M, "Cash outs are done and approved", False, ""),
         (_M, "Compliance documents are current", True, ""),
         (_M, "Staff training records are complete", False, ""),
         (_M, "The shift log is used and handovers are acknowledged", False, ""),
         (_M, "Waste and staff meals are recorded", False, ""),
     ]),
    ("health_prep", "Health inspector preparation", "A mock inspection before the real visit", "reference", [
        (_M, "Food handler certificates are current and on file", True, ""),
        (_M, "The food premises permit is posted", True, ""),
        (_P, "Cold holding at 4 °C or below", True, ""),
        (_P, "Hot holding at 60 °C or above", True, ""),
        (_P, "Food is labelled, dated and stored correctly", True, ""),
        (_E, "Hand sinks are stocked and used only for hands", True, ""),
        (_E, "Sanitizer is at the right strength", True, ""),
        (_E, "No sign of pests", True, ""),
        (_E, "Thermometers are on hand and calibrated", False, ""),
        (_E, "Walls, floors and ceilings are in good repair", False, ""),
    ]),
    ("open_close", "Opening and closing audit", "A spot check of opening and closing standards",
     "reference", [
         (_M, "The opening checklist was completed on time", False, ""),
         (_P, "Prep is ready before opening", False, ""),
         (_E, "Dining room and restrooms are ready before opening", False, ""),
         (_M, "The closing checklist was completed", False, ""),
         (_E, "Equipment is off, cleaned and covered at close", False, ""),
         (_E, "Floors are swept and mopped at close", False, ""),
         (_M, "Doors are locked and the alarm is set", True, ""),
     ]),
]


def new_id() -> str:
    return secrets.token_hex(5)


def builtin_content(points: list[tuple]) -> dict:
    areas: dict[str, dict] = {}
    for area, text, critical, good in points:
        a = areas.setdefault(area, {"id": new_id(), "name": area, "weight": 1, "points": []})
        a["points"].append(blank_point(text, critical=critical, good=good))
    order = {n: i for i, n in enumerate(DEFAULT_AREAS)}
    return {"areas": sorted(areas.values(), key=lambda a: order.get(a["name"], 9))}


def blank_point(text: str, **kw) -> dict:
    critical = bool(kw.get("critical"))
    return {"id": new_id(), "text": text, "answer": "pnf", "critical": critical,
            "photo": "optional", "comment": "optional", "good": kw.get("good") or "",
            "good_photo_id": None, "points": 2 if critical else 1, "weight": 1, "min": None,
            "max": None, "unit": "", "manual_id": None, "locked": False}


# ----------------------------------------------------------------------------- who

def is_inspector(user: User) -> bool:
    """A Corporate inspector, or a Corporate team member given Edit on inspections."""
    return user.role == "inspector" or corp.module_role(user, MODULE) == "inspector"


def is_corp(user: User) -> bool:
    """Corporate here: an admin, or a Corporate team member given Full on inspections."""
    return is_admin(user) or corp.module_role(user, MODULE) == "admin"


def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on (none for admins and inspectors, who work
    by brand)."""
    if is_corp(user) or is_inspector(user) or user.role == "corporate" or not role_may_use(user, MODULE) \
            or user.role in ("accountant", "social_media"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def brand_locations(db: Session, brand_id: str) -> list[Location]:
    """The brand's open locations where Inspection is on."""
    on = set(db.scalars(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))))
    return [loc for loc in db.scalars(select(Location).where(
        Location.brand_id == brand_id, Location.archived.is_(False)).order_by(Location.name))
        if loc.id in on]


def brand_ids(db: Session, user: User) -> list[str]:
    if is_inspector(user) or (is_corp(user) and not is_admin(user)):
        b = db.get(Brand, user.brand_id) if user.brand_id else None
        return [b.id] if b and not b.archived and brand_locations(db, b.id) else []
    if not is_admin(user):
        return []
    scope = admin_brand_ids(db, user)
    return [b.id for b in db.scalars(select(Brand).where(Brand.archived.is_(False))
                                     .order_by(Brand.name)) if (scope is None or b.id in scope) and brand_locations(db, b.id)]


def brand_role(db: Session, user: User, brand_id: str) -> str | None:
    if brand_id not in brand_ids(db, user):
        return None
    return "admin" if is_corp(user) else "inspector"


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    return user.role if user.role in ("owner", "manager", "supervisor", "staff") else None


def sees_all(role: str | None) -> bool:
    """Every inspection and action of the location (SOP 4)."""
    return role in ("admin", "owner", "manager")


def people_at(db: Session, location_id: str, roles: tuple | None = None) -> list[User]:
    q = (select(User).join(UserLocation, UserLocation.user_id == User.id)
         .where(UserLocation.location_id == location_id, User.active.is_(True)))
    if roles:
        q = q.where(User.role.in_(roles))
    return list(db.scalars(q.order_by(User.name)))


def managers_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("manager",))


def owners_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("owner",))


def leaders_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("manager", "owner"))


def inspectors_of(db: Session, brand_id: str) -> list[User]:
    return list(db.scalars(select(User).where(User.brand_id == brand_id, User.active.is_(True),
                                              User.role == "inspector").order_by(User.name)))


def allowed_roles(who: str) -> tuple:
    return {"manager": ("manager",), "supervisor": ("supervisor",)}.get(who, ("manager", "supervisor"))


def who_name(user: User | None) -> str:
    return (user.name or user.email) if user else "Corporate"


# ----------------------------------------------------------------------------- settings

def settings(db: Session, brand_id: str) -> InSettings:
    st = db.get(InSettings, brand_id)
    if not st:
        st = InSettings(brand_id=brand_id, areas=list(DEFAULT_AREAS), scoring=True,
                        bands=[dict(b) for b in DEFAULT_BANDS], ranking=False,
                        ranking_period="quarter", ranking_min=0, ranking_view="own",
                        ranking_top=3, ranking_publish="manual", reward="", surprise_months=0,
                        owners_add=False, due_day=0, remind_days=7, draft_hours=24,
                        plan_below=70, action_days=7, emails=[], next_number=1, seeded=False)
        db.add(st)
        db.flush()
    if not st.seeded:
        st.seeded = True
        if not db.scalar(select(InTemplate.id).where(InTemplate.brand_id == brand_id).limit(1)):
            for n, (key, name, about, use, points) in enumerate(BUILTIN):
                t = InTemplate(brand_id=brand_id, name=name, about=about, use=use, who="either",
                               monthly=use == "inhouse", builtin=key, location_ids=[],
                               content=builtin_content(points), version=1,
                               created_by_name="Ready-made", updated_by_name="Ready-made",
                               created_at=utcnow() + timedelta(microseconds=n))
                db.add(t)
                db.flush()
                db.add(InTemplateVersion(template_id=t.id, number=1, name=t.name, rules=rules_of(t),
                                         content=t.content, changes=["Ready-made template"],
                                         by_name="Ready-made"))
        db.flush()
    return st


def next_number(db: Session, brand_id: str) -> str:
    settings(db, brand_id)
    n = db.execute(update(InSettings).where(InSettings.brand_id == brand_id)
                   .values(next_number=InSettings.next_number + 1)
                   .returning(InSettings.next_number)).scalar_one() - 1
    return f"{prefix(db, brand_id)}-I{n:04d}"


def clean_bands(raw: list) -> list[dict]:
    out = []
    for b in raw or []:
        name = str(b.get("name") or "").strip()[:40]
        if not name:
            continue
        try:
            low = max(0, min(100, int(float(b.get("min") or 0))))
        except (TypeError, ValueError):
            raise InError(f'Grade band "{name}": the lowest score must be a number from 0 to 100') from None
        color = b.get("color") if b.get("color") in COLORS else "yellow"
        out.append({"min": low, "name": name, "color": color})
    out.sort(key=lambda b: -b["min"])
    if not out:
        raise InError("Add at least one grade band")
    if len({b["min"] for b in out}) != len(out):
        raise InError("Two grade bands start at the same score")
    out[-1]["min"] = 0  # every score has a band
    return out


def band_of(score: float | None, bands: list[dict]) -> dict | None:
    if score is None:
        return None
    for b in sorted(bands or DEFAULT_BANDS, key=lambda b: -b["min"]):
        if score >= b["min"]:
            return b
    return (bands or DEFAULT_BANDS)[-1]


# ----------------------------------------------------------------------------- templates

def rules_of(t: InTemplate) -> dict:
    return {"use": t.use, "who": t.who, "monthly": t.monthly, "photo_on_fail": t.photo_on_fail,
            "critical_rule": t.critical_rule, "cap_pct": t.cap_pct}


def points_of(content: dict) -> dict[str, dict]:
    return {p["id"]: {**p, "area_id": a["id"], "area": a["name"]}
            for a in (content or {}).get("areas", []) for p in a.get("points", [])}


def point_count(content: dict) -> int:
    return sum(len(a.get("points", [])) for a in (content or {}).get("areas", []))


def _flag(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("yes", "y", "true", "1", "x", "✓", "critical", "required")
    return bool(v)


def _need_value(v, default: str) -> str:
    if v in NEEDS:
        return v
    if isinstance(v, bool):
        return "required" if v else default
    t = str(v or "").strip().lower()
    if t in ("yes", "y", "true", "1", "required", "x"):
        return "required"
    if t in ("optional", "maybe", "opt"):
        return "optional"
    if t in ("no", "n", "false", "0", "none", "not needed", "notneeded"):
        return "none"
    return default


def _num(v, text: str, what: str):
    if v in (None, ""):
        return None
    try:
        n = float(str(v).replace(",", "."))
    except ValueError:
        raise InError(f'"{text[:60]}": {what} must be a number') from None
    return int(n) if n == int(n) else round(n, 2)


LOCK_FIELDS = ("text", "answer", "critical", "photo", "comment", "points", "weight", "min", "max")


def clean_point(raw: dict, *, use: str, ids: set) -> dict:
    text = re.sub(r"\s+", " ", str(raw.get("text") or "")).strip()[:300]
    if not text:
        return {}
    pid = str(raw.get("id") or "")
    if not _ID.match(pid) or pid in ids:
        pid = new_id()
    ids.add(pid)
    answer = raw.get("answer") if raw.get("answer") in ANSWERS else "pnf"
    if use == "inhouse" and answer != "pnf":
        raise InError(f'"{text[:60]}": in-house inspections answer Pass, Needs attention or Fail only')
    p = {"id": pid, "text": text, "answer": answer, "critical": _flag(raw.get("critical")),
         "photo": _need_value(raw.get("photo"), "optional"),
         "comment": _need_value(raw.get("comment"), "optional"),
         "good": str(raw.get("good") or "").strip()[:500],
         "good_photo_id": (str(raw.get("good_photo_id") or "")[:36] or None),
         "points": 1, "weight": 1, "min": None, "max": None, "unit": "",
         "manual_id": (str(raw.get("manual_id") or "")[:36] or None),
         "locked": _flag(raw.get("locked"))}
    try:
        p["points"] = max(0, min(100, int(float(raw.get("points") if raw.get("points") not in (None, "") else 1))))
    except (TypeError, ValueError):
        raise InError(f'"{text[:60]}": points must be a whole number from 0 to 100') from None
    w = _num(raw.get("weight"), text, "the weight")
    if w is not None and not 0 < w <= 10:
        raise InError(f'"{text[:60]}": the weight must be more than 0 and at most 10')
    p["weight"] = w if w is not None else 1
    if answer == "number":
        p["min"], p["max"] = _num(raw.get("min"), text, "the lowest value"), _num(raw.get("max"), text, "the highest value")
        p["unit"] = str(raw.get("unit") or "").strip()[:12]
        if p["min"] is not None and p["max"] is not None and p["min"] > p["max"]:
            raise InError(f'"{text[:60]}": the lowest value is above the highest')
    return p


def clean_content(raw: dict, *, use: str) -> dict:
    areas, ids, area_ids = [], set(), set()
    for a in (raw or {}).get("areas", [])[:20]:
        name = re.sub(r"\s+", " ", str(a.get("name") or "")).strip()[:80]
        points = [p for p in (clean_point(x, use=use, ids=ids) for x in (a.get("points") or [])[:150]) if p]
        if not name and not points:
            continue
        if not name:
            raise InError("Every area needs a name")
        aid = str(a.get("id") or "")
        if not _ID.match(aid) or aid in area_ids:
            aid = new_id()
        area_ids.add(aid)
        w = _num(a.get("weight"), name, "the area weight")
        if w is not None and not 0 <= w <= 100:
            raise InError(f'"{name}": the area weight must be from 0 to 100')
        areas.append({"id": aid, "name": name, "weight": 1 if w is None else w, "points": points})
    if not any(a["points"] for a in areas):
        raise InError("Add at least one point")
    return {"areas": areas}


def locked_problems(before: dict, after: dict) -> list[str]:
    """Points Corporate locked cannot be changed or removed by a location (SOP 7.5)."""
    now = points_of(after)
    out = []
    for pid, p in points_of(before).items():
        if not p.get("locked"):
            continue
        q = now.get(pid)
        if not q:
            out.append(f'"{p["text"][:80]}" is locked by Corporate and cannot be removed')
        elif any(q.get(f) != p.get(f) for f in LOCK_FIELDS) or not q.get("locked"):
            out.append(f'"{p["text"][:80]}" is locked by Corporate and cannot be changed')
    return out


def describe_changes(before: dict | None, after: dict, rules_before: dict | None = None,
                     rules_after: dict | None = None) -> list[str]:
    if not before:
        return ["First version"]
    b, a = points_of(before), points_of(after)
    out = []
    added = [p["text"] for k, p in a.items() if k not in b]
    removed = [p["text"] for k, p in b.items() if k not in a]
    changed = [p["text"] for k, p in a.items() if k in b and any(
        p.get(f) != b[k].get(f) for f in LOCK_FIELDS + ("good", "good_photo_id", "manual_id", "locked"))]
    if added:
        out.append(f"Added {len(added)}: " + "; ".join(x[:60] for x in added[:5]))
    if removed:
        out.append(f"Removed {len(removed)}: " + "; ".join(x[:60] for x in removed[:5]))
    if changed:
        out.append(f"Changed {len(changed)}: " + "; ".join(x[:60] for x in changed[:5]))
    names_b = [x["name"] for x in before.get("areas", [])]
    names_a = [x["name"] for x in after.get("areas", [])]
    if names_b != names_a:
        out.append("Areas: " + ", ".join(names_a))
    if [x.get("weight") for x in before.get("areas", [])] != [x.get("weight") for x in after.get("areas", [])]:
        out.append("Area weights changed")
    if rules_before and rules_after and rules_before != rules_after:
        out.append("Settings changed: " + ", ".join(k.replace("_", " ") for k in rules_after
                                                     if rules_after.get(k) != rules_before.get(k)))
    return out or ["No change to the points"]


def applies_at(t: InTemplate, location_id: str) -> bool:
    return not t.location_ids or location_id in (t.location_ids or [])


def may_inspect(role: str | None, t: InTemplate, location_id: str) -> bool:
    """The Inspect button (SOP 8): only the roles Corporate set for the in-house template, at
    their own location."""
    return (t.use == "inhouse" and t.status == "active" and applies_at(t, location_id)
            and role in allowed_roles(t.who))


# ----------------------------------------------------------------------------- answers and scoring

def valid_value(p: dict, value: str) -> str:
    v = str(value or "").strip().lower()
    if v in ("", "na"):
        return v
    if p["answer"] == "number":
        try:
            n = float(v.replace(",", "."))
        except ValueError:
            raise InError(f'"{p["text"][:60]}": enter a number') from None
        return str(int(n) if n == int(n) else round(n, 2))
    if v not in VALUES[p["answer"]]:
        raise InError(f'"{p["text"][:60]}": choose one of ' + ", ".join(VALUES[p["answer"]].values()))
    return v


def level_of(p: dict, value: str) -> str:
    if not value:
        return ""
    if value == "na":
        return "na"
    kind = p.get("answer", "pnf")
    if kind == "pnf":
        return {"pass": "ok", "attention": "attention", "fail": "fail"}.get(value, "")
    if kind == "ypn":
        return {"yes": "ok", "partial": "attention", "no": "fail"}.get(value, "")
    if kind == "rating":
        r = int(value)
        return "ok" if r >= 4 else "attention" if r == 3 else "fail"
    n = float(value)
    low, high = p.get("min"), p.get("max")
    return "fail" if (low is not None and n < low) or (high is not None and n > high) else "ok"


def share_of(p: dict, value: str) -> float:
    """A pass earns all the points, a fail none, a partial or a rating a share (SOP 12.1)."""
    if p.get("answer") == "rating" and value not in ("", "na"):
        return (int(value) - 1) / 4
    return {"ok": 1.0, "attention": 0.5, "fail": 0.0}.get(level_of(p, value), 0.0)


def value_text(p: dict, value: str) -> str:
    if not value:
        return ""
    if value == "na":
        return "Not applicable"
    if p.get("answer") == "number":
        return f'{value} {p.get("unit") or ""}'.strip()
    if p.get("answer") == "rating":
        return f"{value} of 5"
    return VALUES.get(p.get("answer"), {}).get(value, value)


def missing(p: dict, value: str, comment: str, photos: list, photo_on_fail: bool) -> list[str]:
    """What a point still needs before the inspection can be submitted."""
    if not value:
        return ["an answer"]
    need = []
    if value != "na":
        lvl = level_of(p, value)
        if (p.get("photo") == "required" or (photo_on_fail and lvl == "fail")) and not photos:
            need.append("a photo")
        if p.get("comment") == "required" and not comment.strip():
            need.append("a comment")
    return need


def compute(content: dict, answers: dict[str, dict], rules: dict, scored: bool,
            bands: list[dict]) -> dict:
    """Counts for every inspection; for a scored surprise inspection the area percents, the
    weighted total, the band and the critical point rule (SOP 12)."""
    counts = {"ok": 0, "attention": 0, "fail": 0, "na": 0, "total": 0, "answered": 0,
              "critical_fail": 0}
    area_scores: dict[str, float] = {}
    for a in content.get("areas", []):
        earned = possible = 0.0
        for p in a.get("points", []):
            counts["total"] += 1
            ans = answers.get(p["id"]) or {}
            v = ans.get("value") or ""
            if not v:
                continue
            counts["answered"] += 1
            lvl = level_of(p, v)
            counts[lvl] += 1
            if lvl == "fail" and p.get("critical"):
                counts["critical_fail"] += 1
            if lvl != "na":
                worth = (p.get("points") or 0) * (p.get("weight") or 1)
                possible += worth
                earned += worth * share_of(p, v)
        if possible > 0:
            area_scores[a["id"]] = round(earned / possible * 100, 1)
    out = {"counts": counts, "area_scores": {}, "score": None, "raw_score": None, "band": "",
           "band_color": "", "failed": False}
    if not scored:
        return out
    weights = {a["id"]: (a.get("weight") if a.get("weight") is not None else 1) for a in content.get("areas", [])}
    total_w = sum(weights[k] for k in area_scores)
    raw = round(sum(area_scores[k] * weights[k] for k in area_scores) / total_w, 1) if total_w else None
    score = raw
    failed = False
    if raw is not None and counts["critical_fail"]:
        if rules.get("critical_rule") == "fail":
            failed = True
        else:
            score = min(raw, float(rules.get("cap_pct") or 79))
    band = band_of(score, bands)
    if failed:
        band = min(bands or DEFAULT_BANDS, key=lambda b: b["min"])
    out.update(area_scores=area_scores, score=score, raw_score=raw, failed=failed,
               band=band["name"] if band else "", band_color=band["color"] if band else "")
    return out


def is_failing(insp: InInspection) -> bool:
    """The result is in the lowest band (or failed by a critical point)."""
    if insp.failed:
        return True
    bands = (insp.rules or {}).get("bands") or DEFAULT_BANDS
    low = min(bands, key=lambda b: b["min"])
    return bool(insp.band) and insp.band == low["name"]


def summary(insp: InInspection, answers: dict[str, dict]) -> str:
    """A short summary of the comments and the lowest points (SOP 17.4), written by the app."""
    pts = points_of(insp.content)
    c = insp.counts or {}
    lines = []
    if insp.score is not None:
        lines.append(f"Score {insp.score:g}% ({insp.band})" + (" - failed on a critical point" if insp.failed else "")
                     + ".")
    lines.append(f"{c.get('total', 0)} points: {c.get('ok', 0)} pass, {c.get('attention', 0)} need attention, "
                 f"{c.get('fail', 0)} fail, {c.get('na', 0)} not applicable.")
    if insp.area_scores:
        names = {a["id"]: a["name"] for a in insp.content.get("areas", [])}
        low = sorted(insp.area_scores.items(), key=lambda kv: kv[1])[:2]
        lines.append("Lowest areas: " + ", ".join(f"{names.get(k, '')} {v:g}%" for k, v in low) + ".")

    def item(pid: str, a: dict) -> str:
        p = pts.get(pid, {})
        com = (a.get("comment") or "").strip()
        return (("CRITICAL: " if p.get("critical") else "") + p.get("text", "")[:90]
                + (f' ("{com[:80]}")' if com else ""))
    fails = [(pid, a) for pid, a in answers.items() if pid in pts and level_of(pts[pid], a.get("value", "")) == "fail"]
    fails.sort(key=lambda x: (not pts[x[0]].get("critical"), share_of(pts[x[0]], x[1].get("value", ""))))
    att = [(pid, a) for pid, a in answers.items() if pid in pts and level_of(pts[pid], a.get("value", "")) == "attention"]
    if fails:
        lines.append("Failed: " + "; ".join(item(*x) for x in fails[:5]) + (f"; and {len(fails) - 5} more" if len(fails) > 5 else "") + ".")
    if att:
        lines.append("Needs attention: " + "; ".join(item(*x) for x in att[:5]) + (f"; and {len(att) - 5} more" if len(att) > 5 else "") + ".")
    comments = [a for a in answers.values() if (a.get("comment") or "").strip()]
    if comments:
        by_area: dict[str, int] = {}
        for pid, a in answers.items():
            if (a.get("comment") or "").strip() and pid in pts:
                by_area[pts[pid]["area"]] = by_area.get(pts[pid]["area"], 0) + 1
        top = max(by_area.items(), key=lambda kv: kv[1])[0] if by_area else ""
        lines.append(f"{len(comments)} comment{'s' if len(comments) != 1 else ''}" + (f", most in {top}" if top else "") + ".")
    if not fails and not att:
        lines.append("Nothing failed or needed attention.")
    return " ".join(lines)


# ----------------------------------------------------------------------------- dates

def loc_now(db: Session, location_id: str, now: datetime | None = None) -> datetime:
    loc = db.get(Location, location_id)
    return local_now(loc, now) if loc else (now or utcnow())


def loc_today(db: Session, location_id: str, now: datetime | None = None) -> date:
    return loc_now(db, location_id, now).date()


def brand_today(db: Session, brand_id: str, now: datetime | None = None) -> date:
    loc = db.scalar(select(Location).where(Location.brand_id == brand_id,
                                           Location.archived.is_(False)).order_by(Location.name))
    return local_now(loc, now).date() if loc else (now or utcnow()).date()


def nice(d: date | None, year: bool = False) -> str:
    if not d:
        return ""
    return f"{d:%a %b} {d.day}" + (f", {d.year}" if year else "")


def month_bounds(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def due_date(st: InSettings, d: date) -> date:
    """The day this month's in-house inspection is due: the set day, or the month's last day."""
    last = calendar.monthrange(d.year, d.month)[1]
    day = st.due_day if st.due_day and st.due_day <= last else last
    return d.replace(day=day)


def period_bounds(kind: str, d: date) -> tuple[date, date, str, str]:
    """(start, end, key, label) of the month, quarter or year that holds d."""
    if kind == "month":
        s, e = month_bounds(d)
        return s, e, f"{d:%Y-%m}", f"{MONTHS[d.month - 1]} {d.year}"
    if kind == "year":
        return date(d.year, 1, 1), date(d.year, 12, 31), str(d.year), str(d.year)
    q = (d.month - 1) // 3
    s = date(d.year, q * 3 + 1, 1)
    e = month_bounds(date(d.year, q * 3 + 3, 1))[1]
    return s, e, f"{d.year}-Q{q + 1}", f"Q{q + 1} {d.year} ({MONTHS[q * 3][:3]} to {MONTHS[q * 3 + 2][:3]})"


def previous_period(kind: str, start: date) -> tuple[date, date, str, str]:
    return period_bounds(kind, start - timedelta(days=1))


# ----------------------------------------------------------------------------- ranking and benchmark

def scored_surprises(db: Session, brand_id: str, template_id: str, start: date, end: date) -> list[InInspection]:
    """Only full surprise inspections with the same template and a score count (SOP 13.4 and
    13.8): never in-house inspections or follow-ups."""
    return list(db.scalars(select(InInspection).where(
        InInspection.brand_id == brand_id, InInspection.kind == "surprise",
        InInspection.status == "submitted", InInspection.template_id == template_id,
        InInspection.follow_up_of.is_(None), InInspection.score.is_not(None),
        InInspection.day >= start, InInspection.day <= end).order_by(InInspection.day)))


def ranking(db: Session, brand_id: str, template_id: str, kind: str, d: date) -> dict:
    st = settings(db, brand_id)
    start, end, key, label = period_bounds(kind, d)
    locs = {loc.id: loc for loc in db.scalars(select(Location).where(Location.brand_id == brand_id,
                                                                     Location.archived.is_(False)))}
    rows: dict[str, dict] = {}
    area_names: dict[str, str] = {}
    best = None
    for i in scored_surprises(db, brand_id, template_id, start, end):
        if i.location_id not in locs:
            continue
        r = rows.setdefault(i.location_id, {"location_id": i.location_id, "name": locs[i.location_id].name,
                                            "scores": [], "areas": {}})
        r["scores"].append(i.score)
        for a in i.content.get("areas", []):
            area_names[a["id"]] = a["name"]
            if a["id"] in (i.area_scores or {}):
                r["areas"].setdefault(a["id"], []).append(i.area_scores[a["id"]])
        if best is None or i.score > best["score"]:
            best = {"location_id": i.location_id, "name": locs[i.location_id].name, "score": i.score,
                    "day": i.day.isoformat(), "inspection_id": i.id}
    prev_start, prev_end, _, prev_label = previous_period(kind, start)
    prev: dict[str, list] = {}
    for i in scored_surprises(db, brand_id, template_id, prev_start, prev_end):
        prev.setdefault(i.location_id, []).append(i.score)
    out_rows, not_ranked = [], []
    for r in rows.values():
        row = {"location_id": r["location_id"], "name": r["name"], "count": len(r["scores"]),
               "score": round(sum(r["scores"]) / len(r["scores"]), 1),
               "areas": {k: round(sum(v) / len(v), 1) for k, v in r["areas"].items()}}
        if r["location_id"] in prev:
            row["previous"] = round(sum(prev[r["location_id"]]) / len(prev[r["location_id"]]), 1)
            row["change"] = round(row["score"] - row["previous"], 1)
        band = band_of(row["score"], st.bands)
        row["band"], row["band_color"] = (band["name"], band["color"]) if band else ("", "")
        (out_rows if row["count"] >= max(1, st.ranking_min or 0) else not_ranked).append(row)
    out_rows.sort(key=lambda r: (-r["score"], r["name"]))
    rank, last = 0, None
    for n, r in enumerate(out_rows, 1):
        if r["score"] != last:
            rank, last = n, r["score"]
        r["rank"] = rank
    by_area = []
    for aid, name in area_names.items():
        ranked = sorted(((r["name"], r["areas"][aid], r["location_id"]) for r in out_rows if aid in r["areas"]),
                        key=lambda x: -x[1])
        by_area.append({"id": aid, "name": name,
                        "rows": [{"name": n, "score": s, "location_id": lid} for n, s, lid in ranked]})
    improved = [r for r in out_rows if r.get("change") is not None and r["change"] > 0]
    improved.sort(key=lambda r: -r["change"])
    t = db.get(InTemplate, template_id)
    return {"template_id": template_id, "template_name": t.name if t else "", "period": key, "label": label,
            "kind": kind, "start": start.isoformat(), "end": end.isoformat(), "rows": out_rows,
            "not_ranked": not_ranked, "min": st.ranking_min or 0, "by_area": by_area,
            "improved": ({"location_id": improved[0]["location_id"], "name": improved[0]["name"],
                          "change": improved[0]["change"], "previous_label": prev_label} if improved else None),
            "best": best, "reward": st.reward}


def view_of_ranking(data: dict, view: str, top: int, mine: set[str]) -> dict | None:
    """What a location sees of a published ranking (SOP 13.6)."""
    if view == "none":
        return None
    out = {k: data.get(k) for k in ("template_name", "period", "label", "start", "end", "reward",
                                     "published_at", "id", "min")}
    rows = data.get("rows") or []
    out["total"] = len(rows)
    if view == "full":
        out.update(rows=rows, by_area=data.get("by_area") or [], improved=data.get("improved"),
                   best=data.get("best"))
    elif view == "top":
        out.update(rows=rows[:max(1, top)], by_area=[{**a, "rows": a["rows"][:max(1, top)]}
                                                     for a in data.get("by_area") or []],
                   best=data.get("best"), improved=data.get("improved"))
    else:  # own position only
        out.update(rows=[r for r in rows if r["location_id"] in mine],
                   by_area=[{**a, "rows": [dict(x, rank=n) for n, x in enumerate(a["rows"], 1)
                                           if x["location_id"] in mine], "total": len(a["rows"])}
                            for a in data.get("by_area") or []])
    out["view"] = view
    return out


def benchmark(db: Session, insp: InInspection, show_names: bool) -> dict | None:
    """The franchise average and the best location next to a surprise score (SOP 17.5): the
    latest scored surprise inspection of each location with the same template, in the year up
    to this one."""
    if insp.kind != "surprise" or insp.score is None or not insp.day:
        return None
    latest: dict[str, InInspection] = {}
    for i in scored_surprises(db, insp.brand_id, insp.template_id, insp.day - timedelta(days=365), insp.day):
        latest[i.location_id] = i
    if not latest:
        return None
    scores = [i.score for i in latest.values()]
    best = max(latest.values(), key=lambda i: i.score)
    loc = db.get(Location, best.location_id)
    return {"average": round(sum(scores) / len(scores), 1), "best": best.score,
            "best_location": (loc.name if loc else "") if show_names else None,
            "locations": len(latest)}


# ----------------------------------------------------------------------------- links and alerts

def link_loc(location_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("inspection", location_id, page, item) if x)


def link_brand(brand_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("inspection", "c", brand_id, page, item) if x)


def tell(db: Session, brand_id: str, location_id: str | None, users: list, kind: str,
         message: str, link: str = "", key: str | None = None, email: bool = False,
         skip: str | None = None) -> None:
    notices.notify(db, MODULE, brand_id, location_id, users, kind, message, link=link, key=key,
                   email=email, skip=skip)


def tell_corporate(db: Session, brand_id: str, location_id: str | None, kind: str, message: str,
                   link: str = "", key: str | None = None, email: bool = False) -> None:
    st = settings(db, brand_id)
    notices.notify_corporate(db, MODULE, brand_id, location_id, kind, message, link=link, key=key,
                             email_to=st.emails if email else None,
                             subject=f"Inspection: {message[:80]}" if email else "")


# ----------------------------------------------------------------------------- the sweep

def _drafts(db: Session, now: datetime) -> None:
    """A draft not finished in the set time closes (SOP 9.5)."""
    for i in db.scalars(select(InInspection).where(InInspection.status == "draft",
                                                   InInspection.expires_at < now)):
        i.status, i.updated_at = "expired", now
        loc = db.get(Location, i.location_id)
        msg = (f"The {i.name} inspection{' at ' + loc.name if loc else ''} started by {i.started_by_name} "
               f"was not finished within {settings(db, i.brand_id).draft_hours} hours and has closed.")
        if i.kind == "surprise":
            tell_corporate(db, i.brand_id, i.location_id, "expired", msg,
                           link_brand(i.brand_id, "inspection", i.id), key=f"in-exp:{i.id}")
        else:
            starter = db.get(User, i.started_by) if i.started_by else None
            tell(db, i.brand_id, i.location_id, [starter] + managers_of(db, i.location_id), "expired",
                 msg + " Start a new one.", link_loc(i.location_id, "inspection", i.id), key=f"in-exp:{i.id}")


def _monthly(db: Session, now: datetime) -> None:
    """Each location does its in-house inspection every month (SOP 17.1): a reminder before the
    due date to the people allowed to do it and the managers; not done by the due date: the
    managers and owners."""
    for st in db.scalars(select(InSettings)):
        tpls = list(db.scalars(select(InTemplate).where(
            InTemplate.brand_id == st.brand_id, InTemplate.use == "inhouse",
            InTemplate.monthly.is_(True), InTemplate.status == "active")))
        if not tpls:
            continue
        for loc in brand_locations(db, st.brand_id):
            today = local_now(loc, now).date()
            on_since = db.scalar(select(LocationModule.changed_at).where(
                LocationModule.location_id == loc.id, LocationModule.module == MODULE))
            for t in tpls:
                if not applies_at(t, loc.id):
                    continue
                for month_day in (today, month_bounds(today)[0] - timedelta(days=1)):
                    first, last = month_bounds(month_day)
                    due = due_date(st, month_day)
                    if on_since and on_since.date() > first:
                        continue  # turned on during that month: the next month is the first
                    done = db.scalar(select(InInspection.id).where(
                        InInspection.location_id == loc.id, InInspection.template_id == t.id,
                        InInspection.kind == "inhouse", InInspection.status == "submitted",
                        InInspection.follow_up_of.is_(None),
                        InInspection.day >= first, InInspection.day <= last).limit(1))
                    if done:
                        continue
                    month = f"{month_day:%Y-%m}"
                    link = link_loc(loc.id, "home")
                    if month_day == today and 0 <= (due - today).days <= (st.remind_days or 0):
                        users = people_at(db, loc.id, allowed_roles(t.who)) + managers_of(db, loc.id)
                        tell(db, st.brand_id, loc.id, users, "due",
                             f"The monthly in-house inspection {t.name} is due by {nice(due)}.",
                             link, key=f"in-due:{t.id}:{loc.id}:{month}", email=True)
                    if today > due and (today - due).days <= 10:
                        tell(db, st.brand_id, loc.id, leaders_of(db, loc.id), "not_done",
                             f"The monthly in-house inspection {t.name} was not done by its due date "
                             f"({nice(due)}).", link, key=f"in-miss:{t.id}:{loc.id}:{month}", email=True)


def _actions(db: Session, now: datetime) -> None:
    """An overdue corrective action: the managers and owners (SOP 10.4)."""
    cache: dict[str, date] = {}
    for a in db.scalars(select(InAction).where(InAction.status == "open", InAction.overdue_at.is_(None),
                                               InAction.due_date.is_not(None))):
        if a.location_id not in cache:
            cache[a.location_id] = loc_today(db, a.location_id, now)
        if cache[a.location_id] > a.due_date:
            a.overdue_at = now
            who = f" ({a.user_name})" if a.user_name else " (not assigned yet)"
            tell(db, a.brand_id, a.location_id, leaders_of(db, a.location_id), "overdue",
                 f"A corrective action is overdue{who}: {a.description[:160] or a.point_text[:160]}. "
                 f"It was due {nice(a.due_date)}.", link_loc(a.location_id, "action", a.id),
                 key=f"in-late:{a.id}", email=True)


def _surprise_due(db: Session, now: datetime) -> None:
    """Corporate's own reminder when a location has had no surprise inspection in the set
    number of months. Never sent to the location (SOP 15)."""
    for st in db.scalars(select(InSettings).where(InSettings.surprise_months > 0)):
        since = (now - timedelta(days=int(st.surprise_months * 30.5))).date()
        for loc in brand_locations(db, st.brand_id):
            last = db.scalar(select(InInspection.day).where(
                InInspection.location_id == loc.id, InInspection.kind == "surprise",
                InInspection.status == "submitted").order_by(InInspection.day.desc()).limit(1))
            planned = db.scalar(select(InInspection.id).where(
                InInspection.location_id == loc.id, InInspection.kind == "surprise",
                InInspection.status.in_(("planned", "draft"))).limit(1))
            on_since = db.scalar(select(LocationModule.changed_at).where(
                LocationModule.location_id == loc.id, LocationModule.module == MODULE))
            if planned or (last and last >= since) or (not last and on_since and on_since.date() > since):
                continue
            tell_corporate(db, st.brand_id, loc.id, "surprise_due",
                           f"{loc.name} has had no surprise inspection in {st.surprise_months} "
                           f"month{'s' if st.surprise_months != 1 else ''}. Plan one when it suits.",
                           link_brand(st.brand_id, "plan"), key=f"in-freq:{loc.id}:{now:%Y-%m}")


def _plans(db: Session, now: datetime) -> None:
    """Action plans: a reminder to the location when Corporate's plan is still missing after 3
    days, and to Corporate on the follow-up date."""
    for i in db.scalars(select(InInspection).where(InInspection.plan_required.is_(True),
                                                   InInspection.status == "submitted",
                                                   InInspection.submitted_at >= now - timedelta(days=200))):
        today = loc_today(db, i.location_id, now)
        if not i.plan and i.submitted_at and now - i.submitted_at > timedelta(days=3):
            tell(db, i.brand_id, i.location_id, leaders_of(db, i.location_id), "plan",
                 f"Corporate needs an action plan with a follow-up date for inspection {i.number}.",
                 link_loc(i.location_id, "inspection", i.id), key=f"in-plan:{i.id}", email=True)
        follow = (i.plan or {}).get("follow_up")
        if follow and today >= date.fromisoformat(follow):
            loc = db.get(Location, i.location_id)
            tell_corporate(db, i.brand_id, i.location_id, "follow_up",
                           f"The follow-up date of the action plan for {loc.name if loc else ''} "
                           f"(inspection {i.number}) is today: check the plan is done.",
                           link_brand(i.brand_id, "inspection", i.id), key=f"in-follow:{i.id}")


def publish_ranking(db: Session, brand_id: str, template_id: str, d: date, by_name: str) -> InRanking | None:
    """Corporate publishes a ranking: the managers and owners are told (SOP 15), unless
    locations see nothing."""
    st = settings(db, brand_id)
    data = ranking(db, brand_id, template_id, st.ranking_period, d)
    if not data["rows"]:
        return None
    old = db.scalar(select(InRanking).where(InRanking.brand_id == brand_id, InRanking.template_id == template_id,
                                            InRanking.period == data["period"]))
    r = old or InRanking(brand_id=brand_id, template_id=template_id, period=data["period"],
                         start=date.fromisoformat(data["start"]), end=date.fromisoformat(data["end"]))
    r.template_name, r.label, r.rows = data["template_name"], data["label"], data["rows"]
    r.extras = {"by_area": data["by_area"], "improved": data["improved"], "best": data["best"],
                "not_ranked": data["not_ranked"], "min": data["min"]}
    r.reward, r.published_at, r.published_by_name = st.reward, utcnow(), by_name
    if not old:
        db.add(r)
    db.flush()
    if st.ranking_view != "none":
        for loc in brand_locations(db, brand_id):
            tell(db, brand_id, loc.id, leaders_of(db, loc.id), "ranking",
                 f"New ranking published: {data['template_name']}, {data['label']}.",
                 link_loc(loc.id, "ranking"), key=f"in-rank:{r.id}:{r.published_at:%Y%m%d%H%M%S}")
    return r


def _auto_rankings(db: Session, now: datetime) -> None:
    """When Corporate chose to publish at the end of each period: on the first days of the
    next one."""
    for st in db.scalars(select(InSettings).where(InSettings.ranking.is_(True),
                                                  InSettings.scoring.is_(True),
                                                  InSettings.ranking_publish == "period")):
        today = brand_today(db, st.brand_id, now)
        start, _, _, _ = period_bounds(st.ranking_period, today)
        if (today - start).days > 6:
            continue
        prev_start, _, key, _ = previous_period(st.ranking_period, start)
        for t in db.scalars(select(InTemplate).where(InTemplate.brand_id == st.brand_id,
                                                     InTemplate.use == "surprise")):
            if db.scalar(select(InRanking.id).where(InRanking.brand_id == st.brand_id,
                                                    InRanking.template_id == t.id, InRanking.period == key)):
                continue
            publish_ranking(db, st.brand_id, t.id, prev_start, "Published by the app at the end of the period")


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    for part in (_drafts, _monthly, _actions, _surprise_due, _plans, _auto_rankings):
        try:
            part(db, now)
            db.commit()
        except Exception:  # noqa: BLE001 (one part must not stop the others)
            db.rollback()
            log.exception("Inspection sweep part %s failed", part.__name__)
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """Inspection records and photos are kept for 2 years (SOP 14.5): then the inspection goes
    with its answers, photos and corrective actions. Templates and their versions stay."""
    now = now or utcnow()
    cutoff = now - timedelta(days=KEEP_DAYS)
    old = list(db.scalars(select(InInspection.id).where(
        InInspection.status.in_(("submitted", "expired", "cancelled")),
        ((InInspection.submitted_at.is_not(None)) & (InInspection.submitted_at < cutoff))
        | ((InInspection.submitted_at.is_(None)) & (InInspection.updated_at < cutoff)))))
    if old:
        db.execute(delete(InAnswer).where(InAnswer.inspection_id.in_(old)))
        db.execute(delete(InAction).where(InAction.inspection_id.in_(old)))
        db.execute(delete(InFile).where(InFile.inspection_id.in_(old)))
        db.execute(delete(InInspection).where(InInspection.id.in_(old)))
    db.execute(delete(InRanking).where(InRanking.published_at < cutoff))
    # uploads that were never used (an example photo not saved, a photo of a closed draft)
    db.execute(delete(InFile).where(InFile.used.is_(False), InFile.created_at < now - timedelta(days=2)))
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return len(old)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("IN_AUTO_SWEEP", "1") == "0":
        return
    t = _time.monotonic()
    if t - _last["sweep"] < 60:
        return
    _last["sweep"] = t
    from .db import SessionLocal
    try:
        with SessionLocal() as db:
            sweep(db, now)
            if t - _last["purge"] > 3600:
                _last["purge"] = t
                purge(db, now)
    except Exception:  # noqa: BLE001 (a sweep problem must never stop the request)
        log.exception("Inspection sweep failed")
