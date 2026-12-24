"""Check an uploaded file and turn it into sections the agent can cite.

* PDF  -> one section per page (pdf_reader.py)
* DOCX -> one section per heading (docx_reader.py)
"""

import zipfile
from pathlib import Path

from app.services.docx_reader import read_docx
from app.services.parsed import DocumentParseError, ParsedDocument, ParsedSection
from app.services.pdf_reader import read_pdf

__all__ = ["DocumentParseError", "ParsedDocument", "ParsedSection", "check_file", "file_type_for", "parse_document"]

SUPPORTED_TYPES = {".pdf": "pdf", ".docx": "docx"}
MAX_UNZIPPED_BYTES = 300 * 1024 * 1024  # a small DOCX can unpack to gigabytes


def file_type_for(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".doc":
        raise DocumentParseError("Old .doc files are not supported. Save the file as .docx or PDF in Word first.")
    if suffix not in SUPPORTED_TYPES:
        raise DocumentParseError("Only PDF and DOCX files are supported.")
    return SUPPORTED_TYPES[suffix]


def check_file(path: Path, file_type: str) -> None:
    """Look at the content, not just the file name, before any parsing starts."""
    with path.open("rb") as f:
        start = f.read(1024)
    if not start:
        raise DocumentParseError("The file is empty.")
    if file_type == "pdf":
        if b"%PDF-" not in start:
            raise DocumentParseError("This file is not a real PDF, although its name ends in .pdf.")
        return
    if start.startswith(b"\xd0\xcf\x11\xe0"):  # OLE container: encrypted DOCX or renamed .doc
        raise DocumentParseError(
            "This Word file is password protected or in the old .doc format. Save it as a normal .docx first."
        )
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise DocumentParseError("This file is not a valid DOCX file, or it is damaged.") from exc
    if "word/document.xml" not in {e.filename for e in entries}:
        raise DocumentParseError("This file is not a Word document, although its name ends in .docx.")
    if sum(e.file_size for e in entries) > MAX_UNZIPPED_BYTES:
        raise DocumentParseError("The DOCX file is too large when unpacked.")


def parse_document(path: Path, file_type: str, max_pages: int = 1_000) -> ParsedDocument:
    check_file(path, file_type)
    return read_pdf(path, max_pages) if file_type == "pdf" else read_docx(path)
