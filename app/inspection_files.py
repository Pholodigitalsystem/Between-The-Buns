"""Inspection files (SOP 7.3, 7.4 and 14.4): read a template from Excel or CSV for the preview
screen, the blank import files, and exports of templates and inspections to Excel, CSV and PDF.
The spreadsheet and PDF tools are the Checklist module's."""
import io
import re
import zipfile

from .checklist_files import _pdf, _table, pdf_text, read_csv, to_csv, to_xlsx
from .inspection import (ANSWERS, DEFAULT_AREAS, LEVELS, NEEDS, InError, clean_content, level_of,
                         new_id, value_text)

COLUMNS = ["Area", "Point", "Answer type", "Critical", "Photo required", "Comment required",
           "Points", "Weight", "What good looks like", "Lowest", "Highest", "Unit"]
_HEAD = {
    "area": "area", "section": "area", "category": "area", "group": "area",
    "point": "text", "points to check": "text", "item": "text", "question": "text", "check": "text",
    "standard": "text",
    "answertype": "answer", "answer": "answer", "type": "answer",
    "critical": "critical", "criticalpoint": "critical",
    "photorequired": "photo", "photo": "photo", "commentrequired": "comment", "comment": "comment",
    "points": "points", "score": "points", "pointsworth": "points", "weight": "weight",
    "whatgoodlookslike": "good", "good": "good", "standardnote": "good", "notes": "good",
    "lowest": "min", "min": "min", "minimum": "min", "highest": "max", "max": "max",
    "maximum": "max", "unit": "unit", "units": "unit",
}
_ANS = {"": "pnf", "pnf": "pnf", "pass": "pnf", "passfail": "pnf", "passneedsattentionfail": "pnf",
        "passneedsattentionorfail": "pnf", "passattentionfail": "pnf",
        "ypn": "ypn", "yesno": "ypn", "yespartialno": "ypn", "yespartialorno": "ypn",
        "rating": "rating", "rating15": "rating", "ratingfrom1to5": "rating", "15": "rating",
        "stars": "rating", "number": "number", "num": "number", "anumber": "number",
        "temperature": "number"}
MAX_IMPORT_BYTES = 4_000_000


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return str(v).strip()


_HEADN = {_norm(k): v for k, v in _HEAD.items()}


def parse_rows(rows: list[list]) -> tuple[dict, list[str]]:
    """The first row with a Point column is the header. Rows with a problem are fixed where
    they can be and listed, so the person can check them on the preview (SOP 7.3)."""
    header_at, cols = None, {}
    for i, row in enumerate(rows[:20]):
        names = {}
        for j, v in enumerate(row):
            key = _HEADN.get(_norm(v))
            if key and key not in names:
                names[key] = j
        if "text" in names:
            header_at, cols = i, names
            break
    if header_at is None:
        raise InError("No Point column was found. The first row needs the column names: "
                      + ", ".join(COLUMNS[:6]) + ". Download the blank file to see them.")
    areas: list[dict] = []
    by_name: dict = {}
    problems: list[str] = []
    current = ""
    for n, row in enumerate(rows[header_at + 1:], header_at + 2):
        def get(key, row=row):
            return _cell(row[cols[key]]) if key in cols and cols[key] < len(row) else ""
        text = get("text")
        if get("area"):
            current = get("area")
        if not text:
            if any(get(k) for k in ("answer", "critical", "photo", "comment", "points")):
                problems.append(f"Row {n}: there is no point text, so the row was left out.")
            continue
        answer = _ANS.get(_norm(get("answer")))
        if answer is None:
            problems.append(f'Row {n}: answer type "{get("answer")}" is not known; it is Pass, Needs attention or Fail.')
            answer = "pnf"
        raw = {"text": text, "answer": answer, "critical": get("critical"), "photo": get("photo"),
               "comment": get("comment"), "good": get("good"), "points": get("points") or 1,
               "weight": get("weight"), "min": get("min"), "max": get("max"), "unit": get("unit")}
        try:
            point = clean_content({"areas": [{"name": "x", "points": [raw]}]}, use="surprise")["areas"][0]["points"][0]
        except InError as e:
            problems.append(f"Row {n}: {e}. The points, weight and range were reset.")
            point = clean_content({"areas": [{"name": "x", "points": [
                {**raw, "points": 1, "weight": "", "min": "", "max": ""}]}]}, use="surprise")["areas"][0]["points"][0]
        if len(text) > 300:
            problems.append(f"Row {n}: the point is longer than 300 letters and was cut.")
        name = (current or "Points")[:80]
        if name.lower() not in by_name:
            by_name[name.lower()] = {"id": new_id(), "name": name, "weight": 1, "points": []}
            areas.append(by_name[name.lower()])
        by_name[name.lower()]["points"].append(point)
    if not areas:
        raise InError("No points were found under the Point column")
    return {"areas": areas}, problems


