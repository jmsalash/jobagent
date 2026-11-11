"""A cover letter as a plain, printable PDF, with no dependencies.

A letter is paragraphs of text, so this writes the PDF directly: A4, 11pt Helvetica
(built into every PDF reader), wrapped to the margins and split across pages. Text is
encoded as WinAnsi, which covers Western European accents, the en dash and the euro
sign; any other character is replaced rather than dropped silently.
"""
from jobagent.cv.measure import ARIAL, _width

PAGE_W, PAGE_H = 595.0, 842.0      # A4 in points
MARGIN = 72.0
SIZE = 11.0
LEADING = 16.0
TEXT_W = PAGE_W - 2 * MARGIN
LINES_PER_PAGE = int((PAGE_H - 2 * MARGIN) // LEADING)


def _wrap(paragraph: str) -> list[str]:
    """Greedy word wrap, measured with Arial (metric-compatible with Helvetica)."""
    words = paragraph.split()
    if not words:
        return [""]
    lines, line = [], words[0]
    for w in words[1:]:
        trial = f"{line} {w}"
        if _width(trial, SIZE, ARIAL) <= TEXT_W:
            line = trial
        else:
            lines.append(line)
            line = w
    lines.append(line)
    return lines


def _pdf_string(s: str) -> bytes:
    raw = s.encode("cp1252", errors="replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def letter_pdf(text: str, title: str = "Cover letter") -> bytes:
    lines: list[str] = []
    for para in text.replace("\r\n", "\n").split("\n"):
        lines += _wrap(para)
    pages = [lines[i:i + LINES_PER_PAGE] for i in range(0, max(len(lines), 1), LINES_PER_PAGE)]

    objects: list[bytes] = []          # objects[n] is object number n + 1

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")                  # filled in once the page tree exists
    tree = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    for page_lines in pages:
        ops = [b"BT", b"/F1 %g Tf" % SIZE, b"%g TL" % LEADING,
               b"%g %g Td" % (MARGIN, PAGE_H - MARGIN - SIZE)]
        for ln in page_lines:
            ops.append(_pdf_string(ln) + b" Tj T*")
        ops.append(b"ET")
        stream = b"\n".join(ops)
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %g %g] "
                        b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                        % (tree, PAGE_W, PAGE_H, font, content)))
    objects[tree - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                         + b"] /Count %d >>" % len(kids))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % tree
    info = add(b"<< /Title " + _pdf_string(title) + b" >>")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, catalog, info, xref))
    return bytes(out)
