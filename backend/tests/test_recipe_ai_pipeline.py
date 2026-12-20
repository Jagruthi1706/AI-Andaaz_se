from dataclasses import dataclass

import pytest

from app.services.recipe_ai_pipeline import (
    RecipeAIPipeline,
    RecipeAIPipelineError,
    RecipeAIPipelineInput,
)
from app.services.recipe_ai_adapter import CanonicalFullTranscriptEvidence

try:
    from AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
    from AI.recipe_intelligence.recipe_generation import RecipeGenerationError
    from AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        Ingredient,
        QuantityType,
        RecipeResult,
        CookingStep,
        SensoryCue,
        SensoryCueType,
        SourceType,
        TraditionalCookingTip,
        Uncertainty,
        VisualObservation,
    )
    from AI.recipe_intelligence.sensory_intelligence import (
        SensoryIntelligenceError,
        SensoryKnowledgeResult,
    )
except ModuleNotFoundError:
    from backend.AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
    from backend.AI.recipe_intelligence.recipe_generation import RecipeGenerationError
    from backend.AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        Ingredient,
        QuantityType,
        RecipeResult,
        CookingStep,
        SensoryCue,
        SensoryCueType,
        SourceType,
        TraditionalCookingTip,
        Uncertainty,
        VisualObservation,
    )
    from backend.AI.recipe_intelligence.sensory_intelligence import (
        SensoryIntelligenceError,
        SensoryKnowledgeResult,
    )


def _ingredient(
    name="Rice",
    *,
    source_type=SourceType.EXPLICIT,
    quantity=1,
    unit="cup",
    quantity_type=QuantityType.EXPLICIT,
    segment_ids=None,
    frame_ids=None,
    confidence=Confidence.HIGH,
):
    return Ingredient.model_validate({
        "name": name,
        "original_expression": name.lower(),
        "quantity": quantity,
        "unit": unit,
        "original_quantity_expression": None,
        "quantity_type": quantity_type.value,
        "source_type": source_type.value,
        "confidence": confidence.value,
        "evidence": {
            "segment_ids": list(segment_ids or []),
            "frame_ids": list(frame_ids or []),
        },
        "needs_confirmation": False,
    })


def _visual_observation(
    frame_id="frame:VIDEO:frame:FRAME1",
    description="Rice in a bowl",
):
    return VisualObservation(
        description=description,
        frame_id=frame_id,
        timestamp_seconds=4.25,
        confidence=Confidence.HIGH,
        evidence=EvidenceReference(segment_ids=[], frame_ids=[frame_id]),
    )


def _recipe(
    *,
    ingredient=None,
    visual_observations=None,
    sensory_cues=None,
    tips=None,
    uncertainties=None,
    steps=None,
):
    return RecipeResult.model_validate({
        "recipe_id": "recipe-1",
        "recipe_name": "Rice dish",
        "status": "needs_review",
        "human_verified": False,
        "ingredients": [
            ingredient.model_dump(mode="json")
        ] if ingredient is not None else [],
        "steps": [
            item.model_dump(mode="json")
            for item in (steps or [])
        ],
        "sensory_cues": [
            item.model_dump(mode="json")
            for item in (sensory_cues or [])
        ],
        "visual_observations": [
            item.model_dump(mode="json")
            for item in (visual_observations or [])
        ],
        "traditional_cooking_tips": [
            item.model_dump(mode="json")
            for item in (tips or [])
        ],
        "uncertainties": [
            item.model_dump(mode="json")
            for item in (uncertainties or [])
        ],
        "missing_information": [],
        "review_warnings": [],
    })


