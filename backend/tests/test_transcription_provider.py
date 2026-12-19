import logging
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.services.audio_preparation import AudioChunk
from app.services.transcription_provider import (
    GroqTranscriptionProvider,
    TranscriptionProviderError,
)


SECRET = "groq-test-secret-do-not-log"


def make_settings(tmp_path, **overrides):
    values = {
        "transcription_db_path": str(tmp_path / "jobs.sqlite3"),
        "groq_api_key": SECRET,
        "groq_request_timeout_seconds": 7,
        "groq_max_file_bytes": 1000,
    }
    values.update(overrides)
    return Settings(**values)


def make_chunk(tmp_path, index=1, start=0.0, end=10.0, content=b"flac-audio", name=None):
    path = tmp_path / (name or f"chunk-{index}.flac")
    path.write_bytes(content)
    return AudioChunk(index, path, start, end, 0 if index == 1 else 1.0, len(content))


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def payload(text, start=0.0, end=1.0, language="te", segments=None):
    return {
        "text": text,
        "language": language,
        "segments": segments if segments is not None else [{"start": start, "end": end, "text": text}],
    }


def install_responses(monkeypatch, responses, requests=None):
    pending = list(responses)

    def fake_post(url, **kwargs):
        if requests is not None:
            requests.append((url, kwargs))
        response = pending.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr("app.services.transcription_provider.httpx.post", fake_post)


