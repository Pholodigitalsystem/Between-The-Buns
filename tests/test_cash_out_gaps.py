"""Cash Out: the manager's set-up, alerts, the next shift's view, corrections and the overview."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app import cash
from app.db import SessionLocal
from app.models import Location, Notice, OsProduct, Record, utcnow
from tests.test_phase1 import PNG, TODAY, cash_out, person, shop, turn_on  # noqa: F401 - shop is a fixture

CO = "/api/cash-out"


def setup(client, shop, **kw):
    body = {"location_id": shop["a"], "tills": ["Till 1"], **kw}
    r = client.put(f"{CO}/settings", headers=shop["mgr"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


def notices(prefix):
    with SessionLocal() as db:
        return list(db.scalars(select(Notice).where(Notice.module == cash.MODULE, Notice.key.like(prefix + "%"))))


def submitted(client, shop, who="staff", **kw):
    co = client.post(f"{CO}/cash_out", headers=shop[who], json=cash_out(shop["a"], **kw))
    assert co.status_code == 200, co.text
    r = client.post(f"{CO}/cash_out/{co.json()['id']}/submit", headers=shop[who])
    assert r.status_code == 200, r.text
    return r.json()


def photo(client, h, loc):
    r = client.post("/api/photos", headers=h, json={"location_id": loc, "data_url": "data:image/png;base64," + PNG})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_only_a_manager_sets_up_cash_out(client, shop):
    st = client.get(f"{CO}/settings?location_id={shop['a']}", headers=shop["staff"]).json()
    assert st["float"] is None and st["limit"] == 2 and st["tills"] == ["Till 1"] and st["may_change"] is False
    assert client.put(f"{CO}/settings", headers=shop["staff"],
                      json={"location_id": shop["a"], "float": 300}).status_code == 403
    sam = next(p["id"] for p in st["people"] if p["name"] == "Sam")
    st = setup(client, shop, float=300, limit=5, owner_alert=True, second_person=False, approve_hours=12,
               tills=["Front", "Drive thru", "front"], drivers=["Ali", "Bo"],
               count_items=[{"name": "Gift cards", "expected": 10}, {"name": "Gift cards"}],
               duties={"0": {"end_of_day": sam}})
    assert st["tills"] == ["Front", "Drive thru"] and st["count_items"] == [{"name": "Gift cards", "expected": 10}]
    assert st["duty_names"]["0"]["end_of_day"] == "Sam" and st["updated_by"] == "Mgr"
    bad = [{"float": -1}, {"limit": 5000}, {"approve_hours": 0}, {"duties": {"9": {}}},
           {"duties": {"1": {"end_of_day": "someone-else"}}}]
    for b in bad:
        r = client.put(f"{CO}/settings", headers=shop["mgr"], json={"location_id": shop["a"], **b})
        assert r.status_code == 422, b
    log = [e["summary"] for e in client.get("/api/audit", headers=shop["admin"]).json()]
    assert "Cash Out set-up changed for Kensington" in log


def test_the_float_is_set_by_the_manager_and_the_limit_colours(client, shop):
    setup(client, shop, float=200, limit=10)
    # Sam types 250, the manager's 200 is kept: counted 620 = 200 + 500 - 80, so 0 over
    co = client.post(f"{CO}/cash_out", headers=shop["staff"], json=cash_out(shop["a"], opening_float=250)).json()
    assert co["opening_float"] == 200 and co["colour"] == "green"
    # $8 short is yellow under a $10 limit (red under the $2 default)
    body = cash_out(shop["a"], counts={"d100": 6, "d10": 1, "d2": 1})   # 612
    co = client.put(f"{CO}/cash_out/{co['id']}", headers=shop["staff"], json=body).json()
    assert co["over_short"] == -8 and co["colour"] == "yellow"
    assert cash.colour(-8) == "red" and cash.colour(-10.01, 10) == "red"


def test_a_red_count_and_an_open_ticket_alert_the_manager_and_owner(client, shop):
    person(client, shop["admin"], "owner", "own@example.com", [shop["a"]])
    co = submitted(client, shop, counts={"d100": 6}, over_short_comment="Gave wrong change")                     # 600: $20 short
    red = notices(f"co-red:{co['id']}")
    assert red and all("short" in n.message.lower() or "20" in n.message for n in red)
    assert len(red) == 1                                                  # the manager only
    setup(client, shop, owner_alert=True)
    co = submitted(client, shop, counts={"d100": 6}, over_short_comment="Gave wrong change", open_ticket=True, open_ticket_details="Table 4 unpaid",
                   till="Till 1", type="shift_changeover")
    assert len(notices(f"co-red:{co['id']}")) == 2                       # the manager and the owner
    assert len(notices(f"co-ticket:{co['id']}")) == 1


def test_staff_who_disagree_with_the_count_alert_the_manager(client, shop):
    co = submitted(client, shop)
    r = client.post(f"{CO}/cash_out/{co['id']}/handover", headers=shop["staff2"],
                    json={"status": "disagreed", "comment": "The drawer had $20 less"})
    assert r.status_code == 200, r.text
    assert len(notices(f"co-disagree:{co['id']}")) == 1


def test_the_sweep_tells_of_missing_and_unapproved_cash_outs(client, shop):
    setup(client, shop, tills=["Till 1", "Till 2"], approve_hours=24)
    person(client, shop["admin"], "owner", "own@example.com", [shop["a"]])
    with SessionLocal() as db:
        loc = db.get(Location, shop["a"])
        from app.checklist import business_day
        day = business_day(loc)
    yday = (day - timedelta(days=1)).isoformat()
    co = submitted(client, shop, date=yday)
    with SessionLocal() as db:
        from app.models import LocationModule
        for lm in db.scalars(select(LocationModule).where(LocationModule.location_id == shop["a"])):
            lm.changed_at = utcnow() - timedelta(days=5)
        r = db.get(Record, co["id"])
        r.data = {**r.data, "submitted_at": (utcnow() - timedelta(hours=30)).isoformat()}
        db.commit()
        cash.sweep(db)
        cash.sweep(db)                                                     # twice: told once
    missing = notices(f"co-missing:{shop['a']}:{yday}")
    assert [n.message for n in missing] == [f"No end-of-day cash out was submitted for Till 2 on "
                                            f"{datetime.fromisoformat(yday):%a %b %d}."]
    late = notices(f"co-late:{co['id']}")
    assert len(late) == 1 and "Not approved after 24 hours" in late[0].message


def test_the_next_shift_sees_the_handover_and_open_tickets(client, shop):
    sam = next(p["id"] for p in client.get(f"{CO}/settings?location_id={shop['a']}", headers=shop["mgr"])
               .json()["people"] if p["name"] == "Kim")
    with SessionLocal() as db:
        from app.checklist import business_day
        wd = str(business_day(db.get(Location, shop["a"])).weekday())
    setup(client, shop, duties={wd: {"end_of_day": sam}})
    pic = photo(client, shop["staff"], shop["a"])
    co = submitted(client, shop, handover_note="Fryer 2 is slow", handover_photos=[pic],
                   open_ticket=True, open_ticket_details="Table 4 left without paying")
    s = client.get(f"{CO}/shift?location_id={shop['a']}", headers=shop["staff2"]).json()
    assert s["last"][0]["handover_note"] == "Fryer 2 is slow" and s["last"][0]["handover_photos"] == [pic]
    assert [t["id"] for t in s["tickets"]] == [co["id"]]
    assert s["duty"]["end_of_day"] == "Kim" and s["mine"] == ["end_of_day"]
    url = f"{CO}/cash_out/{co['id']}/ticket"
    assert client.post(url, headers=shop["staff2"], json={"note": "x"}).status_code == 422
    r = client.post(url, headers=shop["staff2"], json={"note": "Paid by phone"})
    assert r.status_code == 200 and r.json()["ticket_closed_by"] == "Kim"
    assert client.post(url, headers=shop["staff2"], json={"note": "Paid by phone"}).status_code == 409
    assert client.get(f"{CO}/shift?location_id={shop['a']}", headers=shop["staff2"]).json()["tickets"] == []


def test_the_safe_deposit_is_stamped_and_checked_by_someone_else(client, shop):
    co = client.post(f"{CO}/cash_out", headers=shop["staff"],
                     json=cash_out(shop["a"], safe_deposit_confirmed=True, safe_deposit_amount=420)).json()
    assert co["deposit_by"] == "Sam" and co["deposit_at"]
    url = f"{CO}/cash_out/{co['id']}/second-check"
    assert client.post(url, headers=shop["staff"]).status_code == 403          # not the one who counted
    r = client.post(url, headers=shop["staff2"])
    assert r.status_code == 200 and r.json()["second_by"] == "Kim"
    assert client.post(url, headers=shop["mgr"]).status_code == 409
    setup(client, shop, second_person=False)
    co = client.post(f"{CO}/cash_out", headers=shop["staff"],
                     json=cash_out(shop["a"], type="shift_changeover", safe_deposit_confirmed=True)).json()
    assert client.post(f"{CO}/cash_out/{co['id']}/second-check", headers=shop["staff2"]).status_code == 409


def test_a_manager_correction_keeps_the_original(client, shop):
    co = submitted(client, shop)
    body = cash_out(shop["a"], cash_sales=520, counts={"d100": 6, "d20": 2})   # 640
    assert client.put(f"{CO}/cash_out/{co['id']}", headers=shop["staff"], json=body).status_code == 423
    r = client.put(f"{CO}/cash_out/{co['id']}", headers=shop["mgr"], json=body)
    assert r.status_code == 422 and "reason" in r.json()["detail"].lower()
    r = client.put(f"{CO}/cash_out/{co['id']}", headers=shop["mgr"],
                   json={**body, "correction_reason": "POS report was re-run"})
    assert r.status_code == 200, r.text
    fix = r.json()["corrections"][-1]
    assert fix["by"] == "Mgr" and fix["reason"] == "POS report was re-run"
    sales = next(c for c in fix["changes"] if c["field"] == "cash_sales")
    assert sales["old"] == "500" and sales["new"] == "520"
    # a purchase someone else made: the manager gives a reason too
    p = {"location_id": shop["a"], "date": TODAY, "vendor": "Costco", "amount": 30, "payment": "cash",
         "photo_id": photo(client, shop["staff"], shop["a"])}
    rec = client.post(f"{CO}/purchase", headers=shop["staff"], json=p).json()
    assert rec["bought_by"] == "Sam"
    assert client.put(f"{CO}/purchase/{rec['id']}", headers=shop["mgr"], json={**p, "amount": 35}).status_code == 422
    r = client.put(f"{CO}/purchase/{rec['id']}", headers=shop["mgr"],
                   json={**p, "amount": 35, "bought_by": "Kim", "correction_reason": "Receipt says $35"})
    assert r.status_code == 200 and r.json()["bought_by"] == "Kim"
    assert r.json()["corrections"][0]["changes"][0]["old"] == "30"


def test_wastage_is_picked_from_the_product_list(client, shop):
    assert turn_on(client, shop["admin"], shop["a"], module="order_sheet").status_code == 200
    with SessionLocal() as db:
        loc = db.get(Location, shop["a"])
        p = OsProduct(brand_id=loc.brand_id, location_id=loc.id, name="Burger buns", unit="each", last_price=0.4)
        db.add(p)
        db.commit()
        pid = p.id
    items = client.get(f"{CO}/waste-items?location_id={shop['a']}", headers=shop["staff"]).json()["items"]
    assert items == [{"key": f"order_sheet:{pid}", "group": "Order Sheet products", "name": "Burger buns",
                      "unit": "each", "cost": 0.4}]
    pic = photo(client, shop["staff"], shop["a"])
    w = {"location_id": shop["a"], "date": TODAY, "item": "typed", "qty": 10, "reason": "expired",
         "source_key": f"order_sheet:{pid}", "photos": [pic]}
    r = client.post(f"{CO}/wastage", headers=shop["staff"], json=w)
    assert r.status_code == 200, r.text
    assert r.json()["item"] == "Burger buns" and r.json()["cost"] == 4.0 and r.json()["photos"] == [pic]
    r = client.post(f"{CO}/wastage", headers=shop["staff"], json={**w, "source_key": "order_sheet:nope"})
    assert r.status_code == 422


def test_the_overview_shows_every_location(client, shop):
    assert client.get(f"{CO}/overview", headers=shop["staff"]).status_code == 403
    submitted(client, shop, counts={"d100": 6}, over_short_comment="Gave wrong change", open_ticket=True, open_ticket_details="Table 2")
    client.post(f"{CO}/cash_out", headers=shop["staff"], json=cash_out(shop["a"], type="shift_changeover"))
    client.post(f"{CO}/wastage", headers=shop["staff"], json={
        "location_id": shop["a"], "date": TODAY, "item": "Fries", "qty": 2, "unit_cost": 1.5, "reason": "dropped"})
    o = client.get(f"{CO}/overview", headers=shop["mgr"]).json()
    (row,) = o["locations"]
    assert row["name"] == "Kensington" and row["cash_outs"] == 1 and row["drafts"] == 1
    assert row["waiting"] == 1 and row["red"] == 1 and row["over_short"] == -20
    assert row["open_tickets"] == 1 and row["waste"] == 3.0
