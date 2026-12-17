import subprocess
import sys
from pathlib import Path

from tests.conftest import OWNER, login

LOC = {"name": "Kensington", "city": "Calgary", "province": "AB", "address": "1201 Kensington Rd NW",
       "postal_code": "t2n3p8", "phone": "403-555-0123", "contact_name": "Sam Lee",
       "contact_email": "Sam@Example.com", "status": "open", "notes": ""}


def brand_id(client, auth, name="Between the Buns"):
    """The id of the brand with this name (made if needed)."""
    for b in client.get("/api/brands", headers=auth).json():
        if b["name"] == name:
            return b["id"]
    r = client.post("/api/brands", headers=auth, json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def add(client, auth, **changes):
    r = client.post("/api/locations", headers=auth,
                    json={**LOC, "brand_id": brand_id(client, auth), "brand_id": brand_id(client, auth), **changes})
    assert r.status_code == 200, r.text
    return r.json()


# ----- start-up and sign in -----

def test_first_admin_is_made_from_settings(client):
    assert client.get("/api/health").json() == {"ok": True, "platform": "Restaurant Digital System",
                                                "admin_ready": True, "setup_problem": ""}
    h = login(client, "OWNER@example.com")  # email is not case sensitive
    me = client.get("/api/auth/me", headers=h).json()
    assert me["email"] == "owner@example.com" and me["name"] == "Owner"


def test_first_admin_is_made_only_once(client):
    from app.main import create_first_admin
    assert create_first_admin() == "exists"


def test_forgotten_password_reset_from_settings(client, monkeypatch):
    import app.main as main
    auth = login(client)
    client.post("/api/auth/password", headers=auth,
                json={"current_password": OWNER[1], "new_password": "forgotten-password-1"})
    monkeypatch.setattr(main, "ADMIN_RESET_PASSWORD", True)
    monkeypatch.setattr(main, "ADMIN_PASSWORD", "brand-new-password-1")
    assert main.create_first_admin() == "reset"
    assert main.create_first_admin() == "exists"  # nothing more on the next start
    login(client, OWNER[0], "brand-new-password-1")
    monkeypatch.setattr(main, "ADMIN_EMAIL", "nobody@example.com")
    assert main.create_first_admin() == "no_such_admin"


def test_pages_are_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Restaurant Digital System" in r.text
    assert client.get("/app.js").status_code == 200
    assert client.get("/styles.css").status_code == 200


def test_signed_out_is_refused(client):
    assert client.get("/api/locations").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.get("/api/locations", headers=bad).status_code == 401


def test_wrong_password_and_lockout(client):
    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": OWNER[0], "password": "wrong-password"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": OWNER[0], "password": OWNER[1]})
    assert r.status_code == 429 and "Try again" in r.json()["detail"]


def test_logout_ends_only_that_sign_in(client):
    a, b = login(client), login(client)
    assert client.post("/api/auth/logout", headers=a).status_code == 200
    assert client.get("/api/auth/me", headers=a).status_code == 401
    assert client.get("/api/auth/me", headers=b).status_code == 200


def test_change_own_password(client, auth):
    r = client.post("/api/auth/password", headers=auth,
                    json={"current_password": "wrong", "new_password": "another-password-1"})
    assert r.status_code == 422
    r = client.post("/api/auth/password", headers=auth,
                    json={"current_password": OWNER[1], "new_password": "short"})
    assert r.status_code == 422 and "10 characters" in r.json()["detail"]
    r = client.post("/api/auth/password", headers=auth,
                    json={"current_password": OWNER[1], "new_password": "another-password-1"})
    assert r.status_code == 200
    login(client, OWNER[0], "another-password-1")


# ----- locations -----

def test_add_and_list_location(client, auth):
    loc = add(client, auth)
    assert loc["phone"] == "(403) 555-0123"
    assert loc["postal_code"] == "T2N 3P8"
    assert loc["contact_email"] == "sam@example.com"
    rows = client.get("/api/locations", headers=auth).json()
    assert [r["name"] for r in rows] == ["Kensington"]
    assert client.get(f"/api/locations/{loc['id']}", headers=auth).json()["city"] == "Calgary"


