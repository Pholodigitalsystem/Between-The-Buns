"""Every upload offers example files (Excel, CSV and, where a PDF can be uploaded, PDF). Each
example, uploaded back unchanged, must read with no row needing a fix: so a manager who follows the
example's format never gets an error."""
import pytest

from tests.test_phase1 import person, turn_on
from tests.test_portal import add

MODULES = ["prep_count", "order_sheet", "cleaning", "checklist", "temperature_log", "inspection", "inventory"]


@pytest.fixture()
def shop(client, auth):
    a = add(client, auth)
    for m in MODULES:
        assert turn_on(client, auth, a["id"], module=m).status_code == 200, m
    mgr = person(client, auth, "manager", "mgr@example.com", [a["id"]])
    owner = person(client, auth, "owner", "own@example.com", [a["id"]])
    brand = client.get(f"/api/locations/{a['id']}", headers=auth).json()["brand_id"]
    return {"a": a["id"], "mgr": mgr, "owner": owner, "admin": auth, "brand": brand}


def _get(client, h, url):
    r = client.get(url, headers=h)
    assert r.status_code == 200, (url, r.text[:300])
    return r.content


def _post(client, h, url, data):
    r = client.post(url, headers=h, content=data)
    assert r.status_code == 200, (url, r.text[:300])
    return r.json()


def _row_problems(rows):
    return [(r.get("name") or r.get("text") or "?", r["problem"]) for r in rows if r.get("problem")]


# (name, example url, formats, preview url, who, what must be empty in the answer)
CASES = [
    ("prep count", "/api/prep-count/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/prep-count/import/preview?location_id={a}&filename=x.{f}", "mgr", lambda j: _row_problems(j["rows"])),
    ("order sheet", "/api/order-sheet/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/order-sheet/import/preview?location_id={a}&filename=x.{f}", "owner", lambda j: _row_problems(j["rows"])),
    ("inventory products", "/api/inventory/products/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/inventory/products/import/preview?location_id={a}&filename=x.{f}", "mgr",
     lambda j: _row_problems(j["rows"])),
    ("inventory sales", "/api/inventory/sales/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/inventory/sales/import/preview?location_id={a}&filename=x.{f}", "mgr", lambda j: _row_problems(j["rows"])),
    ("inventory recipes", "/api/inventory/recipes/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/inventory/recipes/import/preview?location_id={a}&kind=prep&filename=x.{f}", "mgr",
     lambda j: [(r["name"], p) for r in j["recipes"] for p in r["problems"]] or ([] if j["recipes"] else ["none"])),
    ("opening checklist", "/api/checklists/import-template.{f}?kind=opening", ["xlsx", "csv", "pdf"],
     "/api/checklists/import?location_id={a}&filename=Opening checklist.{f}", "mgr",
     lambda j: [w for w in j.get("warnings") or [] if not w.startswith("Read from a PDF")] + ([] if j.get("sections") else ["no sections"])
     + ([] if j["kind"] == "opening" and sum(len(s["tasks"]) for s in j["sections"]) == 7 else [j["kind"]])),
    ("closing checklist", "/api/checklists/import-template.{f}?kind=closing", ["xlsx", "csv", "pdf"],
     "/api/checklists/import?location_id={a}&filename=Closing checklist.{f}", "mgr",
     lambda j: [w for w in j.get("warnings") or [] if not w.startswith("Read from a PDF")] + ([] if j.get("sections") else ["no sections"])
     + ([] if j["kind"] == "closing" and sum(len(s["tasks"]) for s in j["sections"]) == 7 else [j["kind"]])),
    ("cleaning", "/api/cleaning/tasks-blank?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/cleaning/tasks/import?location_id={a}", "mgr", lambda j: j["problems"] + ([] if j["tasks"] else ["none"])),
    ("inspection", "/api/inspection/blank?brand_id={brand}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/inspection/templates/import?brand_id={brand}&name=x.{f}", "admin",
     lambda j: [p for p in j["problems"] if not p.startswith("Read from a PDF")] + ([] if sum(len(a.get("points") or a.get("items") or []) for a in j["areas"]) == 4
                                else ["not 4 points"])),
    ("temperature units", "/api/temperature/units/template?location_id={a}&format={f}", ["xlsx", "csv", "pdf"],
     "/api/temperature/units/import/preview?location_id={a}&filename=x.{f}", "mgr",
     lambda j: _row_problems(j["rows"])),
]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_every_example_uploads_without_a_problem(client, shop, case):
    name, get_url, formats, post_url, who, problems = case
    h = shop[who]
    for f in formats:
        data = _get(client, h, get_url.format(f=f, **shop))
        if f == "pdf":
            assert data[:4] == b"%PDF", (name, f)
        j = _post(client, h, post_url.format(f=f, **shop), data)
        assert problems(j) == [], (name, f, problems(j))


