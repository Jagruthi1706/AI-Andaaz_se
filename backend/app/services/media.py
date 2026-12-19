"""Bounded, private S3 media inspection and temporary audio preparation."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Iterator
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound

from app.core.config import Settings, get_settings
from app.services.audio_preparation import AudioChunk, AudioPreparationService
from app.services.s3 import get_s3_service


class MediaValidationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class MediaObjectInfo:
    s3_key: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class PreparedMedia:
    source: MediaObjectInfo
    local_media_path: Path
    audio_path: Path
    duration_seconds: float
    has_video: bool
    audio_chunks: tuple[AudioChunk, ...]
    sample_rate: int
    channels: int
    audio_encoding: str
    audio_warnings: tuple[str, ...] = ()
    missing_audio_intervals: tuple[tuple[float, float], ...] = ()


class MediaProcessingService:
    def __init__(self, s3_client, settings: Settings) -> None:
        self.s3_client = s3_client
        self.settings = settings

    def inspect_object(self, s3_key: str) -> MediaObjectInfo:
        self._validate_key(s3_key)
        try:
            head = self.s3_client.head_object(Bucket=self.settings.s3_bucket, Key=s3_key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise MediaValidationError("source_not_found", "Uploaded media object was not found", 404) from None
            if code in {"403", "AccessDenied"}:
                raise MediaValidationError("source_access_denied", "Backend cannot access this media object", 403) from None
            raise MediaValidationError("storage_unavailable", "Unable to inspect the media object", 503) from None
        except (NoCredentialsError, ProfileNotFound, BotoCoreError):
            raise MediaValidationError("storage_unavailable", "Media storage is unavailable", 503) from None

        content_type = str(head.get("ContentType", "")).split(";", 1)[0].strip().lower()
        size_bytes = int(head.get("ContentLength", -1))
        if content_type not in self.settings.allowed_content_types or not (
            content_type.startswith("audio/") or content_type.startswith("video/")
        ):
            raise MediaValidationError("unsupported_media_type", "Only supported audio and video objects can be transcribed", 415)
        if size_bytes <= 0:
            raise MediaValidationError("empty_media", "Media object is empty", 422)
        if size_bytes > self.settings.max_upload_size_bytes:
            raise MediaValidationError("media_too_large", "Media object exceeds the configured size limit", 413)
        if size_bytes > self.settings.media_max_temp_bytes:
            raise MediaValidationError("temporary_storage_limit", "Media object exceeds temporary processing capacity", 413)
        return MediaObjectInfo(s3_key=s3_key, content_type=content_type, size_bytes=size_bytes)

    @contextmanager
    def prepare_media(self, s3_key: str) -> Iterator[PreparedMedia]:
        source = self.inspect_object(s3_key)
        with tempfile.TemporaryDirectory(prefix="andaaz-se-media-") as temporary_directory:
            temp_dir = Path(temporary_directory)
            suffix = _CONTENT_TYPE_SUFFIX.get(source.content_type, ".media")
            # A random local name avoids path traversal and collisions from user metadata.
            local_path = temp_dir / f"source-{uuid4().hex}{suffix}"
            self._download_to_file(source, local_path)
            probe = self._probe(local_path)
            streams = probe.get("streams", [])
            stream_types = {stream.get("codec_type") for stream in streams}
            has_video = "video" in stream_types
            has_audio = "audio" in stream_types
            if not has_audio or (source.content_type.startswith("video/") and not has_video):
                raise MediaValidationError("no_audio_stream", "Media does not contain an eligible audio stream", 422)
            if source.content_type.startswith("audio/") and has_video:
                raise MediaValidationError("media_type_mismatch", "Stored content type does not match the media streams", 422)
            duration = _media_duration(probe)
            if duration <= 0:
                raise MediaValidationError("invalid_media_duration", "Unable to determine media duration", 422)
            if duration > self.settings.media_max_duration_seconds:
                raise MediaValidationError("media_too_long", "Media exceeds the configured duration limit", 413)

            prepared_audio = AudioPreparationService(self.settings).prepare(local_path, duration, temp_dir)

            yield PreparedMedia(
                source=source,
                local_media_path=local_path,
                audio_path=prepared_audio.normalized_path,
                duration_seconds=prepared_audio.duration_seconds,
                has_video=has_video,
                audio_chunks=prepared_audio.chunks,
                sample_rate=prepared_audio.sample_rate,
                channels=prepared_audio.channels,
                audio_encoding=prepared_audio.encoding,
                audio_warnings=prepared_audio.warnings,
                missing_audio_intervals=prepared_audio.missing_intervals,
            )

    @staticmethod
    def _validate_key(s3_key: str) -> None:
        parts = s3_key.split("/")
        if (
            not s3_key.startswith("uploads/")
            or any(part in {"", ".", ".."} for part in parts)
            or "\x00" in s3_key
        ):
            raise MediaValidationError("invalid_s3_key", "s3_key must identify an object under uploads/", 400)

    def _download_to_file(self, source: MediaObjectInfo, destination: Path) -> None:
        try:
            result = self.s3_client.get_object(Bucket=self.settings.s3_bucket, Key=source.s3_key)
            body = result["Body"]
        except (NoCredentialsError, ProfileNotFound, BotoCoreError, ClientError):
            raise MediaValidationError("media_download_failed", "Unable to retrieve the uploaded media", 503) from None

        deadline = time.monotonic() + self.settings.media_download_timeout_seconds
        bytes_written = 0
        try:
            with body, destination.open("xb") as output:
                while True:
                    if time.monotonic() > deadline:
                        raise MediaValidationError("media_download_timeout", "Media download exceeded its time limit", 504)
                    chunk = body.read(1024 * 1024)
                    if not chunk:
                        break
                    bytes_written += len(chunk)
                    if bytes_written > self.settings.max_upload_size_bytes or bytes_written > self.settings.media_max_temp_bytes:
                        raise MediaValidationError("media_too_large", "Downloaded media exceeds the configured size limit", 413)
                    output.write(chunk)
        except MediaValidationError:
            raise
        except (OSError, BotoCoreError, ClientError):
            raise MediaValidationError("media_download_failed", "Unable to retrieve the uploaded media", 503) from None
        if bytes_written != source.size_bytes:
            raise MediaValidationError("media_size_mismatch", "Downloaded media size did not match S3 metadata", 422)

    def _probe(self, media_path: Path) -> dict:
        command = [
            self.settings.ffprobe_binary,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,duration,codec_name,width,height,r_frame_rate",
            "-of",
            "json",
            str(media_path),
        ]
        result = self._run_tool(command, self.settings.media_probe_timeout_seconds, "media_probe_failed")
        try:
            return json.loads(result.stdout)
        except (TypeError, json.JSONDecodeError):
            raise MediaValidationError("media_probe_failed", "Unable to inspect this media file", 422) from None

    @staticmethod
    def _run_tool(command: list[str], timeout_seconds: int, error_code: str) -> subprocess.CompletedProcess:
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
            )
        except FileNotFoundError:
            raise MediaValidationError("media_tools_unavailable", "FFmpeg and FFprobe must be installed and available on PATH", 503) from None
        except subprocess.TimeoutExpired:
            raise MediaValidationError("media_processing_timeout", "Media inspection or extraction exceeded its time limit", 504) from None
        if result.returncode != 0:
            raise MediaValidationError(error_code, "Unable to process this media file", 422)
        return result


def _media_duration(probe: dict) -> float:
    candidates = [probe.get("format", {}).get("duration")]
    candidates.extend(stream.get("duration") for stream in probe.get("streams", []))
    for candidate in candidates:
        try:
            duration = float(candidate)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            return duration
    return 0.0


_CONTENT_TYPE_SUFFIX = {
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
    "audio/webm": ".webm",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
}


def get_media_service() -> MediaProcessingService:
    settings = get_settings()
    s3 = get_s3_service()
    return MediaProcessingService(s3.client, settings)
