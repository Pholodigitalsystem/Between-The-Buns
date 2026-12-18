"""Task Management set-up, roles, and the Cash Out module."""
from datetime import date, timedelta

import pytest

from app import cash
from tests.conftest import login
from tests.test_portal import LOC, add, brand_id

TODAY = date.today().isoformat()


def person(client, auth, role, email, loc_ids, brand="Between the Buns"):
    r = client.post("/api/people", headers=auth, json={
        "name": email.split("@")[0].title(), "email": email, "role": role,
        "brand_id": brand_id(client, auth, brand), "password": "team-password-1",
        "location_ids": loc_ids})
    assert r.status_code == 200, r.text
    return login(client, email, "team-password-1")


def take(client, auth, brand_id, modules, taken=True):
    """The main admin adds modules to a brand's plan."""
    r = client.put("/api/task-management/plan", headers=auth,
                   json={"brand_id": brand_id, "modules": modules, "taken": taken})
    assert r.status_code == 200, r.text
    return r


def turn_on(client, auth, loc_id, on=True, module="cash_out"):
    if on:
        loc = client.get(f"/api/locations/{loc_id}", headers=auth)
        if loc.status_code == 200:
            client.put("/api/task-management/plan", headers=login(client),   # the main admin's plan
                       json={"brand_id": loc.json()["brand_id"], "modules": [module], "taken": True})
    return client.put(f"/api/task-management/{module}/{loc_id}", headers=auth,
                      json={"enabled": on})


