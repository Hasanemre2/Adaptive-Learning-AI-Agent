"""Claude through the official Anthropic SDK.

Uses structured outputs (``output_format``), so the reply is validated against
the task's Pydantic model by the SDK. On current models a server-side fallback
is enabled: if the model declines a request, the API retries it on a fallback
model within the same call.
"""

import base64

import anthropic
from pydantic import BaseModel

from app.config import Settings
from app.llm.base import LLMError, LLMProvider, LLMRequest

DEFAULT_MODEL = "claude-opus-5-5"
# Models that accept the server-side refusal fallback parameter.
FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
}


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, settings: Settings):
        self.model = settings.llm_model or DEFAULT_MODEL
        self.effort = settings.llm_effort
        # With no key given, the SDK falls back to ANTHROPIC_API_KEY or a saved login.
        self.client = anthropic.Anthropic(
            api_key=settings.llm_api_key or None,
            timeout=settings.llm_timeout_seconds,
            max_retries=2,
        )

    def generate(self, request: LLMRequest) -> BaseModel:
        options = {}
        if self.effort:
            options["output_config"] = {"effort": self.effort}
        if self.model in FALLBACK_MODELS:
            options["betas"] = ["server-side-fallback-2026-07-01"]
            options["fallbacks"] = "default"

        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16_000,
                system=request.system,
                messages=[{"role": "user", "content": _user_content(request)}],
                output_format=request.schema,
                **options,
            )
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"{request.task}: could not reach the Anthropic API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"{request.task}: Anthropic API error {exc.status_code}: {exc.message}") from exc

        if response.stop_reason == "refusal":
            raise LLMError(f"{request.task}: the model declined this request.")
        if response.stop_reason == "max_tokens":
            raise LLMError(f"{request.task}: the reply was cut off (max_tokens reached).")
        if response.parsed_output is None:
            raise LLMError(f"{request.task}: the reply did not match the required format.")
        return response.parsed_output


def _user_content(request: LLMRequest) -> str | list[dict]:
    if not request.images:
        return request.prompt
    parts: list[dict] = []
    for image in request.images:
        data = base64.b64encode(image.jpeg).decode()
        parts.append({"type": "text", "text": f"{image.label}:"})
        parts.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    return [*parts, {"type": "text", "text": request.prompt}]
