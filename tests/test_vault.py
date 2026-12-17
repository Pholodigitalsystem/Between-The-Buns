"""Login Vault (SOP - Login Vault Module)."""
import time

import pytest

from app import vault
from tests.conftest import login
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

V = "/api/vault"
PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQ"
       "DwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
SECRETS: dict[str, str] = {}  # email -> authenticator key, for codes in the tests


def code(email: str) -> str:
    return vault.totp_at(SECRETS[email], int(time.time() // 30))


def open_vault(client, h, email):
    """Set up two-step sign-in (first time) and open the vault."""
    st = client.get(f"{V}/status", headers=h).json()
    if not st["two_step_on"]:
        r = client.post(f"{V}/two-step/start", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["qr"].startswith("<svg") and r.json()["uri"].startswith("otpauth://")
        SECRETS[email] = r.json()["key"].replace(" ", "")
        r = client.post(f"{V}/two-step/confirm", headers=h, json={"code": code(email)})
        assert r.status_code == 200, r.text
    else:
        r = client.post(f"{V}/unlock", headers=h, json={"code": code(email)})
        assert r.status_code == 200, r.text
    return h


@pytest.fixture()
def shop(client, auth):
    """Kensington with the vault on: an owner, two managers, two staff; plus Red Deer."""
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
                                   ("other", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
        s[key + "_email"] = email
    people = client.get("/api/people", headers=auth).json()
    s["ids"] = {p["email"]: p["id"] for p in people}
    for key in ("owner", "mgr", "mgr2", "staff", "sup", "other"):
        open_vault(client, s[key], s[key + "_email"])
    open_vault(client, auth, "owner@example.com")
    return s


def entry(client, h, loc, **kw):
    body = {"location_id": loc, "category": "Delivery platforms", "name": "Uber Eats tablet",
            "level": "staff", "username": "kensington@example.com", "password": "Tablet-Pass-1",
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


# ----- set-up and opening the vault -----
def test_vault_needs_two_step_and_a_code(client, auth):
    a = add(client, auth)
    turn_on(client, auth, a["id"], module="login_vault")
    st = client.get(f"{V}/status", headers=auth).json()
    assert st["key_ready"] and not st["two_step_on"] and not st["open"]
    assert [l["id"] for l in st["locations"]] == [a["id"]]
    r = client.get(f"{V}/overview?location_id={a['id']}", headers=auth)
    assert r.status_code == 423
    start = client.post(f"{V}/two-step/start", headers=auth).json()
    SECRETS["owner@example.com"] = start["key"].replace(" ", "")
    assert client.post(f"{V}/two-step/confirm", headers=auth, json={"code": "000000"}).status_code == 403
    assert client.post(f"{V}/two-step/confirm", headers=auth,
                       json={"code": code("owner@example.com")}).status_code == 200
    assert client.get(f"{V}/overview?location_id={a['id']}", headers=auth).status_code == 200
    client.post(f"{V}/lock", headers=auth)
    assert client.get(f"{V}/overview?location_id={a['id']}", headers=auth).status_code == 423
    # Already set up: it cannot be replaced without an admin reset.
    assert client.post(f"{V}/two-step/start", headers=auth).status_code == 409


def test_wrong_codes_lock_the_vault_and_alert_the_owner(client, shop):
    h = shop["staff"]
    client.post(f"{V}/lock", headers=h)
    for _ in range(vault.MAX_CODE_TRIES - 1):
        assert client.post(f"{V}/unlock", headers=h, json={"code": "123456"}).status_code == 403
    r = client.post(f"{V}/unlock", headers=h, json={"code": "123456"})
    assert r.status_code == 403 and "locked" in r.json()["detail"]
    r = client.post(f"{V}/unlock", headers=h, json={"code": code(shop["staff_email"])})
    assert r.status_code == 429
    msgs = [a["message"] for a in client.get(f"{V}/alerts?location_id={shop['a']}",
                                             headers=shop["owner"]).json()]
    assert any("wrong codes" in m and "Sam" in m for m in msgs)
    # The admin resets a lost phone; the person sets it up again.
    r = client.post(f"{V}/reset-two-step/{shop['ids'][shop['staff_email']]}", headers=shop["admin"])
    assert r.status_code == 200
    st = client.get(f"{V}/status", headers=h).json()
    assert not st["two_step_on"] and st["locked_minutes"] == 0


def test_vault_is_only_where_it_is_turned_on(client, shop):
    h = shop["other"]  # Red Deer manager
    assert client.get(f"{V}/overview?location_id={shop['a']}", headers=h).status_code == 404
    turn_on(client, shop["admin"], shop["b"], on=False, module="login_vault")
    assert client.get(f"{V}/overview?location_id={shop['b']}", headers=h).status_code == 404


# ----- access levels (SOP section 5) -----
def test_who_sees_what(client, shop):
    a, o, m, st = shop["a"], shop["owner"], shop["mgr"], shop["staff"]
    sam = shop["ids"][shop["staff_email"]]
    entry(client, o, a, name="Online banking", category="Banking", level="owner")
    entry(client, m, a, name="MYR back office", category="POS", level="manager")
    entry(client, m, a, name="Uber Eats tablet", level="staff", staff_ids=[sam])
    entry(client, m, a, name="DoorDash tablet", level="staff")
    assert names(client, o, a) == ["DoorDash tablet", "MYR back office", "Online banking",
                                   "Uber Eats tablet"]
    assert names(client, m, a) == ["DoorDash tablet", "MYR back office", "Uber Eats tablet"]
    assert names(client, st, a) == ["Uber Eats tablet"]       # only what is assigned
    assert names(client, shop["sup"], a) == []                # supervisors: like staff
    assert names(client, shop["admin"], a) == []              # Corporate: only what is shared
    # Staff cannot add or change logins.
    body = {"location_id": a, "category": "POS", "name": "X"}
    assert client.post(f"{V}/entries", headers=st, json=body).status_code == 403


def test_reveal_copy_and_codes(client, shop):
    a, o, m, st = shop["a"], shop["owner"], shop["mgr"], shop["staff"]
    sam = shop["ids"][shop["staff_email"]]
    tab = entry(client, m, a, staff_ids=[sam])
    bank = entry(client, o, a, name="Online banking", category="Banking", level="owner",
                 password="Bank-Secret-99")
    assert tab["has_password"] and "password" not in tab and "secret" not in tab
    r = reveal(client, st, tab["id"])
    assert r.status_code == 200 and r.json()["value"] == "Tablet-Pass-1"
    assert r.headers["cache-control"] == "no-store"
    assert client.post(f"{V}/entries/{tab['id']}/secret", headers=st,
                       json={"action": "copy"}).json()["value"] == "Tablet-Pass-1"
    # Owner only: a fresh code every time.
    assert reveal(client, o, bank["id"]).status_code == 428
    assert reveal(client, o, bank["id"], code="000000").status_code == 403
    r = reveal(client, o, bank["id"], code=code(shop["owner_email"]))
    assert r.json()["value"] == "Bank-Secret-99"
    # Managers do not see owner-only logins at all.
    assert reveal(client, m, bank["id"], code=code(shop["mgr_email"])).status_code == 404
    log = client.get("/api/audit", headers=shop["admin"]).json()
    text = str(log)
    assert "Tablet-Pass-1" not in text and "Bank-Secret-99" not in text
    sums = [x["summary"] for x in log]
    assert any(s.startswith("Revealed the password of Uber Eats tablet") for s in sums)
    assert any(s.startswith("Copied the password of Uber Eats tablet") for s in sums)
    act = client.get(f"{V}/activity?location_id={a}", headers=o).json()
    assert any("Revealed the password of Online banking" in x["summary"] for x in act)
    assert client.get(f"{V}/activity?location_id={a}", headers=m).status_code == 403


def test_saved_encrypted_not_readable_in_the_database(client, shop):
    from app.db import SessionLocal
    from app.models import VaultEntry
    e = entry(client, shop["mgr"], shop["a"])
    with SessionLocal() as db:
        row = db.get(VaultEntry, e["id"])
        assert row.secret.startswith("v1:") and "Tablet-Pass-1" not in row.secret
        # Bound to its own login: copying it to another login does not work.
        with pytest.raises(vault.VaultKeyError):
            vault.unseal(row.secret, vault.secret_aad("another-id", "password"))


def test_managers_cannot_lower_levels_or_touch_owner_logins(client, shop):
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    e = entry(client, m, a, name="MYR back office", category="POS", level="manager")
    base = {"location_id": a, "category": "POS", "name": "MYR back office"}
    r = client.put(f"{V}/entries/{e['id']}", headers=m, json={**base, "level": "staff"})
    assert r.status_code == 403 and "lower" in r.json()["detail"]
    assert client.put(f"{V}/entries/{e['id']}", headers=o, json={**base, "level": "staff"}).status_code == 200
    bank = entry(client, o, a, name="Online banking", category="Banking", level="owner")
    assert client.put(f"{V}/entries/{bank['id']}", headers=m,
                      json={**base, "name": "Online banking", "level": "owner"}).status_code == 404
    # Only the owner stores an authenticator key.
    r = client.put(f"{V}/entries/{e['id']}", headers=m, json={**base, "level": "staff",
                                                              "otp_secret": "JBSWY3DPEHPK3PXP"})
    assert r.status_code == 403


def test_owner_access_control(client, shop):
    a, o, m, m2 = shop["a"], shop["owner"], shop["mgr"], shop["mgr2"]
    mia = shop["ids"][shop["mgr2_email"]]
    sam = shop["ids"][shop["staff_email"]]
    e = entry(client, m, a, name="GFS ordering portal", category="Vendors", level="manager")
    # Only named managers.
    r = client.put(f"{V}/entries/{e['id']}/access", headers=o, json={"manager_ids": [mia]})
    assert r.status_code == 200
    assert names(client, m, a) == [] and names(client, m2, a) == ["GFS ordering portal"]
    # Switched off for managers.
    client.put(f"{V}/entries/{e['id']}/access", headers=o, json={"managers_on": False})
    assert names(client, m2, a) == []
    assert client.put(f"{V}/entries/{e['id']}/access", headers=m2, json={"managers_on": True}).status_code == 404
    # Managers may not assign staff when the owner blocks it.
    t = entry(client, m, a, name="DoorDash tablet")
    client.put(f"{V}/entries/{t['id']}/access", headers=o, json={"managers_can_assign": False})
    r = client.put(f"{V}/entries/{t['id']}/staff", headers=m, json={"staff_ids": [sam]})
    assert r.status_code == 403
    assert client.put(f"{V}/entries/{t['id']}/staff", headers=o, json={"staff_ids": [sam]}).status_code == 200
    assert names(client, shop["staff"], a) == ["DoorDash tablet"]
    # A whole category at once, and sharing with Corporate.
    r = client.post(f"{V}/access/category", headers=o, json={
        "location_id": a, "category": "Delivery platforms", "shared_with_corporate": True})
    assert r.json()["changed"] == 1
    assert names(client, shop["admin"], a) == ["DoorDash tablet"]
    assert reveal(client, shop["admin"], t["id"]).json()["value"] == "Tablet-Pass-1"
    # Staff can only be given "Assigned staff" logins.
    r = client.put(f"{V}/entries/{e['id']}/staff", headers=o, json={"staff_ids": [sam]})
    assert r.status_code == 422
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("DoorDash tablet" in x and "given to Sam" in x for x in msgs)


def test_password_change_history_and_alerts(client, shop):
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    e = entry(client, m, a, name="MYR back office", category="POS", level="manager",
              password="Old-Pass-1")
    base = {"location_id": a, "category": "POS", "name": "MYR back office", "level": "manager"}
    assert client.put(f"{V}/entries/{e['id']}", headers=m, json=base).status_code == 200
    assert client.get(f"{V}/entries/{e['id']}/history", headers=m).json() == []  # unchanged
    client.put(f"{V}/entries/{e['id']}", headers=m, json={**base, "password": "New-Pass-2"})
    hist = client.get(f"{V}/entries/{e['id']}/history", headers=m).json()
    assert len(hist) == 1 and "secret" not in hist[0]
    assert reveal(client, m, e["id"]).json()["value"] == "New-Pass-2"
    assert reveal(client, m, e["id"], history_id=hist[0]["id"]).json()["value"] == "Old-Pass-1"
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("password of MYR back office" in x and "changed" in x for x in msgs)
    log = str(client.get("/api/audit", headers=shop["admin"]).json())
    assert "Old-Pass-1" not in log and "New-Pass-2" not in log and "(changed)" in log


def test_authenticator_codes_in_the_vault(client, shop):
    a, o = shop["a"], shop["owner"]
    seed = "JBSWY3DPEHPK3PXP"
    e = entry(client, o, a, name="DoorDash manager portal", level="manager",
              otp_secret=f"otpauth://totp/DoorDash:me?secret={seed}&issuer=DoorDash",
              otp_note="Codes go to the owner's phone")
    assert e["has_otp"]
    r = reveal(client, shop["mgr"], e["id"], field="otp")
    assert r.json()["value"] == vault.totp_at(seed, int(time.time() // 30))
    assert 0 < r.json()["seconds"] <= 30
    bad = client.post(f"{V}/entries", headers=o, json={
        "location_id": a, "category": "POS", "name": "X", "otp_secret": "not a key!"})
    assert bad.status_code == 422


def test_turn_off_and_delete(client, shop):
    a, o, m, st = shop["a"], shop["owner"], shop["mgr"], shop["staff"]
    sam = shop["ids"][shop["staff_email"]]
    e = entry(client, m, a, staff_ids=[sam])
    assert client.post(f"{V}/entries/{e['id']}/deactivate", headers=m).status_code == 200
    assert names(client, st, a) == []
    assert reveal(client, m, e["id"]).status_code == 409
    assert client.delete(f"{V}/entries/{e['id']}?confirm=Uber Eats tablet", headers=m).status_code == 403
    assert client.delete(f"{V}/entries/{e['id']}?confirm=wrong", headers=o).status_code == 422
    assert client.delete(f"{V}/entries/{e['id']}?confirm=uber eats  TABLET", headers=o).status_code == 200
    assert names(client, o, a) == []
    assert any("for good" in x["summary"] for x in client.get(f"{V}/activity?location_id={a}",
                                                              headers=o).json())


def test_export_has_no_passwords(client, shop):
    a, o = shop["a"], shop["owner"]
    entry(client, o, a, password="Do-Not-Export-1", notes="=HYPERLINK(1)",
          otp_secret="JBSWY3DPEHPK3PXP")
    r = client.get(f"{V}/export.csv?location_id={a}", headers=o)
    assert r.status_code == 200 and "Do-Not-Export-1" not in r.text
    assert "JBSWY3DPEHPK3PXP" not in r.text and "'=HYPERLINK(1)" in r.text
    assert "Uber Eats tablet" in r.text
    assert client.get(f"{V}/export.csv?location_id={a}", headers=shop["staff"]).status_code == 403


def test_photos_stay_in_the_vault(client, shop):
    a, m = shop["a"], shop["mgr"]
    pid = client.post(f"{V}/photos", headers=m, json={"location_id": a, "data_url": PNG}).json()["id"]
    e = entry(client, m, a, name="Debit machine", category="Payments", photo_id=pid)
    assert client.get(f"{V}/entries/{e['id']}/photo", headers=m).status_code == 200
    assert client.get(f"/api/photos/{pid}", headers=m).status_code == 404  # not via Cash Out
    assert client.get(f"{V}/entries/{e['id']}/photo", headers=shop["staff"]).status_code == 404


def test_starter_set(client, shop):
    a = shop["a"]
    r = client.post(f"{V}/starter", headers=shop["admin"], json={"location_id": a})
    assert r.json()["added"] == len(vault.STARTER)
    assert client.post(f"{V}/starter", headers=shop["admin"], json={"location_id": a}).json()["added"] == 0
    o = names(client, shop["owner"], a)
    assert "Online banking" in o and "Gift card activation code" in o
    assert "Online banking" not in names(client, shop["mgr"], a)
    assert names(client, shop["admin"], a) == []  # blank and not shared
    assert client.post(f"{V}/starter", headers=shop["staff"], json={"location_id": a}).status_code == 403


# ----- emergency access (SOP 15.4) -----
def test_emergency_access(client, shop):
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    bank = entry(client, o, a, name="Online banking", category="Banking", level="owner",
                 password="Bank-Secret-99")
    assert client.put(f"{V}/settings/{a}", headers=m, json={}).status_code == 403
    r = client.put(f"{V}/settings/{a}", headers=o, json={
        "emergency_user_id": shop["ids"][shop["mgr_email"]]})
    assert r.status_code == 200
    ov = client.get(f"{V}/overview?location_id={a}", headers=m).json()
    em = [e for e in ov["entries"] if e["emergency"]]
    assert ov["emergency"] and [e["name"] for e in em] == ["Online banking"]
    assert "username" not in em[0]
    r = reveal(client, m, bank["id"], code=code(shop["mgr_email"]))
    assert r.status_code == 422  # a reason is needed
    r = reveal(client, m, bank["id"], code=code(shop["mgr_email"]), reason="Owner on a plane")
    assert r.json()["value"] == "Bank-Secret-99"
    assert reveal(client, shop["mgr2"], bank["id"], code=code(shop["mgr2_email"]),
                  reason="Not me").status_code == 404
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any(x.startswith("Emergency access: Mgr opened Online banking") for x in msgs)
    assert not any("Emergency" in x["message"] for x in
                   client.get(f"{V}/alerts?location_id={a}", headers=m).json())


# ----- someone leaves (SOP section 11) -----
def test_turning_off_an_account_starts_the_leaving_checklist(client, shop):
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    sam = shop["ids"][shop["staff_email"]]
    tab = entry(client, m, a, staff_ids=[sam], verification_holder="Sam's phone")
    entry(client, m, a, name="MYR back office", category="POS", level="manager")
    r = client.patch(f"/api/people/{sam}", headers=shop["admin"], json={"active": False})
    assert r.status_code == 200
    lv = client.get(f"{V}/leavers?location_id={a}", headers=m).json()
    assert len(lv) == 1 and lv[0]["person_name"] == "Sam" and not lv[0]["done_at"]
    assert [(i["entry_name"], i["check_verification"]) for i in lv[0]["items"]] == \
        [("Uber Eats tablet", True)]
    # The assignment ended at once.
    ov = client.get(f"{V}/overview?location_id={a}", headers=o).json()
    assert [e["staff"] for e in ov["entries"] if e["name"] == "Uber Eats tablet"] == [[]]
    # Changing the password ticks it off and finishes the checklist.
    base = {"location_id": a, "category": "Delivery platforms", "name": "Uber Eats tablet",
            "level": "staff", "password": "Fresh-Pass-3"}
    client.put(f"{V}/entries/{tab['id']}", headers=m, json=base)
    lv = client.get(f"{V}/leavers?location_id={a}", headers=m).json()
    assert lv[0]["done_at"] and lv[0]["items"][0]["status"] == "done"


def test_manual_leaving_checklist_and_late_alert(client, shop):
    from app.db import SessionLocal
    from app.models import VaultLeaver
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    mia = shop["ids"][shop["mgr2_email"]]
    entry(client, m, a, name="MYR back office", category="POS", level="manager")
    r = client.post(f"{V}/leavers", headers=m, json={"location_id": a, "person_id": mia,
                                                     "reason": "Moved to Red Deer"})
    assert r.json()["made"] == 1
    lv = client.get(f"{V}/leavers?location_id={a}", headers=o).json()[0]
    item = lv["items"][0]
    r = client.put(f"{V}/leaver-items/{item['id']}", headers=m, json={"status": "not_needed"})
    assert r.status_code == 422
    with SessionLocal() as db:
        db.get(VaultLeaver, lv["id"]).due_at = vault.utcnow().replace(year=2020)
        db.commit()
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=o).json()]
    assert any("leaving checklist for Mia" in x and "not finished" in x for x in msgs)
    r = client.put(f"{V}/leaver-items/{item['id']}", headers=m,
                   json={"status": "not_needed", "note": "She never used it"})
    assert r.json()["done_at"]
    # Removing a location from someone also starts one.
    entry(client, o, a, name="Location email", category="Email", level="manager")
    r = client.patch(f"/api/people/{shop['ids'][shop['mgr_email']]}", headers=shop["admin"],
                     json={"location_ids": [shop["b"]]})
    assert r.status_code == 200
    names_ = [x["person_name"] for x in client.get(f"{V}/leavers?location_id={a}", headers=o).json()]
    assert "Mgr" in names_


# ----- reminders, contacts, devices -----
def test_reminders_and_renewals(client, shop):
    from app.db import SessionLocal
    from app.models import VaultEntry
    a, o, m = shop["a"], shop["owner"], shop["mgr"]
    e = entry(client, m, a, name="Internet: router", category="Network and security",
              level="manager", remind_months=6, renews_on="2026-01-15")
    with SessionLocal() as db:
        db.get(VaultEntry, e["id"]).password_changed_at = vault.utcnow().replace(year=2024)
        db.commit()
    msgs = [x["message"] for x in client.get(f"{V}/alerts?location_id={a}", headers=m).json()]
    assert any(x.startswith("Password change reminder: Internet: router") for x in msgs)
    assert any(x.startswith("Renewal: Internet: router") for x in msgs)
    before = len(msgs)
    assert len(client.get(f"{V}/alerts?location_id={a}", headers=m).json()) == before  # once
    ov = client.get(f"{V}/overview?location_id={a}", headers=m).json()
    assert ov["alerts_unread"] >= 2
    client.post(f"{V}/alerts/read", headers=m, json={"location_id": a})
    assert client.get(f"{V}/overview?location_id={a}", headers=m).json()["alerts_unread"] == 0
    assert client.get(f"{V}/alerts?location_id={a}", headers=shop["staff"]).json() == []


def test_service_contacts(client, shop):
    a, b, o, adm = shop["a"], shop["b"], shop["owner"], shop["admin"]
    base = {"location_id": a, "problem": "HVAC", "company": "Cool Air Ltd", "phone": "403-555-0199"}
    assert client.post(f"{V}/contacts", headers=o, json={**base, "scope": "brand"}).status_code == 403
    assert client.post(f"{V}/contacts", headers=adm, json={**base, "scope": "brand"}).status_code == 200
    assert client.post(f"{V}/contacts", headers=adm, json={**base, "scope": "location"}).status_code == 403
    client.post(f"{V}/contacts", headers=adm, json={**base, "scope": "brand", "problem": "Plumber",
                                                    "company": "Pipes Inc"})
    r = client.post(f"{V}/contacts", headers=o, json={**base, "company": "Local Heat Co"})
    assert r.status_code == 200
    rows = client.get(f"{V}/contacts?location_id={a}", headers=shop["mgr"]).json()["contacts"]
    assert [(c["company"], c["overridden"]) for c in rows] == \
        [("Local Heat Co", False), ("Cool Air Ltd", True), ("Pipes Inc", False)]
    other = client.get(f"{V}/contacts?location_id={b}", headers=shop["other"]).json()["contacts"]
    assert sorted(c["company"] for c in other) == ["Cool Air Ltd", "Pipes Inc"]
    assert client.get(f"{V}/contacts?location_id={a}", headers=shop["staff"]).status_code == 403
    client.put(f"{V}/settings/{a}", headers=o, json={"staff_see_contacts": True})
    assert client.get(f"{V}/contacts?location_id={a}", headers=shop["staff"]).status_code == 200


def test_devices(client, shop):
    a, m = shop["a"], shop["mgr"]
    e = entry(client, m, a, name="Debit machine", category="Payments")
    r = client.post(f"{V}/devices", headers=m, json={
        "location_id": a, "kind": "Debit terminal", "name": "Front counter terminal",
        "model": "Move/5000", "serial": "SN123", "place": "Front counter", "entry_ids": [e["id"]]})
    assert r.status_code == 200 and r.json()["entries"][0]["name"] == "Debit machine"
    assert client.get(f"{V}/devices?location_id={a}", headers=shop["staff"]).status_code == 403
    assert len(client.get(f"{V}/devices?location_id={a}", headers=m).json()["devices"]) == 1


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


def test_totp_matches_the_standard():
    # RFC 6238 test secret "12345678901234567890" at 59 seconds -> 287082 (6 digits).
    import base64
    seed = base64.b32encode(b"12345678901234567890").decode()
    assert vault.totp_at(seed, 59 // 30) == "287082"
    assert vault.clean_totp_secret("jbsw y3dp ehpk 3pxp") == "JBSWY3DPEHPK3PXP"
    assert vault.clean_totp_secret("hello") == ""
