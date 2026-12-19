"""Prep Count Sheet (Phase 1 module 3). The rules are in app/prep_count.py.

Everything works by location_id: today's sheet (made automatically), the lines (On hand, Make or
Pull, final and prepped quantities, sign-off, waste, notes), the manager's items, pars by day,
urgent flags, recipes, duties and counting authority, settings, the dashboard, history, reports,
the print view (PDF), CSV export and the item import from CSV, Excel or PDF."""
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import notices
from .. import prep_count as pc
from .. import sheet_import as si
from ..audit import audit
from ..checklist import business_day, clock, local_now
from ..checklist_files import _pdf, _table, to_csv
from ..db import get_db
from ..deps import current_user
from ..models import (Location, PcAuthority, PcDuty, PcItem, PcLine, PcSheet, PcStatus, PcWaste, User,
                      utcnow)

router = APIRouter(prefix="/api/prep-count", tags=["prep count sheet"])


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _fail(e: Exception):
    raise HTTPException(422, str(e))


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = pc.role_at(db, user, location_id or "")
    _need(bool(role), "Location not found, or the Prep Count Sheet is not turned on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(pc.manages(role), "Only a kitchen manager (or Corporate) can do this")
    return loc, role


def _when(loc: Location, dt) -> str:
    return local_now(loc, dt).strftime("%b %d, %I:%M %p").replace(" 0", " ") if dt else ""


def _day(loc: Location, v: str | None) -> date:
    today = business_day(loc, utcnow())
    if not v:
        return today
    try:
        d = date.fromisoformat(v)
    except ValueError:
        _fail(ValueError("Dates are like 2026-05-31"))
    _need(today - timedelta(days=pc.KEEP_DAYS) <= d <= today + timedelta(days=7),
          "Only the last 60 days are kept", 404)
    return d


def _note(user: User, role: str, body: str) -> dict:
    return {"by": pc.name_of(user), "by_id": user.id, "role": pc.ROLE_NAMES.get(role, role),
            "text": body, "at": utcnow().isoformat()}


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = pc.location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        role = pc.role_at(db, user, i, ids)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "role": role, "role_name": pc.ROLE_NAMES.get(role, role)})
    locs.sort(key=lambda x: x["name"].lower())
    return {"locations": locs}


def line_out(db: Session, loc: Location, ln: PcLine, role: str, user: User, now, sheet: PcSheet,
             counter: bool) -> dict:
    see_par = pc.sees_all(role)
    need = pc.need_of(ln)
    todo = pc.todo(ln)
    mine = pc.is_mine(ln, user.id)
    open_ = sheet.status == "open" and not ln.signed_at
    waste = [{"qty": w.qty, "qty_text": pc.show(w.qty), "reason": w.reason,
              "reason_name": pc.WASTE_REASONS.get(w.reason, w.reason), "note": w.note, "by": w.by_name,
              "when": _when(loc, w.at)}
             for w in db.scalars(select(PcWaste).where(PcWaste.line_id == ln.id).order_by(PcWaste.at))]
    it = db.get(PcItem, ln.item_id)
    warn = ""
    if ln.on_hand is not None and ln.par and ln.on_hand > ln.par * (pc.settings(db, loc.id).warn_multiple or 2):
        warn = "On hand is much more than usual: check it is not a typo."
    if ln.prepped_qty is not None and todo and abs(ln.prepped_qty - todo) > max(1, todo * 0.25):
        warn = (warn + " " if warn else "") + "The prepped quantity is far from the quantity to make."
    return {"id": ln.id, "item_id": ln.item_id, "name": ln.name, "kind": ln.kind,
            "kind_name": pc.KINDS[ln.kind], "category": ln.category, "station": ln.station, "unit": ln.unit,
            "alt_unit": it.alt_unit if it else "", "alt_factor": it.alt_factor if it else None,
            "batch": ln.batch, "shelf": pc.shelf_text(ln.shelf_hours), "urgent": ln.urgent,
            "par": ln.par if see_par else None, "previous": ln.previous, "on_hand": ln.on_hand,
            "on_hand_by": ln.on_hand_by, "on_hand_when": _when(loc, ln.on_hand_at),
            "not_counted": ln.not_counted, "need": need, "need_text": pc.show(need),
            "final_qty": ln.final_qty, "final_reason": ln.final_reason, "todo": todo, "todo_text": pc.show(todo),
            "prepped_qty": ln.prepped_qty, "close_count": ln.close_count,
            "assigned_to": ln.assigned_to, "assigned_name": ln.assigned_name, "mine": mine,
            "state": pc.line_state(ln), "signed_by_name": ln.signed_by_name, "signed_when": _when(loc, ln.signed_at),
            "prepared_when": _when(loc, ln.prepared_at), "expires_when": _when(loc, ln.expires_at),
            "expiry": pc.expiry_state(ln, now), "expiry_cleared_by": ln.expiry_cleared_by,
            "notes": ln.notes or [], "history": ln.history or [] if see_par else [], "waste": waste,
            "has_recipe": bool(it and ((it.recipe or {}).get("ingredients") or (it.recipe or {}).get("method"))),
            "warn": warn,
            "may_edit": open_ and (pc.manages(role) or (mine and role in ("staff", "supervisor"))),
            "may_count": open_ and counter and (pc.manages(role) or mine),
            "may_sign": open_ and mine and (todo is not None or bool(ln.not_counted)),
            "may_reopen": bool(ln.signed_at) and sheet.status == "open" and pc.manages(role),
            "may_waste": pc.manages(role) or mine or (role in ("staff", "supervisor") and not ln.assigned_to)}


def _visible(ln: PcLine, role: str, user: User) -> bool:
    """Staff see only the items of the categories given to them (SOP 7, Duties)."""
    return pc.sees_all(role) or pc.is_mine(ln, user.id)


def sheet_out(db: Session, loc: Location, sheet: PcSheet, role: str, user: User) -> dict:
    now = utcnow()
    st = pc.settings(db, loc.id)
    counter = pc.may_count(db, role, user, loc.id)
    lines = [line_out(db, loc, ln, role, user, now, sheet, counter) for ln in pc.lines_of(db, sheet)
             if _visible(ln, role, user)]
    c = pc.counts(db, loc, st, sheet, now)
    if not pc.sees_all(role):
        c = {k: v for k, v in c.items() if k != "people"}
    cats: dict[str, dict] = {}
    for ln in lines:
        x = cats.setdefault(ln["category"] or "Other", {"category": ln["category"] or "Other", "done": 0,
                                                       "total": 0, "assigned_name": ln["assigned_name"]})
        if ln["state"] != "nothing":
            x["total"] += 1
            x["done"] += ln["state"] == "done"
    blocking = [ln.name for ln in pc.lines_of(db, sheet)
                if pc.line_state(ln) not in ("done", "nothing") or (ln.on_hand is None and not ln.not_counted)]
    return {"id": sheet.id, "day": sheet.day.isoformat(), "day_name": sheet.day.strftime("%A, %b %d"),
            "status": sheet.status, "signed_by_name": sheet.signed_by_name, "signed_when": _when(loc, sheet.signed_at),
            "reopened": sheet.reopened or [], "notes": sheet.notes or [], "lines": lines, "counts": c,
            "categories": sorted(cats.values(), key=lambda x: x["category"].lower()),
            "pull": [{"name": ln["name"], "todo_text": ln["todo_text"], "unit": ln["unit"], "state": ln["state"]}
                     for ln in lines if ln["kind"] == "pull"],
            "waste_today": [dict(w, name=ln["name"], unit=ln["unit"]) for ln in lines for w in ln["waste"]],
            "may_sign": pc.manages(role) and sheet.status == "open" and not blocking,
            "blocking": blocking[:20], "may_reopen": pc.manages(role) and sheet.status == "signed"}


def _expiring(db: Session, loc: Location, role: str, user: User) -> list:
    now = utcnow()
    rows = db.scalars(select(PcLine).where(PcLine.location_id == loc.id, PcLine.expires_at.is_not(None),
                                           PcLine.expiry_cleared_at.is_(None),
                                           PcLine.expires_at <= now + pc.SOON).order_by(PcLine.expires_at))
    return [{"id": ln.id, "name": ln.name, "day": ln.day.isoformat(), "prepared_when": _when(loc, ln.prepared_at),
             "expires_when": _when(loc, ln.expires_at), "state": pc.expiry_state(ln, now),
             "prepped": pc.show(ln.prepped_qty), "unit": ln.unit} for ln in rows
            if pc.expiry_state(ln, now) and (pc.sees_all(role) or pc.is_mine(ln, user.id)
                                             or role in ("staff", "supervisor"))]


