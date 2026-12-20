"""Evidence-grounded generation of editable family recipe results."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from .qwen_client import QwenClient, QwenRateLimitError
from .schemas import (
    CookingStep,
    Ingredient,
    QuantityType,
    RecipeResult,
    RecipeStatus,
    SourceType,
    VisualObservation,
)
from .validator import validate_recipe_result

SYSTEM_PROMPT = """You reconstruct a family recipe using only the supplied evidence.
The inputs are separated into transcript segments, reconciled ingredients, and visual
observations. Transcript evidence is the only source for spoken instructions, amounts,
durations, cooking order, sensory descriptions, and traditional tips. Visual evidence
supports appearance only. Never derive an ingredient quantity from an image or infer
that an ambiguous visual item is an ingredient named in the transcript. Do not fill gaps
with a conventional recipe, common ingredients, assumed ratios, temperatures, flame
levels, or cooking times. Preserve Telugu, English, and code-switched original words.
For each cooking step return original_spoken_words copied verbatim from a cited
transcript segment and cite one or more supplied segment IDs in evidence.segment_ids.
Do not create steps when no source words support them. A step may have duration_seconds
only when that exact duration is stated in its cited segment. Do not return visual
observations; those are supplied by the vision component. Keep tips only when the cook
actually stated them and cite the segment. Unknown recipe name and regional name must
be null unless spoken in the evidence. story must remain null unless the transcript
contains a directly supported personal story. AI confidence is not human verification.
Return only one JSON object with RecipeResult content fields: recipe_name,
regional_name, original_languages, english_representation, telugu_representation,
story, ingredients, steps, sensory_cues, visual_observations,
traditional_cooking_tips, uncertainties, missing_information, and review_warnings.
Use the supplied ingredient data without changing any ingredient or quantity. The
ingredients and visual_observations in the final result will be taken from those inputs.
Set unknown values to null or empty arrays. Do not include markdown or explanations."""


class RecipeGenerationError(ValueError):
    """Raised when generated recipe content is malformed or not evidence-grounded."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "recipe_generation_failed",
        provider_metadata: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.provider_metadata = provider_metadata or {}


def generate_recipe_from_evidence(
    transcript: str | None,
    segments: list[Any],
    ingredients: list[Ingredient | dict[str, Any]],
    visual_observations: list[Any] | None = None,
    qwen_client: QwenClient | None = None,
) -> RecipeResult:
    """Generate a partial or complete RecipeResult from supplied evidence only.

    Segment entries can be mappings or objects with ``segment_id``/``id`` and
    ``text`` attributes. The shared MediaAnalysisResult contract is intentionally
    not imported; callers pass its relevant data until integration is defined.
    """
    segment_records, segment_text = _prepare_segments(segments)
    segment_ids = [record["segment_id"] for record in segment_records]
    recipe_ingredients = _validate_ingredients(ingredients)
    visual_models = _prepare_visual_observations(visual_observations or [])
    frame_ids = list(dict.fromkeys(
        frame_id for observation in visual_models for frame_id in observation.evidence.frame_ids
    ))

    if not transcript or not transcript.strip():
        return _partial_result(
            recipe_ingredients, visual_models, segment_ids, frame_ids,
            warning="No transcript text was supplied; spoken instructions were not generated.",
        )

    client = qwen_client if qwen_client is not None else QwenClient()
    prompt_data = {
        "transcript": transcript,
        "transcript_segments": segment_records,
        "reconciled_ingredients": [item.model_dump(mode="json") for item in recipe_ingredients],
        "visual_observations": [item.model_dump(mode="json") for item in visual_models],
    }
    try:
        response = client.generate_text(
            SYSTEM_PROMPT,
            json.dumps(prompt_data, ensure_ascii=False),
            temperature=0.1,
            max_tokens=4096,
        )
    except QwenRateLimitError as exc:
        raise RecipeGenerationError(
            "Recipe generation was rate limited by Groq.",
            code=exc.code,
            provider_metadata=exc.provider_metadata,
        ) from None
    except Exception as exc:
        raise RecipeGenerationError("Qwen recipe generation request failed.") from None

    generated = _parse_response(response)
    generated["recipe_id"] = uuid4().hex
    generated["ingredients"] = [item.model_dump(mode="json") for item in recipe_ingredients]
    generated["visual_observations"] = [item.model_dump(mode="json") for item in visual_models]
    generated["human_verified"] = False
    generated["status"] = RecipeStatus.NEEDS_REVIEW.value
    _sanitize_unsupported_metadata(generated, transcript, segment_text)
    _add_input_uncertainties(generated, recipe_ingredients, visual_models)
    _add_missing_information(generated, recipe_ingredients)

    try:
        result = RecipeResult.model_validate(generated)
        result = validate_recipe_result(
            result, segment_ids=segment_ids, frame_ids=frame_ids
        )
        _validate_instruction_grounding(result, segment_text)
        _validate_instruction_claims(result, recipe_ingredients)
    except (ValidationError, ValueError) as exc:
        message = _validation_summary(exc) if isinstance(exc, ValidationError) else str(exc)
        raise RecipeGenerationError(f"Generated recipe failed validation: {message}") from None
    return result


