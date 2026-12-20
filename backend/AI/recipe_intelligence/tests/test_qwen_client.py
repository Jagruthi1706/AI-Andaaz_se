from types import SimpleNamespace

import pytest

from backend.AI.recipe_intelligence.qwen_client import (
    DEFAULT_MODEL,
    EmptyModelResponseError,
    MissingAPIKeyError,
    QwenAPIError,
    QwenAuthenticationError,
    QwenClient,
    QwenRateLimitError,
)


class FakeCompletions:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


def _response(content="Generated text"):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _client_with(response=None, error=None, model=None):
    completions = FakeCompletions(response=response, error=error)
    fake = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return QwenClient(client=fake, model=model), completions


def test_successful_generation_submits_prompts_and_returns_text():
    client, completions = _client_with(response=_response("  Cook gently.  "))
    result = client.generate_text("System", "User", temperature=0.4, max_tokens=123)
    assert result == "Cook gently."
    assert completions.kwargs == {
        "model": DEFAULT_MODEL,
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "User"},
        ],
        "temperature": 0.4,
        "max_tokens": 123,
    }


def test_image_generation_submits_local_image_as_data_url(tmp_path):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"mock frame bytes")
    client, completions = _client_with(response=_response("{\"observations\": []}"))
    result = client.generate_with_image("System", "Inspect frame", image)
    image_part = completions.kwargs["messages"][1]["content"][1]
    assert result == '{"observations": []}'
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert completions.kwargs["temperature"] == 0.1


def test_image_generation_rejects_missing_path_without_leaking_path(tmp_path):
    from backend.AI.recipe_intelligence.qwen_client import ImageInputError

    secret_path = tmp_path / "private-name.jpg"
    client, completions = _client_with(response=_response())
    with pytest.raises(ImageInputError) as raised:
        client.generate_with_image("System", "Inspect", secret_path)
    assert "private-name" not in str(raised.value)
    assert completions.kwargs is None


def test_default_model_is_selected(monkeypatch):
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    client, completions = _client_with(response=_response())
    client.generate_text("sys", "usr")
    assert client.model == DEFAULT_MODEL
    assert completions.kwargs["model"] == DEFAULT_MODEL


def test_environment_and_custom_models_are_supported(monkeypatch):
    monkeypatch.setenv("QWEN_MODEL", "qwen/custom")
    env_client, _ = _client_with(response=_response())
    custom_client, _ = _client_with(response=_response(), model="qwen/override")
    assert env_client.model == "qwen/custom"
    assert custom_client.model == "qwen/override"


def test_missing_api_key_is_clear(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(MissingAPIKeyError, match="GROQ_API_KEY"):
        QwenClient()


@pytest.mark.parametrize("response", [None, SimpleNamespace(choices=[]), _response("  ")])
def test_empty_responses_are_rejected(response):
    client, _ = _client_with(response=response)
    with pytest.raises(EmptyModelResponseError, match="empty text response"):
        client.generate_text("sys", "usr")


@pytest.mark.parametrize(
    ("error_name", "expected"),
    [
        ("AuthenticationError", QwenAuthenticationError),
        ("RateLimitError", QwenRateLimitError),
        ("APIConnectionError", QwenAPIError),
        ("InternalServerError", QwenAPIError),
    ],
)
def test_groq_errors_are_translated_without_exposing_error_text(error_name, expected):
    error_type = type(error_name, (Exception,), {})
    client, _ = _client_with(error=error_type("secret API key must not leak"))
    with pytest.raises(expected) as raised:
        client.generate_text("sys", "usr")
    assert "secret API key" not in str(raised.value)


def test_rate_limit_error_keeps_only_sanitized_retry_metadata():
    error_type = type("RateLimitError", (Exception,), {})
    error = error_type("api key must not leak")
    error.response = SimpleNamespace(headers={
        "retry-after": "12",
        "x-ratelimit-reset-tokens": "1m",
        "authorization": "Bearer private-secret",
    })
    error.body = {"error": {"code": "rate_limit_exceeded", "message": "private request text"}}
    client, _ = _client_with(error=error)
    with pytest.raises(QwenRateLimitError) as raised:
        client.generate_text("sys", "usr")
    assert raised.value.provider_metadata == {
        "retry-after": "12",
        "x-ratelimit-reset-tokens": "1m",
        "provider_code": "rate_limit_exceeded",
    }
    assert "private" not in str(raised.value)


def test_rate_limited_call_is_not_repeated_and_later_explicit_call_can_succeed():
    rate_error_type = type("RateLimitError", (Exception,), {})
    rate_error = rate_error_type("provider details must not leak")
    rate_error.response = SimpleNamespace(headers={"retry-after": "14"})

    class SequencedCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise rate_error
            return _response("Recovered after caller waited")

    completions = SequencedCompletions()
    fake = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    client = QwenClient(client=fake)
    with pytest.raises(QwenRateLimitError) as raised:
        client.generate_text("system", "user")
    assert raised.value.retry_after == "14"
    assert completions.calls == 1

    # A separate caller initiated attempt can recover once it has observed the
    # retry guidance and waited outside this client/worker call.
    assert client.generate_text("system", "user") == "Recovered after caller waited"
    assert completions.calls == 2
