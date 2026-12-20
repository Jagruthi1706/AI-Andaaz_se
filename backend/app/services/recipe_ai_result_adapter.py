"""Map validated Recipe Intelligence output to the existing app recipe contract."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

try:
    from AI.recipe_intelligence.schemas import SourceType
    from app.schemas.recipe import GeneratedRecipe
    from app.services.recipe_ai_pipeline import RecipeAIPipelineOutput
except ModuleNotFoundError:
    from backend.AI.recipe_intelligence.schemas import SourceType
    from backend.app.schemas.recipe import GeneratedRecipe
    from backend.app.services.recipe_ai_pipeline import RecipeAIPipelineOutput


class RecipeAIResultAdapterError(ValueError):
    """Raised when AI result provenance cannot be mapped to app evidence."""


def adapt_recipe_ai_result(
    output: RecipeAIPipelineOutput,
    *,
    recipe_id: str,
    evidence: Iterable[Mapping[str, Any]],
    source_media: Iterable[str] = (),
    languages_detected: Iterable[str] = (),
) -> GeneratedRecipe:
    """Convert a pipeline output while preserving the application's response model.

    Transcript IDs are already canonical app IDs. Canonical frame IDs use the
    adapter's ``frame:<app evidence ID>`` form and are reversed here. Language
    metadata is copied only from the caller's known metadata and recipe fields.
    """
    if not isinstance(recipe_id, str) or not recipe_id.strip():
        raise RecipeAIResultAdapterError("A worker recipe ID is required.")

    evidence_by_id: dict[str, Mapping[str, Any]] = {}
    canonical_frame_to_app: dict[str, str] = {}
    for item in evidence:
        if not isinstance(item, Mapping):
            raise RecipeAIResultAdapterError("Application evidence entries must be mappings.")
        evidence_id = item.get("evidence_id")
        if not isinstance(evidence_id, str) or not evidence_id:
            raise RecipeAIResultAdapterError("Application evidence is missing an evidence ID.")
        if evidence_id in evidence_by_id:
            raise RecipeAIResultAdapterError(f"Duplicate application evidence ID: {evidence_id}")
        evidence_by_id[evidence_id] = item
        if item.get("evidence_type") in {"visual_observation", "visual_ingredient_recognition"}:
            canonical_frame_to_app[f"frame:{evidence_id}"] = evidence_id

    allowed_segments = set(output.segment_ids)
    allowed_frames = set(output.frame_ids)

    def map_ids(segment_ids: Iterable[str], frame_ids: Iterable[str]) -> list[str]:
        mapped: list[str] = []
        for segment_id in segment_ids:
            if segment_id not in allowed_segments or segment_id not in evidence_by_id:
                raise RecipeAIResultAdapterError(f"Unknown transcript evidence ID: {segment_id}")
            if evidence_by_id[segment_id].get("evidence_type") not in {"transcript_segment", "transcript_text"}:
                raise RecipeAIResultAdapterError(f"Transcript evidence ID has the wrong modality: {segment_id}")
            mapped.append(segment_id)
        for frame_id in frame_ids:
            app_id = canonical_frame_to_app.get(frame_id)
            if frame_id not in allowed_frames or app_id is None:
                raise RecipeAIResultAdapterError(f"Unknown or unmappable frame evidence ID: {frame_id}")
            mapped.append(app_id)
        return list(dict.fromkeys(mapped))

    recipe = output.recipe
    reconciled_by_name = {
        _normalize_name(item.name): item for item in output.reconciled_ingredients
    }
    ingredients = []
    for item in recipe.ingredients:
        if not item.evidence.segment_ids and not item.evidence.frame_ids:
            raise RecipeAIResultAdapterError(
                f"Ingredient has no evidence references: {item.name}"
            )
        reconciled = reconciled_by_name.get(_normalize_name(item.name))
        if reconciled is None:
            raise RecipeAIResultAdapterError(
                f"Ingredient was not supported by reconciliation: {item.name}"
            )
        if not (
            set(item.evidence.segment_ids) & set(reconciled.evidence.segment_ids)
            or set(item.evidence.frame_ids) & set(reconciled.evidence.frame_ids)
        ):
            raise RecipeAIResultAdapterError(
                f"Ingredient evidence does not match reconciliation: {item.name}"
            )
        quantity = None if item.quantity is None else _number_text(item.quantity)
        original_expression = item.original_expression
        if original_expression is None and item.original_quantity_expression:
            original_expression = item.original_quantity_expression
        ingredients.append({
            "name": item.name,
            "quantity": quantity,
            "unit": item.unit,
            "original_expression": original_expression,
            "confidence": item.confidence.value,
            "evidence_ids": map_ids(item.evidence.segment_ids, item.evidence.frame_ids),
        })

    steps = []
    for step in recipe.steps:
        steps.append({
            "step_number": step.step_number,
            "instruction": step.instruction_english,
            "original_language_text": step.original_spoken_words,
            "ingredients_used": list(step.ingredients_involved),
            "evidence_ids": map_ids(step.evidence.segment_ids, step.evidence.frame_ids),
            "confidence": step.confidence.value,
            "is_estimated": step.source_type != SourceType.EXPLICIT or step.needs_confirmation,
        })

    # Only application-provided detected-language metadata is authoritative.
    # Recipe model output may not introduce a language classification.
    known_languages = list(dict.fromkeys(
        value for value in languages_detected
        if isinstance(value, str) and value.strip()
    ))
    uncertainties = [item.description for item in recipe.uncertainties]
    warnings = list(dict.fromkeys([*recipe.review_warnings, *output.warnings]))
    if any(
        item.original_expression and item.original_quantity_expression
        and item.original_expression != item.original_quantity_expression
        for item in recipe.ingredients
    ):
        warnings.append("original_quantity_expression_not_representable_in_app_schema")
    # The app contract has only review-required statuses; never promote AI output.
    payload = {
        "recipe_id": recipe_id,
        "recipe_name": recipe.recipe_name,
        "languages_detected": known_languages,
        "ingredients": ingredients,
        "steps": steps,
        "missing_information": list(recipe.missing_information),
        "uncertainties": uncertainties,
        "warnings": warnings,
        "source_media": list(dict.fromkeys(source_media)),
        "review_status": "needs_review",
    }
    return GeneratedRecipe.model_validate(payload)


def _number_text(value: float) -> str:
    return str(int(value)) if value.is_integer() else format(value, ".15g")


def _normalize_name(value: str) -> str:
    return " ".join(value.casefold().split())


__all__ = ["RecipeAIResultAdapterError", "adapt_recipe_ai_result"]
