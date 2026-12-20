"""Bounded recipe-level orchestration across independent modality services."""

from __future__ import annotations

import logging
import re
from threading import Event, Thread
import time
from typing import Callable
from types import SimpleNamespace

from app.core.config import Settings, get_settings
from app.services.evidence_aggregation import aggregate_recipe_evidence
from AI.recipe_intelligence.qwen_client import QwenClient
from AI.recipe_intelligence.visual_recognition import recognize_visual_ingredients
from app.services.recipe_ai_adapter import adapt_recipe_evidence
from app.services.recipe_ai_pipeline import RecipeAIPipeline, RecipeAIPipelineInput
from app.services.recipe_ai_result_adapter import adapt_recipe_ai_result
from app.services.recipe_generation import get_recipe_generator
from app.services.recipe_repository import RecipeRepository
from app.services.transcription_repository import TranscriptionJobRepository
from app.services.visual_analysis import VisualAnalysisError, get_visual_analysis_provider
from app.services.visual_media import ImageProcessingService, VideoFrameExtractionService, VisualMediaError

logger = logging.getLogger(__name__)

_PIPELINE_DIAGNOSTIC_CODES = frozenset({
    "empty_evidence",
    "transcript_ingredient_extraction_failed",
    "ingredient_reconciliation_failed",
    "recipe_generation_failed",
    "qwen_rate_limited",
    "visual_provider_rate_limited",
    "final_evidence_validation_failed",
    "recipe_ai_result_adapter_failed",
    "invalid_segment_evidence",
    "invalid_segment_id",
    "duplicate_segment_id",
    "invalid_full_transcript",
    "invalid_visual_observation",
    "invalid_visual_ingredient",
    "invalid_transcript_ingredients",
    "invalid_reconciled_ingredients",
    "invalid_segment_id_set",
    "invalid_frame_id",
    "invalid_frame_id_set",
    "missing_ingredient_evidence",
    "unsupported_spoken_claim",
    "unsupported_ingredient_claim",
    "unsupported_cooking_tip",
    "unsupported_sensory_claim",
    "unsupported_duration_claim",
    "unsupported_heat_claim",
    "recipe_generation_skipped_no_evidence",
    "recipe_ai_pipeline_failed",
})
_SAFE_PIPELINE_FALLBACK_CODE = "recipe_ai_pipeline_failed"
_RATE_LIMIT_DIAGNOSTIC_KEYS = frozenset({
    "retry-after",
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-tokens",
    "provider_code",
    "provider_type",
})


