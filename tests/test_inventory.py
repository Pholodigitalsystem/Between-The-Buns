"""Inventory Management and Food Cost (Phase 2). Vendor platforms and POS systems are not
connected: invoices and sales are typed in or uploaded. Made-up people, products and prices only."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import inventory as iv
from app.db import SessionLocal
from app.models import IvAlert, Location, Record
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

P = "/api/inventory"


@pytest.fixture()
def shop(client, auth):
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a, b):
        assert turn_on(client, auth, loc["id"], module="inventory").status_code == 200
    s = {"a": a["id"], "b": b["id"], "corp": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "sup@example.com", [a["id"]]),
                                   ("cook", "staff", "sam@example.com", [a["id"]]),
                                   ("mgr_b", "manager", "bee@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    with SessionLocal() as db:
        s["today"] = iv.business_day(db.get(Location, a["id"]))
    return s


def call(client, method, h, path, body=None, ok=200):
    r = client.request(method, f"{P}/{path}", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json() if "json" in r.headers.get("content-type", "") else r


def product(client, shop, name, h=None, ok=200, **kw):
    body = {"location_id": shop["a"], "name": name, "brand_wide": True, "category": "Meat", "storage": "Cooler",
            "purchase_unit": "case", "count_unit": "kg", "count_per_purchase": 10, "price": 100, **kw}
    return call(client, "POST", h or shop["corp"], "products", body, ok)


def catalogue(client, shop):
    """Beef ($100 a 10 kg case), buns ($25 for 50), ketchup ($20 for 4 L); a burger sauce (1 L
    of ketchup makes 1 L) and a cheeseburger (150 g beef, a bun, 50 mL sauce) at $10."""
    v = call(client, "POST", shop["corp"], "vendors", {"location_id": shop["a"], "name": "Sample Foods",
                                                       "brand_wide": True, "delivery_days": [1, 4]})
    beef = product(client, shop, "Beef", vendor_id=v["id"], code="100001", high_cost=True)
    buns = product(client, shop, "Buns", vendor_id=v["id"], code="100002", category="Bakery", storage="Dry Storage",
                   count_unit="each", count_per_purchase=50, price=25)
    ketchup = product(client, shop, "Ketchup", vendor_id=v["id"], code="100003", category="Dry Storage",
                      count_unit="L", count_per_purchase=4, price=20)
    sauce = call(client, "POST", shop["corp"], "recipes", {
        "location_id": shop["a"], "brand_wide": True, "kind": "prep", "name": "Burger sauce", "yield_qty": 1,
        "yield_unit": "L", "lines": [{"kind": "product", "id": ketchup["id"], "qty": 1, "unit": "L"}]})
    burger = call(client, "POST", shop["corp"], "recipes", {
        "location_id": shop["a"], "brand_wide": True, "kind": "menu", "name": "Cheeseburger", "code": "101",
        "price": 10, "yield_qty": 1, "yield_unit": "portion",
        "lines": [{"kind": "product", "id": beef["id"], "qty": 150, "unit": "g"},
                  {"kind": "product", "id": buns["id"], "qty": 1, "unit": "each"},
                  {"kind": "recipe", "id": sauce["id"], "qty": 50, "unit": "mL"}]})
    return {"vendor": v, "beef": beef, "buns": buns, "ketchup": ketchup, "sauce": sauce, "burger": burger}


def count(client, shop, kind, day, qty, h=None, reason="", ok=200):
    h = h or shop["mgr"]
    c = call(client, "POST", h, "counts", {"location_id": shop["a"], "kind": kind, "day": day.isoformat()})
    call(client, "PUT", shop["cook"], f"counts/{c['id']}/lines",
         {"location_id": shop["a"], "lines": [{"item_kind": "product", "item_id": k, "qty": v} for k, v in qty.items()]})
    r = call(client, "POST", h, f"counts/{c['id']}/submit", {"location_id": shop["a"], "reason": reason}, ok)
    return c["id"], r


def wastage(shop, day, item, qty, unit, cost):
    with SessionLocal() as db:
        r = Record(module="cash_out", kind="wastage", location_id=shop["a"], day=day.isoformat(),
                   data={"item": item, "qty": qty, "unit": unit, "reason": "dropped", "cost": cost},
                   created_by_name="Sam")
        db.add(r)
        db.commit()
        return r.id


def alerts(kind):
    with SessionLocal() as db:
        return [a.message for a in db.scalars(select(IvAlert).where(IvAlert.kind == kind))]


# ----------------------------------------------------------------------------- set-up and access

def test_phase_2_sits_next_to_task_management(client, shop):
    tm = client.get("/api/task-management?phase=2", headers=shop["corp"]).json()
    assert tm["phase"]["name"] == "Inventory Management"
    assert [m["key"] for m in tm["modules"]] == ["inventory"]
    assert client.get("/api/task-management?phase=3", headers=shop["corp"]).status_code == 404
    st = call(client, "GET", shop["mgr"], "status")
    assert [x["role"] for x in st["locations"]] == ["manager"]
    corp = call(client, "GET", shop["corp"], "status")
    assert {x["role"] for x in corp["locations"]} == {"corporate"}
    assert turn_on(client, shop["corp"], shop["b"], on=False, module="inventory").status_code == 200
    call(client, "GET", shop["mgr_b"], f"home?location_id={shop['b']}", ok=404)
    home = call(client, "GET", shop["cook"], f"home?location_id={shop['a']}")
    assert home["role"] == "staff" and not home["manages"] and not home["sees_costs"]
    assert {x["key"]: x["connected"] for x in home["meta"]["connected"]} == {
        "manual": True, "api": False, "edi": False, "export": False, "upload": True, "pos": False}


def test_vendors_are_manual_until_connections_exist(client, shop):
    body = {"location_id": shop["a"], "name": "Sample Foods", "brand_wide": True, "connection": "api"}
    r = client.post(f"{P}/vendors", headers=shop["corp"], json=body)
    assert r.status_code == 422 and "not set up yet" in r.json()["detail"]
    v = call(client, "POST", shop["corp"], "vendors", {**body, "connection": "manual", "account": "A-1"})
    body["connection"] = "manual"
    call(client, "POST", shop["mgr"], "vendors", {**body, "name": "Corner store"}, ok=403)
    own = call(client, "POST", shop["mgr"], "vendors", {**body, "name": "Corner store", "brand_wide": False})
    assert not own["brand_wide"]
    # a manager keeps the location's account number with a brand vendor, nothing else
    out = call(client, "PUT", shop["mgr"], f"vendors/{v['id']}", {**body, "name": "Renamed", "account": "ACC-77"})
    assert out["name"] == "Sample Foods" and out["account"] == "ACC-77"


def test_products_units_and_prices(client, shop):
    beef = product(client, shop, "Beef", code="1")
    assert (beef["base_unit"], beef["per_count"], beef["per_purchase"]) == ("g", 1000, 10000)
    product(client, shop, "beef", ok=409)
    product(client, shop, "Mince", code="1", ok=409)
    product(client, shop, "Pork", h=shop["mgr"], ok=403)                      # brand-wide: Corporate only
    own = product(client, shop, "Local honey", h=shop["mgr"], brand_wide=False, count_unit="jar",
                  count_per_purchase=12, base_unit="g", per_count=500, price=60)
    assert (own["base_unit"], own["per_count"], own["per_purchase"]) == ("g", 500, 6000)
    body = {"location_id": shop["a"], "name": "Beef", "brand_wide": True, "category": "Meat", "purchase_unit": "case",
            "count_unit": "kg", "count_per_purchase": 10, "price": 110}
    call(client, "PUT", shop["mgr"], f"products/{beef['id']}", body, ok=403)
    call(client, "PUT", shop["corp"], f"products/{beef['id']}", body)
    hist = call(client, "GET", shop["mgr"], f"products/{beef['id']}/prices?location_id={shop['a']}")["prices"]
    assert (hist[0]["old"], hist[0]["new"], hist[0]["pct"]) == (100, 110, 10.0)
    call(client, "GET", shop["cook"], f"products/{beef['id']}/prices?location_id={shop['a']}", ok=403)
    staff = call(client, "GET", shop["cook"], f"products?location_id={shop['a']}")["products"]
    assert "price" not in staff[0]
    call(client, "PUT", shop["mgr"], f"products/{beef['id']}/local",
         {"location_id": shop["a"], "critical": True, "pars": [1, 1, 1, 1, 2, 2, 1]})
    mine = {p["name"]: p for p in call(client, "GET", shop["mgr"], f"products?location_id={shop['a']}")["products"]}
    assert mine["Beef"]["critical"] and mine["Beef"]["pars"][4] == 2


def test_recipe_costs_versions_and_certificates(client, shop):
    c = catalogue(client, shop)
    r = call(client, "GET", shop["mgr"], f"recipes/{c['burger']['id']}?location_id={shop['a']}")
    assert r["cost"] == 2.25 and r["cost_pct"] == 22.5 and r["margin"] == 7.75
    assert [x["cost"] for x in r["lines"]] == [1.5, 0.5, 0.25]
    sup = call(client, "GET", shop["sup"], f"recipes/{c['burger']['id']}?location_id={shop['a']}")
    assert "cost" not in sup and "cost" not in sup["lines"][0]
    call(client, "GET", shop["cook"], f"recipes?location_id={shop['a']}", ok=403)
    body = {"location_id": shop["a"], "brand_wide": True, "kind": "menu", "name": "Cheeseburger", "price": 10,
            "yield_qty": 1, "yield_unit": "portion", "note": "Bigger patty",
            "lines": [{"kind": "product", "id": c["beef"]["id"], "qty": 200, "unit": "g"},
                      {"kind": "product", "id": c["buns"]["id"], "qty": 1, "unit": "each"}]}
    out = call(client, "PUT", shop["corp"], f"recipes/{c['burger']['id']}", body)
    assert out["version"] == 2 and out["cost"] == 2.5
    bad = {**body, "lines": [{"kind": "product", "id": c["beef"]["id"], "qty": 1, "unit": "L"}]}
    assert "cannot be converted" in client.put(f"{P}/recipes/{c['burger']['id']}", headers=shop["corp"],
                                               json=bad).json()["detail"]
    loop = {**body, "kind": "prep", "name": "Loop", "lines": [{"kind": "recipe", "id": c["burger"]["id"], "qty": 1}]}
    assert "Only a prep recipe" in client.post(f"{P}/recipes", headers=shop["corp"], json=loop).json()["detail"]
    halal = {**body, "certified": ["halal"]}
    assert "no valid Halal" in client.put(f"{P}/recipes/{c['burger']['id']}", headers=shop["corp"],
                                          json=halal).json()["detail"]
    for p in ("beef", "buns"):
        call(client, "POST", shop["corp"], "certs", {"location_id": shop["a"], "owner_type": "product",
                                                     "owner_id": c[p]["id"], "type": "halal",
                                                     "expires": (shop["today"] + timedelta(days=200)).isoformat()})
    call(client, "PUT", shop["corp"], f"recipes/{c['burger']['id']}", halal)
    # a location's own variation replaces the brand recipe there only
    v = call(client, "POST", shop["mgr"], f"recipes/{c['burger']['id']}/variant", {"location_id": shop["a"]})
    names = [x["id"] for x in call(client, "GET", shop["mgr"], f"recipes?location_id={shop['a']}&kind=menu")["recipes"]]
    assert names == [v["id"]]
    # a product swap in every recipe
    other = product(client, shop, "Bison", price=150)
    out = call(client, "POST", shop["corp"], "recipes/swap", {"location_id": shop["a"], "from_id": c["beef"]["id"],
                                                              "to_id": other["id"]})
    assert "Cheeseburger" in out["changed"]


# ----------------------------------------------------------------------------- the food cost period

def test_food_cost_from_counts_invoices_sales_and_waste(client, shop):
    c = catalogue(client, shop)
    a, t = shop["a"], shop["today"]
    d0, d1, d2, d3 = t - timedelta(days=3), t - timedelta(days=2), t - timedelta(days=1), t
    call(client, "PUT", shop["corp"], "targets", {"location_id": a, "pct": 22, "warn": 1, "urgent": 2})
    call(client, "PUT", shop["mgr"], "targets", {"location_id": a, "pct": 30}, ok=403)
    # opening stock: 20 kg beef, 100 buns, 8 L ketchup = $290
    c0, r0 = count(client, shop, "monthly", d0, {c["beef"]["id"]: 20, c["buns"]["id"]: 100, c["ketchup"]["id"]: 8})
    assert r0["result"]["value"] == 290
    call(client, "POST", shop["corp"], f"counts/{c0}/approve", {"location_id": a}, ok=403)   # Corporate does not
    call(client, "POST", shop["mgr"], f"counts/{c0}/approve", {"location_id": a})
    # an invoice: beef up 10%, buns short by a case
    inv = call(client, "POST", shop["sup"], "invoices", {
        "location_id": a, "vendor_id": c["vendor"]["id"], "number": "INV-1", "day": d1.isoformat(), "source": "typed",
        "lines": [{"product_id": c["beef"]["id"], "code": "100001", "qty": 2, "unit_price": 110},
                  {"product_id": c["buns"]["id"], "code": "100002", "qty": 2, "unit_price": 25}]})
    call(client, "POST", shop["sup"], "invoices", {"location_id": a, "vendor_id": c["vendor"]["id"],
                                                   "number": "inv-1", "day": d1.isoformat()}, ok=409)
    call(client, "POST", shop["mgr"], f"invoices/{inv['id']}/post", {"location_id": a}, ok=422)   # not checked
    lines = inv["lines"]
    lines[0]["check"] = "received"
    lines[1].update(check="short", received=1, note="One case missing")
    call(client, "PUT", shop["sup"], f"invoices/{inv['id']}", {"location_id": a, "vendor_id": c["vendor"]["id"],
                                                                "number": "INV-1", "day": d1.isoformat(),
                                                                "lines": lines})
    call(client, "POST", shop["sup"], f"invoices/{inv['id']}/post", {"location_id": a}, ok=403)
    posted = call(client, "POST", shop["mgr"], f"invoices/{inv['id']}/post", {"location_id": a})
    assert posted["status"] == "posted" and posted["credit"][0]["amount"] == 25
    assert any("Beef $100.00 → $110.00" in m for m in alerts("price"))
    assert alerts("delivery")
    here = {p["name"]: p for p in call(client, "GET", shop["mgr"], f"products?location_id={a}")["products"]}
    assert (here["Beef"]["price"], here["Beef"]["price_here"]) == (100, 110)   # the brand list price stays
    mail = call(client, "GET", shop["mgr"], f"invoices/{inv['id']}/credit-text?location_id={a}")
    assert "invoiced 2, received 1" in mail["body"] and "$25.00" in mail["body"]
    # sales: 100 cheeseburgers, $1000 net; a kilo of beef dropped (Cash Out wastage)
    call(client, "POST", shop["mgr"], "sales", {"location_id": a, "day": d2.isoformat(), "items": [
        {"name": "Cheeseburger", "code": "101", "qty": 100, "gross": 1000}]})
    call(client, "PUT", shop["mgr"], "items", {"location_id": a, "label": "Cheeseburger", "code": "101",
                                               "recipe_id": c["burger"]["id"]})
    wastage(shop, d2, "Beef", 1, "kg", 10)
    # closing: a kilo of beef more is missing than the recipes and the waste explain
    qty = {c["beef"]["id"]: 23, c["buns"]["id"]: 50, c["ketchup"]["id"]: 3}
    cid = call(client, "POST", shop["mgr"], "counts", {"location_id": a, "kind": "monthly", "day": d3.isoformat()})["id"]
    call(client, "PUT", shop["cook"], f"counts/{cid}/lines", {"location_id": a, "lines": [
        {"item_kind": "product", "item_id": k, "qty": v} for k, v in qty.items()]})
    chk = call(client, "GET", shop["mgr"], f"counts/{cid}/check?location_id={a}")
    assert not chk["blocks"] and [f["name"] for f in chk["far"]] == ["Beef"]
    call(client, "POST", shop["mgr"], f"counts/{cid}/submit", {"location_id": a}, ok=422)      # needs a reason
    res = call(client, "POST", shop["mgr"], f"counts/{cid}/submit", {"location_id": a, "reason": "Recounted"})["result"]
    assert (res["opening"], res["purchases"], res["closing"], res["actual"]) == (290, 245, 293, 242)
    assert (res["sales"], res["actual_pct"], res["theoretical"], res["theoretical_pct"]) == (1000, 24.2, 240, 24.0)
    assert (res["variance"], res["waste"], res["status"]) == (2, 11, "over")
    fc = call(client, "GET", shop["mgr"], f"food-cost?location_id={a}")
    beef = next(r for r in fc["products"] if r["name"] == "Beef")
    assert (beef["actual_use"], beef["theoretical_use"], beef["waste"]) == (17, 15, 1)
    assert fc["unmapped"] == [] and fc["items"][0]["qty"] == 100
    assert alerts("extra_use") and alerts("stock") and alerts("over_target")
    assert fc == call(client, "GET", shop["mgr"], f"food-cost?location_id={a}")        # the same each time
    # a correction keeps the old value and needs approving again
    call(client, "POST", shop["owner"], f"counts/{cid}/approve", {"location_id": a})
    call(client, "PUT", shop["cook"], f"counts/{cid}/lines", {"location_id": a, "reason": "x", "lines": [
        {"item_kind": "product", "item_id": c["beef"]["id"], "qty": 24}]}, ok=403)
    call(client, "PUT", shop["mgr"], f"counts/{cid}/lines", {"location_id": a, "reason": "Found a box", "lines": [
        {"item_kind": "product", "item_id": c["beef"]["id"], "qty": 24}]})
    got = call(client, "GET", shop["mgr"], f"counts/{cid}?location_id={a}")
    assert got["status"] == "submitted" and got["corrections"][0]["old"] == 23
    assert got["result"]["actual"] == 231
    periods = call(client, "GET", shop["mgr"], f"periods?location_id={a}")["periods"]
    assert periods[0]["actual"] == 231
    # the alert is closed with a reason
    aid = next(x["id"] for x in call(client, "GET", shop["mgr"], f"alerts?location_id={a}")["alerts"]
               if x["kind"] == "extra_use")
    call(client, "POST", shop["mgr"], f"alerts/{aid}", {"location_id": a, "action": "done"}, ok=422)
    out = call(client, "POST", shop["mgr"], f"alerts/{aid}", {"location_id": a, "action": "done",
                                                              "reason": "extra_portions", "note": "Promo day"})
    assert out["state"] == "done" and out["acted_by"]
    # reports in every format
    for kind in iv_reports():
        rep = call(client, "GET", shop["mgr"], f"reports/{kind}?location_id={a}&start={d0}&end={d3}")
        assert "header" in rep
    for fmt, ctype in (("csv", "text/csv"), ("xlsx", "spreadsheetml"), ("pdf", "application/pdf")):
        r = client.get(f"{P}/reports/variance?location_id={a}&format={fmt}", headers=shop["mgr"])
        assert r.status_code == 200 and ctype in r.headers["content-type"]
    assert client.get(f"{P}/reports/summary?location_id={a}", headers=shop["cook"]).status_code == 403


def iv_reports():
    from app.routers.inventory import REPORTS
    return list(REPORTS)


def test_counts_need_the_critical_items_and_two_people_for_quarterly(client, shop):
    c = catalogue(client, shop)
    a = shop["a"]
    call(client, "PUT", shop["mgr"], f"products/{c['buns']['id']}/local", {"location_id": a, "critical": True})
    q = call(client, "POST", shop["sup"], "counts", {"location_id": a, "kind": "quarterly"})
    call(client, "POST", shop["sup"], "counts", {"location_id": a, "kind": "weekly"}, ok=409)
    sheet = call(client, "GET", shop["cook"], f"counts/{q['id']}?location_id={a}")
    assert {i["name"] for i in sheet["items"]} >= {"Beef", "Buns", "Ketchup", "Burger sauce"}
    assert sheet["value"] is None
    chk = call(client, "GET", shop["mgr"], f"counts/{q['id']}/check?location_id={a}")
    assert "Critical item not counted: Buns" in chk["blocks"]
    assert any("two people" in b for b in chk["blocks"])
    call(client, "POST", shop["sup"], f"counts/{q['id']}/submit", {"location_id": a}, ok=403)
    r = client.post(f"{P}/counts/{q['id']}/submit", headers=shop["mgr"], json={"location_id": a})
    assert r.status_code == 422 and "Fix these first" in r.json()["detail"]
    pdf = client.get(f"{P}/counts/{q['id']}/sheet?location_id={a}", headers=shop["cook"])
    assert pdf.headers["content-type"] == "application/pdf"
    weekly_only = call(client, "GET", shop["mgr"], f"counts?location_id={a}")["counts"]
    assert weekly_only[0]["kind"] == "quarterly"


# ----------------------------------------------------------------------------- sales, local purchases, transfers

def test_sales_typed_or_uploaded_and_items_mapped(client, shop):
    c = catalogue(client, shop)
    a, d = shop["a"], shop["today"] - timedelta(days=1)
    call(client, "POST", shop["sup"], "sales", {"location_id": a, "day": d.isoformat(), "total": {"net": 900}},
         ok=403)
    call(client, "POST", shop["mgr"], "sales", {"location_id": a, "day": d.isoformat(),
                                                "total": {"gross": 1000, "discounts": 50, "voids": 10}})
    days = call(client, "GET", shop["mgr"], f"sales?location_id={a}")["days"]
    assert days[0]["net"] == 940 and days[0]["kind"] == "total"
    call(client, "POST", shop["mgr"], "sales", {"location_id": a, "day": d.isoformat(), "total": {"net": 1}}, ok=409)
    future = (shop["today"] + timedelta(days=2)).isoformat()
    call(client, "POST", shop["mgr"], "sales", {"location_id": a, "day": future, "total": {"net": 1}}, ok=422)
    csv = (f"Date,Item,Code,Quantity,Net sales,Modifiers\n{d},Cheeseburger,101,40,400,Extra cheese x2\n"
           f"{d},Gift card,,1,25,\n").encode()
    prev = client.post(f"{P}/sales/import/preview?location_id={a}&filename=s.csv", headers=shop["mgr"], content=csv)
    assert prev.status_code == 200, prev.text
    pv = prev.json()
    assert pv["already"] == [d.isoformat()] and len(pv["rows"]) == 2
    call(client, "POST", shop["mgr"], "sales/import", {"location_id": a, "rows": pv["rows"]}, ok=409)
    out = call(client, "POST", shop["mgr"], "sales/import", {"location_id": a, "rows": pv["rows"], "replace": True})
    assert out["saved"] == 2
    un = {u["label"] for u in call(client, "GET", shop["mgr"], f"items?location_id={a}")["unmapped"]}
    assert un == {"Cheeseburger", "Gift card", "Extra cheese"}
    call(client, "PUT", shop["mgr"], "items", {"location_id": a, "label": "Cheeseburger", "code": "101",
                                               "recipe_id": c["burger"]["id"]})
    call(client, "PUT", shop["mgr"], "items", {"location_id": a, "label": "Gift card", "ignore": True})
    call(client, "PUT", shop["mgr"], "items", {"location_id": a, "label": "Bad"}, ok=422)
    un = {u["label"] for u in call(client, "GET", shop["mgr"], f"items?location_id={a}")["unmapped"]}
    assert un == {"Extra cheese"}
    tpl = client.get(f"{P}/sales/template?location_id={a}", headers=shop["mgr"])
    assert tpl.status_code == 200 and tpl.content[:2] == b"PK"


def test_local_purchases_are_assigned_and_reminded(client, shop):
    c = catalogue(client, shop)
    a = shop["a"]
    with SessionLocal() as db:
        r = Record(module="cash_out", kind="purchase", location_id=a,
                   day=(shop["today"] - timedelta(days=5)).isoformat(),
                   data={"vendor": "Corner store", "amount": 12.5, "payment": "cash"}, created_by_name="Sam")
        db.add(r)
        db.commit()
        rid = r.id
        iv.sweep(db)
    assert any("not assigned" in m for m in alerts("unassigned"))
    rows = call(client, "GET", shop["mgr"], f"local?location_id={a}")["rows"]
    assert rows[0]["amount"] == 12.5 and not rows[0]["assigned"]
    call(client, "PUT", shop["mgr"], f"local/{rid}", {"location_id": a, "category": "Produce",
                                                      "product_id": c["ketchup"]["id"]}, ok=422)   # no quantity
    call(client, "PUT", shop["mgr"], f"local/{rid}", {"location_id": a, "category": "Dry Storage",
                                                      "product_id": c["ketchup"]["id"], "qty": 2, "unit": "L"})
    rows = call(client, "GET", shop["mgr"], f"local?location_id={a}")["rows"]
    assert rows[0]["assigned"] and rows[0]["category"] == "Dry Storage"
    rep = call(client, "GET", shop["mgr"], f"reports/purchases?location_id={a}")
    assert rep["rows"][0][1:5] == ["local", "", "Dry Storage", "Ketchup"]


def test_transfers_between_locations(client, shop):
    c = catalogue(client, shop)
    a, b = shop["a"], shop["b"]
    t = call(client, "POST", shop["sup"], "transfers", {"location_id": a, "to_id": b, "lines": [
        {"product_id": c["beef"]["id"], "qty": 5}]})
    assert t["lines"][0]["unit_cost"] == 10 and t["value"] == 50
    call(client, "POST", shop["mgr"], f"transfers/{t['id']}/receive", {"location_id": a, "received": [5]}, ok=404)
    got = call(client, "POST", shop["mgr_b"], f"transfers/{t['id']}/receive", {"location_id": b, "received": [4]})
    assert got["status"] == "received" and got["difference"]
    assert any("sent 5, received 4" in m for m in alerts("transfer"))
    call(client, "POST", shop["mgr_b"], f"transfers/{t['id']}/receive", {"location_id": b, "received": [4]}, ok=409)


def test_product_import_template_export_and_order_sheet_copy(client, shop):
    a = shop["a"]
    tpl = client.get(f"{P}/products/template?location_id={a}", headers=shop["mgr"])
    assert tpl.status_code == 200 and tpl.content[:2] == b"PK"
    csv = (b"Product,Category,Vendor,Item code,Purchase unit,Count unit,Count units per purchase unit,Price,Critical\n"
           b"Sample fries,Frozen,Sample Foods,9001,case,kg,12,30,Yes\nSample oil,Dry Storage,,9002,jug,L,,18,\n")
    pv = client.post(f"{P}/products/import/preview?location_id={a}&filename=p.csv", headers=shop["mgr"],
                     content=csv).json()
    assert [r["problem"] for r in pv["rows"]] == ["", ""] and pv["rows"][0]["new_vendor"]
    call(client, "POST", shop["mgr"], "products/import", {"location_id": a, "rows": pv["rows"], "brand_wide": True},
         ok=403)
    out = call(client, "POST", shop["mgr"], "products/import", {"location_id": a, "rows": pv["rows"]})
    assert out == {"added": 2, "updated": 0, "skipped": 0}
    ps = {p["name"]: p for p in call(client, "GET", shop["mgr"], f"products?location_id={a}")["products"]}
    assert ps["Sample fries"]["per_purchase"] == 12000 and ps["Sample fries"]["critical"]
    for fmt in ("csv", "xlsx", "pdf"):
        assert client.get(f"{P}/products/export?location_id={a}&format={fmt}", headers=shop["mgr"]).status_code == 200
    csv_out = client.get(f"{P}/products/export?location_id={a}&format=csv", headers=shop["cook"]).text
    assert "Price" not in csv_out.splitlines()[0]
    # the Order Sheet's products become inventory products
    assert turn_on(client, shop["corp"], a, module="order_sheet").status_code == 200
    r = client.post("/api/order-sheet/products", headers=shop["owner"], json={
        "location_id": a, "name": "Sample napkins", "category": "Paper", "code": "7001", "supplier": "Sample Foods",
        "unit": "each", "case_size": 500, "par": 2})
    assert r.status_code == 200, r.text
    out = call(client, "POST", shop["mgr"], "products/from-order-sheet", {"location_id": a})
    assert out["added"] == 1
    out = call(client, "POST", shop["mgr"], "products/from-order-sheet", {"location_id": a})
    assert out["added"] == 0


def test_settings_brand_and_location(client, shop):
    a = shop["a"]
    call(client, "PUT", shop["mgr"], "settings", {"location_id": a, "scope": "brand", "values": {"count_pct": 5}},
         ok=403)
    call(client, "PUT", shop["corp"], "settings", {"location_id": a, "scope": "brand",
                                                   "values": {"count_pct": 5, "target": 28}})
    call(client, "PUT", shop["mgr"], "settings", {"location_id": a, "values": {"costing": "average"}}, ok=403)
    out = call(client, "PUT", shop["mgr"], "settings", {"location_id": a, "values": {"price_pct": 2,
                                                                                     "count_pct": 9}})
    assert out["effective"]["count_pct"] == 5 and out["effective"]["price_pct"] == 2
    call(client, "PUT", shop["corp"], "settings", {"location_id": a, "scope": "brand",
                                                   "values": {"weekly_day": 9}}, ok=422)
    call(client, "GET", shop["cook"], f"settings?location_id={a}", ok=403)


def _recipe_pdf(blocks: list[list[str]]) -> bytes:
    from fpdf import FPDF
    pdf = FPDF()
    for lines in blocks:
        pdf.add_page()
        pdf.set_font("helvetica", size=11)
        for ln in lines:
            pdf.cell(0, 7, ln, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_prep_and_menu_recipes_uploaded_from_a_pdf(client, shop):
    c = catalogue(client, shop)
    a, h = shop["a"], shop["corp"]
    mayo = product(client, shop, "Mayonnaise", category="Dry Storage", count_unit="L", count_per_purchase=4, price=40)
    onion = product(client, shop, "Yellow onions", category="Produce", count_unit="kg", count_per_purchase=20, price=30)
    pdf = _recipe_pdf([
        ["Between the Buns recipe book", "Smash Sauce", "Yield: 2 L", "Category: Sauces", "Ingredients",
         "Mayonnaise    1.5    L", "Ketchup 500 mL", "Salt to taste", "Method", "Whisk together. Label and date."],
        ["Diced Onions", "Makes: 1.6 kg", "Ingredient     Qty     Unit     Trim %", "Yellow onions     2     kg     20%"],
    ])
    up = lambda kind, data, who=h: client.post(f"{P}/recipes/import/preview?location_id={a}&kind={kind}&filename=r.pdf",
                                               headers={**who, "Content-Type": "application/octet-stream"}, content=data)
    assert up("prep", pdf, shop["cook"]).status_code == 403
    r = up("prep", pdf)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["source"] == "pdf" and [x["name"] for x in p["recipes"]] == ["Smash Sauce", "Diced Onions"]
    sauce, diced = p["recipes"]
    assert sauce["yield_qty"] == 2 and sauce["yield_unit"] == "L" and sauce["category"] == "Sauces"
    assert "Whisk together" in sauce["notes"]
    lines = {ln["name"]: ln for ln in sauce["lines"]}
    assert lines["Mayonnaise"]["match"]["id"] == mayo["id"] and lines["Mayonnaise"]["qty"] == 1.5
    assert lines["Ketchup"]["match"]["id"] == c["ketchup"]["id"] and lines["Ketchup"]["unit"] == "mL"
    assert lines["Salt to taste"]["problem"] == "No quantity" and lines["Salt to taste"]["match"] is None
    assert diced["lines"][0]["match"]["id"] == onion["id"] and diced["lines"][0]["trim"] == 20
    # Save what was checked: the salt line is left out.
    keep = lambda rec: [{"kind": ln["match"]["kind"], "id": ln["match"]["id"], "qty": ln["qty"], "unit": ln["unit"],
                         "trim": ln["trim"]} for ln in rec["lines"] if ln["match"]]
    body = {"location_id": a, "kind": "prep", "brand_wide": True,
            "recipes": [{**{k: x[k] for k in ("name", "category", "yield_qty", "yield_unit", "notes")}, "lines": keep(x)}
                        for x in (sauce, diced)]}
    bad = {**body, "recipes": [{**body["recipes"][0], "lines": [{**keep(sauce)[0], "unit": "kg"}]}]}
    assert "Nothing was saved" in client.post(f"{P}/recipes/import", headers=h, json=bad).json()["detail"]
    out = call(client, "POST", h, "recipes/import", body)
    assert out == {"added": 2, "updated": 0, "skipped": 0}
    got = {x["name"]: x for x in call(client, "GET", h, f"recipes?location_id={a}&kind=prep")["recipes"]}
    assert got["Smash Sauce"]["cost"] == 17.5      # 1.5 L of mayo at $10/L + 0.5 L of ketchup at $5/L
    # Menu recipes: the new prep recipe is found by name; a second upload makes a new version.
    menu = _recipe_pdf([["Smash Burger", "Menu price: $13.50", "PLU: 201", "- 150 g Beef", "- 1 each Buns",
                         "- 40 mL Smash sauce"]])
    m = up("menu", menu).json()["recipes"][0]
    assert m["price"] == 13.5 and m["code"] == "201" and m["yield_qty"] == 1 and m["yield_unit"] == "portion"
    assert [ln["match"]["name"] for ln in m["lines"]] == ["Beef", "Buns", "Smash Sauce"]
    assert all(not ln["problem"] for ln in m["lines"])
    mb = {"location_id": a, "kind": "menu", "brand_wide": True,
          "recipes": [{"name": m["name"], "price": m["price"], "code": m["code"], "yield_qty": 1, "yield_unit": "portion",
                       "lines": keep(m)}]}
    assert call(client, "POST", h, "recipes/import", mb)["added"] == 1
    mb["recipes"][0]["price"] = 14
    assert call(client, "POST", h, "recipes/import", mb)["updated"] == 1
    assert up("menu", menu).json()["recipes"][0]["exists"] is True
    # A manager cannot overwrite Corporate's brand recipe from a file.
    mgr = {**mb, "brand_wide": False}
    assert "only Corporate" in client.post(f"{P}/recipes/import", headers=shop["mgr"], json=mgr).json()["detail"]
    # The Excel / CSV template shape, and a scan.
    tpl = call(client, "GET", h, f"recipes/template?location_id={a}&format=csv")
    t = up("prep", tpl.content).json()["recipes"]
    assert [x["name"] for x in t] == ["Sample burger sauce", "Sample cheeseburger"] and len(t[1]["lines"]) == 3
    assert up("prep", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50).status_code == 422
