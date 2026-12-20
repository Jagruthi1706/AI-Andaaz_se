"""Standalone orchestration for the evidence-grounded Recipe Intelligence pipeline."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable, Iterable, Mapping, Sequence

try:
    from AI.recipe_intelligence.ingredient_recognition import (
        IngredientExtractionError,
        extract_ingredients,
    )
    from AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
    from AI.recipe_intelligence.recipe_generation import (
        RecipeGenerationError,
        generate_recipe_from_evidence,
    )
    from AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        Ingredient,
        RecipeResult,
        SensoryCue,
        TraditionalCookingTip,
        Uncertainty,
        VisualObservation,
    )
    from AI.recipe_intelligence.sensory_intelligence import (
        SensoryIntelligenceError,
        SensoryKnowledgeResult,
        extract_sensory_knowledge,
    )
    from AI.recipe_intelligence.validator import validate_recipe_result
    from app.services.recipe_ai_adapter import CanonicalFullTranscriptEvidence
except ModuleNotFoundError:
    from backend.AI.recipe_intelligence.ingredient_recognition import (
        IngredientExtractionError,
        extract_ingredients,
    )
    from backend.AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
    from backend.AI.recipe_intelligence.recipe_generation import (
        RecipeGenerationError,
        generate_recipe_from_evidence,
    )
    from backend.AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        Ingredient,
        RecipeResult,
        SensoryCue,
        TraditionalCookingTip,
        Uncertainty,
        VisualObservation,
    )
    from backend.AI.recipe_intelligence.sensory_intelligence import (
        SensoryIntelligenceError,
        SensoryKnowledgeResult,
        extract_sensory_knowledge,
    )
    from backend.AI.recipe_intelligence.validator import validate_recipe_result
    from backend.app.services.recipe_ai_adapter import CanonicalFullTranscriptEvidence


class RecipeAIPipelineError(ValueError):
    """A safe, structured pipeline failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        provider_metadata: Mapping[str, str] | None = None,
        stage: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider_metadata = dict(provider_metadata or {})
        self.stage = stage or code


_RATE_LIMIT_DIAGNOSTIC_KEYS = frozenset({
    "retry-after",
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-tokens",
    "provider_code",
    "provider_type",
})
_SAFE_SENSORY_ERROR_CODES = frozenset({"sensory_extraction_failed"})


@dataclass(frozen=True)
class RecipeAIPipelineInput:
    """Evidence-only input for one standalone AI pipeline run."""

    transcript_segments: tuple[Mapping[str, Any], ...] = ()
    full_transcripts: tuple[CanonicalFullTranscriptEvidence, ...] = ()
    visual_ingredients: tuple[Ingredient | Mapping[str, Any], ...] = ()
    visual_observations: tuple[VisualObservation | Mapping[str, Any], ...] = ()
    segment_ids: frozenset[str] = frozenset()
    frame_ids: frozenset[str] = frozenset()
    transcript_text: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "transcript_segments", _tuple(self.transcript_segments))
        object.__setattr__(self, "full_transcripts", _tuple(self.full_transcripts))
        object.__setattr__(self, "visual_ingredients", _tuple(self.visual_ingredients))
        object.__setattr__(self, "visual_observations", _tuple(self.visual_observations))
        object.__setattr__(self, "segment_ids", frozenset(self.segment_ids))
        object.__setattr__(self, "frame_ids", frozenset(self.frame_ids))


@dataclass(frozen=True)
class RecipeAIPipelineOutput:
    """Validated Recipe Intelligence result and stage outputs."""

    recipe: RecipeResult
    transcript_ingredients: tuple[Ingredient, ...]
    visual_ingredients: tuple[Ingredient, ...]
    reconciled_ingredients: tuple[Ingredient, ...]
    sensory_knowledge: SensoryKnowledgeResult
    segment_ids: frozenset[str]
    frame_ids: frozenset[str]
    warnings: tuple[str, ...]
    stage: str = "final_evidence_validation"
    recipe_generation_attempted: bool = True

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        """Serialize the public pipeline result without adding client or media paths."""
        payload = {
            "recipe": self.recipe.model_dump(mode=mode),
            "transcript_ingredients": [
                item.model_dump(mode=mode) for item in self.transcript_ingredients
            ],
            "visual_ingredients": [
                item.model_dump(mode=mode) for item in self.visual_ingredients
            ],
            "reconciled_ingredients": [
                item.model_dump(mode=mode) for item in self.reconciled_ingredients
            ],
            "sensory_knowledge": {
                "sensory_cues": [
                    item.model_dump(mode=mode)
                    for item in self.sensory_knowledge.sensory_cues
                ],
                "traditional_cooking_tips": [
                    item.model_dump(mode=mode)
                    for item in self.sensory_knowledge.traditional_cooking_tips
                ],
                "uncertainties": [
                    item.model_dump(mode=mode)
                    for item in self.sensory_knowledge.uncertainties
                ],
            },
            "segment_ids": sorted(self.segment_ids),
            "frame_ids": sorted(self.frame_ids),
            "warnings": list(self.warnings),
            "diagnostics": {
                "stage": self.stage,
                "recipe_generation_attempted": self.recipe_generation_attempted,
                "recipe_generation_status": "succeeded",
                "sensory_extraction_status": "failed" if "sensory_extraction_failed" in self.warnings else "completed",
            },
        }
        return payload


