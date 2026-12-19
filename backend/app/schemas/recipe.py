from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints


class MediaType(StrEnum):
    AUDIO = "audio"
    VIDEO = "video"
    IMAGE = "image"


class RecipeProcessingStatus(StrEnum):
    NOT_STARTED = "not_started"
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"


class RecipeCreate(BaseModel):
    recipe_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None


class RecipeUpdate(BaseModel):
    recipe_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None


class RecipeAssetRegister(BaseModel):
    object_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=9, max_length=1024)]
    original_filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class RecipeAsset(BaseModel):
    sample_id: str
    recipe_id: str
    media_type: MediaType
    original_filename: str
    content_type: str
    object_key: str
    size_bytes: int
    uploaded_at: str
    integrity_status: str
    processing_status: str
    error_code: str | None = None
    error_message: str | None = None
    processing_metadata: dict = Field(default_factory=dict)


class RecipeEvidence(BaseModel):
    evidence_id: str
    evidence_type: str
    sample_id: str
    text: str | None = None
    timestamp_seconds: float | None = Field(default=None, ge=0)
    description: str | None = None
    confidence: str | None = None
    kind: str | None = None
    label: str | None = None
    end_seconds: float | None = Field(default=None, ge=0)
    language: str | None = None


class RecipeIngredient(BaseModel):
    name: str
    quantity: str | None = None
    unit: str | None = None
    original_expression: str | None = None
    confidence: Literal["low", "medium", "high"] = "low"
    evidence_ids: list[str] = Field(default_factory=list)


class RecipeStep(BaseModel):
    step_number: int = Field(ge=1)
    instruction: str
    original_language_text: str | None = None
    ingredients_used: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "low"
    is_estimated: bool = False


class GeneratedRecipe(BaseModel):
    recipe_id: str
    recipe_name: str | None = None
    languages_detected: list[str] = Field(default_factory=list)
    ingredients: list[RecipeIngredient] = Field(default_factory=list)
    steps: list[RecipeStep] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    source_media: list[str] = Field(default_factory=list)
    review_status: Literal["needs_review", "provisional"] = "needs_review"


class RecipeProcessingJob(BaseModel):
    job_id: str
    recipe_id: str
    status: RecipeProcessingStatus
    stage: str
    created_at: str
    updated_at: str
    error_code: str | None = None
    error_message: str | None = None
    result: dict | None = None


class RecipeResponse(BaseModel):
    recipe_id: str
    recipe_name: str | None = None
    created_at: str
    updated_at: str
    processing_status: RecipeProcessingStatus
    media_assets: list[RecipeAsset] = Field(default_factory=list)
    generated_recipe: GeneratedRecipe | None = None
    evidence: list[RecipeEvidence] = Field(default_factory=list)
    archived: bool = False


class RecipeListResponse(BaseModel):
    items: list[RecipeResponse]


class RecipeProcessingAccepted(BaseModel):
    job_id: str
    recipe_id: str
    status: RecipeProcessingStatus
    status_url: str
