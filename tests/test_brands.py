"""Brands: their locations and people are kept apart, logos, roles, and the upgrade."""
import base64

from tests.conftest import login
from tests.test_phase1 import TODAY, cash_out, person, turn_on
from tests.test_portal import LOC, add, brand_id

PNG = "data:image/png;base64," + base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS"
    b"\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND"
    b"\xaeB`\x82").decode()


def test_add_brands(client, auth):
    r = client.post("/api/brands", headers=auth, json={"name": " Between  the Buns ", "colour": "#E8A317"})
    assert r.status_code == 200 and r.json()["name"] == "Between the Buns" and r.json()["colour"] == "#e8a317"
    assert client.post("/api/brands", headers=auth, json={"name": "between the buns"}).status_code == 409
    assert client.post("/api/brands", headers=auth, json={"name": "X", "colour": "red"}).status_code == 422
    assert client.post("/api/brands", headers=auth, json={"name": " "}).status_code == 422
    client.post("/api/brands", headers=auth, json={"name": "Pho Lo"})
    rows = client.get("/api/brands", headers=auth).json()
    assert [b["name"] for b in rows] == ["Between the Buns", "Pho Lo"]
    assert rows[0]["locations"] == 0 and rows[0]["logo_url"] is None


def test_same_location_name_in_two_brands(client, auth):
    a = add(client, auth)
    b = add(client, auth, brand_id=brand_id(client, auth, "Pho Lo"))
    assert a["brand_id"] != b["brand_id"]
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": a["brand_id"]})
    assert r.status_code == 409
    # a location stays in its brand
    r = client.put(f"/api/locations/{a['id']}", headers=auth, json={**LOC, "brand_id": b["brand_id"]})
    assert r.status_code == 422
    rows = client.get(f"/api/locations?brand_id={b['brand_id']}", headers=auth).json()
    assert [(r["id"], r["brand_name"]) for r in rows] == [(b["id"], "Pho Lo")]
    assert client.post("/api/locations", headers=auth, json={**LOC, "brand_id": "nope"}).status_code == 404


def test_logo(client, auth):
    bid = brand_id(client, auth)
    r = client.put(f"/api/brands/{bid}/logo", headers=auth, json={"data_url": PNG})
    assert r.status_code == 200 and r.json()["logo_url"].startswith(f"/api/brands/{bid}/logo?v=")
    pic = client.get(r.json()["logo_url"])  # no sign-in needed, so <img> can show it
    assert pic.status_code == 200 and pic.content.startswith(b"\x89PNG")
    assert pic.headers["x-content-type-options"] == "nosniff"
    svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload='alert(1)'/>").decode()
    assert client.put(f"/api/brands/{bid}/logo", headers=auth, json={"data_url": svg}).status_code == 422
    assert client.delete(f"/api/brands/{bid}/logo", headers=auth).json()["logo_url"] is None
    assert client.get(f"/api/brands/{bid}/logo").status_code == 404


def test_brand_people_see_their_brand(client, auth):
    loc = add(client, auth)
    bid = loc["brand_id"]
    client.put(f"/api/brands/{bid}/logo", headers=auth, json={"data_url": PNG})
    sam = person(client, auth, "staff", "sam@example.com", [loc["id"]])
    me = client.get("/api/auth/me", headers=sam).json()
    assert me["brand"]["name"] == "Between the Buns" and me["brand"]["logo_url"]
    assert me["platform"] == "OneNetSolution" and me["role_name"] == "Staff"
    admin = client.get("/api/auth/me", headers=auth).json()
    assert admin["brand"] is None and admin["is_admin"] is True


def test_brands_are_kept_apart(client, auth):
    a = add(client, auth)
    b = add(client, auth, name="Downtown", brand_id=brand_id(client, auth, "Pho Lo"))
    turn_on(client, auth, a["id"])
    turn_on(client, auth, b["id"])
    # cannot give a Between the Buns person a Pho Lo location
    r = client.post("/api/people", headers=auth, json={
        "name": "X", "email": "x@example.com", "role": "staff", "password": "team-password-1",
        "brand_id": a["brand_id"], "location_ids": [b["id"]]})
    assert r.status_code == 422 and "Between the Buns" in r.json()["detail"]
    sam = person(client, auth, "manager", "sam@example.com", [a["id"]])
    me = client.get("/api/auth/me", headers=sam).json()
    assert [l["name"] for l in me["locations"]] == ["Kensington"]
    assert client.get(f"/api/cash-out/cash_out?location_id={b['id']}", headers=sam).status_code == 404
    assert client.post("/api/cash-out/cash_out", headers=sam, json=cash_out(b["id"])).status_code == 404
    # admins see one brand at a time in Task Management
    tm = client.get(f"/api/task-management?brand_id={b['brand_id']}", headers=auth).json()
    assert [l["name"] for l in tm["locations"]] == ["Downtown"]
    assert [x["name"] for x in tm["brands"]] == ["Between the Buns", "Pho Lo"]
    assert tm["modules"][4]["location_ids"] == [b["id"]]
    # and every location of every brand in Cash Out
    names = [(l["brand_name"], l["name"]) for l in
             client.get("/api/cash-out/locations", headers=auth).json()["locations"]]
    assert names == [("Between the Buns", "Kensington"), ("Pho Lo", "Downtown")]
    csv = client.get(f"/api/locations/export.csv?brand_id={b['brand_id']}", headers=auth)
    assert "Pho Lo,Downtown" in csv.text and "Between the Buns" not in csv.text
    assert 'filename="pho-lo-locations.csv"' in csv.headers["content-disposition"]