def test_location_needs_the_main_details(client, auth):
    for field, expect in [("name", "Location name"), ("city", "City or town"),
                          ("address", "Address"), ("contact_name", "Contact name")]:
        r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), field: "  "})
        assert r.status_code == 422 and expect in r.json()["detail"], r.text
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "phone": "555-0123"})
    assert r.status_code == 422 and "10 digits" in r.json()["detail"]
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "contact_email": "sam@"})
    assert r.status_code == 422 and "valid email" in r.json()["detail"]
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "postal_code": "12345"})
    assert r.status_code == 422 and "Postal code" in r.json()["detail"]
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "province": "XX"})
    assert r.status_code == 422
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "status": "gone"})
    assert r.status_code == 422
    body = {k: v for k, v in LOC.items() if k != "phone"} | {"brand_id": brand_id(client, auth)}
    r = client.post("/api/locations", headers=auth, json=body)
    assert r.status_code == 422 and "Phone is required" in r.json()["detail"]
    assert client.get("/api/locations", headers=auth).json() == []


def test_no_two_locations_with_the_same_name(client, auth):
    add(client, auth)
    r = client.post("/api/locations", headers=auth, json={**LOC, "brand_id": brand_id(client, auth), "name": "kensington"})
    assert r.status_code == 409


def test_edit_location_is_logged(client, auth):
    loc = add(client, auth)
    r = client.put(f"/api/locations/{loc['id']}", headers=auth,
                   json={**LOC, "brand_id": brand_id(client, auth), "phone": "(587) 555-0199 ext 4", "status": "temporarily_closed"})
    assert r.status_code == 200
    assert r.json()["phone"] == "(587) 555-0199 ext. 4"
    log = client.get("/api/audit", headers=auth).json()
    change = next(e for e in log if e["action"] == "update")
    assert change["old"] == {"phone": "(403) 555-0123", "status": "open"}
    assert change["new"]["status"] == "temporarily_closed"
    assert change["admin_name"] == "Owner"


def test_archive_and_restore(client, auth):
    loc = add(client, auth)
    assert client.post(f"/api/locations/{loc['id']}/archive", headers=auth).status_code == 200
    assert client.get("/api/locations", headers=auth).json() == []
    archived = client.get("/api/locations?archived=true", headers=auth).json()
    assert [a["id"] for a in archived] == [loc["id"]]
    # archived ones cannot be edited, and their name can be used again
    assert client.put(f"/api/locations/{loc['id']}", headers=auth, json={**LOC, "brand_id": brand_id(client, auth)}).status_code == 409
    other = add(client, auth)
    r = client.post(f"/api/locations/{loc['id']}/restore", headers=auth)
    assert r.status_code == 409  # two active locations with the same name
    client.post(f"/api/locations/{other['id']}/archive", headers=auth)
    assert client.post(f"/api/locations/{loc['id']}/restore", headers=auth).status_code == 200
    assert [r["id"] for r in client.get("/api/locations", headers=auth).json()] == [loc["id"]]


def test_search_and_status_filter(client, auth):
    add(client, auth)
    add(client, auth, name="Red Deer South", city="Red Deer", contact_name="Pat Kim",
        contact_email="pat@example.com", status="coming_soon")
    names = lambda q: [r["name"] for r in client.get("/api/locations" + q, headers=auth).json()]
    assert names("?q=red deer") == ["Red Deer South"]
    assert names("?q=sam") == ["Kensington"]
    assert names("?status=coming_soon") == ["Red Deer South"]
    assert sorted(names("")) == ["Kensington", "Red Deer South"]


