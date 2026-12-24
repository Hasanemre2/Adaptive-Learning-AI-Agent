"""Application settings, read from environment variables or backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # --- LLM -----------------------------------------------------------------
    # mock      : offline fake responses, no API key needed (for development)
    # openai    : any OpenAI-compatible API (OpenAI, OpenRouter, Groq, Gemini, Ollama, ...)
    # anthropic : Claude through the Anthropic SDK
    llm_provider: Literal["mock", "openai", "anthropic"] = "mock"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""  # only for openai-compatible providers
    llm_fallback_model: str = ""  # openai only: used when the main model times out or is overloaded
    llm_json_mode: bool = True  # send response_format=json_object (openai only)
    llm_effort: str = "medium"  # anthropic only: low | medium | high | xhigh | max
    llm_timeout_seconds: float = 120
    llm_parallel_calls: int = 3  # requests sent at once while analyzing a long document

    # --- Agent ---------------------------------------------------------------
    mastery_threshold: float = 0.75  # the goal: every topic at or above this
    questions_per_quiz: int = 8
    max_questions_per_topic: int = 3
    min_topics: int = 3
    max_topics: int = 8

    # --- Document processing ---------------------------------------------------
    max_context_chars: int = 60_000  # longer documents are analyzed in parts of about this size
    max_analysis_parts: int = 12  # very long documents get bigger parts instead of more of them
    max_pages: int = 1_000
    max_transcribed_pages: int = 30  # scanned pages read with the vision model, per document
    min_words: int = 30  # less text than this is not enough to quiz on

    # --- App -----------------------------------------------------------------
    data_dir: Path = BACKEND_DIR / "data"
    max_upload_mb: int = 25
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'app.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
