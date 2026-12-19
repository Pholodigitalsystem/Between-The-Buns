"""Corporate Panel (the Corporate phase, next to Task Management and Inventory Management).

Head office's own workspace for a brand: scored corporate inspections, corporate inventory and
brand orders, marketing approvals, new location openings, the agreements and manuals library,
the locations, and the Corporate team with the access each person has.

Who is "Corporate" here:
- Brand admins, industry admins and the master admin, for the brands they run: everything, and
  they are the only ones who change the Corporate team's access ("corporate editors").
- Corporate team members (role "corporate": area managers, directors, marketing...): only the
  sections and locations a corporate editor gives them, each at None, View, Edit or Full.

The Corporate team also reaches the Phase 1 modules that hold corporate work (see EXISTING):
Full on a section makes them Corporate in its module, for their locations only.
"""
from __future__ import annotations

import copy
import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .deps import admin_brand_ids, is_admin
from .models import Brand, BrandModule, Industry, Location, User

MODULE = "corporate"  # the brand's plan: BrandModule(module="corporate") when the brand has taken it
PHASE = {"key": "corporate", "name": "Corporate Panel"}

SECTIONS = [
    ("inspections", "Inspections"),
    ("inventory", "Corporate inventory"),
    ("orders", "Brand orders"),
    ("marketing", "Marketing and social media"),
    ("openings", "New openings"),
    ("library", "Agreements and manuals"),
    ("locations", "Locations"),
]
SECTION_KEYS = [k for k, _ in SECTIONS]
LEVELS = ("none", "view", "edit", "full")
LEVEL_NAMES = {"none": "No access", "view": "View only", "edit": "View and edit",
               "full": "Full: edit and approve"}

_ALL = lambda lv: {k: lv for k in SECTION_KEYS}  # noqa: E731
ROLE_PRESETS = {
    "Director": _ALL("full"),
    "Area manager": {"inspections": "edit", "inventory": "none", "orders": "edit", "marketing": "edit",
                     "openings": "edit", "library": "view", "locations": "view"},
    "Operations manager": {"inspections": "full", "inventory": "view", "orders": "full", "marketing": "view",
                           "openings": "full", "library": "view", "locations": "edit"},
    "Inspector": {"inspections": "edit", "inventory": "none", "orders": "none", "marketing": "none",
                  "openings": "none", "library": "view", "locations": "view"},
    "Marketing / social media": {"inspections": "none", "inventory": "none", "orders": "none",
                                 "marketing": "edit", "openings": "none", "library": "view", "locations": "view"},
    "Supply and orders": {"inspections": "none", "inventory": "full", "orders": "full", "marketing": "none",
                          "openings": "view", "library": "view", "locations": "view"},
    "Franchise development": {"inspections": "view", "inventory": "none", "orders": "none", "marketing": "view",
                              "openings": "full", "library": "full", "locations": "edit"},
    "Accountant / legal": {"inspections": "none", "inventory": "view", "orders": "view", "marketing": "none",
                           "openings": "view", "library": "view", "locations": "view"},
    "Custom": _ALL("none"),
}

# The Phase 1 modules that hold corporate work, the Corporate Panel section that decides, and
# the role a level gives inside that module (None: nothing there; the panel still shows it).
EXISTING = {
    "inspection": ("inspections", {"edit": "inspector", "full": "admin"}),
    "branding_orders": ("orders", {"full": "admin"}),
    "marketing": ("marketing", {"full": "admin"}),
    "manuals": ("library", {"full": "admin"}),
}


# ----------------------------------------------------------------------------- who may do what
def is_member(user: User | None) -> bool:
    return bool(user) and user.role == "corporate"


def access_of(user: User) -> dict:
    """A member's access, always complete (unknown sections: none)."""
    a = dict(user.corp_access or {})
    levels = a.get("levels") or {}
    return {"title": a.get("title") or "Custom",
            "levels": {k: levels.get(k) if levels.get(k) in LEVELS else "none" for k in SECTION_KEYS},
            "locs": [i for i in (a.get("locs") or []) if isinstance(i, str)],
            "active": a.get("active", True) is not False}


