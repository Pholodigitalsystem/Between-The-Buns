"""Manuals Library (SOP - Manuals and Training Library Module)."""
import io
import zipfile
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import MlBlob, MlFile, MlNotice, utcnow
from tests.conftest import login
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

M = "/api/manuals"


def make_pdf(pages: list[str]) -> bytes:
    """A small real PDF, one line of text per page (Helvetica), that pypdf can read."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 18 Tf 72 700 Td ({text}) Tj ET".encode()
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode()}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{o}\nendobj\n".encode())
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
              .encode())
    return out.getvalue()


def make_docx(paras: list[tuple[str, str]]) -> bytes:
    """(style, text) paragraphs; style "" for normal, "Heading1"..."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f'<w:p>{f"<w:pPr><w:pStyle w:val=\"{s}\"/></w:pPr>" if s else ""}'
        f"<w:r><w:t>{t}</w:t></w:r></w:p>" for s, t in paras)
    body += ("<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Card</w:t></w:r></w:p></w:tc>"
             "<w:tc><w:p><w:r><w:t>Activate at till</w:t></w:r></w:p></w:tc></w:tr></w:tbl>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{w}">'
                   f"<w:body>{body}</w:body></w:document>")
    return buf.getvalue()


PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c63f8cf000000020101007a2ed8a50000000049454e44ae426082")


