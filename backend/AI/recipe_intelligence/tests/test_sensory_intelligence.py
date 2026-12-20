import json

import pytest
from pydantic import ValidationError

from backend.AI.recipe_intelligence.sensory_intelligence import (
    SYSTEM_PROMPT,
    SensoryIntelligenceError,
    extract_sensory_knowledge,
)
from backend.AI.recipe_intelligence.schemas import VisualObservation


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


def _payload(cues=None, tips=None, uncertainties=None):
    return json.dumps({
        "sensory_cues": cues or [],
        "traditional_cooking_tips": tips or [],
        "uncertainties": uncertainties or [],
    }, ensure_ascii=False)


def _text_cue(kind, phrase, **overrides):
    value = {
        "type": kind,
        "description": phrase,
        "original_expression": phrase,
        "source_type": "explicit",
        "confidence": "high",
        "evidence": {"segment_ids": ["SEG1"], "frame_ids": []},
        "needs_confirmation": False,
    }
    value.update(overrides)
    return value


def _tip(phrase, **overrides):
    value = {
        "description": phrase,
        "original_expression": phrase,
        "source_type": "explicit",
        "confidence": "high",
        "evidence": {"segment_ids": ["SEG1"], "frame_ids": []},
    }
    value.update(overrides)
    return value


def _frame_observation(description="The mixture looks golden brown", frame_id="FRAME1"):
    return VisualObservation.model_validate({
        "description": description,
        "frame_id": frame_id,
        "timestamp_seconds": 2.0,
        "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": [frame_id]},
    })


def _extract(response, *, transcript="", segments=None, visuals=None, error=None):
    client = FakeQwenClient(response=response, error=error)
    result = extract_sensory_knowledge(
        transcript,
        segments if segments is not None else [{"segment_id": "SEG1", "text": transcript}],
        visuals,
        client,
    )
    return result, client


@pytest.mark.parametrize(
    ("kind", "phrase"),
    [
        ("visual_appearance", "golden brown"),
        ("aroma", "raw smell goes away"),
        ("texture", "soft and grainy"),
        ("sound", "listen for the crackling sound"),
        ("consistency", "it should become thick"),
        ("cooking_readiness", "when the raw smell goes away"),
        ("cooking_change", "the colour changes to golden brown"),
    ],
)
def test_supported_transcript_sensory_categories_preserve_original_expression(kind, phrase):
    result, _ = _extract(
        _payload(cues=[_text_cue(kind, phrase)]), transcript=f"{phrase}"
    )
    assert len(result.sensory_cues) == 1
    assert result.sensory_cues[0].type.value == kind
    assert result.sensory_cues[0].original_expression == phrase
    assert result.sensory_cues[0].evidence.segment_ids == ["SEG1"]