class RecipeAIPipeline:
    """Connect the existing Recipe Intelligence functions without worker integration."""

    def __init__(
        self,
        *,
        extract_ingredients_fn: Callable[..., list[Ingredient]] = extract_ingredients,
        reconcile_ingredients_fn: Callable[
            [list[Ingredient | dict[str, Any]], list[Ingredient | dict[str, Any]]],
            list[Ingredient],
        ] = reconcile_ingredients,
        extract_sensory_fn: Callable[..., SensoryKnowledgeResult] = extract_sensory_knowledge,
        generate_recipe_fn: Callable[..., RecipeResult] = generate_recipe_from_evidence,
        validate_fn: Callable[..., RecipeResult] = validate_recipe_result,
    ) -> None:
        self.extract_ingredients_fn = extract_ingredients_fn
        self.reconcile_ingredients_fn = reconcile_ingredients_fn
        self.extract_sensory_fn = extract_sensory_fn
        self.generate_recipe_fn = generate_recipe_fn
        self.validate_fn = validate_fn

    def run(
        self,
        pipeline_input: RecipeAIPipelineInput,
        *,
        qwen_client: Any | None = None,
    ) -> RecipeAIPipelineOutput:
        segments, full_segments, combined_text = _prepare_transcript_evidence(pipeline_input)
        visual_observations = _prepare_visual_observations(pipeline_input.visual_observations)
        visual_ingredients = _prepare_visual_ingredients(pipeline_input.visual_ingredients)

        if not segments and not full_segments and not visual_observations and not visual_ingredients:
            raise RecipeAIPipelineError(
                "empty_evidence",
                "The pipeline requires transcript or visual evidence.",
            )

        canonical_segment_ids = frozenset(pipeline_input.segment_ids)
        canonical_frame_ids = frozenset(pipeline_input.frame_ids)
        _validate_id_contract(
            segments,
            full_segments,
            visual_observations,
            visual_ingredients,
            canonical_segment_ids,
            canonical_frame_ids,
        )

        warnings: list[str] = []
        unsupported_transcript: tuple[Ingredient, ...] = ()
        unsupported_reconciled: tuple[Ingredient, ...] = ()
        if combined_text:
            try:
                extracted = self.extract_ingredients_fn(
                    combined_text,
                    segments,
                    qwen_client=qwen_client,
                )
            except (IngredientExtractionError, Exception) as exc:
                raise _stage_error(
                    "transcript_ingredient_extraction_failed",
                    "Transcript ingredient extraction failed.",
                    exc,
                ) from None
            if not isinstance(extracted, list):
                raise RecipeAIPipelineError(
                    "transcript_ingredient_extraction_failed",
                    "Transcript ingredient extraction returned an invalid result.",
                )
            normalized_extracted = _normalize_ingredients(extracted, "transcript")
            transcript_ingredients, unsupported_transcript = _filter_supported_ingredients(
                normalized_extracted, canonical_segment_ids, canonical_frame_ids
            )
            if unsupported_transcript:
                warnings.append("unsupported_ingredients_require_review")
        else:
            transcript_ingredients = ()
            warnings.append("no_transcript_evidence")

        try:
            reconciled = self.reconcile_ingredients_fn(
                list(transcript_ingredients),
                list(visual_ingredients),
            )
            normalized_reconciled = _normalize_ingredients(reconciled, "reconciled")
            reconciled_ingredients, unsupported_reconciled = _filter_supported_ingredients(
                normalized_reconciled, canonical_segment_ids, canonical_frame_ids
            )
            if unsupported_reconciled:
                warnings.append("unsupported_ingredients_require_review")
        except Exception as exc:
            raise _stage_error(
                "ingredient_reconciliation_failed",
                "Ingredient reconciliation failed.",
                exc,
            ) from None

        _validate_reconciled_evidence(
            reconciled_ingredients,
            canonical_segment_ids,
            canonical_frame_ids,
        )

        if combined_text or visual_observations:
            try:
                sensory = self.extract_sensory_fn(
                    combined_text,
                    segments,
                    visual_observations,
                    qwen_client=qwen_client,
                )
                if not isinstance(sensory, SensoryKnowledgeResult):
                    raise SensoryIntelligenceError(
                        "Sensory extraction returned an invalid result."
                    )
            except Exception as exc:
                if isinstance(exc, SensoryIntelligenceError) and exc.code == "qwen_rate_limited":
                    raise _stage_error(
                        "sensory_extraction_failed",
                        "Sensory extraction was rate limited; recipe generation was deferred.",
                        exc,
                    ) from None
                sensory = SensoryKnowledgeResult(
                    sensory_cues=[],
                    traditional_cooking_tips=[],
                    uncertainties=[Uncertainty(
                        description=(
                            "Sensory cues and family cooking tips could not be assessed; "
                            "please confirm them from the recording."
                        ),
                        affected_field="sensory_knowledge",
                    )],
                )
                warnings.append("sensory_extraction_failed")
                error_code = _sanitize_sensory_error_code(getattr(exc, "code", None))
                if error_code is not None and error_code != "sensory_extraction_failed":
                    warnings.append(error_code)
                warnings.extend(_provider_metadata_warnings(
                    getattr(exc, "provider_metadata", {})
                ))
        else:
            sensory = SensoryKnowledgeResult([], [], [])

        if unsupported_transcript or unsupported_reconciled:
            unsupported = [*unsupported_transcript, *unsupported_reconciled]
            sensory = SensoryKnowledgeResult(
                sensory_cues=list(sensory.sensory_cues),
                traditional_cooking_tips=list(sensory.traditional_cooking_tips),
                uncertainties=[
                    *sensory.uncertainties,
                    *[
                        Uncertainty(
                            description=(
                                f"Unverified ingredient expression requires review: "
                                f"{item.original_expression or item.name}"
                            ),
                            affected_field="ingredients",
                        )
                        for item in unsupported
                    ],
                ],
            )

        if not visual_ingredients:
            warnings.append("no_visual_ingredients")
        if not transcript_ingredients:
            warnings.append("no_transcript_ingredients")
        if not sensory.sensory_cues:
            warnings.append("no_sensory_cues")
        if not sensory.traditional_cooking_tips:
            warnings.append("no_traditional_cooking_tips")

        try:
            recipe = self.generate_recipe_fn(
                combined_text,
                segments,
                list(reconciled_ingredients),
                list(visual_observations),
                qwen_client=qwen_client,
            )
            if not isinstance(recipe, RecipeResult):
                raise RecipeGenerationError(
                    "Recipe generation returned an invalid result."
                )
        except (RecipeGenerationError, Exception) as exc:
            raise _stage_error(
                "recipe_generation_failed",
                "Recipe generation failed.",
                exc,
            ) from None

        try:
            merged_recipe = _merge_sensory_result(recipe, sensory)
            validate_pipeline_recipe_grounding(
                merged_recipe,
                segments,
                canonical_segment_ids,
                canonical_frame_ids,
                reconciled_ingredients=reconciled_ingredients,
            )
            validated = self.validate_fn(
                merged_recipe,
                segment_ids=canonical_segment_ids,
                frame_ids=canonical_frame_ids,
            )
            if not isinstance(validated, RecipeResult):
                raise ValueError("Final evidence validation returned an invalid result.")
            merged_sensory = SensoryKnowledgeResult(
                sensory_cues=list(validated.sensory_cues),
                traditional_cooking_tips=list(validated.traditional_cooking_tips),
                uncertainties=list(validated.uncertainties),
            )
        except Exception as exc:
            raise _stage_error(
                "final_evidence_validation_failed",
                "Final RecipeResult evidence validation failed.",
                exc,
            ) from None

        return RecipeAIPipelineOutput(
            recipe=validated,
            transcript_ingredients=transcript_ingredients,
            visual_ingredients=visual_ingredients,
            reconciled_ingredients=reconciled_ingredients,
            sensory_knowledge=merged_sensory,
            segment_ids=canonical_segment_ids,
            frame_ids=canonical_frame_ids,
            warnings=tuple(dict.fromkeys(warnings)),
            stage="final_evidence_validation",
            recipe_generation_attempted=True,
        )


