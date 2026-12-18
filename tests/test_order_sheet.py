"""Digital Order Sheet. No supplier website is connected: orders are placed by hand and the
supplier's order number is typed in. Made-up people, products and prices only."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import checklist as ck
from app import order_sheet as os_
from app.db import SessionLocal
from app.models import Notice, OsOrder, OsProduct
from app.routers import order_sheet as osr
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

P = "/api/order-sheet"
EDM = ck.zone(type("AB", (), {"province": "AB"}))


@pytest.fixture()
def clock(monkeypatch):
    today = datetime.now(EDM).date() + timedelta(days=7)
    state = {"now": datetime(today.year, today.month, today.day, 9, 0, tzinfo=EDM).astimezone(timezone.utc)
             .replace(tzinfo=None)}
    fake = lambda: state["now"]  # noqa: E731
    for mod in (ck, os_, osr):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    a = add(client, auth)
    add(client, auth, name="Red Deer South", city="Red Deer")
    assert turn_on(client, auth, a["id"], module="order_sheet").status_code == 200
    s = {"a": a["id"], "admin": auth, "clock": clock}
    for key, role, email in [("owner", "owner", "own@example.com"), ("mgr", "manager", "mgr@example.com"),
                             ("cook", "staff", "sam@example.com"), ("cook2", "staff", "ria@example.com")]:
        s[key] = person(client, auth, role, email, [a["id"]])
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def call(client, method, h, path, body=None, ok=200):
    r = client.request(method, f"{P}/{path}", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json() if "json" in r.headers.get("content-type", "") else r


def product(client, shop, name, ok=200, h=None, **kw):
    body = {"location_id": shop["a"], "name": name, "category": "Dry goods", "code": "", "unit": "each",
            "case_size": 1, "par": 4, **kw}
    return call(client, "POST", h or shop["owner"], "products", body, ok)


def catalogue(client, shop):
    """Buns (code 200001, bakery, 12 a case, split allowed), fries (frozen, by the case) and a
    special-order sauce."""
    a = shop["a"]
    buns = product(client, shop, "Burger buns", category="Bakery", code="200001", unit="each", case_size=12,
                   split_ok=True, par=40)
    fries = product(client, shop, "Fries", category="Frozen", code="200002", unit="case", par=6)
    sauce = product(client, shop, "Smoky sauce", code="200003", unit="case", par=2, special="special")
    call(client, "PUT", shop["mgr"], "settings", {"location_id": a, "counters": {"Frozen": [shop["ids"]["sam"]]},
                                                  "channels": ["app"], "tell_owner": True})
    return buns, fries, sauce


def lines(order):
    return {ln["name"]: ln for ln in order["lines"]}


def notes_of(kind):
    with SessionLocal() as db:
        return list(db.scalars(select(Notice).where(Notice.module == "order_sheet", Notice.kind == kind)))


def edit(client, h, shop, ln, ok=200, **fields):
    return call(client, "PUT", h, f"lines/{ln['id']}", {"location_id": shop["a"], "fields": list(fields),
                                                         **{k: v for k, v in fields.items()}}, ok)


def test_products_belong_to_the_owner_and_pars_to_managers(client, shop):
    a = shop["a"]
    product(client, shop, "Napkins", h=shop["mgr"], ok=403)
    n = product(client, shop, "Napkins", code="300001")
    product(client, shop, "napkins", ok=409)
    product(client, shop, "Cups", code="300001", ok=409)
    product(client, shop, "Lids", special="maybe", ok=422)
    call(client, "PUT", shop["mgr"], f"products/{n['id']}/par", {"location_id": a, "par": "9"})
    call(client, "PUT", shop["cook"], f"products/{n['id']}/par", {"location_id": a, "par": "9"}, ok=403)
    call(client, "GET", shop["cook"], f"products?location_id={a}", ok=403)
    assert call(client, "GET", shop["mgr"], f"products?location_id={a}")[0]["par"] == 9
    # a manager asks; the owner and Corporate hear of it; the owner answers
    call(client, "POST", shop["mgr"], "requests", {"location_id": a, "text": "Please add oat milk"})
    req = notes_of("request")
    assert any(x.user_id == shop["ids"]["own"] for x in req) and any(x.user_id is None for x in req)
    rid = call(client, "GET", shop["mgr"], f"requests?location_id={a}")[0]["id"]
    call(client, "POST", shop["mgr"], f"requests/{rid}", {"location_id": a, "state": "done"}, ok=403)
    call(client, "POST", shop["owner"], f"requests/{rid}", {"location_id": a, "state": "done", "answer": "Added"})
    # removing keeps it (inactive), and the same name may then be used again only once
    call(client, "POST", shop["owner"], f"products/{n['id']}/active", {"location_id": a, "active": False})
    assert not call(client, "GET", shop["owner"], f"products?location_id={a}")[0]["active"]


def test_counting_suggestions_and_sending(client, shop):
    a = shop["a"]
    buns, fries, sauce = catalogue(client, shop)
    o = call(client, "POST", shop["mgr"], "orders", {"location_id": a})
    call(client, "POST", shop["mgr"], "orders", {"location_id": a}, ok=422)          # one open order at a time
    call(client, "POST", shop["cook"], "orders", {"location_id": a}, ok=403)
    # Sam counts Frozen only, and sees no par
    sam = call(client, "GET", shop["cook"], f"orders/{o['id']}?location_id={a}")
    assert list(lines(sam)) == ["Fries"] and sam["lines"][0]["par"] is None
    x = edit(client, shop["cook"], shop, sam["lines"][0], on_hand="2.5")
    assert x["on_hand"] == 2.5 and x["suggested"] is None
    full = call(client, "GET", shop["mgr"], f"orders/{o['id']}?location_id={a}")
    L = lines(full)
    edit(client, shop["cook"], shop, L["Burger buns"], on_hand="1", ok=403)            # not his category
    assert L["Fries"]["suggested"] == 4                                                 # 6 - 2.5 = 3.5 -> 4 cases
    b = edit(client, shop["mgr"], shop, L["Burger buns"], on_hand="15")
    assert b["suggested"] == 3 and b["order_unit"] == "case"                           # 25 buns -> 3 cases of 12
    edit(client, shop["mgr"], shop, b, split=True, ok=422)                              # needs a reason
    b = edit(client, shop["mgr"], shop, b, split=True, split_reason="Slow week")
    assert b["suggested"] == 25 and b["order_unit"] == "each"
    edit(client, shop["mgr"], shop, L["Fries"], ok=422, split=True, split_reason="x")    # fries cannot be split
    edit(client, shop["mgr"], shop, L["Fries"], qty="6", ok=422)                        # a change needs a reason
    edit(client, shop["mgr"], shop, L["Fries"], qty="6", qty_reason="Long weekend")
    r = client.post(f"{P}/orders/{o['id']}/submit", headers=shop["mgr"], json={"location_id": a})
    assert r.status_code == 422 and "Smoky sauce" in r.json()["detail"]                # not counted yet
    edit(client, shop["mgr"], shop, L["Smoky sauce"], on_hand="0")
    assert call(client, "POST", shop["mgr"], f"orders/{o['id']}/submit", {"location_id": a})["products"] == 3
    edit(client, shop["mgr"], shop, L["Fries"], on_hand="1", ok=409)                    # locked once sent
    assert any(x.user_id == shop["ids"]["own"] for x in notes_of("submitted"))          # tell_owner is on
    sent = call(client, "GET", shop["mgr"], f"orders/{o['id']}?location_id={a}")
    L = lines(sent)
    assert L["Fries"]["final"] == 6 and L["Smoky sauce"]["expected_day"] and L["Burger buns"]["final"] == 25
    # placed by hand, then the supplier's number is typed in
    call(client, "PUT", shop["mgr"], f"orders/{o['id']}/placed", {"location_id": a, "supplier_order_no": ""}, ok=422)
    call(client, "PUT", shop["mgr"], f"orders/{o['id']}/placed", {"location_id": a, "supplier_order_no": "SO-55",
                                                                    "delivery_day": sent["lines"][0]["expected_day"][:10]})
    # the final list, by item code
    pdf = client.get(f"{P}/orders/{o['id']}/pdf?location_id={a}", headers=shop["mgr"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    csv = client.get(f"{P}/orders/{o['id']}/csv?location_id={a}", headers=shop["owner"]).content.decode("utf-8-sig")
    rows = csv.splitlines()
    assert rows[1].startswith("200001,Burger buns") and rows[2].startswith("200002,Fries")
    # reopened with a reason, sent again
    call(client, "POST", shop["cook"], f"orders/{o['id']}/reopen", {"location_id": a, "reason": "x"}, ok=403)
    call(client, "POST", shop["mgr"], f"orders/{o['id']}/reopen", {"location_id": a}, ok=422)
    call(client, "POST", shop["mgr"], f"orders/{o['id']}/reopen", {"location_id": a, "reason": "Forgot the buns"})
    assert call(client, "GET", shop["mgr"], f"orders/{o['id']}?location_id={a}")["status"] == "counting"
    call(client, "POST", shop["mgr"], f"orders/{o['id']}/submit", {"location_id": a})


def _sent_order(client, shop):
    a = shop["a"]
    catalogue(client, shop)
    o = call(client, "POST", shop["mgr"], "orders", {"location_id": a})
    for ln in call(client, "GET", shop["mgr"], f"orders/{o['id']}?location_id={a}")["lines"]:
        edit(client, shop["mgr"], shop, ln, on_hand="0")
    call(client, "POST", shop["mgr"], f"orders/{o['id']}/submit", {"location_id": a})
    return o["id"], lines(call(client, "GET", shop["mgr"], f"orders/{o['id']}?location_id={a}"))


def test_receiving_shortages_claims_and_special_orders(client, shop):
    a = shop["a"]
    oid, L = _sent_order(client, shop)
    assert L["Fries"]["final"] == 6 and L["Burger buns"]["final"] == 4
    r = {"location_id": a, "received": "4"}
    call(client, "PUT", shop["mgr"], f"lines/{L['Fries']['id']}/receive", r, ok=422)      # say what was wrong
    up = client.post(f"{P}/files?location_id={a}&kind=photo", headers=shop["mgr"], content=b"\xff\xd8\xff" + b"1" * 40)
    x = call(client, "PUT", shop["mgr"], f"lines/{L['Fries']['id']}/receive",
             {**r, "correction": "short", "note": "2 cases missing", "photos": [up.json()["id"]]})
    assert x["short"] == 2 and x["corrections"][0]["photos"]
    done = call(client, "POST", shop["mgr"], f"orders/{oid}/received", {"location_id": a})
    assert done["short"] == 1
    short = notes_of("shortage")
    assert any(n.user_id == shop["ids"]["own"] for n in short) and any(n.user_id is None for n in short)
    got = lines(call(client, "GET", shop["mgr"], f"orders/{oid}?location_id={a}"))
    assert got["Burger buns"]["received"] == 4 and got["Smoky sauce"]["received"] is None   # special stays open
    claims = call(client, "GET", shop["mgr"], f"claims?location_id={a}")
    assert [c["name"] for c in claims] == ["Fries"]
    call(client, "POST", shop["mgr"], f"lines/{L['Fries']['id']}/credited", {"location_id": a, "reason": "Credit memo 7"})
    assert call(client, "GET", shop["mgr"], f"claims?location_id={a}") == []
    # the special order is late: the manager and owner are told, then it arrives
    shop["clock"]["now"] += timedelta(days=15)
    with SessionLocal() as db:
        os_.sweep(db)
    assert notes_of("special_late") and notes_of("invoice_missing")
    call(client, "PUT", shop["mgr"], f"lines/{L['Smoky sauce']['id']}/receive", {"location_id": a, "received": "2"})
    # the next order shows the last order and last week's shortage
    nxt = call(client, "POST", shop["mgr"], "orders", {"location_id": a})
    N = lines(call(client, "GET", shop["mgr"], f"orders/{nxt['id']}?location_id={a}"))
    assert N["Fries"]["short_before"] == 2 and N["Fries"]["last"]["qty"] == 6 and N["Fries"]["last"]["received"] == 4


def test_invoices_matching_prices_and_review(client, shop):
    a = shop["a"]
    oid, L = _sent_order(client, shop)
    call(client, "POST", shop["mgr"], f"orders/{oid}/received", {"location_id": a})
    # the invoice PDF made by the supplier (made up here), with text in it
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)
    for row in [("Item code", "Description", "Qty", "Unit price"), ("200001", "Burger buns", "4", "20.00"),
                ("200002", "Fries", "5", "30.00"), ("999999", "Mystery item", "1", "3.00")]:
        for i, v in enumerate(row):
            pdf.cell(45, 6, v, new_x="RIGHT" if i < 3 else "LMARGIN", new_y="TOP" if i < 3 else "NEXT")
    up = client.post(f"{P}/files?location_id={a}&kind=invoice&name=inv.pdf", headers=shop["mgr"], content=bytes(pdf.output()))
    assert up.status_code == 200
    inv = call(client, "POST", shop["mgr"], "invoices", {"location_id": a, "order_id": oid, "number": "INV-1",
                                                          "files": [up.json()["id"]]})
    read = call(client, "POST", shop["mgr"], f"invoices/{inv['id']}/read", {"location_id": a})
    assert [r["code"] for r in read["rows"]] == ["200001", "200002", "999999"] and read["rows"][1]["price"] == 30
    out = call(client, "PUT", shop["mgr"], f"invoices/{inv['id']}/lines",
               {"location_id": a, "lines": read["rows"], "read_from": "pdf"})
    kinds = sorted(e["type"] for e in out["exception_list"])
    assert kinds == ["not_invoiced", "not_ordered", "qty"] and not out["review"]   # fries 5 vs 6; sauce not on it
    assert out["alerts"] == []                                                      # first prices: nothing to compare
    # the next invoice is a photo: lines typed in, flagged for review; fries up 10%
    photo = client.post(f"{P}/files?location_id={a}&kind=invoice", headers=shop["mgr"], content=b"\x89PNG" + b"0" * 30)
    inv2 = call(client, "POST", shop["mgr"], "invoices", {"location_id": a, "order_id": oid, "files": [photo.json()["id"]]})
    call(client, "POST", shop["mgr"], f"invoices/{inv2['id']}/read", {"location_id": a}, ok=422)
    out2 = call(client, "PUT", shop["mgr"], f"invoices/{inv2['id']}/lines", {"location_id": a, "read_from": "typed",
                "lines": [{"code": "200002", "name": "Fries", "qty": "6", "price": "33"}]})
    assert out2["review"] and out2["alerts"][0]["pct"] == 10.0 and out2["alerts"][0]["impact"] == 18.0
    price = notes_of("price")
    assert any(n.user_id == shop["ids"]["own"] for n in price) and any(n.user_id is None for n in price)
    assert call(client, "GET", shop["mgr"], f"home?location_id={a}")["review"] == 1
    call(client, "POST", shop["mgr"], f"invoices/{inv2['id']}/reviewed", {"location_id": a})
    pa = call(client, "GET", shop["owner"], f"price-alerts?location_id={a}")
    call(client, "GET", shop["mgr"], f"price-alerts?location_id={a}", ok=403)
    call(client, "POST", shop["owner"], f"price-alerts/{pa[0]['id']}", {"location_id": a, "reason": "Known increase"})
    assert call(client, "GET", shop["owner"], f"price-alerts?location_id={a}") == []
    # invoice lines from a CSV
    csv = b"Item code,Description,Qty,Amount\n200001,Burger buns,4,84.00\n,TOTAL,,84.00\n"
    r = client.post(f"{P}/invoices/lines/preview?location_id={a}&filename=i.csv", headers=shop["mgr"], content=csv).json()
    assert r["rows"] == [{"code": "200001", "name": "Burger buns", "qty": 4, "price": 21.0, "problem": ""}]
    # the threshold is the owner's
    st = {"location_id": a, "threshold": 2, "channels": ["app"], "counters": {}}
    call(client, "PUT", shop["mgr"], "settings", st, ok=403)
    call(client, "PUT", shop["owner"], "settings", st)


def test_product_import_from_csv_excel_and_pdf(client, shop):
    a = shop["a"]
    data = b"Product,Category,Item code,Unit,Case size,Split,Special,Par\nBurger buns,Bakery,200001,each,12,Yes,,40\n" \
           b"Smoky sauce,Dry goods,200003,case,1,,Special order,2\nNo name,,,,,,,\n,Bakery,,,,,,\n"
    url = f"{P}/import/preview?location_id={a}&filename=p.csv"
    assert client.post(url, headers=shop["mgr"], content=data).status_code == 403
    r = client.post(url, headers=shop["owner"], content=data).json()
    assert [x["name"] for x in r["rows"]] == ["Burger buns", "Smoky sauce", "No name"]
    assert r["rows"][0]["split_ok"] and r["rows"][1]["special"] == "special" and r["rows"][0]["case_size"] == "12"
    assert call(client, "POST", shop["owner"], "import", {"location_id": a, "rows": r["rows"]}) == {"added": 3, "updated": 0}
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Item #", "Description", "Par level"])
    ws.append(["200001", "Burger buns 4in", 48])
    out = io.BytesIO()
    wb.save(out)
    r = client.post(f"{P}/import/preview?location_id={a}&filename=p.xlsx", headers=shop["owner"], content=out.getvalue()).json()
    assert r["source"] == "excel" and r["rows"][0]["exists"]                           # matched by item code
    assert call(client, "POST", shop["owner"], "import", {"location_id": a, "rows": r["rows"]})["updated"] == 1
    with SessionLocal() as db:
        p = db.scalar(select(OsProduct).where(OsProduct.code == "200001"))
        assert p.name == "Burger buns 4in" and p.par == 48
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)
    for line in ["FROZEN", "200010 Onion rings 3", "200011 Chicken strips 5"]:
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    r = client.post(f"{P}/import/preview?location_id={a}&filename=p.pdf", headers=shop["owner"],
                    content=bytes(pdf.output())).json()
    assert [(x["code"], x["name"], x["par"], x["category"]) for x in r["rows"]] == [
        ("200010", "Onion rings", "3", "Frozen"), ("200011", "Chicken strips", "5", "Frozen")]
    assert client.post(f"{P}/import/preview?location_id={a}&filename=x.jpg", headers=shop["owner"],
                       content=b"\xff\xd8\xff" + b"0" * 40).status_code == 422
    t = client.get(f"{P}/template?location_id={a}&format=csv", headers=shop["mgr"])
    assert b"Burger buns 4in" in t.content


def test_archive_history_overview_and_turned_off(client, shop, auth):
    a = shop["a"]
    oid, _ = _sent_order(client, shop)
    call(client, "POST", shop["mgr"], f"orders/{oid}/received", {"location_id": a})
    h = call(client, "GET", shop["mgr"], f"history?location_id={a}")
    assert len(h["orders"]) == 1 and h["orders"][0]["short"] == 0
    assert client.get(f"{P}/export?location_id={a}", headers=shop["owner"]).status_code == 200
    ov = call(client, "GET", shop["owner"], "overview")
    assert ov["locations"][0]["no_invoice"] == 1
    assert call(client, "GET", shop["mgr"], "overview")["locations"] == []
    shop["clock"]["now"] += timedelta(days=91)
    with SessionLocal() as db:
        assert os_.archive(db) == 1
        assert db.get(OsOrder, oid).archived            # kept, not deleted
    start = (shop["clock"]["now"] - timedelta(days=120)).date().isoformat()
    assert call(client, "GET", shop["mgr"], f"history?location_id={a}&start={start}")["orders"] == []
    assert len(call(client, "GET", shop["mgr"], f"history?location_id={a}&start={start}&archived=true")["orders"]) == 1
    assert turn_on(client, auth, a, on=False, module="order_sheet").status_code == 200
    call(client, "GET", shop["mgr"], f"home?location_id={a}", ok=404)
