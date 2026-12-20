import json

import pytest

from backend.AI.recipe_intelligence.recipe_generation import (
    RecipeGenerationError,
    SYSTEM_PROMPT,
    generate_recipe_from_evidence,
)
from backend.AI.recipe_intelligence.schemas import Ingredient


class FakeQwenClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.call = None

    def generate_text(self, system_prompt, user_prompt, **kwargs):
        self.call = (system_prompt, json.loads(user_prompt), kwargs)
        if self.error:
            raise self.error
        return self.response


def _ingredient(name="Rice", **overrides):
    data = {
        "name": name,
        "original_expression": "one cup rice",
        "quantity": 1,
        "unit": "cup",
        "original_quantity_expression": "one cup",
        "quantity_type": "explicit",
        "source_type": "explicit",
        "confidence": "high",
        "evidence": {"segment_ids": ["SEG1"], "frame_ids": []},
        "needs_confirmation": False,
    }
    data.update(overrides)
    return Ingredient.model_validate(data)


def _step(number=1, *, words="Add one cup rice to the pot.", **overrides):
    data = {
        "step_number": number,
        "instruction_english": "Add one cup rice to the pot.",
        "original_spoken_words": words,
        "ingredients_involved": ["Rice"],
        "confidence": "high",
        "source_type": "explicit",
        "evidence": {"segment_ids": ["SEG1"], "frame_ids": []},
    }
    data.update(overrides)
    return data


