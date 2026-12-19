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


SEP = re.compile(r"\t|\s*\|\s*|\s{2,}")


def pieces(ln: str) -> list[tuple[int, int, str]]:
    """The cells of a PDF line with where each starts and ends on the line (cells are split at wide
    gaps, tabs and bars)."""
    out, pos = [], 0
    for m in list(SEP.finditer(ln)) + [None]:
        seg = ln[pos:m.start() if m else len(ln)]
        if seg.strip():
            a = pos + len(seg) - len(seg.lstrip())
            out.append((a, a + len(seg.strip()), seg.strip()))
        if m:
            pos = m.end()
    return out


def split_line(ln: str) -> list[str]:
    return [t for _, _, t in pieces(ln)]


def align(ln: str, heads: list[tuple[int, int, str]]) -> list[str]:
    """A PDF line's cells put under the column titles they sit beneath. A PDF has no real columns:
    an empty cell leaves only a wider gap, so cells cannot simply be counted from the left. Each
    cell goes to the column whose title it lines up with (left, right or centre), keeping the
    left-to-right order. A run of numbers with single spaces (the day pars) is split into numbers."""
    cells = []
    for a, b, t in pieces(ln):
        words = list(re.finditer(r"\S+", t))
        if len(words) > 1 and all(NUM.match(w.group()) for w in words):
            cells += [(a + w.start(), a + w.end(), w.group()) for w in words]
        else:
            cells.append((a, b, t))
    return align_cells(cells, heads)


def align_cells(cells: list[tuple[float, float, str]], heads: list[tuple[float, float, str]]) -> list[str]:
    """Cells (start, end, text), left to right, given to the column titles they line up with."""
    n, k = len(heads), len(cells)
    out = [""] * n
    if not k:
        return out

    def cost(c, h):
        (a, b, _), (ha, hb, _) = c, h
        return min(abs(a - ha), abs(b - hb), abs((a + b) / 2 - (ha + hb) / 2))
    if k > n:   # more cells than titles: each to its nearest title, joined
        for c in cells:
            j = min(range(n), key=lambda j: cost(c, heads[j]))
            out[j] = f"{out[j]} {c[2]}".strip()
        return out
    # the cheapest way to give the cells to columns in order, one cell to a column
    inf = float("inf")
    best = [[inf] * n for _ in range(k)]
    back = [[-1] * n for _ in range(k)]
    for j in range(n):
        best[0][j] = cost(cells[0], heads[j])
    for i in range(1, k):
        low, arg = inf, -1
        for j in range(n):
            if j - 1 >= 0 and best[i - 1][j - 1] < low:
                low, arg = best[i - 1][j - 1], j - 1
            if arg >= 0:
                best[i][j] = low + cost(cells[i], heads[j])
                back[i][j] = arg
    j = min(range(n), key=lambda j: best[k - 1][j])
    for i in range(k - 1, -1, -1):
        out[j] = cells[i][2]
        j = back[i][j]
    return out


def read_rows(filename: str, data: bytes, known: set, grid: bool = True) -> tuple[list[list[str]], str]:
    """The rows of the file, and where they came from: csv, excel or pdf."""
    rows, source, _ = read_table(filename, data, known, grid)
    return rows, source


def read_table(filename: str, data: bytes, known: set, grid: bool = True) -> tuple[list[list[str]], str, list[str] | None]:
    """read_rows, plus a PDF's lines as they are on the page (to line cells up with the titles)."""
    if not data:
        raise ImportProblem("The file is empty")
    if len(data) > MAX_BYTES:
        raise ImportProblem("The file is larger than 4 MB")
    if data[:4] == b"%PDF":
        lines = _pdf_lines(data)[:MAX_ROWS]
        table = pdf_grid(data, known) if grid else None
        return (table if table else [split_line(ln) for ln in lines]), "pdf", lines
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
        return _xlsx_rows(data, known)[:MAX_ROWS], "excel", None
    if b"\x00" in data[:2000] or data[:3] in (b"\xff\xd8\xff", b"\x89PN") or data[:4] == b"GIF8":
        raise ImportProblem("Use an Excel (.xlsx), CSV or PDF file. A photo cannot be read: type "
                            "the lines in.")
    return [[cell(v) for v in r] for r in read_csv(data)][:MAX_ROWS], "csv", None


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


DECOR = " -\u2013\u2014=*#\u2022_~>.:"
SMALL = {"and", "or", "of", "the", "to", "in", "for", "a", "an", "with", "on", "at"}


def nice_case(t: str) -> str:
    """FREEZER PULL -> Freezer Pull; BBQ stays BBQ; Dry goods stays as it is written."""
    if not t.isupper():
        return t
    out = []
    for i, w in enumerate(t.split()):
        lw = w.lower()
        out.append(lw if i and lw in SMALL else w if not re.search(r"[AEIOUY]", w) else w.capitalize())
    return " ".join(out)