class RecipeProcessingWorker:
    """One recipe job at a time; audio transcription remains on its existing worker."""

    def __init__(
        self,
        recipe_repository: RecipeRepository,
        transcription_repository: TranscriptionJobRepository,
        *,
        settings: Settings | None = None,
        poll_interval_seconds: float = 1.0,
        image_service_factory: Callable | None = None,
        video_service_factory: Callable | None = None,
        visual_provider_factory: Callable | None = None,
        recipe_generator_factory: Callable | None = None,
        recipe_ai_pipeline_factory: Callable | None = None,
        qwen_client_factory: Callable | None = None,
    ) -> None:
        if poll_interval_seconds <= 0:
            raise ValueError("Recipe worker polling interval must be positive")
        self.recipe_repository = recipe_repository
        self.transcription_repository = transcription_repository
        self.settings = settings or get_settings()
        self.poll_interval_seconds = poll_interval_seconds
        self.image_service_factory = image_service_factory or (lambda: ImageProcessingService(self.settings))
        self.video_service_factory = video_service_factory or (lambda: VideoFrameExtractionService(self.settings))
        self.visual_provider_factory = visual_provider_factory or (lambda: get_visual_analysis_provider(self.settings))
        self.recipe_generator_factory = recipe_generator_factory or (lambda: get_recipe_generator(self.settings))
        self.recipe_ai_pipeline_factory = recipe_ai_pipeline_factory or RecipeAIPipeline
        self.qwen_client_factory = qwen_client_factory or (
            lambda: QwenClient(api_key=self.settings.groq_api_key)
        )
        self._qwen_client = None
        self._stop_event = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run, name="andaaz-se-recipe-worker", daemon=True)
        self._thread.start()

    def stop(self) -> bool:
        self._stop_event.set()
        if self._thread is None:
            return True
        self._thread.join()
        return not self._thread.is_alive()

    def process_next_pending(self) -> bool:
        try:
            job = self.recipe_repository.claim_next_processing_job()
        except Exception:
            logger.warning("Recipe worker could not claim a job")
            return False
        if job is None:
            return False
        try:
            self._process(job)
        except Exception:
            # Raw exceptions can contain provider payloads, paths, or request data.
            self._fail_job(job["job_id"], "recipe_processing_failed", "Recipe processing failed unexpectedly")
        return True

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self.process_next_pending()
            self._stop_event.wait(self.poll_interval_seconds)

    def _process(self, job: dict) -> None:
        recipe_id, job_id = job["recipe_id"], job["job_id"]
        recipe = self.recipe_repository.get_recipe(recipe_id)
        if recipe is None or recipe.get("archived"):
            self._fail_job(job_id, "recipe_not_available", "Recipe is unavailable for processing")
            return
        assets = recipe["media_assets"]
        if not assets:
            self._fail_job(job_id, "recipe_has_no_media", "Recipe has no registered media assets")
            return

        transcriptions: dict[str, dict] = {}
        warnings: list[str] = []
        rate_limit_state: dict[str, object] = {"code": None, "provider_metadata": {}}
        media_failures = 0
        waiting_for_audio = False
        visual_ingredients: list = []
        visual_observations: list[dict] = []
        for asset in assets:
            try:
                if asset["media_type"] == "audio":
                    pending, failed = self._process_audio_asset(asset, job_id, transcriptions)
                    waiting_for_audio |= pending
                    media_failures += int(failed)
                elif asset["media_type"] == "video":
                    pending, failed, asset_warnings = self._process_video_asset(
                        asset, job_id, transcriptions, visual_ingredients, visual_observations,
                        rate_limit_state=rate_limit_state,
                    )
                    waiting_for_audio |= pending
                    media_failures += int(failed)
                    warnings.extend(asset_warnings)
                else:
                    failed, asset_warnings = self._process_image_asset(
                        asset, visual_ingredients, visual_observations,
                        rate_limit_state=rate_limit_state,
                    )
                    media_failures += int(failed)
                    warnings.extend(asset_warnings)
            except Exception:
                # One damaged or unavailable modality must not discard other evidence.
                media_failures += 1
                warnings.append(f"modality_processing_failed:{asset['sample_id']}")
                self.recipe_repository.update_asset(
                    asset["sample_id"], processing_status="failed",
                    error_code="modality_processing_failed",
                    error_message="This media asset could not be processed",
                )

        refreshed_recipe = self.recipe_repository.get_recipe(recipe_id)
        if refreshed_recipe is None:
            self._fail_job(job_id, "recipe_not_available", "Recipe is unavailable for processing")
            return
        assets = refreshed_recipe["media_assets"]
        aggregate = aggregate_recipe_evidence(assets, transcriptions)
        warnings.extend(aggregate["warnings"])
        if waiting_for_audio:
            partial_result = {
                "evidence": aggregate["evidence"],
                "generated_recipe": None,
                "warnings": list(dict.fromkeys(warnings)),
                "source_media": aggregate["source_media"],
            }
            if rate_limit_state.get("code"):
                rate_code = rate_limit_state["code"]
                partial_result["pipeline_diagnostics"] = {
                    "stage": "visual_ingredient_recognition" if rate_code == "qwen_rate_limited" else "visual_analysis",
                    "recipe_generation_attempted": False,
                    "recipe_generation_status": "not_attempted",
                    "sensory_extraction_status": "not_reached",
                    "error_code": rate_code,
                    "error_message": _safe_pipeline_error_message(rate_code),
                    "provider_metadata": rate_limit_state["provider_metadata"],
                }
                self.recipe_repository.update_processing_job(
                    job_id, status="partially_completed", stage="partial", result=partial_result
                )
            else:
                self.recipe_repository.update_processing_job(
                    job_id, status="pending", stage="awaiting_transcription", result=partial_result
                )
            return

        generated = None
        pipeline_diagnostics = {
            "stage": "not_started",
            "recipe_generation_attempted": False,
            "recipe_generation_status": "not_attempted",
            "sensory_extraction_status": "not_reached",
            "error_code": None,
            "error_message": None,
            "provider_metadata": {},
        }
        rate_limit_code = next((code for code in (
            "qwen_rate_limited", "visual_provider_rate_limited"
        ) if code in warnings), None)
        if aggregate["evidence"] and rate_limit_code:
            message = _safe_pipeline_error_message(rate_limit_code)
            pipeline_diagnostics.update({
                "stage": "visual_ingredient_recognition" if rate_limit_code == "qwen_rate_limited" else "visual_analysis",
                "recipe_generation_attempted": False,
                "recipe_generation_status": "not_attempted",
                "error_code": rate_limit_code,
                "error_message": message,
                "provider_metadata": rate_limit_state["provider_metadata"],
            })
        elif aggregate["evidence"]:
            stage = "evidence_adaptation"
            try:
                pipeline_diagnostics["stage"] = "evidence_adaptation"
                canonical = adapt_recipe_evidence(aggregate)
                pipeline_input = RecipeAIPipelineInput(
                    transcript_segments=canonical.transcript_segments,
                    full_transcripts=canonical.full_transcripts,
                    visual_observations=canonical.visual_observations,
                    visual_ingredients=tuple(visual_ingredients),
                    segment_ids=canonical.segment_ids,
                    frame_ids=canonical.frame_ids,
                    transcript_text=canonical.transcript_text,
                )
                stage = "pipeline_setup"
                pipeline = self.recipe_ai_pipeline_factory()
                qwen_client = self._get_qwen_client()
                stage = "pipeline_execution"
                pipeline_output = pipeline.run(pipeline_input, qwen_client=qwen_client)
            except Exception as exc:
                code = _sanitize_pipeline_diagnostic_code(getattr(exc, "code", None))
                explicit_stage = getattr(exc, "stage", None)
                stage = explicit_stage if isinstance(explicit_stage, str) else stage
                generation_attempted = stage in {
                    "recipe_generation_failed", "final_evidence_validation_failed"
                }
                pipeline_diagnostics.update({
                    "stage": stage,
                    "recipe_generation_attempted": generation_attempted,
                    "recipe_generation_status": "failed" if stage == "recipe_generation_failed" else (
                        "succeeded" if generation_attempted else "not_attempted"
                    ),
                    "error_code": code,
                    "error_message": _safe_pipeline_error_message(code),
                    "sensory_extraction_status": (
                        "failed" if stage == "sensory_extraction_failed"
                        or "sensory_extraction_failed" in warnings else "unknown"
                    ),
                })
                warnings.append(code)
                if stage == "sensory_extraction_failed":
                    warnings.append("sensory_extraction_failed")
                if code == "qwen_rate_limited":
                    safe_metadata = _sanitize_rate_limit_metadata(
                        getattr(exc, "provider_metadata", {})
                    )
                    pipeline_diagnostics["provider_metadata"] = safe_metadata
                    warnings.extend(_provider_metadata_warnings(safe_metadata))
            else:
                pipeline_diagnostics.update({
                    "stage": getattr(pipeline_output, "stage", "final_evidence_validation"),
                    "recipe_generation_attempted": True,
                    "recipe_generation_status": "succeeded",
                    "sensory_extraction_status": (
                        "failed" if "sensory_extraction_failed" in getattr(pipeline_output, "warnings", ()) else "completed"
                    ),
                })
                try:
                    generated = adapt_recipe_ai_result(
                        pipeline_output,
                        recipe_id=recipe_id,
                        evidence=aggregate["evidence"],
                        source_media=aggregate["source_media"],
                        languages_detected=aggregate["languages_detected"],
                    ).model_dump(mode="json")
                except Exception as exc:
                    code = _sanitize_pipeline_diagnostic_code(
                        getattr(exc, "code", "recipe_ai_result_adapter_failed")
                    )
                    pipeline_diagnostics.update({
                        "stage": "result_adapter",
                        "recipe_generation_attempted": True,
                        "recipe_generation_status": "succeeded",
                        "error_code": code,
                        "error_message": _safe_pipeline_error_message(code),
                    })
                    warnings.append(code)
        else:
            warnings.append("recipe_generation_skipped_no_evidence")
            pipeline_diagnostics.update({
                "stage": "evidence_check",
                "error_code": "recipe_generation_skipped_no_evidence",
                "error_message": "Recipe generation was skipped because no usable evidence was available.",
            })

        if not aggregate["successful_modalities"] and media_failures >= len(assets):
            status = "failed"
            error_code = "all_modalities_failed"
            error_message = "No media modality could be processed"
        elif generated is not None and media_failures == 0 and not warnings:
            status, error_code, error_message = "completed", None, None
        else:
            status, error_code, error_message = "partially_completed", None, None
        result = {
            "evidence": aggregate["evidence"],
            "generated_recipe": generated,
            "languages_detected": aggregate["languages_detected"],
            "source_media": aggregate["source_media"],
            "warnings": list(dict.fromkeys(warnings)),
            "successful_modalities": aggregate["successful_modalities"],
            "pipeline_diagnostics": pipeline_diagnostics,
        }
        self.recipe_repository.update_processing_job(
            job_id,
            status=status,
            stage="completed" if status == "completed" else ("failed" if status == "failed" else "partial"),
            result=result,
            error_code=error_code,
            error_message=error_message,
        )

    def _process_audio_asset(self, asset: dict, recipe_job_id: str, transcriptions: dict[str, dict]) -> tuple[bool, bool]:
        transcription = self._get_or_create_transcription(asset, recipe_job_id)
        if transcription is None:
            return False, True
        job_id = transcription["transcription_id"]
        transcriptions[job_id] = transcription
        if transcription["status"] in {"pending", "processing"}:
            self.recipe_repository.update_asset(
                asset["sample_id"], processing_status="processing",
                processing_metadata={"transcription_job_id": job_id, "transcription_recipe_job_id": recipe_job_id},
            )
            return True, False
        if transcription["status"] == "completed":
            self.recipe_repository.update_asset(
                asset["sample_id"], integrity_status="verified", processing_status="completed",
                error_code=None, error_message=None,
                processing_metadata={"transcription_job_id": job_id, "transcription_recipe_job_id": recipe_job_id},
            )
            return False, False
        self.recipe_repository.update_asset(
            asset["sample_id"], integrity_status="failed", processing_status="failed",
            error_code=transcription.get("error_code"),
            error_message=transcription.get("error_message"),
            processing_metadata={"transcription_job_id": job_id, "transcription_recipe_job_id": recipe_job_id},
        )
        return False, True

    def _process_video_asset(
        self, asset: dict, recipe_job_id: str, transcriptions: dict[str, dict],
        visual_ingredients: list | None = None, visual_observations: list[dict] | None = None,
        *, rate_limit_state: dict[str, object] | None = None,
    ):
        if rate_limit_state is None:
            rate_limit_state = {"code": None, "provider_metadata": {}}
        metadata = asset.get("processing_metadata") or {}
        warnings: list[str] = []
        failed = False
        visual_provider_enabled = self.settings.visual_analysis_provider != "none"
        should_prepare_video = (
            not metadata.get("video_inspected")
            or metadata.get("video_preparation_status") == "failed"
            or metadata.get("frame_extraction_status") == "failed"
            or metadata.get("visual_status") == "failed"
            or metadata.get("recognition_status") == "failed"
            or (metadata.get("visual_status") == "provider_disabled" and visual_provider_enabled)
        )
        if should_prepare_video:
            try:
                with self.video_service_factory().prepare_video(asset["object_key"]) as video:
                    video_info = {
                        "video_inspected": True,
                        "video_preparation_status": "completed",
                        "frame_extraction_status": "completed",
                        "frame_extraction_diagnostics": [],
                        "duration_seconds": video.duration_seconds,
                        "width": video.width,
                        "height": video.height,
                        "frame_rate": video.frame_rate,
                        "video_codec": video.video_codec,
                        "has_audio": video.has_audio,
                        "frame_count": len(video.frames),
                        "frames": [
                            {
                                "frame_id": frame.frame_id,
                                "timestamp_seconds": frame.timestamp_seconds,
                                "extraction_method": frame.extraction_method,
                            }
                            for frame in video.frames
                        ],
                    }
                    provider_already_limited = rate_limit_state.get("code") in {
                        "qwen_rate_limited", "visual_provider_rate_limited"
                    }
                    if provider_already_limited:
                        observations, visual_status, frame_errors = [], "not_attempted", []
                    else:
                        observations, visual_status, frame_errors = self._analyze_frames(
                            asset, video.frames, rate_limit_state=rate_limit_state
                        )
                    recognized = []
                    recognition_errors = []
                    recognition_successes = 0
                    visual_rate_limited = provider_already_limited or "visual_provider_rate_limited" in frame_errors
                    if self.settings.visual_analysis_provider != "none" and not visual_rate_limited:
                        for frame in video.frames:
                            app_id = f"{asset['sample_id']}:frame:{frame.frame_id}"
                            canonical_id = f"frame:{app_id}"
                            try:
                                recognized.extend(recognize_visual_ingredients([
                                    SimpleNamespace(frame_id=canonical_id, path=frame.path)
                                ], qwen_client=self._get_qwen_client()))
                                recognition_successes += 1
                            except Exception as exc:
                                code = getattr(exc, "code", None)
                                if code == "qwen_rate_limited":
                                    _record_rate_limit(
                                        rate_limit_state, code,
                                        getattr(exc, "provider_metadata", {}),
                                    )
                                    recognition_errors.append("qwen_rate_limited")
                                    warnings.extend(_provider_metadata_warnings(
                                        rate_limit_state["provider_metadata"]
                                    ))
                                    break
                                recognition_errors.append("visual_ingredient_recognition_failed")
                    if visual_ingredients is not None:
                        visual_ingredients.extend(recognized)
                    if visual_observations is not None:
                        visual_observations.extend(observations)
                    frame_errors.extend(recognition_errors)
                    if recognition_errors and visual_status == "completed":
                        visual_status = "partial"
                    recognition_status = (
                        "provider_disabled" if self.settings.visual_analysis_provider == "none"
                        else "not_attempted" if visual_rate_limited
                        else "failed" if recognition_errors and not recognition_successes
                        else "partial" if recognition_errors
                        else "completed"
                    )
                    failed = failed or bool(recognition_errors) or any(
                        error != "visual_analysis_provider_disabled" for error in frame_errors
                    )
                    video_info["visual_ingredients"] = [item.model_dump(mode="json") for item in recognized]
                    video_info.update({
                        "visual_observations": observations,
                        "visual_status": visual_status,
                        "visual_warnings": list(dict.fromkeys(frame_errors)),
                        "recognition_status": recognition_status,
                        "recognition_warnings": list(dict.fromkeys(recognition_errors)),
                    })
                    warnings.extend(video.warnings)
                    warnings.extend(frame_errors)
                    has_audio = video.has_audio
                self.recipe_repository.update_asset(
                    asset["sample_id"], integrity_status="verified",
                    processing_metadata=video_info,
                    error_code=None,
                    error_message=None,
                )
                metadata.update(video_info)
            except VisualMediaError as exc:
                failed = True
                warnings.append(exc.code)
                self.recipe_repository.update_asset(
                    asset["sample_id"], integrity_status="failed", processing_status="partial",
                    error_code=exc.code, error_message=exc.message,
                    processing_metadata={
                        "video_inspected": True,
                        "video_preparation_status": "failed",
                        "frame_extraction_status": "failed" if exc.code == "no_video_frames" else "not_attempted",
                        "visual_status": "not_attempted",
                        "visual_warnings": [exc.code], "recognition_status": "not_attempted",
                        "frame_extraction_diagnostics": list(exc.diagnostics),
                    },
                )
                # Preserve the independent audio path even when frame inspection fails.
                has_audio = True
            except Exception:
                failed = True
                warnings.append("video_visual_processing_failed")
                self.recipe_repository.update_asset(
                    asset["sample_id"], integrity_status="unverified", processing_status="partial",
                    error_code="video_visual_processing_failed",
                    error_message="Video visual processing failed",
                    processing_metadata={
                        "video_inspected": True, "video_preparation_status": "failed",
                        "frame_extraction_status": "not_attempted",
                        "visual_status": "not_attempted",
                        "visual_warnings": ["video_visual_processing_failed"],
                        "recognition_status": "not_attempted",
                    },
                )
                has_audio = True
        else:
            has_audio = bool(metadata.get("has_audio"))
            warnings.extend(metadata.get("visual_warnings", []))
            warnings.extend(metadata.get("recognition_warnings", []))
            if metadata.get("recognition_status") in {"failed", "partial"}:
                failed = True
            if visual_ingredients is not None:
                from AI.recipe_intelligence.schemas import Ingredient
                for item in metadata.get("visual_ingredients", []):
                    visual_ingredients.append(Ingredient.model_validate(item))
            if visual_observations is not None:
                visual_observations.extend(metadata.get("visual_observations", []))

        pending = False
        if has_audio:
            transcription = self._get_or_create_transcription(asset, recipe_job_id)
            if transcription is None:
                failed = True
            else:
                transcriptions[transcription["transcription_id"]] = transcription
                if transcription["status"] in {"pending", "processing"}:
                    pending = True
                    self.recipe_repository.update_asset(
                        asset["sample_id"], processing_status="processing",
                        processing_metadata={
                            "transcription_job_id": transcription["transcription_id"],
                            "transcription_recipe_job_id": recipe_job_id,
                            "audio_status": "processing",
                        },
                    )
                elif transcription["status"] == "completed":
                    self.recipe_repository.update_asset(
                        asset["sample_id"],
                        processing_status=(
                            "partial" if metadata.get("visual_status") in {"failed", "partial"}
                            or metadata.get("recognition_status") in {"failed", "partial"}
                            else "completed"
                        ),
                        processing_metadata={"audio_status": "completed"},
                    )
                else:
                    failed = True
                    warnings.append(f"video_audio_transcription_failed:{asset['sample_id']}")
                    self.recipe_repository.update_asset(
                        asset["sample_id"], processing_status="partial",
                        error_code=transcription.get("error_code"),
                        error_message=transcription.get("error_message"),
                        processing_metadata={"audio_status": "failed"},
                    )
        else:
            self.recipe_repository.update_asset(
                asset["sample_id"], processing_status="completed",
                processing_metadata={"audio_status": "skipped_silent_video"},
            )
        return pending, failed, warnings

    def _process_image_asset(
        self, asset: dict, visual_ingredients: list | None = None,
        visual_observations: list[dict] | None = None,
        *, rate_limit_state: dict[str, object] | None = None,
    ) -> tuple[bool, list[str]]:
        if rate_limit_state is None:
            rate_limit_state = {"code": None, "provider_metadata": {}}
        metadata = asset.get("processing_metadata") or {}
        if metadata.get("image_validated") and (
            metadata.get("visual_status") == "completed"
            and metadata.get("recognition_status", "completed") == "completed"
            or (metadata.get("visual_status") == "provider_disabled" and self.settings.visual_analysis_provider == "none")
        ):
            if visual_ingredients is not None:
                from AI.recipe_intelligence.schemas import Ingredient
                for item in metadata.get("visual_ingredients", []):
                    visual_ingredients.append(Ingredient.model_validate(item))
            if visual_observations is not None:
                visual_observations.extend(metadata.get("visual_observations", []))
            cached_warnings = list(metadata.get("recognition_warnings", []))
            if metadata.get("visual_status") == "provider_disabled":
                cached_warnings.append("visual_analysis_provider_disabled")
            return metadata.get("recognition_status") in {"failed", "partial"}, cached_warnings
        if rate_limit_state.get("code") in {"qwen_rate_limited", "visual_provider_rate_limited"}:
            return False, []
        try:
            with self.image_service_factory().prepare_image(asset) as image:
                provider = self.visual_provider_factory()
                if provider is None:
                    observations, visual_status = [], "provider_disabled"
                    recognized = []
                    recognition_failed = False
                    recognition_rate_limited = False
                    recognition_provider_metadata = {}
                else:
                    observations = provider.analyze(
                        image.path,
                        sample_id=asset["sample_id"],
                        evidence_id=f"{asset['sample_id']}:image",
                    )
                    visual_status = "completed"
                    recognition_provider_metadata = {}
                    try:
                        recognized = recognize_visual_ingredients([
                            SimpleNamespace(frame_id=f"frame:{asset['sample_id']}:image", path=image.path)
                        ], qwen_client=self._get_qwen_client())
                    except Exception as exc:
                        recognized = []
                        recognition_failed = True
                        recognition_rate_limited = getattr(exc, "code", None) == "qwen_rate_limited"
                        recognition_provider_metadata = getattr(exc, "provider_metadata", {})
                        if recognition_rate_limited:
                            _record_rate_limit(rate_limit_state, "qwen_rate_limited", recognition_provider_metadata)
                    else:
                        recognition_failed = False
                        recognition_rate_limited = False
                recognition_status = (
                    "provider_disabled" if provider is None
                    else "failed" if recognition_failed
                    else "completed"
                )
                if visual_ingredients is not None:
                    visual_ingredients.extend(recognized)
                if visual_observations is not None:
                    visual_observations.extend(observations)
                self.recipe_repository.update_asset(
                    asset["sample_id"], integrity_status="verified",
                    processing_status="partial" if recognition_failed else "completed",
                    error_code=(
                        "qwen_rate_limited" if recognition_rate_limited else
                        "visual_ingredient_recognition_failed" if recognition_failed else None
                    ),
                    error_message=("Visual ingredient recognition failed" if recognition_failed else None),
                    processing_metadata={
                        "image_validated": True,
                        "width": image.width,
                        "height": image.height,
                        "visual_status": visual_status,
                        "recognition_status": recognition_status,
                        "recognition_warnings": (
                            ["qwen_rate_limited" if recognition_rate_limited else "visual_ingredient_recognition_failed"]
                            if recognition_failed else []
                        ),
                        "visual_observations": observations,
                        "visual_ingredients": [item.model_dump(mode="json") for item in recognized],
                    },
                )
            result_warnings = ["visual_analysis_provider_disabled"] if visual_status == "provider_disabled" else []
            if recognition_failed:
                result_warnings.append("qwen_rate_limited" if recognition_rate_limited else "visual_ingredient_recognition_failed")
                if recognition_rate_limited:
                    result_warnings.extend(_provider_metadata_warnings(
                        rate_limit_state["provider_metadata"]
                    ))
            return bool(result_warnings and recognition_failed), result_warnings
        except VisualMediaError as exc:
            self.recipe_repository.update_asset(
                asset["sample_id"], integrity_status="failed", processing_status="failed",
                error_code=exc.code, error_message=exc.message,
                processing_metadata={"image_validated": True, "visual_status": "failed", "recognition_status": "not_attempted"},
            )
            return True, [exc.code]
        except VisualAnalysisError as exc:
            self.recipe_repository.update_asset(
                asset["sample_id"], integrity_status="verified", processing_status="partial",
                error_code=exc.code, error_message=exc.message,
                processing_metadata={"image_validated": True, "visual_status": "failed", "recognition_status": "not_attempted"},
            )
            result_warnings = [exc.code]
            if exc.code == "visual_provider_rate_limited":
                _record_rate_limit(rate_limit_state, exc.code, exc.provider_metadata)
                result_warnings.extend(_provider_metadata_warnings(rate_limit_state["provider_metadata"]))
            return True, result_warnings
        except Exception:
            self.recipe_repository.update_asset(
                asset["sample_id"], integrity_status="verified", processing_status="partial",
                error_code="visual_analysis_failed", error_message="Visual analysis failed",
                processing_metadata={"image_validated": True, "visual_status": "failed", "recognition_status": "not_attempted"},
            )
            return True, ["visual_analysis_failed"]

    def _analyze_frames(
        self, asset: dict, frames, *, rate_limit_state: dict[str, object] | None = None,
    ) -> tuple[list[dict], str, list[str]]:
        provider = self.visual_provider_factory()
        if provider is None:
            return [], "provider_disabled", ["visual_analysis_provider_disabled"]
        observations: list[dict] = []
        errors: list[str] = []
        for frame in frames:
            try:
                observations.extend(provider.analyze(
                    frame.path,
                    sample_id=asset["sample_id"],
                    evidence_id=f"{asset['sample_id']}:frame:{frame.frame_id}",
                    timestamp_seconds=frame.timestamp_seconds,
                ))
            except VisualAnalysisError as exc:
                errors.append(exc.code)
                if exc.code == "visual_provider_rate_limited":
                    if rate_limit_state is not None:
                        _record_rate_limit(rate_limit_state, exc.code, exc.provider_metadata)
                        errors.extend(_provider_metadata_warnings(rate_limit_state["provider_metadata"]))
                    else:
                        errors.extend(_provider_metadata_warnings(exc.provider_metadata))
                    break
            except Exception:
                errors.append("visual_analysis_failed")
        status = "completed" if not errors else ("partial" if observations else "failed")
        return observations, status, errors

    def _get_or_create_transcription(self, asset: dict, recipe_job_id: str) -> dict | None:
        metadata = asset.get("processing_metadata") or {}
        existing_id = metadata.get("transcription_job_id")
        existing_scope = metadata.get("transcription_recipe_job_id")
        transcription = self.transcription_repository.get(existing_id) if existing_id else None
        if transcription is not None and not (transcription.status == "failed" and existing_scope != recipe_job_id):
            return _transcription_dict(transcription)
        try:
            transcription = self.transcription_repository.get_active_for_source(asset["object_key"])
            if transcription is None:
                transcription, _ = self.transcription_repository.create_or_get_active(asset["object_key"], "auto")
            self.recipe_repository.update_asset(
                asset["sample_id"], processing_status="processing",
                processing_metadata={
                    "transcription_job_id": transcription.transcription_id,
                    "transcription_recipe_job_id": recipe_job_id,
                },
            )
            return _transcription_dict(transcription)
        except Exception:
            return None

    def _fail_job(self, job_id: str, code: str, message: str) -> None:
        try:
            self.recipe_repository.update_processing_job(
                job_id, status="failed", stage="failed", error_code=code, error_message=message
            )
            logger.warning("Recipe job %s failed with code %s", job_id, code)
        except Exception:
            logger.warning("Could not persist recipe job failure %s", job_id)

    def _get_qwen_client(self):
        if self._qwen_client is None:
            self._qwen_client = self.qwen_client_factory()
        return self._qwen_client


