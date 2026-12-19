"""Reading prep recipes and menu recipes from a file (PDF, Excel or CSV) for Inventory Management.

Two shapes are read:
- A table with a Recipe column (one row per ingredient: Recipe, Ingredient, Qty, Unit...), like the
  template. Rows with an empty Recipe cell belong to the recipe above.
- Recipe cards, as most recipe PDFs are: a recipe name, lines like "Yield: 4 L", "Category: Sauces",
  "Menu price: $12.99", the ingredients ("Mayonnaise  2  L", "2 kg diced onions", "Ketchup 500 mL"),
  then the method. Several recipes can follow each other in one file.

Nothing is saved here: the person checks every recipe, and which product each line is, first."""
import re

from . import sheet_import as si

MAX_RECIPES = 300
MAX_LINES = 120

# Columns of the table shape (and of the ingredient tables inside recipe cards).
COLUMNS = {
    "recipe": ("Recipe", "Recipe name", "Menu item", "Prep item", "Item name", "Dish"),
    "ingredient": ("Ingredient", "Ingredients", "Product", "Item", "Component", "Description"),
    "qty": ("Qty", "Quantity", "Amount", "Qty used", "Recipe qty", "Measure"),
    "unit": ("Unit", "UOM", "Units", "Unit of measure", "Recipe unit"),
    "trim": ("Trim", "Trim %", "Trim loss", "Trim loss %", "Waste %", "Loss %"),
    "yield_qty": ("Yield", "Makes", "Batch yield", "Yield qty", "Portions", "Batch size"),
    "yield_unit": ("Yield unit", "Unit made", "Makes unit"),
    "category": ("Category", "Section", "Station"),
    "price": ("Price", "Menu price", "Selling price", "Sell price"),
    "code": ("Code", "POS code", "PLU", "Item code", "Sales code"),
    "notes": ("Method", "Notes", "Instructions", "Directions"),
}
KNOWN = {si.norm(s) for names in COLUMNS.values() for s in names}
TEMPLATE = ["Recipe", "Category", "Yield", "Yield unit", "Price", "Code", "Ingredient", "Qty", "Unit", "Trim %",
            "Method"]
SAMPLES = [
    ["Sample burger sauce", "Sauces", "2", "L", "", "", "Sample mayonnaise", "1.5", "L", "", "Whisk, label, date."],
    ["", "", "", "", "", "", "Sample ketchup", "500", "mL", "", ""],
    ["Sample cheeseburger", "Burgers", "1", "portion", "12.99", "101", "Sample ground beef", "150", "g", "", ""],
    ["", "", "", "", "", "", "Sample burger buns", "1", "each", "", ""],
    ["", "", "", "", "", "", "Sample burger sauce", "30", "mL", "", ""],
]

# Words read as a unit right after a quantity ("2 kg onions", "3 cloves garlic").
UNIT_WORDS = {
    "g", "gram", "grams", "gr", "kg", "kgs", "kilogram", "kilograms", "mg", "lb", "lbs", "pound", "pounds", "oz",
    "ounce", "ounces", "ml", "millilitre", "milliliter", "millilitres", "milliliters", "l", "litre", "liter",
    "litres", "liters", "tsp", "teaspoon", "teaspoons", "tbsp", "tablespoon", "tablespoons", "cup", "cups",
    "fl oz", "floz", "pt", "pint", "pints", "qt", "quart", "quarts", "gal", "gallon", "gallons", "each", "ea", "pc",
    "pcs", "piece", "pieces", "unit", "units", "dozen", "dz", "slice", "slices", "clove", "cloves", "bunch",
    "bunches", "can", "cans", "case", "cases", "bag", "bags", "bottle", "bottles", "box", "boxes", "jar", "jars",
    "pack", "packs", "portion", "portions", "batch", "batches", "head", "heads", "leaf", "leaves", "sprig",
    "sprigs", "pinch", "dash", "tub", "tubs", "sheet", "sheets", "pump", "pumps", "scoop", "scoops", "ladle",
    "ladles", "wedge", "wedges", "strip", "strips", "patty", "patties", "bun", "buns",
}
# How a few spellings are written in the app.
UNIT_SPELL = {"gr": "g", "kgs": "kg", "ml": "mL", "millilitre": "mL", "milliliter": "mL", "millilitres": "mL",
              "milliliters": "mL", "l": "L", "litre": "L", "liter": "L", "litres": "L", "liters": "L",
              "teaspoon": "tsp", "teaspoons": "tsp", "tablespoon": "tbsp", "tablespoons": "tbsp", "lbs": "lb",
              "ea": "each", "pcs": "each", "pc": "each", "piece": "each", "pieces": "each"}