def clean_access(raw: dict | None) -> dict:
    raw = raw or {}
    levels = raw.get("levels") or {}
    title = " ".join(str(raw.get("title") or "Custom").split())[:80] or "Custom"
    return {"title": title,
            "levels": {k: levels.get(k) if levels.get(k) in LEVELS else "none" for k in SECTION_KEYS},
            "locs": list(dict.fromkeys(i for i in (raw.get("locs") or []) if isinstance(i, str))),
            "active": raw.get("active", True) is not False}


def taken(db: Session, brand_id: str | None) -> bool:
    """Whether the brand has taken the Corporate Panel (its plan, set by the main admin)."""
    if not brand_id:
        return False
    return bool(db.scalar(select(BrandModule.id).where(
        BrandModule.brand_id == brand_id, BrandModule.module == MODULE, BrandModule.taken.is_(True))))


def _brand_open(db: Session, brand_id: str | None) -> Brand | None:
    b = db.get(Brand, brand_id) if brand_id else None
    if not b or b.archived:
        return None
    ind = db.get(Industry, b.industry_id) if b.industry_id else None
    return None if ind and ind.archived else b


def brand_ids(db: Session, user: User) -> list[str]:
    """The brands this person opens the Corporate Panel for (only brands that have taken it)."""
    if is_admin(user):
        scope = admin_brand_ids(db, user)
        return [b.id for b in db.scalars(select(Brand).where(Brand.archived.is_(False)).order_by(Brand.name))
                if (scope is None or b.id in scope) and taken(db, b.id) and _brand_open(db, b.id)]
    if is_member(user) and access_of(user)["active"] and _brand_open(db, user.brand_id) \
            and taken(db, user.brand_id):
        return [user.brand_id]
    return []


def is_editor(db: Session, user: User, brand_id: str) -> bool:
    """A corporate editor: an admin of the brand (they keep the team's access)."""
    return is_admin(user) and brand_id in brand_ids(db, user)


def level(db: Session, user: User, brand_id: str, section: str) -> str:
    if brand_id not in brand_ids(db, user):
        return "none"
    if is_admin(user):
        return "full"
    return access_of(user)["levels"].get(section, "none")


def can(db: Session, user: User, brand_id: str, section: str, need: str = "view") -> bool:
    return LEVELS.index(level(db, user, brand_id, section)) >= LEVELS.index(need)


def brand_location_list(db: Session, brand_id: str) -> list[Location]:
    return list(db.scalars(select(Location).where(Location.brand_id == brand_id, Location.archived.is_(False))
                           .order_by(Location.name)))


def location_ids(db: Session, user: User, brand_id: str) -> list[str]:
    """The brand's open locations this person covers: every one for admins and for members set
    to "All locations", else the member's list."""
    ids = [loc.id for loc in brand_location_list(db, brand_id)]
    if is_admin(user):
        return ids
    if not is_member(user) or user.brand_id != brand_id:
        return []
    mine = access_of(user)["locs"]
    return [i for i in ids if i in mine] if mine else ids


# ----------------------------------------------------------------------------- Phase 1 modules
def module_role(user: User, module: str) -> str | None:
    """What a Corporate team member is inside a Phase 1 module: "admin" (Corporate there),
    "inspector" (Corporate inspector), or None. Admins and everyone else: None (unchanged)."""
    if not is_member(user):
        return None
    a = access_of(user)
    if not a["active"] or module not in EXISTING:
        return None
    if a["locs"]:
        # Limited to some locations: they work in the Corporate Panel only, where the limit is
        # kept. Only members covering every location act as Corporate in the Phase 1 modules.
        return None
    section, roles = EXISTING[module]
    return roles.get(a["levels"].get(section, "none"))


def member_modules(user: User) -> set[str]:
    """The Phase 1 modules a Corporate team member reaches."""
    return {m for m in EXISTING if module_role(user, m)}


def member_brand_ok(db: Session, user: User) -> bool:
    return is_member(user) and access_of(user)["active"] and bool(_brand_open(db, user.brand_id))


def member_locations(db: Session, user: User) -> list[str]:
    """A member's open locations in their brand (all of them, or their list)."""
    if not member_brand_ok(db, user):
        return []
    return location_ids(db, user, user.brand_id)