def test_export_csv(client, auth):
    add(client, auth, notes="Drive-thru")
    r = client.get("/api/locations/export.csv", headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("Brand,Location,City or town,Province,Address")
    assert "Between the Buns,Kensington,Calgary,AB" in lines[1] and "Drive-thru" in lines[1]


def test_unknown_location(client, auth):
    assert client.get("/api/locations/nope", headers=auth).status_code == 404


# ----- people -----

def test_add_admin_and_turn_off(client, auth):
    r = client.post("/api/people", headers=auth, json={
        "name": "Jo", "email": "jo@example.com", "role": "admin", "password": "jo-password-123"})
    assert r.status_code == 200
    jo_id = r.json()["id"]
    assert client.post("/api/people", headers=auth, json={
        "name": "Jo 2", "email": "JO@example.com", "role": "admin",
        "password": "jo-password-123"}).status_code == 409
    assert client.post("/api/people", headers=auth, json={
        "name": "Al", "email": "al@example.com", "role": "admin",
        "password": "short"}).status_code == 422
    jo = login(client, "jo@example.com", "jo-password-123")
    assert client.get("/api/locations", headers=jo).status_code == 200

    me_id = client.get("/api/auth/me", headers=auth).json()["id"]
    assert client.patch(f"/api/people/{me_id}", headers=auth,
                        json={"active": False}).status_code == 422  # not yourself
    assert client.patch(f"/api/people/{jo_id}", headers=auth, json={"active": False}).status_code == 200
    assert client.get("/api/locations", headers=jo).status_code == 401  # signed out at once
    r = client.post("/api/auth/login", json={"email": "jo@example.com", "password": "jo-password-123"})
    assert r.status_code == 401

    client.patch(f"/api/people/{jo_id}", headers=auth,
                 json={"active": True, "password": "new-jo-password"})
    login(client, "jo@example.com", "new-jo-password")


def test_audit_never_holds_passwords(client, auth):
    client.post("/api/people", headers=auth, json={
        "name": "Jo", "email": "jo@example.com", "role": "staff", "password": "jo-password-123",
        "brand_id": brand_id(client, auth), "location_ids": [add(client, auth)["id"]]})
    jo_id = [a for a in client.get("/api/people", headers=auth).json()
             if a["email"] == "jo@example.com"][0]["id"]
    client.patch(f"/api/people/{jo_id}", headers=auth, json={"password": "secret-reset-999"})
    text = str(client.get("/api/audit", headers=auth).json())
    assert "jo-password-123" not in text and "secret-reset-999" not in text
    assert "password reset" in text
    assert "password_hash" not in str(client.get("/api/people", headers=auth).json())


# ----- Vercel -----

def _run(code: str, **env) -> str:
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True,
                         env={"PATH": "/usr/bin:/bin", **env}, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


CHECK_SITE = """
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as c:
    h = c.get('/api/health')
    print(h.status_code, h.json())
    print('locations', c.get('/api/locations').status_code, c.get('/api/locations').json())
    print('page', c.get('/').status_code)
"""


def test_vercel_without_a_database_still_shows_the_problem():
    out = _run(CHECK_SITE, VERCEL="1")
    assert "503" in out and "add a Postgres database (Neon)" in out
    assert "locations 503" in out and "page 200" in out


def test_short_admin_password_is_explained_not_a_crash(tmp_path):
    out = _run(CHECK_SITE, DATABASE_URL=f"sqlite:///{tmp_path}/t.db", ADMIN_EMAIL="a@example.com",
               ADMIN_PASSWORD="short")
    assert "200" in out and "'admin_ready': False" in out and "10 characters" in out
    assert "locations 401" in out


def test_database_that_does_not_answer_hides_its_address():
    out = _run(CHECK_SITE, DATABASE_URL="postgresql://u:secretpw@127.0.0.1:1/db")
    assert "503" in out and "did not answer (OperationalError)" in out
    assert "secretpw" not in out and "127.0.0.1" not in out

def test_vercel_without_a_database_explains_what_to_do():
    root = Path(__file__).resolve().parent.parent
    code = "from app.db import init_db\ntry:\n    init_db()\nexcept RuntimeError as e:\n    print(e)"
    env = {"VERCEL": "1", "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True)
    assert "add a Postgres database (Neon)" in out.stdout, out.stderr
