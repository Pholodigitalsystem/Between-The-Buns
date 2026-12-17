"""Reads an insurance policy PDF and suggests its figures (SOP section 9.3).

It looks for the usual coverages, the limit and deductible next to each, and the policy number,
period, insurer and premium. Everything it finds is only a suggestion: the owner confirms each
figure against the policy. Photos and scanned PDFs (no text in them) cannot be read here.
"""
import io
import re
from datetime import date

MONEY = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?(?:\s?(?:million|m)\b)?|\b\d{1,3}(?:,\d{3})+(?:\.\d{2})?\b",
                   re.I)

# The coverage names in the order they are tried: specific ones first, "Property" last.
COVERAGES = [
    ("Equipment breakdown", r"equipment\s+breakdown|boiler\s+(?:and|&)\s+machinery|"
                            r"mechanical\s+(?:and\s+electrical\s+)?breakdown"),
    ("Sewer backup", r"sewer\s+back[\s-]?up|sewer\s+backup"),
    ("Water leakage / water damage", r"water\s+(?:damage|leak\w*|escape)|escape\s+of\s+water"),
    ("Flood", r"\bflood\b"),
    ("Earthquake", r"\bearthquake\b"),
    ("Spoilage", r"spoilage|food\s+contamination|refrigerat\w*\s+(?:stock|food)"),
    ("Business interruption", r"business\s+interruption|business\s+income|loss\s+of\s+(?:income|"
                              r"earnings|profits?)|extra\s+expense"),
    ("Liquor liability", r"liquor\s+liability|host\s+liquor"),
    ("Tenant's legal liability", r"tenant'?s?\s+legal\s+liability"),
    ("Cyber", r"\bcyber\b|privacy\s+breach|data\s+breach"),
    ("Crime", r"\bcrime\b|money\s+(?:and|&)\s+securities|employee\s+dishonesty|"
              r"\bfidelity\b"),
    ("Glass", r"\bglass\b"),
    ("Signs", r"\bsigns?\b"),
    ("Accounts receivable", r"accounts\s+receivable"),
    ("Product liability", r"products?\s+(?:and\s+completed\s+operations\s+)?liability|"
                          r"products[\s-]+completed"),
    ("General liability", r"(?:commercial\s+)?general\s+liability|\bc\.?g\.?l\.?\b|"
                          r"each\s+occurrence\s+limit"),
    ("Property", r"\bbuildings?\b|\bcontents\b|\bstock\b|\bequipment\b|\bproperty\b|"
                 r"tenants?\s+improvements|betterments"),
]
_COVER_RE = [(name, re.compile(rx, re.I)) for name, rx in COVERAGES]
_PROPERTY_PARTS = [("Property: building", re.compile(r"\bbuildings?\b", re.I)),
                   ("Property: tenant improvements",
                    re.compile(r"tenants?\s+improvements|betterments", re.I)),
                   ("Property: contents and equipment",
                    re.compile(r"\bcontents\b|\bstock\b|\bequipment\b", re.I))]


def _coverage_name(line: str) -> str | None:
    name = next((n for n, rx in _COVER_RE if rx.search(line)), None)
    if name == "Property":
        name = next((n for n, rx in _PROPERTY_PARTS if rx.search(line)), name)
    return name
_NOTE_RE = re.compile(r"exclu\w*|not\s+covered|subject\s+to|waiting\s+period|condition\w*|"
                      r"warrant\w*|only\s+if|does\s+not\s+(?:cover|apply)", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                      "sep", "oct", "nov", "dec"], 1)}
DATE_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})|"
                     r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})|"
                     r"(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})|"
                     r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")


def _date(m: re.Match) -> str | None:
    g = m.groups()
    try:
        if g[0]:
            return date(int(g[0]), int(g[1]), int(g[2])).isoformat()
        if g[3]:
            mon = MONTHS.get(g[3][:3].lower())
            return date(int(g[5]), mon, int(g[4])).isoformat() if mon else None
        if g[6]:
            mon = MONTHS.get(g[7][:3].lower())
            return date(int(g[8]), mon, int(g[6])).isoformat() if mon else None
        a, b, y = int(g[9]), int(g[10]), int(g[11])
        if a > 12 >= b:  # 31/01/2027: day first
            return date(y, b, a).isoformat()
        if b > 12 >= a:  # 01/31/2027: month first
            return date(y, a, b).isoformat()
        return None  # 01/02/2027 could be either: leave it for the owner
    except (ValueError, TypeError):
        return None


def _dates(text: str) -> list[str]:
    return [v for v in (_date(m) for m in DATE_RE.finditer(text)) if v]


def text_of(pdf: bytes, max_pages: int = 60) -> tuple[str, int]:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    pages = reader.pages[:max_pages]
    return "\n".join((p.extract_text() or "") for p in pages), len(reader.pages)


def _clean(line: str) -> str:
    return re.sub(r"[ \t]+", " ", line).strip()


def _amounts(line: str) -> list[str]:
    return [m.group(0).strip() for m in MONEY.finditer(line)]


