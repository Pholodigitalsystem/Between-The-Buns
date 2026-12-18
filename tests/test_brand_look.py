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


def test_font_second_colour_tagline_and_cover(client, auth):
    loc = add(client, auth)
    own = person(client, auth, "owner", "own@example.com", [loc["id"]])
    staff = person(client, auth, "staff", "sam@example.com", [loc["id"]])
    look = client.get(LOOK, headers=own).json()
    assert look["font"] == "standard" and look["accent"] == "" and look["tagline"] == "" and look["cover_url"] is None
    assert look["fonts"]["playfair-display"] == "Elegant"
    body = {"colour": "#1a7f5a", "theme": "fresh", "font": "playfair-display", "accent": "#F4B428",
            "tagline": "  Fresh burgers,   made right  "}
    r = client.put(LOOK, headers=own, json=body).json()
    assert r["font"] == "playfair-display" and r["accent"] == "#f4b428" and r["tagline"] == "Fresh burgers, made right"
    for f in ("lora", "outfit"):   # the two newer fonts: Classic and Fresh
        assert client.put(LOOK, headers=own, json={**body, "font": f}).json()["font"] == f
    assert client.put(LOOK, headers=own, json=body).json()["font"] == "playfair-display"
    for bad in ({"font": "comic"}, {"accent": "gold"}, {"tagline": "x" * 121}):
        assert client.put(LOOK, headers=own, json={**body, **bad}).status_code == 422
    r = client.put(f"{LOOK}/cover", headers=own, json={"data_url": "data:image/png;base64," + PNG}).json()
    assert r["cover_url"] and client.get(r["cover_url"]).status_code == 200
    me = client.get("/api/auth/me", headers=staff).json()["brand"]
    assert me["font"] == "playfair-display" and me["tagline"] == "Fresh burgers, made right" and me["cover_url"]
    assert client.put(f"{LOOK}/cover", headers=staff, json={"data_url": "data:image/png;base64," + PNG}).status_code == 403
    assert client.delete(f"{LOOK}/cover", headers=own).json()["cover_url"] is None
    log = [e["summary"] for e in client.get("/api/audit", headers=auth).json()]
    assert "Changed the look of Between the Buns: colour, theme, font, second colour and tagline" in log
    assert "New cover photo for Between the Buns" in log


def test_a_brand_admin_uses_the_brand_look_page_too(client, auth):
    bid = brand_id(client, auth)
    r = client.post("/api/people", headers=auth, json={"name": "Bea", "email": "bea@example.com",
                                                       "role": "brand_admin", "brand_id": bid,
                                                       "password": "team-password-1"})
    assert r.status_code == 200, r.text
    from tests.conftest import login
    h = login(client, "bea@example.com", "team-password-1")
    assert client.put(LOOK, headers=h, json={"colour": "#123456", "theme": "bold"}).json()["theme"] == "bold"