def test_visual_only_appearance_cue_uses_supplied_frame():
    frame = _frame_observation()
    cue = {
        "type": "visual_appearance",
        "description": "The mixture looks golden brown",
        "original_expression": None,
        "source_type": "visual",
        "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    }
    result, _ = _extract(_payload(cues=[cue]), visuals=[frame])
    assert result.sensory_cues[0].source_type.value == "visual"
    assert result.sensory_cues[0].evidence.frame_ids == ["FRAME1"]


@pytest.mark.parametrize(("kind", "description"), [("aroma", "Smells roasted"), ("sound", "Hear sizzling")])
def test_visual_evidence_cannot_support_smell_or_sound(kind, description):
    cue = {
        "type": kind, "description": description, "original_expression": None,
        "source_type": "visual", "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    }
    with pytest.raises(SensoryIntelligenceError, match="cannot support sensory cue type"):
        _extract(_payload(cues=[cue]), visuals=[_frame_observation(description=description)])


def test_visual_cue_must_be_supported_by_supplied_observation_text():
    cue = {
        "type": "visual_appearance", "description": "Golden brown",
        "original_expression": None, "source_type": "visual", "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    }
    with pytest.raises(SensoryIntelligenceError, match="not stated in its cited observation"):
        _extract(_payload(cues=[cue]), visuals=[_frame_observation("A pan is visible")])


def test_visual_cooking_change_requires_multiple_frames():
    cue = {
        "type": "cooking_change", "description": "The mixture looks golden brown",
        "original_expression": None, "source_type": "visual", "confidence": "high",
        "evidence": {"segment_ids": [], "frame_ids": ["FRAME1"]},
    }
    with pytest.raises(SensoryIntelligenceError, match="at least two frames"):
        _extract(_payload(cues=[cue]), visuals=[_frame_observation()])


def test_traditional_tip_is_extracted_only_when_spoken_and_cited():
    phrase = "stir in one direction, amma cheppindi"
    result, _ = _extract(
        _payload(tips=[_tip(phrase)]), transcript=f"{phrase}"
    )
    assert result.traditional_cooking_tips[0].original_expression == phrase
    assert result.traditional_cooking_tips[0].evidence.segment_ids == ["SEG1"]


def test_generic_tip_absent_from_evidence_is_rejected():
    transcript = "Cook until it becomes thick."
    with pytest.raises(SensoryIntelligenceError, match="absent from cited evidence"):
        _extract(
            _payload(tips=[_tip("Add cardamom for fragrance")]),
            transcript=transcript,
        )


def test_telugu_english_expression_is_preserved_verbatim():
    phrase = "koncham sepu kalupukuntu undali"
    segment = {"segment_id": "SEG_TE", "text": f"Ghee add chesi {phrase}"}
    cue = _text_cue("texture", phrase, evidence={"segment_ids": ["SEG_TE"], "frame_ids": []})
    result, client = _extract(
        _payload(cues=[cue]), transcript=segment["text"], segments=[segment]
    )
    assert result.sensory_cues[0].original_expression == phrase
    assert client.call[1]["transcript_segments"] == [segment]


def test_untrusted_segment_or_frame_ids_are_rejected():
    cue = _text_cue("aroma", "raw smell goes away", evidence={"segment_ids": ["MADE_UP"], "frame_ids": []})
    with pytest.raises(SensoryIntelligenceError, match="unknown segment ID"):
        _extract(_payload(cues=[cue]), transcript="raw smell goes away")


def test_unclear_expression_is_kept_and_uncertainty_returned():
    phrase = "konchem ala ayye varaku"
    cue = _text_cue(
        "consistency", phrase, confidence="low", needs_confirmation=True,
    )
    uncertainty = {
        "description": "The exact consistency meant by the phrase is unclear.",
        "affected_field": "sensory_cues",
    }
    result, _ = _extract(
        _payload(cues=[cue], uncertainties=[uncertainty]), transcript=phrase
    )
    assert result.sensory_cues[0].original_expression == phrase
    assert result.sensory_cues[0].needs_confirmation is True
    assert result.uncertainties[0].affected_field == "sensory_cues"


def test_low_confidence_cue_gets_an_uncertainty_flag():
    phrase = "maybe a little roasted"
    result, _ = _extract(
        _payload(cues=[_text_cue("aroma", phrase, confidence="low")]),
        transcript=phrase,
    )
    assert result.uncertainties[0].affected_field == "sensory_cues"


def test_original_expression_must_be_present_in_cited_segment():
    cue = _text_cue("aroma", "sweet fragrance develops", original_expression="smells like jasmine")
    with pytest.raises(SensoryIntelligenceError, match="absent from cited evidence"):
        _extract(_payload(cues=[cue]), transcript="sweet fragrance develops")


def test_empty_inputs_return_empty_without_api_call():
    client = FakeQwenClient(_payload())
    result = extract_sensory_knowledge(None, [], qwen_client=client)
    assert result.sensory_cues == []
    assert result.traditional_cooking_tips == []
    assert client.call is None


def test_invalid_json_is_rejected():
    with pytest.raises(SensoryIntelligenceError, match="invalid JSON"):
        _extract("not JSON", transcript="golden brown")


def test_invalid_model_output_shape_is_rejected():
    with pytest.raises(SensoryIntelligenceError, match="must contain"):
        _extract(json.dumps({"sensory_cues": []}), transcript="golden brown")


def test_api_failure_is_sanitized():
    with pytest.raises(SensoryIntelligenceError, match="request failed") as raised:
        _extract(None, transcript="golden brown", error=RuntimeError("private text and key"))
    assert "private text" not in str(raised.value)


def test_no_fabricated_observation_is_returned():
    transcript = "Mix it."
    fake_cue = _text_cue("aroma", "smells of roasted spices")
    with pytest.raises(SensoryIntelligenceError, match="absent from cited evidence"):
        _extract(_payload(cues=[fake_cue]), transcript=transcript)


def test_visual_observation_requires_valid_frame_evidence():
    with pytest.raises(ValidationError):
        VisualObservation.model_validate({
            "description": "Golden brown", "frame_id": "FRAME1",
            "confidence": "high", "evidence": {"frame_ids": []},
        })


def test_prompt_excludes_generic_traditional_advice():
    assert "never assume a technique is" in SYSTEM_PROMPT
    assert "traditional" in SYSTEM_PROMPT
    assert "Never claim" in SYSTEM_PROMPT
