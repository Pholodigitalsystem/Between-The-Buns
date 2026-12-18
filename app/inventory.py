"""Phase 2: Inventory Management and Food Cost (one module, next to Task Management, for
Restaurants), following the Phase 2 SOP.

NOT CONNECTED YET (on purpose): vendor online ordering platforms, emailed invoices and POS
systems. Until there is a process for each, everything is entered by hand or uploaded:
- invoices are typed in, or read from a CSV, Excel or text PDF file and checked by a manager (a
  photo is kept with the invoice and its lines are typed in);
- sales are typed in (the day's total, or item by item) or uploaded with the System's template.
A vendor's `connection` and a sale's `source` already have a place for "api", "edi", "export"
and "pos": see inventory_connectors.py. Adding a connector later does not change these rules.

Food cost (SOP 3):
  cost of food used = opening inventory + purchases + transfers in - transfers out - closing
  actual % = cost of food used / sales x 100
  theoretical cost = sum over menu items sold of quantity x recipe cost (version on the day sold)
  variance = actual - theoretical; unexplained = variance - recorded waste - recorded extras
Quantities are kept in base units (g, mL, each). Prep items counted are turned into their raw
ingredients, so prepared stock has a value and raw usage is right.

Who: Corporate (the admins) sets brand-wide recipes, products, prices, critical items, targets and
settings; owners and managers run their locations and add location-only items; supervisors and staff
enter counts (and supervisors deliveries and transfers). Only the location's Manager or Owner
approves a count. Nothing submitted is deleted: corrections keep the old value. Kept 7 years.
"""
import logging
import math
import os
import re
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import notices
from .checklist import business_day, managers_of, owners_of
from .deps import admin_of_location, is_admin, my_location_ids
from .models import (IvAlert, IvCert, IvCount, IvCountLine, IvEvent, IvInvoice, IvItemMap, IvLink,
                     IvLocProduct, IvPrice, IvProduct, IvPurchase, IvRecipe, IvRecipeVersion, IvSale,
                     IvSettings, IvTarget, IvTransfer, IvVendor, Location, LocationModule, PcItem, PcLine,
                     PcWaste, Record, User, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.inventory")

MODULE = "inventory"
KEEP_YEARS = 7
ROLE_NAMES = {"corporate": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
COUNT_KINDS = {"weekly": "Weekly", "monthly": "Monthly", "quarterly": "Quarterly"}
CERT_TYPES = {"halal": "Halal", "kosher": "Kosher", "organic": "Organic", "non_gmo": "Non-GMO",
              "vegan": "Vegan", "gluten_free": "Gluten-free", "haccp": "HACCP", "other": "Other"}
CONNECTIONS = {"manual": "Entered by hand or uploaded", "api": "Vendor API (not set up yet)",
               "edi": "EDI feed (not set up yet)", "export": "Scheduled invoice export (not set up yet)"}
SALE_SOURCES = {"manual": "Typed in", "upload": "Uploaded report", "pos": "POS (not connected yet)"}
CHECKS = {"received": "Received as ordered", "short": "Short or missing", "wrong": "Wrong item or substitute",
          "damaged": "Damaged or rejected"}
EXTRA_REASONS = {"extra_portions": "Extra portions given", "promotion": "Promotion", "recipe_changed": "Recipe changed",
                 "spillage": "Spillage", "theft": "Theft suspected", "count_error": "Count error", "other": "Other"}
ALERTS = {"stock": "Stock does not add up", "delivery": "Missing or short delivery", "price": "Price change",
          "contract": "Contract price breach", "substitute": "Substitute received", "extra_use": "Extra ingredient use",
          "less_use": "Less used than expected", "over_target": "Food cost over target",
          "variance": "Large variance between actual and theoretical", "critical_waste": "Critical item waste",
          "yield": "Prep yield low", "over_prep": "Over-prepared", "count_due": "Count due",
          "count_overdue": "Count overdue", "unassigned": "Unassigned local purchases",
          "transfer": "Transfer difference", "cert": "Certification expiring", "invoice": "Invoice not confirmed",
          "order_day": "Order day"}
DEFAULT_STORAGE = ["Dry Storage", "Cooler", "Freezer", "Line", "Bar", "Other"]
DEFAULT_CATEGORIES = ["Produce", "Meat", "Seafood", "Dairy", "Dry Storage", "Frozen", "Bakery", "Beverages",
                      "Packaging", "Cleaning", "Other"]
PREP_CATEGORIES = ["Produce", "Starches", "Sauces", "Meats", "Freezer pull", "Dairy"]

# The settings and their starting values (SOP 14). Corporate sets them for the brand; the keys in
# LOCATION_KEYS can also be set for one location (costing only when Corporate allows it).
DEFAULTS = {
    "costing": "latest", "location_costing": False,
    "count_pct": 3.0, "critical_pct": 1.0,             # count variance limits
    "usage_pct": 3.0, "usage_critical_pct": 1.0,       # extra ingredient use limits
    "variance_pts": 2.0,                               # actual vs theoretical, % points
    "price_abs": 0.0, "price_pct": 0.0,                # 0 and 0: any price change, even $0.10
    "target": None, "warn": 1.0, "urgent": 2.0,        # brand food cost target %, tolerance in points
    "weekly_day": 6, "monthly": True, "quarterly": True,
    "unassigned_days": 3, "invoice_days": 2, "yield_pct": 10.0, "over_prep_days": 3,
    "pars_on": False, "local_recipes": True,
    "storage": DEFAULT_STORAGE, "categories": DEFAULT_CATEGORIES,
}
LOCATION_KEYS = {"costing", "price_abs", "price_pct", "pars_on", "unassigned_days", "invoice_days",
                 "over_prep_days", "storage"}


class IvError(ValueError):
    """Something the person can fix (shown as it is)."""


def text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def name_of(user: User | None) -> str:
    return (user.name or user.email) if user else ""


def r2(x) -> float:
    return round(float(x or 0) + 0.0, 2)


# ----------------------------------------------------------------------------- who

def location_ids(db: Session, user: User) -> list[str]:
    if not role_may_use(user, MODULE) or user.role in ("accountant", "social_media", "inspector"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_admin(user):
        return "corporate" if admin_of_location(db, user, location_id) else None
    return user.role if user.role in ROLE_NAMES else None


def manages(role: str | None) -> bool:
    """Run the location: products, recipes, vendors (location-only ones), invoices, deliveries,
    transfers, sales, local purchases, counts, reports."""
    return role in ("owner", "manager", "corporate")


def runs_here(role: str | None) -> bool:
    """The location's own Manager or Owner (approves counts; Corporate has no part in that)."""
    return role in ("owner", "manager")


def enters(role: str | None) -> bool:
    """Count lines (and, for supervisors, delivery checks and transfers)."""
    return role in ("owner", "manager", "corporate", "supervisor", "staff")


def sees_costs(role: str | None) -> bool:
    return role in ("owner", "manager", "corporate", "supervisor")


# ----------------------------------------------------------------------------- settings

def _row(db: Session, scope_id: str, scope: str) -> IvSettings:
    st = db.get(IvSettings, scope_id)
    if not st:
        st = IvSettings(scope_id=scope_id, scope=scope, data={}, updated_at=utcnow())
        db.add(st)
        db.flush()
    return st


def brand_settings(db: Session, brand_id: str) -> dict:
    st = db.get(IvSettings, brand_id)
    return {**DEFAULTS, **((st.data or {}) if st else {})}


def settings(db: Session, loc: Location) -> dict:
    """The location's settings: its own where set, else the brand's."""
    out = brand_settings(db, loc.brand_id)
    own = (db.get(IvSettings, loc.id).data or {}) if db.get(IvSettings, loc.id) else {}
    for k, v in own.items():
        if k in LOCATION_KEYS and v is not None and (k != "costing" or out.get("location_costing")):
            out[k] = v
    return out


def save_settings(db: Session, scope_id: str, scope: str, values: dict, user: User) -> dict:
    st = _row(db, scope_id, scope)
    keys = LOCATION_KEYS if scope == "location" else set(DEFAULTS)
    data = dict(st.data or {})
    for k, v in values.items():
        if k in keys:
            data[k] = v
    st.data, st.updated_by_name, st.updated_at = data, name_of(user), utcnow()
    return data


# ----------------------------------------------------------------------------- units

MASS = {"g": 1.0, "gram": 1.0, "grams": 1.0, "kg": 1000.0, "kilogram": 1000.0, "kilograms": 1000.0, "mg": 0.001,
        "lb": 453.59237, "lbs": 453.59237, "pound": 453.59237, "pounds": 453.59237, "oz": 28.349523,
        "ounce": 28.349523, "ounces": 28.349523}
VOLUME = {"ml": 1.0, "millilitre": 1.0, "milliliter": 1.0, "l": 1000.0, "litre": 1000.0, "liter": 1000.0,
          "litres": 1000.0, "liters": 1000.0, "tsp": 4.92892, "tbsp": 14.7868, "cup": 236.588, "cups": 236.588,
          "fl oz": 29.5735, "floz": 29.5735, "pt": 473.176, "pint": 473.176, "qt": 946.353, "quart": 946.353,
          "gal": 3785.41, "gallon": 3785.41}
COUNT = {"each": 1.0, "ea": 1.0, "pc": 1.0, "pcs": 1.0, "piece": 1.0, "pieces": 1.0, "unit": 1.0, "units": 1.0,
         "dozen": 12.0, "dz": 12.0}
BASES = {"g": MASS, "mL": VOLUME, "each": COUNT}


def unit_key(u: str) -> str:
    return re.sub(r"\s+", " ", str(u or "").strip().lower().rstrip("."))


def family(u: str) -> tuple[str, float] | None:
    """(base unit, how many base units in one u) for a standard unit, else None."""
    k = unit_key(u)
    for base, table in BASES.items():
        if k in table:
            return base, table[k]
    return None


def base_of(u: str) -> str:
    f = family(u)
    if not f or f[1] != 1.0:
        raise IvError("The base unit must be g, mL or each")
    return f[0]


def product_base(p: IvProduct, qty: float, unit: str) -> float:
    """qty of unit, in the product's base units. Refused when the unit cannot be converted."""
    k = unit_key(unit)
    if not k or k == unit_key(p.count_unit):
        return qty * (p.per_count or 1)
    if k == unit_key(p.purchase_unit):
        return qty * (p.per_purchase or 1)
    f = family(unit)
    if f and f[0] == p.base_unit:
        return qty * f[1]
    raise IvError(f"{unit} cannot be converted for {p.name} (its units are {p.purchase_unit}, {p.count_unit} "
                  f"and {p.base_unit})")


def recipe_fraction(yield_qty: float, yield_unit: str, qty: float, unit: str, name: str) -> float:
    """How many batches qty of unit is, for a recipe that makes yield_qty yield_unit."""
    if not yield_qty or yield_qty <= 0:
        raise IvError(f"{name} has no yield")
    k = unit_key(unit)
    if k in ("batch", "batches"):
        return qty
    if not k or k == unit_key(yield_unit):
        return qty / yield_qty
    a, b = family(unit), family(yield_unit)
    if a and b and a[0] == b[0]:
        return qty * a[1] / (yield_qty * b[1])
    raise IvError(f"{unit} cannot be converted for {name} (it makes {yield_qty:g} {yield_unit})")


def units_for(p: IvProduct) -> list[str]:
    out = [p.count_unit, p.purchase_unit] + [u for u, f in ((u, family(u)) for u in
                                                            ("g", "kg", "lb", "oz", "mL", "L", "each", "dozen"))
                                             if f and f[0] == p.base_unit]
    return list(dict.fromkeys(u for u in out if u))


# ----------------------------------------------------------------------------- products, recipes

def products_for(db: Session, loc: Location, active_only: bool = True) -> list[IvProduct]:
    """The brand's products and the location's own."""
    q = select(IvProduct).where(IvProduct.brand_id == loc.brand_id,
                                or_(IvProduct.location_id.is_(None), IvProduct.location_id == loc.id))
    if active_only:
        q = q.where(IvProduct.active.is_(True))
    return list(db.scalars(q.order_by(IvProduct.storage, IvProduct.sort, IvProduct.name)))


def recipes_for(db: Session, loc: Location, kind: str | None = None, active_only: bool = True) -> list[IvRecipe]:
    """The brand's recipes and the location's own; a local variation replaces its parent here."""
    q = select(IvRecipe).where(IvRecipe.brand_id == loc.brand_id,
                               or_(IvRecipe.location_id.is_(None), IvRecipe.location_id == loc.id))
    if kind:
        q = q.where(IvRecipe.kind == kind)
    if active_only:
        q = q.where(IvRecipe.active.is_(True))
    rows = list(db.scalars(q.order_by(IvRecipe.kind, IvRecipe.category, IvRecipe.name)))
    replaced = {r.parent_id for r in rows if r.location_id and r.parent_id}
    return [r for r in rows if r.id not in replaced]


def local_variant(db: Session, loc: Location, recipe_id: str) -> str:
    """The recipe used at this location: its own variation of a brand recipe, if it has one."""
    v = db.scalar(select(IvRecipe.id).where(IvRecipe.parent_id == recipe_id, IvRecipe.location_id == loc.id,
                                            IvRecipe.active.is_(True)))
    return v or recipe_id


def loc_product(db: Session, location_id: str, product_id: str, make: bool = False) -> IvLocProduct | None:
    lp = db.scalar(select(IvLocProduct).where(IvLocProduct.location_id == location_id,
                                              IvLocProduct.product_id == product_id))
    if not lp and make:
        lp = IvLocProduct(location_id=location_id, product_id=product_id, critical=False, pars=[])
        db.add(lp)
        db.flush()
    return lp


def critical_ids(db: Session, loc: Location) -> set[str]:
    ids = {p.id for p in products_for(db, loc) if p.critical}
    ids |= set(db.scalars(select(IvLocProduct.product_id).where(IvLocProduct.location_id == loc.id,
                                                                IvLocProduct.critical.is_(True))))
    return ids


def snapshot(r: IvRecipe) -> dict:
    return {"name": r.name, "kind": r.kind, "category": r.category, "code": r.code, "price": r.price,
            "yield_qty": r.yield_qty, "yield_unit": r.yield_unit, "lines": list(r.lines or []),
            "certified": list(r.certified or [])}


def save_version(db: Session, r: IvRecipe, user: User, note: str = "") -> None:
    db.add(IvRecipeVersion(recipe_id=r.id, version=r.version, data=snapshot(r), effective_at=utcnow(),
                           by_name=name_of(user), note=text(note, 300)))


class Ctx:
    """Costs and recipes for one location and one period, cached. method: latest or average.
    The same inputs always give the same numbers."""

    def __init__(self, db: Session, loc: Location, method: str = "latest", start: date | None = None,
                 end: date | None = None):
        self.db, self.loc, self.method, self.start, self.end = db, loc, method, start, end
        self.products = {p.id: p for p in db.scalars(select(IvProduct).where(IvProduct.brand_id == loc.brand_id))}
        self.recipes = {r.id: r for r in db.scalars(select(IvRecipe).where(IvRecipe.brand_id == loc.brand_id))}
        self._variant = {r.parent_id: r.id for r in self.recipes.values()
                         if r.location_id == loc.id and r.parent_id and r.active}
        self._versions: dict[str, list[IvRecipeVersion]] = {}
        self._prices: dict[str, list[IvPrice]] = {}
        self._avg: dict[str, float] = {}
        self.opening: dict[str, float] = {}       # set for the average method

    # prices
    def _price_rows(self, pid: str) -> list[IvPrice]:
        if pid not in self._prices:
            self._prices[pid] = list(self.db.scalars(
                select(IvPrice).where(IvPrice.product_id == pid,
                                      or_(IvPrice.location_id.is_(None), IvPrice.location_id == self.loc.id))
                .order_by(IvPrice.day, IvPrice.id)))
        return self._prices[pid]

    def latest(self, pid: str, day: date | None = None) -> float | None:
        """Price per base unit on that day: the last price change on or before it, else the list price."""
        p = self.products.get(pid)
        if not p:
            return None
        price = None
        # a product's first price (no old price) is where it starts, whatever day it was typed
        rows = [r for r in self._price_rows(pid) if r.old is not None]
        if day and rows:
            for r in rows:
                if r.day <= day:
                    price = r.new
            if price is None:
                price = rows[0].old
        elif rows:
            price = rows[-1].new      # no day: the most recent price (this location's own included)
        if price is None:
            price = p.price
        if price is None:
            return None
        return price / (p.per_purchase or 1)

    def cost(self, pid: str, day: date | None = None) -> float | None:
        """Cost per base unit by the chosen method."""
        if self.method != "average" or not self.start or not self.end:
            return self.latest(pid, day or self.end)
        if pid not in self._avg:
            rows = self.db.execute(select(IvPurchase.qty, IvPurchase.cost).where(
                IvPurchase.location_id == self.loc.id, IvPurchase.product_id == pid,
                IvPurchase.day > self.start, IvPurchase.day <= self.end)).all()
            q = sum(r[0] or 0 for r in rows)
            c = sum(r[1] or 0 for r in rows if r[0])
            open_q = max(0.0, self.opening.get(pid, 0.0))
            open_c = self.latest(pid, self.start)
            if open_c is not None:
                q, c = q + open_q, c + open_q * open_c
            self._avg[pid] = (c / q) if q > 0 else (self.latest(pid, self.end) or 0)
        return self._avg[pid]

    # recipes
    def recipe_data(self, rid: str, day: date | None = None) -> dict | None:
        rid = self._variant.get(rid, rid)
        r = self.recipes.get(rid)
        if not r:
            return None
        if day:
            if rid not in self._versions:
                self._versions[rid] = list(self.db.scalars(select(IvRecipeVersion).where(
                    IvRecipeVersion.recipe_id == rid).order_by(IvRecipeVersion.effective_at, IvRecipeVersion.id)))
            found = None
            end = datetime.combine(day, datetime.max.time())
            for v in self._versions[rid]:
                if v.effective_at <= end:
                    found = v.data
            if found:
                return found
        return snapshot(r)

    def explode(self, rid: str, batches: float, day: date | None = None, _seen: tuple = ()) -> dict[str, float]:
        """The raw products (base units) in this many batches of a recipe."""
        if rid in _seen:
            raise IvError("A recipe cannot contain itself")
        d = self.recipe_data(rid, day)
        out: dict[str, float] = {}
        if not d:
            return out
        for ln in d.get("lines") or []:
            qty = float(ln.get("qty") or 0) * batches
            trim = float(ln.get("trim") or 0)
            if 0 < trim < 100:
                qty = qty / (1 - trim / 100)
            if ln.get("kind") == "recipe":
                sub = self.recipe_data(ln["id"], day)
                if not sub:
                    continue
                f = recipe_fraction(sub["yield_qty"], sub["yield_unit"], qty, ln.get("unit", ""), sub["name"])
                for pid, q in self.explode(ln["id"], f, day, _seen + (rid,)).items():
                    out[pid] = out.get(pid, 0) + q
            else:
                p = self.products.get(ln.get("id"))
                if p:
                    out[p.id] = out.get(p.id, 0) + product_base(p, qty, ln.get("unit", ""))
        return out

    def explode_qty(self, rid: str, qty: float, unit: str = "", day: date | None = None) -> dict[str, float]:
        d = self.recipe_data(rid, day)
        if not d:
            return {}
        return self.explode(rid, recipe_fraction(d["yield_qty"], d["yield_unit"], qty, unit or d["yield_unit"],
                                                 d["name"]), day)

    def value(self, products: dict[str, float], day: date | None = None) -> float:
        return sum(q * (self.cost(pid, day) or 0) for pid, q in products.items())

    def recipe_cost(self, rid: str, day: date | None = None) -> tuple[float, list[str]]:
        """Cost of one batch (a menu recipe: one portion as written) and the products with no price."""
        parts = self.explode(rid, 1, day)
        missing = [self.products[p].name for p in parts if self.cost(p, day) is None and p in self.products]
        return self.value(parts, day), missing


def check_recipe(db: Session, loc: Location | None, brand_id: str, r: IvRecipe) -> list[str]:
    """Refuse a recipe that cannot be costed: unknown items, units that cannot be converted, a
    recipe inside itself, or a product without the certificate the recipe needs."""
    probe_loc = loc or Location(id="-", brand_id=brand_id, name="")
    ctx = Ctx(db, probe_loc)
    ctx.recipes[r.id] = r
    for ln in r.lines or []:
        if ln.get("kind") == "recipe":
            if ln.get("id") not in ctx.recipes:
                raise IvError("A recipe line names a recipe that was not found")
            if ctx.recipes[ln["id"]].kind != "prep":
                raise IvError("Only a prep recipe can be used inside another recipe")
        elif ln.get("id") not in ctx.products:
            raise IvError("A recipe line names a product that was not found")
    parts = ctx.explode(r.id, 1)
    warnings = []
    for c in r.certified or []:
        bad = [ctx.products[p].name for p in parts if p in ctx.products and not certified(db, ctx.products[p], c)]
        if bad:
            raise IvError(f"This recipe is marked {CERT_TYPES.get(c, c)}, but these products have no valid "
                          f"{CERT_TYPES.get(c, c)} certificate: {', '.join(sorted(bad)[:8])}")
    return warnings


def certified(db: Session, p: IvProduct, ctype: str, day: date | None = None) -> bool:
    day = day or date.today()
    owners = [("product", p.id)] + ([("vendor", p.vendor_id)] if p.vendor_id else [])
    for ot, oid in owners:
        for c in db.scalars(select(IvCert).where(IvCert.owner_type == ot, IvCert.owner_id == oid,
                                                 IvCert.type == ctype, IvCert.active.is_(True))):
            if not c.expires or c.expires >= day:
                return True
    return False


# ----------------------------------------------------------------------------- sales

def sale_key(code: str, name: str) -> str:
    c = re.sub(r"\s+", " ", (code or "").strip().lower())
    return f"code:{c}" if c else "name:" + re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def item_map(db: Session, brand_id: str) -> dict[str, IvItemMap]:
    return {m.key: m for m in db.scalars(select(IvItemMap).where(IvItemMap.brand_id == brand_id))}


def split_modifiers(s: str) -> list[tuple[str, float]]:
    """"Extra cheese x2; Bacon" -> [("Extra cheese", 2), ("Bacon", 1)]."""
    out = []
    for part in re.split(r"[;,|]", s or ""):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(.*?)\s*[x×]\s*(\d+(?:\.\d+)?)$", part, re.I)
        out.append((m.group(1).strip(), float(m.group(2))) if m else (part, 1.0))
    return out


def sales_total(db: Session, location_id: str, start: date, end: date) -> tuple[float, bool]:
    """Net sales from start (exclusive) to end, and whether every day has an item breakdown."""
    by_day: dict[date, dict] = {}
    for s in db.scalars(select(IvSale).where(IvSale.location_id == location_id, IvSale.day > start,
                                             IvSale.day <= end)):
        d = by_day.setdefault(s.day, {"item": 0.0, "total": 0.0, "has_item": False})
        if s.kind == "item":
            d["item"] += s.net
            d["has_item"] = True
        else:
            d["total"] += s.net
    total = sum(d["item"] if d["has_item"] else d["total"] for d in by_day.values())
    full = bool(by_day) and all(d["has_item"] for d in by_day.values())
    return r2(total), full


# ----------------------------------------------------------------------------- Cash Out links

def cash_out_rows(db: Session, location_id: str, kinds: tuple, start: date | None = None,
                  end: date | None = None) -> list[Record]:
    q = select(Record).where(Record.module == "cash_out", Record.kind.in_(kinds), Record.location_id == location_id,
                             Record.deleted.is_(False))
    if start:
        q = q.where(Record.day > start.isoformat())
    if end:
        q = q.where(Record.day <= end.isoformat())
    return list(db.scalars(q.order_by(Record.day)))


def links(db: Session, ids: list[str]) -> dict[str, IvLink]:
    if not ids:
        return {}
    return {x.record_id: x for x in db.scalars(select(IvLink).where(IvLink.record_id.in_(ids)))}


def auto_link(db: Session, loc: Location) -> list[IvLink]:
    """Wastage and staff meals typed in Cash Out whose item is exactly a product or a prep item's
    name are linked by themselves (the manager can change it). Returns the new links."""
    names = {p.name.lower(): ("product", p) for p in products_for(db, loc)}
    for r in recipes_for(db, loc):
        names.setdefault(r.name.lower(), ("recipe", r))
    since = business_day(loc) - timedelta(days=14)
    rows = cash_out_rows(db, loc.id, ("wastage",), since)
    have = links(db, [r.id for r in rows])
    made = []
    for r in rows:
        if r.id in have:
            continue
        hit = names.get(str(r.data.get("item") or "").strip().lower())
        if not hit:
            continue
        kind, obj = hit
        unit = str(r.data.get("unit") or "")
        try:
            if kind == "product":
                product_base(obj, 1, unit)
            else:
                recipe_fraction(obj.yield_qty, obj.yield_unit, 1, unit, obj.name)
        except IvError:
            continue
        ln = IvLink(record_id=r.id, kind="waste", location_id=loc.id, category=getattr(obj, "category", ""),
                    item_kind=kind, item_id=obj.id, qty=float(r.data.get("qty") or 0), unit=unit, auto=True,
                    by_name="Matched by name", at=utcnow())
        db.add(ln)
        made.append(ln)
    db.flush()
    return made


def waste_entries(db: Session, ctx: Ctx, start: date, end: date) -> list[dict]:
    """Cash Out wastage and staff meals (SOP 7.1, decision 12) in the period, valued at current cost
    when linked to a product or prep item, else at the cost typed in Cash Out."""
    rows = cash_out_rows(db, ctx.loc.id, ("wastage", "staff_meal"), start, end)
    lk = links(db, [r.id for r in rows])
    out = []
    for r in rows:
        d = r.data or {}
        day = date.fromisoformat(r.day)
        ln = lk.get(r.id)
        parts: dict[str, float] = {}
        if ln and ln.item_id and ln.qty:
            try:
                if ln.item_kind == "product" and ln.item_id in ctx.products:
                    parts = {ln.item_id: product_base(ctx.products[ln.item_id], ln.qty, ln.unit)}
                elif ln.item_kind == "recipe":
                    parts = ctx.explode_qty(ln.item_id, ln.qty, ln.unit, day)
            except IvError:
                parts = {}
        value = ctx.value(parts, day) if parts else float(d.get("cost") or 0)
        out.append({"id": r.id, "day": r.day, "kind": r.kind, "item": d.get("item") or d.get("items") or "",
                    "qty": d.get("qty"), "unit": d.get("unit", ""),
                    "reason": "staff_meal" if r.kind == "staff_meal" else d.get("reason", "other"),
                    "by": r.created_by_name, "value": r2(value), "parts": parts, "linked": bool(parts),
                    "item_id": ln.item_id if ln else None, "item_kind": ln.item_kind if ln else ""})
    return out


def local_purchases(db: Session, loc: Location, start: date | None = None, end: date | None = None) -> list[dict]:
    rows = cash_out_rows(db, loc.id, ("purchase",), start, end)
    lk = links(db, [r.id for r in rows])
    out = []
    for r in rows:
        d = r.data or {}
        ln = lk.get(r.id)
        out.append({"id": r.id, "day": r.day, "vendor": d.get("vendor", ""), "description": d.get("description", ""),
                    "amount": r2(d.get("amount")), "payment": d.get("payment", ""), "by": r.created_by_name,
                    "has_photo": bool(d.get("photo_id")), "no_receipt": bool(d.get("no_receipt")),
                    "assigned": bool(ln and ln.category), "category": ln.category if ln else "",
                    "item_id": ln.item_id if ln else None, "qty": ln.qty if ln else None,
                    "unit": ln.unit if ln else "", "assigned_by": ln.by_name if ln else ""})
    return out


def assign_local(db: Session, loc: Location, record: Record, category: str, product: IvProduct | None,
                 qty: float | None, unit: str, user: User) -> None:
    """A Cash Out local purchase assigned to a category (and a product and quantity where possible)."""
    if not category:
        raise IvError("Choose the purchase category")
    base = None
    if product:
        if not qty or qty <= 0:
            raise IvError("Enter the quantity bought")
        base = product_base(product, qty, unit)
    ln = db.get(IvLink, record.id) or IvLink(record_id=record.id, kind="purchase", location_id=loc.id)
    ln.category, ln.item_kind, ln.item_id = category, "product" if product else "", product.id if product else None
    ln.qty, ln.unit, ln.auto, ln.by_name, ln.at = qty if product else None, unit if product else "", False, \
        name_of(user), utcnow()
    db.merge(ln)
    for old in db.scalars(select(IvPurchase).where(IvPurchase.ref_id == record.id, IvPurchase.source == "local")):
        db.delete(old)
    db.add(IvPurchase(location_id=loc.id, day=date.fromisoformat(record.day), category=category,
                      product_id=product.id if product else None, qty=base,
                      cost=r2(record.data.get("amount")), source="local", ref_id=record.id, by_name=name_of(user),
                      at=utcnow()))


# ----------------------------------------------------------------------------- counts

def count_lines(db: Session, c: IvCount) -> list[IvCountLine]:
    return list(db.scalars(select(IvCountLine).where(IvCountLine.count_id == c.id)))


def previous_count(db: Session, c: IvCount) -> IvCount | None:
    """The last count submitted before this one (approved ones first: SOP 3 opening inventory)."""
    q = select(IvCount).where(IvCount.location_id == c.location_id, IvCount.id != c.id,
                              IvCount.status.in_(("submitted", "approved")),
                              or_(IvCount.day < c.day, (IvCount.day == c.day) & (IvCount.created_at < c.created_at)))
    return db.scalar(q.order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(1))


def stock_of(ctx: Ctx, db: Session, c: IvCount) -> dict[str, float]:
    """The count in base units of raw products (prep items counted are turned into ingredients)."""
    out: dict[str, float] = {}
    for ln in count_lines(db, c):
        if ln.qty is None:
            continue
        if ln.item_kind == "product":
            p = ctx.products.get(ln.item_id)
            if p:
                out[p.id] = out.get(p.id, 0) + ln.qty * (p.per_count or 1)
        else:
            try:
                for pid, q in ctx.explode_qty(ln.item_id, ln.qty, "", c.day).items():
                    out[pid] = out.get(pid, 0) + q
            except IvError:
                continue
    return out


def count_value(ctx: Ctx, db: Session, c: IvCount) -> float:
    return r2(ctx.value(stock_of(ctx, db, c), c.day))


def required_items(db: Session, loc: Location, kind: str) -> list[IvProduct]:
    """Weekly: critical and high-cost items (SOP decision 6); monthly and quarterly: everything."""
    items = products_for(db, loc)
    if kind == "weekly":
        crit = critical_ids(db, loc)
        items = [p for p in items if p.id in crit or p.high_cost]
    return items


def sheet_items(db: Session, loc: Location, c: IvCount) -> list[dict]:
    """The lines to show on the count sheet, by storage area in shelf order."""
    crit = critical_ids(db, loc)
    req = {p.id for p in required_items(db, loc, c.kind)}
    items = [{"kind": "product", "id": p.id, "name": p.name, "storage": p.storage or "Other", "unit": p.count_unit,
              "category": p.category, "critical": p.id in crit, "required": p.id in req, "sort": p.sort,
              "no_price": p.price is None}
             for p in products_for(db, loc) if c.kind != "weekly" or p.id in req]
    if c.kind != "weekly":
        items += [{"kind": "recipe", "id": r.id, "name": r.name, "storage": "Prep", "unit": r.yield_unit,
                   "category": r.category, "critical": False, "required": False, "sort": 0, "no_price": False}
                  for r in recipes_for(db, loc, "prep")]
    return items


def movements(db: Session, ctx: Ctx, start: date, end: date) -> dict:
    """Purchases, transfers, theoretical use and waste per product (base units) and their cost."""
    loc = ctx.loc
    purch: dict[str, float] = {}
    purch_cost: dict[str, float] = {}
    other_cost: dict[str, float] = {}
    for p in db.scalars(select(IvPurchase).where(IvPurchase.location_id == loc.id, IvPurchase.day > start,
                                                 IvPurchase.day <= end)):
        if p.product_id and p.qty:
            purch[p.product_id] = purch.get(p.product_id, 0) + p.qty
            purch_cost[p.product_id] = purch_cost.get(p.product_id, 0) + p.cost
        else:
            other_cost[p.category or "Other"] = other_cost.get(p.category or "Other", 0) + p.cost
    unassigned = [x for x in local_purchases(db, loc, start, end) if not x["assigned"]]
    if unassigned:
        other_cost["Unassigned local purchases"] = sum(x["amount"] for x in unassigned)
    t_in: dict[str, float] = {}
    t_out: dict[str, float] = {}
    v_in = v_out = 0.0
    in_transit = 0.0
    for t in db.scalars(select(IvTransfer).where(or_(IvTransfer.to_id == loc.id, IvTransfer.from_id == loc.id))):
        for ln in t.lines or []:
            p = ctx.products.get(ln.get("product_id"))
            if not p:
                continue
            if t.from_id == loc.id and start < t.day <= end:
                q = float(ln.get("qty") or 0)
                t_out[p.id] = t_out.get(p.id, 0) + q * (p.per_count or 1)
                v_out += q * float(ln.get("unit_cost") or 0)
            if t.to_id == loc.id:
                if t.status == "received" and t.received_day and start < t.received_day <= end:
                    q = float(ln.get("received") if ln.get("received") is not None else ln.get("qty") or 0)
                    t_in[p.id] = t_in.get(p.id, 0) + q * (p.per_count or 1)
                    v_in += q * float(ln.get("unit_cost") or 0)
                elif t.status == "in_transit" and t.day <= end:
                    in_transit += float(ln.get("qty") or 0) * float(ln.get("unit_cost") or 0)
    # theoretical use from sales by menu item
    theo: dict[str, float] = {}
    theo_cost = 0.0
    sold: dict[str, dict] = {}
    unmapped: dict[str, dict] = {}
    maps = item_map(db, loc.brand_id)
    for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.kind == "item",
                                             IvSale.day > start, IvSale.day <= end)):
        for key, label, qty, is_mod in [(sale_key(s.code, s.name), s.name or s.code, s.qty, False)] + \
                [(sale_key("", m), m, n * s.qty, True) for m, n in split_modifiers(s.modifiers)]:
            m = maps.get(key)
            if m and m.ignore:
                continue
            if not m or not m.recipe_id or m.recipe_id not in ctx.recipes:
                u = unmapped.setdefault(key, {"key": key, "name": label, "qty": 0.0, "net": 0.0, "modifier": is_mod})
                u["qty"] += qty
                u["net"] += 0 if is_mod else s.net
                continue
            try:
                parts = ctx.explode(m.recipe_id, qty, s.day)
            except IvError:
                parts = {}
            c = ctx.value(parts, s.day)
            theo_cost += c
            for pid, q in parts.items():
                theo[pid] = theo.get(pid, 0) + q
            row = sold.setdefault(m.recipe_id, {"recipe_id": m.recipe_id, "qty": 0.0, "net": 0.0, "cost": 0.0})
            row["qty"] += qty
            row["net"] += 0 if is_mod else s.net
            row["cost"] += c
    waste = waste_entries(db, ctx, start, end)
    w: dict[str, float] = {}
    for e in waste:
        for pid, q in e["parts"].items():
            w[pid] = w.get(pid, 0) + q
    extras: dict[str, float] = {}
    for ev in db.scalars(select(IvEvent).where(IvEvent.location_id == loc.id, IvEvent.kind == "extra",
                                               IvEvent.day > start, IvEvent.day <= end)):
        p = ctx.products.get(ev.item_id)
        if p:
            try:
                extras[p.id] = extras.get(p.id, 0) + product_base(p, ev.qty, ev.unit)
            except IvError:
                pass
    return {"purch": purch, "purch_cost": purch_cost, "other_cost": other_cost, "t_in": t_in, "t_out": t_out,
            "v_in": v_in, "v_out": v_out, "in_transit": in_transit, "theo": theo, "theo_cost": theo_cost,
            "sold": sold, "unmapped": list(unmapped.values()), "waste": waste, "waste_use": w, "extras": extras}


def expected_stock(db: Session, loc: Location, c: IvCount) -> dict[str, float] | None:
    """Per product (base units): last count + purchases + transfers in - out - theoretical use - waste."""
    prev = previous_count(db, c)
    if not prev:
        return None
    ctx = Ctx(db, loc, "latest", prev.day, c.day)
    opening = stock_of(ctx, db, prev)
    mv = movements(db, ctx, prev.day, c.day)
    out = {}
    for pid in set(opening) | set(mv["purch"]) | set(mv["t_in"]) | set(mv["t_out"]) | set(mv["theo"]):
        out[pid] = (opening.get(pid, 0) + mv["purch"].get(pid, 0) + mv["t_in"].get(pid, 0) - mv["t_out"].get(pid, 0)
                    - mv["theo"].get(pid, 0) - mv["waste_use"].get(pid, 0) - mv["extras"].get(pid, 0))
    return out


def check_count(db: Session, loc: Location, c: IvCount) -> dict:
    """The checks before submitting (SOP 8.4): blocking problems and warnings."""
    st = settings(db, loc)
    lines = {(ln.item_kind, ln.item_id): ln for ln in count_lines(db, c)}
    crit = critical_ids(db, loc)
    blocks, warns = [], []
    for p in required_items(db, loc, c.kind):
        ln = lines.get(("product", p.id))
        if p.id in crit and (not ln or ln.qty is None):
            blocks.append(f"Critical item not counted: {p.name}")
        elif not ln or ln.qty is None:
            blocks.append(f"No quantity: {p.name}")
        if ln and ln.qty is not None and p.price is None:
            blocks.append(f"No price: {p.name} (add it in Products)")
        if not p.count_unit:
            blocks.append(f"No count unit: {p.name}")
    if c.kind == "quarterly" and not c.second_counter:
        blocks.append("A quarterly count is done by two people: enter the second counter's name")
    exp = expected_stock(db, loc, c)
    prev = previous_count(db, c)
    ctx = Ctx(db, loc)
    far = []
    if exp is not None:
        stock = stock_of(ctx, db, c)
        for pid, e in exp.items():
            p = ctx.products.get(pid)
            if not p or ("product", pid) not in lines or lines[("product", pid)].qty is None:
                continue
            got = stock.get(pid, 0)
            limit = (st["critical_pct"] if pid in crit else st["count_pct"]) / 100
            gap = got - e
            if abs(gap) > max(abs(e) * limit, 1e-6) and abs(gap) / (p.per_count or 1) >= 0.01:
                far.append({"product_id": pid, "name": p.name, "counted": r2(got / (p.per_count or 1)),
                            "expected": r2(e / (p.per_count or 1)), "unit": p.count_unit,
                            "value": r2(gap * (ctx.cost(pid) or 0)), "critical": pid in crit})
        for f in sorted(far, key=lambda x: -abs(x["value"]))[:30]:
            warns.append(f"Far from expected: {f['name']} counted {f['counted']:g} {f['unit']}, expected "
                         f"{f['expected']:g} (confirm or recount)")
    if prev:
        before = {(ln.item_kind, ln.item_id) for ln in count_lines(db, prev) if ln.qty is not None}
        for p in products_for(db, loc):
            if ("product", p.id) in lines and lines[("product", p.id)].qty is not None \
                    and ("product", p.id) not in before and c.kind != "weekly":
                warns.append(f"Not counted since the last count: {p.name}")
    return {"blocks": blocks, "warnings": warns, "far": far}


RESULT_KEYS = ("sales", "opening", "purchases", "transfers_in", "transfers_out", "closing", "actual", "actual_pct",
               "theoretical", "theoretical_pct", "variance", "variance_pts", "waste", "extras", "unexplained",
               "target", "status", "method", "start", "end", "days")


def count_result(db: Session, loc: Location, c: IvCount) -> tuple[dict, dict | None]:
    """The count's value and, with an earlier count, the period's food cost."""
    result = {"value": count_value(Ctx(db, loc, "latest"), db, c)}
    prev = previous_count(db, c)
    fc = None
    if prev:
        fc = food_cost(db, loc, prev, c)
        result.update({k: fc[k] for k in RESULT_KEYS})
        result["usage"] = {r["product_id"]: r["actual_base"] for r in fc["products"]}
    return result, fc


def submit_count(db: Session, loc: Location, c: IvCount, user: User, reason: str) -> dict:
    if c.status != "draft":
        raise IvError("This count is already submitted")
    auto_link(db, loc)     # Cash Out wastage matched to products by name, before the food cost
    chk = check_count(db, loc, c)
    if chk["blocks"]:
        raise IvError("Fix these first: " + "; ".join(chk["blocks"][:6]))
    if chk["warnings"] and len(text(reason, 500)) < 3:
        raise IvError("There are warnings: type a short reason to submit anyway")
    c.status, c.submitted_by_name, c.submitted_at = "submitted", name_of(user), utcnow()
    c.warnings, c.reason = chk["warnings"], text(reason, 500)
    result, fc = count_result(db, loc, c)
    if fc or chk["far"]:
        count_alerts(db, loc, c, chk["far"], fc)
    c.result = result
    return result


# ----------------------------------------------------------------------------- food cost

def target_for(db: Session, loc: Location) -> dict | None:
    """The location's target, else the brand's (IvTarget), else the brand setting."""
    q = select(IvTarget).where(IvTarget.brand_id == loc.brand_id, IvTarget.category == "",
                               IvTarget.recipe_id.is_(None))
    t = db.scalar(q.where(IvTarget.location_id == loc.id)) or db.scalar(q.where(IvTarget.location_id.is_(None)))
    if t:
        return {"pct": t.pct, "warn": t.warn, "urgent": t.urgent}
    st = brand_settings(db, loc.brand_id)
    return {"pct": st["target"], "warn": st["warn"], "urgent": st["urgent"]} if st.get("target") is not None else None


def category_targets(db: Session, loc: Location) -> dict[str, dict]:
    out = {}
    for t in db.scalars(select(IvTarget).where(IvTarget.brand_id == loc.brand_id, IvTarget.category != "",
                                               or_(IvTarget.location_id.is_(None), IvTarget.location_id == loc.id))
                        .order_by(IvTarget.location_id.is_(None).desc())):
        out[t.category] = {"pct": t.pct, "warn": t.warn, "urgent": t.urgent}
    return out


def status_of(pct: float | None, target: dict | None) -> str:
    if pct is None or not target or target.get("pct") is None:
        return ""
    over = pct - target["pct"]
    return "over" if over > target["urgent"] else "warning" if over > target["warn"] else "on_target"


def food_cost(db: Session, loc: Location, open_c: IvCount, close_c: IvCount) -> dict:
    """Actual vs theoretical food cost between two counts (SOP 3 and 9.2). Repeatable."""
    st = settings(db, loc)
    method = st["costing"] if st["costing"] in ("latest", "average") else "latest"
    start, end = open_c.day, close_c.day
    ctx = Ctx(db, loc, method, start, end)
    opening = stock_of(Ctx(db, loc), db, open_c)
    ctx.opening = opening
    closing = stock_of(ctx, db, close_c)
    mv = movements(db, ctx, start, end)
    open_v = ctx.value(opening, start) if method == "latest" else ctx.value(opening)
    close_v = ctx.value(closing, end)
    purchases = sum(mv["purch_cost"].values()) + sum(mv["other_cost"].values())
    actual = open_v + purchases + mv["v_in"] - mv["v_out"] - close_v
    sales, full = sales_total(db, loc.id, start, end)
    theo = mv["theo_cost"] if mv["sold"] else None
    if not full and mv["sold"]:
        theo = mv["theo_cost"]   # only the days with an item breakdown are explained
    waste_v = sum(e["value"] for e in mv["waste"])
    extras_v = ctx.value(mv["extras"], end)
    pct = lambda x: r2(x / sales * 100) if sales and x is not None else None  # noqa: E731
    variance = r2(actual - theo) if theo is not None else None
    tgt = target_for(db, loc)
    actual_pct = pct(actual)
    rows = []
    crit = critical_ids(db, loc)
    for pid in set(opening) | set(closing) | set(mv["purch"]) | set(mv["t_in"]) | set(mv["t_out"]) | set(mv["theo"]):
        p = ctx.products.get(pid)
        if not p:
            continue
        cu = p.per_count or 1
        actual_use = (opening.get(pid, 0) + mv["purch"].get(pid, 0) + mv["t_in"].get(pid, 0) - mv["t_out"].get(pid, 0)
                      - closing.get(pid, 0))
        theo_use = mv["theo"].get(pid, 0)
        w = mv["waste_use"].get(pid, 0)
        ex = mv["extras"].get(pid, 0)
        cost = ctx.cost(pid, end) or 0
        rows.append({"product_id": pid, "name": p.name, "category": p.category, "unit": p.count_unit,
                     "critical": pid in crit,
                     "opening": r2(opening.get(pid, 0) / cu), "purchases": r2(mv["purch"].get(pid, 0) / cu),
                     "transfers": r2((mv["t_in"].get(pid, 0) - mv["t_out"].get(pid, 0)) / cu),
                     "closing": r2(closing.get(pid, 0) / cu), "actual_use": r2(actual_use / cu),
                     "theoretical_use": r2(theo_use / cu), "waste": r2(w / cu), "extras": r2(ex / cu),
                     "variance_units": r2((actual_use - theo_use) / cu),
                     "variance_value": r2((actual_use - theo_use) * cost),
                     "unexplained_value": r2((actual_use - theo_use - w - ex) * cost),
                     "actual_value": r2(actual_use * cost), "actual_base": actual_use, "theo_base": theo_use,
                     "waste_base": w, "extras_base": ex, "cost_base": cost})
    rows.sort(key=lambda r: -abs(r["variance_value"]))
    cats: dict[str, dict] = {}
    ct = category_targets(db, loc)
    for r in rows:
        c = cats.setdefault(r["category"] or "Other", {"category": r["category"] or "Other", "actual": 0.0,
                                                        "theoretical": 0.0})
        c["actual"] += r["actual_value"]
        c["theoretical"] += r["theo_base"] * r["cost_base"]
    for name, v in mv["other_cost"].items():
        c = cats.setdefault(name, {"category": name, "actual": 0.0, "theoretical": 0.0})
        c["actual"] += v
    for c in cats.values():
        c["actual"], c["theoretical"] = r2(c["actual"]), r2(c["theoretical"])
        c["actual_pct"] = pct(c["actual"])
        c["target"] = ct.get(c["category"], {}).get("pct")
        c["status"] = status_of(c["actual_pct"], ct.get(c["category"]))
    recipes = ctx.recipes
    items = sorted(({"recipe_id": k, "name": recipes[k].name if k in recipes else "", **{x: r2(y) for x, y in v.items()
                                                                                         if x != "recipe_id"}}
                    for k, v in mv["sold"].items()), key=lambda x: -x["cost"])
    for it in items:
        it["cost_pct"] = r2(it["cost"] / it["net"] * 100) if it["net"] else None
    return {
        "location_id": loc.id, "location": loc.name, "start": start.isoformat(), "end": end.isoformat(),
        "days": (end - start).days, "method": method, "open_count": open_c.id, "close_count": close_c.id,
        "sales": sales, "sales_breakdown": full, "opening": r2(open_v), "closing": r2(close_v),
        "purchases": r2(purchases), "transfers_in": r2(mv["v_in"]), "transfers_out": r2(mv["v_out"]),
        "in_transit": r2(mv["in_transit"]), "other_purchases": {k: r2(v) for k, v in mv["other_cost"].items()},
        "actual": r2(actual), "actual_pct": actual_pct,
        "theoretical": r2(theo) if theo is not None else None, "theoretical_pct": pct(theo),
        "variance": variance, "variance_pts": r2(actual_pct - pct(theo)) if theo is not None and sales else None,
        "waste": r2(waste_v), "extras": r2(extras_v),
        "unexplained": r2(variance - waste_v - extras_v) if variance is not None else None,
        "target": tgt["pct"] if tgt else None, "status": status_of(actual_pct, tgt),
        "unmapped": mv["unmapped"], "products": rows, "categories": sorted(cats.values(), key=lambda c: -c["actual"]),
        "items": items, "waste_entries": [{k: v for k, v in e.items() if k != "parts"} for e in mv["waste"]],
    }


def periods(db: Session, loc: Location, start: date | None = None, end: date | None = None) -> list[tuple]:
    """Pairs of consecutive submitted counts whose closing day is in the range."""
    counts = list(db.scalars(select(IvCount).where(IvCount.location_id == loc.id,
                                                   IvCount.status.in_(("submitted", "approved")))
                             .order_by(IvCount.day, IvCount.created_at)))
    out = []
    for a, b in zip(counts, counts[1:]):
        if (not start or b.day >= start) and (not end or b.day <= end):
            out.append((a, b))
    return out


# ----------------------------------------------------------------------------- prep (Prep Count Sheet)

def prep_recipe_for(db: Session, loc: Location, item: PcItem) -> IvRecipe | None:
    r = db.scalar(select(IvRecipe).where(IvRecipe.pc_item_id == item.id, IvRecipe.active.is_(True)))
    if r:
        return r
    for r in recipes_for(db, loc, "prep"):
        if r.name.strip().lower() == item.name.strip().lower():
            return r
    return None


def prep_report(db: Session, loc: Location, start: date, end: date) -> list[dict]:
    """Prepared (Made), used, left over, wasted, theoretical use, over- and under-prepared per prep
    item (SOP 4.5 and 9.4), from the Prep Count Sheet between start (exclusive) and end."""
    ctx = Ctx(db, loc)
    mv_theo: dict[str, float] = {}
    maps = item_map(db, loc.brand_id)
    for s in db.scalars(select(IvSale).where(IvSale.location_id == loc.id, IvSale.kind == "item",
                                             IvSale.day > start, IvSale.day <= end)):
        m = maps.get(sale_key(s.code, s.name))
        if not m or not m.recipe_id:
            continue
        d = ctx.recipe_data(m.recipe_id, s.day) or {}
        for ln in d.get("lines") or []:
            if ln.get("kind") != "recipe":
                continue
            sub = ctx.recipe_data(ln["id"], s.day)
            if not sub:
                continue
            try:   # in the prep item's yield unit
                f = recipe_fraction(sub["yield_qty"], sub["yield_unit"], float(ln.get("qty") or 0) * s.qty,
                                    ln.get("unit", ""), sub["name"])
            except IvError:
                continue
            mv_theo[ln["id"]] = mv_theo.get(ln["id"], 0) + f * sub["yield_qty"]
    st = settings(db, loc)
    out = []
    for item in db.scalars(select(PcItem).where(PcItem.location_id == loc.id, PcItem.kind == "prep")
                           .order_by(PcItem.category, PcItem.name)):
        lines = list(db.scalars(select(PcLine).where(PcLine.item_id == item.id, PcLine.day > start,
                                                     PcLine.day <= end).order_by(PcLine.day)))
        if not lines:
            continue
        made = sum(ln.prepped_qty or 0 for ln in lines)
        opening = next((ln.on_hand for ln in lines if ln.on_hand is not None), 0) or 0
        closing = next((ln.close_count for ln in reversed(lines) if ln.close_count is not None), None)
        if closing is None:
            closing = lines[-1].on_hand or 0
        wasted = sum(w.qty for w in db.scalars(select(PcWaste).where(PcWaste.item_id == item.id, PcWaste.day > start,
                                                                     PcWaste.day <= end)))
        used = max(0.0, opening + made - closing - wasted)
        r = prep_recipe_for(db, loc, item)
        theo = mv_theo.get(r.id, 0.0) if r else None
        ran_out = sum(1 for ln in lines if ln.close_count is not None and ln.close_count <= 0)
        left_days = sum(1 for ln in lines if (ln.prepped_qty or 0) > 0 and (ln.close_count or 0) > 0)
        suggestion = ""
        if len(lines) >= st["over_prep_days"] and left_days >= max(2, len(lines) * 0.6):
            suggestion = "lower"
        elif ran_out >= max(2, len(lines) * 0.3):
            suggestion = "higher"
        out.append({"item_id": item.id, "name": item.name, "category": item.category, "unit": item.unit,
                    "recipe_id": r.id if r else None, "recipe": r.name if r else "", "days": len(lines),
                    "prepared": r2(made), "used": r2(used), "left_over": r2(closing), "wasted": r2(wasted),
                    "theoretical_use": r2(theo) if theo is not None else None,
                    "over_prepared": r2(max(0.0, made - used)), "ran_out_days": ran_out, "left_over_days": left_days,
                    "par_suggestion": suggestion})
    return out


# ----------------------------------------------------------------------------- invoices

def price_limit_hit(st: dict, p: IvProduct, old: float, new: float) -> bool:
    diff = abs(new - old)
    if diff < 0.005:
        return False
    a = p.alert_abs if p.alert_abs is not None else st["price_abs"]
    b = p.alert_pct if p.alert_pct is not None else st["price_pct"]
    pct = diff / old * 100 if old else 100
    return diff >= (a or 0) and pct >= (b or 0)


def monthly_use(db: Session, loc: Location, p: IvProduct) -> float:
    """Purchase units bought in an average 30 days (the last 90 days)."""
    since = business_day(loc) - timedelta(days=90)
    q = sum(x or 0 for x in db.scalars(select(IvPurchase.qty).where(IvPurchase.location_id == loc.id,
                                                                    IvPurchase.product_id == p.id,
                                                                    IvPurchase.day > since)))
    return q / (p.per_purchase or 1) / 3


def set_price(db: Session, p: IvProduct, new: float, source: str, user: User, loc: Location | None = None,
              day: date | None = None, ref: str = "", old: float | None = None) -> None:
    """A new price per purchase unit. From a location's invoice, a brand-wide product gets a price
    for that location only (its own contract pricing); the brand's list price stays."""
    local_only = bool(loc) and p.location_id is None
    old = old if old is not None else p.price
    if old is not None and abs(old - new) < 0.0005:
        return
    db.add(IvPrice(product_id=p.id, location_id=loc.id if loc and (local_only or p.location_id) else None,
                   vendor_id=p.vendor_id, old=old, new=new, pct=r2((new - old) / old * 100) if old else None,
                   source=source, ref=text(ref, 80), day=day or date.today(), by_name=name_of(user), at=utcnow()))
    if not local_only:
        p.price, p.price_day, p.price_source = new, day or date.today(), source
    p.updated_at = utcnow()


def post_invoice(db: Session, loc: Location, inv: IvInvoice, user: User) -> dict:
    """The manager confirms the delivery: only then is the invoice posted to Purchases, at the
    received quantities (SOP 6.4). Price, contract and substitute checks (SOP 6.5)."""
    if inv.status == "posted":
        raise IvError("This invoice is already posted")
    st = settings(db, loc)
    ctx = Ctx(db, loc)
    lines = [dict(x) for x in inv.lines or []]
    if not lines:
        raise IvError("Add the invoice lines first")
    credit, alerts_made = [], []
    for ln in lines:
        chk = ln.get("check") or ""
        if chk not in CHECKS:
            raise IvError(f"Check every line: {ln.get('name') or ln.get('code')} has no delivery check")
        if ln.get("substitute") and ln.get("sub_state") not in ("accepted", "rejected"):
            raise IvError(f"Accept or reject the substitute: {ln.get('name')}")
        if not ln.get("product_id") and not ln.get("category") and ln.get("sub_state") != "rejected":
            raise IvError(f"Match {ln.get('name') or ln.get('code')} to a product, or give it a purchase category")
    for ln in lines:
        p = ctx.products.get(ln.get("product_id") or "")
        qty = float(ln.get("qty") or 0)
        price = float(ln.get("unit_price") or 0)
        chk = ln["check"]
        got = qty if chk == "received" else float(ln.get("received") or 0)
        if chk == "damaged":
            got = float(ln.get("received") or 0)
        if ln.get("sub_state") == "rejected":
            got = 0.0
        ln["posted_qty"] = got
        if got < qty or chk in ("wrong", "damaged") or ln.get("sub_state") == "rejected":
            credit.append({"name": ln.get("name") or (p.name if p else ""), "code": ln.get("code", ""),
                           "invoiced": qty, "received": got, "problem": CHECKS.get(chk, chk),
                           "note": ln.get("note", ""), "amount": r2(max(0.0, qty - got) * price)})
        if got <= 0:
            continue
        if p:
            db.add(IvPurchase(location_id=loc.id, day=inv.day, category=p.category, product_id=p.id,
                              vendor_id=inv.vendor_id, qty=product_base(p, got, p.purchase_unit), cost=r2(got * price),
                              source="invoice", ref_id=inv.id, by_name=name_of(user), at=utcnow()))
            # price checks
            in_contract = p.contract_price is not None and (not p.contract_from or p.contract_from <= inv.day) and \
                (not p.contract_to or inv.day <= p.contract_to)
            here = ctx.latest(p.id, inv.day)
            ref = p.contract_price if in_contract else (r2(here * (p.per_purchase or 1)) if here is not None else None)
            if ref is not None and abs(price - ref) >= 0.005:
                impact = r2((price - ref) * monthly_use(db, loc, p))
                if in_contract:
                    alerts_made.append(raise_alert(
                        db, loc, "contract", f"contract:{inv.id}:{p.id}",
                        f"Contract price breach: {p.name} invoiced at ${price:.2f}, contract ${ref:.2f} "
                        f"(invoice {inv.number})", {"product": p.name, "old": ref, "new": price, "invoice": inv.number,
                                                     "impact_month": impact}, urgent=True, to=("manager", "corporate"),
                        link=f"inventory/{loc.id}/invoice/{inv.id}"))
                elif price_limit_hit(st, p, ref, price):
                    alerts_made.append(raise_alert(
                        db, loc, "price", f"price:{inv.id}:{p.id}",
                        f"Price change: {p.name} ${ref:.2f} → ${price:.2f} ({(price - ref) / ref * 100:+.1f}%), "
                        f"about ${impact:+.2f} a month at current use (invoice {inv.number})",
                        {"product": p.name, "old": ref, "new": price, "invoice": inv.number, "impact_month": impact},
                        to=("manager", "corporate"), link=f"inventory/{loc.id}/invoice/{inv.id}"))
                if ln.get("price_action", "accept") == "accept" and not in_contract:
                    set_price(db, p, price, "invoice", user, loc, inv.day, f"Invoice {inv.number}", old=ref)
                elif ln.get("price_action") == "keep":
                    inv.disputed = True
            elif ref is None:
                set_price(db, p, price, "invoice", user, loc, inv.day, f"Invoice {inv.number}")
        else:
            db.add(IvPurchase(location_id=loc.id, day=inv.day, category=ln.get("category") or "Other",
                              vendor_id=inv.vendor_id, qty=None, cost=r2(got * price), source="invoice",
                              ref_id=inv.id, by_name=name_of(user), at=utcnow()))
        if ln.get("substitute") and ln.get("sub_state") == "accepted":
            alerts_made.append(raise_alert(db, loc, "substitute", f"sub:{inv.id}:{ln.get('code') or ln.get('name')}",
                                           f"Substitute received on invoice {inv.number}: {ln.get('name')}",
                                           {"invoice": inv.number, "name": ln.get("name")}, to=("manager",),
                                           link=f"inventory/{loc.id}/invoice/{inv.id}"))
    inv.lines, inv.credit = lines, credit
    inv.credit_state = "requested" if credit else ""
    inv.status, inv.posted_by_name, inv.posted_at = "posted", name_of(user), utcnow()
    if credit:
        alerts_made.append(raise_alert(
            db, loc, "delivery", f"delivery:{inv.id}",
            f"Delivery problem on invoice {inv.number}: {len(credit)} line(s) short, wrong or damaged "
            f"(credit request ${sum(c['amount'] for c in credit):.2f})", {"invoice": inv.number, "lines": credit},
            to=("manager", "corporate"), link=f"inventory/{loc.id}/invoice/{inv.id}"))
    return {"credit": credit, "alerts": len([a for a in alerts_made if a])}


# ----------------------------------------------------------------------------- transfers

def unit_cost(ctx: Ctx, p: IvProduct) -> float:
    """The sender's current cost per count unit (SOP decision 8)."""
    return r2((ctx.latest(p.id) or 0) * (p.per_count or 1))


def receive_transfer(db: Session, t: IvTransfer, received: dict[int, float], user: User, day: date) -> bool:
    lines = [dict(x) for x in t.lines or []]
    diff = False
    for i, ln in enumerate(lines):
        got = received.get(i)
        if got is None:
            raise IvError(f"Enter what arrived for {ln.get('name')}")
        if got < 0:
            raise IvError("Quantities cannot be below zero")
        ln["received"] = got
        if abs(got - float(ln.get("qty") or 0)) > 1e-9:
            diff = True
    t.lines, t.status, t.received_day = lines, "received", day
    t.received_by_name, t.received_at, t.difference = name_of(user), utcnow(), diff
    return diff


# ----------------------------------------------------------------------------- suggested orders (optional)

def next_days(days: list[int], after: date, n: int = 2) -> list[date]:
    out, d = [], after
    if not days:
        return out
    for _ in range(30):
        d += timedelta(days=1)
        if d.weekday() in days:
            out.append(d)
            if len(out) == n:
                break
    return out


def suggested_order(db: Session, loc: Location, vendor: IvVendor, boost_pct: float = 0) -> dict:
    """Per product: the use until the delivery after next + par or safety stock - on hand (last
    count) - on order, rounded up to whole purchase units (SOP 8.6)."""
    today = business_day(loc)
    nxt = next_days([int(x) for x in vendor.delivery_days or []], today, 2)
    last = db.scalar(select(IvCount).where(IvCount.location_id == loc.id, IvCount.status.in_(("submitted", "approved")))
                     .order_by(IvCount.day.desc(), IvCount.created_at.desc()).limit(1))
    ctx = Ctx(db, loc)
    on_hand = stock_of(ctx, db, last) if last else {}
    usage = (last.result or {}).get("usage") if last else None
    days_hist = (last.result or {}).get("days") if last else None
    horizon = (nxt[1] - today).days if len(nxt) == 2 else 7
    target_day = nxt[0] if nxt else today + timedelta(days=1)
    rows, note = [], ""
    if not usage or not days_hist:
        note = "Not enough history yet: the suggestion uses the pars only."
    for p in products_for(db, loc):
        if p.vendor_id != vendor.id:
            continue
        lp = loc_product(db, loc.id, p.id)
        pars = (lp.pars if lp else []) or []
        par = pars[target_day.weekday()] if len(pars) == 7 and pars[target_day.weekday()] is not None else None
        safety = lp.safety if lp and lp.safety is not None else None
        if par is None and safety is None and not usage:
            continue
        need = 0.0
        if usage and days_hist:
            need = max(0.0, usage.get(p.id, 0)) / days_hist * horizon * (1 + (boost_pct or 0) / 100)
        need += ((par or 0) + (safety or 0)) * (p.per_count or 1)
        have = on_hand.get(p.id, 0)
        want = max(0.0, need - have)
        cases = math.ceil(want / (p.per_purchase or 1) - 1e-9) if want > 0 else 0
        rows.append({"product_id": p.id, "name": p.name, "code": p.code, "unit": p.purchase_unit,
                     "on_hand": r2(have / (p.per_count or 1)), "count_unit": p.count_unit, "par": par,
                     "safety": safety, "suggested": cases, "cost": r2(cases * (p.price or 0))})
    total = r2(sum(r["cost"] for r in rows))
    if vendor.min_order and total < vendor.min_order:
        note = (note + " " if note else "") + f"Below the vendor's minimum order (${vendor.min_order:.2f})."
    return {"vendor_id": vendor.id, "vendor": vendor.name, "delivery": target_day.isoformat(),
            "next_delivery": nxt[1].isoformat() if len(nxt) == 2 else "", "rows": rows, "total": total,
            "note": note, "last_count": last.day.isoformat() if last else ""}


# ----------------------------------------------------------------------------- alerts

def raise_alert(db: Session, loc: Location, kind: str, key: str, message: str, detail: dict | None = None, *,
                urgent: bool = False, to: tuple = ("manager",), link: str = "") -> IvAlert | None:
    """An alert, once per key, in the module and in the people's notices (email when set up;
    a text too when urgent and texts are set up)."""
    if db.scalar(select(IvAlert.id).where(IvAlert.key == key)):
        return None
    a = IvAlert(brand_id=loc.brand_id, location_id=loc.id, kind=kind, key=key, urgent=urgent, message=message[:600],
                detail=detail or {}, link=link, state="open", seen_by=[], at=utcnow())
    db.add(a)
    people = []
    if "manager" in to:
        people += managers_of(db, loc.id)
    if "owner" in to:
        people += owners_of(db, loc.id)
    notices.notify(db, MODULE, loc.brand_id, loc.id, people, kind, f"{loc.name}: {message}", link=link,
                   key=f"iv:{key}", email=True, text=urgent, subject=f"Inventory: {message[:80]}")
    if "corporate" in to:
        notices.notify_corporate(db, MODULE, loc.brand_id, loc.id, kind, f"{loc.name}: {message}", link=link,
                                 key=f"iv:{key}:corp")
    db.flush()
    return a


def count_alerts(db: Session, loc: Location, c: IvCount, far: list, fc: dict | None) -> None:
    st = settings(db, loc)
    link_to = f"inventory/{loc.id}/count/{c.id}"
    if far:
        top = sorted(far, key=lambda x: -abs(x["value"]))[:5]
        raise_alert(db, loc, "stock", f"stock:{c.id}",
                    f"Stock does not add up on the {c.kind} count of {c.day.isoformat()}: " +
                    "; ".join(f"{f['name']} counted {f['counted']:g}, expected {f['expected']:g} {f['unit']}"
                              for f in top), {"items": top}, urgent=any(f["critical"] for f in far),
                    to=("manager", "corporate"), link=link_to)
    if not fc:
        return
    if fc["status"] == "over" or fc["status"] == "warning":
        raise_alert(db, loc, "over_target", f"target:{c.id}",
                    f"Food cost {fc['actual_pct']}% is over the {fc['target']}% target ({fc['start']} to {fc['end']})",
                    {"actual_pct": fc["actual_pct"], "target": fc["target"]}, urgent=fc["status"] == "over",
                    to=("manager", "corporate"), link=link_to)
    if fc.get("variance_pts") is not None and abs(fc["variance_pts"]) > st["variance_pts"]:
        raise_alert(db, loc, "variance", f"variance:{c.id}",
                    f"Actual food cost is {fc['variance_pts']:+.1f} points from theoretical ({fc['start']} to "
                    f"{fc['end']}): ${fc['variance']:+.2f}, of which ${fc['waste']:.2f} recorded waste",
                    {"variance": fc["variance"], "points": fc["variance_pts"]}, to=("manager", "corporate"),
                    link=link_to)
    if fc.get("theoretical") is None:
        return
    users = {}
    ctx = Ctx(db, loc)
    for r in recipes_for(db, loc, "menu"):
        try:
            for pid in ctx.explode(r.id, 1):
                users.setdefault(pid, []).append(r.name)
        except IvError:
            continue
    for r in fc["products"]:
        if not r["theo_base"]:
            continue
        p = ctx.products.get(r["product_id"])
        limit = (p.usage_pct if p and p.usage_pct is not None else
                 st["usage_critical_pct"] if r["critical"] else st["usage_pct"]) / 100
        gap = r["actual_base"] - r["theo_base"] - r["waste_base"] - r["extras_base"]
        if abs(gap) <= r["theo_base"] * limit or abs(gap * r["cost_base"]) < 0.5:
            continue
        kind = "extra_use" if gap > 0 else "less_use"
        raise_alert(db, loc, kind, f"{kind}:{c.id}:{r['product_id']}",
                    (f"Extra {r['name']} used: {gap / (p.per_count or 1):.2f} {r['unit']} (${gap * r['cost_base']:.2f}) "
                     f"more than the recipes explain" if gap > 0 else
                     f"Less {r['name']} used than expected: {-gap / (p.per_count or 1):.2f} {r['unit']} "
                     f"(${-gap * r['cost_base']:.2f}). A missing portion, a recipe error or an uncounted delivery?")
                    + f" ({fc['start']} to {fc['end']})",
                    {"product_id": r["product_id"], "product": r["name"], "qty": r2(gap / (p.per_count or 1)),
                     "value": r2(gap * r["cost_base"]), "menu_items": sorted(set(users.get(r["product_id"], [])))[:10]},
                    urgent=r["critical"], to=("manager", "corporate"), link=link_to)


def due_dates(st: dict, today: date) -> list[tuple[str, date]]:
    """The next due date of each count kind on or after today."""
    out = []
    wd = int(st.get("weekly_day", 6))
    out.append(("weekly", today + timedelta(days=(wd - today.weekday()) % 7)))
    nm = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    if st.get("monthly", True):
        out.append(("monthly", nm - timedelta(days=1)))
    if st.get("quarterly", True):
        q_end_month = ((today.month - 1) // 3 + 1) * 3
        first_next = date(today.year + (q_end_month == 12), q_end_month % 12 + 1, 1)
        out.append(("quarterly", first_next - timedelta(days=1)))
    return out


def last_due(kind: str, st: dict, today: date) -> date:
    """The latest due date of this kind before today."""
    y = today - timedelta(days=1)
    if kind == "weekly":
        return y - timedelta(days=(y.weekday() - int(st.get("weekly_day", 6))) % 7)
    if kind == "monthly":
        return today.replace(day=1) - timedelta(days=1)
    q_start = date(today.year, ((today.month - 1) // 3) * 3 + 1, 1)
    return q_start - timedelta(days=1)


def sweep(db: Session, now: datetime | None = None) -> None:
    """Reminders and timed alerts: counts due and overdue, unassigned local purchases, invoices
    not confirmed, certificates expiring, waste of critical items, over-prepared items, order days."""
    now = now or utcnow()
    for (lid,) in db.execute(select(LocationModule.location_id).where(LocationModule.module == MODULE,
                                                                      LocationModule.enabled.is_(True))):
        loc = db.get(Location, lid)
        if not loc or loc.archived:
            continue
        try:
            _sweep_location(db, loc, now)
            db.commit()
        except Exception:  # noqa: BLE001 (one location's problem must not stop the others)
            db.rollback()
            log.exception("Inventory sweep failed for %s", lid)
    notices.deliver(db)


def _sweep_location(db: Session, loc: Location, now: datetime) -> None:
    st = settings(db, loc)
    today = business_day(loc, now)
    link = f"inventory/{loc.id}"
    # counts due (the day before and the day itself) and overdue
    for kind, due in due_dates(st, today):
        if (due - today).days in (0, 1):
            raise_alert(db, loc, "count_due", f"due:{loc.id}:{kind}:{due.isoformat()}:{(due - today).days}",
                        f"{COUNT_KINDS[kind]} count due {'today' if due == today else 'tomorrow'} ({due.isoformat()})",
                        to=("manager",), link=f"{link}/counts")
    for kind in COUNT_KINDS:
        if kind != "weekly" and not st.get(kind, True):
            continue
        due = last_due(kind, st, today)
        if (today - due).days > 7:
            continue
        done = db.scalar(select(IvCount.id).where(IvCount.location_id == loc.id, IvCount.kind.in_(
            ("weekly", "monthly", "quarterly") if kind == "weekly" else
            ("monthly", "quarterly") if kind == "monthly" else ("quarterly",)),
            IvCount.status.in_(("submitted", "approved")), IvCount.day >= due - timedelta(days=3),
            IvCount.day <= due + timedelta(days=1)).limit(1))
        if not done:
            raise_alert(db, loc, "count_overdue", f"overdue:{loc.id}:{kind}:{due.isoformat()}",
                        f"{COUNT_KINDS[kind]} count of {due.isoformat()} was not submitted on time",
                        to=("manager", "owner"), link=f"{link}/counts")
    # unassigned local purchases
    cut = today - timedelta(days=int(st["unassigned_days"]))
    old = [x for x in local_purchases(db, loc, today - timedelta(days=60), cut) if not x["assigned"]]
    if old:
        raise_alert(db, loc, "unassigned", f"unassigned:{loc.id}:{today.isoformat()}",
                    f"{len(old)} Cash Out local purchase(s) not assigned to a category after "
                    f"{st['unassigned_days']} days (${sum(x['amount'] for x in old):.2f})", to=("manager",),
                    link=f"{link}/local")
    # invoices read but not confirmed
    cut_dt = now - timedelta(days=int(st["invoice_days"]))
    for inv in db.scalars(select(IvInvoice).where(IvInvoice.location_id == loc.id, IvInvoice.status == "draft",
                                                  IvInvoice.created_at <= cut_dt)):
        raise_alert(db, loc, "invoice", f"invoice:{inv.id}",
                    f"Invoice {inv.number} has not been checked and posted after {st['invoice_days']} days",
                    to=("manager",), link=f"{link}/invoice/{inv.id}")
    # waste of critical items (Cash Out wastage linked to a critical product)
    auto_link(db, loc)
    crit = critical_ids(db, loc)
    for r in cash_out_rows(db, loc.id, ("wastage",), today - timedelta(days=2)):
        ln = db.get(IvLink, r.id)
        if ln and ln.item_kind == "product" and ln.item_id in crit:
            raise_alert(db, loc, "critical_waste", f"cwaste:{r.id}",
                        f"Critical item wasted: {r.data.get('qty')} {r.data.get('unit', '')} {r.data.get('item')} "
                        f"({r.data.get('reason', '')}), by {r.created_by_name}", to=("manager",), link=f"{link}/waste")
    # certificates expiring within 30 days, or expired
    for ct in db.scalars(select(IvCert).where(IvCert.brand_id == loc.brand_id, IvCert.active.is_(True),
                                              IvCert.expires.is_not(None),
                                              IvCert.expires <= today + timedelta(days=30))):
        owner = db.get(IvVendor if ct.owner_type == "vendor" else IvProduct, ct.owner_id)
        if not owner or (getattr(owner, "location_id", None) not in (None, loc.id)):
            continue
        state = "expired" if ct.expires < today else "soon"
        raise_alert(db, loc, "cert", f"cert:{ct.id}:{state}:{loc.id}",
                    f"{CERT_TYPES.get(ct.type, ct.type)} certificate of {owner.name} "
                    f"{'expired' if state == 'expired' else 'expires'} {ct.expires.isoformat()}",
                    to=("manager", "corporate"), link=f"{link}/certs")
    # over-prepared several days in a row (Prep Count Sheet)
    n = int(st["over_prep_days"])
    start = today - timedelta(days=n)
    for item in db.scalars(select(PcItem).where(PcItem.location_id == loc.id, PcItem.kind == "prep",
                                                PcItem.active.is_(True))):
        lines = list(db.scalars(select(PcLine).where(PcLine.item_id == item.id, PcLine.day > start,
                                                     PcLine.day <= today).order_by(PcLine.day)))
        if len(lines) >= n and all((ln.prepped_qty or 0) > 0 and ((ln.close_count or 0) > 0 or db.scalar(
                select(PcWaste.id).where(PcWaste.line_id == ln.id).limit(1))) for ln in lines[-n:]):
            raise_alert(db, loc, "over_prep", f"overprep:{item.id}:{today.isoformat()}",
                        f"{item.name} was prepared and left over or wasted {n} days in a row", to=("manager",),
                        link=f"{link}/prep")
    # order day reminders (optional par feature)
    if st.get("pars_on"):
        from .checklist import local_now
        local = local_now(loc, now)   # the cut-off is in the location's own time
        for v in db.scalars(select(IvVendor).where(IvVendor.brand_id == loc.brand_id, IvVendor.active.is_(True),
                                                   or_(IvVendor.location_id.is_(None), IvVendor.location_id == loc.id))):
            if today.weekday() in [int(x) for x in v.order_days or []]:
                if v.cutoff and local.strftime("%H:%M") > v.cutoff:
                    continue
                raise_alert(db, loc, "order_day", f"orderday:{loc.id}:{v.id}:{today.isoformat()}",
                            f"Order day for {v.name}" + (f": cut-off {v.cutoff}" if v.cutoff else ""),
                            to=("manager",), link=f"{link}/suggest")


_last = {"sweep": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    if os.getenv("IV_AUTO_SWEEP", "1") == "0":
        return
    t = _time.monotonic()
    if t - _last["sweep"] < 300:
        return
    _last["sweep"] = t
    from .db import SessionLocal
    try:
        with SessionLocal() as db:
            sweep(db, now)
    except Exception:  # noqa: BLE001
        log.exception("Inventory sweep failed")


def day_of(v, what: str = "date") -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise IvError(f"The {what} should look like 2026-05-31")


def from_order_sheet(db: Session, loc: Location, user: User, brand_wide: bool) -> int:
    """Start the product list from the Order Sheet's products (SOP 5.2): one count unit, cases of
    case_size, the last price paid."""
    from .models import OsProduct
    have = {(p.code or "").lower() for p in products_for(db, loc, False) if p.code} | \
        {p.name.lower() for p in products_for(db, loc, False)}
    vendors = {v.name.lower(): v for v in db.scalars(select(IvVendor).where(IvVendor.brand_id == loc.brand_id))}
    n = 0
    for o in db.scalars(select(OsProduct).where(OsProduct.location_id == loc.id, OsProduct.active.is_(True))
                        .order_by(OsProduct.sort)):
        if (o.code and o.code.lower() in have) or o.name.lower() in have:
            continue
        v = vendors.get((o.supplier or "").lower())
        if not v and o.supplier:
            v = IvVendor(brand_id=loc.brand_id, location_id=None if brand_wide else loc.id, name=o.supplier,
                         updated_by_name=name_of(user))
            db.add(v)
            db.flush()
            vendors[o.supplier.lower()] = v
        unit = o.unit or "each"
        base = family(unit)[0] if family(unit) and family(unit)[1] == 1.0 else "each"
        db.add(IvProduct(brand_id=loc.brand_id, location_id=None if brand_wide else loc.id, name=o.name,
                         category=o.category or "", storage="", sort=o.sort, vendor_id=v.id if v else None,
                         code=o.code or "", purchase_unit="case", count_unit=unit, base_unit=base,
                         per_count=1, per_purchase=o.case_size or 1, price=o.last_price,
                         price_day=o.price_day, price_source="import" if o.last_price is not None else "",
                         updated_by_name=name_of(user)))
        have.add(o.name.lower())
        n += 1
    return n