def _payload(**overrides):
    data = {
        "recipe_name": "Rice porridge",
        "regional_name": None,
        "original_languages": ["en"],
        "english_representation": "Add rice to the pot.",
        "telugu_representation": None,
        "story": None,
        "steps": [_step()],
        "sensory_cues": [],
        "traditional_cooking_tips": [],
        "uncertainties": [],
        "missing_information": [],
        "review_warnings": [],
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def _run(response=None, *, transcript="We make rice porridge. Add one cup rice to the pot.",
         segments=None, ingredients=None, visual_observations=None, error=None):
    client = FakeQwenClient(response=response, error=error)
    result = generate_recipe_from_evidence(
        transcript,
        segments if segments is not None else [{"segment_id": "SEG1", "text": "Add one cup rice to the pot."}],
        ingredients if ingredients is not None else [_ingredient()],
        visual_observations,
        client,
    )
    return result, client


def test_complete_evidence_supported_recipe():
    result, _ = _run(_payload())
    assert result.recipe_name == "Rice porridge"
    assert result.human_verified is False
    assert result.steps[0].instruction_english == "Add one cup rice to the pot."
    assert result.ingredients[0].quantity == 1
    assert result.status.value == "needs_review"


def test_partial_recipe_records_missing_quantities_without_rejecting():
    salt = _ingredient(
        "Salt", original_expression="koncham uppu", quantity=None, unit=None,
        original_quantity_expression="koncham", quantity_type="approximate",
        evidence={"segment_ids": ["SEG1"], "frame_ids": []}, needs_confirmation=True,
    )
    result, _ = _run(_payload(recipe_name=None, steps=[]), ingredients=[salt])
    assert result.ingredients[0].quantity is None
    assert result.ingredients[0].quantity_type.value == "approximate"
    assert any("Exact quantity for Salt remains approximate" in item for item in result.missing_information)
    assert result.steps == []


def test_telugu_english_original_expression_is_preserved():
    phrase = "carrots ni grate chesi"
    segment = {"segment_id": "SEG_TE", "text": phrase}
    step = _step(words=phrase, ingredients_involved=[], evidence={"segment_ids": ["SEG_TE"], "frame_ids": []})
    payload = _payload(steps=[step])
    result, client = _run(payload, transcript=phrase, segments=[segment], ingredients=[])
    assert result.steps[0].original_spoken_words == phrase
    assert client.call[1]["transcript_segments"] == [segment]


def test_explicit_quantity_and_approximate_quantity_come_from_input_not_model():
    ingredients = [
        _ingredient("Rice"),
        _ingredient("Ghee", original_expression="koncham ghee", quantity=None, unit=None,
                    original_quantity_expression="koncham", quantity_type="approximate",
                    evidence={"segment_ids": ["SEG2"], "frame_ids": []}),
    ]
    model_ingredients = [{"name": "Ghee", "quantity": 100, "unit": "ml"}]
    response = _payload(steps=[_step(ingredients_involved=["Rice"])], ingredients=model_ingredients)
    result, _ = _run(
        response,
        transcript="We make rice porridge. Add one cup rice to the pot. Koncham ghee.",
        segments=[
            {"segment_id": "SEG1", "text": "Add one cup rice to the pot."},
            {"segment_id": "SEG2", "text": "Koncham ghee."},
        ],
        ingredients=ingredients,
    )
    assert [(item.name, item.quantity) for item in result.ingredients] == [("Rice", 1), ("Ghee", None)]
    assert result.ingredients[1].original_quantity_expression == "koncham"


def test_model_cannot_create_a_quantity_for_an_unspecified_ingredient():
    milk = _ingredient("Milk", original_expression="milk", quantity=None, unit=None,
                       original_quantity_expression=None, quantity_type="unspecified")
    result, _ = _run(_payload(steps=[], ingredients=[{"name": "Milk", "quantity": 1}]), ingredients=[milk])
    assert result.ingredients[0].quantity is None
    assert result.ingredients[0].quantity_type.value == "unspecified"


def test_invented_cooking_duration_is_rejected():
    with pytest.raises(RecipeGenerationError, match="duration not stated"):
        _run(_payload(steps=[_step(duration_seconds=300)]))


@pytest.mark.parametrize("instruction", ["Cook on medium flame.", "Cook at 180°C."])
def test_unsupported_temperature_or_flame_level_is_rejected(instruction):
    with pytest.raises(RecipeGenerationError, match="unsupported temperature or flame"):
        _run(_payload(steps=[_step(instruction_english=instruction)]))


def test_steps_must_be_in_order():
    later = _step(2, words="Add one cup rice to the pot.")
    earlier = _step(1, words="Add one cup rice to the pot.")
    with pytest.raises(RecipeGenerationError, match="unique step_number|cooking sequence"):
        _run(_payload(steps=[later, earlier]))


def test_step_provenance_must_reference_known_segment_and_source_words():
    step = _step(evidence={"segment_ids": ["MADE_UP"], "frame_ids": []})
    with pytest.raises(RecipeGenerationError, match="unknown segment evidence ID"):
        _run(_payload(steps=[step]))

    step = _step(words="Fry the onions", evidence={"segment_ids": ["SEG1"], "frame_ids": []})
    with pytest.raises(RecipeGenerationError, match="must occur in a cited transcript segment"):
        _run(_payload(steps=[step]))


def test_step_without_evidence_is_rejected():
    step = _step(evidence={"segment_ids": [], "frame_ids": []})
    with pytest.raises(RecipeGenerationError, match="must cite at least one transcript segment"):
        _run(_payload(steps=[step]))


def test_ambiguous_visual_item_is_preserved_separately_from_spoken_milk():
    visual = Ingredient.model_validate({
        "name": "Unidentified ingredient", "original_expression": "Indistinct white liquid",
        "quantity": None, "quantity_type": "unspecified", "source_type": "visual",
        "confidence": "low", "needs_confirmation": True,
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME9"]},
    })
    milk = _ingredient("Milk", original_expression="add milk", quantity=None, unit=None,
                       original_quantity_expression=None, quantity_type="unspecified")
    milk_step = _step(instruction_english="Add milk.", words="Add milk.", ingredients_involved=["Milk"])
    result, _ = _run(
        _payload(steps=[milk_step]), transcript="We make rice porridge. Add milk.",
        segments=[{"segment_id": "SEG1", "text": "Add milk."}], ingredients=[milk],
        visual_observations=[visual],
    )
    assert [item.name for item in result.ingredients] == ["Milk"]
    assert result.visual_observations[0].description == "Unidentified ingredient: Indistinct white liquid"
    assert result.visual_observations[0].evidence.frame_ids == ["FRAME9"]


def test_empty_transcript_returns_safe_partial_result_without_model_call():
    client = FakeQwenClient(response=_payload())
    result = generate_recipe_from_evidence("  ", [], [], qwen_client=client)
    assert client.call is None
    assert result.recipe_name is None
    assert result.steps == []
    assert result.human_verified is False
    assert result.missing_information


def test_empty_ingredient_list_does_not_add_conventional_recipe_ingredients():
    result, client = _run(
        _payload(steps=[]), ingredients=[],
        transcript="Cook until it becomes thick.",
        segments=[{"segment_id": "SEG1", "text": "Cook until it becomes thick."}],
    )
    assert result.ingredients == []
    assert client.call[1]["reconciled_ingredients"] == []


def test_invalid_json_is_reported():
    with pytest.raises(RecipeGenerationError, match="invalid JSON"):
        _run("not json")


def test_invalid_recipe_fields_are_reported():
    with pytest.raises(RecipeGenerationError, match="failed validation"):
        _run(_payload(steps=[_step(step_number=0)]))


def test_missing_recipe_name_and_instructions_become_missing_information():
    result, _ = _run(_payload(recipe_name=None, steps=[]))
    assert result.recipe_name is None
    assert any("Recipe name was not established" in item for item in result.missing_information)
    assert any("Cooking instructions were not available" in item for item in result.missing_information)


def test_visual_frame_references_are_validated_against_supplied_observations():
    visual = Ingredient.model_validate({
        "name": "Carrots", "original_expression": "Chopped orange carrots",
        "quantity": None, "quantity_type": "unspecified", "source_type": "visual",
        "confidence": "high", "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    })
    result, _ = _run(_payload(), visual_observations=[visual])
    assert result.visual_observations[0].frame_id == "FRAME1"
    assert result.visual_observations[0].timestamp_seconds is None


def test_qwen_failure_is_sanitized_and_raised_as_generation_error():
    with pytest.raises(RecipeGenerationError, match="request failed") as raised:
        _run(error=RuntimeError("private response and secret"))
    assert "private response" not in str(raised.value)


def test_recipe_name_not_in_evidence_is_removed():
    result, _ = _run(_payload(recipe_name="Gajar halwa"))
    assert result.recipe_name is None
    assert any(item.affected_field == "recipe_name" for item in result.uncertainties)


def test_no_conventional_recipe_fallback_is_in_prompt():
    assert "conventional recipe" in SYSTEM_PROMPT
    assert "Never derive an ingredient quantity from an image" in SYSTEM_PROMPT
    assert "original_spoken_words copied verbatim" in SYSTEM_PROMPT
