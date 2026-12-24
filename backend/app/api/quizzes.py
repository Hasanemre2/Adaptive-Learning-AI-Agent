from fastapi import APIRouter, Depends

from app.agent.agent import LearningAgent, StudentAnswer
from app.api.deps import get_agent, get_quiz_or_404
from app.api.serializers import quiz_out
from app.config import Settings, get_settings
from app.models import Quiz
from app.schemas import QuizOut, SubmitQuizIn

router = APIRouter(prefix="/api/quizzes", tags=["quizzes"])


@router.get("/{quiz_id}", response_model=QuizOut)
def get_quiz(quiz: Quiz = Depends(get_quiz_or_404), settings: Settings = Depends(get_settings)):
    return quiz_out(quiz, settings.mastery_threshold)


@router.post("/{quiz_id}/submit", response_model=QuizOut)
def submit_quiz(
    body: SubmitQuizIn,
    quiz: Quiz = Depends(get_quiz_or_404),
    agent: LearningAgent = Depends(get_agent),
    settings: Settings = Depends(get_settings),
):
    """Answer evaluation -> weak topic detection -> revision recommendations."""
    answers = {a.question_id: StudentAnswer(a.answer, a.selected_option) for a in body.answers}
    quiz = agent.submit_quiz(quiz, answers)
    return quiz_out(quiz, settings.mastery_threshold)
