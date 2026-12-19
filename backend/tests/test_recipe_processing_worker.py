from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings
from app.schemas.recipe import GeneratedRecipe, RecipeIngredient, RecipeStep
from app.services.audio_preparation import AudioChunk
from app.services.media import MediaValidationError
from app.services.recipe_processing_worker import RecipeProcessingWorker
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


def build_worker(tmp_path, recipe_repository, transcription_repository, **kwargs):
    settings = kwargs.pop("settings", Settings())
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
