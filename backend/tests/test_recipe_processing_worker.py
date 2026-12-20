from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings
from app.schemas.recipe import GeneratedRecipe, RecipeIngredient, RecipeStep
from app.services.audio_preparation import AudioChunk
from app.services.media import MediaValidationError
from app.services.recipe_processing_worker import RecipeProcessingWorker
import app.services.recipe_processing_worker as worker_module
from app.services.evidence_aggregation import aggregate_recipe_evidence
from AI.recipe_intelligence.schemas import RecipeResult
from AI.recipe_intelligence.sensory_intelligence import SensoryKnowledgeResult
from app.services.recipe_ai_pipeline import RecipeAIPipeline
from app.services.recipe_repository import RecipeRepository
from app.services.transcription_provider import ProviderTranscriptSegment, TranscriptionProviderResult
from app.services.transcription_repository import TranscriptionJobRepository
from app.services.transcription_worker import TranscriptionWorker
from app.services.visual_media import PreparedImage, PreparedVideo, VideoFrame, VisualMediaError
from AI.recipe_intelligence.ingredient_reconciliation import reconcile_ingredients
from AI.recipe_intelligence.schemas import Confidence, EvidenceReference, Ingredient, RecipeStatus, SourceType


class FakeImageService:
    @contextmanager
    def prepare_image(self, asset):
        yield PreparedImage(Path("prepared.jpg"), 640, 480, asset["content_type"])


class FakeVisualProvider:
    def analyze(self, image_path, *, sample_id, evidence_id, timestamp_seconds=None):
        return [{
            "evidence_id": evidence_id,
            "evidence_type": "visual_observation",
            "sample_id": sample_id,
            "kind": "ingredient",
            "label": "carrot",
            "description": "An orange vegetable is visible",
            "confidence": "medium",
            "timestamp_seconds": timestamp_seconds,
        }]


class FakeVideoService:
    def __init__(self, has_audio=False, failure=None):
        self.has_audio = has_audio
        self.failure = failure

    @contextmanager
    def prepare_video(self, key):
        if self.failure:
            raise self.failure
        yield PreparedVideo(
            local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
            frame_rate="30/1", video_codec="h264", has_audio=self.has_audio,
            frames=(VideoFrame("frame1", Path("frame.jpg"), 2.0, "periodic"),), warnings=(),
        )


class FakeMediaService:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path

    @contextmanager
    def prepare_media(self, key):
        chunk_path = self.tmp_path / "audio.flac"
        chunk_path.write_bytes(b"prepared flac")
        try:
            chunk = AudioChunk(1, chunk_path, 0, 8, 0, chunk_path.stat().st_size)
            yield SimpleNamespace(audio_chunks=(chunk,))
        finally:
            chunk_path.unlink(missing_ok=True)


class FakeTranscriptionProvider:
    def transcribe(self, chunks):
        return TranscriptionProviderResult(
            text="konchem uppu",
            segments=(ProviderTranscriptSegment(1.5, 2.3, "konchem uppu"),),
            source_language="te",
            detected_languages=("te", "en"),
            provider="groq",
            model="whisper-large-v3",
            processing_info={"chunk_count": 1, "timestamp_source": "provider_segments"},
        )


class FakeRecipeGenerator:
    def generate(self, recipe_id, recipe_name, evidence, source_media):
        evidence_id = evidence[0]["evidence_id"]
        return GeneratedRecipe(
            recipe_id=recipe_id,
            recipe_name=recipe_name,
            languages_detected=["te", "en"],
            ingredients=[RecipeIngredient(
                name="salt", quantity=None, unit=None, original_expression="konchem uppu",
                confidence="medium", evidence_ids=[evidence_id],
            )],
            steps=[RecipeStep(
                step_number=1, instruction="Add the spoken amount of salt.",
                original_language_text="konchem uppu", evidence_ids=[evidence_id], confidence="medium",
            )],
            missing_information=["exact quantity"],
            source_media=source_media,
            review_status="needs_review",
        )


class FakeQwenClient:
    def generate_with_image(self, *args, **kwargs):
        return '{"observations": []}'


def fake_pipeline_factory():
    def extract(text, segments, *, qwen_client=None):
        if not segments:
            return []
        return [{
            "name": "Salt", "original_expression": segments[0]["text"],
            "quantity": None, "unit": None, "quantity_type": "unspecified",
            "source_type": "explicit", "confidence": "medium",
            "evidence": {"segment_ids": [segments[0]["segment_id"]], "frame_ids": []},
        }]

    def generate(text, segments, ingredients, observations, *, qwen_client=None):
        return RecipeResult(
            recipe_id="internal", recipe_name="Test recipe", ingredients=ingredients,
            visual_observations=observations,
        )

    return RecipeAIPipeline(
        extract_ingredients_fn=extract,
        extract_sensory_fn=lambda *args, **kwargs: SensoryKnowledgeResult([], [], []),
        generate_recipe_fn=generate,
    )


def build_worker(tmp_path, recipe_repository, transcription_repository, **kwargs):
    settings = kwargs.pop("settings", Settings())
    kwargs.setdefault("recipe_ai_pipeline_factory", fake_pipeline_factory)
    kwargs.setdefault("qwen_client_factory", FakeQwenClient)
    return RecipeProcessingWorker(
        recipe_repository,
        transcription_repository,
        settings=settings,
        poll_interval_seconds=0.01,
        **kwargs,
    )


def register(recipe_repository, recipe_id, media_type, key, content_type):
    return recipe_repository.register_asset(
        recipe_id,
        media_type=media_type,
        original_filename=key.rsplit("/", 1)[-1],
        content_type=content_type,
        object_key=key,
        size_bytes=100,
    )


def _ready_audio_worker(tmp_path, *, pipeline_factory=None):
    repository = RecipeRepository(tmp_path / "worker-diagnostics.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "worker-diagnostics.sqlite3")
    recipe = repository.create_recipe("Worker diagnostics")
    asset = register(repository, recipe["recipe_id"], "audio", "uploads/diagnostics.wav", "audio/wav")
    transcription, _ = transcriptions.create_or_get_active(asset["object_key"])
    transcriptions.transition(transcription.transcription_id, "processing")
    transcriptions.transition(transcription.transcription_id, "completed", transcript={
        "text": "konchem uppu", "source_language": "te", "detected_languages": ["te"],
        "segments": [{"start_seconds": 0.5, "end_seconds": 1.0, "text": "konchem uppu"}],
    })
    repository.update_asset(
        asset["sample_id"], processing_metadata={"transcription_job_id": transcription.transcription_id},
    )
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])
    worker = build_worker(
        tmp_path,
        repository,
        transcriptions,
        recipe_ai_pipeline_factory=pipeline_factory or fake_pipeline_factory,
    )
    return worker, repository, recipe["recipe_id"], job["job_id"]