def _transcription_dict(job) -> dict:
    return {
        "transcription_id": job.transcription_id,
        "s3_key": job.s3_key,
        "language_hint": job.language_hint,
        "status": job.status,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "transcript": job.transcript,
    }


def _sanitize_rate_limit_metadata(metadata: object) -> dict[str, str]:
    """Allow only bounded provider identifiers and rate-limit header values."""
    if not isinstance(metadata, dict):
        return {}
    sanitized: dict[str, str] = {}
    for raw_key, raw_value in metadata.items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            continue
        key, value = raw_key.casefold(), raw_value.strip()
        if key not in _RATE_LIMIT_DIAGNOSTIC_KEYS or not value or len(value) > 48:
            continue
        if key in {"provider_code", "provider_type"}:
            valid = re.fullmatch(r"[A-Za-z0-9_.-]{1,48}", value) is not None
        elif key == "retry-after":
            valid = re.fullmatch(r"\d{1,8}", value) is not None
        elif key.endswith("-reset-requests") or key.endswith("-reset-tokens"):
            valid = re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h))+", value) is not None
        else:
            valid = re.fullmatch(r"\d{1,12}", value) is not None
        if valid:
            sanitized[key] = value
    return sanitized


def _record_rate_limit(
    state: dict[str, object], code: str, metadata: object,
) -> None:
    """Latch the first provider limit for this recipe job only."""
    if state.get("code") is None:
        state["code"] = code
        state["provider_metadata"] = _sanitize_rate_limit_metadata(metadata)


