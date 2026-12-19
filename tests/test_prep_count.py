"""Prep Count Sheet (SOP and Developer Specification 1.1). The tests run on their own clock: a
Wednesday a week or two ahead, 7:00 AM in Calgary. Made-up people and items only."""
import io
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import checklist as ck
from app import prep_count as pc
from app.db import SessionLocal
from app.models import AuditLog, Notice, PcLine, PcSheet, PcWaste
from app.routers import checklist as ckr
from app.routers import prep_count as pcr
from tests.test_phase1 import person, turn_on
from tests.test_portal import add

P = "/api/prep-count"
EDM = ck.zone(type("AB", (), {"province": "AB"}))


def at(day, h, m=0):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=EDM).astimezone(timezone.utc).replace(tzinfo=None)


@pytest.fixture()
def clock(monkeypatch):
    today = datetime.now(EDM).date()
    day = today + timedelta(days=7 + (2 - today.weekday()) % 7)  # a Wednesday
    state = {"day": day, "now": at(day, 7, 0)}
    fake = lambda: state["now"]  # noqa: E731
    for mod in (ck, ckr, pc, pcr):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    assert turn_on(client, auth, a["id"], module="prep_count").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth, "clock": clock}
    for key, role, email in [("owner", "owner", "own@example.com"), ("mgr", "manager", "mgr@example.com"),
                             ("cook", "staff", "sam@example.com"), ("cook2", "staff", "ria@example.com")]:
        s[key] = person(client, auth, role, email, [a["id"]])
    s["ids"] = {p["email"].split("@")[0]: p["id"] for p in client.get("/api/people", headers=auth).json()}
    return s


def call(client, method, h, path, body=None, ok=200):
    r = client.request(method, f"{P}/{path}", headers=h, json=body)
    assert r.status_code == ok, r.text
    return r.json() if "json" in r.headers.get("content-type", "") else r


def item(client, shop, name, ok=200, **kw):
    body = {"location_id": shop["a"], "name": name, "kind": "prep", "category": "Sauces", "unit": "quarts",
            "shelf": "3 days", "pars": [4, 4, 4, 5, 6, 6, 4], **kw}
    return call(client, "POST", shop["mgr"], "items", body, ok)


def setup(client, shop):
    """Ranch (sauces, par 4 on Wednesday), diced onion (vegetables, urgent, batch 2 pans) and a
    freezer pull. Sam has sauces and the freezer pull, Ria vegetables; Sam may count."""
    a = shop["a"]
    ranch = item(client, shop, "Ranch dressing")
    onion = item(client, shop, "Diced onion", category="Vegetables", unit="pans", batch="2", urgent=True,
                 shelf="48", pars=[6] * 7)
    chick = item(client, shop, "Chicken breast", kind="pull", category="Freezer pull", unit="cases", shelf="",
                 pars=[1, 1, 3, 1, 2, 2, 1])
    for cat, who in (("Sauces", "sam"), ("Vegetables", "ria"), ("Freezer pull", "sam")):
        call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": cat, "user_id": shop["ids"][who]})
    call(client, "PUT", shop["mgr"], "authority", {"location_id": a, "user_id": shop["ids"]["sam"], "active": True})
    return ranch, onion, chick


def home(client, h, shop, day=None):
    q = f"home?location_id={shop['a']}" + (f"&day={day}" if day else "")
    return call(client, "GET", h, q)


def line(h, name):
    return next(x for x in h["sheet"]["lines"] if x["name"] == name)


def edit(client, h, shop, ln, ok=200, **fields):
    body = {"location_id": shop["a"], "fields": list(fields), **{k: (str(v) if v is not None else None)
                                                                 for k, v in fields.items()}}
    if "final_reason" in fields:
        body["fields"] = [f for f in fields if f != "final_reason"]
    return call(client, "PUT", h, f"lines/{ln['id']}", body, ok)


