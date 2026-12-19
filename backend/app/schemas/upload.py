from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

Filename = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class PresignedUploadRequest(BaseModel):
    filename: Filename
    content_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    size_bytes: Annotated[int, Field(gt=0)]


class PresignedUploadResponse(BaseModel):
    upload_url: str
    object_key: str
    method: str
    expires_in: int
    required_headers: dict[str, str]
