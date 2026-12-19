"""Cleaning Schedule (SOP - Cleaning Schedule Module). The tests run on their own clock: a
Wednesday a week or two ahead, 8:00 AM in Calgary. Made-up people and companies only."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import checklist as ck
from app import cleaning as cl
from app import cleaning_ai as ai
from app.db import SessionLocal
from app.models import (AuditLog, CkAnswer, ClFile, ClJob, ClProblem, ClSupply, ClTask, Notice,
                        RepairItem, ServiceContact)
from app.routers import checklist as ckr
from app.routers import cleaning as clr
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

C = "/api/cleaning"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 200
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
    for mod in (ck, ckr, cl, clr, ai):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    """Kensington (a) and Red Deer (b), the Cleaning Schedule and the Checklist on at both."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        for m in ("cleaning", "checklist"):
            assert turn_on(client, auth, loc, module=m).status_code == 200
    s = {"a": a["id"], "b": b["id"], "brand": a["brand_id"], "admin": auth, "clock": clock}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("staff2", "staff", "ria@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def L(shop, loc="a"):
    return f"location_id={shop[loc]}"


def upload(client, h, shop, kind, data=JPEG, loc="a", ok=200):
    r = client.post(f"{C}/files?kind={kind}&{L(shop, loc)}", headers={**h, "Content-Type": "image/jpeg"},
                    content=data)
    assert r.status_code == ok, r.text
    return r.json()["id"] if ok == 200 else r.json()


def equipment(client, shop, name="Fryer 1", kind="fryer", **kw):
    r = client.post(f"{C}/equipment", headers=shop["mgr"], json={"location_id": shop["a"], "name": name,
                                                                 "kind": kind, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def task(client, shop, name="Wipe the fryer", ok=200, h=None, **kw):
    body = {"location_id": shop["a"], "name": name, "repeat": "daily", "due_time": "15:00",
            "before_photo": "optional", "after_photo": "required", "assignee_id": shop["ids"]["sam"], **kw}
    r = client.post(f"{C}/tasks", headers=h or shop["mgr"], json=body)
    assert r.status_code == ok, r.text
    return r.json()


def home(client, h, shop, loc="a"):
    r = client.get(f"{C}/home?{L(shop, loc)}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def sweep(shop, h=None, m=0, day=None):
    clock = shop["clock"]
    if h is not None:
        clock["now"] = at(day or clock["day"], h, m)
    with SessionLocal() as db:
        cl.sweep(db, clock["now"])


def kinds(user_id):
    with SessionLocal() as db:
        return [n.kind for n in db.scalars(select(Notice).where(Notice.user_id == user_id,
                                                                Notice.module == "cleaning"))]


def test_module_is_ready_and_roles(client, shop):
    st = client.get(f"{C}/status", headers=shop["staff"]).json()
    assert [x["role"] for x in st["locations"]] == ["staff"] and st["ai_ready"] is False
    h = home(client, shop["staff"], shop)
    assert h["manages"] is False and "board" not in h and h["mine"] == []
    assert home(client, shop["mgr"], shop)["manages"] is True
    assert client.get(f"{C}/home?{L(shop, 'b')}", headers=shop["mgr"]).status_code == 404
    # staff cannot add equipment or tasks; only the owner or Corporate add videos
    r = client.post(f"{C}/equipment", headers=shop["staff"], json={"location_id": shop["a"], "name": "X"})
    assert r.status_code == 403
    task(client, shop, h=shop["staff"], ok=403)
    upload(client, shop["mgr"], shop, "video", MP4, ok=403)
    assert upload(client, shop["owner"], shop, "video", MP4)


def test_schedules():
    t = ClTask(repeat="weekdays", days=[0, 3], month_day=1, every_days=1)
    wed = date(2026, 12, 23)
    assert not cl.due_on(t, wed) and cl.due_on(t, wed + timedelta(days=1))
    t = ClTask(repeat="monthly", month_day=31, days=[])
    assert cl.due_on(t, date(2027, 2, 28)) and not cl.due_on(t, date(2027, 2, 27))
    t = ClTask(repeat="quarterly", month_day=5, start_date=date(2027, 1, 1), days=[])
    assert cl.due_on(t, date(2027, 4, 5)) and not cl.due_on(t, date(2027, 5, 5))
    assert not cl.due_on(t, date(2026, 10, 5))
    t = ClTask(repeat="custom", every_days=3, start_date=date(2027, 1, 1), days=[])
    assert cl.due_on(t, date(2027, 1, 7)) and not cl.due_on(t, date(2027, 1, 8))
    with pytest.raises(cl.ClError):
        cl.clean_schedule({"repeat": "weekly", "days": [1, 2], "due_time": "10:00"})
    with pytest.raises(cl.ClError):
        cl.clean_schedule({"repeat": "daily", "due_time": "25:00"})
    assert cl.clean_schedule({"repeat": "daily", "due_time": "7:30"})["due_time"] == "07:30"


def test_assign_do_with_photos_review_and_correct(client, shop):
    eq = equipment(client, shop)
    t = task(client, shop, equipment_id=eq["id"], instructions="Wipe when cool", product="Degreaser")
    assert t["schedule"] == "every day, due by 15:00" and t["assignee"] == "Sam"
    mine = home(client, shop["staff"], shop)["mine"]
    assert [j["name"] for j in mine] == ["Wipe the fryer"] and mine[0]["status"] == "not_started"
    jid = mine[0]["id"]
    # someone else's task is not theirs to see
    assert client.get(f"{C}/jobs/{jid}?{L(shop)}", headers=shop["staff2"]).status_code == 404
    job = client.get(f"{C}/jobs/{jid}?{L(shop)}", headers=shop["staff"]).json()
    assert job["instructions"] == "Wipe when cool" and job["can"]["do"] and not job["can"]["review"]
    # Done is blocked without the required after photo
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff"], json={"location_id": shop["a"], "result": "done"})
    assert r.status_code == 422 and "after photo" in r.json()["detail"]
    before = upload(client, shop["staff"], shop, "before")
    r = client.put(f"{C}/jobs/{jid}/photos", headers=shop["staff"], json={"location_id": shop["a"], "before": [before]})
    assert r.json()["status"] == "in_progress"
    after = upload(client, shop["staff"], shop, "after")
    shop["clock"]["now"] += timedelta(minutes=30)
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff"], json={
        "location_id": shop["a"], "result": "done", "after": [after], "comment": "Shiny",
        "low_supply": "Degreaser", "device_at": "1"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "done" and len(j["before"]) == 1 and len(j["after"]) == 1
    assert j["done_device_at"] is None  # a phone's time far in the past is not kept (no back-dating)
    assert "low_supply" in kinds(shop["ids"]["mgr"])
    with SessionLocal() as db:
        assert [s.product for s in db.scalars(select(ClSupply))] == ["Degreaser"]
    # read-only once done: no second answer, staff cannot correct
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff"], json={"location_id": shop["a"], "result": "not_done",
                                                                       "comment": "x"})
    assert r.status_code == 409
    r = client.post(f"{C}/jobs/{jid}/correct", headers=shop["staff"], json={
        "location_id": shop["a"], "result": "not_done", "reason": "x"})
    assert r.status_code == 403
    # the manager sends it back with a reason; it is done again, then approved
    r = client.post(f"{C}/jobs/{jid}/review", headers=shop["mgr"], json={"location_id": shop["a"], "action": "send_back"})
    assert r.status_code == 422
    r = client.post(f"{C}/jobs/{jid}/review", headers=shop["mgr"], json={
        "location_id": shop["a"], "action": "send_back", "note": "Grease on the side"})
    assert r.json()["status"] == "sent_back" and "sent_back" in kinds(shop["ids"]["sam"])
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff"], json={"location_id": shop["a"], "result": "done"})
    assert r.status_code == 200, r.text
    r = client.post(f"{C}/jobs/{jid}/review", headers=shop["mgr"], json={"location_id": shop["a"], "action": "approve"})
    assert r.json()["review"] == "approved"
    r = client.post(f"{C}/jobs/{jid}/correct", headers=shop["mgr"], json={
        "location_id": shop["a"], "result": "not_done", "comment": "Not really", "reason": "Checked it myself"})
    assert r.json()["status"] == "not_done" and r.json()["history"][-1]["what"].startswith("Corrected")
    with SessionLocal() as db:
        logged = [a.summary for a in db.scalars(select(AuditLog).where(AuditLog.entity.like("cleaning%")))]
    assert any("corrected" in x for x in logged) and any("Added cleaning task" in x for x in logged)
    rows = client.get(f"{C}/jobs?{L(shop)}&status=not_done", headers=shop["mgr"]).json()
    assert [r["id"] for r in rows] == [jid]
    for fmt in ("csv", "xlsx", "pdf"):
        r = client.get(f"{C}/jobs/export?{L(shop)}&format={fmt}", headers=shop["mgr"])
        assert r.status_code == 200 and len(r.content) > 50


def test_not_done_critical_reassign_and_alerts(client, shop):
    t = task(client, shop, name="Clean the hood filters", critical=True, after_photo="none")
    jid = home(client, shop["staff"], shop)["mine"][0]["id"]
    # the manager gives it to someone else for today only
    r = client.post(f"{C}/jobs/{jid}/reassign", headers=shop["mgr"], json={"location_id": shop["a"],
                                                                         "user_id": shop["ids"]["ria"]})
    assert r.json()["user_name"] == "Ria" and "assigned" in kinds(shop["ids"]["ria"])
    assert home(client, shop["staff"], shop)["mine"] == []
    with SessionLocal() as db:
        assert db.get(ClTask, t["id"]).assignee_id == shop["ids"]["sam"]
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff2"], json={"location_id": shop["a"], "result": "not_done"})
    assert r.status_code == 422  # a comment is needed
    r = client.post(f"{C}/jobs/{jid}/done", headers=shop["staff2"], json={
        "location_id": shop["a"], "result": "not_done", "comment": "No filters left"})
    assert r.status_code == 200
    assert "critical" in kinds(shop["ids"]["mgr"])


def test_reminders_overdue_owner_and_missed(client, shop):
    task(client, shop, name="Mop the floor", after_photo="none")
    task(client, shop, name="Clean drains", after_photo="none", due_time="23:00")
    sweep(shop, 14, 40)
    assert kinds(shop["ids"]["sam"]).count("reminder") == 1
    sweep(shop, 15, 5)
    assert "overdue" in kinds(shop["ids"]["mgr"]) and "overdue" in kinds(shop["ids"]["sam"])
    assert "owner_overdue" not in kinds(shop["ids"]["own"])
    sweep(shop, 17, 10)
    assert "owner_overdue" in kinds(shop["ids"]["own"])
    board = home(client, shop["mgr"], shop)["board"]
    assert board["overdue"] == 1 and board["not_started"] == 1
    sweep(shop, 5, 0, day=shop["clock"]["day"] + timedelta(days=1))
    assert kinds(shop["ids"]["mgr"]).count("missed") == 2


def test_templates_copy_and_corporate_video(client, shop):
    adm = shop["admin"]
    r = client.post(f"{C}/templates?brand_id={shop['brand']}", headers=adm, json={
        "name": "Boil out the fryer", "equipment_kind": "fryer", "repeat": "weekly", "days": [6],
        "due_time": "22:00", "instructions": "When cool", "after_photo": "required"})
    assert r.status_code == 200, r.text
    tpl = r.json()
    assert client.post(f"{C}/templates?brand_id={shop['brand']}", headers=shop["mgr"], json={
        "name": "x", "due_time": "10:00"}).status_code == 403
    vid = client.post(f"{C}/files?kind=video&brand_id={shop['brand']}", headers={**adm, "Content-Type": "video/mp4"},
                      content=MP4).json()["id"]
    r = client.post(f"{C}/templates/{tpl['id']}/video?brand_id={shop['brand']}", headers=adm, json={"file_id": vid})
    assert r.json()["video"]["corporate"] is True
    eq = equipment(client, shop)
    listed = client.get(f"{C}/templates?{L(shop)}", headers=shop["mgr"]).json()
    assert [x["name"] for x in listed] == ["Boil out the fryer"]
    r = client.post(f"{C}/templates/{tpl['id']}/copy", headers=shop["mgr"], json={
        "location_id": shop["a"], "equipment_id": eq["id"], "assignee_id": shop["ids"]["sam"]})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["template_name"] == "Boil out the fryer" and t["video"]["corporate"] is True
    # staff at the location can watch the Corporate video
    assert client.get(t["video"]["file"], headers=shop["staff"]).status_code == 200
    assert client.get(t["video"]["file"], headers=shop["bmgr"]).status_code == 200
    # a manager cannot change videos; the owner can put the location's own
    r = client.post(f"{C}/tasks/{t['id']}/video", headers=shop["mgr"], json={"location_id": shop["a"],
                                                                           "url": "https://example.com/v"})
    assert r.status_code == 403
    r = client.post(f"{C}/tasks/{t['id']}/video", headers=shop["owner"], json={"location_id": shop["a"],
                                                                             "url": "https://example.com/v"})
    assert r.json()["video"]["url"] == "https://example.com/v" and r.json()["video"]["corporate"] is False


def test_import_preview_and_save(client, shop):
    equipment(client, shop, "Walk-in cooler", "cooler")
    csv = ("Equipment or area,Task,Repeat,Days,Due time,After photo,Assigned to\n"
           "Walk-in cooler,Wipe shelves,Chosen days,\"Mon, Thu\",15:00,Yes,sam@example.com\n"
           "Nowhere,Sweep,Daily,,25:00,No,\n"
           "Ice machine,Sanitize,Weekly,Sun,21:00,Optional,nobody\n").encode()
    r = client.post(f"{C}/tasks/import?{L(shop)}", headers={**shop["mgr"], "Content-Type": "text/csv"}, content=csv)
    assert r.status_code == 200, r.text
    p = r.json()
    assert [t["name"] for t in p["tasks"]] == ["Wipe shelves", "Sanitize"]
    assert p["tasks"][0]["days"] == [0, 3] and p["tasks"][0]["assignee"] == "Sam"
    assert any("Row 3" in x for x in p["problems"]) and not any("Ice machine" in x for x in p["problems"])
    assert p["notes"] == ['"Ice machine" is added to the equipment list.']   # new equipment comes with the file
    r = client.post(f"{C}/tasks/import?{L(shop)}&save=true", headers={**shop["mgr"], "Content-Type": "text/csv"},
                    content=csv)
    assert r.json()["added"] == 2 and r.json()["equipment_added"] == 1
    assert len(client.get(f"{C}/tasks?{L(shop)}", headers=shop["mgr"]).json()["tasks"]) == 2
    assert client.get(f"{C}/tasks-blank?{L(shop)}&format=xlsx", headers=shop["mgr"]).status_code == 200
    assert [u["name"] for u in client.get(f"{C}/cold-units?{L(shop)}", headers=shop["staff"]).json()] == ["Walk-in cooler"]


def test_problem_food_risk_repair_list_and_company(client, shop):
    with SessionLocal() as db:
        db.add(ServiceContact(brand_id=shop["brand"], location_id=None, problem="Refrigeration",
                              company="Cool Co (made up)", phone="403-555-0100"))
        db.commit()
    cooler = equipment(client, shop, "Walk-in cooler", "cooler")
    pic = upload(client, shop["staff"], shop, "problem")
    r = client.post(f"{C}/problems", headers=shop["staff"], json={
        "location_id": shop["a"], "equipment_id": cooler["id"], "description": "Warm inside, fan quiet",
        "urgency": "low", "not_cooling": True, "files": [pic]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["food_risk"] and p["urgency"] == "urgent" and "Protect the food" in p["food_risk_text"]
    assert p["ai"] == "off"  # no AI key set: straight to the Repair List
    assert p["company"]["companies"][0]["company"] == "Cool Co (made up)"
    assert "food_risk" in kinds(shop["ids"]["mgr"])
    # another staff member does not see it
    assert client.get(f"{C}/problems/{p['id']}?{L(shop)}", headers=shop["staff2"]).status_code == 404
    r = client.post(f"{C}/problems/{p['id']}/repair", headers=shop["staff"], json={"location_id": shop["a"]})
    assert r.json()["status"] == "repair"
    rep = client.get(f"{C}/repairs?{L(shop)}", headers=shop["mgr"]).json()["repairs"]
    assert len(rep) == 1 and rep[0]["source"] == "cleaning" and rep[0]["problem_type"] == "Refrigeration"
    assert len(rep[0]["photos"]) == 1
    # the Checklist's Repair List is the same list
    assert len(client.get(f"/api/checklists/repairs?{L(shop)}", headers=shop["mgr"]).json()) == 1
    assert client.get(f"/api/checklists/repairs/{rep[0]['id']}/photos/{rep[0]['photos'][0]}?{L(shop)}",
                      headers=shop["mgr"]).status_code == 200
    r = client.post(f"{C}/repairs/{rep[0]['id']}/call", headers=shop["mgr"], json={
        "location_id": shop["a"], "company": "Cool Co (made up)", "note": "Coming at 2"})
    assert r.json()["calls"][0]["by"] == "Mgr"
    # still open after 3 days: the manager and the owner hear
    sweep(shop, 9, 0, day=shop["clock"]["day"] + timedelta(days=4))
    assert "repair_late" in kinds(shop["ids"]["mgr"]) and "repair_late" in kinds(shop["ids"]["own"])
    report = upload(client, shop["mgr"], shop, "report")
    r = client.post(f"{C}/repairs/{rep[0]['id']}/resolve", headers=shop["mgr"], json={
        "location_id": shop["a"], "note": "Fan motor replaced", "files": [report]})
    assert r.json()["status"] == "fixed" and len(r.json()["fixed_photos"]) == 1
    assert client.get(f"{C}/problems/{p['id']}?{L(shop)}", headers=shop["mgr"]).json()["status"] == "closed"


def test_ai_help_with_approval(client, shop, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    steps = iter([{"id": "tu_1", "kind": "step", "message": "Check the plug is in."},
                  {"id": "tu_2", "kind": "step", "message": "Clear the boxes from the fan."},
                  {"id": "", "kind": "call_company", "message": "Call the refrigeration company."}])
    sent = []

    def fake_ask(messages):
        sent.append(messages)
        return messages + [{"role": "assistant", "content": [{"type": "text", "text": "x"}]}], next(steps)
    monkeypatch.setattr(ai, "_ask", fake_ask)
    r = client.put(f"{C}/settings", headers=shop["mgr"], json={"location_id": shop["a"], "ai_approval": True})
    assert r.json()["ai_approval"] is True and r.json()["ai_ready"] is True
    cooler = equipment(client, shop, "Reach-in", "cooler", make="ColdMaker", model="RX-2")
    p = client.post(f"{C}/problems", headers=shop["staff"], json={
        "location_id": shop["a"], "equipment_id": cooler["id"], "description": "Not cold"}).json()
    assert p["ai"] == "request"
    act = lambda h, **b: client.post(f"{C}/problems/{p['id']}/ai", headers=h, json={"location_id": shop["a"], **b})  # noqa: E731
    assert act(shop["staff"], action="start").status_code == 409  # needs the manager first
    assert act(shop["staff"], action="request").json()["ai"] == "wait"
    assert "ai_request" in kinds(shop["ids"]["mgr"])
    assert act(shop["staff"], action="approve").status_code == 403
    assert act(shop["mgr"], action="approve").json()["ai"] == "start"
    r = act(shop["staff"], action="start")
    assert r.status_code == 200, r.text
    assert r.json()["ai_log"][-1]["text"] == "Check the plug is in." and r.json()["ai_waiting"]
    first = sent[0][0]["content"][-1]["text"]
    assert "ColdMaker RX-2" in first and "Not cold" in first
    r = act(shop["staff"], action="answer", answer="not_worked", note="Plug was in")
    assert r.json()["ai_log"][-1]["text"] == "Clear the boxes from the fan."
    assert sent[1][-1]["content"][0] == {"type": "tool_result", "tool_use_id": "tu_1",
                                         "content": "It did not work. Plug was in"}
    r = act(shop["staff"], action="answer", answer="not_worked")
    p2 = r.json()
    assert p2["ai_result"] == "not_fixed" and p2["status"] == "repair" and p2["repair_id"]
    assert "ai_not_fixed" in kinds(shop["ids"]["mgr"])
    with SessionLocal() as db:
        rep = db.get(RepairItem, p2["repair_id"])
        assert "Check the plug" in rep.ai_notes and rep.problem_type == "Refrigeration"
    # the manager reads the whole conversation
    log = client.get(f"{C}/problems/{p['id']}?{L(shop)}", headers=shop["mgr"]).json()["ai_log"]
    assert [e["who"] for e in log][:3] == ["staff", "manager", "staff"]


def test_ai_help_worked_and_switched_off(client, shop, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    monkeypatch.setattr(ai, "_ask", lambda m: (m, {"id": "tu_1", "kind": "step", "message": "Press reset."}))
    eq = equipment(client, shop, "Dish machine", "dish_machine")
    p = client.post(f"{C}/problems", headers=shop["staff"], json={
        "location_id": shop["a"], "equipment_id": eq["id"], "description": "Will not start"}).json()
    assert p["ai"] == "start"
    act = lambda **b: client.post(f"{C}/problems/{p['id']}/ai", headers=shop["staff"], json={"location_id": shop["a"], **b})  # noqa: E731
    act(action="start")
    r = act(action="answer", answer="worked")
    assert r.json()["status"] == "fixed" and r.json()["ai_result"] == "fixed"
    assert "ai_fixed" in kinds(shop["ids"]["mgr"])
    client.put(f"{C}/settings", headers=shop["mgr"], json={"location_id": shop["a"], "ai_on": False})
    p = client.post(f"{C}/problems", headers=shop["staff"], json={
        "location_id": shop["a"], "description": "Floor drain smells"}).json()
    assert p["ai"] == "off"


def test_ai_turn_builds_safe_request(monkeypatch):
    """The request to the AI service: the model, web search, the step tool and the safety rules."""
    seen = {}

    class Block:
        def __init__(self, **kw):
            self.__dict__.update(kw)

        def to_dict(self):
            return dict(self.__dict__)

    class Fake:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    seen.update(kw)
                    return Block(stop_reason="tool_use", content=[
                        Block(type="tool_use", id="tu_9", name="next_step",
                              input={"message": "Turn it off and leave the area.", "kind": "stop_danger"})])
    monkeypatch.setattr(ai, "_client", lambda: Fake)
    msgs, step = ai._ask([{"role": "user", "content": "Smells of gas"}])
    assert step == {"id": "tu_9", "kind": "stop_danger", "message": "Turn it off and leave the area."}
    assert seen["model"] == "claude-opus-5-5" and seen["thinking"] == {"type": "adaptive"}
    assert {t.get("type", t.get("name")) for t in seen["tools"]} >= {"web_search_20260318", "next_step"}
    assert "gas" in seen["system"][0]["text"] and "refrigerant" in seen["system"][0]["text"]
    assert msgs[-1]["role"] == "assistant"


def test_checklist_link_one_record(client, shop):
    t = task(client, shop, name="Clean the slicer", after_photo="none")
    content = {"sections": [{"name": "Close", "tasks": [
        {"text": "Lock up"}, {"text": "Clean the slicer", "cleaning_id": t["id"], "cleaning_due": "checklist",
                              "photo_required": True}]}]}
    r = client.post("/api/checklists/checklists", headers=shop["mgr"], json={
        "location_id": shop["a"], "name": "Closing", "kind": "closing", "days": list(range(7)),
        "start_time": "07:00", "due_time": "10:30", "content": content,
        "links": ["cleaning_problem", "cleaning_today"]})
    assert r.status_code == 200, r.text
    c = r.json()
    assert client.post(f"/api/checklists/checklists/{c['id']}/publish", headers=shop["mgr"],
                       json={"location_id": shop["a"]}).status_code == 200
    r = client.post("/api/checklists/assignments", headers=shop["mgr"], json={
        "location_id": shop["a"], "checklist_id": c["id"], "user_id": shop["ids"]["ria"], "days": list(range(7)),
        "start_time": "07:00", "due_time": "10:30"})
    assert r.status_code == 200, r.text
    runs = client.get(f"/api/checklists/home?{L(shop)}", headers=shop["staff2"]).json()["my_runs"]
    run = client.get(f"/api/checklists/runs/{runs[0]['id']}", headers=shop["staff2"]).json()
    slicer = next(x for s in run["content"]["sections"] for x in s["tasks"] if x["cleaning_id"])
    assert slicer["photo_required"] is False and slicer["cleaning_due"] == "checklist"
    links = {lk["key"]: lk for lk in run["links"]}
    assert links["cleaning_problem"]["page"] == f"cleaning/{shop['a']}/report"
    assert links["cleaning_today"]["name"].startswith("Cleaning tasks done today: 0 of")
    r = client.put(f"/api/checklists/runs/{run['id']}/answers/{slicer['id']}", headers=shop["staff2"],
                   json={"result": "done"})
    assert r.status_code == 409 and "Cleaning Schedule" in r.json()["detail"]
    # the cleaning task follows the checklist's due time and goes to the checklist's person
    with SessionLocal() as db:
        j = db.scalar(select(ClJob).where(ClJob.task_id == t["id"]))
    assert j is not None
    home(client, shop["mgr"], shop)
    with SessionLocal() as db:
        j = db.scalar(select(ClJob).where(ClJob.task_id == t["id"]))
        assert j.due_from == "checklist"
    r = client.post(f"{C}/jobs/{j.id}/done", headers=shop["staff"], json={"location_id": shop["a"], "result": "done"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        a = db.scalar(select(CkAnswer).where(CkAnswer.task_id == slicer["id"]))
        assert a.result == "done" and a.by_name == "Sam"
    run = client.get(f"/api/checklists/runs/{run['id']}", headers=shop["staff2"]).json()
    assert {lk["key"]: lk for lk in run["links"]}["cleaning_today"]["name"] == "Cleaning tasks done today: 1 of 1"


def test_overview_and_records_kept_30_days(client, shop):
    eq = equipment(client, shop, "Walk-in", "cooler")
    task(client, shop, after_photo="none")
    jid = home(client, shop["staff"], shop)["mine"][0]["id"]
    after = upload(client, shop["staff"], shop, "after")
    client.post(f"{C}/jobs/{jid}/done", headers=shop["staff"], json={"location_id": shop["a"], "result": "done",
                                                                   "after": [after]})
    pic = upload(client, shop["staff"], shop, "problem")
    p = client.post(f"{C}/problems", headers=shop["staff"], json={
        "location_id": shop["a"], "equipment_id": eq["id"], "description": "Door will not seal", "files": [pic]}).json()
    client.post(f"{C}/problems/{p['id']}/repair", headers=shop["mgr"], json={"location_id": shop["a"]})
    ov = client.get(f"{C}/overview", headers=shop["owner"]).json()["locations"]
    assert ov[0]["today"]["done"] == 1 and ov[0]["repairs"] == 1
    assert client.get(f"{C}/overview", headers=shop["staff"]).status_code == 403
    later = shop["clock"]["now"] + timedelta(days=40)
    with SessionLocal() as db:
        cl.purge(db, later)
        assert db.get(ClJob, jid) is None and db.get(ClFile, after) is None
        # the open repair keeps its problem and photo
        assert db.get(ClProblem, p["id"]) is not None and db.get(ClFile, pic) is not None
