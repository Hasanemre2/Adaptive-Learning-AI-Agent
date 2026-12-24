"""Provider-independent LLM interface.

The agent never talks to an SDK directly. It builds an ``LLMRequest`` (system
prompt + task prompt + the Pydantic model the answer must match) and gets back a
validated instance of that model. Each provider decides how to get structured
JSON out of its API.
"""

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The LLM call failed or returned something unusable."""


@dataclass(frozen=True)
class LLMImage:
    label: str  # sent as text just before the image, e.g. "Page 7"
    jpeg: bytes


@dataclass(frozen=True)
class LLMRequest:
    task: str  # e.g. "generate_questions"; used for logging and by the mock provider
    system: str
    prompt: str
    schema: type[BaseModel]
    # The structured data that was rendered into the prompt. Real providers
    # ignore it; the offline mock provider builds its answer from it.
    inputs: dict[str, Any] = field(default_factory=dict)
    images: tuple[LLMImage, ...] = ()  # needs a model with vision


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def generate(self, request: LLMRequest) -> BaseModel:
        """Return an instance of ``request.schema`` or raise ``LLMError``."""


def parse_json_reply(text: str, schema: type[T]) -> T:
    """Parse a model reply that should be a JSON object, tolerating code fences
    or stray text around it. Raises ``ValueError`` with a readable message."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("the reply does not contain a JSON object")
    try:
        data = json.loads(cleaned[start : end + 1])
        return schema.model_validate(data)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    except ValidationError as exc:
        raise ValueError(f"JSON does not match the required format: {exc}") from exc