def test_audio_recipe_reuses_existing_transcription_worker_and_persists_evidence(tmp_path):
    recipe_repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription_repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = recipe_repository.create_recipe("Family curry")
    asset = register(recipe_repository, recipe["recipe_id"], "audio", "uploads/curry.wav", "audio/wav")
    recipe_repository.create_or_get_processing_job(recipe["recipe_id"])
    recipe_worker = build_worker(
        tmp_path, recipe_repository, transcription_repository,
        recipe_generator_factory=lambda: FakeRecipeGenerator(),
    )

    assert recipe_worker.process_next_pending()
    waiting_job = recipe_repository.get_recipe(recipe["recipe_id"])
    assert waiting_job["processing_status"] == "pending"

    transcription_worker = TranscriptionWorker(
        transcription_repository,
        media_service_factory=lambda: FakeMediaService(tmp_path),
        provider_factory=FakeTranscriptionProvider,
    )
    assert transcription_worker.process_next_pending()
    assert list(tmp_path.glob("audio.flac")) == []

    assert recipe_worker.process_next_pending()
    saved = recipe_repository.get_recipe(recipe["recipe_id"])
    assert saved["processing_status"] == "completed"
    assert saved["evidence"][0]["text"] == "konchem uppu"
    assert saved["evidence"][0]["timestamp_seconds"] == 1.5
    assert saved["generated_recipe"]["ingredients"][0]["quantity"] is None
    assert saved["media_assets"][0]["sample_id"] == asset["sample_id"]


def test_result_adapter_failure_is_persisted_as_sanitized_pipeline_diagnostic(tmp_path, monkeypatch):
    worker, repository, recipe_id, job_id = _ready_audio_worker(tmp_path)
    monkeypatch.setattr(
        worker_module, "adapt_recipe_ai_result",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("secret transcript and provider payload")),
    )
    assert worker.process_next_pending()
    saved = repository.get_recipe(recipe_id)
    job = repository.get_processing_job(job_id)
    assert saved["generated_recipe"] is None
    result = job["result"]
    diagnostics = result["pipeline_diagnostics"]
    assert diagnostics["stage"] == "result_adapter"
    assert diagnostics["recipe_generation_attempted"] is True
    assert diagnostics["recipe_generation_status"] == "succeeded"
    assert diagnostics["error_code"] == "recipe_ai_result_adapter_failed"
    assert "secret" not in diagnostics["error_message"]


def test_generation_failure_persists_attempted_failed_diagnostics(tmp_path):
    from AI.recipe_intelligence.recipe_generation import RecipeGenerationError

    def pipeline_factory():
        return RecipeAIPipeline(
            extract_ingredients_fn=lambda *_args, **_kwargs: [],
            extract_sensory_fn=lambda *_args, **_kwargs: SensoryKnowledgeResult([], [], []),
            generate_recipe_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                RecipeGenerationError("private generation response")
            ),
        )

    worker, repository, recipe_id, job_id = _ready_audio_worker(tmp_path, pipeline_factory=pipeline_factory)
    assert worker.process_next_pending()
    result = repository.get_processing_job(job_id)["result"]
    diagnostics = result["pipeline_diagnostics"]
    assert repository.get_recipe(recipe_id)["generated_recipe"] is None
    assert diagnostics["stage"] == "recipe_generation_failed"
    assert diagnostics["recipe_generation_attempted"] is True
    assert diagnostics["recipe_generation_status"] == "failed"
    assert diagnostics["error_code"] == "recipe_generation_failed"


def test_final_validation_failure_persists_generation_success(tmp_path):
    def pipeline_factory():
        return RecipeAIPipeline(
            extract_ingredients_fn=lambda *_args, **_kwargs: [],
            extract_sensory_fn=lambda *_args, **_kwargs: SensoryKnowledgeResult([], [], []),
            generate_recipe_fn=lambda *_args, **_kwargs: RecipeResult(
                recipe_id="internal", recipe_name="Test recipe", ingredients=[], visual_observations=[],
            ),
            validate_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("private validation detail")),
        )

    worker, repository, _recipe_id, job_id = _ready_audio_worker(tmp_path, pipeline_factory=pipeline_factory)
    assert worker.process_next_pending()
    diagnostics = repository.get_processing_job(job_id)["result"]["pipeline_diagnostics"]
    assert diagnostics["stage"] == "final_evidence_validation_failed"
    assert diagnostics["recipe_generation_attempted"] is True
    assert diagnostics["recipe_generation_status"] == "succeeded"
    assert diagnostics["error_code"] == "final_evidence_validation_failed"


def test_arbitrary_exception_code_is_replaced_in_diagnostics_and_warnings(tmp_path):
    from app.services.recipe_ai_pipeline import RecipeAIPipelineError

    class BadCodePipeline:
        def run(self, *_args, **_kwargs):
            raise RecipeAIPipelineError(
                "customer transcript and secret", "private error", stage="recipe_generation_failed"
            )

    worker, repository, _recipe_id, job_id = _ready_audio_worker(
        tmp_path, pipeline_factory=BadCodePipeline
    )
    # Attach the untrusted attribute independently to exercise the worker boundary.
    original_factory = worker.recipe_ai_pipeline_factory

    def factory_with_bad_code():
        pipeline = original_factory()
        error = RecipeAIPipelineError("private message", "private message", stage="recipe_generation_failed")
        error.code = "transcript secret https://signed.invalid/token"
        pipeline.run = lambda *_args, **_kwargs: (_ for _ in ()).throw(error)
        return pipeline

    worker.recipe_ai_pipeline_factory = factory_with_bad_code
    assert worker.process_next_pending()
    result = repository.get_processing_job(job_id)["result"]
    diagnostics = result["pipeline_diagnostics"]
    assert diagnostics["error_code"] == "recipe_ai_pipeline_failed"
    assert all("signed.invalid" not in warning and "transcript secret" not in warning for warning in result["warnings"])


def test_pipeline_setup_failure_is_not_labeled_as_evidence_adaptation(tmp_path):
    def broken_setup():
        raise RuntimeError("private setup detail")

    worker, repository, _recipe_id, job_id = _ready_audio_worker(
        tmp_path, pipeline_factory=broken_setup
    )
    assert worker.process_next_pending()
    diagnostics = repository.get_processing_job(job_id)["result"]["pipeline_diagnostics"]
    assert diagnostics["stage"] == "pipeline_setup"
    assert diagnostics["recipe_generation_attempted"] is False
    assert diagnostics["recipe_generation_status"] == "not_attempted"


def test_silent_video_is_processed_visually_without_transcription(tmp_path):
    recipe_repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription_repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = recipe_repository.create_recipe()
    register(recipe_repository, recipe["recipe_id"], "video", "uploads/silent.mp4", "video/mp4")
    recipe_repository.create_or_get_processing_job(recipe["recipe_id"])
    worker = build_worker(
        tmp_path, recipe_repository, transcription_repository,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=lambda: FakeVideoService(has_audio=False),
        visual_provider_factory=FakeVisualProvider,
    )

    worker.process_next_pending()

    saved = recipe_repository.get_recipe(recipe["recipe_id"])
    assert saved["processing_status"] == "partially_completed"
    assert saved["evidence"][0]["timestamp_seconds"] == 2
    assert transcription_repository.claim_next_pending() is None