@router.get("/home")
def home(location_id: str, day: str | None = None, user: User = Depends(current_user),
         db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    d = _day(loc, day)
    today = business_day(loc, utcnow())
    sheet = pc.ensure_sheet(db, loc, d) if d == today else \
        db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == d))
    db.commit()
    st = pc.settings(db, loc.id)
    has_items = bool(db.scalar(select(PcItem.id).where(PcItem.location_id == loc.id).limit(1)))
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "role": role,
            "role_name": pc.ROLE_NAMES.get(role, role), "manages": pc.manages(role), "sees_all": pc.sees_all(role),
            "may_count": pc.may_count(db, role, user, loc.id), "day": d.isoformat(), "today": today.isoformat(),
            "now": clock(loc, utcnow()), "skipped": pc.skipped(st, d),
            "skip_reason": next((s.get("reason", "") for s in st.skip_days or [] if s.get("day") == d.isoformat()), ""),
            "has_items": has_items, "sheet": sheet_out(db, loc, sheet, role, user) if sheet else None,
            "expiring": _expiring(db, loc, role, user),
            "meta": {"kinds": pc.KINDS, "waste_reasons": pc.WASTE_REASONS, "frequencies": pc.FREQUENCIES,
                     "channels": pc.CHANNELS, "contents": pc.CONTENTS, "day_names": pc.DAY_NAMES, "units": pc.UNITS,
                     "keep_days": pc.KEEP_DAYS},
            "unread": len(notices.notices_for(db, user, pc.MODULE, location_id=loc.id, unread_only=True))}


# ----------------------------------------------------------------------------- lines

def _line(db: Session, loc: Location, lid: str) -> tuple[PcLine, PcSheet]:
    ln = db.get(PcLine, lid)
    _need(bool(ln) and ln.location_id == loc.id, "Item not found on the sheet", 404)
    return ln, db.get(PcSheet, ln.sheet_id)


def _open(sheet: PcSheet, ln: PcLine | None = None) -> None:
    _need(sheet.status == "open", "The sheet is signed off: a manager must reopen it first", 409)
    if ln is not None:
        _need(not ln.signed_at, "This task is signed off: a manager must reopen it first", 409)


class LineIn(In):
    location_id: str
    on_hand: str | None = None
    on_hand_alt: str | None = None      # counted in the other unit (e.g. pans)
    final_qty: str | None = None
    final_reason: str = Field("", max_length=300)
    prepped_qty: str | None = None
    close_count: str | None = None
    fields: list[str] = []              # which of the above this change sets


