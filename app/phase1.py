"""Phase 1: Task Management. The same 14 modules as the Restaurant System.

A module is built only when its Between the Buns SOP is in. Until then it is listed as
"waiting for SOP" and cannot be turned on at any location.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import BrandModule, Location, LocationModule

PHASE = {"number": 1, "name": "Task Management"}

MODULES = [
    {"key": "checklist", "name": "Checklist", "ready": True,
     "about": "Opening, closing, mid-shift and other checklists given to staff by name, with "
              "photos, comments and critical items. Managers get reminders and overdue alerts, "
              "review and sign off; owners see the dashboards. Works without internet."},
    {"key": "cleaning", "name": "Cleaning Schedule", "ready": True,
     "about": "Equipment and areas with cleaning tasks given to staff by name, daily or on a "
              "schedule, with before and after photos. Reminders and overdue alerts, manager "
              "review, problem reports with AI help to try a safe basic fix, the Repair List "
              "with the recommended company, and links to checklists."},
    {"key": "prep_count", "name": "Prep Count Sheet", "ready": True,
     "about": "Today's prep sheet made every morning with the pars for that day of the week: On hand "
              "counts, Make and Pull quantities, prep categories given to cooks, urgent items first, "
              "sign-off by the cook and the manager, waste, shelf life and expiry alerts, recipe "
              "charts, status updates to managers, 60 days of history and reports."},
    {"key": "temperature_log", "name": "Temperature Log", "ready": True,
     "about": "Coolers, freezers and sanitizer stations checked at three set times a day by the "
              "person on duty, with Safe, Warning and Danger colours, re-checks, comments, "
              "photos and the Repair List. Alerts for red, yellow and missed readings, a rolling "
              "90-day record, and a PDF report for the food inspector."},
    {"key": "cash_out", "name": "Cash Out", "ready": True,
     "about": "Count the till, cash sales and payouts, see over/short, local purchases, "
              "wastage and staff meals. Managers approve."},
    {"key": "order_sheet", "name": "Digital Order Sheet", "ready": True,
     "about": "Count on hand by category, order quantities worked out from the pars in full cases, "
              "split cases and special orders, then place the order by hand with the supplier and "
              "enter their order number (no supplier website is connected). Receiving with "
              "corrections, shortages and claims, invoice upload and checking, price alerts, and "
              "3 months of orders before they are archived."},
    {"key": "inspection", "name": "Inspection", "ready": True,
     "about": "In-house inspections by managers or supervisors (Pass, Needs attention or Fail, "
              "with photos and no score) every month, and Corporate's unannounced surprise "
              "inspections, scored by area with grade bands and optional rankings. Ready-made "
              "templates, import and export, corrective actions, trend charts and reports."},
    {"key": "compliance", "name": "Compliance Folder", "ready": True,
     "about": "Licenses, staff certificates, safety services, insurance, GST and PST, year-end "
              "and corporate registry, each with its expiry or due date and reminders."},
    {"key": "emergency_contacts", "name": "Emergency Contact List", "ready": True,
     "about": "2 to 3 ranked contacts for every service (plumber, HVAC, landlord, utilities...), "
              "one-tap Call, Text and Email, the service call log, and step-by-step emergency "
              "instructions for all staff, also offline."},
    {"key": "login_vault", "name": "Login Vault", "ready": True,
     "about": "Every login, code and service contact of the location in one place, encrypted. "
              "Each location has its own vault; the owner chooses who can open it, and every "
              "reveal is logged."},
    {"key": "manuals", "name": "Manuals Library", "ready": True,
     "about": "Every manual, chart and guide in folders: read on phones and location devices, "
              "search the words inside, pin favourites, print (when allowed) with a footer and "
              "a poster QR code, and save manuals for offline reading."},
    {"key": "branding_orders", "name": "Branding and Corporate Supply Orders", "ready": True,
     "about": "Order branded and corporate-only supplies from head office: the catalog with "
              "sizes and options, the cart with GST and PST, pickup or delivery, Corporate's "
              "approval and every step to the door, receipt with a signature, problems with "
              "photos, reorder, repeat orders and the starter kit."},
    {"key": "marketing", "name": "Marketing and Social Media", "ready": True,
     "about": "The 3-month promotion calendar with holidays and blackout dates, the post "
              "calendar with Corporate's brand check before anything is posted, the asset "
              "library, print and signage with quotes and proofs, special promotion requests, "
              "in-store displays with photos, results and the marketing budget."},
    {"key": "shift_log", "name": "Shift Log and Team Chat", "ready": True,
     "about": "One shift log per location (shift notes, handover note, manager log, tags, photos, "
              "sign-off and acknowledgement) and the team chat: channels, threads, @mentions, "
              "Urgent, pins, read receipts, announcements and private chats. Notes become "
              "tasks in one click. Works without internet."},
]
for _n, _m in enumerate(MODULES, 1):
    _m["number"], _m["phase"] = _n, 1

# Phase 2: Inventory Management, one module, next to Task Management (Restaurants only, like it).
PHASE2 = {"number": 2, "name": "Inventory Management"}
PHASE2_MODULES = [
    {"key": "inventory", "name": "Inventory Management and Food Cost", "ready": True, "number": 1, "phase": 2,
     "about": "Vendors and product prices, prep and menu recipes with their cost, purchases from invoices "
              "(typed in or uploaded) and Cash Out local purchases, wastage from Cash Out, transfers between "
              "locations, weekly, monthly and quarterly counts with critical items, sales entered by hand or "
              "uploaded, actual vs theoretical food cost against the target, alerts and reports. Vendor "
              "platforms and POS systems are not connected yet: everything can be entered by hand."},
]
PHASES = {1: (PHASE, MODULES), 2: (PHASE2, PHASE2_MODULES)}
ALL_MODULES = MODULES + PHASE2_MODULES
BY_KEY = {m["key"]: m for m in ALL_MODULES}

# Roles that may only use some modules. An accountant (an outside person, "full package" brands
# only) sees nothing but the Compliance Folder's Tax Filings; the social media team (an outside
# agency) nothing but Marketing and Social Media; a Corporate inspector nothing but Inspection.
ONLY_MODULES = {"accountant": {"compliance"}, "social_media": {"marketing"},
                "inspector": {"inspection"}}


def role_may_use(user, module: str) -> bool:
    if getattr(user, "role", None) == "corporate":
        # A Corporate team member: only the modules their Corporate Panel access reaches.
        from .corporate import member_modules
        return module in member_modules(user)
    allowed = ONLY_MODULES.get(getattr(user, "role", None) or "")
    return allowed is None or module in allowed


def taken_modules(db: Session, brand_id: str | None) -> set[str]:
    """The modules a brand has taken (its plan, set by the main admin)."""
    if not brand_id:
        return set()
    return set(db.scalars(select(BrandModule.module).where(BrandModule.brand_id == brand_id,
                                                          BrandModule.taken.is_(True))))


def is_on(db: Session, location_id: str, module: str) -> bool:
    """On at the location, and taken by its brand."""
    if not BY_KEY.get(module, {}).get("ready"):
        return False
    return bool(db.scalar(
        select(LocationModule.id).join(Location, Location.id == LocationModule.location_id)
        .join(BrandModule, (BrandModule.brand_id == Location.brand_id) & (BrandModule.module == module))
        .where(LocationModule.location_id == location_id, LocationModule.module == module,
               LocationModule.enabled.is_(True), BrandModule.taken.is_(True)).limit(1)))


def enabled_map(db: Session) -> dict[str, set[str]]:
    """module key -> location ids where it is turned on (ready modules taken by the brand only)."""
    out: dict[str, set[str]] = {m["key"]: set() for m in ALL_MODULES if m["ready"]}
    q = (select(LocationModule.module, LocationModule.location_id)
         .join(Location, Location.id == LocationModule.location_id)
         .join(BrandModule, (BrandModule.brand_id == Location.brand_id) & (BrandModule.module == LocationModule.module))
         .where(LocationModule.enabled.is_(True), BrandModule.taken.is_(True)))
    for module, loc_id in db.execute(q):
        if module in out:
            out[module].add(loc_id)
    return out
