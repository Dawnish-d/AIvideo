import sys
from types import SimpleNamespace

import pytest

import llm_client
from config import get_api_mode, get_openai_base_url
from llm_client import _call_openai_chat_completions, _call_openai_once, _call_openai_responses, call_llm


class FakeResponses:
    def __init__(self) -> None:
        self.called = False
        self.kwargs = None

    def create(self, **kwargs):
        self.called = True
        self.kwargs = kwargs
        return SimpleNamespace(output_text="responses text")


class FakeChatCompletions:
    def __init__(self) -> None:
        self.called = False
        self.kwargs = None

    def create(self, **kwargs):
        self.called = True
        self.kwargs = kwargs
        message = SimpleNamespace(content="chat text")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeClient:
    def __init__(self) -> None:
        self.responses = FakeResponses()
        self.chat = SimpleNamespace(completions=FakeChatCompletions())


def clear_openai_env(monkeypatch):
    for name in ["OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_BASE_URL", "OPENAI_API_MODE"]:
        monkeypatch.delenv(name, raising=False)


def test_get_openai_base_url_empty_is_none(monkeypatch):
    clear_openai_env(monkeypatch)
    assert get_openai_base_url() is None
    monkeypatch.setenv("OPENAI_BASE_URL", "  ")
    assert get_openai_base_url() is None
    monkeypatch.setenv("OPENAI_BASE_URL", "https://relay.example/v1 ")
    assert get_openai_base_url() == "https://relay.example/v1"


def test_get_api_mode_validates_values(monkeypatch):
    clear_openai_env(monkeypatch)
    assert get_api_mode() == "auto"
    monkeypatch.setenv("OPENAI_API_MODE", "CHAT_COMPLETIONS")
    assert get_api_mode() == "chat_completions"
    monkeypatch.setenv("OPENAI_API_MODE", "bad")
    with pytest.raises(ValueError):
        get_api_mode()


def test_call_openai_responses_uses_responses_api(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_MODEL", "model-a")
    client = FakeClient()
    assert _call_openai_responses(client, "system", "user") == "responses text"
    assert client.responses.called is True
    assert client.chat.completions.called is False
    assert client.responses.kwargs["model"] == "model-a"
    assert client.responses.kwargs["instructions"] == "system"
    assert client.responses.kwargs["input"] == "user"


def test_call_openai_chat_completions_uses_chat_api(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_MODEL", "model-b")
    client = FakeClient()
    assert _call_openai_chat_completions(client, "system", "user") == "chat text"
    assert client.chat.completions.called is True
    assert client.responses.called is False
    assert client.chat.completions.kwargs["model"] == "model-b"
    assert client.chat.completions.kwargs["messages"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "user"},
    ]


def test_auto_without_base_url_uses_responses(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_MODE", "auto")
    client = FakeClient()
    assert _call_openai_once(client, "system", "user") == "responses text"
    assert client.responses.called is True
    assert client.chat.completions.called is False


def test_auto_with_base_url_prefers_chat_completions(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_MODE", "auto")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://relay.example/v1")
    client = FakeClient()
    assert _call_openai_once(client, "system", "user") == "chat text"
    assert client.responses.called is False
    assert client.chat.completions.called is True


def test_explicit_modes_override_base_url(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://relay.example/v1")

    monkeypatch.setenv("OPENAI_API_MODE", "responses")
    client = FakeClient()
    assert _call_openai_once(client, "system", "user") == "responses text"
    assert client.responses.called is True

    monkeypatch.setenv("OPENAI_API_MODE", "chat_completions")
    client = FakeClient()
    assert _call_openai_once(client, "system", "user") == "chat text"
    assert client.chat.completions.called is True


def test_call_llm_constructs_client_with_base_url(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-for-unit-test")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://relay.example/v1")
    monkeypatch.setenv("OPENAI_API_MODE", "chat_completions")
    created = {}

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            created.update(kwargs)
            self.responses = FakeResponses()
            self.chat = SimpleNamespace(completions=FakeChatCompletions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    result = call_llm("Agent", "stage", "system", "user", expect_json=False, use_mock=False)

    assert result.raw_text == "chat text"
    assert result.error is None
    assert created == {"api_key": "test-secret-for-unit-test", "base_url": "https://relay.example/v1"}


def test_call_llm_constructs_official_client_without_base_url(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-for-unit-test")
    monkeypatch.setenv("OPENAI_API_MODE", "responses")
    created = {}

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            created.update(kwargs)
            self.responses = FakeResponses()
            self.chat = SimpleNamespace(completions=FakeChatCompletions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    result = call_llm("Agent", "stage", "system", "user", expect_json=False, use_mock=False)

    assert result.raw_text == "responses text"
    assert result.error is None
    assert created == {"api_key": "test-secret-for-unit-test"}


def test_call_llm_redacts_api_key_from_errors(monkeypatch):
    clear_openai_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-for-unit-test")

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            raise RuntimeError(f"bad credential test-secret-for-unit-test")

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    result = call_llm("Agent", "stage", "system", "user", expect_json=False, use_mock=False)

    assert "test-secret-for-unit-test" not in result.error
    assert "[REDACTED_OPENAI_API_KEY]" in result.error
