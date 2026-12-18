"""Temperature Log rules (Phase 1 Task Management), following SOP - Temperature Log Module,
sections 1 to 17. Readings are typed in by hand: there are no connected devices (no Bluetooth
probe thermometers, temperature or humidity sensors, or label printers).

Who can do what:
- staff and supervisors: enter the readings and sanitizer tests of the reading times given to
  them (or of a reading time nobody was given), with comments, tags and photos;
- managers: units, sanitizer stations, the three reading times and their window, duties,
  moving a duty to someone else for one day, every reading, corrections with a reason, notes,
  the Repair List and the Food Inspector Report;
- owners: everything a manager does, the temperature ranges by equipment type, the safe level
  of a sanitizer station, and the dashboard of all their locations;
- Corporate (admins): every location, as an owner.
Everything is kept a rolling 90 days and cleared daily. The system stamps every time; nobody
can back-date, and nobody deletes a reading.
"""
import logging
import os
import re
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import notices
from .checklist import (at_local, business_day, clock, managers_of, methods_for, owners_of,
                        parse_hhmm, people_at)
from .deps import is_admin, my_location_ids
from .models import (Location, LocationModule, Photo, RepairItem, TlDuty, TlFile, TlReading,
                     TlReport, TlRound, TlSettings, TlStation, TlUnit, User, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.temperature")

MODULE = "temperature_log"
KEEP_DAYS = 90
MAX_PHOTOS = 4
MAX_FILE_BYTES = 4 * 1024 * 1024
ROLE_NAMES = {"admin": "Corporate", "owner": "Owner", "manager": "Manager",
              "supervisor": "Supervisor", "staff": "Staff"}
# SOP 4: the kinds of unit. Each is a cooler or a freezer by default; the manager marks it.
TYPES = {"single_door": ("Single door cooler", "cooler"),
         "double_door": ("Double door cooler", "cooler"),
         "line_cooler": ("Line cooler", "cooler"),
         "chef_base": ("Chef base drawer", "cooler"),
         "walk_in_cooler": ("Walk-in cooler", "cooler"),
         "chest_freezer": ("Chest freezer", "freezer"),
         "walk_in_freezer": ("Walk-in freezer", "freezer"),
         # Hot holding (food kept hot for service; not cooking temperatures)
         "steam_table": ("Steam table or hot well", "hot"),
         "hot_cabinet": ("Hot holding cabinet", "hot"),
         "heat_lamp": ("Heat lamp or hot pass", "hot"),
         "soup_warmer": ("Soup or sauce warmer", "hot")}
COLD = {"cooler": "Cooler", "freezer": "Freezer", "hot": "Hot holding"}
# SOP 5: green from green_min (none: no lower limit) up to green_max; yellow up to yellow_max
# and below green_min; red above yellow_max. All °C, one decimal.
DEFAULT_RANGES = {"cooler": {"green_min": 0.0, "green_max": 3.9, "yellow_max": 4.0},
                  "freezer": {"green_min": None, "green_max": -18.0, "yellow_max": -15.0},
                  # Hot holding: safe at green_min or hotter; warning from yellow_min up to it;
                  # danger below yellow_min. Food kept hot is held at 60 °C or hotter.
                  "hot": {"green_min": 60.0, "yellow_min": 60.0}}
STATION_KINDS = {"sink": "Three-compartment sink", "bucket": "Sanitizer bucket",
                 "spray": "Spray bottle", "dish_machine": "Dish machine", "other": "Other"}
SAFE_PPM, WARN_PPM = 200, 150           # SOP 9: 200 ppm safe; 150 to below 200 yellow
TAGS = {"repair": "Repair needed", "proof": "Proof", "corrective": "Corrective action",
        "other": "Other"}
COLOURS = {"green": "Safe", "yellow": "Warning", "red": "Danger"}
DEFAULT_TIMES = ["08:00", "14:00", "21:00"]
DEFAULT_NAMES = ["Opening", "Middle of the day", "Closing"]
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
LATE_LIMIT = timedelta(hours=36)        # a missed reading can still go in as Late this long
EARLY = timedelta(minutes=30)           # a reading time opens this long before its time
REPAIR_KIND = "Refrigeration"           # the Login Vault problem type for coolers and freezers


class TlError(ValueError):
    """Something the person can fix (shown as it is)."""


# ----------------------------------------------------------------------------- who

def location_ids(db: Session, user: User) -> list[str]:
    if not role_may_use(user, MODULE) or user.role in ("accountant", "social_media", "inspector"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_admin(user):
        return "admin"
    return user.role if user.role in ROLE_NAMES else None


def manages(role: str | None) -> bool:
    return role in ("admin", "owner", "manager")


def oversees(role: str | None) -> bool:
    """Ranges, safe levels and the all-locations dashboard: the owner and Corporate."""
    return role in ("admin", "owner")


def name_of(user: User | None) -> str:
    return (user.name or user.email) if user else ""


def text(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


# ----------------------------------------------------------------------------- settings

def settings(db: Session, location_id: str) -> TlSettings:
    st = db.get(TlSettings, location_id)
    if not st:
        st = TlSettings(location_id=location_id, times=list(DEFAULT_TIMES), names=list(DEFAULT_NAMES),
                        window=30, recheck=30, ranges={}, custom_types=[], owner_red=False,
                        repair_days=3)
        db.add(st)
        db.flush()
    return st


def types_of(st: TlSettings) -> dict:
    """type key -> name (the SOP's kinds, then the location's own)."""
    out = {k: v[0] for k, v in TYPES.items()}
    for t in st.custom_types or []:
        out[t["key"]] = t["name"]
    return out


def range_key(type_: str, cold: str) -> str:
    return f"{type_}:{cold}"


def limits_for(st: TlSettings, unit: TlUnit) -> dict:
    r = (st.ranges or {}).get(range_key(unit.type, unit.cold)) or DEFAULT_RANGES[unit.cold]
    return {"kind": "hot" if unit.cold == "hot" else "temp", **r}


def clean_range(raw: dict, cold: str = "cooler") -> dict:
    """An owner's range, checked."""
    if cold == "hot":
        safe = parse_temp(raw.get("green_min"))
        warn = raw.get("yellow_min")
        warn = safe if warn in (None, "") else parse_temp(warn)
        if warn > safe:
            raise TlError("The warning limit must be at or below the lowest safe temperature")
        return {"green_min": safe, "yellow_min": warn}
    def num(k, required=True):
        v = raw.get(k)
        if v in (None, "") and not required:
            return None
        return parse_temp(v)
    out = {"green_min": num("green_min", False), "green_max": num("green_max"),
           "yellow_max": num("yellow_max")}
    if out["green_min"] is not None and out["green_min"] > out["green_max"]:
        raise TlError("The lowest safe temperature must be below the highest safe temperature")
    if out["yellow_max"] < out["green_max"]:
        raise TlError("The warning limit must be at or above the highest safe temperature")
    return out


def range_text(lim: dict) -> str:
    if lim.get("kind") == "ppm":
        return (f"Safe {lim['safe']} ppm or higher; warning {lim['warn']} to below {lim['safe']} ppm; "
                f"danger below {lim['warn']} ppm")
    if lim.get("kind") == "hot":
        lo, ye = lim["green_min"], lim.get("yellow_min", lim["green_min"])
        warn = f"; warning {ye:.1f} to below {lo:.1f} °C" if ye < lo else ""
        return f"Safe {lo:.1f} °C or hotter{warn}; danger below {ye:.1f} °C"
    lo, hi, ye = lim.get("green_min"), lim["green_max"], lim["yellow_max"]
    safe = f"{lo:.1f} to {hi:.1f} °C" if lo is not None else f"{hi:.1f} °C or colder"
    warn = f"above {hi:.1f} up to {ye:.1f} °C" + (f", or below {lo:.1f} °C" if lo is not None else "")
    return f"Safe {safe}; warning {warn}; danger above {ye:.1f} °C"


# ----------------------------------------------------------------------------- values and colours

def parse_temp(v) -> float:
    """°C as a number with one decimal at most (SOP 5.2)."""
    s = str(v if v is not None else "").strip().replace(",", ".").replace("−", "-")
    if not re.fullmatch(r"[-+]?\d{1,3}(\.\d)?", s):
        raise TlError("Enter the temperature as a number with one decimal, like 3.5 or -18.0")
    f = round(float(s), 1)
    if not -60 <= f <= 120:
        raise TlError("That temperature looks wrong: check it again")
    return f


def parse_ppm(v) -> float:
    s = str(v if v is not None else "").strip()
    if not re.fullmatch(r"\d{1,4}", s):
        raise TlError("Enter the test strip result in ppm, as a whole number like 200")
    f = float(int(s))
    if f > 2000:
        raise TlError("That result looks wrong: check the strip again")
    return f


def colour_of(value: float, lim: dict) -> str:
    if lim.get("kind") == "ppm":
        return "green" if value >= lim["safe"] else "yellow" if value >= lim["warn"] else "red"
    if lim.get("kind") == "hot":
        return ("green" if value >= lim["green_min"] else
                "yellow" if value >= lim.get("yellow_min", lim["green_min"]) else "red")
    if value > lim["yellow_max"]:
        return "red"
    if value > lim["green_max"]:
        return "yellow"
    if lim.get("green_min") is not None and value < lim["green_min"]:
        return "yellow"
    return "green"


def station_limits(s: TlStation) -> dict:
    return {"kind": "ppm", "safe": s.safe_ppm or SAFE_PPM, "warn": s.warn_ppm or WARN_PPM}


def show_value(r: TlReading) -> str:
    return f"{r.value:.0f} ppm" if r.item == "station" else f"{r.value:.1f} °C"


# ----------------------------------------------------------------------------- rounds

def active_units(db: Session, location_id: str) -> list[TlUnit]:
    return list(db.scalars(select(TlUnit).where(TlUnit.location_id == location_id,
                                                TlUnit.active.is_(True)).order_by(TlUnit.name)))


def active_stations(db: Session, location_id: str) -> list[TlStation]:
    return list(db.scalars(select(TlStation).where(TlStation.location_id == location_id,
                                                   TlStation.active.is_(True)).order_by(TlStation.name)))


def round_times(loc: Location, st: TlSettings, day: date, slot: int) -> tuple[datetime, datetime]:
    due = at_local(loc, day, st.times[slot])
    return due, due + timedelta(minutes=st.window or 30)


def _round_from_duty(db: Session, loc: Location, r: TlRound, duty: TlDuty | None) -> None:
    units = {u.id for u in active_units(db, loc.id)}
    stations = {s.id for s in active_stations(db, loc.id)}
    who = db.get(User, duty.user_id) if duty and duty.user_id else None
    if who and not who.active:
        who = None
    if duty and (duty.unit_ids or duty.station_ids):
        r.unit_ids = [i for i in duty.unit_ids or [] if i in units]
        r.station_ids = [i for i in duty.station_ids or [] if i in stations]
    else:
        r.unit_ids, r.station_ids = sorted(units), sorted(stations)
    r.user_id, r.user_name = (who.id, name_of(who)) if who else (None, "")


def ensure_rounds(db: Session, loc: Location, day: date) -> int:
    """The day's three reading times (once each), from the duties of that day of the week."""
    st = settings(db, loc.id)
    have = set(db.scalars(select(TlRound.slot).where(TlRound.location_id == loc.id, TlRound.day == day)))
    made = 0
    for slot in range(len(st.times or [])):
        if slot in have:
            continue
        duty = db.scalar(select(TlDuty).where(TlDuty.location_id == loc.id, TlDuty.slot == slot,
                                              TlDuty.weekday == day.weekday()))
        due, closes = round_times(loc, st, day, slot)
        r = TlRound(brand_id=loc.brand_id, location_id=loc.id, day=day, slot=slot,
                    name=(st.names or DEFAULT_NAMES)[slot], due_at=due, closes_at=closes, notes=[],
                    created_at=utcnow())
        _round_from_duty(db, loc, r, duty)
        if not r.unit_ids and not r.station_ids:
            continue  # nothing set up yet
        db.add(r)
        made += 1
    if made:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
    return made


def first_readings(db: Session, r: TlRound) -> dict[str, TlReading]:
    """item id -> the reading of the round (not the re-checks)."""
    out = {}
    for x in db.scalars(select(TlReading).where(TlReading.round_id == r.id, TlReading.recheck_of.is_(None))
                        .order_by(TlReading.at)):
        out.setdefault(x.item_id, x)
    return out


def has_readings(db: Session, r: TlRound) -> bool:
    return bool(db.scalar(select(TlReading.id).where(TlReading.round_id == r.id).limit(1)))


def refresh_today(db: Session, loc: Location, now: datetime) -> None:
    """After the times, duties, units or stations change: today's reading times that have not
    started yet follow the new set-up."""
    st = settings(db, loc.id)
    day = business_day(loc, now)
    for r in db.scalars(select(TlRound).where(TlRound.location_id == loc.id, TlRound.day == day)):
        if r.slot >= len(st.times) or has_readings(db, r):
            continue
        # a window that already closed stays on the record as missed, unless it was only made
        # after it had closed (e.g. the first set-up of the day), so it was never really open
        if r.closes_at <= now and r.created_at < r.closes_at:
            continue
        r.due_at, r.closes_at = round_times(loc, st, day, r.slot)
        r.name = st.names[r.slot]
        if not r.reassigned_by_name:
            duty = db.scalar(select(TlDuty).where(TlDuty.location_id == loc.id, TlDuty.slot == r.slot,
                                                  TlDuty.weekday == day.weekday()))
            _round_from_duty(db, loc, r, duty)
    ensure_rounds(db, loc, day)


def item_state(r: TlRound, reading: TlReading | None, now: datetime) -> str:
    if reading:
        return "late" if reading.late else reading.colour
    if now >= r.closes_at:
        return "missed"
    if now >= r.due_at - EARLY:
        return "due"
    return "upcoming"


def round_state(db: Session, r: TlRound, now: datetime) -> dict:
    got = first_readings(db, r)
    items = list(r.unit_ids or []) + list(r.station_ids or [])
    done = sum(1 for i in items if i in got)
    if items and done == len(items):
        state = "done"
    elif now >= r.closes_at:
        state = "missed"
    elif now >= r.due_at - EARLY:
        state = "due"
    else:
        state = "upcoming"
    return {"state": state, "done": done, "total": len(items),
            "missed": [i for i in items if i not in got] if now >= r.closes_at else []}


def may_enter(role: str | None, user: User, r: TlRound) -> bool:
    return manages(role) or not r.user_id or r.user_id == user.id


# ----------------------------------------------------------------------------- telling people

def tell(db: Session, loc: Location, users: list, kind: str, message: str, link: str = "",
         key: str | None = None, skip: str | None = None) -> None:
    """In the app always; by email and text as the person (or the Checklist settings of the
    location) chose. The caller commits."""
    for u in users:
        if not u or not u.active or u.id == skip:
            continue
        how = methods_for(db, u, loc.id)
        notices.notify(db, MODULE, loc.brand_id, loc.id, [u], kind, message, link=link, key=key,
                       email="email" in how, text="text" in how,
                       subject=f"Temperature Log: {message[:80]}")


def link(location_id: str, page: str = "", item: str = "") -> str:
    return "/".join(x for x in ("temperature-log", location_id, page, item) if x)


def alert_reading(db: Session, loc: Location, x: TlReading) -> None:
    """SOP 12: red temperature: the manager right away (and the owner if chosen); yellow
    temperature: the manager; sanitizer red: the manager."""
    if x.colour == "green" or (x.item == "station" and x.colour != "red"):
        return
    st = settings(db, loc.id)
    word = COLOURS[x.colour]
    what = "Sanitizer" if x.item == "station" else "Temperature"
    msg = (f"{what} {word.lower()}: {x.item_name} {show_value(x)} at {clock(loc, x.at)} "
           f"({x.by_name}). {x.comment}")[:400]
    people = {u.id: u for u in managers_of(db, loc.id)}
    if x.colour == "red" and x.item == "unit" and st.owner_red:
        people.update({u.id: u for u in owners_of(db, loc.id)})
    tell(db, loc, list(people.values()), f"{x.item}_{x.colour}", msg, link(loc.id, "reading", x.id),
         key=f"tl-reading:{x.id}", skip=x.by_id)


HOT_TIP = ("Stir the food, check the lid and the heat, and take the reading again. Food below the safe "
           "temperature is reheated or thrown out, as your food safety plan says.")


def is_hot(db: Session, x: TlReading) -> bool:
    if x.item != "unit":
        return False
    u = db.get(TlUnit, x.item_id)
    return bool(u) and u.cold == "hot"


# ----------------------------------------------------------------------------- repairs

def to_photo(db: Session, f: TlFile, location_id: str) -> str | None:
    """A copy in the shared photo table, so the Checklist's Repair List shows it too."""
    if not f or not f.content_type.startswith("image/"):
        return None
    p = Photo(location_id=location_id, content_type=f.content_type, content=f.content,
              created_by=f.created_by, purpose="temperature")
    db.add(p)
    db.flush()
    return p.id


def add_repair(db: Session, loc: Location, x: TlReading, by: User) -> RepairItem:
    """A reading tagged Repair needed goes on the Repair List, status Open (SOP 8.3)."""
    photos = [pid for pid in (to_photo(db, db.get(TlFile, f), loc.id) for f in x.photos or []) if pid]
    r = RepairItem(brand_id=loc.brand_id, location_id=loc.id, source="temperature", source_id=x.id,
                   source_key=f"temperature:{x.id}", source_name="Temperature Log reading",
                   what=f"{x.item_name}: {x.comment}"[:300],
                   note=f"Reading {show_value(x)} ({COLOURS[x.colour]}) on {x.day:%b %d} at {clock(loc, x.at)}.",
                   photos=photos, status="open", created_by=by.id, created_by_name=name_of(by),
                   problem_type=REPAIR_KIND if x.item == "unit" and not is_hot(db, x) else "Equipment repair",
                   calls=[], fixed_photos=[], created_at=utcnow())
    db.add(r)
    db.flush()
    x.repair_id = r.id
    tell(db, loc, managers_of(db, loc.id), "repair",
         f"Repair needed: {x.item_name}. {x.comment}"[:300], link(loc.id, "repairs"),
         key=f"tl-repair:{r.id}", skip=by.id)
    return r


# ----------------------------------------------------------------------------- the sweep

def _missed(db: Session, loc: Location, now: datetime) -> None:
    for r in db.scalars(select(TlRound).where(TlRound.location_id == loc.id,
                                              TlRound.closes_at <= now,
                                              TlRound.closes_at > now - timedelta(days=1),
                                              TlRound.missed_alerted_at.is_(None))):
        r.missed_alerted_at = now
        gone = round_state(db, r, now)["missed"]
        if not gone:
            continue
        names = {u.id: u.name for u in db.scalars(select(TlUnit).where(TlUnit.id.in_(gone)))}
        names.update({s.id: s.name for s in db.scalars(select(TlStation).where(TlStation.id.in_(gone)))})
        what = ", ".join(names.get(i, "?") for i in gone)
        tell(db, loc, managers_of(db, loc.id), "missed",
             f"Missed: the {r.name.lower()} reading ({r.user_name or 'no one assigned'}) at "
             f"{clock(loc, r.due_at)}: {what}"[:400], link(loc.id), key=f"tl-missed:{r.id}")


def _rechecks(db: Session, loc: Location, now: datetime) -> None:
    """SOP 5.3: a yellow reading is taken again after 30 minutes; the system reminds."""
    for x in db.scalars(select(TlReading).where(TlReading.location_id == loc.id,
                                                TlReading.recheck_due_at <= now,
                                                TlReading.recheck_due_at > now - timedelta(days=1),
                                                TlReading.rechecked_by.is_(None),
                                                TlReading.recheck_reminded_at.is_(None))):
        x.recheck_reminded_at = now
        who = db.get(User, x.by_id) if x.by_id else None
        tip = ("Remix or adjust the sanitizer and test again." if x.item == "station" else
               HOT_TIP if is_hot(db, x) else
               "Check the lid, door or drawer is fully closed and take the reading again.")
        tell(db, loc, [who] if who and who.active else managers_of(db, loc.id), "recheck",
             f"Re-check now: {x.item_name} was {show_value(x)} ({COLOURS[x.colour]}) at "
             f"{clock(loc, x.at)}. {tip}", link(loc.id, "reading", x.id), key=f"tl-recheck:{x.id}")


def _repair_alerts(db: Session, loc: Location, st: TlSettings, now: datetime) -> None:
    """A repair still Open after the set days (3 by default): the manager and the owner."""
    days = max(1, st.repair_days or 3)
    for r in db.scalars(select(RepairItem).where(
            RepairItem.location_id == loc.id, RepairItem.status == "open",
            RepairItem.source == "temperature",
            RepairItem.created_at < now - timedelta(days=days),
            RepairItem.late_alerted_at.is_(None))):
        r.late_alerted_at = now
        people = {u.id: u for u in managers_of(db, loc.id) + owners_of(db, loc.id)}
        tell(db, loc, list(people.values()), "repair_late",
             f"Repair still open after {days} days: {r.what[:160]}", link(loc.id, "repairs"),
             key=f"tl-repair-late:{r.id}")


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    loc_ids = list(db.scalars(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))))
    for loc in (db.get(Location, i) for i in loc_ids):
        if not loc or loc.archived:
            continue
        try:
            ensure_rounds(db, loc, business_day(loc, now))
            _missed(db, loc, now)
            _rechecks(db, loc, now)
            _repair_alerts(db, loc, settings(db, loc.id), now)
            db.commit()
        except IntegrityError:
            db.rollback()
        except Exception:  # noqa: BLE001 (one location must not stop the others)
            db.rollback()
            log.exception("Temperature Log sweep failed for a location")
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """SOP 10: a rolling 90 days. Older readings, sanitizer results, comments, photos,
    corrections and resolved Repair List items are removed daily. A repair still open stays."""
    now = now or utcnow()
    cutoff = now - timedelta(days=KEEP_DAYS)
    old_day = cutoff.date() - timedelta(days=1)
    open_repairs = set(db.scalars(select(RepairItem.source_id).where(
        RepairItem.status == "open", RepairItem.source == "temperature")))
    old = list(db.scalars(select(TlReading).where(TlReading.day < old_day).limit(2000)))
    file_ids = []
    gone = []
    for x in old:
        if x.id in open_repairs:
            continue
        file_ids += list(x.photos or [])
        gone.append(x.id)
    if gone:
        db.execute(delete(TlReading).where(TlReading.id.in_(gone)))
    db.execute(delete(TlRound).where(TlRound.day < old_day))
    for r in list(db.scalars(select(RepairItem).where(RepairItem.source == "temperature",
                                                      RepairItem.status == "fixed",
                                                      RepairItem.fixed_at < cutoff))):
        file_ids += list(r.fixed_photos or [])
        if r.photos:
            db.execute(delete(Photo).where(Photo.id.in_(r.photos), Photo.purpose == "temperature"))
        db.delete(r)
    if file_ids:
        db.execute(delete(TlFile).where(TlFile.id.in_(file_ids)))
    db.execute(delete(TlFile).where(TlFile.used.is_(False), TlFile.created_at < now - timedelta(days=2)))
    db.execute(delete(TlReport).where(TlReport.at < cutoff))
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return len(gone)


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("TL_AUTO_SWEEP", "1") == "0":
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
        log.exception("Temperature Log sweep failed")


def people_for(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("owner", "manager", "supervisor", "staff"))


def check_times(times: list, names: list) -> tuple[list, list]:
    if len(times or []) != 3 or len(names or []) != 3:
        raise TlError("Set the three reading times")
    out_t = []
    for t in times:
        try:
            parse_hhmm(str(t))
        except ValueError:
            raise TlError("Times are like 08:00 or 21:30")
        t = str(t).strip()
        out_t.append(t if len(t) == 5 else "0" + t)
    out_n = [text(n, 60) or DEFAULT_NAMES[i] for i, n in enumerate(names)]
    from .checklist import _night_order
    order = [_night_order(parse_hhmm(t)) for t in out_t]
    if not order[0] < order[1] < order[2]:
        raise TlError("Put the three reading times in order through the day")
    return out_t, out_n
