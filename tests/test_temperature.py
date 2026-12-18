"""Temperature Log (SOP - Temperature Log Module, sections 1 to 17). The tests run on their own
clock: a Wednesday a week or two ahead, 8:00 AM in Calgary. Made-up people only."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import checklist as ck
from app import temperature as tl
from app.db import SessionLocal
from app.models import AuditLog, Notice, RepairItem, TlFile, TlReading, TlReport, TlRound
from app.routers import checklist as ckr
from app.routers import temperature as tlr
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

T = "/api/temperature"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300
EDM = ck.zone(type("AB", (), {"province": "AB"}))


def at(day: date, h: int, m: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=EDM).astimezone(timezone.utc) \
        .replace(tzinfo=None)


@pytest.fixture()
def clock(monkeypatch):
    today = datetime.now(EDM).date()
    day = today + timedelta(days=7 + (2 - today.weekday()) % 7)  # a Wednesday
    state = {"day": day, "now": at(day, 8, 0)}
    fake = lambda: state["now"]  # noqa: E731
    for mod in (ck, ckr, tl, tlr):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        assert turn_on(client, auth, loc, module="temperature_log").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth, "clock": clock}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"], b["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("staff2", "staff", "ria@example.com", [a["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def post(client, h, path, body, ok=200, loc=None, shop=None):
    r = client.post(f"{T}/{path}", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json()


def setup(client, shop):
    """A line cooler, a walk-in freezer and the dish sink; Sam does the opening reading on
    Wednesdays."""
    a, m = shop["a"], shop["mgr"]
    cooler = post(client, m, "units", {"location_id": a, "name": "Line Cooler 1", "type": "line_cooler",
                                       "cold": "cooler"})
    freezer = post(client, m, "units", {"location_id": a, "name": "Back Walk-in Freezer",
                                        "type": "walk_in_freezer", "cold": "freezer"})
    sink = post(client, m, "stations", {"location_id": a, "name": "Dish sink", "kind": "sink",
                                        "sanitizer": "Quat"})
    r = client.put(f"{T}/duties", headers=m, json={"location_id": a, "slot": 0, "weekdays": [2],
                                                   "user_id": shop["ids"]["sam"],
                                                   "unit_ids": [cooler["id"], freezer["id"]],
                                                   "station_ids": [sink["id"]]})
    assert r.status_code == 200, r.text
    return cooler, freezer, sink


def home(client, h, shop, loc="a"):
    r = client.get(f"{T}/home?location_id={shop[loc]}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def read(client, h, shop, rnd, item, value, ok=200, **kw):
    r = client.post(f"{T}/readings", headers=h, json={"location_id": shop["a"], "round_id": rnd,
                                                      "item_id": item, "value": value, **kw})
    assert r.status_code == ok, r.text
    return r.json()


def sweep():
    with SessionLocal() as db:
        tl.sweep(db)


def notices_of(kind):
    with SessionLocal() as db:
        return list(db.scalars(select(Notice).where(Notice.module == tl.MODULE, Notice.kind == kind)))


def test_colours_follow_the_sop():
    cooler, freezer = tl.DEFAULT_RANGES["cooler"], tl.DEFAULT_RANGES["freezer"]
    c = {"kind": "temp", **cooler}
    assert [tl.colour_of(v, c) for v in (0.0, 3.9, 4.0, 4.1, -0.1)] == ["green", "green", "yellow", "red", "yellow"]
    f = {"kind": "temp", **freezer}
    assert [tl.colour_of(v, f) for v in (-25.0, -18.0, -17.9, -15.0, -14.9)] == \
        ["green", "green", "yellow", "yellow", "red"]
    p = {"kind": "ppm", "safe": 200, "warn": 150}
    assert [tl.colour_of(v, p) for v in (200, 400, 199, 150, 149)] == ["green", "green", "yellow", "yellow", "red"]
    for bad in ("3.55", "abc", "", "4,25"):
        with pytest.raises(tl.TlError):
            tl.parse_temp(bad)
    assert tl.parse_temp("-18") == -18.0 and tl.parse_temp("3,5") == 3.5


def test_setup_and_who_may_change_what(client, shop):
    a = shop["a"]
    assert client.post(f"{T}/units", headers=shop["staff"], json={"location_id": a, "name": "X"}).status_code == 403
    cooler, freezer, sink = setup(client, shop)
    assert cooler["limits_text"].startswith("Safe 0.0 to 3.9 °C")
    assert freezer["limits_text"].startswith("Safe -18.0 °C or colder")
    assert sink["safe_ppm"] == 200 and sink["warn_ppm"] == 150
    # a custom type
    t = post(client, shop["mgr"], "types", {"location_id": a, "name": "Bar fridge"})
    post(client, shop["mgr"], "units", {"location_id": a, "name": "Bar fridge 1", "type": t["key"], "cold": "cooler"})
    # ranges are the owner's
    body = {"location_id": a, "type": "walk_in_freezer", "cold": "freezer", "green_max": "-20",
            "yellow_max": "-16"}
    assert client.put(f"{T}/ranges", headers=shop["mgr"], json=body).status_code == 403
    r = client.put(f"{T}/ranges", headers=shop["owner"], json=body)
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["ranges"] if x["type"] == "walk_in_freezer" and x["cold"] == "freezer")
    assert row["custom"] and row["green_max"] == -20.0
    bad = {**body, "green_max": "-10", "yellow_max": "-16"}
    assert client.put(f"{T}/ranges", headers=shop["owner"], json=bad).status_code == 422
    # the safe level of a station: the owner
    edit = {"location_id": a, "name": "Dish sink", "kind": "sink", "safe_ppm": 300, "warn_ppm": 250}
    assert client.put(f"{T}/stations/{sink['id']}", headers=shop["mgr"], json=edit).status_code == 403
    assert client.put(f"{T}/stations/{sink['id']}", headers=shop["owner"], json=edit).json()["safe_ppm"] == 300
    # deactivated, not deleted
    post(client, shop["mgr"], f"units/{cooler['id']}/active", {"location_id": a, "active": False})
    units = client.get(f"{T}/units?location_id={a}", headers=shop["mgr"]).json()
    assert next(u for u in units if u["id"] == cooler["id"])["active"] is False
    # the other location sees none of it, and the change is logged
    assert client.get(f"{T}/units?location_id={shop['b']}", headers=shop["owner"]).json() == []
    assert client.get(f"{T}/units?location_id={shop['b']}", headers=shop["mgr"]).status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.entity == "temperature_unit"))


def test_my_duties_readings_colours_and_alerts(client, shop):
    cooler, freezer, sink = setup(client, shop)
    h = home(client, shop["staff"], shop)
    assert [r["name"] for r in h["mine"]] == ["Opening"]
    rnd = h["mine"][0]
    assert rnd["time"] == "8:00 AM" and rnd["closes"] == "8:30 AM" and rnd["may_enter"]
    assert {i["name"] for i in rnd["items"]} == {"Line Cooler 1", "Back Walk-in Freezer", "Dish sink"}
    # the other staff member has no duty, and cannot do Sam's
    assert home(client, shop["staff2"], shop)["mine"] == []
    read(client, shop["staff2"], shop, rnd["id"], cooler["id"], "3.0", ok=403)
    # one decimal only
    read(client, shop["staff"], shop, rnd["id"], cooler["id"], "3.55", ok=422)
    # yellow needs a comment, then a re-check in 30 minutes
    r = client.post(f"{T}/readings", headers=shop["staff"], json={"location_id": shop["a"], "round_id": rnd["id"],
                                                                 "item_id": cooler["id"], "value": "4.0"})
    assert r.status_code == 422 and "closed" in r.json()["detail"]
    x = read(client, shop["staff"], shop, rnd["id"], cooler["id"], "4.0", comment="Door was open after delivery")
    assert x["colour"] == "yellow" and x["colour_word"] == "Warning" and x["recheck_due"] == "8:30 AM"
    assert x["by_name"] and x["at"] == "8:00 AM"
    read(client, shop["staff"], shop, rnd["id"], cooler["id"], "3.0", ok=409)  # already done
    # red needs the action taken; the manager is told right away
    read(client, shop["staff"], shop, rnd["id"], freezer["id"], "-10.0", ok=422)
    red = read(client, shop["staff"], shop, rnd["id"], freezer["id"], "-10.0", comment="Moved product, called repair")
    assert red["colour"] == "red" and not red["recheck_due"]
    assert {n.kind for n in notices_of("unit_red")} == {"unit_red"}
    assert notices_of("unit_yellow")
    # sanitizer: red tells the manager, test again now
    s = read(client, shop["staff"], shop, rnd["id"], sink["id"], "100", comment="Remixed")
    assert s["colour"] == "red" and s["recheck_now"]
    assert notices_of("station_red")
    read(client, shop["staff"], shop, rnd["id"], sink["id"], "3.5", ok=409)
    # the re-checks show on My Duties; the sanitizer one at once
    h = home(client, shop["staff"], shop)
    assert {c["item_name"] for c in h["rechecks"]} == {"Line Cooler 1", "Dish sink"}
    again = client.post(f"{T}/readings", headers=shop["staff"], json={
        "location_id": shop["a"], "recheck_of": s["id"], "value": "200"})
    assert again.status_code == 200 and again.json()["colour"] == "green"
    assert h["mine"][0]["state"] == "done"
    # 30 minutes later the system reminds Sam to re-check the cooler
    shop["clock"]["now"] += timedelta(minutes=31)
    sweep()
    assert [n.user_id for n in notices_of("recheck")] == [shop["ids"]["sam"]]
    c = client.post(f"{T}/readings", headers=shop["staff"], json={"location_id": shop["a"], "recheck_of": x["id"],
                                                                 "value": "3.2"}).json()
    assert c["colour"] == "green" and c["recheck_of"] == x["id"]
    full = client.get(f"{T}/readings/{x['id']}?location_id={shop['a']}", headers=shop["staff"]).json()
    assert [y["value"] for y in full["rechecks"]] == [3.2]


def test_missed_late_and_reassign(client, shop):
    cooler, freezer, sink = setup(client, shop)
    rnd = home(client, shop["staff"], shop)["mine"][0]
    read(client, shop["staff"], shop, rnd["id"], cooler["id"], "2.0")
    # the window closes at 8:30: the rest are Missed and the manager is told
    shop["clock"]["now"] += timedelta(minutes=31)
    sweep()
    msg = notices_of("missed")
    assert len(msg) == 1 and "Back Walk-in Freezer" in msg[0].message and "Dish sink" in msg[0].message
    b = home(client, shop["mgr"], shop)
    assert b["counts"]["missed"] == 2 and b["board"][0]["state"] == "missed"
    # still entered later, as Late, with a comment; never back-dated
    read(client, shop["staff"], shop, rnd["id"], freezer["id"], "-19.0", ok=422)
    late = read(client, shop["staff"], shop, rnd["id"], freezer["id"], "-19.0", comment="Power outage, paper record")
    assert late["late"] and late["at"] == "8:31 AM"
    # the manager's follow-up on the missed one
    post(client, shop["mgr"], f"rounds/{rnd['id']}/note", {"location_id": shop["a"], "text": "Talked to Sam"})
    # someone away: the middle-of-the-day reading goes to Ria for today
    mid = next(r for r in b["board"] if r["slot"] == 1)
    assert mid["user_name"] == ""  # no duty set: anyone at the location can do it
    post(client, shop["staff"], f"rounds/{mid['id']}/reassign", {"location_id": shop["a"],
                                                                "user_id": shop["ids"]["ria"]}, ok=403)
    post(client, shop["mgr"], f"rounds/{mid['id']}/reassign", {"location_id": shop["a"], "user_id": shop["ids"]["ria"]})
    assert [r["name"] for r in home(client, shop["staff2"], shop)["mine"]] == ["Middle of the day"]
    assert notices_of("assigned")[0].user_id == shop["ids"]["ria"]
    # too early for the middle of the day reading (it is 8:31; the reading is at 2 PM)
    read(client, shop["staff2"], shop, mid["id"], cooler["id"], "2.0", ok=409)


def test_corrections_keep_the_original(client, shop):
    cooler, *_ = setup(client, shop)
    rnd = home(client, shop["staff"], shop)["mine"][0]
    x = read(client, shop["staff"], shop, rnd["id"], cooler["id"], "5.0", comment="Adjusted the setting")
    body = {"location_id": shop["a"], "value": "3.0", "reason": "Typed 5 for 3"}
    assert client.post(f"{T}/readings/{x['id']}/correct", headers=shop["staff"], json=body).status_code == 403
    assert client.post(f"{T}/readings/{x['id']}/correct", headers=shop["mgr"],
                       json={**body, "reason": ""}).status_code == 422
    y = post(client, shop["mgr"], f"readings/{x['id']}/correct", body)
    assert y["colour"] == "green" and y["corrections"][0]["from"] == 5.0 and y["corrections"][0]["colour_from"] == "red"
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.entity == "temperature_reading"))
        assert log.old == {"value": 5.0, "colour": "red"}


def test_repair_list_and_photos(client, shop):
    cooler, *_ = setup(client, shop)
    rnd = home(client, shop["staff"], shop)["mine"][0]
    r = client.post(f"{T}/files?kind=reading&location_id={shop['a']}",
                    headers={**shop["staff"], "Content-Type": "image/jpeg"}, content=JPEG)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert client.get(f"{T}/files/{pid}", headers=shop["mgr"]).status_code == 200
    x = read(client, shop["staff"], shop, rnd["id"], cooler["id"], "6.0", comment="Fan is not running",
             tag="repair", photos=[pid])
    assert x["tag_name"] == "Repair needed" and x["repair_id"] and len(x["photos"]) == 1
    reps = client.get(f"{T}/repairs?location_id={shop['a']}", headers=shop["mgr"]).json()["repairs"]
    assert len(reps) == 1 and reps[0]["status"] == "open" and reps[0]["reading"]["value"] == 6.0
    assert client.get(f"{T}/repairs?location_id={shop['a']}", headers=shop["staff"]).status_code == 403
    # still open after 3 days: the manager and the owner
    shop["clock"]["now"] += timedelta(days=3, hours=1)
    sweep()
    late = notices_of("repair_late")
    assert {n.user_id for n in late} == {shop["ids"]["mgr"], shop["ids"]["own"]}
    # resolved with a comment and a photo of the invoice
    rid = reps[0]["id"]
    assert client.post(f"{T}/repairs/{rid}/resolve", headers=shop["mgr"],
                       json={"location_id": shop["a"], "note": "Fan replaced"}).status_code == 422
    f = client.post(f"{T}/files?kind=report&location_id={shop['a']}",
                    headers={**shop["mgr"], "Content-Type": "image/jpeg"}, content=JPEG).json()["id"]
    done = post(client, shop["mgr"], f"repairs/{rid}/resolve", {"location_id": shop["a"], "note": "Fan replaced",
                                                                "files": [f]})
    assert done["status"] == "fixed" and done["fixed_photos"][0]["url"].startswith("/api/temperature/files/")


def test_records_report_and_overview(client, shop):
    cooler, freezer, sink = setup(client, shop)
    rnd = home(client, shop["staff"], shop)["mine"][0]
    read(client, shop["staff"], shop, rnd["id"], cooler["id"], "4.0", comment="Lid open")
    read(client, shop["staff"], shop, rnd["id"], sink["id"], "200")
    shop["clock"]["now"] += timedelta(minutes=40)
    rec = client.get(f"{T}/records?location_id={shop['a']}", headers=shop["mgr"]).json()
    kinds = [(e["kind"], e["item_name"]) for e in rec["entries"]]
    assert ("missed", "Back Walk-in Freezer") in kinds and ("reading", "Line Cooler 1") in kinds
    only = client.get(f"{T}/records?location_id={shop['a']}&colour=yellow", headers=shop["mgr"]).json()["entries"]
    assert [e["item_name"] for e in only] == ["Line Cooler 1"]
    by_unit = client.get(f"{T}/records?location_id={shop['a']}&item_id={sink['id']}", headers=shop["mgr"]).json()
    assert {e["item_name"] for e in by_unit["entries"]} == {"Dish sink"}
    assert client.get(f"{T}/records?location_id={shop['a']}", headers=shop["staff"]).status_code == 403
    # the Food Inspector Report: a PDF, and each one is logged
    body = {"location_id": shop["a"], "start": (shop["clock"]["day"] - timedelta(days=89)).isoformat(),
            "end": shop["clock"]["day"].isoformat(), "item_ids": []}
    assert client.post(f"{T}/report", headers=shop["staff"], json=body).status_code == 403
    r = client.post(f"{T}/report", headers=shop["mgr"], json=body)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    log = client.get(f"{T}/reports?location_id={shop['a']}", headers=shop["mgr"]).json()
    assert len(log) == 1 and log[0]["readings"] == 2
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.entity == "temperature_report"))
    # owners and Corporate: every location
    ov = client.get(f"{T}/overview", headers=shop["owner"]).json()["locations"]
    a = next(x for x in ov if x["id"] == shop["a"])
    assert a["today"]["yellow"] == 1 and a["today"]["missed"] == 1 and len(ov) == 2
    assert client.get(f"{T}/overview", headers=shop["mgr"]).status_code == 403
    assert client.get(f"{T}/overview", headers=shop["admin"]).status_code == 200


def test_times_can_change_and_ninety_days_are_kept(client, shop):
    cooler, *_ = setup(client, shop)
    a = shop["a"]
    bad = {"location_id": a, "times": ["14:00", "08:00", "21:00"], "names": ["A", "B", "C"]}
    assert client.put(f"{T}/settings", headers=shop["mgr"], json=bad).status_code == 422
    ok = {"location_id": a, "times": ["07:30", "13:00", "22:00"], "names": ["Open", "Lunch", "Close"], "window": 30}
    assert client.put(f"{T}/settings", headers=shop["mgr"], json=ok).status_code == 200
    h = home(client, shop["mgr"], shop)
    assert [(r["name"], r["time"]) for r in h["board"]] == [("Open", "7:30 AM"), ("Lunch", "1:00 PM"),
                                                            ("Close", "10:00 PM")]
    rnd = home(client, shop["staff"], shop)["mine"][0]
    read(client, shop["staff"], shop, rnd["id"], cooler["id"], "2.0")
    # 91 days later the reading and its round are gone; recent ones stay
    shop["clock"]["now"] += timedelta(days=92)
    with SessionLocal() as db:
        db.add(TlFile(brand_id="x", location_id=a, kind="reading", used=False, content_type="image/jpeg",
                      size=1, content=b"1", created_at=shop["clock"]["now"] - timedelta(days=3)))
        db.commit()
        tl.purge(db, shop["clock"]["now"])
        assert db.scalar(select(TlReading)) is None
        assert db.scalar(select(TlRound).where(TlRound.day == shop["clock"]["day"])) is None
        assert db.scalar(select(TlFile)) is None
        assert db.scalar(select(TlReport)) is None


def test_off_and_other_roles(client, shop, auth):
    a = shop["a"]
    # turned off: nothing
    assert turn_on(client, auth, a, on=False, module="temperature_log").status_code == 200
    assert client.get(f"{T}/home?location_id={a}", headers=shop["mgr"]).status_code == 404
    st = client.get(f"{T}/status", headers=shop["mgr"]).json()
    assert st["locations"] == []
    with SessionLocal() as db:
        assert not db.scalar(select(RepairItem))


def test_first_set_up_late_in_the_day_follows_the_new_times(client, shop):
    """Set up at 10 AM: the 8 AM reading made when the first unit was added was never open, so
    it moves to the new time, and picks up the units added after it and the duty."""
    shop["clock"]["now"] = at(shop["clock"]["day"], 10, 0)
    cooler, freezer, sink = setup(client, shop)
    ok = {"location_id": shop["a"], "times": ["09:55", "14:00", "21:00"],
          "names": ["Opening", "Middle of the day", "Closing"], "window": 30}
    assert client.put(f"{T}/settings", headers=shop["mgr"], json=ok).status_code == 200
    mine = home(client, shop["staff"], shop)["mine"]
    assert mine and mine[0]["time"] == "9:55 AM"
    assert {i["id"] for i in mine[0]["items"]} == {cooler["id"], freezer["id"], sink["id"]}
    # once a window was really open and closed, changing the times leaves it as missed
    shop["clock"]["now"] = at(shop["clock"]["day"], 10, 40)
    ok["times"] = ["10:50", "14:00", "21:00"]
    assert client.put(f"{T}/settings", headers=shop["mgr"], json=ok).status_code == 200
    board = home(client, shop["mgr"], shop)["board"]
    assert board[0]["time"] == "9:55 AM" and board[0]["state"] == "missed"


def test_correcting_to_safe_ends_the_recheck_and_names_stay_clear(client, shop):
    cooler, freezer, sink = setup(client, shop)
    rnd = home(client, shop["staff"], shop)["mine"][0]
    x = read(client, shop["staff"], shop, rnd["id"], sink["id"], "180", comment="Remixed")
    assert client.get(f"{T}/readings/{x['id']}?location_id={shop['a']}", headers=shop["staff"]).json()["may_recheck"]
    post(client, shop["mgr"], f"readings/{x['id']}/correct", {"location_id": shop["a"], "value": "210",
                                                              "reason": "Read the strip wrong"})
    assert not client.get(f"{T}/readings/{x['id']}?location_id={shop['a']}", headers=shop["staff"]).json()["may_recheck"]
    assert home(client, shop["mgr"], shop)["rechecks"] == []
    # two active units never share a name; a deactivated one can be replaced by a new one
    a, m = shop["a"], shop["mgr"]
    same = {"location_id": a, "name": "line cooler 1", "type": "line_cooler", "cold": "cooler"}
    assert client.post(f"{T}/units", headers=m, json=same).status_code == 409
    assert client.post(f"{T}/stations", headers=m, json={"location_id": a, "name": "Dish Sink", "kind": "sink",
                                                         "sanitizer": "Quat"}).status_code == 409
    post(client, m, f"units/{cooler['id']}/active", {"location_id": a, "active": False})
    new = post(client, m, "units", same)
    assert client.post(f"{T}/units/{cooler['id']}/active", headers=m,
                       json={"location_id": a, "active": True}).status_code == 409
    assert client.put(f"{T}/units/{new['id']}", headers=m, json={**same, "name": "Back Walk-in Freezer",
                                                                 "type": "walk_in_freezer", "cold": "freezer"}).status_code == 409


def test_hot_holding_is_safe_at_60_or_hotter(client, shop):
    h = {"kind": "hot", **tl.DEFAULT_RANGES["hot"]}
    assert [tl.colour_of(v, h) for v in (60.0, 74.5, 59.9, 40.0)] == ["green", "green", "red", "red"]
    assert tl.range_text(h) == "Safe 60.0 °C or hotter; danger below 60.0 °C"
    assert tl.parse_temp("85.5") == 85.5
    cooler, freezer, sink = setup(client, shop)
    a, m = shop["a"], shop["mgr"]
    steam = post(client, m, "units", {"location_id": a, "name": "Steam Table (chili)", "type": "steam_table",
                                      "cold": "hot"})
    assert steam["limits"]["kind"] == "hot" and "60.0 °C or hotter" in steam["limits_text"]
    r = client.put(f"{T}/duties", headers=m, json={"location_id": a, "slot": 0, "weekdays": [2],
                                                   "user_id": shop["ids"]["sam"],
                                                   "unit_ids": [cooler["id"], freezer["id"], steam["id"]],
                                                   "station_ids": [sink["id"]]})
    assert r.status_code == 200, r.text
    rnd = home(client, shop["staff"], shop)["mine"][0]
    assert "Steam Table (chili)" in {i["name"] for i in rnd["items"]}
    x = read(client, shop["staff"], shop, rnd["id"], steam["id"], "55.0", comment="Heater is not working",
             tag="repair")
    assert x["colour"] == "red"
    with SessionLocal() as db:
        rep = db.scalar(select(RepairItem).where(RepairItem.source_id == x["id"]))
        assert rep and rep.problem_type == "Equipment repair"
    # The owner adds a warning band (57 to below 60); a manager cannot.
    body = {"location_id": a, "type": "steam_table", "cold": "hot", "green_min": "60", "yellow_min": "57"}
    assert client.put(f"{T}/ranges", headers=m, json=body).status_code == 403
    out = client.put(f"{T}/ranges", headers=shop["owner"], json=body).json()["ranges"]
    row = next(x for x in out if x["type"] == "steam_table" and x["cold"] == "hot")
    assert row["custom"] and row["text"] == "Safe 60.0 °C or hotter; warning 57.0 to below 60.0 °C; danger below 57.0 °C"
    bad = {**body, "yellow_min": "62"}
    assert client.put(f"{T}/ranges", headers=shop["owner"], json=bad).status_code == 422
