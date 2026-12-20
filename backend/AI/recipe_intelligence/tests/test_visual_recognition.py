import json
from pathlib import Path

import pytest

from backend.AI.recipe_intelligence.visual_recognition import (
    VisualRecognitionError,
    recognize_visual_ingredients,
)


class FakeQwenClient:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    def generate_with_image(self, system_prompt, user_prompt, image_path, **kwargs):
        self.calls.append((system_prompt, user_prompt, image_path, kwargs))
        if self.error:
            raise self.error
        return self.responses.pop(0)


def _frame(tmp_path: Path, frame_id="FRAME01"):
    path = tmp_path / f"{frame_id}.jpg"
    path.write_bytes(b"mocked frame input")
    return {"frame_id": frame_id, "path": path, "timestamp_seconds": 4.25}


def _obs(name, description, **extra):
    return {
        "name": name,
        "description": description,
        "confidence": "high",
        "identity_uncertain": False,
        "is_ingredient": True,
        **extra,
    }


def _response(*observations):
    return json.dumps({"observations": list(observations)})


def test_clearly_visible_ingredient_has_visual_frame_evidence(tmp_path):
    frame = _frame(tmp_path)
    client = FakeQwenClient([_response(_obs("Carrots", "Orange chopped carrot pieces"))])
    result = recognize_visual_ingredients([frame], client)
    assert len(result) == 1
    ingredient = result[0]
    assert ingredient.name == "Carrots"
    assert ingredient.original_expression == "Orange chopped carrot pieces"
    assert ingredient.source_type.value == "visual"
    assert ingredient.evidence.frame_ids == ["FRAME01"]
    assert ingredient.evidence.segment_ids == []
    assert ingredient.quantity is None
    assert ingredient.quantity_type.value == "unspecified"


def test_ambiguous_item_is_kept_uncertain_and_not_named_as_milk(tmp_path):
    frame = _frame(tmp_path)
    client = FakeQwenClient([_response(_obs(
        "Milk", "An indistinct white liquid in a bowl",
        identity_uncertain=True,
    ))])
    result = recognize_visual_ingredients([frame], client)
    assert result[0].name == "Unidentified ingredient"
    assert result[0].confidence.value == "low"
    assert result[0].needs_confirmation is True
    assert "white liquid" in result[0].original_expression


def test_multiple_visible_ingredients_are_returned(tmp_path):
    frame = _frame(tmp_path)
    client = FakeQwenClient([_response(
        _obs("Carrots", "Orange carrot pieces"),
        _obs("Peas", "Round green peas"),
    )])
    result = recognize_visual_ingredients([frame], client)
    assert [item.name for item in result] == ["Carrots", "Peas"]
    assert all(item.evidence.frame_ids == ["FRAME01"] for item in result)


def test_same_ingredient_across_frames_keeps_separate_evidence(tmp_path):
    frames = [_frame(tmp_path, "FRAME01"), _frame(tmp_path, "FRAME02")]
    client = FakeQwenClient([
        _response(_obs("Carrots", "Chopped orange carrots")),
        _response(_obs("Carrots", "Grated orange carrots")),
    ])
    result = recognize_visual_ingredients(frames, client)
    assert [item.name for item in result] == ["Carrots", "Carrots"]
    assert [item.evidence.frame_ids for item in result] == [["FRAME01"], ["FRAME02"]]


def test_non_food_objects_and_utensils_are_filtered(tmp_path):
    frame = _frame(tmp_path)
    client = FakeQwenClient([_response(
        _obs("Stainless steel pot", "A cooking vessel", is_ingredient=False),
        _obs("Wooden spoon", "A utensil", is_ingredient=False),
    )])
    assert recognize_visual_ingredients([frame], client) == []


def test_no_visible_ingredients_returns_empty_list(tmp_path):
    assert recognize_visual_ingredients(
        [_frame(tmp_path)], FakeQwenClient([_response()])
    ) == []


def test_missing_or_inaccessible_image_path_fails_without_model_call(tmp_path):
    client = FakeQwenClient([_response()])
    with pytest.raises(VisualRecognitionError, match="missing or empty"):
        recognize_visual_ingredients([{"frame_id": "FRAME01", "path": tmp_path / "absent.jpg"}], client)
    assert client.calls == []


@pytest.mark.parametrize("content", ["not JSON", '{"observations": null}'])
def test_invalid_model_json_or_shape_is_rejected(tmp_path, content):
    with pytest.raises(VisualRecognitionError, match="invalid JSON|observations list"):
        recognize_visual_ingredients([_frame(tmp_path)], FakeQwenClient([content]))


def test_missing_required_output_fields_are_rejected(tmp_path):
    with pytest.raises(VisualRecognitionError, match="missing required fields"):
        recognize_visual_ingredients(
            [_frame(tmp_path)],
            FakeQwenClient([json.dumps({"observations": [{"name": "Carrots"}]})]),
        )


def test_evidence_uses_supplied_frame_id_not_model_claim(tmp_path):
    frame = _frame(tmp_path, "EXACT_FRAME")
    malicious = _obs(
        "Carrots", "Visible carrots",
        evidence={"frame_ids": ["INVENTED_FRAME"], "segment_ids": ["SEGMENT"]},
    )
    result = recognize_visual_ingredients([frame], FakeQwenClient([_response(malicious)]))
    assert result[0].evidence.frame_ids == ["EXACT_FRAME"]
    assert result[0].evidence.segment_ids == []


def test_quantities_from_visual_appearance_are_never_used(tmp_path):
    frame = _frame(tmp_path)
    result = recognize_visual_ingredients(
        [frame], FakeQwenClient([_response(_obs(
            "Rice", "A bowl containing rice", quantity=3, unit="cups",
        ))]),
    )
    assert result[0].quantity is None
    assert result[0].quantity_type.value == "unspecified"


def test_api_failure_propagates_without_fabricating_items(tmp_path):
    with pytest.raises(RuntimeError, match="API unavailable"):
        recognize_visual_ingredients(
            [_frame(tmp_path)], FakeQwenClient(error=RuntimeError("API unavailable"))
        )


def test_empty_frame_list_does_not_call_model():
    client = FakeQwenClient()
    assert recognize_visual_ingredients([], client) == []
    assert client.calls == []


def test_inaccessible_path_string_is_sanitized(tmp_path):
    with pytest.raises(VisualRecognitionError, match="inaccessible"):
        recognize_visual_ingredients(
            [{"frame_id": "FRAME", "path": "\0invalid"}], FakeQwenClient()
        )
