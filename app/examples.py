"""Example files to download before an upload: the PDF version.

An example PDF is built so that, uploaded back unchanged, it reads with no error: every value
stays on one line (the columns are as wide as their longest value, and the letters get smaller
when the page is too narrow), and a group name (a prep category, a checklist section) sits bold
on a line of its own, as on a printed sheet."""
from fpdf import FPDF

from .checklist_files import pdf_text

NOTE = "Example with made-up rows: replace them with your own and keep the column titles."


def _clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return pdf_text(v)


def example_pdf(title: str, header: list[str], rows: list[list] | None = None,
                groups: list[tuple[str, list[list]]] | None = None, note: str = NOTE) -> bytes:
    """A one-table PDF. rows: plain rows; groups: (group name, rows) shown under a bold name."""
    groups = groups if groups is not None else [("", rows or [])]
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(True, margin=12)
    pdf.set_margins(10, 10, 10)
    pdf.add_page()
    room = pdf.w - 20
    every = [r for _, rs in groups for r in rs]
    size = 9.0
    while True:
        widths = []
        for i, h in enumerate(header):
            pdf.set_font("helvetica", "B", size)
            w = pdf.get_string_width(_clean(h))
            pdf.set_font("helvetica", "", size)
            for r in every:
                if i < len(r):
                    w = max(w, pdf.get_string_width(_clean(r[i])))
            widths.append(w + 4)
        if sum(widths) <= room or size <= 5.5:
            break
        size -= 0.5
    while sum(widths) > room:   # still too wide at the smallest size: cut the widest values
        i = widths.index(max(widths))
        widths[i] -= min(sum(widths) - room, widths[i] - 12)
        if widths[i] <= 12:
            break
    if sum(widths) < room:      # spread what is left over the text columns
        extra = (room - sum(widths)) / len(widths)
        widths = [w + min(extra, 12) for w in widths]
    h = size * 0.62
    pdf.set_font("helvetica", "B", 14)
    pdf.cell(0, 8, _clean(title), new_x="LMARGIN", new_y="NEXT")
    if note:
        pdf.set_font("helvetica", "", 8.5)
        pdf.set_text_color(90)
        pdf.cell(0, 5, _clean(note), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)
    pdf.ln(3)

    def head():
        pdf.set_font("helvetica", "B", size)
        pdf.set_fill_color(238, 238, 238)
        for w, t in zip(widths, header):
            pdf.cell(w, h + 1.5, _clean(t), border=1, fill=True)
        pdf.ln()
    head()
    for name, rs in groups:
        if name:
            if pdf.will_page_break(h * 3):
                pdf.add_page()
                head()
            pdf.set_font("helvetica", "B", size + 0.5)
            pdf.cell(sum(widths), h + 2, _clean(name), border="B", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", size)
        for r in rs:
            if pdf.will_page_break(h + 1):
                pdf.add_page()
                head()
                pdf.set_font("helvetica", "", size)
            for i, w in enumerate(widths):
                pdf.cell(w, h + 1, _fit(pdf, _clean(r[i]) if i < len(r) else "", w - 2), border=1)
            pdf.ln()
    return bytes(pdf.output())


def _fit(pdf, text: str, room: float) -> str:
    """The text, cut with ... when it is wider than its column."""
    if pdf.get_string_width(text) <= room:
        return text
    while text and pdf.get_string_width(text + "...") > room:
        text = text[:-1]
    return text.rstrip() + "..."


def pdf_response(data: bytes, name: str):
    from fastapi.responses import Response
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