def _provider_metadata_warnings(metadata) -> list[str]:
    safe_metadata = _sanitize_rate_limit_metadata(metadata)
    return [f"groq_{key}:{value}" for key, value in sorted(safe_metadata.items())]


def _safe_pipeline_error_message(code: str) -> str:
    """Return fixed, non-sensitive text for persisted pipeline diagnostics."""
    messages = {
        "transcript_ingredient_extraction_failed": "Transcript ingredient extraction failed.",
        "ingredient_reconciliation_failed": "Ingredient reconciliation failed.",
        "recipe_generation_failed": "Recipe generation failed.",
        "qwen_rate_limited": "Groq rate limited a recipe AI request; processing was deferred.",
        "visual_provider_rate_limited": "Visual analysis was rate limited by the provider.",
        "final_evidence_validation_failed": "Final recipe evidence validation failed.",
        "recipe_ai_result_adapter_failed": "Generated recipe could not be mapped to the application schema.",
        "recipe_generation_skipped_no_evidence": "Recipe generation was skipped because no usable evidence was available.",
        "empty_evidence": "The pipeline received no usable evidence.",
    }
    return messages.get(code, "Recipe processing failed at a pipeline stage.")


def _sanitize_pipeline_diagnostic_code(value: object) -> str:
    if isinstance(value, str) and value in _PIPELINE_DIAGNOSTIC_CODES:
        return value
    return _SAFE_PIPELINE_FALLBACK_CODE
