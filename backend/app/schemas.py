"""Request and response models of the HTTP API."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel

# SQLite returns times without a zone. They are UTC; say so, or browsers show them as local time.
UTCDatetime = Annotated[datetime, AfterValidator(lambda d: d if d.tzinfo else d.replace(tzinfo=UTC))]


class SectionRef(BaseModel):
    id: int
    label: str


class SectionOut(SectionRef):
    text: str


class TopicOut(BaseModel):
    id: int
    name: str
    description: str
    importance: int
    key_points: list[str]
    sections: list[SectionRef]
    status: str  # "not_assessed" | "weak" | "mastered"
    mastery: float | None
    last_score: float | None
    times_assessed: int
    trend: str  # "new" | "up" | "down" | "flat"
    history: list[float]


class TopicScoreOut(BaseModel):
    topic_id: int
    score: float


class QuizSummaryOut(BaseModel):
    id: int
    round: int
    status: str
    plan_source: str
    score: float | None
    num_questions: int
    created_at: UTCDatetime
    topic_scores: list[TopicScoreOut]  # completed quizzes only


class StatGroupOut(BaseModel):
    key: str  # a question type, difficulty or style
    answered: int
    score: float


class PerformanceStatsOut(BaseModel):
    """Performance over every graded question of the document."""

    answered: int
    score: float | None
    by_type: list[StatGroupOut]
    by_difficulty: list[StatGroupOut]
    by_style: list[StatGroupOut]


class AgentStatusOut(BaseModel):
    goal: str
    mastery_threshold: float
    goal_reached: bool
    mastered_topics: int
    total_topics: int
    next_step: str
    active_quiz_id: int | None


class DocumentListItem(BaseModel):
    id: int
    filename: str
    file_type: str
    status: str  # "processing" | "ready" | "failed"
    created_at: UTCDatetime
    num_topics: int
    num_quizzes: int
    overall_mastery: float | None
    goal_reached: bool


class ReadingReportOut(BaseModel):
    pages: int | None  # None for DOCX
    words: int
    tables: int
    transcribed_pages: list[int]  # scanned pages read with the model's vision
    unused_sections: list[SectionRef]  # not part of any topic
    warnings: list[str]


class DocumentOut(BaseModel):
    id: int
    filename: str
    file_type: str
    status: str  # "processing" | "ready" | "failed"
    stage: str  # while processing: "reading" | "transcribing" | "analyzing"
    error: str  # why it failed
    document_type: str
    report: ReadingReportOut | None  # None until ready, and for documents from older versions
    language: str
    summary: str
    num_sections: int
    created_at: UTCDatetime
    topics: list[TopicOut]
    quizzes: list[QuizSummaryOut]
    agent: AgentStatusOut
    stats: PerformanceStatsOut


class QuestionOut(BaseModel):
    id: int
    position: int
    topic_id: int
    topic_name: str
    type: str  # "multiple_choice" | "true_false" | "short_answer"
    difficulty: str
    style: str  # what kind of thinking the question tests (app/agent/variety.py)
    question: str
    options: list[str]
    # Only filled once the quiz is completed
    selected_option: int | None = None
    student_answer: str | None = None
    correct_option: int | None = None
    reference_answer: str | None = None
    explanation: str | None = None
    score: float | None = None
    verdict: str | None = None
    feedback: str | None = None
    key_point: str | None = None  # the key point of the topic this question tested
    sections: list[SectionRef] = []


class TopicResultOut(BaseModel):
    topic_id: int
    name: str
    score: float
    status: str  # "strong" | "weak"


class RecommendationOut(BaseModel):
    topic_id: int
    topic_name: str
    score: float
    priority: str
    diagnosis: str
    sections: list[SectionRef]
    study_tips: list[str]


class PlanItemOut(BaseModel):
    """One line of the agent's decision for a quiz."""

    topic_id: int
    topic_name: str
    num_questions: int
    difficulty: str
    reason: str
    mastery: float | None  # before this quiz


class QuizOut(BaseModel):
    id: int
    document_id: int
    document_name: str
    round: int
    status: str
    plan_source: str
    strategy: str
    plan: list[PlanItemOut]
    mastery_threshold: float
    score: float | None
    overall_feedback: str
    created_at: UTCDatetime
    completed_at: UTCDatetime | None
    questions: list[QuestionOut]
    topic_results: list[TopicResultOut]
    recommendations: list[RecommendationOut]


class AnswerIn(BaseModel):
    question_id: int
    answer: str = ""  # short-answer text
    selected_option: int | None = None  # multiple-choice option index


class SubmitQuizIn(BaseModel):
    answers: list[AnswerIn]