def acts_as_corporate(db: Session, user: User, module: str, brand_id: str | None = None) -> bool:
    """Admin of the brand, or a member with Full on the section that decides this module."""
    if is_admin(user):
        scope = admin_brand_ids(db, user)
        return brand_id is None or scope is None or brand_id in scope
    return module_role(user, module) == "admin" and member_brand_ok(db, user) \
        and (brand_id is None or brand_id == user.brand_id)


# ----------------------------------------------------------------------------- inspections
def _p(text: str, weight: float, required: bool = False, critical: bool = False) -> dict:
    return {"id": uuid.uuid4().hex[:10], "text": text, "weight": weight, "required": required,
            "critical": critical}


def default_template() -> dict:
    """Between the Buns' franchise inspection: Environment, Product and Service, weighted; the
    overall score is the average of the section scores. Its point ids are fixed (env1, prod1...)
    so an inspection started before the checklist is first saved still matches it."""
    t = _default_template()
    for s in t["sections"]:
        for n, p in enumerate(s["points"], 1):
            p["id"] = f"{s['id']}{n}"
    return t


def _default_template() -> dict:
    return {"name": "Franchise inspection", "scoring": "sections", "critical_rule": "flag", "sections": [
        {"id": "env", "name": "Environment", "comment": "", "points": [
            _p("Building exterior is clean, well-maintained; signage working.", 1),
            _p("Music is playing at an appropriate level.", 0.5),
            _p("Menu screens working; front counter is clean.", 1),
            _p("Pepsi cooler stocked with Pepsi-branded items only.", 0.5),
            _p("Floors are clean and free of debris.", 1),
            _p("Table tops/bases clean and free of debris.", 1),
            _p("Artwork clean, approved, well presented.", 0.5),
            _p("Public washrooms clean and well maintained.", 1.5),
            _p("Kitchen appears clean and organized upon entry.", 1.5),
            _p("Kitchen floors clean and free of debris.", 1),
            _p("Dry storage tidy, labeled, rotated, appropriately stocked.", 1),
            _p("Cooking equipment clean, functional, and well maintained.", 1.5),
            _p("Catch trays beneath broiler/flat top are clean and maintained.", 1),
            _p("Sinks and drains working and in good condition.", 1),
            _p("First aid kit is well stocked and accessible.", 2),
            _p("Overall maintenance & cleanliness meet BTB expectations.", 1)]},
        {"id": "prod", "name": "Product", "comment": "", "points": [
            _p("Features/specials are run according to approved programs.", 0.5),
            _p("Food is made to specifications at ALL times.", 1.5),
            _p("Food looks appealing and well assembled.", 1),
            _p("Portion sizes accurate per BTB specifications.", 1),
            _p("Garbage & cardboard levels are maintained.", 0.5),
            _p("Knives sharp, clean, stored properly.", 1),
            _p("Products used in kitchen are BTB-approved items only.", 1),
            _p("All ingredients come from approved suppliers.", 1),
            _p("Line ingredients fresh and made correctly.", 1.5),
            _p("Proper sanitation fundamentals adhered to at ALL times.", 2),
            _p("Deep fryer oil filtered daily; clean condition.", 1.5),
            _p("Hand soap & paper towel dispensers clean, stocked, in repair.", 1.5),
            _p("Equipment maintains safe temperatures for storage.", 2),
            _p("Cooler clean, organized, proper temperature.", 1.5),
            _p("Walk-in cooler products labeled and rotated.", 1),
            _p("Walk-in items made to specification.", 1),
            _p("Walk-in stock levels properly managed.", 1),
            _p("Freezer clean, organized, proper temperature.", 1.5),
            _p("Overall food preparation meets BTB expectations.", 1),
            _p("Overall drink preparation meets BTB expectations.", 0.5)]},
        {"id": "serv", "name": "Service", "comment": "required", "points": [
            _p("When entering the room, are customers being greeted immediately at all times?", 1.5),
            _p("Are all staff wearing appropriate uniforms? Jewelry? Clean and well presented?", 1),
            _p("Is food arriving at the tables in an appropriate amount of time? 12–15 Lunch, 15–20 Dinner?", 1.5),
            _p("Is the quality of the food being delivered acceptable?", 2, required=True),
            _p("Are tables quickly being cleaned and reset after one is emptied?", 1.5, required=True),
            _p("Overall, is the service level meeting the expectations set forth by BTB?", 2, required=True)]},
    ]}


