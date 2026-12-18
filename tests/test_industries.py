"""Industries, and the three admin levels: master, industry and brand admins each see and run
only what is theirs."""
from tests.conftest import login
from tests.test_phase1 import person, take, turn_on
from tests.test_portal import LOC, add, brand_id

PW = "team-password-1"


def ind_id(client, auth, name):
    return next(i["id"] for i in client.get("/api/industries", headers=auth).json() if i["name"] == name)


def admin(client, auth, role, email, **where):
    r = client.post("/api/people", headers=auth, json={
        "name": email.split("@")[0].title(), "email": email, "role": role, "password": PW, **where})
    assert r.status_code == 200, r.text
    return login(client, email, PW)


def world(client, auth):
    """Two restaurant brands and a realtor brand, a location each."""
    a = add(client, auth)                                           # Between the Buns
    b = add(client, auth, brand_id=brand_id(client, auth, "Pho Lo"))
    homes = ind_id(client, auth, "Realtors")
    r = client.post("/api/brands", headers=auth, json={"name": "Keys Realty", "industry_id": homes})
    assert r.status_code == 200 and r.json()["industry_name"] == "Realtors"
    c = add(client, auth, brand_id=r.json()["id"], name="Downtown Office")
    return a, b, c


def test_industries_and_names(client, auth):
    rows = client.get("/api/industries", headers=auth).json()
    names = [i["name"] for i in rows]
    from app.routers.industries import DEFAULT_INDUSTRIES
    assert len(DEFAULT_INDUSTRIES) == 52 and sorted(names) == sorted(DEFAULT_INDUSTRIES)
    assert {"Restaurants", "Hotels", "Gas Stations", "Pharmacy", "Printing & Packaging Companies"} <= set(names)
    assert client.get("/api/health").json()["platform"] == "Digital System"
    me = client.get("/api/auth/me", headers=auth).json()
    assert me["is_master"] and me["role_name"] == "Master admin"
    # a brand made without choosing goes in Restaurants
    a = add(client, auth)
    b = client.get(f"/api/brands/{a['brand_id']}", headers=auth).json()
    assert b["industry_name"] == "Restaurants"
    r = client.post("/api/industries", headers=auth, json={"name": "Florists"})
    assert r.status_code == 200
    assert client.post("/api/industries", headers=auth, json={"name": "florists"}).status_code == 409
    rest = ind_id(client, auth, "Restaurants")
    assert client.get(f"/api/brands?industry_id={rest}", headers=auth).json()[0]["id"] == a["brand_id"]
    i = client.get("/api/industries", headers=auth).json()
    assert next(x for x in i if x["name"] == "Restaurants")["brands"] == 1


