"""Compliance Folder (Phase 1 Task Management, module 8), following SOP - Compliance Folder Module.

Who is who here (SOP section 3): the location's Owner, Managers, Staff (supervisors count as
staff: their own certificates only), an Accountant (only the Tax Filings folder, only for a
brand with the full package, and only when the owner gives them access), and Corporate (the
platform admins), who see every location and company and run the reports.

Everything is kept: a renewed document is archived, never deleted (SOP section 15).
"""
import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import false, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .deps import is_admin, my_location_ids
from .models import (Brand, ComplianceItem, ComplianceReminder, ComplianceSettings, LegalEntity,
                     Location, TaxSetup, User, UserLocation)
from .phase1 import is_on, role_may_use

MODULE = "compliance"

FOLDERS = {"staff_certs": "Staff certificates", "licenses": "Licenses",
           "safety": "Safety services", "insurance": "Insurance", "tax": "Tax filings",
           "registry": "Corporate registry"}
CERTS = {"food_safe": "Food Safe", "first_aid": "First Aid", "whmis": "WHMIS"}
LICENSES = {"business_license": "Business license",
            "health_safety_license": "Health and safety license"}
SERVICES = {"fire_safety": ("Fire safety services report", 6),
            "hood_cleaning": ("Hood cleaning and inspection", 6),
            "grease_trap": ("Grease trap cleaning", 3)}
YEAR_END_FILINGS = {"t2": "T2 corporation income tax return",
                    "fin_statements": "Financial statements",
                    "payroll_slips": "Payroll year-end slips and summary (T4)"}
TAXES = {"gst": "GST (CRA)", "pst": "PST (Saskatchewan)"}
FREQUENCIES = {"monthly": 1, "quarterly": 3, "annual": 12}
EMPLOYEE_ROLES = ("manager", "supervisor", "staff")  # people with the three certificate slots

KIND_FOLDER = {**{k: "staff_certs" for k in CERTS}, **{k: "licenses" for k in LICENSES},
               "other_license": "licenses", **{k: "safety" for k in SERVICES},
               "insurance_policy": "insurance", "gst": "tax", "pst": "tax", "year_end": "tax",
               **{k: "tax" for k in YEAR_END_FILINGS}, "year_end_other": "tax",
               "registry_annual": "registry"}

# SOP section 14: the first reminder, in days (the owner can change these), and section 6/10/
# 11/13: the reminders after it. Overdue items are reminded every day.
LEAD = {
    "staff_cert": (60, "Staff certificates (Food Safe, First Aid, WHMIS)", "location"),
    "license": (60, "Business license, health and safety license and other licenses", "location"),
    "fire_safety": (30, "Fire safety services report", "location"),
    "hood_cleaning": (30, "Hood cleaning and inspection", "location"),
    "grease_trap": (14, "Grease trap cleaning", "location"),
    "insurance": (90, "Business insurance renewal", "both"),
    "sales_tax": (14, "GST and PST filings", "location"),
    "year_end": (60, "Year-end: start collecting records, days before the year-end", "entity"),
    "year_end_filing": (30, "Year-end filings (T2 and related), days before each due date",
                        "entity"),
    "registry": (60, "Corporate registry annual filing", "entity"),
}
REPEATS = {"staff_cert": [30, 14, 7, 0], "license": [30, 14, 7, 0], "insurance": [30, 14, 7, 0],
           "registry": [30, 14, 7, 0], "fire_safety": [7, 0], "hood_cleaning": [7, 0],
           "grease_trap": [7, 0], "sales_tax": [7, 3, 0], "year_end": [],
           "year_end_filing": [14, 7, 0]}
AUDIENCE = {"staff_certs": ["person", "manager", "owner"], "licenses": ["manager", "owner"],
            "safety": ["owner", "manager"], "insurance": ["owner", "manager"],
            "tax": ["owner"], "registry": ["owner"]}

