from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
import time
from types import SimpleNamespace

import pytest

from app.services.audio_preparation import AudioChunk
from app.services.media import MediaValidationError
from app.services.transcription_provider import TranscriptionProviderError
from app.services.transcription_repository import TranscriptionJobRepository
from app.services.transcription_worker import TranscriptionWorker


class FakeMediaService:
    def __init__(self, temp_root: Path, failures=None):
        self.temp_root = temp_root
        self.failures = failures or {}
        self.temporary_paths = []
        self.keys_seen = []

    @contextmanager
    def prepare_media(self, s3_key):
        self.keys_seen.append(s3_key)
        if s3_key in self.failures:
            raise self.failures[s3_key]
        work = self.temp_root / f"media-{len(self.temporary_paths)}"
        work.mkdir()
        sample = work / "chunk.flac"
        sample.write_bytes(b"prepared audio")
        self.temporary_paths.append(work)
        chunk = AudioChunk(1, sample, 0, 3, 0, sample.stat().st_size)
        try:
            yield SimpleNamespace(audio_chunks=(chunk,))
        finally:
            sample.unlink(missing_ok=True)
            work.rmdir()


class FakeProviderResult:
    def as_dict(self):
        return {
            "text": "అసలు transcript",
            "source_language": "te",
            "detected_languages": ["te"],
            "segments": [{"start_seconds": 0.5, "end_seconds": 1.5, "text": "అసలు transcript", "uncertain": False}],
            "provider": "groq",
            "model": "whisper-large-v3",
            "processing_info": {"chunk_count": 1},
        }


class FakeProvider:
    def __init__(self, failure=None, on_call=None):
        self.failure = failure
        self.on_call = on_call
        self.calls = []

    def transcribe(self, chunks):
        self.calls.append(chunks)
        if self.on_call:
            self.on_call(chunks)
        if self.failure:
            raise self.failure
        return FakeProviderResult()


def make_job(repository, key="uploads/family.wav"):
    return repository.create_or_get_active(key)[0]


def make_worker(repository, tmp_path, *, media=None, provider=None, poll=0.01):
    media = media or FakeMediaService(tmp_path)
    provider = provider or FakeProvider()
    worker = TranscriptionWorker(
        repository,
        media_service_factory=lambda: media,
        provider_factory=lambda: provider,
        poll_interval_seconds=poll,
    )
    return worker, media, provider