def _prepare_segments(segments: list) -> tuple[list[dict[str, str]], dict[str, str]]:
    records: list[dict[str, str]] = []
    text_by_id: dict[str, str] = {}
    for segment in segments:
        segment_id = _value(segment, "segment_id") or _value(segment, "id")
        text = _value(segment, "text")
        if segment_id is None or text is None:
            continue
        normalized_id, normalized_text = str(segment_id), str(text)
        if normalized_id in text_by_id:
            raise RecipeGenerationError(f"Duplicate transcript segment ID: {normalized_id}.")
        records.append({"segment_id": normalized_id, "text": normalized_text})
        text_by_id[normalized_id] = normalized_text
    return records, text_by_id


def _value(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def _validate_ingredients(ingredients: list[Ingredient | dict[str, Any]]) -> list[Ingredient]:
    validated: list[Ingredient] = []
    for index, ingredient in enumerate(ingredients):
        try:
            value = ingredient.model_copy(deep=True) if isinstance(ingredient, Ingredient) else Ingredient.model_validate(ingredient)
        except ValidationError as exc:
            raise RecipeGenerationError(
                f"Invalid supplied ingredient at index {index}: {_validation_summary(exc)}"
            ) from None
        if value.source_type == SourceType.VISUAL and value.quantity is not None:
            raise RecipeGenerationError(
                f"Visual ingredient at index {index} cannot provide an exact quantity."
            )
        validated.append(value)
    return validated


def _prepare_visual_observations(observations: list) -> list[VisualObservation]:
    prepared: list[VisualObservation] = []
    for index, observation in enumerate(observations):
        if isinstance(observation, VisualObservation):
            prepared.append(observation.model_copy(deep=True))
            continue
        if isinstance(observation, Ingredient):
            prepared.extend(_visual_ingredient_to_observations(observation, index))
            continue
        if not isinstance(observation, Mapping):
            raise RecipeGenerationError(f"Invalid visual observation at index {index}.")
        if "frame_id" in observation:
            prepared.append(_validate_visual_observation(observation, index))
        else:
            try:
                ingredient = Ingredient.model_validate(observation)
            except ValidationError as exc:
                raise RecipeGenerationError(
                f"Invalid visual observation at index {index}: {_validation_summary(exc)}"
            ) from None
            prepared.extend(_visual_ingredient_to_observations(ingredient, index))
    return prepared


def _validate_visual_observation(value: Mapping[str, Any], index: int) -> VisualObservation:
    try:
        return VisualObservation.model_validate(value)
    except ValidationError as exc:
        raise RecipeGenerationError(
            f"Invalid visual observation at index {index}: {_validation_summary(exc)}"
        ) from None


def _visual_ingredient_to_observations(
    ingredient: Ingredient, index: int
) -> list[VisualObservation]:
    frame_ids = ingredient.evidence.frame_ids
    if ingredient.source_type != SourceType.VISUAL and SourceType.VISUAL not in ingredient.source_types:
        raise RecipeGenerationError(
            f"Visual ingredient at index {index} has no visual source type."
        )
    if not frame_ids:
        raise RecipeGenerationError(
            f"Visual ingredient at index {index} has no frame evidence."
        )
    descriptions = ingredient.visual_descriptions or ([ingredient.original_expression] if ingredient.original_expression else [])
    description = "; ".join(descriptions) if descriptions else ingredient.name
    if ingredient.name.casefold() not in description.casefold():
        description = f"{ingredient.name}: {description}"
    return [VisualObservation(
        description=description,
        frame_id=frame_id,
        timestamp_seconds=None,
        confidence=ingredient.confidence,
        evidence={"segment_ids": [], "frame_ids": [frame_id]},
    ) for frame_id in frame_ids]


def _parse_response(response: str) -> dict[str, Any]:
    cleaned = response.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        payload = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise RecipeGenerationError("Qwen returned invalid JSON for recipe generation.") from None
    if not isinstance(payload, dict):
        raise RecipeGenerationError("Qwen recipe response must be a JSON object.")
    return payload


def _sanitize_unsupported_metadata(
    generated: dict[str, Any], transcript: str, segment_text: dict[str, str]
) -> None:
    evidence_text = " ".join([transcript, *segment_text.values()]).casefold()
    for field in ("recipe_name", "regional_name"):
        value = generated.get(field)
        if isinstance(value, str) and value.strip() and value.casefold() not in evidence_text:
            generated[field] = None
            _append_uncertainty(generated, {
                "description": f"{field.replace('_', ' ').capitalize()} was not established by the supplied evidence.",
                "affected_field": field,
            })
    story = generated.get("story")
    if isinstance(story, str) and story.strip() and story.casefold() not in evidence_text:
        generated["story"] = None
        _append_uncertainty(generated, {
            "description": "A personal story was not directly supported by the supplied evidence.",
            "affected_field": "story",
        })


def _validate_instruction_grounding(
    recipe: RecipeResult, segment_text: dict[str, str]
) -> None:
    for index, step in enumerate(recipe.steps):
        if not step.evidence.segment_ids:
            raise ValueError(f"steps[{index}] must cite at least one transcript segment ID.")
        if not step.original_spoken_words or not step.original_spoken_words.strip():
            raise ValueError(f"steps[{index}] must preserve supporting original spoken words.")
        words = _normalize(step.original_spoken_words)
        if not any(
            words in _normalize(segment_text.get(segment_id, ""))
            for segment_id in step.evidence.segment_ids
        ):
            raise ValueError(
                f"steps[{index}].original_spoken_words must occur in a cited transcript segment."
            )
        cited_text = " ".join(segment_text[item] for item in step.evidence.segment_ids)
        _validate_duration_and_heat(step, cited_text, index)
    for index, tip in enumerate(recipe.traditional_cooking_tips):
        if not tip.evidence.segment_ids or not tip.original_expression:
            raise ValueError(
                f"traditional_cooking_tips[{index}] must preserve its original expression and segment evidence."
            )
        words = _normalize(tip.original_expression)
        if not any(words in _normalize(segment_text.get(item, "")) for item in tip.evidence.segment_ids):
            raise ValueError(
                f"traditional_cooking_tips[{index}] original expression must occur in cited evidence."
            )
    for index, cue in enumerate(recipe.sensory_cues):
        _validate_cue_evidence(cue, f"sensory_cues[{index}]")
    for step_index, step in enumerate(recipe.steps):
        for cue_index, cue in enumerate(step.sensory_cues):
            _validate_cue_evidence(cue, f"steps[{step_index}].sensory_cues[{cue_index}]")


def _validate_cue_evidence(cue: Any, location: str) -> None:
    if cue.source_type == SourceType.VISUAL:
        if not cue.evidence.frame_ids:
            raise ValueError(f"{location} must cite supporting frame evidence.")
    elif not cue.evidence.segment_ids:
        raise ValueError(f"{location} must cite supporting transcript evidence.")


def _validate_duration_and_heat(step: CookingStep, evidence_text: str, index: int) -> None:
    if step.source_type != SourceType.EXPLICIT:
        raise ValueError(f"steps[{index}] must be explicitly supported by transcript evidence.")
    if step.duration_seconds is not None:
        duration_patterns = (
            (r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)\b", 1),
            (r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", 60),
            (r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b", 3600),
        )
        supported = any(
            abs(float(match.group(1)) * multiplier - step.duration_seconds) < 0.01
            for pattern, multiplier in duration_patterns
            for match in re.finditer(pattern, evidence_text, flags=re.IGNORECASE)
        )
        if not supported:
            raise ValueError(f"steps[{index}] contains a duration not stated in cited evidence.")

    heat_claims = re.compile(
        r"\b(?:low|medium|high)\s+(?:flame|heat)\b|\b\d+(?:\.\d+)?\s*(?:\u00b0|deg(?:ree)?)\s*[cf]?\b|\b\d+\s+degrees?\b",
        re.IGNORECASE,
    )
    for match in heat_claims.finditer(step.instruction_english):
        if match.group(0).casefold() not in evidence_text.casefold():
            raise ValueError(f"steps[{index}] contains an unsupported temperature or flame level.")


def _validate_instruction_claims(recipe: RecipeResult, ingredients: list[Ingredient]) -> None:
    known = {_normalize(ingredient.name) for ingredient in ingredients}
    for index, step in enumerate(recipe.steps):
        unknown = [name for name in step.ingredients_involved if _normalize(name) not in known]
        if unknown:
            raise ValueError(
                f"steps[{index}] refers to ingredient(s) absent from supplied ingredients: {', '.join(unknown)}."
            )


def _add_missing_information(
    generated: dict[str, Any], ingredients: list[Ingredient]
) -> None:
    missing = generated.setdefault("missing_information", [])
    uncertainties = generated.setdefault("uncertainties", [])
    if not isinstance(missing, list) or not isinstance(uncertainties, list):
        raise RecipeGenerationError("Qwen missing_information and uncertainties must be lists.")
    if not generated.get("recipe_name"):
        _append_unique(missing, "Recipe name was not established by the supplied evidence.")
    if not generated.get("steps"):
        _append_unique(missing, "Cooking instructions were not available or could not be grounded to transcript segments.")
    for ingredient in ingredients:
        if ingredient.quantity_type == QuantityType.UNSPECIFIED:
            _append_unique(missing, f"Quantity for {ingredient.name} was not stated.")
        elif ingredient.quantity_type == QuantityType.APPROXIMATE:
            _append_unique(missing, f"Exact quantity for {ingredient.name} remains approximate.")
    if not generated.get("recipe_name"):
        _append_uncertainty(generated, {
            "description": "Recipe identity is uncertain because no supported recipe name was provided.",
            "affected_field": "recipe_name",
        })


def _add_input_uncertainties(
    generated: dict[str, Any],
    ingredients: list[Ingredient],
    observations: list[VisualObservation],
) -> None:
    for ingredient in ingredients:
        if ingredient.needs_confirmation:
            _append_uncertainty(generated, {
                "description": f"Ingredient identity or details for {ingredient.name} require human confirmation.",
                "affected_field": "ingredients",
            })
    for observation in observations:
        if observation.description.casefold().startswith(("unidentified ingredient", "unknown ingredient")):
            _append_uncertainty(generated, {
                "description": f"Visual identity remains unresolved in frame {observation.frame_id}.",
                "affected_field": "visual_observations",
            })


def _append_uncertainty(generated: dict[str, Any], uncertainty: dict[str, str]) -> None:
    uncertainties = generated.setdefault("uncertainties", [])
    if not isinstance(uncertainties, list):
        raise RecipeGenerationError("Qwen uncertainties must be a list.")
    if not any(
        isinstance(item, dict) and item.get("affected_field") == uncertainty.get("affected_field")
        and item.get("description") == uncertainty.get("description")
        for item in uncertainties
    ):
        uncertainties.append(uncertainty)


def _partial_result(
    ingredients: list[Ingredient],
    visual_observations: list[VisualObservation],
    segment_ids: list[str],
    frame_ids: list[str],
    warning: str,
) -> RecipeResult:
    payload = {
        "recipe_id": uuid4().hex,
        "recipe_name": None,
        "status": RecipeStatus.NEEDS_REVIEW,
        "human_verified": False,
        "ingredients": [item.model_dump(mode="json") for item in ingredients],
        "visual_observations": [item.model_dump(mode="json") for item in visual_observations],
        "missing_information": [],
        "uncertainties": [],
        "review_warnings": [warning],
    }
    _add_missing_information(payload, ingredients)
    try:
        return validate_recipe_result(payload, segment_ids=segment_ids, frame_ids=frame_ids)
    except (ValidationError, ValueError) as exc:
        message = _validation_summary(exc) if isinstance(exc, ValidationError) else str(exc)
        raise RecipeGenerationError(f"Partial recipe failed validation: {message}") from None


def _append_unique(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _validation_summary(error: ValidationError) -> str:
    """Summarize Pydantic errors without echoing transcript or model values."""
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in error.errors(include_input=False)
    )


__all__ = ["RecipeGenerationError", "SYSTEM_PROMPT", "generate_recipe_from_evidence"]
