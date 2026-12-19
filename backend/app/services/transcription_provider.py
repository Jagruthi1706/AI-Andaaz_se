"""Groq Whisper adapter for prepared audio chunks.

The adapter accepts ``AudioChunk`` objects from audio preparation and returns
provider-independent transcript data. It deliberately does not log request or
response content; callers can persist ``as_dict()`` when a worker is added.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import unicodedata
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings
from app.services.audio_preparation import AudioChunk


class TranscriptionProviderError(RuntimeError):
    """A safe, non-sensitive provider failure suitable for job error storage."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ProviderTranscriptSegment:
    start_seconds: float
    end_seconds: float
    text: str
    uncertain: bool = False


@dataclass(frozen=True)
class TranscriptionProviderResult:
    text: str
    segments: tuple[ProviderTranscriptSegment, ...]
    source_language: str | None
    detected_languages: tuple[str, ...]
    provider: str
    model: str
    processing_info: dict[str, str | int | float | bool | None]

    def as_dict(self) -> dict[str, Any]:
        """Return JSON-ready content compatible with the transcription schema."""
        return {
            "text": self.text,
            "segments": [asdict(segment) for segment in self.segments],
            "source_language": self.source_language,
            "detected_languages": list(self.detected_languages),
            "provider": self.provider,
            "model": self.model,
            "processing_info": self.processing_info.copy(),
        }


class TranscriptionProvider(Protocol):
    def transcribe(self, chunks: tuple[AudioChunk, ...] | list[AudioChunk]) -> TranscriptionProviderResult:
        """Transcribe ordered prepared chunks without altering their source."""


