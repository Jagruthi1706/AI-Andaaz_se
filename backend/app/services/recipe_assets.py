"""Register uploaded private S3 objects as recipe media assets."""

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound

from app.core.config import Settings
from app.services.recipe_repository import RecipeAssetConflictError, RecipeNotFoundError, RecipeRepository
from app.services.s3 import S3Service


class AssetRegistrationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class RecipeAssetService:
    def __init__(self, repository: RecipeRepository, s3: S3Service, settings: Settings) -> None:
        self.repository = repository
        self.s3 = s3
        self.settings = settings

    def register(self, recipe_id: str, object_key: str, original_filename: str) -> dict:
        self._validate_key(object_key)
        try:
            head = self.s3.client.head_object(Bucket=self.settings.s3_bucket, Key=object_key)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise AssetRegistrationError("asset_not_found", "Uploaded media object was not found", 404) from None
            if code in {"403", "AccessDenied"}:
                raise AssetRegistrationError("asset_access_denied", "Backend cannot access this media object", 403) from None
            raise AssetRegistrationError("storage_unavailable", "Unable to verify uploaded media", 503) from None
        except (NoCredentialsError, ProfileNotFound, BotoCoreError):
            raise AssetRegistrationError("storage_unavailable", "Media storage is unavailable", 503) from None

        content_type = str(head.get("ContentType", "")).split(";", 1)[0].strip().lower()
        size_bytes = int(head.get("ContentLength", -1))
        metadata = head.get("Metadata", {})
        declared_size = metadata.get("declared-size") if isinstance(metadata, dict) else None
        if declared_size is not None:
            try:
                if int(declared_size) != size_bytes:
                    raise AssetRegistrationError(
                        "declared_size_mismatch", "Uploaded object size differs from the signed declaration", 422
                    )
            except (TypeError, ValueError):
                raise AssetRegistrationError("declared_size_invalid", "Uploaded size metadata is invalid", 422) from None
        stored_filename = metadata.get("original-filename") if isinstance(metadata, dict) else None
        if stored_filename and stored_filename != original_filename:
            raise AssetRegistrationError(
                "original_filename_mismatch", "Original filename does not match the uploaded object metadata", 422
            )
        if content_type not in self.settings.allowed_content_types:
            raise AssetRegistrationError("unsupported_media_type", "Uploaded media type is not supported", 415)
        if size_bytes <= 0:
            raise AssetRegistrationError("empty_media", "Uploaded media object is empty", 422)
        if size_bytes > self.settings.max_upload_size_bytes:
            raise AssetRegistrationError("media_too_large", "Uploaded media exceeds the configured size limit", 413)
        if content_type.startswith("image/") and size_bytes > self.settings.image_max_size_bytes:
            raise AssetRegistrationError("image_too_large", "Image exceeds the configured size limit", 413)
        media_type = content_type.split("/", 1)[0]
        try:
            return self.repository.register_asset(
                recipe_id,
                media_type=media_type,
                original_filename=original_filename,
                content_type=content_type,
                object_key=object_key,
                size_bytes=size_bytes,
            )
        except RecipeNotFoundError:
            raise AssetRegistrationError("recipe_not_found", "Recipe was not found", 404) from None
        except RecipeAssetConflictError:
            raise AssetRegistrationError("asset_already_registered", "Media object is already registered", 409) from None

    def _validate_key(self, object_key: str) -> None:
        prefix = self.settings.s3_upload_prefix.rstrip("/") + "/"
        parts = object_key.split("/")
        if (
            not object_key.startswith(prefix)
            or any(part in {"", ".", ".."} for part in parts)
            or "\x00" in object_key
        ):
            raise AssetRegistrationError("invalid_object_key", "object_key must identify an object under uploads/", 400)
