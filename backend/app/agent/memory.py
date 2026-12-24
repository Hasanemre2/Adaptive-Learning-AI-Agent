"""The agent's memory: what it knows about the student, read from graded answers.

Topic mastery is never stored separately. It is recomputed from the scores of
every completed quiz, so the history in the database is the single source of
truth.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean

from app.agent.variety import PastQuestion
from app.models import Document, Quiz

# How much the latest quiz counts compared with older ones (exponential moving average).
RECENCY_WEIGHT = 0.6


@dataclass
class Mistake:
    question: str
    student_answer: str
    feedback: str


@dataclass
class TopicState:
    topic_id: int
    name: str
    importance: int
    history: list[float] = field(default_factory=list)  # topic score per completed quiz, oldest first

    @property
    def times_assessed(self) -> int:
        return len(self.history)

    @property
    def last_score(self) -> float | None:
        return self.history[-1] if self.history else None

    @property
    def mastery(self) -> float | None:
        if not self.history:
            return None
        value = self.history[0]
        for score in self.history[1:]:
            value = RECENCY_WEIGHT * score + (1 - RECENCY_WEIGHT) * value
        return round(value, 3)

    @property
    def trend(self) -> str:
        if len(self.history) < 2:
            return "new" if not self.history else "flat"
        change = self.history[-1] - self.history[-2]
        return "up" if change > 0.05 else "down" if change < -0.05 else "flat"

    def status(self, threshold: float) -> str:
        if self.mastery is None:
            return "not_assessed"
        return "mastered" if self.mastery >= threshold else "weak"


def topic_scores(quiz: Quiz) -> dict[int, float]:
    """Average score per topic for one graded quiz."""
    scores: dict[int, list[float]] = defaultdict(list)
    for question in quiz.questions:
        if question.score is not None:
            scores[question.topic_id].append(question.score)
    return {topic_id: round(mean(values), 3) for topic_id, values in scores.items()}


def topic_states(document: Document) -> list[TopicState]:
    states = {t.id: TopicState(t.id, t.name, t.importance) for t in document.topics}
    for quiz in document.quizzes:
        if quiz.status != "completed":
            continue
        for topic_id, score in topic_scores(quiz).items():
            if topic_id in states:
                states[topic_id].history.append(score)
    return list(states.values())


def goal_reached(states: list[TopicState], threshold: float) -> bool:
    return bool(states) and all(s.status(threshold) == "mastered" for s in states)


def recent_mistakes(document: Document, topic_id: int, limit: int = 3) -> list[Mistake]:
    mistakes = [
        Mistake(q.text, q.student_answer or "(no answer)", q.feedback or "")
        for quiz in document.quizzes
        if quiz.status == "completed"
        for q in quiz.questions
        if q.topic_id == topic_id and q.score is not None and q.score < 0.8
    ]
    return mistakes[-limit:]


def asked_questions(document: Document) -> list[str]:
    return [q.text for quiz in document.quizzes for q in quiz.questions]


def question_history(document: Document) -> dict[int, list[PastQuestion]]:
    """Every question asked so far, per topic, oldest first: what each one tested."""
    history: dict[int, list[PastQuestion]] = defaultdict(list)
    for quiz in document.quizzes:
        for q in quiz.questions:
            history[q.topic_id].append(PastQuestion(q.text, q.kind, q.style or "", q.key_point))
    return history
