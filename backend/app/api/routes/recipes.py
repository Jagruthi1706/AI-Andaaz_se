from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.core.config import Settings, get_settings
from app.schemas.recipe import (
    RecipeAsset,
    RecipeAssetRegister,
    RecipeCreate,
    RecipeListResponse,
    RecipeProcessingAccepted,
    RecipeProcessingJob,
    RecipeProcessingStatus,
    RecipeResponse,
    RecipeUpdate,
)
from app.services.recipe_assets import AssetRegistrationError, RecipeAssetService
from app.services.recipe_repository import RecipeNotFoundError, RecipeRepository
from app.services.s3 import get_s3_service

router = APIRouter(prefix="/recipes", tags=["recipes"])


@lru_cache(maxsize=4)
def _repository_for_path(database_path: str) -> RecipeRepository:
    return RecipeRepository(database_path)


def get_recipe_repository(settings: Settings = Depends(get_settings)) -> RecipeRepository:
    return _repository_for_path(settings.transcription_db_path)


@router.post("", response_model=RecipeResponse, status_code=status.HTTP_201_CREATED)
def create_recipe(payload: RecipeCreate, repository: RecipeRepository = Depends(get_recipe_repository)):
    return repository.create_recipe(payload.recipe_name)


@router.get("", response_model=RecipeListResponse)
def list_recipes(
    repository: RecipeRepository = Depends(get_recipe_repository),
    limit: int = Query(default=50, ge=1, le=100),
):
    return {"items": repository.list_recipes()[:limit]}


@router.get("/{recipe_id}", response_model=RecipeResponse)
def get_recipe(recipe_id: str, repository: RecipeRepository = Depends(get_recipe_repository)):
    recipe = repository.get_recipe(recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return recipe


@router.patch("/{recipe_id}", response_model=RecipeResponse)
def update_recipe(recipe_id: str, payload: RecipeUpdate, repository: RecipeRepository = Depends(get_recipe_repository)):
    if "recipe_name" not in payload.model_fields_set:
        raise HTTPException(status_code=422, detail="At least one recipe field must be supplied")
    try:
        return repository.update_recipe(recipe_id, payload.recipe_name)
    except RecipeNotFoundError:
        raise HTTPException(status_code=404, detail="Recipe not found") from None


@router.delete("/{recipe_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_recipe(recipe_id: str, repository: RecipeRepository = Depends(get_recipe_repository)) -> Response:
    try:
        repository.archive_recipe(recipe_id)
    except RecipeNotFoundError:
        raise HTTPException(status_code=404, detail="Recipe not found") from None
    # Soft archive intentionally preserves source objects and all evidence.
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{recipe_id}/assets", response_model=RecipeAsset, status_code=status.HTTP_201_CREATED)
def register_recipe_asset(
    recipe_id: str,
    payload: RecipeAssetRegister,
    repository: RecipeRepository = Depends(get_recipe_repository),
    settings: Settings = Depends(get_settings),
):
    try:
        return RecipeAssetService(repository, get_s3_service(), settings).register(
            recipe_id, payload.object_key, payload.original_filename
        )
    except AssetRegistrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None


@router.get("/{recipe_id}/assets", response_model=list[RecipeAsset])
def list_recipe_assets(recipe_id: str, repository: RecipeRepository = Depends(get_recipe_repository)):
    try:
        return repository.list_assets(recipe_id)
    except RecipeNotFoundError:
        raise HTTPException(status_code=404, detail="Recipe not found") from None


@router.post(
    "/{recipe_id}/process",
    response_model=RecipeProcessingAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_recipe_processing(
    recipe_id: str,
    response: Response,
    repository: RecipeRepository = Depends(get_recipe_repository),
):
    try:
        job, created = repository.create_or_get_processing_job(recipe_id)
    except RecipeNotFoundError:
        raise HTTPException(status_code=404, detail="Recipe not found") from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return {
        "job_id": job["job_id"],
        "recipe_id": recipe_id,
        "status": RecipeProcessingStatus(job["status"]),
        "status_url": f"{get_settings().api_prefix}/recipes/{recipe_id}/processing/{job['job_id']}",
    }


@router.get("/{recipe_id}/processing/{job_id}", response_model=RecipeProcessingJob)
def get_recipe_processing_job(
    recipe_id: str,
    job_id: str,
    repository: RecipeRepository = Depends(get_recipe_repository),
):
    job = repository.get_processing_job(job_id)
    if job is None or job["recipe_id"] != recipe_id:
        raise HTTPException(status_code=404, detail="Recipe processing job not found")
    return job