def test_archived_brand_cannot_sign_in(client, auth):
    loc = add(client, auth)
    sam = person(client, auth, "staff", "sam@example.com", [loc["id"]])
    client.post(f"/api/brands/{loc['brand_id']}/archive", headers=auth)
    assert client.get("/api/auth/me", headers=sam).status_code == 401
    r = client.post("/api/auth/login", json={"email": "sam@example.com", "password": "team-password-1"})
    assert r.status_code == 401
    assert client.get("/api/task-management", headers=auth).json()["brands"] == []
    r = client.post("/api/locations", headers=auth, json={**LOC, "name": "New", "brand_id": loc["brand_id"]})
    assert r.status_code == 409
    client.post(f"/api/brands/{loc['brand_id']}/restore", headers=auth)
    login(client, "sam@example.com", "team-password-1")


def test_roles(client, auth):
    loc = add(client, auth)
    turn_on(client, auth, loc["id"])
    staff = person(client, auth, "staff", "sam@example.com", [loc["id"]])
    sup = person(client, auth, "supervisor", "sue@example.com", [loc["id"]])
    owner = person(client, auth, "owner", "olu@example.com", [loc["id"]])
    me = client.get("/api/auth/me", headers=owner).json()
    assert me["role"] == "owner" and me["can_manage"] is True
    assert client.get("/api/auth/me", headers=sup).json()["can_manage"] is False
    co = client.post("/api/cash-out/cash_out", headers=staff, json=cash_out(loc["id"])).json()
    client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=staff)
    review = f"/api/cash-out/cash_out/{co['id']}/review"
    assert client.post(review, headers=sup, json={"decision": "approve"}).status_code == 403
    assert client.post(review, headers=owner, json={"decision": "approve"}).status_code == 200
    for h in (owner, sup):
        assert client.get("/api/people", headers=h).status_code == 403
        assert client.put(f"/api/task-management/cash_out/{loc['id']}", headers=h,
                          json={"enabled": False}).status_code == 403
    r = client.post("/api/people", headers=auth, json={
        "name": "X", "email": "x@example.com", "role": "boss", "password": "team-password-1",
        "brand_id": loc["brand_id"], "location_ids": [loc["id"]]})
    assert r.status_code == 422
    # A Corporate team member belongs to the brand as a whole (access set in the Corporate Panel)
    r = client.post("/api/people", headers=auth, json={
        "name": "X", "email": "x@example.com", "role": "corporate", "password": "team-password-1",
        "brand_id": loc["brand_id"], "location_ids": [loc["id"]]})
    assert r.status_code == 200 and r.json()["role"] == "corporate"


def test_upgrade_puts_old_data_in_between_the_buns(client, auth):
    """Before brands, locations and team members had no brand."""
    from sqlalchemy import update

    from app.db import SessionLocal
    from app.models import Brand, Location, User
    from app.upgrade import upgrade_data
    loc = add(client, auth)
    person(client, auth, "staff", "sam@example.com", [loc["id"]])
    with SessionLocal() as db:
        db.execute(update(Location).values(brand_id=None))
        db.execute(update(User).values(brand_id=None))
        db.query(Brand).delete()
        db.commit()
        bid = upgrade_data(db)
        assert bid and upgrade_data(db) is None  # only once
        assert db.get(Brand, bid).name == "Between the Buns"
        assert db.get(Location, loc["id"]).brand_id == bid
        users = {u.email: u.brand_id for u in db.query(User)}
    assert users == {"owner@example.com": None, "sam@example.com": bid}
    sam = login(client, "sam@example.com", "team-password-1")
    assert client.get("/api/auth/me", headers=sam).json()["brand"]["name"] == "Between the Buns"