def test_visual_failure_does_not_block_audio_transcription(tmp_path):
    recipe_repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription_repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = recipe_repository.create_recipe()
    register(recipe_repository, recipe["recipe_id"], "audio", "uploads/voice.wav", "audio/wav")
    register(recipe_repository, recipe["recipe_id"], "video", "uploads/bad-video.mp4", "video/mp4")
    recipe_repository.create_or_get_processing_job(recipe["recipe_id"])
    worker = build_worker(
        tmp_path, recipe_repository, transcription_repository,
        video_service_factory=lambda: FakeVideoService(failure=VisualMediaError("video_decode_failed", "Video decode failed")),
    )

    worker.process_next_pending()
    assert transcription_repository.claim_next_pending() is not None
    saved = recipe_repository.get_recipe(recipe["recipe_id"])
    assert saved["processing_status"] == "pending"


def test_image_only_with_visual_provider_disabled_is_provisional_not_fabricated(tmp_path):
    recipe_repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription_repository = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = recipe_repository.create_recipe()
    register(recipe_repository, recipe["recipe_id"], "image", "uploads/dish.jpg", "image/jpeg")
    recipe_repository.create_or_get_processing_job(recipe["recipe_id"])
    worker = build_worker(
        tmp_path, recipe_repository, transcription_repository,
        image_service_factory=FakeImageService,
        visual_provider_factory=lambda: None,
        recipe_generator_factory=lambda: None,
    )

    worker.process_next_pending()

    saved = recipe_repository.get_recipe(recipe["recipe_id"])
    assert saved["processing_status"] == "partially_completed"
    assert saved["generated_recipe"] is None
    assert saved["evidence"] == []
    assert "recipe_generation_provider_disabled" in saved["evidence"] or saved["media_assets"][0]["processing_metadata"]["visual_status"] == "provider_disabled"


def test_image_recognition_success_is_cached_and_reused(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "image", "uploads/ok.jpg", "image/jpeg")
    worker = build_worker(
        tmp_path, repository, transcription,
        image_service_factory=FakeImageService,
        visual_provider_factory=FakeVisualProvider,
        settings=Settings(visual_analysis_provider="groq"),
    )
    calls = []

    def recognize(frames, **kwargs):
        calls.append(frames[0].path)
        return []

    monkeypatch.setattr(worker_module, "recognize_visual_ingredients", recognize)
    worker._process_image_asset(asset)
    cached_asset = repository.get_recipe(recipe["recipe_id"])["media_assets"][0]
    worker._process_image_asset(cached_asset)
    assert len(calls) == 1
    assert cached_asset["processing_metadata"]["recognition_status"] == "completed"


def test_image_recognition_failure_is_persisted_and_retried(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = repository.create_recipe()
    register(repository, recipe["recipe_id"], "image", "uploads/fail.jpg", "image/jpeg")
    asset = repository.get_recipe(recipe["recipe_id"])["media_assets"][0]
    worker = build_worker(
        tmp_path, repository, transcription,
        image_service_factory=FakeImageService,
        visual_provider_factory=FakeVisualProvider,
        settings=Settings(visual_analysis_provider="groq"),
    )
    calls = []

    def fail(frames, **kwargs):
        calls.append(frames[0].path)
        raise RuntimeError("recognizer unavailable")

    monkeypatch.setattr(worker_module, "recognize_visual_ingredients", fail)
    failed, warnings = worker._process_image_asset(asset)
    cached_asset = repository.get_recipe(recipe["recipe_id"])["media_assets"][0]
    assert failed
    assert "visual_ingredient_recognition_failed" in warnings
    assert cached_asset["processing_metadata"]["recognition_status"] == "failed"

    failed_again, warnings_again = worker._process_image_asset(cached_asset)
    cached_again = repository.get_recipe(recipe["recipe_id"])["media_assets"][0]
    aggregate = aggregate_recipe_evidence([cached_again], {})
    assert failed_again
    assert "visual_ingredient_recognition_failed" in warnings_again
    assert any("visual_ingredient_recognition_failed" in item for item in aggregate["warnings"])
    assert len(calls) == 2


def test_video_partial_recognition_warning_survives_cached_reprocessing(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "jobs.sqlite3")
    transcription = TranscriptionJobRepository(tmp_path / "jobs.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/partial.mp4", "video/mp4")
    class TwoFrameVideoService:
        @contextmanager
        def prepare_video(self, key):
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=False,
                frames=(
                    VideoFrame("frame1", Path("frame1.jpg"), 2.0, "periodic"),
                    VideoFrame("frame2", Path("frame2.jpg"), 4.0, "periodic"),
                ), warnings=(),
            )

    worker = build_worker(
        tmp_path, repository, transcription,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=TwoFrameVideoService,
        visual_provider_factory=FakeVisualProvider,
    )
    recognition_calls = []

    def recognize(frames, **kwargs):
        recognition_calls.append(frames[0].frame_id)
        if frames[0].frame_id.endswith("frame2"):
            raise RuntimeError("one frame failed")
        return []

    monkeypatch.setattr(
        worker_module, "recognize_visual_ingredients", recognize,
    )
    pending, failed, warnings = worker._process_video_asset(asset, "job", {})
    cached_asset = repository.get_recipe(recipe["recipe_id"])["media_assets"][0]
    assert not pending and failed
    assert "visual_ingredient_recognition_failed" in warnings
    assert cached_asset["processing_metadata"]["recognition_status"] == "partial"
    assert all("temporary_path" not in frame for frame in cached_asset["processing_metadata"]["frames"])

    _, failed_again, restored_warnings = worker._process_video_asset(cached_asset, "job", {})
    aggregate = aggregate_recipe_evidence(
        [repository.get_recipe(recipe["recipe_id"])["media_assets"][0]], {}
    )
    assert failed_again
    assert "visual_ingredient_recognition_failed" in restored_warnings
    assert any("visual_ingredient_recognition_failed" in item for item in aggregate["warnings"])
    # The first frame succeeded and is skipped; only the failed second frame retries.
    assert len(recognition_calls) == 3


def _failed_frame_extraction_metadata():
    return {
        "video_inspected": True,
        "video_preparation_status": "failed",
        "frame_extraction_status": "failed",
        "visual_status": "not_attempted",
        "recognition_status": "not_attempted",
        "visual_warnings": ["no_video_frames"],
        "audio_status": "skipped_silent_video",
        "frame_extraction_diagnostics": [
            "periodic:exit_2880417800:Error splitting the argument list: Option not found"
        ],
    }