def test_items_pars_and_who_sees_them(client, shop):
    a = shop["a"]
    item(client, shop, "No shelf", shelf="", ok=422)            # every prep item has a shelf life
    item(client, shop, "No unit", unit="", ok=422)
    call(client, "POST", shop["cook"], "items", {"location_id": a, "name": "x", "unit": "qt", "shelf": "1"}, ok=403)
    call(client, "POST", shop["owner"], "items", {"location_id": a, "name": "x", "unit": "qt", "shelf": "1"}, ok=403)
    ranch, onion, chick = setup(client, shop)
    item(client, shop, "ranch dressing", ok=409)
    assert ranch["shelf"] == "3 days" and onion["shelf"] == "2 days" and chick["kind_name"] == "Freezer pull"
    call(client, "GET", shop["cook"], f"items?location_id={a}", ok=403)       # staff never see par set-up
    owner_items = call(client, "GET", shop["owner"], f"items?location_id={a}")
    assert owner_items[0]["pars"]                                            # the owner reads them
    # a manager's par change and shelf life change are in the audit trail
    body = {**{k: ranch[k] for k in ("name", "kind", "category", "station", "unit")}, "location_id": a,
            "shelf": "4 days", "pars": [4, 4, 8, 5, 6, 6, 4]}
    call(client, "PUT", shop["mgr"], f"items/{ranch['id']}", body)
    with SessionLocal() as db:
        logs = [x.summary for x in db.scalars(select(AuditLog).where(AuditLog.entity == "prep_item"))]
        assert any("shelf life changed 3 days -> 4 days" in x for x in logs) and any("pars changed" in x for x in logs)
    # recipes: anyone opens them, managers edit them
    body["recipe"] = {"ingredients": [{"name": "Buttermilk", "qty": "2 L"}], "method": "Whisk.", "yield": "4 qt"}
    call(client, "PUT", shop["mgr"], f"items/{ranch['id']}", body)
    r = call(client, "GET", shop["cook2"], f"items/{ranch['id']}/recipe?location_id={a}")
    assert r["recipe"]["ingredients"][0]["name"] == "Buttermilk"


def test_the_days_sheet_make_pull_and_permissions(client, shop):
    ranch, onion, chick = setup(client, shop)
    h = home(client, shop["mgr"], shop)
    s = h["sheet"]
    assert s and len(s["lines"]) == 3 and s["lines"][0]["name"] == "Diced onion"   # urgent first
    assert line(h, "Chicken breast")["par"] == 3 and line(h, "Ranch dressing")["par"] == 8 - 4  # Wednesday pars
    # Sam sees only his categories, and never the par
    sam = home(client, shop["cook"], shop)
    assert {x["name"] for x in sam["sheet"]["lines"]} == {"Ranch dressing", "Chicken breast"}
    assert all(x["par"] is None for x in sam["sheet"]["lines"])
    ria = home(client, shop["cook2"], shop)
    on = line(ria, "Diced onion")
    edit(client, shop["cook2"], shop, on, ok=403, on_hand=1)                   # Ria may not count
    edit(client, shop["cook"], shop, on, ok=403, prepped_qty=2)               # not Sam's category
    edit(client, shop["mgr"], shop, on, on_hand=1.5)
    on = line(home(client, shop["cook2"], shop), "Diced onion")
    assert on["need"] == 6                                                    # 6 - 1.5 = 4.5, up to batches of 2
    x = edit(client, shop["cook"], shop, line(sam, "Ranch dressing"), on_hand=6)
    assert x["need"] == 0 and x["state"] == "nothing"                         # never negative
    x = edit(client, shop["cook"], shop, line(sam, "Chicken breast"), on_hand=1)
    assert x["need"] == 2
    edit(client, shop["cook"], shop, x, ok=422, final_qty=3)                  # an override needs a reason
    x = edit(client, shop["cook"], shop, x, final_qty=3, final_reason="Catering order")
    assert x["todo"] == 3 and x["final_reason"] == "Catering order"
    edit(client, shop["mgr"], shop, x, on_hand=-1, ok=422)
    # only the person it is given to signs it off, after entering what they prepped
    call(client, "POST", shop["mgr"], f"lines/{x['id']}/sign", {"location_id": shop["a"]}, ok=403)
    call(client, "POST", shop["cook"], f"lines/{x['id']}/sign", {"location_id": shop["a"]}, ok=422)
    edit(client, shop["cook"], shop, x, prepped_qty=3)
    y = call(client, "POST", shop["cook"], f"lines/{x['id']}/sign", {"location_id": shop["a"]})
    assert y["state"] == "done" and y["signed_by_name"] == "Sam" and not y["expires_when"]   # pulls do not expire
    edit(client, shop["cook"], shop, y, ok=409, prepped_qty=4)                # locked once signed
    on = line(home(client, shop["cook2"], shop), "Diced onion")
    edit(client, shop["cook2"], shop, on, prepped_qty=6)
    z = call(client, "POST", shop["cook2"], f"lines/{on['id']}/sign", {"location_id": shop["a"]})
    assert z["expires_when"] and z["shelf"] == "2 days"
    # removing Ria's? Sam's authority stops his counts
    call(client, "PUT", shop["mgr"], "authority", {"location_id": shop["a"], "user_id": shop["ids"]["sam"],
                                                    "active": False})
    edit(client, shop["cook"], shop, line(sam, "Ranch dressing"), ok=403, on_hand=5)