def read_import(filename: str, data: bytes) -> dict:
    if not data:
        raise InError("The file is empty")
    if len(data) > MAX_IMPORT_BYTES:
        raise InError("The file is larger than 4 MB")
    name = re.sub(r"\.(csv|xlsx|xls|pdf|txt)$", "", (filename or "").rsplit("/", 1)[-1], flags=re.I)
    name = re.sub(r"[_]+", " ", name).strip()[:160]
    if data[:4] == b"%PDF":
        (rows, title), source = _pdf_rows(data), "pdf"
        name, note = title or name, "Read from a PDF: check every point before saving."
    elif data[:4] == b"\xd0\xcf\x11\xe0":
        raise InError("This is an old Excel file (.xls). Open it in Excel and save it as .xlsx, or as CSV.")
    elif data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                ok = "xl/workbook.xml" in z.namelist()
        except zipfile.BadZipFile:
            ok = False
        if not ok:
            raise InError("Use an Excel (.xlsx), CSV or PDF file")
        rows, source, note = _xlsx_rows(data), "excel", ""
    else:
        if b"\x00" in data[:2000]:
            raise InError("Use an Excel (.xlsx), CSV or PDF file")
        rows, source, note = read_csv(data), "csv", ""
    content, problems = parse_rows(rows)
    if note:
        problems.insert(0, note)
    others = [p for a in content["areas"] for p in a["points"] if p["answer"] != "pnf"]
    return {"source": source, "name": name, **content, "problems": problems,
            "only_pnf": not others}


class _Known:
    """Column titles the PDF table reader looks for: any title the import knows."""
    def __contains__(self, v) -> bool:
        return _norm(v) in _HEADN


def _pdf_rows(data: bytes) -> tuple[list[list], str]:
    """A table with column titles (like the example file) is read column by column. Any other
    PDF is read as a printed list: headings are areas, each line under them is a point (Pass,
    Needs attention or Fail), and "(critical)" after a point makes it critical."""
    from .checklist_files import ImportProblem, read_pdf
    from .sheet_import import pdf_grid
    try:
        grid = pdf_grid(data, _Known())
    except Exception:  # noqa: BLE001
        grid = None
    if grid and any(_HEADN.get(_norm(v)) == "text" for r in grid[:40] for v in r):
        for i, row in enumerate(grid):
            if any(_HEADN.get(_norm(v)) == "text" for v in row):
                return grid[i:], ""
    try:
        content, _, title = read_pdf(data, ("inspection", "audit", "visit", "checklist", "walk"))
    except ImportProblem as e:
        raise InError(str(e).rstrip(".").replace("Excel template", "example Excel file"))
    rows = [["Area", "Point", "Critical"]]
    for sec in content["sections"]:
        for t in sec["tasks"]:
            rows.append(["" if sec["name"] == "Tasks" else sec["name"], t["text"],
                         "Yes" if t.get("critical") else "No"])
    return rows, title


def blank_pdf() -> bytes:
    from .examples import example_pdf
    return example_pdf("Inspection template", COLUMNS, _sample())


