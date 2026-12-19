from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints


class TranscriptionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class TranscriptionRequest(BaseModel):
    s3_key: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=9, max_length=1024),
    ]
    language_hint: Literal["auto", "te", "en"] = "auto"


class TranscriptSegment(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    text: str
    uncertain: bool = False


class TranscriptResult(BaseModel):
    source_language: str | None = None
    text: str
    segments: list[TranscriptSegment] = Field(default_factory=list)
    detected_languages: list[str] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    processing_info: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    missing_intervals: list[dict[str, float]] = Field(default_factory=list)


class TranscriptionResponse(BaseModel):
    transcription_id: str
    s3_key: str
    language_hint: str
    status: TranscriptionStatus
    created_at: str
    updated_at: str
    error_code: str | None = None
    error_message: str | None = None
    transcript: TranscriptResult | None = None


class TranscriptionAcceptedResponse(BaseModel):
    transcription_id: str
    s3_key: str
    language_hint: str
    status: TranscriptionStatus
    created_at: str
    updated_at: str
    status_url: str