def test_a_category_shared_by_two_people(client, shop):
    """Produce to Sam alone, Sauces to Sam and Ria together: both see and may sign the sauces; Ria
    never sees the produce. Tomorrow starts the same; moving Ria's work keeps Sam on Sauces."""
    a, ids = shop["a"], shop["ids"]
    item(client, shop, "Ranch dressing")
    item(client, shop, "Diced onion", category="Produce", unit="1/9 D")
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Produce", "user_ids": [ids["sam"]]})
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Sauces",
                                                "user_ids": [ids["sam"], ids["ria"]]})
    call(client, "PUT", shop["cook"], "duties", {"location_id": a, "category": "Sauces", "user_ids": []}, ok=403)
    d = call(client, "GET", shop["mgr"], f"duties?location_id={a}")
    cats = {c["category"]: c for c in d["categories"]}
    assert [p["name"] for p in cats["Sauces"]["people"]] == ["Sam", "Ria"] and cats["Produce"]["items"] == 1
    sam, ria = home(client, shop["cook"], shop), home(client, shop["cook2"], shop)
    assert {x["name"] for x in sam["sheet"]["lines"]} == {"Ranch dressing", "Diced onion"}
    assert [x["name"] for x in ria["sheet"]["lines"]] == ["Ranch dressing"]
    ranch = line(ria, "Ranch dressing")
    assert ranch["mine"] and ranch["assigned_name"] == "Sam & Ria"
    # either of them signs it off; Ria may not touch the produce
    edit(client, shop["mgr"], shop, ranch, on_hand=1)
    edit(client, shop["cook2"], shop, ranch, prepped_qty=3)
    done = call(client, "POST", shop["cook2"], f"lines/{ranch['id']}/sign", {"location_id": a})
    assert done["signed_by_name"] == "Ria"
    onion = line(sam, "Diced onion")
    edit(client, shop["cook2"], shop, onion, ok=403, prepped_qty=1)
    # one person with both categories
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Sauces", "user_ids": [ids["sam"]]})
    assert line(home(client, shop["cook"], shop), "Diced onion")["assigned_name"] == "Sam"
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Sauces",
                                                "user_ids": [ids["ria"], ids["sam"], ids["ria"]]})
    d = call(client, "GET", shop["mgr"], f"duties?location_id={a}")
    assert [p["name"] for p in next(c for c in d["categories"] if c["category"] == "Sauces")["people"]] == ["Ria", "Sam"]
    # Ria away: her share moves to the manager; Sam stays on Sauces
    call(client, "POST", shop["mgr"], "duties/move", {"location_id": a, "from_user": ids["ria"], "to_user": ids["mgr"]})
    d = call(client, "GET", shop["mgr"], f"duties?location_id={a}")
    assert [p["name"] for p in next(c for c in d["categories"] if c["category"] == "Sauces")["people"]] == ["Mgr", "Sam"]
    assert [x["state"] for x in home(client, shop["cook2"], shop)["sheet"]["lines"]] == ["done"]  # only what she signed
    # the next day starts with the same people
    shop["clock"]["now"] += timedelta(days=1)
    home(client, shop["mgr"], shop)                                   # the new day's sheet
    nxt = call(client, "GET", shop["mgr"], f"duties?location_id={a}")
    assert [p["name"] for p in next(c for c in nxt["categories"] if c["category"] == "Sauces")["people"]] == ["Mgr", "Sam"]
    assert line(home(client, shop["cook"], shop), "Ranch dressing")["mine"]
    # nobody on a category
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Sauces", "user_ids": []})
    assert [x["name"] for x in home(client, shop["cook"], shop)["sheet"]["lines"]] == ["Diced onion"]