def read_lines(lines: list[str]) -> dict:
    """The coverages and policy details found in these lines of text."""
    found: dict[str, dict] = {}
    order: list[str] = []
    deductible_first = False
    header = False
    last, last_at = None, -9
    for i, raw in enumerate(lines):
        line = _clean(raw)
        if not line:
            continue
        low = line.lower()
        if "limit" in low and "deductible" in low and not _amounts(line):
            header, deductible_first = True, low.index("deductible") < low.index("limit")
            continue
        name = _coverage_name(line)
        if not name:
            # "Excludes ..." just under a coverage belongs to that coverage.
            if last and i - last_at <= 2 and _NOTE_RE.search(line) and not _amounts(line):
                row = found[last]
                if line not in row["notes"] and len(row["notes"]) < 500:
                    row["notes"] = (row["notes"] + " " + line[:300]).strip()
            continue
        last, last_at = name, i
        used = line
        amounts = _amounts(line)
        if not amounts and i + 1 < len(lines):  # the figures may be on the next line
            nxt = _clean(lines[i + 1])
            if nxt and not _coverage_name(nxt):
                amounts, used = _amounts(nxt), f"{line} {nxt}"
        limit = deductible = ""
        if "deductible" in used.lower():
            cut = used.lower().index("deductible")
            before, after = _amounts(used[:cut]), _amounts(used[cut:])
            limit = before[0] if before else ""
            deductible = after[0] if after else ""
            if not limit and len(after) > 1 and header and not deductible_first:
                limit, deductible = after[0], after[1]
        elif amounts:
            if len(amounts) >= 2 and header:
                limit, deductible = (amounts[1], amounts[0]) if deductible_first \
                    else (amounts[0], amounts[1])
            else:
                limit = amounts[0]
        note = line if _NOTE_RE.search(line) else ""
        row = found.get(name)
        if row is None:
            found[name] = {"name": name, "limit": limit, "deductible": deductible,
                           "notes": note[:300], "source_text": used[:400]}
            order.append(name)
        else:  # a later mention fills what is still empty
            if not row["limit"] and limit:
                row["limit"], row["source_text"] = limit, used[:400]
            if not row["deductible"] and deductible:
                row["deductible"] = deductible
            if note and note not in row["notes"] and len(row["notes"]) < 500:
                row["notes"] = (row["notes"] + " " + note[:300]).strip()
    return {"coverages": [found[n] for n in order if found[n]["limit"] or found[n]["deductible"]
                          or found[n]["notes"]],
            "fields": _policy_fields("\n".join(_clean(x) for x in lines))}


def _policy_fields(text: str) -> dict:
    out = {}
    m = re.search(r"policy\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,30})", text, re.I)
    if m:
        out["number"] = m.group(1)
    for rx in (r"(?:policy\s+)?(?:period|term)\b[^\n]{0,80}", r"effective[^\n]{0,80}",
               r"from[^\n]{0,20}\d[^\n]{0,60}"):
        m = re.search(rx, text, re.I)
        if m:
            ds = _dates(m.group(0))
            if len(ds) >= 2:
                out["period_start"], out["period_end"] = ds[0], ds[1]
                break
    m = re.search(r"expir\w*\s*(?:date)?\s*[:\-]?\s*([^\n]{0,40})", text, re.I)
    if m and "period_end" not in out:
        ds = _dates(m.group(1))
        if ds:
            out["period_end"] = ds[0]
    m = re.search(r"(?:total\s+)?(?:annual\s+)?premium[^\n$\d]{0,30}(\$\s?[\d,]+(?:\.\d{2})?)",
                  text, re.I)
    if m:
        out["premium"] = m.group(1).replace(" ", "")
    m = re.search(r"(?:insurer|insurance\s+company|underwritten\s+by|insured\s+with)\s*[:\-]\s*"
                  r"([^\n]{2,80})", text, re.I)
    if m:
        out["insurer"] = m.group(1).strip()
    m = re.search(r"(?:broker|agent)\s*[:\-]\s*([^\n]{2,80})", text, re.I)
    if m:
        out["broker_name"] = m.group(1).strip()
    return out


def read_policy(pdf: bytes) -> dict:
    """Suggestions from a policy PDF: {"coverages": [...], "fields": {...}, "pages": n}.
    "problem" says why nothing could be read."""
    if not pdf.startswith(b"%PDF"):
        return {"coverages": [], "fields": {}, "pages": 0,
                "problem": "Only a PDF can be read. Enter the figures from the policy."}
    try:
        text, pages = text_of(pdf)
    except Exception:  # a damaged or protected PDF
        return {"coverages": [], "fields": {}, "pages": 0,
                "problem": "This PDF could not be read. Enter the figures from the policy."}
    if len(text.strip()) < 40:
        return {"coverages": [], "fields": {}, "pages": pages,
                "problem": "This PDF has no text in it (it may be a scan). Enter the figures "
                           "from the policy."}
    out = read_lines(text.splitlines())
    out["pages"] = pages
    if not out["coverages"]:
        out["problem"] = "No coverage figures were found. Enter them from the policy."
    return out
