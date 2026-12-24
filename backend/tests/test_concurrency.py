"""Several documents and quizzes at once must not fail with "database is locked"."""

import threading
import time

from fastapi.testclient import TestClient

from app.llm.mock_provider import MockProvider
from app.main import app


def test_slow_grading_does_not_block_other_documents(sample_pdf, monkeypatch):
    slow = {"evaluate_answers", "recommend_revision", "analyze_document"}
    original = MockProvider.generate

    def generate(self, request):
        if request.task in slow:
            time.sleep(1.0)  # a slow model; the database must stay usable meanwhile
        return original(self, request)

    monkeypatch.setattr(MockProvider, "generate", generate)
    with TestClient(app) as client:
        def upload():
            with sample_pdf.open("rb") as f:
                return client.post("/api/documents", files={"file": ("bio.pdf", f, "application/pdf")}).json()["id"]

        first = upload()
        quiz = client.post(f"/api/documents/{first}/quizzes").json()
        answers = [{"question_id": q["id"], "answer": "no idea"} for q in quiz["questions"]]

        results = {}
        def submit(name):
            results[name] = client.post(f"/api/quizzes/{quiz['id']}/submit", json={"answers": answers})
        def upload_second():
            results["upload"] = upload()

        threads = [threading.Thread(target=submit, args=("a",)), threading.Thread(target=upload_second)]
        for t in threads:
            t.start()
        time.sleep(0.3)
        submit("b")  # a second click while the first submit is still being graded
        for t in threads:
            t.join()

        assert results["a"].status_code == 200, results["a"].text
        assert results["b"].status_code == 400 and "already being graded" in results["b"].json()["detail"]
        second = client.get(f"/api/documents/{results['upload']}").json()
        assert second["status"] == "ready", second["error"]
