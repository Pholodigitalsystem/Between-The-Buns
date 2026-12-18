"""Branding and Corporate Supply Orders (SOP - Branding and Corporate Supply Orders Module)."""
import base64
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import branding as bo
from app.db import SessionLocal
from app.models import BoOrder, BoRecurring, Notice, User, utcnow
from tests.test_checklist import uid
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

B = "/api/branding"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 100).decode()
TOMORROW = (date.today() + timedelta(days=2)).isoformat()


@pytest.fixture()
def shop(client, auth):
    """Kensington (Calgary, AB) and Red Deer; Victoria (BC) for the PST. The module is on at all."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    c = add(client, auth, name="Victoria", city="Victoria", province="BC")
    for loc in (a, b, c):
        assert turn_on(client, auth, loc["id"], module="branding_orders").status_code == 200
    brand = a["brand_id"]
    s = {"a": a["id"], "b": b["id"], "c": c["id"], "brand": brand, "admin": auth}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"], b["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]]),
                                   ("cmgr", "manager", "vic@example.com", [c["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    r = client.put(f"{B}/settings?brand_id={brand}", headers=auth, json={
        "emails": ["orders@example.com", "Ops@Example.com"], "pickup_address": "1 Head Office Way",
        "confirm_days": 3})
    assert r.status_code == 200, r.text
    s["tray"] = item(client, auth, brand, name="Burger tray", code="TR-1", category="packaging",
                     sell_by="case of 500", pack_size=500, price="45.00")
    s["shirt"] = item(client, auth, brand, name="Team T-shirt", category="uniforms", price="12.50",
                      sizes=["S", "M", "L", "XL"], choices=["Black", "White"], choice_label="Colour")
    s["flyer"] = item(client, auth, brand, name="Opening flyer", category="printed",
                      sell_by="pack of 250", price="80.00", fields=["Location name", "Offer"])
    return s


def item(client, auth, brand, **kw):
    body = {"category": "other", "name": "Item", "price": "1.00", **kw}
    r = client.post(f"{B}/items?brand_id={brand}", headers=auth, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def order(client, h, loc, lines, **kw):
    return client.post(f"{B}/orders", headers=h, json={"location_id": loc, "lines": lines,
                                                         "method": "delivery", **kw})


def kinds(user_id):
    with SessionLocal() as db:
        return [n.kind for n in db.scalars(select(Notice).where(Notice.user_id == user_id)
                                           .order_by(Notice.id))]


def corp_notices(kind=None):
    with SessionLocal() as db:
        q = select(Notice).where(Notice.user_id.is_(None), Notice.module == "branding_orders")
        if kind:
            q = q.where(Notice.kind == kind)
        return list(db.scalars(q.order_by(Notice.id)))


def test_who_can_order(client, shop):
    a = shop["a"]
    st = client.get(f"{B}/status", headers=shop["staff"]).json()
    assert st["locations"][0]["can_order"] is False
    assert order(client, shop["staff"], a, [{"item_id": shop["tray"]["id"], "qty": 1}]).status_code == 403
    # the manager lets Sam order
    sam = uid(client, shop["staff"])
    r = client.put(f"{B}/setup?location_id={a}", headers=shop["mgr"], json={"staff_ids": [sam]})
    assert r.status_code == 200 and r.json()["staff_ids"] == [sam]
    assert "setup" in kinds(sam)
    assert client.put(f"{B}/setup?location_id={a}", headers=shop["staff"],
                      json={"staff_ids": []}).status_code == 403
    assert order(client, shop["staff"], a, [{"item_id": shop["tray"]["id"], "qty": 1}]).status_code == 200
    # Corporate manages orders but does not place them; another location's manager cannot
    assert order(client, shop["admin"], a, [{"item_id": shop["tray"]["id"], "qty": 1}]).status_code == 403
    assert order(client, shop["bmgr"], a, [{"item_id": shop["tray"]["id"], "qty": 1}]).status_code == 404
    # staff see only their own orders; the manager sees the location's
    order(client, shop["mgr"], a, [{"item_id": shop["tray"]["id"], "qty": 2}])
    assert len(client.get(f"{B}/orders?location_id={a}", headers=shop["staff"]).json()) == 1
    assert len(client.get(f"{B}/orders?location_id={a}", headers=shop["mgr"]).json()) == 2
    assert client.get(f"{B}/orders?location_id={a}", headers=shop["bmgr"]).status_code == 404
    # only Corporate changes the catalog
    assert client.post(f"{B}/items?brand_id={shop['brand']}", headers=shop["mgr"],
                       json={"name": "x", "price": "1"}).status_code == 403


def test_catalog_sizes_options_and_stock(client, shop):
    a, admin = shop["a"], shop["admin"]
    cat = client.get(f"{B}/catalog?location_id={a}", headers=shop["mgr"]).json()
    shirt = next(i for i in cat if i["name"] == "Team T-shirt")
    assert shirt["sizes"] == ["S", "M", "L", "XL"] and shirt["choices"] == ["Black", "White"]
    tray = next(i for i in cat if i["name"] == "Burger tray")
    assert tray["price"] == "$45.00" and tray["unit_price"] == "$0.09" and "count" not in tray["stock"][0]
    # a size grid: a quantity for each size, one colour
    lines = [{"item_id": shirt["id"], "choice": "Black", "size": s, "qty": q}
             for s, q in (("S", 2), ("M", 3), ("L", 0))]
    r = client.post(f"{B}/orders/preview", headers=shop["mgr"],
                    json={"location_id": a, "lines": lines, "method": "pickup"}).json()
    assert [x["qty"] for x in r["lines"]] == [2, 3] and r["subtotal"] == "$62.50"
    assert r["tax_lines"][0]["name"] == "GST" and r["tax_lines"][0]["amount"] == "$3.13"
    assert r["total"] == "$65.63"
    bad = client.post(f"{B}/orders/preview", headers=shop["mgr"], json={
        "location_id": a, "lines": [{"item_id": shirt["id"], "size": "M", "qty": 1}]})
    assert bad.status_code == 422 and "colour" in bad.json()["detail"].lower()
    # min and max
    item(client, admin, shop["brand"], name="Gift card envelopes", min_qty=5, max_qty=50,
         category="gift_cards")
    env = next(i for i in client.get(f"{B}/catalog?location_id={a}", headers=shop["mgr"]).json()
               if i["name"] == "Gift card envelopes")
    r = order(client, shop["mgr"], a, [{"item_id": env["id"], "qty": 2}])
    assert r.status_code == 422 and "smallest order is 5" in r.json()["detail"]
    # a hidden item is not offered and cannot be ordered
    body = {k: tray[k] for k in ("category", "name", "code", "sell_by", "pack_size")}
    client.put(f"{B}/items/{tray['id']}", headers=admin, json={**body, "price": "45", "active": False})
    assert not any(i["id"] == tray["id"] for i in client.get(f"{B}/catalog?location_id={a}",
                                                              headers=shop["mgr"]).json())
    assert order(client, shop["mgr"], a, [{"item_id": tray["id"], "qty": 1}]).status_code == 422
    # stock counting: low and out, with an alert to Corporate
    client.put(f"{B}/items/{tray['id']}", headers=admin, json={**body, "price": "45", "stock_mode": "count",
                                                               "low_at": 5})
    r = client.post(f"{B}/items/{tray['id']}/stock", headers=admin, json={"counts": {"|": 20}})
    assert r.json()["stock"][0]["count"] == 20 and r.json()["stock_state"] == "in_stock"
    client.post(f"{B}/items/{tray['id']}/stock", headers=admin, json={"add": {"|": -16}})
    assert [n.kind for n in corp_notices("stock")] == ["stock"]
    assert "low: 4 left" in corp_notices("stock")[0].message
    # favourites
    assert client.post(f"{B}/items/{shirt['id']}/favourite", headers=shop["mgr"]).status_code == 200
    cat = client.get(f"{B}/catalog?location_id={a}", headers=shop["mgr"]).json()
    assert [i["name"] for i in cat if i["favourite"]] == ["Team T-shirt"]


def test_submit_emails_and_prices_are_kept(client, shop):
    a = shop["a"]
    r = order(client, shop["mgr"], a, [{"item_id": shop["tray"]["id"], "qty": 2}],
              needed_by=TOMORROW, notes="Back door please")
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["number"] == "BTB-00001" and o["status"] == "submitted"
    assert o["subtotal"] == "$90.00" and o["delivery"] is None and o["total"] == "$94.50"
    assert o["address"].startswith("1201 Kensington Rd NW, Calgary, AB")
    assert o["timeline"][0]["status"] == "submitted"
    new = corp_notices("new")[0]
    assert new.email_to == "orders@example.com, ops@example.com" and "Back door please" in new.body
    assert "2 x Burger tray [TR-1], case of 500, $45.00 each = $90.00" in new.body
    assert "submitted" in kinds(uid(client, shop["mgr"]))
    with SessionLocal() as db:  # the location's own email gets the confirmation too
        assert db.scalar(select(Notice).where(Notice.user_id == "-")).email_to == "sam@example.com"
    # a price change does not touch the submitted order
    t = shop["tray"]
    client.put(f"{B}/items/{t['id']}", headers=shop["admin"], json={
        "category": "packaging", "name": t["name"], "code": "TR-1", "sell_by": t["sell_by"],
        "pack_size": 500, "price": "50.00"})
    assert client.get(f"{B}/orders/{o['id']}", headers=shop["mgr"]).json()["total"] == "$94.50"
    # an edit while Submitted keeps the price the item was ordered at
    r = client.put(f"{B}/orders/{o['id']}", headers=shop["mgr"], json={
        "lines": [{"item_id": t["id"], "qty": 3}], "method": "pickup"})
    assert r.status_code == 200 and r.json()["subtotal"] == "$135.00" and r.json()["delivery"] == "$0.00"
    # numbers go up
    assert order(client, shop["mgr"], a, [{"item_id": t["id"], "qty": 1}]).json()["number"] == "BTB-00002"
    # needed-by in the past
    assert order(client, shop["mgr"], a, [{"item_id": t["id"], "qty": 1}],
                 needed_by="2020-01-01").status_code == 422


def test_bc_pst_is_not_charged_on_delivery(client, shop):
    o = order(client, shop["cmgr"], shop["c"], [{"item_id": shop["tray"]["id"], "qty": 1}]).json()
    assert [t["name"] for t in o["tax_lines"]] == ["GST", "PST"]
    r = client.post(f"{B}/orders/{o['id']}/review", headers=shop["admin"], json={
        "action": "approve", "delivery": "20.00",
        "lines": [{"id": ln["id"], "qty_ok": ln["qty"], "state": "ok"} for ln in o["lines"]]})
    o = r.json()
    assert o["status"] == "approved" and o["delivery"] == "$20.00"
    gst, pst = o["tax_lines"]
    assert gst["amount"] == "$3.25" and pst["amount"] == "$3.15"  # 5% of 65.00, 7% of 45.00
    assert o["total"] == "$71.40"


def test_review_change_accept_reject_and_cancel(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    lines = [{"item_id": shop["shirt"]["id"], "choice": "Black", "size": s, "qty": 4} for s in ("M", "L")]
    o = order(client, mgr, a, lines).json()
    m, l = o["lines"]
    # Corporate: M only 2, L on backorder
    r = client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": m["id"], "qty_ok": 2, "state": "ok"},
                                       {"id": l["id"], "qty_ok": 4, "state": "backordered"}]})
    o = r.json()
    assert o["status"] == "changed" and "4 → 2" in o["change_note"] and "backordered" in o["change_note"]
    assert "changed" in kinds(uid(client, mgr))
    assert client.post(f"{B}/orders/{o['id']}/review", headers=admin,
                       json={"action": "approve"}).status_code == 409
    o = client.post(f"{B}/orders/{o['id']}/accept", headers=mgr).json()
    assert o["status"] == "approved" and o["subtotal"] == "$75.00"
    # after approval only Corporate cancels: the location asks
    assert client.post(f"{B}/orders/{o['id']}/cancel", headers=mgr, json={}).status_code == 409
    assert client.put(f"{B}/orders/{o['id']}", headers=mgr, json={"lines": lines}).status_code == 409
    r = client.post(f"{B}/orders/{o['id']}/cancel-request", headers=mgr, json={"reason": "Wrong colour"})
    assert r.json()["cancel_request"]["reason"] == "Wrong colour"
    assert corp_notices("cancel_request")[0].email_to
    r = client.post(f"{B}/orders/{o['id']}/cancel-answer", headers=admin, json={"accept": False, "note": "Already printed"})
    assert r.json()["status"] == "approved" and "cancel_answer" in kinds(uid(client, mgr))
    client.post(f"{B}/orders/{o['id']}/cancel-request", headers=mgr, json={"reason": "Please"})
    r = client.post(f"{B}/orders/{o['id']}/cancel-answer", headers=admin, json={"accept": True})
    assert r.json()["status"] == "cancelled"
    # reject needs a reason; the location cancels while Submitted
    o2 = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 1}]).json()
    assert client.post(f"{B}/orders/{o2['id']}/review", headers=admin,
                       json={"action": "reject"}).status_code == 422
    r = client.post(f"{B}/orders/{o2['id']}/review", headers=admin,
                    json={"action": "reject", "reason": "Use the new tray"})
    assert r.json()["status"] == "rejected" and "rejected" in kinds(uid(client, mgr))
    o3 = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 1}]).json()
    assert client.post(f"{B}/orders/{o3['id']}/cancel", headers=mgr, json={}).json()["status"] == "cancelled"
    assert corp_notices("cancelled")


def test_delivery_price_parts_receipt_and_closing(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    client.put(f"{B}/items/{shop['tray']['id']}", headers=admin, json={
        "category": "packaging", "name": "Burger tray", "sell_by": "case of 500", "pack_size": 500,
        "price": "45", "stock_mode": "count", "low_at": 2})
    client.post(f"{B}/items/{shop['tray']['id']}/stock", headers=admin, json={"counts": {"|": 10}})
    o = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 6}]).json()
    ln = o["lines"][0]
    o = client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": ln["id"], "qty_ok": 6, "state": "ok"}]}).json()
    assert o["status"] == "approved" and o["needs_delivery_price"]
    client.post(f"{B}/orders/{o['id']}/status", headers=admin, json={"status": "preparing"})
    # the delivery price comes first
    r = client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {ln["id"]: 4}})
    assert r.status_code == 409
    o = client.post(f"{B}/orders/{o['id']}/delivery", headers=admin, json={"price": "15"}).json()
    assert o["delivery"] == "$15.00" and o["total"] == "$299.25"  # 270 + 15 + 5% GST
    assert "delivery_price" in kinds(uid(client, mgr))
    # part 1: 4 cases; 2 still to come
    o = client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {ln["id"]: 4}}).json()
    assert o["status"] == "shipped" and o["to_come"] == 2 and o["parts"][0]["next"] == "out"
    tray = next(i for i in client.get(f"{B}/catalog?brand_id={shop['brand']}", headers=admin).json()
                if i["name"] == "Burger tray")
    assert tray["stock"][0]["count"] == 6
    assert client.post(f"{B}/orders/{o['id']}/parts/1/status", headers=admin,
                       json={"status": "shipped"}).status_code == 409
    client.post(f"{B}/orders/{o['id']}/parts/1/status", headers=admin, json={"status": "out"})
    o = client.post(f"{B}/orders/{o['id']}/parts/1/status", headers=admin, json={"status": "delivered"}).json()
    assert o["status"] == "backordered"  # part 1 arrived, the rest is still to come
    # receipt with a signature
    assert client.post(f"{B}/orders/{o['id']}/parts/1/receive", headers=admin,
                       json={"signed_name": "x"}).status_code == 403
    o = client.post(f"{B}/orders/{o['id']}/parts/1/receive", headers=mgr,
                    json={"signed_name": "Mgr", "signature": PNG}).json()
    assert o["parts"][0]["signed_name"] == "Mgr" and o["parts"][0]["signature"]
    sig = client.get(o["parts"][0]["signature"], headers=mgr)
    assert sig.status_code == 200 and sig.content.startswith(b"\x89PNG")
    assert client.get(o["parts"][0]["signature"], headers=shop["bmgr"]).status_code == 404
    assert o["status"] != "closed"
    # part 2, the rest; then closed once received
    o = client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {ln["id"]: 2}}).json()
    assert o["to_come"] == 0
    tray = next(i for i in client.get(f"{B}/catalog?brand_id={shop['brand']}", headers=admin).json()
                if i["name"] == "Burger tray")
    assert tray["stock"][0]["count"] == 4
    o = client.post(f"{B}/orders/{o['id']}/parts/2/receive", headers=mgr, json={"signed_name": "Mgr"}).json()
    assert o["status"] == "closed" and o["closed_at"]
    assert [t["status"] for t in o["timeline"]][-1] == "closed"
    # a problem with a photo after it arrived
    f = client.post(f"{B}/files?location_id={a}&kind=problem&name=box.jpg", headers=mgr, content=JPEG).json()
    r = client.post(f"{B}/orders/{o['id']}/problems", headers=mgr, json={
        "kind": "damaged", "text": "One case crushed", "line_ids": [ln["id"]], "photos": [f["id"]]})
    assert r.json()["problems"][0]["items"] == ["Burger tray"]
    assert "crushed" in corp_notices("problem")[0].message
    assert client.get(r.json()["problems"][0]["photos"][0], headers=admin).status_code == 200
    r = client.post(f"{B}/orders/{o['id']}/problems/p1/answer", headers=admin, json={"text": "Credit sent"})
    assert r.json()["problems"][0]["status"] == "resolved"


def test_pickup_backorder_and_cancel_the_rest(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    o = order(client, mgr, a, [{"item_id": shop["shirt"]["id"], "choice": "White", "size": "S", "qty": 3},
                               {"item_id": shop["tray"]["id"], "qty": 1}], method="pickup").json()
    s, t = o["lines"]
    o = client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": s["id"], "qty_ok": 3, "state": "backordered"},
                                       {"id": t["id"], "qty_ok": 1, "state": "ok"}]}).json()
    o = client.post(f"{B}/orders/{o['id']}/accept", headers=mgr).json()
    o = client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {t["id"]: 1}}).json()
    assert o["status"] == "ready" and o["parts"][0]["next"] == "delivered"
    assert "ready for pickup" in kinds_text(uid(client, mgr))
    o = client.post(f"{B}/orders/{o['id']}/parts/1/receive", headers=mgr, json={"signed_name": "Picker"}).json()
    assert o["status"] == "backordered" and o["to_come"] == 3
    o = client.post(f"{B}/orders/{o['id']}/lines/{s['id']}/cancel-rest", headers=admin,
                    json={"reason": "Discontinued"}).json()
    assert o["status"] == "closed" and o["subtotal"] == "$45.00"


def kinds_text(user_id):
    with SessionLocal() as db:
        return " ".join(n.message for n in db.scalars(select(Notice).where(Notice.user_id == user_id)))


def test_custom_flyer_needs_an_approved_proof(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    r = order(client, mgr, a, [{"item_id": shop["flyer"]["id"], "qty": 1,
                                "fields": {"Location name": "Kensington"}}], method="pickup")
    assert r.status_code == 422 and "Offer" in r.json()["detail"]
    o = order(client, mgr, a, [{"item_id": shop["flyer"]["id"], "qty": 1, "fields": {
        "Location name": "Kensington", "Offer": "2 for 1 Tuesdays"}}], method="pickup").json()
    ln = o["lines"][0]
    assert ln["fields"]["Offer"] == "2 for 1 Tuesdays"
    o = client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": ln["id"], "qty_ok": 1, "state": "ok"}]}).json()
    assert client.post(f"{B}/orders/{o['id']}/parts", headers=admin,
                       json={"lines": {ln["id"]: 1}}).status_code == 409
    f = client.post(f"{B}/files?brand_id={shop['brand']}&kind=proof&name=proof.pdf", headers=admin,
                    content=b"%PDF-1.4 test").json()
    o = client.post(f"{B}/orders/{o['id']}/lines/{ln['id']}/proof", headers=admin, json={"file_id": f["id"]}).json()
    assert o["lines"][0]["proof_state"] == "sent" and "proof" in kinds(uid(client, mgr))
    assert client.post(f"{B}/orders/{o['id']}/lines/{ln['id']}/proof-answer", headers=mgr,
                       json={"ok": False}).status_code == 422
    o = client.post(f"{B}/orders/{o['id']}/lines/{ln['id']}/proof-answer", headers=mgr,
                    json={"ok": True}).json()
    assert o["lines"][0]["proof_state"] == "checked"
    o = client.post(f"{B}/orders/{o['id']}/lines/{ln['id']}/proof-answer", headers=admin,
                    json={"ok": True}).json()
    assert o["lines"][0]["proof_state"] == "approved"
    assert client.post(f"{B}/orders/{o['id']}/parts", headers=admin,
                       json={"lines": {ln["id"]: 1}}).status_code == 200
    assert client.get(o["lines"][0]["proof"], headers=mgr).content.startswith(b"%PDF")


def test_trays_first_while_the_flyer_waits_for_its_proof(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    o = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 1},
                               {"item_id": shop["flyer"]["id"], "qty": 1,
                                "fields": {"Location name": "Kensington", "Offer": "Free fries"}}],
              method="pickup").json()
    o = client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={"action": "approve"}).json()
    tray = next(ln for ln in o["lines"] if ln["name"] == "Burger tray")
    o = client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {tray["id"]: 1}}).json()
    assert o["status"] == "ready" and o["to_come"] == 1
    o = client.post(f"{B}/orders/{o['id']}/parts/1/receive", headers=mgr, json={"signed_name": "Mo"}).json()
    # Only the flyer is left and it is waiting for its proof: still being prepared, not backordered
    assert o["status"] == "preparing" and o["can"]["receive"] is False


def test_budget_limit_warns_and_corporate_sees_it(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    r = client.post(f"{B}/budgets?brand_id={shop['brand']}", headers=admin,
                    json={"location_id": a, "category": "packaging", "period": "month", "amount": "100"})
    assert r.status_code == 200 and r.json()["amount"] == "$100.00"
    assert order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 2}]).status_code == 200
    p = client.post(f"{B}/orders/preview", headers=mgr, json={
        "location_id": a, "lines": [{"item_id": shop["tray"]["id"], "qty": 1}]}).json()
    assert "already $90.00" in p["budget"][0]
    r = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 1}])
    assert r.status_code == 422 and "Send it anyway" in r.json()["detail"]
    r = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 1}], over_budget_ok=True)
    assert r.status_code == 200 and "Over the monthly limit" in r.json()["over_budget"]
    # uniforms are not packaging
    assert order(client, mgr, a, [{"item_id": shop["shirt"]["id"], "choice": "Black", "size": "M",
                                   "qty": 20}]).status_code == 200


def test_reorder_starter_kit_and_size_lists(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    o = order(client, mgr, a, [{"item_id": shop["tray"]["id"], "qty": 2},
                               {"item_id": shop["shirt"]["id"], "choice": "Black", "size": "L", "qty": 1}]).json()
    r = client.get(f"{B}/orders/{o['id']}/reorder", headers=mgr).json()
    assert [x["qty"] for x in r["lines"]] == [2, 1] and r["skipped"] == []
    t = shop["tray"]
    client.put(f"{B}/items/{t['id']}", headers=admin, json={"name": t["name"], "price": "45", "active": False})
    r = client.get(f"{B}/orders/{o['id']}/reorder", headers=mgr).json()
    assert len(r["lines"]) == 1 and r["skipped"] == ["Burger tray"]
    # starter kit set by Corporate
    r = client.put(f"{B}/settings?brand_id={shop['brand']}", headers=admin, json={
        "emails": ["orders@example.com"], "starter_kit": [
            {"item_id": shop["shirt"]["id"], "choice": "Black", "size": "M", "qty": 6},
            {"item_id": shop["flyer"]["id"], "qty": 2}]})
    assert [k["name"] for k in r.json()["starter_kit"]] == ["Team T-shirt", "Opening flyer"]
    kit = client.get(f"{B}/starter-kit?location_id={a}", headers=mgr).json()
    assert [x["qty"] for x in kit["lines"]] == [6, 2]
    r = order(client, mgr, a, kit["lines"][:1], kind="starter")
    assert r.json()["kind"] == "starter"
    # size lists
    r = client.put(f"{B}/setup?location_id={a}", headers=mgr, json={"size_lists": [
        {"name": "Kitchen team", "people": [{"name": "Ana", "size": "M"}, {"name": "Bo", "size": "L"},
                                            {"name": "", "size": "S"}]}]})
    assert r.json()["size_lists"][0]["people"] == [{"name": "Ana", "size": "M"}, {"name": "Bo", "size": "L"}]
    assert client.get(f"{B}/home?location_id={a}", headers=mgr).json()["size_lists"][0]["name"] == "Kitchen team"


def test_repeat_orders_and_unconfirmed_reminder(client, shop):
    a, admin, mgr = shop["a"], shop["admin"], shop["mgr"]
    first = (date.today() + timedelta(days=3)).isoformat()
    r = client.post(f"{B}/recurring", headers=mgr, json={
        "location_id": a, "name": "Envelopes", "every_months": 3, "next_date": first,
        "lines": [{"item_id": shop["tray"]["id"], "qty": 1}], "method": "pickup"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    later = utcnow() + timedelta(days=4)
    with SessionLocal() as db:
        bo.sweep(db, later)
    with SessionLocal() as db:
        rec = db.get(BoRecurring, rid)
        o = db.get(BoOrder, rec.last_order_id)
        assert o.kind == "repeat" and o.status == "submitted" and o.placed_by_name == "Mgr"
        assert rec.next_date.isoformat() > first
    assert any(n.message.startswith("New order") for n in corp_notices("new"))
    # the person who set it up leaves: the repeat order pauses
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == "mgr@example.com"))
        u.active = False
        rec = db.get(BoRecurring, rid)
        rec.next_date = date.today()
        db.commit()
    with SessionLocal() as db:
        bo.sweep(db, later + timedelta(days=200))
        assert db.get(BoRecurring, rid).active is False
    # delivered but not confirmed
    o = order(client, shop["bmgr"], shop["b"], [{"item_id": shop["tray"]["id"], "qty": 1}], method="pickup").json()
    ln = o["lines"][0]
    client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": ln["id"], "qty_ok": 1, "state": "ok"}]})
    client.post(f"{B}/orders/{o['id']}/parts", headers=admin, json={"lines": {ln["id"]: 1}})
    client.post(f"{B}/orders/{o['id']}/parts/1/status", headers=admin, json={"status": "delivered"})
    with SessionLocal() as db:
        bo.sweep(db, utcnow() + timedelta(days=1))
    assert "confirm" not in kinds(uid(client, shop["bmgr"]))
    with SessionLocal() as db:
        bo.sweep(db, utcnow() + timedelta(days=4))
        bo.sweep(db, utcnow() + timedelta(days=5))
    assert kinds(uid(client, shop["bmgr"])).count("confirm") == 1


def test_reports_export_and_copying_owners(client, shop):
    a, b, admin = shop["a"], shop["b"], shop["admin"]
    client.put(f"{B}/me/prefs", headers=shop["owner"], json={"copy_me": True})
    o = order(client, shop["mgr"], a, [{"item_id": shop["tray"]["id"], "qty": 2}]).json()
    order(client, shop["bmgr"], b, [{"item_id": shop["tray"]["id"], "qty": 1}])
    order(client, shop["cmgr"], shop["c"], [{"item_id": shop["shirt"]["id"], "choice": "Black",
                                             "size": "S", "qty": 4}])
    client.post(f"{B}/orders/{o['id']}/review", headers=admin, json={
        "action": "approve", "lines": [{"id": o["lines"][0]["id"], "qty_ok": 2, "state": "ok"}]})
    assert "approved" in kinds(uid(client, shop["owner"]))  # the owner asked to be copied
    r = client.get(f"{B}/reports?brand_id={shop['brand']}", headers=admin).json()
    assert r["totals"]["orders"] == 3 and r["items"][0]["name"] == "Team T-shirt"
    assert {x["location"] for x in r["locations"]} == {"Kensington", "Red Deer South", "Victoria"}
    own = client.get(f"{B}/reports?location_id={a}&all_locations=true", headers=shop["owner"]).json()
    assert {x["location"] for x in own["locations"]} == {"Kensington", "Red Deer South"}
    mine = client.get(f"{B}/reports?location_id={a}&all_locations=true", headers=shop["mgr"]).json()
    assert [x["location"] for x in mine["locations"]] == ["Kensington"]
    assert client.get(f"{B}/reports?location_id={a}", headers=shop["staff"]).status_code == 403
    csv_ = client.get(f"{B}/orders.csv?brand_id={shop['brand']}", headers=admin)
    assert csv_.status_code == 200 and csv_.text.count("BTB-0000") == 3
    assert "Burger tray" in csv_.text and "Victoria" in csv_.text
    # messages both ways
    client.post(f"{B}/orders/{o['id']}/messages", headers=shop["mgr"], json={"text": "Any update?"})
    assert corp_notices("message")
    client.post(f"{B}/orders/{o['id']}/messages", headers=admin, json={"text": "Ships Monday"})
    assert "message" in kinds(uid(client, shop["mgr"]))
    # alerts for Corporate and the location
    assert client.get(f"{B}/alerts?brand_id={shop['brand']}", headers=admin).json()
    assert client.post(f"{B}/alerts/read", headers=shop["mgr"], json={"location_id": a}).json()["read"] >= 1


def test_records_kept_7_years(client, shop):
    o = order(client, shop["mgr"], shop["a"], [{"item_id": shop["tray"]["id"], "qty": 1}]).json()
    client.post(f"{B}/orders/{o['id']}/cancel", headers=shop["mgr"], json={})
    with SessionLocal() as db:
        bo.purge(db, utcnow() + timedelta(days=6 * 366))
        assert db.get(BoOrder, o["id"])
        bo.purge(db, utcnow() + timedelta(days=7 * 366 + 2))
        assert db.get(BoOrder, o["id"]) is None


def test_corporate_home_and_settings(client, shop):
    admin = shop["admin"]
    order(client, shop["mgr"], shop["a"], [{"item_id": shop["tray"]["id"], "qty": 1}])
    h = client.get(f"{B}/corp?brand_id={shop['brand']}", headers=admin).json()
    assert h["counts"]["new"] == 1 and len(h["locations"]) == 3
    assert client.get(f"{B}/corp?brand_id={shop['brand']}", headers=shop["owner"]).status_code == 403
    s = client.get(f"{B}/settings?brand_id={shop['brand']}", headers=admin).json()
    assert s["taxes"]["AB"] == [{"name": "GST", "rate": "5", "on_delivery": True}]
    assert s["taxes"]["ON"][0]["name"] == "HST"
    r = client.put(f"{B}/settings?brand_id={shop['brand']}", headers=admin, json={"emails": ["not-an-email"]})
    assert r.status_code == 422
    r = client.put(f"{B}/settings?brand_id={shop['brand']}", headers=admin, json={
        "emails": ["orders@example.com"], "taxes": {"AB": [{"name": "GST", "rate": "6"}]}})
    assert r.json()["taxes"]["AB"][0]["rate"] == "6"
    o = order(client, shop["mgr"], shop["a"], [{"item_id": shop["tray"]["id"], "qty": 2}], method="pickup").json()
    assert o["tax_lines"][0]["amount"] == "$5.40"
    assert client.get(f"{B}/status", headers=admin).json()["brands"][0]["name"] == "Between the Buns"
