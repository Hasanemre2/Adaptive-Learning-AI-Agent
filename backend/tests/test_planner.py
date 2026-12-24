from app.agent.memory import TopicState
from app.agent.planner import diagnostic_plan, plan_from_llm, rule_based_plan
from app.agent.tasks import FocusTopic, ReassessmentPlan


def states():
    return [
        TopicState(1, "Strong", 2, history=[0.9, 1.0]),
        TopicState(2, "Weak", 3, history=[0.2]),
        TopicState(3, "Middling", 2, history=[0.6]),
        TopicState(4, "New", 1),
    ]


def test_mastery_weights_recent_scores_more():
    state = TopicState(1, "t", 2, history=[0.0, 1.0])
    assert state.mastery == 0.6
    assert state.trend == "up"


def test_diagnostic_plan_covers_every_topic():
    plan = diagnostic_plan(states(), num_questions=8, max_per_topic=3)
    assert {t.topic_id for t in plan.topics} == {1, 2, 3, 4}
    assert sum(t.num_questions for t in plan.topics) == 8


def test_rule_based_plan_targets_weakest_topics_first():
    plan = rule_based_plan(states(), num_questions=6, max_per_topic=3, threshold=0.75)
    assert plan.topics[0].topic_id == 2
    assert plan.topics[0].difficulty == "easy"
    assert 1 not in {t.topic_id for t in plan.topics}  # mastered, and no budget left over
    assert sum(t.num_questions for t in plan.topics) == 6


def test_llm_plan_is_validated():
    reply = ReassessmentPlan(
        strategy="focus",
        focus=[
            FocusTopic(topic_id=99, num_questions=2, difficulty="easy", reason="unknown topic"),
            FocusTopic(topic_id=2, num_questions=10, difficulty="easy", reason="weak"),
            FocusTopic(topic_id=2, num_questions=1, difficulty="hard", reason="duplicate"),
        ],
    )
    plan = plan_from_llm(reply, states(), num_questions=8, max_per_topic=3)
    assert [(t.topic_id, t.num_questions) for t in plan.topics] == [(2, 3)]
    assert plan_from_llm(ReassessmentPlan(strategy="", focus=[]), states(), 8, 3) is None