def heading_text(cells: list[str]) -> str:
    """The category name a line could be (one short cell with no numbers), without numbering like
    "1." and decoration like "--", or "" when it cannot be one."""
    cells = [c for c in cells if str(c).strip()]
    if len(cells) != 1:
        return ""
    raw = str(cells[0]).strip()
    t = re.sub(r"^\(?(\d{1,2}|[A-Za-z]|[IVX]{1,4})[.)]\s+", "", raw).strip(DECOR).strip()
    if not t or len(t) > 40 or len(t.split()) > 5 or re.search(r"\d", t) or not re.search(r"[A-Za-z]", t):
        return ""
    return nice_case(re.sub(r"\s+", " ", t))[:80]


def is_heading(cells: list[str]) -> str:
    """A PDF or sheet line that is surely only a category name: FREEZER, Dry goods:, -- Sauces --,
    or 2. Proteins. (A plain "Sauces" line is a category only when items follow it: the module
    checks that.)"""
    t = heading_text(cells)
    if not t:
        return ""
    raw = str([c for c in cells if str(c).strip()][0]).strip()
    letters = re.sub(r"[^A-Za-z]", "", raw)
    marked = raw.endswith(":") or raw[0] in DECOR or raw[-1] in DECOR or bool(re.match(r"\(?(\d{1,2}|[A-Za-z]|[IVX]{1,4})[.)]\s", raw))
    if marked or (letters.isupper() and len(t) >= 3):
        return t
    return ""


# ----------------------------------------------------------------------------- PDF tables by position
# A PDF has no cells, only words placed on the page. To read a printed sheet (a prep sheet with
# Produce | Unit | Sauces | Unit | Freezer pull side by side, bold group names part way down, names
# that wrap onto a second line), each word is read with where it is and whether it is bold.

class Piece:
    __slots__ = ("x0", "x1", "y", "size", "bold", "text", "cont")

    def __init__(self, x0, x1, y, size, bold, text, cont=False):
        self.x0, self.x1, self.y, self.size, self.bold, self.text, self.cont = x0, x1, y, size, bold, text, cont

    @property
    def mid(self):
        return (self.x0 + self.x1) / 2


def _is_bold(fontname: str) -> bool:
    f = (fontname or "").lower()
    return any(w in f for w in ("bold", "black", "heavy", "semibold", ",b")) or f.endswith("-b")


def _page_pieces(chars) -> list[Piece]:
    """The words and phrases of a page in the order they were written, split at wide gaps and at
    two spaces. A phrase that ends in a space and goes on just below (a wrapped cell) is joined."""
    out, cur = [], []

    def close():
        while cur and not cur[-1].get_text().strip():
            cur.pop()
        if cur:
            txt = "".join(c.get_text() for c in cur)
            out.append(Piece(cur[0].x0, cur[-1].x1, cur[0].y0, max(c.size for c in cur),
                             all(_is_bold(c.fontname) for c in cur if c.get_text().strip()), txt.strip()))
        cur.clear()
    for c in chars:
        t = c.get_text()
        if cur:
            p = cur[-1]
            same = abs(c.y0 - p.y0) <= 0.3 * max(c.size, 1) and c.x0 >= p.x0 - 0.5 and c.x0 - p.x1 <= 0.6 * max(c.size, 1)
            if not same or (not t.strip() and not p.get_text().strip()):
                ended_space = not p.get_text().strip()
                close()
                if out and ended_space and same is False:
                    out[-1].cont = True
                if not t.strip():
                    continue
        if t.strip() or cur:
            cur.append(c)
    close()
    # a wrapped cell: "Caramelized " then "onions" centred just below it
    merged: list[Piece] = []
    for p in out:
        q = merged[-1] if merged else None
        if (q and q.cont and q.bold == p.bold and 0.6 * q.size <= q.y - p.y <= 1.8 * q.size
                and (abs(q.mid - p.mid) <= 1.5 * q.size or abs(q.x0 - p.x0) <= q.size)):
            q.text, q.x0, q.x1, q.cont = f"{q.text} {p.text}", min(q.x0, p.x0), max(q.x1, p.x1), False
            continue
        merged.append(p)
    return merged


def _lines(pieces: list[Piece]) -> list[list[Piece]]:
    """Pieces at the same height, top to bottom, each line left to right."""
    lines: list[list[Piece]] = []
    for p in sorted(pieces, key=lambda p: -p.y):
        if lines and lines[-1][0].y - p.y <= 0.45 * max(p.size, lines[-1][0].size):
            lines[-1].append(p)
        else:
            lines.append([p])
    return [sorted(ln, key=lambda p: p.x0) for ln in lines]


def _split_numbers(p: Piece) -> list[Piece]:
    """2 2 3 3 (the day pars, one space apart) as one piece each."""
    words = p.text.split()
    if len(words) < 2 or not all(NUM.match(w) for w in words):
        return [p]
    step, out, pos = (p.x1 - p.x0) / max(len(p.text), 1), [], 0
    for w in words:
        i = p.text.index(w, pos)
        out.append(Piece(p.x0 + i * step, p.x0 + (i + len(w)) * step, p.y, p.size, p.bold, w))
        pos = i + len(w)
    return out


