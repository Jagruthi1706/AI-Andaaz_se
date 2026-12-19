from fastapi.testclient import TestClient

from app.api.routes.transcriptions import get_job_repository
from app.main import app
from app.services.media import MediaValidationError
from app.services.transcription_repository import TranscriptionJobRepository


class FakeMedia:
    def inspect_object(self, s3_key):
        return None


def configure_test_dependencies(repository, monkeypatch):
    app.dependency_overrides[get_job_repository] = lambda: repository
    monkeypatch.setattr("app.api.routes.transcriptions.get_media_service", lambda: FakeMedia())


def test_create_and_get_transcription_job(tmp_path, monkeypatch):
    repository = TranscriptionJobRepository(tmp_path / "api-jobs.sqlite3")
    configure_test_dependencies(repository, monkeypatch)
    try:
        with TestClient(app) as client:
            accepted = client.post(
                "/api/v1/transcriptions",
                headers={"Idempotency-Key": "api-request-0001"},
                json={"s3_key": "uploads/example.mp3", "language_hint": "auto"},
            )
            transcription_id = accepted.json()["transcription_id"]
            fetched = client.get(f"/api/v1/transcriptions/{transcription_id}")
    finally:
        app.dependency_overrides.clear()

    assert accepted.status_code == 202
    assert accepted.json()["status"] == "pending"
    assert accepted.json()["status_url"].endswith(transcription_id)
    assert fetched.status_code == 200
    assert fetched.json()["s3_key"] == "uploads/example.mp3"


def test_duplicate_active_request_returns_existing_job(tmp_path, monkeypatch):
    repository = TranscriptionJobRepository(tmp_path / "api-jobs.sqlite3")
    configure_test_dependencies(repository, monkeypatch)
    try:
        with TestClient(app) as client:
            first = client.post(
                "/api/v1/transcriptions", json={"s3_key": "uploads/example.mp3"}
            )
            second = client.post(
                "/api/v1/transcriptions", json={"s3_key": "uploads/example.mp3"}
            )
    finally:
        app.dependency_overrides.clear()
    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["transcription_id"] == second.json()["transcription_id"]


def test_rejects_keys_outside_upload_prefix(tmp_path, monkeypatch):
    repository = TranscriptionJobRepository(tmp_path / "api-jobs.sqlite3")
    configure_test_dependencies(repository, monkeypatch)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/transcriptions", json={"s3_key": "private/file.mp3"}
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 400


def test_rejects_s3_media_validation_error_before_job_creation(tmp_path, monkeypatch):
    repository = TranscriptionJobRepository(tmp_path / "api-jobs.sqlite3")
    configure_test_dependencies(repository, monkeypatch)

    class MissingMedia:
        def inspect_object(self, s3_key):
            raise MediaValidationError("source_not_found", "Uploaded media object was not found", 404)

    monkeypatch.setattr("app.api.routes.transcriptions.get_media_service", lambda: MissingMedia())
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/transcriptions", json={"s3_key": "uploads/missing.mp3"}
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "source_not_found"
    assert repository.create_or_get_active("uploads/missing.mp3")[1] is True


def test_unknown_transcription_is_404(tmp_path, monkeypatch):
    repository = TranscriptionJobRepository(tmp_path / "api-jobs.sqlite3")
    configure_test_dependencies(repository, monkeypatch)
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/transcriptions/not-a-job")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 404
