"""Read a PDF page by page: one section per page, so the agent can cite page numbers.

For each page:
1. Tables are extracted as rows and their area is left out of the running text.
2. Text blocks are put in reading order (two-column pages: left column, then right).
3. Running headers, footers and page numbers are removed.
4. Broken lines and hyphenated words are joined back into paragraphs.
5. A heading comes from the table of contents or, without one, from the font size.
6. Pages that are only a picture, or whose text is unreadable, are reported in
   ``scanned_pages`` so the agent can transcribe them with a vision model.
"""

import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.services.parsed import LIST_MARKER, DocumentParseError, ParsedDocument, ParsedSection, clean, markdown_table

MIN_PAGE_CHARS = 50  # with less text than this, a page covered by a picture counts as scanned
_PYMUPDF_LOCK = threading.Lock()  # PyMuPDF must not be used from two threads at once
MARGIN = 0.09  # share of the page height searched for headers and footers


@dataclass
class _Line:
    bbox: tuple[float, float, float, float]
    text: str
    size: float


@dataclass
class _Block:
    bbox: tuple[float, float, float, float]
    lines: list[_Line] = field(default_factory=list)
    table: str = ""

    def render(self) -> str:
        return self.table or _join_lines(self.lines, self.bbox)


@dataclass
class _Page:
    number: int
    width: float
    height: float
    blocks: list[_Block]


def read_pdf(path: Path, max_pages: int) -> ParsedDocument:
    with _PYMUPDF_LOCK, _open(path) as doc:
        if doc.page_count > max_pages:
            raise DocumentParseError(
                f"The PDF has {doc.page_count} pages; the limit is {max_pages}. Upload it in smaller parts."
            )
        result = ParsedDocument(num_pages=doc.page_count)
        pages = []
        for number, page in enumerate(doc, start=1):
            if _needs_transcription(page):
                result.scanned_pages.append(number)
                continue
            layout = _read_layout(page, number)
            result.num_tables += sum(bool(b.table) for b in layout.blocks)
            pages.append(layout)
        toc = [(page, clean(title)) for _level, title, page in doc.get_toc(simple=True) if page > 0 and title.strip()]

    _remove_running_lines(pages)
    body_size = _body_font_size(pages)
    heading = None
    for page in pages:
        if toc:
            heading = _toc_heading(toc, page.number)
        else:
            heading = _font_heading(page, body_size) or heading
        text = clean("\n\n".join(filter(None, (b.render() for b in _reading_order(page)))))
        if text:
            result.sections.append(ParsedSection(page.number, heading, text))
    return result


def render_page(path: Path, page_number: int) -> bytes:
    """One page as a JPEG, for transcription by a vision model."""
    with _PYMUPDF_LOCK, _open(path) as doc:
        page = doc[page_number - 1]
        # About 1600 px on the long side: readable small print without huge requests.
        zoom = min(3.0, 1600 / max(page.rect.width, page.rect.height, 1))
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("jpeg")


def _open(path: Path) -> pymupdf.Document:
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except Exception as exc:
        raise DocumentParseError("The PDF could not be opened. The file may be damaged.") from exc
    if doc.needs_pass:
        doc.close()
        raise DocumentParseError("The PDF is password protected. Remove the password and upload it again.")
    return doc


# --- Scanned pages -------------------------------------------------------------


def _needs_transcription(page: pymupdf.Page) -> bool:
    chars = re.sub(r"\s", "", page.get_text("text"))
    if len(chars) >= MIN_PAGE_CHARS:
        # Fonts without a character map give replacement or private-use characters instead of text.
        unreadable = sum(c == "�" or "" <= c <= "" for c in chars)
        return unreadable / len(chars) > 0.2
    page_area = abs(page.rect) or 1
    pictures = sum(abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info())
    return pictures / page_area > 0.4 or len(page.get_drawings()) > 100  # 100+: text drawn as outlines


# --- Layout ---------------------------------------------------------------------


def _read_layout(page: pymupdf.Page, number: int) -> _Page:
    blocks = []
    for table in page.find_tables().tables:
        rows = table.extract()
        filled = sum(bool(cell and cell.strip()) for row in rows for cell in row)
        if table.row_count >= 2 and table.col_count >= 2 and filled >= 4:  # not just a drawn box
            blocks.append(_Block(tuple(table.bbox), table=markdown_table(rows)))
    table_areas = [pymupdf.Rect(b.bbox) for b in blocks]

    for raw in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        lines = []
        for line in raw.get("lines", []):
            text = clean("".join(span["text"] for span in line["spans"]))
            x0, y0, x1, y1 = line["bbox"]
            center = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if text and not any(center in area for area in table_areas):
                lines.append(_Line((x0, y0, x1, y1), text, max(span["size"] for span in line["spans"])))
        if lines:
            blocks.append(_Block(_bounds(lines), lines))
    return _Page(number, page.rect.width, page.rect.height, blocks)