def test_industry_admin(client, auth):
    a, b, c = world(client, auth)
    rest, homes = ind_id(client, auth, "Restaurants"), ind_id(client, auth, "Realtors")
    ia = admin(client, auth, "industry_admin", "ina@example.com", industry_id=rest)
    me = client.get("/api/auth/me", headers=ia).json()
    assert me["is_admin"] and not me["is_master"] and me["industry"]["name"] == "Restaurants"
    # only their industry and its brands
    assert [i["name"] for i in client.get("/api/industries", headers=ia).json()] == ["Restaurants"]
    assert {x["name"] for x in client.get("/api/brands", headers=ia).json()} == {"Between the Buns", "Pho Lo"}
    assert client.get(f"/api/brands/{c['brand_id']}", headers=ia).status_code == 404
    assert {x["id"] for x in client.get("/api/locations", headers=ia).json()} == {a["id"], b["id"]}
    assert client.get(f"/api/locations/{c['id']}", headers=ia).status_code == 404
    assert client.post("/api/locations", headers=ia, json={**LOC, "brand_id": c["brand_id"]}).status_code == 404
    # new brands go in their own industry, never another
    r = client.post("/api/brands", headers=ia, json={"name": "Taco Town"})
    assert r.status_code == 200 and r.json()["industry_id"] == rest
    assert client.post("/api/brands", headers=ia, json={"name": "X", "industry_id": homes}).status_code == 403
    assert client.post("/api/industries", headers=ia, json={"name": "Spas"}).status_code == 403
    # people: a brand admin for one of their brands, not a master or another industry's admin
    admin(client, ia, "brand_admin", "bta@example.com", brand_id=a["brand_id"])
    bad = {"name": "X", "email": "x@example.com", "password": PW}
    assert client.post("/api/people", headers=ia, json={**bad, "role": "admin"}).status_code == 403
    r = client.post("/api/people", headers=ia, json={**bad, "role": "industry_admin", "industry_id": homes})
    assert r.status_code == 200 and r.json()["industry_id"] == rest  # always their own industry
    r = client.post("/api/people", headers=ia, json={**bad, "email": "y@example.com", "role": "owner",
                                                     "brand_id": c["brand_id"], "location_ids": [c["id"]]})
    assert r.status_code == 404
    seen = {p["email"] for p in client.get("/api/people", headers=ia).json()}
    assert "owner@example.com" not in seen and {"ina@example.com", "bta@example.com", "x@example.com"} <= seen
    # modules: their brands' locations only
    assert turn_on(client, ia, a["id"], module="cleaning").status_code == 200
    assert turn_on(client, ia, c["id"], module="cleaning").status_code == 404
    tm = client.get("/api/task-management", headers=ia).json()
    assert {x["name"] for x in tm["brands"]} == {"Between the Buns", "Pho Lo", "Taco Town"}
    assert client.get("/api/storage", headers=ia).status_code == 403
    # their activity: their brands only
    log = client.get("/api/audit", headers=ia).json()
    assert log and not any("Keys Realty" in x["summary"] or "Downtown" in x["summary"] for x in log)
    assert any("Downtown" in x["summary"] for x in client.get("/api/audit", headers=auth).json())


def test_brand_admin(client, auth):
    a, b, c = world(client, auth)
    ba = admin(client, auth, "brand_admin", "ba@example.com", brand_id=a["brand_id"])
    me = client.get("/api/auth/me", headers=ba).json()
    assert me["brand"]["name"] == "Between the Buns" and me["role_name"] == "Brand admin"
    assert [x["name"] for x in client.get("/api/brands", headers=ba).json()] == ["Between the Buns"]
    assert client.get(f"/api/brands/{b['brand_id']}", headers=ba).status_code == 404
    assert client.post("/api/brands", headers=ba, json={"name": "Mine"}).status_code == 403
    assert client.post(f"/api/brands/{a['brand_id']}/archive", headers=ba).status_code == 403
    r = client.put(f"/api/brands/{a['brand_id']}", headers=ba, json={"name": "Between the Buns", "colour": "#112233"})
    assert r.status_code == 200
    r = client.put(f"/api/brands/{a['brand_id']}", headers=ba, json={"name": "Between the Buns",
                                                                      "full_package": True})
    assert r.status_code == 403
    # their locations and people
    r = client.post("/api/locations", headers=ba, json={**LOC, "name": "Beltline", "brand_id": a["brand_id"]})
    assert r.status_code == 200
    staff = {"name": "Sam", "email": "sam@example.com", "role": "staff", "password": PW,
             "brand_id": a["brand_id"], "location_ids": [a["id"]]}
    assert client.post("/api/people", headers=ba, json=staff).status_code == 200
    r = client.post("/api/people", headers=ba, json={**staff, "email": "z@example.com", "role": "brand_admin",
                                                     "brand_id": b["brand_id"]})
    assert r.status_code == 404
    assert client.post("/api/people", headers=ba, json={**staff, "email": "q@example.com",
                                                        "role": "industry_admin"}).status_code == 403
    assert {p["email"] for p in client.get("/api/people", headers=ba).json()} == {"ba@example.com", "sam@example.com"}
    master = client.get("/api/people", headers=auth).json()
    owner_id = next(p["id"] for p in master if p["email"] == "owner@example.com")
    assert client.patch(f"/api/people/{owner_id}", headers=ba, json={"name": "X"}).status_code == 404
    me_id = client.get("/api/auth/me", headers=ba).json()["id"]
    assert client.patch(f"/api/people/{me_id}", headers=ba, json={"role": "staff"}).status_code == 422
    # Corporate in the modules, for their brand only
    turn_on(client, auth, a["id"], module="cleaning")
    turn_on(client, auth, b["id"], module="cleaning")
    st = client.get("/api/cleaning/status", headers=ba).json()
    assert st["corporate"] and [x["id"] for x in st["locations"]] == [a["id"]]
    assert [x["id"] for x in st["brands"]] == [a["brand_id"]]
    t = {"name": "Hood filters", "repeat": "daily", "due_time": "22:00"}
    assert client.post(f"/api/cleaning/templates?brand_id={a['brand_id']}", headers=ba, json=t).status_code == 200
    assert client.post(f"/api/cleaning/templates?brand_id={b['brand_id']}", headers=ba, json=t).status_code == 404
    assert client.get(f"/api/cleaning/home?location_id={b['id']}", headers=ba).status_code == 404
    # the master admin sees both
    assert len(client.get("/api/cleaning/status", headers=auth).json()["locations"]) == 2


