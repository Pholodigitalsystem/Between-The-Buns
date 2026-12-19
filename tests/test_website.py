"""The public website (/site) and its "Book a demo" form."""
from tests.test_phase1 import person
from tests.test_portal import add


def test_the_website_page_and_its_industries(client):
    r = client.get("/site/")
    assert r.status_code == 200 and "OneNetSolution" in r.text and "Book a demo" in r.text
    j = client.get("/api/public/site").json()          # no sign-in needed
    names = {i["name"]: i["ready"] for i in j["industries"]}
    assert j["platform"] == "OneNetSolution" and len(names) >= 50
    assert names["Restaurants"] is True and names["Banks"] is False


def test_book_a_demo_reaches_the_master_admin_only(client, auth):
    form = {"name": "Pat Example", "business": "Example Cafe", "email": "Pat@Example.com", "phone": "555-0100",
            "industry": "Coffee Shops", "locations": "2-5", "plan": "Growth", "message": "Hello"}
    assert client.post("/api/public/enquiries", json=form).json() == {"ok": True}
    rows = client.get("/api/enquiries", headers=auth).json()["enquiries"]
    assert len(rows) == 1 and rows[0]["email"] == "pat@example.com" and rows[0]["status"] == "new"
    r = client.put(f"/api/enquiries/{rows[0]['id']}", headers=auth, json={"status": "contacted"})
    assert r.status_code == 200 and r.json()["status"] == "contacted"
    assert client.put(f"/api/enquiries/{rows[0]['id']}", headers=auth, json={"status": "x"}).status_code == 422
    # nobody else sees them
    assert client.get("/api/enquiries").status_code == 401
    a = add(client, auth)
    owner = person(client, auth, "owner", "own@example.com", [a["id"]])
    assert client.get("/api/enquiries", headers=owner).status_code == 403


def test_bad_requests_robots_and_floods(client, auth):
    bad = client.post("/api/public/enquiries", json={"name": "", "email": "a@b.co"})
    assert bad.status_code == 422
    assert client.post("/api/public/enquiries", json={"name": "A", "email": "not-an-email"}).status_code == 422
    # a robot fills in the hidden box: it is thanked and nothing is kept
    assert client.post("/api/public/enquiries", json={"name": "Bot", "email": "b@b.co", "website": "x"}).json() == {"ok": True}
    assert client.get("/api/enquiries", headers=auth).json()["enquiries"] == []
    for i in range(5):
        assert client.post("/api/public/enquiries", json={"name": f"P{i}", "email": "p@p.co"}).status_code == 200
    assert client.post("/api/public/enquiries", json={"name": "P6", "email": "p@p.co"}).status_code == 429
    assert len(client.get("/api/enquiries", headers=auth).json()["enquiries"]) == 5