def clean_template(raw: dict) -> dict:
    """Checks a checklist sent from the editor. Weights in steps of 0.5."""
    if not isinstance(raw, dict):
        raise ValueError("The checklist is not valid")
    secs = []
    for s in raw.get("sections") or []:
        name = " ".join(str(s.get("name") or "").split())[:80]
        if not name:
            raise ValueError("Every section needs a name")
        pts = []
        for p in s.get("points") or []:
            text = " ".join(str(p.get("text") or "").split())[:300]
            if not text:
                raise ValueError(f"A point in {name} has no words")
            try:
                w = round(float(p.get("weight", 1)) * 2) / 2
            except (TypeError, ValueError):
                raise ValueError(f"{text[:40]}: the weight must be a number")
            if w < 0 or w > 20:
                raise ValueError(f"{text[:40]}: the weight must be between 0 and 20")
            pts.append({"id": str(p.get("id") or uuid.uuid4().hex[:10])[:20], "text": text, "weight": w,
                        "required": bool(p.get("required")), "critical": bool(p.get("critical"))})
        if not pts:
            raise ValueError(f"{name} has no points")
        comment = s.get("comment") if s.get("comment") in ("", "optional", "required") else ""
        secs.append({"id": str(s.get("id") or uuid.uuid4().hex[:8])[:20], "name": name, "comment": comment,
                     "points": pts})
    if not secs:
        raise ValueError("Add at least one section")
    ids = [p["id"] for s in secs for p in s["points"]] + [s["id"] for s in secs]
    if len(ids) != len(set(ids)):
        raise ValueError("Two points have the same id; reload and try again")
    return {"name": " ".join(str(raw.get("name") or "Franchise inspection").split())[:80] or "Franchise inspection",
            "scoring": "points" if raw.get("scoring") == "points" else "sections",
            "critical_rule": "zero" if raw.get("critical_rule") == "zero" else "flag", "sections": secs}


GRADES = [(90, "Excellent", "good"), (80, "Meets standard", "good"), (70, "Needs improvement", "warn"),
          (0, "Below standard", "bad")]


def grade(score: float | None, critical: int = 0) -> dict | None:
    if score is None:
        return None
    if critical:
        return {"name": "Critical fail", "tone": "bad"}
    for at, name, tone in GRADES:
        if score >= at:
            return {"name": name, "tone": tone}
    return None


def score(tpl: dict, answers: dict) -> dict:
    """Each section scores its Yes weights out of the weights answered (N/A left out). The
    overall score is the average of the section scores ("sections"), or every weight added
    together ("points"). A failed critical point is flagged, or scores 0 ("zero")."""
    got = mx = 0.0
    fails = crit = done = total = 0
    secs = []
    for s in tpl.get("sections", []):
        sg = sm = 0.0
        for p in s.get("points", []):
            total += 1
            r = (answers.get(p["id"]) or {}).get("r")
            if r not in ("yes", "no", "na"):
                continue
            done += 1
            if r == "na":
                continue
            sm += p["weight"]
            mx += p["weight"]
            if r == "yes":
                sg += p["weight"]
                got += p["weight"]
            else:
                fails += 1
                crit += 1 if p.get("critical") else 0
        secs.append({"id": s["id"], "name": s["name"], "pct": round(sg / sm * 100, 1) if sm else None})
    have = [x["pct"] for x in secs if x["pct"] is not None]
    if tpl.get("scoring") == "points":
        overall = round(got / mx * 100, 1) if mx else None
    else:
        overall = round(sum(have) / len(have), 1) if have else None
    if overall is not None and crit and tpl.get("critical_rule") == "zero":
        overall = 0.0
    return {"score": overall, "sections": secs, "fails": fails, "critical": crit, "answered": done,
            "total": total, "grade": grade(overall, crit)}


