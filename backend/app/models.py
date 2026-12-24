"""Database tables.

Document 1-n Section   extracted text, one row per PDF page or DOCX section
Document 1-n Topic     key topics found by content analysis
Document 1-n Quiz      one row per assessment round
Quiz     1-n Question  generated question + the student's graded answer

The graded questions are the agent's memory: topic mastery is computed from
them (see app/agent/memory.py), so there is no separate progress table to keep
in sync.
"""

from datetime import UTC, datetime

from sqlalchemy import JSON, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str]
    file_type: Mapped[str]  # "pdf" | "docx"
    stored_path: Mapped[str]
    # "processing" (see stage) -> "ready", or "failed" (see error)
    status: Mapped[str] = mapped_column(default="processing", server_default="ready")
    stage: Mapped[str] = mapped_column(default="", server_default="")  # "reading" | "transcribing" | "analyzing"
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
    document_type: Mapped[str] = mapped_column(default="", server_default="")  # e.g. "lecture notes"
    report: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # what was read, and what was not
    language: Mapped[str] = mapped_column(default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    sections: Mapped[list["Section"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Section.position"
    )
    topics: Mapped[list["Topic"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Topic.position"
    )
    quizzes: Mapped[list["Quiz"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Quiz.id"
    )

    def section_map(self) -> dict[int, "Section"]:
        return {s.position: s for s in self.sections}


class Section(Base):
    """A unit of document text the agent can point the student to."""

    __tablename__ = "sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int]  # 1-based; the "section number" the LLM refers to
    page_number: Mapped[int | None]  # PDF page; None for DOCX
    heading: Mapped[str | None]
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship(back_populates="sections")

    @property
    def label(self) -> str:
        if self.page_number is not None:
            return f"Page {self.page_number}" + (f" - {self.heading}" if self.heading else "")
        return f"Section {self.position}" + (f": {self.heading}" if self.heading else "")


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int]
    name: Mapped[str]
    description: Mapped[str] = mapped_column(Text, default="")
    importance: Mapped[int] = mapped_column(default=2)  # 1 minor .. 3 central
    section_ids: Mapped[list[int]] = mapped_column(JSON, default=list)  # Section.position values
    key_points: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")  # what to learn

    document: Mapped[Document] = relationship(back_populates="topics")


class Quiz(Base):
    __tablename__ = "quizzes"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    round: Mapped[int]  # 1 = diagnostic, 2+ = reassessment
    status: Mapped[str] = mapped_column(default="in_progress")  # "in_progress" | "completed"
    plan_source: Mapped[str] = mapped_column(default="")  # "diagnostic" | "llm" | "rules"
    strategy: Mapped[str] = mapped_column(Text, default="")  # why the agent chose these topics
    # The agent's decision: per topic how many questions, how hard and why
    plan: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default="[]")
    score: Mapped[float | None]
    overall_feedback: Mapped[str] = mapped_column(Text, default="")
    recommendations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    completed_at: Mapped[datetime | None]

    document: Mapped[Document] = relationship(back_populates="quizzes")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan", order_by="Question.position"
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id", ondelete="CASCADE"))
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    position: Mapped[int]
    kind: Mapped[str]  # "multiple_choice" | "true_false" | "short_answer"
    style: Mapped[str] = mapped_column(default="", server_default="")  # see app/agent/variety.py
    key_point: Mapped[int | None]  # 1-based index into Topic.key_points
    difficulty: Mapped[str]  # "easy" | "medium" | "hard"
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list[str]] = mapped_column(JSON, default=list)
    correct_option: Mapped[int | None]
    reference_answer: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    section_ids: Mapped[list[int]] = mapped_column(JSON, default=list)

    # Filled in when the quiz is submitted
    selected_option: Mapped[int | None]
    student_answer: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None]  # 0.0 .. 1.0
    feedback: Mapped[str | None] = mapped_column(Text)

    quiz: Mapped[Quiz] = relationship(back_populates="questions")
    topic: Mapped[Topic] = relationship()

    @property
    def verdict(self) -> str | None:
        if self.score is None:
            return None
        if self.score >= 0.8:
            return "correct"
        if self.score >= 0.4:
            return "partially_correct"
        return "incorrect"