def test_sign_off_reopen_and_lock(client, shop):
    ranch, onion, chick = setup(client, shop)
    a = shop["a"]
    h = home(client, shop["mgr"], shop)
    sid = h["sheet"]["id"]
    assert not h["sheet"]["may_sign"]
    call(client, "POST", shop["mgr"], f"sheets/{sid}/sign", {"location_id": a}, ok=409)
    sam = home(client, shop["cook"], shop)
    edit(client, shop["cook"], shop, line(sam, "Ranch dressing"), on_hand=8)
    c = edit(client, shop["cook"], shop, line(sam, "Chicken breast"), on_hand=0, prepped_qty=3)
    call(client, "POST", shop["cook"], f"lines/{c['id']}/sign", {"location_id": a})
    on = line(h, "Diced onion")
    call(client, "POST", shop["mgr"], f"lines/{on['id']}/not-counted", {"location_id": a}, ok=422)
    call(client, "POST", shop["mgr"], f"lines/{on['id']}/not-counted", {"location_id": a, "reason": "Out of stock"})
    edit(client, shop["mgr"], shop, on, final_qty=0, final_reason="None to make today")
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/sign", {"location_id": a})
    assert home(client, shop["mgr"], shop)["sheet"]["may_sign"]
    call(client, "POST", shop["cook"], f"sheets/{sid}/sign", {"location_id": a}, ok=403)
    call(client, "POST", shop["mgr"], f"sheets/{sid}/sign", {"location_id": a})
    edit(client, shop["mgr"], shop, line(sam, "Ranch dressing"), ok=409, close_count=7)
    call(client, "POST", shop["mgr"], f"sheets/{sid}/reopen", {"location_id": a}, ok=422)
    call(client, "POST", shop["mgr"], f"sheets/{sid}/reopen", {"location_id": a, "reason": "Wrong count"})
    call(client, "POST", shop["mgr"], f"lines/{c['id']}/reopen", {"location_id": a, "reason": "Signed too early"})
    with SessionLocal() as db:
        logs = [x.summary for x in db.scalars(select(AuditLog).where(AuditLog.entity.in_(("prep_sheet", "prep_line"))))]
        assert any("reopened: Wrong count" in x for x in logs) and any("reopened: Signed too early" in x for x in logs)
    # notes under the sheet show author and time
    call(client, "POST", shop["cook"], f"sheets/{sid}/note", {"location_id": a, "text": "Low on buttermilk"})
    assert home(client, shop["owner"], shop)["sheet"]["notes"][0]["by"] == "Sam"
    call(client, "POST", shop["owner"], f"sheets/{sid}/note", {"location_id": a, "text": "x"}, ok=403)


def test_changes_during_the_day_and_past_sheets(client, shop):
    ranch, onion, chick = setup(client, shop)
    a = shop["a"]
    home(client, shop["mgr"], shop)
    # a new item during the day goes on the open sheet, and Ria is told
    item(client, shop, "Pico de gallo", category="Vegetables")
    ria = home(client, shop["cook2"], shop)
    assert "Pico de gallo" in {x["name"] for x in ria["sheet"]["lines"]}
    with SessionLocal() as db:
        assert db.scalar(select(Notice).where(Notice.module == "prep_count", Notice.message.like("%Pico%")))
    # a duty moved: Vegetables to Sam; Ria no longer sees it
    call(client, "PUT", shop["mgr"], "duties", {"location_id": a, "category": "Vegetables", "user_id": shop["ids"]["sam"]})
    assert home(client, shop["cook2"], shop)["sheet"]["lines"] == []
    assert len(home(client, shop["cook"], shop)["sheet"]["lines"]) == 4
    # Sam leaves: everything open goes to Ria
    r = call(client, "POST", shop["mgr"], "duties/move", {"location_id": a, "from_user": shop["ids"]["sam"],
                                                          "to_user": shop["ids"]["ria"]})
    assert r["moved"] >= 4 and len(home(client, shop["cook2"], shop)["sheet"]["lines"]) == 4
    # a par change applies to the next sheet, unless the manager edits today's line
    body = {**{k: ranch[k] for k in ("name", "kind", "category", "station", "unit")}, "location_id": a,
            "shelf": "3 days", "pars": [9] * 7}
    call(client, "PUT", shop["mgr"], f"items/{ranch['id']}", body)
    h = home(client, shop["mgr"], shop)
    assert line(h, "Ranch dressing")["par"] == 4
    call(client, "PUT", shop["mgr"], f"lines/{line(h, 'Ranch dressing')['id']}/manage", {"location_id": a, "par": "5"})
    call(client, "PUT", shop["cook"], f"lines/{line(h, 'Ranch dressing')['id']}/manage",
         {"location_id": a, "urgent": True}, ok=403)                               # only a manager
    assert line(home(client, shop["mgr"], shop), "Ranch dressing")["par"] == 5
    # tomorrow: the new par, yesterday's count as a reference, duties carried over; yesterday unchanged
    edit(client, shop["mgr"], shop, line(h, "Ranch dressing"), on_hand=2)
    shop["clock"]["now"] += timedelta(days=1)
    t = home(client, shop["mgr"], shop)
    assert line(t, "Ranch dressing")["par"] == 9 and line(t, "Ranch dressing")["previous"] == 2
    assert line(t, "Ranch dressing")["on_hand"] is None and line(t, "Ranch dressing")["assigned_name"] == "Ria"
    old = home(client, shop["mgr"], shop, day=shop["clock"]["day"].isoformat())
    assert line(old, "Ranch dressing")["par"] == 5
    # a closed day: no sheet
    nxt = (shop["clock"]["day"] + timedelta(days=2)).isoformat()
    call(client, "POST", shop["mgr"], "skip", {"location_id": a, "day": nxt, "reason": "Holiday"})
    shop["clock"]["now"] += timedelta(days=1)
    assert home(client, shop["mgr"], shop)["sheet"] is None
    # an inactive item leaves new sheets
    call(client, "POST", shop["mgr"], f"items/{chick['id']}/active", {"location_id": a, "active": False})
    shop["clock"]["now"] += timedelta(days=1)
    assert "Chicken breast" not in {x["name"] for x in home(client, shop["mgr"], shop)["sheet"]["lines"]}


