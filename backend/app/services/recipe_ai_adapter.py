"""Canonical evidence adapters for the Recipe Intelligence modules."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Iterable, Mapping

try:
    from AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        VisualObservation,
    )
except ModuleNotFoundError:
    from backend.AI.recipe_intelligence.schemas import (
        Confidence,
        EvidenceReference,
        VisualObservation,
    )


class EvidenceAdapterError(ValueError):
    """Raised when application evidence cannot be adapted without guessing."""


@dataclass(frozen=True)
class CanonicalFullTranscriptEvidence:
    """Full-transcript evidence that cannot be represented as timestamped segments."""

    evidence_id: str
    text: str
    language: str | None
    confidence: Confidence
    uncertain: bool
    original_metadata: dict[str, Any]


@dataclass(frozen=True)
class CanonicalRecipeEvidence:
    """Canonical evidence shapes ready for Recipe Intelligence consumers."""

    transcript_segments: tuple[dict[str, Any], ...]
    full_transcripts: tuple[CanonicalFullTranscriptEvidence, ...]
    visual_observations: tuple[VisualObservation, ...]
    segment_ids: frozenset[str]
    frame_ids: frozenset[str]
    transcript_text: str | None
    visual_metadata: tuple[dict[str, Any], ...]

    @property
    def segment_mappings(self) -> tuple[dict[str, Any], ...]:
        return self.transcript_segments

    def get_canonical_segment_ids(self) -> frozenset[str]:
        return self.segment_ids

    def get_canonical_frame_ids(self) -> frozenset[str]:
        return self.frame_ids


def canonical_segment_id(app_evidence_id: str) -> str:
    """Use the existing application transcript evidence ID unchanged."""
    _require_nonempty_id(app_evidence_id, "evidence_id")
    return app_evidence_id


def canonical_frame_id(app_evidence_id: str) -> str:
    """Derive a collision-resistant canonical frame ID from an app evidence ID."""
    _require_nonempty_id(app_evidence_id, "evidence_id")
    return f"frame:{app_evidence_id}"


def adapt_recipe_evidence(
    aggregate: Mapping[str, Any] | Iterable[Mapping[str, Any]],
) -> CanonicalRecipeEvidence:
    """Convert aggregated application evidence to Recipe Intelligence structures.

    ``aggregate`` may be the dictionary returned by ``aggregate_recipe_evidence``
    or an iterable of existing app evidence dictionaries.
    """
    evidence_items = _extract_evidence_items(aggregate)

    transcript_segments: list[dict[str, Any]] = []
    full_transcripts: list[CanonicalFullTranscriptEvidence] = []
    visual_observations: list[VisualObservation] = []
    visual_metadata: list[dict[str, Any]] = []
    segment_ids: set[str] = set()
    frame_ids: set[str] = set()

    seen_segment_ids: set[str] = set()
    seen_full_ids: set[str] = set()
    seen_exact_visual: set[tuple[Any, ...]] = set()

    for index, item in enumerate(evidence_items):
        if not isinstance(item, Mapping):
            raise EvidenceAdapterError(f"Evidence item at index {index} must be an object.")

        evidence_type = item.get("evidence_type")
        if evidence_type == "transcript_segment":
            segment = _convert_segment(item, index)
            segment_id = str(segment["segment_id"])
            if segment_id in seen_segment_ids:
                raise EvidenceAdapterError(
                    f"Duplicate canonical transcript segment ID: {segment_id}"
                )
            seen_segment_ids.add(segment_id)
            segment_ids.add(segment_id)
            transcript_segments.append(segment)
        elif evidence_type == "transcript_text":
            full = _convert_full_transcript(item, index)
            if full.evidence_id in seen_full_ids:
                raise EvidenceAdapterError(
                    f"Duplicate canonical full-transcript evidence ID: {full.evidence_id}"
                )
            seen_full_ids.add(full.evidence_id)
            segment_ids.add(full.evidence_id)
            full_transcripts.append(full)
        elif evidence_type == "visual_observation":
            observation, metadata = _convert_visual(item, index)
            fingerprint = (
                metadata["app_evidence_id"],
                metadata["description"],
                metadata["timestamp_seconds"],
                metadata["confidence"],
            )
            if fingerprint in seen_exact_visual:
                raise EvidenceAdapterError(
                    "Duplicate visual evidence ID and identical observation: "
                    f"{metadata['app_evidence_id']}"
                )
            seen_exact_visual.add(fingerprint)
            visual_observations.append(observation)
            visual_metadata.append(metadata)
            frame_ids.add(observation.frame_id)
        elif evidence_type == "visual_ingredient_recognition":
            app_evidence_id = _optional_nonempty_string(item.get("evidence_id"))
            if app_evidence_id is None:
                raise EvidenceAdapterError(
                    f"Visual ingredient evidence item at index {index} is missing evidence_id."
                )
            canonical_id = canonical_frame_id(app_evidence_id)
            frame_ids.add(canonical_id)
            metadata = _safe_original_metadata(item)
            metadata.update({
                "app_evidence_id": app_evidence_id,
                "canonical_frame_id": canonical_id,
            })
            visual_metadata.append(metadata)

    transcript_text = _combined_transcript_text(
        transcript_segments,
        full_transcripts,
    )
    return CanonicalRecipeEvidence(
        transcript_segments=tuple(transcript_segments),
        full_transcripts=tuple(full_transcripts),
        visual_observations=tuple(visual_observations),
        segment_ids=frozenset(segment_ids),
        frame_ids=frozenset(frame_ids),
        transcript_text=transcript_text,
        visual_metadata=tuple(visual_metadata),
    )


convert_aggregated_evidence = adapt_recipe_evidence
convert_recipe_evidence = adapt_recipe_evidence


def get_canonical_evidence_ids(
    adapted: CanonicalRecipeEvidence,
) -> tuple[frozenset[str], frozenset[str]]:
    """Return canonical segment IDs and frame IDs for final validation."""
    return adapted.segment_ids, adapted.frame_ids


def _extract_evidence_items(
    aggregate: Mapping[str, Any] | Iterable[Mapping[str, Any]],
) -> Iterable[Mapping[str, Any]]:
    if isinstance(aggregate, Mapping):
        evidence = aggregate.get("evidence")
        if evidence is None:
            raise EvidenceAdapterError("Aggregated evidence is missing its 'evidence' list.")
        if not isinstance(evidence, list):
            raise EvidenceAdapterError("Aggregated evidence 'evidence' must be a list.")
        return evidence

    if isinstance(aggregate, (str, bytes)):
        raise EvidenceAdapterError("Evidence must be an aggregated object or iterable.")
    try:
        return list(aggregate)
    except TypeError as exc:
        raise EvidenceAdapterError("Evidence must be an aggregated object or iterable.") from exc


def _convert_segment(
    item: Mapping[str, Any],
    index: int,
) -> dict[str, Any]:
    app_evidence_id = _optional_nonempty_string(item.get("evidence_id"))
    if app_evidence_id is None:
        raise EvidenceAdapterError(
            f"Transcript evidence item at index {index} is missing evidence_id."
        )

    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        raise EvidenceAdapterError(
            f"Transcript evidence item at index {index} is missing text."
        )

    start_seconds = _optional_timestamp(item.get("timestamp_seconds"), "timestamp_seconds", index)
    end_seconds = _optional_timestamp(item.get("end_seconds"), "end_seconds", index)
    language = _optional_language(item.get("language"))

    uncertain = item.get("uncertain")
    if uncertain is None:
        uncertain = item.get("confidence") == "low"
    elif not isinstance(uncertain, bool):
        raise EvidenceAdapterError(
            f"Transcript evidence item at index {index} has invalid uncertainty metadata."
        )

    confidence = _optional_confidence(item.get("confidence"), index)
    return {
        "segment_id": canonical_segment_id(app_evidence_id),
        "text": text,
        "start_seconds": start_seconds,
        "end_seconds": end_seconds,
        "language": language,
        "uncertain": uncertain,
        "confidence": confidence,
        "app_evidence_id": app_evidence_id,
        "sample_id": item.get("sample_id"),
    }


def _convert_full_transcript(
    item: Mapping[str, Any],
    index: int,
) -> CanonicalFullTranscriptEvidence:
    app_evidence_id = _optional_nonempty_string(item.get("evidence_id"))
    if app_evidence_id is None:
        raise EvidenceAdapterError(
            f"Full-transcript evidence item at index {index} is missing evidence_id."
        )

    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        raise EvidenceAdapterError(
            f"Full-transcript evidence item at index {index} is missing text."
        )

    uncertain = item.get("uncertain")
    if uncertain is None:
        uncertain = item.get("confidence") == "low"
    elif not isinstance(uncertain, bool):
        raise EvidenceAdapterError(
            f"Full-transcript evidence item at index {index} has invalid uncertainty metadata."
        )

    confidence = _optional_confidence(item.get("confidence"), index) or Confidence.LOW
    metadata = _safe_original_metadata(item)
    return CanonicalFullTranscriptEvidence(
        evidence_id=canonical_segment_id(app_evidence_id),
        text=text,
        language=_optional_language(item.get("language")),
        confidence=confidence,
        uncertain=uncertain,
        original_metadata=metadata,
    )


def _convert_visual(
    item: Mapping[str, Any],
    index: int,
) -> tuple[VisualObservation, dict[str, Any]]:
    app_evidence_id = _optional_nonempty_string(item.get("evidence_id"))
    if app_evidence_id is None:
        raise EvidenceAdapterError(
            f"Visual evidence item at index {index} is missing evidence_id."
        )

    description = item.get("description")
    if not isinstance(description, str) or not description.strip():
        raise EvidenceAdapterError(
            f"Visual evidence item at index {index} is missing description."
        )

    timestamp = _optional_timestamp(
        item.get("timestamp_seconds"),
        "timestamp_seconds",
        index,
    )
    confidence = _optional_confidence(item.get("confidence"), index)
    if confidence is None:
        raise EvidenceAdapterError(
            f"Visual evidence item at index {index} is missing confidence."
        )

    frame_id = canonical_frame_id(app_evidence_id)
    observation = VisualObservation(
        description=description,
        frame_id=frame_id,
        timestamp_seconds=timestamp,
        confidence=confidence,
        evidence=EvidenceReference(segment_ids=[], frame_ids=[frame_id]),
    )

    metadata = _safe_original_metadata(item)
    metadata.update({
        "app_evidence_id": app_evidence_id,
        "canonical_frame_id": frame_id,
        "description": description,
        "timestamp_seconds": timestamp,
        "confidence": confidence.value,
    })
    return observation, metadata


def _combined_transcript_text(
    segments: Iterable[Mapping[str, Any]],
    full_transcripts: Iterable[CanonicalFullTranscriptEvidence],
) -> str | None:
    segment_text = [
        str(segment["text"]).strip()
        for segment in segments
        if isinstance(segment.get("text"), str) and str(segment["text"]).strip()
    ]
    if segment_text:
        return "\n".join(segment_text)

    full_text = [
        full.text.strip()
        for full in full_transcripts
        if full.text.strip()
    ]
    if full_text:
        return "\n".join(full_text)
    return None


def _safe_original_metadata(item: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve app metadata while explicitly excluding temporary local paths."""
    excluded = {
        "path",
        "image_path",
        "temporary_path",
        "local_path",
        "normalized_path",
    }
    return {
        key: value
        for key, value in item.items()
        if key not in excluded
    }


