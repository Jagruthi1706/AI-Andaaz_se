import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    app_name: str = "Andaaz Se API"
    api_prefix: str = "/api/v1"
    aws_region: str = "ap-south-2"
    aws_profile: str = "andaaz-se-dev"
    s3_bucket: str = "andaaz-se-media-202-993039275209-ap-south-2-an"
    s3_upload_prefix: str = "uploads/"
    presigned_url_ttl_seconds: int = 900
    max_upload_size_bytes: int = 500 * 1024 * 1024
    transcription_db_path: str = str(_BACKEND_DIR / "data" / "transcriptions.sqlite3")
    media_max_duration_seconds: int = 3600
    media_max_temp_bytes: int = 1024 * 1024 * 1024
    media_download_timeout_seconds: int = 900
    media_probe_timeout_seconds: int = 30
    media_extract_timeout_seconds: int = 1800
    audio_sample_rate: int = 16000
    audio_channels: int = 1
    audio_chunk_max_bytes: int = 20 * 1024 * 1024
    audio_chunk_max_duration_seconds: int = 600
    audio_chunk_overlap_seconds: float = 1.0
    audio_max_chunks: int = 128
    audio_preparation_timeout_seconds: int = 1800
    audio_denoise_enabled: bool = False
    audio_dynamic_normalization_enabled: bool = False
    audio_duration_tolerance_seconds: float = 0.25
    groq_api_key: str | None = field(default=None, repr=False)
    groq_transcription_model: str = "whisper-large-v3"
    groq_request_timeout_seconds: int = 120
    groq_max_file_bytes: int = 25_000_000
    transcription_worker_poll_interval_seconds: float = 1.0
    visual_analysis_provider: str = "none"
    visual_analysis_model: str = "qwen/qwen3.8-27b"
    recipe_generation_provider: str = "none"
    recipe_generation_model: str = "openai/gpt-oss-20b"
    groq_chat_request_timeout_seconds: int = 120
    image_max_size_bytes: int = 20 * 1024 * 1024
    image_max_pixels: int = 50_000_000
    image_max_dimension: int = 8192
    visual_frame_interval_seconds: int = 10
    visual_scene_threshold: float = 0.35
    visual_max_frames_per_video: int = 24
    visual_frame_max_dimension: int = 1024
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    log_level: str = "INFO"
    cors_allowed_origins: tuple[str, ...] = field(default=(
        "http://localhost:3000", "http://127.0.0.1:3000",
        "http://localhost:5173", "http://127.0.0.1:5173",
    ))
    allowed_content_types: tuple[str, ...] = field(default=(
        "audio/mpeg", "audio/mp4", "audio/wav", "audio/x-wav", "audio/aac", "audio/ogg", "audio/webm",
        "video/mp4", "video/quicktime", "video/webm", "video/x-matroska",
        "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif",
    ))

    def __post_init__(self) -> None:
        if not 60 <= self.presigned_url_ttl_seconds <= 3600:
            raise ValueError("PRESIGNED_URL_TTL_SECONDS must be between 60 and 3600")
        if self.max_upload_size_bytes <= 0:
            raise ValueError("MAX_UPLOAD_SIZE_BYTES must be positive")
        if min(
            self.media_max_duration_seconds,
            self.media_max_temp_bytes,
            self.media_download_timeout_seconds,
            self.media_probe_timeout_seconds,
            self.media_extract_timeout_seconds,
        ) <= 0:
            raise ValueError("Media processing limits and timeouts must be positive")
        if min(
            self.audio_sample_rate,
            self.audio_channels,
            self.audio_chunk_max_bytes,
            self.audio_chunk_max_duration_seconds,
            self.audio_max_chunks,
            self.audio_preparation_timeout_seconds,
        ) <= 0:
            raise ValueError("Audio preparation settings must be positive")
        if not 0 <= self.audio_chunk_overlap_seconds < self.audio_chunk_max_duration_seconds:
            raise ValueError("AUDIO_CHUNK_OVERLAP_SECONDS must be non-negative and less than the chunk duration")
        if self.audio_duration_tolerance_seconds < 0:
            raise ValueError("AUDIO_DURATION_TOLERANCE_SECONDS cannot be negative")
        if min(self.groq_request_timeout_seconds, self.groq_max_file_bytes) <= 0:
            raise ValueError("Groq request timeout and file size limit must be positive")
        if self.transcription_worker_poll_interval_seconds <= 0:
            raise ValueError("Transcription worker polling interval must be positive")
        if self.visual_analysis_provider not in {"none", "groq"}:
            raise ValueError("VISUAL_ANALYSIS_PROVIDER must be none or groq")
        if self.recipe_generation_provider not in {"none", "groq"}:
            raise ValueError("RECIPE_GENERATION_PROVIDER must be none or groq")
        if min(
            self.groq_chat_request_timeout_seconds,
            self.image_max_size_bytes,
            self.image_max_pixels,
            self.image_max_dimension,
            self.visual_frame_interval_seconds,
            self.visual_max_frames_per_video,
            self.visual_frame_max_dimension,
        ) <= 0:
            raise ValueError("Image, visual, and recipe processing limits must be positive")
        if not 0 < self.visual_scene_threshold <= 1:
            raise ValueError("VISUAL_SCENE_THRESHOLD must be between 0 and 1")


