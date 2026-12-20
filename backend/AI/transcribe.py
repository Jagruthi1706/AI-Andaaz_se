"""Transcribe a trusted local recording with the backend's Groq Whisper provider."""
import argparse
import json
import shutil
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.config import get_settings
from app.services.audio_preparation import AudioPreparationError, AudioPreparationService
from app.services.transcription_provider import TranscriptionProviderError
from .speech_quality import screen, review
from .whisper_provider import QualityProvider
from .media_intelligence.media_validator import MediaError, inspect_media


def _binary(value, name):
    local = Path(__file__).parent / ".tools" / (name + ".exe")
    if value == name and not shutil.which(value) and local.is_file():
        return str(local.resolve())
    return value


def transcribe_file(source, *, language=None, prompt=None, temp_budget=None):
    if language not in (None, "te", "en") or (prompt and len(prompt) > 240):
        return {"ok": False, "error": {"code": "invalid_hint", "message": "Use te, en or automatic and a short prompt."}}
    try:
        cfg = get_settings()
        settings = replace(
            cfg,
            media_max_temp_bytes=(cfg.media_max_temp_bytes if temp_budget is None else
                                  min(temp_budget, cfg.media_max_temp_bytes)),
            ffmpeg_binary=_binary(cfg.ffmpeg_binary, "ffmpeg"),
            ffprobe_binary=_binary(cfg.ffprobe_binary, "ffprobe"),
            audio_chunk_max_bytes=min(cfg.audio_chunk_max_bytes, cfg.groq_max_file_bytes),
        )
    except (ValueError, OSError, TypeError):
        return {"ok": False, "error": {"code": "invalid_settings", "message": "Check backend configuration."}}

    try:
        path = Path(source).resolve()
        media = inspect_media(path, settings.max_upload_size_bytes,
                              binary=settings.ffprobe_binary, timeout=settings.media_probe_timeout_seconds)
        if not media["has_audio"]:
            return {"ok": True, "status": "no_audio", "metadata": media, "transcript": None}
        if media["duration_seconds"] > settings.media_max_duration_seconds:
            raise MediaError("duration_limit", "Recording exceeds the configured duration limit.")
        if not settings.groq_api_key:
            raise MediaError("provider_not_configured", "Configure GROQ_API_KEY in the backend environment.")
        audio = next(s for s in media["streams"] if s["codec_type"] == "audio")
        duration = float(audio.get("duration", media["duration_seconds"]))
        with TemporaryDirectory(prefix="andaaz-whisper-") as directory:
            prepared = AudioPreparationService(settings).prepare(path, duration, Path(directory))
            checks = [screen(chunk, settings) for chunk in prepared.chunks]
            usable = [c for c, check in zip(prepared.chunks, checks) if not check["skip"]]
            if not usable:
                return {"ok": True, "status": "no_usable_speech", "metadata": media,
                        "audio_checks": checks, "transcript": None, "requires_review": True}
            provider = QualityProvider(settings, language, prompt)
            transcript = provider.transcribe(usable).as_dict()
            flags = review(transcript, provider.diagnostics)
            flags.update(prepared.warnings)
            if language:
                flags.add("language_hint_used")
            for check in checks:
                flags.update(check["flags"])
                if check["skip"]:
                    flags.add("skipped_chunk")
            return {"ok": True, "status": "transcribed", "metadata": media,
                    "requires_review": bool(flags), "review_reasons": sorted(flags),
                    "audio_checks": checks, "segment_diagnostics": provider.diagnostics,
                    "transcript": transcript, "warnings": list(prepared.warnings),
                    "missing_intervals": list(prepared.missing_intervals)}
    except (AudioPreparationError, TranscriptionProviderError) as exc:
        code, message = exc.code, exc.message
    except MediaError as exc:
        code = exc.code
        message = "Unable to decode media." if code == "invalid_media" else str(exc)
    except (OSError, ValueError, KeyError):
        code, message = "processing_error", "Check media, tools and temporary storage."
    return {"ok": False, "error": {"code": code, "message": message}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Recording whose audio will be sent to Groq")
    parser.add_argument("--language", choices=["te", "en"])
    parser.add_argument("--prompt")
    args = parser.parse_args()
    response = transcribe_file(args.source, language=args.language, prompt=args.prompt)
    print(json.dumps(response, indent=2))
    raise SystemExit(0 if response["ok"] else 1)

