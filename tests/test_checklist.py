"""Checklist (SOP - Checklist Module, Opening, Closing and Mid-Shift). The tests run on their
own clock: a Wednesday a week or two ahead, 8:00 AM in Calgary."""
import base64
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app import checklist as ck
from app.db import SessionLocal
from app.models import CkAlert, CkOverride, CkRun, Photo, RepairItem
from app.routers import checklist as ckr
from tests.conftest import login
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

C = "/api/checklists"


class _AB:
    province = "AB"


EDM = ck.zone(_AB)
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 200).decode()
PHOTO = "data:image/jpeg;base64," + JPEG


def at(day: date, h: int, m: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=EDM).astimezone(timezone.utc) \
        .replace(tzinfo=None)


@pytest.fixture()
def clock(monkeypatch):
    today = datetime.now(EDM).date()
    day = today + timedelta(days=7 + (2 - today.weekday()) % 7)  # a Wednesday, 7 to 13 days ahead
    state = {"day": day, "now": at(day, 8, 0)}
    fake = lambda: state["now"]  # noqa: E731
    monkeypatch.setattr(ck, "utcnow", fake)
    monkeypatch.setattr(ckr, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    """Kensington (a, Calgary) and Red Deer (b), the Checklist on at both."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        assert turn_on(client, auth, loc, module="checklist").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth, "clock": clock}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"], b["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("staff2", "staff", "ria@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    return s


def uid(client, h):
    return client.get("/api/auth/me", headers=h).json()["id"]


CONTENT = {"sections": [
    {"name": "Front", "tasks": [
        {"text": "Unlock the doors"},
        {"text": "Count the float", "kind": "number", "min": 200, "max": 250, "unit": "$"},
        {"text": "Fire exits clear", "critical": True},
    ]},
    {"name": "Kitchen", "tasks": [
        {"text": "Cooler temperature", "kind": "number", "max": 4, "unit": "°C", "critical": True},
        {"text": "Fryer oil", "kind": "choice", "choices": ["Full", "Half", "Low"]},
        {"text": "Hood filters clean", "kind": "yesno"},
        {"text": "Photo of the line", "photo_required": True},
    ]},
]}


def make(client, h, loc, name="Opening checklist", content=CONTENT, publish=True, ok=200, **kw):
    body = {"location_id": loc, "name": name, "kind": "opening", "days": list(range(7)),
            "start_time": "07:00", "due_time": "10:30", "content": content, **kw}
    r = client.post(f"{C}/checklists", headers=h, json=body)
    assert r.status_code == ok, r.text
    if ok != 200:
        return None
    c = r.json()
    if publish:
        r = client.post(f"{C}/checklists/{c['id']}/publish", headers=h, json={"location_id": loc})
        assert r.status_code == 200, r.text
        c = r.json()
    return c


def assign(client, h, loc, c, who, ok=200, **kw):
    body = {"location_id": loc, "checklist_id": c["id"], "user_id": who, "days": list(range(7)),
            "start_time": "07:00", "due_time": "10:30", **kw}
    r = client.post(f"{C}/assignments", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json()


def home(client, h, loc):
    r = client.get(f"{C}/home?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def run_of(client, h, loc):
    runs = home(client, h, loc)["my_runs"]
    assert len(runs) == 1, runs
    return client.get(f"{C}/runs/{runs[0]['id']}", headers=h).json()


def tid(run, text):
    return next(t["id"] for s in run["content"]["sections"] for t in s["tasks"] if t["text"] == text)


def put(client, h, run, text, result="done", ok=200, **kw):
    r = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, text)}", headers=h,
                   json={"result": result, **kw})
    assert r.status_code == ok, r.text
    return r.json()


def fill_all(client, h, run):
    client.post(f"{C}/runs/{run['id']}/answers/{tid(run, 'Photo of the line')}/photos",
                headers=h, json={"data": PHOTO})
    put(client, h, run, "Unlock the doors")
    put(client, h, run, "Count the float", value="220")
    put(client, h, run, "Fire exits clear")
    put(client, h, run, "Cooler temperature", value="3")
    put(client, h, run, "Fryer oil", value="full")
    put(client, h, run, "Hood filters clean", value="yes")
    put(client, h, run, "Photo of the line")


def sweep(shop, h=None, m=0, day=None):
    """Move the test clock to h:m (local) and run the reminders."""
    clock = shop["clock"]
    if h is not None:
        clock["now"] = at(day or clock["day"], h, m)
    with SessionLocal() as db:
        ck.sweep(db, clock["now"])


def alerts(client, h, loc):
    return [a["message"] for a in client.get(f"{C}/alerts?location_id={loc}", headers=h).json()]


# ----------------------------------------------------------------------------- the clock

def test_times_follow_the_location_and_the_night():
    Loc = _AB
    d = date(2026, 12, 16)
    assert ck.at_local(Loc, d, "07:30") == at(d, 7, 30)
    assert ck.at_local(Loc, d, "01:00") == at(d + timedelta(days=1), 1, 0)   # after midnight
    ck.check_times("22:00", "01:30")                                          # the same night
    with pytest.raises(ValueError):
        ck.check_times("10:00", "09:00")
    assert ck.business_day(Loc, at(d + timedelta(days=1), 2, 0)) == d         # 2 AM: still Wed
    assert ck.day_end(Loc, d) == at(d + timedelta(days=1), 4, 0)               # Missed after this
    assert ck.business_day(Loc, at(d + timedelta(days=1), 5, 0)) == d + timedelta(days=1)
    # Alberta keeps UTC-6 all year from 2026 (time zone rules 2026); Ontario still changes.
    assert ck.at_local(Loc, d, "12:00") == datetime(2026, 12, 16, 18, 0)

    class Ont:
        province = "ON"
    assert ck.at_local(Ont, d, "07:30") == datetime(2026, 12, 16, 12, 30)


# ----------------------------------------------------------------------------- who

def test_module_is_ready_and_roles(client, shop):
    a = shop["a"]
    assert client.get(f"{C}/status", headers=shop["staff"]).json()["locations"][0]["role"] == "staff"
    staff = home(client, shop["staff"], a)
    assert staff["can"] == {"manage": False, "oversee": False, "admin": False}
    assert home(client, shop["mgr"], a)["can"]["manage"] is True
    assert home(client, shop["owner"], a)["can"]["oversee"] is True
    assert client.get(f"{C}/checklists?location_id={a}", headers=shop["staff"]).status_code == 403
    assert client.get(f"{C}/checklists?location_id={a}", headers=shop["sup"]).status_code == 403
    assert client.get(f"{C}/home?location_id={shop['b']}", headers=shop["mgr"]).status_code == 404
    make(client, shop["staff"], a, ok=403)
    # Accountants see nothing.
    bid = client.get("/api/brands", headers=shop["admin"]).json()[0]["id"]
    b = client.get(f"/api/brands/{bid}", headers=shop["admin"]).json()
    client.put(f"/api/brands/{bid}", headers=shop["admin"],
               json={"name": b["name"], "colour": b["colour"], "full_package": True})
    acc = person(client, shop["admin"], "accountant", "acc@example.com", [a])
    assert client.get(f"{C}/status", headers=acc).json()["locations"] == []


# ----------------------------------------------------------------------------- building

def test_build_draft_publish_and_versions(client, shop):
    a, h = shop["a"], shop["mgr"]
    c = make(client, h, a, publish=False, start_time="", due_time="")
    assert c["status"] == "draft" and c["tasks"] == 7
    r = client.post(f"{C}/checklists/{c['id']}/publish", headers=h, json={"location_id": a})
    assert r.status_code == 422 and "days it repeats" in r.json()["detail"]
    full = client.get(f"{C}/checklists/{c['id']}?location_id={a}", headers=h).json()
    body = {"location_id": a, "name": "Opening checklist", "kind": "opening", "days": [0, 1, 2, 3, 4],
            "start_time": "07:00", "due_time": "06:00", "content": full["draft"]}
    r = client.put(f"{C}/checklists/{c['id']}", headers=h, json=body)
    assert r.status_code == 422 and "due time must be after" in r.json()["detail"]
    body["due_time"] = "10:30"
    assert client.put(f"{C}/checklists/{c['id']}", headers=h, json=body).status_code == 200
    v1 = client.post(f"{C}/checklists/{c['id']}/publish", headers=h, json={"location_id": a}).json()
    assert v1["version"] == 1 and v1["status"] == "active" and not v1["has_changes"]
    assert v1["days_text"] == "weekdays"
    # A choice needs two answers.
    bad = {**body, "content": {"sections": [{"name": "A", "tasks": [
        {"text": "Pick", "kind": "choice", "choices": ["Only"]}]}]}}
    r = client.put(f"{C}/checklists/{c['id']}", headers=h, json=bad)
    assert r.status_code == 422 and "at least 2 choices" in r.json()["detail"]
    # Change: add a task, remove one, then publish version 2.
    draft = v1["draft"]
    draft["sections"][0]["tasks"].append({"text": "Music on"})
    draft["sections"][0]["tasks"] = [t for t in draft["sections"][0]["tasks"]
                                     if t["text"] != "Unlock the doors"]
    saved = client.put(f"{C}/checklists/{c['id']}", headers=h, json={**body, "content": draft}).json()
    assert saved["has_changes"] and saved["version"] == 1
    v2 = client.post(f"{C}/checklists/{c['id']}/publish", headers=h, json={"location_id": a}).json()
    assert v2["version"] == 2
    changes = v2["versions"][0]["changes"]
    assert 'Added "Music on" (Front)' in changes and 'Removed "Unlock the doors"' in changes
    old = client.get(f"{C}/checklists/{c['id']}/versions/1?location_id={a}", headers=h).json()
    assert any(t["text"] == "Unlock the doors" for s in old["content"]["sections"] for t in s["tasks"])
    # Undo unpublished changes.
    client.put(f"{C}/checklists/{c['id']}", headers=h, json={**body, "content": {"sections": []}})
    back = client.post(f"{C}/checklists/{c['id']}/discard", headers=h, json={"location_id": a}).json()
    assert back["tasks"] == 7 and not back["has_changes"]


# ----------------------------------------------------------------------------- doing it

def test_assign_complete_and_submit(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    sam = uid(client, shop["staff"])
    asg = assign(client, shop["mgr"], a, c, sam)
    assert asg["days_text"] == "every day"
    assert any("Opening checklist is yours every day" in m for m in alerts(client, shop["staff"], a))
    run = run_of(client, shop["staff"], a)
    assert run["status"] == "not_started" and run["due"] == "10:30 AM" and run["can"]["answer"]
    # Critical items are at the top of their section.
    assert [t["text"] for t in run["content"]["sections"][1]["tasks"]][0] == "Cooler temperature"
    # Others cannot fill it in.
    r = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, 'Unlock the doors')}",
                   headers=shop["staff2"], json={"result": "done"})
    assert r.status_code == 404
    r = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, 'Unlock the doors')}",
                   headers=shop["mgr"], json={"result": "done"})
    assert r.status_code == 403
    assert put(client, shop["staff"], run, "Unlock the doors")["status"] == "in_progress"
    # No Not applicable; Not done needs a comment.
    assert "Done or Not done" in put(client, shop["staff"], run, "Unlock the doors", "n/a", ok=422)["detail"]
    put(client, shop["staff"], run, "Fire exits clear", "not_done", ok=422)
    put(client, shop["staff"], run, "Fire exits clear", "not_done", comment="Boxes in the hall")
    assert any("Critical item not done" in m for m in alerts(client, shop["mgr"], a))
    # Numbers, ranges, choices, Yes or No.
    put(client, shop["staff"], run, "Count the float", value="lots", ok=422)
    out = put(client, shop["staff"], run, "Count the float", value="180", ok=422)
    assert "outside 200 to 250 $" in out["detail"]
    put(client, shop["staff"], run, "Count the float", value="180", comment="Short, told manager")
    put(client, shop["staff"], run, "Cooler temperature", value="3")
    put(client, shop["staff"], run, "Fryer oil", value="Empty", ok=422)
    put(client, shop["staff"], run, "Fryer oil", value="half")
    # A photo before it can be marked done.
    put(client, shop["staff"], run, "Photo of the line", ok=422)
    p = client.post(f"{C}/runs/{run['id']}/answers/{tid(run, 'Photo of the line')}/photos",
                    headers=shop["staff"], json={"data": PHOTO})
    assert p.status_code == 200, p.text
    put(client, shop["staff"], run, "Photo of the line")
    img = client.get(f"{C}/runs/{run['id']}/photos/{p.json()['photo_id']}", headers=shop["mgr"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    # Submit: every task, then initials or a signature.
    r = client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"], json={"initials": "SS"})
    assert r.status_code == 422 and "1 left" in r.json()["detail"]
    put(client, shop["staff"], run, "Hood filters clean", value="no")
    r = client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"], json={})
    assert r.status_code == 422 and "initials or sign" in r.json()["detail"]
    done = client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"],
                       json={"initials": "s.s."}).json()
    assert done["status"] == "issues" and done["initials"] == "SS"
    assert done["counts"]["critical_not_done"] == 1 and done["counts"]["not_done"] == 1
    assert [i["what"] for i in done["issues"]][0] == ["Not done"]
    assert any("outside" in w for i in done["issues"] for w in i["what"])
    # Read-only for staff after it is submitted.
    r = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, 'Unlock the doors')}",
                   headers=shop["staff"], json={"result": "not_done", "comment": "x"})
    assert r.status_code == 409
    # The manager reviews: issues at the top, corrects with a reason, signs off.
    t = client.get(f"{C}/today?location_id={a}", headers=shop["mgr"]).json()
    assert t["counts"] == {"issues": 1} and len(t["waiting"]) == 1
    r = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, 'Hood filters clean')}/correct",
                   headers=shop["mgr"], json={"result": "done", "value": "yes", "reason": ""})
    assert r.status_code == 422
    fixed = client.put(f"{C}/runs/{run['id']}/answers/{tid(run, 'Hood filters clean')}/correct",
                       headers=shop["mgr"], json={"result": "done", "value": "yes",
                                                  "reason": "Checked them myself"}).json()
    hood = next(t for s in fixed["content"]["sections"] for t in s["tasks"]
                if t["text"] == "Hood filters clean")
    assert hood["answer"]["value"] == "Yes" and hood["answer"]["history"][0]["old"]["value"] == "No"
    assert hood["answer"]["by_name"] == "Sam"  # the entry stays Sam's; the correction is logged
    signed = client.post(f"{C}/runs/{run['id']}/approve", headers=shop["mgr"],
                         json={"note": "Clear the hall today"}).json()
    assert signed["review"] == "approved" and signed["review_name"] == "Signed off"
    assert client.post(f"{C}/runs/{run['id']}/approve", headers=shop["staff"],
                       json={}).status_code == 403


def test_send_back_and_submit_again(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    fill_all(client, shop["staff"], run)
    assert client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"],
                       json={"initials": "SS"}).json()["status"] == "complete"
    r = client.post(f"{C}/runs/{run['id']}/send-back", headers=shop["mgr"], json={"reason": ""})
    assert r.status_code == 422
    back = client.post(f"{C}/runs/{run['id']}/send-back", headers=shop["mgr"],
                       json={"reason": "The line photo is blurry"}).json()
    assert back["status"] == "sent_back"
    assert any("blurry" in m for m in alerts(client, shop["staff"], a))
    # Sent back even after the day is over: it can still be fixed.
    sweep(shop, 5, 0, shop["clock"]["day"] + timedelta(days=1))
    run = client.get(f"{C}/runs/{run['id']}", headers=shop["staff"]).json()
    assert run["can"]["answer"] and run["status"] == "sent_back"
    put(client, shop["staff"], run, "Photo of the line")
    again = client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"],
                        json={"initials": "SS"}).json()
    assert again["status"] == "complete" and again["review"] == ""


def test_reminders_overdue_escalation_and_missed(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a, remind_before=30, remind_again=60, owner_after=60,
             owner_repeat=120)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = home(client, shop["staff"], a)["my_runs"][0]
    sweep(shop, 8, 0)                                    # after the start time, not started
    assert any("has not been started" in m for m in alerts(client, shop["staff"], a))
    sweep(shop, 8, 30)                                   # 30 min later: not yet again
    assert sum("not been started" in m for m in alerts(client, shop["staff"], a)) == 1
    sweep(shop, 10, 5)                                   # 25 min before due
    msgs = alerts(client, shop["staff"], a)
    assert sum(m == "Reminder: Opening checklist is due by 10:30 AM." for m in msgs) == 1
    assert sum("not been started" in m for m in msgs) == 2  # 8:00 and 10:05 (an hour apart or more)
    sweep(shop, 10, 40)                                  # overdue
    assert any(m.startswith("Overdue: Opening checklist (Sam)") for m in alerts(client, shop["mgr"], a))
    assert not any("Still not done" in m for m in alerts(client, shop["owner"], a))
    sweep(shop, 11, 31)                                  # an hour after due: the owner
    sweep(shop, 12, 0)                                   # repeats every 2 hours, not yet
    assert sum("Still not done" in m for m in alerts(client, shop["owner"], a)) == 1
    sweep(shop, 13, 35)
    assert sum("Still not done" in m for m in alerts(client, shop["owner"], a)) == 2
    t = client.get(f"{C}/today?location_id={a}", headers=shop["mgr"]).json()
    assert t["runs"][0]["status"] == "overdue"
    # Missed at 4 AM the next morning; then it can no longer be submitted.
    sweep(shop, 4, 1, shop["clock"]["day"] + timedelta(days=1))
    assert any(m.startswith("Missed: Opening checklist") for m in alerts(client, shop["mgr"], a))
    r = client.put(f"{C}/runs/{run['id']}/answers/x", headers=shop["staff"], json={"result": "done"})
    assert r.status_code == 409 and "Missed" in r.json()["detail"]
    with SessionLocal() as db:
        assert ck.run_status(db.get(CkRun, run["id"]), shop["clock"]["now"]) == "missed"


def test_closing_after_midnight_still_counts(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a, name="Closing checklist", kind="closing",
             start_time="22:00", due_time="01:00")
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]), start_time="22:00",
           due_time="01:00")
    run = home(client, shop["staff"], a)["my_runs"][0]
    assert run["due"] == "1:00 AM"
    shop["clock"]["now"] = at(shop["clock"]["day"] + timedelta(days=1), 0, 40)
    run = run_of(client, shop["staff"], a)
    assert run["status"] == "in_progress" or run["status"] == "not_started"
    fill_all(client, shop["staff"], run)
    r = client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"], json={"initials": "SS"})
    assert r.json()["status"] == "complete" and r.json()["late"] is False


def test_split_by_section_and_reassign_for_a_day(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    front, kitchen = [s["id"] for s in c["published"]["sections"]]
    sam, ria, kim = (uid(client, shop[k]) for k in ("staff", "staff2", "sup"))
    assign(client, shop["mgr"], a, c, sam, sections=[front])
    asg = assign(client, shop["mgr"], a, c, ria, sections=[kitchen])
    assert asg["section_names"] == ["Kitchen"]
    sam_run = run_of(client, shop["staff"], a)
    assert [s["name"] for s in sam_run["content"]["sections"]] == ["Front"]
    # Ria is away tomorrow: Kim does the kitchen.
    tomorrow = shop["clock"]["day"] + timedelta(days=1)
    r = client.post(f"{C}/assignments/{asg['id']}/cover", headers=shop["mgr"],
                    json={"location_id": a, "day": tomorrow.isoformat(), "user_id": kim})
    assert r.status_code == 200 and r.json()["user_name"] == "Kim"
    assert any("instead of Ria" in m for m in alerts(client, shop["sup"], a))
    assert any("was given to Kim" in m for m in alerts(client, shop["staff2"], a))
    shop["clock"]["now"] = at(tomorrow, 7, 0)
    kim_run = run_of(client, shop["sup"], a)
    assert [s["name"] for s in kim_run["content"]["sections"]] == ["Kitchen"]
    assert home(client, shop["staff2"], a)["my_runs"] == []
    # Only people of this location, only days it repeats.
    bad = client.post(f"{C}/assignments/{asg['id']}/cover", headers=shop["mgr"],
                      json={"location_id": a, "day": tomorrow.isoformat(),
                            "user_id": uid(client, shop["bmgr"])})
    assert bad.status_code == 422


def test_templates_locked_items_and_overrides(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    content = {"sections": [{"name": "Safety", "tasks": [
        {"text": "Fire exits clear", "critical": True, "locked": True},
        {"text": "First aid kit stocked", "critical": True, "locked": True},
        {"text": "Mop the entrance"}]}]}
    tpl = make(client, admin, a, name="Franchise opening", content=content, template=True)
    assert tpl["template"] and tpl["template_locked"] == 2
    # A manager cannot change the template itself, or lock items.
    r = client.put(f"{C}/checklists/{tpl['id']}", headers=mgr, json={
        "location_id": a, "name": "x", "content": content})
    assert r.status_code == 403
    lst = client.get(f"{C}/checklists?location_id={a}", headers=mgr).json()
    assert [t["name"] for t in lst["templates"]] == ["Franchise opening"]
    made = client.post(f"{C}/checklists/{tpl['id']}/copy", headers=mgr, json={"location_id": a})
    copy_id = made.json()["made"][0]["id"]
    cp = client.get(f"{C}/checklists/{copy_id}?location_id={a}", headers=mgr).json()
    assert cp["status"] == "draft" and cp["template_locked"] == 2
    draft = cp["draft"]
    tasks = draft["sections"][0]["tasks"]
    tasks.append({"text": "Check the patio heaters", "critical": True, "locked": True})
    body = {"location_id": a, "name": cp["name"], "kind": "opening", "days": list(range(7)),
            "start_time": "07:00", "due_time": "10:30", "content": draft}
    saved = client.put(f"{C}/checklists/{copy_id}", headers=mgr, json=body).json()
    mine = next(t for t in saved["draft"]["sections"][0]["tasks"] if t["text"].startswith("Check the patio"))
    assert mine["critical"] and not mine.get("locked")  # managers add critical items, not locks
    # Changing a locked item needs a reason.
    draft = saved["draft"]
    kit = next(t for t in draft["sections"][0]["tasks"] if t["text"] == "First aid kit stocked")
    kit["critical"] = False
    fire = next(t for t in draft["sections"][0]["tasks"] if t["text"] == "Fire exits clear")
    r = client.put(f"{C}/checklists/{copy_id}", headers=mgr, json={**body, "content": draft})
    assert r.status_code == 422 and "locked by Corporate" in r.json()["detail"]
    draft["sections"][0]["tasks"] = [t for t in draft["sections"][0]["tasks"]
                                     if t["text"] != "Fire exits clear"]
    # The screen first asks which locked items need a reason (all at once), saving nothing.
    chk = client.put(f"{C}/checklists/{copy_id}", headers=mgr, json={
        **body, "content": draft, "check": True, "reasons": {kit["id"]: "Weekly"}}).json()
    assert [n["text"] for n in chk["need_reasons"]] == ["Fire exits clear"]
    assert chk["need_reasons"][0]["what"] == "removed"
    assert client.get(f"{C}/checklists/{copy_id}?location_id={a}", headers=mgr).json()["pending"] == []
    r = client.put(f"{C}/checklists/{copy_id}", headers=mgr, json={
        **body, "content": draft, "reasons": {kit["id"]: "Kit checked weekly by the owner"}})
    assert r.status_code == 422 and "Fire exits clear" in r.json()["detail"]
    r = client.put(f"{C}/checklists/{copy_id}", headers=mgr, json={
        **body, "content": draft, "reasons": {kit["id"]: "Kit checked weekly by the owner",
                                              fire["id"]: "No fire exits on this floor"}})
    assert r.status_code == 200 and len(r.json()["pending"]) == 2
    pub = client.post(f"{C}/checklists/{copy_id}/publish", headers=mgr, json={"location_id": a})
    assert pub.status_code == 200 and pub.json()["pending"] == []
    # Corporate sees every override, with the reason.
    ov = client.get(f"{C}/overrides?location_id={a}", headers=admin).json()
    assert {o["reason"] for o in ov} == {"Kit checked weekly by the owner",
                                         "No fire exits on this floor"}
    assert any("locked critical item" in m for m in alerts(client, admin, a))
    with SessionLocal() as db:
        assert db.scalar(select(func.count(CkOverride.id))) == 2
    # Saving again with the same change needs no new reason.
    again = client.get(f"{C}/checklists/{copy_id}?location_id={a}", headers=mgr).json()
    assert client.put(f"{C}/checklists/{copy_id}", headers=mgr,
                      json={**body, "content": again["draft"]}).status_code == 200
    # Corporate updates the template; the location brings the changes in.
    t2 = client.get(f"{C}/checklists/{tpl['id']}?location_id={a}", headers=admin).json()
    t2["draft"]["sections"][0]["tasks"].append({"text": "Sanitiser at the door", "critical": True,
                                                 "locked": True})
    client.put(f"{C}/checklists/{tpl['id']}", headers=admin, json={
        "location_id": a, "template": True, "name": "Franchise opening", "kind": "opening",
        "days": list(range(7)), "start_time": "07:00", "due_time": "10:30", "content": t2["draft"]})
    client.post(f"{C}/checklists/{tpl['id']}/publish", headers=admin, json={"location_id": a})
    assert home(client, mgr, a)["counts"]["template_updates"] == 1
    assert any("Corporate updated the template" in m for m in alerts(client, mgr, a))
    up = client.post(f"{C}/checklists/{copy_id}/update-from-template", headers=mgr,
                     json={"location_id": a}).json()
    texts = [t["text"] for t in up["draft"]["sections"][0]["tasks"]]
    assert "Sanitiser at the door" in texts and "Check the patio heaters" in texts
    assert "Fire exits clear" not in texts            # removed here with a reason: stays removed
    kit = next(t for t in up["draft"]["sections"][0]["tasks"] if t["text"] == "First aid kit stocked")
    assert kit["critical"] is False                   # the location's override stays
    # Corporate sends the template to Red Deer, published at once.
    sent = client.post(f"{C}/checklists/{tpl['id']}/copy", headers=admin,
                       json={"location_id": a, "location_ids": [shop["b"]], "publish": True}).json()
    rd = client.get(f"{C}/checklists?location_id={shop['b']}", headers=shop["bmgr"]).json()
    assert [(c["name"], c["status"]) for c in rd["checklists"]] == [("Franchise opening", "active")]
    assert sent["made"][0]["location_id"] == shop["b"]


# ----------------------------------------------------------------------------- files

def test_import_preview_and_exports(client, shop):
    a, mgr = shop["a"], shop["mgr"]
    t = client.get(f"{C}/import-template.xlsx", headers=mgr)
    assert t.status_code == 200 and t.content[:2] == b"PK"
    assert client.get(f"{C}/import-template.csv", headers=mgr).text.lstrip("\ufeff").startswith(
        "Section,Task,Critical,Photo required,Comment required,Instructions")
    csv_data = ("Section,Task,Critical,Photo required,Comment required,Instructions\n"
                "Front,Unlock the doors,No,No,No,\n,Wipe the tables,No,Yes,No,Use blue cloth\n"
                "Kitchen,Fryer oil changed,Yes,No,Yes,\n").encode()
    r = client.post(f"{C}/import?location_id={a}&filename=Closing%20checklist.csv", headers=mgr,
                    content=csv_data)
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["kind"] == "closing" and prev["name"] == "Closing checklist"
    assert [(s["name"], len(s["tasks"])) for s in prev["sections"]] == [("Front", 2), ("Kitchen", 1)]
    assert prev["sections"][0]["tasks"][1]["photo_required"] is True
    assert client.post(f"{C}/import?location_id={a}&filename=x.csv", headers=shop["staff"],
                       content=csv_data).status_code == 403
    bad = client.post(f"{C}/import?location_id={a}&filename=x.csv", headers=mgr,
                      content=b"Name,Price\nBun,3\n")
    assert bad.status_code == 422 and "No Task column" in bad.json()["detail"]
    # Exports of a checklist and of a completed record.
    c = make(client, mgr, a, content={"sections": prev["sections"]}, name="Closing checklist")
    for fmt, magic in (("csv", b"\xef\xbb\xbfSection"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
        r = client.get(f"{C}/checklists/{c['id']}/export.{fmt}?location_id={a}", headers=mgr)
        assert r.status_code == 200 and r.content.startswith(magic), fmt
    # The exported PDF reads back in.
    pdf = client.get(f"{C}/checklists/{c['id']}/export.pdf?location_id={a}", headers=mgr).content
    back = client.post(f"{C}/import?location_id={a}&filename=c.pdf", headers=mgr, content=pdf)
    assert back.status_code == 200 and back.json()["warnings"]
    assign(client, mgr, a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    for t in ("Unlock the doors", "Fryer oil changed"):
        put(client, shop["staff"], run, t, comment="Changed at 9")
    client.post(f"{C}/runs/{run['id']}/answers/{tid(run, 'Wipe the tables')}/photos",
                headers=shop["staff"], json={"data": PHOTO})
    put(client, shop["staff"], run, "Wipe the tables")
    client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"], json={"initials": "SS"})
    for fmt in ("csv", "xlsx", "pdf"):
        r = client.get(f"{C}/runs/{run['id']}/export.{fmt}", headers=mgr)
        assert r.status_code == 200, (fmt, r.text[:200])
        r = client.get(f"{C}/records/export.{fmt}?location_id={a}", headers=mgr)
        assert r.status_code == 200, (fmt, r.text[:200])
    assert "Changed at 9" in client.get(f"{C}/runs/{run['id']}/export.csv", headers=mgr).text
    assert client.get(f"{C}/runs/{run['id']}/export.pdf", headers=shop["staff2"]).status_code == 404


# ----------------------------------------------------------------------------- repairs, records, dashboards

def test_repair_tag_adds_to_the_repair_list(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    put(client, shop["staff"], run, "Unlock the doors", repair=True, ok=422)  # needs the comment
    put(client, shop["staff"], run, "Unlock the doors", comment="Back door lock sticks", repair=True)
    rep = client.get(f"{C}/repairs?location_id={a}", headers=shop["mgr"]).json()
    assert [(x["what"], x["note"]) for x in rep] == [("Unlock the doors", "Back door lock sticks")]
    assert any(m.startswith("Repair needed") for m in alerts(client, shop["mgr"], a))
    put(client, shop["staff"], run, "Unlock the doors", comment="All good")      # untagged
    assert client.get(f"{C}/repairs?location_id={a}", headers=shop["mgr"]).json() == []
    put(client, shop["staff"], run, "Unlock the doors", comment="Lock sticks", repair=True)
    rid = client.get(f"{C}/repairs?location_id={a}", headers=shop["mgr"]).json()[0]["id"]
    r = client.put(f"{C}/repairs/{rid}", headers=shop["mgr"],
                   json={"location_id": a, "status": "fixed", "note": "Locksmith came"})
    assert r.json()["status"] == "fixed" and r.json()["fixed_by_name"] == "Mgr"
    assert client.get(f"{C}/repairs?location_id={a}", headers=shop["staff"]).status_code == 403


def test_records_and_dashboards(client, shop):
    a, b = shop["a"], shop["b"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    assign(client, shop["mgr"], a, c, uid(client, shop["staff2"]))
    run = run_of(client, shop["staff"], a)
    fill_all(client, shop["staff"], run)
    client.post(f"{C}/runs/{run['id']}/submit", headers=shop["staff"], json={"initials": "SS"})
    sweep(shop, 11, 0)  # Ria's is overdue
    rec = client.get(f"{C}/records?location_id={a}", headers=shop["mgr"]).json()
    assert sorted(r["status"] for r in rec["rows"]) == ["complete", "overdue"]
    only = client.get(f"{C}/records?location_id={a}&status=overdue", headers=shop["mgr"]).json()
    assert [r["user_name"] for r in only["rows"]] == ["Ria"]
    assert client.get(f"{C}/records?location_id=all", headers=shop["mgr"]).status_code == 403
    dash = client.get(f"{C}/dashboard", headers=shop["owner"]).json()
    kens = next(x for x in dash["locations"] if x["id"] == a)
    assert kens["due"] == 2 and kens["submitted"] == 1 and kens["rate"] == 50
    assert next(x for x in dash["locations"] if x["id"] == b)["due"] == 0
    assert dash["checklists"][0]["name"] == "Opening checklist"
    assert client.get(f"{C}/dashboard", headers=shop["mgr"]).status_code == 403
    assert client.get(f"{C}/dashboard", headers=shop["admin"]).status_code == 200


def test_records_are_kept_30_days(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    fill_all(client, shop["staff"], run)
    put(client, shop["staff"], run, "Unlock the doors", comment="Lock sticks", repair=True)
    client.post(f"{C}/runs/{run['id']}/answers/{tid(run, 'Unlock the doors')}/photos",
                headers=shop["staff"], json={"data": PHOTO})
    with SessionLocal() as db:
        assert db.scalar(select(func.count(Photo.id)).where(Photo.purpose == "checklist")) == 2
        ck.purge(db, shop["clock"]["now"] + timedelta(days=20))
        assert db.scalar(select(func.count(CkRun.id))) == 1
        ck.purge(db, shop["clock"]["now"] + timedelta(days=40))
        assert db.scalar(select(func.count(CkRun.id))) == 0
        # The photo on the open repair stays until it is fixed.
        assert db.scalar(select(func.count(Photo.id)).where(Photo.purpose == "checklist")) == 1
        assert db.scalar(select(func.count(RepairItem.id))) == 1


# ----------------------------------------------------------------------------- notifications

def test_notifications_by_email_and_text(client, shop, monkeypatch):
    a = shop["a"]
    sent = []
    monkeypatch.setattr(ck, "email_ready", lambda: True)
    monkeypatch.setattr(ck, "text_ready", lambda: True)
    monkeypatch.setattr(ck, "send_email", lambda to, subj, body: sent.append(("email", to, subj)))

    def text(to, body):
        sent.append(("text", to, body))
    monkeypatch.setattr(ck, "send_text", text)
    # A staff member's mobile number, set by the manager; a wrong number is refused.
    sam = uid(client, shop["staff"])
    r = client.put(f"{C}/people/{sam}/contact", headers=shop["mgr"],
                   json={"location_id": a, "phone": "12"})
    assert r.status_code == 422
    r = client.put(f"{C}/people/{sam}/contact", headers=shop["mgr"],
                   json={"location_id": a, "phone": "403-555-0199"})
    assert r.json()["methods"] == ["email", "text"] and r.json()["text_ok"]
    # Staff cannot change other people; the manager cannot change the owner.
    own = uid(client, shop["owner"])
    assert client.put(f"{C}/people/{own}/contact", headers=shop["mgr"],
                      json={"location_id": a, "phone": "4035550100"}).status_code == 403
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, sam)
    # The email subject is kept short (ends on a whole word); the text has it all.
    assert ("email", "sam@example.com", "Checklist: Opening checklist is yours every day: start "
            "7:00 AM, due by 10:30 AM, at...") in sent
    assert ("text", "+14035550199", "Opening checklist is yours every day: start 7:00 AM, due "
            "by 10:30 AM, at Kensington.") in sent
    # Sam wants texts only; the location turns email off for everyone else.
    me = client.put(f"{C}/me/contact", headers=shop["staff"],
                    json={"phone": "403-555-0199", "notify": ["text"]}).json()
    assert me["methods"] == ["text"]
    s = client.put(f"{C}/settings", headers=shop["mgr"], json={"location_id": a, "methods": []})
    assert s.json()["methods"] == []
    sent.clear()
    sweep(shop, 8, 0)
    assert [x[0] for x in sent] == []  # remind_again is off by default
    sweep(shop, 10, 5)
    assert [x[0] for x in sent] == ["text"]
    # The alert says how it went out.
    msgs = client.get(f"{C}/alerts?location_id={a}", headers=shop["staff"]).json()
    assert msgs[0]["text"] == "sent" and msgs[0]["email"] == ""
    # Read.
    client.post(f"{C}/alerts/read", headers=shop["staff"], json={"location_id": a, "all": True})
    assert home(client, shop["staff"], a)["counts"]["alerts"] == 0


def test_without_email_set_up_alerts_stay_in_the_app(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    msg = client.get(f"{C}/alerts?location_id={a}", headers=shop["staff"]).json()[0]
    assert msg["email"] == "not set up" and msg["text"] == "no number"
    assert home(client, shop["mgr"], a)["email_ready"] is False


def test_offline_work_keeps_the_phone_time(client, shop):
    a = shop["a"]
    c = make(client, shop["mgr"], a)
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    then = shop["clock"]["now"] - timedelta(minutes=25)
    ms = (then.replace(tzinfo=timezone.utc).timestamp()) * 1000
    out = put(client, shop["staff"], run, "Unlock the doors", device_at=ms)
    assert out["answer"]["offline"] is True and out["answer"]["done_at"] == "7:35 AM"
    assert out["answer"]["at"] == "8:00 AM"
    future = (shop["clock"]["now"] + timedelta(hours=3)).replace(tzinfo=timezone.utc).timestamp() * 1000
    out = put(client, shop["staff"], run, "Fire exits clear", device_at=future)
    assert out["answer"]["offline"] is False and out["answer"]["done_at"] == "8:00 AM"


def test_tick_needs_the_secret_when_set(client, shop, monkeypatch):
    assert client.get(f"{C}/tick").status_code == 200
    monkeypatch.setenv("CRON_SECRET", "s3cret-value")
    assert client.get(f"{C}/tick").status_code == 401
    assert client.get(f"{C}/tick?key=s3cret-value").status_code == 200
    assert client.post(f"{C}/tick", headers={"Authorization": "Bearer s3cret-value"}).status_code == 200


def test_links_to_other_modules_and_manuals(client, shop):
    a, admin = shop["a"], shop["admin"]
    turn_on(client, admin, a, module="cash_out")
    c = make(client, shop["mgr"], a, links=["cash_out", "wastage", "temperature_log"])
    assign(client, shop["mgr"], a, c, uid(client, shop["staff"]))
    run = run_of(client, shop["staff"], a)
    assert [l["name"] for l in run["links"]] == ["Cash Out", "Wastage Sheet"]  # no Temperature Log yet