# Document types. "single": a new one replaces (archives) the one before it on the same item.
DOC_TYPES = {
    "certificate": ("Certificate", True), "license": ("License", True),
    "report": ("Service report", False), "receipt": ("Service receipt or record", False),
    "policy": ("Policy", True), "certificate_of_insurance": ("Certificate of insurance", True),
    "declarations": ("Declarations page", True), "wording": ("Policy wording", False),
    "endorsement": ("Endorsement", False), "deductible_schedule": ("Deductible schedule", False),
    "return": ("Return", False), "confirmation": ("Filing confirmation", False),
    "payment_confirmation": ("Payment confirmation", False),
    "notice_of_assessment": ("Notice of Assessment", False),
    "financial_statements": ("Financial statements", False),
    "certificate_of_incorporation": ("Certificate of incorporation", True),
    "registry_certificate": ("Registry certificate", True), "articles": ("Articles", True),
    "bylaws": ("Bylaws", True), "annual_filing": ("Annual filing", False),
    "minute_book": ("Minute book", True), "other": ("Other document", False),
}
FOLDER_DOCS = {
    "staff_certs": ["certificate", "other"], "licenses": ["license", "other"],
    "safety": ["report", "receipt", "other"],
    "insurance": ["policy", "certificate_of_insurance", "declarations", "wording", "endorsement",
                  "deductible_schedule", "other"],
    "tax": ["return", "confirmation", "payment_confirmation", "notice_of_assessment",
            "financial_statements", "other"],
    "registry": ["certificate_of_incorporation", "registry_certificate", "articles", "bylaws",
                 "annual_filing", "minute_book", "other"],
}

WORDS = {  # status words per kind of item
    "expiry": {"ok": "Valid", "soon": "Expiring soon", "bad": "Expired", "missing": "Missing"},
    "service": {"ok": "Up to date", "soon": "Due soon", "bad": "Overdue", "missing": "Missing"},
    "filing": {"ok": "Upcoming", "soon": "Due soon", "bad": "Overdue", "missing": "Missing",
               "done": "Filed"},
}


# ----------------------------------------------------------------------------- dates

def today() -> date:
    return date.today()


def d(s) -> date | None:
    if not s:
        return None
    if isinstance(s, date):
        return s
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def nice(s) -> str:
    v = d(s)
    return f"{v:%b} {v.day}, {v.year}" if v else ""


def last_day(y: int, m: int) -> int:
    return calendar.monthrange(y, m)[1]


def add_months(v: date, n: int) -> date:
    """n months later; the last day of a month stays the last day."""
    y, m = divmod(v.month - 1 + n, 12)
    y, m = v.year + y, m + 1
    if v.day == last_day(v.year, v.month):
        return date(y, m, last_day(y, m))
    return date(y, m, min(v.day, last_day(y, m)))


def due_after(period_end: date, months: int, day: int) -> date:
    t = add_months(date(period_end.year, period_end.month, 1), months)
    return date(t.year, t.month, last_day(t.year, t.month) if not day
                else min(day, last_day(t.year, t.month)))


def lead_key(kind: str) -> str:
    if kind in CERTS:
        return "staff_cert"
    if kind in LICENSES or kind == "other_license":
        return "license"
    if kind in SERVICES:
        return kind
    if kind in ("gst", "pst"):
        return "sales_tax"
    if kind in YEAR_END_FILINGS or kind == "year_end_other":
        return "year_end_filing"
    return {"insurance_policy": "insurance", "year_end": "year_end",
            "registry_annual": "registry"}.get(kind, "license")


def family(kind: str) -> str:
    if kind in SERVICES:
        return "service"
    if kind in ("gst", "pst", "registry_annual", "year_end_other", "year_end") \
            or kind in YEAR_END_FILINGS:
        return "filing"
    return "expiry"


# ----------------------------------------------------------------------------- who sees what

@dataclass
class Ctx:
    user: User
    roles: dict = field(default_factory=dict)      # location id -> owner/manager/staff/...
    locs: dict = field(default_factory=dict)       # location id -> Location
    settings: dict = field(default_factory=dict)   # location id -> ComplianceSettings
    full_package: bool = False


def location_ids(db: Session, user: User) -> list[str]:
    if not role_may_use(user, MODULE):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_name(user: User) -> str:
    if is_admin(user):
        return "corporate"
    r = user.role or ""
    return r if r in ("owner", "manager", "accountant") else "staff"


def ctx_for(db: Session, user: User) -> Ctx:
    c = Ctx(user=user)
    ids = location_ids(db, user)
    r = role_name(user)
    for loc in db.scalars(select(Location).where(Location.id.in_(ids))) if ids else []:
        c.roles[loc.id], c.locs[loc.id] = r, loc
        c.settings[loc.id] = settings_for(db, loc.id)
    if not is_admin(user) and user.brand_id:
        b = db.get(Brand, user.brand_id)
        c.full_package = bool(b and b.full_package)
    return c