def test_failed_video_frame_extraction_retries_on_next_recipe_job_and_reaches_pipeline(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "video-retry.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "video-retry.sqlite3")
    recipe = repository.create_recipe("Retry video frames")
    asset = register(repository, recipe["recipe_id"], "video", "uploads/retry.mp4", "video/mp4")
    transcription, _ = transcriptions.create_or_get_active(asset["object_key"])
    transcriptions.transition(transcription.transcription_id, "processing")
    transcriptions.transition(transcription.transcription_id, "completed", transcript={
        "text": "Add rice.", "source_language": "en", "detected_languages": ["en"],
        "segments": [{"start_seconds": 1.0, "end_seconds": 2.0, "text": "Add rice."}],
    })
    failed_metadata = _failed_frame_extraction_metadata()
    failed_metadata.update({
        "transcription_job_id": transcription.transcription_id,
        "transcription_recipe_job_id": "previous-job",
    })
    repository.update_asset(
        asset["sample_id"], integrity_status="failed", processing_status="completed",
        error_code="no_video_frames", error_message="No frames",
        processing_metadata=failed_metadata,
    )
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])

    prepare_calls = []

    class RetryVideoService:
        @contextmanager
        def prepare_video(self, key):
            prepare_calls.append(key)
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=True,
                frames=(VideoFrame("retried-frame", Path("retried.jpg"), 3.0, "fallback_periodic"),),
                warnings=(),
            )

    pipeline_inputs = []

    def recording_pipeline_factory():
        delegate = fake_pipeline_factory()

        class RecordingPipeline:
            def run(self, pipeline_input, *, qwen_client=None):
                pipeline_inputs.append(pipeline_input)
                return delegate.run(pipeline_input, qwen_client=qwen_client)

        return RecordingPipeline()

    monkeypatch.setattr(worker_module, "recognize_visual_ingredients", lambda *_args, **_kwargs: [])
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=RetryVideoService,
        visual_provider_factory=FakeVisualProvider,
        recipe_ai_pipeline_factory=recording_pipeline_factory,
    )

    assert worker.process_next_pending()
    saved = repository.get_recipe(recipe["recipe_id"])
    persisted_asset = saved["media_assets"][0]
    metadata = persisted_asset["processing_metadata"]
    assert prepare_calls == [asset["object_key"]]
    assert metadata["video_preparation_status"] == "completed"
    assert metadata["frame_extraction_status"] == "completed"
    assert metadata["frame_extraction_diagnostics"] == []
    assert "no_video_frames" not in metadata["visual_warnings"]
    assert metadata["has_audio"] is True
    assert persisted_asset["integrity_status"] == "verified"
    assert persisted_asset["error_code"] is None
    assert len(pipeline_inputs) == 1
    assert pipeline_inputs[0].visual_observations[0].evidence.frame_ids
    assert any(item["evidence_type"] == "visual_observation" for item in saved["evidence"])
    assert repository.get_processing_job(job["job_id"])["result"]["generated_recipe"] is not None


def test_failed_video_frame_retry_replaces_extraction_diagnostics(tmp_path):
    repository = RecipeRepository(tmp_path / "video-retry-failed.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "video-retry-failed.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/retry-fails.mp4", "video/mp4")
    repository.update_asset(
        asset["sample_id"], integrity_status="failed", processing_status="completed",
        error_code="no_video_frames", error_message="Old failure",
        processing_metadata=_failed_frame_extraction_metadata(),
    )
    calls = []

    class FailingRetryVideoService:
        @contextmanager
        def prepare_video(self, key):
            calls.append(key)
            raise VisualMediaError(
                "no_video_frames", "No frames on retry",
                diagnostics=("fallback_periodic:exit_1:decoder failed",),
            )
            yield  # pragma: no cover

    worker = build_worker(
        tmp_path, repository, transcriptions,
        video_service_factory=FailingRetryVideoService,
    )
    pending, failed, warnings = worker._process_video_asset(
        repository.get_asset(asset["sample_id"]), "retry-job", {},
    )
    persisted = repository.get_asset(asset["sample_id"])
    metadata = persisted["processing_metadata"]
    assert calls == [asset["object_key"]]
    assert failed is True
    assert "no_video_frames" in warnings
    assert metadata["frame_extraction_status"] == "failed"
    assert metadata["frame_extraction_diagnostics"] == ["fallback_periodic:exit_1:decoder failed"]


def test_successfully_prepared_cached_video_does_not_retry(tmp_path):
    repository = RecipeRepository(tmp_path / "video-cache.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "video-cache.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/cached.mp4", "video/mp4")
    repository.update_asset(
        asset["sample_id"], processing_status="completed",
        processing_metadata={
            "video_inspected": True,
            "video_preparation_status": "completed",
            "frame_extraction_status": "completed",
            "visual_status": "completed",
            "recognition_status": "completed",
            "has_audio": False,
            "frames": [{"frame_id": "cached-frame", "timestamp_seconds": 2.0}],
            "visual_observations": [],
            "visual_warnings": [],
        },
    )
    cached_asset = repository.get_asset(asset["sample_id"])

    class MustNotPrepareVideo:
        @contextmanager
        def prepare_video(self, _key):
            raise AssertionError("Cached successful video should not be prepared again")
            yield  # pragma: no cover

    worker = build_worker(
        tmp_path, repository, transcriptions,
        video_service_factory=MustNotPrepareVideo,
        settings=Settings(visual_analysis_provider="groq"),
    )
    pending, failed, warnings = worker._process_video_asset(cached_asset, "cached-job", {})
    assert not pending
    assert not failed
    assert warnings == []


def test_worker_maps_visual_ingredient_when_frame_has_no_visual_observation(tmp_path):
    repository = RecipeRepository(tmp_path / "visual-ingredient-only.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "visual-ingredient-only.sqlite3")
    recipe = repository.create_recipe("Visual ingredient only")
    asset = register(repository, recipe["recipe_id"], "video", "uploads/ingredient-only.mp4", "video/mp4")
    canonical_frame_id = f"frame:{asset['sample_id']}:frame:F1"
    visual_ingredient = Ingredient(
        name="carrot",
        original_expression="Orange carrot pieces",
        quantity=None,
        quantity_type="unspecified",
        source_type=SourceType.VISUAL,
        confidence=Confidence.MEDIUM,
        evidence=EvidenceReference(frame_ids=[canonical_frame_id]),
    )
    repository.update_asset(asset["sample_id"], processing_metadata={
        "video_inspected": True,
        "video_preparation_status": "completed",
        "frame_extraction_status": "completed",
        "visual_status": "completed",
        "recognition_status": "completed",
        "has_audio": False,
        "frames": [{"frame_id": "F1", "timestamp_seconds": 3.5}],
        "visual_observations": [],
        "visual_ingredients": [visual_ingredient.model_dump(mode="json")],
    })
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])
    pipeline_inputs = []

    def pipeline_factory():
        def generate(_text, _segments, ingredients, observations, *, qwen_client=None):
            assert observations == []
            return RecipeResult(
                recipe_id="internal-id",
                recipe_name="Carrot dish",
                status=RecipeStatus.NEEDS_REVIEW,
                human_verified=False,
                ingredients=list(ingredients),
                visual_observations=[],
            )

        pipeline = RecipeAIPipeline(
            extract_ingredients_fn=lambda *_args, **_kwargs: [],
            reconcile_ingredients_fn=reconcile_ingredients,
            extract_sensory_fn=lambda *_args, **_kwargs: SensoryKnowledgeResult([], [], []),
            generate_recipe_fn=generate,
        )

        class RecordingPipeline:
            def run(self, pipeline_input, *, qwen_client=None):
                pipeline_inputs.append(pipeline_input)
                return pipeline.run(pipeline_input, qwen_client=qwen_client)

        return RecordingPipeline()

    def preparation_must_not_run():
        raise AssertionError("cached video must not be prepared again")

    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=preparation_must_not_run,
        recipe_ai_pipeline_factory=pipeline_factory,
    )
    assert worker.process_next_pending()

    saved = repository.get_recipe(recipe["recipe_id"])
    result = repository.get_processing_job(job["job_id"])["result"]
    assert len(pipeline_inputs) == 1
    assert pipeline_inputs[0].frame_ids == frozenset({canonical_frame_id})
    assert pipeline_inputs[0].visual_observations == ()
    ingredient_evidence = [
        item for item in result["evidence"]
        if item["evidence_type"] == "visual_ingredient_recognition"
    ]
    assert len(ingredient_evidence) == 1
    assert ingredient_evidence[0]["evidence_id"] == f"{asset['sample_id']}:frame:F1"
    assert result["generated_recipe"]["ingredients"][0]["evidence_ids"] == [
        f"{asset['sample_id']}:frame:F1"
    ]
    assert saved["generated_recipe"]["ingredients"][0]["quantity"] is None


