"""Validation entry point for recipe results and upstream evidence references."""

from collections.abc import Iterable
from typing import Any

from pydantic import ValidationError

from .schemas import RecipeResult


def validate_recipe_result(
    data: RecipeResult | dict[str, Any],
    *,
    segment_ids: Iterable[str] | None = None,
    frame_ids: Iterable[str] | None = None,
) -> RecipeResult:
    """Validate a result and, when supplied, ensure cited IDs exist upstream.

    Pass IDs from MediaAnalysisResult once its shared contract is available.
    Pydantic errors are allowed through unchanged for useful field locations.
    """
    recipe = data if isinstance(data, RecipeResult) else RecipeResult.model_validate(data)
    valid_segments = set(segment_ids) if segment_ids is not None else None
    valid_frames = set(frame_ids) if frame_ids is not None else None

    for location, evidence in _iter_evidence(recipe):
        _check_ids(evidence.segment_ids, valid_segments, "segment", location)
        _check_ids(evidence.frame_ids, valid_frames, "frame", location)
    return recipe


def _iter_evidence(recipe: RecipeResult):
    for index, ingredient in enumerate(recipe.ingredients):
        yield f"ingredients[{index}].evidence", ingredient.evidence
    for index, step in enumerate(recipe.steps):
        yield f"steps[{index}].evidence", step.evidence
        for cue_index, cue in enumerate(step.sensory_cues):
            yield f"steps[{index}].sensory_cues[{cue_index}].evidence", cue.evidence
    for index, cue in enumerate(recipe.sensory_cues):
        yield f"sensory_cues[{index}].evidence", cue.evidence
    for index, observation in enumerate(recipe.visual_observations):
        yield f"visual_observations[{index}].evidence", observation.evidence
    for index, tip in enumerate(recipe.traditional_cooking_tips):
        yield f"traditional_cooking_tips[{index}].evidence", tip.evidence


def _check_ids(
    cited_ids: list[str], valid_ids: set[str] | None, evidence_type: str, location: str
) -> None:
    if valid_ids is None:
        return
    unknown = sorted(set(cited_ids) - valid_ids)
    if unknown:
        raise ValueError(
            f"{location} references unknown {evidence_type} evidence ID(s): {', '.join(unknown)}"
        )


__all__ = ["RecipeResult", "ValidationError", "validate_recipe_result"]
