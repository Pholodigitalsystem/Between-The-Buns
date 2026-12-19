"""Inspection (SOP - Inspection Module: In-House and Corporate Surprise Inspections)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import inspection as ins
from app.db import SessionLocal
from app.models import (CkChecklist, InAction, InAnswer, InFile, InInspection, InTemplate, Notice,
                        RepairItem, utcnow)
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

I = "/api/inspection"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300


@pytest.fixture()
def shop(client, auth):
    """Kensington (a) and Red Deer (b) with Inspection on. At a: an owner, a manager, a
    supervisor and a staff member; at b: a manager. A Corporate inspector for the brand."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a, b):
        assert turn_on(client, auth, loc["id"], module="inspection").status_code == 200
    s = {"a": a["id"], "b": b["id"], "brand": a["brand_id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "sue@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]]),
                                   ("insp", "inspector", "ivy@example.com", [])]:
        s[key] = person(client, auth, role, email, locs)
    people = client.get("/api/people", headers=auth).json()
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in people}
    with SessionLocal() as db:  # every location's module was "turned on" last month
        from app.models import LocationModule
        for row in db.scalars(select(LocationModule)):
            row.changed_at = utcnow() - timedelta(days=70)
        db.commit()
    s["tpl"] = {t["builtin"]: t for t in client.get(f"{I}/templates?brand_id={s['brand']}", headers=auth).json()}
    return s


def B(shop):
    return f"brand_id={shop['brand']}"


def L(shop, loc="a"):
    return f"location_id={shop[loc]}"


def kinds(user_id):
    with SessionLocal() as db:
        return [n.kind for n in db.scalars(select(Notice).where(Notice.user_id == user_id, Notice.module == "inspection"))]


def corp(kind=None):
    with SessionLocal() as db:
        q = select(Notice).where(Notice.user_id.is_(None), Notice.module == "inspection")
        if kind:
            q = q.where(Notice.kind == kind)
        return [n.message for n in db.scalars(q.order_by(Notice.id))]


def points(insp):
    return [p for a in insp["areas"] for p in a["points"]]


def answer(client, h, insp, scope, values=None, default="pass", comment=""):
    values = values or {}
    body = [{"point_id": p["id"], "value": values.get(n, default), "comment": comment}
            for n, p in enumerate(points(insp))]
    r = client.put(f"{I}/inspections/{insp['id']}/answers?{scope}", headers=h, json={"answers": body})
    assert r.status_code == 200, r.text
    return r.json()


def submit(client, h, insp, scope, name, notes="All good", code=200):
    r = client.post(f"{I}/inspections/{insp['id']}/submit?{scope}", headers=h,
                    json={"notes": notes, "confirm_name": name})
    assert r.status_code == code, r.text
    return r.json()


def start_inhouse(client, shop, who="mgr", key="food_safety"):
    r = client.post(f"{I}/inspections?{L(shop)}", headers=shop[who], json={"template_id": shop["tpl"][key]["id"]})
    assert r.status_code == 200, r.text
    return r.json()


def surprise(client, shop, h=None, loc="a", key="full"):
    r = client.post(f"{I}/inspections?{B(shop)}", headers=h or shop["insp"],
                    json={"template_id": shop["tpl"][key]["id"], "location_id": shop[loc], "now": True})
    assert r.status_code == 200, r.text
    return r.json()


def test_roles_ready_made_templates_and_the_inspector_login(client, shop):
    assert len(shop["tpl"]) == 9
    assert shop["tpl"]["full"]["use"] == "surprise" and shop["tpl"]["food_safety"]["use"] == "inhouse"
    assert shop["tpl"]["food_safety"]["monthly"] and shop["tpl"]["kitchen"]["use"] == "reference"
    full = client.get(f"{I}/templates/{shop['tpl']['full']['id']}?{B(shop)}", headers=shop["admin"]).json()
    assert [a["name"] for a in full["content"]["areas"]] == ["Environment", "Product", "Service", "Management"]
    # the Corporate inspector: one login, every location, Inspection only
    st = client.get(f"{I}/status", headers=shop["insp"]).json()
    assert st["is_inspector"] and st["locations"] == [] and [b["id"] for b in st["brands"]] == [shop["brand"]]
    tm = client.get("/api/task-management", headers=shop["insp"]).json()
    assert [m["key"] for m in tm["modules"]] == ["inspection"]
    assert client.get("/api/marketing/status", headers=shop["insp"]).json()["brands"] == []
    home = client.get(f"{I}/home?{B(shop)}", headers=shop["insp"]).json()
    assert home["role"] == "inspector" and home["can"]["surprise"] and not home["can"]["settings"]
    assert [t["builtin"] for t in client.get(f"{I}/templates?{B(shop)}", headers=shop["insp"]).json()] == ["full"]
    # staff: no access to inspections
    assert client.get(f"{I}/templates?{L(shop)}", headers=shop["staff"]).status_code == 403
    assert client.get(f"{I}/inspections?{L(shop)}", headers=shop["staff"]).status_code == 403
    # supervisors see the in-house templates they may do; the Inspect button follows
    sup = client.get(f"{I}/home?{L(shop)}", headers=shop["sup"]).json()
    assert [t["name"] for t in sup["inspect"]] == ["Food safety and cleanliness"]
    assert [t["builtin"] for t in client.get(f"{I}/templates?{L(shop)}", headers=shop["sup"]).json()] == ["food_safety"]
    mgr = client.get(f"{I}/templates?{L(shop)}", headers=shop["mgr"]).json()
    assert sorted(t["builtin"] for t in mgr) == ["food_safety", "full"]
    assert len(client.get(f"{I}/templates?{L(shop)}", headers=shop["owner"]).json()) == 9