def test_visual_failure_keeps_successful_audio_evidence_in_aggregation():
    assets = [
        {
            "sample_id": "audio-sample",
            "processing_metadata": {"transcription_job_id": "transcription-1"},
        },
        {
            "sample_id": "video-sample",
            "processing_metadata": {
                "visual_status": "partial",
                "visual_observations": [{
                    "evidence_id": "video-sample:frame:F1",
                    "evidence_type": "visual_observation",
                    "sample_id": "video-sample",
                    "description": "A bowl is visible",
                    "timestamp_seconds": 2.0,
                }],
                "visual_warnings": ["frame_analysis_failed"],
            },
        },
    ]
    result = aggregate_recipe_evidence(assets, {
        "transcription-1": {
            "status": "completed",
            "transcript": {
                "text": "ఇప్పుడు onions వేసి fry చేయాలి",
                "source_language": None,
                "detected_languages": ["te", "en"],
                "segments": [{
                    "text": "ఇప్పుడు onions వేసి fry చేయాలి",
                    "start_seconds": 1.0,
                    "end_seconds": 2.5,
                }],
            },
        },
    })
    assert any(item["evidence_type"] == "transcript_segment" for item in result["evidence"])
    assert any(item["evidence_type"] == "visual_observation" for item in result["evidence"])
    assert any("frame_analysis_failed" in warning for warning in result["warnings"])


def test_video_visual_rate_limit_stops_remaining_frame_requests(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "visual-rate-limit.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "visual-rate-limit.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/rate.mp4", "video/mp4")

    class TwoFrameVideoService:
        @contextmanager
        def prepare_video(self, _key):
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=False,
                frames=(VideoFrame("F1", Path("1.jpg"), 1.0, "periodic"),
                        VideoFrame("F2", Path("2.jpg"), 2.0, "periodic")), warnings=(),
            )

    class RateLimitedProvider:
        def __init__(self):
            self.calls = 0

        def analyze(self, *_args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return [{
                    "evidence_id": kwargs["evidence_id"],
                    "evidence_type": "visual_observation",
                    "sample_id": kwargs["sample_id"],
                    "kind": "ingredient",
                    "label": "onion",
                    "description": "An onion is visible",
                    "confidence": "medium",
                    "timestamp_seconds": kwargs["timestamp_seconds"],
                }]
            raise worker_module.VisualAnalysisError(
                "visual_provider_rate_limited", "Visual analysis was rate limited", 429,
                {"retry-after": "14", "x-ratelimit-reset-tokens": "52s"},
            )

    provider = RateLimitedProvider()
    recognition_calls = []
    monkeypatch.setattr(
        worker_module, "recognize_visual_ingredients",
        lambda *_args, **_kwargs: recognition_calls.append(1),
    )
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=TwoFrameVideoService,
        visual_provider_factory=lambda: provider,
    )
    _, failed, warnings = worker._process_video_asset(asset, "job", {})
    metadata = repository.get_asset(asset["sample_id"])["processing_metadata"]
    assert failed
    assert provider.calls == 2
    assert recognition_calls == []
    assert "visual_provider_rate_limited" in warnings
    assert "groq_retry-after:14" in warnings
    assert metadata["recognition_status"] == "not_attempted"
    assert len(metadata["visual_observations"]) == 1


def test_partial_visual_rate_limit_retries_only_unfinished_frames_and_reuses_audio(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "partial-visual-retry.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "partial-visual-retry.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/partial-retry.mp4", "video/mp4")
    transcript_job, _ = transcriptions.create_or_get_active(asset["object_key"])
    transcriptions.transition(transcript_job.transcription_id, "processing")
    transcriptions.transition(transcript_job.transcription_id, "completed", transcript={
        "text": "Add rice.", "source_language": "en", "detected_languages": ["en"],
        "segments": [{"start_seconds": 1, "end_seconds": 2, "text": "Add rice."}],
    })
    repository.update_asset(asset["sample_id"], processing_metadata={
        "transcription_job_id": transcript_job.transcription_id,
        "transcription_recipe_job_id": "previous-job",
    })

    class ThreeFrameService:
        def __init__(self):
            self.prepares = 0

        @contextmanager
        def prepare_video(self, _key):
            self.prepares += 1
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=True,
                frames=tuple(VideoFrame(f"F{i}", Path(f"{i}.jpg"), float(i), "periodic") for i in (1, 2, 3)),
                warnings=(),
            )

    class RetryProvider:
        def __init__(self):
            self.timestamps = []
            self.rate_limit_once = True

        def analyze(self, _path, *, sample_id, evidence_id, timestamp_seconds=None):
            self.timestamps.append(timestamp_seconds)
            if timestamp_seconds == 2 and self.rate_limit_once:
                self.rate_limit_once = False
                raise worker_module.VisualAnalysisError(
                    "visual_provider_rate_limited", "rate limited", 429, {"retry-after": "14"}
                )
            return [{
                "evidence_id": evidence_id, "evidence_type": "visual_observation",
                "sample_id": sample_id, "kind": "ingredient", "label": f"item-{timestamp_seconds}",
                "description": "Visible ingredient", "confidence": "medium",
                "timestamp_seconds": timestamp_seconds,
            }]

    service = ThreeFrameService()
    provider = RetryProvider()
    recognition_calls = []
    monkeypatch.setattr(
        worker_module, "recognize_visual_ingredients",
        lambda frames, **_kwargs: recognition_calls.append(frames[0].frame_id) or [],
    )
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=lambda: service,
        visual_provider_factory=lambda: provider,
    )
    _, failed, warnings = worker._process_video_asset(repository.get_asset(asset["sample_id"]), "job-1", {})
    assert failed and "visual_provider_rate_limited" in warnings
    saved = repository.get_asset(asset["sample_id"])
    assert saved["processing_metadata"]["visual_frame_status"] == {"t:1.000": "completed", "t:2.000": "rate_limited"}
    assert saved["processing_metadata"]["transcription_job_id"] == transcript_job.transcription_id
    assert provider.timestamps == [1.0, 2.0]
    assert recognition_calls == []

    # A subsequent job inside the persisted cooldown reuses evidence/audio and
    # must not prepare frames or make another provider request.
    cooldown_asset = repository.get_asset(asset["sample_id"])
    _, cooldown_failed, cooldown_warnings = worker._process_video_asset(cooldown_asset, "job-cooldown", {})
    assert cooldown_failed
    assert "visual_provider_rate_limited" in cooldown_warnings
    assert service.prepares == 1
    assert provider.timestamps == [1.0, 2.0]

    repository.update_asset(asset["sample_id"], processing_metadata={
        "provider_rate_limit_until": "2000-01-01T00:00:00+00:00",
    })
    retry_asset = repository.get_asset(asset["sample_id"])
    retry_transcriptions = {}
    pending, failed, retry_warnings = worker._process_video_asset(retry_asset, "job-2", retry_transcriptions)
    retried = repository.get_asset(asset["sample_id"])["processing_metadata"]
    assert not pending and not failed
    assert retry_warnings == []
    assert provider.timestamps == [1.0, 2.0, 2.0, 3.0]
    assert service.prepares == 2
    assert len(retried["visual_observations"]) == 3
    assert len({item["timestamp_seconds"] for item in retried["visual_observations"]}) == 3
    assert retry_transcriptions[transcript_job.transcription_id]["status"] == "completed"
    assert retried["visual_status"] == "completed"
    assert retried["recognition_status"] == "completed"
    assert retried["provider_rate_limit_code"] is None


