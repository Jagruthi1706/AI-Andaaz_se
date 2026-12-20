"""Configurable image/frame observation provider; no local fake inference."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings


class VisualAnalysisError(RuntimeError):
    def __init__(
        self, code: str, message: str, status_code: int = 502,
        provider_metadata: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.provider_metadata = provider_metadata or {}


class VisualAnalysisProvider(Protocol):
    def analyze(self, image_path: Path, *, sample_id: str, evidence_id: str, timestamp_seconds: float | None = None) -> list[dict[str, Any]]:
        ...


class GroqVisualAnalysisProvider:
    ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
    OBSERVATION_TYPES = {"ingredient", "utensil", "equipment", "action", "stage", "appearance", "other"}
    CONFIDENCE = {"low", "medium", "high"}

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def analyze(
        self,
        image_path: Path,
        *,
        sample_id: str,
        evidence_id: str,
        timestamp_seconds: float | None = None,
    ) -> list[dict[str, Any]]:
        if not self.settings.groq_api_key:
            raise VisualAnalysisError("visual_provider_not_configured", "Visual analysis provider is not configured", 503)
        try:
            image_bytes = image_path.read_bytes()
        except OSError:
            raise VisualAnalysisError("visual_input_unavailable", "Prepared visual input is unavailable", 422) from None
        if not image_bytes or len(image_bytes) > 5 * 1024 * 1024:
            raise VisualAnalysisError("visual_input_invalid", "Prepared visual input is empty or too large", 413)
        image_uri = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
        timestamp_context = (
            f"This frame is from {timestamp_seconds:.3f} seconds in the source video. "
            if timestamp_seconds is not None else ""
        )
        request = {
            "model": self.settings.visual_analysis_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Describe only directly visible cooking evidence. Do not infer exact quantities, hidden ingredients, "
                        "or actions outside this frame. Return JSON with an observations array. Each observation must have "
                        "kind (ingredient, utensil, equipment, action, stage, appearance, other), label, description, "
                        "and confidence (low, medium, high). If uncertain, use low confidence or omit the observation."
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"{timestamp_context}sample_id={sample_id}; evidence_id={evidence_id}"},
                        {"type": "image_url", "image_url": {"url": image_uri}},
                    ],
                },
            ],
        }
        try:
            response = httpx.post(
                self.ENDPOINT,
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                json=request,
                timeout=self.settings.groq_chat_request_timeout_seconds,
            )
        except httpx.TimeoutException:
            raise VisualAnalysisError("visual_provider_timeout", "Visual analysis request timed out", 504) from None
        except httpx.RequestError:
            raise VisualAnalysisError("visual_provider_unavailable", "Visual analysis provider is unavailable", 503) from None
        if response.status_code in (401, 403):
            raise VisualAnalysisError("visual_provider_authentication_failed", "Visual provider rejected its credentials", 502)
        if response.status_code == 429:
            raise VisualAnalysisError(
                "visual_provider_rate_limited", "Visual provider rate limit was reached", 429,
                _safe_rate_limit_metadata(response),
            )
        if response.status_code < 200 or response.status_code >= 300:
            raise VisualAnalysisError("visual_provider_request_failed", "Visual analysis request failed", 502)
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
        except (ValueError, TypeError, KeyError, IndexError):
            raise VisualAnalysisError("visual_provider_malformed_response", "Visual provider returned an invalid response", 502) from None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("observations"), list):
            raise VisualAnalysisError("visual_provider_malformed_response", "Visual provider returned invalid observations", 502)
        normalized = []
        for observation in parsed["observations"]:
            if not isinstance(observation, dict):
                raise VisualAnalysisError("visual_provider_malformed_response", "Visual provider returned invalid observations", 502)
            kind, label = observation.get("kind"), observation.get("label")
            description, confidence = observation.get("description"), observation.get("confidence")
            if (
                kind not in self.OBSERVATION_TYPES
                or not isinstance(label, str) or not label.strip()
                or not isinstance(description, str) or not description.strip()
                or confidence not in self.CONFIDENCE
            ):
                raise VisualAnalysisError("visual_provider_malformed_response", "Visual provider returned invalid observations", 502)
            normalized.append({
                "evidence_id": evidence_id,
                "evidence_type": "visual_observation",
                "sample_id": sample_id,
                "kind": kind,
                "label": label.strip(),
                "description": description.strip(),
                "confidence": confidence,
                "timestamp_seconds": timestamp_seconds,
            })
        return normalized


def _safe_rate_limit_metadata(response: Any) -> dict[str, str]:
    allowed = {
        "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-remaining-requests",
        "x-ratelimit-reset-requests", "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens",
    }
    result: dict[str, str] = {}
    headers = getattr(response, "headers", None)
    if headers is None:
        return result
    try:
        pairs = headers.items()
    except AttributeError:
        return result
    for key, value in pairs:
        name, content = str(key).casefold(), str(value).strip()
        if name in allowed and content and len(content) <= 48:
            if all(char.isalnum() or char in " .,:+-/" for char in content):
                result[name] = content
    return result


def get_visual_analysis_provider(settings: Settings | None = None) -> VisualAnalysisProvider | None:
    settings = settings or get_settings()
    if settings.visual_analysis_provider == "none":
        return None
    if settings.visual_analysis_provider == "groq":
        return GroqVisualAnalysisProvider(settings)
    raise VisualAnalysisError("visual_provider_unsupported", "Configured visual provider is unsupported", 503)