@lru_cache
def get_settings() -> Settings:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    return Settings(
        app_name=os.getenv("APP_NAME", "Andaaz Se API"),
        api_prefix=os.getenv("API_PREFIX", "/api/v1"),
        aws_region=os.getenv("AWS_REGION", "ap-south-2"),
        aws_profile=os.getenv("AWS_PROFILE", "andaaz-se-dev"),
        s3_bucket=os.getenv("S3_BUCKET", "andaaz-se-media-202-993039275209-ap-south-2-an"),
        s3_upload_prefix=os.getenv("S3_UPLOAD_PREFIX", "uploads/"),
        presigned_url_ttl_seconds=int(os.getenv("PRESIGNED_URL_TTL_SECONDS", "900")),
        max_upload_size_bytes=int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(500 * 1024 * 1024))),
        transcription_db_path=os.getenv(
            "TRANSCRIPTION_DB_PATH",
            str(_BACKEND_DIR / "data" / "transcriptions.sqlite3"),
        ),
        media_max_duration_seconds=int(os.getenv("MEDIA_MAX_DURATION_SECONDS", "3600")),
        media_max_temp_bytes=int(os.getenv("MEDIA_MAX_TEMP_BYTES", str(1024 * 1024 * 1024))),
        media_download_timeout_seconds=int(os.getenv("MEDIA_DOWNLOAD_TIMEOUT_SECONDS", "900")),
        media_probe_timeout_seconds=int(os.getenv("MEDIA_PROBE_TIMEOUT_SECONDS", "30")),
        media_extract_timeout_seconds=int(os.getenv("MEDIA_EXTRACT_TIMEOUT_SECONDS", "1800")),
        audio_sample_rate=int(os.getenv("AUDIO_SAMPLE_RATE", "16000")),
        audio_channels=int(os.getenv("AUDIO_CHANNELS", "1")),
        audio_chunk_max_bytes=int(os.getenv("AUDIO_CHUNK_MAX_BYTES", str(20 * 1024 * 1024))),
        audio_chunk_max_duration_seconds=int(os.getenv("AUDIO_CHUNK_MAX_DURATION_SECONDS", "600")),
        audio_chunk_overlap_seconds=float(os.getenv("AUDIO_CHUNK_OVERLAP_SECONDS", "1.0")),
        audio_max_chunks=int(os.getenv("AUDIO_MAX_CHUNKS", "128")),
        audio_preparation_timeout_seconds=int(os.getenv("AUDIO_PREPARATION_TIMEOUT_SECONDS", "1800")),
        audio_denoise_enabled=os.getenv("AUDIO_DENOISE_ENABLED", "false").lower() in {"1", "true", "yes"},
        audio_dynamic_normalization_enabled=os.getenv("AUDIO_DYNAMIC_NORMALIZATION_ENABLED", "false").lower() in {"1", "true", "yes"},
        audio_duration_tolerance_seconds=float(os.getenv("AUDIO_DURATION_TOLERANCE_SECONDS", "0.25")),
        groq_api_key=os.getenv("GROQ_API_KEY") or None,
        groq_transcription_model=os.getenv("GROQ_TRANSCRIPTION_MODEL", "whisper-large-v3"),
        groq_request_timeout_seconds=int(os.getenv("GROQ_REQUEST_TIMEOUT_SECONDS", "120")),
        groq_max_file_bytes=int(os.getenv("GROQ_MAX_FILE_BYTES", "25000000")),
        transcription_worker_poll_interval_seconds=float(
            os.getenv("TRANSCRIPTION_WORKER_POLL_INTERVAL_SECONDS", "1.0")
        ),
        visual_analysis_provider=os.getenv("VISUAL_ANALYSIS_PROVIDER", "none").lower(),
        visual_analysis_model=os.getenv("VISUAL_ANALYSIS_MODEL", "qwen/qwen3.8-27b"),
        recipe_generation_provider=os.getenv("RECIPE_GENERATION_PROVIDER", "none").lower(),
        recipe_generation_model=os.getenv("RECIPE_GENERATION_MODEL", "openai/gpt-oss-20b"),
        groq_chat_request_timeout_seconds=int(os.getenv("GROQ_CHAT_REQUEST_TIMEOUT_SECONDS", "120")),
        image_max_size_bytes=int(os.getenv("IMAGE_MAX_SIZE_BYTES", str(20 * 1024 * 1024))),
        image_max_pixels=int(os.getenv("IMAGE_MAX_PIXELS", "50000000")),
        image_max_dimension=int(os.getenv("IMAGE_MAX_DIMENSION", "8192")),
        visual_frame_interval_seconds=int(os.getenv("VISUAL_FRAME_INTERVAL_SECONDS", "10")),
        visual_scene_threshold=float(os.getenv("VISUAL_SCENE_THRESHOLD", "0.35")),
        visual_max_frames_per_video=int(os.getenv("VISUAL_MAX_FRAMES_PER_VIDEO", "24")),
        visual_frame_max_dimension=int(os.getenv("VISUAL_FRAME_MAX_DIMENSION", "1024")),
        ffmpeg_binary=os.getenv("FFMPEG_BINARY", "ffmpeg"),
        ffprobe_binary=os.getenv("FFPROBE_BINARY", "ffprobe"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        cors_allowed_origins=tuple(
            origin.strip().rstrip("/")
            for origin in os.getenv(
                "CORS_ALLOWED_ORIGINS",
                "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
            ).split(",")
            if origin.strip()
        ),
    )
