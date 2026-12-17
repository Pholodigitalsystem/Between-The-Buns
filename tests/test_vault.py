"""Login Vault (SOP - Login Vault Module), with access chosen by each location's owner."""
import pytest

from app import vault
from tests.conftest import login
from tests.test_phase1 import brand_id, person, turn_on
from tests.test_portal import add

V = "/api/vault"
PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQ"
       "DwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture()
def shop(client, auth):
    """Kensington (a) with the vault on: an owner, two managers, a staff member and a
    supervisor. Red Deer (b) with its own owner and manager."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    assert turn_on(client, auth, a["id"], module="login_vault").status_code == 200
    assert turn_on(client, auth, b["id"], module="login_vault").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("mgr2", "manager", "mia@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("bowner", "owner", "bo@example.com", [b["id"]]),
                                   ("other", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
        s[key + "_email"] = email
    people = client.get("/api/people", headers=auth).json()
    s["ids"] = {p["email"]: p["id"] for p in people}
    return s


def uid(shop, key):
    return shop["ids"][shop[key + "_email"]]


def grant(client, shop, loc, *keys, by="owner", checklist=False):
    r = client.put(f"{V}/access/{loc}", headers=shop[by],
                   json={"user_ids": [uid(shop, k) for k in keys], "checklist": checklist})
    assert r.status_code == 200, r.text
    return r.json()


def entry(client, h, loc, **kw):
    body = {"location_id": loc, "category": "Delivery platforms", "name": "Uber Eats tablet",
            "username": "kensington@example.com", "password": "Tablet-Pass-1",
            "site": "Uber Eats Orders", "link": "restaurant.uber.com", **kw}
    r = client.post(f"{V}/entries", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def names(client, h, loc):
    r = client.get(f"{V}/overview?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return sorted(e["name"] for e in r.json()["entries"])


def reveal(client, h, eid, **kw):
    return client.post(f"{V}/entries/{eid}/secret", headers=h, json={"action": "reveal", **kw})


def loc_ids(client, h):
    st = client.get(f"{V}/status", headers=h).json()
    return [l["id"] for l in st["locations"]], [l["id"] for l in st["waiting"]]


# ----- who can open which vault -----
def test_at_first_only_owners_and_admins_can_open_it(client, shop):
    a, b = shop["a"], shop["b"]
    st = client.get(f"{V}/status", headers=shop["owner"]).json()
    assert st["key_ready"] and "two_step_on" not in st          # no authenticator any more
    assert [(l["id"], l["role"]) for l in st["locations"]] == [(a, "owner")]
    assert loc_ids(client, shop["admin"]) == ([a, b], [])
    assert {l["role"] for l in client.get(f"{V}/status", headers=shop["admin"]).json()
            ["locations"]} == {"admin"}
    for key in ("mgr", "mgr2", "staff", "sup"):
        assert loc_ids(client, shop[key]) == ([], [a])               # "ask the owner"
        assert client.get(f"{V}/overview?location_id={a}", headers=shop[key]).status_code == 404
        assert client.get(f"{V}/contacts?location_id={a}", headers=shop[key]).status_code == 404
        assert client.get(f"{V}/devices?location_id={a}", headers=shop[key]).status_code == 404
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["owner"]).json()["role"] == "owner"


def test_owner_chooses_who_has_access(client, shop):
    a, o = shop["a"], shop["owner"]
    e = entry(client, o, a, password="Tablet-Pass-1")
    acc = client.get(f"{V}/access?location_id={a}", headers=o).json()
    rows = {p["name"]: (p["always"], p["has_access"]) for p in acc["people"]}
    assert rows == {"Own": (True, True), "Mgr": (False, False), "Mia": (False, False),
                    "Sam": (False, False), "Kim": (False, False)}
    acc = grant(client, shop, a, "mgr", "staff")
    assert {p["name"] for p in acc["people"] if p["has_access"]} == {"Own", "Mgr", "Sam"}
    granted = next(p for p in acc["people"] if p["name"] == "Sam")
    assert granted["granted_by_name"] == "Own" and granted["granted_at"]
    # They see every login of the location and can reveal and copy the passwords.
    assert names(client, shop["staff"], a) == ["Uber Eats tablet"]
    assert reveal(client, shop["staff"], e["id"]).json()["value"] == "Tablet-Pass-1"
    r = client.post(f"{V}/entries/{e['id']}/secret", headers=shop["mgr"], json={"action": "copy"})
    assert r.json()["value"] == "Tablet-Pass-1" and r.headers["cache-control"] == "no-store"
    assert loc_ids(client, shop["staff"]) == ([a], [])
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["mgr"]).json()["role"] == "member"
    # Still not Mia or Kim.
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["mgr2"]).status_code == 404
    # Logged, and the owner is told.
    acts = [x["summary"] for x in client.get(f"{V}/activity?location_id={a}", headers=o).json()]
    assert any("Revealed the password of Uber Eats tablet" in x for x in acts)
    assert any("Copied the password of Uber Eats tablet" in x for x in acts)
    assert any("access" in x and "given to Mgr, Sam" in x for x in acts)
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("given to Mgr, Sam by Own" in m for m in msgs)
    # Taking it away works at once.
    grant(client, shop, a, "mgr")
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["staff"]).status_code == 404
    assert reveal(client, shop["staff"], e["id"]).status_code == 404


def test_people_with_access_can_only_look(client, shop):
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    grant(client, shop, a, "mgr")
    e = entry(client, o, a)
    off = entry(client, o, a, name="Old tablet")
    client.post(f"{V}/entries/{off['id']}/deactivate", headers=o)
    assert names(client, m, a) == ["Uber Eats tablet"]                  # turned-off ones hidden
    assert names(client, o, a) == ["Old tablet", "Uber Eats tablet"]
    ov = client.get(f"{V}/overview?location_id={a}", headers=m).json()
    assert not ov["can_manage"] and not ov["entries"][0]["can_edit"] and ov["settings"] == {}
    body = {"location_id": a, "category": "POS", "name": "MYR back office"}
    assert client.post(f"{V}/entries", headers=m, json=body).status_code == 403
    assert client.put(f"{V}/entries/{e['id']}", headers=m,
                      json={**body, "name": "Uber Eats tablet"}).status_code == 403
    assert client.post(f"{V}/entries/{e['id']}/deactivate", headers=m).status_code == 403
    assert client.delete(f"{V}/entries/{e['id']}?confirm=Uber Eats tablet",
                         headers=m).status_code == 403
    assert client.get(f"{V}/entries/{e['id']}/history", headers=m).status_code == 403
    assert client.get(f"{V}/export.csv?location_id={a}", headers=m).status_code == 403
    assert client.post(f"{V}/starter", headers=m, json={"location_id": a}).status_code == 403
    assert client.get(f"{V}/alerts?location_id={a}", headers=m).status_code == 403
    assert client.get(f"{V}/activity?location_id={a}", headers=m).status_code == 403
    assert client.get(f"{V}/access?location_id={a}", headers=m).status_code == 403
    assert client.put(f"{V}/access/{a}", headers=m,
                      json={"user_ids": [uid(shop, "mgr2")]}).status_code == 403
    assert client.put(f"{V}/settings/{a}", headers=m, json={"leaver_hours": 2}).status_code == 403
    assert client.post(f"{V}/photos", headers=m, json={"location_id": a, "data_url": PNG}
                       ).status_code == 403
    assert client.post(f"{V}/leavers", headers=m, json={"location_id": a,
                                                        "person_id": uid(shop, "staff")}
                       ).status_code == 403
    assert reveal(client, m, off["id"]).status_code == 404


def test_every_location_has_its_own_vault(client, shop):
    a, b = shop["a"], shop["b"]
    ea = entry(client, shop["owner"], a, name="Kensington bank", password="Kens-1")
    eb = entry(client, shop["bowner"], b, name="Red Deer bank", password="RedDeer-1")
    grant(client, shop, a, "mgr")
    grant(client, shop, b, "other", by="bowner")
    # Owners and people with access see only their own location's vault.
    assert names(client, shop["owner"], a) == ["Kensington bank"]
    assert names(client, shop["bowner"], b) == ["Red Deer bank"]
    for key, own, other_loc, other_entry in [("owner", a, b, eb), ("mgr", a, b, eb),
                                             ("bowner", b, a, ea), ("other", b, a, ea)]:
        h = shop[key]
        assert loc_ids(client, h)[0] == [own]
        assert client.get(f"{V}/overview?location_id={other_loc}", headers=h).status_code == 404
        assert reveal(client, h, other_entry["id"]).status_code == 404
        assert client.get(f"{V}/access?location_id={other_loc}", headers=h).status_code == 404
        assert client.get(f"{V}/export.csv?location_id={other_loc}", headers=h).status_code == 404
        assert client.get(f"{V}/contacts?location_id={other_loc}", headers=h).status_code == 404
    # A login cannot be moved, or added, to another location's vault.
    body = {"location_id": b, "category": "Banking", "name": "Kensington bank"}
    assert client.put(f"{V}/entries/{ea['id']}", headers=shop["owner"], json=body).status_code == 422
    assert client.post(f"{V}/entries", headers=shop["owner"], json=body).status_code == 404
    # An owner cannot give access to someone from another location, or to their vault.
    r = client.put(f"{V}/access/{a}", headers=shop["owner"],
                   json={"user_ids": [uid(shop, "other")]})
    assert r.status_code == 422
    assert client.put(f"{V}/access/{b}", headers=shop["owner"],
                      json={"user_ids": [uid(shop, "mgr")]}).status_code == 404
    # Photos and devices stay in their own location too.
    pid = client.post(f"{V}/photos", headers=shop["owner"],
                      json={"location_id": a, "data_url": PNG}).json()["id"]
    r = client.post(f"{V}/entries", headers=shop["bowner"], json={
        "location_id": b, "category": "Payments", "name": "Terminal", "photo_id": pid})
    assert r.status_code == 422
    r = client.post(f"{V}/devices", headers=shop["bowner"], json={
        "location_id": b, "kind": "Router", "name": "Router", "entry_ids": [ea["id"]]})
    assert r.status_code == 422
    # Only the admin sees both.
    assert names(client, shop["admin"], a) == ["Kensington bank"]
    assert names(client, shop["admin"], b) == ["Red Deer bank"]
    assert reveal(client, shop["admin"], eb["id"]).json()["value"] == "RedDeer-1"


def test_admin_can_manage_every_vault(client, shop):
    a, adm = shop["a"], shop["admin"]
    e = entry(client, adm, a, name="Online banking", category="Banking", password="Bank-1")
    grant(client, shop, a, "mgr2", by="admin")
    assert names(client, shop["mgr2"], a) == ["Online banking"]
    assert names(client, shop["owner"], a) == ["Online banking"]
    assert client.get(f"{V}/export.csv?location_id={a}", headers=adm).status_code == 200
    assert client.post(f"{V}/entries/{e['id']}/deactivate", headers=adm).status_code == 200


def test_who_cannot_be_given_access(client, shop):
    a, adm = shop["a"], shop["admin"]
    bid = brand_id(client, adm)
    client.put(f"/api/brands/{bid}", headers=adm, json={"name": "Between the Buns",
                                                        "colour": "#e8a317",
                                                        "full_package": True})
    r = client.post("/api/people", headers=adm, json={
        "name": "Ann Accountant", "email": "ann@example.com", "role": "accountant",
        "brand_id": bid, "location_ids": [a], "password": "team-password-1"})
    assert r.status_code == 200, r.text
    acc = login(client, "ann@example.com", "team-password-1")
    people = client.get(f"{V}/access?location_id={a}", headers=shop["owner"]).json()["people"]
    assert "Ann Accountant" not in [p["name"] for p in people]       # never the vault
    r = client.put(f"{V}/access/{a}", headers=shop["owner"], json={"user_ids": [r.json()["id"]]})
    assert r.status_code == 422
    assert client.get(f"{V}/status", headers=acc).json() == {
        **client.get(f"{V}/status", headers=acc).json(), "locations": [], "waiting": []}
    # Ticking an owner changes nothing: owners always have access.
    acc_ = grant(client, shop, a, "owner")
    assert [p["name"] for p in acc_["people"] if p["has_access"]] == ["Own"]
    # Turning the vault off closes it for everyone at that location.
    grant(client, shop, a, "mgr")
    turn_on(client, adm, a, on=False, module="login_vault")
    for key in ("owner", "mgr"):
        assert client.get(f"{V}/overview?location_id={a}", headers=shop[key]).status_code == 404


def test_saved_encrypted_not_readable_in_the_database(client, shop):
    from app.db import SessionLocal
    from app.models import VaultEntry
    e = entry(client, shop["owner"], shop["a"])
    with SessionLocal() as db:
        row = db.get(VaultEntry, e["id"])
        assert row.secret.startswith("v1:") and "Tablet-Pass-1" not in row.secret
        # Bound to its own login: copying it to another login does not work.
        with pytest.raises(vault.VaultKeyError):
            vault.unseal(row.secret, vault.secret_aad("another-id", "password"))


def test_password_change_history_and_alerts(client, shop):
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "mgr")
    e = entry(client, o, a, password="First-Pass-1")
    base = {"location_id": a, "category": "Delivery platforms", "name": "Uber Eats tablet"}
    client.put(f"{V}/entries/{e['id']}", headers=o, json={**base, "password": "Second-Pass-2"})
    client.put(f"{V}/entries/{e['id']}", headers=o, json={**base, "notes": "Front counter"})
    assert reveal(client, shop["mgr"], e["id"]).json()["value"] == "Second-Pass-2"
    hist = client.get(f"{V}/entries/{e['id']}/history", headers=o).json()
    assert len(hist) == 1
    assert reveal(client, o, e["id"], history_id=hist[0]["id"]).json()["value"] == "First-Pass-1"
    assert reveal(client, shop["mgr"], e["id"], history_id=hist[0]["id"]).status_code == 403
    acts = client.get(f"{V}/activity?location_id={a}", headers=o).json()
    assert not any("Pass" in str(x) for x in acts)                    # never a password
    assert any(x["new"] and x["new"].get("notes") == "Front counter" for x in acts)
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("password of Uber Eats tablet" in m and "changed by Own" in m for m in msgs)


def test_turn_off_and_delete(client, shop):
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "mgr")
    e = entry(client, o, a)
    assert client.post(f"{V}/entries/{e['id']}/deactivate", headers=o).status_code == 200
    assert names(client, shop["mgr"], a) == []
    assert reveal(client, o, e["id"]).status_code == 409
    assert client.delete(f"{V}/entries/{e['id']}?confirm=wrong", headers=o).status_code == 422
    assert client.delete(f"{V}/entries/{e['id']}?confirm=uber eats  TABLET", headers=o).status_code == 200
    assert names(client, o, a) == []
    assert any("for good" in x["summary"] for x in client.get(f"{V}/activity?location_id={a}",
                                                              headers=o).json())


def test_export_has_no_passwords(client, shop):
    a, o = shop["a"], shop["owner"]
    entry(client, o, a, password="Do-Not-Export-1", notes="=HYPERLINK(1)")
    r = client.get(f"{V}/export.csv?location_id={a}", headers=o)
    assert r.status_code == 200 and "Do-Not-Export-1" not in r.text
    assert "'=HYPERLINK(1)" in r.text and "Uber Eats tablet" in r.text


def test_photos_stay_in_the_vault(client, shop):
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "staff")
    pid = client.post(f"{V}/photos", headers=o, json={"location_id": a, "data_url": PNG}).json()["id"]
    e = entry(client, o, a, name="Debit machine", category="Payments", photo_id=pid)
    assert client.get(f"{V}/entries/{e['id']}/photo", headers=shop["staff"]).status_code == 200
    assert client.get(f"/api/photos/{pid}", headers=o).status_code == 404  # not via Cash Out
    assert client.get(f"{V}/entries/{e['id']}/photo", headers=shop["mgr"]).status_code == 404


def test_starter_set(client, shop):
    a = shop["a"]
    r = client.post(f"{V}/starter", headers=shop["owner"], json={"location_id": a})
    assert r.json()["added"] == len(vault.STARTER)
    assert client.post(f"{V}/starter", headers=shop["admin"], json={"location_id": a}).json()["added"] == 0
    o = names(client, shop["owner"], a)
    assert "Online banking" in o and "Gift card activation code" in o
    assert names(client, shop["bowner"], shop["b"]) == []


# ----- someone leaves (SOP section 11) -----
def test_taking_access_away_can_start_the_checklist(client, shop):
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "mgr", "staff")
    entry(client, o, a)
    entry(client, o, a, name="MYR back office", category="POS")
    grant(client, shop, a, "mgr", checklist=True)           # Sam loses access
    grant(client, shop, a, checklist=False)                  # Mgr too, without a checklist
    lv = client.get(f"{V}/leavers?location_id={a}", headers=o).json()
    assert [x["person_name"] for x in lv] == ["Sam"]
    assert sorted(i["entry_name"] for i in lv[0]["items"]) == ["MYR back office",
                                                               "Uber Eats tablet"]
    assert lv[0]["reason"] == "Login Vault access removed"
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["staff"]).status_code == 404


def test_turning_off_an_account_starts_the_leaving_checklist(client, shop):
    a, o = shop["a"], shop["owner"]
    sam = uid(shop, "staff")
    grant(client, shop, a, "staff")
    tab = entry(client, o, a, verification_holder="Sam's phone")
    entry(client, o, a, name="MYR back office", category="POS")
    r = client.patch(f"/api/people/{sam}", headers=shop["admin"], json={"active": False})
    assert r.status_code == 200
    lv = client.get(f"{V}/leavers?location_id={a}", headers=o).json()
    assert len(lv) == 1 and lv[0]["person_name"] == "Sam" and not lv[0]["done_at"]
    assert sorted((i["entry_name"], i["check_verification"]) for i in lv[0]["items"]) == \
        [("MYR back office", False), ("Uber Eats tablet", True)]
    # Their access ended: turning the account on again does not bring it back.
    client.patch(f"/api/people/{sam}", headers=shop["admin"], json={"active": True})
    back = login(client, shop["staff_email"], "team-password-1")
    assert client.get(f"{V}/overview?location_id={a}", headers=back).status_code == 404
    # Changing the password ticks it off.
    base = {"location_id": a, "category": "Delivery platforms", "name": "Uber Eats tablet",
            "password": "Fresh-Pass-3"}
    client.put(f"{V}/entries/{tab['id']}", headers=o, json=base)
    lv = client.get(f"{V}/leavers?location_id={a}", headers=o).json()
    assert [i["status"] for i in lv[0]["items"] if i["entry_name"] == "Uber Eats tablet"] == ["done"]
    # Someone who never had access gets no checklist, unless sign-in codes go to them.
    r = client.patch(f"/api/people/{uid(shop, 'sup')}", headers=shop["admin"], json={"active": False})
    assert r.status_code == 200
    assert "Kim" not in [x["person_name"] for x in
                         client.get(f"{V}/leavers?location_id={a}", headers=o).json()]


def test_manual_leaving_checklist_and_late_alert(client, shop):
    from app.db import SessionLocal
    from app.models import VaultLeaver
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "mgr", "mgr2")
    entry(client, o, a, name="MYR back office", category="POS")
    r = client.post(f"{V}/leavers", headers=o, json={"location_id": a, "person_id": uid(shop, "mgr2"),
                                                     "reason": "Moved to Red Deer"})
    assert r.json()["made"] == 1
    assert client.get(f"{V}/overview?location_id={a}", headers=shop["mgr2"]).status_code == 404
    lv = client.get(f"{V}/leavers?location_id={a}", headers=o).json()[0]
    item = lv["items"][0]
    r = client.put(f"{V}/leaver-items/{item['id']}", headers=o, json={"status": "not_needed"})
    assert r.status_code == 422
    assert client.put(f"{V}/leaver-items/{item['id']}", headers=shop["mgr"],
                      json={"status": "done"}).status_code == 404
    with SessionLocal() as db:
        db.get(VaultLeaver, lv["id"]).due_at = vault.utcnow().replace(year=2020)
        db.commit()
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("leaving checklist for Mia" in x and "not finished" in x for x in msgs)
    r = client.put(f"{V}/leaver-items/{item['id']}", headers=o,
                   json={"status": "not_needed", "note": "She never used it"})
    assert r.json()["done_at"]
    # Removing a location from someone also starts one, and ends their access.
    r = client.patch(f"/api/people/{uid(shop, 'mgr')}", headers=shop["admin"],
                     json={"location_ids": [shop["b"]]})
    assert r.status_code == 200
    names_ = [x["person_name"] for x in client.get(f"{V}/leavers?location_id={a}", headers=o).json()]
    assert "Mgr" in names_
    # An owner who is made a manager loses the access that came with being owner.
    r = client.patch(f"/api/people/{uid(shop, 'owner')}", headers=shop["admin"],
                     json={"role": "manager"})
    assert r.status_code == 200
    assert client.get(f"{V}/overview?location_id={a}", headers=o).status_code == 404
    names_ = [x["person_name"] for x in client.get(f"{V}/leavers?location_id={a}",
                                                   headers=shop["admin"]).json()]
    assert "Own" in names_


# ----- reminders, contacts, devices -----
def test_reminders_and_renewals(client, shop):
    from app.db import SessionLocal
    from app.models import VaultEntry
    a, o = shop["a"], shop["owner"]
    e = entry(client, o, a, name="Internet: router", category="Network and security",
              remind_months=6, renews_on="2026-01-15")
    with SessionLocal() as db:
        db.get(VaultEntry, e["id"]).password_changed_at = vault.utcnow().replace(year=2024)
        db.commit()
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any(x.startswith("Password change reminder: Internet: router") for x in msgs)
    assert any(x.startswith("Renewal: Internet: router") for x in msgs)
    before = len(msgs)
    assert len(client.get(f"{V}/alerts?location_id={a}", headers=o).json()) == before  # once
    ov = client.get(f"{V}/overview?location_id={a}", headers=o).json()
    assert ov["alerts_unread"] >= 2
    client.post(f"{V}/alerts/read", headers=o, json={"location_id": a})
    assert client.get(f"{V}/overview?location_id={a}", headers=o).json()["alerts_unread"] == 0
    # The admin has their own unread count.
    assert client.get(f"{V}/overview?location_id={a}",
                      headers=shop["admin"]).json()["alerts_unread"] >= 2


def test_service_contacts(client, shop):
    a, b, o, adm = shop["a"], shop["b"], shop["owner"], shop["admin"]
    grant(client, shop, a, "mgr")
    base = {"location_id": a, "problem": "HVAC", "company": "Cool Air Ltd", "phone": "403-555-0199"}
    assert client.post(f"{V}/contacts", headers=o, json={**base, "scope": "brand"}).status_code == 403
    assert client.post(f"{V}/contacts", headers=adm, json={**base, "scope": "brand"}).status_code == 200
    client.post(f"{V}/contacts", headers=adm, json={**base, "scope": "brand", "problem": "Plumber",
                                                    "company": "Pipes Inc"})
    r = client.post(f"{V}/contacts", headers=o, json={**base, "company": "Local Heat Co"})
    assert r.status_code == 200
    rows = client.get(f"{V}/contacts?location_id={a}", headers=shop["mgr"]).json()["contacts"]
    assert [(c["company"], c["overridden"]) for c in rows] == \
        [("Local Heat Co", False), ("Cool Air Ltd", True), ("Pipes Inc", False)]
    assert client.post(f"{V}/contacts", headers=shop["mgr"], json=base).status_code == 403
    # Red Deer gets the brand's companies, not Kensington's own one.
    other = client.get(f"{V}/contacts?location_id={b}", headers=shop["bowner"]).json()["contacts"]
    assert sorted(c["company"] for c in other) == ["Cool Air Ltd", "Pipes Inc"]
    # ...and cannot change Kensington's.
    own = next(c for c in rows if c["company"] == "Local Heat Co")
    r = client.put(f"{V}/contacts/{own['id']}", headers=shop["bowner"],
                   json={**base, "location_id": b, "company": "Hijack"})
    assert r.status_code == 404


def test_devices(client, shop):
    a, o = shop["a"], shop["owner"]
    grant(client, shop, a, "staff")
    e = entry(client, o, a, name="Debit machine", category="Payments")
    r = client.post(f"{V}/devices", headers=o, json={
        "location_id": a, "kind": "Debit terminal", "name": "Front counter terminal",
        "model": "Move/5000", "serial": "SN123", "place": "Front counter", "entry_ids": [e["id"]]})
    assert r.status_code == 200 and r.json()["entries"][0]["name"] == "Debit machine"
    seen = client.get(f"{V}/devices?location_id={a}", headers=shop["staff"]).json()
    assert len(seen["devices"]) == 1 and not seen["can_edit"]
    assert client.post(f"{V}/devices/{r.json()['id']}/remove", headers=shop["staff"]).status_code == 403
    assert client.get(f"{V}/devices?location_id={a}", headers=shop["mgr"]).status_code == 404


# ----- the key -----
def test_a_changed_key_is_noticed(client, shop, monkeypatch):
    a, o = shop["a"], shop["owner"]
    entry(client, o, a)
    monkeypatch.setattr(vault, "_KEY", b"\x01" * 32)
    st = client.get(f"{V}/status", headers=o).json()
    assert not st["key_ready"] and "not the key" in st["problem"]
    assert client.get(f"{V}/overview?location_id={a}", headers=o).status_code == 503


def test_missing_key_on_vercel(client, auth, monkeypatch):
    monkeypatch.setattr(vault, "_KEY", None)
    monkeypatch.setattr(vault, "ON_VERCEL", True)
    monkeypatch.delenv("VAULT_KEY", raising=False)
    st = client.get(f"{V}/status", headers=auth).json()
    assert not st["key_ready"] and "VAULT_KEY" in st["problem"]
    monkeypatch.setenv("VAULT_KEY", "too-short")
    assert "too short" in client.get(f"{V}/status", headers=auth).json()["problem"]