def _require_nonempty_id(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceAdapterError(f"Missing or invalid {field_name}.")
    return value


def _optional_nonempty_string(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def _optional_language(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise EvidenceAdapterError("Transcript language metadata must be a string.")
    value = value.strip()
    return value or None


def _optional_timestamp(value: Any, field_name: str, index: int) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvidenceAdapterError(
            f"Evidence item at index {index} has invalid {field_name}."
        )
    timestamp = float(value)
    if not isfinite(timestamp) or timestamp < 0:
        raise EvidenceAdapterError(
            f"Evidence item at index {index} has invalid {field_name}."
        )
    return timestamp


def _optional_confidence(value: Any, index: int) -> Confidence | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise EvidenceAdapterError(
            f"Evidence item at index {index} has invalid confidence."
        )
    try:
        return Confidence(value.strip().casefold())
    except ValueError as exc:
        raise EvidenceAdapterError(
            f"Evidence item at index {index} has invalid confidence: {value}"
        ) from exc


__all__ = [
    "EvidenceAdapterError",
    "CanonicalFullTranscriptEvidence",
    "CanonicalRecipeEvidence",
    "canonical_segment_id",
    "canonical_frame_id",
    "adapt_recipe_evidence",
    "convert_aggregated_evidence",
    "convert_recipe_evidence",
    "get_canonical_evidence_ids",
]