def run_recipe_ai_pipeline(
    pipeline_input: RecipeAIPipelineInput,
    *,
    qwen_client: Any | None = None,
    pipeline: RecipeAIPipeline | None = None,
) -> RecipeAIPipelineOutput:
    """Convenience function for a standalone pipeline run."""
    return (pipeline or RecipeAIPipeline()).run(
        pipeline_input,
        qwen_client=qwen_client,
    )


def _prepare_transcript_evidence(
    pipeline_input: RecipeAIPipelineInput,
) -> tuple[
    tuple[dict[str, Any], ...],
    tuple[CanonicalFullTranscriptEvidence, ...],
    str | None,
]:
    mappings: list[dict[str, Any]] = []
    segment_ids_seen: set[str] = set()
    text_parts: list[str] = []

    for index, raw in enumerate(pipeline_input.transcript_segments):
        if not isinstance(raw, Mapping):
            raise RecipeAIPipelineError(
                "invalid_segment_evidence",
                f"Transcript segment at index {index} must be a mapping.",
            )
        segment_id = raw.get("segment_id") or raw.get("id")
        text = raw.get("text")
        if not isinstance(segment_id, str) or not segment_id.strip():
            raise RecipeAIPipelineError(
                "invalid_segment_id",
                f"Transcript segment at index {index} is missing a segment ID.",
            )
        if not isinstance(text, str) or not text.strip():
            raise RecipeAIPipelineError(
                "invalid_segment_evidence",
                f"Transcript segment at index {index} is missing text.",
            )
        if segment_id in segment_ids_seen:
            raise RecipeAIPipelineError(
                "duplicate_segment_id",
                f"Duplicate canonical segment ID: {segment_id}",
            )
        segment_ids_seen.add(segment_id)
        mapping = dict(raw)
        mapping["segment_id"] = segment_id
        mapping["text"] = text
        mappings.append(mapping)
        text_parts.append(text.strip())

    full_segments: list[CanonicalFullTranscriptEvidence] = []
    full_ids_seen: set[str] = set()
    for index, full in enumerate(pipeline_input.full_transcripts):
        if not isinstance(full, CanonicalFullTranscriptEvidence):
            raise RecipeAIPipelineError(
                "invalid_full_transcript",
                f"Full transcript at index {index} has an invalid structure.",
            )
        if not full.evidence_id.strip():
            raise RecipeAIPipelineError(
                "invalid_segment_id",
                f"Full transcript at index {index} is missing an evidence ID.",
            )
        if not full.text.strip():
            raise RecipeAIPipelineError(
                "invalid_segment_evidence",
                f"Full transcript at index {index} is missing text.",
            )
        if full.evidence_id in segment_ids_seen or full.evidence_id in full_ids_seen:
            raise RecipeAIPipelineError(
                "duplicate_segment_id",
                f"Duplicate canonical segment ID: {full.evidence_id}",
            )
        full_ids_seen.add(full.evidence_id)
        full_segments.append(full)
        mappings.append({
            "segment_id": full.evidence_id,
            "text": full.text,
            "language": full.language,
            "uncertain": full.uncertain,
        })
        text_parts.append(full.text.strip())

    if not text_parts and isinstance(pipeline_input.transcript_text, str):
        supplied_text = pipeline_input.transcript_text.strip()
        if supplied_text:
            text_parts.append(supplied_text)

    combined_text = "\n".join(text_parts) if text_parts else None
    return tuple(mappings), tuple(full_segments), combined_text


