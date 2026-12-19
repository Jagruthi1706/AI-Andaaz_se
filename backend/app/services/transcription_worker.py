"""Single-process background orchestration for transcription jobs."""

from __future__ import annotations

import logging
from threading import Event, Thread
from typing import Callable

from app.services.media import MediaProcessingService, MediaValidationError, get_media_service
from app.services.transcription_provider import (
    TranscriptionProvider,
    TranscriptionProviderError,
    get_transcription_provider,
)
from app.services.transcription_repository import TranscriptionJob, TranscriptionJobRepository

logger = logging.getLogger(__name__)


class TranscriptionWorker:
    """Poll SQLite, atomically claim one job, and run it outside API handlers."""

    def __init__(
        self,
        repository: TranscriptionJobRepository,
        *,
        media_service_factory: Callable[[], MediaProcessingService] = get_media_service,
        provider_factory: Callable[[], TranscriptionProvider] = get_transcription_provider,
        poll_interval_seconds: float = 1.0,
    ) -> None:
        if poll_interval_seconds <= 0:
            raise ValueError("Worker polling interval must be positive")
        self.repository = repository
        self.media_service_factory = media_service_factory
        self.provider_factory = provider_factory
        self.poll_interval_seconds = poll_interval_seconds
        self._stop_event = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run, name="andaaz-se-transcription-worker", daemon=True)
        self._thread.start()

    def stop(self) -> bool:
        """Stop accepting more jobs and wait for the active job to finish."""
        self._stop_event.set()
        thread = self._thread
        if thread is None:
            return True
        thread.join()
        return not thread.is_alive()

    def process_next_pending(self) -> bool:
        """Process one queued job; exposed for deterministic tests and operations."""
        try:
            job = self.repository.claim_next_pending()
        except Exception:
            logger.warning("Transcription worker could not claim a job")
            return False
        if job is None:
            return False
        self._process_claimed_job(job)
        return True

    def _run(self) -> None:
        while not self._stop_event.is_set():
            processed = self.process_next_pending()
            if not processed:
                self._stop_event.wait(self.poll_interval_seconds)

    def _process_claimed_job(self, job: TranscriptionJob) -> None:
        try:
            media_service = self.media_service_factory()
            with media_service.prepare_media(job.s3_key) as prepared_media:
                result = self.provider_factory().transcribe(prepared_media.audio_chunks)
                transcript = result.as_dict()
                audio_warnings = getattr(prepared_media, "audio_warnings", ())
                missing_audio_intervals = getattr(prepared_media, "missing_audio_intervals", ())
                if audio_warnings or missing_audio_intervals:
                    transcript["warnings"] = list(audio_warnings)
                    transcript["missing_intervals"] = [
                        {"start_seconds": start, "end_seconds": end}
                        for start, end in missing_audio_intervals
                    ]
                    transcript.setdefault("processing_info", {})["audio_integrity_status"] = "partially_readable"
                else:
                    transcript.setdefault("processing_info", {})["audio_integrity_status"] = "verified"
            self.repository.transition(job.transcription_id, "completed", transcript=transcript)
        except MediaValidationError as exc:
            self._mark_failed(job, exc.code, exc.message)
        except TranscriptionProviderError as exc:
            self._mark_failed(job, exc.code, exc.message)
        except Exception:
            # Never log raw exceptions: provider/network exceptions may contain request data.
            self._mark_failed(
                job,
                "processing_failed",
                "Transcription processing failed unexpectedly",
            )

    def _mark_failed(self, job: TranscriptionJob, code: str, message: str) -> None:
        try:
            self.repository.transition(
                job.transcription_id,
                "failed",
                error_code=code,
                error_message=message,
            )
            logger.warning("Transcription job %s failed with code %s", job.transcription_id, code)
        except Exception:
            # Keep the worker alive; a still-processing row is reclaimed on restart.
            logger.warning("Could not persist transcription failure for job %s", job.transcription_id)

