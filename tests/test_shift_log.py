"""Shift Log and Team Chat (SOP - Shift Log and Team Chat Module). The tests run on their own
clock: a Wednesday a week or two ahead, 8:00 AM in Calgary."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import notices
from app import shiftlog as sl
from app.db import SessionLocal
from app.models import Notice, RepairItem, SlMessage
from app.routers import shift_log as slr
from tests.test_checklist import EDM, at, uid
from tests.test_phase1 import cash_out, person, turn_on
from tests.test_portal import add

S = "/api/shift-log"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 300


@pytest.fixture()
def clock(monkeypatch):
    today = datetime.now(EDM).date()
    day = today + timedelta(days=7 + (2 - today.weekday()) % 7)
    state = {"day": day, "now": at(day, 8, 0)}
    fake = lambda: state["now"]  # noqa: E731
    for mod in (sl, slr, notices):
        monkeypatch.setattr(mod, "utcnow", fake)
    return state


@pytest.fixture()
def shop(client, auth, clock):
    """Kensington (a) and Red Deer (b), the Shift Log on at both."""
    a = add(client, auth)
    b = add(client, auth, name="Red Deer South", city="Red Deer")
    for loc in (a["id"], b["id"]):
        assert turn_on(client, auth, loc, module="shift_log").status_code == 200
    s = {"a": a["id"], "b": b["id"], "admin": auth, "clock": clock}
    for key, role, email, locs in [("owner", "owner", "own@example.com", [a["id"], b["id"]]),
                                   ("mgr", "manager", "mgr@example.com", [a["id"]]),
                                   ("sup", "supervisor", "kim@example.com", [a["id"]]),
                                   ("staff", "staff", "sam@example.com", [a["id"]]),
                                   ("staff2", "staff", "ria@example.com", [a["id"]]),
                                   ("bmgr", "manager", "pat@example.com", [b["id"]])]:
        s[key] = person(client, auth, role, email, locs)
    return s


def home(client, h, loc):
    r = client.get(f"{S}/home?location_id={loc}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def chan(client, h, loc, key):
    return next(c for c in home(client, h, loc)["channels"] if c["default"] == key)


def note(client, h, loc, text, shift="opening", part="log", **kw):
    return client.post(f"{S}/log/notes", headers=h, json={
        "location_id": loc, "shift_key": shift, "part": part, "text": text, **kw})


def post(client, h, ch_id, text, **kw):
    return client.post(f"{S}/channels/{ch_id}/messages", headers=h, json={"text": text, **kw})


def kinds(user_id):
    with SessionLocal() as db:
        return [n.kind for n in db.scalars(select(Notice).where(Notice.user_id == user_id)
                                           .order_by(Notice.id))]


# ----- who sees what -----

def test_default_channels_and_who_sees_them(client, shop):
    staff = [c["name"] for c in home(client, shop["staff"], shop["a"])["channels"]]
    assert staff == ["All Staff", "Shift Handover", "Announcements"]  # Managers is hidden
    mgr = [c["name"] for c in home(client, shop["mgr"], shop["a"])["channels"]]
    assert mgr == ["All Staff", "Managers", "Shift Handover", "Announcements"]
    # one location never sees another location's log or chat
    assert client.get(f"{S}/home?location_id={shop['b']}", headers=shop["mgr"]).status_code == 404
    assert client.get(f"{S}/log?location_id={shop['b']}", headers=shop["staff"]).status_code == 404
    h = home(client, shop["staff"], shop["a"])
    assert h["can"] == {"manage": False, "write_log": False, "announce": False, "admin": False,
                        "repairs": False, "emergency": False}
    assert h["history_days"] == 7 and h["shift_key"] == "opening"
    assert home(client, shop["sup"], shop["a"])["can"]["write_log"] is True
    assert home(client, shop["admin"], shop["a"])["role"] == "admin"


# ----- the shift log -----

def test_shift_notes_manager_log_sign_off_and_acknowledge(client, shop):
    a = shop["a"]
    r = note(client, shop["staff"], a, "Walk-in door sticks")
    assert r.status_code == 403  # staff read the log and post in the chat
    r = note(client, shop["sup"], a, "Fryer 2 is slow to heat", tags=["equipment", "nope"])
    assert r.status_code == 200 and r.json()["tags"] == ["equipment"]
    assert note(client, shop["sup"], a, "Safe count off", part="manager").status_code == 403
    assert note(client, shop["mgr"], a, "Cash drop late again", part="manager").status_code == 200
    assert note(client, shop["sup"], a, "Low on buns", part="handover").status_code == 200
    staff_log = client.get(f"{S}/log?location_id={a}", headers=shop["staff"]).json()
    opening = staff_log["shifts"][0]
    assert [n["text"] for n in opening["notes"]] == ["Fryer 2 is slow to heat", "Low on buns"]
    owner_log = client.get(f"{S}/log?location_id={a}", headers=shop["owner"]).json()
    assert "Cash drop late again" in [n["text"] for n in owner_log["shifts"][0]["notes"]]
    # the handover note reached the managers and supervisors
    assert "handover" in kinds(uid(client, shop["mgr"]))
    # the supervisor signs off; the handover goes to the Shift Handover channel
    r = client.post(f"{S}/log/sign-off", headers=shop["sup"],
                    json={"location_id": a, "shift_key": "opening", "handover": "Call the plumber"})
    assert r.status_code == 200 and r.json()["completed"] is True
    ch = chan(client, shop["staff"], a, "handover")
    msgs = client.get(f"{S}/channels/{ch['id']}/messages", headers=shop["staff"]).json()["messages"]
    assert "Low on buns" in msgs[-1]["text"] and "Call the plumber" in msgs[-1]["text"]
    # the next shift acknowledges it
    h = home(client, shop["staff"], a)
    assert h["counts"]["handover"] == 1 and len(h["last_handover"]["notes"]) == 2
    sid = h["last_handover"]["shift"]["id"]
    assert client.post(f"{S}/log/shifts/{sid}/ack", headers=shop["staff"]).json()["acked"] is True
    assert home(client, shop["staff"], a)["counts"]["handover"] == 0
    # after the sign-off only a manager adds or changes, and opening it again needs a reason
    assert note(client, shop["sup"], a, "One more thing").status_code == 409
    assert note(client, shop["mgr"], a, "Manager adds after sign-off").status_code == 200
    assert client.post(f"{S}/log/shifts/{sid}/reopen", headers=shop["sup"],
                       json={"reason": "x"}).status_code == 403
    r = client.post(f"{S}/log/shifts/{sid}/reopen", headers=shop["mgr"], json={"reason": "Missed a note"})
    assert r.status_code == 200 and r.json()["completed"] is False and r.json()["reopened"][0]["reason"]


def test_staff_see_the_last_7_days(client, shop):
    a, day = shop["a"], shop["clock"]["day"]
    old = (day - timedelta(days=8)).isoformat()
    assert client.get(f"{S}/log?location_id={a}&day={old}", headers=shop["staff"]).status_code == 403
    assert client.get(f"{S}/log?location_id={a}&day={old}", headers=shop["mgr"]).status_code == 200
    week = (day - timedelta(days=7)).isoformat()
    assert client.get(f"{S}/log?location_id={a}&day={week}", headers=shop["staff"]).status_code == 200


def test_edit_window_manager_changes_and_removes_with_a_reason(client, shop):
    a, clock = shop["a"], shop["clock"]
    ch = chan(client, shop["staff"], a, "all_staff")
    m = post(client, shop["staff"], ch["id"], "Out of lids").json()
    assert m["can_edit"] == "own" and m["can_delete"] is False
    r = client.put(f"{S}/messages/{m['id']}", headers=shop["staff"], json={"text": "Out of cup lids"})
    assert r.status_code == 200 and r.json()["history"] == 1
    clock["now"] += timedelta(minutes=16)
    r = client.put(f"{S}/messages/{m['id']}", headers=shop["staff"], json={"text": "again"})
    assert r.status_code == 403 and "15 minutes" in r.json()["detail"]
    assert client.delete(f"{S}/messages/{m['id']}?reason=x", headers=shop["staff"]).status_code == 403
    r = client.put(f"{S}/messages/{m['id']}", headers=shop["mgr"], json={"text": "Out of lids (large)"})
    assert r.status_code == 422  # a manager changes someone's message only with a reason
    r = client.put(f"{S}/messages/{m['id']}", headers=shop["mgr"],
                   json={"text": "Out of lids (large)", "reason": "Size"})
    assert r.status_code == 200
    assert client.delete(f"{S}/messages/{m['id']}", headers=shop["mgr"]).status_code == 422
    r = client.delete(f"{S}/messages/{m['id']}?reason=Duplicate", headers=shop["mgr"])
    assert r.json()["deleted"] is True and r.json()["text"] == ""
    hist = client.get(f"{S}/messages/{m['id']}/history", headers=shop["mgr"]).json()
    assert [h["action"] for h in hist["history"]] == ["removed", "edited", "edited"]
    assert hist["history"][0]["reason"] == "Duplicate" and hist["history"][2]["text"] == "Out of lids"


# ----- the team chat -----

def test_mentions_replies_urgent_receipts_and_acknowledge(client, shop):
    a = shop["a"]
    ch = chan(client, shop["mgr"], a, "all_staff")
    sam, ria = uid(client, shop["staff"]), uid(client, shop["staff2"])
    m = post(client, shop["mgr"], ch["id"], "@Ria please restock napkins", mentions=[ria],
             needs_ack=True).json()
    assert m["mentions"][0]["name"] == "Ria" and m["needs_ack"] is True
    assert "mention" in kinds(ria)
    r = post(client, shop["staff2"], ch["id"], "On it", parent_id=m["id"])
    assert r.status_code == 200
    assert "reply" in kinds(uid(client, shop["mgr"]))
    t = client.get(f"{S}/messages/{m['id']}/thread", headers=shop["staff"]).json()
    assert t["message"]["replies"] == 1 and t["replies"][0]["text"] == "On it"
    # read receipts: Ria read the channel (she posted), Sam has not opened it yet
    seen = client.get(f"{S}/messages/{m['id']}/seen", headers=shop["mgr"]).json()
    assert "Ria" in [x["name"] for x in seen["seen"]] and "Sam" in [x["name"] for x in seen["not_seen"]]
    client.get(f"{S}/channels/{ch['id']}/messages", headers=shop["staff"])
    seen = client.get(f"{S}/messages/{m['id']}/seen", headers=shop["mgr"]).json()
    assert "Sam" in [x["name"] for x in seen["seen"]]
    assert client.post(f"{S}/messages/{m['id']}/ack", headers=shop["staff"]).json()["ack_count"] == 1
    # urgent: everyone in the channel, by text too where they have a number (texts need settings)
    assert client.put(f"{S}/me/prefs", headers=shop["staff"], json={"phone": "403-555-0101"}).status_code == 200
    shop["clock"]["now"] += timedelta(minutes=1)
    u = post(client, shop["sup"], ch["id"], "Grease fire in the fryer", urgent=True, tags=["safety"]).json()
    with SessionLocal() as db:
        rows = list(db.scalars(select(Notice).where(Notice.key.like(f"sl-urgent:{u['id']}:%"))))
    assert len(rows) == 4  # owner, manager, two staff (not the supervisor who posted)
    assert {n.text_state for n in rows if n.user_id == sam} == {"not set up"}
    # unread counts and the poll
    p = client.get(f"{S}/poll?location_id={a}&channel_id={ch['id']}&after={m['created_at']}",
                   headers=shop["staff2"]).json()
    assert [x["text"] for x in p["messages"]] == ["Grease fire in the fryer"]


def test_channels_members_and_private_chat_rules(client, shop):
    a = shop["a"]
    sam, ria, mgr = (uid(client, shop[k]) for k in ("staff", "staff2", "mgr"))
    assert client.post(f"{S}/channels", headers=shop["staff"],
                       json={"location_id": a, "name": "Kitchen"}).status_code == 403
    r = client.post(f"{S}/channels", headers=shop["mgr"],
                    json={"location_id": a, "name": "#Kitchen", "member_ids": [sam]})
    assert r.status_code == 200 and r.json()["name"] == "Kitchen"
    kid = r.json()["id"]
    assert client.post(f"{S}/channels", headers=shop["mgr"],
                       json={"location_id": a, "name": "kitchen"}).status_code == 409
    assert "Kitchen" in [c["name"] for c in home(client, shop["staff"], a)["channels"]]
    assert "Kitchen" not in [c["name"] for c in home(client, shop["staff2"], a)["channels"]]
    assert post(client, shop["staff2"], kid, "hi").status_code == 404
    # private chats: never staff with staff; Corporate only with managers and owners
    assert client.post(f"{S}/dm", headers=shop["staff"], json={"location_id": a, "user_id": ria}).status_code == 403
    dm = client.post(f"{S}/dm", headers=shop["mgr"], json={"location_id": a, "user_id": sam}).json()
    assert dm["mode"] == "dm" and dm["name"] == "Sam"
    again = client.post(f"{S}/dm", headers=shop["staff"], json={"location_id": a, "user_id": mgr}).json()
    assert again["id"] == dm["id"]
    assert post(client, shop["staff"], dm["id"], "Can I leave at 5?").status_code == 200
    assert client.get(f"{S}/channels/{dm['id']}/messages", headers=shop["owner"]).status_code == 404
    assert client.post(f"{S}/dm", headers=shop["admin"], json={"location_id": a, "user_id": mgr}).status_code == 200
    assert client.post(f"{S}/dm", headers=shop["admin"], json={"location_id": a, "user_id": sam}).status_code == 403
    # archive a channel: it stays searchable for managers
    post(client, shop["staff"], kid, "Prep the onions")
    client.put(f"{S}/channels/{kid}", headers=shop["mgr"], json={"archived": True})
    assert "Kitchen" not in [c["name"] for c in home(client, shop["staff"], a)["channels"]]
    assert post(client, shop["mgr"], kid, "x").status_code == 409
    found = client.get(f"{S}/search?location_id={a}&q=onions", headers=shop["mgr"]).json()
    assert [x["where"] for x in found] == ["#Kitchen"]
    assert client.get(f"{S}/search?location_id={a}&q=onions", headers=shop["staff"]).json() == []


def test_announcements_are_one_way_with_acknowledge(client, shop):
    a, b = shop["a"], shop["b"]
    assert client.post(f"{S}/announcements", headers=shop["mgr"],
                       json={"location_ids": [a], "text": "x"}).status_code == 403
    r = client.post(f"{S}/announcements", headers=shop["admin"],
                    json={"location_ids": [a, b], "text": "New menu starts Monday"})
    assert r.status_code == 200 and r.json()["locations"] == 2
    ch = chan(client, shop["staff"], a, "announcements")
    assert ch["can_post"] is False and ch["unread"] == 1
    m = client.get(f"{S}/channels/{ch['id']}/messages", headers=shop["staff"]).json()["messages"][0]
    assert m["needs_ack"] and m["announcement"]
    assert post(client, shop["staff"], ch["id"], "ok", parent_id=m["id"]).status_code == 403
    client.post(f"{S}/messages/{m['id']}/ack", headers=shop["staff"])
    rep = client.get(f"{S}/announcements?location_id={a}", headers=shop["owner"]).json()
    kens = rep["announcements"][0]["locations"][0]
    assert [x["name"] for x in kens["acked"]] == ["Sam"] and "Ria" in kens["waiting"]
    assert "announcement" in kinds(uid(client, shop["bmgr"]))
    with SessionLocal() as db:  # by email too, once email is set up
        assert {n.email_state for n in db.scalars(select(Notice).where(Notice.kind == "announcement"))} == {"not set up"}
    shop["clock"]["now"] += timedelta(minutes=1)
    assert client.post(f"{S}/announcements", headers=shop["owner"],
                       json={"location_ids": [b], "text": "Owner note"}).status_code == 200
    # The person who posts it is not asked to acknowledge it
    rep = client.get(f"{S}/announcements?location_id={b}", headers=shop["owner"]).json()
    red = rep["announcements"][0]["locations"][0]
    assert rep["announcements"][0]["text"] == "Owner note" and red["people"] == 1 and len(red["waiting"]) == 1


def test_turn_a_note_into_a_task_or_a_repair(client, shop, auth):
    a = shop["a"]
    n = note(client, shop["sup"], a, "Ice machine leaking", tags=["equipment"], flagged=True).json()
    assert "flag" in kinds(uid(client, shop["mgr"]))
    assert [x["text"] for x in client.get(f"{S}/flagged?location_id={a}", headers=shop["mgr"]).json()] == ["Ice machine leaking"]
    sam = uid(client, shop["staff"])
    due = f"{shop['clock']['day'].isoformat()}T14:00"
    assert client.post(f"{S}/messages/{n['id']}/task", headers=shop["sup"],
                       json={"user_id": sam, "text": "x"}).status_code == 403
    r = client.post(f"{S}/messages/{n['id']}/task", headers=shop["mgr"],
                    json={"kind": "task", "user_id": sam, "due": due, "text": "Put a bucket under it"})
    assert r.status_code == 200 and r.json()["task"]["due_label"].endswith("2:00 PM")
    assert "task" in kinds(sam)
    mine = client.get(f"{S}/tasks?location_id={a}", headers=shop["staff"]).json()
    assert [t["text"] for t in mine] == ["Put a bucket under it"]
    r = client.put(f"{S}/tasks/{mine[0]['id']}", headers=shop["staff"], json={"status": "done"})
    assert r.json()["status"] == "done" and r.json()["done_by_name"] == "Sam"
    r = client.post(f"{S}/messages/{n['id']}/task", headers=shop["mgr"], json={"kind": "repair", "text": "Fix ice machine"})
    assert r.status_code == 403  # the Repair List is in the Checklist module
    turn_on(client, auth, a, module="checklist")
    r = client.post(f"{S}/messages/{n['id']}/task", headers=shop["mgr"], json={"kind": "repair", "text": "Fix ice machine"})
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(RepairItem.what).where(RepairItem.source == "shift_log")) == "Fix ice machine"
    r = client.post(f"{S}/messages/{n['id']}/flag", headers=shop["mgr"], json={"flagged": False})
    assert r.json()["flag_done"] is True
    assert client.get(f"{S}/flagged?location_id={a}", headers=shop["mgr"]).json() == []


def test_shift_log_not_completed_by_shift_end_tells_the_manager(client, shop):
    a, clock = shop["a"], shop["clock"]
    mgr = uid(client, shop["mgr"])
    with SessionLocal() as db:  # 8 AM: last night's closing log was never signed off
        sl.sweep(db, clock["now"])
        first = list(db.scalars(select(Notice.message).where(Notice.kind == "late", Notice.user_id == mgr)))
    assert len(first) == 1 and "Closing shift" in first[0] and "11:00 PM" in first[0]
    client.post(f"{S}/log/sign-off", headers=shop["sup"], json={"location_id": a, "shift_key": "opening"})
    clock["now"] = at(clock["day"], 16, 5)  # after the opening (11 AM) and mid (4 PM) shifts end
    with SessionLocal() as db:
        sl.sweep(db, clock["now"])
        sl.sweep(db, clock["now"])
        msgs = list(db.scalars(select(Notice.message).where(Notice.kind == "late", Notice.user_id == mgr)
                               .order_by(Notice.id)))
    assert len(msgs) == 2 and "Mid shift" in msgs[1] and "4:00 PM" in msgs[1]  # opening was signed off


def test_offline_messages_are_not_sent_twice(client, shop):
    ch = chan(client, shop["staff"], shop["a"], "all_staff")
    one = post(client, shop["staff"], ch["id"], "Sent with no signal", client_id="c-123", device_at=1).json()
    two = post(client, shop["staff"], ch["id"], "Sent with no signal", client_id="c-123").json()
    assert one["id"] == two["id"]
    n1 = note(client, shop["sup"], shop["a"], "Offline note", client_id="n-1").json()
    assert note(client, shop["sup"], shop["a"], "Offline note", client_id="n-1").json()["id"] == n1["id"]


def test_photos_follow_who_can_see_the_message(client, shop):
    a = shop["a"]
    r = client.post(f"{S}/files?location_id={a}&name=leak.jpg", headers={**shop["mgr"], "Content-Type": "image/jpeg"},
                    content=JPEG)
    assert r.status_code == 200 and r.json()["type"] == "image/jpeg"
    f = r.json()["id"]
    bad = client.post(f"{S}/files?location_id={a}&name=x.exe", headers=shop["mgr"], content=b"MZ....")
    assert bad.status_code == 422
    m = note(client, shop["mgr"], a, "Leak photo", part="manager", files=[f]).json()
    assert m["files"][0]["name"] == "leak.jpg"
    assert client.get(f"{S}/files/{f}", headers=shop["owner"]).content == JPEG
    assert client.get(f"{S}/files/{f}", headers=shop["staff"]).status_code == 404  # manager log
    assert note(client, shop["sup"], a, "reuse", files=[f]).status_code == 200  # same location, sent already
    assert client.get(f"{S}/files/{f}", headers=shop["bmgr"]).status_code == 404


def test_search_by_word_person_and_tag(client, shop):
    a = shop["a"]
    note(client, shop["sup"], a, "Freezer alarm went off", tags=["equipment"])
    note(client, shop["mgr"], a, "Freezer warranty call", part="manager")
    ch = chan(client, shop["staff"], a, "all_staff")
    post(client, shop["staff"], ch["id"], "Is the freezer fixed?")
    staff = client.get(f"{S}/search?location_id={a}&q=freezer", headers=shop["staff"]).json()
    assert sorted(x["text"] for x in staff) == ["Freezer alarm went off", "Is the freezer fixed?"]
    mgr = client.get(f"{S}/search?location_id={a}&q=freezer", headers=shop["mgr"]).json()
    assert len(mgr) == 3
    tagged = client.get(f"{S}/search?location_id={a}&tag=equipment", headers=shop["mgr"]).json()
    assert [x["text"] for x in tagged] == ["Freezer alarm went off"]
    by = client.get(f"{S}/search?location_id={a}&person={uid(client, shop['staff'])}", headers=shop["mgr"]).json()
    assert [x["where"] for x in by] == ["#All Staff"]
    assert client.get(f"{S}/search?location_id={a}", headers=shop["mgr"]).status_code == 422


def test_settings_prefs_and_translation(client, shop, monkeypatch):
    a = shop["a"]
    assert client.put(f"{S}/settings", headers=shop["staff"], json={"location_id": a, "shifts": []}).status_code == 403
    r = client.put(f"{S}/settings", headers=shop["mgr"], json={"location_id": a, "shifts": [
        {"name": "Morning", "end": "14:00"}, {"name": "Night", "end": "01:30"}]})
    assert r.status_code == 200 and [s["key"] for s in r.json()["shifts"]] == ["morning", "night"]
    log = client.get(f"{S}/log?location_id={a}", headers=shop["staff"]).json()
    assert [s["name"] for s in log["shifts"]] == ["Morning", "Night"] and log["shifts"][1]["end_label"] == "1:30 AM"
    r = client.put(f"{S}/me/prefs", headers=shop["staff"], json={"quiet_start": "22:00"})
    assert r.status_code == 422
    r = client.put(f"{S}/me/prefs", headers=shop["staff"],
                   json={"quiet_start": "22:00", "quiet_end": "7:00", "language": "pa", "phone": "4035550101"})
    assert r.status_code == 200 and r.json()["quiet_end"] == "07:00"
    ch = chan(client, shop["mgr"], a, "all_staff")
    m = post(client, shop["mgr"], ch["id"], "Team meeting at 3").json()
    assert client.post(f"{S}/messages/{m['id']}/translate", headers=shop["staff"], json={}).status_code == 409
    monkeypatch.setenv("GOOGLE_TRANSLATE_KEY", "test")
    calls = []
    monkeypatch.setattr(sl, "translate", lambda text, lang: calls.append(lang) or f"[{lang}] {text}")
    r = client.post(f"{S}/messages/{m['id']}/translate", headers=shop["staff"], json={})
    assert r.json()["text"] == "[pa] Team meeting at 3" and r.json()["language_name"] == "Punjabi"
    client.post(f"{S}/messages/{m['id']}/translate", headers=shop["staff"], json={})
    assert calls == ["pa"]  # kept for the next reader
    with SessionLocal() as db:
        p = sl.prefs(db, uid(client, shop["staff"]))
        loc = db.get(sl.Location, a)
        assert sl.in_quiet_hours(p, loc, at(shop["clock"]["day"], 23, 0))
        assert not sl.in_quiet_hours(p, loc, at(shop["clock"]["day"], 12, 0))


def test_cash_out_shortage_goes_to_the_manager_log(client, auth):
    loc = add(client, auth)["id"]
    for mod in ("cash_out", "shift_log"):
        turn_on(client, auth, loc, module=mod)
    staff = person(client, auth, "staff", "sam@example.com", [loc])
    mgr = person(client, auth, "manager", "mgr@example.com", [loc])
    co = client.post("/api/cash-out/cash_out", headers=staff,
                     json=cash_out(loc, cash_sales=510, over_short_comment="Gave wrong change")).json()
    assert client.post(f"/api/cash-out/cash_out/{co['id']}/submit", headers=staff).status_code == 200
    with SessionLocal() as db:
        m = db.scalar(select(SlMessage).where(SlMessage.part == "manager"))
    assert m and "short by $10.00" in m.text and "Gave wrong change" in m.text
    assert m.link["module"] == "cash_out"
    log = client.get(f"{S}/log?location_id={loc}", headers=mgr).json()
    assert any("short by $10.00" in n["text"] for s in log["shifts"] for n in s["notes"])
    assert not any(n["part"] == "manager" for s in client.get(
        f"{S}/log?location_id={loc}", headers=staff).json()["shifts"] for n in s["notes"])