class GroqTranscriptionProvider:
    ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
    SUPPORTED_MODEL_IDS = frozenset({"whisper-large-v3", "whisper-large-v3-turbo"})

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def transcribe(self, chunks: tuple[AudioChunk, ...] | list[AudioChunk]) -> TranscriptionProviderResult:
        api_key = self.settings.groq_api_key
        if not api_key:
            raise TranscriptionProviderError(
                "provider_not_configured", "Speech transcription provider is not configured", 503
            )
        model = self.settings.groq_transcription_model.strip()
        if model not in self.SUPPORTED_MODEL_IDS:
            raise TranscriptionProviderError("provider_model_unsupported", "Configured transcription model is unsupported", 503)
        ordered_chunks = sorted(chunks, key=lambda chunk: (chunk.index, chunk.start_seconds))
        if not ordered_chunks:
            raise TranscriptionProviderError("invalid_audio", "No prepared audio chunks were supplied", 422)

        parsed_chunks: list[tuple[AudioChunk, str, list[ProviderTranscriptSegment] | None, str | None]] = []
        for chunk in ordered_chunks:
            response_data = self._submit_chunk(chunk, api_key, model)
            parsed_chunks.append((chunk, response_data[0], response_data[1], response_data[2]))

        languages = tuple(dict.fromkeys(language for _, _, _, language in parsed_chunks if language))
        all_have_segments = all(segments is not None for _, _, segments, _ in parsed_chunks)
        duplicate_count = 0
        if all_have_segments:
            collected: list[ProviderTranscriptSegment] = []
            for _, _, segments, _ in parsed_chunks:
                assert segments is not None
                for segment in segments:
                    if _is_duplicate_boundary_segment(segment, collected):
                        duplicate_count += 1
                        continue
                    collected.append(segment)
            # Sort by reconstructed recording time; stable ordering retains chunk order for ties.
            collected.sort(key=lambda segment: (segment.start_seconds, segment.end_seconds))
            final_segments = tuple(collected)
            full_text = " ".join(segment.text.strip() for segment in final_segments if segment.text.strip())
        else:
            # Without timestamps, overlap cannot be reconciled safely. Preserve all provider text.
            final_segments = tuple(
                segment
                for _, _, segments, _ in parsed_chunks
                if segments is not None
                for segment in segments
            )
            full_text = " ".join(text.strip() for _, text, _, _ in parsed_chunks if text.strip())

        if not full_text.strip():
            raise TranscriptionProviderError("empty_transcription", "Speech provider returned no transcript", 502)

        return TranscriptionProviderResult(
            text=full_text,
            segments=final_segments,
            source_language=languages[0] if len(languages) == 1 else None,
            detected_languages=languages,
            provider="groq",
            model=model,
            processing_info={
                "chunk_count": len(ordered_chunks),
                "chunk_indices": ",".join(str(chunk.index) for chunk in ordered_chunks),
                "timestamp_source": "provider_segments" if all_have_segments else "partial_or_unavailable",
                "chunks_without_segments": sum(segments is None for _, _, segments, _ in parsed_chunks),
                "overlap_exact_duplicates_removed": duplicate_count,
            },
        )

    def _submit_chunk(
        self, chunk: AudioChunk, api_key: str, model: str
    ) -> tuple[str, list[ProviderTranscriptSegment] | None, str | None]:
        path = Path(chunk.path)
        if not path.is_file():
            raise TranscriptionProviderError("invalid_audio", "Prepared audio chunk is unavailable", 422)
        try:
            actual_size = path.stat().st_size
        except OSError:
            raise TranscriptionProviderError("invalid_audio", "Prepared audio chunk is unavailable", 422) from None
        if actual_size <= 0:
            raise TranscriptionProviderError("invalid_audio", "Prepared audio chunk is empty", 422)
        if path.suffix.lower() != ".flac":
            raise TranscriptionProviderError("unsupported_audio_format", "Prepared audio must be FLAC", 415)
        if actual_size > self.settings.groq_max_file_bytes:
            raise TranscriptionProviderError("provider_file_too_large", "Prepared audio chunk exceeds the provider file limit", 413)

        form_data = {
            "model": model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "segment",
            "temperature": "0",
        }
        headers = {"Authorization": f"Bearer {api_key}"}
        try:
            with path.open("rb") as audio_file:
                response = httpx.post(
                    self.ENDPOINT,
                    headers=headers,
                    data=form_data,
                    files={"file": (path.name, audio_file, "audio/flac")},
                    timeout=self.settings.groq_request_timeout_seconds,
                )
        except httpx.TimeoutException:
            raise TranscriptionProviderError("provider_timeout", "Speech provider request timed out", 504) from None
        except httpx.RequestError:
            raise TranscriptionProviderError("provider_network_error", "Speech provider is unavailable", 503) from None
        except OSError:
            raise TranscriptionProviderError("invalid_audio", "Unable to read prepared audio chunk", 422) from None

        status = response.status_code
        if status in (401, 403):
            raise TranscriptionProviderError("provider_authentication_failed", "Speech provider rejected its credentials", 502)
        if status == 413:
            raise TranscriptionProviderError("provider_file_too_large", "Speech provider rejected the audio file size", 413)
        if status == 415 or status == 422:
            raise TranscriptionProviderError("unsupported_audio_format", "Speech provider could not process this audio chunk", 422)
        if status == 429:
            raise TranscriptionProviderError("provider_rate_limited", "Speech provider rate limit was reached", 429)
        if status < 200 or status >= 300:
            raise TranscriptionProviderError("provider_request_failed", "Speech provider could not complete transcription", 502)
        try:
            payload = response.json()
        except (ValueError, TypeError):
            raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned an invalid response", 502) from None
        return self._parse_response(payload, chunk)

    @staticmethod
    def _parse_response(
        payload: Any, chunk: AudioChunk
    ) -> tuple[str, list[ProviderTranscriptSegment] | None, str | None]:
        if not isinstance(payload, dict):
            raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned an invalid response", 502)
        raw_text = payload.get("text", "")
        if raw_text is not None and not isinstance(raw_text, str):
            raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned an invalid response", 502)
        text = raw_text.strip() if raw_text else ""
        raw_language = payload.get("language")
        if raw_language is not None and (not isinstance(raw_language, str) or not raw_language.strip()):
            raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned invalid language metadata", 502)
        language = raw_language.strip() if isinstance(raw_language, str) else None
        raw_segments = payload.get("segments")
        if raw_segments is None:
            if not text:
                raise TranscriptionProviderError("empty_transcription", "Speech provider returned no transcript", 502)
            return text, None, language
        if not isinstance(raw_segments, list):
            raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned invalid segments", 502)
        if not raw_segments:
            if not text:
                raise TranscriptionProviderError("empty_transcription", "Speech provider returned no transcript", 502)
            return text, None, language
        segments: list[ProviderTranscriptSegment] = []
        for raw in raw_segments:
            if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
                raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned invalid segments", 502)
            start = raw.get("start")
            end = raw.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, (float, int))
                or not isinstance(end, (float, int))
                or not math.isfinite(float(start))
                or not math.isfinite(float(end))
                or start < 0
                or end < start
                or end > chunk.duration_seconds + 1.0
            ):
                raise TranscriptionProviderError("provider_malformed_response", "Speech provider returned invalid timestamps", 502)
            segment_text = raw["text"].strip()
            if not segment_text:
                continue
            segments.append(
                ProviderTranscriptSegment(
                    start_seconds=chunk.start_seconds + float(start),
                    end_seconds=chunk.start_seconds + float(end),
                    text=segment_text,
                )
            )
        if not text and not segments:
            raise TranscriptionProviderError("empty_transcription", "Speech provider returned no transcript", 502)
        # A nonempty segment list with blank top-level text is still a valid transcript.
        if not text:
            text = " ".join(segment.text for segment in segments)
        return text, segments, language


def _canonical_segment_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _is_duplicate_boundary_segment(
    candidate: ProviderTranscriptSegment, existing: list[ProviderTranscriptSegment]
) -> bool:
    """Drop only an exact repeated segment with substantial timeline overlap.

    Partial or merely similar text is always retained; this conservative rule
    avoids losing meaningful boundary words or repeated speech in the recording.
    """
    canonical = _canonical_segment_text(candidate.text)
    if not canonical:
        return False
    for prior in existing:
        if _canonical_segment_text(prior.text) != canonical:
            continue
        intersection = max(0.0, min(candidate.end_seconds, prior.end_seconds) - max(candidate.start_seconds, prior.start_seconds))
        shorter_duration = min(candidate.end_seconds - candidate.start_seconds, prior.end_seconds - prior.start_seconds)
        if shorter_duration <= 0:
            if candidate.start_seconds == prior.start_seconds and candidate.end_seconds == prior.end_seconds:
                return True
        elif intersection / shorter_duration >= 0.5:
            return True
    return False


def get_transcription_provider(settings: Settings | None = None) -> GroqTranscriptionProvider:
    """Factory used by the future worker and straightforwardly replaceable in tests."""
    return GroqTranscriptionProvider(settings or get_settings())