def _prepare_visual_observations(
    observations: Sequence[VisualObservation | Mapping[str, Any]],
) -> tuple[VisualObservation, ...]:
    prepared: list[VisualObservation] = []
    for index, observation in enumerate(observations):
        try:
            if isinstance(observation, VisualObservation):
                prepared.append(observation.model_copy(deep=True))
            else:
                prepared.append(VisualObservation.model_validate(observation))
        except Exception as exc:
            raise RecipeAIPipelineError(
                "invalid_visual_observation",
                f"Visual observation at index {index} is invalid.",
            ) from exc
    return tuple(prepared)


def _prepare_visual_ingredients(
    ingredients: Sequence[Ingredient | Mapping[str, Any]],
) -> tuple[Ingredient, ...]:
    prepared: list[Ingredient] = []
    for index, ingredient in enumerate(ingredients):
        try:
            if isinstance(ingredient, Ingredient):
                prepared.append(ingredient.model_copy(deep=True))
            else:
                prepared.append(Ingredient.model_validate(ingredient))
        except Exception as exc:
            raise RecipeAIPipelineError(
                "invalid_visual_ingredient",
                f"Visual ingredient at index {index} is invalid.",
            ) from exc
    return tuple(prepared)


def _normalize_ingredients(
    ingredients: Iterable[Ingredient | Mapping[str, Any]],
    source: str,
) -> tuple[Ingredient, ...]:
    normalized: list[Ingredient] = []
    for index, ingredient in enumerate(ingredients):
        try:
            if isinstance(ingredient, Ingredient):
                normalized.append(ingredient.model_copy(deep=True))
            else:
                normalized.append(Ingredient.model_validate(ingredient))
        except Exception as exc:
            raise RecipeAIPipelineError(
                f"invalid_{source}_ingredients",
                f"{source.capitalize()} ingredient at index {index} is invalid.",
            ) from exc
    return tuple(normalized)


