"""Normalize extracted media audio and make provider-ready timeline chunks."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from app.core.config import Settings


class AudioPreparationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class AudioChunk:
    index: int
    path: Path
    start_seconds: float
    end_seconds: float
    overlap_before_seconds: float
    size_bytes: int

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds


@dataclass(frozen=True)
class PreparedAudio:
    normalized_path: Path
    chunks: tuple[AudioChunk, ...]
    duration_seconds: float
    sample_rate: int
    channels: int
    encoding: str
    warnings: tuple[str, ...] = ()
    missing_intervals: tuple[tuple[float, float], ...] = ()


class AudioPreparationService:
    """Create mono 16 kHz lossless audio and bounded, ordered chunks.

    Chunk offsets are on the original recording timeline. Each chunk is encoded
    independently from the normalized file; overlapping intervals intentionally
    repeat a small boundary region for later transcript reconciliation.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def prepare(self, source_audio: Path, duration_seconds: float, temp_dir: Path) -> PreparedAudio:
        if not source_audio.is_file() or source_audio.stat().st_size <= 0:
            raise AudioPreparationError("invalid_audio", "Audio input is missing or empty")
        if duration_seconds <= 0:
            raise AudioPreparationError("invalid_audio_duration", "Audio duration must be positive")

        deadline = time.monotonic() + self.settings.audio_preparation_timeout_seconds
        normalized = temp_dir / f"normalized-{uuid4().hex}.flac"
        remaining = self._remaining_temp_bytes(temp_dir)
        if remaining <= 0:
            raise AudioPreparationError("temporary_storage_limit", "No temporary space remains for normalized audio", 413)
        audio_filters = ["aresample=async=1:first_pts=0"]
        if self.settings.audio_denoise_enabled:
            audio_filters.append("afftdn")
        if self.settings.audio_dynamic_normalization_enabled:
            audio_filters.append("dynaudnorm")
        normalize_command = [
            self.settings.ffmpeg_binary,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-fflags",
            "+discardcorrupt",
            "-err_detect",
            "ignore_err",
            "-i",
            str(source_audio),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            str(self.settings.audio_channels),
            "-ar",
            str(self.settings.audio_sample_rate),
            "-c:a",
            "flac",
            "-af",
            ",".join(audio_filters),
            "-fs",
            str(remaining),
            "-y",
            str(normalized),
        ]
        normalized_cleanly = self._run_ffmpeg(
            normalize_command, deadline, "audio_normalization_failed", allow_partial_output=True
        )
        if not normalized.is_file() or normalized.stat().st_size <= 0:
            raise AudioPreparationError("audio_normalization_failed", "FFmpeg produced no normalized audio")
        warnings: list[str] = []
        missing_intervals: list[tuple[float, float]] = []
        if not normalized_cleanly:
            warnings.append("partially_readable_audio")
        output_duration = self._probe_duration(normalized, deadline)
        prepared_duration = duration_seconds
        if output_duration is not None and output_duration + self.settings.audio_duration_tolerance_seconds < duration_seconds:
            prepared_duration = output_duration
            missing_intervals.append((max(0.0, output_duration), duration_seconds))
            warnings.append("audio_tail_unreadable")
        elif output_duration is None:
            warnings.append("normalized_audio_duration_unverified")
        if prepared_duration <= 0:
            raise AudioPreparationError("audio_normalization_failed", "Normalized audio duration is invalid")
        if normalized.stat().st_size >= remaining:
            raise AudioPreparationError("temporary_storage_limit", "Normalized audio exceeds the temporary storage limit", 413)

        chunks = self._chunk_normalized_audio(normalized, prepared_duration, temp_dir, deadline)
        return PreparedAudio(
            normalized_path=normalized,
            chunks=tuple(chunks),
            duration_seconds=prepared_duration,
            sample_rate=self.settings.audio_sample_rate,
            channels=self.settings.audio_channels,
            encoding="flac",
            warnings=tuple(warnings),
            missing_intervals=tuple(missing_intervals),
        )

    def _chunk_normalized_audio(
        self, normalized: Path, duration_seconds: float, temp_dir: Path, deadline: float
    ) -> list[AudioChunk]:
        normalized_size = normalized.stat().st_size
        if (
            normalized_size <= self.settings.audio_chunk_max_bytes
            and duration_seconds <= self.settings.audio_chunk_max_duration_seconds
        ):
            return [AudioChunk(1, normalized, 0.0, duration_seconds, 0.0, normalized_size)]

        windows: list[tuple[float, float]] = []
        start = 0.0
        while start < duration_seconds:
            end = min(start + self.settings.audio_chunk_max_duration_seconds, duration_seconds)
            windows.append((start, end))
            if end >= duration_seconds:
                break
            start = end - self.settings.audio_chunk_overlap_seconds

        encoded_intervals: list[tuple[Path, float, float, int]] = []
        for window_start, window_end in windows:
            self._encode_interval(
                normalized,
                window_start,
                window_end,
                temp_dir,
                deadline,
                encoded_intervals,
            )

        chunks: list[AudioChunk] = []
        for index, (path, start_seconds, end_seconds, size_bytes) in enumerate(encoded_intervals, start=1):
            overlap_before = 0.0
            if chunks:
                overlap_before = max(0.0, chunks[-1].end_seconds - start_seconds)
            chunks.append(
                AudioChunk(
                    index=index,
                    path=path,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    overlap_before_seconds=overlap_before,
                    size_bytes=size_bytes,
                )
            )
        return chunks

    def _encode_interval(
        self,
        normalized: Path,
        start_seconds: float,
        end_seconds: float,
        temp_dir: Path,
        deadline: float,
        output: list[tuple[Path, float, float, int]],
    ) -> None:
        if len(output) >= self.settings.audio_max_chunks:
            raise AudioPreparationError("too_many_audio_chunks", "Audio requires more chunks than the configured limit", 413)
        remaining = self._remaining_temp_bytes(temp_dir)
        if remaining <= 0:
            raise AudioPreparationError("temporary_storage_limit", "Audio chunks exceed the temporary storage limit", 413)

        chunk_path = temp_dir / f"chunk-{uuid4().hex}.flac"
        command = [
            self.settings.ffmpeg_binary,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{start_seconds:.6f}",
            "-i",
            str(normalized),
            "-t",
            f"{end_seconds - start_seconds:.6f}",
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            str(self.settings.audio_channels),
            "-ar",
            str(self.settings.audio_sample_rate),
            "-c:a",
            "flac",
            "-fs",
            str(min(remaining, self.settings.audio_chunk_max_bytes)),
            "-y",
            str(chunk_path),
        ]
        self._run_ffmpeg(command, deadline, "audio_chunking_failed")
        if not chunk_path.is_file() or chunk_path.stat().st_size <= 0:
            raise AudioPreparationError("audio_chunking_failed", "FFmpeg produced an empty audio chunk")

        chunk_size = chunk_path.stat().st_size
        output_limit = min(remaining, self.settings.audio_chunk_max_bytes)
        if chunk_size >= output_limit:
            chunk_path.unlink(missing_ok=True)
            if remaining <= self.settings.audio_chunk_max_bytes:
                raise AudioPreparationError("temporary_storage_limit", "Audio chunks exceed the temporary storage limit", 413)
            interval_duration = end_seconds - start_seconds
            minimum_split_size = max(0.25, self.settings.audio_chunk_overlap_seconds * 2 + 0.05)
            if interval_duration <= minimum_split_size:
                raise AudioPreparationError(
                    "audio_chunk_exceeds_provider_limit",
                    "Audio chunk remains over the configured byte limit at minimum split duration",
                    413,
                )
            midpoint = (start_seconds + end_seconds) / 2
            half_overlap = self.settings.audio_chunk_overlap_seconds / 2
            left_end = min(end_seconds, midpoint + half_overlap)
            right_start = max(start_seconds, midpoint - half_overlap)
            if left_end <= start_seconds or right_start >= end_seconds:
                raise AudioPreparationError("audio_chunking_failed", "Unable to subdivide an oversized audio chunk")
            self._encode_interval(normalized, start_seconds, left_end, temp_dir, deadline, output)
            self._encode_interval(normalized, right_start, end_seconds, temp_dir, deadline, output)
            return

        self._ensure_temp_limit(temp_dir)
        output.append((chunk_path, start_seconds, end_seconds, chunk_size))

    def _run_ffmpeg(
        self, command: list[str], deadline: float, error_code: str, *, allow_partial_output: bool = False
    ) -> bool:
        remaining_seconds = deadline - time.monotonic()
        if remaining_seconds <= 0:
            raise AudioPreparationError("audio_preparation_timeout", "Audio preparation exceeded its time limit", 504)
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=remaining_seconds,
                shell=False,
            )
        except FileNotFoundError:
            raise AudioPreparationError("media_tools_unavailable", "FFmpeg must be installed and available on PATH", 503) from None
        except subprocess.TimeoutExpired:
            raise AudioPreparationError("audio_preparation_timeout", "Audio preparation exceeded its time limit", 504) from None
        if result.returncode != 0:
            if allow_partial_output and Path(command[-1]).is_file() and Path(command[-1]).stat().st_size > 0:
                return False
            raise AudioPreparationError(error_code, "FFmpeg could not prepare this audio")
        return True

    def _probe_duration(self, path: Path, deadline: float) -> float | None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AudioPreparationError("audio_preparation_timeout", "Audio preparation exceeded its time limit", 504)
        command = [
            self.settings.ffprobe_binary, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ]
        try:
            result = subprocess.run(
                command, check=False, capture_output=True, text=True, timeout=remaining, shell=False
            )
        except FileNotFoundError:
            raise AudioPreparationError("media_tools_unavailable", "FFprobe must be installed and available on PATH", 503) from None
        except subprocess.TimeoutExpired:
            raise AudioPreparationError("audio_preparation_timeout", "Audio preparation exceeded its time limit", 504) from None
        if result.returncode != 0:
            return None
        try:
            duration = float(result.stdout.strip())
        except (TypeError, ValueError):
            return None
        return duration if math.isfinite(duration) and duration > 0 else None

    def _remaining_temp_bytes(self, temp_dir: Path) -> int:
        self._ensure_temp_limit(temp_dir)
        used = sum(path.stat().st_size for path in temp_dir.iterdir() if path.is_file())
        return self.settings.media_max_temp_bytes - used

    def _ensure_temp_limit(self, temp_dir: Path) -> None:
        used = sum(path.stat().st_size for path in temp_dir.iterdir() if path.is_file())
        if used > self.settings.media_max_temp_bytes:
            raise AudioPreparationError("temporary_storage_limit", "Prepared audio exceeds the temporary storage limit", 413)
