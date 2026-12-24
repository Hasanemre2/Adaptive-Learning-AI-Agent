"""Types and text helpers shared by the PDF and DOCX readers."""

import re
import unicodedata
from dataclasses import dataclass, field


class DocumentParseError(ValueError):
    """The file cannot be used; the message is shown to the user."""


@dataclass
class ParsedSection:
    page_number: int | None
    heading: str | None
    text: str


@dataclass
class ParsedDocument:
    sections: list[ParsedSection] = field(default_factory=list)
    num_pages: int | None = None  # None for DOCX, which has no fixed pages
    num_tables: int = 0
    num_images: int = 0  # DOCX pictures, whose content is not read
    scanned_pages: list[int] = field(default_factory=list)  # PDF pages that need transcription


LIST_MARKER = re.compile(r"^\s*(?:[•●▪◦‣·–—*-]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s+")


def clean(text: str) -> str:
    text = text.replace("­", "").replace("​", "").replace("﻿", "")
    text = re.sub(r"[ﬀ-ﬆ]", lambda m: unicodedata.normalize("NFKC", m.group()), text)  # ligatures
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[^\S\n]+", " ", text)  # every kind of space, including non-breaking ones
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def count_words(text: str) -> int:
    return len(re.findall(r"[^\W\d_]{2,}", text))


def markdown_table(rows: list[list[str]]) -> str:
    """Rows as a pipe table, so the model can tell which values belong together."""
    cleaned = [[clean(c or "").replace("\n", " ").replace("|", "/") for c in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    if len({len(row) for row in cleaned}) == 1:  # drop columns that are empty in every row
        columns = [column for column in zip(*cleaned) if any(column)]
        cleaned = [list(row) for row in zip(*columns)]
    lines = [" | ".join(row) for row in cleaned]
    if len(lines) > 1:
        lines.insert(1, " | ".join("---" for _ in cleaned[0]))
    return "\n".join(lines)