def test_who_may_do_an_in_house_template_is_set_by_corporate(client, shop):
    t = client.get(f"{I}/templates/{shop['tpl']['food_safety']['id']}?{B(shop)}", headers=shop["admin"]).json()
    r = client.put(f"{I}/templates/{t['id']}?{B(shop)}", headers=shop["admin"], json={**t, "who": "manager"})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert client.get(f"{I}/home?{L(shop)}", headers=shop["sup"]).json()["inspect"] == []
    r = client.post(f"{I}/inspections?{L(shop)}", headers=shop["sup"], json={"template_id": t["id"]})
    assert r.status_code == 403 and "Ask Corporate" in r.json()["detail"]
    client.put(f"{I}/templates/{t['id']}?{B(shop)}", headers=shop["admin"], json={**t, "who": "supervisor"})
    assert client.post(f"{I}/inspections?{L(shop)}", headers=shop["mgr"], json={"template_id": t["id"]}).status_code == 403
    assert client.post(f"{I}/inspections?{L(shop)}", headers=shop["sup"], json={"template_id": t["id"]}).status_code == 200
    # owners view, they do not inspect; Corporate does surprise inspections only
    assert client.post(f"{I}/inspections?{L(shop)}", headers=shop["owner"], json={"template_id": t["id"]}).status_code == 403
    # an in-house template answers Pass, Needs attention or Fail only
    bad = {**t, "content": {"areas": [{"name": "Product", "points": [{"text": "Rate the fries", "answer": "rating"}]}]}}
    r = client.put(f"{I}/templates/{t['id']}?{B(shop)}", headers=shop["admin"], json=bad)
    assert r.status_code == 422 and "Pass, Needs attention or Fail" in r.json()["detail"]


