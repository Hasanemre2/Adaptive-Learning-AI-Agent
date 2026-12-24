"""The goal-based Adaptive Learning Agent.

Goal:   every topic of a document reaches mastery >= MASTERY_THRESHOLD.
Memory: graded answers of past quizzes (app/agent/memory.py).
Cycle:  perceive (topic states) -> goal test -> decide (which topics, how hard)
        -> act (generate a quiz) -> evaluate answers -> recommend revision.

    Document Upload -> Content Analysis        app/agent/ingestion.py
    Question Generation / Reassessment         start_quiz()
    Answer Evaluation -> Weak Topic Detection
    -> Revision                                submit_quiz()
"""

import logging
import threading
from dataclasses import dataclass
from statistics import mean

from sqlalchemy.orm import Session

from app.agent import planner
from app.agent.memory import (
    Mistake, asked_questions, question_history, recent_mistakes, topic_scores, topic_states,
)
from app.agent.variety import CHOICE_TYPES
from app.agent.tasks import QUIZ_EXCERPT_CHARS, AnswerToGrade, Excerpt, LLMTasks, TopicQuestionRequest, WeakTopic
from app.config import Settings
from app.llm.base import LLMError
from app.models import Document, Question, Quiz, Topic, utcnow

log = logging.getLogger(__name__)

MAX_REVISION_SECTIONS = 8  # per weak topic, sent along when asking for revision advice

# Work in progress ("grade", quiz id) / ("start", document id): a second click on the same
# quiz or document is refused with a clear message instead of racing the first one.
_busy: set[tuple[str, int]] = set()
_busy_lock = threading.Lock()


class _Busy:
    def __init__(self, key: tuple[str, int], message: str):
        self.key, self.message = key, message

    def __enter__(self):
        with _busy_lock:
            if self.key in _busy:
                raise AgentError(self.message)
            _busy.add(self.key)

    def __exit__(self, *_exc):
        with _busy_lock:
            _busy.discard(self.key)


class AgentError(Exception):
    """A request the agent cannot carry out; the message is shown to the user."""


@dataclass
class StudentAnswer:
    text: str = ""
    selected_option: int | None = None


def priority_for(score: float) -> str:
    return "high" if score < 0.4 else "medium" if score < 0.6 else "low"