def test_waste_expiry_and_alerts(client, shop):
    ranch, onion, chick = setup(client, shop)
    a = shop["a"]
    ria = home(client, shop["cook2"], shop)
    on = line(ria, "Diced onion")
    edit(client, shop["mgr"], shop, on, on_hand=0)
    edit(client, shop["cook2"], shop, on, prepped_qty=6)
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/sign", {"location_id": a})   # expires in 48 hours
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/waste", {"location_id": a, "qty": "1", "reason": "x"}, ok=422)
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/waste", {"location_id": a, "qty": "1", "reason": "other"},
         ok=422)                                                                # other needs a note
    shop["clock"]["now"] += timedelta(hours=25)
    with SessionLocal() as db:
        pc.sweep(db)
    soon = [n for n in db_notices("expiry_soon")]
    assert soon and "Diced onion" in soon[0].message
    shop["clock"]["now"] += timedelta(hours=24)
    with SessionLocal() as db:
        pc.sweep(db)
    assert db_notices("expiry_expired")
    exp = home(client, shop["mgr"], shop)["expiring"]
    assert exp and exp[0]["state"] == "expired"
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/used", {"location_id": a}, ok=409)   # must be waste
    call(client, "POST", shop["cook2"], f"lines/{on['id']}/waste", {"location_id": a, "qty": "2", "reason": "expired"})
    assert home(client, shop["mgr"], shop)["expiring"] == []
    with SessionLocal() as db:
        w = db.scalar(select(PcWaste))
        assert w.qty == 2 and w.reason == "expired"
    r = call(client, "GET", shop["mgr"], f"reports?location_id={a}&start={shop['clock']['day']}")
    assert r["waste"]["by_reason"][0] == {"name": "Expired", "qty": 2}


def db_notices(kind):
    with SessionLocal() as db:
        return list(db.scalars(select(Notice).where(Notice.module == "prep_count", Notice.kind == kind)))


