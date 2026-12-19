"""Corporate Panel: the brand's plan, the Corporate team's access, scored corporate inspections,
openings, the library, and the team's reach into the Phase 1 modules."""
from datetime import date, timedelta

import pytest

from app import corporate as co
from tests.conftest import login
from tests.test_phase1 import turn_on
from tests.test_portal import add, brand_id

C = "/api/corporate"
PDF = b"%PDF-1.4\n%test\n"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")


@pytest.fixture()
def hq(client, auth):
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    bid = a["brand_id"]
    r = client.put(f"{C}/plan", headers=auth, json={"brand_id": bid, "taken": True})
    assert r.status_code == 200, r.text
    return {"a": a["id"], "b": b["id"], "brand": bid, "admin": auth}


def member(client, hq, email, title="Area manager", levels=None, locs=None, active=True):
    body = {"brand_id": hq["brand"], "name": email.split("@")[0].title(), "email": email,
            "password": "team-password-1", "title": title,
            "levels": levels if levels is not None else co.ROLE_PRESETS[title], "locs": locs or [],
            "active": active}
    r = client.post(f"{C}/team", headers=hq["admin"], json=body)
    assert r.status_code == 200, r.text
    return r.json(), login(client, email, "team-password-1")


def answers(tpl, value="yes", **override):
    out = {}
    for s in tpl["sections"]:
        for p in s["points"]:
            out[p["id"]] = {"r": override.get(p["id"], value)}
    return out


def inspection(client, hq, h, loc="a", value="yes", submit=True, sc=None, **override):
    tpl = client.get(f"{C}/template?brand_id={hq['brand']}", headers=h).json()["template"]
    return client.post(f"{C}/inspections", headers=h, json={
        "brand_id": hq["brand"], "location_id": hq[loc], "day": date.today().isoformat(), "kind": "Surprise",
        "inspector": "Kunal", "answers": answers(tpl, value, **override),
        "sc": sc if sc is not None else {"serv": "Friendly team"}, "submit": submit}), tpl


def test_the_panel_opens_only_for_brands_that_have_taken_it(client, auth):
    a = add(client, auth)
    assert client.get(f"{C}/status", headers=auth).json()["brands"] == []
    assert client.get(f"{C}/overview?brand_id={a['brand_id']}", headers=auth).status_code == 404
    client.put(f"{C}/plan", headers=auth, json={"brand_id": a["brand_id"], "taken": True})
    st = client.get(f"{C}/status", headers=auth).json()
    assert [b["id"] for b in st["brands"]] == [a["brand_id"]] and st["brands"][0]["editor"]
    assert set(st["brands"][0]["levels"].values()) == {"full"} and st["task_count"] == 153


def test_scoring_is_the_average_of_the_section_scores_with_grades(client, hq):
    tpl = co.default_template()
    first_env = tpl["sections"][0]["points"][0]["id"]
    r = co.score(tpl, answers(tpl, **{first_env: "no"}))
    assert [s["pct"] for s in r["sections"]] == [94.1, 100.0, 100.0]
    assert r["score"] == 98.0 and r["grade"]["name"] == "Excellent" and r["fails"] == 1
    # N/A points are left out; a section with every point N/A is left out of the average
    na = answers(tpl, "na")
    na.update({p["id"]: {"r": "yes"} for p in tpl["sections"][1]["points"]})
    assert co.score(tpl, na)["score"] == 100.0
    assert co.grade(85)["name"] == "Meets standard" and co.grade(72)["name"] == "Needs improvement"
    assert co.grade(69.9)["name"] == "Below standard" and co.grade(95, critical=1)["name"] == "Critical fail"
    assert sum(len(s["points"]) for s in tpl["sections"]) == 42