FRACTIONS = {"½": ".5", "¼": ".25", "¾": ".75", "⅓": ".333", "⅔": ".667", "⅛": ".125"}
NUM = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?|\.\d+)"

LABEL = re.compile(
    r"^\s*(?P<key>recipe name|recipe|menu item|prep item|item name|name|title|yields?|makes|batch size|batch yield|"
    r"yield qty|portions?|servings?|serves|category|section|station|menu price|selling price|sell price|price|"
    r"pos code|plu|sales code|item code|code)\s*(?:[:#=]|\s-\s)\s*(?P<val>.*)$", re.I)
SECTION = re.compile(r"^\s*(?P<key>ingredients?|components?|build|assembly|method|instructions?|directions?|"
                     r"procedure|steps|preparation|prep notes|notes?|shelf life|storage|allergens?|plating|"
                     r"presentation|equipment|tools)\s*:?\s*(?P<val>.*)$", re.I)
NOTE_SECTIONS = {"method", "instruction", "instructions", "direction", "directions", "procedure", "steps",
                 "preparation", "prep notes", "note", "notes", "shelf life", "storage", "allergen", "allergens",
                 "plating", "presentation", "equipment", "tools"}
NAME_KEYS = {"recipe name", "recipe", "menu item", "prep item", "item name", "name", "title"}
YIELD_KEYS = {"yield", "yields", "makes", "batch size", "batch yield", "yield qty", "portion", "portions",
              "serving", "servings", "serves"}
PRICE_KEYS = {"menu price", "selling price", "sell price", "price"}
CODE_KEYS = {"pos code", "plu", "sales code", "item code", "code"}
CAT_KEYS = {"category", "section", "station"}


def _fix(s: str) -> str:
    for k, v in FRACTIONS.items():
        s = re.sub(rf"(\d)\s*{k}", lambda m, v=v: m.group(1) + v, s).replace(k, "0" + v)
    return s


def qty_of(s: str) -> float | None:
    """2, 1.5, 1,5, 1/2, 1 1/2, ½ -> a number; None when it is not one."""
    s = _fix(str(s or "").strip())
    m = re.fullmatch(r"(\d+)\s+(\d+)/(\d+)", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) / max(1, int(m.group(3)))
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    if m:
        return int(m.group(1)) / max(1, int(m.group(2)))
    try:
        x = float(s.replace(",", "."))
    except ValueError:
        return None
    return x if x >= 0 else None


def unit_of(s: str) -> str:
    k = re.sub(r"\s+", " ", str(s or "").strip().lower().rstrip("."))
    return UNIT_SPELL.get(k, k if k in UNIT_WORDS else str(s or "").strip())[:30]


def _is_unit(w: str) -> bool:
    return re.sub(r"\s+", " ", w.strip().lower().rstrip(".")) in UNIT_WORDS


def amount(s: str) -> tuple[float, str] | None:
    """'4 L', '2kg', '20 portions', '1 1/2 cups' -> (qty, unit). The unit can be any word."""
    s = _fix(str(s or "").strip())
    m = re.match(rf"^~?\s*(?P<q>{NUM})\s*(?P<u>[A-Za-z][A-Za-z .]*?)?\s*(?:\(.*\))?\.?$", s)
    if not m:
        return None
    q = qty_of(m.group("q"))
    if q is None:
        return None
    return q, unit_of(m.group("u") or "")