def settings_for(db: Session, location_id: str) -> ComplianceSettings:
    s = db.get(ComplianceSettings, location_id)
    if not s:
        s = ComplianceSettings(location_id=location_id, lead_days={}, managers_see_insurance=True,
                               tax_people=[], registry_people=[], required_certs=list(CERTS))
        db.add(s)
        db.flush()
    return s


def can_view(c: Ctx, folder: str, loc_id: str | None, person_id: str | None = None) -> bool:
    r = c.roles.get(loc_id or "")
    if not r:
        return False
    if r in ("owner", "corporate"):
        return True
    s = c.settings[loc_id]
    if r == "manager":
        if folder in ("staff_certs", "licenses", "safety"):
            return True
        if folder == "insurance":
            return bool(s.managers_see_insurance)
        if folder == "tax":
            return c.user.id in (s.tax_people or [])
        if folder == "registry":
            return c.user.id in (s.registry_people or [])
        return False
    if r == "accountant":
        return folder == "tax" and c.full_package and c.user.id in (s.tax_people or [])
    return folder == "staff_certs" and person_id == c.user.id


def can_edit(c: Ctx, folder: str, loc_id: str | None, action: str = "edit",
             person_id: str | None = None) -> bool:
    """action: edit (change details), upload (add a document), file (record a filing),
    setup (tax set-up, settings, companies), remove (archive a document)."""
    r = c.roles.get(loc_id or "")
    if r == "owner":
        return True
    if r == "manager":
        return folder in ("staff_certs", "licenses", "safety") and action in ("edit", "upload")
    if r == "accountant":
        return action in ("upload", "file") and can_view(c, "tax", loc_id) and folder == "tax"
    if r == "staff":
        return folder == "staff_certs" and action == "upload" and person_id == c.user.id
    return False


def entity_locations(db: Session, entity_id: str) -> list[str]:
    return list(db.scalars(select(Location.id).where(Location.entity_id == entity_id,
                                                     Location.archived.is_(False))))


def can_entity(c: Ctx, db: Session, folder: str, entity_id: str, action: str = "view") -> bool:
    for loc_id in entity_locations(db, entity_id):
        if action == "view" and can_view(c, folder, loc_id):
            return True
        if action != "view" and can_edit(c, folder, loc_id, action):
            return True
    if action in ("view", "edit", "setup"):  # a company an owner made before linking locations
        e = db.get(LegalEntity, entity_id)
        if e and e.created_by == c.user.id and c.user.role == "owner":
            return True
    return False


def visible_entities(db: Session, c: Ctx, folder: str | None = None) -> list[LegalEntity]:
    ids = {l.entity_id for l in c.locs.values() if l.entity_id}
    q = select(LegalEntity).where(LegalEntity.active.is_(True))
    if c.user.role == "owner":
        q = q.where(or_(LegalEntity.id.in_(ids), LegalEntity.created_by == c.user.id))
    else:
        q = q.where(LegalEntity.id.in_(ids))
    out = []
    for e in db.scalars(q.order_by(LegalEntity.legal_name)):
        if folder is None or can_entity(c, db, folder, e.id):
            out.append(e)
    return out


def person_locations(db: Session, person_id: str) -> list[str]:
    return list(db.scalars(select(UserLocation.location_id)
                           .where(UserLocation.user_id == person_id)))


def item_access(c: Ctx, db: Session, item: ComplianceItem, action: str = "view") -> bool:
    if item.folder == "staff_certs" and item.person_id:
        places = [l for l in person_locations(db, item.person_id) if l in c.roles] \
            or ([item.location_id] if item.location_id in c.roles else [])
        if action == "view":
            return any(can_view(c, "staff_certs", l, item.person_id) for l in places)
        return any(can_edit(c, "staff_certs", l, action, item.person_id) for l in places)
    if item.location_id:
        if action == "view":
            return can_view(c, item.folder, item.location_id)
        return can_edit(c, item.folder, item.location_id, action)
    if item.entity_id:
        return can_entity(c, db, item.folder, item.entity_id, action)
    return False


