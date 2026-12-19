"""Checklist files (SOP 5.B and Export): read a checklist from Excel, CSV or PDF for the preview
screen, the blank import templates, and exports to Excel, CSV and PDF."""
import csv
import io
import re
import zipfile
from datetime import datetime

from .checklist import KINDS, TYPES, clean_task, new_id, range_text

# The import columns (SOP 5.B.2), then the optional ones for the other task types (SOP 16.2).
COLUMNS = ["Section", "Task", "Critical", "Photo required", "Comment required", "Instructions",
           "Answer type", "Choices", "Lowest", "Highest", "Unit", "Points"]
_HEAD = {
    "section": "section", "group": "section", "area": "section", "station": "section",
    "task": "text", "tasks": "text", "item": "text", "taskdescription": "text", "todo": "text",
    "critical": "critical", "criticalitem": "critical",
    "photorequired": "photo_required", "photo": "photo_required", "photoneeded": "photo_required",
    "commentrequired": "comment_required", "comment": "comment_required",
    "commentneeded": "comment_required",
    "instructions": "instructions", "instruction": "instructions", "notes": "instructions",
    "howto": "instructions",
    "answertype": "kind", "type": "kind", "tasktype": "kind",
    "choices": "choices", "options": "choices", "lowest": "min", "min": "min", "minimum": "min",
    "highest": "max", "max": "max", "maximum": "max", "unit": "unit", "units": "unit",
    "points": "points", "score": "points",
}
_KIND = {"": "tick", "tick": "tick", "check": "tick", "checkbox": "tick", "done": "tick",
         "number": "number", "numberentry": "number", "num": "number", "temperature": "number",
         "amount": "number", "yesorno": "yesno", "yesno": "yesno", "yn": "yesno",
         "choice": "choice", "choicefromalist": "choice", "list": "choice", "dropdown": "choice"}
MAX_IMPORT_BYTES = 4_000_000


class ImportProblem(ValueError):
    pass


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return str(v).strip()


def parse_rows(rows: list[list]) -> tuple[dict, list[str]]:
    """Rows of a spreadsheet: the first row with a Task column is the header."""
    header_at, cols = None, {}
    for i, row in enumerate(rows[:20]):
        names = {_HEAD.get(_norm(v)): j for j, v in enumerate(row) if _HEAD.get(_norm(v))}
        if "text" in names:
            header_at, cols = i, names
            break
    if header_at is None:
        raise ImportProblem("No Task column was found. The first row needs the column names: "
                            + ", ".join(COLUMNS[:6]) + ". Download the blank template to see them.")
    sections: list[dict] = []
    by_name: dict = {}
    warnings: list[str] = []
    current = ""
    ids: set = set()
    for n, row in enumerate(rows[header_at + 1:], header_at + 2):
        get = (lambda key: _cell(row[cols[key]]) if key in cols and cols[key] < len(row) else "")
        text = get("text")
        if get("section"):
            current = get("section")
        if not text:
            continue
        raw = {"text": text, "critical": get("critical"), "photo_required": get("photo_required"),
               "comment_required": get("comment_required"), "instructions": get("instructions"),
               "kind": _KIND.get(_norm(get("kind")), "tick"), "unit": get("unit"),
               "min": get("min"), "max": get("max"), "points": get("points") or 1}
        if get("kind") and _norm(get("kind")) not in _KIND:
            warnings.append(f'Row {n}: answer type "{get("kind")}" is not known; it is a tick.')
        choices = get("choices")
        raw["choices"] = [c for c in re.split(r"[;|]" if re.search(r"[;|]", choices) else ",",
                                              choices) if c.strip()]
        try:
            task = clean_task(raw, None, admin=False, ids=ids)
        except ValueError as e:
            warnings.append(f"Row {n}: {e}. It was made a tick.")
            task = clean_task({**raw, "kind": "tick", "min": "", "max": "", "points": 1}, None,
                              admin=False, ids=ids)
        name = (current or "Tasks")[:80]
        if name.lower() not in by_name:
            by_name[name.lower()] = {"id": new_id(), "name": name, "tasks": []}
            sections.append(by_name[name.lower()])
        by_name[name.lower()]["tasks"].append(task)
    if not sections:
        raise ImportProblem("No tasks were found under the Task column")
    return {"sections": sections}, warnings


