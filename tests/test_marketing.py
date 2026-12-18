"""Marketing and Social Media (SOP - Marketing and Social Media Module)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import marketing as mk
from app.db import SessionLocal
from app.models import (AuditLog, MkCost, MkFile, MkPost, MkPromotion, MkRequest, Notice, SlMessage,
                        utcnow)
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

M = "/api/marketing"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300
PDF = b"%PDF-1.4\n" + b"0" * 200
TODAY = date.today()


def next_weekday(start: date, weekday: int) -> date:
    d = start + timedelta(days=1)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


@pytest.fixture()
def shop(client, auth):
    """Kensington (a) and Red Deer (b) with Marketing on. An owner and a manager at a, a staff
    member at a, a manager at b, and the social media team for the brand."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a, b):
        assert turn_on(client, auth, loc["id"], module="marketing").status_code == 200
    s = {"a": a["id"], "b": b["id"], "brand": a["brand_id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]]),
                                   ("team", "social_media", "social@example.com", [])]:
        s[key] = person(client, auth, role, email, locs)
    people = client.get("/api/people", headers=auth).json()
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in people}
    r = client.put(f"{M}/settings?brand_id={s['brand']}", headers=auth, json={
        **client.get(f"{M}/settings?brand_id={s['brand']}", headers=auth).json(),
        "emails": ["marketing@example.com"]})
    assert r.status_code == 200, r.text
    s["check"] = {i: True for i in r.json()["brand_check"]}
    return s


def brand(shop):
    return f"brand_id={shop['brand']}"