@dataclass
class RecordingFunctions:
    calls: dict

    def extract(self, transcript, segments, *, qwen_client=None):
        self.calls["extract"] = (transcript, segments, qwen_client)
        return [
            _ingredient(
                "Rice",
                segment_ids=[segments[0]["segment_id"]],
            ),
        ]

    def sensory(self, transcript, segments, visual_observations, *, qwen_client=None):
        self.calls["sensory"] = (
            transcript,
            segments,
            visual_observations,
            qwen_client,
        )
        return SensoryKnowledgeResult([], [], [])

    def generate(
        self,
        transcript,
        segments,
        ingredients,
        visual_observations,
        *,
        qwen_client=None,
    ):
        self.calls["generate"] = (
            transcript,
            segments,
            ingredients,
            visual_observations,
            qwen_client,
        )
        return _recipe(
            ingredient=ingredients[0] if ingredients else None,
            visual_observations=visual_observations,
        )


def test_complete_transcript_and_visual_pipeline():
    calls = {}
    recording = RecordingFunctions(calls)
    segment_id = "AUDIO:transcript:0"
    frame_id = "frame:VIDEO:frame:FRAME1"
    visual = _visual_observation(frame_id)
    visual_ingredient = _ingredient(
        "Rice",
        source_type=SourceType.VISUAL,
        quantity=None,
        unit=None,
        quantity_type=QuantityType.UNSPECIFIED,
        frame_ids=[frame_id],
    )
    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Add one cup rice."},),
        visual_ingredients=(visual_ingredient,),
        visual_observations=(visual,),
        segment_ids=frozenset({segment_id}),
        frame_ids=frozenset({frame_id}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=recording.extract,
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    )

    output = pipeline.run(pipeline_input, qwen_client=object())

    assert calls["extract"][0] == "Add one cup rice."
    assert calls["extract"][1][0]["segment_id"] == segment_id
    assert len(output.transcript_ingredients) == 1
    assert len(output.visual_ingredients) == 1
    assert len(output.reconciled_ingredients) == 1
    assert output.reconciled_ingredients[0].evidence.segment_ids == [segment_id]
    assert output.reconciled_ingredients[0].evidence.frame_ids == [frame_id]
    assert output.recipe.visual_observations[0].frame_id == frame_id
    assert output.segment_ids == frozenset({segment_id})
    assert output.frame_ids == frozenset({frame_id})


def test_returned_sensory_output_matches_merged_recipe_and_json():
    segment_id = "SEG1"
    cue = SensoryCue(
        type=SensoryCueType.TEXTURE,
        description="Rice becomes soft",
        original_expression="rice is soft",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.HIGH,
        evidence=EvidenceReference(segment_ids=[segment_id], frame_ids=[]),
    )
    duplicate = cue.model_copy(deep=True)
    duplicate.confidence = Confidence.MEDIUM
    duplicate.evidence.segment_ids = [segment_id]

    def sensory(*args, **kwargs):
        return SensoryKnowledgeResult(
            sensory_cues=[cue, duplicate],
            traditional_cooking_tips=[],
            uncertainties=[],
        )

    def generate(transcript, segments, ingredients, visual_observations, *, qwen_client=None):
        return _recipe(sensory_cues=[cue])

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({
            "segment_id": segment_id,
            "text": "Rice is soft",
        },),
        segment_ids=frozenset({segment_id}),
    )
    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=sensory,
        generate_recipe_fn=generate,
    ).run(pipeline_input)

    assert len(output.recipe.sensory_cues) == 1
    assert len(output.sensory_knowledge.sensory_cues) == 1
    assert output.sensory_knowledge.sensory_cues == output.recipe.sensory_cues
    assert output.sensory_knowledge.sensory_cues[0].confidence == Confidence.MEDIUM
    serialized = output.model_dump(mode="json")
    assert serialized["sensory_knowledge"]["sensory_cues"] == [
        item.model_dump(mode="json") for item in output.recipe.sensory_cues
    ]


