"""Pydantic models for structured, evidence-backed recipes."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class QuantityType(StrEnum):
    EXPLICIT = "explicit"
    APPROXIMATE = "approximate"
    UNSPECIFIED = "unspecified"


class SourceType(StrEnum):
    EXPLICIT = "explicit"
    INFERRED = "inferred"
    VISUAL = "visual"


class RecipeStatus(StrEnum):
    DRAFT = "draft"
    NEEDS_REVIEW = "needs_review"
    READY = "ready"


class SensoryCueType(StrEnum):
    AROMA = "aroma"
    TEXTURE = "texture"
    VISUAL_APPEARANCE = "visual_appearance"
    SOUND = "sound"
    CONSISTENCY = "consistency"
    COOKING_READINESS = "cooking_readiness"
    COOKING_CHANGE = "cooking_change"


class EvidenceReference(BaseModel):
    """References to upstream transcript segments and extracted media frames."""

    model_config = ConfigDict(extra="forbid")

    segment_ids: list[NonEmptyString] = Field(default_factory=list)
    frame_ids: list[NonEmptyString] = Field(default_factory=list)


class Ingredient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonEmptyString
    original_expression: str | None = None
    quantity: float | None = Field(default=None, ge=0)
    unit: str | None = None
    original_quantity_expression: str | None = None
    quantity_type: QuantityType = QuantityType.UNSPECIFIED
    source_type: SourceType
    source_types: list[SourceType] = Field(default_factory=list)
    confidence: Confidence
    evidence: EvidenceReference = Field(default_factory=EvidenceReference)
    needs_confirmation: bool = False
    visual_descriptions: list[NonEmptyString] = Field(default_factory=list)

    @model_validator(mode="after")
    def prevent_invented_quantities(self) -> "Ingredient":
        if self.quantity_type != QuantityType.EXPLICIT and self.quantity is not None:
            raise ValueError(
                "quantity must be null unless quantity_type is 'explicit'; "
                "approximate or unspecified quantities cannot be converted to exact values"
            )
        if self.quantity_type == QuantityType.EXPLICIT and self.quantity is None:
            raise ValueError("explicit quantity_type requires a numerical quantity")
        return self


class SensoryCue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: SensoryCueType
    description: NonEmptyString
    original_expression: str | None = None
    source_type: SourceType
    confidence: Confidence
    evidence: EvidenceReference = Field(default_factory=EvidenceReference)
    needs_confirmation: bool = False


class CookingStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_number: int = Field(ge=1)
    instruction_english: NonEmptyString
    instruction_telugu: str | None = None
    original_spoken_words: str | None = None
    ingredients_involved: list[NonEmptyString] = Field(default_factory=list)
    sensory_cues: list[SensoryCue] = Field(default_factory=list)
    duration_seconds: float | None = Field(default=None, ge=0)
    evidence: EvidenceReference = Field(default_factory=EvidenceReference)
    confidence: Confidence
    source_type: SourceType
    needs_confirmation: bool = False


class VisualObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: NonEmptyString
    frame_id: NonEmptyString
    timestamp_seconds: float | None = Field(default=None, ge=0)
    confidence: Confidence
    evidence: EvidenceReference

    @model_validator(mode="after")
    def frame_must_be_cited(self) -> "VisualObservation":
        if self.frame_id not in self.evidence.frame_ids:
            raise ValueError("visual observation frame_id must appear in evidence.frame_ids")
        return self


class TraditionalCookingTip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: NonEmptyString
    original_expression: str | None = None
    source_type: SourceType
    evidence: EvidenceReference = Field(default_factory=EvidenceReference)
    confidence: Confidence
    needs_confirmation: bool = False


class Uncertainty(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: NonEmptyString
    affected_field: str | None = None
    step_number: int | None = Field(default=None, ge=1)


class RecipeResult(BaseModel):
    """Editable recipe result that keeps claims linked to their source evidence."""

    model_config = ConfigDict(extra="forbid")

    recipe_id: NonEmptyString
    recipe_name: str | None = None
    regional_name: str | None = None
    original_languages: list[NonEmptyString] = Field(default_factory=list)
    english_representation: str | None = None
    telugu_representation: str | None = None
    story: str | None = None
    status: RecipeStatus = RecipeStatus.NEEDS_REVIEW
    human_verified: bool = False
    ingredients: list[Ingredient] = Field(default_factory=list)
    steps: list[CookingStep] = Field(default_factory=list)
    sensory_cues: list[SensoryCue] = Field(default_factory=list)
    visual_observations: list[VisualObservation] = Field(default_factory=list)
    traditional_cooking_tips: list[TraditionalCookingTip] = Field(default_factory=list)
    uncertainties: list[Uncertainty] = Field(default_factory=list)
    missing_information: list[NonEmptyString] = Field(default_factory=list)
    review_warnings: list[NonEmptyString] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_ordered_steps(self) -> "RecipeResult":
        numbers = [step.step_number for step in self.steps]
        if numbers != sorted(numbers) or len(numbers) != len(set(numbers)):
            raise ValueError("steps must have unique step_number values in cooking sequence")
        return self
