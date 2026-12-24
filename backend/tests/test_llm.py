import httpx
import openai
import pytest

from app.agent.tasks import RevisionPlan
from app.llm.base import LLMError, LLMRequest, parse_json_reply


def test_parse_json_reply_accepts_code_fences_and_extra_text():
    reply = 'Here you go:\n```json\n{"recommendations": [], "overall_feedback": "Well done"}\n```'
    assert parse_json_reply(reply, RevisionPlan).overall_feedback == "Well done"


@pytest.mark.parametrize("reply", ["no json here", '{"recommendations": "oops"}', '{"broken": '])
def test_parse_json_reply_reports_bad_replies(reply):
    with pytest.raises(ValueError):
        parse_json_reply(reply, RevisionPlan)


def rate_limit(text):
    response = httpx.Response(429, text=text, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("limit", response=response, body=None)


def make_provider(monkeypatch, errors, fallback=""):
    """A provider whose API first raises ``errors``, then answers. No network is used."""
    from types import SimpleNamespace as Obj

    from app.config import Settings
    from app.llm import openai_provider

    waits = []
    monkeypatch.setattr(openai_provider.time, "sleep", waits.append)
    provider = openai_provider.OpenAICompatibleProvider(
        Settings(_env_file=None, llm_model="m", llm_api_key="k", llm_fallback_model=fallback)
    )

    def create(**kwargs):
        provider.models_called.append(kwargs["model"])
        if errors:
            raise errors.pop(0)
        content = '{"recommendations": [], "overall_feedback": "ok"}'
        return Obj(choices=[Obj(message=Obj(content=content))])

    provider.models_called = []
    provider.client = Obj(chat=Obj(completions=Obj(create=create)))
    return provider, waits


def test_short_rate_limit_is_waited_out(monkeypatch):
    provider, waits = make_provider(monkeypatch, [rate_limit("Please retry in 12.5s.")])
    request = LLMRequest(task="t", system="s", prompt="p", schema=RevisionPlan)
    assert provider.generate(request).overall_feedback == "ok"
    assert waits == [13.5]


def test_daily_quota_fails_at_once_and_says_when(monkeypatch):
    provider, waits = make_provider(monkeypatch, [rate_limit("Please retry in 15h57m48.4s.")])
    with pytest.raises(LLMError, match="in about 16 hours"):
        provider.generate(LLMRequest(task="t", system="s", prompt="p", schema=RevisionPlan))
    assert waits == []


def test_fallback_model_takes_over_when_the_main_model_is_out(monkeypatch):
    provider, waits = make_provider(monkeypatch, [rate_limit("Please retry in 15h57m48.4s.")], fallback="small")
    assert provider.generate(LLMRequest(task="t", system="s", prompt="p", schema=RevisionPlan)).overall_feedback == "ok"
    assert provider.models_called == ["m", "small"] and waits == []