def test_archived_industry_stops_sign_in(client, auth):
    a, b, c = world(client, auth)
    homes = ind_id(client, auth, "Realtors")
    ia = admin(client, auth, "industry_admin", "ra@example.com", industry_id=homes)
    agent = person(client, auth, "manager", "agent@example.com", [c["id"]], brand="Keys Realty")
    assert client.get("/api/auth/me", headers=agent).status_code == 200
    assert client.post(f"/api/industries/{homes}/archive", headers=ia).status_code == 403
    assert client.post(f"/api/industries/{homes}/archive", headers=auth).status_code == 200
    assert client.get("/api/auth/me", headers=ia).status_code == 401
    assert client.get("/api/auth/me", headers=agent).status_code == 401
    r = client.post("/api/auth/login", json={"email": "agent@example.com", "password": PW})
    assert r.status_code == 401
    # nothing is deleted: restore, and they can sign in again
    client.post(f"/api/industries/{homes}/restore", headers=auth)
    assert client.post("/api/auth/login", json={"email": "agent@example.com", "password": PW}).status_code == 200


def test_task_management_stays_with_restaurants(client, auth):
    a, b, c = world(client, auth)
    rest, homes = ind_id(client, auth, "Restaurants"), ind_id(client, auth, "Realtors")
    rows = {i["name"]: i for i in client.get("/api/industries", headers=auth).json()}
    assert rows["Restaurants"]["task_management"] and not rows["Realtors"]["task_management"]
    # the modules cannot be turned on for a brand outside Restaurants
    r = turn_on(client, auth, c["id"], module="cleaning")
    assert r.status_code == 409 and "Restaurants" in r.json()["detail"]
    assert turn_on(client, auth, a["id"], module="cleaning").status_code == 200
    # Task Management lists only Restaurants brands
    tm = client.get(f"/api/task-management?brand_id={c['brand_id']}", headers=auth).json()
    assert tm["industry"] == "Restaurants"
    assert {x["name"] for x in tm["brands"]} == {"Between the Buns", "Pho Lo"}
    assert tm["brand_id"] != c["brand_id"]
    # a realtor industry admin has no Task Management brands
    ia = admin(client, auth, "industry_admin", "inr@example.com", industry_id=homes)
    assert client.get("/api/task-management", headers=ia).json()["brands"] == []
    # a brand that has used Task Management cannot leave Restaurants, so its data stays there
    r = client.put(f"/api/brands/{a['brand_id']}", headers=auth,
                   json={"name": "Between the Buns", "industry_id": homes})
    assert r.status_code == 409
    assert client.get(f"/api/brands/{a['brand_id']}", headers=auth).json()["industry_id"] == rest
    # one that never used it can move
    r = client.put(f"/api/brands/{b['brand_id']}", headers=auth, json={"name": "Pho Lo", "industry_id": homes})
    assert r.status_code == 200 and r.json()["industry_name"] == "Realtors"