def missing_required(tpl: dict, answers: dict, sc: dict) -> list[str]:
    out = []
    for s in tpl.get("sections", []):
        for p in s.get("points", []):
            if p.get("required") and (answers.get(p["id"]) or {}).get("r") not in ("yes", "no", "na"):
                out.append(p["text"])
        if s.get("comment") == "required" and not str((sc or {}).get(s["id"]) or "").strip():
            out.append(f"{s['name']} comments")
    return out


# ----------------------------------------------------------------------------- openings
# The Between the Buns location opening checklist: section, days from the opening day (None:
# no default date), and "task|usual vendor or contact".
OPENING_CHECKLIST = [
    ("1. Franchise & corporate setup", None, [
        "Franchise agreement signed|Head office", "Franchise disclosure / required documents completed|Head office",
        "Franchise fee paid", "Corporation registered|Lawyer / accountant", "Business number|Accountant",
        "PST/GST account|Accountant", "Payroll account|Payroll provider", "WCB account|WCB",
        "Corporate bank account|Bank", "Merchant account|Merchant provider", "Franchisee insurance|Insurance broker",
        "Landlord / lease agreement|Landlord / property manager", "Franchise royalty / payment setup|Head office",
        "Location email addresses", "Groupex account|Groupex rep"]),
    ("2. Licences & permits", None, [
        "Business licence|Town / city office", "Public health approval|Health inspector",
        "Food safety course|Course provider", "Fire inspection|Fire inspector"]),
    ("3. Equipment — kitchen", None, [
        "Coolers and freezers|Equipment supplier", "Chef base drawers|Equipment supplier", "Fryers|Equipment supplier",
        "Hot plate|Equipment supplier", "Branding products|Head office", "Milkshake machine|Equipment supplier",
        "Meat mixer|Equipment supplier", "Smoothie blenders|Equipment supplier", "Smallwares|GFS rep"]),
    ("4. Equipment — front of house", None, [
        "Garbage / recycling bins", "Condiment station", "Napkin dispensers", "Serving trays"]),
    ("5. Equipment — beverage", None, [
        "Pepsi cooler|Pepsi rep", "Coffee machine|Coffee supplier", "Red Bull cooler|Red Bull rep"]),
    ("6. Utilities & services", None, [
        "Internet|Internet provider", "Business phone|Phone provider", "Security / alarm monitoring|Alarm company",
        "Pest control|Pest control company", "Garbage collection|Waste hauler", "Recycling|Recycling company",
        "Used cooking oil — Redux|Redux rep", "Grease trap service|Grease trap company",
        "Hood cleaning|Hood cleaning company", "HVAC service|HVAC technician",
        "Refrigeration service|Refrigeration technician", "Fire safety service|Fire safety company",
        "Linen service|Canadian Linen", "Chemical dispensing system|Chemical supplier",
        "Paper towel, toilet paper & soap dispensers|Janitorial supplier"]),
    ("7. POS & technology", None, [
        "MYR POS|MYR support", "Debit / credit machine|Merchant provider", "Receipt printer|MYR support",
        "Kitchen printer|MYR support", "Online ordering system",
        "3rd party delivery integration|DoorDash / Uber Eats / Skip rep", "Music system|Music provider",
        "Employee scheduling system", "Clock in and clock out system"]),
    ("8. Accounting & financial controls", None, ["Daily cash-out procedure", "Safe|Safe supplier"]),
    ("9. Suppliers", None, ["GFS vendor set up|GFS sales rep", "LRB account set up|LRB rep"]),
    ("10. Menu management", None, ["Prep manual|Head office", "MYR menu pricing setup|MYR support"]),
    ("11. Food safety", None, ["Food safety course — staff|Course provider"]),
    ("12. Staffing & HR", None, ["Staff training", "Uniforms|Uniform supplier"]),
    ("13. Marketing & advertising", None, [
        "Facebook page", "Instagram", "Google Business Profile", "Website location addition|Head office",
        "Social media launch campaign", "Flyers|Print shop", "School partnerships|School contact",
        "Sports team partnerships|Team contact", "Community events", "Grand opening event",
        "Chamber of Commerce|Chamber contact", "Local businesses"]),
    ("14. Promotional materials", None, [
        "Coupons|Print shop", "Loyalty program", "Gift cards", "Opening promotion", "Discount cards|Print shop",
        "Posters|Print shop", "Stickers|Print shop"]),
    ("15. Signage & store appearance", None, [
        "Main exterior sign|Sign company", "Secondary signage|Sign company", "Window decals|Sign company",
        "Door decals|Sign company", "Business hours|Sign company", "Open sign", "A-frame|Sign company",
        "Counter menu|Print shop", "Digital screens|Screen supplier", "Wallpaper|Installer", "Posters|Print shop"]),
    ("16. Pre-opening — 7 days before", -7, [
        "All equipment operational", "Refrigerators working", "Freezers working", "POS operational",
        "Internet working", "Cameras working", "Security system working", "HVAC working", "Hood working",
        "Fire system approved", "Health approval received", "Staff hired", "Staff training completed",
        "Inventory received", "Menu loaded", "Online ordering working", "Delivery apps live", "Signage installed",
        "Google Business Profile live", "Social media live"]),
    ("17. Pre-opening — 1 day before", -1, [
        "Full restaurant deep clean", "Food prep completed", "Inventory checked", "POS tested", "Debit tested",
        "Online orders tested", "Delivery apps tested", "Cash float prepared", "Staff schedule confirmed",
        "Uniforms ready", "Menus ready", "Packaging ready", "Music working", "Lights working", "Bathrooms stocked",
        "Garbage / recycling ready", "Exterior cleaned", "Opening promotion ready"]),
    ("18. Grand opening day", 0, [
        "Opening checklist", "Staff meeting", "Product quality check", "Food temperature check", "POS check",
        "Cash float", "Online ordering check", "Delivery platforms check", "Social media post",
        "Grand opening promotion", "Customer feedback", "Google review request", "Sales tracking",
        "Labour tracking", "End-of-day cash-out", "End-of-day inventory / waste check", "Closing checklist"]),
]
STAGES = {"planning": "Planning", "setup": "Setting up", "preopen": "Pre-opening", "opened": "Opened"}
QUICK_CONTACTS = ["Landlord", "Electrician", "Plumber", "Handyman", "Locksmith", "Glass / door repair",
                  "Accountant", "Area manager"]