def _validate_id_contract(
    segments: Sequence[Mapping[str, Any]],
    full_segments: Sequence[CanonicalFullTranscriptEvidence],
    visual_observations: Sequence[VisualObservation],
    visual_ingredients: Sequence[Ingredient],
    segment_ids: frozenset[str],
    frame_ids: frozenset[str],
) -> None:
    mapping_segment_ids = {str(item["segment_id"]) for item in segments}
    if mapping_segment_ids != set(segment_ids):
        missing = sorted(set(segment_ids) - mapping_segment_ids)
        extra = sorted(mapping_segment_ids - set(segment_ids))
        raise RecipeAIPipelineError(
            "invalid_segment_id_set",
            "Canonical segment ID set does not match transcript evidence "
            f"(missing={missing}, extra={extra}).",
        )

    used_frame_ids: set[str] = set()
    for index, observation in enumerate(visual_observations):
        if not observation.frame_id or observation.frame_id not in observation.evidence.frame_ids:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"Visual observation at index {index} has inconsistent frame evidence.",
            )
        if set(observation.evidence.frame_ids) != {observation.frame_id}:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"Visual observation at index {index} must cite exactly its frame ID.",
            )
        used_frame_ids.update(observation.evidence.frame_ids)

    for index, ingredient in enumerate(visual_ingredients):
        frame_references = set(ingredient.evidence.frame_ids)
        if ingredient.source_type.value != "visual":
            raise RecipeAIPipelineError(
                "invalid_visual_ingredient",
                f"Visual ingredient at index {index} is missing visual source type.",
            )
        if not frame_references:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"Visual ingredient at index {index} is missing frame evidence.",
            )
        used_frame_ids.update(frame_references)

    if used_frame_ids != set(frame_ids):
        missing = sorted(set(frame_ids) - used_frame_ids)
        extra = sorted(used_frame_ids - set(frame_ids))
        raise RecipeAIPipelineError(
            "invalid_frame_id_set",
            "Canonical frame ID set does not match visual evidence "
            f"(missing={missing}, extra={extra}).",
        )

    if not segment_ids and not frame_ids:
        raise RecipeAIPipelineError(
            "empty_evidence",
            "The pipeline requires at least one canonical transcript or frame ID.",
        )


def _validate_reconciled_evidence(
    ingredients: Sequence[Ingredient],
    segment_ids: frozenset[str],
    frame_ids: frozenset[str],
) -> None:
    for index, ingredient in enumerate(ingredients):
        if not ingredient.evidence.segment_ids and not ingredient.evidence.frame_ids:
            raise RecipeAIPipelineError(
                "missing_ingredient_evidence",
                f"Reconciled ingredient at index {index} has no valid evidence.",
            )
        unknown_segments = set(ingredient.evidence.segment_ids) - set(segment_ids)
        if unknown_segments:
            raise RecipeAIPipelineError(
                "invalid_segment_id",
                f"Reconciled ingredient at index {index} references unknown segment IDs.",
            )
        unknown_frames = set(ingredient.evidence.frame_ids) - set(frame_ids)
        if unknown_frames:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"Reconciled ingredient at index {index} references unknown frame IDs.",
            )


def _filter_supported_ingredients(
    ingredients: Sequence[Ingredient],
    segment_ids: frozenset[str],
    frame_ids: frozenset[str],
) -> tuple[tuple[Ingredient, ...], tuple[Ingredient, ...]]:
    """Keep only ingredients with valid provenance for their declared source."""
    supported: list[Ingredient] = []
    unsupported: list[Ingredient] = []
    for ingredient in ingredients:
        item = ingredient.model_copy(deep=True)
        valid_segments = list(dict.fromkeys(
            value for value in item.evidence.segment_ids if value in segment_ids
        ))
        valid_frames = list(dict.fromkeys(
            value for value in item.evidence.frame_ids if value in frame_ids
        ))
        source_types = {value.value for value in item.source_types}
        source_types.add(item.source_type.value)
        transcript_allowed = bool(source_types & {"explicit", "inferred"})
        visual_allowed = "visual" in source_types
        item.evidence.segment_ids = valid_segments if transcript_allowed else []
        item.evidence.frame_ids = valid_frames if visual_allowed else []
        if item.evidence.segment_ids or item.evidence.frame_ids:
            supported.append(item)
        else:
            unsupported.append(ingredient.model_copy(deep=True))
    return tuple(supported), tuple(unsupported)
def _merge_sensory_result(
    recipe: RecipeResult,
    sensory: SensoryKnowledgeResult,
) -> RecipeResult:
    cues = _merge_cues(recipe.sensory_cues, sensory.sensory_cues)
    tips = _merge_tips(
        recipe.traditional_cooking_tips,
        sensory.traditional_cooking_tips,
    )
    uncertainties = _merge_uncertainties(
        recipe.uncertainties,
        sensory.uncertainties,
    )
    merged = recipe.model_copy(deep=True).model_copy(update={
        "sensory_cues": cues,
        "traditional_cooking_tips": tips,
        "uncertainties": uncertainties,
    })
    return RecipeResult.model_validate(merged.model_dump(mode="json"))