def ingredient(cells: list[str]) -> dict | None:
    """One ingredient line without column titles, or None when there is no quantity in it."""
    trim = 0.0
    rest = []
    for c in cells:
        t = c.strip()
        if re.fullmatch(r"\$\s*[\d,]+(\.\d+)?", t):          # a cost column: left out
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%(?:\s*trim(?:\s*loss)?)?", t, re.I)
        if m:
            trim = float(m.group(1))
            continue
        rest.append(t)
    text = _fix(re.sub(r"\s+", " ", " ".join(rest)).strip(" -•*·\u2022\t"))
    text = re.sub(r"^\d+[.)]\s+(?=\D)", "", text)            # "1. Onions 2 kg" (a numbered list)
    if not text:
        return None
    m = re.search(r"\((\d+(?:\.\d+)?)\s*%\s*trim(?:\s*loss)?\)", text, re.I)
    if m:
        trim = float(m.group(1))
        text = (text[:m.start()] + text[m.end():]).strip()
    # Quantity first: "2 kg diced onions", "3 cloves garlic", "1 1/2 cups milk", "4 x buns"
    m = re.match(rf"^(?P<q>{NUM})\s*(?:x\s+)?(?P<rest>.+)$", text, re.I)
    if m and qty_of(m.group("q")) is not None and not re.match(r"^\s*%", m.group("rest")):
        words = m.group("rest").split()
        unit = ""
        if len(words) >= 2 and _is_unit(" ".join(words[:2])):
            unit, words = " ".join(words[:2]), words[2:]
        elif words and _is_unit(words[0]) and len(words) > 1:
            unit, words = words[0], words[1:]
        name = re.sub(r"^of\s+", "", " ".join(words), flags=re.I).strip(" ,-:")
        if name:
            return {"text": " ".join(cells)[:200], "name": name[:200], "qty": qty_of(m.group("q")),
                    "unit": unit_of(unit), "trim": trim}
    # Name first: "Ketchup 500 mL", "Onions - 2kg", "Beef patty ..... 1 each"
    m = re.match(rf"^(?P<name>.*?[A-Za-z].*?)[\s.:\-–…]+(?P<q>{NUM})\s*(?P<u>[A-Za-z][A-Za-z .]*?)?\.?$", text)
    if m and qty_of(m.group("q")) is not None:
        name = m.group("name").strip(" ,-:.")
        unit = (m.group("u") or "").strip()
        if name and (not unit or len(unit) <= 20):
            return {"text": " ".join(cells)[:200], "name": name[:200], "qty": qty_of(m.group("q")),
                    "unit": unit_of(unit), "trim": trim}
    return None


def _new(name: str) -> dict:
    return {"name": re.sub(r"\s+", " ", name).strip(" :-")[:200], "category": "", "code": "", "price": None,
            "yield_qty": None, "yield_unit": "", "lines": [], "notes": [], "problems": []}


def _finish(r: dict) -> dict:
    r["notes"] = "\n".join(r["notes"])[:4000]
    if len(r["lines"]) > MAX_LINES:
        r["problems"].append(f"Only the first {MAX_LINES} ingredients were kept")
        r["lines"] = r["lines"][:MAX_LINES]
    return r


def from_table(rows: list[list[str]], start: int, cols: dict[int, str]) -> list[dict]:
    out: list[dict] = []
    cur = None
    for d in si.by_header(rows, start, cols):
        name = (d.get("recipe") or "").strip()
        if name and (cur is None or name.lower() != cur["name"].lower()):
            cur = _new(name)
            out.append(cur)
        if cur is None:
            continue
        for k in ("category", "code"):
            if d.get(k) and not cur[k]:
                cur[k] = d[k][:80 if k == "category" else 40]
        if d.get("price") and cur["price"] is None:
            try:
                cur["price"] = si.number(d["price"], "price")
            except si.ImportProblem as e:
                cur["problems"].append(str(e))
        if d.get("yield_qty") and cur["yield_qty"] is None:
            a = amount(d["yield_qty"])
            if a:
                cur["yield_qty"], cur["yield_unit"] = a[0], a[1] or cur["yield_unit"]
        if d.get("yield_unit") and not cur["yield_unit"]:
            cur["yield_unit"] = unit_of(d["yield_unit"])
        if d.get("notes"):
            cur["notes"].append(d["notes"])
        ing = (d.get("ingredient") or "").strip()
        if ing:
            cur["lines"].append(_table_line(d, ing))
    return [_finish(r) for r in out[:MAX_RECIPES]]