@pytest.fixture()
def shop(client, auth):
    """Two locations; Cash Out on at the first. A manager and two staff at the first."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    assert turn_on(client, auth, a["id"]).status_code == 200
    return {"a": a["id"], "b": b["id"], "admin": auth,
            "mgr": person(client, auth, "manager", "mgr@example.com", [a["id"]]),
            "staff": person(client, auth, "staff", "sam@example.com", [a["id"]]),
            "staff2": person(client, auth, "staff", "kim@example.com", [a["id"]]),
            "other": person(client, auth, "staff", "pat@example.com", [b["id"]])}


# A 1x1 picture.
PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def cash_out(loc_id, **kw):
    body = {"location_id": loc_id, "date": TODAY, "type": "end_of_day", "till": "Till 1",
            "opening_float": 200, "cash_sales": 500,
            "counts": {"d100": 3, "d50": 4, "d20": 6, "d10": 0, "d5": 0, "d2": 0, "d1": 0,
                       "d025": 0, "d010": 0, "d005": 0},  # $620 counted = 200 + 500 - 60 - 20
            "drivers": [{"name": "Ali", "fees": 60, "tips": 20}]}
    body.update(kw)
    return body


# ----- Task Management -----

def test_phase_lists_all_14_modules_built_ones_ready(client, auth):
    r = client.get("/api/task-management", headers=auth).json()
    assert r["phase"]["name"] == "Task Management" and r["can_set_up"] is True
    assert len(r["modules"]) == 14
    assert [m["key"] for m in r["modules"] if m["ready"]] == ["checklist", "cleaning", "prep_count", "temperature_log", "cash_out", "order_sheet", "inspection",
                                                              "compliance", "emergency_contacts",
                                                              "login_vault", "manuals",
                                                              "branding_orders", "marketing",
                                                              "shift_log"]
    assert r["modules"][0]["name"] == "Checklist" and r["modules"][0]["number"] == 1
    assert r["modules"][10]["name"] == "Manuals Library" and r["modules"][10]["number"] == 11
    assert r["modules"][8]["name"] == "Emergency Contact List" and r["modules"][8]["number"] == 9
    assert r["modules"][9]["name"] == "Login Vault" and r["modules"][9]["number"] == 10
    assert r["modules"][7]["name"] == "Compliance Folder" and r["modules"][7]["number"] == 8
    assert r["modules"][4]["name"] == "Cash Out" and r["modules"][4]["number"] == 5
    assert r["modules"][13]["name"] == "Shift Log and Team Chat"


def test_all_14_modules_are_ready_and_unknown_ones_are_refused(client, auth):
    loc = add(client, auth)
    mods = client.get("/api/task-management", headers=auth).json()["modules"]
    assert all(m["ready"] for m in mods)
    assert turn_on(client, auth, loc["id"], module="order_sheet").status_code == 200
    assert turn_on(client, auth, loc["id"], module="nope").status_code == 404
    assert turn_on(client, auth, "nope").status_code == 404


def test_turn_cash_out_on_and_off_is_logged(client, auth):
    loc = add(client, auth)
    assert turn_on(client, auth, loc["id"]).json()["enabled"] is True
    mods = client.get("/api/task-management", headers=auth).json()["modules"]
    assert mods[4]["location_ids"] == [loc["id"]]
    assert turn_on(client, auth, loc["id"], False).json()["enabled"] is False
    log = [e["summary"] for e in client.get("/api/audit", headers=auth).json()]
    assert "Cash Out turned on at Kensington" in log and "Cash Out turned off at Kensington" in log


def test_only_admins_set_up_modules_and_see_admin_pages(client, shop):
    for who in ("mgr", "staff"):
        h = shop[who]
        assert turn_on(client, h, shop["a"]).status_code == 403
        assert client.get("/api/locations", headers=h).status_code == 403
        assert client.get("/api/people", headers=h).status_code == 403
        assert client.get("/api/audit", headers=h).status_code == 403
        assert client.post("/api/locations", headers=h, json=LOC).status_code == 403
        assert client.get("/api/brands", headers=h).status_code == 403


def test_team_sees_only_their_locations_and_modules(client, shop):
    me = client.get("/api/auth/me", headers=shop["staff"]).json()
    assert me["role"] == "staff" and me["is_admin"] is False
    assert [l["id"] for l in me["locations"]] == [shop["a"]]
    assert me["locations"][0]["modules"] == ["cash_out"]
    tm = client.get("/api/task-management", headers=shop["staff"]).json()
    assert tm["can_set_up"] is False and [m["key"] for m in tm["modules"]] == ["cash_out"]
    # Pat works at Red Deer, where Cash Out is off
    tm = client.get("/api/task-management", headers=shop["other"]).json()
    assert tm["modules"] == []
    r = client.get(f"/api/cash-out/cash_out?location_id={shop['b']}", headers=shop["other"])
    assert r.status_code == 403 and "not turned on" in r.json()["detail"]
    # and cannot see Kensington at all
    r = client.get(f"/api/cash-out/cash_out?location_id={shop['a']}", headers=shop["other"])
    assert r.status_code == 404


def test_people_rules(client, auth):
    loc = add(client, auth)
    btb = brand_id(client, auth)
    r = client.post("/api/people", headers=auth, json={
        "name": "No Brand", "email": "n@example.com", "role": "staff", "password": "team-password-1",
        "location_ids": [loc["id"]]})
    assert r.status_code == 422 and "brand" in r.json()["detail"]
    r = client.post("/api/people", headers=auth, json={
        "name": "No Loc", "email": "n@example.com", "role": "staff", "brand_id": btb,
        "password": "team-password-1"})
    assert r.status_code == 422 and "at least one location" in r.json()["detail"]
    r = client.post("/api/people", headers=auth, json={
        "name": "X", "email": "x@example.com", "role": "boss", "password": "team-password-1",
        "location_ids": [loc["id"]]})
    assert r.status_code == 422
    me = client.get("/api/auth/me", headers=auth).json()
    r = client.patch(f"/api/people/{me['id']}", headers=auth, json={"role": "staff",
                                                                    "location_ids": [loc["id"]]})
    assert r.status_code == 422 and "own admin role" in r.json()["detail"]
    r = client.post("/api/people", headers=auth, json={
        "name": "Mo", "email": "mo@example.com", "role": "staff", "password": "team-password-1",
        "brand_id": btb, "location_ids": [loc["id"]]})
    mo = r.json()
    r = client.patch(f"/api/people/{mo['id']}", headers=auth, json={"role": "manager"})
    assert r.json()["role"] == "manager" and r.json()["location_ids"] == [loc["id"]]
    r = client.patch(f"/api/people/{mo['id']}", headers=auth, json={"role": "admin"})
    assert r.json()["location_ids"] == [] and r.json()["brand_id"] is None


def test_old_accounts_without_a_role_are_admins(client, auth):
    from app.db import SessionLocal, init_db
    from app.models import User
    with SessionLocal() as db:
        for u in db.query(User):
            u.role = None
        db.commit()
    init_db()
    assert client.get("/api/auth/me", headers=auth).json()["role"] == "admin"


# ----- Cash Out sums -----

def test_cash_sums():
    d = cash.compute(cash_out("x"), cash_purchases=15.5)
    assert d["counted_cash"] == 620
    assert d["driver_fees"] == 60 and d["driver_tips"] == 20
    assert d["cash_to_safe"] == 500 - 60 - 20 - 15.5
    assert d["expected_cash"] == 200 + 404.5
    assert d["over_short"] == 15.5 and d["colour"] == "red"
    assert cash.colour(0) == "green" and cash.colour(2) == "yellow" and cash.colour(-2.01) == "red"
    coins = cash.compute({"counts": {"d025": 3, "d010": 3, "d005": 1}}, 0)
    assert coins["counted_cash"] == 1.10  # no rounding drift


# ----- Cash Out flow -----

def test_cash_out_draft_submit_approve(client, shop):
    s, m = shop["staff"], shop["mgr"]
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"]))
    assert r.status_code == 200, r.text
    co = r.json()
    assert co["status"] == "draft" and co["over_short"] == 0 and co["colour"] == "green"
    assert co["created_by_name"] == "Sam"
    # staff cannot approve
    rv = client.post(f"/api/cash-out/cash_out/{co['id']}/review", headers=s,
                     json={"decision": "approve"})
    assert rv.status_code == 403
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s).status_code == 200
    # locked after submit
    r = client.put(f"/api/cash-out/cash_out/{co['id']}", headers=s, json=cash_out(shop["a"], till="X"))
    assert r.status_code == 423
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/review", headers=m, json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert r.json()["reviewed_by"] == "Mgr"


def test_red_variance_needs_a_comment(client, shop):
    s = shop["staff"]
    co = client.post("/api/cash-out/cash_out", headers=s,
                     json=cash_out(shop["a"], cash_sales=510)).json()
    assert co["over_short"] == -10 and co["colour"] == "red"
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s)
    assert r.status_code == 422 and "comment" in r.json()["detail"]
    body = cash_out(shop["a"], cash_sales=510, over_short_comment="Gave wrong change")
    assert client.put(f"/api/cash-out/cash_out/{co['id']}", headers=s, json=body).status_code == 200
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s).status_code == 200


def test_send_back_then_fix_and_resubmit(client, shop):
    s, m = shop["staff"], shop["mgr"]
    co = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"])).json()
    client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s)
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/review", headers=m,
                    json={"decision": "send_back"})
    assert r.status_code == 422  # needs a note
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/review", headers=m,
                    json={"decision": "send_back", "note": "Recount the coins"})
    assert r.json()["status"] == "sent_back" and r.json()["review_note"] == "Recount the coins"
    r = client.put(f"/api/cash-out/cash_out/{co['id']}", headers=s, json=cash_out(shop["a"], comments="Recounted"))
    assert r.status_code == 200 and r.json()["review_note"] == "Recount the coins"
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s).json()["status"] == "submitted"


def test_other_staff_cannot_change_my_draft(client, shop):
    co = client.post("/api/cash-out/cash_out", headers=shop["staff"], json=cash_out(shop["a"])).json()
    r = client.put(f"/api/cash-out/cash_out/{co['id']}", headers=shop["staff2"], json=cash_out(shop["a"]))
    assert r.status_code == 403
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=shop["staff2"]).status_code == 403
    # but they can see it, and the manager can change it
    assert client.get(f"/api/cash-out/cash_out/{co['id']}", headers=shop["staff2"]).status_code == 200
    r = client.put(f"/api/cash-out/cash_out/{co['id']}", headers=shop["mgr"], json=cash_out(shop["a"]))
    assert r.status_code == 200


def test_handover_by_the_incoming_person(client, shop):
    s, s2 = shop["staff"], shop["staff2"]
    co = client.post("/api/cash-out/cash_out", headers=s,
                     json=cash_out(shop["a"], type="shift_changeover")).json()
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/handover", headers=s2, json={"status": "accepted"})
    assert r.status_code == 409  # not submitted yet
    client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=s)
    assert client.get(f"/api/cash-out/cash_out/{co['id']}", headers=s).json()["handover_status"] == "pending"
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/handover", headers=s, json={"status": "accepted"})
    assert r.status_code == 403  # not the person who counted
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/handover", headers=s2, json={"status": "disagreed"})
    assert r.status_code == 422
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/handover", headers=s2,
                    json={"status": "disagreed", "comment": "$20 short in the drawer"})
    assert r.json()["handover_status"] == "disagreed" and r.json()["handover_by"] == "Kim"
    r = client.post(f"/api/cash-out/cash_out/{co['id']}/handover", headers=s2, json={"status": "accepted"})
    assert r.status_code == 409


def test_one_end_of_day_per_till_and_date(client, shop):
    s = shop["staff"]
    assert client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"])).status_code == 200
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], till="till 1"))
    assert r.status_code == 409
    assert client.post("/api/cash-out/cash_out", headers=s,
                       json=cash_out(shop["a"], till="Till 2")).status_code == 422   # not a till here yet
    assert client.put("/api/cash-out/settings", headers=shop["mgr"],
                      json={"location_id": shop["a"], "tills": ["Till 1", "Till 2"]}).status_code == 200
    assert client.post("/api/cash-out/cash_out", headers=s,
                       json=cash_out(shop["a"], till="Till 2")).status_code == 200
    assert client.post("/api/cash-out/cash_out", headers=s,
                       json=cash_out(shop["a"], type="shift_changeover")).status_code == 200


def test_cash_out_checks(client, shop):
    s = shop["staff"]
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], till=" "))
    assert r.status_code == 422 and "Till is required" in r.json()["detail"]
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], opening_float=-5))
    assert r.status_code == 422 and "Float" in r.json()["detail"]
    future = (date.today() + timedelta(days=5)).isoformat()
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], date=future))
    assert r.status_code == 422 and "future" in r.json()["detail"]
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], open_ticket=True))
    assert r.status_code == 422 and "Open ticket" in r.json()["detail"]
    r = client.post("/api/cash-out/cash_out", headers=s,
                    json=cash_out(shop["a"], drivers=[{"name": "", "fees": 5}]))
    assert r.status_code == 422 and "driver's name" in r.json()["detail"]
    r = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"], type="weekly"))
    assert r.status_code == 422


def test_cash_purchases_reduce_expected_cash(client, shop):
    s, m = shop["staff"], shop["mgr"]
    co = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"])).json()
    photo = client.post("/api/photos", headers=s, json={
        "location_id": shop["a"], "data_url": "data:image/jpeg;base64,/9j/4AAQSkZJRg=="}).json()
    p = {"location_id": shop["a"], "date": TODAY, "till": "Till 1", "vendor": "Costco",
         "amount": 12.5, "payment": "cash", "photo_id": photo["id"]}
    r = client.post("/api/cash-out/purchase", headers=s, json=p)
    assert r.status_code == 200 and r.json()["has_photo"] is True
    # the open cash out is updated straight away
    co = client.get(f"/api/cash-out/cash_out/{co['id']}", headers=s).json()
    assert co["cash_purchases"] == 12.5 and co["over_short"] == 12.5
    # a card purchase or another till does not count
    client.post("/api/cash-out/purchase", headers=s, json={**p, "payment": "business_card"})
    client.post("/api/cash-out/purchase", headers=s, json={**p, "till": "Till 2"})
    co = client.get(f"/api/cash-out/cash_out/{co['id']}", headers=s).json()
    assert co["cash_purchases"] == 12.5
    assert client.get(f"/api/photos/{photo['id']}", headers=m).content.startswith(b"\xff\xd8")
    assert client.get(f"/api/photos/{photo['id']}", headers=shop["other"]).status_code == 404


def test_purchase_without_bill_needs_manager_reason(client, shop):
    s, m = shop["staff"], shop["mgr"]
    p = {"location_id": shop["a"], "date": TODAY, "vendor": "Gas station", "amount": 8,
         "payment": "cash"}
    r = client.post("/api/cash-out/purchase", headers=s, json=p)
    assert r.status_code == 422 and "photo of the bill" in r.json()["detail"]
    r = client.post("/api/cash-out/purchase", headers=s, json={**p, "no_receipt_reason": "lost"})
    assert r.status_code == 403
    r = client.post("/api/cash-out/purchase", headers=m, json={**p, "no_receipt_reason": "Bill lost"})
    assert r.status_code == 200 and r.json()["no_receipt"] is True


def test_staff_edit_window_and_delete(client, shop):
    from app.db import SessionLocal
    from app.models import Record
    s, m = shop["staff"], shop["mgr"]
    w = {"location_id": shop["a"], "date": TODAY, "item": "Burger patty", "qty": 4, "unit": "each",
         "unit_cost": 1.25, "reason": "dropped"}
    r = client.post("/api/cash-out/wastage", headers=s, json=w).json()
    assert r["cost"] == 5.0
    assert client.put(f"/api/cash-out/wastage/{r['id']}", headers=s, json={**w, "qty": 5}).status_code == 200
    with SessionLocal() as db:
        db.get(Record, r["id"]).created_at -= timedelta(hours=25)
        db.commit()
    assert client.put(f"/api/cash-out/wastage/{r['id']}", headers=s, json=w).status_code == 403
    assert client.delete(f"/api/cash-out/wastage/{r['id']}?reason=Entered+twice", headers=s).status_code == 403
    assert client.delete(f"/api/cash-out/wastage/{r['id']}", headers=m).status_code == 422  # no reason
    assert client.delete(f"/api/cash-out/wastage/{r['id']}?reason=Entered+twice", headers=m).status_code == 200
    assert client.get(f"/api/cash-out/wastage?location_id={shop['a']}", headers=m).json() == []


# ----- Kept for 2 years -----
def test_keep_rule():
    assert cash.KEEP_YEARS == 2
    assert cash.kept_until("2026-03-15") == "2028-03-15"
    assert cash.kept_until("2028-02-29") == "2030-02-28"
    from datetime import datetime
    assert cash.kept_until("2026-01-10", datetime(2026, 2, 1, 9)) == "2028-02-01"  # entered late


def test_removed_entries_are_kept_and_can_be_put_back(client, shop):
    from app.db import SessionLocal
    from app.models import Photo, Record
    s, m = shop["staff"], shop["mgr"]
    co = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"])).json()
    photo = client.post("/api/photos", headers=s, json={
        "location_id": shop["a"], "data_url": "data:image/png;base64," + PNG}).json()["id"]
    p = client.post("/api/cash-out/purchase", headers=s, json={
        "location_id": shop["a"], "date": TODAY, "vendor": "Costco", "amount": 40,
        "payment": "cash", "till": "Till 1", "photo_id": photo}).json()
    assert client.get(f"/api/cash-out/cash_out/{co['id']}", headers=s).json()["cash_purchases"] == 40
    r = client.delete(f"/api/cash-out/purchase/{p['id']}?reason=Wrong+store", headers=m)
    assert r.status_code == 200 and r.json()["kept_until"] == cash.kept_until(TODAY)
    r = client.delete(f"/api/cash-out/cash_out/{co['id']}?reason=Counted+again", headers=m)
    assert r.status_code == 200
    # Hidden from the lists and the sums, but still saved, with its photo.
    base = f"location_id={shop['a']}"
    assert client.get(f"/api/cash-out/purchase?{base}", headers=m).json() == []
    assert client.get(f"/api/cash-out/cash_out/{co['id']}", headers=m).status_code == 404
    with SessionLocal() as db:
        assert db.get(Record, p["id"]).deleted and db.get(Record, co["id"]).deleted
        assert db.get(Photo, photo) is not None
    # Managers can see removed entries; staff cannot.
    assert client.get(f"/api/cash-out/purchase?{base}&removed=true", headers=s).status_code == 403
    gone = client.get(f"/api/cash-out/purchase?{base}&removed=true", headers=m).json()
    assert [(g["id"], g["removed_reason"], g["removed_by_name"]) for g in gone] == \
        [(p["id"], "Wrong store", "Mgr")]
    assert client.get(f"/api/photos/{photo}", headers=m).status_code == 200
    # A new end-of-day cash out for the same till is fine now; the old one cannot come back too.
    new = client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"])).json()
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/restore", headers=m).status_code == 409
    client.delete(f"/api/cash-out/cash_out/{new['id']}?reason=Use+the+first+one", headers=m)
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/restore", headers=s).status_code == 403
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/restore", headers=m).status_code == 200
    # Putting the purchase back puts it back in the cash out's sums.
    back = client.post(f"/api/cash-out/purchase/{p['id']}/restore", headers=m).json()
    assert back["removed"] is False and back["removed_reason"] == ""
    assert client.get(f"/api/cash-out/cash_out/{co['id']}", headers=m).json()["cash_purchases"] == 40
    log = [e["summary"] for e in client.get("/api/audit", headers=shop["admin"]).json()]
    assert any(x.startswith("Removed local purchase") and x.endswith("Wrong store") for x in log)
    assert any(x.startswith("Put back local purchase") for x in log)


def test_storage_check(client, shop):
    r = client.get("/api/storage", headers=shop["admin"])
    assert r.status_code == 200
    j = r.json()
    assert j["limit_mb"] == 1024 and j["keep_years"] == 2 and j["used_mb"] > 0
    assert j["per_month_mb"] is None and j["fits_keep_years"] is None  # less than a week of use
    assert client.get("/api/storage", headers=shop["mgr"]).status_code == 403


def test_staff_meals_and_list_dates(client, shop):
    s = shop["staff"]
    old = (date.today() - timedelta(days=40)).isoformat()
    for d in (TODAY, old):
        r = client.post("/api/cash-out/staff_meal", headers=s, json={
            "location_id": shop["a"], "date": d, "employee": "Sam", "items": "Classic burger"})
        assert r.status_code == 200
    rows = client.get(f"/api/cash-out/staff_meal?location_id={shop['a']}", headers=s).json()
    assert [r["date"] for r in rows] == [TODAY]  # last month by default
    rows = client.get(f"/api/cash-out/staff_meal?location_id={shop['a']}&date_from={old}", headers=s).json()
    assert len(rows) == 2
    r = client.post("/api/cash-out/staff_meal", headers=s, json={
        "location_id": shop["a"], "date": TODAY, "employee": " ", "items": "x"})
    assert r.status_code == 422 and "Employee is required" in r.json()["detail"]


def test_turning_cash_out_off_blocks_the_team_but_keeps_records(client, shop):
    s, admin = shop["staff"], shop["admin"]
    client.post("/api/cash-out/cash_out", headers=s, json=cash_out(shop["a"]))
    turn_on(client, admin, shop["a"], False)
    assert client.get(f"/api/cash-out/cash_out?location_id={shop['a']}", headers=s).status_code == 403
    turn_on(client, admin, shop["a"], True)
    assert len(client.get(f"/api/cash-out/cash_out?location_id={shop['a']}", headers=s).json()) == 1


def test_cash_out_is_in_the_activity_log(client, shop):
    co = client.post("/api/cash-out/cash_out", headers=shop["staff"], json=cash_out(shop["a"])).json()
    client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=shop["staff"])
    log = [e["summary"] for e in client.get("/api/audit", headers=shop["admin"]).json()]
    assert any(x.startswith("Submitted cash out Kensington") and "(green)" in x for x in log)


def test_bad_photo(client, shop):
    r = client.post("/api/photos", headers=shop["staff"], json={
        "location_id": shop["a"], "data_url": "data:text/html;base64,PGgxPg=="})
    assert r.status_code == 422
    r = client.post("/api/photos", headers=shop["staff"], json={
        "location_id": shop["a"], "data_url": "nonsense"})
    assert r.status_code == 422
