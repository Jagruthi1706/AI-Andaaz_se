"""Evidence-backed sensory cue and traditional cooking knowledge extraction."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from .qwen_client import QwenClient, QwenRateLimitError
from .schemas import (
    SensoryCue,
    SensoryCueType,
    SourceType,
    TraditionalCookingTip,
    Uncertainty,
    VisualObservation,
)

SYSTEM_PROMPT = """You extract sensory cooking cues and family cooking knowledge from only
the supplied evidence. Transcript segments and visual observations are separate sources.
Extract appearance/colour, aroma/smell, texture, sound, consistency/thickness, readiness/
doneness, and changes during cooking when directly supported. Preserve an exact original
spoken expression for every transcript cue. Do not turn vague descriptions into numeric
thresholds, times, temperatures, or other precise measures. Extract a traditional tip
only if the evidence explicitly states the technique or tip; never assume a technique is
traditional because it is common. Preserve code-switched words. Visual observations can
support appearance, visible texture/consistency, and visible changes only. Never claim
smell, taste, or sound from an image, and do not infer doneness or exact temperature from
appearance. Use only supplied evidence IDs. For transcript cues set source_type explicit
or inferred and cite segment_ids; for image-based cues set source_type visual and cite
frame_ids. Traditional tips must also cite evidence and preserve original_expression for
spoken tips. For visual tips, description must repeat an explicitly supplied observation
and original_expression must be null. If meaning is unclear, retain the literal original
expression and add an uncertainty instead of inventing its meaning. Return only JSON:
{"sensory_cues":[SensoryCue objects],"traditional_cooking_tips":[TraditionalCookingTip
objects],"uncertainties":[Uncertainty objects]}. SensoryCue type values: aroma, texture,
visual_appearance, sound, consistency, cooking_readiness, cooking_change. Do not include
markdown, explanations, conventional cooking advice, or unsupported observations."""


class SensoryIntelligenceError(ValueError):
    """Raised when model output is invalid or lacks supported evidence."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "sensory_extraction_failed",
        provider_metadata: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.provider_metadata = provider_metadata or {}


@dataclass(frozen=True)
class SensoryKnowledgeResult:
    """Validated sensory cues, traditional tips, and unresolved meanings."""

    sensory_cues: list[SensoryCue]
    traditional_cooking_tips: list[TraditionalCookingTip]
    uncertainties: list[Uncertainty]


def extract_sensory_knowledge(
    transcript: str | None,
    segments: list[Any],
    visual_observations: list[Any] | None = None,
    qwen_client: QwenClient | None = None,
) -> SensoryKnowledgeResult:
    """Extract sensory and traditional cooking knowledge with source evidence.

    Transcript cues and tips are accepted only when their original expression
    occurs in a cited supplied segment. Visual claims are restricted to supported
    visual modalities and the exact supplied frame IDs.
    """
    segment_records, segment_text = _prepare_segments(segments)
    visual_records, visual_text, frame_ids = _prepare_visuals(visual_observations or [])
    transcript_text = transcript or ""
    if not transcript_text.strip() and segment_records:
        transcript_text = "\n".join(item["text"] for item in segment_records)
    if not segment_records and not visual_records:
        return SensoryKnowledgeResult([], [], [])

    client = qwen_client if qwen_client is not None else QwenClient()
    payload = {
        "transcript": transcript_text,
        "transcript_segments": segment_records,
        "visual_observations": visual_records,
    }
    try:
        response = client.generate_text(
            SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False),
            temperature=0.1,
            max_tokens=3072,
        )
    except QwenRateLimitError as exc:
        raise SensoryIntelligenceError(
            "Qwen sensory knowledge request was rate limited.",
            code=exc.code,
            provider_metadata=exc.provider_metadata,
        ) from None
    except Exception:
        raise SensoryIntelligenceError("Qwen sensory knowledge request failed.") from None

    parsed = _parse_response(response)
    cues = _validate_cues(parsed["sensory_cues"], segment_text, visual_text, frame_ids)
    tips = _validate_tips(parsed["traditional_cooking_tips"], segment_text, visual_text, frame_ids)
    uncertainties = _validate_uncertainties(parsed["uncertainties"])
    _ensure_ambiguities_flagged(cues, uncertainties)
    return SensoryKnowledgeResult(
        sensory_cues=_deduplicate_cues(cues),
        traditional_cooking_tips=_deduplicate_tips(tips),
        uncertainties=uncertainties,
    )


def _prepare_segments(segments: list[Any]) -> tuple[list[dict[str, str]], dict[str, str]]:
    records: list[dict[str, str]] = []
    text_by_id: dict[str, str] = {}
    for segment in segments:
        segment_id = _field(segment, "segment_id") or _field(segment, "id")
        text = _field(segment, "text")
        if segment_id is None or text is None:
            continue
        key, value = str(segment_id), str(text)
        if not key.strip() or key in text_by_id:
            raise SensoryIntelligenceError("Transcript segments must have unique, non-empty IDs.")
        records.append({"segment_id": key, "text": value})
        text_by_id[key] = value
    return records, text_by_id


