import random

from app.agent.tasks import Excerpt, LLMTasks, TopicQuestionRequest
from app.agent.variety import STYLES, PastQuestion, is_similar, plan_slots
from app.llm.mock_provider import MockProvider


def test_slots_cover_untested_key_points_and_unused_styles_first():
    history = [PastQuestion("q1", "multiple_choice", "recall", 1), PastQuestion("q2", "short_answer", "explain", 2)]
    slots = plan_slots(3, "easy", 4, history, random.Random(1))
    assert sorted(s.key_point for s in slots[:2]) == [3, 4]  # never tested before
    assert {"recall", "explain"}.isdisjoint(s.style for s in slots[:2])
    assert all(s.type in STYLES[s.style][1] for s in slots)


def test_slots_mix_question_types():
    slots = plan_slots(4, "medium", 5, [], random.Random(3))
    assert len({s.style for s in slots}) == 4
    assert len({s.type for s in slots}) >= 2


def test_near_duplicates_are_recognized():
    assert is_similar("What does the Krebs cycle produce?", "What does the Krebs cycle produce in cells?")
    assert is_similar("(9) Which statement about \"Enzymes\" is supported by the document?",
                      "(17) Which statement about \"Enzymes\" is supported by the document?")
    assert not is_similar("What does the Krebs cycle produce?", "Where does glycolysis take place?")


def test_choice_questions_are_shuffled_and_stay_correct():
    def question(slot, kind, options, correct):
        return {"topic_id": 1, "slot": slot, "type": kind, "difficulty": "easy", "question": f"Question {slot} {kind}?",
                "options": options, "correct_option": correct, "reference_answer": "", "section_ids": [1]}

    class Fixed(MockProvider):
        def _generate_questions(self, inputs):
            return {"questions": [question(1, "multiple_choice", ["right", "w1", "w2", "w3"], 0),
                                  question(2, "true_false", ["True", "False"], 1),
                                  question(3, "true_false", ["True", "False", "Maybe"], 0)]}

    request = TopicQuestionRequest(1, "T", "", 3, "easy", None, 0, [], [Excerpt(1, "Page 1", "text")], ["a", "b", "c"])
    tasks = LLMTasks(Fixed(), 0.75, rng=random.Random(0))
    result = {q.slot: q for q in tasks.generate_questions("en", [request], [])}
    assert set(result) == {1, 2}  # a true/false question with three options is refused
    mcq = result[1]
    assert mcq.options[mcq.correct_option] == "right" == mcq.reference_answer
    assert result[2].reference_answer == "False"
    assert all(q.style and q.key_point for q in result.values())


def test_mock_quizzes_do_not_repeat_questions(sample_pdf):
    from fastapi.testclient import TestClient

    from app.main import app

    texts = []
    with TestClient(app) as client:
        with sample_pdf.open("rb") as f:
            doc_id = client.post("/api/documents", files={"file": ("bio.pdf", f, "application/pdf")}).json()["id"]
        for _ in range(3):
            quiz = client.post(f"/api/documents/{doc_id}/quizzes").json()
            texts += [(q["topic_id"], q["question"]) for q in quiz["questions"]]
            assert len({q["type"] for q in quiz["questions"]}) >= 2
            assert client.post(f"/api/quizzes/{quiz['id']}/submit", json={"answers": []}).status_code == 200
    for i, (topic_a, a) in enumerate(texts):
        for topic_b, b in texts[i + 1:]:
            assert not is_similar(a, b, 0.7 if topic_a == topic_b else 0.85), (a, b)