def test_status_updates_events_and_escalation(client, shop):
    setup(client, shop)
    a = shop["a"]
    s = call(client, "GET", shop["mgr"], f"settings?location_id={a}")
    assert s["frequency"] == "60" and s["channels"] == ["app"] and s["expiry_alerts"] and not s["event_alerts"]
    body = {"location_id": a, "frequency": "30", "hours": [["08:00", "22:00"]] * 7, "channels": ["app", "email"],
            "recipients": [], "content": "full", "event_alerts": True, "event_minutes": 60, "escalate": True,
            "escalate_minutes": 90, "escalate_to": "owners", "expiry_alerts": True, "warn_multiple": 2}
    call(client, "PUT", shop["cook"], "settings", body, ok=403)
    call(client, "PUT", shop["mgr"], "settings", body)
    home(client, shop["mgr"], shop)
    with SessionLocal() as db:
        pc.sweep(db)                       # 7:00: before the window: nothing
    assert not db_notices("status")
    shop["clock"]["now"] = at(shop["clock"]["day"], 8, 5)
    with SessionLocal() as db:
        pc.sweep(db)
    st = db_notices("status")
    assert len(st) == 1 and "Sam" in st[0].message and st[0].email_state
    shop["clock"]["now"] += timedelta(minutes=10)
    with SessionLocal() as db:
        pc.sweep(db)
    assert len(db_notices("status")) == 1          # every 30 minutes
    shop["clock"]["now"] += timedelta(minutes=25)
    with SessionLocal() as db:
        pc.sweep(db)
    assert len(db_notices("status")) == 2
    shop["clock"]["now"] = at(shop["clock"]["day"], 9, 35)
    with SessionLocal() as db:
        pc.sweep(db)
    assert db_notices("urgent_late") and db_notices("overdue") and db_notices("escalation")
    owner = db_notices("escalation")[0]
    assert owner.user_id == shop["ids"]["own"]
    shop["clock"]["now"] = at(shop["clock"]["day"], 22, 5)
    with SessionLocal() as db:
        pc.sweep(db)
    assert db_notices("not_signed")
    assert call(client, "GET", shop["mgr"], f"status-log?location_id={a}")


def test_import_from_csv_excel_and_pdf(client, shop):
    a = shop["a"]
    csv_data = ("Item,Category,Type,Station,Unit,Shelf life,Batch size,Urgent,Mon,Tue,Wed,Thu,Fri,Sat,Sun\n"
                "Ranch dressing,Sauces,Prep,Walk-in,quarts,3 days,,,4,4,4,5,6,6,4\n"
                "Chicken breast,Freezer pull,Freezer pull,Freezer,cases,,,,1,1,1,1,2,2,1\n"
                "Bad row,Sauces,Prep,,quarts,,,,1,1,1,1,1,1,1\n").encode()
    url = f"{P}/import/preview?location_id={a}&filename=items.csv"
    assert client.post(url, headers=shop["cook"], content=csv_data).status_code == 403
    r = client.post(url, headers=shop["mgr"], content=csv_data).json()
    assert r["source"] == "csv" and len(r["rows"]) == 3
    assert r["rows"][0]["pars"][3] == "5" and r["rows"][1]["kind"] == "pull" and r["rows"][2]["problem"]
    assert client.post(f"{P}/import", headers=shop["mgr"], json={"location_id": a, "rows": r["rows"]}).status_code == 422
    done = call(client, "POST", shop["mgr"], "import", {"location_id": a, "rows": r["rows"][:2]})
    assert done == {"added": 2, "updated": 0}
    # Excel: the same list with a changed par updates the item
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Prep item", "Category", "Unit", "Shelf life", "Par"])
    ws.append(["Ranch dressing", "Sauces", "quarts", "72 hours", 7])
    out = io.BytesIO()
    wb.save(out)
    r = client.post(f"{P}/import/preview?location_id={a}&filename=i.xlsx", headers=shop["mgr"],
                    content=out.getvalue()).json()
    assert r["source"] == "excel" and r["rows"][0]["exists"] and r["rows"][0]["pars"] == ["7"] * 7
    assert call(client, "POST", shop["mgr"], "import", {"location_id": a, "rows": r["rows"]}) == {"added": 0, "updated": 1}
    # PDF with columns
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=10)
    for row in [("Item", "Unit", "Shelf life", "Par"), ("Diced onion", "pans", "2 days", "6"),
                ("Sliced tomato", "pans", "1 day", "3")]:
        for i, v in enumerate(row):
            pdf.cell(45, 6, v, new_x="RIGHT" if i < 3 else "LMARGIN", new_y="TOP" if i < 3 else "NEXT")
    r = client.post(f"{P}/import/preview?location_id={a}&filename=i.pdf", headers=shop["mgr"],
                    content=bytes(pdf.output())).json()
    assert r["source"] == "pdf" and [x["name"] for x in r["rows"]] == ["Diced onion", "Sliced tomato"]
    assert r["rows"][1]["shelf"] == "1 day" and r["warnings"]
    # a photo cannot be read
    assert client.post(f"{P}/import/preview?location_id={a}&filename=x.jpg", headers=shop["mgr"],
                       content=b"\xff\xd8\xff\xe0" + b"0" * 50).status_code == 422
    # template and current list
    t = client.get(f"{P}/template?location_id={a}&format=csv", headers=shop["mgr"])
    assert t.status_code == 200 and b"Ranch dressing" in t.content
    assert client.get(f"{P}/template?location_id={a}", headers=shop["mgr"]).content[:2] == b"PK"



