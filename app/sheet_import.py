"""Reading a list from a CSV, Excel (.xlsx) or PDF file, for the Prep Count Sheet (prep items)
and the Digital Order Sheet (products, invoice lines). Each module says which columns it knows
and their usual spellings; the person checks the result on a preview screen before it is saved.

A PDF has no real columns: its lines are split where there are wide gaps, tabs or bars. When a
line cannot be split, the module's own fallback reads it (for example a name followed by
numbers). A scan or a photo has no text and cannot be read."""
import io
import re
import zipfile

from .checklist_files import read_csv

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 2000


class ImportProblem(ValueError):
    """Shown to the person as it is."""


def norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def _xlsx_rows(data: bytes, known: set) -> list[list]:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise ImportProblem("That Excel file could not be opened. Save it again as .xlsx.")
    best: list = []
    for ws in wb.worksheets:
        rows = [[cell(v) for v in r] for r in ws.iter_rows(values_only=True, max_row=MAX_ROWS)]
        if any(sum(norm(v) in known for v in r) >= 2 for r in rows[:25]):
            return rows
        best = best or rows
    return best


def _pdf_lines(data: bytes) -> list[str]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ImportProblem("This PDF has a password. Save a copy without one, or use Excel or CSV.")
        out = []
        for p in reader.pages[:40]:
            try:
                t = p.extract_text(extraction_mode="layout") or ""
            except TypeError:  # an older pypdf
                t = p.extract_text() or ""
            out.extend(t.splitlines())
    except ImportProblem:
        raise
    except Exception:  # noqa: BLE001
        raise ImportProblem("That PDF could not be read. Use the Excel or CSV template instead.")
    lines = [ln.rstrip() for ln in out if ln.strip()
             and not re.fullmatch(r"\s*(page\s*)?\d+(\s*(of|/)\s*\d+)?\s*", ln, re.I)]
    if not lines:
        raise ImportProblem("No text was found in the PDF (a scan or a photo cannot be read). "
                            "Use the Excel or CSV template, or type the lines in.")
    return lines


def split_line(ln: str) -> list[str]:
    parts = re.split(r"\t|\s*\|\s*|\s{2,}", ln.strip())
    return [p.strip() for p in parts if p.strip()]


def read_rows(filename: str, data: bytes, known: set) -> tuple[list[list[str]], str]:
    """The rows of the file, and where they came from: csv, excel or pdf."""
    if not data:
        raise ImportProblem("The file is empty")
    if len(data) > MAX_BYTES:
        raise ImportProblem("The file is larger than 4 MB")
    if data[:4] == b"%PDF":
        return [split_line(ln) for ln in _pdf_lines(data)][:MAX_ROWS], "pdf"
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ImportProblem("This is an old Excel file (.xls). Open it in Excel and save it as .xlsx, "
                            "or as CSV.")
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                ok = "xl/workbook.xml" in z.namelist()
        except zipfile.BadZipFile:
            ok = False
        if not ok:
            raise ImportProblem("Use an Excel (.xlsx), CSV or PDF file")
        return _xlsx_rows(data, known)[:MAX_ROWS], "excel"
    if b"\x00" in data[:2000] or data[:3] in (b"\xff\xd8\xff", b"\x89PN") or data[:4] == b"GIF8":
        raise ImportProblem("Use an Excel (.xlsx), CSV or PDF file. A photo cannot be read: type "
                            "the lines in.")
    return [[cell(v) for v in r] for r in read_csv(data)][:MAX_ROWS], "csv"


def find_header(rows: list[list[str]], columns: dict[str, tuple]) -> tuple[int, dict[int, str]]:
    """columns: field -> its spellings. Returns the header row and column number -> field, or
    (-1, {}) when no row names at least two of the columns."""
    spell = {norm(s): f for f, names in columns.items() for s in names}
    for i, r in enumerate(rows[:30]):
        found: dict[int, str] = {}
        for j, v in enumerate(r):
            f = spell.get(norm(v))
            if f and f not in found.values():
                found[j] = f
        if len(found) >= 2:
            return i, found
    return -1, {}


def by_header(rows: list[list[str]], start: int, cols: dict[int, str]) -> list[dict]:
    """The rows after the header as field -> text. Empty rows are skipped."""
    out = []
    for r in rows[start + 1:]:
        d = {f: (r[j] if j < len(r) else "") for j, f in cols.items()}
        if any(v for v in d.values()):
            out.append(d)
    return out


NUM = re.compile(r"^-?\$?\d[\d,]*(\.\d+)?$")


def number(v, what: str = "number", allow_blank: bool = True):
    """A number of zero or more from the file (commas and $ are fine), or None when blank."""
    s = str(v or "").strip().replace("$", "").replace(",", "")
    if s == "":
        if allow_blank:
            return None
        raise ImportProblem(f"The {what} is missing")
    try:
        x = float(s)
    except ValueError:
        raise ImportProblem(f"The {what} should be a number, not {str(v)[:30]!r}")
    if x < 0:
        raise ImportProblem(f"The {what} cannot be below zero")
    return x


def yes(v) -> bool:
    return norm(v) in ("y", "yes", "true", "1", "x", "urgent", "split", "ok")


def is_heading(cells: list[str]) -> str:
    """A PDF or sheet line that is only a category name, like FREEZER or Dry goods:"""
    if len(cells) != 1:
        return ""
    t = cells[0].strip()
    letters = re.sub(r"[^A-Za-z]", "", t)
    if t.endswith(":") or (letters and letters.isupper() and 3 <= len(t) <= 40 and not re.search(r"\d", t)):
        return t.rstrip(":").strip().title()[:80]
    return ""
