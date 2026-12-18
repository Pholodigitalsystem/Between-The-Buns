"""Emergency Contact List (SOP - Emergency Contact List Module)."""
from datetime import timedelta

import pytest

from app.db import SessionLocal
from app.models import EcContact, utcnow
from tests.conftest import login
from tests.test_phase1 import brand_id, person, turn_on
from tests.test_portal import add

E = "/api/emergency"
PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQ"
       "DwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture()
def shop(client, auth):
    """Kensington (a) and Red Deer (b), both with the module on. At a: an owner, a manager, a
    supervisor and two staff. At b: its own owner and manager."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        assert turn_on(client, auth, loc, module="emergency_contacts").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("staff2", "staff", "lee@example.com", [a["id"]]),
                                   ("bowner", "owner", "bo@example.com", [b["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    s["ids"] = {p["email"]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def contact(client, h, loc, ok=200, **kw):
    body = {"location_id": loc, "category": "plumber", "company": "Rapid Rooter",
            "phone": "403-555-0101", **kw}
    r = client.post(f"{E}/contacts", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json()


def overview(client, h, loc):
    r = client.get(f"{E}/overview?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def cat(ov, key):
    return next(c for c in ov["categories"] if c["key"] == key)


def listed(client, h, loc, key="plumber"):
    return [(c["company"], c["rank"]) for c in cat(overview(client, h, loc), key)["contacts"]]


def attempt(client, h, loc, cid, outcome, category="plumber", call_id="", **kw):
    r = client.post(f"{E}/attempts", headers=h, json={
        "location_id": loc, "category": category, "contact_id": cid, "outcome": outcome,
        "call_id": call_id, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def alerts(client, h, loc):
    r = client.get(f"{E}/alerts?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ----- who sees what -----
def test_module_is_ready_and_has_the_sop_categories(client, shop):
    ov = overview(client, shop["mgr"], shop["a"])
    keys = [c["key"] for c in ov["categories"]]
    for k in ("plumber", "hvac", "electrician", "handyman", "roofing", "hood_cleaning",
              "fire_safety", "grease_trap", "used_oil", "pest_control", "linen", "garbage",
              "internet", "security", "power_utility", "gas_utility", "water_utility",
              "landlord", "insurance", "locksmith", "restoration", "snow", "pos", "debit",
              "delivery", "health_inspector", "fire_dept", "corporate", "phone"):
        assert k in keys
    assert ov["role"] == "manager" and ov["can_edit"] and not ov["can_own"]


def test_staff_see_safety_only_supervisors_and_assigned_staff_see_contacts(client, shop):
    a = shop["a"]
    contact(client, shop["mgr"], a)
    staff = overview(client, shop["staff"], a)
    assert staff["role"] == "staff" and not staff["sees_contacts"] and staff["categories"] == []
    assert client.get(f"{E}/calls?location_id={a}", headers=shop["staff"]).status_code == 403
    assert client.post(f"{E}/attempts", headers=shop["staff"], json={
        "location_id": a, "category": "plumber", "company": "X", "outcome": "reached"}
    ).status_code == 403
    sup = overview(client, shop["sup"], a)
    assert sup["sees_contacts"] and cat(sup, "plumber")["contacts"][0]["company"] == "Rapid Rooter"
    assert not sup["can_edit"]
    contact(client, shop["sup"], a, ok=403, company="Not allowed")
    # The manager assigns a staff member as supervisor (SOP section 3)
    sam = shop["ids"]["sam@example.com"]
    v = client.get(f"{E}/viewers?location_id={a}", headers=shop["mgr"]).json()
    assert {p["name"]: p["assigned"] for p in v} == {"Kim": True, "Lee": False, "Mgr": True,
                                                     "Own": True, "Sam": False}
    assert client.put(f"{E}/viewers/{a}", headers=shop["staff"],
                      json={"user_ids": [sam]}).status_code == 403
    assert client.put(f"{E}/viewers/{a}", headers=shop["mgr"],
                      json={"user_ids": [sam]}).status_code == 200
    now = overview(client, shop["staff"], a)
    assert now["role"] == "assigned" and now["sees_contacts"]
    assert not overview(client, shop["staff2"], a)["sees_contacts"]
    # other locations and turned-off locations are not visible
    assert client.get(f"{E}/overview?location_id={a}", headers=shop["bmgr"]).status_code == 404
    turn_on(client, shop["admin"], a, on=False, module="emergency_contacts")
    assert client.get(f"{E}/overview?location_id={a}", headers=shop["mgr"]).status_code == 404
    assert client.get(f"{E}/status", headers=shop["mgr"]).json()["locations"] == []


def test_accountants_have_no_access(client, shop):
    bid = brand_id(client, shop["admin"])
    client.put(f"/api/brands/{bid}", headers=shop["admin"],
               json={"name": "Between the Buns", "colour": "#e8a317", "full_package": True})
    r = client.post("/api/people", headers=shop["admin"], json={
        "name": "Ann Accountant", "email": "ann@example.com", "role": "accountant",
        "brand_id": bid, "location_ids": [shop["a"]], "password": "team-password-1"})
    assert r.status_code == 200, r.text
    acc = login(client, "ann@example.com", "team-password-1")
    assert client.get(f"{E}/status", headers=acc).json()["locations"] == []
    assert client.get(f"{E}/overview?location_id={shop['a']}", headers=acc).status_code == 404


# ----- contacts and the call order -----
def test_contact_needs_a_phone_or_email_and_at_most_three(client, shop):
    a, h = shop["a"], shop["mgr"]
    r = client.post(f"{E}/contacts", headers=h, json={"location_id": a, "category": "plumber",
                                                      "company": "No Numbers"})
    assert r.status_code == 422 and "phone number or an email" in r.json()["detail"]
    contact(client, h, a, phone="", email="help@rooter.example")
    contact(client, h, a, company="Second Plumbing", phone="", after_hours_phone="403-555-0199")
    contact(client, h, a, company="Third Plumbing")
    r = client.post(f"{E}/contacts", headers=h, json={"location_id": a, "category": "plumber",
                                                      "company": "Fourth", "phone": "1"})
    assert r.status_code == 409 and "already has 3" in r.json()["detail"]
    assert listed(client, h, a) == [("Rapid Rooter", "Primary"), ("Second Plumbing", "Backup 1"),
                                    ("Third Plumbing", "Backup 2")]
    assert contact(client, h, a, category="nope", ok=422)["detail"] == "Choose a category"


def test_defaults_show_everywhere_below_local_contacts_and_can_be_hidden(client, shop):
    a, b, admin = shop["a"], shop["b"], shop["admin"]
    contact(client, shop["owner"], a, ok=403, scope="brand", company="Owner cannot")
    d = contact(client, admin, a, scope="brand", category="linen", company="Canadian Linen",
                account_number="L-1")
    assert d["scope"] == "brand"
    assert listed(client, shop["bmgr"], b, "linen") == [("Canadian Linen", "Primary")]
    # owners of both locations are told a franchise-wide default changed
    assert any("Canadian Linen" in x["message"] for x in alerts(client, shop["owner"], a))
    assert any("Canadian Linen" in x["message"] for x in alerts(client, shop["bowner"], b))
    # a local contact ranks above the default (SOP 6.2)
    contact(client, shop["mgr"], a, category="linen", company="Local Linen")
    assert listed(client, shop["mgr"], a, "linen") == [("Local Linen", "Primary"),
                                                       ("Canadian Linen", "Backup 1")]
    # the manager cannot change the default, but can hide (replace) it here
    r = client.put(f"{E}/contacts/{d['id']}", headers=shop["mgr"],
                   json={"location_id": a, "category": "linen", "company": "Changed", "phone": "1"})
    assert r.status_code == 403 and "franchise-wide" in r.json()["detail"]
    assert client.post(f"{E}/contacts/{d['id']}/hide", headers=shop["mgr"],
                       json={"location_id": a, "hidden": True}).status_code == 200
    assert listed(client, shop["mgr"], a, "linen") == [("Local Linen", "Primary")]
    assert [c["company"] for c in cat(overview(client, shop["mgr"], a), "linen")
            ["hidden_defaults"]] == ["Canadian Linen"]
    assert listed(client, shop["bmgr"], b, "linen") == [("Canadian Linen", "Primary")]
    assert client.post(f"{E}/contacts/{d['id']}/hide", headers=shop["mgr"],
                       json={"location_id": a, "hidden": False}).status_code == 200
    assert len(listed(client, shop["mgr"], a, "linen")) == 2
    # the admin changes it: owners are told again
    r = client.put(f"{E}/contacts/{d['id']}", headers=admin,
                   json={"location_id": b, "category": "linen", "company": "Canadian Linen Ltd",
                         "phone": "1-800-555-0100"})
    assert r.status_code == 200, r.text
    assert any("changed" in x["message"] and "Canadian Linen Ltd" in x["message"]
               for x in alerts(client, shop["bowner"], b))


def test_reorder_and_new_contacts_go_above_defaults(client, shop):
    a, h = shop["a"], shop["owner"]
    one = contact(client, h, a, company="One")
    two = contact(client, h, a, company="Two")
    d = contact(client, shop["admin"], a, scope="brand", company="Default Plumbing")
    r = client.post(f"{E}/order", headers=h, json={"location_id": a, "category": "plumber",
                                                   "ids": [d["id"], two["id"], one["id"]]})
    assert r.status_code == 200, r.text
    assert listed(client, h, a) == [("Default Plumbing", "Primary"), ("Two", "Backup 1"),
                                    ("One", "Backup 2")]
    assert client.post(f"{E}/order", headers=shop["sup"], json={
        "location_id": a, "category": "plumber", "ids": [one["id"]]}).status_code == 403
    assert client.post(f"{E}/order", headers=h, json={
        "location_id": a, "category": "plumber", "ids": [one["id"]]}).status_code == 409
    # Red Deer's order is its own
    assert [x[0] for x in listed(client, shop["bmgr"], shop["b"])] == ["Default Plumbing"]
    # an inactive one leaves the list; a new local one goes above the default
    client.post(f"{E}/contacts/{one['id']}/inactive", headers=h,
                json={"location_id": a, "reason": "Retired"})
    contact(client, h, a, company="Three")
    assert listed(client, h, a) == [("Default Plumbing", "Primary"), ("Two", "Backup 1"),
                                    ("Three", "Backup 2")]


def test_inactive_is_kept_with_reason_and_owner_is_told(client, shop):
    a = shop["a"]
    c = contact(client, shop["mgr"], a)
    r = client.post(f"{E}/contacts/{c['id']}/inactive", headers=shop["mgr"],
                    json={"location_id": a, "reason": ""})
    assert r.status_code == 422
    r = client.post(f"{E}/contacts/{c['id']}/inactive", headers=shop["mgr"],
                    json={"location_id": a, "reason": "Closed the business"})
    assert r.status_code == 200 and not r.json()["active"]
    assert cat(overview(client, shop["mgr"], a), "plumber")["contacts"] == []
    old = client.get(f"{E}/inactive?location_id={a}", headers=shop["mgr"]).json()
    assert old[0]["company"] == "Rapid Rooter" and old[0]["inactive_reason"] == "Closed the business"
    owner_alerts = alerts(client, shop["owner"], a)
    assert any(x["kind"] == "inactive" for x in owner_alerts)
    assert not any(x["kind"] == "inactive" for x in alerts(client, shop["mgr"], a))
    assert client.delete(f"{E}/contacts/{c['id']}", headers=shop["admin"]).status_code == 405
    assert client.post(f"{E}/contacts/{c['id']}/active", headers=shop["mgr"],
                       json={"location_id": a}).json()["active"]


def test_verification_every_six_months_then_overdue(client, shop):
    a = shop["a"]
    c = contact(client, shop["mgr"], a)
    assert c["verify_state"] == "ok" and not alerts(client, shop["mgr"], a)
    with SessionLocal() as db:
        db.get(EcContact, c["id"]).last_verified_at = utcnow() - timedelta(days=190)
        db.commit()
    assert [x["kind"] for x in alerts(client, shop["mgr"], a)] == ["verify"]
    assert alerts(client, shop["owner"], a) == []           # the owner hears when it is overdue
    with SessionLocal() as db:
        db.get(EcContact, c["id"]).last_verified_at = utcnow() - timedelta(days=200)
        db.commit()
    assert {x["kind"] for x in alerts(client, shop["owner"], a)} == {"overdue"}
    r = client.post(f"{E}/contacts/{c['id']}/verify", headers=shop["mgr"], json={"location_id": a})
    assert r.status_code == 200 and r.json()["verify_state"] == "ok"
    assert r.json()["verified_by_name"] == "Mgr"


# ----- calls and the service call log -----
def test_calls_are_logged_and_all_failed_alerts_manager_and_owner(client, shop):
    a = shop["a"]
    one = contact(client, shop["mgr"], a, company="One")
    two = contact(client, shop["mgr"], a, company="Two")
    c1 = attempt(client, shop["sup"], a, one["id"], "no_answer", problem="Walk-in drain blocked")
    assert c1["status"] == "open" and c1["problem"] == "Walk-in drain blocked"
    assert "cost" not in c1                                 # supervisors do not see costs
    # a supervisor's new call is told to the manager and the owner
    assert any(x["kind"] == "new_call" for x in alerts(client, shop["mgr"], a))
    c2 = attempt(client, shop["sup"], a, two["id"], "not_available", call_id=c1["id"])
    assert c2["id"] == c1["id"] and len(c2["attempts"]) == 2 and c2["all_failed"]
    assert any(x["kind"] == "all_failed" for x in alerts(client, shop["owner"], a))
    ov = overview(client, shop["mgr"], a)
    assert ov["open_calls"] == 1 and cat(ov, "plumber")["contacts"][0]["last_used_at"]
    # a company not on the list can be logged too
    c3 = attempt(client, shop["mgr"], a, "", "booked", call_id=c1["id"], company="Emergency Plumber Co")
    assert c3["attempts"][-1]["company"] == "Emergency Plumber Co"
    r = client.post(f"{E}/attempts", headers=shop["mgr"], json={
        "location_id": a, "category": "plumber", "outcome": "reached"})
    assert r.status_code == 422


def test_not_reached_twice_is_flagged_and_defaults_alert_corporate(client, shop):
    a, b = shop["a"], shop["b"]
    d = contact(client, shop["admin"], a, scope="brand", category="internet", company="Telus")
    for loc, h in ((a, shop["mgr"]), (b, shop["bmgr"])):
        x = attempt(client, h, loc, d["id"], "not_available", category="internet")
        attempt(client, h, loc, d["id"], "no_answer", category="internet", call_id=x["id"])
    row = cat(overview(client, shop["mgr"], a), "internet")["contacts"][0]
    assert row["flagged"] and row["fails"] == 2
    assert any(x["kind"] == "flagged" for x in alerts(client, shop["owner"], a))
    corp = [x for x in alerts(client, shop["admin"], a) if x["corporate"]]
    assert any(x["kind"] == "default_flagged" and "2 locations" in x["message"] for x in corp)
    assert not any(x["corporate"] for x in alerts(client, shop["owner"], a))
    # reached resets the count; confirming the numbers clears the flag
    client.post(f"{E}/contacts/{d['id']}/verify", headers=shop["mgr"], json={"location_id": a})
    row = cat(overview(client, shop["mgr"], a), "internet")["contacts"][0]
    assert not row["flagged"] and row["fails"] == 0


def test_entry_stays_open_until_a_manager_or_owner_closes_it(client, shop):
    a = shop["a"]
    one = contact(client, shop["mgr"], a)
    c = attempt(client, shop["sup"], a, one["id"], "booked", problem="Leak under sink")
    r = client.post(f"{E}/calls/{c['id']}/resolve", headers=shop["sup"],
                    json={"resolution": "Plumber fixed it"})
    assert r.json()["status"] == "resolved"
    assert any(x["kind"] == "resolved" for x in alerts(client, shop["owner"], a))
    assert overview(client, shop["mgr"], a)["open_calls"] == 1
    # the manager adds the job date, cost and invoice photo
    assert client.put(f"{E}/calls/{c['id']}", headers=shop["sup"],
                      json={"job_date": "2026-01-05", "cost": 180}).status_code == 403
    photo = client.post(f"{E}/photos", headers=shop["mgr"], json={"location_id": a, "data_url": PNG})
    assert photo.status_code == 200, photo.text
    r = client.put(f"{E}/calls/{c['id']}", headers=shop["mgr"], json={
        "job_date": "2026-01-05", "cost": 180.5, "photo_id": photo.json()["id"]})
    assert r.status_code == 200 and r.json()["cost"] == 180.5 and r.json()["has_photo"]
    assert client.get(f"{E}/calls/{c['id']}/photo", headers=shop["mgr"]).status_code == 200
    assert client.get(f"{E}/calls/{c['id']}/photo", headers=shop["sup"]).status_code == 403
    r = client.post(f"{E}/calls/{c['id']}/resolve", headers=shop["mgr"], json={})
    assert r.json()["status"] == "closed" and r.json()["closed_by_name"] == "Mgr"
    assert overview(client, shop["mgr"], a)["open_calls"] == 0
    log = client.get(f"{E}/calls?location_id={a}&status=all", headers=shop["owner"]).json()
    assert log["sees_costs"] and log["calls"][0]["cost"] == 180.5
    sup_log = client.get(f"{E}/calls?location_id={a}&status=all", headers=shop["sup"]).json()
    assert not sup_log["sees_costs"] and "cost" not in sup_log["calls"][0]
    # a closed entry is not joined: the next call opens a new one
    c2 = attempt(client, shop["mgr"], a, one["id"], "reached", call_id=c["id"])
    assert c2["id"] != c["id"]


def test_exports(client, shop):
    a = shop["a"]
    one = contact(client, shop["mgr"], a, company="=HYPERLINK(1)", notes="Ask for Bob")
    attempt(client, shop["mgr"], a, one["id"], "reached", problem="Leak")
    r = client.get(f"{E}/export/contacts.csv?location_id={a}", headers=shop["mgr"])
    assert r.status_code == 200 and "'=HYPERLINK(1)" in r.text and "Primary" in r.text
    r = client.get(f"{E}/export/calls.csv?location_id={a}", headers=shop["owner"])
    assert r.status_code == 200 and "Leak" in r.text and "Reached" in r.text
    assert client.get(f"{E}/export/calls.csv?location_id={a}", headers=shop["sup"]).status_code == 403


# ----- categories, settings, columns -----
def test_categories_by_owner_and_corporate(client, shop):
    a, b = shop["a"], shop["b"]
    r = client.post(f"{E}/categories", headers=shop["mgr"], json={"location_id": a, "name": "Ice machine"})
    assert r.status_code == 403
    r = client.post(f"{E}/categories", headers=shop["owner"], json={"location_id": a, "name": "Ice machine"})
    assert r.status_code == 200, r.text
    key = r.json()["key"]
    assert client.post(f"{E}/categories", headers=shop["owner"], json={
        "location_id": a, "name": "Ice machine"}).status_code == 409
    assert client.post(f"{E}/categories", headers=shop["owner"], json={
        "location_id": a, "name": "Signs", "scope": "brand"}).status_code == 403
    assert client.post(f"{E}/categories", headers=shop["admin"], json={
        "location_id": a, "name": "Signs", "scope": "brand"}).status_code == 200
    assert key in [c["key"] for c in overview(client, shop["mgr"], a)["categories"]]
    names_b = [c["name"] for c in overview(client, shop["bmgr"], b)["categories"]]
    assert "Signs" in names_b and "Ice machine" not in names_b
    contact(client, shop["mgr"], a, category=key, company="Ice Co")
    contact(client, shop["bmgr"], b, category=key, company="Wrong place", ok=422)


def test_settings_landlord_note_and_after_hours_list(client, shop):
    a = shop["a"]
    body = {"responsibilities": "Roof, parking lot, shared walls",
            "after_hours": [{"when": "Weeknights after 10 pm", "who": "Manager on call",
                             "phone": "403-555-0111"}, {"when": "", "who": "", "phone": ""}]}
    assert client.put(f"{E}/settings/{a}", headers=shop["mgr"], json=body).status_code == 403
    r = client.put(f"{E}/settings/{a}", headers=shop["owner"], json=body)
    assert r.status_code == 200 and len(r.json()["after_hours"]) == 1
    staff = overview(client, shop["staff"], a)
    assert staff["after_hours"][0]["who"] == "Manager on call"   # all staff see who to call
    assert staff["responsibilities"] == ""
    assert overview(client, shop["mgr"], a)["responsibilities"] == "Roof, parking lot, shared walls"
    contact(client, shop["owner"], a, category="landlord", company="Prairie Properties",
            building_address="123 Main St, Unit 4", lease_reference="Lease 2024-07")
    land = cat(overview(client, shop["mgr"], a), "landlord")["contacts"][0]
    assert land["building_address"] == "123 Main St, Unit 4"


def test_columns_for_locations(client, shop):
    a, b, admin = shop["a"], shop["b"], shop["admin"]
    bid = brand_id(client, admin)
    r = client.post(f"{E}/fields", headers=shop["owner"], json={
        "brand_id": bid, "name": "Meeting point", "location_ids": None})
    assert r.status_code == 403
    r = client.post(f"{E}/fields", headers=admin, json={
        "brand_id": bid, "name": "Meeting point", "staff_see": True})
    assert r.status_code == 200, r.text
    meet = r.json()["id"]
    r = client.post(f"{E}/fields", headers=shop["owner"], json={
        "name": "Gas shut-off", "location_ids": [a]})
    assert r.status_code == 200, r.text
    gas = r.json()["id"]
    assert client.post(f"{E}/fields", headers=shop["owner"], json={
        "name": "Not mine", "location_ids": [b]}).status_code == 404
    assert client.put(f"{E}/field-values", headers=shop["mgr"], json={
        "field_id": meet, "location_id": a, "value": "Back parking lot"}).status_code == 200
    assert client.put(f"{E}/field-values", headers=shop["mgr"], json={
        "field_id": gas, "location_id": a, "value": "Behind the fryer"}).status_code == 200
    assert client.put(f"{E}/field-values", headers=shop["bmgr"], json={
        "field_id": gas, "location_id": b, "value": "x"}).status_code == 404
    assert client.put(f"{E}/field-values", headers=shop["staff"], json={
        "field_id": gas, "location_id": a, "value": "x"}).status_code == 403
    # staff see only the columns for all staff
    assert [f["name"] for f in overview(client, shop["staff"], a)["fields"]] == ["Meeting point"]
    assert [f["value"] for f in overview(client, shop["mgr"], a)["fields"]] == [
        "Back parking lot", "Behind the fryer"]
    # the table: a column for each location
    t = client.get(f"{E}/table", headers=admin).json()
    assert [l["name"] for l in t["locations"]] == ["Kensington", "Red Deer South"]
    assert t["values"][meet][a]["value"] == "Back parking lot"
    assert {f["name"]: f["can_change"] for f in t["fields"]} == {"Meeting point": True,
                                                                 "Gas shut-off": True}
    mine = client.get(f"{E}/table", headers=shop["owner"]).json()
    assert {f["name"]: f["can_change"] for f in mine["fields"]} == {"Meeting point": False,
                                                                    "Gas shut-off": True}
    assert client.post(f"{E}/fields/{gas}/move", headers=shop["owner"], json={"up": True}).status_code == 200
    mine = client.get(f"{E}/table", headers=shop["owner"]).json()
    assert [f["name"] for f in mine["fields"]] == ["Gas shut-off", "Meeting point"]
    assert client.put(f"{E}/fields/{meet}", headers=shop["owner"], json={
        "name": "x", "shown": False}).status_code == 403
    assert client.put(f"{E}/fields/{gas}", headers=shop["owner"], json={
        "name": "Gas shut-off valve", "shown": False}).status_code == 200
    assert [f["name"] for f in overview(client, shop["mgr"], a)["fields"]] == ["Meeting point"]
    assert client.get(f"{E}/table", headers=shop["staff"]).json()["locations"] == []


# ----- offline copy and links to other modules -----
def test_offline_copy_holds_only_what_the_person_may_see(client, shop):
    a = shop["a"]
    one = contact(client, shop["mgr"], a)
    attempt(client, shop["mgr"], a, one["id"], "booked", problem="Leak")
    mgr = client.get(f"{E}/offline", headers=shop["mgr"]).json()
    loc = mgr["locations"][0]
    assert loc["sees_contacts"] and loc["categories"][0]["contacts"][0]["phone"] == "403-555-0101"
    assert "cost" not in str(mgr) and "Leak" not in str(mgr)
    staff = client.get(f"{E}/offline", headers=shop["staff"]).json()["locations"][0]
    assert not staff["sees_contacts"] and staff["categories"] == []
    assert "Rapid Rooter" not in str(staff)


def test_compliance_and_login_vault_show_the_same_contacts(client, shop):
    a = shop["a"]
    turn_on(client, shop["admin"], a, module="compliance")
    turn_on(client, shop["admin"], a, module="login_vault")
    contact(client, shop["owner"], a, category="hood_cleaning", company="Hood Pros")
    s = client.get(f"/api/compliance/services?location_id={a}", headers=shop["owner"]).json()
    hood = next(x for x in s["services"] if x["kind"] == "hood_cleaning")
    assert hood["ec_primary"]["company"] == "Hood Pros"
    fire = next(x for x in s["services"] if x["kind"] == "fire_safety")
    assert fire["ec_primary"]["count"] == 0
    v = client.get(f"/api/vault/contacts?location_id={a}", headers=shop["owner"]).json()
    assert v["emergency_on"] and v["emergency"][0]["contacts"][0]["company"] == "Hood Pros"
    r = client.post("/api/vault/contacts", headers=shop["owner"], json={
        "location_id": a, "problem": "Plumber", "company": "Twice"})
    assert r.status_code == 409 and "Emergency Contacts" in r.json()["detail"]
    # with the module off there, the vault keeps its own list
    turn_on(client, shop["admin"], a, on=False, module="emergency_contacts")
    v = client.get(f"/api/vault/contacts?location_id={a}", headers=shop["owner"]).json()
    assert not v["emergency_on"] and v["emergency"] is None
    s = client.get(f"/api/compliance/services?location_id={a}", headers=shop["owner"]).json()
    assert s["services"][0]["ec_primary"] is None


def test_changes_are_in_the_activity_log(client, shop):
    a = shop["a"]
    contact(client, shop["mgr"], a)
    log = client.get("/api/audit?limit=50", headers=shop["admin"]).json()
    assert any("Added Plumber contact Rapid Rooter for Kensington" in r["summary"] for r in log)
