"""A brand's owner sets the portal's logo, colour and theme; nobody else at the brand can."""
from tests.test_phase1 import PNG, person
from tests.test_portal import add, brand_id

LOOK = "/api/brand-look"


def test_the_owner_sets_the_logo_colour_and_theme(client, auth):
    loc = add(client, auth)
    own = person(client, auth, "owner", "own@example.com", [loc["id"]])
    mgr = person(client, auth, "manager", "mgr@example.com", [loc["id"]])
    look = client.get(LOOK, headers=own).json()
    assert look["theme"] == "classic" and look["logo_url"] is None and "fresh" in look["themes"]
    for h in (mgr, auth):  # a manager cannot; an admin uses the Brands page
        assert client.put(LOOK, headers=h, json={"colour": "#123456", "theme": "bold"}).status_code == 403
    r = client.put(LOOK, headers=own, json={"colour": "#1A7F5A", "theme": "fresh"})
    assert r.status_code == 200 and r.json()["colour"] == "#1a7f5a" and r.json()["theme"] == "fresh"
    assert client.put(LOOK, headers=own, json={"colour": "green", "theme": "fresh"}).status_code == 422
    assert client.put(LOOK, headers=own, json={"colour": "#1a7f5a", "theme": "neon"}).status_code == 422
    # everyone at the brand sees it after sign-in
    me = client.get("/api/auth/me", headers=mgr).json()["brand"]
    assert me["colour"] == "#1a7f5a" and me["theme"] == "fresh"

    r = client.put(f"{LOOK}/logo", headers=own, json={"data_url": "data:image/png;base64," + PNG})
    assert r.status_code == 200 and r.json()["logo_url"]
    assert client.get(r.json()["logo_url"]).headers["content-type"] == "image/png"
    assert client.put(f"{LOOK}/logo", headers=own,
                      json={"data_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="}).status_code == 422
    assert client.put(f"{LOOK}/logo", headers=mgr, json={"data_url": "data:image/png;base64," + PNG}).status_code == 403
    assert client.delete(f"{LOOK}/logo", headers=own).json()["logo_url"] is None
    log = [e["summary"] for e in client.get("/api/audit", headers=auth).json()]
    assert "Changed the look of Between the Buns: colour and theme" in log
    assert "New logo for Between the Buns" in log and "Removed the logo of Between the Buns" in log


def test_admins_choose_the_theme_on_the_brand(client, auth):
    bid = brand_id(client, auth)
    b = client.get(f"/api/brands/{bid}", headers=auth).json()
    assert b["theme"] == "classic"
    body = {"name": b["name"], "colour": b["colour"], "notes": b["notes"], "theme": "soft"}
    assert client.put(f"/api/brands/{bid}", headers=auth, json=body).json()["theme"] == "soft"
    del body["theme"]   # not sent: kept
    assert client.put(f"/api/brands/{bid}", headers=auth, json=body).json()["theme"] == "soft"
    assert client.put(f"/api/brands/{bid}", headers=auth, json={**body, "theme": "x"}).status_code == 422
