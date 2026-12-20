"""Retain verbose diagnostics before the shared provider merges timestamps."""
import math

import httpx

from app.services.transcription_provider import GroqTranscriptionProvider, TranscriptionProviderError


class QualityProvider(GroqTranscriptionProvider):
    def __init__(self, settings, language=None, prompt=None):
        super().__init__(settings)
        self.language = language
        self.prompt = prompt
        self.diagnostics = []

    def _parse_response(self, payload, chunk):
        parsed = super()._parse_response(payload, chunk)
        for segment in payload.get("segments") or []:
            item = dict(chunk=chunk.index, chunk_end=chunk.end_seconds,
                        start=chunk.start_seconds + segment["start"],
                        end=chunk.start_seconds + segment["end"])
            for field in ("no_speech_prob", "avg_logprob", "compression_ratio"):
                value = segment.get(field)
                item[field] = value if type(value) in (int, float) and math.isfinite(value) else None
            self.diagnostics.append(item)
        return parsed

    def _submit_chunk(self, chunk, api_key, model):
        if not self.language and not self.prompt:
            return super()._submit_chunk(chunk, api_key, model)
        # The shared provider has no request options for hints. Keep the
        # opt-in request here and reuse its parser and timeline handling.
        if chunk.path.suffix != ".flac" or not 0 < chunk.path.stat().st_size <= self.settings.groq_max_file_bytes:
            raise TranscriptionProviderError("invalid_audio", "Invalid or oversized FLAC chunk.")
        data = {"model": model, "response_format": "verbose_json",
                "timestamp_granularities[]": "segment", "temperature": "0"}
        if self.language:
            data["language"] = self.language
        if self.prompt:
            data["prompt"] = self.prompt
        try:
            with chunk.path.open("rb") as audio:
                response = httpx.post(self.ENDPOINT, headers={"Authorization": f"Bearer {api_key}"},
                                      data=data, files={"file": (chunk.path.name, audio, "audio/flac")},
                                      timeout=self.settings.groq_request_timeout_seconds)
            if not 200 <= response.status_code < 300:
                raise TranscriptionProviderError("provider_request_failed",
                                                 f"Speech provider returned HTTP {response.status_code}.")
            return self._parse_response(response.json(), chunk)
        except httpx.TimeoutException:
            raise TranscriptionProviderError("provider_timeout", "Speech request timed out.") from None
        except (httpx.RequestError, ValueError):
            raise TranscriptionProviderError("provider_request_failed", "Speech request failed.") from None