def _xlsx_rows(data: bytes) -> list[list]:
    """The first sheet with a Point column (the blank file also has a help sheet)."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise InError("That Excel file could not be opened. Save it again as .xlsx.") from None
    first = None
    for ws in wb.worksheets:
        got = [list(r) for r in ws.iter_rows(values_only=True, max_row=2000)]
        if any(_HEADN.get(_norm(v)) == "text" for r in got[:20] for v in r):
            return got
        first = first if first is not None else got
    return first or []


# ----------------------------------------------------------------------------- export

def _yes(v) -> str:
    return "Yes" if v else "No"


def template_rows(content: dict) -> list[list]:
    rows = []
    for a in content.get("areas", []):
        for p in a.get("points", []):
            rows.append([a["name"], p["text"], ANSWERS.get(p.get("answer"), ""), _yes(p.get("critical")),
                         NEEDS.get(p.get("photo"), ""), NEEDS.get(p.get("comment"), ""), p.get("points", 1),
                         p.get("weight", 1), p.get("good") or "",
                         "" if p.get("min") is None else p["min"], "" if p.get("max") is None else p["max"],
                         p.get("unit") or ""])
    return rows


HELP = [
    ["Area", "Environment, Product, Service, Management, or an area of your own. Leave it empty "
             "to keep the area of the row above."],
    ["Point", "The point to check, in plain words (needed)."],
    ["Answer type", "Pass, Needs attention or Fail (the default, and the only one for in-house "
                    "inspections). Surprise inspections can also use Yes, Partial or No; Rating "
                    "(1 to 5); or Number."],
    ["Critical", "Yes or No."],
    ["Photo required", "Required, Optional or Not needed."],
    ["Comment required", "Required, Optional or Not needed."],
    ["Points", "Surprise inspections: the points it is worth (1 if empty)."],
    ["Weight", "Surprise inspections: an optional weight (1 if empty)."],
    ["What good looks like", "Optional: a short note shown with the point."],
    ["Lowest / Highest / Unit", "For a Number: the range that passes, for example 0, 4 and °C."],
]


def _sample() -> list[list]:
    """Made-up example points, one of each kind of answer."""
    return [[DEFAULT_AREAS[0], "Restrooms are clean and stocked", "Pass, Needs attention or Fail", "No",
             "Optional", "Optional", 1, 1, "Soap, paper and a signed check sheet", "", "", ""],
            [DEFAULT_AREAS[0], "Floors and drains are clean", "Pass, Needs attention or Fail", "No",
             "Optional", "Optional", 1, 1, "", "", "", ""],
            [DEFAULT_AREAS[1], "Cold holding at 4 °C or below", "Number", "Yes", "Required", "Optional",
             2, 1, "", "", 4, "°C"],
            [DEFAULT_AREAS[1], "Everything in the cooler is labelled and dated", "Pass, Needs attention or Fail",
             "Yes", "Optional", "Optional", 2, 1, "", "", "", ""]]


def blank_xlsx() -> bytes:
    sample = _sample()
    return to_xlsx([("Inspection template", COLUMNS, sample, [16, 48, 26, 9, 14, 16, 8, 8, 34, 8, 8, 7]),
                    ("How to fill it in", ["Column", "What it holds"], HELP, [24, 90])])


def blank_csv() -> bytes:
    return to_csv(COLUMNS, _sample())


def template_xlsx(name: str, content: dict) -> bytes:
    return to_xlsx([(name[:31] or "Template", COLUMNS, template_rows(content),
                     [16, 48, 26, 9, 14, 16, 8, 8, 34, 8, 8, 7])])


def template_csv(content: dict) -> bytes:
    return to_csv(COLUMNS, template_rows(content))


def pdf_template(name: str, subtitle: str, content: dict, scored: bool) -> bytes:
    """A blank copy to share or print (SOP 7.4)."""
    pdf = _pdf(name, subtitle)
    for a in content.get("areas", []):
        pdf.set_font("helvetica", "B", 11)
        pdf.ln(1)
        pdf.cell(0, 7, pdf_text(a["name"] + (f'  (weight {a.get("weight", 1):g})' if scored else "")),
                 new_x="LMARGIN", new_y="NEXT")
        rows = []
        for p in a.get("points", []):
            ans = ANSWERS.get(p.get("answer"), "")
            if p.get("answer") == "number" and (p.get("min") is not None or p.get("max") is not None):
                ans += f' ({p.get("min") if p.get("min") is not None else "..."} to {p.get("max") if p.get("max") is not None else "..."} {p.get("unit") or ""})'
            needs = [w for w, k in (("photo", "photo"), ("comment", "comment")) if p.get(k) == "required"]
            rows.append([("CRITICAL - " if p.get("critical") else "") + p["text"]
                         + (f'\nGood: {p["good"]}' if p.get("good") else ""),
                         ans + (f'\n{p.get("points", 1)} pt' + (f' x {p.get("weight", 1):g}' if p.get("weight", 1) != 1 else "")
                                if scored else ""),
                         ", ".join(needs) or "-", "[ ] ok  [ ] attention  [ ] fail  [ ] n/a"])
        _table(pdf, ["Point", "Answer", "Required", ""], rows, [84, 42, 20, 44], 8.5)
    return bytes(pdf.output())


def pdf_inspection(title: str, subtitle: str, insp: dict, photos: dict[str, bytes]) -> bytes:
    """One inspection with every answer, comment, time stamp and photo (SOP 14.4)."""
    pdf = _pdf(title, subtitle)
    pdf.set_font("helvetica", size=9.5)
    for line in insp.get("head") or []:
        pdf.multi_cell(0, 5, pdf_text(line), new_x="LMARGIN", new_y="NEXT")
    if insp.get("summary"):
        pdf.ln(1)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(0, 6, "Summary", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", size=9)
        pdf.multi_cell(0, 4.8, pdf_text(insp["summary"]), new_x="LMARGIN", new_y="NEXT")
    for a in insp.get("areas") or []:
        pdf.ln(2)
        pdf.set_font("helvetica", "B", 11)
        pdf.cell(0, 7, pdf_text(a["name"] + (f'  -  {a["score"]:g}%' if a.get("score") is not None else "")),
                 new_x="LMARGIN", new_y="NEXT")
        for p in a["points"]:
            pdf.set_font("helvetica", "B" if p.get("critical") else "", 9)
            pdf.multi_cell(0, 5, pdf_text(("CRITICAL - " if p.get("critical") else "") + p["text"]),
                           new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("helvetica", size=8.5)
            pdf.set_text_color(*( (170, 30, 30) if p.get("level") == "fail" else (150, 110, 0)
                                   if p.get("level") == "attention" else (60, 60, 60)))
            pdf.multi_cell(0, 4.5, pdf_text(p["line"]), new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(60)
            if p.get("comment"):
                pdf.multi_cell(0, 4.5, pdf_text("Comment: " + p["comment"]), new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0)
            x, shown = pdf.l_margin, 0
            for pid in p.get("photos") or []:
                data = photos.get(pid)
                if not data:
                    continue
                if pdf.get_y() > pdf.h - 60:
                    pdf.add_page()
                try:
                    pdf.image(io.BytesIO(data), x=x, y=pdf.get_y() + 1, h=35)
                except Exception:  # noqa: BLE001
                    continue
                x += 50
                shown += 1
                if x > pdf.w - 60:
                    pdf.ln(38)
                    x = pdf.l_margin
            if shown and x != pdf.l_margin:
                pdf.ln(38)
            pdf.ln(1)
    for title2, lines in insp.get("tail") or []:
        if not lines:
            continue
        pdf.ln(2)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(0, 6, pdf_text(title2), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", size=9)
        for line in lines:
            pdf.multi_cell(0, 4.8, pdf_text(line), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def point_line(p: dict, value: str, at: str, by: str) -> str:
    lvl = level_of(p, value) if value else ""
    head = value_text(p, value) or "Not answered"
    if lvl and lvl != "na" and p.get("answer") != "pnf":
        head += f" ({LEVELS[lvl]})"
    return head + (f"  -  {by}" if by else "") + (f", {at}" if at else "")


__all__ = ["blank_csv", "blank_xlsx", "pdf_inspection", "pdf_template", "point_line", "read_import",
           "template_csv", "template_xlsx", "to_csv", "to_xlsx"]
