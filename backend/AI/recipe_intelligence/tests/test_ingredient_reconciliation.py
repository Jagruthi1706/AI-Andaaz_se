import pytest
from pydantic import ValidationError

from backend.AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
from backend.AI.recipe_intelligence.schemas import Ingredient


def _ingredient(name, source="explicit", **overrides):
    data = {
        "name": name,
        "original_expression": name if source != "visual" else None,
        "quantity": None,
        "unit": None,
        "original_quantity_expression": None,
        "quantity_type": "unspecified",
        "source_type": source,
        "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": []},
        "needs_confirmation": False,
    }
    data.update(overrides)
    return Ingredient.model_validate(data)


def _spoken(name="Rice", **overrides):
    data = {"evidence": {"segment_ids": ["SEG1"], "frame_ids": []}}
    data.update(overrides)
    return _ingredient(name, **data)


def _visual(name="Rice", description="Visible rice grains", **overrides):
    data = {
        "original_expression": description,
        "quantity_type": "unspecified",
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    }
    data.update(overrides)
    return _ingredient(name, source="visual", **data)


def test_matching_transcript_and_visual_ingredients_reconcile_once():
    result = reconcile_ingredients(
        [_spoken(original_expression="one cup of rice", quantity=1, unit="cup",
                 original_quantity_expression="one cup", quantity_type="explicit")],
        [_visual()],
    )
    assert len(result) == 1
    rice = result[0]
    assert rice.name == "Rice"
    assert rice.quantity == 1 and rice.unit == "cup"
    assert rice.original_expression == "one cup of rice"
    assert rice.visual_descriptions == ["Visible rice grains"]
    assert rice.source_types == ["explicit", "visual"]
    assert rice.evidence.segment_ids == ["SEG1"]
    assert rice.evidence.frame_ids == ["FRAME1"]


def test_transcript_only_ingredient_keeps_spoken_provenance():
    result = reconcile_ingredients([_spoken("Salt")], [])
    assert len(result) == 1
    assert result[0].source_type.value == "explicit"
    assert result[0].source_types == ["explicit"]
    assert result[0].evidence.segment_ids == ["SEG1"]
    assert result[0].evidence.frame_ids == []


def test_visual_only_ingredient_has_no_fabricated_spoken_expression():
    result = reconcile_ingredients([], [_visual("Carrots", "Chopped orange carrots")])
    assert len(result) == 1
    assert result[0].name == "Carrots"
    assert result[0].original_expression is None
    assert result[0].visual_descriptions == ["Chopped orange carrots"]
    assert result[0].quantity is None
    assert result[0].evidence.frame_ids == ["FRAME1"]


def test_ambiguous_visual_observation_does_not_confirm_spoken_milk():
    milk = _spoken("Milk", evidence={"segment_ids": ["SEG_MILK"], "frame_ids": []})
    unclear = _visual(
        "Unidentified ingredient", "An indistinct white liquid",
        confidence="low", needs_confirmation=True,
        evidence={"segment_ids": [], "frame_ids": ["FRAME_WHITE"]},
    )
    result = reconcile_ingredients([milk], [unclear])
    assert len(result) == 2
    spoken_result = next(item for item in result if item.name == "Milk")
    visual_result = next(item for item in result if item.name == "Unidentified ingredient")
    assert spoken_result.source_types == ["explicit"]
    assert spoken_result.evidence.frame_ids == []
    assert visual_result.evidence.segment_ids == []
    assert visual_result.evidence.frame_ids == ["FRAME_WHITE"]
    assert visual_result.needs_confirmation is True