class LearningAgent:
    def __init__(self, db: Session, llm: LLMTasks, settings: Settings):
        self.db = db
        self.llm = llm
        self.settings = settings

    # ------------------------------------------------------------------
    # Question generation (round 1) and reassessment (round 2+)
    # ------------------------------------------------------------------

    def start_quiz(self, document: Document) -> Quiz:
        if document.status != "ready":
            raise AgentError("The document has not been analyzed yet.")
        active = next((q for q in document.quizzes if q.status == "in_progress"), None)
        if active is not None:
            return active
        with _Busy(("start", document.id), "The agent is already preparing a quiz for this document. Please wait."):
            return self._create_quiz(document)

    def _create_quiz(self, document: Document) -> Quiz:
        states = topic_states(document)
        round_number = sum(q.status == "completed" for q in document.quizzes) + 1
        plan = self.decide(document, states, round_number)

        topics = {t.id: t for t in document.topics}
        state_by_id = {s.topic_id: s for s in states}
        history = question_history(document)
        requests = [
            TopicQuestionRequest(
                topic_id=p.topic_id,
                name=topics[p.topic_id].name,
                description=topics[p.topic_id].description,
                num_questions=p.num_questions,
                difficulty=p.difficulty,
                mastery=state_by_id[p.topic_id].mastery,
                times_assessed=state_by_id[p.topic_id].times_assessed,
                mistakes=recent_mistakes(document, p.topic_id),
                excerpts=self._quiz_excerpts(document, topics[p.topic_id], state_by_id[p.topic_id].times_assessed),
                key_points=topics[p.topic_id].key_points,
                history=history.get(p.topic_id, []),
            )
            for p in plan.topics
        ]
        generated = self.llm.generate_questions(document.language, requests, asked_questions(document))
        if not generated:
            raise AgentError("The model did not return any usable questions. Please try again.")

        quiz = Quiz(
            document=document, round=round_number, plan_source=plan.source, strategy=plan.strategy,
            plan=[
                {"topic_id": p.topic_id, "topic_name": topics[p.topic_id].name, "num_questions": p.num_questions,
                 "difficulty": p.difficulty, "reason": p.reason,
                 "mastery": state_by_id[p.topic_id].mastery}
                for p in plan.topics
            ],
        )
        quiz.questions = [
            Question(
                topic_id=q.topic_id, position=i, kind=q.type, difficulty=q.difficulty, text=q.question.strip(),
                options=q.options, correct_option=q.correct_option, reference_answer=q.reference_answer.strip(),
                explanation=q.explanation.strip(), section_ids=q.section_ids, style=q.style, key_point=q.key_point,
            )
            for i, q in enumerate(generated, start=1)
        ]
        self.db.add(quiz)
        self.db.commit()
        return quiz

    def decide(self, document: Document, states, round_number: int) -> planner.QuizPlan:
        """The agent's decision: which topics to (re)assess, how many questions, how hard."""
        n, cap = self.settings.questions_per_quiz, self.settings.max_questions_per_topic
        if all(s.times_assessed == 0 for s in states):
            return planner.diagnostic_plan(states, n, cap)
        try:
            reply = self.llm.plan_reassessment(
                document.language, round_number, states, num_questions=n, max_per_topic=cap
            )
            plan = planner.plan_from_llm(reply, states, n, cap)
            if plan is not None:
                return plan
            log.warning("LLM plan had no usable topics; falling back to rules")
        except LLMError as exc:
            log.warning("LLM planning failed (%s); falling back to rules", exc)
        return planner.rule_based_plan(states, n, cap, self.settings.mastery_threshold)

    # ------------------------------------------------------------------
    # Answer evaluation -> weak topic detection -> revision
    # ------------------------------------------------------------------

    def submit_quiz(self, quiz: Quiz, answers: dict[int, StudentAnswer]) -> Quiz:
        if quiz.status == "completed":
            raise AgentError("This quiz has already been submitted.")
        with _Busy(("grade", quiz.id), "This quiz is already being graded. Please wait a moment."):
            return self._submit(quiz, answers)

    def _submit(self, quiz: Quiz, answers: dict[int, StudentAnswer]) -> Quiz:
        try:
            # The LLM calls take a while. no_autoflush keeps every change in memory until the
            # commit, so the database is not locked for other documents and quizzes meanwhile.
            with self.db.no_autoflush:
                self._grade(quiz, answers)
                scores = topic_scores(quiz)
                quiz.score = round(mean(q.score for q in quiz.questions), 3)
                self._write_revision_plan(quiz, scores)
                quiz.status = "completed"
                quiz.completed_at = utcnow()
            self.db.commit()
        except Exception:
            self.db.rollback()  # keep the quiz open so the student can retry
            raise
        return quiz

    def _grade(self, quiz: Quiz, answers: dict[int, StudentAnswer]) -> None:
        to_grade: list[Question] = []
        for q in quiz.questions:
            answer = answers.get(q.id, StudentAnswer())
            if q.kind in CHOICE_TYPES:
                selected = answer.selected_option
                if selected is not None and not 0 <= selected < len(q.options):
                    selected = None
                q.selected_option = selected
                q.student_answer = q.options[selected] if selected is not None else ""
                correct = selected is not None and selected == q.correct_option
                q.score = 1.0 if correct else 0.0
                if correct:
                    q.feedback = "Correct."
                elif selected is None:
                    q.feedback = f"No answer given. The correct answer is: {q.reference_answer}"
                else:
                    q.feedback = f"Not quite. The correct answer is: {q.reference_answer}"
            else:
                q.student_answer = answer.text.strip()
                if not q.student_answer:
                    q.score, q.feedback = 0.0, "No answer given."
                else:
                    to_grade.append(q)

        if not to_grade:
            return
        document = quiz.document
        evaluations = self.llm.evaluate_answers(document.language, [
            AnswerToGrade(
                question_id=q.id, topic_name=q.topic.name, question=q.text, reference_answer=q.reference_answer,
                student_answer=q.student_answer, excerpts=self._excerpts(document, q.section_ids[:2]),
            )
            for q in to_grade
        ])
        missing = [q.position for q in to_grade if q.id not in evaluations]
        if missing:
            raise AgentError(f"Grading was incomplete (questions {missing}). Please submit again.")
        for q in to_grade:
            evaluation = evaluations[q.id]
            q.score = evaluation.score
            q.feedback = evaluation.feedback.strip()

    def _write_revision_plan(self, quiz: Quiz, scores: dict[int, float]) -> None:
        document = quiz.document
        topics = {t.id: t for t in document.topics}
        threshold = self.settings.mastery_threshold
        weak_ids = sorted((tid for tid, s in scores.items() if s < threshold), key=lambda tid: scores[tid])
        strong = [topics[tid].name for tid, s in scores.items() if s >= threshold]

        # Sections behind the wrong answers first, then the topic's most relevant ones.
        reading = {}
        for tid in weak_ids:
            missed = [i for q in quiz.questions if q.topic_id == tid and q.score < 0.8 for i in q.section_ids]
            reading[tid] = list(dict.fromkeys(missed + topics[tid].section_ids))[:MAX_REVISION_SECTIONS]

        weak = [
            WeakTopic(
                topic_id=tid,
                name=topics[tid].name,
                score=scores[tid],
                mistakes=[Mistake(q.text, q.student_answer or "(no answer)", q.feedback or "")
                          for q in quiz.questions if q.topic_id == tid and q.score < 0.8],
                excerpts=self._excerpts(document, reading[tid]),
            )
            for tid in weak_ids
        ]
        try:
            if not weak:  # nothing to revise: no need to wait for the model
                raise LLMError("no weak topics")
            plan = self.llm.recommend_revision(document.language, quiz.round, weak, strong)
            advice = {r.topic_id: r for r in plan.recommendations}
            quiz.overall_feedback = plan.overall_feedback.strip()
        except LLMError as exc:
            # Grading already succeeded; still give page references without the LLM's advice.
            if weak:
                log.warning("Revision recommendations failed: %s", exc)
            advice = {}
            quiz.overall_feedback = (
                f"You scored {quiz.score:.0%}. Review the sections listed for your weak topics, "
                "then take the next quiz." if weak else
                f"You scored {quiz.score:.0%} and every topic in this quiz met the goal. Well done!"
            )

        recommendations = []
        for topic in weak:
            tip = advice.get(topic.topic_id)
            recommendations.append({
                "topic_id": topic.topic_id,
                "topic_name": topic.name,
                "score": topic.score,
                "priority": priority_for(topic.score),
                "diagnosis": tip.diagnosis.strip() if tip else f"You scored {topic.score:.0%} on this topic.",
                "section_ids": (tip.section_ids if tip else []) or reading[topic.topic_id][:3],
                "study_tips": tip.study_tips if tip else [],
            })
        quiz.recommendations = recommendations

    # ------------------------------------------------------------------

    @staticmethod
    def _excerpts(document: Document, section_ids: list[int]) -> list[Excerpt]:
        sections = document.section_map()
        return [Excerpt(i, sections[i].label, sections[i].text) for i in section_ids if i in sections]

    @classmethod
    def _quiz_excerpts(cls, document: Document, topic: Topic, times_assessed: int) -> list[Excerpt]:
        """The topic's text for writing questions. If it is too long for one request, each
        assessment uses the next group of sections, so later quizzes reach the whole topic."""
        groups: list[list[Excerpt]] = [[]]
        size = 0
        for excerpt in cls._excerpts(document, topic.section_ids):
            if groups[-1] and size + len(excerpt.text) > QUIZ_EXCERPT_CHARS:
                groups.append([])
                size = 0
            groups[-1].append(excerpt)
            size += len(excerpt.text)
        return groups[times_assessed % len(groups)]
