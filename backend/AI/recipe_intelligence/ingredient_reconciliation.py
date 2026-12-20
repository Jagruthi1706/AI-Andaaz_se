"""Deterministic reconciliation of transcript and visual ingredient evidence."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from .schemas import Confidence, EvidenceReference, Ingredient, QuantityType, SourceType

UNKNOWN_VISUAL_NAMES = {"unidentified ingredient", "unknown ingredient"}


def reconcile_ingredients(
    transcript_ingredients: list[Ingredient | dict[str, Any]],
    visual_ingredients: list[Ingredient | dict[str, Any]],
) -> list[Ingredient]:
    """Combine compatible evidence while keeping quantity claims and sources clear.

    Matching is deliberately conservative: standardized names match only after
    case and whitespace normalization. Transcript records with distinct quantity
    claims remain separate. Repeated compatible mentions and repeated clear visual
    observations are coalesced while their evidence IDs and expressions remain.
    """
    transcript = _validate_records(transcript_ingredients, "transcript")
    visual = _validate_records(visual_ingredients, "visual")
    _check_visual_quantities(visual)

    transcript_claims = _group_transcript_claims(transcript)
    clear_visuals, ambiguous_visuals = _separate_visual_identity(visual)
    visual_by_name = _group_clear_visuals(clear_visuals)
    results: list[Ingredient] = []
    matched_visual_names: set[str] = set()

    for claim in transcript_claims:
        identity = _identity_key(claim.name)
        matching_visuals = visual_by_name.get(identity, [])
        if matching_visuals:
            matched_visual_names.add(identity)
        results.append(_combine_transcript_claim(claim, matching_visuals))

    for identity, observations in visual_by_name.items():
        if identity not in matched_visual_names:
            results.append(_combine_visual_only(observations))
    # Ambiguous items cannot be safely deduplicated or matched to spoken names.
    results.extend(_combine_visual_only([item]) for item in ambiguous_visuals)
    return results


def _validate_records(records: list[Ingredient | dict[str, Any]], source: str) -> list[Ingredient]:
    validated: list[Ingredient] = []
    for index, record in enumerate(records):
        try:
            ingredient = (
                record.model_copy(deep=True)
                if isinstance(record, Ingredient)
                else Ingredient.model_validate(record)
            )
        except ValidationError as exc:
            raise ValueError(f"Invalid {source} ingredient at index {index}: {exc}") from exc
        validated.append(ingredient)
    return validated


def _check_visual_quantities(visual: list[Ingredient]) -> None:
    for index, ingredient in enumerate(visual):
        if ingredient.source_type != SourceType.VISUAL:
            raise ValueError(
                f"Visual ingredient at index {index} must have source_type='visual'."
            )
        if ingredient.quantity is not None or ingredient.quantity_type != QuantityType.UNSPECIFIED:
            raise ValueError(
                f"Visual ingredient at index {index} cannot supply a quantity claim."
            )


def _group_transcript_claims(ingredients: list[Ingredient]) -> list[Ingredient]:
    grouped: OrderedDict[tuple[Any, ...], Ingredient] = OrderedDict()
    for ingredient in ingredients:
        key = (
            _identity_key(ingredient.name),
            ingredient.source_type.value,
            ingredient.quantity,
            (ingredient.unit or "").casefold().strip(),
            ingredient.quantity_type.value,
            _normalized_text(ingredient.original_quantity_expression),
        )
        previous = grouped.get(key)
        if previous is None:
            grouped[key] = ingredient
        else:
            _merge_provenance(previous, ingredient)
    return list(grouped.values())


def _separate_visual_identity(
    ingredients: list[Ingredient],
) -> tuple[list[Ingredient], list[Ingredient]]:
    clear: list[Ingredient] = []
    ambiguous: list[Ingredient] = []
    for ingredient in ingredients:
        unresolved = (
            _identity_key(ingredient.name) in UNKNOWN_VISUAL_NAMES
            or (ingredient.confidence == Confidence.LOW and ingredient.needs_confirmation)
        )
        (ambiguous if unresolved else clear).append(ingredient)
    return clear, ambiguous


def _group_clear_visuals(ingredients: list[Ingredient]) -> OrderedDict[str, list[Ingredient]]:
    grouped: OrderedDict[str, list[Ingredient]] = OrderedDict()
    for ingredient in ingredients:
        grouped.setdefault(_identity_key(ingredient.name), []).append(ingredient)
    return grouped


def _combine_transcript_claim(
    transcript: Ingredient, visual_observations: list[Ingredient]
) -> Ingredient:
    result = transcript.model_copy(deep=True)
    if visual_observations:
        result.source_types = _unique_sources(
            result.source_types or [result.source_type], [SourceType.VISUAL]
        )
        result.visual_descriptions = _unique_texts(
            result.visual_descriptions,
            [item.original_expression for item in visual_observations],
        )
        for observation in visual_observations:
            _merge_evidence(result.evidence, observation.evidence)
            result.confidence = _lower_confidence(result.confidence, observation.confidence)
            result.needs_confirmation = result.needs_confirmation or observation.needs_confirmation
    else:
        result.source_types = _unique_sources(
            result.source_types or [result.source_type], []
        )
    return result


def _combine_visual_only(observations: list[Ingredient]) -> Ingredient:
    result = observations[0].model_copy(deep=True)
    result.quantity = None
    result.unit = None
    result.original_quantity_expression = None
    result.quantity_type = QuantityType.UNSPECIFIED
    result.source_type = SourceType.VISUAL
    result.source_types = [SourceType.VISUAL]
    result.visual_descriptions = _unique_texts(
        [], [item.original_expression for item in observations]
    )
    # Visual descriptions have their own field for reconciled data. Keep the
    # original expression empty so a vision observation cannot look spoken.
    result.original_expression = None
    for observation in observations[1:]:
        _merge_evidence(result.evidence, observation.evidence)
        result.confidence = _lower_confidence(result.confidence, observation.confidence)
        result.needs_confirmation = result.needs_confirmation or observation.needs_confirmation
        result.visual_descriptions = _unique_texts(
            result.visual_descriptions, [observation.original_expression]
        )
    return result


def _merge_provenance(target: Ingredient, source: Ingredient) -> None:
    target.original_expression = _join_unique(target.original_expression, source.original_expression)
    target.original_quantity_expression = _join_unique(
        target.original_quantity_expression, source.original_quantity_expression
    )
    _merge_evidence(target.evidence, source.evidence)
    target.confidence = _lower_confidence(target.confidence, source.confidence)
    target.needs_confirmation = target.needs_confirmation or source.needs_confirmation


def _merge_evidence(target: EvidenceReference, source: EvidenceReference) -> None:
    target.segment_ids = list(dict.fromkeys(target.segment_ids + source.segment_ids))
    target.frame_ids = list(dict.fromkeys(target.frame_ids + source.frame_ids))


def _identity_key(name: str) -> str:
    return " ".join(name.casefold().split())


def _normalized_text(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _unique_sources(first: list[SourceType], second: list[SourceType]) -> list[SourceType]:
    return list(dict.fromkeys(first + second))


def _unique_texts(first: list[str], second: list[str | None]) -> list[str]:
    values = list(first)
    seen = {_normalized_text(value) for value in values}
    for value in second:
        if value and _normalized_text(value) not in seen:
            values.append(value)
            seen.add(_normalized_text(value))
    return values


def _join_unique(first: str | None, second: str | None) -> str | None:
    values = _unique_texts([], [first, second])
    return "; ".join(values) if values else None


def _lower_confidence(first: Confidence, second: Confidence) -> Confidence:
    ranking = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}
    return min((first, second), key=ranking.__getitem__)


__all__ = ["reconcile_ingredients"]