def lead_days(db: Session, item: ComplianceItem) -> int:
    key = lead_key(item.kind)
    default = LEAD[key][0]
    if item.location_id:
        s = db.get(ComplianceSettings, item.location_id)
        v = (s.lead_days or {}).get(key) if s else None
    elif item.entity_id:
        e = db.get(LegalEntity, item.entity_id)
        v = (e.lead_days or {}).get(key) if e else None
    else:
        v = None
    return int(v) if v not in (None, "") else default


# ----------------------------------------------------------------------------- status

def targets(item: ComplianceItem) -> list[tuple[str, date]]:
    """The dates still to be met. Filed or done items have none."""
    if item.status in ("filed", "done", "replaced", "archived") or not item.active:
        return []
    f = item.fields or {}
    out = []
    if item.kind == "t2" and f.get("balance_due") and not f.get("balance_paid_date"):
        out.append(("Balance due", d(f["balance_due"])))
    if item.kind in ("gst", "pst") and f.get("payment_due") and f["payment_due"] != item.due_date:
        out.append(("Payment due", d(f["payment_due"])))
    if item.due_date:
        label = {"expiry": "Expires", "service": "Due"}.get(family(item.kind), "Due")
        if item.kind == "insurance_policy":
            label = "Renewal"
        elif item.kind == "year_end":
            label = "Year-end"
        out.append((label, d(item.due_date)))
    return [(k, v) for k, v in out if v]


def status_of(db: Session, item: ComplianceItem | None, lead: int | None = None) -> dict:
    """bucket: ok / soon / bad / missing / done / info, with the words for this kind."""
    if item is None:
        return {"bucket": "missing", "label": "Missing", "days": None, "date": None}
    fam = family(item.kind)
    words = WORDS[fam]
    if item.status in ("filed", "done"):
        return {"bucket": "done", "label": "Done" if item.kind == "fin_statements"
                else words.get("done", "Done"), "days": None, "date": item.done_date}
    if item.status in ("replaced", "archived") or not item.active:
        return {"bucket": "info", "label": "Archived", "days": None, "date": item.due_date}
    ts = targets(item)
    if not ts:
        if item.kind == "fin_statements":
            return {"bucket": "ok", "label": "To do", "days": None, "date": None}
        return {"bucket": "missing", "label": words["missing"], "days": None, "date": None}
    label, when = min(ts, key=lambda t: t[1])
    days = (when - today()).days
    if item.kind == "year_end":
        return {"bucket": "info", "label": "Year-end" if days >= 0 else "Year ended",
                "days": days, "date": when.isoformat(), "target": label}
    lead = lead if lead is not None else lead_days(db, item)
    bucket = "bad" if days < 0 else "soon" if days <= lead else "ok"
    return {"bucket": bucket, "label": words[bucket], "days": days, "date": when.isoformat(),
            "target": label}


# ----------------------------------------------------------------------------- reminders

def milestones(key: str, lead: int) -> list[int]:
    return sorted({lead, *[r for r in REPEATS[key] if r < lead]}, reverse=True)


def _when_phrase(kind: str, label: str, when: date, days: int) -> str:
    verb = "expires" if family(kind) == "expiry" and kind != "insurance_policy" else "is due"
    if kind == "insurance_policy":
        verb = "renews"
    if label in ("Balance due", "Payment due"):
        verb = "payment is due"
    if days > 0:
        return f"{verb} in {days} day{'s' if days != 1 else ''}, on {nice(when)}"
    if days == 0:
        return f"{verb} today ({nice(when)})"
    past = {"expires": "expired", "renews": "was due for renewal"}.get(verb, "was due")
    if verb == "payment is due":
        past = "payment was due"
    return f"{past} on {nice(when)}, {-days} day{'s' if days != -1 else ''} ago"


def describe(db: Session, item: ComplianceItem) -> str:
    """Who or where the item is about, for messages."""
    parts = []
    if item.person_id:
        p = db.get(User, item.person_id)
        parts.append(p.name if p else "")
    if item.location_id:
        loc = db.get(Location, item.location_id)
        parts.append(loc.name if loc else "")
    elif item.entity_id:
        e = db.get(LegalEntity, item.entity_id)
        parts.append(e.legal_name if e else "")
    return ", ".join(x for x in parts if x)


