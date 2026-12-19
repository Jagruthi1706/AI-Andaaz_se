from fastapi.testclient import TestClient

from app.api.routes.recipes import get_recipe_repository
from app.main import app
from app.services.recipe_repository import RecipeRepository


class FakeS3Client:
    def head_object(self, **kwargs):
        return {"ContentType": "audio/wav", "ContentLength": 128, "Metadata": {"declared-size": "128"}}


class FakeS3Service:
    client = FakeS3Client()


def _client_with_repository(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "recipe-api.sqlite3")
    app.dependency_overrides[get_recipe_repository] = lambda: repository
    monkeypatch.setattr("app.api.routes.recipes.get_s3_service", lambda: FakeS3Service())
    return repository


def test_recipe_crud_and_soft_archive(tmp_path, monkeypatch):
    _client_with_repository(tmp_path, monkeypatch)
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/recipes", json={"recipe_name": "Rasam"})
            recipe_id = created.json()["recipe_id"]
            fetched = client.get(f"/api/v1/recipes/{recipe_id}")
            updated = client.patch(f"/api/v1/recipes/{recipe_id}", json={"recipe_name": "Pepper rasam"})
            listed = client.get("/api/v1/recipes")
            deleted = client.delete(f"/api/v1/recipes/{recipe_id}")
            after_archive = client.get(f"/api/v1/recipes/{recipe_id}")
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201
    assert fetched.json()["recipe_name"] == "Rasam"
    assert updated.json()["recipe_name"] == "Pepper rasam"
    assert len(listed.json()["items"]) == 1
    assert deleted.status_code == 204
    assert after_archive.status_code == 200 and after_archive.json()["archived"] is True


def test_asset_registration_uses_s3_head_metadata_and_processing_job_api(tmp_path, monkeypatch):
    _client_with_repository(tmp_path, monkeypatch)
    try:
        with TestClient(app) as client:
            recipe = client.post("/api/v1/recipes", json={"recipe_name": "Upma"}).json()
            registered = client.post(
                f"/api/v1/recipes/{recipe['recipe_id']}/assets",
                json={"object_key": "uploads/upma.wav", "original_filename": "upma.wav"},
            )
            assets = client.get(f"/api/v1/recipes/{recipe['recipe_id']}/assets")
            accepted = client.post(f"/api/v1/recipes/{recipe['recipe_id']}/process")
            job = client.get(accepted.json()["status_url"])
    finally:
        app.dependency_overrides.clear()

    assert registered.status_code == 201
    assert registered.json()["media_type"] == "audio"
    assert registered.json()["size_bytes"] == 128
    assert len(assets.json()) == 1
    assert accepted.status_code == 202
    assert job.status_code == 200
    assert job.json()["stage"] == "queued"


def test_rejects_asset_keys_outside_upload_prefix(tmp_path, monkeypatch):
    _client_with_repository(tmp_path, monkeypatch)
    try:
        with TestClient(app) as client:
            recipe = client.post("/api/v1/recipes", json={}).json()
            response = client.post(
                f"/api/v1/recipes/{recipe['recipe_id']}/assets",
                json={"object_key": "private/file.wav", "original_filename": "file.wav"},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 400