@router.put("/lines/{lid}")
def edit_line(lid: str, body: LineIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A cook's or manager's entry on one line. The last change wins; every change is logged."""
    loc, role = _ctx(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    mine = pc.is_mine(ln, user.id)
    _need(pc.manages(role) or (mine and role in ("staff", "supervisor")),
          "This item is not in your categories today")
    f = set(body.fields)
    _need(bool(f), "Nothing to save", 422)
    if f - {"close_count"}:
        _open(sheet, ln)
    else:
        _open(sheet)
    now = utcnow()
    changes = []
    try:
        if "on_hand" in f:
            _need(pc.may_count(db, role, user, loc.id),
                  "A manager has not allowed you to change On hand counts")
            it = db.get(PcItem, ln.item_id)
            v = pc.qty(body.on_hand, "On hand")
            if body.on_hand_alt not in (None, "") and it and it.alt_factor:
                v = round(pc.qty(body.on_hand_alt, "count") * it.alt_factor, 2)
            if v != ln.on_hand:
                changes.append(("On hand", ln.on_hand, v))
                ln.on_hand, ln.on_hand_by, ln.on_hand_at = v, pc.name_of(user), now
                if v is not None:
                    ln.not_counted = ""
        if "final_qty" in f:
            v = pc.qty(body.final_qty, "final quantity")
            need = pc.need_of(ln)
            if v is not None and v != need and not body.final_reason:
                raise pc.PcError("Give a reason for changing the quantity (for example a large event)")
            if v != ln.final_qty:
                changes.append(("Final quantity", ln.final_qty, v))
                ln.final_qty = v
                ln.final_reason = pc.text(body.final_reason, 300) if v is not None and v != need else ""
        if "prepped_qty" in f:
            v = pc.qty(body.prepped_qty, "prepped quantity")
            if v != ln.prepped_qty:
                changes.append(("Prepped", ln.prepped_qty, v))
                ln.prepped_qty = v
        if "close_count" in f:
            _need(pc.may_count(db, role, user, loc.id), "A manager has not allowed you to change counts")
            v = pc.qty(body.close_count, "closing count")
            if v != ln.close_count:
                changes.append(("Closing count", ln.close_count, v))
                ln.close_count = v
    except pc.PcError as e:
        _fail(e)
    if changes:
        ln.updated_at = now
        for what, old, new in changes:
            audit(db, user, "update", "prep_line", ln.id,
                  f"Prep Count: {ln.name} ({sheet.day:%b %d}) {what} {pc.show(old) or 'blank'} -> {pc.show(new) or 'blank'}"
                  + (f": {ln.final_reason}" if what == "Final quantity" and ln.final_reason else ""),
                  old={"value": old}, new={"value": new}, location_id=loc.id)
    db.commit()
    return line_out(db, loc, ln, role, user, now, sheet, pc.may_count(db, role, user, loc.id))


class ReasonIn(In):
    location_id: str
    reason: str = Field("", max_length=300)


@router.post("/lines/{lid}/sign")
def sign_line(lid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only the person the item is given to signs it off, for themselves (SOP 7, sign-off)."""
    loc, role = _ctx(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    _open(sheet, ln)
    _need(pc.is_mine(ln, user.id), "Only the people this item is given to can sign it off")
    todo = pc.todo(ln)
    _need(todo is not None or bool(ln.not_counted), "Count On hand first (or ask the manager)", 422)
    if todo:
        _need(ln.prepped_qty is not None, "Enter the quantity you prepped or pulled", 422)
    now = utcnow()
    ln.signed_by, ln.signed_by_name, ln.signed_at = user.id, pc.name_of(user), now
    if ln.kind == "prep" and ln.prepped_qty and ln.shelf_hours:
        ln.prepared_at = now
        ln.expires_at = now + timedelta(hours=ln.shelf_hours)
        ln.expiry_alerted, ln.expiry_cleared_at, ln.expiry_cleared_by = "", None, ""
    audit(db, user, "update", "prep_line", ln.id,
          f"Prep Count: {ln.name} ({sheet.day:%b %d}) signed off, prepped {pc.show(ln.prepped_qty) or '0'} {ln.unit}",
          location_id=loc.id)
    db.commit()
    return line_out(db, loc, ln, role, user, now, sheet, pc.may_count(db, role, user, loc.id))


@router.post("/lines/{lid}/reopen")
def reopen_line(lid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A task signed off by mistake: only a manager reopens it, and it is recorded."""
    loc, role = _mgr(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    _open(sheet)
    _need(bool(ln.signed_at), "This task is not signed off", 409)
    _need(bool(body.reason), "Give a reason for reopening", 422)
    ln.history = list(ln.history or []) + [{"what": "Reopened", "was": ln.signed_by_name, "reason": body.reason,
                                            "by": pc.name_of(user), "at": utcnow().isoformat()}]
    ln.signed_by, ln.signed_by_name, ln.signed_at = None, "", None
    audit(db, user, "update", "prep_line", ln.id, f"Prep Count: {ln.name} reopened: {body.reason}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.post("/lines/{lid}/not-counted")
def not_counted(lid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager marks a line not counted, with a reason, so the sheet can be signed off."""
    loc, role = _mgr(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    _open(sheet, ln)
    _need(bool(body.reason), "Give the reason it was not counted", 422)
    ln.not_counted = pc.text(body.reason, 300)
    audit(db, user, "update", "prep_line", ln.id, f"Prep Count: {ln.name} not counted: {ln.not_counted}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


class ManageLineIn(In):
    location_id: str
    par: str | None = None
    urgent: bool | None = None
    assigned_to: str | None = None
    set_assigned: bool = False


@router.put("/lines/{lid}/manage")
def manage_line(lid: str, body: ManageLineIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Today's par of this line only, the Urgent flag, or one open task given to someone else."""
    loc, role = _mgr(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    _open(sheet, ln)
    told = []
    if body.par is not None:
        try:
            v = pc.qty(body.par, "par", blank_ok=False)
        except pc.PcError as e:
            _fail(e)
        if v != ln.par:
            ln.history = list(ln.history or []) + [{"what": "Par for today", "was": ln.par, "now": v,
                                                    "by": pc.name_of(user), "at": utcnow().isoformat()}]
            audit(db, user, "update", "prep_line", ln.id,
                  f"Prep Count: {ln.name} par for {sheet.day:%b %d} {pc.show(ln.par)} -> {pc.show(v)}",
                  old={"par": ln.par}, new={"par": v}, location_id=loc.id)
            ln.par = v
    if body.urgent is not None and body.urgent != ln.urgent:
        ln.urgent = body.urgent
        audit(db, user, "update", "prep_line", ln.id,
              f"Prep Count: {ln.name} {'marked' if body.urgent else 'no longer'} urgent today", location_id=loc.id)
        if body.urgent:
            told += pc.assignees(ln)
    if body.set_assigned:
        u = db.get(User, body.assigned_to) if body.assigned_to else None
        _need(not body.assigned_to or (u and u.active and u.id in {x.id for x in pc.staff_of(db, loc.id)}),
              "Choose someone who works at this location", 422)
        told += [x for x in (*pc.assignees(ln), u.id if u else None) if x]
        ln.assigned_to, ln.assigned_name, ln.shared_with = (u.id, pc.name_of(u), None) if u else (None, "", None)
        audit(db, user, "update", "prep_line", ln.id,
              f"Prep Count: {ln.name} given to {ln.assigned_name or 'nobody'} for today", location_id=loc.id)
    if told:
        pc.tell_staff(db, loc, told, f"Your prep list changed: {ln.name}" + (" (urgent)" if ln.urgent else ""),
                      skip=user.id)
    db.commit()
    return {"ok": True}


class WasteIn(In):
    location_id: str
    qty: str
    reason: str = "other"
    note: str = Field("", max_length=300)


@router.post("/lines/{lid}/waste")
def add_waste(lid: str, body: WasteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Discarded product. A waste entry clears an expiry flag. Waste can be logged on a past
    day's item (an expired batch) too."""
    loc, role = _ctx(db, user, body.location_id)
    ln, sheet = _line(db, loc, lid)
    _need(pc.manages(role) or pc.is_mine(ln, user.id) or role in ("staff", "supervisor"),
          "Only kitchen staff and managers log waste")
    _need(body.reason in pc.WASTE_REASONS, "Choose the reason", 422)
    try:
        q = pc.qty(body.qty, "waste quantity", blank_ok=False)
    except pc.PcError as e:
        _fail(e)
    _need(body.reason != "other" or bool(body.note), "Say what happened", 422)
    now = utcnow()
    w = PcWaste(location_id=loc.id, line_id=ln.id, day=business_day(loc, now), item_id=ln.item_id, name=ln.name,
                unit=ln.unit, qty=q, reason=body.reason, note=pc.text(body.note, 300), by_id=user.id,
                by_name=pc.name_of(user), at=now)
    db.add(w)
    if ln.expires_at and not ln.expiry_cleared_at:
        ln.expiry_cleared_at, ln.expiry_cleared_by = now, pc.name_of(user)
    audit(db, user, "create", "prep_waste", ln.id,
          f"Prep Count: waste {pc.show(q)} {ln.unit} {ln.name} ({pc.WASTE_REASONS[body.reason]})", location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.post("/lines/{lid}/used")
def used_up(lid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A batch used up before it expired: no waste. An expired batch needs a waste entry."""
    loc, role = _ctx(db, user, body.location_id)
    ln, _ = _line(db, loc, lid)
    _need(role in ("admin", "manager", "staff", "supervisor"), "Only kitchen staff and managers can do this")
    now = utcnow()
    _need(bool(ln.expires_at) and not ln.expiry_cleared_at, "Nothing to clear", 409)
    _need(now < ln.expires_at, "This batch has expired: record it as waste (0 if none was left)", 409)
    ln.expiry_cleared_at, ln.expiry_cleared_by = now, pc.name_of(user) + " (used up)"
    db.commit()
    return {"ok": True}


class NoteIn(In):
    location_id: str
    text: str = Field(min_length=1, max_length=1000)


@router.post("/lines/{lid}/note")
def line_note(lid: str, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, body.location_id)
    ln, _ = _line(db, loc, lid)
    _need(pc.sees_all(role) or pc.is_mine(ln, user.id), "This item is not in your categories today")
    ln.notes = list(ln.notes or []) + [_note(user, role, body.text)]
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- the sheet

def _sheet(db: Session, loc: Location, sid: str) -> PcSheet:
    s = db.get(PcSheet, sid)
    _need(bool(s) and s.location_id == loc.id, "Sheet not found", 404)
    return s


@router.post("/sheets/{sid}/note")
def sheet_note(sid: str, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The comment thread under the sheet: author and time, kept in the history."""
    loc, role = _ctx(db, user, body.location_id)
    s = _sheet(db, loc, sid)
    _need(role in ("admin", "manager", "staff", "supervisor"), "Owners read the sheet; notes come from the kitchen")
    s.notes = list(s.notes or []) + [_note(user, role, body.text)]
    db.commit()
    return {"ok": True}


@router.post("/sheets/{sid}/sign")
def sign_sheet(sid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager signs off once every task is signed off and every line is counted (or marked
    not counted). The sheet is then locked."""
    loc, role = _mgr(db, user, body.location_id)
    s = _sheet(db, loc, sid)
    _open(s)
    for ln in pc.lines_of(db, s):
        _need(ln.on_hand is not None or bool(ln.not_counted),
              f"{ln.name} has no On hand count: count it or mark it not counted", 409)
        _need(pc.line_state(ln) in ("done", "nothing"), f"{ln.name} is not signed off yet", 409)
    s.status, s.signed_by_name, s.signed_at = "signed", pc.name_of(user), utcnow()
    audit(db, user, "update", "prep_sheet", s.id, f"Prep Count: sheet of {s.day:%b %d} signed off", location_id=loc.id)
    db.commit()
    return {"ok": True}


@router.post("/sheets/{sid}/reopen")
def reopen_sheet(sid: str, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    s = _sheet(db, loc, sid)
    _need(s.status == "signed", "The sheet is open", 409)
    _need(bool(body.reason), "Give a reason for reopening", 422)
    s.reopened = list(s.reopened or []) + [{"by": pc.name_of(user), "reason": body.reason, "at": utcnow().isoformat(),
                                            "was_signed_by": s.signed_by_name}]
    s.status, s.signed_by_name, s.signed_at = "open", "", None
    audit(db, user, "update", "prep_sheet", s.id, f"Prep Count: sheet of {s.day:%b %d} reopened: {body.reason}",
          location_id=loc.id)
    db.commit()
    return {"ok": True}


class SkipIn(In):
    location_id: str
    day: str
    skip: bool = True
    reason: str = Field("", max_length=200)


@router.post("/skip")
def skip_day(body: SkipIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A closed or holiday day: no sheet is made (SOP 12)."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    st = pc.settings(db, loc.id)
    days = [s for s in st.skip_days or [] if isinstance(s, dict) and s.get("day") != d.isoformat()]
    if body.skip:
        _need(not db.scalar(select(PcSheet.id).where(PcSheet.location_id == loc.id, PcSheet.day == d)),
              "That day's sheet is already made", 409)
        days.append({"day": d.isoformat(), "reason": pc.text(body.reason, 200) or "Closed", "by": pc.name_of(user)})
    st.skip_days = sorted(days, key=lambda s: s["day"])
    audit(db, user, "update", "prep_settings", loc.id,
          f"Prep Count: {d:%b %d} {'marked closed (no sheet)' if body.skip else 'open again'}", location_id=loc.id)
    db.commit()
    return {"skip_days": st.skip_days}


# ----------------------------------------------------------------------------- items

class ItemIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=160)
    kind: str = "prep"
    category: str = Field("", max_length=80)
    station: str = Field("", max_length=80)
    unit: str = Field("", max_length=40)
    alt_unit: str = Field("", max_length=40)
    alt_factor: str | None = None
    batch: str | None = None
    shelf: str | None = None
    pars: list[str | float | None] = []
    urgent: bool = False
    recipe: dict | None = None


def item_out(it: PcItem, role: str) -> dict:
    return {"id": it.id, "name": it.name, "kind": it.kind, "kind_name": pc.KINDS[it.kind], "category": it.category,
            "station": it.station, "unit": it.unit, "alt_unit": it.alt_unit, "alt_factor": it.alt_factor,
            "batch": it.batch, "shelf_hours": it.shelf_hours, "shelf": pc.shelf_text(it.shelf_hours),
            "pars": it.pars if pc.sees_all(role) else None, "urgent": it.urgent, "sort": it.sort,
            "active": it.active, "recipe": it.recipe or {}, "updated_by_name": it.updated_by_name}


def _clean_item(db: Session, loc: Location, body: ItemIn, own: PcItem | None) -> dict:
    try:
        _need(body.kind in pc.KINDS, "Choose prep item or freezer pull", 422)
        shelf = pc.parse_shelf(body.shelf)
        if body.kind == "prep" and not shelf:
            raise pc.PcError("Every prep item needs a shelf life, like 3 days or 48 hours")
        factor = pc.qty(body.alt_factor, "count factor") if body.alt_unit else None
        if body.alt_unit and not factor:
            raise pc.PcError("Say how many of the main unit one of the other unit holds")
        batch = pc.qty(body.batch, "batch size")
        out = {"name": pc.text(body.name, 160), "kind": body.kind, "category": pc.text(body.category, 80) or "Other",
               "station": pc.text(body.station, 80), "unit": pc.text(body.unit, 40),
               "alt_unit": pc.text(body.alt_unit, 40), "alt_factor": factor, "batch": batch or None,
               "shelf_hours": shelf, "pars": pc.clean_pars(body.pars), "urgent": bool(body.urgent)}
    except pc.PcError as e:
        _fail(e)
    _need(bool(out["unit"]), "Give the unit (for example quarts, pans or lbs)", 422)
    same = db.scalar(select(PcItem.id).where(PcItem.location_id == loc.id, PcItem.active.is_(True),
                                             func.lower(PcItem.name) == out["name"].lower(),
                                             PcItem.id != (own.id if own else "")).limit(1))
    _need(not same, "There is already an item with this name", 409)
    return out


@router.get("/items")
def list_items(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see the item set-up")
    return [item_out(it, role) for it in pc.items_of(db, loc.id, active_only=False)]


@router.post("/items")
def add_item(body: ItemIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    data = _clean_item(db, loc, body, None)
    top = db.scalar(select(func.max(PcItem.sort)).where(PcItem.location_id == loc.id)) or 0
    it = PcItem(brand_id=loc.brand_id, location_id=loc.id, sort=top + 10, active=True,
                recipe=pc.clean_recipe(body.recipe), updated_by_name=pc.name_of(user), created_at=utcnow(),
                updated_at=utcnow(), **data)
    db.add(it)
    db.flush()
    ln = pc.add_to_open_sheet(db, loc, it, utcnow())
    if ln and pc.assignees(ln):
        pc.tell_staff(db, loc, pc.assignees(ln), f"New item on today's prep sheet: {it.name}", skip=user.id)
    audit(db, user, "create", "prep_item", it.id, f"Prep Count: added {it.name}", location_id=loc.id)
    db.commit()
    return item_out(it, role)


def _item(db: Session, loc: Location, iid: str) -> PcItem:
    it = db.get(PcItem, iid)
    _need(bool(it) and it.location_id == loc.id, "Item not found", 404)
    return it


@router.put("/items/{iid}")
def edit_item(iid: str, body: ItemIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Changes apply to the next sheet. A new shelf life applies to batches prepped after it."""
    loc, role = _mgr(db, user, body.location_id)
    it = _item(db, loc, iid)
    data = _clean_item(db, loc, body, it)
    data["recipe"] = pc.clean_recipe(body.recipe) if body.recipe is not None else it.recipe
    changed = []
    for k, v in data.items():
        old = getattr(it, k)
        if old != v:
            changed.append((k, old, v))
            setattr(it, k, v)
    if changed:
        it.updated_by_name, it.updated_at = pc.name_of(user), utcnow()
        names = {"shelf_hours": "shelf life", "pars": "pars", "urgent": "urgent", "recipe": "recipe"}
        for k, old, new in changed:
            audit(db, user, "update", "prep_item", it.id,
                  f"Prep Count: {it.name} {names.get(k, k.replace('_', ' '))} changed"
                  + (f" {pc.shelf_text(old) or 'none'} -> {pc.shelf_text(new)}" if k == "shelf_hours" else ""),
                  old={k: old}, new={k: new}, location_id=loc.id)
        # today's open lines follow the name, category, station, unit and urgent flag (not the par)
        sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id,
                                                PcSheet.day == business_day(loc, utcnow())))
        if sheet and sheet.status == "open":
            for ln in db.scalars(select(PcLine).where(PcLine.sheet_id == sheet.id, PcLine.item_id == it.id,
                                                      PcLine.signed_at.is_(None))):
                ln.name, ln.category, ln.station, ln.unit = it.name, it.category, it.station, it.unit
                ln.urgent, ln.batch, ln.shelf_hours = it.urgent, it.batch, it.shelf_hours
            told = pc.apply_duties(db, sheet)
            if told:
                pc.tell_staff(db, loc, told, "Your prep list changed", skip=user.id)
    db.commit()
    return item_out(it, role)


class ActiveIn(In):
    location_id: str
    active: bool


@router.post("/items/{iid}/active")
def item_active(iid: str, body: ActiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Inactive items stay in past sheets and reports, and leave new sheets."""
    loc, role = _mgr(db, user, body.location_id)
    it = _item(db, loc, iid)
    if it.active != body.active:
        if body.active:
            same = db.scalar(select(PcItem.id).where(PcItem.location_id == loc.id, PcItem.active.is_(True),
                                                     func.lower(PcItem.name) == it.name.lower()).limit(1))
            _need(not same, "There is already an active item with this name", 409)
        it.active, it.updated_by_name, it.updated_at = body.active, pc.name_of(user), utcnow()
        if body.active:
            pc.add_to_open_sheet(db, loc, it, utcnow())
        audit(db, user, "update", "prep_item", it.id,
              f"Prep Count: {it.name} {'turned back on' if body.active else 'deactivated'}", location_id=loc.id)
    db.commit()
    return item_out(it, role)


class OrderIn(In):
    location_id: str
    ids: list[str]


@router.post("/items/order")
def item_order(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The order of the sheet: the order items are checked in their storage place."""
    loc, _ = _mgr(db, user, body.location_id)
    for i, iid in enumerate(body.ids):
        it = db.get(PcItem, iid)
        if it and it.location_id == loc.id:
            it.sort = (i + 1) * 10
    db.commit()
    return {"ok": True}


@router.get("/items/{iid}/recipe")
def recipe(iid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Anyone at the location can open the recipe chart; only managers edit it."""
    loc, _ = _ctx(db, user, location_id)
    it = _item(db, loc, iid)
    return {"id": it.id, "name": it.name, "unit": it.unit, "shelf": pc.shelf_text(it.shelf_hours),
            "recipe": it.recipe or {}}


# ----------------------------------------------------------------------------- duties and authority

@router.get("/duties")
def get_duties(location_id: str, day: str | None = None, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see the duties")
    d = _day(loc, day)
    duties = pc.duties_of(db, loc.id, d)
    items = pc.items_of(db, loc.id)
    count = {}
    for it in items:
        count[it.category or "Other"] = count.get(it.category or "Other", 0) + 1
    cats = list(dict.fromkeys(it.category or "Other" for it in items))   # in the order of the list
    auth = {a.user_id: a for a in db.scalars(select(PcAuthority).where(PcAuthority.location_id == loc.id,
                                                                       PcAuthority.active.is_(True)))}
    return {"day": d.isoformat(),
            "categories": [{"category": c, "user_id": duties[c].user_id if c in duties else None,
                            "user_name": duties[c].user_name if c in duties else "",
                            "people": pc.people_of(duties.get(c)), "items": count.get(c, 0),
                            "by_name": duties[c].by_name if c in duties else ""} for c in cats],
            "people": [{"id": u.id, "name": pc.name_of(u), "role": u.role, "counts": u.id in auth or u.role == "manager",
                        "allowed_by": auth[u.id].by_name if u.id in auth else ""} for u in pc.staff_of(db, loc.id)],
            "authority_log": [{"name": a.user_name, "by": a.by_name, "when": _when(loc, a.at), "active": a.active,
                               "removed_by": a.removed_by_name, "removed_when": _when(loc, a.removed_at)}
                              for a in db.scalars(select(PcAuthority).where(PcAuthority.location_id == loc.id)
                                                  .order_by(PcAuthority.at.desc()).limit(50))]}


class DutyIn(In):
    location_id: str
    day: str | None = None
    category: str = Field(min_length=1, max_length=80)
    user_id: str | None = None
    user_ids: list[str] | None = Field(default=None, max_length=20)   # one or more people; the first leads


def _today_sheet_changed(db: Session, loc: Location, d: date, user: User) -> None:
    sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == d))
    if sheet and sheet.status == "open":
        told = pc.apply_duties(db, sheet)
        if told:
            pc.tell_staff(db, loc, told, f"Your prep duties for {d:%b %d} changed", skip=user.id)


@router.put("/duties")
def set_duty(body: DutyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A prep category given to a staff member for the day; the open sheet follows at once."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    cur = pc.duties_of(db, loc.id, d).get(body.category)
    ids = body.user_ids if body.user_ids is not None else ([body.user_id] if body.user_id else [])
    ids = list(dict.fromkeys(x for x in ids if x))
    if ids:
        staff = {x.id for x in pc.staff_of(db, loc.id)}
        people = []
        for uid in ids:
            u = db.get(User, uid)
            _need(bool(u) and u.active and u.id in staff, "Choose someone who works at this location", 422)
            people.append({"id": u.id, "name": pc.name_of(u)})
        if not cur:
            cur = PcDuty(location_id=loc.id, day=d, category=body.category)
            db.add(cur)
        pc.set_people(cur, people)
        cur.by_name, cur.changed_at = pc.name_of(user), utcnow()
        what = " and ".join(p["name"] for p in people)
    else:
        if cur:
            db.delete(cur)
        what = "nobody"
    db.flush()
    audit(db, user, "update", "prep_duty", loc.id, f"Prep Count: {body.category} on {d:%b %d} given to {what}",
          location_id=loc.id)
    _today_sheet_changed(db, loc, d, user)
    db.commit()
    return {"ok": True}


class MoveIn(In):
    location_id: str
    day: str | None = None
    from_user: str
    to_user: str


@router.post("/duties/move")
def move_duties(body: MoveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Someone absent or leaving mid-shift: their categories and open tasks go to someone else."""
    loc, _ = _mgr(db, user, body.location_id)
    d = _day(loc, body.day)
    u = db.get(User, body.to_user)
    _need(bool(u) and u.active and u.id in {x.id for x in pc.staff_of(db, loc.id)},
          "Choose someone who works at this location", 422)
    n = 0
    to = {"id": u.id, "name": pc.name_of(u)}
    for x in pc.duties_of(db, loc.id, d).values():
        people = pc.people_of(x)
        if any(p["id"] == body.from_user for p in people):
            people = [to if p["id"] == body.from_user else p for p in people]
            pc.set_people(x, list({p["id"]: p for p in people}.values()))
            x.by_name, x.changed_at = pc.name_of(user), utcnow()
            n += 1
    sheet = db.scalar(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day == d))
    if sheet:
        duties = pc.duties_of(db, loc.id, d)
        for ln in db.scalars(select(PcLine).where(PcLine.sheet_id == sheet.id, PcLine.signed_at.is_(None))):
            if not pc.is_mine(ln, body.from_user):
                continue
            if ln.category in duties and any(p["id"] == u.id for p in pc.people_of(duties[ln.category])):
                people = pc.people_of(duties[ln.category])
            else:
                people = [to if i == body.from_user else {"id": i, "name": ""} for i in pc.assignees(ln)]
                people = list({p["id"]: p for p in people}.values())
            ids = [p["id"] for p in people]
            ln.assigned_to, ln.shared_with = ids[0], ids[1:] or None
            ln.assigned_name = " & ".join(p["name"] for p in people if p["name"]) or pc.name_of(u)
            n += 1
    db.flush()
    audit(db, user, "update", "prep_duty", loc.id, f"Prep Count: duties of {d:%b %d} moved to {pc.name_of(u)}",
          location_id=loc.id)
    pc.tell_staff(db, loc, [u.id, body.from_user], f"Prep duties for {d:%b %d} moved to {pc.name_of(u)}",
                  skip=user.id)
    db.commit()
    return {"moved": n}


class AuthorityIn(In):
    location_id: str
    user_id: str
    active: bool


@router.put("/authority")
def set_authority(body: AuthorityIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who may update On hand counts. Each change is recorded."""
    loc, _ = _mgr(db, user, body.location_id)
    u = db.get(User, body.user_id)
    _need(bool(u) and u.id in {x.id for x in pc.staff_of(db, loc.id)}, "Choose someone who works here", 422)
    cur = db.scalar(select(PcAuthority).where(PcAuthority.location_id == loc.id, PcAuthority.user_id == u.id,
                                              PcAuthority.active.is_(True)))
    if body.active and not cur:
        db.add(PcAuthority(location_id=loc.id, user_id=u.id, user_name=pc.name_of(u), by_name=pc.name_of(user),
                           at=utcnow(), active=True))
    elif not body.active and cur:
        cur.active, cur.removed_by_name, cur.removed_at = False, pc.name_of(user), utcnow()
    else:
        return {"ok": True}
    audit(db, user, "update", "prep_authority", u.id,
          f"Prep Count: {pc.name_of(u)} {'may' if body.active else 'may no longer'} update On hand counts",
          location_id=loc.id)
    pc.tell_staff(db, loc, [u.id], "You may now update On hand counts on the prep sheet" if body.active
                  else "You can no longer update On hand counts on the prep sheet")
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- settings

def settings_out(db: Session, loc: Location) -> dict:
    st = pc.settings(db, loc.id)
    return {"frequency": st.frequency, "hours": st.hours, "channels": st.channels or ["app"],
            "recipients": st.recipients or [], "content": st.content, "event_alerts": st.event_alerts,
            "event_minutes": st.event_minutes, "escalate": st.escalate, "escalate_minutes": st.escalate_minutes,
            "escalate_to": st.escalate_to, "expiry_alerts": st.expiry_alerts, "warn_multiple": st.warn_multiple,
            "skip_days": st.skip_days or [], "updated_by_name": st.updated_by_name,
            "managers": [{"id": u.id, "name": pc.name_of(u)} for u in pc.people_at(db, loc.id, ("manager", "owner"))]}


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see the settings")
    out = settings_out(db, loc)
    db.commit()
    return out


class SettingsIn(In):
    location_id: str
    frequency: str = "60"
    hours: list[list[str] | None]
    channels: list[str] = ["app"]
    recipients: list[str] = []
    content: str = "full"
    event_alerts: bool = False
    event_minutes: int = Field(60, ge=5, le=1440)
    escalate: bool = False
    escalate_minutes: int = Field(120, ge=5, le=1440)
    escalate_to: str = "owners"
    expiry_alerts: bool = True
    warn_multiple: float = Field(2.0, ge=1.1, le=20)


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Each location's own notification settings; a change takes effect at once."""
    loc, _ = _mgr(db, user, body.location_id)
    st = pc.settings(db, loc.id)
    _need(body.frequency in pc.FREQUENCIES, "Choose how often", 422)
    _need(body.content in pc.CONTENTS, "Choose what the update holds", 422)
    ch = [c for c in pc.CHANNELS if c in body.channels]
    _need(bool(ch), "Choose at least one way to send updates", 422)
    try:
        hours = pc.check_hours(body.hours)
    except pc.PcError as e:
        _fail(e)
    staff = {u.id for u in pc.people_at(db, loc.id, ("manager", "owner"))}
    _need(all(r in staff for r in body.recipients), "Recipients are managers or owners of this location", 422)
    _need(body.escalate_to == "owners" or body.escalate_to in staff, "Choose who escalation goes to", 422)
    old = settings_out(db, loc)
    st.frequency, st.hours, st.channels, st.recipients = body.frequency, hours, ch, list(dict.fromkeys(body.recipients))
    st.content, st.event_alerts, st.event_minutes = body.content, body.event_alerts, body.event_minutes
    st.escalate, st.escalate_minutes, st.escalate_to = body.escalate, body.escalate_minutes, body.escalate_to
    st.expiry_alerts, st.warn_multiple = body.expiry_alerts, round(body.warn_multiple, 1)
    st.updated_by_name, st.updated_at = pc.name_of(user), utcnow()
    audit(db, user, "update", "prep_settings", loc.id, "Prep Count: notification settings changed",
          old={k: old[k] for k in ("frequency", "channels", "content", "event_alerts", "escalate")},
          new={"frequency": st.frequency, "channels": ch, "content": st.content, "event_alerts": st.event_alerts,
               "escalate": st.escalate}, location_id=loc.id)
    db.commit()
    return settings_out(db, loc)


# ----------------------------------------------------------------------------- history and reports

def _range(loc: Location, start: str | None, end: str | None) -> tuple[date, date]:
    today = business_day(loc, utcnow())
    try:
        d2 = date.fromisoformat(end) if end else today
        d1 = date.fromisoformat(start) if start else d2 - timedelta(days=6)
    except ValueError:
        _fail(ValueError("Dates are like 2026-05-31"))
    d1 = max(d1, today - timedelta(days=pc.KEEP_DAYS))
    _need(d1 <= d2, "The first date must be before the last", 422)
    return d1, min(d2, today)


@router.get("/history")
def history(location_id: str, start: str | None = None, end: str | None = None, category: str = "",
            staff: str = "", urgent: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The last 60 days of sheets, filtered by date, category, staff and urgent only."""
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see the history")
    d1, d2 = _range(loc, start, end)
    out = []
    for s in db.scalars(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day >= d1, PcSheet.day <= d2)
                        .order_by(PcSheet.day.desc())):
        lines = [ln for ln in pc.lines_of(db, s) if (not category or ln.category == category)
                 and (not staff or pc.is_mine(ln, staff) or ln.signed_by == staff) and (not urgent or ln.urgent)]
        if (category or staff or urgent) and not lines:
            continue
        waste = db.scalar(select(func.count()).select_from(PcWaste).where(
            PcWaste.line_id.in_([ln.id for ln in lines] or [""]))) or 0
        out.append({"id": s.id, "day": s.day.isoformat(), "day_name": s.day.strftime("%a, %b %d"),
                    "status": s.status, "signed_by_name": s.signed_by_name, "signed_when": _when(loc, s.signed_at),
                    "lines": len(lines), "done": sum(pc.line_state(ln) == "done" for ln in lines),
                    "tasks": sum(pc.line_state(ln) != "nothing" for ln in lines), "waste": waste,
                    "reopened": len(s.reopened or [])})
    return {"start": d1.isoformat(), "end": d2.isoformat(), "sheets": out}


def _report(db: Session, loc: Location, d1: date, d2: date) -> dict:
    st = pc.settings(db, loc.id)
    sheets = list(db.scalars(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day >= d1,
                                                   PcSheet.day <= d2).order_by(PcSheet.day)))
    daily, par_stats = [], {}
    on_time = 0
    for s in sheets:
        lines = pc.lines_of(db, s)
        w = pc.window(loc, st, s.day)
        if s.signed_at and (not w or s.signed_at <= w[1]):
            on_time += 1
        waste = sum(x.qty for x in db.scalars(select(PcWaste).where(PcWaste.line_id.in_([ln.id for ln in lines] or [""]))))
        daily.append({"day": s.day.isoformat(), "day_name": s.day.strftime("%a, %b %d"), "status": s.status,
                      "planned": round(sum(pc.todo(ln) or 0 for ln in lines), 2),
                      "prepped": round(sum(ln.prepped_qty or 0 for ln in lines), 2),
                      "not_done": [ln.name for ln in lines if pc.line_state(ln) not in ("done", "nothing")],
                      "waste": round(waste, 2)})
        for ln in lines:
            if ln.on_hand is None:
                continue
            p = par_stats.setdefault(ln.item_id, {"name": ln.name, "unit": ln.unit, "days": 0, "over": 0, "out": 0})
            p["days"] += 1
            p["over"] += ln.par and ln.on_hand >= ln.par
            p["out"] += ln.on_hand == 0
    wrows = list(db.scalars(select(PcWaste).where(PcWaste.location_id == loc.id, PcWaste.day >= d1,
                                                  PcWaste.day <= d2).order_by(PcWaste.at)))

    def group(key):
        g: dict = {}
        for x in wrows:
            k = key(x)
            g[k] = round(g.get(k, 0) + x.qty, 2)
        return [{"name": k, "qty": v} for k, v in sorted(g.items(), key=lambda kv: -kv[1])]
    return {"start": d1.isoformat(), "end": d2.isoformat(), "daily": daily,
            "waste": {"by_item": group(lambda x: f"{x.name} ({x.unit})"),
                      "by_reason": group(lambda x: pc.WASTE_REASONS.get(x.reason, x.reason)),
                      "by_day": group(lambda x: x.day.isoformat()), "by_cook": group(lambda x: x.by_name),
                      "entries": [{"day": x.day.isoformat(), "name": x.name, "qty": x.qty, "unit": x.unit,
                                   "reason": pc.WASTE_REASONS.get(x.reason, x.reason), "note": x.note,
                                   "by": x.by_name} for x in wrows]},
            "par_review": [p for p in sorted(par_stats.values(), key=lambda p: -(p["over"] + p["out"]))
                           if p["days"] >= 2 and (p["over"] / p["days"] >= 0.5 or p["out"] / p["days"] >= 0.3)],
            "completion": {"sheets": len(sheets), "signed": sum(1 for s in sheets if s.signed_at), "on_time": on_time,
                           "pct": round(100 * on_time / len(sheets)) if sheets else None}}


@router.get("/reports")
def reports(location_id: str, start: str | None = None, end: str | None = None,
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see the reports")
    d1, d2 = _range(loc, start, end)
    return _report(db, loc, d1, d2)


@router.get("/export")
def export(location_id: str, what: str = "sheets", start: str | None = None, end: str | None = None,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sheets or waste to CSV."""
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners export")
    d1, d2 = _range(loc, start, end)
    if what == "waste":
        header = ["Date", "Item", "Quantity", "Unit", "Reason", "Note", "By", "Time"]
        rows = [[x.day.isoformat(), x.name, pc.show(x.qty), x.unit, pc.WASTE_REASONS.get(x.reason, x.reason), x.note,
                 x.by_name, _when(loc, x.at)]
                for x in db.scalars(select(PcWaste).where(PcWaste.location_id == loc.id, PcWaste.day >= d1,
                                                          PcWaste.day <= d2).order_by(PcWaste.at))]
    else:
        header = ["Date", "Item", "Type", "Category", "Station", "Unit", "Shelf life", "Par", "On hand",
                  "Make or Pull", "Final quantity", "Reason for change", "Prepped", "Assigned to", "Urgent",
                  "Signed off by", "Signed off at", "Expires", "Closing count", "Sheet status"]
        rows = []
        for s in db.scalars(select(PcSheet).where(PcSheet.location_id == loc.id, PcSheet.day >= d1,
                                                  PcSheet.day <= d2).order_by(PcSheet.day)):
            for ln in pc.lines_of(db, s):
                rows.append([s.day.isoformat(), ln.name, pc.KINDS[ln.kind], ln.category, ln.station, ln.unit,
                             pc.shelf_text(ln.shelf_hours), pc.show(ln.par), pc.show(ln.on_hand) or ln.not_counted,
                             pc.show(pc.need_of(ln)), pc.show(ln.final_qty), ln.final_reason, pc.show(ln.prepped_qty),
                             ln.assigned_name, "Yes" if ln.urgent else "", ln.signed_by_name, _when(loc, ln.signed_at),
                             _when(loc, ln.expires_at), pc.show(ln.close_count), s.status])
    name = f"prep-{what}-{loc.name}-{d1}-{d2}.csv".replace(" ", "-")
    return Response(to_csv(header, rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/sheets/{sid}/pdf")
def print_sheet(sid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The print view for kitchens that prefer paper. Pars are printed for managers only."""
    loc, role = _ctx(db, user, location_id)
    s = _sheet(db, loc, sid)
    lines = [ln for ln in pc.lines_of(db, s) if _visible(ln, role, user)]
    see_par = pc.sees_all(role)
    pdf = _pdf(f"Prep Count Sheet - {loc.name}", f"{loc.name}, {loc.city}. {s.day:%A, %B %d, %Y}. "
               f"Status: {'signed off by ' + s.signed_by_name if s.status == 'signed' else 'open'}.", landscape=True)
    header = ["Urgent", "Item", "Station", "Unit", "Shelf life"] + (["Par"] if see_par else []) + \
        ["On hand", "Make / Pull", "Final", "Prepped", "Assigned to", "Signed off", "Expires", "Waste"]
    rows = []
    for ln in lines:
        waste = sum(x.qty for x in db.scalars(select(PcWaste).where(PcWaste.line_id == ln.id)))
        rows.append(["URGENT" if ln.urgent else "", f"{ln.name} ({ln.category})", ln.station, ln.unit,
                     pc.shelf_text(ln.shelf_hours)] + ([pc.show(ln.par)] if see_par else []) +
                    [pc.show(ln.on_hand), pc.show(pc.need_of(ln)), pc.show(ln.final_qty), pc.show(ln.prepped_qty),
                     ln.assigned_name, f"{ln.signed_by_name} {clock(loc, ln.signed_at) if ln.signed_at else ''}".strip(),
                     _when(loc, ln.expires_at), pc.show(waste) if waste else ""])
    widths = [14, 55, 25, 15, 18] + ([12] if see_par else []) + [16, 18, 14, 16, 30, 32, 28, 14]
    _table(pdf, header, rows, widths, size=7.5)
    if s.notes:
        pdf.ln(4)
        pdf.set_font("helvetica", "B", 9)
        pdf.cell(0, 6, "Notes", new_x="LMARGIN", new_y="NEXT")
        _table(pdf, ["By", "Note"], [[n["by"], n["text"]] for n in s.notes], [50, 200], size=8)
    name = f"prep-sheet-{loc.name}-{s.day}.pdf".replace(" ", "-")
    return Response(bytes(pdf.output()), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.get("/status-log")
def status_log(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners see this")
    return [{"when": _when(loc, x.sent_at), "channels": x.channels, "counts": x.counts}
            for x in db.scalars(select(PcStatus).where(PcStatus.location_id == loc.id)
                                .order_by(PcStatus.sent_at.desc()).limit(30))]


# ----------------------------------------------------------------------------- import

COLUMNS = {
    "name": ("Item", "Item name", "Name", "Prep item", "Product", "Description"),
    "category": ("Category", "Prep category", "Group"),
    "kind": ("Type", "Item type", "Kind", "Prep or pull"),
    "station": ("Station", "Station / location", "Station/location", "Location", "Storage", "Area"),
    "unit": ("Unit", "UOM", "Unit of measure", "Units"),
    "shelf": ("Shelf life", "Shelf", "Shelf life hours", "Shelf-life", "Hold time"),
    "batch": ("Batch", "Batch size", "Round to"),
    "urgent": ("Urgent",),
    "par": ("Par", "Par level", "Daily par", "All days"),
    **{f"par{i}": (d, full) for i, (d, full) in enumerate(zip(pc.DAY_NAMES, ["Monday", "Tuesday", "Wednesday",
                                                                            "Thursday", "Friday", "Saturday", "Sunday"]))},
}
KNOWN = {si.norm(s) for names in COLUMNS.values() for s in names}
TEMPLATE = ["Item", "Category", "Type", "Station", "Unit", "Shelf life", "Batch size", "Urgent",
            "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SAMPLES = [["Diced tomato", "Produce", "Prep", "Prep table", "1/9 deep pan", "2 days", "", "Yes",
            2, 2, 2, 2, 3, 3, 2],
           ["Shredded lettuce", "Produce", "Prep", "Prep table", "Cambro", "2 days", "", "",
            1, 1, 1, 1, 2, 2, 1],
           ["Garlic aioli", "Sauces", "Prep", "Walk-in cooler", "1/9 deep pan", "5 days", "", "",
            2, 2, 2, 3, 4, 4, 2],
           ["Ranch dressing", "Sauces", "Prep", "Walk-in cooler", "Litres", "3 days", "", "",
            4, 4, 4, 5, 6, 6, 4],
           ["Fries", "Starches", "Prep", "Fry station", "Portion", "1 day", "", "",
            40, 40, 40, 50, 70, 70, 50],
           ["Burger buns", "Freezer pull", "Freezer pull", "Walk-in freezer", "Each", "", "", "",
            48, 48, 48, 60, 96, 96, 60]]


def _kind(v: str) -> str:
    n = si.norm(v)
    return "pull" if ("pull" in n or "freezer" in n) else "prep"


def _field_of(title: str) -> str | None:
    n = si.norm(title)
    return next((f for f, names in COLUMNS.items() if n in {si.norm(x) for x in names}), None)


def _block_kind(title: str) -> str | None:
    n = si.norm(title)
    return "pull" if ("pull" in n or "freezer" in n) else None


def _group_rows(recs: list[dict]) -> list[dict]:
    """Records (fields, bold, block) to items, each under its category. A category is: the title of
    the list it is in (Produce | Unit ...), a group name on a line of its own (bold, FREEZER,
    Sauces:, -- Dairy --, or a name with nothing else just above items that have more), or the
    category column (written only on the first item of a group, it carries down)."""
    out, block, category, kind = [], None, "", None
    for i, r in enumerate(recs):
        d = r["fields"]
        if r["block"] != block:
            block = r["block"]
            category = si.heading_text([block]) if block else ""
            kind = _block_kind(block) if block else None
        name = d.get("name", "").strip()
        if not name or (si.norm(name) in KNOWN and sum(si.norm(v) in KNOWN for v in d.values()) >= 2):
            continue
        only = all(not str(v).strip() for k, v in d.items() if k != "name")
        if only and si.heading_text([name]):
            mates = [x for x in recs if x["block"] == block]
            bold_rows = sum(x["bold"] for x in mates)
            full_rows = sum(any(str(v).strip() for k, v in x["fields"].items() if k != "name") for x in mates)
            nxt = recs[i + 1] if i + 1 < len(recs) and recs[i + 1]["block"] == block else None
            nxt_full = bool(nxt and any(str(v).strip() for k, v in nxt["fields"].items() if k != "name"))
            if (si.is_heading([name]) or (r["bold"] and bold_rows * 2 < len(mates))
                    or (nxt_full and full_rows * 10 >= len(mates) * 7)):
                category = si.heading_text([name])
                if _block_kind(name):
                    kind = "pull"
                continue
        if d.get("category", "").strip():
            category = d["category"].strip()
        row = {**d, "category": category}
        if kind and not d.get("kind"):
            row["kind"] = kind
        out.append(row)
    return out


def _rows_from_file(rows: list[list[str]], source: str, data: bytes = b"") -> tuple[list[dict], list[str]]:
    warnings = []
    if source == "pdf" and data:
        recs = si.pdf_records(data, _field_of)
        if recs and any(r["fields"].get("name") for r in recs):
            out = _group_rows(recs)
            warnings.append("Read from a PDF: a PDF can read differently from the original. Check every row.")
            return out, warnings
    start, cols = si.find_header(rows, COLUMNS)
    if start >= 0 and "name" in cols.values():
        recs = [{"fields": {k: str(v) for k, v in d.items() if v not in (None, "")}, "bold": False, "block": ""}
                for d in si.by_header(rows, start, cols)]
        out = _group_rows(recs)
    elif source == "pdf":
        warnings.append("No column titles were found in the PDF: each line was read as an item name followed "
                        "by its pars. Check every row.")
        category, out = "", []
        for n, cells in enumerate(rows):
            head = si.is_heading(cells)
            if not head and si.heading_text(cells) and n + 1 < len(rows) and any(si.NUM.match(w) for c in rows[n + 1] for w in c.split()):
                head = si.heading_text(cells)
            if head:
                category = head
                continue
            words = " ".join(cells).split()
            nums = []
            while words and si.NUM.match(words[-1]):
                nums.insert(0, words.pop())
            if not words:
                continue
            row = {"name": " ".join(words), "category": category}
            if len(nums) >= 7:
                row.update({f"par{i}": nums[-7 + i] for i in range(7)})
            elif nums:
                row["par"] = nums[-1]
            if _block_kind(category):
                row["kind"] = "pull"
            out.append(row)
    else:
        raise si.ImportProblem("No column titles were found. The first row needs titles like Item, Category, "
                               "Unit and Mon to Sun: download the template.")
    if source == "pdf":
        warnings.append("Read from a PDF: a PDF can read differently from the original. Check every row.")
    return out, warnings


def _tidy(db: Session, loc: Location, items: list[dict], warnings: list[str]) -> list[dict]:
    """Categories spelled like ones already on the list (SAUCES -> Sauces), short units written out
    (1/9 D -> 1/9 deep pan), and a name that is in the file twice (Turkey under Meats and under
    Freezer pull) told apart by its category."""
    cats = {si.norm(c): c for c in db.scalars(select(PcItem.category).where(
        PcItem.location_id == loc.id, PcItem.active.is_(True)).distinct()) if c}
    seen, twice = {}, []
    for r in items:
        c = pc.text(r.get("category"), 80)
        if c:
            r["category"] = cats.setdefault(si.norm(c), c)
        if r.get("unit"):
            r["unit"] = pc.nice_unit(r["unit"])
        key = pc.text(r.get("name"), 160).lower()
        if key and key in seen and r.get("category"):
            r["name"] = f"{pc.text(r['name'], 120)} ({r['category']})"
            twice.append(r["name"])
        seen[key] = True
    if twice:
        warnings.append("These names were in the file twice, so the category was added to tell them apart: "
                        + ", ".join(twice) + ". Rename them if you like.")
    return items


def _check_row(db: Session, loc: Location, raw: dict) -> dict:
    """One item from the file or the preview, cleaned; problem holds what to fix."""
    row = {"name": pc.text(raw.get("name"), 160), "category": pc.text(raw.get("category"), 80) or "Other",
           "kind": raw.get("kind") if raw.get("kind") in pc.KINDS else _kind(raw.get("kind") or raw.get("category") or ""),
           "station": pc.text(raw.get("station"), 80), "unit": pc.nice_unit(raw.get("unit")),
           "shelf": pc.text(raw.get("shelf"), 30), "batch": pc.text(raw.get("batch"), 12),
           "urgent": si.yes(raw.get("urgent")) if not isinstance(raw.get("urgent"), bool) else raw["urgent"],
           "problem": "", "missing": []}
    if isinstance(raw.get("pars"), list):
        pars = raw["pars"]
    else:
        pars = [raw.get(f"par{i}") if str(raw.get(f"par{i}") or "").strip() != "" else raw.get("par") for i in range(7)]
    try:
        row["pars"] = [pc.show(x) if x is not None else "" for x in pc.clean_pars(
            [str(p).replace("$", "") if p not in (None, "") else None for p in pars])]
        shelf = pc.parse_shelf(row["shelf"]) if row["shelf"] else None
        row["shelf"] = pc.shelf_text(shelf)
        pc.qty(row["batch"], "batch size")
        if not row["name"]:
            raise pc.PcError("The item name is missing")
        row["missing"] = [k for k, gone in (("unit", not row["unit"]), ("shelf", row["kind"] == "prep" and not shelf)) if gone]
        if not row["unit"]:
            raise pc.PcError("Give the unit (for example 1/9 deep pan, portion or litres)")
        if row["kind"] == "prep" and not shelf:
            raise pc.PcError("A prep item needs a shelf life, like 3 days")
    except pc.PcError as e:
        row["problem"] = str(e)
    row["exists"] = bool(row["name"] and db.scalar(select(PcItem.id).where(
        PcItem.location_id == loc.id, PcItem.active.is_(True), func.lower(PcItem.name) == row["name"].lower()).limit(1)))
    return row


@router.post("/import/preview")
async def import_preview(request: Request, location_id: str, filename: str = "", user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    """Read a CSV, Excel or PDF list of prep items. Nothing is saved: the manager checks the rows."""
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, KNOWN)
        items, warnings = await run_in_threadpool(_rows_from_file, rows, source, data)
    except si.ImportProblem as e:
        _fail(e)
    _need(bool(items), "No items were found in the file", 422)
    items = _tidy(db, loc, items, warnings)
    checked = [_check_row(db, loc, r) for r in items[:500]]
    if len(items) > 500:
        warnings.append("Only the first 500 rows were read.")
    return {"source": source, "rows": checked, "warnings": warnings}


class ImportIn(In):
    location_id: str
    rows: list[dict]
    update_existing: bool = True


@router.post("/import")
def import_items(body: ImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Save the checked rows: new items are added; an item with the same name is updated (or
    left as it is)."""
    loc, role = _mgr(db, user, body.location_id)
    _need(0 < len(body.rows) <= 500, "Send between 1 and 500 rows", 422)
    rows = [_check_row(db, loc, r) for r in body.rows]
    bad = [f"Row {i + 1} ({r['name'] or 'no name'}): {r['problem']}" for i, r in enumerate(rows) if r["problem"]]
    _need(not bad, "Fix these rows first: " + "; ".join(bad[:5]), 422)
    names = [r["name"].lower() for r in rows]
    _need(len(names) == len(set(names)), "The same item name is in the file twice", 422)
    added = updated = 0
    top = db.scalar(select(func.max(PcItem.sort)).where(PcItem.location_id == loc.id)) or 0
    for r in rows:
        data = {"name": r["name"], "kind": r["kind"], "category": r["category"], "station": r["station"],
                "unit": r["unit"], "shelf_hours": pc.parse_shelf(r["shelf"]) if r["shelf"] else None,
                "batch": pc.qty(r["batch"], "batch size") or None,
                "pars": pc.clean_pars([p if p != "" else None for p in r["pars"]]), "urgent": r["urgent"]}
        it = db.scalar(select(PcItem).where(PcItem.location_id == loc.id, PcItem.active.is_(True),
                                            func.lower(PcItem.name) == r["name"].lower()))
        if it:
            if not body.update_existing:
                continue
            for k, v in data.items():
                setattr(it, k, v)
            it.updated_by_name, it.updated_at = pc.name_of(user), utcnow()
            updated += 1
        else:
            top += 10
            it = PcItem(brand_id=loc.brand_id, location_id=loc.id, sort=top, active=True, recipe={},
                        updated_by_name=pc.name_of(user), created_at=utcnow(), updated_at=utcnow(), **data)
            db.add(it)
            db.flush()
            pc.add_to_open_sheet(db, loc, it, utcnow())
            added += 1
    audit(db, user, "create", "prep_item", loc.id, f"Prep Count: imported {added} new and {updated} changed items",
          location_id=loc.id)
    db.commit()
    return {"added": added, "updated": updated}


@router.get("/template")
def template(location_id: str, format: str = "xlsx", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The blank list to fill in (with three made-up examples), or the current items."""
    loc, role = _ctx(db, user, location_id)
    _need(pc.sees_all(role), "Only managers and owners do this")
    items = pc.items_of(db, loc.id)
    rows = [[it.name, it.category, pc.KINDS[it.kind] if it.kind == "pull" else "Prep", it.station, it.unit,
             pc.shelf_text(it.shelf_hours), pc.show(it.batch), "Yes" if it.urgent else "",
             *[pc.show(p) for p in (it.pars or [None] * 7)]] for it in items] or SAMPLES
    if format == "csv":
        return Response(to_csv(TEMPLATE, rows), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="prep-items.csv"'})
    if format == "pdf":     # a printed sheet: the items under their bold category
        from ..examples import NOTE, example_pdf, pdf_response
        groups: dict[str, list] = {}
        for r in rows:
            groups.setdefault(r[1] or "Other", []).append([r[0], *r[2:]])
        return pdf_response(example_pdf("Prep items", [TEMPLATE[0], *TEMPLATE[2:]], groups=list(groups.items()),
                                        note="" if items else NOTE),
                            "prep-items")
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Prep items"
    ws.append(TEMPLATE)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    for col, w in zip("ABCDEFGHIJKLMNO", [28, 16, 14, 18, 10, 12, 10, 8] + [6] * 7):
        ws.column_dimensions[col].width = w
    out = io.BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="prep-items.xlsx"'})


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [notices.notice_out(n, user) for n in notices.notices_for(db, user, pc.MODULE, location_id=loc.id)]


class ReadIn(In):
    location_id: str
    ids: list[int] | None = None


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, pc.MODULE, body.ids, location_id=loc.id)}