def test_rate_limited_retry_stops_at_next_429_and_later_job_can_retry(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "partial-second-limit.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "partial-second-limit.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/second-limit.mp4", "video/mp4")

    class ThreeFrameService:
        @contextmanager
        def prepare_video(self, _key):
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=False,
                frames=tuple(VideoFrame(f"F{i}", Path(f"{i}.jpg"), float(i), "periodic") for i in (1, 2, 3)),
                warnings=(),
            )

    calls = []
    class LimitingProvider:
        def analyze(self, _path, *, sample_id, evidence_id, timestamp_seconds=None):
            calls.append(timestamp_seconds)
            if len(calls) in {2, 3}:
                raise worker_module.VisualAnalysisError(
                    "visual_provider_rate_limited", "rate limited", 429, {"retry-after": "14"}
                )
            return [{
                "evidence_id": evidence_id, "evidence_type": "visual_observation",
                "sample_id": sample_id, "kind": "ingredient", "label": "salt",
                "description": "Salt visible", "confidence": "medium", "timestamp_seconds": timestamp_seconds,
            }]

    monkeypatch.setattr(worker_module, "recognize_visual_ingredients", lambda *_a, **_k: [])
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"), video_service_factory=ThreeFrameService,
        visual_provider_factory=LimitingProvider,
    )
    worker._process_video_asset(asset, "job-1", {})
    first_saved = repository.get_asset(asset["sample_id"])
    repository.update_asset(asset["sample_id"], processing_metadata={
        "provider_rate_limit_until": "2000-01-01T00:00:00+00:00",
    })
    worker._process_video_asset(repository.get_asset(asset["sample_id"]), "job-2", {})
    assert calls == [1.0, 2.0, 2.0]
    second_saved = repository.get_asset(asset["sample_id"])
    assert len(second_saved["processing_metadata"]["visual_observations"]) >= len(first_saved["processing_metadata"]["visual_observations"])
    assert second_saved["processing_metadata"]["visual_frame_status"].get("t:3.000") != "completed"
    repository.update_asset(asset["sample_id"], processing_metadata={
        "provider_rate_limit_until": "2000-01-01T00:00:00+00:00",
    })
    worker._process_video_asset(repository.get_asset(asset["sample_id"]), "job-3", {})
    final_metadata = repository.get_asset(asset["sample_id"])["processing_metadata"]
    assert calls == [1.0, 2.0, 2.0, 2.0, 3.0]
    assert final_metadata["visual_frame_status"] == {
        "t:1.000": "completed", "t:2.000": "completed", "t:3.000": "completed",
    }


def test_job_rate_limit_skips_later_assets_but_processes_audio_and_resets_for_next_job(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "job-rate-limit.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "job-rate-limit.sqlite3")

    first_recipe = repository.create_recipe("Limited recipe")
    first_image = register(repository, first_recipe["recipe_id"], "image", "uploads/limited-1.jpg", "image/jpeg")
    later_image = register(repository, first_recipe["recipe_id"], "image", "uploads/limited-2.jpg", "image/jpeg")
    audio_asset = register(repository, first_recipe["recipe_id"], "audio", "uploads/limited.wav", "audio/wav")
    transcription, _ = transcriptions.create_or_get_active(audio_asset["object_key"])
    transcriptions.transition(transcription.transcription_id, "processing")
    transcriptions.transition(transcription.transcription_id, "completed", transcript={
        "text": "Add salt.", "source_language": "en", "detected_languages": ["en"],
        "segments": [{"start_seconds": 1.0, "end_seconds": 2.0, "text": "Add salt."}],
    })
    repository.update_asset(
        audio_asset["sample_id"],
        processing_metadata={"transcription_job_id": transcription.transcription_id},
    )
    first_job, _ = repository.create_or_get_processing_job(first_recipe["recipe_id"])

    second_recipe = repository.create_recipe("Next job")
    second_image = register(repository, second_recipe["recipe_id"], "image", "uploads/next.jpg", "image/jpeg")
    second_job, _ = repository.create_or_get_processing_job(second_recipe["recipe_id"])

    provider_calls = []

    class FirstCallLimitedThenHealthyProvider:
        def analyze(self, _path, *, sample_id, evidence_id, timestamp_seconds=None):
            provider_calls.append(sample_id)
            if len(provider_calls) == 1:
                raise worker_module.VisualAnalysisError(
                    "visual_provider_rate_limited", "Visual analysis was rate limited", 429,
                    {"retry-after": "14", "authorization": "Bearer secret"},
                )
            return [{
                "evidence_id": evidence_id, "evidence_type": "visual_observation",
                "sample_id": sample_id, "kind": "ingredient", "label": "tomato",
                "description": "A tomato is visible", "confidence": "medium",
                "timestamp_seconds": timestamp_seconds,
            }]

    recognize_calls = []
    monkeypatch.setattr(
        worker_module, "recognize_visual_ingredients",
        lambda frames, **_kwargs: recognize_calls.append(frames[0].frame_id) or [],
    )
    visual_provider = FirstCallLimitedThenHealthyProvider()
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        image_service_factory=FakeImageService,
        visual_provider_factory=lambda: visual_provider,
    )

    assert worker.process_next_pending()
    first_result = repository.get_processing_job(first_job["job_id"])
    assert first_result["status"] == "partially_completed"
    assert any(item["evidence_type"] == "transcript_segment" for item in first_result["result"]["evidence"])
    assert provider_calls == [first_image["sample_id"]]
    assert recognize_calls == []
    assert repository.get_asset(later_image["sample_id"])["processing_metadata"] == {}

    assert worker.process_next_pending()
    second_result = repository.get_processing_job(second_job["job_id"])
    assert provider_calls == [first_image["sample_id"], second_image["sample_id"]]
    assert recognize_calls == [f"frame:{second_image['sample_id']}:image"]
    assert any(item["evidence_type"] == "visual_observation" for item in second_result["result"]["evidence"])