def _merge_cues(
    first: Sequence[SensoryCue],
    second: Sequence[SensoryCue],
) -> list[SensoryCue]:
    merged: list[SensoryCue] = []
    index_by_key: dict[tuple[str, str, str], int] = {}
    for cue in [*first, *second]:
        copy = cue.model_copy(deep=True)
        key = (
            copy.type.value,
            " ".join(copy.description.casefold().split()),
            copy.source_type.value,
            _normalize_text(copy.original_expression or ""),
        )
        existing_index = index_by_key.get(key)
        if existing_index is None:
            index_by_key[key] = len(merged)
            merged.append(copy)
            continue
        existing = merged[existing_index]
        if existing.original_expression != copy.original_expression and copy.original_expression:
            merged.append(copy)
            continue
        existing.evidence.segment_ids = list(dict.fromkeys(
            existing.evidence.segment_ids + copy.evidence.segment_ids
        ))
        existing.evidence.frame_ids = list(dict.fromkeys(
            existing.evidence.frame_ids + copy.evidence.frame_ids
        ))
        existing.confidence = _lower_confidence(
            existing.confidence,
            copy.confidence,
        )
        existing.needs_confirmation = (
            existing.needs_confirmation or copy.needs_confirmation
        )
    return merged


def _merge_tips(
    first: Sequence[TraditionalCookingTip],
    second: Sequence[TraditionalCookingTip],
) -> list[TraditionalCookingTip]:
    merged: list[TraditionalCookingTip] = []
    index_by_key: dict[tuple[str, str], int] = {}
    for tip in [*first, *second]:
        copy = tip.model_copy(deep=True)
        key = (
            " ".join(copy.description.casefold().split()),
            copy.source_type.value,
            _normalize_text(copy.original_expression or ""),
        )
        existing_index = index_by_key.get(key)
        if existing_index is None:
            index_by_key[key] = len(merged)
            merged.append(copy)
            continue
        existing = merged[existing_index]
        if existing.original_expression != copy.original_expression and copy.original_expression:
            merged.append(copy)
            continue
        existing.evidence.segment_ids = list(dict.fromkeys(
            existing.evidence.segment_ids + copy.evidence.segment_ids
        ))
        existing.evidence.frame_ids = list(dict.fromkeys(
            existing.evidence.frame_ids + copy.evidence.frame_ids
        ))
        existing.confidence = _lower_confidence(
            existing.confidence,
            copy.confidence,
        )
        existing.needs_confirmation = getattr(existing, "needs_confirmation", False) or getattr(copy, "needs_confirmation", False)
    return merged


def _merge_uncertainties(
    first: Sequence[Uncertainty],
    second: Sequence[Uncertainty],
) -> list[Uncertainty]:
    merged: list[Uncertainty] = []
    seen: set[tuple[str, str | None, int | None]] = set()
    for uncertainty in [*first, *second]:
        copy = uncertainty.model_copy(deep=True)
        key = (
            _normalize_text(copy.description),
            copy.affected_field,
            copy.step_number,
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(copy)
    return merged


def validate_pipeline_recipe_grounding(
    recipe: RecipeResult,
    segments: Sequence[Mapping[str, Any]],
    segment_ids: Iterable[str] | None = None,
    frame_ids: Iterable[str] | None = None,
    *,
    reconciled_ingredients: Sequence[Ingredient] = (),
) -> RecipeResult:
    """Validate canonical IDs and transcript-grounded claims after sensory merging."""
    valid_segments = frozenset(segment_ids) if segment_ids is not None else None
    valid_frames = frozenset(frame_ids) if frame_ids is not None else None
    segment_text = _segment_text_by_id(segments)

    for index, ingredient in enumerate(recipe.ingredients):
        _validate_evidence_sets(
            ingredient.evidence,
            valid_segments,
            valid_frames,
            f"ingredient[{index}]",
        )

    for step_index, step in enumerate(recipe.steps):
        location = f"step[{step_index}]"
        _validate_evidence_sets(
            step.evidence,
            valid_segments,
            valid_frames,
            location,
        )
        if not step.evidence.segment_ids:
            raise RecipeAIPipelineError(
                "unsupported_spoken_claim",
                f"{location} has no transcript segment evidence.",
            )
        if not step.original_spoken_words or not step.original_spoken_words.strip():
            raise RecipeAIPipelineError(
                "unsupported_spoken_claim",
                f"{location} has no original spoken words.",
            )
        if not _spoken_expression_is_supported(
            step.original_spoken_words,
            step.evidence.segment_ids,
            segment_text,
        ):
            raise RecipeAIPipelineError(
                "unsupported_spoken_claim",
                f"{location}.original_spoken_words is absent from cited transcript evidence.",
            )
        _validate_duration_claim(step.duration_seconds, step.evidence.segment_ids, segment_text, step_index)
        _validate_heat_claim(step.instruction_english, step.evidence.segment_ids, segment_text, step_index)

        known_ingredients = {
            _normalize_text(item.name)
            for item in reconciled_ingredients
        }
        unknown = [
            name
            for name in step.ingredients_involved
            if _normalize_text(name) not in known_ingredients
        ]
        if unknown:
            raise RecipeAIPipelineError(
                "unsupported_ingredient_claim",
                f"{location} references ingredient(s) absent from reconciled ingredients: "
                f"{', '.join(unknown)}.",
            )

        for cue_index, cue in enumerate(step.sensory_cues):
            _validate_sensory_cue(
                cue,
                valid_segments,
                valid_frames,
                segment_text,
                f"{location}.sensory_cue[{cue_index}]",
            )

    for index, cue in enumerate(recipe.sensory_cues):
        _validate_sensory_cue(
            cue,
            valid_segments,
            valid_frames,
            segment_text,
            f"sensory_cue[{index}]",
        )

    for index, observation in enumerate(recipe.visual_observations):
        location = f"visual_observation[{index}]"
        _validate_evidence_sets(
            observation.evidence,
            valid_segments,
            valid_frames,
            location,
        )
        if observation.frame_id not in observation.evidence.frame_ids:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"{location}.frame_id is absent from its evidence.",
            )
        if valid_frames is not None and observation.frame_id not in valid_frames:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"{location} references unknown frame evidence.",
            )

    for index, tip in enumerate(recipe.traditional_cooking_tips):
        location = f"traditional_cooking_tip[{index}]"
        _validate_evidence_sets(
            tip.evidence,
            valid_segments,
            valid_frames,
            location,
        )
        if tip.source_type.value == "visual":
            if tip.evidence.segment_ids or not tip.evidence.frame_ids:
                raise RecipeAIPipelineError(
                    "unsupported_cooking_tip",
                    f"{location} is visual but lacks frame-only evidence.",
                )
            if tip.original_expression is not None:
                raise RecipeAIPipelineError(
                    "unsupported_cooking_tip",
                    f"{location} is visual and cannot contain an original spoken expression.",
                )
        else:
            if tip.source_type.value != "explicit" or tip.evidence.frame_ids:
                raise RecipeAIPipelineError(
                    "unsupported_cooking_tip",
                    f"{location} must be transcript-explicit evidence.",
                )
            if not tip.original_expression or not _spoken_expression_is_supported(
                tip.original_expression,
                tip.evidence.segment_ids,
                segment_text,
            ):
                raise RecipeAIPipelineError(
                    "unsupported_cooking_tip",
                    f"{location}.original_expression is absent from cited transcript evidence.",
                )

    return recipe


