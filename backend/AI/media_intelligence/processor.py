import argparse
import json
import tempfile
import uuid
import wave
from pathlib import Path

from .audio_extractor import extract
from .media_validator import MediaError, inspect_media


def process_media(source, output_dir="AI/output", *, max_bytes=512 * 1024**2,
                  chunk_seconds=600):
    metadata = None
    try:
        path = Path(source).absolute()
        metadata = inspect_media(path, max_bytes)
        if not metadata["has_audio"]:
            raise MediaError("no_audio", "Video contains no audio stream.")
        if not isinstance(chunk_seconds, int) or not 1 <= chunk_seconds <= 600:
            raise MediaError("invalid_options", "Chunk length must be 1 to 600 seconds.")
        root = Path(output_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        destination = root / uuid.uuid4().hex
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            folder = Path(tmp) / "wav"
            folder.mkdir()
            chunks, duration = extract(path, folder, chunk_seconds, metadata["has_video"])
            audio = next(s for s in metadata["streams"] if s["codec_type"] == "audio")
            expected = float(audio.get("duration", 0))
            if duration + max(.25, expected * .01) < expected:
                raise MediaError("invalid_media", "Audio ended before its declared duration.")
            folder.rename(destination)
        return dict(ok=True, metadata=metadata, output_dir=str(destination),
                    chunks=chunks, audio_seconds=duration, channels=1,
                    sample_rate=16000, encoding="pcm_s16le")
    except MediaError as exc:
        code, message = exc.code, str(exc)
    except OSError as exc:
        code, message = "io_error", str(exc)
    except (ValueError, KeyError, EOFError, wave.Error) as exc:
        code, message = "invalid_media", f"Invalid media data: {exc}"
    return dict(ok=False, metadata=metadata, chunks=[],
                error=dict(code=code, message=message))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate media and create mono WAV chunks.")
    parser.add_argument("source")
    parser.add_argument("--output", default="AI/output")
    parser.add_argument("--chunk-seconds", type=int, default=600)
    args = parser.parse_args()
    result = process_media(args.source, args.output, chunk_seconds=args.chunk_seconds)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)