@pytest.fixture()
def shop(client, auth):
    """Kensington (a) and Red Deer (b), both with the module on. At a: an owner, a manager, a
    supervisor and a staff member. At b: its own manager and staff."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        assert turn_on(client, auth, loc, module="manuals").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]]),
                                   ("bstaff", "staff", "lee@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    return s


def upload(client, h, loc, raw, name="file.pdf", ok=200):
    r = client.post(f"{M}/uploads?location_id={loc}&filename={name}", headers=h, content=raw)
    assert r.status_code == ok, r.text
    return r.json()


def manual(client, h, loc, ok=200, parts=None, **kw):
    if parts is None:
        f = upload(client, h, loc, make_pdf(["Allergy chart", "Sesame seeds are on every bun"]),
                   "allergy-chart.pdf")
        parts = [{"id": f["id"], "label": "Allergy chart", "language": "English"}]
    body = {"location_id": loc, "folder": "menu", "title": "Allergy chart", "number": "1",
            "all_locations": True, "print_allowed": True, "parts": parts, **kw}
    r = client.post(M, headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json()


def library(client, h, loc, ok=200):
    r = client.get(f"{M}/library?location_id={loc}", headers=h)
    assert r.status_code == ok, r.text
    return r.json()


def titles(client, h, loc):
    return sorted(m["title"] for m in library(client, h, loc)["manuals"])


def detail(client, h, loc, mid, ok=200):
    r = client.get(f"{M}/m/{mid}?location_id={loc}", headers=h)
    assert r.status_code == ok, r.text
    return r.json()


# ----- who sees what -----
def test_library_has_the_sop_folders_and_only_for_people_with_access(client, shop, auth):
    lib = library(client, shop["staff"], shop["a"])
    assert [f["name"] for f in lib["folders"]] == [
        "Prep", "Plating", "Recipes", "Menu information", "Customer programs", "Gift cards",
        "Employee", "Other"]
    assert lib["can"] == {"add": False, "folders": False, "approve": False, "log": False,
                          "manage": False}
    assert library(client, shop["mgr"], shop["a"])["can"]["add"] is True
    assert library(client, shop["owner"], shop["a"])["can"]["folders"] is True
    library(client, shop["staff"], shop["b"], ok=404)  # not their location
    turn_on(client, auth, shop["a"], on=False, module="manuals")
    library(client, shop["staff"], shop["a"], ok=404)  # module off
    status = client.get(f"{M}/status", headers=shop["staff"]).json()
    assert status["locations"] == []


def test_corporate_manual_shows_everywhere_with_roles_and_locations(client, shop):
    manual(client, shop["admin"], shop["a"])
    manual(client, shop["admin"], shop["a"], title="Franchise agreement", roles=["owner"],
           folder="employee")
    manual(client, shop["admin"], shop["a"], title="Kensington opening", all_locations=False,
           location_ids=[shop["a"]], folder="prep")
    assert titles(client, shop["staff"], shop["a"]) == ["Allergy chart", "Kensington opening"]
    assert titles(client, shop["bstaff"], shop["b"]) == ["Allergy chart"]
    assert titles(client, shop["owner"], shop["a"]) == ["Allergy chart", "Franchise agreement",
                                                        "Kensington opening"]
    lib = library(client, shop["staff"], shop["a"])
    chart = next(m for m in lib["manuals"] if m["title"] == "Allergy chart")
    assert chart["tags"] == ["new"] and chart["print_allowed"] and chart["kinds"] == ["pdf"]
    secret = next(m for m in library(client, shop["owner"], shop["a"])["manuals"]
                  if m["title"] == "Franchise agreement")
    detail(client, shop["staff"], shop["a"], secret["id"], ok=404)  # not for staff
    d = detail(client, shop["staff"], shop["a"], chart["id"])
    assert d["can"]["edit"] is False and d["can"]["print"] is True
    assert d["current"]["files"][0]["pages"] == 2
    assert d["who"]["all_locations"] and "Staff" in d["who"]["role_names"]


def test_search_finds_words_inside_files_with_the_page(client, shop):
    manual(client, shop["admin"], shop["a"])
    doc = make_docx([("Heading1", "Gift card activation"), ("", "Swipe the card at the till"),
                     ("Heading2", "Refunds"), ("", "Gift cards cannot be refunded")])
    f = upload(client, shop["admin"], shop["a"], doc, "gift-cards.docx")
    assert f["kind"] == "word" and f["has_text"]
    manual(client, shop["admin"], shop["a"], title="Gift cards", folder="gift_cards",
           parts=[{"id": f["id"]}])
    r = client.get(f"{M}/search?location_id={shop['a']}&q=sesame", headers=shop["staff"]).json()
    assert [x["title"] for x in r["results"]] == ["Allergy chart"]
    hit = r["results"][0]["found_in"][0]
    assert hit["page"] == 2 and "Sesame seeds" in hit["snippet"]
    r = client.get(f"{M}/search?location_id={shop['a']}&q=gift card", headers=shop["staff"]).json()
    assert [x["title"] for x in r["results"]] == ["Gift cards"]
    r = client.get(f"{M}/search?location_id={shop['a']}&q=refunded till",
                   headers=shop["staff"]).json()
    assert [x["title"] for x in r["results"]] == ["Gift cards"]  # words in different places
    r = client.get(f"{M}/search?location_id={shop['a']}&q=sesame refunded",
                   headers=shop["staff"]).json()
    assert r["results"] == []
    gid = next(m["id"] for m in library(client, shop["staff"], shop["a"])["manuals"]
               if m["title"] == "Gift cards")
    word = detail(client, shop["staff"], shop["a"], gid)["current"]["files"][0]
    assert word["doc"][0] == {"t": "Gift card activation", "h": 1}
    assert {"t": "Card | Activate at till", "row": ["Card", "Activate at till"]} in word["doc"]


# ----- adding with Corporate permission -----
def test_manager_manual_waits_for_corporate_then_staff_see_it(client, shop):
    r = manual(client, shop["mgr"], shop["a"], title="Closing steps", all_locations=False,
               location_ids=[shop["a"]], folder="prep", notice="New closing steps from today")
    assert r["status"] == "pending"
    mid = r["id"]
    assert titles(client, shop["staff"], shop["a"]) == []
    lib = library(client, shop["mgr"], shop["a"])
    assert lib["manuals"][0]["waiting"]["state"] == "pending"
    assert library(client, shop["admin"], shop["a"])["approvals"] == 1
    m = client.get(f"{M}/manage?location_id={shop['a']}", headers=shop["admin"]).json()
    assert [x["title"] for x in m["approvals"]] == ["Closing steps"]
    # only Corporate approves
    r = client.post(f"{M}/m/{mid}/approve", headers=shop["owner"],
                    json={"location_id": shop["a"], "print_allowed": True})
    assert r.status_code == 403
    r = client.post(f"{M}/m/{mid}/approve", headers=shop["admin"],
                    json={"location_id": shop["a"], "print_allowed": False})
    assert r.status_code == 200, r.text
    lib = library(client, shop["staff"], shop["a"])
    assert [m["title"] for m in lib["manuals"]] == ["Closing steps"]
    assert lib["manuals"][0]["print_allowed"] is False  # Corporate chose Read only
    assert [n["message"] for n in lib["notices"]] == ["New closing steps from today"]
    assert library(client, shop["mgr"], shop["a"])["notices"] == []  # not to the sender
    nid = lib["notices"][0]["id"]
    assert client.post(f"{M}/notices/{nid}/read", headers=shop["staff"]).status_code == 200
    assert library(client, shop["staff"], shop["a"])["notices"] == []
    assert titles(client, shop["bstaff"], shop["b"]) == []


def test_location_people_cannot_go_beyond_their_locations(client, shop):
    r = manual(client, shop["mgr"], shop["a"], ok=403)  # every location: Corporate only
    manual(client, shop["mgr"], shop["a"], ok=422, all_locations=False, location_ids=[shop["b"]])
    manual(client, shop["staff"], shop["a"], ok=403, all_locations=False,
           location_ids=[shop["a"]], parts=[{"url": "https://example.com/x"}])
    upload(client, shop["staff"], shop["a"], make_pdf(["x"]), ok=403)
    corp = manual(client, shop["admin"], shop["a"])["id"]
    r = client.put(f"{M}/m/{corp}", headers=shop["owner"], json={
        "location_id": shop["a"], "folder": "menu", "title": "Changed", "all_locations": True,
        "roles": ["staff"]})
    assert r.status_code == 403 and "Corporate" in r.json()["detail"]
    mine = manual(client, shop["mgr"], shop["a"], title="Mine", all_locations=False,
                  location_ids=[shop["a"]])["id"]
    assert detail(client, shop["owner"], shop["a"], mine)["can"]["edit"] is True
    detail(client, shop["bmgr"], shop["b"], mine, ok=404)
    r = manual(client, shop["mgr"], shop["a"], ok=200, title="Other", all_locations=False,
               location_ids=[shop["a"]])
    # a manager does not set Print allowed
    r = client.put(f"{M}/m/{mine}", headers=shop["mgr"], json={
        "location_id": shop["a"], "folder": "menu", "title": "Mine", "location_ids": [shop["a"]],
        "roles": ["staff"], "print_allowed": True})
    assert r.status_code == 200
    assert detail(client, shop["mgr"], shop["a"], mine)["print_allowed"] is False


# ----- versions -----
def test_new_version_keeps_only_the_previous_one(client, shop):
    mid = manual(client, shop["admin"], shop["a"])["id"]
    first_file = detail(client, shop["admin"], shop["a"], mid)["current"]["files"][0]["id"]
    for n in ("2", "3"):
        f = upload(client, shop["admin"], shop["a"], make_pdf([f"Allergy chart version {n}"]))
        r = client.post(f"{M}/m/{mid}/versions", headers=shop["admin"], json={
            "location_id": shop["a"], "number": n, "parts": [{"id": f["id"]}],
            "notice": "Sesame added" if n == "3" else ""})
        assert r.status_code == 200, r.text
    d = detail(client, shop["admin"], shop["a"], mid)
    assert d["current"]["number"] == "3" and d["previous"]["number"] == "2"
    r = client.get(f"{M}/files/{first_file}?location_id={shop['a']}", headers=shop["admin"])
    assert r.status_code == 404  # version 1 is gone
    s = detail(client, shop["staff"], shop["a"], mid)
    assert s["previous"] is None and s["number"] == "3"
    prev_file = d["previous"]["files"][0]["id"]
    assert client.get(f"{M}/files/{prev_file}?location_id={shop['a']}",
                      headers=shop["staff"]).status_code == 404  # staff: latest only
    with SessionLocal() as db:  # pretend version 1 went live a while ago
        from app.models import MlManual
        m = db.get(MlManual, mid)
        m.live_at = utcnow() - timedelta(days=40)
        db.commit()
    lib = library(client, shop["staff"], shop["a"])
    assert lib["manuals"][0]["tags"] == ["updated"]
    assert [n["kind"] for n in lib["notices"]] == ["updated"]
    r = client.post(f"{M}/m/{mid}/versions", headers=shop["admin"], json={
        "location_id": shop["a"], "number": "3", "parts": [{"id": prev_file}]})
    assert r.status_code == 422  # same number as now
    r = client.post(f"{M}/m/{mid}/restore", headers=shop["admin"], json={"location_id": shop["a"]})
    assert r.status_code == 200 and r.json()["number"] == "2"
    assert detail(client, shop["staff"], shop["a"], mid)["number"] == "2"


def test_location_update_waits_and_can_be_declined(client, shop):
    mid = manual(client, shop["mgr"], shop["a"], title="Closing", all_locations=False,
                 location_ids=[shop["a"]])["id"]
    client.post(f"{M}/m/{mid}/approve", headers=shop["admin"],
                json={"location_id": shop["a"], "print_allowed": True})
    keep = detail(client, shop["mgr"], shop["a"], mid)["current"]["files"][0]["id"]
    r = client.post(f"{M}/m/{mid}/versions", headers=shop["mgr"], json={
        "location_id": shop["a"], "number": "2",
        "parts": [{"id": keep}, {"url": "https://example.com/closing-video", "label": "Video"}]})
    assert r.status_code == 200 and r.json()["version"] == "pending"
    assert detail(client, shop["staff"], shop["a"], mid)["number"] == "1"  # still the old one
    r = client.post(f"{M}/m/{mid}/decline", headers=shop["admin"],
                    json={"location_id": shop["a"], "reason": ""})
    assert r.status_code == 422
    r = client.post(f"{M}/m/{mid}/decline", headers=shop["admin"],
                    json={"location_id": shop["a"], "reason": "Use the Corporate video"})
    assert r.status_code == 200
    d = detail(client, shop["mgr"], shop["a"], mid)
    assert d["pending"]["state"] == "declined"
    assert d["waiting"]["reason"] == "Use the Corporate video"
    assert library(client, shop["mgr"], shop["a"])["mine_waiting"] == 1
    r = client.post(f"{M}/m/{mid}/versions", headers=shop["mgr"], json={
        "location_id": shop["a"], "number": "2", "parts": [{"id": keep}]})
    assert r.status_code == 200
    client.post(f"{M}/m/{mid}/approve", headers=shop["admin"],
                json={"location_id": shop["a"], "print_allowed": True})
    d = detail(client, shop["staff"], shop["a"], mid)
    assert d["number"] == "2"
    with SessionLocal() as db:  # the kept file shares its bytes: one blob, two versions
        assert db.scalar(select(func.count(MlBlob.id))) == 1
        assert db.scalar(select(func.count(MlFile.id))) == 2
    r = client.delete(f"{M}/m/{mid}?location_id={shop['a']}", headers=shop["staff"])
    assert r.status_code == 403
    r = client.delete(f"{M}/m/{mid}?location_id={shop['a']}", headers=shop["mgr"])
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count(MlBlob.id))) == 0
        assert db.scalar(select(func.count(MlFile.id))) == 0


# ----- folders -----
def test_folders_by_owner_and_corporate(client, shop):
    r = client.post(f"{M}/folders", headers=shop["mgr"],
                    json={"location_id": shop["a"], "name": "Fryers"})
    assert r.status_code == 403
    r = client.post(f"{M}/folders", headers=shop["owner"],
                    json={"location_id": shop["a"], "parent": "other", "name": "Fryers"})
    assert r.status_code == 200
    fryers = r.json()["key"]
    r = client.post(f"{M}/folders", headers=shop["owner"],
                    json={"location_id": shop["a"], "parent": "other", "name": "fryers"})
    assert r.status_code == 409
    r = client.post(f"{M}/folders", headers=shop["admin"],
                    json={"location_id": shop["a"], "name": "Equipment"})
    assert r.status_code == 200
    names_b = [f["name"] for f in library(client, shop["bstaff"], shop["b"])["folders"]]
    assert "Equipment" in names_b and "Fryers" not in names_b
    # a manual for every location cannot go in a folder only some locations have
    manual(client, shop["admin"], shop["a"], ok=422, folder=fryers)
    mid = manual(client, shop["mgr"], shop["a"], folder=fryers, all_locations=False,
                 location_ids=[shop["a"]])["id"]
    r = client.delete(f"{M}/folders/{fryers}?location_id={shop['a']}", headers=shop["owner"])
    assert r.status_code == 409
    client.delete(f"{M}/m/{mid}?location_id={shop['a']}", headers=shop["mgr"])
    r = client.delete(f"{M}/folders/{fryers}?location_id={shop['a']}", headers=shop["owner"])
    assert r.status_code == 200


# ----- files -----
def test_uploads_are_checked(client, shop):
    loc, h = shop["a"], shop["admin"]
    r = upload(client, h, loc, b"\xd0\xcf\x11\xe0" + b"0" * 100, "old.doc", ok=422)
    assert ".docx" in r["detail"]
    upload(client, h, loc, b"hello there", "notes.txt", ok=422)
    upload(client, h, loc, b"%PDF-" + b"0" * 4_000_001, "big.pdf", ok=413)
    assert upload(client, h, loc, PNG, "chart.png")["kind"] == "image"
    vid = upload(client, h, loc, b"\x00\x00\x00\x18ftypmp42" + b"0" * 50, "clip.mp4")
    assert vid["kind"] == "video"
    with SessionLocal() as db:  # uploads never saved are cleared after a day
        for f in db.scalars(select(MlFile)):
            f.created_at = utcnow() - timedelta(days=2)
        db.commit()
    upload(client, h, loc, PNG, "again.png")
    with SessionLocal() as db:
        assert db.scalar(select(func.count(MlFile.id))) == 1
    manual(client, h, loc, ok=422, parts=[{"url": "javascript:alert(1)"}])
    manual(client, h, loc, ok=422, parts=[])
    manual(client, shop["mgr"], loc, ok=422, all_locations=False, location_ids=[loc],
           parts=[{"id": vid["id"]}])  # someone else's upload


def test_read_only_manual_cannot_be_printed_or_downloaded(client, shop):
    doc = upload(client, shop["admin"], shop["a"], make_docx([("", "Secret sauce")]), "sauce.docx")
    mid = manual(client, shop["admin"], shop["a"], title="Sauce", folder="recipes",
                 print_allowed=False, parts=[{"id": doc["id"]}])["id"]
    d = detail(client, shop["staff"], shop["a"], mid)
    assert d["can"]["print"] is False and d["can"]["download"] is False
    assert d["current"]["files"][0]["doc"][0] == {"t": "Secret sauce"}  # readable on screen
    r = client.post(f"{M}/m/{mid}/prints", headers=shop["staff"],
                    json={"location_id": shop["a"]})
    assert r.status_code == 403 and "Read only" in r.json()["detail"]
    r = client.get(f"{M}/files/{doc['id']}?location_id={shop['a']}", headers=shop["staff"])
    assert r.status_code == 403
    assert client.get(f"{M}/files/{doc['id']}?location_id={shop['a']}",
                      headers=shop["admin"]).status_code == 200


# ----- favourites, recent, printing -----
def test_pins_recent_and_the_print_log(client, shop):
    mid = manual(client, shop["admin"], shop["a"])["id"]
    other = manual(client, shop["admin"], shop["a"], title="Plating guide", folder="plating")["id"]
    r = client.put(f"{M}/m/{other}/pin", headers=shop["staff"],
                   json={"location_id": shop["a"], "pinned": True})
    assert r.status_code == 200
    detail(client, shop["staff"], shop["a"], mid)
    lib = library(client, shop["staff"], shop["a"])
    assert lib["recent"] == [mid]
    assert [m["title"] for m in lib["manuals"] if m["pinned"]] == ["Plating guide"]
    fid = detail(client, shop["staff"], shop["a"], mid)["current"]["files"][0]["id"]
    raw = client.get(f"{M}/files/{fid}?location_id={shop['a']}", headers=shop["staff"])
    assert raw.status_code == 200 and raw.content.startswith(b"%PDF-")
    r = client.post(f"{M}/m/{mid}/prints", headers=shop["staff"],
                    json={"location_id": shop["a"], "what": "Pages 2 to 2"})
    assert r.status_code == 200 and r.json()["version"] == "1"
    assert client.get(f"{M}/prints?location_id={shop['a']}",
                      headers=shop["staff"]).status_code == 403
    log = client.get(f"{M}/prints?location_id={shop['a']}", headers=shop["mgr"]).json()
    assert [(p["user_name"], p["title"], p["what"]) for p in log] == [
        ("Sam", "Allergy chart", "Pages 2 to 2")]
    csv = client.get(f"{M}/export/prints.csv?location_id={shop['a']}", headers=shop["mgr"])
    assert csv.status_code == 200 and "Sam" in csv.text
    assert client.get(f"{M}/prints?location_id={shop['b']}",
                      headers=shop["bmgr"]).json() == []  # each location its own log
    qr = client.get(f"{M}/m/{mid}/qr.svg?location_id={shop['a']}&origin=https://btb.example.com",
                    headers=shop["staff"])
    assert qr.status_code == 200 and qr.text.startswith("<svg")
    assert client.get(f"{M}/m/{mid}/qr.svg?location_id={shop['a']}&origin=javascript:x",
                      headers=shop["staff"]).status_code == 422


def test_notice_can_be_sent_later_and_accountants_have_no_access(client, shop, auth):
    mid = manual(client, shop["admin"], shop["a"])["id"]
    r = client.post(f"{M}/m/{mid}/notice", headers=shop["mgr"],
                    json={"location_id": shop["a"], "message": "Read this"})
    assert r.status_code == 403  # a Corporate manual
    r = client.post(f"{M}/m/{mid}/notice", headers=shop["admin"],
                    json={"location_id": shop["a"], "message": "Sesame is now on the chart"})
    assert r.status_code == 200
    assert [n["message"] for n in library(client, shop["bstaff"], shop["b"])["notices"]] == [
        "Sesame is now on the chart"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count(MlNotice.id))) == 1
    # A newer notice replaces the older one on the staff screen.
    client.post(f"{M}/m/{mid}/notice", headers=shop["admin"],
                json={"location_id": shop["a"], "message": "Mustard added too"})
    assert [n["message"] for n in library(client, shop["bstaff"], shop["b"])["notices"]] == [
        "Mustard added too"]
    bid = client.get("/api/brands", headers=auth).json()[0]["id"]
    b = client.get(f"/api/brands/{bid}", headers=auth).json()
    client.put(f"/api/brands/{bid}", headers=auth,
               json={"name": b["name"], "colour": b["colour"], "full_package": True})
    acc = person(client, auth, "accountant", "acc@example.com", [shop["a"]])
    library(client, acc, shop["a"], ok=404)


def test_manual_link_for_other_modules(client, shop):
    from app.models import User
    from app.routers.manuals import manual_link
    mid = manual(client, shop["admin"], shop["a"])["id"]
    with SessionLocal() as db:
        sam = db.scalar(select(User).where(User.email == "sam@example.com"))
        assert manual_link(db, sam, shop["a"], mid)["link"] == f"#manuals/{shop['a']}/m/{mid}"
        assert manual_link(db, sam, shop["b"], mid) is None
    assert login  # imported for other tests' style
