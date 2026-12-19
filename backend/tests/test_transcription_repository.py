from concurrent.futures import ThreadPoolExecutor

import pytest

from app.services.transcription_repository import (
    IdempotencyConflictError,
    InvalidJobTransitionError,
    JobNotFoundError,
    TranscriptionJobRepository,
)


def test_create_get_and_status_transitions(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    job, created = repository.create_or_get_active("uploads/example.mp3", "auto")

    assert created is True
    assert job.status == "pending"
    assert repository.get(job.transcription_id) == job

    processing = repository.transition(job.transcription_id, "processing")
    assert processing.status == "processing"
    completed = repository.transition(
        job.transcription_id,
        "completed",
        transcript={"source_language": "te", "text": "అన్నం", "segments": [], "detected_languages": ["te"]},
    )
    assert completed.status == "completed"
    assert completed.transcript["text"] == "అన్నం"
    assert completed.error_code is None


def test_failed_status_keeps_only_supplied_safe_error(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    job, _ = repository.create_or_get_active("uploads/example.wav")
    failed = repository.transition(
        job.transcription_id,
        "failed",
        error_code="media_probe_failed",
        error_message="Unable to inspect this media file.",
    )
    assert failed.status == "failed"
    assert failed.error_code == "media_probe_failed"


def test_rejects_invalid_transitions_and_missing_jobs(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    job, _ = repository.create_or_get_active("uploads/example.wav")
    with pytest.raises(InvalidJobTransitionError):
        repository.transition(job.transcription_id, "completed")
    with pytest.raises(JobNotFoundError):
        repository.transition("unknown", "processing")


def test_active_job_deduplication_and_idempotency_conflicts(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    first, created = repository.create_or_get_active(
        "uploads/example.mp4", "auto", "request-key-0001"
    )
    duplicate, duplicate_created = repository.create_or_get_active(
        "uploads/example.mp4", "auto", "request-key-0001"
    )
    assert created is True
    assert duplicate_created is False
    assert duplicate.transcription_id == first.transcription_id

    alias, alias_created = repository.create_or_get_active("uploads/example.mp4", "auto")
    assert alias_created is False
    assert alias.transcription_id == first.transcription_id

    with pytest.raises(IdempotencyConflictError):
        repository.create_or_get_active("uploads/other.mp4", "auto", "request-key-0001")


def test_concurrent_duplicate_submissions_create_one_active_job(tmp_path):
    path = tmp_path / "concurrent-jobs.sqlite3"

    def create_job(_):
        return TranscriptionJobRepository(path).create_or_get_active("uploads/same.mp4", "auto")

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(create_job, range(8)))
    assert sum(created for _, created in results) == 1
    assert len({job.transcription_id for job, _ in results}) == 1


def test_interrupted_processing_job_is_recovered_to_pending(tmp_path):
    repository = TranscriptionJobRepository(tmp_path / "recovery.sqlite3")
    job, _ = repository.create_or_get_active("uploads/restart.mp3")
    repository.transition(job.transcription_id, "processing")

    assert repository.recover_interrupted_jobs() == 1
    assert repository.get(job.transcription_id).status == "pending"
    assert repository.recover_interrupted_jobs() == 0


def test_concurrent_workers_cannot_claim_the_same_job(tmp_path):
    path = tmp_path / "claims.sqlite3"
    repository = TranscriptionJobRepository(path)
    repository.create_or_get_active("uploads/one.mp3")

    def claim(_):
        return TranscriptionJobRepository(path).claim_next_pending()

    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(claim, range(2)))
    assert sum(job is not None for job in claims) == 1
    assert next(job for job in claims if job is not None).status == "processing"
