"""Bounded image validation and video frame preparation via FFmpeg/FFprobe."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Iterator
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound
from PIL import Image, UnidentifiedImageError

from app.core.config import Settings, get_settings
from app.services.media import MediaProcessingService, MediaValidationError, get_media_service
from app.services.s3 import get_s3_service


class VisualMediaError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 422,
        *,
        diagnostics: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.diagnostics = diagnostics


@dataclass(frozen=True)
class PreparedImage:
    path: Path
    width: int
    height: int
    content_type: str


@dataclass(frozen=True)
class VideoFrame:
    frame_id: str
    path: Path
    timestamp_seconds: float | None
    extraction_method: str


@dataclass(frozen=True)
class PreparedVideo:
    local_path: Path
    duration_seconds: float
    width: int
    height: int
    frame_rate: str | None
    video_codec: str | None
    has_audio: bool
    frames: tuple[VideoFrame, ...]
    warnings: tuple[str, ...]


class ImageProcessingService:
    SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.s3_client = get_s3_service().client

    @contextmanager
    def prepare_image(self, asset: dict) -> Iterator[PreparedImage]:
        content_type = asset["content_type"]
        if content_type not in self.SUPPORTED_IMAGE_TYPES:
            raise VisualMediaError("unsupported_image_type", "Image format is not supported for analysis", 415)
        size_bytes = int(asset["size_bytes"])
        if size_bytes <= 0 or size_bytes > self.settings.image_max_size_bytes:
            raise VisualMediaError("image_size_invalid", "Image is empty or exceeds the configured image limit", 413)
        with tempfile.TemporaryDirectory(prefix="andaaz-se-image-") as directory:
            temp_dir = Path(directory)
            source = temp_dir / f"source-{uuid4().hex}{_image_suffix(content_type)}"
            self._download(asset["object_key"], source, size_bytes)
            probe = self._probe(source)
            streams = probe.get("streams", [])
            if not streams or not isinstance(streams[0], dict):
                raise VisualMediaError("invalid_image", "Image content could not be decoded")
            width, height = int(streams[0].get("width", 0)), int(streams[0].get("height", 0))
            codec = streams[0].get("codec_name")
            if width <= 0 or height <= 0:
                raise VisualMediaError("invalid_image", "Image dimensions could not be verified")
            expected_codecs = {
                "image/jpeg": {"mjpeg"},
                "image/png": {"png"},
                "image/webp": {"webp"},
                "image/heic": {"hevc", "mjpeg"},
                "image/heif": {"hevc", "mjpeg"},
            }
            if codec not in expected_codecs.get(content_type, set()):
                raise VisualMediaError("image_content_type_mismatch", "Image bytes do not match the declared content type", 415)
            if width > self.settings.image_max_dimension or height > self.settings.image_max_dimension:
                raise VisualMediaError("image_dimensions_too_large", "Image dimensions exceed the configured limit", 413)
            if width * height > self.settings.image_max_pixels:
                raise VisualMediaError("image_pixel_limit", "Image pixel count exceeds the configured limit", 413)
            jpeg = temp_dir / f"prepared-{uuid4().hex}.jpg"
            command = [
                self.settings.ffmpeg_binary,
                "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(source),
                "-frames:v", "1", "-vf",
                f"scale={self.settings.visual_frame_max_dimension}:{self.settings.visual_frame_max_dimension}:force_original_aspect_ratio=decrease",
                "-q:v", "3", "-y", str(jpeg),
            ]
            self._run(command, self.settings.media_extract_timeout_seconds, "image_decode_failed")
            if not jpeg.is_file() or jpeg.stat().st_size <= 0 or jpeg.stat().st_size > 5 * 1024 * 1024:
                raise VisualMediaError("image_decode_failed", "Unable to create a bounded analysis image")
            yield PreparedImage(jpeg, width, height, content_type)

    def _download(self, key: str, destination: Path, expected_size: int) -> None:
        try:
            response = self.s3_client.get_object(Bucket=self.settings.s3_bucket, Key=key)
            body = response["Body"]
        except (BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound):
            raise VisualMediaError("image_download_failed", "Unable to retrieve the uploaded image", 503) from None
        received = 0
        try:
            with body, destination.open("xb") as output:
                while block := body.read(1024 * 1024):
                    received += len(block)
                    if received > self.settings.image_max_size_bytes:
                        raise VisualMediaError("image_too_large", "Image exceeds the configured limit", 413)
                    output.write(block)
        except VisualMediaError:
            raise
        except (OSError, BotoCoreError, ClientError):
            raise VisualMediaError("image_download_failed", "Unable to retrieve the uploaded image", 503) from None
        if received != expected_size:
            raise VisualMediaError("image_size_mismatch", "Downloaded image size did not match S3 metadata")

    def _probe(self, source: Path) -> dict:
        command = [
            self.settings.ffprobe_binary, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height", "-of", "json", str(source),
        ]
        result = self._run(command, self.settings.media_probe_timeout_seconds, "invalid_image")
        try:
            return json.loads(result.stdout)
        except (TypeError, json.JSONDecodeError):
            raise VisualMediaError("invalid_image", "Image content could not be inspected") from None

    @staticmethod
    def _run(command: list[str], timeout: int, code: str) -> subprocess.CompletedProcess:
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, shell=False, check=False)
        except FileNotFoundError:
            raise VisualMediaError("media_tools_unavailable", "FFmpeg and FFprobe must be available on PATH", 503) from None
        except subprocess.TimeoutExpired:
            raise VisualMediaError("visual_processing_timeout", "Visual media processing exceeded its time limit", 504) from None
        if result.returncode != 0:
            raise VisualMediaError(code, "Visual media could not be decoded")
        return result


class VideoFrameExtractionService:
    def __init__(self, settings: Settings | None = None, media_service: MediaProcessingService | None = None) -> None:
        self.settings = settings or get_settings()
        self.media_service = media_service or get_media_service()

    @contextmanager
    def prepare_video(self, s3_key: str) -> Iterator[PreparedVideo]:
        try:
            source = self.media_service.inspect_object(s3_key)
        except MediaValidationError as exc:
            raise VisualMediaError(exc.code, exc.message, exc.status_code) from None
        if not source.content_type.startswith("video/"):
            raise VisualMediaError("not_a_video", "Media asset is not a video", 415)
        with tempfile.TemporaryDirectory(prefix="andaaz-se-video-") as directory:
            temp_dir = Path(directory)
            input_path = temp_dir / f"source-{uuid4().hex}{_video_suffix(source.content_type)}"
            try:
                self.media_service._download_to_file(source, input_path)
                probe = self.media_service._probe(input_path)
            except MediaValidationError as exc:
                raise VisualMediaError(exc.code, exc.message, exc.status_code) from None
            streams = probe.get("streams", [])
            video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
            if not isinstance(video_stream, dict):
                raise VisualMediaError("no_video_stream", "Video has no readable video stream")
            duration = _duration(probe)
            if duration <= 0:
                raise VisualMediaError("invalid_video_duration", "Video duration could not be verified")
            if duration > self.settings.media_max_duration_seconds:
                raise VisualMediaError("video_too_long", "Video exceeds the configured duration limit", 413)
            width, height = int(video_stream.get("width", 0)), int(video_stream.get("height", 0))
            if width <= 0 or height <= 0 or width * height > self.settings.image_max_pixels:
                raise VisualMediaError("video_dimensions_invalid", "Video resolution is invalid or exceeds the configured pixel limit", 413)
            audio_present = any(stream.get("codec_type") == "audio" for stream in streams)
            frames, warnings = self._extract_frames(input_path, temp_dir)
            yield PreparedVideo(
                local_path=input_path,
                duration_seconds=duration,
                width=width,
                height=height,
                frame_rate=video_stream.get("r_frame_rate"),
                video_codec=video_stream.get("codec_name"),
                has_audio=audio_present,
                frames=tuple(frames),
                warnings=tuple(warnings),
            )

    def _extract_frames(self, video: Path, temp_dir: Path) -> tuple[list[VideoFrame], list[str]]:
        warnings: list[str] = []
        candidates: list[VideoFrame] = []
        diagnostics: list[str] = []
        extraction_specs = [
            ("periodic", f"fps=1/{self.settings.visual_frame_interval_seconds}"),
            ("scene_change", f"select='gt(scene\\,{self.settings.visual_scene_threshold})'"),
            ("key_frame", "select='eq(pict_type\\,I)'"),
            (
                "fallback_periodic",
                f"fps=1/{self.settings.visual_frame_interval_seconds},showinfo",
            ),
        ]
        frame_cap = self.settings.visual_max_frames_per_video
        for method, selection_filter in extraction_specs:
            if method == "fallback_periodic" and candidates:
                break
            prefix = temp_dir / f"{method}-{uuid4().hex}-%05d.jpg"
            scale_filter = (
                f"scale={self.settings.visual_frame_max_dimension}:"
                f"{self.settings.visual_frame_max_dimension}:force_original_aspect_ratio=decrease"
            )
            filter_graph = (
                f"{selection_filter},{scale_filter}"
                if method == "fallback_periodic"
                else f"{selection_filter},mpdecimate,showinfo,{scale_filter}"
            )
            command = [
                self.settings.ffmpeg_binary, "-nostdin", "-hide_banner", "-loglevel", "info",
                "-i", str(video), "-map", "0:v:0", "-an", "-sn", "-dn",
                "-vf", filter_graph, "-frames:v", str(frame_cap),
                "-fps_mode", "vfr", "-q:v", "4", "-y", str(prefix),
            ]
            try:
                result = subprocess.run(
                    command, capture_output=True, text=True, timeout=self.settings.media_extract_timeout_seconds,
                    shell=False, check=False,
                )
            except FileNotFoundError:
                raise VisualMediaError(
                    "media_tools_unavailable", "FFmpeg must be available on PATH", 503,
                    diagnostics=(f"{method}:executable_not_found",),
                ) from None
            except subprocess.TimeoutExpired:
                diagnostics.append(f"{method}:timeout")
                warnings.append(f"{method}_extraction_timeout")
                continue
            paths = sorted(temp_dir.glob(prefix.name.replace("%05d", "*")))
            timestamps = [float(value) for value in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", result.stderr or "")]
            readable_paths: list[Path] = []
            for path in paths:
                try:
                    with Image.open(path) as image:
                        image.verify()
                    if path.stat().st_size > 0:
                        readable_paths.append(path)
                    else:
                        path.unlink(missing_ok=True)
                except (OSError, ValueError, UnidentifiedImageError):
                    path.unlink(missing_ok=True)
            if result.returncode != 0:
                warnings.append(f"{method}_partial_or_failed")
            if result.returncode != 0 or not readable_paths:
                status = f"exit_{result.returncode}" if result.returncode else "no_readable_output"
                detail = _safe_ffmpeg_detail(result.stderr or "")
                diagnostics.append(f"{method}:{status}" + (f":{detail}" if detail else ""))
            for index, path in enumerate(readable_paths):
                timestamp = timestamps[index] if index < len(timestamps) else None
                if timestamp is None:
                    warnings.append("frame_timestamp_unavailable")
                candidates.append(VideoFrame(str(uuid4()), path, timestamp, method))

        candidates.sort(key=lambda frame: (frame.timestamp_seconds is None, frame.timestamp_seconds or 0.0, frame.extraction_method))
        deduplicated: list[VideoFrame] = []
        hashes: set[str] = set()
        for frame in candidates:
            digest = hashlib.sha256(frame.path.read_bytes()).hexdigest()
            same_time = (
                frame.timestamp_seconds is not None
                and any(
                    prior.timestamp_seconds is not None
                    and abs(prior.timestamp_seconds - frame.timestamp_seconds) < 0.5
                    for prior in deduplicated
                )
            )
            if digest in hashes or same_time:
                frame.path.unlink(missing_ok=True)
                continue
            hashes.add(digest)
            deduplicated.append(frame)
        maximum = self.settings.visual_max_frames_per_video
        if len(deduplicated) > maximum:
            indexes = {round(i * (len(deduplicated) - 1) / (maximum - 1)) for i in range(maximum)} if maximum > 1 else {0}
            keep = []
            for index, frame in enumerate(deduplicated):
                if index in indexes:
                    keep.append(frame)
                else:
                    frame.path.unlink(missing_ok=True)
            deduplicated = keep
        if not deduplicated:
            raise VisualMediaError(
                "no_video_frames",
                "No readable video frames could be extracted by periodic, scene-change, or keyframe passes.",
                diagnostics=tuple(diagnostics),
            )
        return deduplicated, list(dict.fromkeys(warnings))


def _safe_ffmpeg_detail(stderr: str) -> str:
    """Return a short FFmpeg error hint without retaining local paths."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    relevant = [
        line for line in lines
        if any(token in line.casefold() for token in (
            "error", "invalid", "failed", "could not", "cannot", "no such", "unknown",
        ))
    ]
    if not relevant:
        return ""
    value = relevant[-1]
    value = re.sub(r"(?i)[a-z]:\\[^\s\"']+", "<local-path>", value)
    value = re.sub(r"(?<![\w:])/(?:[^\s\"']+)", "<local-path>", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:200]


def _image_suffix(content_type: str) -> str:
    return {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif"}.get(content_type, ".img")


def _video_suffix(content_type: str) -> str:
    return {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm", "video/x-matroska": ".mkv"}.get(content_type, ".video")


def _duration(probe: dict) -> float:
    try:
        return float(probe.get("format", {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0