def test_new_industries_are_added_once_to_an_existing_system(client, auth):
    """A system made with the first 5 industries gets the new ones on its next start; one the
    master admin renamed or archived afterwards is not added back."""
    from sqlalchemy import delete, select
    from app.db import SessionLocal
    from app.models import Industry, Setting
    from app.routers.industries import DEFAULT_INDUSTRIES, ensure_industries
    with SessionLocal() as db:
        db.execute(delete(Industry).where(Industry.name.not_in(DEFAULT_INDUSTRIES[:5])))
        db.execute(delete(Setting).where(Setting.key == "industry_list"))
        db.commit()
        ensure_industries(db)
        assert len(list(db.scalars(select(Industry)))) == 52
        hotels = db.scalar(select(Industry).where(Industry.name == "Hotels"))
        hotels.name = "Hotels and Resorts"
        db.scalar(select(Industry).where(Industry.name == "Casinos")).archived = True
        db.commit()
        ensure_industries(db)
        names = set(db.scalars(select(Industry.name)))
        assert "Hotels" not in names and "Hotels and Resorts" in names and len(names) == 52
    rows = client.get("/api/industries", headers=auth).json()
    assert "Casinos" not in {i["name"] for i in rows} and len(rows) == 51


def test_task_management_is_chosen_per_brand_or_location_in_restaurants_only(client, auth):
    a, b, c = world(client, auth)
    a2 = add(client, auth, name="Red Deer South", city="Red Deer")  # a second Between the Buns location
    brands = {x["name"]: x for x in client.get("/api/brands", headers=auth).json()}
    assert brands["Between the Buns"]["task_management"] is True
    assert brands["Keys Realty"]["task_management"] is False
    rest = next(i for i in client.get("/api/industries", headers=auth).json() if i["name"] == "Restaurants")
    assert rest["task_management"] is True
    sw = "/api/task-management/switches"
    # Nothing is on before the brand has taken it
    r = client.put(sw, headers=auth, json={"modules": ["checklist"], "location_ids": [a["id"]], "enabled": True})
    assert r.status_code == 409 and "has not taken" in r.json()["detail"]
    take(client, auth, a["brand_id"], ["checklist", "cash_out", "order_sheet"])
    # A new location starts with every module off
    tm = client.get(f"/api/task-management?brand_id={a['brand_id']}", headers=auth).json()
    assert all(a2["id"] not in m["location_ids"] for m in tm["modules"])
    # The whole brand: one module at every location
    r = client.put(sw, headers=auth, json={"modules": ["checklist"], "location_ids": [a["id"], a2["id"]],
                                           "enabled": True})
    assert r.status_code == 200 and r.json()["changed"] == 2
    # One location: several modules
    r = client.put(sw, headers=auth, json={"modules": ["cash_out", "order_sheet", "checklist"],
                                           "location_ids": [a2["id"]], "enabled": True})
    assert r.json()["changed"] == 2
    tm = client.get(f"/api/task-management?brand_id={a['brand_id']}", headers=auth).json()
    on = {m["key"]: set(m["location_ids"]) for m in tm["modules"]}
    assert on["checklist"] == {a["id"], a2["id"]} and on["cash_out"] == {a2["id"]} == on["order_sheet"]
    r = client.put(sw, headers=auth, json={"modules": ["checklist"], "location_ids": [a["id"], a2["id"]],
                                           "enabled": False})
    assert r.json()["changed"] == 2
    # Not outside Restaurants; nothing is half-saved
    r = client.put(sw, headers=auth, json={"modules": ["checklist"], "location_ids": [a["id"], c["id"]],
                                           "enabled": True})
    assert r.status_code == 409
    tm = client.get(f"/api/task-management?brand_id={a['brand_id']}", headers=auth).json()
    assert a["id"] not in next(m for m in tm["modules"] if m["key"] == "checklist")["location_ids"]
    assert client.put(sw, headers=auth, json={"modules": ["nope"], "location_ids": [a["id"]],
                                              "enabled": True}).status_code == 404
    # Only admins; staff only see their own modules
    staff = person(client, auth, "staff", "sam@example.com", [a2["id"]])
    assert client.put(sw, headers=staff, json={"modules": ["cash_out"], "location_ids": [a2["id"]],
                                               "enabled": False}).status_code == 403
    mine = client.get("/api/task-management", headers=staff).json()
    assert {m["key"] for m in mine["modules"]} <= {"cash_out", "order_sheet"} and not mine["can_set_up"]