def test_required_points_and_comments_block_submitting(client, hq):
    tpl = client.get(f"{C}/template?brand_id={hq['brand']}", headers=hq["admin"]).json()["template"]
    req = [p["id"] for p in tpl["sections"][2]["points"] if p["required"]]
    assert len(req) == 3
    a = answers(tpl)
    del a[req[0]]
    r = client.post(f"{C}/inspections", headers=hq["admin"], json={
        "brand_id": hq["brand"], "location_id": hq["a"], "day": date.today().isoformat(),
        "inspector": "Kunal", "answers": a, "sc": {}, "submit": True})
    assert r.status_code == 422 and "Is the quality of the food" in r.json()["detail"] \
        and "Service comments" in r.json()["detail"]
    # a draft can be saved, then finished
    r = client.post(f"{C}/inspections", headers=hq["admin"], json={
        "brand_id": hq["brand"], "location_id": hq["a"], "day": date.today().isoformat(),
        "inspector": "Kunal", "answers": a, "submit": False})
    assert r.status_code == 200 and r.json()["status"] == "draft"
    iid = r.json()["id"]
    r = client.put(f"{C}/inspections/{iid}", headers=hq["admin"], json={
        "brand_id": hq["brand"], "location_id": hq["a"], "day": date.today().isoformat(),
        "inspector": "Kunal", "answers": answers(tpl), "sc": {"serv": "Great"}, "submit": True})
    assert r.status_code == 200 and r.json()["status"] == "submitted" and r.json()["score"] == 100.0
    csv = client.get(f"{C}/inspections/{iid}/csv", headers=hq["admin"]).text
    assert "OVERALL SCORE" in csv and csv.count("\n") == 42 + 3 + 2
    ov = client.get(f"{C}/overview?brand_id={hq['brand']}", headers=hq["admin"]).json()
    assert ov["network_score"] == 100.0 and ov["leaderboard"][0]["grade"]["name"] == "Excellent"
    assert [d["location"] for d in ov["due"]] == ["Red Deer South"]


def test_the_checklist_is_changed_with_full_access_only(client, hq):
    tpl = client.get(f"{C}/template?brand_id={hq['brand']}", headers=hq["admin"]).json()["template"]
    tpl["sections"][0]["points"][0]["weight"] = 2.3  # weights go in steps of 0.5
    tpl["sections"][0]["points"][0]["critical"] = True
    r = client.put(f"{C}/template", headers=hq["admin"], json={"brand_id": hq["brand"], "template": tpl})
    assert r.status_code == 200 and r.json()["template"]["sections"][0]["points"][0]["weight"] == 2.5
    _, am = member(client, hq, "amar@example.com")
    assert client.put(f"{C}/template", headers=am, json={"brand_id": hq["brand"], "template": tpl}).status_code == 403
    # inspections keep the checklist they were scored on
    first = tpl["sections"][0]["points"][0]["id"]
    r, _ = inspection(client, hq, hq["admin"], **{first: "no"})
    assert r.json()["grade"]["name"] == "Critical fail" and r.json()["critical"] == 1


def test_an_area_manager_sees_only_their_locations_and_sections(client, hq):
    m, am = member(client, hq, "amar@example.com", locs=[hq["a"]])
    assert m["location_names"] == ["Kensington"]
    st = client.get(f"{C}/status", headers=am).json()
    assert st["brands"][0]["levels"]["inspections"] == "edit" and not st["brands"][0]["editor"]
    assert [l["name"] for l in client.get(f"{C}/locations?brand_id={hq['brand']}", headers=am).json()] == ["Kensington"]
    assert inspection(client, hq, am)[0].status_code == 200
    assert inspection(client, hq, am, loc="b")[0].status_code == 422
    inspection(client, hq, hq["admin"], loc="b")
    assert [i["location"] for i in client.get(f"{C}/inspections?brand_id={hq['brand']}", headers=am).json()] == ["Kensington"]
    assert client.get(f"{C}/inventory?brand_id={hq['brand']}", headers=am).status_code == 403
    assert client.get(f"{C}/team?brand_id={hq['brand']}", headers=am).status_code == 403
    assert "inventory" not in client.get(f"{C}/overview?brand_id={hq['brand']}", headers=am).json() \
        and "low_stock" not in client.get(f"{C}/overview?brand_id={hq['brand']}", headers=am).json()
    # paused: nothing at all
    r = client.put(f"{C}/team/{m['id']}?brand_id={hq['brand']}", headers=hq["admin"],
                   json={**{k: m[k] for k in ("title", "levels", "locs")}, "active": False})
    assert r.status_code == 200
    assert client.get(f"{C}/status", headers=am).json()["brands"] == []
    log = client.get(f"{C}/team?brand_id={hq['brand']}", headers=hq["admin"]).json()["log"]
    assert len(log) == 2 and "paused" in log[0]["change"]


