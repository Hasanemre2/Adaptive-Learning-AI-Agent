"""LLM providers behind one interface. Pick one with LLM_PROVIDER in backend/.env."""

from app.config import Settings
from app.llm.base import LLMError, LLMImage, LLMProvider, LLMRequest

__all__ = ["LLMError", "LLMImage", "LLMProvider", "LLMRequest", "create_provider"]


def create_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "openai":
        from app.llm.openai_provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider(settings)
    if settings.llm_provider == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings)
    from app.llm.mock_provider import MockProvider

    return MockProvider()
