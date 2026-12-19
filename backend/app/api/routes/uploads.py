import logging

from fastapi import APIRouter, Depends, HTTPException
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound

from app.core.config import Settings, get_settings
from app.schemas.upload import PresignedUploadRequest, PresignedUploadResponse
from app.services.s3 import S3Service, get_s3_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("/presign", response_model=PresignedUploadResponse)
def create_upload_url(
    payload: PresignedUploadRequest,
    settings: Settings = Depends(get_settings),
) -> PresignedUploadResponse:
    content_type = payload.content_type.lower()
    if content_type not in settings.allowed_content_types:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    if payload.size_bytes > settings.max_upload_size_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the maximum upload size")
    if content_type.startswith("image/") and payload.size_bytes > settings.image_max_size_bytes:
        raise HTTPException(status_code=413, detail="Image exceeds the maximum image size")
    try:
        s3 = get_s3_service()
        key, url, metadata_headers = s3.create_presigned_upload(
            filename=payload.filename,
            content_type=content_type,
            size_bytes=payload.size_bytes,
        )
    except (NoCredentialsError, ProfileNotFound):
        logger.exception("AWS credentials/profile unavailable while creating upload URL")
        raise HTTPException(status_code=503, detail="AWS credentials are unavailable") from None
    except (BotoCoreError, ClientError):
        logger.exception("Unable to create S3 upload URL")
        raise HTTPException(status_code=502, detail="Unable to create upload URL") from None
    return PresignedUploadResponse(
        upload_url=url,
        object_key=key,
        method="PUT",
        expires_in=settings.presigned_url_ttl_seconds,
        required_headers={"Content-Type": content_type, **metadata_headers},
    )
