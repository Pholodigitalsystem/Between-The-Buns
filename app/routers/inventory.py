"""Inventory Management and Food Cost (Phase 2, one module). The rules are in app/inventory.py.

Vendor platforms, emailed invoices and POS systems are NOT connected (no process for them yet):
invoices and sales are typed in or uploaded from CSV, Excel or text PDF files. See
app/inventory_connectors.py for where connections plug in later."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import inventory as iv
from .. import inventory_connectors as connectors
from .. import notices
from .. import recipe_import as ri
from .. import sheet_import as si
from ..audit import audit
from ..checklist import business_day, local_now
from ..checklist_files import pdf_table, to_csv, to_xlsx
from ..db import get_db
from ..deps import current_user
from ..models import (IvAlert, IvCert, IvCount, IvCountLine, IvEvent, IvFile, IvInvoice, IvItemMap, IvLink,
                      IvLocProduct, IvPrice, IvProduct, IvPurchase, IvRecipe, IvRecipeVersion, IvSale, IvTarget,
                      IvTransfer, IvVendor, Location, PcItem, Record, User, uid, utcnow)
from .order_sheet import INVOICE_KNOWN, _invoice_rows

router = APIRouter(prefix="/api/inventory", tags=["inventory management"])

MAX_FILE = 8 * 1024 * 1024
IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
MONEY = Field(None, ge=0, le=1_000_000)


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class LocIn(In):
    location_id: str


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _fail(e: Exception):
    raise HTTPException(422, str(e))


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = iv.role_at(db, user, location_id or "")
    _need(bool(role), "Location not found, or Inventory Management is not turned on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(iv.manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _sup(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(iv.manages(role) or role == "supervisor", "Only a supervisor, a manager, the owner or Corporate can do this")
    return loc, role


def _corp(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(role == "corporate", "Only Corporate can do this")
    return loc, role


def _day(v, what: str = "date") -> date | None:
    try:
        return iv.day_of(v, what)
    except iv.IvError as e:
        _fail(e)


def _range(loc: Location, start: str | None, end: str | None, days: int = 30) -> tuple[date, date]:
    d2 = _day(end) or business_day(loc)
    d1 = _day(start) or d2 - timedelta(days=days)
    _need(d1 <= d2, "The first date must be before the last", 422)
    _need((d2 - d1).days <= 3 * 366, "Choose at most 3 years", 422)
    return d1, d2


def _when(loc: Location, dt) -> str:
    return local_now(loc, dt).strftime("%b %d, %I:%M %p").replace(" 0", " ") if dt else ""


def show(x) -> str:
    if x is None or x == "":
        return ""
    return f"{float(x):.3f}".rstrip("0").rstrip(".")


def _brand_wide(role: str, flag: bool) -> bool:
    _need(not flag or role == "corporate", "Only Corporate adds items for the whole brand")
    return flag


def _may_edit(role: str, loc: Location, obj) -> None:
    """Brand-wide items are Corporate's; a location's own items are its managers'."""
    if obj.location_id is None:
        _need(role == "corporate", "This is a brand-wide item: only Corporate changes it")
    else:
        _need(obj.location_id == loc.id and iv.manages(role), "Only this location's managers change it")


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = iv.location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        role = iv.role_at(db, user, i, ids)
        if role:
            locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id, "role": role,
                         "role_name": iv.ROLE_NAMES.get(role, role)})
    locs.sort(key=lambda x: x["name"].lower())
    return {"locations": locs}


def _meta(db: Session, loc: Location) -> dict:
    st = iv.settings(db, loc)
    return {"count_kinds": iv.COUNT_KINDS, "cert_types": iv.CERT_TYPES, "connections": iv.CONNECTIONS,
            "sale_sources": iv.SALE_SOURCES, "checks": iv.CHECKS, "extra_reasons": iv.EXTRA_REASONS,
            "alerts": iv.ALERTS, "storage": st["storage"], "categories": st["categories"],
            "prep_categories": iv.PREP_CATEGORIES, "base_units": ["g", "mL", "each"],
            "units": ["g", "kg", "lb", "oz", "mL", "L", "fl oz", "gal", "each", "dozen", "case", "bag", "box",
                      "bottle", "can", "jar", "pack", "portion", "batch"],
            "connected": connectors.status(), "keep_years": iv.KEEP_YEARS}


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    st = iv.settings(db, loc)
    today = business_day(loc)
    draft = db.scalar(select(IvCount).where(IvCount.location_id == loc.id, IvCount.status == "draft")
                      .order_by(IvCount.created_at.desc()).limit(1))
    last = db.scalar(select(IvCount).where(IvCount.location_id == loc.id, IvCount.status.in_(("submitted", "approved")))
                     .order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(1))
    out = {"location": {"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id},
           "role": role, "role_name": iv.ROLE_NAMES.get(role, role), "manages": iv.manages(role),
           "supervises": iv.manages(role) or role == "supervisor", "corporate": role == "corporate",
           "runs_here": iv.runs_here(role), "sees_costs": iv.sees_costs(role), "today": today.isoformat(),
           "meta": _meta(db, loc), "draft": count_brief(loc, draft) if draft else None,
           "due": [{"kind": k, "name": iv.COUNT_KINDS[k], "day": d.isoformat(), "days": (d - today).days}
                   for k, d in iv.due_dates(st, today)],
           "has_products": bool(db.scalar(select(IvProduct.id).where(IvProduct.brand_id == loc.brand_id).limit(1))),
           "has_order_sheet": False,
           "unread": len(notices.notices_for(db, user, iv.MODULE, location_id=loc.id, unread_only=True))}
    if iv.manages(role):
        from ..models import OsProduct
        out["has_order_sheet"] = bool(db.scalar(select(OsProduct.id).where(OsProduct.location_id == loc.id).limit(1)))
        out["last"] = count_brief(loc, last) if last else None
        out["alerts"] = db.scalar(select(func.count()).select_from(IvAlert).where(
            IvAlert.location_id == loc.id, IvAlert.state == "open")) or 0
        out["urgent"] = db.scalar(select(func.count()).select_from(IvAlert).where(
            IvAlert.location_id == loc.id, IvAlert.state == "open", IvAlert.urgent.is_(True))) or 0
        out["unassigned"] = sum(1 for x in iv.local_purchases(db, loc, today - timedelta(days=60)) if not x["assigned"])
        out["drafts"] = db.scalar(select(func.count()).select_from(IvInvoice).where(
            IvInvoice.location_id == loc.id, IvInvoice.status == "draft")) or 0
        out["in_transit"] = db.scalar(select(func.count()).select_from(IvTransfer).where(
            IvTransfer.to_id == loc.id, IvTransfer.status == "in_transit")) or 0
        out["unmapped"] = len(_unmapped(db, loc, today - timedelta(days=30), today))
        out["target"] = iv.target_for(db, loc)
    return out


@router.get("/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every location this person runs: the last period's food cost and the open alerts."""
    ids = iv.location_ids(db, user)
    rows = []
    for i in ids:
        role = iv.role_at(db, user, i, ids)
        if not iv.manages(role):
            continue
        loc = db.get(Location, i)
        last = db.scalar(select(IvCount).where(IvCount.location_id == i, IvCount.status.in_(("submitted", "approved")))
                         .order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(1))
        r = (last.result or {}) if last else {}
        rows.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "last_count": last.day.isoformat() if last else "", "start": r.get("start", ""),
                     "sales": r.get("sales"), "actual_pct": r.get("actual_pct"),
                     "theoretical_pct": r.get("theoretical_pct"), "variance": r.get("variance"),
                     "target": r.get("target"), "status": r.get("status", ""), "value": r.get("value"),
                     "alerts": db.scalar(select(func.count()).select_from(IvAlert).where(
                         IvAlert.location_id == i, IvAlert.state == "open")) or 0,
                     "urgent": db.scalar(select(func.count()).select_from(IvAlert).where(
                         IvAlert.location_id == i, IvAlert.state == "open", IvAlert.urgent.is_(True))) or 0})
    rows.sort(key=lambda x: x["name"].lower())
    return {"locations": rows}


# ----------------------------------------------------------------------------- settings

NUMBER_KEYS = {"count_pct", "critical_pct", "usage_pct", "usage_critical_pct", "variance_pts", "price_abs", "price_pct",
               "warn", "urgent", "yield_pct"}
DAY_KEYS = {"unassigned_days", "invoice_days", "over_prep_days"}
BOOL_KEYS = {"location_costing", "monthly", "quarterly", "pars_on", "local_recipes"}


def clean_settings(values: dict, scope: str) -> dict:
    keys = iv.LOCATION_KEYS if scope == "location" else set(iv.DEFAULTS)
    out = {}
    for k, v in values.items():
        if k not in keys:
            continue
        if v is None or v == "":
            if scope == "location" or k == "target":
                out[k] = None
            continue
        try:
            if k in NUMBER_KEYS or k == "target":
                v = float(v)
                if not 0 <= v <= (100 if k != "price_abs" else 10000):
                    raise ValueError
            elif k in DAY_KEYS:
                v = int(v)
                if not 1 <= v <= 60:
                    raise ValueError
            elif k == "weekly_day":
                v = int(v)
                if not 0 <= v <= 6:
                    raise ValueError
            elif k in BOOL_KEYS:
                v = bool(v)
            elif k == "costing":
                if v not in ("latest", "average"):
                    raise ValueError
            elif k in ("storage", "categories"):
                if not isinstance(v, list):
                    raise ValueError
                v = list(dict.fromkeys(iv.text(x, 60) for x in v if iv.text(x, 60)))[:60]
                if not v:
                    raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(422, f"{k.replace('_', ' ').capitalize()}: this value is not allowed")
        out[k] = v
    return out


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, location_id)
    own = (db.get(iv.IvSettings, loc.id).data or {}) if db.get(iv.IvSettings, loc.id) else {}
    return {"brand": iv.brand_settings(db, loc.brand_id), "location": {k: own.get(k) for k in iv.LOCATION_KEYS},
            "effective": iv.settings(db, loc), "location_keys": sorted(iv.LOCATION_KEYS),
            "corporate": role == "corporate", "defaults": iv.DEFAULTS}


class SettingsIn(In):
    location_id: str
    scope: str = "location"
    values: dict


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    _need(body.scope in ("brand", "location"), "Unknown scope", 422)
    if body.scope == "brand":
        _need(role == "corporate", "Only Corporate changes the brand's settings")
        data = iv.save_settings(db, loc.brand_id, "brand", clean_settings(body.values, "brand"), user)
    else:
        vals = clean_settings(body.values, "location")
        if "costing" in vals and vals["costing"] is not None:
            _need(iv.brand_settings(db, loc.brand_id).get("location_costing") or role == "corporate",
                  "Corporate has not allowed locations to choose the costing method")
        data = iv.save_settings(db, loc.id, "location", vals, user)
    audit(db, user, "update", "inventory_settings", loc.id if body.scope == "location" else loc.brand_id,
          f"Inventory settings changed ({body.scope})", new=data, location_id=loc.id)
    db.commit()
    return get_settings(loc.id, user, db)


# ----------------------------------------------------------------------------- vendors

def vendor_out(v: IvVendor, loc: Location, costs: bool) -> dict:
    return {"id": v.id, "name": v.name, "brand_wide": v.location_id is None, "contact": v.contact, "phone": v.phone,
            "email": v.email, "account": (v.accounts or {}).get(loc.id, ""), "order_days": v.order_days or [],
            "cutoff": v.cutoff, "delivery_days": v.delivery_days or [], "min_order": v.min_order if costs else None,
            "terms": v.terms if costs else "", "connection": v.connection,
            "connection_name": iv.CONNECTIONS.get(v.connection, v.connection),
            "connected": connectors.available(v.connection), "notes": v.notes, "active": v.active}


def vendors_for(db: Session, loc: Location, active_only: bool = False) -> list[IvVendor]:
    q = select(IvVendor).where(IvVendor.brand_id == loc.brand_id,
                               or_(IvVendor.location_id.is_(None), IvVendor.location_id == loc.id))
    if active_only:
        q = q.where(IvVendor.active.is_(True))
    return list(db.scalars(q.order_by(IvVendor.name)))


@router.get("/vendors")
def vendors(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    return {"vendors": [vendor_out(v, loc, iv.sees_costs(role)) for v in vendors_for(db, loc)]}


class VendorIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=160)
    brand_wide: bool = False
    contact: str = Field("", max_length=160)
    phone: str = Field("", max_length=40)
    email: str = Field("", max_length=200)
    account: str = Field("", max_length=60)
    order_days: list[int] = []
    cutoff: str = ""
    delivery_days: list[int] = []
    min_order: float | None = MONEY
    terms: str = Field("", max_length=120)
    connection: str = "manual"
    notes: str = Field("", max_length=2000)
    active: bool = True


def _vendor_fields(v: IvVendor, body: VendorIn, loc: Location) -> None:
    _need(all(0 <= d <= 6 for d in body.order_days + body.delivery_days), "Days are 0 (Monday) to 6 (Sunday)", 422)
    if body.cutoff:
        try:
            from ..checklist import parse_hhmm
            parse_hhmm(body.cutoff)
        except ValueError as e:
            _fail(e)
    _need(body.connection in iv.CONNECTIONS, "Unknown connection", 422)
    _need(connectors.available(body.connection),
          f"{iv.CONNECTIONS[body.connection]}: vendor connections are not set up yet. Keep it on "
          "\"Entered by hand or uploaded\".", 422)
    v.name, v.contact, v.phone, v.email = body.name, body.contact, body.phone, body.email
    v.order_days, v.cutoff = sorted(set(body.order_days)), body.cutoff
    v.delivery_days, v.min_order, v.terms = sorted(set(body.delivery_days)), body.min_order, body.terms
    v.connection, v.notes, v.active = body.connection, body.notes, body.active
    acc = dict(v.accounts or {})
    if body.account:
        acc[loc.id] = body.account
    else:
        acc.pop(loc.id, None)
    v.accounts = acc


