import pytest

from app.services.recipe_ai_adapter import (
    EvidenceAdapterError,
    adapt_recipe_evidence,
    canonical_frame_id,
    canonical_segment_id,
    get_canonical_evidence_ids,
)
from app.services.evidence_aggregation import aggregate_recipe_evidence


def test_multiple_transcript_segments_preserve_timestamps_language_and_uncertainty():
    adapted = adapt_recipe_evidence({
        "evidence": [
            {
                "evidence_id": "sample-1:transcript:0",
                "evidence_type": "transcript_segment",
                "sample_id": "sample-1",
                "text": "ఉప్పు వేయండి",
                "timestamp_seconds": 1.25,
                "end_seconds": 3.5,
                "language": "te",
                "confidence": "medium",
            },
            {
                "evidence_id": "sample-1:transcript:1",
                "evidence_type": "transcript_segment",
                "sample_id": "sample-1",
                "text": "కొంచెం ఉప్పు",
                "timestamp_seconds": 4.0,
                "end_seconds": 5.75,
                "language": "te",
                "confidence": "low",
            },
        ],
    })

    assert adapted.segment_ids == frozenset({
        "sample-1:transcript:0",
        "sample-1:transcript:1",
    })
    assert adapted.segment_mappings[0]["segment_id"] == "sample-1:transcript:0"
    assert adapted.segment_mappings[0]["start_seconds"] == 1.25
    assert adapted.segment_mappings[0]["end_seconds"] == 3.5
    assert adapted.segment_mappings[0]["language"] == "te"
    assert adapted.segment_mappings[0]["uncertain"] is False
    assert adapted.segment_mappings[1]["uncertain"] is True
    assert adapted.transcript_text == "ఉప్పు వేయండి\nకొంచెం ఉప్పు"
    assert canonical_segment_id("sample-1:transcript:0") == "sample-1:transcript:0"


def test_full_transcript_is_separate_and_not_timestamped():
    adapted = adapt_recipe_evidence({
        "evidence": [{
            "evidence_id": "sample-2:transcript:full",
            "evidence_type": "transcript_text",
            "sample_id": "sample-2",
            "text": "మంచి కుటుంబ వంటకం",
            "timestamp_seconds": None,
            "language": "te",
            "confidence": "low",
        }],
    })

    assert adapted.segment_mappings == ()
    assert len(adapted.full_transcripts) == 1
    full = adapted.full_transcripts[0]
    assert full.evidence_id == "sample-2:transcript:full"
    assert full.text == "మంచి కుటుంబ వంటకం"
    assert full.language == "te"
    assert full.uncertain is True
    assert full.original_metadata["evidence_type"] == "transcript_text"
    assert adapted.transcript_text == "మంచి కుటుంబ వంటకం"
    assert adapted.segment_ids == frozenset({"sample-2:transcript:full"})


def test_multiple_video_frames_preserve_description_timestamp_and_frame_ids():
    adapted = adapt_recipe_evidence({
        "evidence": [
            {
                "evidence_id": "sample-3:frame:FRAME01",
                "evidence_type": "visual_observation",
                "sample_id": "sample-3",
                "kind": "ingredient",
                "label": "carrot",
                "description": "Orange chopped carrot pieces",
                "confidence": "high",
                "timestamp_seconds": 4.25,
            },
            {
                "evidence_id": "sample-3:frame:FRAME01",
                "evidence_type": "visual_observation",
                "sample_id": "sample-3",
                "kind": "ingredient",
                "label": "peas",
                "description": "Round green peas",
                "confidence": "medium",
                "timestamp_seconds": 4.25,
            },
            {
                "evidence_id": "sample-3:frame:FRAME02",
                "evidence_type": "visual_observation",
                "sample_id": "sample-3",
                "kind": "appearance",
                "label": "pan",
                "description": "Food cooking in a shallow pan",
                "confidence": "medium",
                "timestamp_seconds": 8.5,
            },
        ],
    })

    assert len(adapted.visual_observations) == 3
    assert adapted.visual_observations[0].frame_id == "frame:sample-3:frame:FRAME01"
    assert adapted.visual_observations[0].timestamp_seconds == 4.25
    assert adapted.visual_observations[0].description == "Orange chopped carrot pieces"
    assert adapted.visual_observations[0].evidence.frame_ids == [
        "frame:sample-3:frame:FRAME01",
    ]
    assert adapted.visual_observations[1].evidence.frame_ids == [
        "frame:sample-3:frame:FRAME01",
    ]
    assert adapted.visual_observations[2].timestamp_seconds == 8.5
    assert adapted.frame_ids == frozenset({
        "frame:sample-3:frame:FRAME01",
        "frame:sample-3:frame:FRAME02",
    })
    assert canonical_frame_id("sample-3:frame:FRAME01") == "frame:sample-3:frame:FRAME01"


