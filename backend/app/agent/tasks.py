"""LLM task functions: one method per step of the agent loop.

``LLMTasks`` holds the general SYSTEM_PROMPT and sends it with every call. Each
method then:
  1. fills its TASK_* template from app/agent/prompts.py,
  2. asks the LLM for JSON matching the Pydantic model defined below,
  3. checks the reply against its input (topic ids, section ids, option count)
     and drops anything that does not fit, so the rest of the app can trust it.
"""

import logging
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

from pydantic import BaseModel

from app.agent import prompts
from app.agent.memory import Mistake, TopicState
from app.agent.variety import CHOICE_TYPES, PastQuestion, QuestionSlot, is_similar, plan_slots
from app.llm.base import LLMError, LLMImage, LLMProvider, LLMRequest

log = logging.getLogger(__name__)

Difficulty = Literal["easy", "medium", "hard"]

# Document text sent per topic when questions are written (see LearningAgent._quiz_excerpts).
QUIZ_EXCERPT_CHARS = 12_000


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass
class Excerpt:
    id: int  # section number
    label: str
    text: str

    def render(self, max_chars: int | None = None) -> str:
        text = self.text
        if max_chars is not None and len(text) > max_chars:
            text = text[:max_chars].rstrip() + " [...truncated]"
        return f"[#{self.id}] {self.label}\n{text}"


@dataclass
class TopicQuestionRequest:
    topic_id: int
    name: str
    description: str
    num_questions: int
    difficulty: Difficulty
    mastery: float | None
    times_assessed: int
    mistakes: list[Mistake]
    excerpts: list[Excerpt]
    key_points: list[str] = field(default_factory=list)
    history: list[PastQuestion] = field(default_factory=list)  # earlier questions of this topic
    slots: list[QuestionSlot] = field(default_factory=list)  # filled by generate_questions


@dataclass
class AnswerToGrade:
    question_id: int
    topic_name: str
    question: str
    reference_answer: str
    student_answer: str
    excerpts: list[Excerpt]


@dataclass
class WeakTopic:
    topic_id: int
    name: str
    score: float
    mistakes: list[Mistake]
    excerpts: list[Excerpt]


# ---------------------------------------------------------------------------
# Outputs (the JSON shapes described in the prompts)
# ---------------------------------------------------------------------------


class PageTranscript(BaseModel):
    page: int
    heading: str | None = None
    text: str


class TranscriptBatch(BaseModel):
    pages: list[PageTranscript]


class TopicDraft(BaseModel):
    name: str
    description: str
    key_points: list[str] = []
    section_ids: list[int]
    importance: int


class DocumentAnalysis(BaseModel):
    language: str
    document_type: str = ""
    summary: str
    topics: list[TopicDraft]


class PartAnalysis(BaseModel):
    summary: str
    topics: list[TopicDraft]


class MergedTopic(BaseModel):
    name: str
    description: str
    key_points: list[str] = []
    importance: int
    candidate_ids: list[int]


class MergedAnalysis(BaseModel):
    language: str
    document_type: str = ""
    summary: str
    topics: list[MergedTopic]


class GeneratedQuestion(BaseModel):
    topic_id: int
    slot: int | None = None  # the Q-number of the slot this question fills
    type: Literal["multiple_choice", "true_false", "short_answer"]
    difficulty: Difficulty
    question: str
    options: list[str] = []
    correct_option: int | None = None
    reference_answer: str
    explanation: str = ""
    section_ids: list[int] = []
    # Set in code from the slot, not by the model
    style: str = ""
    key_point: int | None = None


class QuestionBatch(BaseModel):
    questions: list[GeneratedQuestion]


class AnswerEvaluation(BaseModel):
    question_id: int
    score: float
    feedback: str
    missing_points: list[str] = []


class EvaluationBatch(BaseModel):
    evaluations: list[AnswerEvaluation]


class FocusTopic(BaseModel):
    topic_id: int
    num_questions: int
    difficulty: Difficulty
    reason: str


class ReassessmentPlan(BaseModel):
    focus: list[FocusTopic]
    strategy: str


class TopicRecommendation(BaseModel):
    topic_id: int
    diagnosis: str
    section_ids: list[int]
    study_tips: list[str]


class RevisionPlan(BaseModel):
    recommendations: list[TopicRecommendation]
    overall_feedback: str