def _sheet_pdf(pages):
    """A printed prep sheet: each page is a list of (x, y, text, bold) placed exactly."""
    from fpdf import FPDF
    pdf = FPDF(orientation="L")
    for words in pages:
        pdf.add_page()
        for x, y, t, bold in words:
            pdf.set_font("helvetica", "B" if bold else "", 10)
            pdf.text(x, y, t)
    return bytes(pdf.output())


def _preview(client, shop, data, name="sheet.pdf"):
    r = client.post(f"{P}/import/preview?location_id={shop['a']}&filename={name}", headers=shop["mgr"], content=data)
    assert r.status_code == 200, r.text
    return r.json()


def test_pdf_sheet_with_lists_side_by_side(client, shop):
    """Like a printed BTB sheet: Produce | Unit, Sauces | Unit and Freezer pull side by side; bold
    group names part way down (Starches, Dairy); a name wrapped onto a second line; short pan
    units; the same name under two lists. All made up."""
    w = [(20, 20, "Produce", True), (60, 20, "Unit", True), (110, 20, "Sauces", True), (150, 20, "Unit", True),
         (200, 20, "Freezer pull", True),
         (20, 30, "Diced onion", False), (60, 30, "1/9 D", False), (110, 30, "Ranch", False), (150, 30, "litres", False),
         (200, 30, "Buns", False),
         (20, 36, "Caramelized ", False), (22, 40, "peppers", False), (60, 36, "1/6 S", False),
         (110, 36, "Aioli", False), (150, 36, "1/3S", False), (200, 36, "Patties", False),
         (20, 46, "Starches", True), (110, 46, "Meats", True), (200, 46, "Dairy", True),
         (20, 52, "Fries", False), (60, 52, "por", False), (110, 52, "Patties", False), (150, 52, "portion", False),
         (200, 52, "Curds", False), (220, 52, "Por", False)]
    r = _preview(client, shop, _sheet_pdf([w]))
    rows = {x["name"]: x for x in r["rows"]}
    assert [x["name"] for x in r["rows"]] == ["Diced onion", "Caramelized peppers", "Fries", "Ranch", "Aioli",
                                               "Patties", "Buns", "Patties (Freezer pull)", "Curds"]
    assert [rows[n]["category"] for n in ("Diced onion", "Fries", "Aioli", "Patties", "Buns", "Curds")] == \
        ["Produce", "Starches", "Sauces", "Meats", "Freezer pull", "Dairy"]
    assert rows["Diced onion"]["unit"] == "1/9 deep pan" and rows["Caramelized peppers"]["unit"] == "1/6 shallow pan"
    assert rows["Aioli"]["unit"] == "1/3 shallow pan" and rows["Fries"]["unit"] == "Portion"
    assert rows["Curds"]["unit"] == "Portion" and rows["Ranch"]["unit"] == "Litres"
    # Freezer pull and the group under it are pulls; the rest are prep items
    assert {n for n, x in rows.items() if x["kind"] == "pull"} == {"Buns", "Patties (Freezer pull)", "Curds"}
    # no shelf life or freezer unit on the sheet: those rows say what they need
    assert rows["Ranch"]["missing"] == ["shelf"] and rows["Buns"]["missing"] == ["unit"]
    assert any("twice" in w for w in r["warnings"])
    # filled in on the check screen, then saved in the order of the sheet
    keep = []
    for x in r["rows"]:
        x.update(shelf=x["shelf"] or "2 days", unit=x["unit"] or "Each", pars=["4"] * 7)
        keep.append(x)
    assert call(client, "POST", shop["mgr"], "import", {"location_id": shop["a"], "rows": keep})["added"] == 9
    items = call(client, "GET", shop["mgr"], f"items?location_id={shop['a']}")
    got = {i["name"]: i for i in (items["items"] if isinstance(items, dict) else items)}
    assert got["Buns"]["kind"] == "pull" and got["Fries"]["category"] == "Starches"


