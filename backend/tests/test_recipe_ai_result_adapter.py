import json

import pytest

from AI.recipe_intelligence.schemas import (
    Confidence,
    CookingStep,
    EvidenceReference,
    Ingredient,
    RecipeResult,
    RecipeStatus,
    SensoryCue,
    SensoryCueType,
    SourceType,
    TraditionalCookingTip,
    Uncertainty,
)
from AI.recipe_intelligence.sensory_intelligence import SensoryKnowledgeResult
from app.schemas.recipe import GeneratedRecipe
from app.services.recipe_ai_pipeline import RecipeAIPipelineOutput
from app.services.recipe_ai_result_adapter import (
    RecipeAIResultAdapterError,
    adapt_recipe_ai_result,
)


def _output(*, ingredients=None, steps=None, status=RecipeStatus.READY):
    recipe = RecipeResult(
        recipe_id="ai-generated-id",
        recipe_name="పప్పు & rice",
        original_languages=["te", "en"],
        status=status,
        ingredients=ingredients or [],
        steps=steps or [],
        uncertainties=[Uncertainty(description="Check the amount", affected_field="ingredients")],
        missing_information=["Cooking duration was not stated."],
        review_warnings=["Human review required."],
    )
    cue = SensoryCue(
        type=SensoryCueType.AROMA,
        description="Aroma unclear",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.LOW,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"]),
    )
    tip = TraditionalCookingTip(
        description="Check manually",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.LOW,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"]),
    )
    return RecipeAIPipelineOutput(
        recipe=recipe,
        transcript_ingredients=tuple(ingredients or []),
        visual_ingredients=(),
        reconciled_ingredients=tuple(ingredients or []),
        sensory_knowledge=SensoryKnowledgeResult([cue], [tip], list(recipe.uncertainties)),
        segment_ids=frozenset({"audio:transcript:0", "audio:transcript:full"}),
        frame_ids=frozenset({"frame:video:frame:F1"}),
        warnings=("no_visual_ingredients",),
    )


@pytest.fixture
def evidence():
    return [
        {"evidence_id": "audio:transcript:0", "evidence_type": "transcript_segment", "sample_id": "audio", "text": "కొంచెం salt add cheyyi"},
        {"evidence_id": "audio:transcript:full", "evidence_type": "transcript_text", "sample_id": "audio", "text": "పప్పు"},
        {"evidence_id": "video:frame:F1", "evidence_type": "visual_observation", "sample_id": "video", "description": "Rice in a bowl", "temporary_path": "C:/tmp/frame.jpg"},
    ]


def test_maps_ingredients_steps_unicode_evidence_and_app_schema(evidence):
    ingredient = Ingredient(
        name="Salt", quantity=0.5, unit="tsp", original_expression="కొంచెం salt",
        quantity_type="explicit", source_type=SourceType.EXPLICIT,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"], frame_ids=["frame:video:frame:F1"]),
    )
    step = CookingStep(
        step_number=1, instruction_english="Add salt.",
        original_spoken_words="కొంచెం salt add cheyyi",
        ingredients_involved=["Salt"], sensory_cues=[], duration_seconds=None,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"]),
        confidence=Confidence.HIGH, source_type=SourceType.EXPLICIT,
    )
    result = adapt_recipe_ai_result(
        _output(ingredients=[ingredient], steps=[step]), recipe_id="worker-authoritative-id",
        evidence=evidence, source_media=["audio", "video"], languages_detected=["te", "en"],
    )
    assert isinstance(result, GeneratedRecipe)
    assert result.recipe_id == "worker-authoritative-id"
    assert result.ingredients[0].quantity == "0.5"
    assert result.ingredients[0].original_expression == "కొంచెం salt"
    assert result.ingredients[0].evidence_ids == ["audio:transcript:0", "video:frame:F1"]
    assert result.steps[0].instruction == "Add salt."
    assert result.steps[0].original_language_text == "కొంచెం salt add cheyyi"
    assert result.steps[0].evidence_ids == ["audio:transcript:0"]
    assert result.languages_detected == ["te", "en"]
    assert result.source_media == ["audio", "video"]


def test_missing_quantity_stays_null_and_review_is_conservative(evidence):
    ingredient = Ingredient(
        name="చింతపండు", original_expression="చింతపండు",
        quantity_type="unspecified", source_type=SourceType.EXPLICIT,
        confidence=Confidence.LOW,
        evidence=EvidenceReference(segment_ids=["audio:transcript:full"]),
    )
    result = adapt_recipe_ai_result(
        _output(ingredients=[ingredient], status=RecipeStatus.READY),
        recipe_id="R1", evidence=evidence,
    )
    assert result.ingredients[0].quantity is None
    assert result.review_status == "needs_review"
    assert result.uncertainties == ["Check the amount"]
    assert result.warnings == ["Human review required.", "no_visual_ingredients"]