def test_view_only_cannot_change_anything(client, hq):
    _, acc = member(client, hq, "acc@example.com", title="Accountant / legal")
    assert client.get(f"{C}/openings?brand_id={hq['brand']}", headers=acc).status_code == 200
    r = client.post(f"{C}/openings", headers=acc, json={"brand_id": hq["brand"], "name": "Hague"})
    assert r.status_code == 403 and "view-only" in r.json()["detail"]
    assert client.get(f"{C}/inspections?brand_id={hq['brand']}", headers=acc).status_code == 403


def test_an_opening_gets_the_153_task_checklist_dated_from_opening_day(client, hq):
    target = date.today() + timedelta(days=60)
    r = client.post(f"{C}/openings", headers=hq["admin"], json={
        "brand_id": hq["brand"], "name": "Hague", "target": target.isoformat(),
        "details": {"city": "Hague", "province": "SK", "franchisee": "Between The Buns"}})
    o = r.json()
    assert r.status_code == 200 and o["total"] == 153 and len({t["section"] for t in o["tasks"]}) == 18
    by = {t["section"][:3]: t["due"] for t in o["tasks"] if t["offset"] is not None}
    assert by["16."] == (target - timedelta(days=7)).isoformat() and by["17."] == (target - timedelta(days=1)).isoformat()
    assert by["18."] == target.isoformat() and all(not t["due"] for t in o["tasks"] if t["offset"] is None)
    t0 = o["tasks"][0]
    assert t0["title"] == "Franchise agreement signed" and t0["hint"] == "Head office"
    r = client.put(f"{C}/openings/{o['id']}/tasks/{t0['id']}", headers=hq["admin"],
                   json={"company": "Smith Law", "phone": "306-555-1111", "done": True})
    assert r.json()["task"]["done_by"] == "Owner" and r.json()["done"] == 1 and r.json()["contacts_saved"] == 1
    # moving the opening day moves the open dated tasks
    later = target + timedelta(days=14)
    r = client.put(f"{C}/openings/{o['id']}", headers=hq["admin"], json={
        "name": "Hague", "stage": "setup", "target": later.isoformat(), "move_dates": True})
    assert r.json()["moved"] == 55 and r.json()["stage"] == "setup"
    r = client.post(f"{C}/openings/{o['id']}/tasks", headers=hq["admin"],
                    json={"section": "9. Suppliers", "title": "Sysco account set up", "hint": "Sysco rep"})
    extra = [t for t in r.json()["tasks"] if t["custom"]][0]
    assert r.json()["total"] == 154
    assert client.delete(f"{C}/openings/{o['id']}/tasks/{t0['id']}", headers=hq["admin"]).status_code == 422
    assert client.delete(f"{C}/openings/{o['id']}/tasks/{extra['id']}", headers=hq["admin"]).json()["total"] == 153
    r = client.put(f"{C}/openings/{o['id']}/contacts", headers=hq["admin"],
                   json={"contacts": [{"what": "Landlord", "company": "Colliers", "phone": "306-555-2222"}]})
    assert r.json()["contacts"][0]["company"] == "Colliers" and r.json()["contacts_saved"] == 2
    ov = client.get(f"{C}/overview?brand_id={hq['brand']}", headers=hq["admin"]).json()
    assert ov["openings"] == 1 and ov["milestones"][0]["opening"] == "Hague"