def test_uploaded_image_has_no_timestamp_and_preserves_app_metadata():
    adapted = adapt_recipe_evidence([
        {
            "evidence_id": "sample-4:image",
            "evidence_type": "visual_observation",
            "sample_id": "sample-4",
            "kind": "ingredient",
            "label": "onion",
            "description": "Sliced red onions",
            "confidence": "medium",
            "timestamp_seconds": None,
            "temporary_path": "/must/not/be/persisted/frame.jpg",
        },
    ])

    observation = adapted.visual_observations[0]
    assert observation.timestamp_seconds is None
    assert observation.description == "Sliced red onions"
    assert observation.evidence.frame_ids == ["frame:sample-4:image"]
    assert adapted.frame_ids == frozenset({"frame:sample-4:image"})
    metadata = adapted.visual_metadata[0]
    assert metadata["app_evidence_id"] == "sample-4:image"
    assert metadata["sample_id"] == "sample-4"
    assert metadata["label"] == "onion"
    assert "temporary_path" not in metadata
    assert "path" not in metadata


def test_aggregator_registers_visual_ingredient_only_frame_as_evidence():
    ingredient = {
        "name": "carrot",
        "original_expression": "Orange carrot pieces",
        "source_type": "visual",
        "confidence": "medium",
        "evidence": {
            "segment_ids": [],
            "frame_ids": ["frame:sample-5:frame:F1"],
        },
    }
    asset = {
        "sample_id": "sample-5",
        "processing_metadata": {
            "visual_observations": [],
            "visual_ingredients": [ingredient],
            "frames": [{"frame_id": "F1", "timestamp_seconds": 4.25}],
        },
    }
    aggregate = aggregate_recipe_evidence([asset], {})
    adapted = adapt_recipe_evidence(aggregate)

    assert aggregate["evidence"] == [{
        "evidence_id": "sample-5:frame:F1",
        "evidence_type": "visual_ingredient_recognition",
        "sample_id": "sample-5",
        "kind": "ingredient",
        "label": "carrot",
        "description": "Orange carrot pieces",
        "confidence": "medium",
        "timestamp_seconds": 4.25,
    }]
    assert adapted.frame_ids == frozenset({"frame:sample-5:frame:F1"})
    assert adapted.visual_observations == ()


def test_aggregator_keeps_existing_observation_without_duplicate_ingredient_evidence():
    asset = {
        "sample_id": "sample-6",
        "processing_metadata": {
            "visual_observations": [{
                "evidence_id": "sample-6:frame:F1",
                "evidence_type": "visual_observation",
                "sample_id": "sample-6",
                "kind": "ingredient",
                "label": "carrot",
                "description": "Orange carrot pieces",
                "confidence": "medium",
                "timestamp_seconds": 4.25,
            }],
            "visual_ingredients": [{
                "name": "carrot",
                "original_expression": "Orange carrot pieces",
                "source_type": "visual",
                "confidence": "medium",
                "evidence": {"segment_ids": [], "frame_ids": ["frame:sample-6:frame:F1"]},
            }],
        },
    }
    aggregate = aggregate_recipe_evidence([asset], {})
    assert [item["evidence_type"] for item in aggregate["evidence"]] == ["visual_observation"]
    assert adapt_recipe_evidence(aggregate).frame_ids == frozenset({"frame:sample-6:frame:F1"})


