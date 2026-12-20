import json

import pytest

from backend.AI.recipe_intelligence.ingredient_recognition import (
    IngredientExtractionError,
    SYSTEM_PROMPT,
    extract_ingredients,
)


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


def _ingredient(name, **overrides):
    data = {
        "name": name,
        "original_expression": name,
        "quantity": None,
        "unit": None,
        "original_quantity_expression": None,
        "quantity_type": "unspecified",
        "source_type": "explicit",
        "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": []},
        "needs_confirmation": False,
    }
    data.update(overrides)
    return data


def _response(*ingredients):
    return json.dumps({"ingredients": list(ingredients)}, ensure_ascii=False)


def test_explicit_numerical_quantity_is_extracted():
    client = FakeQwenClient(_response(_ingredient(
        "Milk", original_expression="one cup milk", quantity=1, unit="cup",
        original_quantity_expression="one cup", quantity_type="explicit",
    )))
    result = extract_ingredients("one cup milk add cheyyali", qwen_client=client)
    assert (result[0].quantity, result[0].unit, result[0].quantity_type.value) == (1, "cup", "explicit")


def test_approximate_quantity_keeps_expression_and_no_number():
    client = FakeQwenClient(_response(_ingredient(
        "Ghee", original_expression="koncham ghee", original_quantity_expression="koncham",
        quantity_type="approximate", needs_confirmation=True,
    )))
    result = extract_ingredients("koncham ghee", qwen_client=client)
    assert result[0].quantity is None
    assert result[0].original_quantity_expression == "koncham"


def test_unspecified_quantity_remains_null():
    client = FakeQwenClient(_response(_ingredient("Milk", original_expression="milk")))
    result = extract_ingredients("milk add cheyyali", qwen_client=client)
    assert result[0].quantity is None
    assert result[0].quantity_type.value == "unspecified"


def test_telugu_english_mixed_expression_is_preserved():
    phrase = "carrots ni grate chesi"
    client = FakeQwenClient(_response(_ingredient(
        "Carrots", original_expression=phrase, confidence="medium",
    )))
    result = extract_ingredients(phrase, qwen_client=client)
    assert result[0].original_expression == phrase
    assert "Telugu-English" in client.call[0]


def test_repeated_mentions_merge_only_when_quantity_claims_match():
    first = _ingredient("Sugar", original_expression="sugar", evidence={"segment_ids": ["S1"], "frame_ids": []})
    repeat = _ingredient("sugar", original_expression="koncham sugar", original_quantity_expression="koncham",
                         quantity_type="approximate", evidence={"segment_ids": ["S2"], "frame_ids": []})
    same_claim = _ingredient("Sugar", original_expression="sugar again", evidence={"segment_ids": ["S3"], "frame_ids": []})
    client = FakeQwenClient(_response(first, repeat, same_claim))
    result = extract_ingredients(
        "sugar, koncham sugar, sugar again",
        segments=[
            {"segment_id": "S1", "text": "sugar"},
            {"segment_id": "S2", "text": "koncham sugar"},
            {"segment_id": "S3", "text": "sugar again"},
        ],
        qwen_client=client,
    )
    assert len(result) == 2
    assert result[0].evidence.segment_ids == ["S1", "S3"]
    assert result[1].quantity_type.value == "approximate"


def test_evidence_ids_are_mapped_and_unknown_ids_removed():
    client = FakeQwenClient(_response(_ingredient(
        "Carrots", evidence={"segment_ids": ["SEG001", "MADE_UP"], "frame_ids": ["FRAME"]},
    )))
    result = extract_ingredients(
        "carrots ni grate cheyyali",
        segments=[{"segment_id": "SEG001", "text": "carrots ni grate cheyyali"}],
        qwen_client=client,
    )
    assert result[0].evidence.segment_ids == ["SEG001"]
    assert result[0].evidence.frame_ids == []
    assert client.call[1]["segments"][0]["segment_id"] == "SEG001"


def test_unknown_ingredient_name_can_be_flagged_for_review():
    client = FakeQwenClient(_response(_ingredient(
        "unidentified leafy ingredient", confidence="low", needs_confirmation=True,
    )))
    result = extract_ingredients("some unclear word", qwen_client=client)
    assert result[0].confidence.value == "low"
    assert result[0].needs_confirmation is True


def test_empty_transcript_returns_empty_without_calling_model():
    client = FakeQwenClient(_response())
    assert extract_ingredients("  ", qwen_client=client) == []
    assert client.call is None


def test_invalid_json_raises_clear_error():
    with pytest.raises(IngredientExtractionError, match="invalid JSON"):
        extract_ingredients("milk", qwen_client=FakeQwenClient("not json"))


def test_empty_ingredient_list_does_not_invent_fallbacks():
    client = FakeQwenClient(_response())
    assert extract_ingredients("salt is missing from transcript", qwen_client=client) == []


def test_approximate_quantity_cannot_be_silently_numbered():
    malformed = _ingredient("Ghee", quantity=1, quantity_type="approximate")
    with pytest.raises(IngredientExtractionError, match="invalid ingredient record"):
        extract_ingredients("koncham ghee", qwen_client=FakeQwenClient(_response(malformed)))


def test_api_error_propagates_without_fallback_ingredients():
    error = RuntimeError("API unavailable")
    with pytest.raises(RuntimeError, match="API unavailable"):
        extract_ingredients("carrots", qwen_client=FakeQwenClient(error=error))


def test_model_prompt_requires_evidence_and_json_only():
    assert "Extract only ingredients" in SYSTEM_PROMPT
    assert "never convert" in SYSTEM_PROMPT
    assert "valid JSON" in SYSTEM_PROMPT
