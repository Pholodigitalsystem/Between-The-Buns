"""Compliance Folder (SOP - Compliance Folder Module)."""
from datetime import date, timedelta

import pytest

from app.compliance import add_months, due_after
from app.policy_reader import read_policy
from tests.conftest import login
from tests.test_phase1 import person, turn_on
from tests.test_portal import add, brand_id

C = "/api/compliance"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c63f8cf0000000301010018dd8db00000000049454e44ae426082")
T = date.today()


def day(n: int) -> str:
    return (T + timedelta(days=n)).isoformat()


def make_pdf(lines: list[str]) -> bytes:
    """A small one-page PDF with these lines of text."""
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")  # noqa: E731
    content = "BT /F1 10 Tf 14 TL 50 760 Td " + " ".join(f"({esc(x)}) Tj T*" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + \
        "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n"
    return out.encode("latin-1")


PDF = make_pdf(["A document"])
POLICY = make_pdf([
    "Insurer: Northwind Mutual", "Policy Number: CP-4471209",
    f"Policy Period: {T.isoformat()} to {add_months(T, 12).isoformat()}",
    "Total Premium $8,450.00", "Coverage Limit Deductible",
    "Equipment Breakdown $350,000 $1,000", "Water damage (escape of water) $100,000 $5,000",
    "Excludes gradual seepage.", "Commercial General Liability $2,000,000 Deductible $1,000"])


def upload(client, h, loc, data=PDF, ctype="application/pdf", read=""):
    r = client.post(f"{C}/files?location_id={loc}&filename=doc.pdf&read={read}", headers={
        **h, "Content-Type": ctype}, content=data)
    assert r.status_code == 200, r.text
    return r.json()


def cert(client, h, loc, person_id, kind="food_safe", expiry=None, **kw):
    f = upload(client, h, loc)
    body = {"location_id": loc, "person_id": person_id, "kind": kind, "number": "FS-1",
            "issue_date": day(-300), "expiry_date": expiry or day(400), "file_id": f["id"], **kw}
    return client.post(f"{C}/certs", headers=h, json=body)


def flags(client, h, loc):
    r = client.get(f"{C}/dashboard?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def flag(client, h, loc, key_start):
    return next(f for f in flags(client, h, loc)["flags"] if f["key"].startswith(key_start))


@pytest.fixture()
def shop(client, auth):
    """Kensington (AB) and Regina (SK) with the Compliance Folder on: an owner of both,
    a manager and staff at Kensington, and the admin (Corporate)."""
    a = add(client, auth)
    b = add(client, auth, name="Regina East", city="Regina", province="SK",
            postal_code="S4N 1A1")
    for loc in (a, b):
        assert turn_on(client, auth, loc["id"], module="compliance").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"], b["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    s["ids"] = {p["email"]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def company(client, s, **kw):
    body = {"legal_name": "Buns Kensington Ltd.", "corporation_number": "2012345678",
            "registered_with": "Alberta", "directors": "Olive Owner", "fiscal_year_end": "12-31",
            "annual_filing_due": day(50), "location_ids": [s["a"], s["b"]], **kw}
    r = client.post(f"{C}/companies", headers=s["owner"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------------------- folders and roles

def test_who_sees_which_folder(client, shop):
    s = shop
    def can(h, loc=None):
        o = client.get(f"{C}/overview", headers=h).json()
        return {l["id"]: l["can"] for l in o["locations"]}[loc or s["a"]]
    owner, mgr, staff, corp = can(s["owner"]), can(s["mgr"]), can(s["staff"]), can(s["admin"])
    assert all(owner["view"].values()) and all(owner["edit"].values())
    assert {k for k, v in mgr["view"].items() if v} == {"staff_certs", "licenses", "safety",
                                                         "insurance"}
    assert {k for k, v in mgr["edit"].items() if v} == {"staff_certs", "licenses", "safety"}
    assert {k for k, v in staff["view"].items() if v} == {"staff_certs"}  # their own only
    assert staff["upload"]["staff_certs"] and not staff["edit"]["staff_certs"]
    assert all(corp["view"].values()) and not any(corp["edit"].values())
    assert can(s["sup"]) == staff
    for path in ("tax", "insurance", "licenses"):
        assert client.get(f"{C}/{path}?location_id={s['a']}", headers=s["staff"]).status_code == 403
    assert client.get(f"{C}/tax?location_id={s['a']}", headers=s["mgr"]).status_code == 403
    assert client.get(f"{C}/tax?location_id={s['a']}", headers=s["admin"]).status_code == 200
    # Corporate views and reports but does not change anything.
    f = upload(client, s["admin"], s["a"])
    r = client.post(f"{C}/licenses", headers=s["admin"], json={
        "location_id": s["a"], "kind": "business_license", "expiry_date": day(300),
        "file_id": f["id"]})
    assert r.status_code == 403


def test_upload_needs_an_expiry_date_and_a_pdf_or_photo(client, shop):
    s = shop
    f = upload(client, s["mgr"], s["a"])
    r = client.post(f"{C}/certs", headers=s["mgr"], json={
        "location_id": s["a"], "person_id": s["ids"]["sam@example.com"], "kind": "food_safe",
        "expiry_date": "", "file_id": f["id"]})
    assert r.status_code == 422 and "expiry or due date is needed" in r.json()["detail"]
    r = client.post(f"{C}/certs", headers=s["mgr"], json={
        "location_id": s["a"], "person_id": s["ids"]["sam@example.com"], "kind": "food_safe",
        "expiry_date": day(100)})
    assert r.status_code == 422 and "Attach the certificate" in r.json()["detail"]
    for data, ctype in [(b"hello", "text/plain"), (b"not a pdf", "application/pdf")]:
        r = client.post(f"{C}/files?location_id={s['a']}", headers={**s["mgr"], "Content-Type": ctype},
                        content=data)
        assert r.status_code == 422
    big = b"%PDF-" + b"0" * 4_000_001
    r = client.post(f"{C}/files?location_id={s['a']}", headers={**s["mgr"],
                    "Content-Type": "application/pdf"}, content=big)
    assert r.status_code == 413
    assert upload(client, s["mgr"], s["a"], PNG, "image/png")["content_type"] == "image/png"
    # A file can only be used once, and only by the person who sent it.
    f = upload(client, s["mgr"], s["a"])
    r = client.post(f"{C}/certs", headers=s["owner"], json={
        "location_id": s["a"], "person_id": s["ids"]["sam@example.com"], "kind": "food_safe",
        "expiry_date": day(100), "file_id": f["id"]})
    assert r.status_code == 422


# ----------------------------------------------------------------------------- staff certificates

def test_staff_certificates_slots_status_and_versions(client, shop):
    s = shop
    sam, mgr_id = s["ids"]["sam@example.com"], s["ids"]["mgr@example.com"]
    # Everyone starts Missing: manager, supervisor and staff each have three slots.
    d0 = flags(client, s["mgr"], s["a"])
    certs = [f for f in d0["flags"] if f["folder"] == "staff_certs"]
    assert len(certs) == 9 and {f["bucket"] for f in certs} == {"missing"}
    # Staff upload their own; not someone else's.
    assert cert(client, s["staff"], s["a"], sam).status_code == 200
    assert cert(client, s["staff"], s["a"], mgr_id).status_code == 403
    # Status: valid, expiring soon (inside 2 months), expired.
    assert flag(client, s["mgr"], s["a"], f"cert:{sam}:food_safe")["label"] == "Valid"
    assert cert(client, s["mgr"], s["a"], sam, "first_aid", expiry=day(45)).status_code == 200
    f = flag(client, s["mgr"], s["a"], f"cert:{sam}:first_aid")
    assert (f["bucket"], f["label"], f["days"]) == ("soon", "Expiring soon", 45)
    assert cert(client, s["mgr"], s["a"], sam, "whmis", expiry=day(-3)).status_code == 200
    assert flag(client, s["mgr"], s["a"], f"cert:{sam}:whmis")["label"] == "Expired"
    # Renewing: the old certificate moves to the archive and stays there.
    r = cert(client, s["mgr"], s["a"], sam, "whmis", expiry=day(700), number="W-2")
    item = client.get(f"{C}/items/{r.json()['id']}", headers=s["mgr"]).json()
    assert item["number"] == "W-2" and item["st"]["label"] == "Valid"
    assert [d["current"] for d in item["docs"]] == [True, False]
    assert item["docs"][1]["archived_reason"] == "Replaced by a newer version"
    assert any("Renewed WHMIS" in h["summary"] for h in item["history"])
    # Staff see their own certificates only.
    mine = client.get(f"{C}/certs?location_id={s['a']}", headers=s["staff"]).json()
    assert [p["id"] for p in mine["people"]] == [sam]
    assert client.get(f"{C}/items/{item['id']}", headers=s["sup"]).status_code == 404
    # A wrong expiry date is corrected by a manager, and the change is logged; staff cannot.
    r = client.put(f"{C}/items/{item['id']}", headers=s["staff"], json={"values": {"due_date": day(9)}})
    assert r.status_code == 403
    r = client.put(f"{C}/items/{item['id']}", headers=s["mgr"], json={"values": {"due_date": day(600)}})
    assert r.status_code == 200 and r.json()["due_date"] == day(600)
    hist = client.get(f"{C}/items/{item['id']}", headers=s["owner"]).json()["history"]
    assert hist[0]["old"] == {"due_date": day(700)} and hist[0]["new"] == {"due_date": day(600)}
    # Documents cannot be removed by managers or staff; the owner only archives them.
    doc = item["docs"][0]["id"]
    assert client.post(f"{C}/docs/{doc}/remove", headers=s["mgr"], json={"reason": "wrong"}).status_code == 403
    r = client.post(f"{C}/docs/{doc}/remove", headers=s["owner"], json={"reason": "Wrong person"})
    assert r.status_code == 200 and not r.json()["current"]
    # Opening a document is logged.
    client.get(f"{C}/docs/{doc}/file", headers=s["owner"])
    hist = client.get(f"{C}/items/{item['id']}", headers=s["owner"]).json()["history"]
    assert hist[0]["action"] == "view" and hist[0]["summary"].startswith("Opened WHMIS certificate")


def test_someone_who_leaves_has_their_certificates_archived(client, shop):
    s = shop
    sam = s["ids"]["sam@example.com"]
    item = cert(client, s["mgr"], s["a"], sam, expiry=day(10)).json()
    client.get(f"{C}/reminders", headers=s["mgr"])
    r = client.patch(f"/api/people/{sam}", headers=s["admin"], json={"active": False})
    assert r.status_code == 200
    d0 = flags(client, s["mgr"], s["a"])
    assert not [f for f in d0["flags"] if f.get("person_id") == sam]
    archived = client.get(f"{C}/items/{item['id']}", headers=s["owner"]).json()
    assert archived["status"] == "archived" and archived["docs"][0]["current"]  # kept
    left = client.get(f"{C}/certs?location_id={s['a']}", headers=s["mgr"]).json()["left"]
    assert [p["id"] for p in left] == [sam]
    client.patch(f"/api/people/{sam}", headers=s["admin"], json={"active": True})
    assert client.get(f"{C}/items/{item['id']}", headers=s["owner"]).json()["status"] == "open"


# ----------------------------------------------------------------------------- reminders

def test_reminders_follow_lead_times_and_go_to_the_right_people(client, shop):
    s = shop
    sam = s["ids"]["sam@example.com"]
    cert(client, s["mgr"], s["a"], sam, expiry=day(25))      # inside 30 days
    cert(client, s["mgr"], s["a"], sam, "first_aid", expiry=day(200))  # nothing yet
    f = upload(client, s["mgr"], s["a"])
    client.post(f"{C}/licenses", headers=s["mgr"], json={
        "location_id": s["a"], "kind": "business_license", "number": "BL-9",
        "authority": "City of Calgary", "expiry_date": day(-2), "file_id": f["id"]})
    def msgs(h):
        return [r["message"] for r in client.get(f"{C}/reminders", headers=h).json()]
    staff, mgr, owner = msgs(s["staff"]), msgs(s["mgr"]), msgs(s["owner"])
    assert staff == ["Food Safe (Sam, Kensington) expires in 25 days, on "
                     f"{(T + timedelta(days=25)).strftime('%b')} {(T + timedelta(days=25)).day}, "
                     f"{(T + timedelta(days=25)).year}."]
    assert len(mgr) == 2 and len(owner) == 2
    assert any("Business license (Kensington) expired on" in m and "2 days ago" in m for m in mgr)
    assert msgs(s["sup"]) == [] and msgs(s["admin"]) == []  # Corporate runs reports instead
    # Each reminder is made once (the overdue one once a day).
    assert len(msgs(s["mgr"])) == 2
    o = client.get(f"{C}/overview", headers=s["mgr"]).json()
    assert o["reminders_unread"] == 2
    client.post(f"{C}/reminders/read", headers=s["mgr"], json={"all": True})
    assert client.get(f"{C}/overview", headers=s["mgr"]).json()["reminders_unread"] == 0
    # The owner moves the staff certificate lead time to 14 days: 25 days left is now Valid.
    st = client.get(f"{C}/settings/{s['a']}", headers=s["owner"]).json()
    st["lead_days"] = {"staff_cert": 14}
    r = client.put(f"{C}/settings/{s['a']}", headers=s["owner"], json=st)
    assert r.status_code == 200, r.text
    assert flag(client, s["mgr"], s["a"], f"cert:{sam}:food_safe")["label"] == "Valid"
    assert client.get(f"{C}/settings/{s['a']}", headers=s["mgr"]).status_code == 403


def test_reminder_milestones():
    from app.compliance import milestones
    assert milestones("staff_cert", 60) == [60, 30, 14, 7, 0]
    assert milestones("grease_trap", 14) == [14, 7, 0]
    assert milestones("fire_safety", 30) == [30, 7, 0]
    assert milestones("sales_tax", 14) == [14, 7, 3, 0]
    assert milestones("year_end_filing", 30) == [30, 14, 7, 0]
    assert milestones("insurance", 90) == [90, 30, 14, 7, 0]
    assert milestones("staff_cert", 10) == [10, 7, 0]


# ----------------------------------------------------------------------------- licenses

def test_licenses_one_per_location_and_other_licenses(client, shop):
    s = shop
    def lic(kind, **kw):
        f = upload(client, s["mgr"], s["a"])
        return client.post(f"{C}/licenses", headers=s["mgr"], json={
            "location_id": s["a"], "kind": kind, "number": "HS-1", "authority": "AHS",
            "issue_date": day(-10), "expiry_date": day(355), "renewal_cost": "$250",
            "file_id": f["id"], **kw})
    a = lic("health_safety_license").json()
    b = lic("health_safety_license", number="HS-2", expiry_date=day(720)).json()
    assert a["id"] == b["id"] and b["number"] == "HS-2"  # one entry, renewed
    assert b["fields"] == {"authority": "AHS", "renewal_cost": "$250"}
    assert lic("other_license").status_code == 422  # needs a name
    liquor = lic("other_license", name="Liquor license").json()
    out = client.get(f"{C}/licenses?location_id={s['a']}", headers=s["mgr"]).json()
    assert out["standard"]["business_license"] is None
    assert [o["name"] for o in out["other"]] == ["Liquor license"]
    d0 = flags(client, s["mgr"], s["a"])
    lic_flags = {f["title"]: f["label"] for f in d0["flags"] if f["folder"] == "licenses"}
    assert lic_flags == {"Business license": "Missing", "Health and safety license": "Valid",
                         "Liquor license": "Valid"}
    assert liquor["can"]["remove"] is False


# ----------------------------------------------------------------------------- safety services

def test_safety_services_providers_and_next_due_dates(client, shop):
    s = shop
    out = client.get(f"{C}/services?location_id={s['a']}", headers=s["mgr"]).json()
    svc = {x["kind"]: x for x in out["services"]}
    assert set(svc) == {"fire_safety", "hood_cleaning", "grease_trap"}
    assert {x["st"]["label"] for x in svc.values()} == {"Missing"}
    grease = svc["grease_trap"]["id"]
    r = client.put(f"{C}/items/{grease}/provider", headers=s["mgr"], json={
        "company": "Prairie Pumping", "contact": "Dale", "phone": "403-555-0199",
        "email": "dale@example.com", "account": "A-17"})
    assert r.status_code == 200
    # Done only with the report and the service date.
    r = client.post(f"{C}/items/{grease}/service", headers=s["mgr"], json={"service_date": day(-80)})
    assert r.status_code == 422
    f = upload(client, s["mgr"], s["a"])
    r = client.post(f"{C}/items/{grease}/service", headers=s["mgr"], json={
        "service_date": day(-80), "result": "Pumped", "file_id": f["id"]})
    assert r.status_code == 200, r.text
    item = r.json()
    assert item["done_date"] == day(-80)
    assert item["due_date"] == add_months(T - timedelta(days=80), 3).isoformat()
    assert item["st"]["label"] == "Due soon"  # 14-day first reminder for grease traps
    # Fire safety: twice a year.
    fire = svc["fire_safety"]["id"]
    f = upload(client, s["mgr"], s["a"], PNG, "image/png")
    r = client.post(f"{C}/items/{fire}/service", headers=s["mgr"], json={
        "service_date": day(-1), "issues": "One extinguisher replaced", "file_id": f["id"]})
    assert r.json()["due_date"] == add_months(T - timedelta(days=1), 6).isoformat()
    # A new provider: reminders show the current one; the old one is kept in history.
    client.put(f"{C}/items/{grease}/provider", headers=s["mgr"], json={
        "company": "Bow Valley Grease", "phone": "403-555-0144", "email": "ops@example.com"})
    rem = [x for x in client.get(f"{C}/reminders", headers=s["owner"]).json()
           if x["folder"] == "safety"]
    assert rem and rem[0]["service"]["provider"]["company"] == "Bow Valley Grease"
    assert rem[0]["service"]["last_done"] == day(-80) and rem[0]["service"]["last_doc_id"]
    g = client.get(f"{C}/items/{grease}", headers=s["mgr"]).json()
    assert g["fields"]["provider_history"][0]["company"] == "Prairie Pumping"
    assert client.get(f"{C}/services?location_id={s['a']}", headers=s["staff"]).status_code == 403


# ----------------------------------------------------------------------------- insurance

def test_policy_reader_suggests_figures():
    out = read_policy(POLICY)
    names = [c["name"] for c in out["coverages"]]
    assert names == ["Equipment breakdown", "Water leakage / water damage", "General liability"]
    wet = out["coverages"][1]
    assert (wet["limit"], wet["deductible"]) == ("$100,000", "$5,000")
    assert wet["notes"] == "Excludes gradual seepage."
    assert out["coverages"][2]["deductible"] == "$1,000"
    assert out["fields"]["number"] == "CP-4471209" and out["fields"]["premium"] == "$8,450.00"
    assert out["fields"]["period_end"] == add_months(T, 12).isoformat()
    assert read_policy(b"\x89PNG")["problem"].startswith("Only a PDF")
    assert "no text" in read_policy(make_pdf([""]))["problem"]
    assert due_after(date(2027, 3, 31), 1, 0) == date(2027, 4, 30)
    assert due_after(date(2027, 3, 31), 1, 20) == date(2027, 4, 20)
    assert add_months(date(2027, 2, 28), 1) == date(2027, 3, 31)


def test_insurance_policy_suggestions_confirmed_by_the_owner(client, shop):
    s = shop
    f = upload(client, s["owner"], s["a"], POLICY, read="policy")
    reading = f["reading"]
    assert len(reading["coverages"]) == 3
    body = {"location_id": s["a"], "insurer": reading["fields"]["insurer"],
            "number": reading["fields"]["number"], "period_start": reading["fields"]["period_start"],
            "period_end": reading["fields"]["period_end"], "premium": reading["fields"]["premium"],
            "broker_name": "Prairie Brokers", "broker_contact": "306-555-0101",
            "file_id": f["id"],
            "coverages": [{**c, "suggested": True, "confirmed": True} for c in reading["coverages"]]}
    assert client.post(f"{C}/policies", headers=s["mgr"], json=body).status_code == 403
    r = client.post(f"{C}/policies", headers=s["owner"], json=body)
    assert r.status_code == 200, r.text
    pol = r.json()
    assert pol["due_date"] == add_months(T, 12).isoformat() and pol["st"]["label"] == "Valid"
    got = client.get(f"{C}/insurance?location_id={s['a']}", headers=s["mgr"]).json()
    covs = got["policies"][0]["coverages"]
    assert [c["confirmed"] for c in covs] == [False, False, False]  # read lines start unconfirmed
    assert flag(client, s["owner"], s["a"], f"item:{pol['id']}")["unconfirmed"] == 3
    # The manager sees it (deductible and who to call) but cannot change it.
    cv = covs[1]
    assert client.put(f"{C}/coverages/{cv['id']}", headers=s["mgr"], json={**cv, "confirmed": True}).status_code == 403
    r = client.put(f"{C}/coverages/{cv['id']}", headers=s["owner"], json={
        **cv, "who_to_call": "Claims line 1-800-555-0100", "claim_steps": "Stop the water. Photos.",
        "confirmed": True})
    assert r.status_code == 200 and r.json()["confirmed"] is True
    # A wording document attached to the coverage line.
    w = upload(client, s["owner"], s["a"])
    r = client.post(f"{C}/items/{pol['id']}/docs", headers=s["owner"], json={
        "file_id": w["id"], "doc_type": "endorsement", "title": "Water endorsement",
        "coverage_id": cv["id"]})
    assert r.status_code == 200
    covs = client.get(f"{C}/insurance?location_id={s['a']}", headers=s["mgr"]).json()["policies"][0]["coverages"]
    assert covs[1]["doc_ids"] == [r.json()["id"]]
    # Renewing: a new policy; the old one is archived and its lines carried over unconfirmed.
    f2 = upload(client, s["owner"], s["a"])
    r = client.post(f"{C}/policies?renew_of={pol['id']}", headers=s["owner"], json={
        "location_id": s["a"], "insurer": "Northwind Mutual", "number": "CP-5",
        "renewal_date": add_months(T, 24).isoformat(), "file_id": f2["id"]})
    assert r.status_code == 200, r.text
    pols = client.get(f"{C}/insurance?location_id={s['a']}&archived=true", headers=s["owner"]).json()["policies"]
    assert [p["status"] for p in pols] == ["open", "replaced"]
    assert len(pols[0]["coverages"]) == 3 and not any(c["confirmed"] for c in pols[0]["coverages"])
    # The owner can stop managers seeing insurance.
    st = client.get(f"{C}/settings/{s['a']}", headers=s["owner"]).json()
    client.put(f"{C}/settings/{s['a']}", headers=s["owner"], json={**st, "managers_see_insurance": False})
    assert client.get(f"{C}/insurance?location_id={s['a']}", headers=s["mgr"]).status_code == 403


# ----------------------------------------------------------------------------- tax filings

def test_gst_and_pst_periods_reminders_and_filing(client, shop):
    s = shop
    # Regina is in Saskatchewan: GST and PST both missing, and no company yet.
    keys = {f["key"].split(":")[0]: f["label"] for f in flags(client, s["owner"], s["b"])["flags"]
            if f["folder"] == "tax"}
    assert keys == {"entity": "Missing", "gst": "Missing", "pst": "Missing"}
    body = {"location_id": s["b"], "tax": "gst", "frequency": "quarterly", "period_end": day(-5)}
    r = client.post(f"{C}/tax-setups", headers=s["owner"], json=body)
    assert r.status_code == 422 and "company" in r.json()["detail"]
    company(client, s)
    assert client.post(f"{C}/tax-setups", headers=s["mgr"],
                       json={**body, "location_id": s["a"]}).status_code == 403
    r = client.post(f"{C}/tax-setups", headers=s["owner"], json=body)
    assert r.status_code == 200, r.text
    r = client.post(f"{C}/tax-setups", headers=s["owner"], json={**body, "tax": "pst",
                                                                  "frequency": "monthly"})
    assert r.status_code == 200
    tax = client.get(f"{C}/tax?location_id={s['b']}", headers=s["owner"]).json()
    gst = next(t for t in tax["setups"] if t["tax"] == "gst")
    pst = next(t for t in tax["setups"] if t["tax"] == "pst")
    first = gst["periods"][-1]
    end = T - timedelta(days=5)
    assert first["fields"]["period_end"] == end.isoformat()
    assert first["due_date"] == due_after(end, 1, 0).isoformat()  # GST: a month after
    assert pst["periods"][-1]["due_date"] == due_after(end, 1, 20).isoformat()  # PST: the 20th
    assert len(gst["periods"]) == 5 and len(pst["periods"]) == 13  # a year ahead
    # Filed only with the confirmation, the date and the number.
    pid = first["id"]
    r = client.post(f"{C}/items/{pid}/filed", headers=s["owner"], json={"filed_date": day(0)})
    assert r.status_code == 422
    f = upload(client, s["owner"], s["b"])
    r = client.post(f"{C}/items/{pid}/filed", headers=s["owner"], json={
        "filed_date": day(0), "confirmation_number": "CRA-778", "file_id": f["id"]})
    assert r.status_code == 200 and r.json()["st"]["label"] == "Filed"
    # Changing the frequency rebuilds the future periods; the filed one stays.
    r = client.put(f"{C}/tax-setups/{gst['id']}", headers=s["owner"], json={
        **body, "frequency": "monthly", "period_end": day(20)})
    assert r.status_code == 200, r.text
    gst = next(t for t in client.get(f"{C}/tax?location_id={s['b']}", headers=s["owner"]).json()["setups"]
               if t["tax"] == "gst")
    assert gst["frequency"] == "monthly"
    assert any(p["id"] == pid and p["status"] == "filed" for p in gst["periods"])
    assert sum(1 for p in gst["periods"] if p["fields"]["frequency"] == "monthly") >= 12


def test_accountant_full_package_and_granted_tax_only(client, shop):
    s = shop
    company(client, s)
    bid = brand_id(client, s["admin"])
    r = client.post("/api/people", headers=s["admin"], json={
        "name": "Ann Accountant", "email": "ann@example.com", "role": "accountant",
        "brand_id": bid, "location_ids": [s["a"]], "password": "team-password-1"})
    assert r.status_code == 422 and "full package" in r.json()["detail"]
    client.put(f"/api/brands/{bid}", headers=s["admin"], json={"name": "Between the Buns",
                                                               "colour": "#e8a317",
                                                               "full_package": True})
    r = client.post("/api/people", headers=s["admin"], json={
        "name": "Ann Accountant", "email": "ann@example.com", "role": "accountant",
        "brand_id": bid, "location_ids": [s["a"]], "password": "team-password-1"})
    assert r.status_code == 200, r.text
    ann_id = r.json()["id"]
    acc = login(client, "ann@example.com", "team-password-1")
    turn_on(client, s["admin"], s["a"], module="cash_out")
    turn_on(client, s["admin"], s["a"], module="login_vault")
    # Never Cash Out or the Login Vault; in Task Management only the Compliance Folder.
    tm = client.get("/api/task-management", headers=acc).json()
    assert [m["key"] for m in tm["modules"]] == ["compliance"]
    assert client.get("/api/cash-out/locations", headers=acc).json()["locations"] == []
    assert client.get("/api/vault/status", headers=acc).json()["locations"] == []
    # Nothing until the owner gives Tax Filings.
    assert client.get(f"{C}/tax?location_id={s['a']}", headers=acc).status_code == 403
    st = client.get(f"{C}/settings/{s['a']}", headers=s["owner"]).json()
    r = client.put(f"{C}/settings/{s['a']}", headers=s["owner"], json={
        **st, "tax_people": [ann_id], "registry_people": [ann_id]})
    assert r.status_code == 200 and r.json()["registry_people"] == []  # tax only
    tax = client.get(f"{C}/tax?location_id={s['a']}", headers=acc)
    assert tax.status_code == 200
    can = client.get(f"{C}/overview", headers=acc).json()["locations"][0]["can"]
    assert {k for k, v in can["view"].items() if v} == {"tax"}
    # Uploads and files the T2, but cannot change the set-up.
    t2 = next(f for y in tax.json()["year_ends"] for f in y["filings"] if f["kind"] == "t2")
    f = upload(client, acc, s["a"])
    r = client.post(f"{C}/items/{t2['id']}/filed", headers=acc, json={
        "filed_date": day(0), "file_id": f["id"], "doc_type": "return"})
    assert r.status_code == 200 and r.json()["status"] == "filed"
    assert client.put(f"{C}/items/{t2['id']}", headers=acc, json={"values": {"due_date": day(3)}}).status_code == 403
    assert client.post(f"{C}/tax-setups", headers=acc, json={
        "location_id": s["a"], "tax": "gst", "frequency": "monthly", "period_end": day(1)}).status_code == 403
    # Without the full package, the access ends.
    client.put(f"/api/brands/{bid}", headers=s["admin"], json={"name": "Between the Buns",
                                                               "colour": "#e8a317",
                                                               "full_package": False})
    assert client.get(f"{C}/tax?location_id={s['a']}", headers=acc).status_code == 403


def test_year_end_tracker_per_company(client, shop):
    s = shop
    ye = date(T.year, 12, 31) if T <= date(T.year, 12, 31) else date(T.year + 1, 12, 31)
    e = company(client, s)
    tax = client.get(f"{C}/tax?location_id={s['a']}", headers=s["owner"]).json()
    year = tax["year_ends"][0]
    assert year["due_date"] == ye.isoformat()
    kinds = {f["kind"]: f for f in year["filings"]}
    assert set(kinds) == {"t2", "fin_statements", "payroll_slips"}
    assert kinds["t2"]["due_date"] == add_months(ye, 6).isoformat()
    assert kinds["t2"]["fields"]["balance_due"] == add_months(ye, 3).isoformat()
    assert kinds["payroll_slips"]["due_date"].startswith(f"{ye.year + 1}-02-")
    # The year just ended can be added, and other filings the accountant asks for.
    r = client.post(f"{C}/companies/{e['id']}/year-ends", headers=s["owner"],
                    json={"year_end": date(ye.year - 1, 12, 31).isoformat()})
    assert r.status_code == 200
    r = client.post(f"{C}/year-ends/{year['id']}/filings", headers=s["owner"],
                    json={"name": "T5013 partnership slips", "due_date": day(10)})
    assert r.status_code == 200 and r.json()["st"]["label"] == "Due soon"
    # Financial statements: done when approved.
    fs = kinds["fin_statements"]
    r = client.put(f"{C}/items/{fs['id']}", headers=s["owner"], json={
        "values": {"prepared_date": day(-2), "approved_date": day(-1)}})
    assert r.json()["st"]["label"] == "Done"
    # The year-end reminder goes to the owner 60 days before.
    if (ye - T).days <= 60:
        msgs = [r["message"] for r in client.get(f"{C}/reminders", headers=s["owner"]).json()]
        assert any("year-end is in" in m for m in msgs)
    assert client.get(f"{C}/dashboard?entity_id={e['id']}", headers=s["owner"]).status_code == 200


# ----------------------------------------------------------------------------- corporate registry

def test_corporate_registry_record_and_annual_filing(client, shop):
    s = shop
    e = company(client, s)
    reg = e["registry"]
    assert reg["due_date"] == day(50) and reg["st"]["label"] == "Due soon"  # 2 months ahead
    # Directors change: the change is kept with the value before.
    body = {k: e[k] for k in ("legal_name", "corporation_number", "registered_with", "directors",
                              "fiscal_year_end")}
    r = client.put(f"{C}/companies/{e['id']}", headers=s["owner"], json={
        **body, "directors": "Olive Owner, Max Partner", "annual_filing_due": day(50),
        "location_ids": [s["a"], s["b"]]})
    assert r.status_code == 200 and r.json()["directors"] == "Olive Owner, Max Partner"
    hist = client.get(f"{C}/items/{reg['id']}", headers=s["owner"]).json()["history"]
    assert hist[0]["old"]["directors"] == "Olive Owner"
    # Documents of the company.
    f = upload(client, s["owner"], s["a"])
    r = client.post(f"{C}/items/{reg['id']}/docs", headers=s["owner"], json={
        "file_id": f["id"], "doc_type": "bylaws"})
    assert r.status_code == 200
    # The annual filing moves the due date a year on.
    f = upload(client, s["owner"], s["a"])
    r = client.post(f"{C}/items/{reg['id']}/filed", headers=s["owner"], json={
        "filed_date": day(0), "file_id": f["id"]})
    assert r.status_code == 200
    assert r.json()["due_date"] == add_months(T + timedelta(days=50), 12).isoformat()
    assert r.json()["st"]["label"] == "Upcoming"
    # Managers do not see the registry unless the owner gives it.
    assert client.get(f"{C}/companies", headers=s["mgr"]).json()["companies"][0]["registry"] is None
    st = client.get(f"{C}/settings/{s['a']}", headers=s["owner"]).json()
    client.put(f"{C}/settings/{s['a']}", headers=s["owner"], json={
        **st, "registry_people": [s["ids"]["mgr@example.com"]]})
    got = client.get(f"{C}/companies", headers=s["mgr"]).json()["companies"][0]
    assert got["registry"]["id"] == reg["id"] and got["can_edit"] is False


# ----------------------------------------------------------------------------- dashboards, check

def test_dashboards_tasks_and_monthly_check(client, shop):
    s = shop
    sam = s["ids"]["sam@example.com"]
    d0 = flags(client, s["mgr"], s["a"])
    assert d0["counts"]["missing"] > 0 and d0["checks"] == {"manager": None, "owner": None}
    # Give the missing Food Safe to the staff member with a date.
    r = client.post(f"{C}/tasks", headers=s["mgr"], json={
        "flag_key": f"cert:{sam}:food_safe", "folder": "staff_certs", "location_id": s["a"],
        "title": "Food Safe for Sam", "assigned_to": sam, "due": day(7)})
    assert r.status_code == 200, r.text
    f = flag(client, s["mgr"], s["a"], f"cert:{sam}:food_safe")
    assert f["task"]["assigned_name"] == "Sam"
    mine = client.get(f"{C}/dashboard", headers=s["staff"]).json()["my_tasks"]
    assert [t["title"] for t in mine] == ["Food Safe for Sam"]
    # Once fixed, the task closes by itself.
    cert(client, s["staff"], s["a"], sam)
    flags(client, s["mgr"], s["a"])
    assert client.get(f"{C}/dashboard", headers=s["staff"]).json()["my_tasks"] == []
    # Monthly check.
    r = client.post(f"{C}/checks", headers=s["mgr"], json={"location_ids": [s["a"]]})
    assert r.status_code == 200
    assert flags(client, s["mgr"], s["a"])["checks"]["manager"]["done_by_name"] == "Mgr"
    assert client.post(f"{C}/checks", headers=s["staff"], json={"location_ids": [s["a"]]}).status_code == 403
    # Owner and Corporate see all locations side by side.
    side = client.get(f"{C}/dashboard", headers=s["owner"]).json()
    assert [l["name"] for l in side["locations"]] == ["Kensington", "Regina East"]
    assert side["locations"][0]["checked_at"]
    corp = client.get(f"{C}/dashboard", headers=s["admin"]).json()
    assert len(corp["locations"]) == 2
    rep = client.get(f"{C}/report.csv", headers=s["admin"])
    assert rep.status_code == 200 and "Food Safe" in rep.text and "Regina East" in rep.text


def test_records_filter_and_export(client, shop):
    s = shop
    sam = s["ids"]["sam@example.com"]
    cert(client, s["mgr"], s["a"], sam, number="=HYPERLINK(1)")
    cert(client, s["mgr"], s["a"], sam, expiry=day(800))
    f = upload(client, s["mgr"], s["a"])
    client.post(f"{C}/licenses", headers=s["mgr"], json={
        "location_id": s["a"], "kind": "business_license", "expiry_date": day(300), "file_id": f["id"]})
    allr = client.get(f"{C}/records?location_id={s['a']}", headers=s["owner"]).json()
    assert len(allr) == 3 and sum(1 for r in allr if not r["current"]) == 1
    only = client.get(f"{C}/records?folder=licenses", headers=s["owner"]).json()
    assert [r["folder"] for r in only] == ["licenses"]
    cur = client.get(f"{C}/records?archived=false", headers=s["owner"]).json()
    assert len(cur) == 2
    assert client.get(f"{C}/records?since={day(1)}", headers=s["owner"]).json() == []
    assert len(client.get(f"{C}/records", headers=s["staff"]).json()) == 2  # their own
    csv = client.get(f"{C}/records.csv", headers=s["owner"]).text
    assert "'=HYPERLINK(1)" in csv and csv.count("\n") == 4