def _table_line(d: dict, ing: str) -> dict:
    q, unit = qty_of(d.get("qty")), unit_of(d.get("unit") or "")
    if q is None and d.get("qty"):
        a = amount(d["qty"])                                 # "2 kg" in the Qty column
        if a:
            q, unit = a[0], unit or a[1]
    trim = 0.0
    if d.get("trim"):
        t = qty_of(str(d["trim"]).replace("%", ""))
        trim = t if t is not None and t < 100 else 0.0
    return {"text": " ".join(v for v in (ing, d.get("qty", ""), d.get("unit", "")) if v)[:200], "name": ing[:200],
            "qty": q, "unit": unit, "trim": trim}


def _label(cell: str) -> tuple[str, str] | None:
    m = LABEL.match(cell)
    if not m:
        return None
    key = m.group("key").lower()
    val = m.group("val").strip()
    if key in NAME_KEYS and not val:
        return None
    return key, val


def _looks_like_start(lines: list[list[str]], i: int) -> bool:
    """A line without a quantity is a recipe name when a yield, an ingredients heading, column
    titles or a 'Recipe:' line follows it within three lines."""
    for cells in lines[i + 1:i + 4]:
        lab = _label(cells[0]) if cells else None
        if lab and (lab[0] in YIELD_KEYS or lab[0] in NAME_KEYS or lab[0] in CAT_KEYS):
            return True
        s = SECTION.match(" ".join(cells))
        if s and s.group("key").lower().startswith(("ingredient", "component", "build", "assembly")):
            return True
        if _header(cells):
            return True
    return False


def _header(cells: list[str]) -> dict[int, str]:
    if len(cells) < 2:
        return {}
    _, found = si.find_header([cells], {k: COLUMNS[k] for k in ("ingredient", "qty", "unit", "trim")})
    return found if "ingredient" in found.values() and ("qty" in found.values() or "unit" in found.values()) else {}


def from_cards(lines: list[list[str]]) -> tuple[list[dict], list[str]]:
    out: list[dict] = []
    skipped: list[str] = []
    cur = None
    mode = "head"          # head (before the ingredients), ing, notes
    cols: dict[int, str] = {}
    for i, cells in enumerate(lines):
        cells = [c for c in cells if c.strip()]
        if not cells:
            continue
        joined = " ".join(cells)
        # A "Recipe: name" line always starts a recipe.
        lab = _label(cells[0])
        if lab and lab[0] in NAME_KEYS:
            cur = _new(lab[1])
            out.append(cur)
            mode, cols = "head", {}
            cells = cells[1:]
            if not cells:
                continue
            joined = " ".join(cells)
        labs = [x for x in (_label(c) for c in cells) if x]
        others = [c for c in cells if not _label(c)]
        if labs and cur is not None and _label(cells[0]) and all(SECTION.match(c) for c in others):
            cur["notes"].extend(others)          # "Yield: 4 L   Shelf life: 5 days"
            for key, val in labs:
                if key in YIELD_KEYS:
                    a = amount(val)
                    if a:
                        cur["yield_qty"] = a[0]
                        cur["yield_unit"] = a[1] or ("portion" if key.startswith(("portion", "serv")) else "")
                elif key in CAT_KEYS:
                    cur["category"] = val[:80]
                elif key in PRICE_KEYS:
                    try:
                        cur["price"] = si.number(val.split()[0] if val else "", "menu price")
                    except si.ImportProblem as e:
                        cur["problems"].append(str(e))
                elif key in CODE_KEYS:
                    cur["code"] = val[:40]
            continue
        sec = SECTION.match(joined)
        if sec and cur is not None and len(joined) <= 60 + len(sec.group("val")):
            key = sec.group("key").lower()
            if key in NOTE_SECTIONS:
                mode = "notes"
                if sec.group("val"):
                    cur["notes"].append(f"{sec.group('key')}: {sec.group('val')}")
                elif key not in ("method", "instructions", "instruction", "directions", "procedure", "steps"):
                    cur["notes"].append(sec.group("key").title() + ":")
            else:
                mode, cols = "ing", {}
            continue
        hdr = _header(cells)
        if hdr:
            if cur is None:
                cur = _new("Recipe 1")
                out.append(cur)
            mode, cols = "ing", hdr
            continue
        ing = None
        if mode != "notes" and cur is not None:
            if cols and len(cells) >= 2:
                d = {f: (cells[j] if j < len(cells) else "") for j, f in cols.items()}
                if d.get("ingredient") and (qty_of(d.get("qty")) is not None or amount(d.get("qty", ""))):
                    ing = _table_line(d, d["ingredient"])
            ing = ing or ingredient(cells)
        if ing:
            cur["lines"].append(ing)
            if mode == "head":
                mode = "ing"
            continue
        # A line without a quantity: a new recipe, a heading, a note or something left out.
        empty = cur is not None and mode == "head" and not (cur["lines"] or cur["notes"] or cur["category"]
                                                          or cur["price"] is not None or cur["yield_qty"] is not None)
        if cur is None or empty or (mode != "head" and _looks_like_start(lines, i)):
            if len(joined) <= 120 and not re.search(r"[.!?]$", joined) and (cur is None or _looks_like_start(lines, i)):
                if empty:                        # the line before was a title, like "Recipe book"
                    out.pop()
                    skipped.append(cur["name"])
                cur = _new(joined)
                out.append(cur)
                mode, cols = "head", {}
                continue
        if cur is None:
            skipped.append(joined[:120])
        elif mode == "notes":
            cur["notes"].append(joined)
        elif mode == "ing" and len(joined) <= 80 and not re.search(r"[.!?]$", joined) and si.is_heading(cells) == "":
            cur["lines"].append({"text": joined[:200], "name": joined[:200], "qty": None, "unit": "", "trim": 0.0})
        else:
            cur["notes"].append(joined)
    for r in out:
        if not r["lines"]:
            r["problems"].append("No ingredients were found")
    return [_finish(r) for r in out[:MAX_RECIPES]], skipped


