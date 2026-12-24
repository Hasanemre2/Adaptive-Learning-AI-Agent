"""Turn database rows into API responses."""

from collections import defaultdict

from app.agent.memory import goal_reached, topic_scores, topic_states
from app.models import Document, Quiz
from app.schemas import (
    AgentStatusOut,
    PerformanceStatsOut,
    PlanItemOut,
    StatGroupOut,
    TopicScoreOut,
    DocumentListItem,
    DocumentOut,
    QuestionOut,
    QuizOut,
    QuizSummaryOut,
    ReadingReportOut,
    RecommendationOut,
    SectionRef,
    TopicOut,
    TopicResultOut,
)


def section_refs(document: Document, section_ids: list[int]) -> list[SectionRef]:
    sections = document.section_map()
    return [SectionRef(id=i, label=sections[i].label) for i in section_ids if i in sections]


def reading_report(document: Document) -> ReadingReportOut | None:
    report = document.report
    if not report:
        return None
    return ReadingReportOut(
        pages=report["pages"], words=report["words"], tables=report["tables"],
        transcribed_pages=report["transcribed_pages"], warnings=report["warnings"],
        unused_sections=section_refs(document, report["unused_section_ids"]),
    )


def document_list_item(document: Document, threshold: float) -> DocumentListItem:
    states = topic_states(document)
    masteries = [s.mastery or 0.0 for s in states]
    assessed = any(s.mastery is not None for s in states)
    return DocumentListItem(
        id=document.id,
        filename=document.filename,
        file_type=document.file_type,
        status=document.status,
        created_at=document.created_at,
        num_topics=len(states),
        num_quizzes=sum(q.status == "completed" for q in document.quizzes),
        overall_mastery=round(sum(masteries) / len(masteries), 3) if assessed and masteries else None,
        goal_reached=goal_reached(states, threshold),
    )


def document_out(document: Document, threshold: float) -> DocumentOut:
    states = {s.topic_id: s for s in topic_states(document)}
    topics = [
        TopicOut(
            id=t.id,
            name=t.name,
            description=t.description,
            importance=t.importance,
            key_points=t.key_points,
            sections=section_refs(document, t.section_ids),
            status=states[t.id].status(threshold),
            mastery=states[t.id].mastery,
            last_score=states[t.id].last_score,
            times_assessed=states[t.id].times_assessed,
            trend=states[t.id].trend,
            history=states[t.id].history,
        )
        for t in document.topics
    ]
    return DocumentOut(
        id=document.id,
        filename=document.filename,
        file_type=document.file_type,
        status=document.status,
        stage=document.stage,
        error=document.error,
        document_type=document.document_type,
        report=reading_report(document),
        language=document.language,
        summary=document.summary,
        num_sections=len(document.sections),
        created_at=document.created_at,
        topics=topics,
        quizzes=[
            QuizSummaryOut(
                id=q.id, round=q.round, status=q.status, plan_source=q.plan_source, score=q.score,
                num_questions=len(q.questions), created_at=q.created_at,
                topic_scores=[TopicScoreOut(topic_id=tid, score=score) for tid, score in topic_scores(q).items()]
                if q.status == "completed" else [],
            )
            for q in document.quizzes
        ],
        agent=agent_status(document, list(states.values()), threshold),
        stats=performance_stats(document),
    )


def performance_stats(document: Document) -> PerformanceStatsOut:
    graded = [q for quiz in document.quizzes if quiz.status == "completed" for q in quiz.questions
              if q.score is not None]

    def groups(key) -> list[StatGroupOut]:
        scores = defaultdict(list)
        for q in graded:
            if key(q):
                scores[key(q)].append(q.score)
        return [StatGroupOut(key=k, answered=len(v), score=round(sum(v) / len(v), 3)) for k, v in scores.items()]

    return PerformanceStatsOut(
        answered=len(graded),
        score=round(sum(q.score for q in graded) / len(graded), 3) if graded else None,
        by_type=groups(lambda q: q.kind),
        by_difficulty=sorted(groups(lambda q: q.difficulty), key=lambda g: ["easy", "medium", "hard"].index(g.key)
                             if g.key in ("easy", "medium", "hard") else 3),
        by_style=groups(lambda q: q.style),
    )


def agent_status(document: Document, states, threshold: float) -> AgentStatusOut:
    active = next((q.id for q in document.quizzes if q.status == "in_progress"), None)
    mastered = sum(s.status(threshold) == "mastered" for s in states)
    reached = goal_reached(states, threshold)
    if document.status == "processing":
        next_step = "The agent is still reading the document."
    elif document.status == "failed":
        next_step = "The document could not be analyzed."
    elif active is not None:
        next_step = "Finish the quiz in progress."
    elif not any(q.status == "completed" for q in document.quizzes):
        next_step = "Take the diagnostic quiz so the agent can find your strong and weak topics."
    elif reached:
        next_step = "Goal reached. Take a review quiz to keep your knowledge fresh."
    else:
        next_step = "Review the recommended sections, then take the next quiz on your weak topics."
    return AgentStatusOut(
        goal=f"Reach {threshold:.0%} mastery on every topic",
        mastery_threshold=threshold,
        goal_reached=reached,
        mastered_topics=mastered,
        total_topics=len(states),
        next_step=next_step,
        active_quiz_id=active,
    )


def quiz_out(quiz: Quiz, threshold: float) -> QuizOut:
    document = quiz.document
    completed = quiz.status == "completed"
    questions = []
    for q in quiz.questions:
        item = QuestionOut(
            id=q.id, position=q.position, topic_id=q.topic_id, topic_name=q.topic.name,
            type=q.kind, difficulty=q.difficulty, style=q.style, question=q.text, options=q.options,
        )
        if completed:  # answers are hidden until the quiz is submitted
            item = item.model_copy(update={
                "selected_option": q.selected_option, "student_answer": q.student_answer,
                "correct_option": q.correct_option, "reference_answer": q.reference_answer,
                "explanation": q.explanation, "score": q.score, "verdict": q.verdict, "feedback": q.feedback,
                "sections": section_refs(document, q.section_ids),
                "key_point": _key_point(q),
            })
        questions.append(item)

    topic_results = []
    if completed:
        names = {t.id: t.name for t in document.topics}
        topic_results = [
            TopicResultOut(topic_id=tid, name=names.get(tid, "?"), score=score,
                           status="strong" if score >= threshold else "weak")
            for tid, score in sorted(topic_scores(quiz).items(), key=lambda item: -item[1])
        ]

    return QuizOut(
        id=quiz.id,
        document_id=document.id,
        document_name=document.filename,
        round=quiz.round,
        status=quiz.status,
        plan_source=quiz.plan_source,
        strategy=quiz.strategy,
        plan=[PlanItemOut(**item) for item in quiz.plan],
        mastery_threshold=threshold,
        score=quiz.score,
        overall_feedback=quiz.overall_feedback,
        created_at=quiz.created_at,
        completed_at=quiz.completed_at,
        questions=questions,
        topic_results=topic_results,
        recommendations=[
            RecommendationOut(
                topic_id=r["topic_id"], topic_name=r["topic_name"], score=r["score"], priority=r["priority"],
                diagnosis=r["diagnosis"], sections=section_refs(document, r["section_ids"]),
                study_tips=r["study_tips"],
            )
            for r in quiz.recommendations
        ],
    )


def _key_point(question) -> str | None:
    points = question.topic.key_points
    if question.key_point and 0 < question.key_point <= len(points):
        return points[question.key_point - 1]
    return None