TASK_FIELDS = ("company", "contact", "phone", "email", "due", "done_by", "notes")


def build_tasks(target: date | None) -> list[dict]:
    out = []
    for section, offset, items in OPENING_CHECKLIST:
        for raw in items:
            title, _, hint = raw.partition("|")
            out.append({"id": uuid.uuid4().hex[:12], "section": section, "title": title, "hint": hint,
                        "offset": offset, "due": (target + timedelta(days=offset)).isoformat()
                        if target is not None and offset is not None else "",
                        "done": False, "done_on": "", "done_by": "", "company": "", "contact": "",
                        "phone": "", "email": "", "notes": "", "custom": False})
    return out


def task_count() -> int:
    return sum(len(items) for _, _, items in OPENING_CHECKLIST)


def move_dates(tasks: list[dict], target: date) -> tuple[list[dict], int]:
    """Moves the open tasks that are dated from the opening day. Returns them and how many."""
    out, n = [], 0
    for t in tasks:
        t = copy.deepcopy(t)
        if not t.get("done") and isinstance(t.get("offset"), int):
            t["due"] = (target + timedelta(days=t["offset"])).isoformat()
            n += 1
        out.append(t)
    return out, n


# ----------------------------------------------------------------------------- library
DOC_CATEGORIES = {"agreements": "Franchise agreements", "operations": "Operations manuals",
                  "brand": "Brand standards", "recipes": "Recipes and prep", "training": "Training",
                  "leases": "Leases and property", "insurance": "Insurance and licences",
                  "legal": "Legal and corporate", "marketing": "Marketing", "other": "Other"}
# Renewal reminders: franchise agreements 3 months ahead, leases 6 months, the rest 90 days.
RENEWAL_DAYS = {"agreements": 90, "leases": 180}


def renewal_window(category: str) -> int:
    return RENEWAL_DAYS.get(category, 90)


MAX_FILE_BYTES = 15_000_000
