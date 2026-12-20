"""Combine available modality outputs without resolving or inventing conflicts."""

from __future__ import annotations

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
        if isinstance(observations, list):
            for observation in observations:
                if not isinstance(observation, dict):
                    continue
                evidence.append(observation)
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