def reminder_message(db: Session, item: ComplianceItem, label: str, when: date, days: int) -> str:
    who = describe(db, item)
    if item.kind == "year_end":
        return (f"{who}: the year-end is in {days} days ({nice(when)}). Start collecting the "
                "records for the accountant.")
    name = item.name
    if label == "Balance due":
        name = f"{item.name}: balance"
    msg = f"{name} ({who}) {_when_phrase(item.kind, label, when, days)}."
    if days < 0:
        msg += {"expiry": " Upload the new document.", "service": " Book the service and upload "
                "the report.", "filing": " File it and upload the confirmation."}[family(item.kind)]
    return msg[:400]


def refresh(db: Session, location_ids: list[str]) -> int:
    """Create the reminders that are due today for these locations (and their companies and
    people). Safe to call often: each reminder is made once."""
    if not location_ids:
        return 0
    ents = set(db.scalars(select(Location.entity_id).where(Location.id.in_(location_ids),
                                                           Location.entity_id.is_not(None))))
    people = set(db.scalars(select(UserLocation.user_id)
                            .where(UserLocation.location_id.in_(location_ids))))
    ensure_year_ends(db, ents)
    q = select(ComplianceItem).where(
        ComplianceItem.active.is_(True), ComplianceItem.status == "open",
        or_(ComplianceItem.location_id.in_(location_ids),
            ComplianceItem.entity_id.in_(ents) if ents else false(),
            ComplianceItem.person_id.in_(people) if people else false()))
    made, now = 0, today()
    keys = []
    for item in db.scalars(q):
        lk = lead_key(item.kind)
        lead = lead_days(db, item)
        for label, when in targets(item):
            days = (when - now).days
            if days < 0:
                if item.kind == "year_end":
                    continue
                mark = f"late:{now.isoformat()}"
            else:
                hit = [m for m in milestones(lk, lead) if days <= m]
                if not hit:
                    continue
                mark = f"m{min(hit)}"
            keys.append((item, label, when, days,
                         f"{item.id}:{label}:{when.isoformat()}:{mark}"[:200]))
    if not keys:
        return 0
    have = set(db.scalars(select(ComplianceReminder.key)
                          .where(ComplianceReminder.key.in_([k[4] for k in keys]))))
    for item, label, when, days, key in keys:
        if key in have:
            continue
        loc_id = item.location_id
        if item.folder == "staff_certs":
            loc_id = None  # shown to the managers and owners of every location the person works at
        db.add(ComplianceReminder(item_id=item.id, location_id=loc_id, entity_id=item.entity_id,
                                  person_id=item.person_id, audience=AUDIENCE[item.folder],
                                  folder=item.folder, key=key, due_date=when.isoformat(),
                                  message=reminder_message(db, item, label, when, days),
                                  read_by=[]))
        made += 1
    try:
        db.commit()
    except IntegrityError:  # someone else made the same reminder at the same moment
        db.rollback()
    return made


def reminder_visible(c: Ctx, db: Session, r: ComplianceReminder) -> bool:
    aud = r.audience or []
    if "person" in aud and r.person_id == c.user.id:
        return True
    roles = []
    if r.folder == "staff_certs" and r.person_id:
        places = [l for l in person_locations(db, r.person_id) if l in c.roles]
    elif r.location_id:
        places = [r.location_id] if r.location_id in c.roles else []
    elif r.entity_id:
        places = [l for l in entity_locations(db, r.entity_id) if l in c.roles]
    else:
        places = []
    for loc_id in places:
        role = c.roles[loc_id]
        if role in aud and can_view(c, r.folder, loc_id, r.person_id):
            roles.append(role)
    return bool(roles)


# ----------------------------------------------------------------------------- set-ups

def ensure_services(db: Session, location_id: str) -> list[ComplianceItem]:
    have = {i.kind: i for i in db.scalars(select(ComplianceItem).where(
        ComplianceItem.location_id == location_id, ComplianceItem.folder == "safety",
        ComplianceItem.active.is_(True)))}
    for kind, (name, months) in SERVICES.items():
        if kind not in have:
            have[kind] = ComplianceItem(folder="safety", kind=kind, location_id=location_id,
                                        name=name, fields={"months": months, "provider": {},
                                                           "provider_history": []})
            db.add(have[kind])
    db.flush()
    return [have[k] for k in SERVICES]


