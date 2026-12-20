"""Private, read-only adapter for backend-authorized uploads. No HTTP routes."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field
import errno
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Callable

import boto3
from botocore.exceptions import (BotoCoreError, ClientError, ConnectTimeoutError,
                                NoCredentialsError, PartialCredentialsError,
                                ProfileNotFound, ReadTimeoutError)

from app.core.config import Settings, get_settings
from app.services.media import MediaProcessingService, MediaValidationError
from app.services.s3 import get_s3_service
from app.services.visual_media import VisualMediaError
from ..transcribe import _binary, transcribe_file
from .frame_extractor import extract_frames
from .image_processor import process_photo, validate_image
from .media_validator import MediaError, input_args, inspect_media, run
from .processor import process_media


SUFFIXES = {
    "video/mp4": (".mp4",), "video/webm": (".webm",),
    "audio/webm": (".webm",), "audio/mpeg": (".mp3",),
    "audio/mp4": (".m4a", ".mp4"), "audio/wav": (".wav",), "audio/x-wav": (".wav",),
    "image/jpeg": (".jpg", ".jpeg"), "image/png": (".png",),
}
MESSAGES = {
    "authorization_unavailable": "Authenticated upload ownership is unavailable.",
    "access_denied": "Access to this media is denied.",
    "not_found": "Media is unavailable.",
    "configuration": "Storage configuration is unavailable.",
    "credentials": "Storage credentials or profile are unavailable.",
    "expired": "Storage authorization has expired.",
    "changed": "The uploaded object changed.",
    "unsupported": "Unsupported media type.",
    "oversized": "Media exceeds the configured size limit.",
    "duration": "Media exceeds the configured duration limit.",
    "storage": "Insufficient temporary storage.",
    "timeout": "Media retrieval timed out.",
    "interrupted": "Incomplete media transfer.",
    "invalid": "Media validation failed.",
    "unavailable": "Storage service is unavailable.",
    "processing": "The requested media operation failed.",
}


class RetrievalError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])

    def as_dict(self):
        return {"ok": False, "error": {"code": self.code, "message": str(self)}}


@dataclass(frozen=True, repr=False)
class OwnedUpload:
    """Only an authenticated server-side ownership lookup may construct this."""
    asset_id: str
    owner_id: str
    key: str
    content_type: str
    size: int
    etag: str


def _storage(settings):
    # Check the configured named profile before any S3 operation.
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    identity = session.client("sts").get_caller_identity()
    if not re.fullmatch(r"arn:aws:(iam|sts)::\d{12}:(user|assumed-role)/.+", identity.get("Arn", "")):
        raise RetrievalError("credentials")
    service = get_s3_service()
    if service.bucket != settings.s3_bucket or service.prefix != settings.s3_upload_prefix.rstrip("/") + "/":
        raise RetrievalError("configuration")
    return service.client


def _check(upload, cfg):
    if not all((cfg.aws_profile, cfg.aws_region, cfg.s3_bucket, cfg.s3_upload_prefix)):
        raise RetrievalError("configuration")
    prefix = cfg.s3_upload_prefix.rstrip("/") + "/"
    try:
        MediaProcessingService._validate_key(upload.key)
    except MediaValidationError:
        raise RetrievalError("access_denied") from None
    match = re.fullmatch(re.escape(prefix) + r"[0-9a-f]{32}(\.[a-z0-9]+)", upload.key)
    if not match or not re.fullmatch(r'"[A-Za-z0-9_-]+"', upload.etag):
        raise RetrievalError("access_denied")
    mime = upload.content_type
    if mime not in cfg.allowed_content_types or match[1] not in SUFFIXES.get(mime, ()):
        raise RetrievalError("unsupported")
    if type(upload.size) is not int or upload.size <= 0:
        raise RetrievalError("invalid")
    if upload.size > cfg.max_upload_size_bytes or (mime.startswith("image/") and upload.size > cfg.image_max_size_bytes):
        raise RetrievalError("oversized")
    if upload.size > cfg.media_max_temp_bytes:
        raise RetrievalError("storage")
    return match[1]


def _download(client, upload, cfg, path):
    # A single conditional GET pins the authorized object and avoids a HEAD/GET race.
    deadline = monotonic() + cfg.media_download_timeout_seconds
    response = client.get_object(Bucket=cfg.s3_bucket, Key=upload.key, IfMatch=upload.etag)
    with closing(response["Body"]) as body:
        mime = response.get("ContentType", "").split(";")[0].strip().lower()
        declared = response.get("Metadata", {}).get("declared-size")
        if (response.get("ETag") != upload.etag or response.get("ContentLength") != upload.size
                or mime != upload.content_type or declared not in (None, str(upload.size))):
            raise RetrievalError("changed")
        remaining = upload.size
        with path.open("xb") as file:
            while True:
                timeout = deadline - monotonic()
                if timeout <= 0:
                    raise RetrievalError("timeout")
                if hasattr(body, "set_socket_timeout"):
                    body.set_socket_timeout(timeout)
                block = body.read(min(1024 * 1024, remaining + 1))
                if monotonic() > deadline:
                    raise RetrievalError("timeout")
                if not block:
                    break
                if len(block) > remaining:
                    raise RetrievalError("interrupted")
                file.write(block)
                remaining -= len(block)
        if remaining:
            raise RetrievalError("interrupted")


def _validate(path, upload, cfg):
    if upload.content_type.startswith("image/"):
        validate_image(path, cfg)
        return {"has_audio": False, "has_video": False}
    media = inspect_media(path, cfg.max_upload_size_bytes, binary=_binary(cfg.ffprobe_binary, "ffprobe"),
                          timeout=cfg.media_probe_timeout_seconds)
    if media["duration_seconds"] > cfg.media_max_duration_seconds:
        raise RetrievalError("duration")
    if media["has_video"] != upload.content_type.startswith("video/"):
        raise RetrievalError("invalid")
    run("ffmpeg", "-nostdin", "-xerror", "-err_detect", "explode", *input_args(path),
        "-map", "0:V?", "-map", "0:a?", "-f", "null", "-",
        binary=_binary(cfg.ffmpeg_binary, "ffmpeg"), timeout=cfg.media_extract_timeout_seconds)
    return media


@dataclass(repr=False)
class LocalMedia:
    """Internal paths are valid only inside the adapter context."""
    path: Path
    metadata: dict
    _cfg: Settings
    _stack: ExitStack
    _jobs: list = field(default_factory=list)

    def _space(self, required):
        if not self.path.is_file():
            raise RetrievalError("processing")
        roots = [self.path.parent] + [job.directory for job in self._jobs]
        used = sum(p.stat().st_size for root in roots for p in root.rglob("*") if p.is_file())
        available = min(self._cfg.media_max_temp_bytes - used, shutil.disk_usage(self.path.parent).free)
        if required > available:
            raise RetrievalError("storage")
        return available

    def audio(self):
        if not self.metadata["has_audio"]:
            raise RetrievalError("unsupported")
        self._space(int((self.metadata["duration_seconds"] + 1) * 32000) + 65536)
        result = process_media(self.path, self.path.parent, max_bytes=self._cfg.max_upload_size_bytes)
        if not result["ok"]:
            raise RetrievalError("processing")
        self._space(0)
        return result

    def frames(self):
        if self.metadata["has_video"]:
            prepare, count = extract_frames, 24
        elif not self.metadata["has_audio"]:
            prepare, count = process_photo, 1
        else:
            raise RetrievalError("unsupported")
        self._space(count * (768 * 768 * 4 + 65536))
        try:
            job = self._stack.enter_context(prepare(self.path, settings=self._cfg))
        except (VisualMediaError, MediaError, OSError) as exc:
            raise RetrievalError(_safe_error(exc)) from None
        self._jobs.append(job)
        self._space(0)
        return job.as_internal_result()

    def transcribe(self, *, language=None, prompt=None):
        if not self.metadata["has_audio"]:
            raise RetrievalError("unsupported")
        return transcribe_file(self.path, temp_budget=self._space(1), language=language, prompt=prompt)


def _safe_error(exc):
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code")
        if code in {"404", "NoSuchKey", "NotFound"}:
            return "not_found"
        if code in {"403", "AccessDenied", "Forbidden"}:
            return "access_denied"
        if code in {"ExpiredToken", "RequestExpired", "ExpiredTokenException"}:
            return "expired"
        if code in {"412", "PreconditionFailed"}:
            return "changed"
        if code in {"RequestTimeout", "RequestTimeoutException"}:
            return "timeout"
    if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError, TimeoutError)):
        return "timeout"
    if isinstance(exc, (ProfileNotFound, NoCredentialsError, PartialCredentialsError)):
        return "credentials"
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "storage"
    if isinstance(exc, (MediaError, VisualMediaError)):
        return "timeout" if exc.code == "timeout" else "invalid"
    if isinstance(exc, (BotoCoreError, OSError)):
        return "interrupted"
    return "unavailable"


class S3Media:
    def __init__(self, resolve_owned: Callable[[str, str], OwnedUpload | None] | None = None):
        self.resolve_owned = resolve_owned

    @contextmanager
    def open(self, principal_id, asset_id):
        if self.resolve_owned is None:
            raise RetrievalError("authorization_unavailable")
        if (not isinstance(principal_id, str) or not principal_id.strip()
                or not isinstance(asset_id, str) or not re.fullmatch(r"[\w-]{1,128}", asset_id)):
            raise RetrievalError("access_denied")
        try:
            upload = self.resolve_owned(principal_id, asset_id)
        except Exception:
            raise RetrievalError("authorization_unavailable") from None
        if not isinstance(upload, OwnedUpload) or upload.owner_id != principal_id or upload.asset_id != asset_id:
            raise RetrievalError("access_denied")
        with ExitStack() as stack:
            try:
                cfg = get_settings()
                suffix = _check(upload, cfg)
                root = Path(stack.enter_context(TemporaryDirectory(prefix="andaaz-s3-")))
                if shutil.disk_usage(root).free < upload.size:
                    raise RetrievalError("storage")
                path = root / ("source" + suffix)
                _download(_storage(cfg), upload, cfg, path)
                metadata = _validate(path, upload, cfg)
            except RetrievalError:
                raise
            except (ValueError, TypeError, KeyError):
                raise RetrievalError("configuration") from None
            except Exception as exc:
                raise RetrievalError(_safe_error(exc)) from None
            yield LocalMedia(path, metadata, cfg, stack)

