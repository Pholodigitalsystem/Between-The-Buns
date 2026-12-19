"""Temperature Log (Phase 1 module 4). The rules are in app/temperature.py.

Everything works by location_id: units (coolers, freezers and hot holding), sanitizer stations, the three
reading times and their duties, My Duties, readings and re-checks, corrections, records, the
Repair List, the Food Inspector Report (PDF), settings and alerts. Readings are typed in by hand:
no connected devices."""
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import notices
from .. import temperature as tl
from ..audit import audit
from ..checklist import business_day, clock, local_now
from ..checklist_files import _pdf, _table, pdf_text
from ..db import get_db
from ..deps import current_user
from ..models import (ClFile, Location, Photo, RepairItem, TlDuty, TlFile, TlReading, TlReport,
                      TlRound, TlStation, TlUnit, User, utcnow)
from ..vault import PROBLEMS

router = APIRouter(prefix="/api/temperature", tags=["temperature log"])

IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}
FILE_KINDS = ("reading", "report")


class In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def _need(ok: bool, what: str, code: int = 403) -> None:
    if not ok:
        raise HTTPException(code, what)


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _ctx(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    role = tl.role_at(db, user, location_id or "")
    _need(bool(role), "Location not found, or the Temperature Log is not turned on there", 404)
    return db.get(Location, location_id), role


def _mgr(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(tl.manages(role), "Only a manager, the owner or Corporate can do this")
    return loc, role


def _owner(db: Session, user: User, location_id: str) -> tuple[Location, str]:
    loc, role = _ctx(db, user, location_id)
    _need(tl.oversees(role), "Only the owner or Corporate can change this")
    return loc, role


def _fail(e: Exception):
    raise HTTPException(422, str(e))


def _file_url(fid: str) -> str:
    return f"/api/temperature/files/{fid}"


def _today(db: Session, loc: Location) -> date:
    day = business_day(loc, utcnow())
    tl.ensure_rounds(db, loc, day)
    db.commit()
    return day


def _when(loc: Location, dt) -> str:
    return local_now(loc, dt).strftime("%b %d, %I:%M %p").replace(" 0", " ") if dt else ""


def _meta(st) -> dict:
    return {"types": tl.types_of(st), "cold": tl.COLD, "station_kinds": tl.STATION_KINDS,
            "tags": tl.TAGS, "colours": tl.COLOURS, "days": tl.DAY_NAMES,
            "safe_ppm": tl.SAFE_PPM, "warn_ppm": tl.WARN_PPM}


# ----------------------------------------------------------------------------- start

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = tl.location_ids(db, user)
    locs = []
    for i in ids:
        loc = db.get(Location, i)
        role = tl.role_at(db, user, i, ids)
        locs.append({"id": loc.id, "name": loc.name, "city": loc.city, "brand_id": loc.brand_id,
                     "role": role, "role_name": tl.ROLE_NAMES.get(role, role)})
    locs.sort(key=lambda x: x["name"].lower())
    return {"locations": locs, "corporate": any(x["role"] == "admin" for x in locs)}


def reading_out(db: Session, loc: Location, x: TlReading, now=None) -> dict:
    now = now or utcnow()
    return {"id": x.id, "item": x.item, "item_id": x.item_id, "item_name": x.item_name,
            "value": x.value, "value_text": tl.show_value(x), "colour": x.colour,
            "colour_word": tl.COLOURS[x.colour], "late": x.late, "day": x.day.isoformat(),
            "at": clock(loc, x.at), "when": _when(loc, x.at), "at_iso": _iso(x.at), "by_name": x.by_name,
            "comment": x.comment, "tag": x.tag, "tag_name": tl.TAGS.get(x.tag, ""),
            "photos": [{"id": f, "url": _file_url(f)} for f in x.photos or []],
            "recheck_of": x.recheck_of, "recheck_due": clock(loc, x.recheck_due_at) if x.recheck_due_at else "",
            "recheck_now": bool(x.recheck_due_at and not x.rechecked_by and now >= x.recheck_due_at),
            "rechecked_by": x.rechecked_by, "round_id": x.round_id,
            "limits": tl.range_text(x.limits or {}) if x.limits else "",
            "hot": (x.limits or {}).get("kind") == "hot",
            "corrections": x.corrections or [], "notes": x.notes or [], "repair_id": x.repair_id}


def _names(db: Session, r: TlRound) -> dict:
    out = {u.id: (u.name, "unit") for u in db.scalars(select(TlUnit).where(TlUnit.id.in_(r.unit_ids or [""])))}
    out.update({s.id: (s.name, "station") for s in
                db.scalars(select(TlStation).where(TlStation.id.in_(r.station_ids or [""])))})
    return out


def round_out(db: Session, loc: Location, r: TlRound, user: User, role: str, now) -> dict:
    got = tl.first_readings(db, r)
    names = _names(db, r)
    state = tl.round_state(db, r, now)
    st = tl.settings(db, loc.id)
    items = []
    for i in list(r.unit_ids or []) + list(r.station_ids or []):
        name, kind = names.get(i, ("(removed)", "unit"))
        x = got.get(i)
        thing = db.get(TlUnit if kind == "unit" else TlStation, i)
        lim = (tl.limits_for(st, thing) if kind == "unit" else tl.station_limits(thing)) if thing else {}
        items.append({"id": i, "item": kind, "name": name, "state": tl.item_state(r, x, now),
                      "limits": lim, "limits_text": tl.range_text(lim) if lim else "",
                      "active": bool(thing and thing.active),
                      "reading": reading_out(db, loc, x, now) if x else None})
    return {"id": r.id, "slot": r.slot, "name": r.name, "day": r.day.isoformat(),
            "time": clock(loc, r.due_at), "closes": clock(loc, r.closes_at), "user_id": r.user_id,
            "user_name": r.user_name, "reassigned_by_name": r.reassigned_by_name, **state,
            "items": items, "may_enter": tl.may_enter(role, user, r)
            and now >= r.due_at - tl.EARLY and now <= r.closes_at + tl.LATE_LIMIT,
            "opens": clock(loc, r.due_at - tl.EARLY), "late_now": now > r.closes_at,
            "notes": r.notes or []}


def _rechecks(db: Session, loc: Location, user: User, role: str, now) -> list:
    q = select(TlReading).where(TlReading.location_id == loc.id, TlReading.recheck_due_at.is_not(None),
                                TlReading.rechecked_by.is_(None),
                                TlReading.at > now - timedelta(days=1)).order_by(TlReading.recheck_due_at)
    return [reading_out(db, loc, x, now) for x in db.scalars(q)
            if tl.manages(role) or x.by_id == user.id]


@router.get("/home")
def home(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    day = _today(db, loc)
    now = utcnow()
    st = tl.settings(db, loc.id)
    rounds = list(db.scalars(select(TlRound).where(TlRound.location_id == loc.id, TlRound.day == day)
                             .order_by(TlRound.slot)))
    mine = [round_out(db, loc, r, user, role, now) for r in rounds if r.user_id == user.id]
    unassigned = [round_out(db, loc, r, user, role, now) for r in rounds if not r.user_id]
    out = {"location": {"id": loc.id, "name": loc.name, "city": loc.city}, "role": role,
           "role_name": tl.ROLE_NAMES.get(role, role), "day": day.isoformat(),
           "now": local_now(loc, now).strftime("%I:%M %p").lstrip("0"), "mine": mine,
           "unassigned": unassigned,
           "rechecks": _rechecks(db, loc, user, role, now), "manages": tl.manages(role),
           "oversees": tl.oversees(role), "meta": _meta(st),
           "set_up": bool(tl.active_units(db, loc.id) or tl.active_stations(db, loc.id)),
           "unread": len(notices.notices_for(db, user, tl.MODULE, location_id=loc.id, unread_only=True))}
    if tl.manages(role):
        board = [round_out(db, loc, r, user, role, now) for r in rounds]
        out["board"] = board
        out["counts"] = _counts(db, loc, day, day, now)
        out["repairs"] = len(list(db.scalars(select(RepairItem.id).where(
            RepairItem.location_id == loc.id, RepairItem.status == "open",
            RepairItem.source == "temperature"))))
        follow = select(TlReading).where(TlReading.location_id == loc.id,
                                         TlReading.at > now - timedelta(days=2),
                                         (TlReading.colour != "green") | TlReading.late.is_(True)) \
            .order_by(TlReading.at.desc()).limit(60)
        out["follow_up"] = [reading_out(db, loc, x, now) for x in db.scalars(follow)]
    return out


def _counts(db: Session, loc: Location, start: date, end: date, now) -> dict:
    c = {"red": 0, "yellow": 0, "green": 0, "late": 0, "missed": 0}
    for x in db.scalars(select(TlReading).where(TlReading.location_id == loc.id, TlReading.day >= start,
                                                TlReading.day <= end)):
        c[x.colour] += 1
        c["late"] += 1 if x.late else 0
    for r in db.scalars(select(TlRound).where(TlRound.location_id == loc.id, TlRound.day >= start,
                                              TlRound.day <= end, TlRound.closes_at <= now)):
        c["missed"] += len(tl.round_state(db, r, now)["missed"])
    return c


@router.get("/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 13.3: owners and Corporate: Red, Yellow and Missed for each location, today and the
    last 7 days, open repairs, and units that keep showing yellow or red."""
    ids = tl.location_ids(db, user)
    now = utcnow()
    rows = []
    for i in ids:
        if not tl.oversees(tl.role_at(db, user, i, ids)):
            continue
        loc = db.get(Location, i)
        day = business_day(loc, now)
        tl.ensure_rounds(db, loc, day)
        week = day - timedelta(days=6)
        watch = {}
        for x in db.scalars(select(TlReading).where(TlReading.location_id == loc.id, TlReading.day >= week,
                                                    TlReading.colour != "green")):
            watch[x.item_name] = watch.get(x.item_name, 0) + 1
        rows.append({"id": loc.id, "name": loc.name, "city": loc.city,
                     "today": _counts(db, loc, day, day, now), "week": _counts(db, loc, week, day, now),
                     "repairs": len(list(db.scalars(select(RepairItem.id).where(
                         RepairItem.location_id == loc.id, RepairItem.status == "open",
                         RepairItem.source == "temperature")))),
                     "watch": sorted(([k, v] for k, v in watch.items() if v >= 3), key=lambda w: -w[1])})
    db.commit()
    _need(bool(rows), "Only owners and Corporate see this")
    rows.sort(key=lambda r: r["name"].lower())
    return {"locations": rows}


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload(request: Request, kind: str, location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """A photo, time-stamped by the system when it arrives."""
    _need(kind in FILE_KINDS, "Unknown kind of file", 422)
    loc, role = await run_in_threadpool(_ctx, db, user, location_id)
    if kind == "report":
        _need(tl.manages(role), "Only a manager, the owner or Corporate can add this")
    data = await request.body()
    _need(bool(data), "The file is empty", 422)
    _need(len(data) <= tl.MAX_FILE_BYTES, "The photo is larger than 4 MB", 413)
    ctype = next((t for magic, t in IMAGES.items() if data.startswith(magic)), None)
    if not ctype and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ctype = "image/webp"
    _need(bool(ctype), "Send a photo (JPEG, PNG, GIF or WebP)", 422)
    f = TlFile(brand_id=loc.brand_id, location_id=loc.id, kind=kind, used=False, content_type=ctype,
               size=len(data), content=data, created_by=user.id, created_by_name=tl.name_of(user),
               created_at=utcnow())
    db.add(f)
    db.commit()
    return {"id": f.id, "url": _file_url(f.id), "kind": kind}


@router.get("/files/{file_id}")
def get_file(file_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(TlFile, file_id)
    _need(bool(f) and bool(tl.role_at(db, user, f.location_id)), "File not found", 404)
    return Response(f.content, media_type=f.content_type, headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


def _use_files(db: Session, ids: list[str], loc: Location, kind: str) -> list[str]:
    out = []
    for fid in ids or []:
        f = db.get(TlFile, fid)
        _need(bool(f) and f.location_id == loc.id and f.kind == kind, "A photo was not found: take it again", 422)
        if fid not in out:
            f.used = True
            out.append(fid)
    _need(len(out) <= tl.MAX_PHOTOS, f"At most {tl.MAX_PHOTOS} photos", 422)
    return out


# ----------------------------------------------------------------------------- units

class UnitIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=160)
    type: str = "single_door"
    cold: str = "cooler"


def unit_out(db: Session, u: TlUnit, st) -> dict:
    lim = tl.limits_for(st, u)
    return {"id": u.id, "name": u.name, "type": u.type, "type_name": tl.types_of(st).get(u.type, u.type),
            "cold": u.cold, "cold_name": tl.COLD.get(u.cold, u.cold), "active": u.active,
            "limits": lim, "limits_text": tl.range_text(lim), "updated_by_name": u.updated_by_name}


@router.get("/units")
def list_units(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    st = tl.settings(db, loc.id)
    rows = db.scalars(select(TlUnit).where(TlUnit.location_id == loc.id).order_by(TlUnit.active.desc(), TlUnit.name))
    out = [unit_out(db, u, st) for u in rows]
    db.commit()
    return out


def _check_unit(st, body: UnitIn) -> None:
    _need(body.type in tl.types_of(st), "Choose the type of unit", 422)
    _need(body.cold in tl.COLD, "Mark it as a cooler, a freezer or hot holding", 422)


def _new_name(db: Session, model, loc: Location, name: str, own_id: str | None = None) -> None:
    """Two active units (or stations) at a location never share a name, so readings are clear."""
    same = db.scalar(select(model.id).where(model.location_id == loc.id, model.active.is_(True),
                                            func.lower(model.name) == tl.text(name, 160).lower(),
                                            model.id != (own_id or "")).limit(1))
    _need(not same, "There is already one with this name here: give it a different name", 409)


@router.post("/units")
def add_unit(body: UnitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    _check_unit(st, body)
    _new_name(db, TlUnit, loc, body.name)
    u = TlUnit(brand_id=loc.brand_id, location_id=loc.id, name=tl.text(body.name, 160), type=body.type,
               cold=body.cold, updated_by_name=tl.name_of(user), created_at=utcnow(), updated_at=utcnow())
    db.add(u)
    db.flush()
    audit(db, user, "create", "temperature_unit", u.id, f"Temperature Log: added {u.name} ({tl.COLD[u.cold]})",
          location_id=loc.id)
    tl.refresh_today(db, loc, utcnow())
    db.commit()
    return unit_out(db, u, st)


# ----------------------------------------------------------------------------- units from a file

UNIT_COLUMNS = {"name": ("Unit", "Unit name", "Name", "Equipment", "Fridge", "Item"),
                "type": ("Type", "Type of unit", "Kind", "Equipment type"),
                "cold": ("Cooler, freezer or hot", "Cooler freezer or hot", "Temperature", "Holds",
                         "Cold or hot", "Category")}
UNIT_TEMPLATE = ["Unit", "Type", "Cooler, freezer or hot"]
UNIT_SAMPLES = [["Line cooler 1", "Line cooler", "Cooler"], ["Line cooler 2", "Line cooler", "Cooler"],
                ["Walk-in cooler", "Walk-in cooler", "Cooler"], ["Prep fridge", "Double door cooler", "Cooler"],
                ["Walk-in freezer", "Walk-in freezer", "Freezer"], ["Fry station freezer", "Chest freezer", "Freezer"],
                ["Steam table", "Steam table or hot well", "Hot holding"],
                ["Fry station heat lamp", "Heat lamp or hot pass", "Hot holding"]]


def _unit_known() -> set:
    from .. import sheet_import as si
    return {si.norm(x) for names in UNIT_COLUMNS.values() for x in names}


def _guess_cold(text_: str) -> str | None:
    n = text_.lower()
    if "freez" in n or "frozen" in n:
        return "freezer"
    if "hot" in n or "warm" in n or "steam" in n or "lamp" in n or "heat" in n:
        return "hot"
    if "cool" in n or "fridge" in n or "refrig" in n or "cold" in n or "reach" in n or "chef base" in n:
        return "cooler"
    return None


def _unit_row(st, raw: dict, have: set) -> dict:
    """One unit from the file: the type found by its name (or by what the unit is called), and
    cooler, freezer or hot holding."""
    from .. import sheet_import as si
    types = tl.types_of(st)
    by_name = {si.norm(v): k for k, v in types.items()}
    name = tl.text(raw.get("name"), 160)
    typ = by_name.get(si.norm(raw.get("type")))
    if not typ:     # close enough: "Walk in cooler", "steam table", "Reach-in" ...
        t = si.norm(raw.get("type") or raw.get("name"))
        typ = next((k for n, k in by_name.items() if t and (t in n or n in t)), None)
    cold = _guess_cold(raw.get("cold") or "") or (tl.TYPES[typ][1] if typ in tl.TYPES else None) \
        or _guess_cold(f"{raw.get('type') or ''} {name}")
    if not typ and cold:
        typ = {"cooler": "single_door", "freezer": "chest_freezer", "hot": "steam_table"}[cold]
    row = {"name": name, "type": typ or "", "type_name": types.get(typ, ""), "cold": cold or "",
           "cold_name": tl.COLD.get(cold, ""), "exists": name.lower() in have, "problem": ""}
    if not name:
        row["problem"] = "The unit name is missing"
    elif not cold:
        row["problem"] = "Say if it is a cooler, a freezer or hot holding"
    return row


@router.get("/units/template")
def unit_template(location_id: str, format: str = "xlsx", user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """An example list of units to fill in (made up), as Excel, CSV or PDF."""
    from ..checklist_files import to_csv, to_xlsx
    _mgr(db, user, location_id)
    if format == "csv":
        return Response(to_csv(UNIT_TEMPLATE, UNIT_SAMPLES), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="temperature-units.csv"'})
    if format == "pdf":
        from ..examples import example_pdf, pdf_response
        return pdf_response(example_pdf("Temperature log units", UNIT_TEMPLATE, UNIT_SAMPLES), "temperature-units")
    types = [[v[0], tl.COLD[v[1]]] for v in tl.TYPES.values()]
    return Response(to_xlsx([("Units", UNIT_TEMPLATE, UNIT_SAMPLES, [28, 28, 24]),
                             ("Types you can use", ["Type", "Cooler, freezer or hot"], types, [30, 24])]),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="temperature-units.xlsx"'})


@router.post("/units/import/preview")
async def unit_import_preview(request: Request, location_id: str, filename: str = "",
                              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read a list of coolers, freezers and hot holding units. Nothing is saved yet."""
    from .. import sheet_import as si
    loc, _ = await run_in_threadpool(_mgr, db, user, location_id)
    data = await request.body()
    _need(bool(data) and len(data) <= 5_000_000, "Send a file under 5 MB", 422)
    try:
        rows, source = await run_in_threadpool(si.read_rows, filename, data, _unit_known())
        start, cols = si.find_header(rows, UNIT_COLUMNS)
        if start < 0 or "name" not in cols.values():
            raise si.ImportProblem("No column titles were found. The first row needs Unit, Type and "
                                   "Cooler, freezer or hot: download the example.")
        items = [d for d in si.by_header(rows, start, cols) if d.get("name")]
    except si.ImportProblem as e:
        raise HTTPException(422, str(e)) from None
    _need(bool(items), "No units were found in the file", 422)
    st = tl.settings(db, loc.id)
    have = {n.lower() for n in db.scalars(select(TlUnit.name).where(TlUnit.location_id == loc.id,
                                                                    TlUnit.active.is_(True)))}
    warnings = ["Read from a PDF: check every row."] if source == "pdf" else []
    return {"source": source, "rows": [_unit_row(st, r, have) for r in items[:200]], "warnings": warnings}


class UnitImportIn(In):
    location_id: str
    rows: list[dict] = Field(max_length=200)


@router.post("/units/import")
def unit_import(body: UnitImportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Add the checked units. A unit with the same name as an active one is left as it is."""
    loc, _ = _mgr(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    have = {n.lower() for n in db.scalars(select(TlUnit.name).where(TlUnit.location_id == loc.id,
                                                                    TlUnit.active.is_(True)))}
    added = skipped = 0
    for raw in body.rows:
        r = _unit_row(st, {"name": raw.get("name"), "type": raw.get("type_name") or raw.get("type"),
                           "cold": raw.get("cold_name") or raw.get("cold")}, have)
        if raw.get("type") in tl.types_of(st):
            r["type"] = raw["type"]
        _need(not r["problem"], f"{r['name'] or 'A row'}: {r['problem']}", 422)
        if r["name"].lower() in have:
            skipped += 1
            continue
        db.add(TlUnit(brand_id=loc.brand_id, location_id=loc.id, name=r["name"], type=r["type"], cold=r["cold"],
                      updated_by_name=tl.name_of(user), created_at=utcnow(), updated_at=utcnow()))
        have.add(r["name"].lower())
        added += 1
    db.flush()
    audit(db, user, "create", "temperature_unit", loc.id, f"Temperature Log: added {added} units from a file",
          location_id=loc.id)
    tl.refresh_today(db, loc, utcnow())
    db.commit()
    return {"added": added, "skipped": skipped}


def _unit(db: Session, loc: Location, uid: str) -> TlUnit:
    u = db.get(TlUnit, uid)
    _need(bool(u) and u.location_id == loc.id, "Unit not found", 404)
    return u


@router.put("/units/{uid}")
def edit_unit(uid: str, body: UnitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    u = _unit(db, loc, uid)
    _check_unit(st, body)
    _new_name(db, TlUnit, loc, body.name, u.id)
    old = {"name": u.name, "type": u.type, "cold": u.cold}
    u.name, u.type, u.cold = tl.text(body.name, 160), body.type, body.cold
    u.updated_at, u.updated_by_name = utcnow(), tl.name_of(user)
    new = {"name": u.name, "type": u.type, "cold": u.cold}
    keys = [k for k in old if old[k] != new[k]]
    if keys:
        audit(db, user, "update", "temperature_unit", u.id, f"Temperature Log: changed {u.name}",
              old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    db.commit()
    return unit_out(db, u, st)


class ActiveIn(In):
    location_id: str
    active: bool


@router.post("/units/{uid}/active")
def unit_active(uid: str, body: ActiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A unit removed or replaced is deactivated, not deleted, so its history stays."""
    loc, _ = _mgr(db, user, body.location_id)
    u = _unit(db, loc, uid)
    if body.active and not u.active:
        _new_name(db, TlUnit, loc, u.name, u.id)
    if u.active != body.active:
        u.active, u.updated_at, u.updated_by_name = body.active, utcnow(), tl.name_of(user)
        audit(db, user, "update", "temperature_unit", u.id,
              f"Temperature Log: {u.name} {'turned back on' if body.active else 'deactivated'}", location_id=loc.id)
        tl.refresh_today(db, loc, utcnow())
    db.commit()
    return unit_out(db, u, tl.settings(db, loc.id))


class TypeIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=80)


@router.post("/types")
def add_type(body: TypeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A custom type of unit (SOP 4.2)."""
    loc, _ = _mgr(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    name = tl.text(body.name, 80)
    _need(name.lower() not in {v.lower() for v in tl.types_of(st).values()}, "That type is already there", 409)
    _need(len(st.custom_types or []) < 30, "At most 30 custom types", 422)
    key = "custom_" + utcnow().strftime("%y%m%d%H%M%S%f")
    st.custom_types = list(st.custom_types or []) + [{"key": key, "name": name}]
    audit(db, user, "update", "temperature_settings", loc.id, f"Temperature Log: added the unit type {name}",
          location_id=loc.id)
    db.commit()
    return {"key": key, "name": name, "types": tl.types_of(st)}


# ----------------------------------------------------------------------------- ranges

class RangeIn(In):
    location_id: str
    type: str
    cold: str
    green_min: str | float | None = None
    green_max: str | float | None = None
    yellow_max: str | float | None = None
    yellow_min: str | float | None = None
    reset: bool = False


@router.get("/ranges")
def ranges(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    st = tl.settings(db, loc.id)
    out = []
    for key, name in tl.types_of(st).items():
        for cold in tl.COLD:
            r = (st.ranges or {}).get(tl.range_key(key, cold))
            lim = r or tl.DEFAULT_RANGES[cold]
            kind = "hot" if cold == "hot" else "temp"
            out.append({"type": key, "type_name": name, "cold": cold, "cold_name": tl.COLD[cold],
                        "custom": bool(r), **lim, "text": tl.range_text({"kind": kind, **lim})})
    db.commit()
    return {"ranges": out, "may_change": tl.oversees(role), "defaults": tl.DEFAULT_RANGES}


@router.put("/ranges")
def set_range(body: RangeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The owner sets the ranges for each type of equipment (SOP 5.1)."""
    loc, _ = _owner(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    _need(body.type in tl.types_of(st) and body.cold in tl.COLD, "Choose the type", 422)
    key = tl.range_key(body.type, body.cold)
    ranges_ = dict(st.ranges or {})
    old = ranges_.get(key)
    if body.reset:
        ranges_.pop(key, None)
    else:
        try:
            ranges_[key] = tl.clean_range(body.model_dump(), body.cold)
        except tl.TlError as e:
            _fail(e)
    st.ranges, st.updated_at, st.updated_by_name = ranges_, utcnow(), tl.name_of(user)
    name = f"{tl.types_of(st)[body.type]} ({tl.COLD[body.cold].lower()})"
    audit(db, user, "update", "temperature_settings", loc.id, f"Temperature Log: range for {name} "
          + ("back to the default" if body.reset else "changed"), old={"range": old},
          new={"range": ranges_.get(key)}, location_id=loc.id)
    db.commit()
    return ranges(body.location_id, user, db)


# ----------------------------------------------------------------------------- sanitizer stations

class StationIn(In):
    location_id: str
    name: str = Field(min_length=1, max_length=160)
    kind: str = "sink"
    sanitizer: str = Field("", max_length=160)
    safe_ppm: int = tl.SAFE_PPM
    warn_ppm: int = tl.WARN_PPM


def station_out(s: TlStation) -> dict:
    lim = tl.station_limits(s)
    return {"id": s.id, "name": s.name, "kind": s.kind, "kind_name": tl.STATION_KINDS.get(s.kind, s.kind),
            "sanitizer": s.sanitizer, "safe_ppm": lim["safe"], "warn_ppm": lim["warn"], "active": s.active,
            "limits_text": tl.range_text(lim), "updated_by_name": s.updated_by_name}


def _station_levels(role: str, body: StationIn, s: TlStation | None) -> None:
    now_safe = s.safe_ppm if s else tl.SAFE_PPM
    now_warn = s.warn_ppm if s else tl.WARN_PPM
    if (body.safe_ppm, body.warn_ppm) != (now_safe, now_warn):
        _need(tl.oversees(role), "The owner sets a different safe level for a station")
    _need(1 <= body.warn_ppm < body.safe_ppm <= 2000, "The warning level must be below the safe level", 422)


@router.get("/stations")
def list_stations(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [station_out(s) for s in db.scalars(select(TlStation).where(TlStation.location_id == loc.id)
                                               .order_by(TlStation.active.desc(), TlStation.name))]


@router.post("/stations")
def add_station(body: StationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    _need(body.kind in tl.STATION_KINDS, "Choose the kind of station", 422)
    _station_levels(role, body, None)
    _new_name(db, TlStation, loc, body.name)
    s = TlStation(brand_id=loc.brand_id, location_id=loc.id, name=tl.text(body.name, 160), kind=body.kind,
                  sanitizer=tl.text(body.sanitizer, 160), safe_ppm=body.safe_ppm, warn_ppm=body.warn_ppm,
                  updated_by_name=tl.name_of(user), created_at=utcnow(), updated_at=utcnow())
    db.add(s)
    db.flush()
    audit(db, user, "create", "temperature_station", s.id, f"Temperature Log: added the sanitizer station {s.name}",
          location_id=loc.id)
    tl.refresh_today(db, loc, utcnow())
    db.commit()
    return station_out(s)


def _station(db: Session, loc: Location, sid: str) -> TlStation:
    s = db.get(TlStation, sid)
    _need(bool(s) and s.location_id == loc.id, "Station not found", 404)
    return s


@router.put("/stations/{sid}")
def edit_station(sid: str, body: StationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _mgr(db, user, body.location_id)
    s = _station(db, loc, sid)
    _need(body.kind in tl.STATION_KINDS, "Choose the kind of station", 422)
    _station_levels(role, body, s)
    _new_name(db, TlStation, loc, body.name, s.id)
    old = station_out(s)
    s.name, s.kind, s.sanitizer = tl.text(body.name, 160), body.kind, tl.text(body.sanitizer, 160)
    s.safe_ppm, s.warn_ppm = body.safe_ppm, body.warn_ppm
    s.updated_at, s.updated_by_name = utcnow(), tl.name_of(user)
    new = station_out(s)
    keys = [k for k in ("name", "kind", "sanitizer", "safe_ppm", "warn_ppm") if old[k] != new[k]]
    if keys:
        audit(db, user, "update", "temperature_station", s.id, f"Temperature Log: changed {s.name}",
              old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    db.commit()
    return new


@router.post("/stations/{sid}/active")
def station_active(sid: str, body: ActiveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    s = _station(db, loc, sid)
    if body.active and not s.active:
        _new_name(db, TlStation, loc, s.name, s.id)
    if s.active != body.active:
        s.active, s.updated_at, s.updated_by_name = body.active, utcnow(), tl.name_of(user)
        audit(db, user, "update", "temperature_station", s.id,
              f"Temperature Log: {s.name} {'turned back on' if body.active else 'deactivated'}", location_id=loc.id)
        tl.refresh_today(db, loc, utcnow())
    db.commit()
    return station_out(s)


# ----------------------------------------------------------------------------- settings

class SettingsIn(In):
    location_id: str
    times: list[str]
    names: list[str]
    window: int = Field(30, ge=10, le=180)
    owner_red: bool = False
    repair_days: int = Field(3, ge=1, le=30)


def settings_out(st) -> dict:
    return {"times": st.times, "names": st.names, "window": st.window, "recheck": st.recheck,
            "owner_red": bool(st.owner_red), "repair_days": st.repair_days,
            "updated_by_name": st.updated_by_name}


@router.get("/settings")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    st = tl.settings(db, loc.id)
    db.commit()
    return settings_out(st)


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager sets the three reading times and their window (SOP 6)."""
    loc, _ = _mgr(db, user, body.location_id)
    st = tl.settings(db, loc.id)
    try:
        times, names = tl.check_times(body.times, body.names)
    except tl.TlError as e:
        _fail(e)
    old = settings_out(st)
    st.times, st.names, st.window = times, names, body.window
    st.owner_red, st.repair_days = body.owner_red, body.repair_days
    st.updated_at, st.updated_by_name = utcnow(), tl.name_of(user)
    new = settings_out(st)
    keys = [k for k in old if k in SettingsIn.model_fields and old[k] != new[k]]
    if keys:
        audit(db, user, "update", "temperature_settings", loc.id, "Temperature Log settings changed",
              old={k: old[k] for k in keys}, new={k: new[k] for k in keys}, location_id=loc.id)
    tl.refresh_today(db, loc, utcnow())
    db.commit()
    return new


# ----------------------------------------------------------------------------- duties

class DutyIn(In):
    location_id: str
    slot: int = Field(ge=0, le=2)
    weekdays: list[int]
    user_id: str | None = None
    unit_ids: list[str] = []
    station_ids: list[str] = []


@router.get("/duties")
def duties(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    st = tl.settings(db, loc.id)
    rows = {(d.slot, d.weekday): d for d in db.scalars(select(TlDuty).where(TlDuty.location_id == loc.id))}
    people = tl.people_for(db, loc.id)
    out = []
    for slot in range(3):
        days = []
        for wd in range(7):
            d = rows.get((slot, wd))
            who = db.get(User, d.user_id) if d and d.user_id else None
            days.append({"weekday": wd, "user_id": d.user_id if d else None,
                         "user_name": tl.name_of(who) if who else "",
                         "unit_ids": d.unit_ids if d else [], "station_ids": d.station_ids if d else []})
        out.append({"slot": slot, "name": st.names[slot], "time": st.times[slot], "days": days})
    db.commit()
    return {"slots": out, "people": [{"id": p.id, "name": tl.name_of(p), "role": p.role} for p in people],
            "units": [{"id": u.id, "name": u.name} for u in tl.active_units(db, loc.id)],
            "stations": [{"id": s.id, "name": s.name} for s in tl.active_stations(db, loc.id)]}


@router.put("/duties")
def set_duties(body: DutyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who does a reading time on the chosen days, and which units and stations (SOP 6.3)."""
    loc, _ = _mgr(db, user, body.location_id)
    _need(bool(body.weekdays) and all(0 <= d <= 6 for d in body.weekdays), "Choose the days", 422)
    units = {u.id for u in tl.active_units(db, loc.id)}
    stations = {s.id for s in tl.active_stations(db, loc.id)}
    unit_ids = [i for i in dict.fromkeys(body.unit_ids) if i in units]
    station_ids = [i for i in dict.fromkeys(body.station_ids) if i in stations]
    who = None
    if body.user_id:
        who = next((p for p in tl.people_for(db, loc.id) if p.id == body.user_id), None)
        _need(bool(who), "That person does not work at this location", 422)
        _need(bool(unit_ids or station_ids), "Choose the units and stations they check", 422)
    for wd in sorted(set(body.weekdays)):
        d = db.scalar(select(TlDuty).where(TlDuty.location_id == loc.id, TlDuty.slot == body.slot,
                                           TlDuty.weekday == wd))
        if not who:
            if d:
                db.delete(d)
            continue
        if not d:
            d = TlDuty(location_id=loc.id, slot=body.slot, weekday=wd)
            db.add(d)
        d.user_id, d.unit_ids, d.station_ids, d.updated_at = who.id, unit_ids, station_ids, utcnow()
    st = tl.settings(db, loc.id)
    days = ", ".join(tl.DAY_NAMES[d] for d in sorted(set(body.weekdays)))
    audit(db, user, "update", "temperature_duty", loc.id,
          f"Temperature Log: {st.names[body.slot]} on {days}: "
          + (f"{tl.name_of(who)}, {len(unit_ids)} units, {len(station_ids)} stations" if who else "no one"),
          location_id=loc.id)
    db.flush()
    tl.refresh_today(db, loc, utcnow())
    db.commit()
    return duties(body.location_id, user, db)


# ----------------------------------------------------------------------------- rounds

def _round(db: Session, loc: Location, rid: str) -> TlRound:
    r = db.get(TlRound, rid)
    _need(bool(r) and r.location_id == loc.id, "Reading time not found", 404)
    return r


@router.get("/rounds/{rid}")
def get_round(rid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    r = _round(db, loc, rid)
    out = round_out(db, loc, r, user, role, utcnow())
    if tl.manages(role):
        out["people"] = [{"id": p.id, "name": tl.name_of(p)} for p in tl.people_for(db, loc.id)]
    out["rechecks"] = [x for x in _rechecks(db, loc, user, role, utcnow()) if x["round_id"] == r.id]
    return out


class ReassignIn(In):
    location_id: str
    user_id: str


@router.post("/rounds/{rid}/reassign")
def reassign(rid: str, body: ReassignIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Someone is away: the manager gives the reading time to someone else for that day."""
    loc, _ = _mgr(db, user, body.location_id)
    r = _round(db, loc, rid)
    who = next((p for p in tl.people_for(db, loc.id) if p.id == body.user_id), None)
    _need(bool(who), "That person does not work at this location", 422)
    old = r.user_name or "no one"
    r.user_id, r.user_name, r.reassigned_by_name = who.id, tl.name_of(who), tl.name_of(user)
    audit(db, user, "update", "temperature_round", r.id,
          f"Temperature Log: {r.name} on {r.day:%b %d} moved from {old} to {r.user_name}", location_id=loc.id)
    tl.tell(db, loc, [who], "assigned", f"You do the {r.name.lower()} temperature readings today at "
            f"{clock(loc, r.due_at)}.", tl.link(loc.id), key=f"tl-assigned:{r.id}:{who.id}", skip=user.id)
    db.commit()
    return round_out(db, loc, r, user, "manager", utcnow())


class NoteIn(In):
    location_id: str
    text: str = Field(min_length=1, max_length=1000)


def _note(user: User, text: str) -> dict:
    return {"text": text, "by": tl.name_of(user), "at": utcnow().isoformat()}


@router.post("/rounds/{rid}/note")
def round_note(rid: str, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager's comment and action on a Missed reading (SOP 13.1)."""
    loc, role = _mgr(db, user, body.location_id)
    r = _round(db, loc, rid)
    r.notes = list(r.notes or []) + [_note(user, body.text)]
    db.commit()
    return round_out(db, loc, r, user, role, utcnow())


# ----------------------------------------------------------------------------- readings

class ReadingIn(In):
    location_id: str
    round_id: str | None = None
    item_id: str | None = None
    recheck_of: str | None = None
    value: str | float
    comment: str = Field("", max_length=2000)
    tag: str = ""
    photos: list[str] = []


@router.post("/readings")
def add_reading(body: ReadingIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A reading or sanitizer test, stamped by the system with the person, date and time. It
    cannot be changed afterwards (only corrected by a manager)."""
    loc, role = _ctx(db, user, body.location_id)
    now = utcnow()
    st = tl.settings(db, loc.id)
    orig = None
    if body.recheck_of:
        orig = db.get(TlReading, body.recheck_of)
        _need(bool(orig) and orig.location_id == loc.id, "Reading not found", 404)
        _need(tl.manages(role) or orig.by_id == user.id, "This re-check is for the person who took the reading")
        _need(not orig.rechecked_by, "This reading was already checked again", 409)
        r = db.get(TlRound, orig.round_id) if orig.round_id else None
        item, item_id = orig.item, orig.item_id
    else:
        r = _round(db, loc, body.round_id or "")
        _need(tl.may_enter(role, user, r), f"This reading time is {r.user_name}'s. Ask the manager to move it to you.")
        _need(now >= r.due_at - tl.EARLY, f"The {r.name.lower()} reading opens at {clock(loc, r.due_at - tl.EARLY)}", 409)
        _need(now <= r.closes_at + tl.LATE_LIMIT, "This reading time is too long ago: readings cannot be back-dated", 409)
        item_id = body.item_id or ""
        _need(item_id in (r.unit_ids or []) + (r.station_ids or []), "That unit is not on this reading time", 422)
        _need(item_id not in tl.first_readings(db, r), "This one is already done. A manager can correct it.", 409)
        item = "unit" if item_id in (r.unit_ids or []) else "station"
    if item == "unit":
        thing = db.get(TlUnit, item_id)
        lim = tl.limits_for(st, thing) if thing else None
        parse = tl.parse_temp
    else:
        thing = db.get(TlStation, item_id)
        lim = tl.station_limits(thing) if thing else None
        parse = tl.parse_ppm
    _need(bool(thing) and thing.active, "This unit or station is no longer in use", 409)
    try:
        value = parse(body.value)
    except tl.TlError as e:
        _fail(e)
    colour = tl.colour_of(value, lim)
    late = bool(r and not orig and now > r.closes_at)
    comment = body.comment.strip()
    tag = body.tag if body.tag in tl.TAGS else ""
    if colour == "red" and not comment:
        _fail(tl.TlError("Danger: write the action you took (for example adjusted the setting, moved "
                         "the product, called for repair) before saving" if item == "unit" else
                         "Danger: remix or adjust the sanitizer, then write what you did before saving"))
    if colour == "yellow" and not comment:
        _fail(tl.TlError("Warning: check the lid, door or drawer is fully closed and write a comment "
                         "before saving" if item == "unit" else
                         "Warning: remix or adjust the sanitizer and write what you did before saving"))
    if late and not comment:
        _fail(tl.TlError("This reading is late: write a comment on why before saving"))
    if tag == "repair" and not comment:
        _fail(tl.TlError("Write what needs repair"))
    photos = _use_files(db, body.photos, loc, "reading")
    x = TlReading(brand_id=loc.brand_id, location_id=loc.id, round_id=r.id if r else None,
                  day=(r.day if r else business_day(loc, now)), item=item, item_id=item_id,
                  item_name=thing.name, value=value, colour=colour, limits=lim, late=late,
                  recheck_of=orig.id if orig else None, comment=comment, tag=tag, photos=photos,
                  by_id=user.id, by_name=tl.name_of(user), at=now, corrections=[], notes=[])
    if item == "unit" and colour == "yellow":
        x.recheck_due_at = now + timedelta(minutes=st.recheck or 30)   # SOP 5.3
    elif item == "station" and colour != "green":
        x.recheck_due_at = now                                         # SOP 9.5: test again
    db.add(x)
    db.flush()
    if orig:
        orig.rechecked_by = x.id
    if tag == "repair":
        tl.add_repair(db, loc, x, user)
    tl.alert_reading(db, loc, x)
    db.commit()
    return reading_out(db, loc, x)


def _reading(db: Session, loc: Location, xid: str) -> TlReading:
    x = db.get(TlReading, xid)
    _need(bool(x) and x.location_id == loc.id, "Reading not found", 404)
    return x


@router.get("/readings/{xid}")
def get_reading(xid: str, location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, role = _ctx(db, user, location_id)
    x = _reading(db, loc, xid)
    out = reading_out(db, loc, x)
    chain = []
    nxt = x.rechecked_by
    while nxt and len(chain) < 10:
        y = db.get(TlReading, nxt)
        if not y:
            break
        chain.append(reading_out(db, loc, y))
        nxt = y.rechecked_by
    out["rechecks"] = chain
    out["may_recheck"] = bool(x.recheck_due_at and not x.rechecked_by and (tl.manages(role) or x.by_id == user.id))
    out["manages"] = tl.manages(role)
    if x.repair_id:
        rep = db.get(RepairItem, x.repair_id)
        out["repair"] = {"status": rep.status, "fixed_note": rep.fixed_note} if rep else None
    return out


class CorrectIn(In):
    location_id: str
    value: str | float
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/readings/{xid}/correct")
def correct(xid: str, body: CorrectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Only a manager corrects an entry, with a reason; the original value is kept (SOP 14)."""
    loc, _ = _mgr(db, user, body.location_id)
    x = _reading(db, loc, xid)
    try:
        value = (tl.parse_temp if x.item == "unit" else tl.parse_ppm)(body.value)
    except tl.TlError as e:
        _fail(e)
    _need(value != x.value, "That is the same value", 422)
    colour = tl.colour_of(value, x.limits or {})
    entry = {"from": x.value, "to": value, "colour_from": x.colour, "colour_to": colour,
             "reason": body.reason, "by": tl.name_of(user), "at": utcnow().isoformat(),
             "when": _when(loc, utcnow())}
    x.corrections = list(x.corrections or []) + [entry]
    old_text = tl.show_value(x)
    x.value, x.colour = value, colour
    if colour == "green" and x.recheck_due_at and not x.rechecked_by:
        x.recheck_due_at = None  # the right value is safe: no need to take it again
    audit(db, user, "update", "temperature_reading", x.id,
          f"Temperature Log: {x.item_name} corrected from {old_text} to {tl.show_value(x)}: {body.reason}"[:300],
          old={"value": entry["from"], "colour": entry["colour_from"]}, new={"value": value, "colour": colour},
          location_id=loc.id)
    db.commit()
    return reading_out(db, loc, x)


@router.post("/readings/{xid}/note")
def reading_note(xid: str, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The manager's follow-up on a yellow, red or late reading (SOP 13.1)."""
    loc, _ = _mgr(db, user, body.location_id)
    x = _reading(db, loc, xid)
    x.notes = list(x.notes or []) + [_note(user, body.text)]
    db.commit()
    return reading_out(db, loc, x)


# ----------------------------------------------------------------------------- records

def _range(loc: Location, start: str, end: str) -> tuple[date, date]:
    today = business_day(loc, utcnow())
    try:
        d2 = date.fromisoformat(end) if end else today
        d1 = date.fromisoformat(start) if start else d2 - timedelta(days=6)
    except ValueError:
        _fail(ValueError("Dates are like 2026-05-31"))
    d1 = max(d1, today - timedelta(days=tl.KEEP_DAYS))
    _need(d1 <= d2, "The first date must be before the last", 422)
    return d1, min(d2, today)


def _entries(db: Session, loc: Location, d1: date, d2: date, items: set | None, colour: str = "") -> list[dict]:
    """Readings and Missed entries, newest first."""
    now = utcnow()
    out = []
    q = select(TlReading).where(TlReading.location_id == loc.id, TlReading.day >= d1, TlReading.day <= d2)
    for x in db.scalars(q):
        if items is not None and x.item_id not in items:
            continue
        if colour in ("green", "yellow", "red") and x.colour != colour:
            continue
        if colour == "late" and not x.late:
            continue
        if colour == "missed":
            continue
        e = reading_out(db, loc, x, now)
        e.update(kind="reading", sort=_iso(x.at))
        out.append(e)
    if colour in ("", "missed"):
        for r in db.scalars(select(TlRound).where(TlRound.location_id == loc.id, TlRound.day >= d1,
                                                  TlRound.day <= d2, TlRound.closes_at <= now)):
            gone = tl.round_state(db, r, now)["missed"]
            names = _names(db, r)
            for i in gone:
                if items is not None and i not in items:
                    continue
                name, kind = names.get(i, ("(removed)", "unit"))
                out.append({"kind": "missed", "id": f"{r.id}:{i}", "round_id": r.id, "item": kind,
                            "item_id": i, "item_name": name, "day": r.day.isoformat(),
                            "at": clock(loc, r.due_at), "when": _when(loc, r.due_at),
                            "round_name": r.name, "user_name": r.user_name, "notes": r.notes or [],
                            "sort": _iso(r.due_at)})
    out.sort(key=lambda e: e["sort"], reverse=True)
    return out


@router.get("/records")
def records(location_id: str, start: str = "", end: str = "", item_id: str = "", colour: str = "",
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 10: the 90-day record, read-only, filtered by unit, date and colour."""
    loc, _ = _mgr(db, user, location_id)
    d1, d2 = _range(loc, start, end)
    rows = _entries(db, loc, d1, d2, {item_id} if item_id else None, colour)
    units = db.scalars(select(TlUnit).where(TlUnit.location_id == loc.id).order_by(TlUnit.name))
    stations = db.scalars(select(TlStation).where(TlStation.location_id == loc.id).order_by(TlStation.name))
    return {"start": d1.isoformat(), "end": d2.isoformat(), "entries": rows[:1500], "more": len(rows) > 1500,
            "items": [{"id": u.id, "name": u.name, "item": "unit", "active": u.active} for u in units]
            + [{"id": s.id, "name": s.name, "item": "station", "active": s.active} for s in stations],
            "oldest": (business_day(loc, utcnow()) - timedelta(days=tl.KEEP_DAYS)).isoformat()}


# ----------------------------------------------------------------------------- the Repair List

def _repair_files(db: Session, ids: list) -> list[dict]:
    out = []
    for f in ids or []:
        if db.get(TlFile, f):
            out.append({"id": f, "url": _file_url(f)})
        elif db.get(ClFile, f):
            out.append({"id": f, "url": f"/api/cleaning/files/{f}"})
    return out


def repair_out(db: Session, r: RepairItem, loc: Location) -> dict:
    from ..cleaning import recommended
    x = db.get(TlReading, r.source_id) if r.source == "temperature" else None
    return {"id": r.id, "what": r.what, "note": r.note, "status": r.status, "photos": r.photos or [],
            "problem_type": r.problem_type or tl.REPAIR_KIND, "calls": r.calls or [],
            "created": _when(loc, r.created_at), "days_open": (utcnow() - r.created_at).days,
            "created_by_name": r.created_by_name, "reading": reading_out(db, loc, x) if x else None,
            "fixed": _when(loc, r.fixed_at), "fixed_by_name": r.fixed_by_name, "fixed_note": r.fixed_note,
            "fixed_photos": _repair_files(db, r.fixed_photos),
            "company": recommended(db, loc, r.problem_type or tl.REPAIR_KIND)}


@router.get("/repairs")
def repairs(location_id: str, status: str = "open", user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """The Repair List items from the Temperature Log (the same list as the Checklist's and the
    Cleaning Schedule's)."""
    loc, _ = _mgr(db, user, location_id)
    q = select(RepairItem).where(RepairItem.location_id == loc.id, RepairItem.source == "temperature")
    if status in ("open", "fixed"):
        q = q.where(RepairItem.status == status)
    return {"repairs": [repair_out(db, r, loc) for r in db.scalars(q.order_by(RepairItem.created_at.desc()).limit(300))],
            "problem_types": PROBLEMS}


def _repair(db: Session, loc: Location, rid: str) -> RepairItem:
    r = db.get(RepairItem, rid)
    _need(bool(r) and r.location_id == loc.id and r.source == "temperature", "Repair not found", 404)
    return r


class CallIn(In):
    location_id: str
    company: str = Field(min_length=1, max_length=200)
    note: str = Field("", max_length=1000)


@router.post("/repairs/{rid}/call")
def record_call(rid: str, body: CallIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, body.location_id)
    r = _repair(db, loc, rid)
    _need(r.status == "open", "This repair is already resolved", 409)
    r.calls = list(r.calls or []) + [{"company": body.company, "note": body.note, "by": tl.name_of(user),
                                      "at": utcnow().isoformat(), "when": _when(loc, utcnow())}]
    audit(db, user, "update", "repair", r.id, f"Called {body.company} about \"{r.what[:80]}\"", location_id=loc.id)
    db.commit()
    return repair_out(db, r, loc)


class ResolveIn(In):
    location_id: str
    note: str = Field(min_length=1, max_length=1000)
    files: list[str] = []


@router.post("/repairs/{rid}/resolve")
def resolve(rid: str, body: ResolveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 8.4: resolved with a comment and a photo (the service report or invoice)."""
    loc, _ = _mgr(db, user, body.location_id)
    r = _repair(db, loc, rid)
    _need(r.status == "open", "This repair is already resolved", 409)
    files = _use_files(db, body.files, loc, "report")
    _need(bool(files), "Add a photo of the service report or invoice", 422)
    r.fixed_photos = files
    r.status, r.fixed_at, r.fixed_by_name, r.fixed_note = "fixed", utcnow(), tl.name_of(user), body.note
    audit(db, user, "update", "repair", r.id, f"Repair \"{r.what[:80]}\" resolved: {body.note}", location_id=loc.id)
    db.commit()
    return repair_out(db, r, loc)


@router.get("/repairs/{rid}/photos/{pid}")
def repair_photo(rid: str, pid: str, location_id: str, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    r = _repair(db, loc, rid)
    p = db.get(Photo, pid) if pid in (r.photos or []) else None
    _need(bool(p), "No photo", 404)
    return Response(p.content, media_type=p.content_type, headers={"Cache-Control": "private, max-age=86400"})


# ----------------------------------------------------------------------------- the Food Inspector Report

class ReportIn(In):
    location_id: str
    start: str
    end: str
    item_ids: list[str] = []


def _report_pdf(db: Session, loc: Location, d1: date, d2: date, items: list, entries: list,
                repairs_: list, by: str) -> bytes:
    pdf = _pdf(f"Temperature Log - {loc.name}", f"{loc.name}, {loc.city}. Records from {d1:%b %d, %Y} "
               f"to {d2:%b %d, %Y}. Prepared by {by} on {local_now(loc, utcnow()):%b %d, %Y} at {clock(loc, utcnow())}.",
               landscape=True)
    photos = []
    for it in items:
        pdf.set_font("helvetica", "B", 11)
        pdf.ln(2)
        pdf.cell(0, 7, pdf_text(f"{it['name']} - {it['what']}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", size=8)
        pdf.cell(0, 5, pdf_text(it["limits"]), new_x="LMARGIN", new_y="NEXT")
        rows = []
        for e in sorted((e for e in entries if e["item_id"] == it["id"]), key=lambda e: e["sort"]):
            if e["kind"] == "missed":
                rows.append([e["day"], e["at"], "MISSED", "-", e["user_name"] or "no one assigned",
                             f"{e['round_name']} reading not entered"
                             + "".join(f"\nManager: {n['text']} ({n['by']})" for n in e["notes"]), "-"])
                continue
            fixes = "".join(f"\nCorrected from {c['from']} to {c['to']} by {c['by']}: {c['reason']}"
                            for c in e["corrections"])
            notes = "".join(f"\nManager: {n['text']} ({n['by']})" for n in e["notes"])
            status = e["colour_word"].upper() + (" - LATE" if e["late"] else "") + \
                (" - re-check" if e["recheck_of"] else "")
            rows.append([e["day"], e["at"], status, e["value_text"], e["by_name"],
                         (f"[{e['tag_name']}] " if e["tag_name"] else "") + e["comment"] + fixes + notes,
                         str(len(e["photos"])) if e["photos"] else "-"])
            for p in e["photos"]:
                photos.append((f"{it['name']}, {e['day']} {e['at']}", p["id"]))
        if rows:
            _table(pdf, ["Date", "Time", "Colour", "Value", "Recorded by", "Comment, corrections and follow-up",
                         "Photos"], rows, [24, 18, 34, 18, 34, 112, 14], 7.5)
        else:
            pdf.cell(0, 6, "No readings in these dates.", new_x="LMARGIN", new_y="NEXT")
    pdf.add_page()
    pdf.set_font("helvetica", "B", 11)
    pdf.cell(0, 7, "Repair List items", new_x="LMARGIN", new_y="NEXT")
    if repairs_:
        _table(pdf, ["Opened", "What", "Status", "Resolved"], [
            [r["created"], r["what"], "Resolved" if r["status"] == "fixed" else "Open",
             f"{r['fixed']} by {r['fixed_by_name']}: {r['fixed_note']}" if r["status"] == "fixed" else "-"]
            for r in repairs_], [34, 120, 20, 80], 7.5)
    else:
        pdf.set_font("helvetica", size=9)
        pdf.cell(0, 6, "None in these dates.", new_x="LMARGIN", new_y="NEXT")
    if photos:
        pdf.add_page()
        pdf.set_font("helvetica", "B", 11)
        pdf.cell(0, 7, "Photos", new_x="LMARGIN", new_y="NEXT")
        x0, y, col = pdf.l_margin, pdf.get_y() + 2, 0
        for label, fid in photos[:60]:
            f = db.get(TlFile, fid)
            if not f:
                continue
            if y + 70 > pdf.h - 18:
                pdf.add_page()
                y, col = pdf.t_margin, 0
            x = x0 + col * 64
            try:
                pdf.image(io.BytesIO(f.content), x=x, y=y, w=60, h=50, keep_aspect_ratio=True)
            except Exception:  # noqa: BLE001 (a photo the PDF cannot use is left out)
                continue
            pdf.set_xy(x, y + 51)
            pdf.set_font("helvetica", size=7)
            pdf.cell(60, 4, pdf_text(label))
            col += 1
            if col == 4:
                col, y = 0, y + 62
    return bytes(pdf.output())


@router.post("/report")
def report(body: ReportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 11: the PDF for a food inspector (up to the full 90 days); each one is logged."""
    loc, _ = _mgr(db, user, body.location_id)
    d1, d2 = _range(loc, body.start, body.end)
    units = list(db.scalars(select(TlUnit).where(TlUnit.location_id == loc.id).order_by(TlUnit.name)))
    stations = list(db.scalars(select(TlStation).where(TlStation.location_id == loc.id).order_by(TlStation.name)))
    st = tl.settings(db, loc.id)
    want = set(body.item_ids) if body.item_ids else None
    items = [{"id": u.id, "name": u.name, "what": f"{tl.types_of(st).get(u.type, u.type)}, {tl.COLD[u.cold].lower()}",
              "limits": tl.range_text(tl.limits_for(st, u))} for u in units if want is None or u.id in want]
    items += [{"id": s.id, "name": s.name, "what": f"Sanitizer station: {tl.STATION_KINDS.get(s.kind, s.kind)}"
               + (f", {s.sanitizer}" if s.sanitizer else ""), "limits": tl.range_text(tl.station_limits(s))}
              for s in stations if want is None or s.id in want]
    _need(bool(items), "Choose at least one unit or station", 422)
    ids = {i["id"] for i in items}
    entries = _entries(db, loc, d1, d2, ids)
    reps = [repair_out(db, r, loc) for r in db.scalars(
        select(RepairItem).where(RepairItem.location_id == loc.id, RepairItem.source == "temperature")
        .order_by(RepairItem.created_at))]
    reps = [r for r in reps if r["reading"] and r["reading"]["item_id"] in ids
            and d1.isoformat() <= r["reading"]["day"] <= d2.isoformat()]
    data = _report_pdf(db, loc, d1, d2, items, entries, reps, tl.name_of(user))
    n = sum(1 for e in entries if e["kind"] == "reading")
    db.add(TlReport(location_id=loc.id, by_id=user.id, by_name=tl.name_of(user), at=utcnow(),
                    date_from=d1, date_to=d2, items=len(items), readings=n))
    audit(db, user, "export", "temperature_report", loc.id,
          f"Temperature Log: Food Inspector Report {d1:%b %d} to {d2:%b %d} ({len(items)} units and stations)",
          location_id=loc.id)
    db.commit()
    name = f"temperature-log-{loc.name}-{d1}-to-{d2}.pdf".replace(" ", "-").lower()
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/reports")
def report_log(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _mgr(db, user, location_id)
    return [{"id": r.id, "by_name": r.by_name, "when": _when(loc, r.at), "start": r.date_from.isoformat(),
             "end": r.date_to.isoformat(), "items": r.items, "readings": r.readings}
            for r in db.scalars(select(TlReport).where(TlReport.location_id == loc.id)
                                .order_by(TlReport.at.desc()).limit(100))]


# ----------------------------------------------------------------------------- alerts

@router.get("/alerts")
def alerts(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, location_id)
    return [notices.notice_out(n, user) for n in notices.notices_for(db, user, tl.MODULE, location_id=loc.id)]


class ReadIn(In):
    location_id: str
    ids: list[int] | None = None


@router.post("/alerts/read")
def read_alerts(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    loc, _ = _ctx(db, user, body.location_id)
    return {"read": notices.mark_read(db, user, tl.MODULE, body.ids, location_id=loc.id)}
