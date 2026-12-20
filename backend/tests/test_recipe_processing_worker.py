from contextlib import contextmanager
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
    assert len(recognition_calls) == 2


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