def read_csv(data: bytes) -> list[list]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    first = text.split("\n", 1)[0]
    delim = max([",", ";", "\t"], key=first.count)
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def read_xlsx(data: bytes) -> list[list]:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise ImportProblem("That Excel file could not be opened. Save it again as .xlsx.")
    best = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True, max_row=2000)]
        if any(_HEAD.get(_norm(v)) == "text" for r in rows[:20] for v in r):
            return rows
        best = best or rows
    return best


_BULLET = re.compile(r"^\s*(?:[\u2022\u25a1\u2610\u2611\u2612\u25cf\u25cb\u25aa\u25e6\u2013\u2014*\-–>]+"
                     r"|\[\s*[xX✓]?\s*\]|\(\s*\)|\d{1,3}[.)]|[a-z][.)])\s+")
_CRIT = re.compile(r"(?:^critical\b[\s:-]*|\s*(?:\((?:critical|crit)\)|\[critical\]|critical:|!{1,3})\s*)",
                   re.I)
_TAIL = re.compile(r"\s*(?:\[\s*\]\s*(?:done|not done|yes|no|n/?a)\s*)+$", re.I)
_SKIP = re.compile(r"(printed \d{4}-\d\d-\d\d|^(task|tasks)\s+(answer|done)\b)", re.I)


def _section_name(body: str) -> str:
    """FRONT OF HOUSE: -> Front of House; Kitchen stays as it is written."""
    t = body.rstrip(":").strip()
    if t.isupper():
        small = {"and", "or", "of", "the", "to", "in", "for", "a", "an", "with", "on", "at"}
        t = " ".join(w.lower() if i and w.lower() in small else w.capitalize() for i, w in enumerate(t.split()))
    return t[:80]