def test_transcript_only_pipeline():
    calls = {}
    recording = RecordingFunctions(calls)
    segment_id = "AUDIO:transcript:0"
    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Add rice."},),
        segment_ids=frozenset({segment_id}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=recording.extract,
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    )

    output = pipeline.run(pipeline_input)

    assert not output.visual_ingredients
    assert not output.visual_observations if hasattr(output, "visual_observations") else True
    assert "no_visual_ingredients" in output.warnings
    assert output.reconciled_ingredients[0].evidence.frame_ids == []


def test_visual_only_pipeline_uses_partial_generation():
    frame_id = "frame:IMAGE:image"
    visual = _visual_observation(frame_id, "Sliced onions")
    visual_ingredient = _ingredient(
        "Onion",
        source_type=SourceType.VISUAL,
        quantity=None,
        unit=None,
        quantity_type=QuantityType.UNSPECIFIED,
        frame_ids=[frame_id],
    )

    def sensory(*args, **kwargs):
        return SensoryKnowledgeResult([], [], [])

    def generate(transcript, segments, ingredients, visual_observations, *, qwen_client=None):
        return _recipe(
            ingredient=ingredients[0] if ingredients else None,
            visual_observations=visual_observations,
        )

    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=sensory,
        generate_recipe_fn=generate,
    ).run(RecipeAIPipelineInput(
        visual_ingredients=(visual_ingredient,),
        visual_observations=(visual,),
        frame_ids=frozenset({frame_id}),
    ))

    assert len(output.visual_ingredients) == 1
    assert not output.transcript_ingredients
    assert "no_transcript_evidence" in output.warnings
    assert output.recipe.visual_observations[0].timestamp_seconds == 4.25


def test_empty_evidence_is_rejected():
    with pytest.raises(RecipeAIPipelineError) as exc:
        RecipeAIPipeline().run(RecipeAIPipelineInput())
    assert exc.value.code == "empty_evidence"


def test_transcript_extraction_failure_is_structured():
    def fail(*args, **kwargs):
        raise RuntimeError("model unavailable")

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Rice"},),
        segment_ids=frozenset({"SEG1"}),
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        RecipeAIPipeline(extract_ingredients_fn=fail).run(pipeline_input)
    assert exc.value.code == "transcript_ingredient_extraction_failed"


def test_visual_ingredient_absence_returns_visual_only_warning():
    segment_id = "SEG1"
    recording = RecordingFunctions({})
    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    ).run(RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Cook rice."},),
        segment_ids=frozenset({segment_id}),
    ))
    assert not output.visual_ingredients
    assert "no_visual_ingredients" in output.warnings


def test_sensory_extraction_failure_is_structured():
    calls = {}
    def fail(*args, **kwargs):
        raise SensoryIntelligenceError(
            "Sensory response was invalid.",
        )

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Rice"},),
        segment_ids=frozenset({"SEG1"}),
    )
    recording = RecordingFunctions(calls)
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=fail,
        generate_recipe_fn=recording.generate,
    )
    output = pipeline.run(pipeline_input)
    assert "generate" in calls
    assert "sensory_extraction_failed" in output.warnings
    assert output.sensory_knowledge.sensory_cues == []
    assert output.stage == "final_evidence_validation"
    assert any("confirm them from the recording" in item.description for item in output.recipe.uncertainties)


def test_ordinary_sensory_error_diagnostics_are_allowlisted_without_rate_limit_conversion():
    calls = {}
    recording = RecordingFunctions(calls)
    ordinary_error = ValueError("raw provider response and secret must not persist")
    ordinary_error.code = "qwen_rate_limited"
    ordinary_error.provider_metadata = {
        "retry-after": "14",
        "x-ratelimit-remaining-tokens": "1048",
        "authorization": "Bearer secret-value",
        "raw_body": "private response content",
        "x-ratelimit-reset-tokens": "../../secret",
        "provider_type": "tokens with injected text",
    }

    output = RecipeAIPipeline(
        extract_ingredients_fn=recording.extract,
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(ordinary_error),
        generate_recipe_fn=recording.generate,
    ).run(RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Add rice."},),
        segment_ids=frozenset({"SEG1"}),
    ))

    assert "generate" in calls
    assert "sensory_extraction_failed" in output.warnings
    assert "qwen_rate_limited" not in output.warnings
    assert "groq_retry-after:14" in output.warnings
    assert "groq_x-ratelimit-remaining-tokens:1048" in output.warnings
    assert not any("secret" in warning or "raw_body" in warning for warning in output.warnings)


