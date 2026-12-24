from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.agent import LearningAgent
from app.api.deps import get_agent, get_document_or_404, upload_path
from app.api.jobs import process_document
from app.api.serializers import document_list_item, document_out, quiz_out
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Document
from app.schemas import DocumentListItem, DocumentOut, QuizOut, SectionOut
from app.services.document_parser import check_file, file_type_for

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("", response_model=DocumentOut, status_code=202)
def upload_document(
    file: UploadFile,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Check and store the file, then analyze it in the background. Poll
    GET /api/documents/{id} until ``status`` is "ready" or "failed"."""
    filename = Path(file.filename or "document").name
    file_type = file_type_for(filename)
    stored_path = _save_upload(file, settings)
    try:
        check_file(stored_path, file_type)
        document = Document(filename=filename, file_type=file_type, stored_path=stored_path.name, stage="reading")
        db.add(document)
        db.commit()
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise
    background.add_task(process_document, document.id)
    return document_out(document, settings.mastery_threshold)


@router.post("/{document_id}/retry", response_model=DocumentOut, status_code=202)
def retry_document(
    background: BackgroundTasks,
    document: Document = Depends(get_document_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Analyze a document again after it failed, without another upload."""
    if document.status != "failed":
        raise HTTPException(status_code=400, detail="Only a failed document can be analyzed again.")
    if not upload_path(document, settings).exists():
        raise HTTPException(status_code=400, detail="The uploaded file is gone. Please upload it again.")
    document.status, document.stage, document.error = "processing", "reading", ""
    db.commit()
    background.add_task(process_document, document.id)
    return document_out(document, settings.mastery_threshold)


@router.get("", response_model=list[DocumentListItem])
def list_documents(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    documents = db.scalars(select(Document).order_by(Document.created_at.desc())).all()
    return [document_list_item(d, settings.mastery_threshold) for d in documents]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document: Document = Depends(get_document_or_404), settings: Settings = Depends(get_settings)
):
    return document_out(document, settings.mastery_threshold)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document: Document = Depends(get_document_or_404),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    db.delete(document)
    db.commit()
    upload_path(document, settings).unlink(missing_ok=True)
    return Response(status_code=204)


@router.get("/{document_id}/sections/{section_id}", response_model=SectionOut)
def get_section(section_id: int, document: Document = Depends(get_document_or_404)):
    section = document.section_map().get(section_id)
    if section is None:
        raise HTTPException(status_code=404, detail="Section not found.")
    return SectionOut(id=section.position, label=section.label, text=section.text)


@router.post("/{document_id}/quizzes", response_model=QuizOut, status_code=201)
def start_quiz(
    document: Document = Depends(get_document_or_404),
    agent: LearningAgent = Depends(get_agent),
    settings: Settings = Depends(get_settings),
):
    """The agent decides which topics to (re)assess and generates the questions.
    Returns the quiz already in progress, if there is one."""
    quiz = agent.start_quiz(document)
    return quiz_out(quiz, settings.mastery_threshold)


def _save_upload(file: UploadFile, settings: Settings) -> Path:
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    path = settings.upload_dir / f"{uuid4().hex}{Path(file.filename or '').suffix.lower()}"
    limit = settings.max_upload_mb * 1024 * 1024
    size = 0
    with path.open("wb") as out:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                break
            out.write(chunk)
    if size > limit:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=413, detail=f"File is larger than {settings.max_upload_mb} MB.")
    return path