def promo(client, shop, **kw):
    body = {"name": "Double Smash Week", "ptype": "Limited-time offer",
            "start_date": (TODAY + timedelta(days=20)).isoformat(),
            "end_date": (TODAY + timedelta(days=27)).isoformat(),
            "offer": "Double smash for $9.99", "rules": "Dine-in and takeout", **kw}
    r = client.post(f"{M}/promotions?{brand(shop)}", headers=shop["admin"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


def upload(client, h, data=JPEG, kind="photo", scope="", name="photo.jpg"):
    r = client.post(f"{M}/files?kind={kind}&{scope}&name={name}", headers=h, content=data)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def kinds(user_id):
    with SessionLocal() as db:
        return [n.kind for n in db.scalars(select(Notice).where(Notice.user_id == user_id,
                                                                Notice.module == "marketing"))]


def corp(kind=None):
    with SessionLocal() as db:
        q = select(Notice).where(Notice.user_id.is_(None), Notice.module == "marketing")
        if kind:
            q = q.where(Notice.kind == kind)
        return [n.message for n in db.scalars(q.order_by(Notice.id))]


def test_the_social_media_team_works_for_the_whole_brand_in_marketing_only(client, shop):
    st = client.get(f"{M}/status", headers=shop["team"]).json()
    assert st["is_team"] and st["locations"] == [] and [b["id"] for b in st["brands"]] == [shop["brand"]]
    home = client.get(f"{M}/home?{brand(shop)}", headers=shop["team"]).json()
    assert home["role"] == "social" and home["can"]["make_posts"] and not home["can"]["plan"]
    assert len(home["locations"]) == 2
    # no other module, and no location view
    tm = client.get("/api/task-management", headers=shop["team"]).json()
    assert {m["key"] for l in tm.get("locations", []) for m in l.get("modules", [])} <= {"marketing"}
    assert client.get(f"{M}/home?location_id={shop['a']}", headers=shop["team"]).status_code == 404
    assert client.get("/api/branding/status", headers=shop["team"]).json().get("locations", []) == []
    # a location person cannot work by brand
    assert client.get(f"{M}/home?{brand(shop)}", headers=shop["mgr"]).status_code == 404
    # the team is made without locations
    r = client.get("/api/people", headers=shop["admin"]).json()
    assert next(p for p in r if p["email"] == "social@example.com")["location_ids"] == []


def test_promotions_are_seen_once_published(client, shop):
    p = promo(client, shop)
    assert p["published"] is False
    cal = lambda h, q: client.get(f"{M}/calendar?start={TODAY}&end={TODAY + timedelta(days=90)}&{q}",
                                  headers=h).json()
    a = f"location_id={shop['a']}"
    assert cal(shop["mgr"], a)["promotions"] == []
    assert client.get(f"{M}/promotions/{p['id']}?{a}", headers=shop["mgr"]).status_code == 404
    # a blackout on the same dates is shown to Corporate as a clash
    promo(client, shop, kind="blackout", name="Stampede", offer="",
          start_date=(TODAY + timedelta(days=25)).isoformat(), end_date=(TODAY + timedelta(days=26)).isoformat())
    full = client.get(f"{M}/promotions/{p['id']}?{brand(shop)}", headers=shop["admin"]).json()
    assert any("Stampede" in c for c in full["clashes"])
    # published: the managers and owners are told; staff see the promotion, not the posts
    r = client.post(f"{M}/promotions/{p['id']}/publish?{brand(shop)}", headers=shop["admin"], json={"on": True})
    assert r.status_code == 200 and r.json()["published"]
    assert "promotion" in kinds(shop["ids"]["mgr"]) and "promotion" in kinds(shop["ids"]["own"])
    assert "promotion" in kinds(shop["ids"]["social"])
    names = [x["name"] for x in cal(shop["staff"], a)["promotions"]]
    assert names == ["Double Smash Week"]  # not the blackout
    assert cal(shop["staff"], a)["posts"] == []
    assert any(h["name"] == "Canada Day" for h in client.get(
        f"{M}/calendar?start={TODAY.year}-06-01&end={TODAY.year}-07-31&{a}", headers=shop["mgr"]).json()["holidays"])
    # only for Red Deer: Kensington does not see it
    only_b = promo(client, shop, name="Red Deer opening", location_ids=[shop["b"]])
    client.post(f"{M}/promotions/{only_b['id']}/publish?{brand(shop)}", headers=shop["admin"], json={"on": True})
    assert [x["name"] for x in cal(shop["mgr"], a)["promotions"] if x["kind"] == "promotion"] == ["Double Smash Week"]
    # only Corporate plans
    assert client.post(f"{M}/promotions?{brand(shop)}", headers=shop["team"], json={
        "name": "x", "start_date": str(TODAY), "end_date": str(TODAY)}).status_code == 403
    # published promotions are taken off the calendar before they are removed
    assert client.delete(f"{M}/promotions/{p['id']}?{brand(shop)}", headers=shop["admin"]).status_code == 409


def test_publish_can_announce_in_the_shift_log(client, shop):
    assert turn_on(client, shop["admin"], shop["a"], module="shift_log").status_code == 200
    p = promo(client, shop)
    assert client.get(f"{M}/promotions/{p['id']}?{brand(shop)}", headers=shop["admin"]).json()["shift_log_on"]
    client.post(f"{M}/promotions/{p['id']}/publish?{brand(shop)}", headers=shop["admin"],
                json={"on": True, "announce": True})
    with SessionLocal() as db:
        texts = [m.text for m in db.scalars(select(SlMessage).where(SlMessage.location_id == shop["a"]))]
        assert any("Double Smash Week" in t for t in texts)
        # Red Deer has no Shift Log: nothing there
        assert not db.scalar(select(SlMessage.id).where(SlMessage.location_id == shop["b"]))


def test_brand_posts_need_corporate_approval_and_the_brand_check(client, shop):
    t, b = shop["team"], brand(shop)
    pic = upload(client, t, scope=b)
    day = (TODAY + timedelta(days=10)).isoformat()
    r = client.post(f"{M}/posts?{b}", headers=t, json={
        "platform": "instagram", "post_date": day, "post_time": "11:30", "caption": "Smash it",
        "hashtags": "#BetweenTheBuns", "media": [{"file_id": pic}, {"link": "https://example.com/video"}]})
    assert r.status_code == 200, r.text
    post = r.json()
    assert post["status"] == "draft" and len(post["media"]) == 2
    # managers do not see drafts
    assert client.get(f"{M}/posts/{post['id']}?location_id={shop['a']}", headers=shop["mgr"]).status_code == 404
    step = lambda h, **kw: client.post(f"{M}/posts/{post['id']}/status?{b}", headers=h, json=kw)
    assert step(t, status="approved").status_code == 409
    assert step(t, status="review").status_code == 200
    assert any("Ready for review" in m for m in corp("post_review"))
    # the team cannot approve; Corporate must tick every brand check line
    assert step(t, status="approved", check=shop["check"]).status_code == 409
    r = step(shop["admin"], status="approved", check={k: True for k in list(shop["check"])[:2]})
    assert r.status_code == 422 and "brand check" in r.text
    # people in the photo: consent first
    r = client.post(f"{M}/posts/{post['id']}/consent?{b}", headers=t,
                    json={"has_people": True, "names": "Kim (staff)", "how": "Signed form",
                          "file_id": upload(client, t, PDF, kind="consent", scope=b, name="form.pdf")})
    assert r.status_code == 200 and r.json()["consent"]["names"] == "Kim (staff)"
    r = step(shop["admin"], status="approved", check=shop["check"])
    assert r.status_code == 200 and r.json()["check"]["_by"]
    assert "post_approved" in kinds(shop["ids"]["social"])
    # now the location managers see it and can ask for a change
    a = f"location_id={shop['a']}"
    assert client.get(f"{M}/posts/{post['id']}?{a}", headers=shop["mgr"]).status_code == 200
    assert client.get(f"{M}/posts/{post['id']}?{a}", headers=shop["staff"]).status_code == 404
    r = client.post(f"{M}/posts/{post['id']}/notes?{a}", headers=shop["mgr"],
                    json={"text": "The price is $9.99 not $8.99", "change": True})
    assert r.status_code == 200 and r.json()["change_open"]
    assert any("$9.99" in m for m in corp("post_change")) and "post_change" in kinds(shop["ids"]["social"])
    # the team changes it: it goes back to review
    body = {"platform": "instagram", "post_date": day, "post_time": "11:30", "caption": "Smash it, $9.99",
            "media": [{"file_id": pic}]}
    r = client.put(f"{M}/posts/{post['id']}?{b}", headers=t, json=body)
    assert r.json()["status"] == "review" and r.json()["check"] == {}
    assert client.post(f"{M}/posts/{post['id']}/change-done?{b}", headers=t).json()["change_open"] is False
    step(shop["admin"], status="approved", check=shop["check"])
    assert step(t, status="scheduled").status_code == 200
    assert step(t, status="posted").status_code == 200
    r = client.post(f"{M}/posts/{post['id']}/results?{b}", headers=t,
                    json={"reach": 1200, "likes": 85, "comments": 4, "shares": 3, "clicks": 20})
    assert r.status_code == 200 and r.json()["results"]["reach"] == 1200
    # only drafts are removed
    assert client.delete(f"{M}/posts/{post['id']}?{b}", headers=t).status_code == 409


def test_locations_post_their_own_on_the_location_days(client, shop):
    a = f"location_id={shop['a']}"
    tue = next_weekday(TODAY, 1)
    wed = next_weekday(TODAY, 2)
    body = {"platform": "facebook", "post_date": wed.isoformat(), "caption": "Come see us"}
    r = client.post(f"{M}/posts?{a}", headers=shop["mgr"], json=body)
    assert r.status_code == 422 and "Tuesday" in r.text
    assert client.post(f"{M}/posts?{a}", headers=shop["staff"], json={**body, "post_date": tue.isoformat()}).status_code == 403
    r = client.post(f"{M}/posts?{a}", headers=shop["mgr"], json={**body, "post_date": tue.isoformat()})
    assert r.status_code == 200 and r.json()["kind"] == "local"
    pid = r.json()["id"]
    # Red Deer does not see Kensington's posts; Corporate and the team do
    assert client.get(f"{M}/posts/{pid}?location_id={shop['b']}", headers=shop["bmgr"]).status_code == 404
    assert client.get(f"{M}/posts/{pid}?{brand(shop)}", headers=shop["team"]).status_code == 200
    client.post(f"{M}/posts/{pid}/status?{a}", headers=shop["mgr"], json={"status": "review"})
    client.post(f"{M}/posts/{pid}/status?{brand(shop)}", headers=shop["admin"],
                json={"status": "approved", "check": shop["check"]})
    assert "post_approved" in kinds(shop["ids"]["mgr"])
    r = client.post(f"{M}/posts/{pid}/status?{a}", headers=shop["mgr"], json={"status": "posted"})
    assert r.status_code == 200 and r.json()["status"] == "posted"


def test_special_promotion_request_from_idea_to_calendar(client, shop):
    a, b = f"location_id={shop['a']}", brand(shop)
    items = client.get(f"{M}/print-items?{a}", headers=shop["mgr"]).json()
    banner = next(i for i in items if i["how"] == "quote")
    body = {"name": "Student Night", "start_date": (TODAY + timedelta(days=10)).isoformat(),
            "end_date": (TODAY + timedelta(days=12)).isoformat(), "offer": "15% off with a student card",
            "products": "All burgers", "reason": "University is back", "audience": "Students",
            "posts": [{"platform": "instagram", "count": 2}], "prints": [{"item_id": banner["id"], "qty": 1}],
            "budget": "250"}
    # at least a month ahead, unless Corporate is asked to decide
    r = client.post(f"{M}/requests?{a}", headers=shop["mgr"], json=body)
    assert r.status_code == 422 and "month" in r.text
    assert client.post(f"{M}/requests?{a}", headers=shop["staff"], json=body).status_code == 403
    r = client.post(f"{M}/requests?{a}", headers=shop["mgr"], json={**body, "late_ok": True})
    assert r.status_code == 200, r.text
    req = r.json()
    assert req["number"].endswith("-P0001") and req["late"] and req["needs_owner"]
    assert any("Student Night" in m for m in corp("request"))
    assert "request" in kinds(shop["ids"]["own"])  # the owner approves the cost
    # the team does not see it yet; Red Deer never
    assert client.get(f"{M}/requests/{req['id']}?{b}", headers=shop["team"]).status_code == 404
    assert client.get(f"{M}/requests/{req['id']}?location_id={shop['b']}", headers=shop["bmgr"]).status_code == 404
    answer = lambda **kw: client.post(f"{M}/requests/{req['id']}/answer?{b}", headers=shop["admin"], json=kw)
    assert answer(action="approve").status_code == 409  # waiting for the owner
    assert client.post(f"{M}/requests/{req['id']}/owner-ok?{a}", headers=shop["mgr"]).status_code == 403
    assert client.post(f"{M}/requests/{req['id']}/owner-ok?{a}", headers=shop["owner"]).status_code == 200
    assert answer(action="question", note="Which days?").json()["status"] == "review"
    r = answer(action="change", note="Thursday to Saturday works better", offer="10% off with a student card")
    assert r.status_code == 200, r.text
    req = r.json()
    assert req["status"] == "changed" and req["promotion_id"]
    # it is on Kensington's calendar with draft posts and the banner quote
    p = client.get(f"{M}/promotions/{req['promotion_id']}?{a}", headers=shop["mgr"]).json()
    assert p["offer"] == "10% off with a student card" and p["where"] == "Kensington"
    assert len(p["print_jobs"]) == 1 and p["print_jobs"][0]["status"] == "requested"
    with SessionLocal() as db:
        assert len(list(db.scalars(select(MkPost).where(MkPost.promotion_id == p["id"])))) == 2
    team = client.get(f"{M}/requests/{req['id']}?{b}", headers=shop["team"]).json()
    assert "budget" not in team and team["status"] == "changed"
    assert "request" in kinds(shop["ids"]["social"])
    # Red Deer does not see it on its calendar
    assert client.get(f"{M}/promotions/{p['id']}?location_id={shop['b']}", headers=shop["bmgr"]).status_code == 404
    # a change after approval needs approval again
    r = client.put(f"{M}/requests/{req['id']}?{a}", headers=shop["mgr"], json={
        **body, "late_ok": True, "budget": "250", "name": "Student Nights"})
    assert r.status_code == 200 and r.json()["status"] == "submitted" and r.json()["resubmitted"]


def test_declined_requests_can_be_sent_again_and_overdue_answers_remind(client, shop):
    a, b = f"location_id={shop['a']}", brand(shop)
    body = {"name": "Patio opening", "start_date": (TODAY + timedelta(days=45)).isoformat(),
            "end_date": (TODAY + timedelta(days=46)).isoformat(), "offer": "Free fries"}
    req = client.post(f"{M}/requests?{a}", headers=shop["owner"], json=body).json()
    assert req["needs_owner"] is False
    assert client.post(f"{M}/requests/{req['id']}/answer?{b}", headers=shop["admin"],
                       json={"action": "decline"}).status_code == 422
    r = client.post(f"{M}/requests/{req['id']}/answer?{b}", headers=shop["admin"],
                    json={"action": "decline", "note": "Clashes with the summer campaign"})
    assert r.json()["status"] == "declined"
    r = client.put(f"{M}/requests/{req['id']}?{a}", headers=shop["owner"], json={**body, "offer": "Free drink"})
    assert r.json()["status"] == "submitted"
    # not answered in time: Corporate is reminded
    with SessionLocal() as db:
        mk.sweep(db, utcnow() + timedelta(days=6))
    assert any("waited more than" in m for m in corp("overdue"))
    # approved, then live and completed by its dates
    client.post(f"{M}/requests/{req['id']}/answer?{b}", headers=shop["admin"], json={"action": "approve"})
    with SessionLocal() as db:
        mk.sweep(db, datetime.combine(TODAY + timedelta(days=45), datetime.min.time()) + timedelta(hours=18))
        assert db.get(MkRequest, req["id"]).status == "live"
        mk.sweep(db, datetime.combine(TODAY + timedelta(days=48), datetime.min.time()) + timedelta(hours=18))
        assert db.get(MkRequest, req["id"]).status == "completed"


def test_signage_quote_cost_approval_proof_site_check_and_receipt(client, shop):
    a, b = f"location_id={shop['a']}", brand(shop)
    items = client.get(f"{M}/print-items?{a}", headers=shop["mgr"]).json()
    flyer = next(i for i in items if i["how"] == "order")
    sign = next(i for i in items if i["site_check"])
    r = client.post(f"{M}/print-jobs?{a}", headers=shop["mgr"], json={"item_id": flyer["id"]})
    assert r.status_code == 422 and "Branding Orders" in r.text
    r = client.post(f"{M}/print-jobs?{a}", headers=shop["mgr"], json={
        "item_id": sign["id"], "qty": 1, "method": "install", "notes": "Front wall, 6 m"})
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["number"].endswith("-S0001") and job["status"] == "requested"
    assert any("asks for a quote" in m for m in corp("print"))
    go = lambda h, path, q, **kw: client.post(f"{M}/print-jobs/{job['id']}/{path}?{q}", headers=h, json=kw)
    quote_file = upload(client, shop["admin"], PDF, kind="quote", scope=b, name="quote.pdf")
    r = go(shop["admin"], "quote", b, price="4,850.00", note="Includes installation", file_id=quote_file)
    assert r.status_code == 200 and r.json()["quote"] == "$4,850.00"
    # the owner approves the cost, not the manager
    assert go(shop["mgr"], "cost", a, ok=True).status_code == 403
    assert go(shop["owner"], "cost", a, ok=True).json()["status"] == "cost_ok"
    with SessionLocal() as db:
        cost = db.scalar(select(MkCost).where(MkCost.source_id == job["id"]))
        assert cost.amount_cents == 485000 and cost.paid_by == "location"
    # the team never sees a quote; another location neither
    assert client.get(f"{M}/files/{quote_file}", headers=shop["team"]).status_code == 404
    assert client.get(f"{M}/files/{quote_file}", headers=shop["bmgr"]).status_code == 404
    assert client.get(f"{M}/files/{quote_file}", headers=shop["mgr"]).status_code == 200
    # production waits for the approved proof and the installation details
    proof = upload(client, shop["admin"], PDF, kind="proof", scope=b, name="proof.pdf")
    assert go(shop["admin"], "proof", b, file_id=proof).json()["proof_state"] == "sent"
    assert go(shop["admin"], "status", b, status="production").status_code == 409
    assert go(shop["admin"], "proof-answer", b, ok=True, check=shop["check"]).status_code == 409  # location first
    assert go(shop["mgr"], "proof-answer", a, ok=True).json()["proof_state"] == "checked"
    assert go(shop["admin"], "proof-answer", b, ok=True, check={}).status_code == 422
    assert go(shop["admin"], "proof-answer", b, ok=True, check=shop["check"]).json()["proof_state"] == "approved"
    r = go(shop["admin"], "status", b, status="production")
    assert r.status_code == 409 and "permits" in r.text
    r = client.put(f"{M}/print-jobs/{job['id']}/site?{b}", headers=shop["admin"], json={
        "site_check_date": str(TODAY + timedelta(days=3)), "install_date": str(TODAY + timedelta(days=20)),
        "permit": "approved"})
    assert r.status_code == 200, r.text
    assert go(shop["admin"], "status", b, status="production").json()["next"] == "installed"
    assert go(shop["mgr"], "receive", a, signed_name="Mia").status_code == 409
    go(shop["admin"], "status", b, status="installed")
    r = go(shop["mgr"], "receive", a, signed_name="Mia")
    assert r.status_code == 200 and r.json()["status"] == "received"


def test_owner_shares_platform_logins_with_the_team(client, shop):
    a = f"location_id={shop['a']}"
    assert client.get(f"{M}/logins?{a}", headers=shop["owner"]).status_code == 409  # vault off
    assert turn_on(client, shop["admin"], shop["a"], module="login_vault").status_code == 200
    r = client.post("/api/vault/entries", headers=shop["owner"], json={
        "location_id": shop["a"], "category": "Social media", "name": "Instagram",
        "username": "btb.kensington", "password": "Insta-Pass-1", "site": "Instagram"})
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    client.post("/api/vault/entries", headers=shop["owner"], json={
        "location_id": shop["a"], "category": "Banking", "name": "Bank", "password": "Bank-Pass-1"})
    rows = client.get(f"{M}/logins?{a}", headers=shop["owner"]).json()
    assert {x["name"] for x in rows} == {"Instagram", "Bank"} and not any(x["shared"] for x in rows)
    assert client.post(f"{M}/logins/share?{a}", headers=shop["mgr"], json={"entry_id": eid, "on": True}).status_code == 403
    assert client.post(f"{M}/logins/share?{a}", headers=shop["owner"], json={"entry_id": eid, "on": True}).status_code == 200
    assert "login" in kinds(shop["ids"]["social"])
    shared = client.get(f"{M}/logins?{brand(shop)}", headers=shop["team"]).json()
    assert [x["name"] for x in shared] == ["Instagram"] and "Insta-Pass-1" not in str(shared)
    r = client.post(f"{M}/logins/{shared[0]['id']}/secret?{brand(shop)}", headers=shop["team"], json={"action": "copy"})
    assert r.status_code == 200 and r.json()["value"] == "Insta-Pass-1"
    assert r.headers["cache-control"] == "no-store"
    with SessionLocal() as db:
        logged = [x.summary for x in db.scalars(select(AuditLog).where(AuditLog.entity_id == eid))]
        assert any("social media team" in x for x in logged) and not any("Insta-Pass-1" in x for x in logged)
    # the owner stops sharing
    client.post(f"{M}/logins/share?{a}", headers=shop["owner"], json={"entry_id": eid, "on": False})
    assert client.get(f"{M}/logins?{brand(shop)}", headers=shop["team"]).json() == []
    assert client.post(f"{M}/logins/{shared[0]['id']}/secret?{brand(shop)}", headers=shop["team"],
                       json={}).status_code == 404


def test_assets_wait_for_approval_and_keep_old_versions(client, shop):
    b = brand(shop)
    f1 = upload(client, shop["team"], scope=b, kind="asset", name="burger.jpg")
    r = client.post(f"{M}/assets?{b}", headers=shop["team"], json={
        "kind": "menu_photo", "season": "Summer", "name": "Double smash photo", "tags": "burger", "file_id": f1})
    assert r.status_code == 200 and r.json()["approved"] is False
    aid = r.json()["id"]
    a = f"location_id={shop['a']}"
    assert client.get(f"{M}/assets?{a}", headers=shop["mgr"]).json()["assets"] == []
    assert client.get(f"{M}/assets?{a}", headers=shop["staff"]).status_code == 403
    assert client.post(f"{M}/assets/{aid}/approve?{b}", headers=shop["team"]).status_code == 403
    client.post(f"{M}/assets/{aid}/approve?{b}", headers=shop["admin"])
    found = client.get(f"{M}/assets?{a}&q=smash", headers=shop["mgr"]).json()["assets"]
    assert [x["name"] for x in found] == ["Double smash photo"]
    assert client.get(found[0]["file"], headers=shop["mgr"]).status_code == 200
    f2 = upload(client, shop["admin"], scope=b, kind="asset", name="burger2.jpg")
    r = client.post(f"{M}/assets/{aid}/version?{b}", headers=shop["admin"], json={"file_id": f2})
    assert r.json()["version"] == 2 and r.json()["approved"]
    vs = client.get(f"{M}/assets/{r.json()['id']}/versions?{b}", headers=shop["admin"]).json()
    assert [v["version"] for v in vs] == [2, 1] and vs[1]["current"] is False


def test_files_are_checked(client, shop):
    a = f"location_id={shop['a']}"
    big = JPEG + b"0" * (4 * 1024 * 1024)
    assert client.post(f"{M}/files?kind=photo&{a}", headers=shop["mgr"], content=big).status_code == 413
    assert client.post(f"{M}/files?kind=photo&{a}", headers=shop["mgr"], content=b"hello").status_code == 422
    assert client.post(f"{M}/files?kind=photo&{a}", headers=shop["staff"], content=JPEG).status_code == 403
    fid = upload(client, shop["mgr"], scope=a)
    # an upload not yet used is only for the person who sent it
    assert client.get(f"{M}/files/{fid}", headers=shop["owner"]).status_code == 404
    assert client.get(f"{M}/files/{fid}", headers=shop["mgr"]).status_code == 200


def test_display_results_costs_and_report(client, shop):
    a, b = f"location_id={shop['a']}", brand(shop)
    p = promo(client, shop, start_date=str(TODAY - timedelta(days=3)), end_date=str(TODAY + timedelta(days=3)))
    client.post(f"{M}/promotions/{p['id']}/publish?{b}", headers=shop["admin"], json={"on": True})
    go = lambda path, h, **kw: client.post(f"{M}/promotions/{p['id']}/{path}?{a}", headers=h, json=kw)
    assert go("display", shop["mgr"], step="down").status_code == 409
    photo = upload(client, shop["mgr"], kind="display", scope=a)
    r = go("display", shop["mgr"], step="up", photo_ids=[photo])
    assert r.status_code == 200 and r.json()["displays"][0]["up_by"] == "Mgr"
    assert any("display photo" in m for m in corp("display"))
    assert go("display", shop["staff"], step="up").status_code == 403
    r = client.put(f"{M}/promotions/{p['id']}/result?{a}", headers=shop["mgr"], json={"redeemed": 140, "note": "Busy Friday"})
    assert r.status_code == 200 and r.json()["results"][0]["redeemed"] == 140
    # spending: the owner adds the location's; Corporate sees all
    r = client.post(f"{M}/costs?{a}", headers=shop["owner"], json={"promotion_id": p["id"], "what": "Window decals", "amount": "60"})
    assert r.status_code == 200 and r.json()["paid_by"] == "location"
    client.post(f"{M}/costs?{b}", headers=shop["admin"], json={"promotion_id": p["id"], "what": "Boosted post",
                                                                 "amount": "100", "paid_by": "corporate"})
    assert client.get(f"{M}/costs?{a}", headers=shop["mgr"]).status_code == 403
    assert client.get(f"{M}/costs?{a}", headers=shop["owner"]).json()["total"] == "$60.00"
    assert client.get(f"{M}/costs?{b}", headers=shop["admin"]).json()["total"] == "$160.00"
    month = TODAY.strftime("%Y-%m")
    rep = client.get(f"{M}/reports?month={month}&{b}", headers=shop["admin"]).json()
    ken = next(x for x in rep["locations"] if x["location_id"] == shop["a"])
    assert any(x["redeemed"] == 140 for x in ken["promotions"])
    assert rep["totals"]["spend"] == "$160.00"
    csv = client.get(f"{M}/reports.csv?month={month}&{a}", headers=shop["owner"])
    assert csv.status_code == 200 and "Location" in csv.text and "Red Deer" not in csv.text
    assert client.get(f"{M}/reports?month={month}&{a}", headers=shop["mgr"]).status_code == 403


def test_reminders_before_during_and_after(client, shop):
    b = brand(shop)
    p = promo(client, shop, start_date=str(TODAY + timedelta(days=2)), end_date=str(TODAY + timedelta(days=4)),
              stock_items="Brioche buns")
    client.post(f"{M}/promotions/{p['id']}/publish?{b}", headers=shop["admin"], json={"on": True})
    noon = lambda d: datetime.combine(d, datetime.min.time()) + timedelta(hours=19)
    with SessionLocal() as db:
        mk.sweep(db, noon(TODAY))
        mk.sweep(db, noon(TODAY + timedelta(days=2)))
        mk.sweep(db, noon(TODAY + timedelta(days=5)))
        msgs = [n.message for n in db.scalars(select(Notice).where(Notice.user_id == shop["ids"]["mgr"]))]
    assert any("Brioche buns" in m for m in msgs)
    assert any("starts today" in m for m in msgs) and any("has ended" in m for m in msgs)
    assert "starting" in kinds(shop["ids"]["pat"])  # for every location: Red Deer too
    # a brand post due soon and not approved
    client.post(f"{M}/posts?{b}", headers=shop["team"], json={"post_date": str(TODAY + timedelta(days=1)),
                                                             "caption": "Soon"})
    with SessionLocal() as db:
        mk.sweep(db)
    assert any("not approved yet" in m for m in corp("post_due"))


def test_kept_for_a_year(client, shop):
    b = brand(shop)
    p = promo(client, shop, start_date=str(TODAY - timedelta(days=400)), end_date=str(TODAY - timedelta(days=390)))
    asset_file = upload(client, shop["admin"], scope=b, kind="asset")
    client.post(f"{M}/assets?{b}", headers=shop["admin"], json={"name": "Logo", "kind": "logo", "file_id": asset_file})
    with SessionLocal() as db:
        db.add(MkPost(brand_id=shop["brand"], kind="brand", platform="facebook", post_date=TODAY - timedelta(days=380),
                      status="posted", media=[{"file_id": asset_file}], notes=[], timeline=[]))
        db.commit()
        mk.purge(db)
        assert db.get(MkPromotion, p["id"]) is None
        assert db.scalar(select(MkPost.id).where(MkPost.brand_id == shop["brand"])) is None
        assert db.get(MkFile, asset_file) is not None  # still in the asset library