def test_sensory_rate_limit_stops_pipeline_without_immediate_generation_retry():
    segment_id = "SEG1"
    ingredient = _ingredient("Rice", segment_ids=[segment_id])
    generate_calls = []

    def generate(*args, **kwargs):
        generate_calls.append(1)
        raise AssertionError("generation must not issue another request after a 429")

    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *_args, **_kwargs: [ingredient],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            SensoryIntelligenceError(
                "Qwen sensory request was rate limited.", code="qwen_rate_limited",
                provider_metadata={"retry-after": "12"},
            )
        ),
        generate_recipe_fn=generate,
    )
    with pytest.raises(RecipeAIPipelineError) as raised:
        pipeline.run(RecipeAIPipelineInput(
            transcript_segments=({"segment_id": segment_id, "text": "Add rice."},),
            segment_ids=frozenset({segment_id}),
        ))
    assert generate_calls == []
    assert raised.value.code == "qwen_rate_limited"
    assert raised.value.stage == "sensory_extraction_failed"
    assert raised.value.provider_metadata == {"retry-after": "12"}


def test_recipe_generation_rate_limit_is_structured_and_not_retried():
    from AI.recipe_intelligence.qwen_client import QwenRateLimitError

    calls = []

    class LimitedClient:
        def generate_text(self, *args, **kwargs):
            calls.append(1)
            raise QwenRateLimitError(
                "Groq rate limit exceeded.",
                provider_metadata={"retry-after": "45", "x-ratelimit-reset-tokens": "1m"},
            )

    with pytest.raises(RecipeAIPipelineError) as raised:
        RecipeAIPipeline(
            extract_ingredients_fn=lambda *_args, **_kwargs: [],
            reconcile_ingredients_fn=reconcile_ingredients,
            extract_sensory_fn=lambda *_args, **_kwargs: SensoryKnowledgeResult([], [], []),
        ).run(RecipeAIPipelineInput(
            transcript_segments=({"segment_id": "SEG1", "text": "Cook slowly."},),
            segment_ids=frozenset({"SEG1"}),
        ), qwen_client=LimitedClient())
    assert calls == [1]
    assert raised.value.code == "qwen_rate_limited"
    assert raised.value.stage == "recipe_generation_failed"
    assert raised.value.provider_metadata == {
        "retry-after": "45", "x-ratelimit-reset-tokens": "1m"
    }


def test_recipe_generation_failure_is_structured():
    def fail(*args, **kwargs):
        raise RecipeGenerationError("invalid generated recipe")

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Rice"},),
        segment_ids=frozenset({"SEG1"}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *args, **kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=fail,
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        pipeline.run(pipeline_input)
    assert exc.value.code == "recipe_generation_failed"
    assert exc.value.stage == "recipe_generation_failed"


def test_final_evidence_validation_failure_reports_reached_stage():
    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Rice"},),
        segment_ids=frozenset({"SEG1"}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *_args, **_kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *_args, **_kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=lambda *_args, **_kwargs: _recipe(),
        validate_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("private input")),
    )
    with pytest.raises(RecipeAIPipelineError) as raised:
        pipeline.run(pipeline_input)
    assert raised.value.code == "final_evidence_validation_failed"
    assert raised.value.stage == "final_evidence_validation_failed"


def test_invalid_segment_id_set_is_rejected():
    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": "SEG1", "text": "Rice"},),
        segment_ids=frozenset({"FORGED"}),
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        RecipeAIPipeline().run(pipeline_input)
    assert exc.value.code == "invalid_segment_id_set"


