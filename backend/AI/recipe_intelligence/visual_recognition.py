"""Evidence-grounded visual ingredient recognition for local media frames."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .qwen_client import ImageInputError, QwenClient
from .schemas import Ingredient

SYSTEM_PROMPT = """You are a cautious visual analyst identifying food ingredients from one
image frame. Use only visible pixels as evidence. Do not use recipe conventions, likely
dish ingredients, transcript context, or assumptions. Do not label utensils, cookware,
packaging, tableware, or decorations as ingredients. Identify an ingredient by its
standardized English name only when the image supports that identity; otherwise use
name 'Unidentified ingredient', provide a literal visible description, set
identity_uncertain true, confidence low, and needs_confirmation true. Do not infer
quantities from apparent size, count, or container volume. For every entry provide:
name, description, confidence (low/medium/high), identity_uncertain (boolean), and
is_ingredient (boolean). Include food-like items with uncertain identity only as
unidentified ingredients. Return JSON only in the form {\"observations\":[...]}; use
an empty list when no ingredient is visible. Do not include markdown or explanations."""


class VisualRecognitionError(ValueError):
    """Raised when frame input or model output cannot be safely interpreted."""


def recognize_visual_ingredients(
    frames: list,
    qwen_client: QwenClient | None = None,
) -> list[Ingredient]:
    """Recognize visually supported ingredients and attach exact frame evidence.

    Frame objects may be the existing media pipeline VideoFrame dataclass or
    mappings with ``frame_id`` and ``path``/``image_path`` fields. Each frame is
    analyzed independently so transcript or neighboring-frame context cannot
    introduce unsupported ingredient claims.
    """
    if not frames:
        return []
    client = qwen_client or QwenClient()
    results: list[Ingredient] = []
    for frame in frames:
        frame_id, image_path = _frame_fields(frame)
        try:
            response = client.generate_with_image(
                SYSTEM_PROMPT,
                "Identify any visually observable food ingredients in this frame.",
                image_path,
                temperature=0.1,
                max_tokens=2048,
            )
        except ImageInputError as exc:
            raise VisualRecognitionError(str(exc)) from None
        results.extend(_parse_observations(response, frame_id))
    return results


def _frame_fields(frame: Any) -> tuple[str, Path]:
    frame_id = _field(frame, "frame_id")
    image_path = _field(frame, "path") or _field(frame, "image_path")
    if not isinstance(frame_id, str) or not frame_id.strip():
        raise VisualRecognitionError("Frame is missing a valid frame_id.")
    if image_path is None:
        raise VisualRecognitionError("Frame is missing its image path.")
    if "\x00" in str(image_path):
        raise VisualRecognitionError("Frame image is inaccessible.")
    try:
        path = Path(image_path)
        is_file = path.is_file()
        size = path.stat().st_size if is_file else 0
    except (OSError, TypeError, ValueError):
        raise VisualRecognitionError("Frame image is inaccessible.") from None
    if not is_file or not size:
        raise VisualRecognitionError("Frame image is missing or empty.")
    return frame_id, path


def _field(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _parse_observations(response: str, frame_id: str) -> list[Ingredient]:
    cleaned = response.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        payload = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise VisualRecognitionError("Qwen returned invalid JSON for visual recognition.") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("observations"), list):
        raise VisualRecognitionError("Qwen response must contain an observations list.")

    ingredients: list[Ingredient] = []
    for observation in payload["observations"]:
        if not isinstance(observation, dict):
            raise VisualRecognitionError("Each visual observation must be a JSON object.")
        required = {"name", "description", "confidence", "identity_uncertain", "is_ingredient"}
        if not required.issubset(observation):
            missing = ", ".join(sorted(required - observation.keys()))
            raise VisualRecognitionError(f"Visual observation is missing required fields: {missing}.")
        if not isinstance(observation["is_ingredient"], bool):
            raise VisualRecognitionError("is_ingredient must be a boolean.")
        if not observation["is_ingredient"]:
            continue
        uncertain = observation["identity_uncertain"]
        if not isinstance(uncertain, bool):
            raise VisualRecognitionError("identity_uncertain must be a boolean.")
        name = observation["name"]
        description = observation["description"]
        if uncertain:
            name = "Unidentified ingredient"
        try:
            ingredient = Ingredient.model_validate({
                "name": name,
                "original_expression": description,
                "quantity": None,
                "unit": None,
                "original_quantity_expression": None,
                "quantity_type": "unspecified",
                "source_type": "visual",
                "confidence": "low" if uncertain else observation["confidence"],
                "evidence": {"segment_ids": [], "frame_ids": [frame_id]},
                "needs_confirmation": uncertain,
            })
        except ValidationError as exc:
            raise VisualRecognitionError(
                f"Qwen returned an invalid visual ingredient: {exc}"
            ) from exc
        ingredients.append(ingredient)
    return ingredients


__all__ = ["SYSTEM_PROMPT", "VisualRecognitionError", "recognize_visual_ingredients"]
