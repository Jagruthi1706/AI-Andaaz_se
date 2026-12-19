"""Evidence-grounded, optional structured recipe generation."""

from __future__ import annotations

import json
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.schemas.recipe import GeneratedRecipe


class RecipeGenerationError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class RecipeGenerator(Protocol):
    def generate(
        self,
        recipe_id: str,
        recipe_name: str | None,
        evidence: list[dict[str, Any]],
        source_media: list[str],
    ) -> GeneratedRecipe:
        ...


class GroqRecipeGenerator:
    ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def generate(
        self,
        recipe_id: str,
        recipe_name: str | None,
        evidence: list[dict[str, Any]],
        source_media: list[str],
    ) -> GeneratedRecipe:
        if not self.settings.groq_api_key:
            raise RecipeGenerationError("recipe_provider_not_configured", "Recipe generation provider is not configured", 503)
        allowed_ids = {item.get("evidence_id") for item in evidence if isinstance(item.get("evidence_id"), str)}
        if not allowed_ids:
            raise RecipeGenerationError("recipe_evidence_missing", "Recipe generation requires source evidence", 422)
        prompt = (
            "Create an editable recipe only from the supplied evidence. Preserve Telugu script, English expressions, and "
            "spoken regional ingredient/measurement expressions in original_expression/original_language_text. Never "
            "invent ingredients, quantities, units, cooking times, or actions. Use null for unknown quantities/units, "
            "include evidence_ids for every ingredient and step, and list missing information and uncertainty. Do not "
            "translate or rewrite source speech as if it were an original quote. Return one JSON object with keys: "
            "recipe_name, languages_detected, ingredients, steps, missing_information, uncertainties, warnings, review_status. "
            "Each ingredient: name, quantity, unit, original_expression, confidence, evidence_ids. Each step: step_number, "
            "instruction, original_language_text, ingredients_used, evidence_ids, confidence, is_estimated. Confidence is "
            "low/medium/high; review_status must be needs_review or provisional."
        )
        request = {
            "model": self.settings.recipe_generation_model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps({
                    "recipe_id": recipe_id,
                    "recipe_name_hint": recipe_name,
                    "source_media": source_media,
                    "evidence": evidence,
                }, ensure_ascii=False)},
            ],
        }
        try:
            response = httpx.post(
                self.ENDPOINT,
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                json=request,
                timeout=self.settings.groq_chat_request_timeout_seconds,
            )
        except httpx.TimeoutException:
            raise RecipeGenerationError("recipe_provider_timeout", "Recipe generation request timed out", 504) from None
        except httpx.RequestError:
            raise RecipeGenerationError("recipe_provider_unavailable", "Recipe generation provider is unavailable", 503) from None
        if response.status_code in (401, 403):
            raise RecipeGenerationError("recipe_provider_authentication_failed", "Recipe provider rejected its credentials", 502)
        if response.status_code == 429:
            raise RecipeGenerationError("recipe_provider_rate_limited", "Recipe provider rate limit was reached", 429)
        if response.status_code < 200 or response.status_code >= 300:
            raise RecipeGenerationError("recipe_provider_request_failed", "Recipe generation request failed", 502)
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            generated = json.loads(content)
            if not isinstance(generated, dict):
                raise TypeError
            generated.update({"recipe_id": recipe_id, "source_media": source_media})
            recipe = GeneratedRecipe.model_validate(generated)
        except (ValueError, TypeError, KeyError, IndexError, ValidationError):
            raise RecipeGenerationError("recipe_provider_malformed_response", "Recipe provider returned an invalid recipe", 502) from None

        if recipe.review_status not in {"needs_review", "provisional"}:
            recipe = recipe.model_copy(update={"review_status": "needs_review"})
        evidence_by_id = {item.get("evidence_id"): item for item in evidence}
        for item in [*recipe.ingredients, *recipe.steps]:
            if not item.evidence_ids or any(evidence_id not in allowed_ids for evidence_id in item.evidence_ids):
                raise RecipeGenerationError(
                    "recipe_evidence_reference_invalid",
                    "Generated recipe included an item without a valid source reference",
                    502,
                )
        for ingredient in recipe.ingredients:
            source_text = " ".join(
                str(value)
                for evidence_id in ingredient.evidence_ids
                for value in (
                    evidence_by_id[evidence_id].get("text"),
                    evidence_by_id[evidence_id].get("description"),
                )
                if isinstance(value, str)
            ).casefold()
            # Only retain quantities, units, and original expressions literally
            # supported by the cited source. Ambiguous conversions stay null.
            for field_name in ("quantity", "unit", "original_expression"):
                value = getattr(ingredient, field_name)
                if value is not None and value.casefold() not in source_text:
                    raise RecipeGenerationError(
                        "recipe_value_not_grounded",
                        "Generated recipe included a value that was not present in its cited evidence",
                        502,
                    )
        return recipe


def get_recipe_generator(settings: Settings | None = None) -> RecipeGenerator | None:
    settings = settings or get_settings()
    if settings.recipe_generation_provider == "none":
        return None
    if settings.recipe_generation_provider == "groq":
        return GroqRecipeGenerator(settings)
    raise RecipeGenerationError("recipe_provider_unsupported", "Configured recipe provider is unsupported", 503)