def test_an_in_house_inspection_has_counts_no_score_and_is_never_edited(client, shop):
    insp = start_inhouse(client, shop)
    assert insp["status"] == "draft" and insp["kind"] == "inhouse" and insp["number"].endswith("I0001")
    assert insp["started_by_name"] == "Mgr" and insp["expires_at"] and insp["can"]["answer"]
    # starting again opens the same draft
    assert start_inhouse(client, shop)["id"] == insp["id"]
    pts = points(insp)
    # nothing answered yet: cannot submit
    r = submit(client, shop["mgr"], insp, L(shop), "Mgr", code=422)
    assert "13 points still need" in r["detail"]
    answer(client, shop["mgr"], insp, L(shop), {0: "fail", 1: "attention", 2: "na"})
    # a fail needs a photo when Corporate requires it for the template
    t = client.get(f"{I}/templates/{shop['tpl']['food_safety']['id']}?{B(shop)}", headers=shop["admin"]).json()
    client.put(f"{I}/templates/{t['id']}?{B(shop)}", headers=shop["admin"], json={**t, "photo_on_fail": True})
    insp2 = start_inhouse(client, shop, who="sup")
    answer(client, shop["sup"], insp2, L(shop), {0: "fail"})
    r = submit(client, shop["sup"], insp2, L(shop), "Sue", code=422)
    assert "needs a photo" in r["detail"]
    r = client.post(f"{I}/inspections/{insp2['id']}/photos?{L(shop)}&point_id={pts[0]['id']}", headers=shop["sup"], content=JPEG)
    assert r.status_code == 200 and r.json()["at"]
    # the photo rule of the draft is the template's when it was started: the manager's draft
    # (started before the change) does not need one
    r = submit(client, shop["mgr"], insp, L(shop), "Someone Else", code=422)
    assert "Type your name" in r["detail"]
    done = submit(client, shop["mgr"], insp, L(shop), "mgr")
    assert done["status"] == "submitted" and done["score"] is None and done["band"] == ""
    assert done["counts"]["ok"] == 10 and done["counts"]["attention"] == 1 and done["counts"]["fail"] == 1
    assert done["counts"]["na"] == 1 and done["counts"]["critical_fail"] == 1
    assert "Failed: CRITICAL" in done["summary"]
    # never edited after submit
    r = client.put(f"{I}/inspections/{insp['id']}/answers?{L(shop)}", headers=shop["mgr"],
                   json={"answers": [{"point_id": pts[0]["id"], "value": "pass"}]})
    assert r.status_code == 409
    # the managers and owners are told; a critical fail also goes to Corporate
    assert "inhouse" in kinds(shop["ids"]["own"]) and "critical" in kinds(shop["ids"]["own"])
    assert any("Critical point failed" in m for m in corp("critical"))
    # a correction note with a reason; the old answer stays in the note
    r = client.post(f"{I}/inspections/{insp['id']}/corrections?{L(shop)}", headers=shop["mgr"],
                    json={"reason": "Wrong cooler checked", "point_id": pts[0]["id"], "value": "pass"})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["counts"]["fail"] == 0 and c["corrections"][0]["old"] == "Fail" and c["corrections"][0]["new"] == "Pass"
    assert client.post(f"{I}/inspections/{insp['id']}/corrections?{L(shop)}", headers=shop["sup"],
                       json={"reason": "Not right"}).status_code in (403, 404)
    # supervisors see their own inspections only; Corporate sees every location's
    assert [x["id"] for x in client.get(f"{I}/inspections?{L(shop)}", headers=shop["sup"]).json()] == [insp2["id"]]
    assert client.get(f"{I}/inspections/{insp['id']}?{L(shop)}", headers=shop["sup"]).status_code == 404
    assert {x["id"] for x in client.get(f"{I}/inspections?{B(shop)}", headers=shop["admin"]).json()} == {insp["id"], insp2["id"]}
    # the other location sees nothing
    assert client.get(f"{I}/inspections/{insp['id']}?{L(shop, 'b')}", headers=shop["bmgr"]).status_code == 404
    pdf = client.get(f"{I}/inspections/{insp['id']}/pdf?{L(shop)}", headers=shop["owner"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_scoring_by_area_weights_bands_and_the_critical_rules():
    content = {"areas": [
        {"id": "aaaa1", "name": "Environment", "weight": 1, "points": [
            {"id": "p1", "text": "Floors", "answer": "pnf", "critical": False, "points": 2, "weight": 1},
            {"id": "p2", "text": "Pests", "answer": "ypn", "critical": True, "points": 2, "weight": 1},
            {"id": "p3", "text": "Music", "answer": "pnf", "critical": False, "points": 5, "weight": 1}]},
        {"id": "aaaa2", "name": "Service", "weight": 3, "points": [
            {"id": "p4", "text": "Friendly", "answer": "rating", "critical": False, "points": 4, "weight": 1},
            {"id": "p5", "text": "Minutes", "answer": "number", "max": 5, "min": None, "critical": False,
             "points": 1, "weight": 2}]}]}
    ans = {"p1": {"value": "pass"}, "p2": {"value": "partial"}, "p3": {"value": "na"},
           "p4": {"value": "4"}, "p5": {"value": "4.5"}}
    r = ins.compute(content, ans, {"critical_rule": "cap"}, True, ins.DEFAULT_BANDS)
    # Environment: (2 + 1) / 4 = 75 (Not applicable is left out); Service: (3 + 2) / 6 = 83.3
    assert r["area_scores"] == {"aaaa1": 75.0, "aaaa2": 83.3}
    assert r["score"] == round((75 * 1 + 83.3 * 3) / 4, 1) == 81.2 and r["band"] == "Good"
    assert r["counts"]["na"] == 1 and r["counts"]["attention"] == 1
    ans["p2"] = {"value": "no"}
    ans["p5"] = {"value": "7"}  # above the highest: a fail
    capped = ins.compute(content, ans, {"critical_rule": "cap", "cap_pct": 69}, True, ins.DEFAULT_BANDS)
    assert capped["raw_score"] == round((50 * 1 + 50 * 3) / 4, 1) and capped["score"] == 50.0
    ans["p1"] = {"value": "pass"}
    ans["p4"] = {"value": "5"}
    ans["p5"] = {"value": "3"}
    hi = ins.compute(content, ans, {"critical_rule": "cap", "cap_pct": 79}, True, ins.DEFAULT_BANDS)
    assert hi["raw_score"] > 79 and hi["score"] == 79 and hi["band"] == "Needs improvement"
    failed = ins.compute(content, ans, {"critical_rule": "fail"}, True, ins.DEFAULT_BANDS)
    assert failed["failed"] and failed["band"] == "Failing" and failed["band_color"] == "red"
    assert ins.compute(content, ans, {}, False, [])["score"] is None


def test_a_surprise_inspection_is_never_shown_to_the_location_before_it_is_done(client, shop):
    when = (datetime.now() + timedelta(days=3)).replace(microsecond=0).isoformat()[:16]
    r = client.post(f"{I}/inspections?{B(shop)}", headers=shop["admin"], json={
        "template_id": shop["tpl"]["full"]["id"], "location_id": shop["a"], "now": False,
        "planned_at": when, "inspector_id": shop["ids"]["ivy"]})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["status"] == "planned" and plan["inspector_name"] == "Ivy"
    assert "planned" in kinds(shop["ids"]["ivy"])
    for who in ("owner", "mgr", "sup"):
        assert client.get(f"{I}/inspections?{L(shop)}", headers=shop[who]).json() == []
        assert client.get(f"{I}/inspections/{plan['id']}?{L(shop)}", headers=shop[who]).status_code == 404
        assert kinds(shop["ids"][{"owner": "own", "mgr": "mgr", "sup": "sue"}[who]]) == []
    # a location cannot start or delete one
    assert client.post(f"{I}/inspections/{plan['id']}/cancel?{L(shop)}", headers=shop["mgr"]).status_code == 404
    r = client.post(f"{I}/inspections?{L(shop)}", headers=shop["mgr"], json={"template_id": shop["tpl"]["full"]["id"]})
    assert r.status_code == 403
    home = client.get(f"{I}/home?{B(shop)}", headers=shop["insp"]).json()
    assert [p["id"] for p in home["planned"]] == [plan["id"]]
    insp = client.post(f"{I}/inspections/{plan['id']}/start?{B(shop)}", headers=shop["insp"]).json()
    assert insp["status"] == "draft" and insp["started_by_name"] == "Ivy"
    assert client.get(f"{I}/inspections/{plan['id']}?{L(shop)}", headers=shop["mgr"]).status_code == 404
    pts = points(insp)
    crit = next(n for n, p in enumerate(pts) if p["critical"])
    fails = {3: "fail", crit: "fail", 15: "attention"}
    answer(client, shop["insp"], insp, B(shop), fails, comment="Seen at 2 pm")
    done = submit(client, shop["insp"], insp, B(shop), "Ivy")
    assert done["status"] == "submitted" and done["score"] is not None and done["band"]
    assert done["score"] <= 79  # a failed critical point caps the grade (the default rule)
    assert done["benchmark"]["average"] == done["score"] and done["benchmark"]["locations"] == 1
    # failed points made corrective actions for the location (not the needs-attention one)
    with SessionLocal() as db:
        acts = list(db.scalars(select(InAction).where(InAction.inspection_id == insp["id"])))
    assert len(acts) == 2 and all(a.level == "fail" and a.status == "open" and not a.user_id for a in acts)
    assert {a.priority for a in acts} == {"high", "normal"}
    # now the location is told and sees the result; Corporate too
    assert "surprise" in kinds(shop["ids"]["mgr"]) and "surprise" in kinds(shop["ids"]["own"])
    assert "critical" in kinds(shop["ids"]["own"]) and corp("surprise")
    got = client.get(f"{I}/inspections/{insp['id']}?{L(shop)}", headers=shop["mgr"]).json()
    assert got["score"] == done["score"] and got["can"]["actions"] and not got["can"]["correct"]
    assert client.get(f"{I}/inspections/{insp['id']}?{L(shop)}", headers=shop["sup"]).status_code == 404
    # only Corporate corrects a surprise score
    assert client.post(f"{I}/inspections/{insp['id']}/corrections?{L(shop)}", headers=shop["owner"],
                       json={"reason": "Too strict"}).status_code == 403
    r = client.post(f"{I}/inspections/{insp['id']}/corrections?{B(shop)}", headers=shop["admin"],
                    json={"reason": "The pest point was a misread", "point_id": pts[crit]["id"], "value": "pass"})
    assert r.status_code == 200 and r.json()["score"] > done["score"] and r.json()["corrections"][0]["score"]
    assert "correction" in kinds(shop["ids"]["mgr"])


def test_a_poor_surprise_inspection_needs_an_action_plan_and_failing_alerts(client, shop):
    insp = surprise(client, shop)
    answer(client, shop["insp"], insp, B(shop), default="fail")
    done = submit(client, shop["insp"], insp, B(shop), "ivy")
    assert done["band"] == "Failing" and done["band_color"] == "red" and done["plan_required"]
    assert "failing" in kinds(shop["ids"]["mgr"]) and "plan" in kinds(shop["ids"]["own"]) and corp("failing")
    got = client.get(f"{I}/inspections/{insp['id']}?{L(shop)}", headers=shop["owner"]).json()
    assert got["can"]["write_plan"]
    r = client.put(f"{I}/inspections/{insp['id']}/plan?{L(shop)}", headers=shop["owner"],
                   json={"text": "Deep clean and retrain the line", "follow_up": (date.today() - timedelta(days=3)).isoformat()})
    assert r.status_code == 422
    r = client.put(f"{I}/inspections/{insp['id']}/plan?{L(shop)}", headers=shop["owner"],
                   json={"text": "Deep clean and retrain the line", "follow_up": (date.today() + timedelta(days=14)).isoformat()})
    assert r.status_code == 200 and r.json()["plan"]["by"] == "Own"
    assert any("sent the action plan" in m for m in corp("plan"))
    # a follow-up covers just the points that failed
    r = client.post(f"{I}/inspections?{B(shop)}", headers=shop["admin"], json={"follow_up_of": insp["id"], "now": True})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["follow_up_of"] == insp["id"] and len(points(f)) == len(points(insp)) and f["name"].startswith("Follow-up")


def test_corrective_actions_are_given_fixed_with_a_photo_and_closed(client, shop):
    insp = start_inhouse(client, shop)
    answer(client, shop["mgr"], insp, L(shop), {0: "fail", 1: "attention"})
    insp = submit(client, shop["mgr"], insp, L(shop), "Mgr")
    pts = points(insp)
    r = client.post(f"{I}/actions?{L(shop)}", headers=shop["sup"], json={
        "inspection_id": insp["id"], "point_id": pts[0]["id"], "description": "Fix it"})
    assert r.status_code in (403, 404)
    r = client.post(f"{I}/actions?{L(shop)}", headers=shop["mgr"], json={
        "inspection_id": insp["id"], "point_id": pts[2]["id"], "description": "Nothing to fix"})
    assert r.status_code == 422  # a point that passed
    due = (date.today() + timedelta(days=2)).isoformat()
    r = client.post(f"{I}/actions?{L(shop)}", headers=shop["mgr"], json={
        "inspection_id": insp["id"], "point_id": pts[0]["id"], "description": "Fix the walk-in door seal",
        "user_id": shop["ids"]["sam"], "due_date": due, "priority": "high"})
    assert r.status_code == 200, r.text
    act = r.json()
    assert act["user_name"] == "Sam" and act["critical"] and "assigned" in kinds(shop["ids"]["sam"])
    assert client.post(f"{I}/actions?{L(shop)}", headers=shop["mgr"], json={
        "inspection_id": insp["id"], "point_id": pts[0]["id"], "description": "Again"}).status_code == 409
    # staff see the action given to them, not the inspection
    home = client.get(f"{I}/home?{L(shop)}", headers=shop["staff"]).json()
    assert [a["id"] for a in home["my_actions"]] == [act["id"]] and home["can"]["inspections"] is False
    staff_view = client.get(f"{I}/actions/{act['id']}?{L(shop)}", headers=shop["staff"]).json()
    assert staff_view["can"]["fix"] and not staff_view["can"]["close"] and not staff_view["inspection"]["visible"]
    assert client.get(f"{I}/inspections/{insp['id']}?{L(shop)}", headers=shop["staff"]).status_code == 404
    # fixing needs a comment and an after photo
    r = client.post(f"{I}/actions/{act['id']}/fix?{L(shop)}", headers=shop["staff"], json={"comment": "New seal fitted"})
    assert r.status_code == 422 and "after photo" in r.json()["detail"]
    up = client.post(f"{I}/files?kind=after&{L(shop)}", headers=shop["staff"], content=JPEG)
    assert up.status_code == 200
    r = client.post(f"{I}/actions/{act['id']}/fix?{L(shop)}", headers=shop["staff"],
                    json={"comment": "New seal fitted", "photo_ids": [up.json()["id"]]})
    assert r.status_code == 200 and r.json()["status"] == "fixed" and r.json()["fix_photos"]
    assert "fixed" in kinds(shop["ids"]["mgr"])
    assert client.get(up.json()["url"], headers=shop["mgr"]).status_code == 200
    assert client.get(up.json()["url"], headers=shop["bmgr"]).status_code == 404
    assert client.post(f"{I}/actions/{act['id']}/close?{L(shop)}", headers=shop["staff"], json={}).status_code == 403
    r = client.post(f"{I}/actions/{act['id']}/close?{L(shop)}", headers=shop["mgr"], json={"note": "Checked"})
    assert r.json()["status"] == "closed"
    r = client.post(f"{I}/actions/{act['id']}/reopen?{L(shop)}", headers=shop["mgr"], json={"note": "Leaking again"})
    assert r.json()["status"] == "open" and "reopened" in kinds(shop["ids"]["sam"])
    # overdue: the managers and owners, once
    with SessionLocal() as db:
        db.get(InAction, act["id"]).due_date = date.today() - timedelta(days=2)
        db.commit()
        ins.sweep(db)
        ins.sweep(db)
    assert kinds(shop["ids"]["own"]).count("overdue") == 1 and kinds(shop["ids"]["mgr"]).count("overdue") == 1
    assert "overdue" not in kinds(shop["ids"]["sam"])
    assert client.get(f"{I}/home?{L(shop)}", headers=shop["mgr"]).json()["counts"]["overdue"] == 1
    # the Repair List and a checklist task need the Checklist module
    assert client.post(f"{I}/actions/{act['id']}/repair?{L(shop)}", headers=shop["mgr"]).status_code == 422
    turn_on(client, shop["admin"], shop["a"], module="checklist")
    r = client.post(f"{I}/actions/{act['id']}/repair?{L(shop)}", headers=shop["mgr"])
    assert r.status_code == 200 and r.json()["repair_id"]
    with SessionLocal() as db:
        item = db.get(RepairItem, r.json()["repair_id"])
        assert item.source == "inspection" and item.location_id == shop["a"]
        c = CkChecklist(brand_id=shop["brand"], location_id=shop["a"], name="Closing", kind="closing",
                        draft={"sections": [{"id": "s1abc", "name": "Kitchen", "tasks": []}]})
        db.add(c)
        db.commit()
        cid = c.id
    assert [c["name"] for c in client.get(f"{I}/checklists?{L(shop)}", headers=shop["mgr"]).json()] == ["Closing"]
    r = client.post(f"{I}/actions/{act['id']}/checklist?{L(shop)}", headers=shop["mgr"], json={"checklist_id": cid})
    assert r.status_code == 200 and r.json()["checklist"]["name"] == "Closing"
    r = client.post(f"{I}/templates/{shop['tpl']['food_safety']['id']}/checklist?{L(shop)}", headers=shop["mgr"],
                    json={"checklist_id": cid})
    assert r.status_code == 200
    with SessionLocal() as db:
        draft = db.get(CkChecklist, cid).draft
    sec = next(x for x in draft["sections"] if x["name"] == "From inspections")
    assert [t["text"][:22] for t in sec["tasks"]] == [pts[0]["text"][:22], "Do the in-house inspec"]
    csv = client.get(f"{I}/actions/export?format=csv&{L(shop)}", headers=shop["mgr"])
    assert csv.status_code == 200 and "Fix the walk-in door seal" in csv.text


def test_template_versions_copies_locks_import_and_export(client, shop):
    full = client.get(f"{I}/templates/{shop['tpl']['full']['id']}?{B(shop)}", headers=shop["admin"]).json()
    insp = surprise(client, shop)
    # Corporate locks a critical point; every change is a new version
    content = full["content"]
    crit = next(p for a in content["areas"] for p in a["points"] if p["critical"])
    crit["locked"] = True
    content["areas"][0]["points"].append({"text": "Patio is clean", "answer": "ypn", "points": 3})
    r = client.put(f"{I}/templates/{full['id']}?{B(shop)}", headers=shop["admin"], json={**full, "content": content})
    assert r.status_code == 200 and r.json()["version"] == 2
    vers = client.get(f"{I}/templates/{full['id']}/versions?{B(shop)}", headers=shop["admin"]).json()
    assert [v["number"] for v in vers] == [2, 1] and "Added 1" in vers[0]["changes"][0]
    # the inspection already started keeps its version
    again = client.get(f"{I}/inspections/{insp['id']}?{B(shop)}", headers=shop["insp"]).json()
    assert again["version"] == 1 and len(points(again)) == 24
    # owners add templates only when Corporate allows it
    r = client.post(f"{I}/templates/{full['id']}/copy?{L(shop)}", headers=shop["owner"], json={})
    assert r.status_code == 403
    st = client.get(f"{I}/settings?{B(shop)}", headers=shop["admin"]).json()
    assert client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={**st, "owners_add": True}).status_code == 200
    r = client.post(f"{I}/templates/{full['id']}/copy?{L(shop)}", headers=shop["owner"], json={"name": "Our walk-through"})
    assert r.status_code == 200, r.text
    mine = r.json()
    assert mine["use"] == "inhouse" and mine["changed_answers"] == 1 and mine["location_ids"] == [shop["a"]]
    locked = next(p for a in mine["content"]["areas"] for p in a["points"] if p["locked"])
    locked["text"] = "Pests are fine"
    r = client.put(f"{I}/templates/{mine['id']}?{L(shop)}", headers=shop["owner"], json=mine)
    assert r.status_code == 422 and "locked by Corporate" in r.json()["detail"]
    # Corporate locks a whole template: locations cannot copy it
    client.put(f"{I}/templates/{full['id']}?{B(shop)}", headers=shop["admin"], json={**full, "content": content, "locked": True})
    assert client.post(f"{I}/templates/{full['id']}/copy?{L(shop)}", headers=shop["owner"], json={}).status_code == 403
    # import from CSV: a preview with the problem rows; nothing saved yet
    csv = ("Area,Point,Answer type,Critical,Photo required,Comment required,Points,Weight\n"
           "Environment,Floors are clean,Pass,No,Optional,Optional,1,\n"
           ",Lights work,,No,No,No,,\n"
           "Service,Greeting,stars,No,,,two,\n"
           "Product,,Number,,,,,\n").encode()
    r = client.post(f"{I}/templates/import?name=my-list.csv&{B(shop)}", headers=shop["admin"], content=csv)
    assert r.status_code == 200, r.text
    prev = r.json()
    assert [a["name"] for a in prev["areas"]] == ["Environment", "Service"] and len(prev["problems"]) == 2
    assert prev["areas"][1]["points"][0]["answer"] == "rating" and not prev["only_pnf"]
    assert client.post(f"{I}/templates/import?name=x.pdf&{B(shop)}", headers=shop["admin"],
                       content=b"%PDF-1.4 x").status_code == 422
    r = client.post(f"{I}/templates?{B(shop)}", headers=shop["admin"],
                    json={"name": prev["name"], "use": "surprise", "content": {"areas": prev["areas"]}})
    assert r.status_code == 200 and r.json()["points"] == 3
    for fmt, magic in (("xlsx", b"PK"), ("csv", b"\xef\xbb\xbfArea"), ("pdf", b"%PDF")):
        x = client.get(f"{I}/templates/{full['id']}/export?format={fmt}&{L(shop)}", headers=shop["mgr"])
        assert x.status_code == 200 and x.content.startswith(magic), fmt
    assert client.get(f"{I}/blank?format=xlsx&{L(shop)}", headers=shop["owner"]).content[:2] == b"PK"


def test_the_monthly_in_house_inspection_reminders(client, shop):
    today = date.today()
    last = ins.month_bounds(today)[1]
    with SessionLocal() as db:
        st = ins.settings(db, shop["brand"])
        st.due_day, st.remind_days = 0, 7  # due on the month's last day, a reminder a week before
        db.commit()
        ins.sweep(db, datetime.combine(last - timedelta(days=10), datetime.min.time()) + timedelta(hours=20))
        assert kinds(shop["ids"]["sue"]) == []
        ins.sweep(db, datetime.combine(last - timedelta(days=3), datetime.min.time()) + timedelta(hours=20))
    # due soon: the people allowed to do it and the managers
    assert "due" in kinds(shop["ids"]["sue"]) and "due" in kinds(shop["ids"]["mgr"])
    assert "due" not in kinds(shop["ids"]["own"]) and "due" not in kinds(shop["ids"]["sam"])
    home = client.get(f"{I}/home?{L(shop)}", headers=shop["mgr"]).json()
    assert home["due"][0]["name"] == "Food safety and cleanliness" and not home["due"][0]["done_id"]
    # not done by its due date: the managers and owners
    with SessionLocal() as db:
        ins.sweep(db, datetime.combine(last + timedelta(days=2), datetime.min.time()) + timedelta(hours=20))
    assert "not_done" in kinds(shop["ids"]["own"]) and "not_done" in kinds(shop["ids"]["mgr"])
    assert "not_done" not in kinds(shop["ids"]["sue"])
    # done this month: no more reminders
    insp = start_inhouse(client, shop)
    answer(client, shop["mgr"], insp, L(shop))
    submit(client, shop["mgr"], insp, L(shop), "Mgr")
    home = client.get(f"{I}/home?{L(shop)}", headers=shop["mgr"]).json()
    assert home["due"][0]["done_id"] == insp["id"]
    # a draft not finished within the set time closes
    late = start_inhouse(client, shop, who="sup")
    with SessionLocal() as db:
        db.get(InInspection, late["id"]).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
        ins.sweep(db)
        assert db.get(InInspection, late["id"]).status == "expired"
    assert "expired" in kinds(shop["ids"]["sue"])
    r = client.put(f"{I}/inspections/{late['id']}/answers?{L(shop)}", headers=shop["sup"],
                   json={"answers": [{"point_id": points(late)[0]["id"], "value": "pass"}]})
    assert r.status_code == 409


def test_rankings_use_surprise_inspections_only_and_locations_see_what_corporate_set(client, shop):
    for loc, fails in (("a", {0: "fail"}), ("b", {}), ("b", {1: "fail"})):
        insp = surprise(client, shop, loc=loc)
        answer(client, shop["insp"], insp, B(shop), fails)
        submit(client, shop["insp"], insp, B(shop), "Ivy")
    # an in-house inspection never counts
    i2 = start_inhouse(client, shop)
    answer(client, shop["mgr"], i2, L(shop))
    submit(client, shop["mgr"], i2, L(shop), "Mgr")
    st = client.get(f"{I}/settings?{B(shop)}", headers=shop["admin"]).json()
    assert client.post(f"{I}/ranking/publish?{B(shop)}", headers=shop["admin"],
                       json={"template_id": shop["tpl"]["full"]["id"]}).status_code == 422  # ranking is off
    client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={**st, "ranking": True, "ranking_view": "own",
                                                                         "reward": "Pizza lunch for the team"})
    live = client.get(f"{I}/ranking?{B(shop)}", headers=shop["admin"]).json()["ranking"]
    rows = live["rows"]
    assert [r["name"] for r in rows] == ["Red Deer South", "Kensington"] and rows[0]["count"] == 2
    assert rows[0]["rank"] == 1 and live["best"]["name"] == "Red Deer South" and live["by_area"]
    r = client.post(f"{I}/ranking/publish?{B(shop)}", headers=shop["admin"], json={"template_id": shop["tpl"]["full"]["id"]})
    assert r.status_code == 200
    assert "ranking" in kinds(shop["ids"]["mgr"]) and "ranking" in kinds(shop["ids"]["own"])
    assert "ranking" not in kinds(shop["ids"]["sue"])
    seen = client.get(f"{I}/rankings?{L(shop)}", headers=shop["mgr"]).json()["rankings"][0]
    assert [r["name"] for r in seen["rows"]] == ["Kensington"] and seen["rows"][0]["rank"] == 2 and seen["total"] == 2
    assert not seen["top_is_mine"]
    top = client.get(f"{I}/rankings?{L(shop, 'b')}", headers=shop["bmgr"]).json()["rankings"][0]
    assert top["top_is_mine"] and top["reward"] == "Pizza lunch for the team"
    assert client.get(f"{I}/rankings?{L(shop)}", headers=shop["sup"]).status_code == 403
    # a minimum number of inspections to be ranked
    client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={**st, "ranking": True, "ranking_min": 2})
    live = client.get(f"{I}/ranking?{B(shop)}", headers=shop["admin"]).json()["ranking"]
    assert [r["name"] for r in live["rows"]] == ["Red Deer South"] and [r["name"] for r in live["not_ranked"]] == ["Kensington"]
    client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={**st, "ranking": True, "ranking_view": "none"})
    assert client.get(f"{I}/rankings?{L(shop)}", headers=shop["mgr"]).json()["rankings"] == []
    # the benchmark: the franchise average and the best location's score
    last = client.get(f"{I}/home?{L(shop)}", headers=shop["mgr"]).json()["last_surprise"]
    assert last["benchmark"]["locations"] == 2 and last["benchmark"]["best_location"] is None
    rep = client.get(f"{I}/reports?{B(shop)}", headers=shop["admin"]).json()
    assert len(rep["surprise"]) == 3 and {x["name"] for x in rep["side"]} == {"Kensington", "Red Deer South"}
    assert sum(m["needing"] + m["inspections"] for m in rep["inhouse"][0]["months"]) >= 1
    own = client.get(f"{I}/reports?{L(shop)}", headers=shop["owner"]).json()
    assert [x["name"] for x in own["side"]] == ["Kensington"]


