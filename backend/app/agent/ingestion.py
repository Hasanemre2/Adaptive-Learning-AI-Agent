"""How the agent studies a newly uploaded document, before any quiz.

1. reading       extract text, tables and headings per page/section, without the LLM
2. transcribing  only for scanned pages: the model reads the page image
3. quality check is there enough text to quiz on?
4. analyzing     the model finds the key topics, their key points and their sections
5. report        what was read, and what was not, for the student to check

``Document.stage`` is saved before each slow step, so the app can show progress.
Problems with single pages become warnings in the report; only a document the
agent cannot work with at all fails.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.orm import Session

from app.agent.agent import AgentError
from app.agent.tasks import Excerpt, LLMTasks
from app.config import Settings
from app.llm.base import LLMError
from app.models import Document, Section, Topic
from app.services.document_parser import ParsedDocument, ParsedSection, parse_document
from app.services.parsed import clean, count_words
from app.services.pdf_reader import render_page

log = logging.getLogger(__name__)

PAGES_PER_REQUEST = 3  # scanned pages sent to the model at once


def ingest_document(db: Session, llm: LLMTasks, settings: Settings, document: Document, path: Path) -> None:
    """Fill in sections, topics and report, and mark the document as ready."""
    _enter_stage(db, document, "reading")
    parsed = parse_document(path, document.file_type, settings.max_pages)
    warnings: list[str] = []

    transcribed: list[int] = []
    if parsed.scanned_pages:
        _enter_stage(db, document, "transcribing")
        transcribed = _transcribe(llm, settings, path, parsed, warnings)
    if parsed.num_images:
        warnings.append(
            f"The document contains {parsed.num_images} picture(s). Text inside pictures in Word files is not read; "
            "export the file as PDF if it matters."
        )

    words = sum(count_words(s.text) for s in parsed.sections)
    if words < settings.min_words:
        reason = f"Only {words} words could be read, which is not enough to create a quiz."
        raise AgentError(" ".join([reason, *warnings]))

    _enter_stage(db, document, "analyzing")
    sections = [
        Section(position=i, page_number=s.page_number, heading=s.heading, text=s.text)
        for i, s in enumerate(parsed.sections, start=1)
    ]
    analysis = llm.analyze_document(
        document.filename,
        [Excerpt(s.position, s.label, s.text) for s in sections],
        min_topics=settings.min_topics,
        max_topics=settings.max_topics,
        max_chars=settings.max_context_chars,
        max_parts=settings.max_analysis_parts,
        parallel=settings.llm_parallel_calls,
    )
    if not analysis.topics:
        raise AgentError("No study content was found in this document, so there is nothing to quiz you on.")

    used = {section_id for topic in analysis.topics for section_id in topic.section_ids}
    document.sections = sections
    document.topics = [
        Topic(position=i, name=t.name, description=t.description.strip(), importance=t.importance,
              section_ids=t.section_ids, key_points=t.key_points)
        for i, t in enumerate(analysis.topics, start=1)
    ]
    document.language = analysis.language
    document.document_type = analysis.document_type.strip()
    document.summary = analysis.summary.strip()
    document.report = {
        "pages": parsed.num_pages,
        "words": words,
        "tables": parsed.num_tables,
        "transcribed_pages": transcribed,
        "unused_section_ids": [s.position for s in sections if s.position not in used],
        "warnings": warnings,
    }
    document.status, document.stage, document.error = "ready", "", ""
    db.commit()


def _enter_stage(db: Session, document: Document, stage: str) -> None:
    document.stage = stage
    db.commit()


def _transcribe(
    llm: LLMTasks, settings: Settings, path: Path, parsed: ParsedDocument, warnings: list[str]
) -> list[int]:
    """Add the text of scanned pages to ``parsed.sections``; returns the pages that were read."""
    pages = parsed.scanned_pages[: settings.max_transcribed_pages]
    skipped = parsed.scanned_pages[settings.max_transcribed_pages :]
    if skipped:
        warnings.append(
            f"{len(skipped)} scanned page(s) were not read, because the limit is "
            f"{settings.max_transcribed_pages} per document: {_page_list(skipped)}."
        )

    def read(batch: list[int]):
        try:
            return llm.transcribe_pages({n: render_page(path, n) for n in batch}), None
        except LLMError as exc:
            log.warning("Transcribing pages %s failed: %s", batch, exc)
            return {}, str(exc)

    batches = [pages[i : i + PAGES_PER_REQUEST] for i in range(0, len(pages), PAGES_PER_REQUEST)]
    with ThreadPoolExecutor(max_workers=max(1, settings.llm_parallel_calls)) as pool:
        results = list(pool.map(read, batches))

    done, failed = [], []
    for batch, (transcripts, _error) in zip(batches, results):
        for number in batch:
            transcript = transcripts.get(number)
            text = clean(transcript.text) if transcript else ""
            if text:
                heading = clean(transcript.heading or "")[:120] or None
                parsed.sections.append(ParsedSection(number, heading, text))
                done.append(number)
            elif transcript is None:
                failed.append(number)
    if failed:
        error = next((error for _, error in results if error), "the model skipped them")
        warnings.append(f"Scanned page(s) {_page_list(failed)} could not be read: {error}")
    parsed.sections.sort(key=lambda s: s.page_number or 0)
    return done


def _page_list(pages: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    ranges: list[list[int]] = []
    for page in pages:
        if ranges and page == ranges[-1][1] + 1:
            ranges[-1][1] = page
        else:
            ranges.append([page, page])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)
