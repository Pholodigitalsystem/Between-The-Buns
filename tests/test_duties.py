"""Duty Board: the manager gives the day's duties to people by name, before the shift.
Made-up people and duties only."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import checklist as ck
from app import cleaning as cl
from app import prep_count as pc
from app import temperature as tl
from app.db import SessionLocal
from app.models import CkRun, ClJob, PcDuty, TlRound
from app.routers import checklist as ckr
from app.routers import cleaning as clr
from app.routers import duties as dr
from app.routers import prep_count as pcr
from app.routers import temperature as tlr
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

D = "/api/duties"


def at(day: date, h: int, m: int = 0, zone=None) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)


@pytest.fixture()
def clock(monkeypatch):
    from zoneinfo import ZoneInfo
    z = ZoneInfo("America/Edmonton")
    today = datetime.now(z).date()
    day = today + timedelta(days=7 + (2 - today.weekday()) % 7)  # a Wednesday
    state = {"day": day, "now": at(day, 6, 30, z)}
    fake = lambda: state["now"]  # noqa: E731
    for mod in (ck, ckr, cl, clr, tl, tlr, pc, pcr, dr):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for m in ("checklist", "cleaning", "temperature_log", "prep_count"):
        assert turn_on(client, auth, a["id"], module=m).status_code == 200
    assert turn_on(client, auth, b["id"], module="checklist").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth, "clock": clock}
    for key, role, email, locs in [("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sam", "staff", "sam@example.com", [a["id"]]),
                                   ("ria", "staff", "ria@example.com", [a["id"]]),
                                   ("pat", "staff", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def setup(client, shop):
    """Opening checklist (Sam, every day), a closing checklist nobody has, a fryer cleaning task
    (Sam), the opening temperatures (Sam on Wednesdays) and two prep categories."""
    a, m, sam = shop["a"], shop["mgr"], shop["ids"]["sam"]
    content = {"sections": [{"name": "Front", "tasks": [{"text": "Unlock the doors"}]}]}
    for name, kind, start, due in (("Opening checklist", "opening", "07:00", "10:30"),
                                   ("Closing checklist", "closing", "20:00", "22:00")):
        c = ok(client.post("/api/checklists/checklists", headers=m, json={
            "location_id": a, "name": name, "kind": kind, "days": list(range(7)), "start_time": start,
            "due_time": due, "content": content}))
        ok(client.post(f"/api/checklists/checklists/{c['id']}/publish", headers=m, json={"location_id": a}))
        if kind == "opening":
            ok(client.post("/api/checklists/assignments", headers=m, json={
                "location_id": a, "checklist_id": c["id"], "user_id": sam, "days": list(range(7)),
                "start_time": start, "due_time": due}))
    ok(client.post("/api/cleaning/tasks", headers=m, json={
        "location_id": a, "name": "Wipe the fryer", "repeat": "daily", "due_time": "15:00",
        "before_photo": "optional", "after_photo": "required", "assignee_id": sam}))
    cooler = ok(client.post("/api/temperature/units", headers=m, json={
        "location_id": a, "name": "Line Cooler 1", "type": "line_cooler", "cold": "cooler"}))
    ok(client.put("/api/temperature/duties", headers=m, json={
        "location_id": a, "slot": 0, "weekdays": [2], "user_id": sam, "unit_ids": [cooler["id"]]}))
    for name, cat in (("Ranch dressing", "Sauces"), ("Sliced tomato", "Produce")):
        ok(client.post("/api/prep-count/items", headers=m, json={
            "location_id": a, "name": name, "kind": "prep", "category": cat, "unit": "quarts",
            "shelf": "3 days", "pars": [4] * 7}))


def board(client, shop, h=None, day=None):
    q = f"{D}?location_id={shop['a']}" + (f"&day={day}" if day else "")
    return ok(client.get(q, headers=h or shop["mgr"]))


def by_title(b):
    return {d["title"]: d for d in b["duties"]}


def move(client, shop, key, who, h=None, code=200, **kw):
    body = {"location_id": shop["a"], "key": key, "user_id": shop["ids"][who] if who else None, **kw}
    return ok(client.post(f"{D}/move", headers=h or shop["mgr"], json=body), code)


def test_the_board_shows_everyone_and_every_duty_of_the_day(client, shop):
    setup(client, shop)
    b = board(client, shop)
    assert {p["name"] for p in b["people"]} >= {"Mgr", "Sam", "Ria"} and "Pat" not in {p["name"] for p in b["people"]}
    t = by_title(b)
    sam = shop["ids"]["sam"]
    assert t["Opening checklist"]["user_id"] == sam and t["Opening checklist"]["source"] == "checklist"
    assert t["Closing checklist"]["user_id"] is None and t["Closing checklist"]["needs_times"]
    assert t["Wipe the fryer"]["user_id"] == sam
    assert t["Opening temperatures"]["user_id"] == sam
    assert t["Prep: Sauces"]["user_id"] is None and t["Prep: Produce"]["user_id"] is None
    assert set(b["modules"]) == {"checklist", "cleaning", "temperature_log", "prep_count"}
    # Staff do not see the board; another location's manager neither
    assert client.get(f"{D}?location_id={shop['a']}", headers=shop["sam"]).status_code == 403
    assert client.get(f"{D}?location_id={shop['a']}", headers=shop["pat"]).status_code == 404


def test_dragging_a_duty_moves_it_in_its_own_module(client, shop):
    setup(client, shop)
    t = by_title(board(client, shop))
    ria, sam = shop["ids"]["ria"], shop["ids"]["sam"]
    for title in ("Opening checklist", "Wipe the fryer", "Opening temperatures", "Prep: Produce", "Prep: Sauces"):
        move(client, shop, t[title]["key"], "ria")
    move(client, shop, t["Closing checklist"]["key"], "sam", start_time="20:00", due_time="22:00")
    day = shop["clock"]["day"]
    with SessionLocal() as db:
        runs = {r.name: r for r in db.scalars(select(CkRun).where(CkRun.day == day))}
        assert runs["Opening checklist"].user_id == ria and runs["Closing checklist"].user_id == sam
        assert runs["Closing checklist"].assignment_id is None
        assert db.scalar(select(ClJob).where(ClJob.day == day)).user_id == ria
        assert db.scalar(select(TlRound).where(TlRound.day == day, TlRound.slot == 0)).user_id == ria
        assert {d.category: d.user_id for d in db.scalars(select(PcDuty).where(PcDuty.day == day))} == \
            {"Produce": ria, "Sauces": ria}
    t = by_title(board(client, shop))
    assert t["Closing checklist"]["one_off"] and t["Closing checklist"]["user_id"] == sam
    assert "Closing checklist" not in [d["title"] for d in board(client, shop)["duties"] if d["key"].startswith("checklist:new")]
    # Ria sees them in her own modules as usual
    mine = ok(client.get("/api/checklists/home?location_id=" + shop["a"], headers=shop["ria"]))
    assert "Opening checklist" in str(mine)
    # Back to nobody: only prep categories, board duties and one-off checklists
    move(client, shop, t["Prep: Sauces"]["key"], None)
    move(client, shop, t["Wipe the fryer"]["key"], None, code=422)
    move(client, shop, t["Opening checklist"]["key"], None, code=422)
    move(client, shop, t["Closing checklist"]["key"], None)
    t = by_title(board(client, shop))
    assert t["Prep: Sauces"]["user_id"] is None and t["Closing checklist"]["user_id"] is None
    # Only people of this location; only managers
    move(client, shop, t["Prep: Sauces"]["key"], "pat", code=422)
    move(client, shop, t["Prep: Sauces"]["key"], "ria", h=shop["sam"], code=403)
    # A new checklist for the day needs its times
    move(client, shop, t["Closing checklist"]["key"], "sam", due_time="99:00", code=422)


def test_board_duties_working_people_and_my_duties(client, shop):
    setup(client, shop)
    a = shop["a"]
    x = ok(client.post(f"{D}/custom", headers=shop["mgr"], json={
        "location_id": a, "title": "Mop the walk-in", "time": "11:00", "user_id": shop["ids"]["sam"]}))
    ok(client.post(f"{D}/custom", headers=shop["mgr"], json={"location_id": a, "title": "Restock napkins"}))
    assert client.post(f"{D}/custom", headers=shop["sam"], json={"location_id": a, "title": "x"}).status_code == 403
    assert client.post(f"{D}/custom", headers=shop["mgr"], json={"location_id": a, "title": "x",
                                                                 "time": "25:00"}).status_code == 422
    t = by_title(board(client, shop))
    assert t["Mop the walk-in"]["time"] == "11:00" and t["Restock napkins"]["user_id"] is None
    move(client, shop, t["Restock napkins"]["key"], "ria")
    # Sam's duties today, everything in one place
    mine = ok(client.get(f"{D}/mine", headers=shop["sam"]))["locations"][0]["duties"]
    assert {d["title"] for d in mine} >= {"Mop the walk-in", "Opening checklist", "Wipe the fryer", "Opening temperatures"}
    assert "Restock napkins" not in {d["title"] for d in mine}
    # Sam ticks his duty done; Ria cannot tick Sam's
    assert client.post(f"{D}/custom/{x['id']}/done", headers=shop["ria"], json={"location_id": a}).status_code == 403
    ok(client.post(f"{D}/custom/{x['id']}/done", headers=shop["sam"], json={"location_id": a}))
    assert by_title(board(client, shop))["Mop the walk-in"]["done"]
    # Who is working; planning tomorrow, with today's board duties copied
    ok(client.put(f"{D}/working", headers=shop["mgr"], json={"location_id": a, "user_ids": [shop["ids"]["sam"], "nope"]}))
    assert board(client, shop)["working"] == [shop["ids"]["sam"]]
    day = shop["clock"]["day"]
    tomorrow = (day + timedelta(days=1)).isoformat()
    assert ok(client.post(f"{D}/custom/copy", headers=shop["mgr"], json={
        "location_id": a, "day": tomorrow, "from_day": day.isoformat()}))["copied"] == 2
    tb = by_title(board(client, shop, day=tomorrow))
    assert tb["Mop the walk-in"]["user_id"] == shop["ids"]["sam"] and not tb["Mop the walk-in"]["done"]
    assert tb["Opening checklist"]["user_id"] == shop["ids"]["sam"]          # tomorrow's run is made
    assert client.get(f"{D}?location_id={a}&day={(day + timedelta(days=9)).isoformat()}",
                      headers=shop["mgr"]).status_code == 422
    # Removing a board duty
    ok(client.delete(f"{D}/custom/{x['id']}?location_id={a}", headers=shop["mgr"]))
    assert "Mop the walk-in" not in by_title(board(client, shop))
    assert ok(client.get(f"{D}/where", headers=shop["mgr"]))["locations"][0]["id"] == a
    assert ok(client.get(f"{D}/where", headers=shop["sam"]))["locations"] == []