def test_invalid_frame_id_set_is_rejected():
    frame_id = "frame:VIDEO:frame:F1"
    visual = _visual_observation(frame_id)
    pipeline_input = RecipeAIPipelineInput(
        visual_observations=(visual,),
        frame_ids=frozenset({"FORGED"}),
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        RecipeAIPipeline().run(pipeline_input)
    assert exc.value.code == "invalid_frame_id_set"


def test_unsupported_transcript_spoken_claim_is_rejected():
    segment_id = "SEG1"
    step = CookingStep(
        step_number=1,
        instruction_english="Fry onions until golden.",
        original_spoken_words="Fry onions until golden.",
        ingredients_involved=["Onion"],
        sensory_cues=[],
        evidence=EvidenceReference(segment_ids=[segment_id], frame_ids=[]),
        confidence=Confidence.HIGH,
        source_type=SourceType.EXPLICIT,
    )

    def generate(transcript, segments, ingredients, visual_observations, *, qwen_client=None):
        return _recipe(steps=[step])

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Rice is cooking."},),
        segment_ids=frozenset({segment_id}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *args, **kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=generate,
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        pipeline.run(pipeline_input)
    assert exc.value.code == "unsupported_spoken_claim"


def test_invalid_evidence_id_remains_rejected_after_sensory_merge():
    segment_id = "SEG1"
    forged_cue = SensoryCue(
        type=SensoryCueType.AROMA,
        description="Roasted aroma",
        original_expression="Rice smells roasted",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.HIGH,
        evidence=EvidenceReference(segment_ids=["FORGED"], frame_ids=[]),
    )

    def sensory(*args, **kwargs):
        return SensoryKnowledgeResult(
            sensory_cues=[forged_cue],
            traditional_cooking_tips=[],
            uncertainties=[],
        )

    def generate(transcript, segments, ingredients, visual_observations, *, qwen_client=None):
        return _recipe(sensory_cues=[forged_cue])

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Rice smells roasted"},),
        segment_ids=frozenset({segment_id}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=sensory,
        generate_recipe_fn=generate,
    )
    with pytest.raises(RecipeAIPipelineError) as exc:
        pipeline.run(pipeline_input)
    assert exc.value.code == "invalid_segment_id"


def test_sensory_merge_deduplicates_by_type_description_and_source():
    cue = SensoryCue(
        type=SensoryCueType.AROMA,
        description="Roasted aroma",
        original_expression="mana vasantha",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.HIGH,
        evidence=EvidenceReference(segment_ids=["SEG1"], frame_ids=[]),
    )
    duplicate_cue = cue.model_copy(deep=True)
    duplicate_cue.original_expression = "amma cheppina mana vasantha"
    duplicate_cue.confidence = Confidence.MEDIUM
    duplicate_cue.evidence.segment_ids = ["SEG2"]
    tip = TraditionalCookingTip(
        description="Stir in one direction",
        original_expression="stir in one direction",
        source_type=SourceType.EXPLICIT,
        confidence=Confidence.HIGH,
        evidence=EvidenceReference(segment_ids=["SEG1"], frame_ids=[]),
    )
    duplicate_tip = tip.model_copy(deep=True)
    duplicate_tip.original_expression = "amma said stir in one direction"
    duplicate_tip.confidence = Confidence.MEDIUM
    duplicate_tip.evidence.segment_ids = ["SEG2"]
    sensory = SensoryKnowledgeResult(
        sensory_cues=[cue, duplicate_cue],
        traditional_cooking_tips=[tip, duplicate_tip],
        uncertainties=[
            Uncertainty(description="Meaning unclear", affected_field="sensory_cues"),
            Uncertainty(description="  Meaning   UNCLEAR ", affected_field="sensory_cues"),
            Uncertainty(description="Meaning unclear", affected_field="recipe_name"),
        ],
    )
    recipe = _recipe(sensory_cues=[cue], tips=[tip])

    from app.services.recipe_ai_pipeline import _merge_sensory_result
    merged = _merge_sensory_result(recipe, sensory)

    assert len(merged.sensory_cues) == 2
    assert len(merged.traditional_cooking_tips) == 2
    assert len(merged.uncertainties) == 2
    assert merged.sensory_cues[0].evidence.segment_ids == ["SEG1"]
    assert merged.sensory_cues[1].evidence.segment_ids == ["SEG2"]
    assert merged.sensory_cues[1].confidence == Confidence.MEDIUM
    assert merged.sensory_cues[0].original_expression == "mana vasantha"
    assert merged.sensory_cues[1].original_expression == "amma cheppina mana vasantha"
    assert merged.traditional_cooking_tips[0].evidence.segment_ids == ["SEG1"]
    assert merged.traditional_cooking_tips[1].evidence.segment_ids == ["SEG2"]
    assert merged.traditional_cooking_tips[1].confidence == Confidence.MEDIUM
    assert merged.traditional_cooking_tips[0].original_expression == "stir in one direction"
    assert merged.traditional_cooking_tips[1].original_expression == "amma said stir in one direction"


def test_full_transcript_is_separate_and_has_no_timestamped_segment_mapping():
    full = CanonicalFullTranscriptEvidence(
        evidence_id="AUDIO:transcript:full",
        text="Cook rice slowly",
        language="en",
        confidence=Confidence.MEDIUM,
        uncertain=False,
        original_metadata={"evidence_type": "transcript_text"},
    )
    pipeline_input = RecipeAIPipelineInput(
        full_transcripts=(full,),
        segment_ids=frozenset({"AUDIO:transcript:full"}),
    )

    calls = {}
    recording = RecordingFunctions(calls)
    output = RecipeAIPipeline(
        extract_ingredients_fn=recording.extract,
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    ).run(pipeline_input)

    segment = calls["extract"][1][0]
    assert segment["segment_id"] == "AUDIO:transcript:full"
    assert "start_seconds" not in segment
    assert "end_seconds" not in segment
    assert calls["extract"][0] == "Cook rice slowly"
    assert output.segment_ids == frozenset({"AUDIO:transcript:full"})


def test_final_validation_rejects_unknown_cited_segment_id():
    segment_id = "SEG1"
    bad_ingredient = _ingredient("Rice", segment_ids=["FORGED"])

    def reconcile(*args):
        return [bad_ingredient]

    pipeline_input = RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Rice"},),
        segment_ids=frozenset({segment_id}),
    )
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [bad_ingredient],
        reconcile_ingredients_fn=reconcile,
        extract_sensory_fn=lambda *args, **kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=lambda *args, **kwargs: _recipe(),
    )
    output = pipeline.run(pipeline_input)
    assert not output.reconciled_ingredients
    assert "unsupported_ingredients_require_review" in output.warnings