def test_repeated_mentions_and_frames_deduplicate_and_keep_all_evidence():
    spoken = [
        _spoken("Carrots", original_expression="carrots ni grate cheyyi",
                evidence={"segment_ids": ["SEG1"], "frame_ids": []}),
        _spoken(" carrots ", original_expression="carrots add cheyyi",
                evidence={"segment_ids": ["SEG2"], "frame_ids": []}),
    ]
    visual = [
        _visual("Carrots", "Chopped carrots", evidence={"segment_ids": [], "frame_ids": ["FRAME1"]}),
        _visual("carrots", "Grated carrots", evidence={"segment_ids": [], "frame_ids": ["FRAME2"]}),
    ]
    result = reconcile_ingredients(spoken, visual)
    assert len(result) == 1
    assert result[0].evidence.segment_ids == ["SEG1", "SEG2"]
    assert result[0].evidence.frame_ids == ["FRAME1", "FRAME2"]
    assert "carrots ni grate cheyyi" in result[0].original_expression
    assert "carrots add cheyyi" in result[0].original_expression
    assert result[0].visual_descriptions == ["Chopped carrots", "Grated carrots"]


def test_distinct_quantity_claims_remain_separate():
    first = _spoken("Milk", quantity=1, unit="cup", quantity_type="explicit",
                    original_quantity_expression="one cup",
                    evidence={"segment_ids": ["SEG1"], "frame_ids": []})
    second = _spoken("Milk", quantity=2, unit="cups", quantity_type="explicit",
                     original_quantity_expression="two cups",
                     evidence={"segment_ids": ["SEG2"], "frame_ids": []})
    result = reconcile_ingredients([first, second], [_visual("Milk", "White liquid identified as milk")])
    assert len(result) == 2
    assert [item.quantity for item in result] == [1, 2]
    assert [item.evidence.segment_ids for item in result] == [["SEG1"], ["SEG2"]]
    assert all(item.evidence.frame_ids == ["FRAME1"] for item in result)


def test_approximate_and_exact_quantity_information_is_never_changed():
    approximate = _spoken(
        "Ghee", original_expression="koncham ghee", original_quantity_expression="koncham",
        quantity_type="approximate", needs_confirmation=True,
    )
    result = reconcile_ingredients([approximate], [_visual("Ghee", "Golden liquid in a pan")])
    assert result[0].quantity is None
    assert result[0].quantity_type.value == "approximate"
    assert result[0].original_quantity_expression == "koncham"


def test_no_evidence_ids_are_invented_or_duplicated():
    spoken = _spoken("Rice", evidence={"segment_ids": ["SEG1", "SEG1"], "frame_ids": []})
    visual = _visual("Rice", evidence={"segment_ids": [], "frame_ids": ["FRAME1", "FRAME1"]})
    result = reconcile_ingredients([spoken], [visual])[0]
    assert result.evidence.segment_ids == ["SEG1"]
    assert result.evidence.frame_ids == ["FRAME1"]


def test_conflicting_identity_evidence_is_not_merged():
    result = reconcile_ingredients([_spoken("Chili")], [_visual("Tomato", "Red round produce")])
    assert [item.name for item in result] == ["Chili", "Tomato"]


def test_similarly_related_names_do_not_merge():
    result = reconcile_ingredients([_spoken("Coconut milk")], [_visual("Milk", "White liquid")])
    assert len(result) == 2


@pytest.mark.parametrize("transcript,visual", [([], []), ([ ], []), ([], [ ])])
def test_empty_inputs_return_empty(transcript, visual):
    assert reconcile_ingredients(transcript, visual) == []


def test_invalid_ingredient_record_is_rejected():
    with pytest.raises(ValueError, match="Invalid transcript ingredient"):
        reconcile_ingredients([{"name": "Rice", "source_type": "not-a-source"}], [])


def test_visual_records_with_quantities_are_rejected():
    invalid_visual = _visual("Rice", quantity=1, unit="cup", quantity_type="explicit")
    with pytest.raises(ValueError, match="cannot supply a quantity"):
        reconcile_ingredients([], [invalid_visual])


def test_visual_records_must_have_visual_source_type():
    with pytest.raises(ValueError, match="source_type='visual'"):
        reconcile_ingredients([], [_spoken("Rice")])