def test_pdf_list_headings_columns_and_next_page(client, shop):
    """One list with titles: CAPS, numbered and dashed group names, an empty Station cell, and the
    titles printed again on page 2. A category already on the list keeps its spelling."""
    item(client, shop, "Old sauce", category="Sauces")
    head = [(15, 20, "Item", True), (70, 20, "Station", True), (120, 20, "Unit", True), (160, 20, "Shelf life", True),
            (200, 20, "Par", True)]
    p1 = head + [(15, 30, "SAUCES", False),
                 (15, 36, "Ranch", False), (70, 36, "Cooler", False), (120, 36, "quarts", False), (160, 36, "3 days", False), (200, 36, "4", False),
                 (15, 42, "Pesto", False), (120, 42, "1/9 D", False), (160, 42, "2 days", False), (200, 42, "2", False),
                 (15, 50, "2. Dry goods", False),
                 (15, 56, "Croutons", False), (120, 56, "bags", False), (160, 56, "5 days", False), (200, 56, "1", False)]
    p2 = head + [(15, 30, "- Proteins -", False),
                 (15, 36, "Pulled pork", False), (70, 36, "Line", False), (120, 36, "pans", False), (160, 36, "3 days", False), (200, 36, "3", False)]
    r = _preview(client, shop, _sheet_pdf([p1, p2]))
    rows = {x["name"]: x for x in r["rows"]}
    assert list(rows) == ["Ranch", "Pesto", "Croutons", "Pulled pork"]
    assert [rows[n]["category"] for n in rows] == ["Sauces", "Sauces", "Dry goods", "Proteins"]
    assert rows["Pesto"]["station"] == "" and rows["Pesto"]["unit"] == "1/9 deep pan" and rows["Pesto"]["pars"] == ["2"] * 7
    assert rows["Pulled pork"]["station"] == "Line" and rows["Pulled pork"]["shelf"] == "3 days"


def test_category_written_once_carries_down(client, shop):
    csv_data = ("Category,Item,Unit,Shelf life,Par\n"
                "Sauces,Ranch,quarts,3 days,5\n"
                ",Aioli,quarts,5 days,2\n"
                "Freezer pull,Buns,case,,3\n"
                ",Patties,case,,6\n").encode()
    r = _preview(client, shop, csv_data, "items.csv")
    assert [(x["name"], x["category"], x["kind"]) for x in r["rows"]] == [
        ("Ranch", "Sauces", "prep"), ("Aioli", "Sauces", "prep"), ("Buns", "Freezer pull", "pull"),
        ("Patties", "Freezer pull", "pull")]
    assert r["rows"][2]["unit"] == "Case" and not r["rows"][3]["problem"]


def test_units_written_out():
    assert [pc.nice_unit(u) for u in ("1/6 S", "1/9 d", "1/3S", "1/2 D", "full pan", "Half hotel pan deep", "por",
                                       "litres", "cambro", "pans")] == [
        "1/6 shallow pan", "1/9 deep pan", "1/3 shallow pan", "1/2 deep pan", "Full pan", "1/2 deep pan", "Portion",
        "Litres", "Cambro", "pans"]


def test_history_reports_print_export_and_sixty_days(client, shop):
    setup(client, shop)
    a = shop["a"]
    h = home(client, shop["mgr"], shop)
    edit(client, shop["mgr"], shop, line(h, "Ranch dressing"), on_hand=1)
    pdf = client.get(f"{P}/sheets/{h['sheet']['id']}/pdf?location_id={a}", headers=shop["cook"])
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    csv = client.get(f"{P}/export?location_id={a}", headers=shop["mgr"])
    assert csv.status_code == 200 and b"Ranch dressing" in csv.content
    assert client.get(f"{P}/export?location_id={a}", headers=shop["cook"]).status_code == 403
    hist = call(client, "GET", shop["owner"], f"history?location_id={a}")
    assert hist["sheets"][0]["lines"] == 3
    rep = call(client, "GET", shop["owner"], f"reports?location_id={a}")
    assert rep["completion"]["sheets"] == 1 and rep["daily"][0]["not_done"]
    # 61 days later the sheet is gone
    shop["clock"]["now"] += timedelta(days=61)
    with SessionLocal() as db:
        pc.purge(db, shop["clock"]["now"])
        assert db.scalar(select(PcSheet).where(PcSheet.day == shop["clock"]["day"])) is None
        assert db.scalar(select(PcLine).where(PcLine.day == shop["clock"]["day"])) is None
    call(client, "GET", shop["mgr"], f"home?location_id={a}&day={shop['clock']['day']}", ok=404)


def test_turned_off(client, shop, auth):
    a = shop["a"]
    assert turn_on(client, auth, a, on=False, module="prep_count").status_code == 200
    call(client, "GET", shop["mgr"], f"home?location_id={a}", ok=404)
    assert call(client, "GET", shop["mgr"], "status")["locations"] == []