def test_temperature_units_from_a_list_of_my_own(client, shop):
    """A list typed by hand: spelling a little different from the app's, a type left empty, a unit
    already here. Each unit gets its type and cooler / freezer / hot holding; nothing is doubled."""
    a, h = shop["a"], shop["mgr"]
    r = client.post("/api/temperature/units", headers=h, json={"location_id": a, "name": "Walk-in cooler",
                                                                 "type": "walk_in_cooler", "cold": "cooler"})
    assert r.status_code == 200, r.text
    csv = ("Unit,Type,Cooler freezer or hot\n"
           "Walk-in cooler,Walk in cooler,Cooler\n"
           "Bar fridge,,\n"
           "Back freezer,walk in freezer,\n"
           "Soup warmer,,Hot\n"
           "Mystery box,,\n").encode()
    p = _post(client, h, f"/api/temperature/units/import/preview?location_id={a}&filename=u.csv", csv)
    got = {x["name"]: x for x in p["rows"]}
    assert got["Walk-in cooler"]["exists"]
    assert (got["Bar fridge"]["cold"], got["Back freezer"]["type"], got["Back freezer"]["cold"]) == \
        ("cooler", "walk_in_freezer", "freezer")
    assert got["Soup warmer"]["cold"] == "hot" and got["Mystery box"]["problem"]
    rows = [x for x in p["rows"] if not x["exists"] and not x["problem"]]
    r = client.post("/api/temperature/units/import", headers=h, json={"location_id": a, "rows": rows})
    assert r.json() == {"added": 3, "skipped": 0}
    r = client.post("/api/temperature/units/import", headers=h, json={"location_id": a, "rows": rows})
    assert r.json() == {"added": 0, "skipped": 3}
    names = {u["name"]: u for u in client.get(f"/api/temperature/units?location_id={a}", headers=h).json()}
    assert names["Back freezer"]["cold"] == "freezer" and len(names) == 4
    bad = client.post("/api/temperature/units/import", headers=h, json={"location_id": a, "rows": [{"name": "Box"}]})
    assert bad.status_code == 422


def _list_pdf(lines):
    """A printed list, as a manager might make one in Word: a title, bold headings, bullet lines."""
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    for kind, text in lines:
        pdf.set_font("Helvetica", "B" if kind == "h" else "", 14 if kind == "t" else 11)
        pdf.cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_cleaning_pdf_example_reads_like_the_excel_one(client, shop):
    a, h = shop["a"], shop["mgr"]
    keys = ("name", "equipment", "product", "repeat", "days", "month_day", "every_days", "due_time",
            "before_photo", "after_photo", "critical", "instructions")
    got = {}
    for f in ("xlsx", "pdf"):
        data = _get(client, h, f"/api/cleaning/tasks-blank?location_id={a}&format={f}")
        j = _post(client, h, f"/api/cleaning/tasks/import?location_id={a}", data)
        got[f] = [{k: str(t[k]) for k in keys} for t in j["tasks"]]
    assert got["pdf"] == got["xlsx"]


def test_cleaning_from_a_printed_list(client, shop):
    a, h = shop["a"], shop["mgr"]
    data = _list_pdf([("t", "Kitchen cleaning list"), ("h", "DAILY"), ("l", "- Wipe the prep tables"),
                      ("l", "- Empty the bins (critical)"), ("h", "Weekly tasks:"), ("l", "- Descale the dish machine"),
                      ("h", "WALK-IN COOLER"), ("l", "- Wipe the door seals")])
    j = _post(client, h, f"/api/cleaning/tasks/import?location_id={a}", data)
    assert j["problems"] == [] and any("list PDF" in n for n in j["notes"])
    t = {x["name"]: x for x in j["tasks"]}
    assert set(t) == {"Wipe the prep tables", "Empty the bins", "Descale the dish machine", "Wipe the door seals"}
    assert (t["Wipe the prep tables"]["repeat"], t["Descale the dish machine"]["repeat"]) == ("daily", "weekly")
    assert t["Empty the bins"]["critical"] and not t["Wipe the prep tables"]["critical"]
    assert t["Wipe the door seals"]["equipment"] == "Walk-in Cooler" and not t["Wipe the prep tables"]["equipment"]
    r = _post(client, h, f"/api/cleaning/tasks/import?location_id={a}&save=true", data)
    assert (r["added"], r["equipment_added"]) == (4, 1)


def test_inspection_from_a_printed_list(client, shop):
    data = _list_pdf([("t", "Store visit"), ("h", "FRONT OF HOUSE"), ("l", "- Tables are clean"),
                      ("l", "- Menus are clean and complete"), ("h", "Kitchen:"),
                      ("l", "- Cooler at 4 C or below (critical)"), ("l", "- Hand sink stocked")])
    j = _post(client, shop["admin"], f"/api/inspection/templates/import?brand_id={shop['brand']}&name=Store visit.pdf",
              data)
    assert j["source"] == "pdf" and j["name"] == "Store visit"
    areas = {x["name"]: x["points"] for x in j["areas"]}
    assert list(areas) == ["Front of House", "Kitchen"]
    assert [p["text"] for p in areas["Kitchen"]] == ["Cooler at 4 C or below", "Hand sink stocked"]
    assert areas["Kitchen"][0]["critical"] and not areas["Kitchen"][1]["critical"]
    assert all(p["answer"] == "pnf" for ps in areas.values() for p in ps)


def test_a_scanned_pdf_says_so(client, shop):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.rect(10, 10, 50, 50)
    data = bytes(pdf.output())
    r = client.post(f"/api/cleaning/tasks/import?location_id={shop['a']}", headers=shop["mgr"], content=data)
    assert r.status_code == 422 and "scan" in r.json()["detail"]
    r = client.post(f"/api/inspection/templates/import?brand_id={shop['brand']}&name=x.pdf", headers=shop["admin"],
                    content=data)
    assert r.status_code == 422 and "scan" in r.json()["detail"]