@router.post("/vendors")
def add_vendor(body: VendorIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    dup = db.scalar(select(IvVendor.id).where(IvVendor.brand_id == loc.brand_id,
                                              func.lower(IvVendor.name) == body.name.lower(),
                                              or_(IvVendor.location_id.is_(None), IvVendor.location_id == loc.id)))
    _need(not dup, "There is already a vendor with this name", 409)
    v = IvVendor(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id, accounts={},
                 updated_by_name=iv.name_of(user), created_at=utcnow(), updated_at=utcnow())
    _vendor_fields(v, body, loc)
    db.add(v)
    audit(db, user, "create", "inventory_vendor", v.id, f"Vendor added: {v.name}", location_id=loc.id)
    db.commit()
    return vendor_out(v, loc, True)


@router.put("/vendors/{vid}")
def edit_vendor(vid: str, body: VendorIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    v = db.get(IvVendor, vid)
    _need(bool(v) and v.brand_id == loc.brand_id and v.location_id in (None, loc.id), "Vendor not found", 404)
    if v.location_id is None and role != "corporate":
        # a location keeps its own account number with a brand vendor; the rest is Corporate's
        acc = dict(v.accounts or {})
        acc[loc.id] = iv.text(body.account, 60)
        v.accounts = acc
    else:
        _may_edit(role, loc, v)
        _vendor_fields(v, body, loc)
    v.updated_by_name, v.updated_at = iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_vendor", v.id, f"Vendor changed: {v.name}", location_id=loc.id)
    db.commit()
    return vendor_out(v, loc, True)


# ----------------------------------------------------------------------------- products

def product_out(db: Session, p: IvProduct, loc: Location, costs: bool, crit: set, lps: dict, ctx=None) -> dict:
    lp = lps.get(p.id)
    here = ctx.latest(p.id) if ctx and costs else None
    return {"id": p.id, "name": p.name, "brand_wide": p.location_id is None, "category": p.category,
            "storage": p.storage, "sort": p.sort, "vendor_id": p.vendor_id, "code": p.code,
            "purchase_unit": p.purchase_unit, "count_unit": p.count_unit, "base_unit": p.base_unit,
            "per_count": p.per_count, "per_purchase": p.per_purchase,
            "count_per_purchase": round(p.per_purchase / (p.per_count or 1), 4),
            "units": iv.units_for(p), "critical": p.id in crit, "critical_brand": p.critical, "high_cost": p.high_cost,
            "active": p.active, "pars": (lp.pars if lp else []) or [], "safety": lp.safety if lp else None,
            "other_vendors": p.other_vendors or [],
            **({"price": p.price, "price_here": iv.r2(here * (p.per_purchase or 1)) if here is not None else None,
                "price_day": p.price_day.isoformat() if p.price_day else "", "price_source": p.price_source,
                "count_price": iv.r2(here * (p.per_count or 1)) if here is not None else None,
                "contract_price": p.contract_price,
                "contract_from": p.contract_from.isoformat() if p.contract_from else "",
                "contract_to": p.contract_to.isoformat() if p.contract_to else "",
                "alert_abs": p.alert_abs, "alert_pct": p.alert_pct, "usage_pct": p.usage_pct} if costs else {})}


def _lps(db: Session, loc: Location) -> dict:
    return {x.product_id: x for x in db.scalars(select(IvLocProduct).where(IvLocProduct.location_id == loc.id))}


@router.get("/products")
def products(location_id: str, all: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    costs = iv.sees_costs(role)
    crit, lps, ctx = iv.critical_ids(db, loc), _lps(db, loc), iv.Ctx(db, loc)
    rows = iv.products_for(db, loc, active_only=not (all and iv.manages(role)))
    return {"products": [product_out(db, p, loc, costs, crit, lps, ctx) for p in rows],
            "vendors": [{"id": v.id, "name": v.name} for v in vendors_for(db, loc)]}


class ProductIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=200)
    brand_wide: bool = False
    category: str = Field("", max_length=80)
    storage: str = Field("", max_length=80)
    sort: int = Field(0, ge=0, le=100000)
    vendor_id: str | None = None
    code: str = Field("", max_length=40)
    purchase_unit: str = Field("case", min_length=1, max_length=30)
    count_unit: str = Field("each", min_length=1, max_length=30)
    count_per_purchase: float = Field(1, gt=0, le=100000)
    base_unit: str = ""
    per_count: float | None = Field(None, gt=0, le=1_000_000)
    price: float | None = MONEY
    contract_price: float | None = MONEY
    contract_from: str = ""
    contract_to: str = ""
    critical: bool = False
    high_cost: bool = False
    alert_abs: float | None = Field(None, ge=0, le=10000)
    alert_pct: float | None = Field(None, ge=0, le=100)
    usage_pct: float | None = Field(None, ge=0, le=100)
    other_vendors: list[dict] = []
    active: bool = True


def unit_fields(count_unit: str, count_per_purchase: float, base_unit: str, per_count: float | None) -> dict:
    """The count unit decides the base unit when it is a standard one (kg -> g); otherwise (a bag,
    a tub) the base unit and how many base units one count unit holds are given, or it is each."""
    f = iv.family(count_unit)
    if f:
        base, pc = f
    else:
        try:
            base = iv.base_of(base_unit) if base_unit else "each"
        except iv.IvError as e:
            _fail(e)
        pc = per_count or 1
    return {"base_unit": base, "per_count": pc, "per_purchase": pc * count_per_purchase}


def _product_fields(db: Session, p: IvProduct, body: ProductIn, loc: Location) -> None:
    if body.vendor_id:
        v = db.get(IvVendor, body.vendor_id)
        _need(bool(v) and v.brand_id == loc.brand_id, "Vendor not found", 422)
        _need(p.location_id is not None or v.location_id is None,
              "A brand-wide product needs a brand-wide vendor", 422)
    others = []
    for o in body.other_vendors[:5]:
        v = db.get(IvVendor, str(o.get("vendor_id") or ""))
        if v and v.brand_id == loc.brand_id:
            try:
                price = si.number(o.get("price"), "price")
            except si.ImportProblem as e:
                _fail(e)
            others.append({"vendor_id": v.id, "code": iv.text(o.get("code"), 40), "price": price})
    p.name, p.category, p.storage, p.sort = body.name, body.category, body.storage, body.sort
    p.vendor_id, p.code, p.other_vendors = body.vendor_id or None, body.code, others
    p.purchase_unit, p.count_unit = body.purchase_unit, body.count_unit
    for k, v in unit_fields(body.count_unit, body.count_per_purchase, body.base_unit, body.per_count).items():
        setattr(p, k, v)
    p.contract_price = body.contract_price
    p.contract_from, p.contract_to = _day(body.contract_from, "contract start"), _day(body.contract_to, "contract end")
    _need(not (p.contract_from and p.contract_to and p.contract_to < p.contract_from),
          "The contract ends before it starts", 422)
    p.critical, p.high_cost = body.critical, body.high_cost
    p.alert_abs, p.alert_pct, p.usage_pct, p.active = body.alert_abs, body.alert_pct, body.usage_pct, body.active


def _dup_product(db: Session, loc: Location, name: str, code: str, but: str = "") -> bool:
    q = select(IvProduct.id).where(IvProduct.brand_id == loc.brand_id, IvProduct.active.is_(True), IvProduct.id != but,
                                   or_(IvProduct.location_id.is_(None), IvProduct.location_id == loc.id))
    return bool(db.scalar(q.where(func.lower(IvProduct.name) == name.lower()).limit(1)) or
                (code and db.scalar(q.where(func.lower(IvProduct.code) == code.lower()).limit(1))))


@router.post("/products")
def add_product(body: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    _need(not _dup_product(db, loc, body.name, body.code), "There is already a product with this name or item code",
          409)
    p = IvProduct(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id,
                  updated_by_name=iv.name_of(user), created_at=utcnow(), updated_at=utcnow())
    _product_fields(db, p, body, loc)
    db.add(p)
    if body.price is not None:
        p.price, p.price_day, p.price_source = body.price, business_day(loc), "manual"
        db.flush()
        db.add(IvPrice(product_id=p.id, location_id=None if wide else loc.id, vendor_id=p.vendor_id, old=None,
                       new=body.price, source="manual", ref="Added", day=business_day(loc), by_name=iv.name_of(user)))
    audit(db, user, "create", "inventory_product", p.id, f"Product added: {p.name}", location_id=loc.id)
    db.commit()
    return product_out(db, p, loc, True, iv.critical_ids(db, loc), _lps(db, loc), iv.Ctx(db, loc))


def _product(db: Session, loc: Location, pid: str) -> IvProduct:
    p = db.get(IvProduct, pid)
    _need(bool(p) and p.brand_id == loc.brand_id and p.location_id in (None, loc.id), "Product not found", 404)
    return p


@router.put("/products/{pid}")
def edit_product(pid: str, body: ProductIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    p = _product(db, loc, pid)
    _may_edit(role, loc, p)
    _need(not _dup_product(db, loc, body.name, body.code, p.id),
          "There is already a product with this name or item code", 409)
    before = {"name": p.name, "per_purchase": p.per_purchase, "per_count": p.per_count, "price": p.price}
    _product_fields(db, p, body, loc)
    if body.price is not None and (p.price is None or abs(p.price - body.price) >= 0.0005):
        iv.set_price(db, p, body.price, "manual", user, None if p.location_id is None else loc, business_day(loc),
                     "Changed by hand")
        if p.location_id is not None:
            p.price, p.price_day, p.price_source = body.price, business_day(loc), "manual"
    p.updated_by_name, p.updated_at = iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_product", p.id, f"Product changed: {p.name}", old=before,
          new={"name": p.name, "per_purchase": p.per_purchase, "per_count": p.per_count, "price": p.price},
          location_id=loc.id)
    db.commit()
    return product_out(db, p, loc, True, iv.critical_ids(db, loc), _lps(db, loc), iv.Ctx(db, loc))


class LocalIn(In):
    location_id: str
    critical: bool = False
    pars: list[float | None] = []
    safety: float | None = Field(None, ge=0, le=100000)


@router.put("/products/{pid}/local")
def product_local(pid: str, body: LocalIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """This location's own critical flag, pars (Monday to Sunday) and safety stock."""
    loc, role = _mgr(db, user, body.location_id)
    p = _product(db, loc, pid)
    _need(len(body.pars) in (0, 7), "Give a par for each day, Monday to Sunday, or none", 422)
    _need(all(x is None or 0 <= x <= 100000 for x in body.pars), "Pars are 0 or more", 422)
    lp = iv.loc_product(db, loc.id, p.id, make=True)
    lp.critical, lp.pars, lp.safety = body.critical, list(body.pars), body.safety
    audit(db, user, "update", "inventory_product", p.id, f"Location settings of {p.name} changed", location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.get("/products/{pid}/prices")
def price_history(pid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(iv.sees_costs(role), "Only managers and supervisors see prices")
    p = _product(db, loc, pid)
    vendors = {v.id: v.name for v in vendors_for(db, loc)}
    rows = db.scalars(select(IvPrice).where(IvPrice.product_id == p.id, or_(IvPrice.location_id.is_(None),
                                                                            IvPrice.location_id == loc.id))
                      .order_by(IvPrice.day.desc(), IvPrice.id.desc()).limit(200))
    return {"product": p.name, "unit": p.purchase_unit, "prices": [
        {"day": r.day.isoformat(), "old": r.old, "new": r.new, "pct": r.pct, "source": r.source, "ref": r.ref,
         "vendor": vendors.get(r.vendor_id, ""), "by": r.by_name, "here_only": r.location_id is not None}
        for r in rows]}


# --------------------------------------------------------------- product import, export, from the Order Sheet

PRODUCT_COLUMNS = {
    "name": ("Product", "Name", "Description", "Item", "Product name"),
    "category": ("Category", "Group"),
    "storage": ("Storage", "Storage area", "Location", "Area"),
    "vendor": ("Vendor", "Supplier"),
    "code": ("Item code", "Code", "Item #", "Item number", "SKU", "Product code"),
    "purchase_unit": ("Purchase unit", "Pack", "Order unit"),
    "count_unit": ("Count unit", "Unit", "Inventory unit"),
    "count_per_purchase": ("Count units per purchase unit", "Units per case", "Case size", "Pack size", "Per case"),
    "base_unit": ("Base unit",),
    "per_count": ("Base units per count unit", "Weight per unit"),
    "price": ("Price", "Case price", "Price per purchase unit", "Cost"),
    "critical": ("Critical",),
    "high_cost": ("High cost", "High-cost"),
}
PRODUCT_KNOWN = {si.norm(s) for names in PRODUCT_COLUMNS.values() for s in names}
PRODUCT_TEMPLATE = ["Product", "Category", "Storage", "Vendor", "Item code", "Purchase unit", "Count unit",
                    "Count units per purchase unit", "Base unit", "Base units per count unit", "Price", "Critical",
                    "High cost"]
PRODUCT_SAMPLES = [
    ["Sample ground beef", "Meat", "Cooler", "Sample Vendor", "100001", "case", "kg", "10", "", "", "85.00", "Yes", "Yes"],
    ["Sample burger buns", "Bakery", "Dry Storage", "Sample Vendor", "100002", "case", "each", "48", "", "", "19.50",
     "", ""],
    ["Sample shredded cheese", "Dairy", "Cooler", "Sample Vendor", "100003", "case", "bag", "4", "g", "2268", "62.00",
     "", ""],
]


def _check_product_row(db: Session, loc: Location, raw: dict, vendors: dict) -> dict:
    row = {k: iv.text(raw.get(k), 200 if k == "name" else 80) for k in PRODUCT_COLUMNS}
    row["problem"] = ""
    try:
        if not row["name"]:
            raise iv.IvError("The product name is missing")
        row["count_unit"] = row["count_unit"] or "each"
        row["purchase_unit"] = row["purchase_unit"] or "case"
        cpp = si.number(raw.get("count_per_purchase"), "count units per purchase unit")
        row["count_per_purchase"] = show(cpp if cpp else 1)
        pc = si.number(raw.get("per_count"), "base units per count unit")
        row["per_count"] = show(pc)
        if row["base_unit"]:
            iv.base_of(row["base_unit"])
        price = si.number(raw.get("price"), "price")
        row["price"] = show(price)
        if row["vendor"] and row["vendor"].lower() not in vendors:
            row["new_vendor"] = True
    except (iv.IvError, si.ImportProblem) as e:
        row["problem"] = str(e)
    for k in ("critical", "high_cost"):
        row[k] = raw[k] if isinstance(raw.get(k), bool) else si.yes(raw.get(k))
    row["exists"] = bool(row["name"]) and _dup_product(db, loc, row["name"], row["code"])
    return row


@router.post("/products/import/preview")
async def product_import_preview(request: Request, location_id: str, filename: str = "",
                                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read a product list from CSV, Excel or PDF. Nothing is saved until the rows are checked."""
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, PRODUCT_KNOWN)
        start, cols = si.find_header(rows, PRODUCT_COLUMNS)
        if start < 0 or "name" not in cols.values():
            raise si.ImportProblem("No column titles were found. The first row needs titles like Product, Category, "
                                   "Count unit and Price: download the template.")
        items = [d for d in si.by_header(rows, start, cols) if d.get("name")]
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(items), "No products were found in the file", 422)
    vendors = {v.name.lower(): v for v in vendors_for(db, loc)}
    warnings = ["Read from a PDF: check every row."] if source == "pdf" else []
    if len(items) > 2000:
        warnings.append("Only the first 2000 rows were read.")
    return {"source": source, "rows": [_check_product_row(db, loc, r, vendors) for r in items[:2000]],
            "warnings": warnings}


class ProductImportIn(In):
    location_id: str
    rows: list[dict]
    brand_wide: bool = False
    update_existing: bool = True


@router.post("/products/import")
def product_import(body: ProductImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    _need(0 < len(body.rows) <= 2000, "Send between 1 and 2000 rows", 422)
    vendors = {v.name.lower(): v for v in vendors_for(db, loc)}
    rows = [_check_product_row(db, loc, r, vendors) for r in body.rows]
    bad = [f"Row {i + 1} ({r['name'] or 'no name'}): {r['problem']}" for i, r in enumerate(rows) if r["problem"]]
    _need(not bad, "Fix these rows first: " + "; ".join(bad[:5]), 422)
    names = [r["name"].lower() for r in rows]
    _need(len(names) == len(set(names)), "The same product name is in the file twice", 422)
    added = updated = skipped = 0
    today = business_day(loc)
    for i, r in enumerate(rows):
        v = vendors.get(r["vendor"].lower()) if r["vendor"] else None
        if r["vendor"] and not v:
            v = IvVendor(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id, name=r["vendor"][:160],
                         accounts={}, updated_by_name=iv.name_of(user))
            db.add(v)
            vendors[r["vendor"].lower()] = v
        q = select(IvProduct).where(IvProduct.brand_id == loc.brand_id, IvProduct.active.is_(True),
                                    or_(IvProduct.location_id.is_(None), IvProduct.location_id == loc.id))
        p = (r["code"] and db.scalar(q.where(func.lower(IvProduct.code) == r["code"].lower()))) or \
            db.scalar(q.where(func.lower(IvProduct.name) == r["name"].lower()))
        if p:
            if not body.update_existing or (p.location_id is None and role != "corporate"):
                skipped += 1
                continue
            updated += 1
        else:
            p = IvProduct(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id, sort=(i + 1) * 10,
                          created_at=utcnow())
            db.add(p)
            added += 1
        p.name, p.category, p.storage, p.code = r["name"], r["category"], r["storage"], r["code"]
        p.vendor_id = v.id if v else p.vendor_id
        p.purchase_unit, p.count_unit = r["purchase_unit"], r["count_unit"]
        p.critical, p.high_cost, p.active = r["critical"], r["high_cost"], True
        for k, val in unit_fields(r["count_unit"], float(r["count_per_purchase"] or 1), r["base_unit"],
                                  float(r["per_count"]) if r["per_count"] else None).items():
            setattr(p, k, val)
        p.updated_by_name, p.updated_at = iv.name_of(user), utcnow()
        db.flush()
        if r["price"] != "":
            price = float(r["price"])
            if p.price is None:
                p.price, p.price_day, p.price_source = price, today, "import"
                db.add(IvPrice(product_id=p.id, location_id=p.location_id, vendor_id=p.vendor_id, new=price,
                               source="import", ref="Imported", day=today, by_name=iv.name_of(user)))
            else:
                iv.set_price(db, p, price, "import", user, None if p.location_id is None else loc, today, "Imported")
                if p.location_id is not None:
                    p.price, p.price_day, p.price_source = price, today, "import"
    audit(db, user, "create", "inventory_product", loc.id,
          f"Inventory: imported {added} new and {updated} changed products", location_id=loc.id)
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped}


def sheet_response(title: str, header: list, rows: list, name: str, format: str, widths: list | None = None,
                   subtitle: str = "") -> Response:
    if format == "csv":
        return Response(to_csv(header, rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    if format == "pdf" and name.endswith("-template"):   # an example to fill in: it must read back as it is
        from ..examples import example_pdf, pdf_response
        return pdf_response(example_pdf(title, header, [[show(v) if isinstance(v, float) else v for v in r]
                                                        for r in rows]), name)
    if format == "pdf":
        w = widths or [max(14, 250 // max(1, len(header)))] * len(header)
        return Response(pdf_table(title, subtitle, header, [[show(v) if isinstance(v, float) else v for v in r]
                                                            for r in rows], w), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})
    _need(format == "xlsx", "Choose CSV, Excel or PDF", 422)
    return Response(to_xlsx([(title[:31], header, rows)]),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})


@router.get("/products/template")
def product_template(location_id: str, format: str = "xlsx", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """The blank product list with three made-up examples."""
    _mgr(db, user, location_id)
    if format == "xlsx":
        help_rows = [["Product", "The product name (needed)."],
                     ["Purchase unit", "How you buy it: case, bag, box..."],
                     ["Count unit", "How you count it: kg, lb, L, each, bag... (kg, g, lb, oz, L, mL and each "
                                    "are converted by themselves)"],
                     ["Count units per purchase unit", "For example 10 when a case holds 10 kg"],
                     ["Base unit / Base units per count unit", "Only for a count unit like bag or tub: g, mL or each, "
                                                               "and how many in one (a 2.268 kg bag: g and 2268)"],
                     ["Price", "Price per purchase unit, before tax"],
                     ["Critical / High cost", "Yes or empty. Critical and high-cost items are counted every week."]]
        return Response(to_xlsx([("Products", PRODUCT_TEMPLATE, PRODUCT_SAMPLES),
                                 ("How to fill it in", ["Column", "What it holds"], help_rows, [34, 90])]),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="inventory-products.xlsx"'})
    return sheet_response("Products", PRODUCT_TEMPLATE, PRODUCT_SAMPLES, "inventory-products-template", format)


@router.get("/products/export")
def product_export(location_id: str, format: str = "xlsx", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    costs = iv.manages(role)
    vendors = {v.id: v.name for v in vendors_for(db, loc)}
    crit, ctx = iv.critical_ids(db, loc), iv.Ctx(db, loc)
    header = ["Product", "Category", "Storage", "Vendor", "Item code", "Purchase unit", "Count unit",
              "Count units per purchase unit", "Base unit", "Base units per count unit"] + \
        (["Price", "Price here", "Price day"] if costs else []) + ["Critical", "High cost", "Brand-wide"]
    rows = []
    for p in iv.products_for(db, loc):
        here = ctx.latest(p.id)
        rows.append([p.name, p.category, p.storage, vendors.get(p.vendor_id, ""), p.code, p.purchase_unit,
                     p.count_unit, show(p.per_purchase / (p.per_count or 1)), p.base_unit, show(p.per_count)]
                    + ([show(p.price), show(iv.r2(here * (p.per_purchase or 1))) if here is not None else "",
                        p.price_day.isoformat() if p.price_day else ""] if costs else [])
                    + ["Yes" if p.id in crit else "", "Yes" if p.high_cost else "",
                       "Yes" if p.location_id is None else ""])
    return sheet_response(f"Products - {loc.name}", header, rows, "products", format)


class FromSheetIn(In):
    location_id: str
    brand_wide: bool = False


@router.post("/products/from-order-sheet")
def products_from_order_sheet(body: FromSheetIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Start the product list from this location's Digital Order Sheet products."""
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    n = iv.from_order_sheet(db, loc, user, wide)
    audit(db, user, "create", "inventory_product", loc.id, f"Inventory: {n} products copied from the Order Sheet",
          location_id=loc.id)
    db.commit()
    return {"added": n}


# ----------------------------------------------------------------------------- files and certificates

def _file_url(fid: str) -> str:
    return f"/api/inventory/files/{fid}"


@router.post("/files")
async def upload(request: Request, location_id: str, kind: str = "photo", name: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An invoice (PDF or photo), a certificate copy (PDF or photo) or a photo."""
    _need(kind in ("photo", "invoice", "cert"), "Unknown kind of file", 422)
    loc, _ = await run_in_threadpool(_sup, db, user, location_id)
    data = await request.body()
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= MAX_FILE, "The file is larger than 8 MB", 413)
    ctype = next((t for magic, t in IMAGES.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    if not ctype and kind != "photo" and data[:4] == b"%PDF":
        ctype = "application/pdf"
    _need(bool(ctype), "Send a photo" if kind == "photo" else "Send a PDF or a photo", 422)
    f = IvFile(id=uid(), brand_id=loc.brand_id, location_id=None if kind == "cert" else loc.id, kind=kind,
               name=iv.text(name, 200), content_type=ctype, size=len(data), content=data,
               created_by_name=iv.name_of(user), created_at=utcnow())
    db.add(f)
    db.commit()
    return {"id": f.id, "url": _file_url(f.id), "kind": kind, "content_type": ctype, "name": f.name}


@router.get("/files/{fid}")
def get_file(fid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(IvFile, fid)
    ok = False
    if f:
        ids = iv.location_ids(db, user)
        if f.location_id:
            ok = f.location_id in ids
        else:
            ok = any(db.get(Location, i).brand_id == f.brand_id for i in ids)
    _need(ok, "File not found", 404)
    return Response(f.content, media_type=f.content_type, headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="{(f.name or "file").replace(chr(34), "")}"'})


def cert_out(c: IvCert, owner_name: str, today: date) -> dict:
    state = "expired" if c.expires and c.expires < today else \
        "soon" if c.expires and c.expires <= today + timedelta(days=30) else "valid"
    return {"id": c.id, "owner_type": c.owner_type, "owner_id": c.owner_id, "owner": owner_name, "type": c.type,
            "type_name": iv.CERT_TYPES.get(c.type, c.type), "number": c.number, "issuer": c.issuer,
            "issued": c.issued.isoformat() if c.issued else "", "expires": c.expires.isoformat() if c.expires else "",
            "file": _file_url(c.file_id) if c.file_id else "", "state": state, "by": c.by_name, "active": c.active}


def _certs(db: Session, loc: Location) -> list[dict]:
    names = {("vendor", v.id): v.name for v in vendors_for(db, loc)}
    names.update({("product", p.id): p.name for p in iv.products_for(db, loc, False)})
    today = business_day(loc)
    out = []
    for c in db.scalars(select(IvCert).where(IvCert.brand_id == loc.brand_id, IvCert.active.is_(True))
                        .order_by(IvCert.expires)):
        if (c.owner_type, c.owner_id) in names:
            out.append(cert_out(c, names[(c.owner_type, c.owner_id)], today))
    return out


@router.get("/certs")
def certs(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(iv.sees_costs(role), "Only managers and supervisors see certificates")
    return {"certs": _certs(db, loc)}


class CertIn(In):
    location_id: str
    owner_type: str
    owner_id: str
    type: str
    number: str = Field("", max_length=80)
    issuer: str = Field("", max_length=160)
    issued: str = ""
    expires: str = ""
    file_id: str | None = None
    active: bool = True


def _cert_fields(db: Session, loc: Location, role: str, c: IvCert, body: CertIn) -> None:
    _need(body.owner_type in ("vendor", "product"), "Unknown owner", 422)
    _need(body.type in iv.CERT_TYPES, "Unknown certificate type", 422)
    owner = db.get(IvVendor if body.owner_type == "vendor" else IvProduct, body.owner_id)
    _need(bool(owner) and owner.brand_id == loc.brand_id and owner.location_id in (None, loc.id), "Not found", 404)
    _may_edit(role, loc, owner)
    if body.file_id:
        f = db.get(IvFile, body.file_id)
        _need(bool(f) and f.brand_id == loc.brand_id, "File not found", 422)
    c.owner_type, c.owner_id, c.type, c.number, c.issuer = body.owner_type, owner.id, body.type, body.number, body.issuer
    c.issued, c.expires = _day(body.issued, "issue date"), _day(body.expires, "expiry date")
    c.file_id, c.active = body.file_id or None, body.active


@router.post("/certs")
def add_cert(body: CertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    c = IvCert(id=uid(), brand_id=loc.brand_id, by_name=iv.name_of(user), at=utcnow())
    _cert_fields(db, loc, role, c, body)
    db.add(c)
    audit(db, user, "create", "inventory_cert", c.id, f"Certificate added: {iv.CERT_TYPES[c.type]}",
          location_id=loc.id)
    db.commit()
    return {"id": c.id}


@router.put("/certs/{cid}")
def edit_cert(cid: str, body: CertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    c = db.get(IvCert, cid)
    _need(bool(c) and c.brand_id == loc.brand_id, "Certificate not found", 404)
    _cert_fields(db, loc, role, c, body)
    c.by_name, c.at = iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_cert", c.id, f"Certificate changed: {iv.CERT_TYPES[c.type]}",
          location_id=loc.id)
    db.commit()
    return {"id": c.id}


# ----------------------------------------------------------------------------- recipes

def line_details(ctx: iv.Ctx, data: dict, day: date | None = None) -> tuple[list[dict], float, list[str]]:
    out, total, missing = [], 0.0, []
    for ln in data.get("lines") or []:
        qty = float(ln.get("qty") or 0)
        trim = float(ln.get("trim") or 0)
        gross = qty / (1 - trim / 100) if 0 < trim < 100 else qty
        row = {**ln, "name": "", "cost": None, "problem": ""}
        try:
            if ln.get("kind") == "recipe":
                sub = ctx.recipe_data(ln["id"], day)
                if not sub:
                    raise iv.IvError("Recipe not found")
                row["name"] = sub["name"]
                f = iv.recipe_fraction(sub["yield_qty"], sub["yield_unit"], gross, ln.get("unit", ""), sub["name"])
                parts = ctx.explode(ln["id"], f, day)
                row["cost"] = iv.r2(ctx.value(parts, day))
                missing += [ctx.products[p].name for p in parts if ctx.cost(p, day) is None]
            else:
                p = ctx.products.get(ln.get("id"))
                if not p:
                    raise iv.IvError("Product not found")
                row["name"] = p.name
                c = ctx.cost(p.id, day)
                if c is None:
                    missing.append(p.name)
                row["cost"] = iv.r2(iv.product_base(p, gross, ln.get("unit", "")) * (c or 0))
        except iv.IvError as e:
            row["problem"] = str(e)
        total += row["cost"] or 0
        out.append(row)
    return out, total, sorted(set(missing))


def recipe_out(ctx: iv.Ctx, r: IvRecipe, costs: bool, detail: bool = False) -> dict:
    data = iv.snapshot(r)
    out = {"id": r.id, "kind": r.kind, "name": r.name, "category": r.category, "code": r.code,
           "brand_wide": r.location_id is None, "parent_id": r.parent_id, "yield_qty": r.yield_qty,
           "yield_unit": r.yield_unit, "pc_item_id": r.pc_item_id, "certified": r.certified or [],
           "version": r.version, "active": r.active, "notes": r.notes, "updated_by": r.updated_by_name,
           "lines_count": len(r.lines or [])}
    lines, total, missing = line_details(ctx, data)
    if costs:
        per = total / (r.yield_qty or 1)
        out.update({"price": r.price, "cost": iv.r2(total), "cost_per": iv.r2(per), "missing_prices": missing,
                    "cost_pct": iv.r2(per / r.price * 100) if r.price else None,
                    "margin": iv.r2(r.price - per) if r.price is not None else None})
    if detail:
        out["lines"] = lines if costs else [{k: v for k, v in x.items() if k != "cost"} for x in lines]
    return out


def _recipe(db: Session, loc: Location, rid: str) -> IvRecipe:
    r = db.get(IvRecipe, rid)
    _need(bool(r) and r.brand_id == loc.brand_id and r.location_id in (None, loc.id), "Recipe not found", 404)
    return r


@router.get("/recipes")
def recipes(location_id: str, kind: str = "", all: bool = False, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(iv.sees_costs(role), "Only managers and supervisors see recipes")
    ctx = iv.Ctx(db, loc)
    rows = iv.recipes_for(db, loc, kind or None, active_only=not (all and iv.manages(role)))
    return {"recipes": [recipe_out(ctx, r, iv.manages(role)) for r in rows],
            "prep_items": [{"id": i.id, "name": i.name} for i in db.scalars(
                select(PcItem).where(PcItem.location_id == loc.id, PcItem.kind == "prep", PcItem.active.is_(True))
                .order_by(PcItem.name))]}


@router.get("/recipes/template")
def recipe_template(location_id: str, format: str = "xlsx", user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    """A blank recipe list (one row per ingredient) with made-up examples."""
    _mgr(db, user, location_id)
    return sheet_response("Recipes", ri.TEMPLATE, ri.SAMPLES, "recipes-template", format)


@router.get("/recipes/{rid}")
def get_recipe(rid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(iv.sees_costs(role), "Only managers and supervisors see recipes")
    r = _recipe(db, loc, rid)
    out = recipe_out(iv.Ctx(db, loc), r, iv.manages(role), detail=True)
    out["versions"] = [{"version": v.version, "at": _when(loc, v.effective_at), "by": v.by_name, "note": v.note}
                       for v in db.scalars(select(IvRecipeVersion).where(IvRecipeVersion.recipe_id == r.id)
                                           .order_by(IvRecipeVersion.version.desc()).limit(50))]
    out["variant_id"] = iv.local_variant(db, loc, r.id) if r.location_id is None else None
    out["used_in"] = [x.name for x in iv.recipes_for(db, loc) if any(
        ln.get("kind") == "recipe" and ln.get("id") == r.id for ln in x.lines or [])]
    return out


class RecipeIn(In):
    location_id: str
    kind: str = "menu"
    name: str = Field(min_length=1, max_length=200)
    brand_wide: bool = False
    category: str = Field("", max_length=80)
    code: str = Field("", max_length=40)
    price: float | None = MONEY
    yield_qty: float = Field(1, gt=0, le=1_000_000)
    yield_unit: str = Field("portion", min_length=1, max_length=30)
    pc_item_id: str | None = None
    certified: list[str] = []
    lines: list[dict] = []
    notes: str = Field("", max_length=4000)
    note: str = Field("", max_length=300)        # what changed
    active: bool = True


def _clean_lines(lines: list[dict]) -> list[dict]:
    _need(len(lines) <= 120, "A recipe has at most 120 lines", 422)
    out = []
    for ln in lines:
        kind = ln.get("kind") or "product"
        _need(kind in ("product", "recipe"), "Unknown line", 422)
        try:
            qty = float(ln.get("qty") or 0)
            trim = float(ln.get("trim") or 0)
        except (TypeError, ValueError):
            raise HTTPException(422, "Quantities are numbers")
        _need(0 < qty <= 1_000_000, "Every line needs a quantity above zero", 422)
        _need(0 <= trim < 100, "Trim loss is 0 to 99%", 422)
        out.append({"kind": kind, "id": str(ln.get("id") or ""), "qty": qty, "unit": iv.text(ln.get("unit"), 30),
                    "trim": trim})
    return out


def _recipe_fields(db: Session, loc: Location, r: IvRecipe, body: RecipeIn) -> None:
    _need(body.kind in ("prep", "menu"), "A recipe is prep or menu", 422)
    _need(all(c in iv.CERT_TYPES for c in body.certified), "Unknown certification", 422)
    if body.pc_item_id:
        it = db.get(PcItem, body.pc_item_id)
        _need(bool(it) and it.location_id == loc.id, "Prep Count item not found", 422)
    r.kind, r.name, r.category, r.code, r.price = body.kind, body.name, body.category, body.code, body.price
    r.yield_qty, r.yield_unit = body.yield_qty, body.yield_unit
    r.pc_item_id, r.certified = body.pc_item_id or None, sorted(set(body.certified))
    r.lines, r.notes, r.active = _clean_lines(body.lines), body.notes, body.active
    try:
        iv.check_recipe(db, loc, loc.brand_id, r)
    except iv.IvError as e:
        _fail(e)


@router.post("/recipes/preview")
def recipe_preview(body: RecipeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The cost of a recipe being written, before it is saved."""
    loc, role = _ctx(db, user, body.location_id)
    _need(iv.manages(role), "Only managers see recipe costs")
    r = IvRecipe(id="preview", brand_id=loc.brand_id, location_id=loc.id, version=0)
    _recipe_fields(db, loc, r, body)
    ctx = iv.Ctx(db, loc)
    ctx.recipes[r.id] = r
    out = recipe_out(ctx, r, True, detail=True)
    db.rollback()
    return out


@router.post("/recipes")
def add_recipe(body: RecipeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    _need(wide or iv.settings(db, loc)["local_recipes"] or role == "corporate",
          "Corporate has not allowed locations to add their own recipes")
    r = IvRecipe(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id, version=1,
                 updated_by_name=iv.name_of(user), created_at=utcnow(), updated_at=utcnow())
    _recipe_fields(db, loc, r, body)
    db.add(r)
    db.flush()
    iv.save_version(db, r, user, body.note or "First version")
    audit(db, user, "create", "inventory_recipe", r.id, f"Recipe added: {r.name}", location_id=loc.id)
    db.commit()
    return recipe_out(iv.Ctx(db, loc), r, True, detail=True)


@router.put("/recipes/{rid}")
def edit_recipe(rid: str, body: RecipeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A change makes a new version from now on; past sales keep the version of their day."""
    loc, role = _mgr(db, user, body.location_id)
    r = _recipe(db, loc, rid)
    _may_edit(role, loc, r)
    before = iv.snapshot(r)
    _recipe_fields(db, loc, r, body)
    if iv.snapshot(r) != before:
        r.version += 1
        iv.save_version(db, r, user, body.note)
    r.updated_by_name, r.updated_at = iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_recipe", r.id, f"Recipe changed: {r.name} (version {r.version})",
          old={"lines": len(before["lines"]), "yield": before["yield_qty"]}, location_id=loc.id)
    db.commit()
    return recipe_out(iv.Ctx(db, loc), r, True, detail=True)


# ----------------------------------------------------------------------------- recipes from a file

def _recipe_choices(db: Session, loc: Location) -> tuple[list[IvProduct], list[IvRecipe]]:
    return iv.products_for(db, loc), iv.recipes_for(db, loc, "prep")


def _line_problem(products: dict, preps: dict, ln: dict, match: dict | None) -> str:
    if ln.get("qty") is None:
        return "No quantity"
    if not ln.get("qty"):
        return "The quantity is zero"
    if not match:
        return ""
    try:
        if match["kind"] == "recipe":
            r = preps[match["id"]]
            iv.recipe_fraction(r.yield_qty, r.yield_unit, ln["qty"], ln.get("unit", ""), r.name)
        else:
            iv.product_base(products[match["id"]], ln["qty"], ln.get("unit", ""))
    except iv.IvError as e:
        return str(e)
    return ""


@router.post("/recipes/import/preview")
async def recipe_import_preview(request: Request, location_id: str, kind: str = "prep", filename: str = "",
                                user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read prep or menu recipes from a PDF, Excel or CSV file. Nothing is saved: the person checks
    each recipe, and which product or prep recipe each ingredient is, first."""
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    _need(kind in ("prep", "menu"), "Choose prep recipes or menu recipes", 422)
    data = await request.body()
    try:
        recipes, source, warnings = await run_in_threadpool(ri.read, filename, data)
    except si.ImportProblem as e:
        _fail(e)
    products, preps = _recipe_choices(db, loc)
    pmap, rmap = {p.id: p for p in products}, {r.id: r for r in preps}
    choices = [("product", p.id, p.name) for p in products] + [("recipe", r.id, r.name) for r in preps]
    have = {r.name.lower(): r for r in iv.recipes_for(db, loc, kind, active_only=False)}
    for r in recipes:
        if r["yield_qty"] is None:
            if kind == "menu":
                r["yield_qty"], r["yield_unit"] = 1, r["yield_unit"] or "portion"
            else:
                r["problems"].append("How much it makes was not found: fill it in")
        r["yield_unit"] = r["yield_unit"] or ("portion" if kind == "menu" else "")
        if kind == "prep":
            r["price"], r["code"] = None, ""
        old = have.get(r["name"].lower())
        r["exists"] = bool(old)
        r["exists_brand"] = bool(old) and old.location_id is None
        for ln in r["lines"]:
            own = [c for c in choices if not (c[0] == "recipe" and c[2].lower() == r["name"].lower())]
            ln["match"] = ri.best_match(ln["name"], own)
            ln["problem"] = _line_problem(pmap, rmap, ln, ln["match"])
    return {"source": source, "kind": kind, "recipes": recipes, "warnings": warnings,
            "products": [{"id": p.id, "name": p.name, "units": iv.units_for(p)} for p in products],
            "preps": [{"id": r.id, "name": r.name, "unit": r.yield_unit} for r in preps]}


class RecipeImportIn(In):
    location_id: str
    kind: str = "prep"
    brand_wide: bool = False
    update_existing: bool = True
    recipes: list[dict]


@router.post("/recipes/import")
def recipe_import(body: RecipeImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Save the checked recipes. All are saved, or none (the problems are listed)."""
    loc, role = _mgr(db, user, body.location_id)
    wide = _brand_wide(role, body.brand_wide)
    _need(wide or iv.settings(db, loc)["local_recipes"] or role == "corporate",
          "Corporate has not allowed locations to add their own recipes")
    _need(body.kind in ("prep", "menu"), "Choose prep recipes or menu recipes", 422)
    _need(0 < len(body.recipes) <= ri.MAX_RECIPES, f"Send between 1 and {ri.MAX_RECIPES} recipes", 422)
    names = [str(x.get("name") or "").strip().lower() for x in body.recipes]
    _need(all(names), "Every recipe needs a name", 422)
    _need(len(names) == len(set(names)), "The same recipe name is there twice", 422)
    have = {r.name.lower(): r for r in iv.recipes_for(db, loc, body.kind, active_only=False)}
    bad, added, updated, skipped = [], 0, 0, 0
    note = "Uploaded from a file"
    for x in body.recipes:
        name = str(x.get("name") or "").strip()
        try:
            data = RecipeIn(location_id=loc.id, kind=body.kind, brand_wide=wide, note=note,
                            **{k: x[k] for k in ("name", "category", "code", "price", "yield_qty", "yield_unit",
                                                 "lines", "notes") if k in x and x[k] is not None})
        except Exception as e:  # noqa: BLE001 - a field out of range: say which recipe
            msg = "; ".join(str(er.get("msg", "")) for er in getattr(e, "errors", lambda: [])()) or str(e)
            bad.append(f"{name}: {msg[:200]}")
            continue
        old = have.get(name.lower())
        if old and not body.update_existing:
            skipped += 1
            continue
        try:
            if old:
                if (old.location_id is None and role != "corporate") or (old.location_id not in (None, loc.id)):
                    raise iv.IvError("a brand recipe with this name exists: only Corporate changes it")
                before = iv.snapshot(old)
                data.active = True
                _recipe_fields(db, loc, old, data)
                if iv.snapshot(old) != before:
                    old.version += 1
                    iv.save_version(db, old, user, note)
                    old.updated_by_name, old.updated_at = iv.name_of(user), utcnow()
                    updated += 1
                else:
                    skipped += 1
            else:
                r = IvRecipe(id=uid(), brand_id=loc.brand_id, location_id=None if wide else loc.id, version=1,
                             updated_by_name=iv.name_of(user), created_at=utcnow(), updated_at=utcnow())
                _recipe_fields(db, loc, r, data)
                db.add(r)
                db.flush()
                iv.save_version(db, r, user, note)
                have[name.lower()] = r
                added += 1
        except HTTPException as e:
            bad.append(f"{name}: {e.detail}")
        except iv.IvError as e:
            bad.append(f"{name}: {e}")
    if bad:
        db.rollback()
        raise HTTPException(422, "Nothing was saved. Fix these first: " + "; ".join(bad[:6])
                            + (f" (and {len(bad) - 6} more)" if len(bad) > 6 else ""))
    audit(db, user, "create", "inventory_recipe", loc.id,
          f"{body.kind.title()} recipes uploaded: {added} added, {updated} updated", location_id=loc.id)
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped}


@router.post("/recipes/{rid}/variant")
def recipe_variant(rid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """This location's own version of a brand recipe (it replaces the brand's here only)."""
    loc, role = _mgr(db, user, body.location_id)
    _need(iv.settings(db, loc)["local_recipes"] or role == "corporate",
          "Corporate has not allowed local variations")
    r = _recipe(db, loc, rid)
    _need(r.location_id is None, "Only a brand recipe has local variations", 422)
    have = iv.local_variant(db, loc, r.id)
    _need(have == r.id, "This location already has its own variation", 409)
    v = IvRecipe(id=uid(), brand_id=loc.brand_id, location_id=loc.id, parent_id=r.id, kind=r.kind,
                 name=r.name, category=r.category, code=r.code, price=r.price, yield_qty=r.yield_qty,
                 yield_unit=r.yield_unit, pc_item_id=r.pc_item_id, certified=list(r.certified or []),
                 lines=list(r.lines or []), notes=r.notes, version=1, active=True, updated_by_name=iv.name_of(user),
                 created_at=utcnow(), updated_at=utcnow())
    db.add(v)
    db.flush()
    iv.save_version(db, v, user, f"Local variation of the brand recipe (version {r.version})")
    audit(db, user, "create", "inventory_recipe", v.id, f"Local variation made: {r.name}", location_id=loc.id)
    db.commit()
    return {"id": v.id}


class SwapIn(In):
    location_id: str
    from_id: str
    to_id: str
    note: str = Field("", max_length=300)


@router.post("/recipes/swap")
def swap_product(body: SwapIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Use another product in every recipe (a vendor change, a substitute). Corporate changes
    the brand recipes; a manager the location's own."""
    loc, role = _mgr(db, user, body.location_id)
    a, b = _product(db, loc, body.from_id), _product(db, loc, body.to_id)
    _need(a.id != b.id, "Choose two different products", 422)
    changed, skipped = [], []
    for r in iv.recipes_for(db, loc, None, active_only=True):
        if not any(ln.get("kind") != "recipe" and ln.get("id") == a.id for ln in r.lines or []):
            continue
        if (r.location_id is None and role != "corporate") or (r.location_id is not None and r.location_id != loc.id):
            skipped.append(f"{r.name} (brand recipe: Corporate changes it)")
            continue
        lines = []
        try:
            for ln in r.lines or []:
                if ln.get("kind") != "recipe" and ln.get("id") == a.id:
                    iv.product_base(b, 1, ln.get("unit", ""))
                    ln = {**ln, "id": b.id}
                lines.append(ln)
        except iv.IvError as e:
            skipped.append(f"{r.name} ({e})")
            continue
        r.lines, r.version = lines, r.version + 1
        iv.save_version(db, r, user, body.note or f"{a.name} replaced by {b.name}")
        r.updated_by_name, r.updated_at = iv.name_of(user), utcnow()
        changed.append(r.name)
    audit(db, user, "update", "inventory_recipe", loc.id,
          f"{a.name} replaced by {b.name} in {len(changed)} recipe(s)", location_id=loc.id)
    db.commit()
    return {"changed": changed, "skipped": skipped}


# ----------------------------------------------------------------------------- sold items mapped to recipes

def _unmapped(db: Session, loc: Location, d1: date, d2: date) -> list[dict]:
    maps = iv.item_map(db, loc.brand_id)
    seen: dict[str, dict] = {}
    for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.kind == "item", IvSale.day >= d1,
                                             IvSale.day <= d2)):
        for key, label, qty, mod in [(iv.sale_key(s.code, s.name), s.name or s.code, s.qty, False)] + \
                [(iv.sale_key("", m), m, n * s.qty, True) for m, n in iv.split_modifiers(s.modifiers)]:
            m = maps.get(key)
            if m and (m.ignore or m.recipe_id):
                continue
            u = seen.setdefault(key, {"key": key, "label": label, "code": "" if mod else s.code, "modifier": mod,
                                      "qty": 0.0, "net": 0.0})
            u["qty"] += qty
            u["net"] += 0 if mod else s.net
    return sorted(seen.values(), key=lambda x: -x["net"])


@router.get("/items")
def items(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    today = business_day(loc)
    recipes = {r.id: r.name for r in iv.recipes_for(db, loc)}
    maps = [{"key": m.key, "label": m.label, "modifier": m.modifier, "recipe_id": m.recipe_id,
             "recipe": recipes.get(m.recipe_id, ""), "ignore": m.ignore, "by": m.by_name}
            for m in db.scalars(select(IvItemMap).where(IvItemMap.brand_id == loc.brand_id).order_by(IvItemMap.label))]
    return {"unmapped": [{**u, "qty": iv.r2(u["qty"]), "net": iv.r2(u["net"])}
                         for u in _unmapped(db, loc, today - timedelta(days=90), today)], "maps": maps}


class MapIn(In):
    location_id: str
    key: str = ""
    label: str = Field(min_length=1, max_length=240)
    code: str = ""
    modifier: bool = False
    recipe_id: str | None = None
    ignore: bool = False


@router.put("/items")
def map_item(body: MapIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A sold item (or modifier), mapped once to a recipe for the whole brand, or marked as not food."""
    loc, _ = _mgr(db, user, body.location_id)
    key = body.key or iv.sale_key("" if body.modifier else body.code, body.label)
    _need(len(key) > 5, "Give the item's name or code", 422)
    if body.recipe_id:
        _recipe(db, loc, body.recipe_id)
    else:
        _need(body.ignore, "Choose a recipe, or mark it as not food", 422)
    m = db.scalar(select(IvItemMap).where(IvItemMap.brand_id == loc.brand_id, IvItemMap.key == key))
    if not m:
        m = IvItemMap(brand_id=loc.brand_id, key=key)
        db.add(m)
    m.label, m.modifier, m.recipe_id, m.ignore = body.label, body.modifier, body.recipe_id or None, body.ignore
    m.by_name, m.at = iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_item_map", loc.id, f"Sold item mapped: {body.label}", location_id=loc.id)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- sales (typed in or uploaded)

@router.get("/sales")
def sales(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end, 14)
    days: dict[date, dict] = {}
    for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.day >= d1, IvSale.day <= d2)):
        d = days.setdefault(s.day, {"day": s.day.isoformat(), "kind": s.kind, "net": 0.0, "gross": 0.0, "qty": 0.0,
                                    "items": 0, "source": s.source, "by": s.by_name})
        d["net"] += s.net
        d["gross"] += s.gross
        d["qty"] += s.qty if s.kind == "item" else 0
        d["items"] += 1 if s.kind == "item" else 0
        if s.kind == "item":
            d["kind"] = "item"
    rows = [{**d, "net": iv.r2(d["net"]), "gross": iv.r2(d["gross"]), "qty": iv.r2(d["qty"])}
            for _, d in sorted(days.items(), reverse=True)]
    return {"start": d1.isoformat(), "end": d2.isoformat(), "days": rows, "total": iv.r2(sum(d["net"] for d in rows)),
            "missing": [(d2 - timedelta(days=i)).isoformat() for i in range((d2 - d1).days + 1)
                        if (d2 - timedelta(days=i)) not in days]}


@router.get("/sales/day")
def sales_day(location_id: str, day: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    d = _day(day)
    return {"day": d.isoformat(), "rows": [
        {"kind": s.kind, "name": s.name, "code": s.code, "category": s.category, "qty": s.qty, "gross": s.gross,
         "discounts": s.discounts, "voids": s.voids, "net": s.net, "channel": s.channel, "modifiers": s.modifiers,
         "source": s.source, "by": s.by_name}
        for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.day == d).order_by(IvSale.id))]}


def clean_sale(raw: dict, kind: str) -> dict:
    """One sale row: net sales = gross - discounts - voids when net is not given."""
    try:
        gross = si.number(raw.get("gross"), "gross sales")
        disc = si.number(raw.get("discounts"), "discounts") or 0
        voids = si.number(raw.get("voids"), "voids") or 0
        net = si.number(raw.get("net"), "net sales")
        qty = si.number(raw.get("qty"), "quantity")
    except si.ImportProblem as e:
        raise iv.IvError(str(e))
    if net is None:
        if gross is None:
            raise iv.IvError("Give the net sales (or the gross sales)")
        net = gross - disc - voids
    if kind == "item":
        if not (raw.get("name") or raw.get("code")):
            raise iv.IvError("Give the menu item's name or code")
        if qty is None:
            raise iv.IvError("Give the quantity sold")
    for v in (gross, net, qty):
        if v is not None and v > 10_000_000:
            raise iv.IvError("This number is too large")
    return {"kind": kind, "name": iv.text(raw.get("name"), 200), "code": iv.text(raw.get("code"), 40),
            "category": iv.text(raw.get("category"), 80), "qty": qty or 0, "gross": iv.r2(gross if gross is not None
                                                                                          else net + disc + voids),
            "discounts": iv.r2(disc), "voids": iv.r2(voids), "net": iv.r2(net), "channel": iv.text(raw.get("channel"), 30),
            "modifiers": iv.text(raw.get("modifiers"), 400)}


def _save_sales(db: Session, loc: Location, user: User, by_day: dict[date, list[dict]], source: str,
                replace: bool) -> int:
    today = business_day(loc)
    have = sorted(d for d in by_day if db.scalar(select(IvSale.id).where(IvSale.location_id == loc.id,
                                                                         IvSale.day == d).limit(1)))
    if have and not replace:
        raise HTTPException(409, "Sales are already entered for " + ", ".join(d.isoformat() for d in have[:10])
                            + ". Replace them?")
    _need(all(d <= today for d in by_day), "Sales cannot be entered for a day that has not happened", 422)
    batch = uid()
    n = 0
    for d in have:
        old = db.scalar(select(func.sum(IvSale.net)).where(IvSale.location_id == loc.id, IvSale.day == d)) or 0
        for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.day == d)):
            db.delete(s)
        audit(db, user, "update", "inventory_sales", loc.id, f"Sales of {d.isoformat()} replaced",
              old={"net": iv.r2(old)}, location_id=loc.id)
    for d, rows in by_day.items():
        for r in rows:
            db.add(IvSale(location_id=loc.id, day=d, source=source, batch_id=batch, by_name=iv.name_of(user),
                          at=utcnow(), **r))
            n += 1
    return n


class SalesIn(In):
    location_id: str
    day: str
    total: dict | None = None
    items: list[dict] = []
    replace: bool = False


@router.post("/sales")
def add_sales(body: SalesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A day's sales typed in: the day's total only, or item by item (needed for the theoretical cost)."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(body.day)
    _need(bool(d), "Give the day", 422)
    _need(bool(body.items) != bool(body.total), "Enter the day's total or the items sold", 422)
    _need(len(body.items) <= 2000, "At most 2000 items a day", 422)
    try:
        rows = [clean_sale(x, "item") for x in body.items] if body.items else [clean_sale(body.total, "total")]
    except iv.IvError as e:
        _fail(e)
    n = _save_sales(db, loc, user, {d: rows}, "manual", body.replace)
    audit(db, user, "create", "inventory_sales", loc.id, f"Sales of {d.isoformat()} entered ({n} rows)",
          location_id=loc.id)
    db.commit()
    return {"saved": n}


SALE_COLUMNS = {
    "day": ("Date", "Day", "Business date"),
    "name": ("Item", "Menu item", "Item name", "Name", "Product"),
    "code": ("Code", "Item code", "PLU", "SKU"),
    "category": ("Category", "Menu group", "Group"),
    "qty": ("Quantity", "Qty", "Quantity sold", "Count", "Sold"),
    "gross": ("Gross sales", "Gross", "Sales"),
    "discounts": ("Discounts", "Discount", "Comps"),
    "voids": ("Voids", "Void", "Refunds"),
    "net": ("Net sales", "Net", "Net amount"),
    "channel": ("Channel", "Order type", "Source"),
    "modifiers": ("Modifiers", "Modifier", "Add-ons", "Options"),
}
SALE_KNOWN = {si.norm(s) for names in SALE_COLUMNS.values() for s in names}
SALE_TEMPLATE = ["Date", "Item", "Code", "Category", "Quantity", "Gross sales", "Discounts", "Voids", "Net sales",
                 "Channel", "Modifiers"]


def _sale_rows(db: Session, loc: Location, rows: list[dict], day: date | None) -> tuple[list[dict], dict]:
    out = []
    for raw in rows:
        r = {"problem": ""}
        try:
            d = iv.day_of(raw.get("day"), "date") if raw.get("day") else day
            if not d:
                raise iv.IvError("The date is missing")
            r.update(clean_sale(raw, "item"), day=d.isoformat())
        except iv.IvError as e:
            r.update({k: iv.text(raw.get(k), 200) for k in SALE_COLUMNS}, problem=str(e))
        out.append(r)
    days = sorted({r["day"] for r in out if not r["problem"]})
    have = [d for d in days if db.scalar(select(IvSale.id).where(IvSale.location_id == loc.id,
                                                                 IvSale.day == date.fromisoformat(d)).limit(1))]
    return out, {"days": days, "already": have}


@router.post("/sales/import/preview")
async def sales_preview(request: Request, location_id: str, filename: str = "", day: str = "",
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A sales report (CSV, Excel or text PDF) read item by item. Nothing is saved yet."""
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    d = _day(day)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, SALE_KNOWN)
        start, cols = si.find_header(rows, SALE_COLUMNS)
        if start < 0 or not ({"name", "code"} & set(cols.values())):
            raise si.ImportProblem("No column titles were found. The first row needs titles like Date, Item, Quantity "
                                   "and Net sales: download the template.")
        raw = [x for x in si.by_header(rows, start, cols) if x.get("name") or x.get("code")]
        raw = [x for x in raw if si.norm(x.get("name")) not in ("total", "totals", "grand total")]
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(raw), "No sales were found in the file", 422)
    out, days = _sale_rows(db, loc, raw[:5000], d)
    warnings = ["Read from a PDF: check every row."] if source == "pdf" else []
    return {"source": source, "rows": out, **days, "warnings": warnings}


class SalesImportIn(In):
    location_id: str
    rows: list[dict]
    source: str = "upload"
    replace: bool = False


@router.post("/sales/import")
def sales_import(body: SalesImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    _need(0 < len(body.rows) <= 5000, "Send between 1 and 5000 rows", 422)
    rows, _ = _sale_rows(db, loc, body.rows, None)
    bad = [f"Row {i + 1}: {r['problem']}" for i, r in enumerate(rows) if r["problem"]]
    _need(not bad, "Fix these rows first: " + "; ".join(bad[:5]), 422)
    by_day: dict[date, list] = {}
    for r in rows:
        by_day.setdefault(date.fromisoformat(r.pop("day")), []).append({k: v for k, v in r.items() if k != "problem"})
    n = _save_sales(db, loc, user, by_day, "upload", body.replace)
    audit(db, user, "create", "inventory_sales", loc.id, f"Sales uploaded: {n} rows, {len(by_day)} day(s)",
          location_id=loc.id)
    db.commit()
    return {"saved": n, "days": len(by_day)}


@router.get("/sales/template")
def sales_template(location_id: str, format: str = "xlsx", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    d = (business_day(loc) - timedelta(days=1)).isoformat()
    samples = [[d, "Sample cheeseburger", "101", "Burgers", "42", "545.58", "12.00", "0", "533.58", "Dine-in",
                "Extra cheese x2; Bacon"],
               [d, "Sample fries", "201", "Sides", "60", "239.40", "0", "4.99", "234.41", "Delivery", ""]]
    return sheet_response("Sales", SALE_TEMPLATE, samples, "sales-template", format)


# ----------------------------------------------------------------------------- invoices (typed or uploaded)

def invoice_out(db: Session, loc: Location, inv: IvInvoice, detail: bool = False) -> dict:
    v = db.get(IvVendor, inv.vendor_id)
    lines = inv.lines or []
    sub = iv.r2(sum(float(x.get("qty") or 0) * float(x.get("unit_price") or 0) for x in lines))
    out = {"id": inv.id, "number": inv.number, "day": inv.day.isoformat(), "vendor_id": inv.vendor_id,
           "vendor": v.name if v else "", "status": inv.status, "source": inv.source, "review": inv.review,
           "disputed": inv.disputed, "credit_state": inv.credit_state, "subtotal": sub, "tax": inv.tax,
           "total": inv.total, "lines_count": len(lines), "by": inv.by_name, "created": _when(loc, inv.created_at),
           "posted_by": inv.posted_by_name, "posted": _when(loc, inv.posted_at),
           "mismatch": inv.total is not None and abs(sub + (inv.tax or 0) - inv.total) > 0.05,
           "files": [{"id": f, "url": _file_url(f)} for f in inv.files or []]}
    if detail:
        ctx = iv.Ctx(db, loc)
        for ln in lines:
            p = ctx.products.get(ln.get("product_id") or "")
            here = ctx.latest(p.id, inv.day) if p else None
            ln["current_price"] = iv.r2(here * (p.per_purchase or 1)) if here is not None else None
            ln["product"] = p.name if p else ""
            ln["unit"] = p.purchase_unit if p else ""
        out.update({"lines": lines, "credit": inv.credit or [], "notes": inv.notes, "history": inv.history or []})
    return out


@router.get("/invoices")
def invoices(location_id: str, status: str = "", start: str | None = None, end: str | None = None,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, location_id)
    d1, d2 = _range(loc, start, end, 90)
    q = select(IvInvoice).where(IvInvoice.location_id == loc.id)
    if status == "draft":
        q = q.where(IvInvoice.status == "draft")
    else:
        q = q.where(IvInvoice.day >= d1, IvInvoice.day <= d2)
    return {"invoices": [invoice_out(db, loc, i) for i in db.scalars(q.order_by(IvInvoice.day.desc()).limit(500))],
            "vendors": [{"id": v.id, "name": v.name} for v in vendors_for(db, loc, True)]}


class InvoiceIn(In):
    location_id: str
    vendor_id: str
    number: str = Field(min_length=1, max_length=60)
    day: str
    lines: list[dict] = []
    tax: float = Field(0, ge=0, le=1_000_000)
    total: float | None = MONEY
    source: str = "typed"
    files: list[str] = []
    notes: str = Field("", max_length=2000)


def _invoice_lines(db: Session, loc: Location, lines: list[dict]) -> list[dict]:
    _need(len(lines) <= 500, "At most 500 lines", 422)
    products = {p.id: p for p in iv.products_for(db, loc, False)}
    out = []
    for ln in lines:
        pid = ln.get("product_id") or None
        _need(pid is None or pid in products, "A line names a product that was not found", 422)
        try:
            qty = si.number(ln.get("qty"), "quantity") or 0
            price = si.number(ln.get("unit_price"), "unit price") or 0
            got = si.number(ln.get("received"), "quantity received")
        except si.ImportProblem as e:
            _fail(e)
        chk = ln.get("check") or ""
        _need(chk == "" or chk in iv.CHECKS, "Unknown delivery check", 422)
        sub_state = ln.get("sub_state") or ""
        _need(sub_state in ("", "accepted", "rejected"), "Accept or reject the substitute", 422)
        action = ln.get("price_action") or "accept"
        _need(action in ("accept", "keep"), "Unknown price choice", 422)
        out.append({"product_id": pid, "name": iv.text(ln.get("name") or (products[pid].name if pid else ""), 200),
                    "code": iv.text(ln.get("code"), 40), "category": iv.text(ln.get("category"), 80),
                    "qty": qty, "unit_price": price, "amount": iv.r2(qty * price), "check": chk, "received": got,
                    "note": iv.text(ln.get("note"), 300), "substitute": bool(ln.get("substitute")),
                    "sub_state": sub_state, "price_action": action})
    return out


def _check_files(db: Session, loc: Location, ids: list[str]) -> list[str]:
    for fid in ids:
        f = db.get(IvFile, fid)
        _need(bool(f) and f.location_id == loc.id and f.kind == "invoice", "Invoice file not found", 422)
    return list(dict.fromkeys(ids))[:10]


@router.post("/invoices")
def add_invoice(body: InvoiceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An invoice typed in, or read from a file. It is a draft until the delivery is checked and posted."""
    loc, _ = _sup(db, user, body.location_id)
    v = db.get(IvVendor, body.vendor_id)
    _need(bool(v) and v.brand_id == loc.brand_id and v.location_id in (None, loc.id), "Vendor not found", 422)
    _need(body.source in ("typed", "pdf", "csv", "excel", "photo"), "Unknown source", 422)
    _need(not db.scalar(select(IvInvoice.id).where(IvInvoice.vendor_id == v.id,
                                                   func.lower(IvInvoice.number) == body.number.lower())),
          f"Invoice {body.number} from {v.name} is already entered", 409)
    d = _day(body.day)
    _need(bool(d) and d <= business_day(loc) + timedelta(days=1), "Give the invoice date", 422)
    inv = IvInvoice(id=uid(), brand_id=loc.brand_id, location_id=loc.id, vendor_id=v.id, number=body.number, day=d,
                    lines=_invoice_lines(db, loc, body.lines), tax=body.tax, total=body.total, source=body.source,
                    files=_check_files(db, loc, body.files), status="draft",
                    review=body.source in ("photo", "pdf", "typed"), notes=body.notes, by_name=iv.name_of(user),
                    created_at=utcnow(), history=[{"at": utcnow().isoformat(), "by": iv.name_of(user),
                                                   "what": f"Entered ({body.source})"}])
    db.add(inv)
    audit(db, user, "create", "inventory_invoice", inv.id, f"Invoice {inv.number} from {v.name} entered",
          location_id=loc.id)
    db.commit()
    return invoice_out(db, loc, inv, True)


def _invoice(db: Session, loc: Location, iid: str) -> IvInvoice:
    inv = db.get(IvInvoice, iid)
    _need(bool(inv) and inv.location_id == loc.id, "Invoice not found", 404)
    return inv


@router.get("/invoices/{iid}")
def get_invoice(iid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, location_id)
    return invoice_out(db, loc, _invoice(db, loc, iid), True)


@router.put("/invoices/{iid}")
def edit_invoice(iid: str, body: InvoiceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Lines, quantities received and the delivery check, until the invoice is posted."""
    loc, _ = _sup(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    _need(inv.status == "draft", "A posted invoice cannot be changed", 409)
    d = _day(body.day)
    _need(bool(d), "Give the invoice date", 422)
    if body.number.lower() != inv.number.lower():
        _need(not db.scalar(select(IvInvoice.id).where(IvInvoice.vendor_id == inv.vendor_id, IvInvoice.id != inv.id,
                                                       func.lower(IvInvoice.number) == body.number.lower())),
              "This invoice number is already entered", 409)
    inv.number, inv.day, inv.lines = body.number, d, _invoice_lines(db, loc, body.lines)
    inv.tax, inv.total, inv.notes = body.tax, body.total, body.notes
    inv.files = _check_files(db, loc, body.files)
    inv.history = list(inv.history or []) + [{"at": utcnow().isoformat(), "by": iv.name_of(user), "what": "Changed"}]
    db.commit()
    return invoice_out(db, loc, inv, True)


def _match_lines(db: Session, loc: Location, rows: list[dict], vendor_id: str | None) -> list[dict]:
    products = iv.products_for(db, loc)
    by_code, by_name = {}, {}
    for p in products:
        if p.code and (not vendor_id or p.vendor_id in (None, vendor_id)):
            by_code.setdefault(p.code.lower(), p)
        for o in p.other_vendors or []:
            if o.get("code") and (not vendor_id or o.get("vendor_id") == vendor_id):
                by_code.setdefault(str(o["code"]).lower(), p)
        by_name.setdefault(p.name.lower(), p)
    out = []
    for r in rows:
        p = by_code.get((r.get("code") or "").lower()) or by_name.get((r.get("name") or "").lower())
        out.append({"product_id": p.id if p else None, "name": r.get("name") or (p.name if p else ""),
                    "code": r.get("code", ""), "qty": r.get("qty"), "unit_price": r.get("price"),
                    "problem": r.get("problem", ""), "matched": bool(p)})
    return out


@router.post("/invoices/preview")
async def invoice_preview(request: Request, location_id: str, filename: str = "", vendor_id: str = "",
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Invoice lines from a CSV, Excel or text PDF file, matched to products by item code or name."""
    loc, _ = await run_in_threadpool(_sup, db, user, location_id)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, INVOICE_KNOWN)
        lines, warnings = _invoice_rows(rows, source)
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(lines), "No invoice lines were found in the file: type them in", 422)
    return {"source": source, "rows": _match_lines(db, loc, lines[:500], vendor_id or None), "warnings": warnings}


@router.post("/invoices/{iid}/read")
def read_invoice_file(iid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The lines of the invoice's own PDF (a text PDF, not a scan or a photo)."""
    loc, _ = _sup(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    pdfs = [f for fid in inv.files or [] for f in [db.get(IvFile, fid)] if f and f.content_type == "application/pdf"]
    _need(bool(pdfs), "This invoice is a photo: a photo cannot be read yet. Type the lines in.", 422)
    lines, warnings = [], []
    try:
        for f in pdfs:
            rows, source = si.read_rows("invoice.pdf", f.content, INVOICE_KNOWN)
            got, w = _invoice_rows(rows, source)
            lines += got
            warnings += [x for x in w if x not in warnings]
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(lines), "No invoice lines were found in the PDF: type them in", 422)
    return {"source": "pdf", "rows": _match_lines(db, loc, lines[:500], inv.vendor_id), "warnings": warnings}


@router.post("/invoices/{iid}/post")
def post_invoice(iid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager confirms the delivery check: the invoice goes to Purchases at the quantities received."""
    loc, _ = _mgr(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    try:
        res = iv.post_invoice(db, loc, inv, user)
    except iv.IvError as e:
        db.rollback()
        _fail(e)
    inv.history = list(inv.history or []) + [{"at": utcnow().isoformat(), "by": iv.name_of(user), "what": "Posted"}]
    audit(db, user, "update", "inventory_invoice", inv.id, f"Invoice {inv.number} posted", location_id=loc.id)
    db.commit()
    return {**invoice_out(db, loc, inv, True), **res}


class CreditIn(In):
    location_id: str
    state: str
    note: str = Field("", max_length=500)


@router.post("/invoices/{iid}/credit")
def credit_state(iid: str, body: CreditIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    inv = _invoice(db, loc, iid)
    _need(bool(inv.credit), "This invoice has no credit request", 422)
    _need(body.state in ("requested", "received"), "Unknown state", 422)
    inv.credit_state = body.state
    inv.history = list(inv.history or []) + [{"at": utcnow().isoformat(), "by": iv.name_of(user),
                                              "what": f"Credit {body.state}" + (f": {body.note}" if body.note else "")}]
    db.commit()
    return invoice_out(db, loc, inv, True)


@router.get("/invoices/{iid}/credit-text")
def credit_text(iid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The credit request to copy into an email to the vendor (vendors are not connected yet)."""
    loc, _ = _mgr(db, user, location_id)
    inv = _invoice(db, loc, iid)
    v = db.get(IvVendor, inv.vendor_id)
    acc = (v.accounts or {}).get(loc.id, "") if v else ""
    lines = [f"- {c['name']}{' (' + c['code'] + ')' if c.get('code') else ''}: invoiced {show(c['invoiced'])}, "
             f"received {show(c['received'])} - {c['problem']}{' - ' + c['note'] if c.get('note') else ''}"
             f" (${c['amount']:.2f})" for c in inv.credit or []]
    total = sum(c["amount"] for c in inv.credit or [])
    body = (f"Hello {v.contact or v.name if v else ''},\n\nPlease issue a credit for invoice {inv.number} of "
            f"{inv.day.isoformat()} delivered to {loc.name}{', account ' + acc if acc else ''}:\n\n" + "\n".join(lines)
            + f"\n\nTotal credit requested: ${total:.2f}\n\nThank you,\n{iv.name_of(user)}\n{loc.name}")
    return {"to": v.email if v else "", "subject": f"Credit request - invoice {inv.number} - {loc.name}", "body": body}


# ----------------------------------------------------------------------------- Cash Out: local purchases, waste

def _record(db: Session, loc: Location, rid: str, kinds: tuple) -> Record:
    r = db.get(Record, rid)
    _need(bool(r) and r.module == "cash_out" and r.location_id == loc.id and r.kind in kinds and not r.deleted,
          "Cash Out entry not found", 404)
    return r


@router.get("/local")
def local(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """Local purchases from Cash Out, to assign to a purchase category (and a product where it can be)."""
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end, 30)
    return {"start": d1.isoformat(), "end": d2.isoformat(),
            "rows": iv.local_purchases(db, loc, d1 - timedelta(days=1), d2),
            "categories": iv.settings(db, loc)["categories"]}


class AssignIn(In):
    location_id: str
    category: str = Field(min_length=1, max_length=80)
    product_id: str | None = None
    qty: float | None = Field(None, gt=0, le=1_000_000)
    unit: str = Field("", max_length=30)


@router.put("/local/{rid}")
def assign_local(rid: str, body: AssignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    r = _record(db, loc, rid, ("purchase",))
    p = _product(db, loc, body.product_id) if body.product_id else None
    try:
        iv.assign_local(db, loc, r, body.category, p, body.qty, body.unit, user)
    except iv.IvError as e:
        _fail(e)
    audit(db, user, "update", "inventory_local", r.id, f"Local purchase assigned to {body.category}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.get("/waste")
def waste(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """Wastage and staff meals from Cash Out, valued at current cost when linked to an item."""
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end, 30)
    iv.auto_link(db, loc)
    db.commit()
    rows = [{k: v for k, v in e.items() if k != "parts"}
            for e in iv.waste_entries(db, iv.Ctx(db, loc), d1 - timedelta(days=1), d2)]
    return {"start": d1.isoformat(), "end": d2.isoformat(), "rows": rows[::-1],
            "total": iv.r2(sum(r["value"] for r in rows)),
            "unlinked": sum(1 for r in rows if not r["linked"])}


class WasteLinkIn(In):
    location_id: str
    item_kind: str = ""
    item_id: str | None = None
    qty: float | None = Field(None, gt=0, le=1_000_000)
    unit: str = Field("", max_length=30)


@router.put("/waste/{rid}")
def link_waste(rid: str, body: WasteLinkIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    r = _record(db, loc, rid, ("wastage", "staff_meal"))
    ln = db.get(IvLink, r.id)
    if not body.item_id:
        if ln:
            db.delete(ln)
        db.commit()
        return {"ok": True}
    _need(body.item_kind in ("product", "recipe"), "Choose a product or a prep item", 422)
    _need(bool(body.qty), "Give the quantity", 422)
    try:
        if body.item_kind == "product":
            obj = _product(db, loc, body.item_id)
            iv.product_base(obj, body.qty, body.unit)
        else:
            obj = _recipe(db, loc, body.item_id)
            iv.recipe_fraction(obj.yield_qty, obj.yield_unit, body.qty, body.unit or obj.yield_unit, obj.name)
    except iv.IvError as e:
        _fail(e)
    ln = ln or IvLink(record_id=r.id, kind="waste", location_id=loc.id)
    ln.category, ln.item_kind, ln.item_id = obj.category, body.item_kind, obj.id
    ln.qty, ln.unit, ln.auto, ln.by_name, ln.at = body.qty, body.unit, False, iv.name_of(user), utcnow()
    db.merge(ln)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- transfers between locations

def transfer_out(db: Session, t: IvTransfer, here: str) -> dict:
    a, b = db.get(Location, t.from_id), db.get(Location, t.to_id)
    return {"id": t.id, "from_id": t.from_id, "from": a.name if a else "", "to_id": t.to_id, "to": b.name if b else "",
            "direction": "out" if t.from_id == here else "in", "day": t.day.isoformat(), "lines": t.lines or [],
            "status": t.status, "note": t.note, "sent_by": t.sent_by_name,
            "received_day": t.received_day.isoformat() if t.received_day else "", "received_by": t.received_by_name,
            "difference": t.difference,
            "value": iv.r2(sum(float(x.get("qty") or 0) * float(x.get("unit_cost") or 0) for x in t.lines or []))}


@router.get("/transfers")
def transfers(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, location_id)
    rows = db.scalars(select(IvTransfer).where(or_(IvTransfer.from_id == loc.id, IvTransfer.to_id == loc.id))
                      .order_by(IvTransfer.day.desc(), IvTransfer.created_at.desc()).limit(300))
    others = [{"id": x.id, "name": x.name} for x in db.scalars(select(Location).where(
        Location.brand_id == loc.brand_id, Location.id != loc.id, Location.archived.is_(False)).order_by(Location.name))
        if iv.is_on(db, x.id, iv.MODULE)]
    return {"transfers": [transfer_out(db, t, loc.id) for t in rows], "locations": others}


class TransferIn(In):
    location_id: str
    to_id: str
    day: str = ""
    lines: list[dict]
    note: str = Field("", max_length=500)


@router.post("/transfers")
def add_transfer(body: TransferIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stock sent to another location of the brand, at the sender's current cost."""
    loc, _ = _sup(db, user, body.location_id)
    to = db.get(Location, body.to_id)
    _need(bool(to) and to.brand_id == loc.brand_id and to.id != loc.id and iv.is_on(db, to.id, iv.MODULE),
          "Choose another location of the brand that uses Inventory Management", 422)
    _need(0 < len(body.lines) <= 200, "Add the items sent", 422)
    ctx = iv.Ctx(db, loc)
    lines = []
    for ln in body.lines:
        p = _product(db, loc, str(ln.get("product_id") or ""))
        _need(p.location_id is None, f"{p.name} is this location's own product: only brand products can be sent", 422)
        try:
            qty = si.number(ln.get("qty"), "quantity", allow_blank=False)
        except si.ImportProblem as e:
            _fail(e)
        _need(0 < qty <= 100000, "Quantities are above zero", 422)
        lines.append({"product_id": p.id, "name": p.name, "qty": qty, "unit": p.count_unit,
                      "unit_cost": iv.unit_cost(ctx, p), "received": None})
    d = _day(body.day) or business_day(loc)
    t = IvTransfer(id=uid(), brand_id=loc.brand_id, from_id=loc.id, to_id=to.id, day=d, lines=lines,
                   status="in_transit", note=body.note, sent_by_name=iv.name_of(user), created_at=utcnow())
    db.add(t)
    from ..checklist import managers_of
    notices.notify(db, iv.MODULE, loc.brand_id, to.id, managers_of(db, to.id), "transfer",
                   f"{to.name}: transfer from {loc.name} on its way ({len(lines)} item(s)). Check it when it arrives.",
                   link=f"inventory/{to.id}/transfers", key=f"iv:transfer:{t.id}")
    audit(db, user, "create", "inventory_transfer", t.id, f"Transfer to {to.name} ({len(lines)} items)",
          location_id=loc.id)
    db.commit()
    return transfer_out(db, t, loc.id)


class ReceiveIn(In):
    location_id: str
    received: list[float]
    day: str = ""


@router.post("/transfers/{tid}/receive")
def receive(tid: str, body: ReceiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, body.location_id)
    t = db.get(IvTransfer, tid)
    _need(bool(t) and t.to_id == loc.id, "Transfer not found", 404)
    _need(t.status == "in_transit", "This transfer is already received", 409)
    _need(len(body.received) == len(t.lines or []), "Enter what arrived for every item", 422)
    d = _day(body.day) or business_day(loc)
    _need(d >= t.day, "It cannot arrive before it was sent", 422)
    try:
        diff = iv.receive_transfer(db, t, dict(enumerate(body.received)), user, d)
    except iv.IvError as e:
        _fail(e)
    if diff:
        sender = db.get(Location, t.from_id)
        iv.raise_alert(db, loc, "transfer", f"transfer:{t.id}",
                       f"Transfer from {sender.name if sender else 'another location'} arrived with a difference: "
                       + "; ".join(f"{x['name']} sent {show(x['qty'])}, received {show(x['received'])}"
                                   for x in t.lines if abs(float(x['received']) - float(x['qty'])) > 1e-9),
                       {"transfer": t.id}, to=("manager", "corporate"), link=f"inventory/{loc.id}/transfers")
    audit(db, user, "update", "inventory_transfer", t.id, "Transfer received" + (" with a difference" if diff else ""),
          location_id=loc.id)
    db.commit()
    return transfer_out(db, t, loc.id)


# ----------------------------------------------------------------------------- counts

def count_brief(loc: Location, c: IvCount) -> dict:
    r = c.result or {}
    return {"id": c.id, "kind": c.kind, "kind_name": iv.COUNT_KINDS.get(c.kind, c.kind), "day": c.day.isoformat(),
            "status": c.status, "started_by": c.started_by_name, "started": _when(loc, c.created_at),
            "submitted_by": c.submitted_by_name, "submitted": _when(loc, c.submitted_at),
            "approved_by": c.approved_by_name, "approved": _when(loc, c.approved_at), "second_counter": c.second_counter,
            "reason": c.reason, "warnings": c.warnings or [], "value": r.get("value"),
            "actual_pct": r.get("actual_pct"), "theoretical_pct": r.get("theoretical_pct"),
            "status_fc": r.get("status", ""), "start": r.get("start", "")}


@router.get("/counts")
def counts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    rows = list(db.scalars(select(IvCount).where(IvCount.location_id == loc.id)
                           .order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(200)))
    if not iv.manages(role):
        rows = [c for c in rows if c.status == "draft"]
    out = [count_brief(loc, c) for c in rows]
    if not iv.sees_costs(role):
        for c in out:
            for k in ("value", "actual_pct", "theoretical_pct", "status_fc"):
                c[k] = None
    return {"counts": out}


class CountIn(In):
    location_id: str
    kind: str
    day: str = ""
    second_counter: str = Field("", max_length=200)


@router.post("/counts")
def start_count(body: CountIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, body.location_id)
    _need(body.kind in iv.COUNT_KINDS, "Choose weekly, monthly or quarterly", 422)
    _need(not db.scalar(select(IvCount.id).where(IvCount.location_id == loc.id, IvCount.status == "draft").limit(1)),
          "A count is already open: finish it first", 409)
    d = _day(body.day) or business_day(loc)
    _need(d <= business_day(loc), "A count cannot be for a day that has not come", 422)
    _need(bool(db.scalar(select(IvProduct.id).where(IvProduct.brand_id == loc.brand_id).limit(1))),
          "Add products first", 422)
    c = IvCount(id=uid(), brand_id=loc.brand_id, location_id=loc.id, kind=body.kind, day=d, status="draft",
                started_by_name=iv.name_of(user), created_at=utcnow(), second_counter=body.second_counter,
                warnings=[], result={})
    db.add(c)
    audit(db, user, "create", "inventory_count", c.id, f"{iv.COUNT_KINDS[c.kind]} count started ({d})",
          location_id=loc.id)
    db.commit()
    return count_brief(loc, c)


def _count(db: Session, loc: Location, cid: str) -> IvCount:
    c = db.get(IvCount, cid)
    _need(bool(c) and c.location_id == loc.id, "Count not found", 404)
    return c


@router.get("/counts/{cid}")
def get_count(cid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The count sheet by storage area, with what is counted so far."""
    loc, role = _ctx(db, user, location_id)
    c = _count(db, loc, cid)
    _need(c.status == "draft" or iv.manages(role), "Only managers see a submitted count")
    lines = {(ln.item_kind, ln.item_id): ln for ln in iv.count_lines(db, c)}
    items = []
    for it in iv.sheet_items(db, loc, c):
        ln = lines.get((it["kind"], it["id"]))
        items.append({**it, "qty": ln.qty if ln else None, "by": ln.by_name if ln else "",
                      "corrected": bool(ln and ln.history)})
    out = {**count_brief(loc, c), "items": items, "counted": sum(1 for i in items if i["qty"] is not None),
           "required": sum(1 for i in items if i["required"])}
    if not iv.sees_costs(role):
        out["value"] = out["actual_pct"] = out["theoretical_pct"] = None
    if iv.manages(role) and c.status != "draft":
        out["result"] = {k: v for k, v in (c.result or {}).items() if k != "usage"}
        out["corrections"] = [{"item": next((i["name"] for i in items if i["id"] == ln.item_id), ""), **h}
                              for ln in lines.values() for h in ln.history or []]
    return out


class CountLinesIn(In):
    location_id: str
    lines: list[dict]
    reason: str = Field("", max_length=300)


@router.put("/counts/{cid}/lines")
def count_lines(cid: str, body: CountLinesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Quantities counted (in count units; prep items in their yield unit). After submitting, only a
    manager corrects a line, with a reason, and the old value is kept."""
    loc, role = _ctx(db, user, body.location_id)
    _need(iv.enters(role), "You cannot enter counts here")
    c = _count(db, loc, cid)
    _need(0 < len(body.lines) <= 2000, "Send the lines counted", 422)
    if c.status != "draft":
        _need(iv.manages(role), "This count is submitted: only a manager corrects it")
        _need(len(body.reason) >= 3, "Give the reason for the correction", 422)
    valid = {(i["kind"], i["id"]) for i in iv.sheet_items(db, loc, c)}
    have = {(ln.item_kind, ln.item_id): ln for ln in iv.count_lines(db, c)}
    changed = 0
    for x in body.lines:
        k = (x.get("item_kind") or "product", str(x.get("item_id") or ""))
        _need(k in valid, "A line is not on this count sheet", 422)
        q = x.get("qty")
        if q is not None and q != "":
            try:
                q = float(q)
            except (TypeError, ValueError):
                raise HTTPException(422, "Quantities are numbers")
            _need(0 <= q <= 1_000_000, "Quantities are 0 or more", 422)
        else:
            q = None
        ln = have.get(k)
        if ln and ln.qty == q:
            continue
        if not ln:
            if q is None:
                continue
            ln = IvCountLine(count_id=c.id, item_kind=k[0], item_id=k[1], history=[])
            db.add(ln)
            have[k] = ln
        if c.status != "draft":
            ln.history = list(ln.history or []) + [{"old": ln.qty, "new": q, "by": iv.name_of(user),
                                                    "at": utcnow().isoformat(), "reason": body.reason}]
        ln.qty, ln.by_name, ln.at = q, iv.name_of(user), utcnow()
        changed += 1
    if c.status != "draft" and changed:
        db.flush()
        c.result, _ = iv.count_result(db, loc, c)
        if c.status == "approved":
            c.status, c.approved_by_name, c.approved_at = "submitted", "", None   # approved again after a change
        audit(db, user, "update", "inventory_count", c.id, f"Count corrected ({changed} line(s)): {body.reason}",
              location_id=loc.id)
    db.commit()
    return {"changed": changed}


class SecondIn(In):
    location_id: str
    second_counter: str = Field("", max_length=200)


@router.put("/counts/{cid}")
def count_people(cid: str, body: SecondIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, body.location_id)
    c = _count(db, loc, cid)
    _need(c.status == "draft", "This count is submitted", 409)
    c.second_counter = body.second_counter
    db.commit()
    return count_brief(loc, c)


@router.get("/counts/{cid}/check")
def check_count(cid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What has to be fixed, and what looks wrong, before submitting."""
    loc, _ = _mgr(db, user, location_id)
    c = _count(db, loc, cid)
    return iv.check_count(db, loc, c)


class SubmitIn(In):
    location_id: str
    reason: str = Field("", max_length=500)


@router.post("/counts/{cid}/submit")
def submit_count(cid: str, body: SubmitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    c = _count(db, loc, cid)
    try:
        res = iv.submit_count(db, loc, c, user, body.reason)
    except iv.IvError as e:
        db.rollback()
        _fail(e)
    from ..checklist import owners_of, managers_of
    people = [u for u in managers_of(db, loc.id) + owners_of(db, loc.id) if u.id != user.id]
    notices.notify(db, iv.MODULE, loc.brand_id, loc.id, people, "count_submitted",
                   f"{loc.name}: {iv.COUNT_KINDS[c.kind].lower()} count of {c.day.isoformat()} submitted by "
                   f"{iv.name_of(user)}: waiting for approval", link=f"inventory/{loc.id}/count/{c.id}",
                   key=f"iv:submitted:{c.id}")
    audit(db, user, "update", "inventory_count", c.id, f"{iv.COUNT_KINDS[c.kind]} count submitted",
          location_id=loc.id)
    db.commit()
    return {**count_brief(loc, c), "result": {k: v for k, v in res.items() if k != "usage"}}


@router.post("/counts/{cid}/approve")
def approve_count(cid: str, body: LocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only the location's own Manager or Owner approves a count."""
    loc, role = _ctx(db, user, body.location_id)
    _need(iv.runs_here(role), "Only the location's Manager or Owner approves a count")
    c = _count(db, loc, cid)
    _need(c.status == "submitted", "Only a submitted count is approved", 409)
    c.status, c.approved_by_name, c.approved_at = "approved", iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_count", c.id, f"{iv.COUNT_KINDS[c.kind]} count approved", location_id=loc.id)
    db.commit()
    return count_brief(loc, c)


@router.get("/counts/{cid}/sheet")
def count_sheet(cid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The count sheet to print, by storage area in shelf order."""
    loc, _ = _ctx(db, user, location_id)
    c = _count(db, loc, cid)
    lines = {(ln.item_kind, ln.item_id): ln.qty for ln in iv.count_lines(db, c)}
    rows = [[i["storage"], i["name"] + (" (critical)" if i["critical"] else ""), i["unit"],
             show(lines.get((i["kind"], i["id"])))] for i in
            sorted(iv.sheet_items(db, loc, c), key=lambda i: (i["storage"], i["sort"], i["name"].lower()))]
    return sheet_response(f"{iv.COUNT_KINDS[c.kind]} count - {loc.name}", ["Storage", "Item", "Unit", "Count"], rows,
                          f"count-{c.day}", "pdf", [45, 130, 35, 40],
                          subtitle=f"{c.day.isoformat()}. Counted by: ____________  Second counter: ____________")


# ----------------------------------------------------------------------------- targets (Corporate)

@router.get("/targets")
def targets(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, location_id)
    recipes = {r.id: r.name for r in iv.recipes_for(db, loc, "menu")}
    rows = db.scalars(select(IvTarget).where(IvTarget.brand_id == loc.brand_id,
                                             or_(IvTarget.location_id.is_(None), IvTarget.location_id == loc.id)))
    return {"corporate": role == "corporate", "effective": iv.target_for(db, loc), "targets": [
        {"id": t.id, "location_id": t.location_id, "here_only": t.location_id is not None, "category": t.category,
         "recipe_id": t.recipe_id, "recipe": recipes.get(t.recipe_id, ""), "pct": t.pct, "warn": t.warn,
         "urgent": t.urgent, "by": t.by_name, "history": t.history or []} for t in rows]}


class TargetIn(In):
    location_id: str
    here_only: bool = False
    category: str = Field("", max_length=80)
    recipe_id: str | None = None
    pct: float | None = Field(None, ge=0, le=100)
    warn: float = Field(1, ge=0, le=50)
    urgent: float = Field(2, ge=0, le=50)


@router.put("/targets")
def set_target(body: TargetIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A food cost target for the brand or one location, overall, for a category or a menu item.
    Empty pct removes it. Only Corporate sets targets."""
    loc, _ = _corp(db, user, body.location_id)
    _need(body.urgent >= body.warn, "The urgent level is above the warning level", 422)
    if body.recipe_id:
        _recipe(db, loc, body.recipe_id)
    q = select(IvTarget).where(IvTarget.brand_id == loc.brand_id, IvTarget.category == body.category,
                               IvTarget.location_id == loc.id if body.here_only else IvTarget.location_id.is_(None),
                               IvTarget.recipe_id == body.recipe_id if body.recipe_id else IvTarget.recipe_id.is_(None))
    t = db.scalar(q)
    if body.pct is None:
        if t:
            audit(db, user, "delete", "inventory_target", str(t.id), f"Food cost target removed ({t.pct}%)",
                  location_id=loc.id)
            db.delete(t)
        db.commit()
        return targets(loc.id, user, db)
    if not t:
        t = IvTarget(brand_id=loc.brand_id, location_id=loc.id if body.here_only else None, category=body.category,
                     recipe_id=body.recipe_id or None, pct=body.pct, history=[])
        db.add(t)
    else:
        t.history = list(t.history or []) + [{"pct": t.pct, "warn": t.warn, "urgent": t.urgent, "by": t.by_name,
                                              "until": utcnow().isoformat()}]
    t.pct, t.warn, t.urgent, t.by_name, t.at = body.pct, body.warn, body.urgent, iv.name_of(user), utcnow()
    audit(db, user, "update", "inventory_target", loc.id, f"Food cost target set to {body.pct}%", location_id=loc.id)
    db.commit()
    return targets(loc.id, user, db)


# ----------------------------------------------------------------------------- extras and prep yields

class EventIn(In):
    location_id: str
    kind: str
    day: str = ""
    item_id: str
    qty: float = Field(gt=0, le=1_000_000)
    unit: str = Field("", max_length=30)
    batches: float | None = Field(None, gt=0, le=10000)
    reason: str = Field("", max_length=300)


@router.post("/events")
def add_event(body: EventIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Extra product used on purpose (with a reason), or the real yield of a prep batch."""
    loc, _ = _sup(db, user, body.location_id)
    _need(body.kind in ("extra", "yield"), "Unknown kind", 422)
    d = _day(body.day) or business_day(loc)
    note = ""
    if body.kind == "extra":
        p = _product(db, loc, body.item_id)
        _need(body.reason in iv.EXTRA_REASONS, "Choose the reason", 422)
        try:
            iv.product_base(p, body.qty, body.unit)
        except iv.IvError as e:
            _fail(e)
    else:
        r = _recipe(db, loc, body.item_id)
        _need(r.kind == "prep", "Yields are for prep recipes", 422)
        _need(bool(body.batches), "Give the number of batches made", 422)
        try:
            got = iv.recipe_fraction(r.yield_qty, r.yield_unit, body.qty, body.unit or r.yield_unit, r.name)
        except iv.IvError as e:
            _fail(e)
        short = (1 - got / body.batches) * 100
        if short > iv.settings(db, loc)["yield_pct"]:
            note = f"{short:.0f}% below the recipe yield"
            iv.raise_alert(db, loc, "yield", f"yield:{loc.id}:{r.id}:{d.isoformat()}:{uid()[:6]}",
                           f"Prep yield low: {r.name} made {show(body.qty)} {body.unit or r.yield_unit} from "
                           f"{show(body.batches)} batch(es), {note}", {"recipe": r.name, "short_pct": iv.r2(short)},
                           to=("manager",), link=f"inventory/{loc.id}/recipes")
    db.add(IvEvent(location_id=loc.id, kind=body.kind, day=d, item_id=body.item_id, qty=body.qty, unit=body.unit,
                   batches=body.batches, reason=body.reason, by_name=iv.name_of(user), at=utcnow()))
    db.commit()
    return {"ok": True, "note": note}


@router.get("/events")
def events(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    loc, _ = _sup(db, user, location_id)
    d1, d2 = _range(loc, start, end, 30)
    names = {p.id: p.name for p in iv.products_for(db, loc, False)}
    names.update({r.id: r.name for r in iv.recipes_for(db, loc, None, False)})
    return {"events": [{"id": e.id, "kind": e.kind, "day": e.day.isoformat(), "item": names.get(e.item_id, ""),
                        "qty": e.qty, "unit": e.unit, "batches": e.batches,
                        "reason": iv.EXTRA_REASONS.get(e.reason, e.reason), "by": e.by_name}
                       for e in db.scalars(select(IvEvent).where(IvEvent.location_id == loc.id, IvEvent.day >= d1,
                                                                 IvEvent.day <= d2).order_by(IvEvent.day.desc()))]}


# ----------------------------------------------------------------------------- food cost

def _period(db: Session, loc: Location, count_id: str = "") -> tuple[IvCount, IvCount] | None:
    if count_id:
        c = _count(db, loc, count_id)
        _need(c.status != "draft", "This count is not submitted yet", 422)
    else:
        c = db.scalar(select(IvCount).where(IvCount.location_id == loc.id, IvCount.status.in_(("submitted", "approved")))
                      .order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(1))
        if not c:
            return None
    prev = iv.previous_count(db, c)
    return (prev, c) if prev else None


@router.get("/food-cost")
def food_cost(location_id: str, count_id: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Actual against theoretical food cost for the period ending with a count (the last one by
    default). Worked out again each time from the records, so the same inputs give the same numbers."""
    loc, _ = _mgr(db, user, location_id)
    pair = _period(db, loc, count_id)
    if not pair:
        return {"empty": True, "message": "Food cost needs two submitted counts: the opening and the closing stock."}
    fc = iv.food_cost(db, loc, *pair)
    for r in fc["products"]:
        for k in ("actual_base", "theo_base", "waste_base", "extras_base", "cost_base"):
            r.pop(k, None)
    return fc


@router.get("/periods")
def periods(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end, 400)
    return {"periods": [{"count_id": b.id, "kind": b.kind, "status": b.status, "start": a.day.isoformat(),
                         "end": b.day.isoformat(), **{k: (b.result or {}).get(k) for k in iv.RESULT_KEYS
                                                      if k not in ("start", "end")}}
                        for a, b in reversed(iv.periods(db, loc, d1, d2))]}


@router.get("/prep")
def prep(location_id: str, start: str | None = None, end: str | None = None, user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    """Prepared, used, left over and wasted per prep item, from the Prep Count Sheet."""
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end, 7)
    return {"start": d1.isoformat(), "end": d2.isoformat(), "rows": iv.prep_report(db, loc, d1 - timedelta(days=1), d2)}


@router.get("/suggest")
def suggest(location_id: str, vendor_id: str, boost: float = 0, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Suggested order for a vendor from use, pars and stock (optional; the order is still placed by hand)."""
    loc, _ = _mgr(db, user, location_id)
    _need(-50 <= boost <= 200, "The adjustment is -50% to +200%", 422)
    v = db.get(IvVendor, vendor_id)
    _need(bool(v) and v.brand_id == loc.brand_id and v.location_id in (None, loc.id), "Vendor not found", 404)
    return iv.suggested_order(db, loc, v, boost)


# ----------------------------------------------------------------------------- alerts and notices

def alert_out(a: IvAlert, user: User, loc: Location) -> dict:
    return {"id": a.id, "kind": a.kind, "kind_name": iv.ALERTS.get(a.kind, a.kind), "urgent": a.urgent,
            "message": a.message, "detail": a.detail or {}, "link": a.link, "state": a.state,
            "seen": user.id in (a.seen_by or []), "seen_count": len(a.seen_by or []), "reason": a.reason,
            "reason_name": iv.EXTRA_REASONS.get(a.reason, a.reason), "note": a.note, "acted_by": a.acted_by_name,
            "acted": _when(loc, a.acted_at), "at": _when(loc, a.at)}


@router.get("/alerts")
def alerts(location_id: str, state: str = "open", user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    q = select(IvAlert).where(IvAlert.location_id == loc.id)
    if state in ("open", "done"):
        q = q.where(IvAlert.state == state)
    return {"alerts": [alert_out(a, user, loc) for a in
                       db.scalars(q.order_by(IvAlert.urgent.desc(), IvAlert.at.desc()).limit(300))]}


class AlertIn(In):
    location_id: str
    action: str
    reason: str = Field("", max_length=30)
    note: str = Field("", max_length=500)


@router.post("/alerts/{aid}")
def act_on_alert(aid: int, body: AlertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Seen; done with a reason (for extra use: why) and a note; or opened again."""
    loc, _ = _mgr(db, user, body.location_id)
    a = db.get(IvAlert, aid)
    _need(bool(a) and a.location_id == loc.id, "Alert not found", 404)
    _need(body.action in ("seen", "done", "reopen"), "Unknown action", 422)
    if user.id not in (a.seen_by or []):
        a.seen_by = list(a.seen_by or []) + [user.id]
    if body.action == "done":
        if a.kind in ("extra_use", "less_use", "stock", "variance"):
            _need(body.reason in iv.EXTRA_REASONS, "Choose the reason", 422)
        a.state, a.reason, a.note = "done", body.reason, body.note
        a.acted_by_name, a.acted_at = iv.name_of(user), utcnow()
        audit(db, user, "update", "inventory_alert", str(a.id), f"Alert closed: {a.message[:120]}",
              location_id=loc.id)
    elif body.action == "reopen":
        a.state = "open"
    db.commit()
    return alert_out(a, user, loc)


@router.get("/notices")
def get_notices(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return {"notices": [notices.notice_out(n, user) for n in
                        notices.notices_for(db, user, iv.MODULE, brand_id=loc.brand_id, location_id=loc.id)]}


class ReadIn(In):
    location_id: str
    ids: list[int] | None = None


@router.post("/notices/read")
def read_notices(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, iv.MODULE, body.ids, brand_id=loc.brand_id, location_id=loc.id)}


# ----------------------------------------------------------------------------- reports

REPORTS = {"summary": "Food cost by period", "variance": "Variance by product", "items": "Menu items",
           "prep": "Prep usage", "purchases": "Purchases", "prices": "Price changes", "deliveries": "Delivery problems",
           "waste": "Waste and staff meals", "value": "Inventory value", "transfers": "Transfers",
           "certs": "Certificates", "counts": "Count corrections"}


def report_rows(db: Session, loc: Location, kind: str, d1: date, d2: date, count_id: str = "") -> tuple[list, list]:
    before = d1 - timedelta(days=1)
    if kind == "summary":
        return (["Start", "End", "Days", "Sales", "Opening", "Purchases", "Transfers in", "Transfers out", "Closing",
                 "Actual cost", "Actual %", "Theoretical %", "Variance $", "Variance pts", "Waste $", "Unexplained $",
                 "Target %", "Status"],
                [[a.day.isoformat(), b.day.isoformat()] + [(b.result or {}).get(k) for k in (
                    "days", "sales", "opening", "purchases", "transfers_in", "transfers_out", "closing", "actual",
                    "actual_pct", "theoretical_pct", "variance", "variance_pts", "waste", "unexplained", "target",
                    "status")] for a, b in iv.periods(db, loc, d1, d2)])
    if kind in ("variance", "items"):
        pair = _period(db, loc, count_id)
        if not pair:
            return [], []
        fc = iv.food_cost(db, loc, *pair)
        if kind == "items":
            return (["Menu item", "Sold", "Net sales", "Theoretical cost", "Cost %"],
                    [[x["name"], x["qty"], x["net"], x["cost"], x["cost_pct"]] for x in fc["items"]])
        return (["Product", "Category", "Unit", "Opening", "Purchases", "Transfers", "Closing", "Actual use",
                 "Theoretical use", "Waste", "Extras", "Variance (units)", "Variance $", "Unexplained $", "Critical"],
                [[r["name"], r["category"], r["unit"], r["opening"], r["purchases"], r["transfers"], r["closing"],
                  r["actual_use"], r["theoretical_use"], r["waste"], r["extras"], r["variance_units"],
                  r["variance_value"], r["unexplained_value"], "Yes" if r["critical"] else ""] for r in fc["products"]])
    if kind == "prep":
        return (["Prep item", "Unit", "Days", "Prepared", "Used", "Left over", "Wasted", "Theoretical use",
                 "Over-prepared", "Days ran out", "Par suggestion"],
                [[r["name"], r["unit"], r["days"], r["prepared"], r["used"], r["left_over"], r["wasted"],
                  r["theoretical_use"], r["over_prepared"], r["ran_out_days"], r["par_suggestion"]]
                 for r in iv.prep_report(db, loc, before, d2)])
    products = {p.id: p for p in iv.products_for(db, loc, False)}
    vendors = {v.id: v.name for v in vendors_for(db, loc)}
    if kind == "purchases":
        return (["Date", "Source", "Vendor", "Category", "Product", "Quantity", "Unit", "Cost"],
                [[p.day.isoformat(), p.source, vendors.get(p.vendor_id, ""), p.category,
                  products[p.product_id].name if p.product_id in products else "",
                  iv.r2(p.qty / (products[p.product_id].per_count or 1)) if p.qty and p.product_id in products else "",
                  products[p.product_id].count_unit if p.product_id in products else "", p.cost]
                 for p in db.scalars(select(IvPurchase).where(IvPurchase.location_id == loc.id, IvPurchase.day >= d1,
                                                              IvPurchase.day <= d2).order_by(IvPurchase.day))])
    if kind == "prices":
        return (["Date", "Product", "Vendor", "Old", "New", "Change %", "Source", "Reference", "This location only",
                 "By"],
                [[r.day.isoformat(), products[r.product_id].name, vendors.get(r.vendor_id, ""), r.old, r.new, r.pct,
                  r.source, r.ref, "Yes" if r.location_id else "", r.by_name]
                 for r in db.scalars(select(IvPrice).where(IvPrice.product_id.in_(list(products) or [""]),
                                                           or_(IvPrice.location_id.is_(None),
                                                               IvPrice.location_id == loc.id),
                                                           IvPrice.day >= d1, IvPrice.day <= d2).order_by(IvPrice.day))])
    if kind == "deliveries":
        rows = []
        for inv in db.scalars(select(IvInvoice).where(IvInvoice.location_id == loc.id, IvInvoice.day >= d1,
                                                      IvInvoice.day <= d2).order_by(IvInvoice.day)):
            for c in inv.credit or []:
                rows.append([inv.day.isoformat(), vendors.get(inv.vendor_id, ""), inv.number, c["name"], c["invoiced"],
                             c["received"], c["problem"], c.get("note", ""), c["amount"], inv.credit_state])
        return (["Date", "Vendor", "Invoice", "Item", "Invoiced", "Received", "Problem", "Note", "Credit $", "Credit"],
                rows)
    if kind == "waste":
        return (["Date", "Kind", "Item", "Qty", "Unit", "Reason", "By", "Value $", "Linked"],
                [[e["day"], "Staff meal" if e["kind"] == "staff_meal" else "Wastage", e["item"], e["qty"], e["unit"],
                  e["reason"], e["by"], e["value"], "Yes" if e["linked"] else ""]
                 for e in iv.waste_entries(db, iv.Ctx(db, loc), before, d2)])
    if kind == "value":
        return (["Date", "Count", "Status", "Value $", "Submitted by", "Approved by"],
                [[c.day.isoformat(), iv.COUNT_KINDS.get(c.kind, c.kind), c.status, (c.result or {}).get("value"),
                  c.submitted_by_name, c.approved_by_name]
                 for c in db.scalars(select(IvCount).where(IvCount.location_id == loc.id, IvCount.status != "draft",
                                                           IvCount.day >= d1, IvCount.day <= d2).order_by(IvCount.day))])
    if kind == "transfers":
        rows = []
        for t in db.scalars(select(IvTransfer).where(or_(IvTransfer.from_id == loc.id, IvTransfer.to_id == loc.id),
                                                     IvTransfer.day >= d1, IvTransfer.day <= d2)
                            .order_by(IvTransfer.day)):
            o = transfer_out(db, t, loc.id)
            for x in t.lines or []:
                rows.append([o["day"], "Sent" if o["direction"] == "out" else "Received", o["from"], o["to"],
                             x["name"], x["qty"], x.get("received"), x["unit"], x.get("unit_cost"), o["status"]])
        return (["Date", "Direction", "From", "To", "Item", "Sent", "Received", "Unit", "Unit cost", "Status"], rows)
    if kind == "certs":
        return (["Vendor or product", "Certificate", "Number", "Issuer", "Issued", "Expires", "State"],
                [[c["owner"], c["type_name"], c["number"], c["issuer"], c["issued"], c["expires"], c["state"]]
                 for c in _certs(db, loc)])
    if kind == "counts":
        names = {p.id: p.name for p in products.values()}
        names.update({r.id: r.name for r in iv.recipes_for(db, loc, None, False)})
        rows = []
        for c in db.scalars(select(IvCount).where(IvCount.location_id == loc.id, IvCount.day >= d1,
                                                  IvCount.day <= d2).order_by(IvCount.day)):
            for ln in iv.count_lines(db, c):
                for h in ln.history or []:
                    rows.append([c.day.isoformat(), iv.COUNT_KINDS.get(c.kind, c.kind), names.get(ln.item_id, ""),
                                 h.get("old"), h.get("new"), h.get("reason"), h.get("by"), h.get("at", "")[:16]])
        return (["Count date", "Count", "Item", "Old", "New", "Reason", "By", "When (UTC)"], rows)
    raise HTTPException(404, "Unknown report")


@router.get("/reports/{kind}")
def report(kind: str, location_id: str, start: str | None = None, end: str | None = None, count_id: str = "",
           format: str = "json", user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    _need(kind in REPORTS, "Unknown report", 404)
    d1, d2 = _range(loc, start, end, 90)
    header, rows = report_rows(db, loc, kind, d1, d2, count_id)
    if format == "json":
        return {"title": REPORTS[kind], "start": d1.isoformat(), "end": d2.isoformat(), "header": header,
                "rows": rows}
    return sheet_response(f"{REPORTS[kind]} - {loc.name}", header, rows, f"{kind}-{d1}-{d2}", format,
                          subtitle=f"{loc.name}, {d1.isoformat()} to {d2.isoformat()}")
