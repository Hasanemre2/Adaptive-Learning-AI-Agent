"""Quiz plans: which topics the next quiz covers, how many questions, how hard.

* Round 1 is a diagnostic quiz across all topics (no history to decide from yet).
* Later rounds are decided by the LLM (``plan_reassessment``). Its reply is
  checked here; if it is unusable, ``rule_based_plan`` applies the same policy
  deterministically, so the agent always has a valid decision.
"""

from dataclasses import dataclass

from app.agent.memory import TopicState
from app.agent.tasks import ReassessmentPlan


@dataclass
class PlannedTopic:
    topic_id: int
    num_questions: int
    difficulty: str
    reason: str


@dataclass
class QuizPlan:
    source: str  # "diagnostic" | "llm" | "rules"
    strategy: str
    topics: list[PlannedTopic]


def difficulty_for(state: TopicState) -> str:
    if state.mastery is None:
        return "medium"
    if state.mastery < 0.4:
        return "easy"
    if state.mastery < 0.7:
        return "medium"
    return "hard"


def _allocate(states: list[TopicState], total: int, cap: int) -> dict[int, int]:
    """Spread ``total`` questions over topics in priority order, at most ``cap`` each."""
    counts = {s.topic_id: 0 for s in states}
    remaining = total
    while remaining > 0 and any(c < cap for c in counts.values()):
        for state in states:
            if remaining == 0:
                break
            if counts[state.topic_id] < cap:
                counts[state.topic_id] += 1
                remaining -= 1
    return {topic_id: n for topic_id, n in counts.items() if n > 0}


def diagnostic_plan(states: list[TopicState], num_questions: int, max_per_topic: int) -> QuizPlan:
    by_importance = sorted(states, key=lambda s: -s.importance)  # stable: keeps document order
    counts = _allocate(by_importance, num_questions, max_per_topic)
    topics = [
        PlannedTopic(s.topic_id, counts[s.topic_id], "medium", "First assessment of this topic.")
        for s in states
        if s.topic_id in counts
    ]
    return QuizPlan(
        source="diagnostic",
        strategy="Diagnostic quiz: a first check across the document's topics to find your strong and weak areas.",
        topics=topics,
    )


def _priority(state: TopicState, threshold: float) -> float:
    gap = 0.5 if state.mastery is None else max(0.0, threshold - state.mastery)
    if state.trend == "down":
        gap += 0.15
    return gap * (1 + 0.25 * (state.importance - 1))


def rule_based_plan(states: list[TopicState], num_questions: int, max_per_topic: int, threshold: float) -> QuizPlan:
    needs_work = [
        s for s in states
        if s.mastery is None or s.mastery < threshold or s.trend == "down"
    ]
    if not needs_work:
        review = sorted(states, key=lambda s: s.mastery or 0)
        counts = _allocate(review, num_questions, max_per_topic)
        return QuizPlan(
            source="rules",
            strategy="All topics have reached the goal. This review quiz uses harder questions to confirm it.",
            topics=[PlannedTopic(s.topic_id, counts[s.topic_id], "hard", "Review of a mastered topic.")
                    for s in review if s.topic_id in counts],
        )

    needs_work.sort(key=lambda s: _priority(s, threshold), reverse=True)
    counts = _allocate(needs_work, num_questions, max_per_topic)
    topics = [
        PlannedTopic(
            s.topic_id,
            counts[s.topic_id],
            difficulty_for(s),
            "Not assessed yet." if s.mastery is None else f"Mastery {s.mastery:.0%} is below the {threshold:.0%} goal.",
        )
        for s in needs_work
        if s.topic_id in counts
    ]
    leftover = num_questions - sum(counts.values())
    needs_work_ids = {s.topic_id for s in needs_work}
    mastered = sorted((s for s in states if s.topic_id not in needs_work_ids), key=lambda s: s.mastery or 0)
    if leftover > 0 and mastered:
        topics.append(PlannedTopic(mastered[0].topic_id, min(leftover, max_per_topic), "hard",
                                   "Retention check on a mastered topic."))
    names = ", ".join(s.name for s in needs_work if s.topic_id in counts)
    return QuizPlan(source="rules", strategy=f"This quiz focuses on the topics that still need work: {names}.",
                    topics=topics)


def plan_from_llm(
    reply: ReassessmentPlan, states: list[TopicState], num_questions: int, max_per_topic: int
) -> QuizPlan | None:
    """Keep the valid part of the LLM's decision; None if nothing usable is left."""
    known = {s.topic_id for s in states}
    topics, used, budget = [], set(), num_questions
    for focus in reply.focus:
        if focus.topic_id not in known or focus.topic_id in used or budget <= 0:
            continue
        count = min(max(1, focus.num_questions), max_per_topic, budget)
        topics.append(PlannedTopic(focus.topic_id, count, focus.difficulty, focus.reason.strip()))
        used.add(focus.topic_id)
        budget -= count
    if not topics:
        return None
    return QuizPlan(source="llm", strategy=reply.strategy.strip(), topics=topics)
