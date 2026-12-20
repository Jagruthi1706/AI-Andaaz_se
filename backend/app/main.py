from contextlib import asynccontextmanager
import logging
from pathlib import Path
import shutil

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.routes.uploads import router as uploads_router
from app.api.routes.transcriptions import router as transcriptions_router
from app.api.routes.recipes import router as recipes_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.transcription_repository import TranscriptionJobRepository
from app.services.transcription_worker import TranscriptionWorker
from app.services.recipe_repository import RecipeRepository
from app.services.recipe_processing_worker import RecipeProcessingWorker


@asynccontextmanager
async def lifespan(application: FastAPI):
    configure_logging()
    settings = get_settings()
    logger = logging.getLogger(__name__)
    logger.info(
        "Backend runtime paths cwd=%s database=%s ffmpeg=%s ffprobe=%s",
        Path.cwd(),
        Path(settings.transcription_db_path).resolve(),
        shutil.which(settings.ffmpeg_binary) or "unresolved",
        shutil.which(settings.ffprobe_binary) or "unresolved",
    )
    repository = TranscriptionJobRepository(settings.transcription_db_path)
    repository.recover_interrupted_jobs()
    recipe_repository = RecipeRepository(settings.transcription_db_path)
    recipe_repository.recover_interrupted_jobs()
    worker = TranscriptionWorker(
        repository,
        poll_interval_seconds=settings.transcription_worker_poll_interval_seconds,
    )
    application.state.transcription_worker = worker
    recipe_worker = RecipeProcessingWorker(
        recipe_repository,
        repository,
        settings=settings,
        poll_interval_seconds=settings.transcription_worker_poll_interval_seconds,
    )
    application.state.recipe_processing_worker = recipe_worker
    worker.start()
    recipe_worker.start()
    try:
        yield
    finally:
        recipe_worker.stop()
        worker.stop()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Idempotency-Key"],
)
app.include_router(health_router, prefix=settings.api_prefix)
app.include_router(uploads_router, prefix=settings.api_prefix)
app.include_router(transcriptions_router, prefix=settings.api_prefix)
app.include_router(recipes_router, prefix=settings.api_prefix)


@app.get("/", include_in_schema=False)
def root() -> dict[str, str]:
    return {"name": settings.app_name, "docs": "/docs"}