def _validate_evidence_sets(
    evidence: EvidenceReference,
    valid_segments: frozenset[str] | None,
    valid_frames: frozenset[str] | None,
    location: str,
) -> None:
    if valid_segments is not None:
        unknown_segments = set(evidence.segment_ids) - set(valid_segments)
        if unknown_segments:
            raise RecipeAIPipelineError(
                "invalid_segment_id",
                f"{location} references unknown segment evidence.",
            )
    if valid_frames is not None:
        unknown_frames = set(evidence.frame_ids) - set(valid_frames)
        if unknown_frames:
            raise RecipeAIPipelineError(
                "invalid_frame_id",
                f"{location} references unknown frame evidence.",
            )


def _validate_sensory_cue(
    cue: SensoryCue,
    valid_segments: frozenset[str] | None,
    valid_frames: frozenset[str] | None,
    segment_text: dict[str, str],
    location: str,
) -> None:
    _validate_evidence_sets(
        cue.evidence,
        valid_segments,
        valid_frames,
        location,
    )
    if cue.source_type.value == "visual":
        if cue.evidence.segment_ids or not cue.evidence.frame_ids:
            raise RecipeAIPipelineError(
                "unsupported_sensory_claim",
                f"{location} is visual but lacks frame-only evidence.",
            )
        if cue.original_expression is not None:
            raise RecipeAIPipelineError(
                "unsupported_sensory_claim",
                f"{location} is visual and cannot contain an original spoken expression.",
            )
        return

    if cue.evidence.frame_ids or not cue.evidence.segment_ids:
        raise RecipeAIPipelineError(
            "unsupported_sensory_claim",
            f"{location} must be transcript evidence only.",
        )
    if not cue.original_expression or not _spoken_expression_is_supported(
        cue.original_expression,
        cue.evidence.segment_ids,
        segment_text,
    ):
        raise RecipeAIPipelineError(
            "unsupported_sensory_claim",
            f"{location}.original_expression is absent from cited transcript evidence.",
        )