def test_maps_visual_ingredient_only_frame_to_application_evidence_id():
    frame_id = "frame:video:frame:F1"
    ingredient = Ingredient(
        name="carrot",
        original_expression="Orange carrot pieces",
        quantity=None,
        quantity_type="unspecified",
        source_type=SourceType.VISUAL,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(frame_ids=[frame_id]),
    )
    output = _output(ingredients=[ingredient])
    ingredient_evidence = [{
        "evidence_id": "video:frame:F1",
        "evidence_type": "visual_ingredient_recognition",
        "sample_id": "video",
        "kind": "ingredient",
        "label": "carrot",
        "description": "Orange carrot pieces",
        "confidence": "medium",
    }]

    result = adapt_recipe_ai_result(
        output, recipe_id="R-visual-only", evidence=ingredient_evidence
    )

    assert result.ingredients[0].evidence_ids == ["video:frame:F1"]
    assert result.ingredients[0].quantity is None


@pytest.mark.parametrize("bad_id", ["forged", "frame:missing"])
def test_unknown_evidence_is_rejected(evidence, bad_id):
    is_frame = bad_id.startswith("frame:")
    item = Ingredient(
        name="Rice", source_type=SourceType.VISUAL if is_frame else SourceType.EXPLICIT,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(frame_ids=[bad_id] if is_frame else [], segment_ids=[] if is_frame else [bad_id]),
    )
    with pytest.raises(RecipeAIResultAdapterError):
        adapt_recipe_ai_result(_output(ingredients=[item]), recipe_id="R1", evidence=evidence)


def test_json_serialization_preserves_unicode_and_contract_fields(evidence):
    data = adapt_recipe_ai_result(
        _output(), recipe_id="R1", evidence=evidence, languages_detected=["te", "en"],
    ).model_dump(mode="json")
    restored = json.loads(json.dumps(data, ensure_ascii=False))
    assert restored["recipe_name"] == "పప్పు & rice"
    assert restored["review_status"] == "needs_review"
    assert restored["ingredients"] == []
    assert restored["steps"] == []


def test_original_quantity_expression_uses_existing_expression_field_only_when_free(evidence):
    ingredient = Ingredient(
        name="Salt", original_quantity_expression="కొంచెం",
        source_type=SourceType.EXPLICIT, confidence=Confidence.LOW,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"]),
    )
    result = adapt_recipe_ai_result(
        _output(ingredients=[ingredient]), recipe_id="R1", evidence=evidence
    )
    assert result.ingredients[0].original_expression == "కొంచెం"

    ingredient.original_expression = "konchem uppu"
    result = adapt_recipe_ai_result(
        _output(ingredients=[ingredient]), recipe_id="R1", evidence=evidence
    )
    assert result.ingredients[0].original_expression == "konchem uppu"
    assert "original_quantity_expression_not_representable_in_app_schema" in result.warnings


def test_adapter_rejects_ingredient_without_valid_provenance(evidence):
    ingredient = Ingredient(
        name="Unsupported", source_type=SourceType.EXPLICIT,
        confidence=Confidence.LOW,
    )
    with pytest.raises(RecipeAIResultAdapterError, match="no evidence references"):
        adapt_recipe_ai_result(
            _output(ingredients=[ingredient]), recipe_id="R1", evidence=evidence
        )


def test_adapter_rejects_recipe_ingredient_not_supported_by_reconciliation(evidence):
    ingredient = Ingredient(
        name="Unreconciled spice", source_type=SourceType.EXPLICIT,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(segment_ids=["audio:transcript:0"]),
    )
    output = _output(ingredients=[ingredient])
    output = RecipeAIPipelineOutput(
        recipe=output.recipe,
        transcript_ingredients=output.transcript_ingredients,
        visual_ingredients=output.visual_ingredients,
        reconciled_ingredients=(),
        sensory_knowledge=output.sensory_knowledge,
        segment_ids=output.segment_ids,
        frame_ids=output.frame_ids,
        warnings=output.warnings,
    )
    with pytest.raises(RecipeAIResultAdapterError, match="not supported by reconciliation"):
        adapt_recipe_ai_result(output, recipe_id="R1", evidence=evidence)