def test_final_result_validation_and_json_serialization():
    segment_id = "SEG1"
    recording = RecordingFunctions({})
    pipeline = RecipeAIPipeline(
        extract_ingredients_fn=recording.extract,
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    )
    output = pipeline.run(RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "Add rice."},),
        segment_ids=frozenset({segment_id}),
    ))

    serialized = output.model_dump(mode="json")
    assert serialized["recipe"]["recipe_id"] == "recipe-1"
    assert serialized["segment_ids"] == ["SEG1"]
    assert serialized["frame_ids"] == []


@pytest.mark.parametrize(
    ("source", "segment_ids", "frame_ids", "supported"),
    [
        (SourceType.EXPLICIT, ["SEG1"], [], True),
        (SourceType.VISUAL, [], ["frame:F1"], True),
        (SourceType.EXPLICIT, ["UNKNOWN"], [], False),
        (SourceType.EXPLICIT, ["UNKNOWN", "SEG1"], [], True),
    ],
)
def test_ingredient_provenance_is_filtered_by_valid_modality(
    source, segment_ids, frame_ids, supported
):
    from app.services.recipe_ai_pipeline import _filter_supported_ingredients

    item = Ingredient(
        name="Rice", original_expression="rice",
        source_type=source, confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(segment_ids=segment_ids, frame_ids=frame_ids),
    )
    kept, removed = _filter_supported_ingredients(
        [item], frozenset({"SEG1"}), frozenset({"frame:F1"})
    )
    assert bool(kept) is supported
    assert bool(removed) is not supported
    if supported:
        expected = "SEG1" if source == SourceType.EXPLICIT else "frame:F1"
        assert expected in (kept[0].evidence.segment_ids + kept[0].evidence.frame_ids)