# ---------------------------------------------------------------------------
# Task functions
# ---------------------------------------------------------------------------


def _pct(value: float | None) -> str:
    return "not assessed yet" if value is None else f"{value:.0%}"


def _render(excerpts: list[Excerpt]) -> str:
    return "\n\n".join(e.render() for e in excerpts)


def split_into_parts(excerpts: list[Excerpt], max_chars: int, max_parts: int) -> list[list[Excerpt]]:
    """Consecutive excerpts grouped into parts of about ``max_chars``. Nothing is cut off;
    when that would give more than ``max_parts``, the parts get bigger instead."""
    total = sum(len(e.text) for e in excerpts)
    if total <= max_chars:
        return [excerpts]
    count = min(max_parts, -(-total // max_chars))
    parts: list[list[Excerpt]] = [[]]
    done = 0
    for excerpt in excerpts:
        if parts[-1] and len(parts) < count and done + len(excerpt.text) / 2 > total * len(parts) / count:
            parts.append([])
        parts[-1].append(excerpt)
        done += len(excerpt.text)
    return parts


def _valid_topics(topics: list[TopicDraft], valid_ids: set[int]) -> list[TopicDraft]:
    """Drop topics without a name or a real section, and repeated names."""
    result, seen = [], set()
    for topic in topics:
        name = topic.name.strip()
        section_ids = [i for i in dict.fromkeys(topic.section_ids) if i in valid_ids]
        if not name or name.lower() in seen or not section_ids:
            continue
        seen.add(name.lower())
        result.append(topic.model_copy(update={
            "name": name,
            "section_ids": section_ids,
            "key_points": [p.strip() for p in topic.key_points if p.strip()],
            "importance": min(3, max(1, topic.importance)),
        }))
    return result


class LLMTasks:
    def __init__(self, provider: LLMProvider, mastery_threshold: float, rng: random.Random | None = None):
        self.provider = provider
        self.threshold = mastery_threshold
        self.rng = rng or random.Random()
        self.system_prompt = prompts.SYSTEM_PROMPT.substitute(threshold=f"{mastery_threshold:.0%}")

    def _call(self, task: str, prompt: str, schema: type[BaseModel], inputs: dict,
              images: tuple[LLMImage, ...] = ()) -> BaseModel:
        started = time.perf_counter()
        request = LLMRequest(task=task, system=self.system_prompt, prompt=prompt, schema=schema, inputs=inputs,
                             images=images)
        result = self.provider.generate(request)
        log.info("LLM %s via %s/%s took %.1fs", task, self.provider.name, self.provider.model,
                 time.perf_counter() - started)
        return result

    # -- 0. Transcription of scanned pages --------------------------------------

    def transcribe_pages(self, images: dict[int, bytes]) -> dict[int, PageTranscript]:
        """Read scanned pages with the model's vision. ``images``: page number -> JPEG."""
        prompt = prompts.TASK_TRANSCRIBE_PAGES.substitute(pages=", ".join(map(str, images)))
        pictures = tuple(LLMImage(f"Page {number}", jpeg) for number, jpeg in images.items())
        batch: TranscriptBatch = self._call(
            "transcribe_pages", prompt, TranscriptBatch, {"pages": list(images)}, pictures
        )
        return {p.page: p for p in batch.pages if p.page in images}

    # -- 1. Content analysis -------------------------------------------------

    def analyze_document(
        self, filename: str, excerpts: list[Excerpt], *, min_topics: int, max_topics: int,
        max_chars: int, max_parts: int, parallel: int = 1,
    ) -> DocumentAnalysis:
        """Find the key topics. The whole text is always read: a document longer than
        ``max_chars`` is analyzed in parts, whose topics are then merged.
        ``topics`` is empty if the document has nothing to teach."""
        parts = split_into_parts(excerpts, max_chars, max_parts)
        if len(parts) > 1:
            analysis = self._analyze_in_parts(filename, parts, min_topics, max_topics, parallel)
        else:
            prompt = prompts.TASK_ANALYZE_DOCUMENT.substitute(
                min_topics=min_topics, max_topics=max_topics, filename=filename, excerpts=_render(excerpts),
            )
            inputs = {"filename": filename, "sections": [asdict(e) for e in excerpts],
                      "min_topics": min_topics, "max_topics": max_topics}
            analysis = self._call("analyze_document", prompt, DocumentAnalysis, inputs)

        topics = _valid_topics(analysis.topics, {e.id for e in excerpts})
        if analysis.topics and not topics:
            raise LLMError("analyze_document: the model returned no usable topics.")
        return analysis.model_copy(update={
            "topics": topics[:max_topics],
            "language": analysis.language.strip().lower()[:5] or "en",
        })

    def _analyze_in_parts(
        self, filename: str, parts: list[list[Excerpt]], min_topics: int, max_topics: int, parallel: int
    ) -> DocumentAnalysis:
        def analyze(index: int) -> PartAnalysis:
            excerpts = parts[index]
            prompt = prompts.TASK_ANALYZE_PART.substitute(
                part=index + 1, parts=len(parts), max_topics=max_topics, filename=filename, excerpts=_render(excerpts),
            )
            inputs = {"filename": filename, "sections": [asdict(e) for e in excerpts], "max_topics": max_topics}
            return self._call("analyze_part", prompt, PartAnalysis, inputs)

        with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
            results = list(pool.map(analyze, range(len(parts))))

        candidates: dict[int, TopicDraft] = {}
        for part, result in zip(parts, results):
            for topic in _valid_topics(result.topics, {e.id for e in part}):
                candidates[len(candidates) + 1] = topic
        summaries = [r.summary.strip() for r in results if r.summary.strip()]
        if not candidates:
            return DocumentAnalysis(language="", summary=" ".join(summaries), topics=[])

        blocks = [
            "\n".join([f"[{number}] {t.name} (importance {t.importance}): {t.description}",
                       *(f"  - {point}" for point in t.key_points)])
            for number, t in candidates.items()
        ]
        prompt = prompts.TASK_MERGE_TOPICS.substitute(
            min_topics=min_topics, max_topics=max_topics, filename=filename,
            summaries="\n".join(f"- {s}" for s in summaries), candidates="\n".join(blocks),
        )
        inputs = {"summaries": summaries, "max_topics": max_topics,
                  "candidates": [{"id": number, **t.model_dump()} for number, t in candidates.items()]}
        merged: MergedAnalysis = self._call("merge_topics", prompt, MergedAnalysis, inputs)

        # The sections come from the candidates, so the merge cannot lose or invent references.
        topics = []
        for topic in merged.topics:
            sources = [candidates[i] for i in dict.fromkeys(topic.candidate_ids) if i in candidates]
            topics.append(TopicDraft(
                **topic.model_dump(exclude={"candidate_ids"}),
                section_ids=[section_id for source in sources for section_id in source.section_ids],
            ))
        return DocumentAnalysis(language=merged.language, document_type=merged.document_type,
                                summary=merged.summary, topics=topics)

    # -- 2. Question generation ------------------------------------------------

    def generate_questions(
        self, language: str, requests: list[TopicQuestionRequest], asked: list[str]
    ) -> list[GeneratedQuestion]:
        """Questions for every topic. Each requested question first gets a slot (type, style,
        key point; see app/agent/variety.py). Unusable or repeated questions are dropped and
        asked for once more."""
        requests = [
            replace(r, slots=plan_slots(r.num_questions, r.difficulty, len(r.key_points), r.history, self.rng))
            for r in requests
        ]
        questions = self._generate_batch(language, requests, asked)
        filled = {(q.topic_id, q.slot) for q in questions}
        missing = []
        for r in requests:
            open_slots = [slot for slot in r.slots if (r.topic_id, slot.number) not in filled]
            if open_slots:
                missing.append(replace(r, num_questions=len(open_slots), slots=open_slots))
        if missing:
            log.info("Asking again for %d missing question(s)", sum(r.num_questions for r in missing))
            try:
                questions += self._generate_batch(language, missing, asked, batch_questions=questions)
            except LLMError:
                if not questions:
                    raise
                log.warning("Could not replace the missing questions; using the %d valid ones", len(questions))
        order = {r.topic_id: i for i, r in enumerate(requests)}
        return sorted(questions, key=lambda q: (order[q.topic_id], q.slot or 0))

    def _generate_batch(
        self, language: str, requests: list[TopicQuestionRequest], asked: list[str],
        batch_questions: list[GeneratedQuestion] = (),
    ) -> list[GeneratedQuestion]:
        blocks = []
        for r in requests:
            lines = [
                f"### Topic {r.topic_id}: {r.name}",
                f"Scope: {r.description}",
                f"Difficulty: {r.difficulty}",
                f"Student mastery: {_pct(r.mastery)} after {r.times_assessed} assessment(s)",
            ]
            if r.key_points:
                lines.append("Key points of the topic:")
                lines += [f"{i}. {point}" for i, point in enumerate(r.key_points, start=1)]
            lines.append(f"Write exactly these {len(r.slots)} question(s) (slot = the Q number):")
            lines += [slot.render(r.key_points) for slot in r.slots]
            if r.mistakes:
                lines.append("Previous mistakes (target the misunderstanding behind them from a new angle):")
                lines += [
                    f'- Q: {m.question} | Student answered: "{m.student_answer}" | Feedback: {m.feedback}'
                    for m in r.mistakes
                ]
            if r.history:
                lines.append("Already asked on this topic (do not repeat, reword or reuse their scenario):")
                lines += [f"- {p.text}" for p in r.history[-15:]]
            lines.append("Excerpts:")
            lines += [e.render(QUIZ_EXCERPT_CHARS) for e in r.excerpts]
            blocks.append("\n".join(lines))

        topic_asked = {p.text for r in requests for p in r.history}
        prompt = prompts.TASK_GENERATE_QUESTIONS.substitute(
            language=language,
            topics="\n\n".join(blocks),
            asked="\n".join(f"- {q}" for q in asked[-30:] if q not in topic_asked) or "(none)",
        )
        inputs = {"language": language, "topics": [asdict(r) for r in requests], "asked": asked}
        batch: QuestionBatch = self._call("generate_questions", prompt, QuestionBatch, inputs)

        by_topic = {r.topic_id: r for r in requests}
        # Repeats: a question may not resemble an earlier one of its topic, or one of this quiz;
        # questions of other topics only count when they are almost the same. A topic whose
        # content is used up therefore gets fewer questions rather than repeated ones.
        same_topic, other = 0.7, 0.85
        topic_texts = {r.topic_id: [p.text for p in r.history] + [x.question for x in batch_questions
                                                                  if x.topic_id == r.topic_id] for r in requests}
        quiz_texts = [x.question for x in batch_questions]
        questions: list[GeneratedQuestion] = []
        for q in batch.questions:
            request = by_topic.get(q.topic_id)
            if request is None or not q.question.strip():
                continue
            slot = self._slot_for(q, request, {x.slot for x in questions if x.topic_id == q.topic_id})
            if slot is None:
                continue  # more questions than requested
            near = topic_texts[q.topic_id] + quiz_texts + [x.question for x in questions]
            if any(is_similar(q.question, t, same_topic) for t in near) or \
                    any(is_similar(q.question, t, other) for t in asked):
                log.info("Dropped a repeated question: %s", q.question[:80])
                continue
            q = self._checked(q, slot)
            if q is None:
                continue
            topic_section_ids = [e.id for e in request.excerpts]
            section_ids = [i for i in q.section_ids if i in topic_section_ids] or topic_section_ids[:1]
            # The difficulty is the agent's decision (planner), not the model's.
            questions.append(q.model_copy(update={"section_ids": section_ids, "question": q.question.strip(),
                                                  "difficulty": request.difficulty}))
        return questions

    @staticmethod
    def _slot_for(q: GeneratedQuestion, request: TopicQuestionRequest, taken: set) -> QuestionSlot | None:
        """The slot a question fills: the one it names, else the first free one of its type."""
        free = [s for s in request.slots if s.number not in taken]
        named = next((s for s in free if s.number == q.slot), None)
        return named or next((s for s in free if s.type == q.type), None) or (free[0] if free else None)

    def _checked(self, q: GeneratedQuestion, slot: QuestionSlot) -> GeneratedQuestion | None:
        """Normalize a question to its type; None if it cannot be graded."""
        update = {"slot": slot.number, "style": slot.style, "key_point": slot.key_point}
        if q.type in CHOICE_TYPES:
            options = [o.strip() for o in q.options]
            expected = 2 if q.type == "true_false" else 4
            # Empty or repeated options would make the marked answer ambiguous.
            if not 2 <= len(options) <= expected or not all(options):
                return None
            if len({o.lower() for o in options}) < len(options):
                return None
            if q.correct_option is None or not 0 <= q.correct_option < len(options):
                return None
            correct = options[q.correct_option]
            if q.type == "multiple_choice":
                # Models tend to put the right answer in the same place; shuffle it.
                self.rng.shuffle(options)
            update |= {"options": options, "correct_option": options.index(correct), "reference_answer": correct}
        elif not q.reference_answer.strip():
            return None
        else:
            update |= {"options": [], "correct_option": None}
        return q.model_copy(update=update)

    # -- 3. Answer evaluation --------------------------------------------------

    def evaluate_answers(self, language: str, items: list[AnswerToGrade]) -> dict[int, AnswerEvaluation]:
        blocks = []
        for item in items:
            blocks.append("\n".join([
                f"### Question {item.question_id} (topic: {item.topic_name})",
                f"Question: {item.question}",
                f"Reference answer: {item.reference_answer}",
                "Relevant excerpts:",
                *[e.render(4_000) for e in item.excerpts],
                f'Student answer: """{item.student_answer}"""',
            ]))
        prompt = prompts.TASK_EVALUATE_ANSWERS.substitute(language=language, items="\n\n".join(blocks))
        inputs = {"language": language, "items": [asdict(i) for i in items]}
        batch: EvaluationBatch = self._call("evaluate_answers", prompt, EvaluationBatch, inputs)

        wanted = {item.question_id for item in items}
        return {
            e.question_id: e.model_copy(update={"score": round(min(1.0, max(0.0, e.score)), 2)})
            for e in batch.evaluations
            if e.question_id in wanted
        }

    # -- 4. Decision making: what to reassess ----------------------------------

    def plan_reassessment(
        self, language: str, round_number: int, states: list[TopicState], *, num_questions: int, max_per_topic: int
    ) -> ReassessmentPlan:
        header = "topic_id | name | importance | mastery | last score | times assessed | trend"
        rows = [
            f"{s.topic_id} | {s.name} | {s.importance} | {_pct(s.mastery)} | {_pct(s.last_score)} | "
            f"{s.times_assessed} | {s.trend}"
            for s in states
        ]
        prompt = prompts.TASK_PLAN_REASSESSMENT.substitute(
            threshold=f"{self.threshold:.0%}",
            num_questions=num_questions,
            max_per_topic=max_per_topic,
            language=language,
            round=round_number,
            table="\n".join([header, *rows]),
        )
        inputs = {
            "topics": [
                {"topic_id": s.topic_id, "name": s.name, "importance": s.importance,
                 "mastery": s.mastery, "times_assessed": s.times_assessed, "trend": s.trend}
                for s in states
            ],
            "num_questions": num_questions,
            "max_per_topic": max_per_topic,
            "threshold": self.threshold,
        }
        return self._call("plan_reassessment", prompt, ReassessmentPlan, inputs)

    # -- 5. Revision recommendations -------------------------------------------

    def recommend_revision(
        self, language: str, round_number: int, weak: list[WeakTopic], strong_topics: list[str]
    ) -> RevisionPlan:
        blocks = []
        for topic in weak:
            lines = [f"### Topic {topic.topic_id}: {topic.name} (score in this quiz: {topic.score:.0%})", "Mistakes:"]
            lines += [
                f'- Q: {m.question} | Student answered: "{m.student_answer}" | Feedback: {m.feedback}'
                for m in topic.mistakes
            ] or ["- (none recorded)"]
            lines.append("Excerpts:")
            lines += [e.render(2_500) for e in topic.excerpts]
            blocks.append("\n".join(lines))

        prompt = prompts.TASK_RECOMMEND_REVISION.substitute(
            round=round_number,
            strong_topics=", ".join(strong_topics) or "(none)",
            language=language,
            topics="\n\n".join(blocks) or "(none)",
        )
        inputs = {"topics": [asdict(t) for t in weak], "strong_topics": strong_topics}
        plan: RevisionPlan = self._call("recommend_revision", prompt, RevisionPlan, inputs)

        allowed = {t.topic_id: {e.id for e in t.excerpts} for t in weak}
        recommendations = [
            r.model_copy(update={"section_ids": [i for i in r.section_ids if i in allowed[r.topic_id]][:3]})
            for r in plan.recommendations
            if r.topic_id in allowed
        ]
        return plan.model_copy(update={"recommendations": recommendations})
