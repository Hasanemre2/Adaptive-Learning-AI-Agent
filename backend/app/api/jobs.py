"""Work that continues after the HTTP response has been sent."""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.agent import AgentError
from app.agent.ingestion import ingest_document
from app.agent.tasks import LLMTasks
from app.api.deps import get_llm_provider, upload_path
from app.config import get_settings
from app.db import new_session
from app.llm import LLMError
from app.models import Document
from app.services.document_parser import DocumentParseError

log = logging.getLogger(__name__)


def process_document(document_id: int) -> None:
    """Background job: analyze an uploaded document and record success or failure."""
    settings = get_settings()
    with new_session() as db:
        document = db.get(Document, document_id)
        if document is None:
            return
        try:
            tasks = LLMTasks(get_llm_provider(), settings.mastery_threshold)
            ingest_document(db, tasks, settings, document, upload_path(document, settings))
        except (DocumentParseError, AgentError) as exc:
            _fail(db, document_id, str(exc))
        except LLMError as exc:
            log.error("LLM error while analyzing document %s: %s", document_id, exc)
            _fail(db, document_id, f"The language model request failed: {exc}")
        except Exception:
            log.exception("Analyzing document %s failed", document_id)
            _fail(db, document_id, "Something went wrong while analyzing the document. Please try again.")


def fail_interrupted_documents() -> None:
    """Called at startup: jobs do not survive a restart, so let the student start them again."""
    with new_session() as db:
        for document_id in db.scalars(select(Document.id).where(Document.status == "processing")).all():
            _fail(db, document_id, "The analysis was interrupted because the server restarted. Please try again.")


def _fail(db: Session, document_id: int, message: str) -> None:
    db.rollback()
    db.expire_all()
    document = db.get(Document, document_id)
    if document is None:  # deleted while it was being analyzed
        return
    document.status, document.stage, document.error = "failed", "", message
    db.commit()