def test_image_rate_limit_suppresses_later_video_calls_but_keeps_video_audio(tmp_path, monkeypatch):
    repository = RecipeRepository(tmp_path / "image-limit-video-audio.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "image-limit-video-audio.sqlite3")
    recipe = repository.create_recipe("Image limit and video audio")
    image_asset = register(repository, recipe["recipe_id"], "image", "uploads/first.jpg", "image/jpeg")
    video_asset = register(repository, recipe["recipe_id"], "video", "uploads/later.mp4", "video/mp4")
    transcription, _ = transcriptions.create_or_get_active(video_asset["object_key"])
    transcriptions.transition(transcription.transcription_id, "processing")
    transcriptions.transition(transcription.transcription_id, "completed", transcript={
        "text": "Add salt.", "source_language": "en", "detected_languages": ["en"],
        "segments": [{"start_seconds": 1.0, "end_seconds": 2.0, "text": "Add salt."}],
    })
    repository.update_asset(
        video_asset["sample_id"],
        processing_metadata={"transcription_job_id": transcription.transcription_id},
    )
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])

    provider_calls = []
    recognition_calls = []
    prepare_calls = []

    class FirstAssetRateLimitedProvider:
        def analyze(self, _path, *, sample_id, **_kwargs):
            provider_calls.append(sample_id)
            raise worker_module.VisualAnalysisError(
                "visual_provider_rate_limited", "Visual analysis was rate limited", 429,
                {"retry-after": "14"},
            )

    class VideoWithAudioService:
        @contextmanager
        def prepare_video(self, key):
            prepare_calls.append(key)
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=True,
                frames=(VideoFrame("F1", Path("1.jpg"), 1.0, "periodic"),
                        VideoFrame("F2", Path("2.jpg"), 2.0, "periodic")), warnings=(),
            )

    monkeypatch.setattr(
        worker_module, "recognize_visual_ingredients",
        lambda *_args, **_kwargs: recognition_calls.append(1) or [],
    )
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        image_service_factory=FakeImageService,
        video_service_factory=VideoWithAudioService,
        visual_provider_factory=FirstAssetRateLimitedProvider,
    )

    assert worker.process_next_pending()
    result = repository.get_processing_job(job["job_id"])["result"]
    persisted_video = repository.get_asset(video_asset["sample_id"])
    assert provider_calls == [image_asset["sample_id"]]
    assert recognition_calls == []
    assert prepare_calls == [video_asset["object_key"]]
    assert persisted_video["processing_metadata"]["has_audio"] is True
    assert persisted_video["processing_metadata"]["audio_status"] == "completed"
    assert any(item["evidence_type"] == "transcript_segment" for item in result["evidence"])
    assert "visual_provider_rate_limited" in result["warnings"]
    assert "groq_retry-after:14" in result["warnings"]


def test_qwen_visual_rate_limit_stops_later_frames_assets_and_pipeline(tmp_path, monkeypatch):
    from AI.recipe_intelligence.qwen_client import QwenRateLimitError

    repository = RecipeRepository(tmp_path / "qwen-job-rate-limit.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "qwen-job-rate-limit.sqlite3")
    recipe = repository.create_recipe()
    register(repository, recipe["recipe_id"], "video", "uploads/qwen-limited.mp4", "video/mp4")
    later_image = register(repository, recipe["recipe_id"], "image", "uploads/qwen-later.jpg", "image/jpeg")
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])

    class TwoFrameVideoService:
        @contextmanager
        def prepare_video(self, _key):
            yield PreparedVideo(
                local_path=Path("source.mp4"), duration_seconds=10, width=640, height=480,
                frame_rate="30/1", video_codec="h264", has_audio=False,
                frames=(VideoFrame("F1", Path("1.jpg"), 1.0, "periodic"),
                        VideoFrame("F2", Path("2.jpg"), 2.0, "periodic")), warnings=(),
            )

    visual_calls = []

    class RecordingVisualProvider:
        def analyze(self, _path, *, sample_id, evidence_id, timestamp_seconds=None):
            visual_calls.append(sample_id)
            return [{
                "evidence_id": evidence_id, "evidence_type": "visual_observation",
                "sample_id": sample_id, "kind": "ingredient", "label": "onion",
                "description": "An onion is visible", "confidence": "medium",
                "timestamp_seconds": timestamp_seconds,
            }]

    recognition_calls = []

    def rate_limited_recognition(frames, **_kwargs):
        recognition_calls.append(frames[0].frame_id)
        raise QwenRateLimitError("provider payload", provider_metadata={
            "retry-after": "14", "authorization": "Bearer secret",
        })

    pipeline_calls = []
    monkeypatch.setattr(worker_module, "recognize_visual_ingredients", rate_limited_recognition)
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=TwoFrameVideoService,
        visual_provider_factory=RecordingVisualProvider,
        recipe_ai_pipeline_factory=lambda: pipeline_calls.append(1),
        image_service_factory=FakeImageService,
    )
    assert worker.process_next_pending()
    result = repository.get_processing_job(job["job_id"])["result"]
    assert visual_calls == [repository.get_recipe(recipe["recipe_id"])["media_assets"][0]["sample_id"]] * 2
    assert len(recognition_calls) == 1
    assert pipeline_calls == []
    assert result["pipeline_diagnostics"]["error_code"] == "qwen_rate_limited"
    assert result["pipeline_diagnostics"]["provider_metadata"] == {"retry-after": "14"}
    assert "groq_retry-after:14" in result["warnings"]
    assert len(result["evidence"]) == 2
    assert repository.get_asset(later_image["sample_id"])["processing_metadata"] == {}


