from fastapi.testclient import TestClient
from unittest.mock import Mock
import pytest
from botocore.exceptions import ClientError, ProfileNotFound
from botocore.config import Config

from app.main import app
from app.services import s3 as s3_module
from app.services.s3 import S3Service, get_s3_service


class FakeS3:
    def create_presigned_upload(self, filename, content_type, size_bytes):
        return (
            "uploads/test-object.jpg",
            "https://example.invalid/presigned",
            {
                "x-amz-meta-declared-size": str(size_bytes),
                "x-amz-meta-original-filename": filename,
            },
        )


def test_health_check():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_upload_url(monkeypatch):
    monkeypatch.setattr("app.api.routes.uploads.get_s3_service", lambda: FakeS3())
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/uploads/presign",
                json={"filename": "family.jpg", "content_type": "image/jpeg", "size_bytes": 1024},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["object_key"].startswith("uploads/")
    assert response.json()["method"] == "PUT"
    assert response.json()["required_headers"] == {
        "Content-Type": "image/jpeg",
        "x-amz-meta-declared-size": "1024",
        "x-amz-meta-original-filename": "family.jpg",
    }


def test_rejects_unsupported_content_type():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={"filename": "notes.txt", "content_type": "text/plain", "size_bytes": 1},
        )
    assert response.status_code == 415


def test_rejects_size_above_limit(monkeypatch):
    monkeypatch.setattr("app.api.routes.uploads.get_s3_service", lambda: pytest.fail("S3 must not be called"))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={"filename": "recipe.jpg", "content_type": "image/jpeg", "size_bytes": 524288001},
        )
    assert response.status_code == 413


def test_image_uses_smaller_configured_size_limit(monkeypatch):
    monkeypatch.setattr("app.api.routes.uploads.get_s3_service", lambda: pytest.fail("S3 must not be called"))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={
                "filename": "large.jpg",
                "content_type": "image/jpeg",
                "size_bytes": 20 * 1024 * 1024 + 1,
            },
        )
    assert response.status_code == 413


def test_rejects_non_positive_size():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={"filename": "recipe.jpg", "content_type": "image/jpeg", "size_bytes": 0},
        )
    assert response.status_code == 422


def test_maps_aws_client_error(monkeypatch):
    def raise_client_error():
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"}}, "PutObject")

    monkeypatch.setattr("app.api.routes.uploads.get_s3_service", raise_client_error)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={"filename": "recipe.jpg", "content_type": "image/jpeg", "size_bytes": 1024},
        )
    assert response.status_code == 502
    assert response.json()["detail"] == "Unable to create upload URL"


def test_maps_missing_aws_profile(monkeypatch):
    def raise_profile_error():
        raise ProfileNotFound(profile="andaaz-se-dev")

    monkeypatch.setattr("app.api.routes.uploads.get_s3_service", raise_profile_error)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/uploads/presign",
            json={"filename": "recipe.jpg", "content_type": "image/jpeg", "size_bytes": 1024},
        )
    assert response.status_code == 503
    assert response.json()["detail"] == "AWS credentials are unavailable"


def test_s3_client_uses_regional_endpoint_and_profile(monkeypatch):
    settings = s3_module.get_settings()
    session = Mock()
    client = Mock()
    session.client.return_value = client
    session_factory = Mock(return_value=session)
    monkeypatch.setattr(s3_module.boto3, "Session", session_factory)
    get_s3_service.cache_clear()
    try:
        service = get_s3_service()
    finally:
        get_s3_service.cache_clear()

    session_factory.assert_called_once_with(
        profile_name=settings.aws_profile, region_name=settings.aws_region
    )
    session.client.assert_called_once()
    args, kwargs = session.client.call_args
    assert args == ("s3",)
    assert kwargs["endpoint_url"] == "https://s3.ap-south-2.amazonaws.com"
    config = kwargs["config"]
    assert isinstance(config, Config)
    assert config.region_name == "ap-south-2"
    assert config.signature_version == "s3v4"
    assert config.s3 == {"addressing_style": "virtual"}
    assert isinstance(service, S3Service)


def test_s3_service_generates_presigned_put(monkeypatch):
    client = Mock()
    client.generate_presigned_url.return_value = "mocked-url"
    service = S3Service(client, "test-bucket", "uploads/", 900)

    key, url, metadata_headers = service.create_presigned_upload("family.jpg", "image/jpeg", 1024)

    assert key.startswith("uploads/")
    assert url == "mocked-url"
    assert metadata_headers == {
        "x-amz-meta-declared-size": "1024",
        "x-amz-meta-original-filename": "family.jpg",
    }
    args, kwargs = client.generate_presigned_url.call_args
    assert args == ("put_object",)
    assert kwargs["Params"]["Bucket"] == "test-bucket"
    assert kwargs["Params"]["Key"] == key
    assert kwargs["Params"]["ContentType"] == "image/jpeg"
    assert kwargs["Params"]["Metadata"] == {
        "declared-size": "1024",
        "original-filename": "family.jpg",
    }
    assert kwargs["HttpMethod"] == "PUT"


def test_s3_service_presigns_each_required_header():
    client = Mock()
    client.generate_presigned_url.return_value = "mocked-url"
    service = S3Service(client, "test-bucket", "uploads/", 900)
    filename = "fictional-recipe.jpg"

    key, _, headers = service.create_presigned_upload(filename, "image/jpeg", 2048)

    assert headers == {
        "x-amz-meta-declared-size": "2048",
        "x-amz-meta-original-filename": filename,
    }
    params = client.generate_presigned_url.call_args.kwargs["Params"]
    assert params["ContentType"] == "image/jpeg"
    assert params["Metadata"] == {
        "declared-size": "2048",
        "original-filename": filename,
    }
    assert key.startswith("uploads/")