def pdf_pages(data: bytes) -> list[list[list[Piece]]]:
    """Each page of a PDF as lines of positioned pieces."""
    try:
        from pdfminer.high_level import extract_pages
        from pdfminer.layout import LTChar
    except ImportError:  # pragma: no cover
        return []

    def walk(o):
        if isinstance(o, LTChar):
            yield o
        elif hasattr(o, "__iter__"):
            for c in o:
                yield from walk(c)
    pages = []
    try:
        for n, page in enumerate(extract_pages(io.BytesIO(data), laparams=None)):
            if n >= 60:
                break
            pages.append(_lines([s for p in _page_pieces(walk(page)) for s in _split_numbers(p)]))
    except Exception:  # noqa: BLE001 - a PDF this reader cannot follow: the plain text is read instead
        return []
    return pages


def _header(line: list[Piece], field_of) -> list[tuple[Piece, str | None]] | None:
    """The column titles, if this line is the title row: each piece with its field (None when it is
    not a known title)."""
    if len(line) < 2:
        return None
    marks = [(p, field_of(p.text)) for p in line]
    known = sum(1 for _, f in marks if f)
    plain = all(not re.search(r"\d", p.text) and len(p.text.split()) <= 4 for p in line)
    if known >= 2 or (known == 1 and plain and any(f and f != "name" for _, f in marks)):
        return marks
    return None


def pdf_records(data: bytes, field_of) -> list[dict]:
    """The rows of a printed sheet, block by block: a page can hold several lists side by side, each
    starting with its own title row (Produce | Unit, then Sauces | Unit ...). field_of(title) names
    the field of a known column title. Each record: {"fields": {field: text}, "bold": bool,
    "block": the block's title when that title is a group name, else ""}. [] when no title row was
    found (the caller then reads plain lines)."""
    recs, layout = [], None
    for lines in pdf_pages(data):
        start = -1
        for i, ln in enumerate(lines[:40]):
            marks = _header(ln, field_of)
            if marks:
                start, new = i, marks
                break
        if start >= 0:
            if any(f == "name" for _, f in new):
                blocks = [("", [(p, f) for p, f in new])]
            else:   # each unknown title is a list of its own, named by it: Produce | Unit | Sauces | Unit
                blocks = []
                for p, f in new:
                    if f is None or not blocks:
                        blocks.append((p.text if f is None else "", [(p, "name" if f is None else f)]))
                    else:
                        blocks[-1][1].append((p, f))
            edges = [(blocks[i][1][-1][0].x1 + blocks[i + 1][1][0][0].x0) / 2 for i in range(len(blocks) - 1)]
            layout = (blocks, edges, {norm(p.text) for p, _ in new})
            body = lines[start + 1:]
        elif layout:
            body = lines
        else:
            continue
        blocks, edges, titles = layout
        per = [[] for _ in blocks]
        for ln in body:
            if sum(1 for p in ln if norm(p.text) in titles) >= 2:
                continue        # the title row again (next page)
            parts = [[] for _ in blocks]
            for p in ln:
                parts[sum(1 for e in edges if p.mid > e)].append(p)
            for b, cells in enumerate(parts):
                if not cells:
                    continue
                heads = blocks[b][1]
                fields: dict[str, str] = {}
                if len(heads) == 1:     # a list with only a name column: what follows the name is its unit
                    fields["name"] = cells[0].text
                    if len(cells) > 1:
                        fields["unit"] = " ".join(c.text for c in cells[1:])
                else:
                    got = align_cells([(c.x0, c.x1, c.text) for c in cells], [(p.x0, p.x1, p.text) for p, _ in heads])
                    for (p, f), v in zip(heads, got):
                        if f and v:
                            fields[f] = f"{fields[f]} {v}" if f in fields else v
                per[b].append({"fields": fields, "bold": all(c.bold for c in cells),
                               "block": blocks[b][0]})
        for b in per:
            recs += b
    return recs[:MAX_ROWS]


def pdf_grid(data: bytes, known: set) -> list[list[str]] | None:
    """A PDF table as rows of cells, each value in the column whose title it sits under (an empty
    cell no longer moves the values after it one column to the left). None when no title row with
    two known column titles is found: the caller reads plain lines then."""
    rows, heads, titles = [], None, set()
    found = False
    for lines in pdf_pages(data):
        start = -1
        for i, ln in enumerate(lines[:40]):
            if sum(1 for p in ln if norm(p.text) in known) >= 2:
                start = i
                break
        if start >= 0:
            if not found:
                rows += [[p.text for p in ln] for ln in lines[:start]]
            heads = [(p.x0, p.x1, p.text) for p in lines[start]]
            titles = {norm(t) for _, _, t in heads}
            if not found:
                rows.append([t for _, _, t in heads])
            found = True
            body = lines[start + 1:]
        elif heads:
            body = lines
        else:
            continue
        for ln in body:
            if sum(1 for p in ln if norm(p.text) in titles) >= 2:
                continue        # the titles again on the next page
            if len(ln) == 1 and not NUM.match(ln[0].text):
                rows.append([ln[0].text])          # a heading or a note on a line of its own
                continue
            rows.append(align_cells([(p.x0, p.x1, p.text) for p in ln], heads))
    return rows[:MAX_ROWS] if found else None