def test_main_admin_chooses_what_each_brand_has_taken(client, auth):
    a, b, c = world(client, auth)
    a2 = add(client, auth, name="Red Deer South", city="Red Deer")
    plan = "/api/task-management/plan"
    tm = lambda phase=1: client.get(f"/api/task-management?brand_id={a['brand_id']}&phase={phase}", headers=auth).json()
    assert tm()["plan"] == "none" and tm()["can_plan"] and tm(2)["plan"] == "none"
    # Some modules of Phase 1, turned on at every location at once
    r = client.put(plan, headers=auth, json={"brand_id": a["brand_id"], "modules": ["checklist", "cleaning"],
                                             "taken": True, "everywhere": True})
    assert r.status_code == 200 and r.json()["changed"] == 2
    t = tm()
    assert t["plan"] == "some"
    mods = {m["key"]: m for m in t["modules"]}
    assert mods["checklist"]["taken"] and not mods["cash_out"]["taken"]
    assert set(mods["checklist"]["location_ids"]) == {a["id"], a2["id"]}
    # The whole of Phase 2
    client.put(plan, headers=auth, json={"brand_id": a["brand_id"], "modules": ["inventory"], "taken": True})
    assert tm(2)["plan"] == "whole" and tm(2)["modules"][0]["location_ids"] == []
    # Taking a module away turns it off at the locations too
    client.put(plan, headers=auth, json={"brand_id": a["brand_id"], "modules": ["cleaning"], "taken": False})
    mods = {m["key"]: m for m in tm()["modules"]}
    assert not mods["cleaning"]["taken"] and mods["cleaning"]["location_ids"] == []
    staff = person(client, auth, "staff", "sam@example.com", [a2["id"]])
    assert {m["key"] for m in client.get("/api/task-management", headers=staff).json()["modules"]} == {"checklist"}
    # Taking it back does not turn it on again by itself
    take(client, auth, a["brand_id"], ["cleaning"])
    assert {m["key"]: m for m in tm()["modules"]}["cleaning"]["location_ids"] == []
    # Only the main admin; Restaurants brands only; ready modules only
    ia = client.post("/api/people", headers=auth, json={
        "name": "Ina", "email": "ina@example.com", "role": "industry_admin", "password": "team-password-1",
        "industry_id": next(i["id"] for i in client.get("/api/industries", headers=auth).json()
                            if i["name"] == "Restaurants")})
    if ia.status_code == 200:
        h = login(client, "ina@example.com", "team-password-1")
        assert client.put(plan, headers=h, json={"brand_id": a["brand_id"], "modules": ["cash_out"],
                                                 "taken": True}).status_code == 403
    assert client.put(plan, headers=staff, json={"brand_id": a["brand_id"], "modules": ["cash_out"],
                                                 "taken": True}).status_code == 403
    assert client.put(plan, headers=auth, json={"brand_id": c["brand_id"], "modules": ["cash_out"],
                                                "taken": True}).status_code == 409


def test_brands_that_used_modules_before_plans_keep_them(client, auth):
    from app.db import SessionLocal
    from app.models import BrandModule, LocationModule
    from app.upgrade import backfill_brand_plans
    a, _, _ = world(client, auth)
    with SessionLocal() as db:
        db.add(LocationModule(location_id=a["id"], module="checklist", enabled=True))
        db.commit()
        assert backfill_brand_plans(db) == 1 and backfill_brand_plans(db) == 0
        assert db.query(BrandModule).filter_by(brand_id=a["brand_id"], module="checklist").one().taken
