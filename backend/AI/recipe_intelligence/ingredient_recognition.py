"""Evidence-grounded ingredient extraction from cooking transcripts."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from .qwen_client import QwenClient
from .schemas import Ingredient

SYSTEM_PROMPT = """You are an evidence-grounded cooking transcript analyst.
Extract only ingredients explicitly mentioned in the supplied transcript or segments.
Do not add ingredients because they are common in a dish or recipe. Normalize each
ingredient to a concise English name, while preserving its original spoken phrase.
Preserve Telugu, English, and Telugu-English code-switched expressions as spoken.
Extract a numeric quantity and unit only when the speaker explicitly states an exact
amount. For approximate expressions such as 'koncham', keep quantity null and retain
the phrase as original_quantity_expression; never convert it to a number. If no amount
is stated, use quantity_type 'unspecified'. Distinguish source_type 'explicit' from
'inferred'; prefer explicit only when the transcript supports the ingredient directly.
Use only supplied segment IDs as evidence and omit evidence when no segment supports it.
Mark unclear ingredient names with low confidence and needs_confirmation true.
Return only valid JSON with this shape: {\"ingredients\":[{\"name\":string,
\"original_expression\":string|null,\"quantity\":number|null,\"unit\":string|null,
\"original_quantity_expression\":string|null,\"quantity_type\":\"explicit\"|\"approximate\"|\"unspecified\",
\"source_type\":\"explicit\"|\"inferred\",\"confidence\":\"low\"|\"medium\"|\"high\",
\"evidence\":{\"segment_ids\":[string],\"frame_ids\":[]},\"needs_confirmation\":boolean}]}.
Do not include explanations or markdown fences."""


class IngredientExtractionError(ValueError):
    """Raised when Qwen output cannot be parsed or validated as ingredients."""


def extract_ingredients(
    transcript: str,
    segments: list | None = None,
    *,
    qwen_client: Any | None = None,
) -> list[Ingredient]:
    """Extract transcript-supported ingredients, optionally tied to segment IDs.

    Segment entries may be mappings or objects with ``id``/``segment_id`` and
    ``text`` fields. Only IDs supplied here are retained in model evidence.
    """
    if not transcript or not transcript.strip():
        return []

    client = qwen_client or QwenClient()
    segment_payload, valid_ids = _prepare_segments(segments)
    user_payload = {"transcript": transcript, "segments": segment_payload}
    response = client.generate_text(
        SYSTEM_PROMPT,
        json.dumps(user_payload, ensure_ascii=False),
        temperature=0.1,
        max_tokens=2048,
    )
    records = _parse_response(response)
    ingredients = [_validate_ingredient(record) for record in records]
    for ingredient in ingredients:
        ingredient.evidence.segment_ids = [
            segment_id for segment_id in ingredient.evidence.segment_ids
            if segment_id in valid_ids
        ]
        # Extraction is transcript-only; image evidence is outside this component.
        ingredient.evidence.frame_ids = []
    return _merge_duplicate_mentions(ingredients)


def _prepare_segments(segments: list | None) -> tuple[list[dict[str, str]], set[str]]:
    prepared: list[dict[str, str]] = []
    valid_ids: set[str] = set()
    for segment in segments or []:
        segment_id = _field(segment, "segment_id") or _field(segment, "id")
        text = _field(segment, "text")
        if segment_id is None or text is None:
            continue
        segment_id = str(segment_id)
        text = str(text)
        prepared.append({"segment_id": segment_id, "text": text})
        valid_ids.add(segment_id)
    return prepared, valid_ids


def _field(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _parse_response(response: str) -> list[dict[str, Any]]:
    cleaned = response.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise IngredientExtractionError("Qwen returned invalid JSON for ingredient extraction.") from exc
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict) and isinstance(payload.get("ingredients"), list):
        records = payload["ingredients"]
    else:
        raise IngredientExtractionError(
            "Qwen response must be a JSON object with an 'ingredients' list."
        )
    if not all(isinstance(record, dict) for record in records):
        raise IngredientExtractionError("Every ingredient result must be a JSON object.")
    return records


def _validate_ingredient(record: dict[str, Any]) -> Ingredient:
    try:
        return Ingredient.model_validate(record)
    except ValidationError as exc:
        raise IngredientExtractionError(
            f"Qwen returned an invalid ingredient record: {exc}"
        ) from exc


def _merge_duplicate_mentions(ingredients: list[Ingredient]) -> list[Ingredient]:
    """Merge compatible repeats while retaining distinct quantity claims."""
    merged: list[Ingredient] = []
    by_key: dict[tuple[str, float | None, str | None, str], Ingredient] = {}
    for ingredient in ingredients:
        key = (
            ingredient.name.casefold(), ingredient.quantity,
            (ingredient.unit or "").casefold(), ingredient.quantity_type.value,
        )
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = ingredient
            merged.append(ingredient)
            continue
        existing.original_expression = _join_unique(
            existing.original_expression, ingredient.original_expression
        )
        existing.original_quantity_expression = _join_unique(
            existing.original_quantity_expression, ingredient.original_quantity_expression
        )
        existing.evidence.segment_ids = list(dict.fromkeys(
            existing.evidence.segment_ids + ingredient.evidence.segment_ids
        ))
        existing.needs_confirmation = existing.needs_confirmation or ingredient.needs_confirmation
        existing.confidence = min(
            (existing.confidence, ingredient.confidence),
            key=lambda value: {"low": 0, "medium": 1, "high": 2}[value.value],
        )
    return merged


def _join_unique(first: str | None, second: str | None) -> str | None:
    if not first:
        return second
    if not second or second.casefold() in first.casefold():
        return first
    return f"{first}; {second}"


__all__ = ["IngredientExtractionError", "SYSTEM_PROMPT", "extract_ingredients"]