def test_successful_job_persists_original_transcript_segments_and_provider_metadata(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    job = make_job(repository)
    worker, media, provider = make_worker(repository, tmp_path)

    assert worker.process_next_pending() is True
    saved = repository.get(job.transcription_id)
    assert saved.status == "completed"
    assert saved.transcript["text"] == "అసలు transcript"
    assert saved.transcript["segments"][0]["start_seconds"] == 0.5
    assert saved.transcript["provider"] == "groq"
    assert saved.transcript["model"] == "whisper-large-v3"
    assert provider.calls[0][0].path.suffix == ".flac"
    assert media.temporary_paths and not media.temporary_paths[0].exists()


@pytest.mark.parametrize(
    ("key", "error"),
    [
        ("uploads/invalid.wav", MediaValidationError("no_audio_stream", "No eligible audio stream", 422)),
        ("uploads/missing.wav", MediaValidationError("source_not_found", "Uploaded media object was not found", 404)),
    ],
)
def test_media_validation_and_missing_s3_objects_fail_job_safely(tmp_path, key, error):
    repository = TranscriptionJobRepository(tmp_path / f"{key.split('/')[-1]}.sqlite3")
    job = make_job(repository, key)
    media = FakeMediaService(tmp_path, {key: error})
    worker, _, _ = make_worker(repository, tmp_path, media=media)

    worker.process_next_pending()

    failed = repository.get(job.transcription_id)
    assert failed.status == "failed"
    assert failed.error_code == error.code
    assert error.message not in (failed.transcript or {}).get("text", "")


@pytest.mark.parametrize(
    ("code", "message", "http_status"),
    [
        ("provider_authentication_failed", "Speech provider rejected its credentials", 502),
        ("provider_rate_limited", "Speech provider rate limit was reached", 429),
        ("provider_timeout", "Speech provider request timed out", 504),
        ("provider_malformed_response", "Speech provider returned an invalid response", 502),
    ],
)
def test_provider_failures_are_persisted_safely_and_worker_continues(tmp_path, code, message, http_status):
    repository = TranscriptionJobRepository(tmp_path / f"{code}.sqlite3")
    job = make_job(repository)
    provider = FakeProvider(TranscriptionProviderError(code, message, http_status))
    worker, media, _ = make_worker(repository, tmp_path, provider=provider)

    assert worker.process_next_pending()

    failed = repository.get(job.transcription_id)
    assert failed.status == "failed"
    assert failed.error_code == code
    assert failed.error_message == message
    assert media.temporary_paths and not media.temporary_paths[0].exists()


def test_provider_unexpected_exception_is_sanitized_and_temp_files_are_cleaned(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "unexpected.sqlite3")
    job = make_job(repository)
    media = FakeMediaService(tmp_path)
    provider = FakeProvider(RuntimeError("sensitive transcript and credential details"))
    worker, _, _ = make_worker(repository, tmp_path, media=media, provider=provider)

    worker.process_next_pending()

    failed = repository.get(job.transcription_id)
    assert failed.status == "failed"
    assert failed.error_code == "processing_failed"
    assert "sensitive" not in failed.error_message
    assert not media.temporary_paths[0].exists()


def test_multiple_jobs_are_isolated_and_worker_continues_after_failure(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "multiple.sqlite3")
    failed_job = make_job(repository, "uploads/bad.wav")
    good_job = make_job(repository, "uploads/good.wav")
    media = FakeMediaService(
        tmp_path,
        {"uploads/bad.wav": MediaValidationError("media_probe_failed", "Unable to inspect this media file", 422)},
    )
    worker, _, _ = make_worker(repository, tmp_path, media=media)

    assert worker.process_next_pending()
    assert worker.process_next_pending()
    assert worker.process_next_pending() is False
    assert repository.get(failed_job.transcription_id).status == "failed"
    assert repository.get(good_job.transcription_id).status == "completed"


def test_restart_recovery_requeues_processing_job_and_worker_finishes_it(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "restart.sqlite3")
    job = make_job(repository)
    repository.transition(job.transcription_id, "processing")
    worker, _, _ = make_worker(repository, tmp_path)

    assert repository.recover_interrupted_jobs() == 1
    assert repository.get(job.transcription_id).status == "pending"
    assert worker.process_next_pending()
    assert repository.get(job.transcription_id).status == "completed"


def test_worker_start_and_shutdown_are_graceful(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "lifecycle.sqlite3")
    job = make_job(repository)
    worker, _, _ = make_worker(repository, tmp_path, poll=0.01)
    worker.start()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and repository.get(job.transcription_id).status != "completed":
        time.sleep(0.01)

    assert repository.get(job.transcription_id).status == "completed"
    assert worker.stop() is True


def test_shutdown_waits_for_active_job_then_stops(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "active-shutdown.sqlite3")
    job = make_job(repository)
    entered_provider = Event()
    release_provider = Event()

    def block_until_released(_chunks):
        entered_provider.set()
        assert release_provider.wait(2)

    provider = FakeProvider(on_call=block_until_released)
    worker, _, _ = make_worker(repository, tmp_path, provider=provider)
    worker.start()
    assert entered_provider.wait(2)

    stopped = []
    stopper = Thread(target=lambda: stopped.append(worker.stop()))
    stopper.start()
    time.sleep(0.03)
    assert stopper.is_alive()
    assert repository.get(job.transcription_id).status == "processing"

    release_provider.set()
    stopper.join(2)
    assert not stopper.is_alive()
    assert stopped == [True]
    assert repository.get(job.transcription_id).status == "completed"


def test_duplicate_submission_and_atomic_claim_prevent_duplicate_processing(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "duplicates.sqlite3")
    job, created = repository.create_or_get_active("uploads/one.wav")
    duplicate, duplicate_created = repository.create_or_get_active("uploads/one.wav")
    worker, _, provider = make_worker(repository, tmp_path)

    assert created is True and duplicate_created is False
    assert duplicate.transcription_id == job.transcription_id
    assert worker.process_next_pending() is True
    assert worker.process_next_pending() is False
    assert len(provider.calls) == 1
