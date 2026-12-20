"""Combine available modality outputs without resolving or inventing conflicts."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


def aggregate_recipe_evidence(
    assets: list[dict[str, Any]],
    transcription_jobs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    evidence: list[dict[str, Any]] = []
    languages: list[str] = []
    warnings: list[str] = []
    successful_modalities: set[str] = set()
    source_media = [asset["sample_id"] for asset in assets]

    for asset in assets:
        sample_id = asset["sample_id"]
        metadata = asset.get("processing_metadata") or {}
        transcription_id = metadata.get("transcription_job_id")
        if transcription_id:
            job = transcription_jobs.get(transcription_id)
            if job and job.get("status") == "completed" and isinstance(job.get("transcript"), dict):
                transcript = job["transcript"]
                successful_modalities.add("audio")
                for warning in transcript.get("warnings", []):
                    if isinstance(warning, str):
                        warnings.append(f"audio_warning:{sample_id}:{warning}")
                for language in transcript.get("detected_languages", []):
                    if isinstance(language, str) and language not in languages:
                        languages.append(language)
                segments = transcript.get("segments") or []
                if segments:
                    for index, segment in enumerate(segments):
                        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
                            continue
                        evidence.append({
                            "evidence_id": f"{sample_id}:transcript:{index}",
                            "evidence_type": "transcript_segment",
                            "sample_id": sample_id,
                            "text": segment["text"],
                            "timestamp_seconds": segment.get("start_seconds"),
                            "end_seconds": segment.get("end_seconds"),
                            "language": transcript.get("source_language"),
                            "confidence": "medium" if not segment.get("uncertain") else "low",
                        })
                elif isinstance(transcript.get("text"), str) and transcript["text"].strip():
                    evidence.append({
                        "evidence_id": f"{sample_id}:transcript:full",
                        "evidence_type": "transcript_text",
                        "sample_id": sample_id,
                        "text": transcript["text"],
                        "timestamp_seconds": None,
                        "language": transcript.get("source_language"),
                        "confidence": "low",
                    })
            elif job and job.get("status") == "failed":
                warnings.append(f"audio_transcription_failed:{sample_id}")

        observations = metadata.get("visual_observations", [])
        observation_evidence_ids: set[str] = set()
        if isinstance(observations, list):
            for observation in observations:
                if not isinstance(observation, dict):
                    continue
                evidence.append(observation)
                evidence_id = observation.get("evidence_id")
                if isinstance(evidence_id, str):
                    observation_evidence_ids.add(evidence_id)
                successful_modalities.add("visual")

        # Ingredient recognition is independent from visual observation analysis.
        # When Qwen recognized ingredients on a frame with no visual observations,
        # retain the real recognition output as its own evidence record. Reuse the
        # original app frame ID encoded in the canonical frame reference.
        ingredient_evidence = _visual_ingredient_evidence(
            sample_id,
            metadata.get("visual_ingredients", []),
            metadata.get("frames", []),
            observation_evidence_ids,
            asset.get("media_type"),
        )
        evidence.extend(ingredient_evidence)
        if ingredient_evidence:
            successful_modalities.add("visual")
        visual_status = metadata.get("visual_status")
        frame_extraction_status = metadata.get("frame_extraction_status")
        if frame_extraction_status == "failed":
            details = metadata.get("visual_warnings", [])
            failure = next((item for item in details if isinstance(item, str)), "frame_extraction_failed")
            warnings.append(f"frame_extraction_failed:{sample_id}:{failure}")
        elif visual_status in {"provider_disabled", "failed"}:
            warnings.append(f"visual_analysis_{visual_status}:{sample_id}")
        recognition_status = metadata.get("recognition_status")
        if recognition_status in {"failed", "partial"}:
            for warning in metadata.get("recognition_warnings", []):
                if isinstance(warning, str):
                    warnings.append(f"visual_recognition:{sample_id}:{warning}")
            if not metadata.get("recognition_warnings"):
                warnings.append(f"visual_recognition_{recognition_status}:{sample_id}")
        if visual_status == "partial":
            warnings.append(f"visual_analysis_partial:{sample_id}")
            for warning in metadata.get("visual_warnings", []):
                if isinstance(warning, str):
                    warnings.append(f"visual_analysis:{sample_id}:{warning}")

    # Do not collapse conflicting observations; keep the originals and state that
    # comparisons require human review.
    observations_by_label: dict[str, set[str]] = {}
    for item in evidence:
        if item.get("evidence_type") == "visual_observation":
            key = str(item.get("label", "")).casefold()
            description = str(item.get("description", "")).casefold()
            observations_by_label.setdefault(key, set()).add(description)
    if any(len(descriptions) > 1 for descriptions in observations_by_label.values()):
        warnings.append("visual_evidence_conflicts_require_review")

    # Stable exact deduplication only. Similar phrases from separate witnesses are
    # intentionally retained as independent source evidence.
    seen = set()
    unique_evidence = []
    for item in evidence:
        fingerprint = (
            item.get("evidence_id"), item.get("evidence_type"), item.get("sample_id"),
            item.get("timestamp_seconds"), item.get("text"), item.get("description"),
        )
        if fingerprint not in seen:
            seen.add(fingerprint)
            unique_evidence.append(item)
    return {
        "evidence": unique_evidence,
        "languages_detected": languages,
        "source_media": source_media,
        "warnings": list(dict.fromkeys(warnings)),
        "successful_modalities": sorted(successful_modalities),
    }


def _visual_ingredient_evidence(
    sample_id: str,
    ingredients: Any,
    frames: Any,
    existing_observation_ids: set[str],
    media_type: Any,
) -> list[dict[str, Any]]:
    if not isinstance(ingredients, list):
        return []
    timestamps: dict[str, float] = {}
    valid_app_frame_ids: set[str] = set()
    if isinstance(frames, list):
        for frame in frames:
            if not isinstance(frame, dict):
                continue
            frame_id = frame.get("frame_id")
            timestamp = frame.get("timestamp_seconds")
            if isinstance(frame_id, str) and isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool):
                timestamps[f"{sample_id}:frame:{frame_id}"] = float(timestamp)
                valid_app_frame_ids.add(f"{sample_id}:frame:{frame_id}")
            elif isinstance(frame_id, str):
                valid_app_frame_ids.add(f"{sample_id}:frame:{frame_id}")
    if media_type == "image":
        valid_app_frame_ids.add(f"{sample_id}:image")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ingredient in ingredients:
        if not isinstance(ingredient, dict) or ingredient.get("source_type") != "visual":
            continue
        evidence_ref = ingredient.get("evidence")
        frame_ids = evidence_ref.get("frame_ids") if isinstance(evidence_ref, dict) else None
        if not isinstance(frame_ids, list):
            continue
        for canonical_id in frame_ids:
            if not isinstance(canonical_id, str) or not canonical_id.startswith("frame:"):
                continue
            app_evidence_id = canonical_id[len("frame:"):]
            if app_evidence_id not in valid_app_frame_ids or app_evidence_id in existing_observation_ids:
                continue
            grouped[app_evidence_id].append(ingredient)

    records: list[dict[str, Any]] = []
    for app_evidence_id, frame_ingredients in grouped.items():
        names = list(dict.fromkeys(
            item["name"] for item in frame_ingredients
            if isinstance(item.get("name"), str) and item["name"].strip()
        ))
        if not names:
            continue
        descriptions: list[str] = []
        for item in frame_ingredients:
            expression = item.get("original_expression")
            if isinstance(expression, str) and expression.strip() and expression not in descriptions:
                descriptions.append(expression)
            visual_descriptions = item.get("visual_descriptions", [])
            if isinstance(visual_descriptions, list):
                for description in visual_descriptions:
                    if isinstance(description, str) and description.strip() and description not in descriptions:
                        descriptions.append(description)
        confidence_rank = {"low": 0, "medium": 1, "high": 2}
        confidences = [
            item.get("confidence") for item in frame_ingredients
            if item.get("confidence") in confidence_rank
        ]
        record: dict[str, Any] = {
            "evidence_id": app_evidence_id,
            "evidence_type": "visual_ingredient_recognition",
            "sample_id": sample_id,
            "kind": "ingredient",
            "label": ", ".join(names),
        }
        if descriptions:
            record["description"] = "; ".join(descriptions)
        if confidences:
            record["confidence"] = min(confidences, key=confidence_rank.__getitem__)
        if app_evidence_id in timestamps:
            record["timestamp_seconds"] = timestamps[app_evidence_id]
        records.append(record)
    return records
