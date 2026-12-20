"""Reusable text generation client for Qwen models hosted by Groq."""

from __future__ import annotations

import os
import base64
import mimetypes
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "qwen/qwen3.8-27b"


class QwenClientError(RuntimeError):
    """Base error raised while generating text with Groq-hosted Qwen."""


class MissingAPIKeyError(QwenClientError):
    """Raised when GROQ_API_KEY is unavailable."""


class QwenAuthenticationError(QwenClientError):
    """Raised when Groq rejects the configured API key."""


class QwenRateLimitError(QwenClientError):
    """Raised when the Groq API rate limit is reached."""

    code = "qwen_rate_limited"

    def __init__(self, message: str, *, provider_metadata: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.provider_metadata = provider_metadata or {}
        self.retry_after = self.provider_metadata.get("retry-after")


class QwenAPIError(QwenClientError):
    """Raised when the Groq API request fails."""


class EmptyModelResponseError(QwenClientError):
    """Raised when the model returns no usable text."""


class ImageInputError(QwenClientError):
    """Raised when a local image cannot safely be submitted."""


class QwenClient:
    """Generate text with a Groq-hosted Qwen model.

    The Groq SDK is imported only when constructing a client, allowing callers
    with an injected test client to run without initializing network resources.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.model = model or os.getenv("QWEN_MODEL", DEFAULT_MODEL)
        self._client = client
        if self._client is None:
            resolved_api_key = api_key or os.getenv("GROQ_API_KEY")
            if not resolved_api_key:
                raise MissingAPIKeyError(
                    "Groq API key is missing. Set GROQ_API_KEY in the environment."
                )
            try:
                from groq import Groq
            except ImportError as exc:
                raise QwenClientError(
                    "Groq SDK is not installed. Install project dependencies with "
                    "'pip install -r backend/requirements.txt'."
                ) from exc
            # The SDK retries transient failures twice by default. Disable retries
            # so this reusable client never creates hidden repeated requests.
            self._client = Groq(api_key=resolved_api_key, max_retries=0)

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> str:
        """Submit system and user messages and return the generated text."""
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            self._raise_api_error(exc)

        return self._response_text(response)

    def generate_with_image(
        self,
        system_prompt: str,
        user_prompt: str,
        image_path: str | os.PathLike[str],
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> str:
        """Submit a local image as a base64 data URL with a text prompt."""
        path = Path(image_path)
        try:
            if not path.is_file():
                raise ImageInputError("Image input is missing or is not a file.")
            # Keep the base64 data URL below Groq's 20 MB request image limit.
            if path.stat().st_size == 0 or path.stat().st_size > 15 * 1024 * 1024:
                raise ImageInputError("Image input is empty or exceeds the 15 MB limit.")
            mime_type, _ = mimetypes.guess_type(path.name)
            if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise ImageInputError("Image input must be JPEG, PNG, or WebP.")
            encoded_image = base64.b64encode(path.read_bytes()).decode("ascii")
        except ImageInputError:
            raise
        except OSError:
            raise ImageInputError("Image input could not be read.") from None

        response = self._create_completion(
            [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{encoded_image}"
                            },
                        },
                    ],
                },
            ],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return self._response_text(response)

    def _create_completion(
        self, messages: list[dict[str, Any]], *, temperature: float, max_tokens: int
    ) -> Any:
        try:
            return self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            self._raise_api_error(exc)

    @staticmethod
    def _response_text(response: Any) -> str:
        choices = getattr(response, "choices", None)
        message = getattr(choices[0], "message", None) if choices else None
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise EmptyModelResponseError("Qwen returned an empty text response.")
        return content.strip()

    @staticmethod
    def _raise_api_error(error: Exception) -> None:
        """Translate Groq SDK failures into stable, key-safe client errors."""
        error_type = type(error).__name__
        if error_type == "AuthenticationError":
            raise QwenAuthenticationError(
                "Groq authentication failed. Check the configured GROQ_API_KEY."
            ) from error
        if error_type == "RateLimitError":
            raise QwenRateLimitError(
                "Groq rate limit exceeded. Try again after the provider retry guidance.",
                provider_metadata=_safe_rate_limit_metadata(error),
            ) from error
        if error_type in {"APIConnectionError", "APITimeoutError"}:
            raise QwenAPIError("Could not connect to the Groq API.") from error
        if error_type in {"APIError", "APIStatusError", "APIConnectionError"} or error_type.endswith(
            "Error"
        ):
            raise QwenAPIError("Groq API request failed.") from error
        raise QwenAPIError("Unexpected error while requesting Qwen text.") from error


def _safe_rate_limit_metadata(error: Exception) -> dict[str, str]:
    """Keep only short, allowlisted rate-limit headers and provider identifiers."""
    allowed_headers = {
        "retry-after",
        "x-ratelimit-limit-requests",
        "x-ratelimit-remaining-requests",
        "x-ratelimit-reset-requests",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-tokens",
    }
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    metadata: dict[str, str] = {}
    if headers is not None:
        try:
            pairs = headers.items()
        except AttributeError:
            pairs = ()
        for key, value in pairs:
            normalized_key = str(key).casefold()
            normalized_value = str(value).strip()
            if normalized_key in allowed_headers and normalized_value and len(normalized_value) <= 48:
                if all(char.isalnum() or char in " .,:+-/" for char in normalized_value):
                    metadata[normalized_key] = normalized_value

    body = getattr(error, "body", None)
    provider_error = body.get("error", body) if isinstance(body, dict) else None
    if isinstance(provider_error, dict):
        for key in ("code", "type"):
            value = provider_error.get(key)
            if isinstance(value, str) and value and len(value) <= 80:
                if all(char.isalnum() or char in "_.-" for char in value):
                    metadata[f"provider_{key}"] = value
    return metadata


__all__ = [
    "DEFAULT_MODEL",
    "EmptyModelResponseError",
    "MissingAPIKeyError",
    "QwenAPIError",
    "QwenAuthenticationError",
    "QwenClient",
    "QwenClientError",
    "QwenRateLimitError",
    "_safe_rate_limit_metadata",
]