def test_successful_single_chunk_sends_flac_and_requests_segment_timestamps(tmp_path, monkeypatch):
    chunk = make_chunk(tmp_path)
    requests = []
    install_responses(monkeypatch, [FakeResponse(payload=payload("నమస్కారం"))], requests)

    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([chunk])

    assert result.text == "నమస్కారం"
    assert result.source_language == "te"
    assert result.detected_languages == ("te",)
    assert result.provider == "groq"
    assert result.model == "whisper-large-v3"
    url, request = requests[0]
    assert url == GroqTranscriptionProvider.ENDPOINT
    assert request["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert request["data"]["response_format"] == "verbose_json"
    assert request["data"]["timestamp_granularities[]"] == "segment"
    assert request["data"]["model"] == "whisper-large-v3"
    assert "language" not in request["data"]
    assert request["timeout"] == 7


def test_multiple_chunks_preserve_original_order_and_add_timeline_offsets(tmp_path, monkeypatch):
    second = make_chunk(tmp_path, index=2, start=9.0, end=18.0)
    first = make_chunk(tmp_path, index=1, start=0.0, end=10.0)
    install_responses(
        monkeypatch,
        [
            FakeResponse(payload=payload("తర్వాత", start=2, end=3)),
            FakeResponse(payload=payload("ముందు", start=1, end=2)),
        ],
    )

    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([second, first])

    assert result.text == "తర్వాత ముందు"
    assert [segment.start_seconds for segment in result.segments] == [2.0, 10.0]
    assert result.processing_info["chunk_indices"] == "1,2"


def test_exact_duplicate_overlap_segment_removed_but_meaningful_text_retained(tmp_path, monkeypatch):
    first = make_chunk(tmp_path, index=1, start=0, end=10)
    second = make_chunk(tmp_path, index=2, start=9, end=19)
    install_responses(
        monkeypatch,
        [
            FakeResponse(payload=payload("Add salt", segments=[{"start": 8.8, "end": 9.8, "text": "Add salt"}])),
            FakeResponse(payload=payload("Add salt", segments=[{"start": 0.1, "end": 1.3, "text": "Add salt"}, {"start": 1.4, "end": 2, "text": "stir well"}])),
        ],
    )

    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([first, second])

    assert result.text == "Add salt stir well"
    assert [segment.text for segment in result.segments] == ["Add salt", "stir well"]
    assert result.processing_info["overlap_exact_duplicates_removed"] == 1


def test_nonidentical_overlapping_segments_are_never_discarded(tmp_path, monkeypatch):
    chunks = [make_chunk(tmp_path, 1, 0, 10), make_chunk(tmp_path, 2, 9, 19)]
    install_responses(
        monkeypatch,
        [
            FakeResponse(payload=payload("Add", segments=[{"start": 8.4, "end": 9.8, "text": "Add"}])),
            FakeResponse(payload=payload("Add salt", segments=[{"start": 0.1, "end": 1.3, "text": "Add salt"}])),
        ],
    )
    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe(chunks)
    assert len(result.segments) == 2
    assert "Add" in result.text and "Add salt" in result.text


def test_text_without_timestamps_is_preserved_without_inventing_segments(tmp_path, monkeypatch):
    install_responses(monkeypatch, [FakeResponse(payload={"text": "spoken words", "language": "en"})])
    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
    assert result.text == "spoken words"
    assert result.segments == ()
    assert result.processing_info["timestamp_source"] == "partial_or_unavailable"


def test_missing_api_key_fails_before_network_request(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.transcription_provider.httpx.post",
        lambda *args, **kwargs: pytest.fail("network must not be called"),
    )
    provider = GroqTranscriptionProvider(make_settings(tmp_path, groq_api_key=None))
    with pytest.raises(TranscriptionProviderError) as error:
        provider.transcribe([make_chunk(tmp_path)])
    assert error.value.code == "provider_not_configured"


def test_api_key_is_not_in_settings_representation(tmp_path):
    assert SECRET not in repr(make_settings(tmp_path))


@pytest.mark.parametrize(
    ("status_code", "code"),
    [(401, "provider_authentication_failed"), (403, "provider_authentication_failed"),
     (429, "provider_rate_limited"), (413, "provider_file_too_large"),
     (415, "unsupported_audio_format"), (422, "unsupported_audio_format")],
)
def test_provider_http_errors_are_mapped_to_safe_codes(tmp_path, monkeypatch, status_code, code):
    install_responses(monkeypatch, [FakeResponse(status_code, {"error": {"message": SECRET}})])
    with pytest.raises(TranscriptionProviderError) as error:
        GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
    assert error.value.code == code
    assert SECRET not in str(error.value)


def test_timeout_and_network_errors_are_sanitized(tmp_path, monkeypatch):
    for failure, code in [
        (httpx.ReadTimeout("sensitive request details"), "provider_timeout"),
        (httpx.ConnectError("sensitive request details"), "provider_network_error"),
    ]:
        install_responses(monkeypatch, [failure])
        with pytest.raises(TranscriptionProviderError) as error:
            GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
        assert error.value.code == code
        assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("provider_response", [
    FakeResponse(payload={"text": "", "segments": [], "language": "te"}),
    FakeResponse(payload={"text": "words", "segments": "not-a-list"}),
    FakeResponse(payload={"text": 5, "segments": []}),
    FakeResponse(payload={"text": "words", "segments": [{"text": "words", "start": "bad", "end": 1}]}),
    FakeResponse(payload=ValueError("provider body contains private details")),
])
def test_empty_or_malformed_provider_responses_fail_safely(tmp_path, monkeypatch, provider_response):
    install_responses(monkeypatch, [provider_response])
    with pytest.raises(TranscriptionProviderError) as error:
        GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
    assert error.value.code in {"empty_transcription", "provider_malformed_response"}
    assert "private details" not in str(error.value)


def test_empty_oversized_and_non_flac_local_chunks_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.transcription_provider.httpx.post",
        lambda *args, **kwargs: pytest.fail("invalid audio must not be uploaded"),
    )
    provider = GroqTranscriptionProvider(make_settings(tmp_path, groq_max_file_bytes=4))
    with pytest.raises(TranscriptionProviderError, match="empty"):
        provider.transcribe([make_chunk(tmp_path, content=b"")])
    with pytest.raises(TranscriptionProviderError) as too_large:
        provider.transcribe([make_chunk(tmp_path, index=2, content=b"12345")])
    assert too_large.value.code == "provider_file_too_large"
    with pytest.raises(TranscriptionProviderError) as wrong_format:
        provider.transcribe([make_chunk(tmp_path, index=3, name="chunk.wav")])
    assert wrong_format.value.code == "unsupported_audio_format"


def test_result_serialization_contains_only_non_sensitive_processing_metadata(tmp_path, monkeypatch):
    transcript = "ఇది రహస్య transcript"
    install_responses(monkeypatch, [FakeResponse(payload=payload(transcript))])
    result = GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
    serialized = result.as_dict()
    assert serialized["text"] == transcript
    assert serialized["provider"] == "groq"
    assert serialized["processing_info"]["chunk_count"] == 1
    assert SECRET not in repr(serialized["processing_info"])


def test_provider_emits_no_logs_with_credentials_or_transcript(tmp_path, monkeypatch, caplog):
    secret_transcript = "private family transcript"
    install_responses(monkeypatch, [FakeResponse(payload=payload(secret_transcript))])
    caplog.set_level(logging.DEBUG)
    GroqTranscriptionProvider(make_settings(tmp_path)).transcribe([make_chunk(tmp_path)])
    assert SECRET not in caplog.text
    assert secret_transcript not in caplog.text