def test_photos_are_time_stamped_kept_and_compared_over_time(client, shop):
    first = start_inhouse(client, shop)
    pid = points(first)[0]["id"]
    r = client.post(f"{I}/inspections/{first['id']}/photos?{L(shop)}&point_id={pid}&device_at=2026-01-05T10:00:00Z",
                    headers=shop["mgr"], content=JPEG)
    assert r.status_code == 200 and r.json()["device_at"].startswith("2026-01-05T10:00")
    url = r.json()["url"]
    assert client.post(f"{I}/inspections/{first['id']}/photos?{L(shop)}&point_id={pid}", headers=shop["sup"],
                       content=JPEG).status_code in (403, 404)
    assert client.post(f"{I}/inspections/{first['id']}/photos?{L(shop)}&point_id={pid}", headers=shop["mgr"],
                       content=b"not a picture").status_code == 422
    assert client.delete(url, headers=shop["mgr"]).status_code == 405  # never deleted
    # offline answers keep the phone's time; the answer time is the server's
    r = client.put(f"{I}/inspections/{first['id']}/answers?{L(shop)}", headers=shop["mgr"], json={"answers": [
        {"point_id": pid, "value": "fail", "comment": "Door seal torn", "device_at": "2020-01-01T08:00:00Z"}]})
    assert r.status_code == 200
    with SessionLocal() as db:
        a = db.scalar(select(InAnswer).where(InAnswer.inspection_id == first["id"], InAnswer.point_id == pid))
        assert a.device_at == datetime(2020, 1, 1, 8, 0) and a.answered_at > utcnow() - timedelta(minutes=5)
    answer(client, shop["mgr"], first, L(shop), {0: "fail"}, comment="Door seal torn")
    submit(client, shop["mgr"], first, L(shop), "Mgr")
    second = start_inhouse(client, shop)
    hist = client.get(f"{I}/inspections/{second['id']}/history?point_id={pid}&{L(shop)}", headers=shop["mgr"]).json()
    assert [h["inspection_id"] for h in hist] == [first["id"]] and hist[0]["photos"][0]["url"] == url
    assert client.get(url, headers=shop["owner"]).status_code == 200
    assert client.get(url, headers=shop["bmgr"]).status_code == 404
    assert client.get(url, headers=shop["insp"]).status_code == 404  # in-house: not the inspectors'
    assert client.get(url, headers=shop["admin"]).status_code == 200


