"""FastAPI dependencies."""

from functools import lru_cache
from pathlib import Path

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent.agent import LearningAgent
from app.agent.tasks import LLMTasks
from app.config import Settings, get_settings
from app.db import get_db
from app.llm import LLMProvider, create_provider
from app.models import Document, Quiz


@lru_cache
def get_llm_provider() -> LLMProvider:
    return create_provider(get_settings())


def get_agent(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> LearningAgent:
    tasks = LLMTasks(get_llm_provider(), settings.mastery_threshold)
    return LearningAgent(db, tasks, settings)


def upload_path(document: Document, settings: Settings) -> Path:
    """Where the uploaded file is. Only its name is used: older rows hold absolute
    paths, which break when the project folder is moved."""
    return settings.upload_dir / Path(document.stored_path).name


def get_document_or_404(document_id: int, db: Session = Depends(get_db)) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


def get_quiz_or_404(quiz_id: int, db: Session = Depends(get_db)) -> Quiz:
    quiz = db.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    return quiz