def test_rate_limit_with_pending_audio_does_not_requeue_same_recipe_job(tmp_path):
    repository = RecipeRepository(tmp_path / "rate-limit-awaiting-audio.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "rate-limit-awaiting-audio.sqlite3")
    recipe = repository.create_recipe()
    register(repository, recipe["recipe_id"], "image", "uploads/limited.jpg", "image/jpeg")
    audio_asset = register(repository, recipe["recipe_id"], "audio", "uploads/pending.wav", "audio/wav")
    transcription, _ = transcriptions.create_or_get_active(audio_asset["object_key"])
    transcriptions.transition(transcription.transcription_id, "processing")
    repository.update_asset(
        audio_asset["sample_id"],
        processing_metadata={"transcription_job_id": transcription.transcription_id},
    )
    job, _ = repository.create_or_get_processing_job(recipe["recipe_id"])
    provider_calls = []

    class LimitedProvider:
        def analyze(self, *_args, **_kwargs):
            provider_calls.append(1)
            raise worker_module.VisualAnalysisError(
                "visual_provider_rate_limited", "Visual analysis was rate limited", 429,
                {"retry-after": "14"},
            )

    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        image_service_factory=FakeImageService,
        visual_provider_factory=LimitedProvider,
    )
    assert worker.process_next_pending()
    saved_job = repository.get_processing_job(job["job_id"])
    assert saved_job["status"] == "partially_completed"
    assert saved_job["stage"] == "partial"
    assert saved_job["result"]["pipeline_diagnostics"]["error_code"] == "visual_provider_rate_limited"
    assert transcriptions.get(transcription.transcription_id).status == "processing"
    assert provider_calls == [1]
    assert not worker.process_next_pending()


def test_rate_limit_metadata_formatter_allows_only_safe_bounded_fields():
    safe = worker_module._sanitize_rate_limit_metadata({
        "retry-after": "14",
        "x-ratelimit-remaining-tokens": "1048",
        "x-ratelimit-reset-tokens": "52.14s",
        "provider_type": "tokens",
        "provider_code": "rate_limit_exceeded",
        "authorization": "Bearer secret",
        "raw_body": "private provider response",
        "x-ratelimit-limit-requests": 100,
        "x-ratelimit-remaining-requests": "999999999999999999999999999",
        "x-ratelimit-reset-requests": "../../private",
        "provider_type_extra": "tokens",
    })
    assert safe == {
        "retry-after": "14",
        "x-ratelimit-remaining-tokens": "1048",
        "x-ratelimit-reset-tokens": "52.14s",
        "provider_type": "tokens",
        "provider_code": "rate_limit_exceeded",
    }
    assert worker_module._provider_metadata_warnings(safe) == [
        "groq_provider_code:rate_limit_exceeded",
        "groq_provider_type:tokens",
        "groq_retry-after:14",
        "groq_x-ratelimit-remaining-tokens:1048",
        "groq_x-ratelimit-reset-tokens:52.14s",
    ]


def test_rate_limit_deadline_uses_longest_compound_reset_without_one_hour_cap():
    before = datetime.now(timezone.utc)
    deadline = worker_module._rate_limit_deadline({
        "retry-after": "8",
        "x-ratelimit-reset-tokens": "47.295s",
        "x-ratelimit-reset-requests": "28m48s",
    })
    assert deadline >= before + timedelta(seconds=1728)

    before_long_reset = datetime.now(timezone.utc)
    long_deadline = worker_module._rate_limit_deadline({
        "retry-after": "8",
        "x-ratelimit-reset-tokens": "47.295s",
        "x-ratelimit-reset-requests": "2h",
    })
    assert long_deadline >= before_long_reset + timedelta(seconds=7200)


def test_legacy_rate_limit_warnings_reconstruct_and_persist_longest_cooldown(tmp_path):
    repository = RecipeRepository(tmp_path / "legacy-rate-limit.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "legacy-rate-limit.sqlite3")
    recipe = repository.create_recipe()
    asset = register(repository, recipe["recipe_id"], "video", "uploads/legacy-limit.mp4", "video/mp4")
    repository.update_asset(asset["sample_id"], processing_metadata={
        "video_inspected": True,
        "video_preparation_status": "completed",
        "frame_extraction_status": "completed",
        "visual_status": "partial",
        "recognition_status": "not_attempted",
        "visual_warnings": [
            "visual_provider_rate_limited",
            "groq_retry-after:8",
            "groq_x-ratelimit-reset-requests:28m48s",
            "groq_x-ratelimit-reset-tokens:47.295s",
        ],
        "has_audio": False,
        "visual_observations": [{
            "evidence_id": "asset:frame:old", "evidence_type": "visual_observation",
            "sample_id": asset["sample_id"], "kind": "ingredient", "label": "onion",
            "description": "Onion visible", "confidence": "medium", "timestamp_seconds": 1.0,
        }],
    })

    def preparation_must_not_run():
        raise AssertionError("legacy cooldown must block video preparation and provider calls")

    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=preparation_must_not_run,
    )
    before = datetime.now(timezone.utc)
    cached_asset = repository.get_asset(asset["sample_id"])
    _, failed, warnings = worker._process_video_asset(cached_asset, "legacy-job", {})
    saved_metadata = repository.get_asset(asset["sample_id"])["processing_metadata"]
    deadline = datetime.fromisoformat(saved_metadata["provider_rate_limit_until"])
    assert failed
    assert "visual_provider_rate_limited" in warnings
    assert deadline >= before + timedelta(seconds=1728)
    assert saved_metadata["provider_rate_limit_code"] == "visual_provider_rate_limited"
    assert saved_metadata["provider_rate_limit_metadata"] == {
        "retry-after": "8",
        "x-ratelimit-reset-requests": "28m48s",
        "x-ratelimit-reset-tokens": "47.295s",
    }
    assert saved_metadata["visual_observations"][0]["label"] == "onion"


def test_legacy_rate_limit_missing_or_malformed_headers_use_safe_fallback(tmp_path):
    repository = RecipeRepository(tmp_path / "legacy-rate-limit-fallback.sqlite3")
    transcriptions = TranscriptionJobRepository(tmp_path / "legacy-rate-limit-fallback.sqlite3")
    recipe = repository.create_recipe()
    worker = build_worker(
        tmp_path, repository, transcriptions,
        settings=Settings(visual_analysis_provider="groq"),
        video_service_factory=lambda: (_ for _ in ()).throw(
            AssertionError("active legacy cooldown must block preparation")
        ),
    )

    cases = (
        ("malformed", [
            "visual_provider_rate_limited",
            "groq_retry-after:tomorrow",
            "groq_x-ratelimit-reset-requests:../../bad",
            "groq_x-ratelimit-reset-tokens:52s;secret",
        ]),
        ("missing", ["visual_provider_rate_limited"]),
    )
    for name, visual_warnings in cases:
        asset = register(repository, recipe["recipe_id"], "video", f"uploads/{name}.mp4", "video/mp4")
        repository.update_asset(asset["sample_id"], processing_metadata={
            "video_inspected": True,
            "video_preparation_status": "completed",
            "frame_extraction_status": "completed",
            "visual_status": "partial",
            "recognition_status": "not_attempted",
            "visual_warnings": visual_warnings,
            "has_audio": False,
        })
        before = datetime.now(timezone.utc)
        worker._process_video_asset(repository.get_asset(asset["sample_id"]), f"{name}-job", {})
        saved_metadata = repository.get_asset(asset["sample_id"])["processing_metadata"]
        deadline = datetime.fromisoformat(saved_metadata["provider_rate_limit_until"])
        assert before + timedelta(seconds=59) <= deadline <= before + timedelta(seconds=61)
        assert saved_metadata["provider_rate_limit_metadata"] == {}