def test_visual_observation_without_recognized_ingredient_remains_valid_frame_evidence():
    asset = {
        "sample_id": "sample-7",
        "processing_metadata": {
            "visual_observations": [{
                "evidence_id": "sample-7:frame:F1",
                "evidence_type": "visual_observation",
                "sample_id": "sample-7",
                "kind": "appearance",
                "label": "pan",
                "description": "A shallow pan is visible",
                "confidence": "medium",
                "timestamp_seconds": 4.25,
            }],
            "visual_ingredients": [],
        },
    }
    adapted = adapt_recipe_evidence(aggregate_recipe_evidence([asset], {}))
    assert adapted.frame_ids == frozenset({"frame:sample-7:frame:F1"})
    assert len(adapted.visual_observations) == 1


def test_frame_with_neither_visual_output_adds_no_evidence():
    aggregate = aggregate_recipe_evidence([{
        "sample_id": "sample-8",
        "processing_metadata": {"visual_observations": [], "visual_ingredients": []},
    }], {})
    adapted = adapt_recipe_evidence(aggregate)
    assert aggregate["evidence"] == []
    assert adapted.frame_ids == frozenset()


@pytest.mark.parametrize(
    "aggregate",
    [
        {"evidence": [{
            "evidence_type": "transcript_segment",
            "text": "ఉప్పు",
        }]},
        {"evidence": [{
            "evidence_type": "visual_observation",
            "description": "An image",
            "confidence": "high",
        }]},
    ],
)
def test_missing_evidence_ids_are_rejected(aggregate):
    with pytest.raises(EvidenceAdapterError, match="missing evidence_id"):
        adapt_recipe_evidence(aggregate)


@pytest.mark.parametrize(
    "evidence",
    [
        [
            {
                "evidence_id": "same-segment",
                "evidence_type": "transcript_segment",
                "text": "మొదటి",
            },
            {
                "evidence_id": "same-segment",
                "evidence_type": "transcript_segment",
                "text": "రెండవ",
            },
        ],
        [
            {
                "evidence_id": "same-full",
                "evidence_type": "transcript_text",
                "text": "మొదటి",
            },
            {
                "evidence_id": "same-full",
                "evidence_type": "transcript_text",
                "text": "రెండవ",
            },
        ],
    ],
)
def test_duplicate_canonical_transcript_ids_are_rejected(evidence):
    with pytest.raises(EvidenceAdapterError, match="Duplicate canonical"):
        adapt_recipe_evidence({"evidence": evidence})


def test_duplicate_exact_visual_observation_is_rejected_but_same_frame_observations_are_kept():
    duplicate = {
        "evidence_id": "sample:frame:F1",
        "evidence_type": "visual_observation",
        "description": "Cooked rice",
        "confidence": "high",
        "timestamp_seconds": 2.0,
    }
    adapted = adapt_recipe_evidence({"evidence": [
        duplicate,
        {**duplicate, "description": "Steam rising"},
    ]})
    assert len(adapted.visual_observations) == 2
    assert adapted.frame_ids == frozenset({"frame:sample:frame:F1"})

    with pytest.raises(EvidenceAdapterError, match="Duplicate visual evidence"):
        adapt_recipe_evidence({"evidence": [duplicate, duplicate]})


def test_converted_ids_exactly_match_final_validation_id_sets():
    adapted = adapt_recipe_evidence({
        "evidence": [
            {
                "evidence_id": "audio-1:transcript:0",
                "evidence_type": "transcript_segment",
                "text": "బియ్యం",
                "timestamp_seconds": 0.5,
                "end_seconds": 1.5,
                "language": "te",
                "confidence": "high",
            },
            {
                "evidence_id": "video-1:frame:F1",
                "evidence_type": "visual_observation",
                "description": "Rice in a bowl",
                "confidence": "medium",
                "timestamp_seconds": 1.0,
            },
        ],
    })

    segment_ids, frame_ids = get_canonical_evidence_ids(adapted)
    assert adapted.segment_mappings[0]["segment_id"] in segment_ids
    assert adapted.visual_observations[0].frame_id in frame_ids
    assert adapted.visual_observations[0].evidence.frame_ids == [
        "frame:video-1:frame:F1",
    ]
