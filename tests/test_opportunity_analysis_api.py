import json

import pytest

from deepscientist.opportunity import ai
from deepscientist.opportunity.ai import (
    CodexAnalysisError,
    OpenAIChatAnalysisClient,
    _codex_failure_detail,
    build_analysis_client,
)
from deepscientist.opportunity.prompts import deep_scout_prompt


def _set_api_env(monkeypatch):
    monkeypatch.setenv("DEEPSCIENTIST_OPPORTUNITY_API_BASE_URL", "https://example.invalid/v1/")
    monkeypatch.setenv("DEEPSCIENTIST_OPPORTUNITY_API_MODEL", "test-terra")
    monkeypatch.setenv("DEEPSCIENTIST_OPPORTUNITY_API_KEY", "test-key")


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class _FakeClient:
    response = None
    last = None

    def __init__(self, *args, **kwargs):
        type(self).last = self
        self.url = None
        self.request = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, headers=None, json=None):
        self.url, self.request = url, json
        return type(self).response


def test_build_analysis_client_selects_configured_chat_api(monkeypatch):
    _set_api_env(monkeypatch)
    client = build_analysis_client(ai.Path("/tmp/example"))
    assert isinstance(client, OpenAIChatAnalysisClient)
    assert client.supports_web_search is False


def test_chat_client_uses_json_schema_and_parses_structured_reply(monkeypatch):
    _set_api_env(monkeypatch)
    monkeypatch.setattr(ai.httpx, "Client", _FakeClient)
    _FakeClient.response = _FakeResponse(
        200, {"choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}]}
    )
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    client = OpenAIChatAnalysisClient(ai.Path("/tmp/example"))
    result = client.run_json(
        prompt="Return JSON.",
        schema=schema,
        reasoning_effort="high",
        timeout_seconds=90,
    )
    assert result["ok"] is True
    assert result["_meta"]["backend"] == "openai_compatible_chat"
    assert _FakeClient.last.url == "https://example.invalid/v1/chat/completions"
    request = _FakeClient.last.request
    assert request["model"] == "test-terra"
    assert request["reasoning_effort"] == "high"
    assert request["response_format"]["type"] == "json_schema"
    assert request["response_format"]["json_schema"]["strict"] is True
    assert request["response_format"]["json_schema"]["schema"] == schema
    assert request["max_completion_tokens"] == 32768


def test_chat_client_surfaces_truncated_or_failed_api_responses(monkeypatch):
    _set_api_env(monkeypatch)
    monkeypatch.setattr(ai.httpx, "Client", _FakeClient)
    client = OpenAIChatAnalysisClient(ai.Path("/tmp/example"))
    _FakeClient.response = _FakeResponse(
        200, {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
    )
    with pytest.raises(CodexAnalysisError, match="max_completion_tokens"):
        client.run_json(prompt="x", schema={"type": "object"})

    _FakeClient.response = _FakeResponse(
        429,
        {"error": {"code": "credit_balance_exhausted", "message": "balance is exhausted"}},
    )
    with pytest.raises(CodexAnalysisError, match="HTTP 429.*credit_balance_exhausted"):
        client.run_json(prompt="x", schema={"type": "object"})


def test_codex_failure_detail_includes_structured_stdout_error():
    event = {
        "type": "event_msg",
        "payload": {
            "type": "task_complete",
            "error": {"message": "You have hit your usage limit.", "codex_error_info": "usage_limit_exceeded"},
        },
    }
    detail = _codex_failure_detail((json.dumps(event) + "\n").encode(), b"")
    assert "usage limit" in detail


def test_deep_scout_prompt_reflects_available_web_search():
    profile = {"name": "test", "research_profile": "", "research_directions": []}
    lead = {"kind": "direction", "title": "test opportunity"}
    web = deep_scout_prompt(profile, lead, [], web_search_available=True)
    no_web = deep_scout_prompt(profile, lead, [], web_search_available=False)
    assert "你可以使用 web 搜索" in web
    assert "你可以使用 web 搜索" not in no_web
    assert "当前没有 web 搜索工具" in no_web