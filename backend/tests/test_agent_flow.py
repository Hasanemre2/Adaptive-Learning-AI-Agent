from fastapi.testclient import TestClient

from app.main import app


def test_full_learning_loop(sample_pdf):
    with TestClient(app) as client:
        assert client.get("/api/health").json()["llm_provider"] == "mock"

        # 1. Upload -> content analysis
        with sample_pdf.open("rb") as f:
            res = client.post("/api/documents", files={"file": ("biology.pdf", f, "application/pdf")})
        assert res.status_code == 202, res.text
        assert res.json()["status"] == "processing"
        document = client.get(f"/api/documents/{res.json()['id']}").json()  # the test client waits for the job
        assert document["status"] == "ready", document["error"]
        assert document["created_at"].endswith("Z")
        assert document["report"]["pages"] == 3 and document["report"]["unused_sections"] == []
        assert all(t["key_points"] for t in document["topics"])
        assert [t["name"] for t in document["topics"]] == ["Photosynthesis", "Cellular Respiration", "Enzymes"]
        assert document["topics"][0]["sections"][0]["label"] == "Page 1 - Photosynthesis"
        assert all(t["status"] == "not_assessed" for t in document["topics"])

        # 2. Diagnostic quiz; answers stay hidden until submission
        quiz = client.post(f"/api/documents/{document['id']}/quizzes").json()
        assert quiz["round"] == 1 and quiz["plan_source"] == "diagnostic"
        assert {q["topic_name"] for q in quiz["questions"]} == {"Photosynthesis", "Cellular Respiration", "Enzymes"}
        assert all(q["correct_option"] is None and q["reference_answer"] is None for q in quiz["questions"])
        # Starting again returns the same open quiz
        assert client.post(f"/api/documents/{document['id']}/quizzes").json()["id"] == quiz["id"]

        # 3. Submit: right answers for Photosynthesis only (look them up from the stored questions)
        from app.db import _session_factory
        from app.models import Question

        with _session_factory()() as db:
            truth = {q.id: q for q in db.query(Question).filter_by(quiz_id=quiz["id"])}
        answers = []
        for q in quiz["questions"]:
            stored = truth[q["id"]]
            good = q["topic_name"] == "Photosynthesis"
            if stored.options:  # multiple choice or true/false
                wrong = (stored.correct_option + 1) % len(stored.options)
                answers.append({"question_id": q["id"], "selected_option": stored.correct_option if good else wrong})
            else:
                answers.append({"question_id": q["id"], "answer": stored.reference_answer if good else "no idea"})

        result = client.post(f"/api/quizzes/{quiz['id']}/submit", json={"answers": answers})
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["status"] == "completed"
        statuses = {t["name"]: t["status"] for t in result["topic_results"]}
        assert statuses == {"Photosynthesis": "strong", "Cellular Respiration": "weak", "Enzymes": "weak"}
        assert {r["topic_name"] for r in result["recommendations"]} == {"Cellular Respiration", "Enzymes"}
        assert all(r["sections"] for r in result["recommendations"])
        assert all(q["verdict"] is not None for q in result["questions"])
        assert client.post(f"/api/quizzes/{quiz['id']}/submit", json={"answers": answers}).status_code == 400

        # 4. Memory updated; the agent's next quiz targets the weak topics
        document = client.get(f"/api/documents/{document['id']}").json()
        assert {t["name"]: t["status"] for t in document["topics"]} == statuses | {"Photosynthesis": "mastered"}
        assert document["agent"]["goal_reached"] is False

        follow_up = client.post(f"/api/documents/{document['id']}/quizzes").json()
        assert follow_up["round"] == 2 and follow_up["plan_source"] == "llm"
        assert {q["topic_name"] for q in follow_up["questions"]} <= {"Cellular Respiration", "Enzymes"}

        # 5. Section text for revision, then cleanup
        section = client.get(f"/api/documents/{document['id']}/sections/2").json()
        assert "glucose" in section["text"]
        assert client.delete(f"/api/documents/{document['id']}").status_code == 204
        assert client.get(f"/api/documents/{document['id']}").status_code == 404


def test_upload_rejects_unsupported_files():
    with TestClient(app) as client:
        res = client.post("/api/documents", files={"file": ("notes.txt", b"hello", "text/plain")})
        assert res.status_code == 400
