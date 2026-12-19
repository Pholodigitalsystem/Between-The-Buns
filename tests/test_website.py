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


def test_each_request_is_emailed_to_the_alert_address(client, auth, monkeypatch):
    from app.routers import enquiries
    sent = []
    monkeypatch.setattr(enquiries, "email_ready", lambda: True)
    monkeypatch.setattr(enquiries, "send_email", lambda to, subject, body, reply_to="": sent.append((to, subject, body, reply_to)))
    form = {"name": "Pat Example", "business": "Example Gym", "email": "pat@example.com",
            "industry": "Gyms and Fitness Centres", "plan": "Pro", "message": "Two sites"}
    assert client.post("/api/public/enquiries", json=form).json() == {"ok": True}
    to, subject, body, reply_to = sent[0]
    assert to == "info@onenetsolution.com" and subject == "New demo request: Pat Example (Example Gym)"
    assert "Gyms and Fitness Centres" in body and "Two sites" in body and reply_to == "pat@example.com"
    j = client.get("/api/enquiries", headers=auth).json()
    assert j["alert_email"] == "info@onenetsolution.com" and j["email_ready"] and j["enquiries"][0]["alert"] == "sent"
    # the master admin changes where alerts go
    assert client.put("/api/enquiries-alert", headers=auth, json={"email": "bad"}).status_code == 422
    assert client.put("/api/enquiries-alert", headers=auth, json={"email": "Sales@Example.com"}).json() == \
        {"alert_email": "sales@example.com"}
    assert client.post("/api/public/enquiries", json={**form, "name": "Sam"}).status_code == 200
    assert sent[-1][0] == "sales@example.com"
    # a failed send still keeps the request
    def boom(*a, **k):
        raise OSError("no server")
    monkeypatch.setattr(enquiries, "send_email", boom)
    assert client.post("/api/public/enquiries", json={**form, "name": "Lee"}).status_code == 200
    rows = {e["name"]: e["alert"] for e in client.get("/api/enquiries", headers=auth).json()["enquiries"]}
    assert rows == {"Pat Example": "sent", "Sam": "sent", "Lee": "failed"}
    a = add(client, auth)
    owner = person(client, auth, "owner", "own@example.com", [a["id"]])
    assert client.put("/api/enquiries-alert", headers=owner, json={"email": "x@example.com"}).status_code == 403


def test_no_email_until_it_is_set_up(client, auth, monkeypatch):
    from app.routers import enquiries
    monkeypatch.setattr(enquiries, "email_ready", lambda: False)
    assert client.post("/api/public/enquiries", json={"name": "Pat", "email": "p@example.com"}).status_code == 200
    j = client.get("/api/enquiries", headers=auth).json()
    assert not j["email_ready"] and j["enquiries"][0]["alert"] == "not set up"
