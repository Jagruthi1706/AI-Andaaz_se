from functools import lru_cache

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from app.core.config import Settings, get_settings
from app.schemas.transcription import (
    TranscriptResult,
    TranscriptionAcceptedResponse,
    TranscriptionRequest,
    TranscriptionResponse,
    TranscriptionStatus,
)
from app.services.transcription_repository import (
    IdempotencyConflictError,
    TranscriptionJob,
    TranscriptionJobRepository,
)
from app.services.media import MediaValidationError, get_media_service

router = APIRouter(prefix="/transcriptions", tags=["transcriptions"])


@lru_cache(maxsize=4)
def _repository_for_path(database_path: str) -> TranscriptionJobRepository:
    return TranscriptionJobRepository(database_path)


def get_job_repository(settings: Settings = Depends(get_settings)) -> TranscriptionJobRepository:
    return _repository_for_path(settings.transcription_db_path)


def _response(job: TranscriptionJob) -> TranscriptionResponse:
    return TranscriptionResponse(
        transcription_id=job.transcription_id,
        s3_key=job.s3_key,
        language_hint=job.language_hint,
        status=TranscriptionStatus(job.status),
        created_at=job.created_at,
        updated_at=job.updated_at,
        error_code=job.error_code,
        error_message=job.error_message,
        transcript=TranscriptResult.model_validate(job.transcript) if job.transcript else None,
    )


@router.post("", response_model=TranscriptionAcceptedResponse, status_code=status.HTTP_202_ACCEPTED)
def create_transcription(
    payload: TranscriptionRequest,
    response: Response,
    repository: TranscriptionJobRepository = Depends(get_job_repository),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", min_length=8, max_length=128),
) -> TranscriptionAcceptedResponse:
    if not payload.s3_key.startswith("uploads/") or ".." in payload.s3_key.split("/"):
        raise HTTPException(status_code=400, detail="s3_key must identify an object under uploads/")
    try:
        # Verify existence, actual S3 size, and stored media type before creating a job.
        get_media_service().inspect_object(payload.s3_key)
        job, created = repository.create_or_get_active(
            payload.s3_key, payload.language_hint, idempotency_key
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
    except (NoCredentialsError, ProfileNotFound, BotoCoreError, ClientError):
        raise HTTPException(status_code=503, detail="Media storage is temporarily unavailable") from None
    except IdempotencyConflictError:
        raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different request") from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return TranscriptionAcceptedResponse(
        transcription_id=job.transcription_id,
        s3_key=job.s3_key,
        language_hint=job.language_hint,
        status=TranscriptionStatus(job.status),
        created_at=job.created_at,
        updated_at=job.updated_at,
        status_url=f"{get_settings().api_prefix}/transcriptions/{job.transcription_id}",
    )


@router.get("/{transcription_id}", response_model=TranscriptionResponse)
def get_transcription(
    transcription_id: str,
    repository: TranscriptionJobRepository = Depends(get_job_repository),
) -> TranscriptionResponse:
    job = repository.get(transcription_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Transcription job not found")
    return _response(job)
