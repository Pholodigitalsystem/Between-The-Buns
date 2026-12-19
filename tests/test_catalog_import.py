"""Branding Orders: Corporate uploads the catalog from Excel, CSV, PDF or a plain list."""
import io

from openpyxl import Workbook, load_workbook

from tests.test_portal import add

B = "/api/branding"
LIST = """Inventory

- \u2060meat mixer
- \u2060milkshake machine
- \u2060smoothie blender
- \u2060table numbers sets
- \u2060caddy's
- \u2060vpn gateway
- \u2060dual band modem
- \u2060ipad stand big
- \u2060small iPad stand
- \u2060receipt printer
- \u2060gift cards
- \u2060gift card envelopes
- \u2060different coupons
- \u20608 poster frames
T shirt from size small to XL
Hats
"""


def preview(client, auth, brand, name, data):
    r = client.post(f"{B}/items/import/preview?brand_id={brand}&filename={name}", headers=auth, content=data)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_plain_list_becomes_the_catalog(client, auth):
    brand = add(client, auth)["brand_id"]
    p = preview(client, auth, brand, "list.txt", LIST.encode())
    rows = {r["name"]: r for r in p["rows"]}
    assert "Inventory" in rows and len(p["rows"]) == 17  # the title line is shown; untick it
    assert rows["T shirt"]["sizes"] == ["S", "M", "L", "XL"] and rows["T shirt"]["category"] == "uniforms"
    assert rows["8 poster frames"]["category"] == "printed" and rows["Gift cards"]["category"] == "gift_cards"
    assert rows["VPN gateway"]["category"] == "equipment" and rows["Hats"]["category"] == "uniforms"
    assert "no price yet" in rows["Meat mixer"]["warning"]
    keep = [r for r in p["rows"] if r["name"] != "Inventory"]
    r = client.post(f"{B}/items/import", headers=auth, json={"brand_id": brand, "rows": keep})
    assert r.json() == {"added": 16, "updated": 0}
    cat = client.get(f"{B}/catalog?brand_id={brand}&all=true", headers=auth).json()
    assert len(cat) == 16 and next(i for i in cat if i["name"] == "T shirt")["sizes"] == ["S", "M", "L", "XL"]
    # again: the same names are updated, not added twice
    assert client.post(f"{B}/items/import", headers=auth, json={"brand_id": brand, "rows": keep}).json() == \
        {"added": 0, "updated": 16}


def test_an_excel_catalog_with_prices_and_stock(client, auth):
    brand = add(client, auth)["brand_id"]
    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Category", "Item code", "Sold by", "Price", "Sizes", "Stock", "Low at"])
    ws.append(["Gift cards", "Gift cards", "GC-01", "pack of 50", "$25.00", "", 400, 100])
    ws.append(["BTB hat", "", "HAT-1", "each", 12, "", 30, 5])
    ws.append(["Polo", "Uniforms", "", "each", "abc", "S-XL", "", ""])
    out = io.BytesIO()
    wb.save(out)
    p = preview(client, auth, brand, "catalog.xlsx", out.getvalue())
    gc, hat, polo = p["rows"]
    assert gc["price"] == "25.00" and gc["stock"] == 400 and gc["low_at"] == 100 and not gc["problem"]
    assert hat["category"] == "uniforms" and "price" in polo["problem"]
    r = client.post(f"{B}/items/import", headers=auth, json={"brand_id": brand, "rows": [gc, hat]})
    assert r.json()["added"] == 2
    corp = client.get(f"{B}/corp?brand_id={brand}", headers=auth)
    assert corp.status_code == 200
    t = client.get(f"{B}/items/template?brand_id={brand}", headers=auth)
    ws = load_workbook(io.BytesIO(t.content)).active
    assert [c.value for c in ws[1]][:2] == ["Item", "Category"] and ws.max_row == 3


def test_only_corporate_uploads_the_catalog(client, auth):
    from tests.test_phase1 import person
    loc = add(client, auth)
    mgr = person(client, auth, "manager", "mgr@example.com", [loc["id"]])
    r = client.post(f"{B}/items/import/preview?brand_id={loc['brand_id']}&filename=x.txt", headers=mgr, content=b"Hats")
    assert r.status_code == 403