def test_the_library_keeps_documents_with_renewals(client, hq):
    f = client.post(f"{C}/files?brand_id={hq['brand']}&kind=doc&name=Agreement.pdf", headers=hq["admin"],
                    content=PDF).json()
    soon = (date.today() + timedelta(days=60)).isoformat()
    r = client.post(f"{C}/docs", headers=hq["admin"], json={
        "brand_id": hq["brand"], "title": "Franchise Agreement — Kensington", "category": "agreements",
        "location_id": hq["b"], "renewal": soon, "file_id": f["id"]})
    assert r.status_code == 200 and r.json()["renewal_state"] == "soon"
    assert client.get(f"{C}/overview?brand_id={hq['brand']}", headers=hq["admin"]).json()["renewals"][0]["title"] \
        .startswith("Franchise Agreement")
    _, am = member(client, hq, "amar@example.com", locs=[hq["a"]])
    assert client.get(f"{C}/docs?brand_id={hq['brand']}", headers=am).json() == []  # another location's
    assert client.get(f"{C}/files/{f['id']}", headers=am).status_code == 404
    assert client.post(f"{C}/files?brand_id={hq['brand']}&kind=doc&name=x.pdf", headers=am, content=PDF).status_code == 403
    # a new file keeps the previous one only
    f2 = client.post(f"{C}/files?brand_id={hq['brand']}&kind=doc&name=v2.pdf", headers=hq["admin"], content=PDF).json()
    r = client.put(f"{C}/docs/{r.json()['id']}", headers=hq["admin"], json={
        "title": "Franchise Agreement — Kensington", "category": "agreements", "file_id": f2["id"]})
    assert r.json()["previous_file_id"] == f["id"] and r.json()["location"] == "All locations"
    assert client.get(f"{C}/files/{f['id']}", headers=am).status_code == 200


def test_photos_are_kept_on_inspection_points(client, hq):
    ph = client.post(f"{C}/files?brand_id={hq['brand']}&kind=photo&name=p.png", headers=hq["admin"], content=PNG)
    assert ph.status_code == 200, ph.text
    tpl = client.get(f"{C}/template?brand_id={hq['brand']}", headers=hq["admin"]).json()["template"]
    pid = tpl["sections"][0]["points"][0]["id"]
    a = answers(tpl)
    a[pid] = {"r": "no", "n": "Sign light out", "ph": [ph.json()["id"], "not-a-file"]}
    r = client.post(f"{C}/inspections", headers=hq["admin"], json={
        "brand_id": hq["brand"], "location_id": hq["a"], "day": date.today().isoformat(), "inspector": "K",
        "answers": a, "sc": {"serv": "ok"}, "submit": True})
    assert r.json()["answers"][pid]["ph"] == [ph.json()["id"]]


def test_full_access_on_every_location_reaches_the_phase1_modules(client, hq):
    for loc in (hq["a"], hq["b"]):
        assert turn_on(client, hq["admin"], loc, module="inspection").status_code == 200
        assert turn_on(client, hq["admin"], loc, module="branding_orders").status_code == 200
    _, director = member(client, hq, "dee@example.com", title="Director")
    st = client.get("/api/inspection/status", headers=director).json()
    assert st["is_admin"] and [b["id"] for b in st["brands"]] == [hq["brand"]]
    st = client.get("/api/branding/status", headers=director).json()
    assert st["is_admin"] and [b["id"] for b in st["brands"]] == [hq["brand"]]
    assert client.get(f"/api/branding/corp?brand_id={hq['brand']}", headers=director).status_code == 200
    # Edit on inspections: a Corporate inspector there
    _, insp = member(client, hq, "ivy@example.com", title="Inspector")
    st = client.get("/api/inspection/status", headers=insp).json()
    assert st["is_inspector"] and not st["is_admin"]
    assert client.get(f"/api/branding/corp?brand_id={hq['brand']}", headers=insp).status_code == 403
    # limited to some locations: the Corporate Panel only
    _, am = member(client, hq, "amar@example.com", title="Director", locs=[hq["a"]])
    st = client.get("/api/inspection/status", headers=am).json()
    assert not st["is_admin"] and not st["is_inspector"] and st["brands"] == []
    tm = client.get("/api/task-management", headers=director).json()
    assert {m["key"] for m in tm["modules"]} == {"inspection", "branding_orders"}


def test_the_team_is_kept_by_corporate_editors_only(client, hq):
    m, am = member(client, hq, "amar@example.com")
    r = client.post(f"{C}/team", headers=am, json={"brand_id": hq["brand"], "name": "X", "email": "x@example.com",
                                                    "password": "team-password-1"})
    assert r.status_code == 403
    r = client.put(f"{C}/team/{m['id']}?brand_id={hq['brand']}", headers=hq["admin"],
                   json={"title": "Area manager", "levels": m["levels"], "locs": ["nope"]})
    assert r.status_code == 422
    assert client.put(f"{C}/plan", headers=am, json={"brand_id": hq["brand"], "taken": False}).status_code == 403