def test_records_and_photos_are_kept_for_2_years(client, shop):
    insp = start_inhouse(client, shop)
    pid = points(insp)[0]["id"]
    client.post(f"{I}/inspections/{insp['id']}/photos?{L(shop)}&point_id={pid}", headers=shop["mgr"], content=JPEG)
    answer(client, shop["mgr"], insp, L(shop))
    submit(client, shop["mgr"], insp, L(shop), "Mgr")
    with SessionLocal() as db:
        assert ins.purge(db, utcnow() + timedelta(days=700)) == 0
        assert ins.purge(db, utcnow() + timedelta(days=732)) == 1
        assert db.get(InInspection, insp["id"]) is None
        assert not list(db.scalars(select(InFile).where(InFile.inspection_id == insp["id"])))
        assert not list(db.scalars(select(InAnswer).where(InAnswer.inspection_id == insp["id"])))
        assert db.get(InTemplate, shop["tpl"]["food_safety"]["id"]) is not None


def test_settings_bands_and_areas(client, shop):
    st = client.get(f"{I}/settings?{B(shop)}", headers=shop["admin"]).json()
    assert [b["name"] for b in st["bands"]] == ["Excellent", "Good", "Needs improvement", "Failing"]
    assert client.get(f"{I}/settings?{B(shop)}", headers=shop["insp"]).status_code == 403
    r = client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={
        **st, "areas": ["Environment", "Product", "Service", "Management", "Delivery"],
        "bands": [{"min": 85, "name": "Gold", "color": "green"}, {"min": 10, "name": "Work on it", "color": "red"}],
        "emails": ["ops@example.com"]})
    assert r.status_code == 200, r.text
    assert r.json()["bands"][-1] == {"min": 0, "name": "Work on it", "color": "red"}
    assert client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"], json={**st, "emails": ["nope"]}).status_code == 422
    assert client.put(f"{I}/settings?{B(shop)}", headers=shop["admin"],
                      json={**st, "bands": [{"min": 50, "name": "A"}, {"min": 50, "name": "B"}]}).status_code == 422
    home = client.get(f"{I}/home?{B(shop)}", headers=shop["admin"]).json()
    assert home["areas"][-1] == "Delivery" and home["can"]["settings"] and len(home["side"]) == 2