def test_unsupported_extracted_ingredient_is_omitted_and_flagged_for_review():
    segment_id = "SEG1"
    unsupported = Ingredient(
        name="Unverified spice", original_expression="unknown masala",
        source_type=SourceType.EXPLICIT, confidence=Confidence.LOW,
        evidence=EvidenceReference(segment_ids=["UNKNOWN"]),
    )

    def generate(_text, _segments, ingredients, _observations, *, qwen_client=None):
        return _recipe().model_copy(update={"ingredients": list(ingredients)})

    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [unsupported],
        reconcile_ingredients_fn=lambda transcript, visual: transcript + visual,
        extract_sensory_fn=lambda *args, **kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=generate,
    ).run(RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "unknown masala"},),
        segment_ids=frozenset({segment_id}),
    ))
    assert output.recipe.ingredients == []
    assert "unsupported_ingredients_require_review" in output.warnings
    assert any("unknown masala" in item.description for item in output.recipe.uncertainties)


def test_valid_visual_ingredient_is_retained_without_transcript_segment():
    frame_id = "frame:F1"
    visual = Ingredient(
        name="Tomato", original_expression="red tomato",
        source_type=SourceType.VISUAL, confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(frame_ids=[frame_id]),
    )
    recording = RecordingFunctions({})
    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *args, **kwargs: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=recording.sensory,
        generate_recipe_fn=recording.generate,
    ).run(RecipeAIPipelineInput(
        visual_ingredients=(visual,), frame_ids=frozenset({frame_id})
    ))
    assert output.reconciled_ingredients[0].evidence.frame_ids == [frame_id]


def test_sensory_output_tracks_transformed_validated_recipe():
    from dataclasses import replace
    import json

    segment_id = "SEG1"
    cue = SensoryCue(
        type=SensoryCueType.TEXTURE, description="Soft rice",
        original_expression="rice is soft", source_type=SourceType.EXPLICIT,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(segment_ids=[segment_id]),
    )
    final_cue = cue.model_copy(update={"description": "Tender rice"})

    def transform(recipe, **kwargs):
        return recipe.model_copy(update={
            "sensory_cues": [final_cue],
            "traditional_cooking_tips": [],
            "uncertainties": [Uncertainty(description="Review texture")],
        })

    recording = RecordingFunctions({})
    output = RecipeAIPipeline(
        extract_ingredients_fn=lambda *a, **k: [],
        reconcile_ingredients_fn=reconcile_ingredients,
        extract_sensory_fn=lambda *a, **k: SensoryKnowledgeResult([cue], [], []),
        generate_recipe_fn=recording.generate,
        validate_fn=transform,
    ).run(RecipeAIPipelineInput(
        transcript_segments=({"segment_id": segment_id, "text": "rice is soft"},),
        segment_ids=frozenset({segment_id}),
    ))
    assert output.sensory_knowledge.sensory_cues == output.recipe.sensory_cues
    assert output.sensory_knowledge.uncertainties == output.recipe.uncertainties
    restored = json.loads(json.dumps(output.model_dump(mode="json")))
    assert restored["recipe"]["sensory_cues"][0]["description"] == "Tender rice"
