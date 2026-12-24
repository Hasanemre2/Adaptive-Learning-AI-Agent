"""Read a DOCX file: one section per heading, since Word files have no fixed pages.

* Headings come from Word's heading styles or outline levels. If the author used
  neither, short all-bold paragraphs count as headings.
* Sub-headings keep their parents in the label ("Cells › Enzymes").
* Text is read from the XML, because python-docx skips content controls, tracked
  insertions, text boxes and equations.
* Long sections are split into parts the agent can cite separately.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.services.parsed import DocumentParseError, ParsedDocument, ParsedSection, clean, markdown_table

MAX_SECTION_CHARS = 4_000

_TEXT_TAGS = {qn("w:t"), qn("m:t")}
_SKIPPED_TAGS = {
    qn("w:del"), qn("w:moveFrom"), qn("w:pPr"), qn("w:rPr"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",  # second copy of text boxes
}


@dataclass
class _Item:
    text: str
    level: int | None = None  # heading level (0 = document title), None for body text
    maybe_heading: bool = False


def read_docx(path: Path) -> ParsedDocument:
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocumentParseError("The DOCX file could not be opened. The file may be damaged.") from exc

    result = ParsedDocument()
    items: list[_Item] = []
    for block in _blocks(document.element.body, document):
        if isinstance(block, Table):
            text = _table_text(block)
            result.num_tables += bool(text)
            if text:
                items.append(_Item(text))
        elif (item := _paragraph_item(block)) is not None:
            items.append(item)
    result.num_images = len(list(document.element.body.iter(qn("a:blip"))))

    if not any(i.level for i in items):  # no real headings: fall back to bold lines
        for item in items:
            if item.maybe_heading:
                item.level = 1
    result.sections = _build_sections(items)
    return result


# --- Reading blocks -----------------------------------------------------------------


def _blocks(container, parent) -> Iterator[Paragraph | Table]:
    for child in container.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent)
        elif child.tag == qn("w:tbl"):
            yield Table(child, parent)
        elif child.tag == qn("w:sdt"):  # content control; the table of contents is one too
            gallery = child.find(f".//{qn('w:docPartGallery')}")
            content = child.find(qn("w:sdtContent"))
            is_toc = gallery is not None and "contents" in (gallery.get(qn("w:val")) or "").lower()
            if content is not None and not is_toc:
                yield from _blocks(content, parent)
        elif child.tag in (qn("w:ins"), qn("w:customXml")):
            yield from _blocks(child, parent)


def _xml_text(element) -> str:
    parts = []
    for child in element.iterchildren():
        if child.tag in _SKIPPED_TAGS:
            continue
        if child.tag in _TEXT_TAGS:
            parts.append(child.text or "")
        elif child.tag == qn("w:tab"):
            parts.append("\t")
        elif child.tag in (qn("w:br"), qn("w:cr")):
            parts.append("\n")
        elif child.tag == qn("w:txbxContent"):
            parts.append("\n" + "\n".join(_xml_text(p) for p in child.iter(qn("w:p"))) + "\n")
        else:
            parts.append(_xml_text(child))
    return "".join(parts)


def _paragraph_item(paragraph: Paragraph) -> _Item | None:
    text = clean(_xml_text(paragraph._p))
    if not text:
        return None
    style_names = _style_names(paragraph)
    if any(name.startswith("toc ") for name in style_names):
        return None
    level = _heading_level(paragraph, style_names)
    if level is not None and len(text) <= 200:
        return _Item(text.replace("\n", " "), level)
    if paragraph._p.find(f"{qn('w:pPr')}/{qn('w:numPr')}") is not None or any(n.startswith("list") for n in style_names):
        return _Item(f"- {text}")
    return _Item(text, maybe_heading=_looks_like_heading(paragraph, text))


def _style_names(paragraph: Paragraph) -> list[str]:
    """The paragraph's style and the styles it is based on."""
    names, style = [], paragraph.style
    while style is not None and len(names) < 10:
        names.append((style.name or "").lower())
        style = style.base_style
    return names


def _heading_level(paragraph: Paragraph, style_names: list[str]) -> int | None:
    for name in style_names:
        if name in ("title", "konu başlığı"):
            return 0
        if match := re.match(r"(?:heading|başlık|baslik) (\d)", name):
            return int(match.group(1))
    elements, style = [paragraph._p], paragraph.style
    while style is not None and len(elements) < 10:
        elements.append(style.element)
        style = style.base_style
    for element in elements:
        outline = element.find(f"{qn('w:pPr')}/{qn('w:outlineLvl')}")
        if outline is not None:
            value = int(outline.get(qn("w:val"), "9"))
            return value + 1 if value < 9 else None  # 9 means body text
    return None


def _looks_like_heading(paragraph: Paragraph, text: str) -> bool:
    runs = [r for r in paragraph.runs if r.text.strip()]
    return (
        bool(runs) and all(r.bold for r in runs)
        and len(text) <= 100 and "\n" not in text and not text.endswith((".", ",", ";", "?", "!"))
    )


def _table_text(table: Table) -> str:
    rows = []
    for row in table.rows:
        cells, previous = [], None
        for cell in row.cells:
            if cell._tc is previous:  # a merged cell is returned once per column it spans
                continue
            previous = cell._tc
            cells.append("\n".join(_xml_text(p) for p in cell._tc.iter(qn("w:p"))))
        rows.append(cells)
    return markdown_table(rows)


# --- Building sections ----------------------------------------------------------------


def _build_sections(items: list[_Item]) -> list[ParsedSection]:
    groups: list[tuple[str | None, list[str]]] = [(None, [])]
    path: list[tuple[int, str]] = []
    for item in items:
        if item.level is None:
            groups[-1][1].append(item.text)
            continue
        path = [(level, title) for level, title in path if level < item.level]
        path.append((item.level, item.text))
        # The document title is not repeated in every label.
        titles = [title for level, title in path if level > 0] or [item.text]
        groups.append((" › ".join(titles[-3:]), []))

    sections = []
    for heading, paragraphs in groups:
        for i, chunk in enumerate(_split(paragraphs)):
            label = heading if i == 0 or heading is None else f"{heading} (part {i + 1})"
            sections.append(ParsedSection(None, label, clean(chunk)))
    return [s for s in sections if s.text]


def _split(paragraphs: list[str]) -> list[str]:
    pieces: list[tuple[str, str]] = []  # (separator before the piece, piece)
    for paragraph in paragraphs:
        if len(paragraph) <= MAX_SECTION_CHARS:
            pieces.append(("\n\n", paragraph))
            continue
        for i, sentence in enumerate(re.split(r"(?<=[.!?])\s+|\n", paragraph)):  # one very long paragraph or table
            for start in range(0, len(sentence), MAX_SECTION_CHARS):
                pieces.append(("\n\n" if i == 0 and start == 0 else "\n", sentence[start : start + MAX_SECTION_CHARS]))

    chunks, current = [], ""
    for separator, piece in pieces:
        if current and len(current) + len(piece) > MAX_SECTION_CHARS:
            chunks.append(current)
            current = ""
        current = f"{current}{separator}{piece}" if current else piece
    return [*chunks, current] if current else chunks