def read_pdf(data: bytes, titles: tuple = ("checklist",)) -> tuple[dict, list[str], str]:
    """Each line of the PDF becomes a task; headings become sections. The manager checks the
    result on the preview screen (SOP 5.B.3)."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ImportProblem("This PDF has a password. Save a copy without one, or use the "
                                "Excel template.")
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:30])
    except ImportProblem:
        raise
    except Exception:  # noqa: BLE001
        raise ImportProblem("That PDF could not be read. Use the Excel or CSV template instead.")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [_TAIL.sub("", ln) for ln in lines
             if ln and not re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", ln, re.I)
             and not _SKIP.search(ln)]
    lines = [ln for ln in lines if ln]
    if not lines:
        raise ImportProblem("No text was found in the PDF (a scan or a photo cannot be read). "
                            "Type the tasks in, or use the Excel template.")
    name = ""
    sections: list[dict] = []
    ids: set = set()
    current = None
    for i, ln in enumerate(lines):
        bullet = bool(_BULLET.match(ln))
        body = _BULLET.sub("", ln, count=1).strip()
        if not body:
            continue
        letters = re.sub(r"[^A-Za-z]", "", body)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        heading = not bullet and len(body) <= 60 and not _CRIT.match(body) and (
            body.endswith(":") or (letters and letters.isupper() and len(letters) >= 3)
            or (len(body.split()) <= 4 and not body[-1:] in ".!?" and bool(_BULLET.match(nxt))))
        if i == 0 and not bullet and any(w in body.lower() for w in titles):
            name = body.rstrip(":")[:160]
            continue
        if heading:
            current = {"id": new_id(), "name": _section_name(body), "tasks": []}
            sections.append(current)
            continue
        if not bullet and current and current["tasks"] and body[:1].islower():
            last = current["tasks"][-1]  # a long task that ran onto the next line
            last["text"] = (last["text"] + " " + body)[:300]
            continue
        critical = bool(_CRIT.search(body))
        body = _CRIT.sub(" ", body).strip()
        if current is None:
            current = {"id": new_id(), "name": "Tasks", "tasks": []}
            sections.append(current)
        task = clean_task({"text": body, "critical": critical}, None, admin=False, ids=ids)
        if task:
            current["tasks"].append(task)
    sections = [s for s in sections if s["tasks"]]
    if not sections:
        raise ImportProblem("No tasks were found in the PDF. Use the Excel or CSV template.")
    return ({"sections": sections}, ["Read from a PDF: a PDF can read differently from the "
                                     "original. Check every task and section before saving."], name)


def read_import(filename: str, data: bytes) -> dict:
    if not data:
        raise ImportProblem("The file is empty")
    if len(data) > MAX_IMPORT_BYTES:
        raise ImportProblem("The file is larger than 4 MB")
    name = re.sub(r"\.(csv|xlsx|xls|pdf|txt)$", "", (filename or "").rsplit("/", 1)[-1], flags=re.I)
    name = re.sub(r"[_]+", " ", name).strip()[:160]
    if data[:4] == b"%PDF":
        content, warnings, title = read_pdf(data)
        return {"source": "pdf", "name": title or name, **content, "warnings": warnings}
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ImportProblem("This is an old Excel file (.xls). Open it in Excel and save it as "
                            ".xlsx, or as CSV.")
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                is_xlsx = "xl/workbook.xml" in z.namelist()
        except zipfile.BadZipFile:
            is_xlsx = False
        if not is_xlsx:
            raise ImportProblem("Use an Excel (.xlsx), CSV or PDF file")
        content, warnings = parse_rows(read_xlsx(data))
        return {"source": "excel", "name": name, **content, "warnings": warnings}
    if b"\x00" in data[:2000]:
        raise ImportProblem("Use an Excel (.xlsx), CSV or PDF file")
    content, warnings = parse_rows(read_csv(data))
    return {"source": "csv", "name": name, **content, "warnings": warnings}


# ----------------------------------------------------------------------------- templates and export

def _yes(v) -> str:
    return "Yes" if v else "No"


def checklist_rows(content: dict) -> list[list]:
    rows = []
    for s in content.get("sections", []):
        for t in s.get("tasks", []):
            rows.append([s["name"], t["text"], _yes(t.get("critical")), _yes(t.get("photo_required")),
                         _yes(t.get("comment_required")), t.get("instructions") or "",
                         KINDS.get(t.get("kind"), "Tick"), "; ".join(t.get("choices") or []),
                         "" if t.get("min") is None else t["min"],
                         "" if t.get("max") is None else t["max"], t.get("unit") or "",
                         t.get("points", 1)])
    return rows


def to_csv(header: list, rows: list[list]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    w.writerows([["" if v is None else v for v in r] for r in rows])
    return out.getvalue().encode("utf-8-sig")  # Excel opens it with the accents right


def to_xlsx(sheets: list[tuple]) -> bytes:
    """sheets: (title, header, rows[, widths])."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    for sheet in sheets:
        title, header, rows = sheet[:3]
        ws = wb.create_sheet(re.sub(r"[\[\]:*?/\\]", " ", title)[:31] or "Sheet")
        if header:
            ws.append(header)
            for c in ws[1]:
                c.font = Font(bold=True)
                c.fill = PatternFill("solid", fgColor="F3E6C8")
            ws.freeze_panes = "A2"
        for r in rows:
            ws.append(["" if v is None else v for v in r])
        widths = sheet[3] if len(sheet) > 3 else None
        for i, col in enumerate(ws.iter_cols(min_row=1, max_row=min(ws.max_row, 200)), 1):
            longest = max((len(str(c.value or "")) for c in col), default=8)
            w = widths[i - 1] if widths and i <= len(widths) else min(60, max(10, longest + 2))
            ws.column_dimensions[col[0].column_letter].width = w
            for c in col[1:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# Made-up example rows (Section, Task, Critical, Photo required, Comment required, Instructions,
# Answer type, Choices, Lowest, Highest, Unit, Points): an opening and a closing checklist.
EXAMPLES = {
    "opening": ("Opening checklist", [
        ["Front of house", "Unlock the doors and turn off the alarm", "", "", "", "", "", "", "", "", "", ""],
        ["", "Turn on the lights, music and menu screens", "", "", "", "", "", "", "", "", "", ""],
        ["", "Check the washrooms are clean and stocked", "", "Yes", "", "Soap, paper towel, toilet paper",
         "", "", "", "", "", ""],
        ["Kitchen", "Walk-in cooler temperature", "Yes", "", "", "Read the thermometer inside the door",
         "Number", "", "0", "4", "°C", ""],
        ["", "Fryer oil looks clean", "", "", "", "", "Choice", "Good; Change today; Changed", "", "", "", ""],
        ["", "Sanitizer buckets made up and tested", "Yes", "", "", "200 ppm quat", "Yes or No", "", "", "", "",
         ""],
        ["", "Turn on the grill and fryers", "", "", "", "", "", "", "", "", "", ""],
    ]),
    "closing": ("Closing checklist", [
        ["Kitchen", "Turn off and clean the grill and fryers", "", "Yes", "", "", "", "", "", "", "", ""],
        ["", "Label, date and cover everything in the cooler", "Yes", "", "", "", "", "", "", "", "", ""],
        ["", "Sweep and mop the kitchen floor", "", "", "", "", "", "", "", "", "", ""],
        ["Front of house", "Wipe tables, chairs and the counter", "", "", "", "", "", "", "", "", "", ""],
        ["", "Take out the garbage and recycling", "", "", "", "", "", "", "", "", "", ""],
        ["", "Count the till and do the Cash Out", "Yes", "", "Yes", "", "", "", "", "", "", ""],
        ["", "Lock the doors and set the alarm", "Yes", "", "", "", "", "", "", "", "", ""],
    ]),
}


def example_rows(kind: str = "opening") -> tuple[str, list[list]]:
    return EXAMPLES.get(kind, EXAMPLES["opening"])


def example_pdf(kind: str = "opening") -> bytes:
    """A printed checklist like one a kitchen already has: the name, the sections in capitals and
    one task per line (the PDF upload reads exactly this)."""
    from fpdf import FPDF
    name, rows = example_rows(kind)
    pdf = FPDF()
    pdf.set_margins(18, 16, 18)
    pdf.add_page()
    pdf.set_font("helvetica", "B", 16)
    pdf.cell(0, 10, pdf_text(name), new_x="LMARGIN", new_y="NEXT")
    section = ""
    for r in rows:
        if r[0] and r[0] != section:
            section = r[0]
            pdf.ln(3)
            pdf.set_font("helvetica", "B", 12)
            pdf.cell(0, 8, pdf_text(section.upper() + ":"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 11)
        pdf.cell(0, 7, pdf_text("- " + r[1] + (" (critical)" if r[2] == "Yes" else "")), new_x="LMARGIN",
                 new_y="NEXT")
    return bytes(pdf.output())


def template_xlsx(kind: str = "opening") -> bytes:
    help_rows = [
        ["Section", "The group the task belongs to, for example Front, Kitchen or Back. Leave it "
                    "empty to keep the section of the row above."],
        ["Task", "The task as staff will see it (needed)."],
        ["Critical", "Yes or No. Critical tasks show with a red flag at the top of their section."],
        ["Photo required", "Yes or No: a photo is needed before the task can be marked done."],
        ["Comment required", "Yes or No: a comment is needed before the task can be marked done."],
        ["Instructions", "Optional notes shown under the task."],
        ["Answer type", "Optional: Tick (the default), Number, Yes or No, or Choice."],
        ["Choices", "For Choice: the answers, separated by ; (for example Full; Half; Empty)."],
        ["Lowest / Highest / Unit", "For Number: the expected range, for example 0 and 4 and °C."],
        ["Points", "For inspections: the points the task is worth (1 if empty)."],
    ]
    return to_xlsx([("Checklist", COLUMNS, example_rows(kind)[1], [18, 45, 10, 15, 18, 35, 14, 24, 9, 9, 8, 8]),
                    ("How to fill it in", ["Column", "What it holds"], help_rows, [24, 90])])


def template_csv(kind: str = "opening") -> bytes:
    return to_csv(COLUMNS, example_rows(kind)[1])


# ----------------------------------------------------------------------------- PDF

_PDF_SWAP = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-",
             "\u2014": "-", "\u2026": "...", "\u2022": "-", "\u2713": "x", "\u2717": "x",
             "\u00a0": " ", "\u2192": "->", "\u2264": "<=", "\u2265": ">="}


def pdf_text(v) -> str:
    """The built-in PDF font has Latin letters (é, ç, ü...). Other signs become ?."""
    s = "".join(_PDF_SWAP.get(ch, ch) for ch in str("" if v is None else v))
    return s.encode("latin-1", "replace").decode("latin-1")


def _pdf(title: str, subtitle: str, landscape: bool = False):
    from fpdf import FPDF

    class Doc(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font("helvetica", size=7)
            self.set_text_color(110)
            self.cell(0, 6, pdf_text(f"{title} - printed {datetime.now():%Y-%m-%d %H:%M} UTC - "
                                     f"page {self.page_no()}/{{nb}}"), align="C")

    pdf = Doc(orientation="L" if landscape else "P", unit="mm", format="Letter")
    pdf.set_margins(12, 12, 12)
    pdf.set_auto_page_break(True, 16)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.set_font("helvetica", "B", 15)
    pdf.multi_cell(0, 8, pdf_text(title), new_x="LMARGIN", new_y="NEXT")
    if subtitle:
        pdf.set_font("helvetica", size=9)
        pdf.set_text_color(90)
        pdf.multi_cell(0, 5, pdf_text(subtitle), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)
    pdf.ln(2)
    return pdf


def _table(pdf, header: list, rows: list[list], widths: list, size: float = 8) -> None:
    pdf.set_font("helvetica", size=size)
    with pdf.table(col_widths=widths, line_height=size * 0.55, text_align="LEFT",
                   first_row_as_headings=True) as table:
        r = table.row()
        for h in header:
            r.cell(pdf_text(h))
        for row in rows:
            r = table.row()
            for v in row:
                r.cell(pdf_text(v))


def pdf_table(title: str, subtitle: str, header: list, rows: list[list], widths: list,
              landscape: bool = True) -> bytes:
    pdf = _pdf(title, subtitle, landscape)
    if rows:
        _table(pdf, header, rows, widths)
    else:
        pdf.set_font("helvetica", size=10)
        pdf.cell(0, 8, "Nothing to show for these filters.")
    return bytes(pdf.output())


def pdf_checklist(name: str, subtitle: str, content: dict) -> bytes:
    pdf = _pdf(name, subtitle)
    for s in content.get("sections", []):
        pdf.set_font("helvetica", "B", 11)
        pdf.ln(1)
        pdf.cell(0, 7, pdf_text(s["name"]), new_x="LMARGIN", new_y="NEXT")
        rows = []
        for t in s.get("tasks", []):
            needs = [w for w, on in (("photo", t.get("photo_required")),
                                     ("comment", t.get("comment_required"))) if on]
            answer = KINDS.get(t.get("kind"), "Tick")
            if t.get("kind") == "choice":
                answer += ": " + " / ".join(t.get("choices") or [])
            if t.get("kind") == "number" and (t.get("min") is not None or t.get("max") is not None):
                answer += f" ({range_text(t)})"
            rows.append([("CRITICAL " if t.get("critical") else "") + t["text"]
                         + (f"\n{t['instructions']}" if t.get("instructions") else ""),
                         answer, ", ".join(needs) or "-", "[  ] Done  [  ] Not done"])
        _table(pdf, ["Task", "Answer", "Required", ""], rows, [80, 40, 22, 40], 8.5)
    return bytes(pdf.output())


def pdf_run(title: str, subtitle: str, sections: list[dict], signoff: str,
            photos: dict[str, bytes], signature: bytes | None) -> bytes:
    """One completed checklist: every task with its answer, comment, time stamp and photos."""
    import io as _io
    pdf = _pdf(title, subtitle)
    for s in sections:
        pdf.set_font("helvetica", "B", 11)
        pdf.ln(1)
        pdf.cell(0, 7, pdf_text(s["name"]), new_x="LMARGIN", new_y="NEXT")
        for t in s["tasks"]:
            pdf.set_font("helvetica", "B" if t["critical"] else "", 9)
            pdf.multi_cell(0, 5, pdf_text(("CRITICAL - " if t["critical"] else "") + t["text"]),
                           new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("helvetica", size=8.5)
            pdf.set_text_color(60)
            pdf.multi_cell(0, 4.5, pdf_text(t["line"]), new_x="LMARGIN", new_y="NEXT")
            if t.get("comment"):
                pdf.multi_cell(0, 4.5, pdf_text("Comment: " + t["comment"]),
                               new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0)
            x = pdf.l_margin
            shown = 0
            for pid in t.get("photos") or []:
                data = photos.get(pid)
                if not data:
                    continue
                if pdf.get_y() > pdf.h - 60:
                    pdf.add_page()
                try:
                    pdf.image(_io.BytesIO(data), x=x, y=pdf.get_y() + 1, h=35)
                except Exception:  # noqa: BLE001
                    continue
                x += 50
                shown += 1
                if x > pdf.w - 60:
                    pdf.ln(38)
                    x = pdf.l_margin
            if shown and x != pdf.l_margin:
                pdf.ln(38)
            pdf.ln(1.5)
    pdf.ln(2)
    pdf.set_font("helvetica", "B", 10)
    pdf.multi_cell(0, 6, pdf_text(signoff), new_x="LMARGIN", new_y="NEXT")
    if signature:
        try:
            pdf.image(_io.BytesIO(signature), h=18)
        except Exception:  # noqa: BLE001
            pass
    return bytes(pdf.output())


def type_name(kind: str) -> str:
    return TYPES.get(kind, kind)
