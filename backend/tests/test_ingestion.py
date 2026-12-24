import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.agent.tasks import Excerpt, LLMTasks, TopicQuestionRequest, split_into_parts
from app.api import jobs
from app.config import get_settings
from app.llm import LLMError
from app.llm.mock_provider import MockProvider
from app.main import app


class VisionProvider(MockProvider):
    def _transcribe_pages(self, inputs):
        return {"pages": [{"page": n, "heading": "Enzymes", "text": "Enzymes lower the activation energy."}
                          for n in inputs["pages"]]}


def upload(client, path):
    with path.open("rb") as f:
        res = client.post("/api/documents", files={"file": (path.name, f)})
    assert res.status_code == 202, res.text
    return client.get(f"/api/documents/{res.json()['id']}").json()


def test_scanned_page_is_transcribed(scanned_pdf, monkeypatch):
    monkeypatch.setattr(jobs, "get_llm_provider", VisionProvider)
    with TestClient(app) as client:
        document = upload(client, scanned_pdf)
        assert document["status"] == "ready"
        assert document["report"]["transcribed_pages"] == [2]
        assert document["report"]["warnings"] == []
        section = client.get(f"/api/documents/{document['id']}/sections/2").json()
        assert section == {"id": 2, "label": "Page 2 - Enzymes", "text": "Enzymes lower the activation energy."}


def test_unreadable_scan_is_a_warning_not_a_silent_loss(scanned_pdf):
    with TestClient(app) as client:
        document = upload(client, scanned_pdf)
    assert document["status"] == "ready"
    assert "page(s) 2 could not be read" in document["report"]["warnings"][0]


def test_failed_analysis_can_be_retried(sample_pdf, monkeypatch):
    class Broken(MockProvider):
        def _analyze_document(self, inputs):
            raise LLMError("quota used up")

    with TestClient(app) as client:
        with monkeypatch.context() as m:
            m.setattr(jobs, "get_llm_provider", Broken)
            document = upload(client, sample_pdf)
        assert document["status"] == "failed" and "quota used up" in document["error"]
        url = f"/api/documents/{document['id']}"
        assert client.post(f"{url}/quizzes").status_code == 400
        assert client.post(f"{url}/retry").status_code == 202
        assert client.get(url).json()["status"] == "ready"
        assert client.post(f"{url}/retry").status_code == 400


def test_document_with_too_little_text_fails_with_a_reason(tmp_path):
    import docx

    document = docx.Document()
    document.add_paragraph("Almost nothing here.")
    document.save(tmp_path / "short.docx")
    with TestClient(app) as client:
        result = upload(client, tmp_path / "short.docx")
    assert result["status"] == "failed" and "Only 3 words" in result["error"]


def test_fake_pdf_is_rejected_and_not_kept():
    before = set(get_settings().upload_dir.glob("*"))
    with TestClient(app) as client:
        assert client.post("/api/documents", files={"file": ("a.pdf", b"not a pdf")}).status_code == 400
    assert set(get_settings().upload_dir.glob("*")) == before


def test_long_document_is_analyzed_completely():
    excerpts = [Excerpt(i, f"Page {i} - Topic {i}", f"Fact number {i} is long enough to be a sentence. " * 20)
                for i in range(1, 41)]
    parts = split_into_parts(excerpts, 8_000, max_parts=3)
    assert len(parts) == 3 and [e for part in parts for e in part] == excerpts

    analysis = LLMTasks(MockProvider(), 0.75).analyze_document(
        "book.pdf", excerpts, min_topics=3, max_topics=8, max_chars=8_000, max_parts=3, parallel=2
    )
    assert 3 <= len(analysis.topics) <= 8
    assert sorted(i for t in analysis.topics for i in t.section_ids) == list(range(1, 41))


def test_bad_questions_are_dropped_and_asked_for_again():
    def question(text, options, correct=1):
        return {"topic_id": 1, "type": "multiple_choice", "difficulty": "easy", "question": text, "options": options,
                "correct_option": correct, "reference_answer": "", "explanation": "", "section_ids": [1]}

    class Sloppy(MockProvider):
        calls = 0

        def _generate_questions(self, inputs):
            self.calls += 1
            if self.calls == 1:
                return {"questions": [question("Old question?", ["a", "b"]), question("Empty?", ["", "b", "c"]),
                                      question("Twice?", ["a", "A"]), question("Good one?", ["a", "b"])]}
            assert inputs["topics"][0]["num_questions"] == 1
            return {"questions": [question("Good one?", ["a", "b"]), question("Second?", ["x", "y"])]}

    request = TopicQuestionRequest(1, "T", "", 2, "easy", None, 0, [], [Excerpt(1, "Page 1", "text")])
    result = LLMTasks(Sloppy(), 0.75).generate_questions("en", [request], ["old question"])
    assert sorted(q.question for q in result) == ["Good one?", "Second?"]


@pytest.mark.parametrize("times,expected", [(0, [1]), (1, [2]), (2, [1])])
def test_quizzes_rotate_through_long_topics(times, expected):
    from app.agent.agent import LearningAgent
    from app.models import Document, Section, Topic

    document = Document(sections=[Section(position=i, page_number=i, text="x" * 9_000) for i in (1, 2)])
    excerpts = LearningAgent._quiz_excerpts(document, Topic(section_ids=[1, 2]), times)
    assert [e.id for e in excerpts] == expected


def test_old_database_is_upgraded(tmp_path):
    from app import models  # noqa: F401
    from app.db import Base, _add_missing_columns

    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with sqlite3.connect(path) as db:  # back to the columns of version 0.1
        for column in ("status", "stage", "error", "document_type", "report"):
            db.execute(f"ALTER TABLE documents DROP COLUMN {column}")
        db.execute("ALTER TABLE topics DROP COLUMN key_points")
        db.execute("INSERT INTO documents (id, filename, file_type, stored_path, language, summary, created_at) "
                   "VALUES (1, 'a.pdf', 'pdf', '/old/folder/a.pdf', 'en', '', '2026-01-01')")
    _add_missing_columns(engine)
    assert "key_points" in {c["name"] for c in inspect(engine).get_columns("topics")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT status, report FROM documents")).one() == ("ready", "{}")