def read(filename: str, data: bytes) -> tuple[list[dict], str, list[str]]:
    """The recipes in the file, where they came from (csv, excel or pdf), and warnings."""
    rows, source = si.read_rows(filename, data, KNOWN, grid=False)
    if source == "pdf":     # a recipe table (Recipe | Ingredient | Qty ...) is read by where its values sit
        table = si.pdf_grid(data, KNOWN)
        if table:
            s, c = si.find_header(table, COLUMNS)
            if s >= 0 and {"recipe", "ingredient"} <= set(c.values()):
                rows = table
    start, cols = si.find_header(rows, COLUMNS)
    warnings = []
    if start >= 0 and "recipe" in cols.values() and "ingredient" in cols.values():
        recipes = from_table(rows, start, cols)
    else:
        recipes, skipped = from_cards(rows)
        if skipped:
            warnings.append("Left out (before the first recipe): " + "; ".join(skipped[:3])
                            + ("…" if len(skipped) > 3 else ""))
    if not recipes:
        raise si.ImportProblem("No recipes were found in the file. Each recipe needs its name, then its "
                               "ingredients with quantities (like \"Ketchup 500 mL\"). Or use the template.")
    if source == "pdf":
        warnings.insert(0, "Read from a PDF: check every recipe and every ingredient before saving.")
    return recipes, source, warnings


# ----------------------------------------------------------------------------- matching

STOP = {"the", "of", "and", "a", "fresh", "chopped", "diced", "sliced", "minced", "large", "small", "medium"}


def words(name: str) -> set[str]:
    out = set()
    for w in si.norm(name).split():
        if w in STOP:
            continue
        if len(w) > 3 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("es") and w[-3] in "sxz":
            w = w[:-2]
        elif len(w) > 2 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.add(w)
    return out


def best_match(name: str, choices: list[tuple[str, str, str]]) -> dict | None:
    """choices: (kind, id, name). The closest one, and whether it is sure (the same name)."""
    n = si.norm(name)
    for kind, cid, cname in choices:
        if si.norm(cname) == n:
            return {"kind": kind, "id": cid, "name": cname, "sure": True}
    w = words(name)
    if not w:
        return None
    best, score = None, 0.0
    for kind, cid, cname in choices:
        cw = words(cname)
        if not cw:
            continue
        common = len(w & cw)
        if not common:
            continue
        s = common / len(w | cw)
        if cw <= w or w <= cw:
            s = max(s, 0.6)
        if s > score:
            best, score = (kind, cid, cname), s
    if best and score >= 0.5:
        return {"kind": best[0], "id": best[1], "name": best[2], "sure": score >= 0.99}
    return None