def _segment_text_by_id(
    segments: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    return {
        str(segment["segment_id"]): str(segment["text"])
        for segment in segments
        if isinstance(segment, Mapping)
        and segment.get("segment_id") is not None
        and isinstance(segment.get("text"), str)
    }


def _spoken_expression_is_supported(
    expression: str,
    segment_ids: Sequence[str],
    segment_text: Mapping[str, str],
) -> bool:
    normalized_expression = _normalize_text(expression)
    if not normalized_expression:
        return False
    return any(
        normalized_expression in _normalize_text(segment_text[segment_id])
        for segment_id in segment_ids
        if segment_id in segment_text
    )


def _validate_duration_claim(
    duration_seconds: float | None,
    segment_ids: Sequence[str],
    segment_text: Mapping[str, str],
    step_index: int,
) -> None:
    if duration_seconds is None:
        return
    cited_parts = [segment_text[item] for item in segment_ids if item in segment_text]
    patterns = (
        (r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)\b", 1),
        (r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", 60),
        (r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", 3600),
    )
    import re
    supported = any(
        abs(float(match.group(1)) * multiplier - duration_seconds) < 0.01
        for pattern, multiplier in patterns
        for part in cited_parts for match in re.finditer(pattern, part, flags=re.IGNORECASE)
    )
    if not supported:
        raise RecipeAIPipelineError(
            "unsupported_duration_claim",
            f"step[{step_index}] contains a duration not stated in cited evidence.",
        )


def _validate_heat_claim(
    instruction: str,
    segment_ids: Sequence[str],
    segment_text: Mapping[str, str],
    step_index: int,
) -> None:
    cited_parts = [segment_text[item] for item in segment_ids if item in segment_text]
    import re
    heat_claim = re.compile(
        r"\b(?:low|medium|high)\s+(?:flame|heat)\b"
        r"|\b\d+(?:\.\d+)?\s*(?:\u00b0|deg(?:ree)?)\s*[cf]?\b"
        r"|\b\d+\s+degrees?\b",
        re.IGNORECASE,
    )
    for match in heat_claim.finditer(instruction):
        if not any(
            _normalize_claim_text(match.group(0)) in _normalize_claim_text(part)
            for part in cited_parts
        ):
            raise RecipeAIPipelineError(
                "unsupported_heat_claim",
                f"step[{step_index}] contains an unsupported temperature or flame claim.",
            )


def _join_unique_expressions(
    first: str | None,
    second: str | None,
) -> str | None:
    if not first:
        return second
    if not second:
        return first
    if _normalize_text(second) in _normalize_text(first):
        return first
    return f"{first}; {second}"


def _lower_confidence(first: Confidence, second: Confidence) -> Confidence:
    ranking = {
        Confidence.LOW: 0,
        Confidence.MEDIUM: 1,
        Confidence.HIGH: 2,
    }
    return min((first, second), key=ranking.__getitem__)


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _normalize_claim_text(value: str) -> str:
    import re
    return " ".join(re.sub(r"[^\w\u0C00-\u0C7F]+", " ", value.casefold()).split())


def _stage_error(code: str, message: str, exc: Exception) -> RecipeAIPipelineError:
    if isinstance(exc, RecipeAIPipelineError):
        return exc
    provider_code = getattr(exc, "code", None)
    if provider_code == "qwen_rate_limited":
        return RecipeAIPipelineError(
            "qwen_rate_limited",
            "Groq rate limited the AI request. Wait for the provider reset before retrying.",
            provider_metadata=getattr(exc, "provider_metadata", {}),
            stage=code,
        )
    return RecipeAIPipelineError(code, message, stage=code)


def _provider_metadata_warnings(metadata: Any) -> list[str]:
    safe_metadata = _sanitize_rate_limit_metadata(metadata)
    return [f"groq_{key}:{value}" for key, value in sorted(safe_metadata.items())]


def _sanitize_rate_limit_metadata(metadata: Any) -> dict[str, str]:
    """Allow only short, well-formed rate-limit headers and provider identifiers."""
    if not isinstance(metadata, Mapping):
        return {}
    sanitized: dict[str, str] = {}
    for raw_key, raw_value in metadata.items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            continue
        key, value = raw_key.casefold(), raw_value.strip()
        if key not in _RATE_LIMIT_DIAGNOSTIC_KEYS or not value or len(value) > 48:
            continue
        if key in {"provider_code", "provider_type"}:
            valid = re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", value) is not None
        elif key == "retry-after":
            valid = re.fullmatch(r"\d{1,8}", value) is not None
        elif key.endswith("-reset-requests") or key.endswith("-reset-tokens"):
            valid = re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h))+", value) is not None
        else:
            valid = re.fullmatch(r"\d{1,12}", value) is not None
        if valid:
            sanitized[key] = value
    return sanitized


def _sanitize_sensory_error_code(value: Any) -> str | None:
    if isinstance(value, str) and value in _SAFE_SENSORY_ERROR_CODES:
        return value
    return None


def _tuple(values: Iterable[Any] | Any) -> tuple[Any, ...]:
    if isinstance(values, tuple):
        return values
    if isinstance(values, list):
        return tuple(values)
    return tuple(values)


__all__ = [
    "RecipeAIPipelineError",
    "RecipeAIPipelineInput",
    "RecipeAIPipelineOutput",
    "RecipeAIPipeline",
    "run_recipe_ai_pipeline",
    "validate_pipeline_recipe_grounding",
]
