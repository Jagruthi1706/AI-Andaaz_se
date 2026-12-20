import pytest

from app.services.recipe_repository import (
    RecipeAssetConflictError,
    RecipeNotFoundError,
    RecipeRepository,
)


def test_recipe_and_asset_persistence(tmp_path):
    path = tmp_path / "combined.sqlite3"
    repository = RecipeRepository(path)
    recipe = repository.create_recipe("Family pulao")
    asset = repository.register_asset(
        recipe["recipe_id"],
        media_type="audio",
        original_filename="auntie.wav",
        content_type="audio/wav",
        object_key="uploads/asset-one.wav",
        size_bytes=100,
    )

    reopened = RecipeRepository(path).get_recipe(recipe["recipe_id"])

    assert reopened["recipe_name"] == "Family pulao"
    assert reopened["media_assets"][0]["sample_id"] == asset["sample_id"]
    assert reopened["media_assets"][0]["integrity_status"] == "unverified"


def test_duplicate_object_registration_is_rejected(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    recipe = repository.create_recipe()
    values = dict(
        media_type="image",
        original_filename="ingredients.png",
        content_type="image/png",
        object_key="uploads/same.png",
        size_bytes=20,
    )
    repository.register_asset(recipe["recipe_id"], **values)
    with pytest.raises(RecipeAssetConflictError):
        repository.register_asset(recipe["recipe_id"], **values)


def test_asset_update_preserves_error_unless_explicitly_replaced_or_cleared(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    recipe = repository.create_recipe()
    asset = repository.register_asset(
        recipe["recipe_id"], media_type="video", original_filename="cook.mp4",
        content_type="video/mp4", object_key="uploads/cook.mp4", size_bytes=42,
    )

    repository.update_asset(
        asset["sample_id"], integrity_status="failed", processing_status="partial",
        error_code="no_video_frames", error_message="Frame extraction failed",
    )
    repository.update_asset(
        asset["sample_id"], integrity_status="verified", processing_status="completed",
        processing_metadata={"audio_processed": True},
    )
    preserved = repository.get_asset(asset["sample_id"])
    assert preserved["error_code"] == "no_video_frames"
    assert preserved["error_message"] == "Frame extraction failed"

    repository.update_asset(asset["sample_id"], error_code="audio_failed", error_message="Audio failed")
    replaced = repository.get_asset(asset["sample_id"])
    assert replaced["error_code"] == "audio_failed"
    assert replaced["error_message"] == "Audio failed"

    repository.update_asset(asset["sample_id"], error_code=None, error_message=None)
    cleared = repository.get_asset(asset["sample_id"])
    assert cleared["error_code"] is None
    assert cleared["error_message"] is None


def test_processing_jobs_are_deduplicated_claimed_and_persist_result(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    recipe = repository.create_recipe("Dal")
    first, created = repository.create_or_get_processing_job(recipe["recipe_id"])
    duplicate, duplicate_created = repository.create_or_get_processing_job(recipe["recipe_id"])

    assert created is True and duplicate_created is False
    assert duplicate["job_id"] == first["job_id"]
    claimed = repository.claim_next_processing_job()
    assert claimed["status"] == "processing"
    assert repository.claim_next_processing_job() is None

    result = {
        "evidence": [{"evidence_id": "sample:transcript:0", "text": "konchem uppu"}],
        "generated_recipe": None,
        "warnings": ["recipe_generation_provider_disabled"],
    }
    updated = repository.update_processing_job(
        first["job_id"], status="partially_completed", stage="partial", result=result
    )
    persisted = RecipeRepository(tmp_path / "recipes.sqlite3").get_recipe(recipe["recipe_id"])
    assert updated["result"] == result
    assert persisted["evidence"] == result["evidence"]
    assert persisted["processing_status"] == "partially_completed"


def test_recipe_archive_is_soft_and_preserves_source_assets(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    recipe = repository.create_recipe()
    repository.register_asset(
        recipe["recipe_id"], media_type="video", original_filename="cook.mp4",
        content_type="video/mp4", object_key="uploads/cook.mp4", size_bytes=42,
    )

    repository.archive_recipe(recipe["recipe_id"])

    assert repository.get_recipe(recipe["recipe_id"])["archived"] is True
    assert repository.list_recipes() == []
    assert len(repository.list_recipes(include_archived=True)) == 1
    assert len(repository.list_assets(recipe["recipe_id"])) == 1


def test_interrupted_recipe_job_is_recovered_without_losing_data(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    recipe = repository.create_recipe()
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])
    repository.claim_next_processing_job()
    repository.update_processing_job(job["job_id"], status="processing", stage="visual_analysis")

    assert repository.recover_interrupted_jobs() == 1
    assert repository.get_processing_job(job["job_id"])["status"] == "pending"
    assert repository.get_recipe(recipe["recipe_id"])["processing_status"] == "pending"


def test_missing_recipe_is_reported(tmp_path):
    repository = RecipeRepository(tmp_path / "recipes.sqlite3")
    with pytest.raises(RecipeNotFoundError):
        repository.create_or_get_processing_job("missing")