def registry_item(db: Session, entity: LegalEntity) -> ComplianceItem:
    it = db.scalar(select(ComplianceItem).where(ComplianceItem.entity_id == entity.id,
                                                ComplianceItem.kind == "registry_annual",
                                                ComplianceItem.active.is_(True)))
    if not it:
        it = ComplianceItem(folder="registry", kind="registry_annual", entity_id=entity.id,
                            name="Corporate registry annual filing", fields={})
        db.add(it)
        db.flush()
    return it


def next_year_end(mmdd: str, on_or_after: date) -> date:
    m, dd = (int(x) for x in mmdd.split("-"))
    for y in (on_or_after.year, on_or_after.year + 1):
        v = date(y, m, min(dd, last_day(y, m)))
        if v >= on_or_after:
            return v
    raise ValueError("bad year-end")


def add_year_end(db: Session, entity: LegalEntity, ye: date, by: str = "") -> ComplianceItem:
    """A year-end tracker and its filings (SOP section 11). Due dates are the usual ones and
    can be changed to what the accountant says."""
    found = db.scalar(select(ComplianceItem).where(ComplianceItem.entity_id == entity.id,
                                                   ComplianceItem.kind == "year_end",
                                                   ComplianceItem.due_date == ye.isoformat()))
    if found:
        return found
    t = ComplianceItem(folder="tax", kind="year_end", entity_id=entity.id,
                       name=f"Year ended {nice(ye)}", due_date=ye.isoformat(),
                       fields={"year_end": ye.isoformat()}, created_by_name=by)
    db.add(t)
    db.flush()
    feb = date(ye.year + 1, 2, last_day(ye.year + 1, 2))
    rows = [("t2", add_months(ye, 6), {"balance_due": add_months(ye, 3).isoformat()}),
            ("fin_statements", None, {}), ("payroll_slips", feb, {"calendar_year": ye.year})]
    for kind, due, extra in rows:
        db.add(ComplianceItem(folder="tax", kind=kind, entity_id=entity.id, parent_id=t.id,
                              name=YEAR_END_FILINGS[kind], due_date=due.isoformat() if due
                              else None, fields=extra, created_by_name=by))
    db.flush()
    return t


def ensure_year_ends(db: Session, entity_ids) -> None:
    """Each company with a fiscal year-end always has a tracker for its next year-end."""
    for eid in entity_ids:
        e = db.get(LegalEntity, eid)
        if e and e.active and e.fiscal_year_end:
            try:
                add_year_end(db, e, next_year_end(e.fiscal_year_end, today()))
            except ValueError:
                pass


def build_periods(db: Session, setup: TaxSetup, by: str = "", ahead_months: int = 12) -> int:
    """Filing periods from the first period end until a year from today. Keeps every period
    already there; rebuilding first removes only future ones nobody has worked on."""
    step = FREQUENCIES[setup.frequency]
    end = d(setup.period_end)
    have = {i.fields.get("period_end") for i in db.scalars(select(ComplianceItem).where(
        ComplianceItem.parent_id == setup.id))}
    stop = add_months(today(), ahead_months)
    made = 0
    while end <= stop and made < 400:
        start = add_months(end, -step) + timedelta(days=1)
        if end.isoformat() not in have:
            due = due_after(end, setup.due_months, setup.due_day)
            name = f"{setup.tax.upper()} {nice(start)} to {nice(end)}"
            db.add(ComplianceItem(folder="tax", kind=setup.tax, location_id=setup.location_id,
                                  entity_id=setup.entity_id, parent_id=setup.id, name=name,
                                  due_date=due.isoformat(), created_by_name=by,
                                  fields={"period_start": start.isoformat(),
                                          "period_end": end.isoformat(), "payment_due": None,
                                          "frequency": setup.frequency}))
            made += 1
        end = add_months(end, step)
    db.flush()
    return made


def archive_person_certs(db: Session, person: User, active: bool) -> int:
    """SOP 7.5: when someone leaves, their certificates are archived, not deleted (and come back
    if the account is turned on again)."""
    n = 0
    for it in db.scalars(select(ComplianceItem).where(ComplianceItem.person_id == person.id,
                                                      ComplianceItem.folder == "staff_certs")):
        if active and it.status == "archived":
            it.active, it.status = True, "open"
            n += 1
        elif not active and it.active:
            it.active, it.status = False, "archived"
            n += 1
    return n


def province_needs_pst(loc: Location) -> bool:
    return (loc.province or "").upper() == "SK"