def _bounds(lines: list[_Line]) -> tuple[float, float, float, float]:
    return (min(l.bbox[0] for l in lines), min(l.bbox[1] for l in lines),
            max(l.bbox[2] for l in lines), max(l.bbox[3] for l in lines))


def _reading_order(page: _Page) -> list[_Block]:
    """Top to bottom; between two full-width blocks, the left column before the right one."""
    middle, slack = page.width / 2, page.width * 0.02
    ordered: list[_Block] = []
    left: list[_Block] = []
    right: list[_Block] = []
    for block in sorted(page.blocks, key=lambda b: (b.bbox[1], b.bbox[0])):
        if block.bbox[2] <= middle + slack:
            left.append(block)
        elif block.bbox[0] >= middle - slack:
            right.append(block)
        else:
            ordered += [*left, *right, block]
            left, right = [], []
    return [*ordered, *left, *right]


def _join_lines(lines: list[_Line], bbox: tuple[float, float, float, float]) -> str:
    width = bbox[2] - bbox[0]
    text, previous = "", None
    for line in lines:
        if previous is None:
            text = line.text
        else:
            gap = line.bbox[1] - previous.bbox[3]
            new_paragraph = (
                LIST_MARKER.match(line.text)
                or abs(line.size - previous.size) > 0.1 * previous.size
                or gap > 0.7 * previous.size
                # the previous line stopped well before the right edge: it ended a paragraph
                or (gap > -0.5 * previous.size and previous.bbox[2] < bbox[2] - 0.3 * width)
            )
            if new_paragraph:
                text += "\n" + line.text
            elif re.search(r"[^\W\d_]-$", text) and line.text[0].islower():
                text = text[:-1] + line.text  # word hyphenated at the line end
            else:
                text += " " + line.text
        previous = line
    return text


# --- Headers and footers ----------------------------------------------------------


def _remove_running_lines(pages: list[_Page]) -> None:
    """Drop page numbers, and margin lines that repeat on at least half of the pages."""

    def in_margin(page: _Page, line: _Line) -> bool:
        return line.bbox[3] < page.height * MARGIN or line.bbox[1] > page.height * (1 - MARGIN)

    def key(line: _Line) -> str:
        return re.sub(r"\d+", "#", line.text.lower())

    seen = Counter(
        k for page in pages
        for k in {key(l) for b in page.blocks for l in b.lines if in_margin(page, l)}
    )
    repeated = {k for k, n in seen.items() if n >= 3 and n >= len(pages) / 2}
    page_number = re.compile(r"^\W*(?:(?:page|sayfa|s\.|p\.)\s*)?#(?:\s*(?:/|of|-)\s*#)?\W*$")

    for page in pages:
        for block in page.blocks:
            if block.table:
                continue
            block.lines = [
                l for l in block.lines
                if not (in_margin(page, l) and (key(l) in repeated or page_number.match(key(l))))
            ]
            if block.lines:
                block.bbox = _bounds(block.lines)
        page.blocks = [b for b in page.blocks if b.lines or b.table]


# --- Headings -----------------------------------------------------------------------


def _toc_heading(toc: list[tuple[int, str]], page_number: int) -> str | None:
    """The first chapter that starts on this page, else the last one that started before it."""
    starting = next((title for page, title in toc if page == page_number), None)
    if starting:
        return starting
    before = [entry for entry in toc if entry[0] < page_number]
    return max(before, key=lambda entry: entry[0])[1] if before else None


def _body_font_size(pages: list[_Page]) -> float:
    sizes: Counter[float] = Counter()
    for page in pages:
        for block in page.blocks:
            for line in block.lines:
                sizes[round(line.size, 1)] += len(line.text)
    return sizes.most_common(1)[0][0] if sizes else 0


def _font_heading(page: _Page, body_size: float) -> str | None:
    candidates = [
        line for block in page.blocks for line in block.lines
        if line.size >= body_size * 1.15 and 3 <= len(line.text) <= 120 and re.search(r"[^\W\d_]{2}", line.text)
    ]
    if not candidates:
        return None
    largest = max(line.size for line in candidates)
    top = sorted((l for l in candidates if l.size >= largest - 0.5), key=lambda l: l.bbox[1])
    title = top[0].text
    if len(top) > 1 and top[1].bbox[1] - top[0].bbox[3] < top[0].size * 0.6:  # title on two lines
        title = f"{title} {top[1].text}"
    return title[:120]