def _prepare_visuals(
    observations: list[Any],
) -> tuple[list[dict[str, Any]], dict[str, str], set[str]]:
    records: list[dict[str, Any]] = []
    text_by_frame: dict[str, str] = {}
    for index, observation in enumerate(observations):
        try:
            visual = (
                observation.model_copy(deep=True)
                if isinstance(observation, VisualObservation)
                else VisualObservation.model_validate(observation)
            )
        except ValidationError as exc:
            raise SensoryIntelligenceError(
                f"Invalid visual observation at index {index}: {_validation_summary(exc)}"
            ) from None
        if visual.frame_id in text_by_frame and text_by_frame[visual.frame_id] != visual.description:
            text_by_frame[visual.frame_id] = f"{text_by_frame[visual.frame_id]}; {visual.description}"
        else:
            text_by_frame[visual.frame_id] = visual.description
        records.append(visual.model_dump(mode="json"))
    return records, text_by_frame, set(text_by_frame)


def _field(value: Any, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _parse_response(response: str) -> dict[str, list[Any]]:
    cleaned = response.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        payload = json.loads(cleaned)
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise SensoryIntelligenceError("Qwen returned invalid JSON for sensory extraction.") from None
    required = ("sensory_cues", "traditional_cooking_tips", "uncertainties")
    if not isinstance(payload, dict) or any(not isinstance(payload.get(key), list) for key in required):
        raise SensoryIntelligenceError(
            "Qwen response must contain sensory_cues, traditional_cooking_tips, and uncertainties lists."
        )
    return payload


def _validate_cues(
    records: list[Any],
    segment_text: dict[str, str],
    visual_text: dict[str, str],
    frame_ids: set[str],
) -> list[SensoryCue]:
    cues: list[SensoryCue] = []
    for index, record in enumerate(records):
        try:
            cue = SensoryCue.model_validate(record)
        except ValidationError as exc:
            raise SensoryIntelligenceError(
                f"Invalid sensory cue at index {index}: {_validation_summary(exc)}"
            ) from None
        _validate_evidence_ids(cue.evidence.segment_ids, set(segment_text), "segment", index)
        _validate_evidence_ids(cue.evidence.frame_ids, frame_ids, "frame", index)
        if cue.source_type == SourceType.VISUAL:
            if cue.evidence.segment_ids or not cue.evidence.frame_ids:
                raise SensoryIntelligenceError(
                    f"Visual cue at index {index} must cite frames and cannot cite transcript segments."
                )
            if cue.type not in {
                SensoryCueType.VISUAL_APPEARANCE,
                SensoryCueType.TEXTURE,
                SensoryCueType.CONSISTENCY,
                SensoryCueType.COOKING_CHANGE,
            }:
                raise SensoryIntelligenceError(
                    f"Visual evidence cannot support sensory cue type '{cue.type.value}'."
                )
            if cue.type == SensoryCueType.COOKING_CHANGE and len(set(cue.evidence.frame_ids)) < 2:
                raise SensoryIntelligenceError(
                    f"Visual cooking-change cue at index {index} must cite at least two frames."
                )
            evidence = " ".join(visual_text[item] for item in cue.evidence.frame_ids)
            if not _contains_phrase(evidence, cue.description):
                raise SensoryIntelligenceError(
                    f"Visual cue at index {index} is not stated in its cited observation."
                )
            if cue.original_expression is not None:
                raise SensoryIntelligenceError(
                    f"Visual cue at index {index} cannot claim an original spoken expression."
                )
        else:
            if cue.evidence.frame_ids or not cue.evidence.segment_ids:
                raise SensoryIntelligenceError(
                    f"Transcript cue at index {index} must cite segments and cannot cite frames."
                )
            _require_original_expression(
                cue.original_expression, cue.evidence.segment_ids, segment_text,
                "sensory cue", index,
            )
        cues.append(cue)
    return cues


def _validate_tips(
    records: list[Any],
    segment_text: dict[str, str],
    visual_text: dict[str, str],
    frame_ids: set[str],
) -> list[TraditionalCookingTip]:
    tips: list[TraditionalCookingTip] = []
    for index, record in enumerate(records):
        try:
            tip = TraditionalCookingTip.model_validate(record)
        except ValidationError as exc:
            raise SensoryIntelligenceError(
                f"Invalid traditional cooking tip at index {index}: {_validation_summary(exc)}"
            ) from None
        _validate_evidence_ids(tip.evidence.segment_ids, set(segment_text), "segment", index)
        _validate_evidence_ids(tip.evidence.frame_ids, frame_ids, "frame", index)
        if tip.source_type == SourceType.VISUAL:
            if tip.evidence.segment_ids or not tip.evidence.frame_ids or tip.original_expression is not None:
                raise SensoryIntelligenceError(
                    f"Visual cooking tip at index {index} must cite frames and have no spoken expression."
                )
            cited_text = " ".join(visual_text[item] for item in tip.evidence.frame_ids)
            if not _contains_phrase(cited_text, tip.description):
                raise SensoryIntelligenceError(
                    f"Visual cooking tip at index {index} is not stated in its cited observation."
                )
        else:
            if tip.source_type != SourceType.EXPLICIT or tip.evidence.frame_ids:
                raise SensoryIntelligenceError(
                    f"Traditional cooking tip at index {index} must be explicit transcript knowledge."
                )
            _require_original_expression(
                tip.original_expression, tip.evidence.segment_ids, segment_text,
                "traditional cooking tip", index,
            )
        tips.append(tip)
    return tips


def _validate_uncertainties(records: list[Any]) -> list[Uncertainty]:
    uncertainties: list[Uncertainty] = []
    for index, record in enumerate(records):
        try:
            uncertainties.append(Uncertainty.model_validate(record))
        except ValidationError as exc:
            raise SensoryIntelligenceError(
                f"Invalid sensory uncertainty at index {index}: {_validation_summary(exc)}"
            ) from None
    return uncertainties


def _ensure_ambiguities_flagged(
    cues: list[SensoryCue], uncertainties: list[Uncertainty]
) -> None:
    for index, cue in enumerate(cues):
        if cue.needs_confirmation or cue.confidence.value == "low":
            uncertainties.append(Uncertainty(
                description=f"Sensory cue {index + 1} has uncertain meaning or interpretation.",
                affected_field="sensory_cues",
            ))


def _require_original_expression(
    expression: str | None,
    ids: list[str],
    source_text: dict[str, str],
    label: str,
    index: int,
) -> None:
    if not expression or not expression.strip():
        raise SensoryIntelligenceError(
            f"Transcript {label} at index {index} must preserve its original expression."
        )
    if not any(_contains_phrase(source_text[item], expression) for item in ids):
        raise SensoryIntelligenceError(
            f"Original expression for {label} at index {index} is absent from cited evidence."
        )


def _validate_evidence_ids(
    cited: list[str], valid: set[str], kind: str, index: int
) -> None:
    unknown = sorted(set(cited) - valid)
    if unknown:
        raise SensoryIntelligenceError(
            f"Evidence for item {index} references unknown {kind} ID(s): {', '.join(unknown)}."
        )


def _deduplicate_cues(cues: list[SensoryCue]) -> list[SensoryCue]:
    result: list[SensoryCue] = []
    by_key: dict[tuple[str, str, str, str], SensoryCue] = {}
    for cue in cues:
        key = (cue.type.value, _normalize(cue.description), cue.source_type.value,
               _normalize(cue.original_expression or ""))
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = cue
            result.append(cue)
        else:
            _merge_evidence(existing, cue)
            existing.confidence = _lower_confidence(existing.confidence, cue.confidence)
            existing.needs_confirmation = existing.needs_confirmation or cue.needs_confirmation
    return result


def _deduplicate_tips(tips: list[TraditionalCookingTip]) -> list[TraditionalCookingTip]:
    result: list[TraditionalCookingTip] = []
    by_key: dict[tuple[str, str, str], TraditionalCookingTip] = {}
    for tip in tips:
        key = (_normalize(tip.description), tip.source_type.value,
               _normalize(tip.original_expression or ""))
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = tip
            result.append(tip)
        else:
            _merge_evidence(existing, tip)
            existing.confidence = _lower_confidence(existing.confidence, tip.confidence)
            existing.needs_confirmation = getattr(existing, "needs_confirmation", False) or getattr(tip, "needs_confirmation", False)
    return result


def _merge_evidence(target: Any, incoming: Any) -> None:
    target.segment_ids = list(dict.fromkeys(target.segment_ids + incoming.segment_ids))
    target.frame_ids = list(dict.fromkeys(target.frame_ids + incoming.frame_ids))


def _lower_confidence(first: Confidence, second: Confidence) -> Confidence:
    rank = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}
    return min((first, second), key=rank.__getitem__)


def _contains_phrase(source: str, phrase: str) -> bool:
    return _normalize(phrase) in _normalize(source)


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _join_unique(first: str | None, second: str | None) -> str | None:
    if not first:
        return second
    if not second or _normalize(second) in _normalize(first):
        return first
    return f"{first}; {second}"


def _validation_summary(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in error.errors(include_input=False)
    )


__all__ = [
    "SensoryIntelligenceError",
    "SensoryKnowledgeResult",
    "SYSTEM_PROMPT",
    "extract_sensory_knowledge",
]
