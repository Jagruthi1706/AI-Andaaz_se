import pytest
from pydantic import ValidationError

from backend.AI.recipe_intelligence.schemas import RecipeResult
from backend.AI.recipe_intelligence.validator import validate_recipe_result


def _recipe(**overrides):
    data = {"recipe_id": "recipe-1", "recipe_name": "Tomato pappu"}
    data.update(overrides)
    return data


def test_valid_recipe_and_unverified_default():
    result = RecipeResult.model_validate(_recipe())
    assert result.recipe_name == "Tomato pappu"
    assert result.human_verified is False


def test_explicit_quantity_is_numeric():
    result = RecipeResult.model_validate(_recipe(ingredients=[{
        "name": "lentils", "quantity": 1, "unit": "cup", "quantity_type": "explicit",
        "source_type": "explicit", "confidence": "high",
    }]))
    assert result.ingredients[0].quantity == 1


def test_approximate_quantity_preserves_words_without_invented_number():
    result = RecipeResult.model_validate(_recipe(ingredients=[{
        "name": "ghee", "original_expression": "koncham ghee",
        "original_quantity_expression": "koncham", "quantity_type": "approximate",
        "source_type": "explicit", "confidence": "high", "needs_confirmation": True,
    }]))
    assert result.ingredients[0].quantity is None
    assert result.ingredients[0].original_quantity_expression == "koncham"


def test_unspecified_quantity_stays_null():
    result = RecipeResult.model_validate(_recipe(ingredients=[{
        "name": "curry leaves", "quantity_type": "unspecified",
        "source_type": "explicit", "confidence": "medium",
    }]))
    assert result.ingredients[0].quantity is None
    assert result.ingredients[0].unit is None


def test_step_with_sensory_cue():
    result = RecipeResult.model_validate(_recipe(steps=[{
        "step_number": 1, "instruction_english": "Cook until fragrant",
        "confidence": "medium", "source_type": "explicit",
        "sensory_cues": [{
            "type": "aroma", "description": "A roasted aroma develops",
            "source_type": "explicit", "confidence": "medium",
        }],
    }]))
    assert result.steps[0].sensory_cues[0].type == "aroma"


def test_evidence_references_validate_against_upstream_ids():
    data = _recipe(ingredients=[{
        "name": "salt", "source_type": "explicit", "confidence": "high",
        "evidence": {"segment_ids": ["SEG001"], "frame_ids": ["FRAME001"]},
    }])
    result = validate_recipe_result(data, segment_ids={"SEG001"}, frame_ids={"FRAME001"})
    assert result.ingredients[0].evidence.segment_ids == ["SEG001"]
    with pytest.raises(ValueError, match="unknown segment evidence ID"):
        validate_recipe_result(data, segment_ids=set(), frame_ids={"FRAME001"})


def test_missing_information_is_supported():
    result = RecipeResult.model_validate(_recipe(missing_information=["cooking duration"]))
    assert result.missing_information == ["cooking duration"]


def test_negative_quantity_is_rejected():
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        RecipeResult.model_validate(_recipe(ingredients=[{
            "name": "salt", "quantity": -1, "quantity_type": "explicit",
            "source_type": "explicit", "confidence": "high",
        }]))


def test_invalid_confidence_is_rejected():
    with pytest.raises(ValidationError, match="confidence"):
        RecipeResult.model_validate(_recipe(ingredients=[{
            "name": "salt", "source_type": "explicit", "confidence": "certain",
        }]))


def test_invalid_quantity_type_is_rejected():
    with pytest.raises(ValidationError, match="quantity_type"):
        RecipeResult.model_validate(_recipe(ingredients=[{
            "name": "salt", "source_type": "explicit", "confidence": "high",
            "quantity_type": "a handful",
        }]))


@pytest.mark.parametrize("quantity_type", ["approximate", "unspecified"])
def test_non_explicit_quantities_cannot_become_exact(quantity_type):
    with pytest.raises(ValidationError, match="quantity must be null"):
        RecipeResult.model_validate(_recipe(ingredients=[{
            "name": "salt", "quantity": 1, "quantity_type": quantity_type,
            "source_type": "explicit", "confidence": "high",
        }]))


def test_visual_observation_requires_frame_evidence():
    with pytest.raises(ValidationError, match="frame_id must appear"):
        RecipeResult.model_validate(_recipe(visual_observations=[{
            "description": "Browning onions", "frame_id": "FRAME001",
            "confidence": "high", "evidence": {"frame_ids": []},
        }]))


def test_steps_must_preserve_unique_sequence():
    with pytest.raises(ValidationError, match="cooking sequence"):
        RecipeResult.model_validate(_recipe(steps=[
            {"step_number": 2, "instruction_english": "Second", "confidence": "low", "source_type": "explicit"},
            {"step_number": 1, "instruction_english": "First", "confidence": "low", "source_type": "explicit"},
        ]))
