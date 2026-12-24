"""Any OpenAI-compatible chat completions API.

Works with OpenAI, OpenRouter, Groq, DeepSeek, Together, Google Gemini's
OpenAI endpoint, and local servers such as Ollama or LM Studio: set
LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in backend/.env.
"""

import base64
import logging
import re
import time

import openai
from pydantic import BaseModel

from app.config import Settings
from app.llm.base import LLMError, LLMProvider, LLMRequest, parse_json_reply

log = logging.getLogger(__name__)

MAX_RATE_LIMIT_WAIT = 90  # seconds; a longer wait means a daily quota, so fail at once
MAX_ATTEMPTS = 2  # one retry with the validation error shown to the model


class OpenAICompatibleProvider(LLMProvider):
    name = "openai"

    def __init__(self, settings: Settings):
        if not settings.llm_model:
            raise LLMError("LLM_MODEL must be set when LLM_PROVIDER=openai.")
        self.model = settings.llm_model
        # Used for a request when the main model times out, is overloaded or out of quota.
        self.fallback_model = settings.llm_fallback_model if settings.llm_fallback_model != self.model else ""
        self.json_mode = settings.llm_json_mode
        self.client = openai.OpenAI(
            api_key=settings.llm_api_key or "not-needed",  # local servers ignore the key
            base_url=settings.llm_base_url or None,
            timeout=settings.llm_timeout_seconds,
            # Waits and retries on rate limits and overload; with a fallback, switch sooner instead.
            max_retries=1 if self.fallback_model else 4,
        )

    def generate(self, request: LLMRequest) -> BaseModel:
        messages = [
            {"role": "system", "content": request.system},
            {"role": "user", "content": _user_content(request)},
        ]
        extra = {"response_format": {"type": "json_object"}} if self.json_mode else {}

        for _ in range(MAX_ATTEMPTS):
            try:
                completion = self._complete(messages, extra)
            except openai.APIError as exc:
                raise LLMError(_explain(exc, self.model)) from exc

            # Some compatible APIs return no choices when a reply is blocked.
            reply = (completion.choices[0].message.content if completion.choices else "") or ""
            try:
                return parse_json_reply(reply, request.schema)
            except ValueError as exc:
                error = exc
                messages += [
                    {"role": "assistant", "content": reply},
                    {
                        "role": "user",
                        "content": f"Your reply could not be used: {exc}\n"
                        "Reply again with only the corrected JSON object.",
                    },
                ]
        raise LLMError(f"{request.task}: no valid JSON after {MAX_ATTEMPTS} attempts ({error})")


    def _complete(self, messages: list[dict], extra: dict):
        """Call the main model; on a timeout, overload or quota error, the fallback model."""
        try:
            return self._complete_with(self.model, messages, extra)
        except (openai.APITimeoutError, openai.InternalServerError, openai.RateLimitError) as exc:
            if not self.fallback_model:
                raise
            log.warning("%s failed (%s); using the fallback model %s", self.model, type(exc).__name__,
                        self.fallback_model)
            return self._complete_with(self.fallback_model, messages, extra)

    def _complete_with(self, model: str, messages: list[dict], extra: dict):
        """Call the API; when a per-minute limit is hit, wait as long as the API asks, once."""
        try:
            return self.client.chat.completions.create(model=model, messages=messages, **extra)
        except openai.RateLimitError as exc:
            wait = _retry_after(exc)
            if wait is None or wait > MAX_RATE_LIMIT_WAIT:
                raise
            log.warning("Rate limit reached; waiting %.0f seconds", wait)
            time.sleep(wait + 1)
            return self.client.chat.completions.create(model=model, messages=messages, **extra)


def _retry_after(exc: openai.RateLimitError) -> float | None:
    """Seconds to wait, from the header or from a text like "retry in 15h57m48.4s"."""
    header = exc.response.headers.get("retry-after", "")
    if header.isdigit():
        return float(header)
    match = re.search(r"(?:retry|try again) in (?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?", exc.response.text)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(g) if g else 0.0 for g in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _user_content(request: LLMRequest) -> str | list[dict]:
    if not request.images:
        return request.prompt
    parts: list[dict] = [{"type": "text", "text": request.prompt}]
    for image in request.images:
        data = base64.b64encode(image.jpeg).decode()
        parts.append({"type": "text", "text": f"{image.label}:"})
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
    return parts


def _explain(exc: openai.APIError, model: str) -> str:
    """An error message that says what to change."""
    if isinstance(exc, openai.APITimeoutError):
        return "the model took too long to answer. Try again, or raise LLM_TIMEOUT_SECONDS."
    if isinstance(exc, openai.APIConnectionError):
        return "could not reach the API. Check the internet connection and LLM_BASE_URL."
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "the API rejected the key. Check LLM_API_KEY in backend/.env."
    if isinstance(exc, openai.RateLimitError):
        wait = _retry_after(exc)
        when = "later" if wait is None else f"in about {wait / 3600:.0f} hours" if wait > 5400 \
            else f"in about {max(1, round(wait / 60))} minute(s)"
        return f"the API quota for '{model}' is used up. Try again {when}, or use another model or plan."
    if isinstance(exc, openai.NotFoundError):
        return f"the API does not know the model '{model}'. Check LLM_MODEL in backend/.env."
    return f"API error: {exc}"
