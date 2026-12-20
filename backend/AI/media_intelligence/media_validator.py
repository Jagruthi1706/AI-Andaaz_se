import json
import math
import subprocess
from pathlib import Path

FORMATS = {".mp4": "mp4", ".webm": "webm", ".wav": "wav",
           ".mp3": "mp3", ".m4a": "m4a"}


class MediaError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def run(tool, *args, binary=None, timeout=600):
    local = Path(__file__).resolve().parents[1] / ".tools" / (tool + ".exe")
    try:
        result = subprocess.run(
            [binary or (str(local) if local.is_file() else tool), "-v", "error", *args],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
        )
    except FileNotFoundError:
        raise MediaError("missing_tool", f"Install {tool} and check PATH.")
    except subprocess.TimeoutExpired:
        raise MediaError("timeout", f"{tool} exceeded {timeout} seconds.")
    if result.returncode or result.stderr.strip():
        detail = result.stderr.decode(errors="replace")[:400].strip()
        raise MediaError("invalid_media", f"{tool} failed: {detail or 'check input and output permissions'}")
    return result.stdout


def input_args(path):
    return ["-protocol_whitelist", "file", "-format_whitelist",
            "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav", "-i", str(path)]


def inspect_media(path, max_bytes, *, binary=None, timeout=600):
    if not path.is_file():
        raise MediaError("missing_file", "Input must be an existing file.")
    ext = path.suffix.lower()
    if ext not in FORMATS:
        raise MediaError("unsupported", "Expected MP4, WebM, WAV, M4A or MP3.")
    size = path.stat().st_size
    if not 0 < size <= max_bytes:
        raise MediaError("invalid_size", f"Expected 1 to {max_bytes} bytes.")
    data = json.loads(run("ffprobe", "-of", "json", "-show_entries",
                          "format=format_name,duration:stream=index,codec_type,codec_name,sample_rate,channels,width,height,duration:stream_disposition=attached_pic",
                          *input_args(path), binary=binary, timeout=timeout))
    fmt = data["format"]
    streams = data.get("streams", [])
    video = [s for s in streams if s["codec_type"] == "video"
             and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if FORMATS[ext] not in fmt["format_name"].split(",") or (
            video and ext in {".mp3", ".wav", ".m4a"}):
        raise MediaError("format_mismatch", "Container or streams do not match extension.")
    if ext == ".webm":
        with path.open("rb") as source:
            if b"webm" not in source.read(256):
                raise MediaError("format_mismatch", "Missing WebM document type.")
    duration = float(fmt.get("duration", 0))
    if not math.isfinite(duration) or duration <= 0 or not (video or audio):
        raise MediaError("invalid_media", "No playable streams or valid duration.")
    return dict(size_bytes=size, duration_seconds=duration, format=ext[1:],
                has_audio=bool(audio), has_video=bool(video), streams=streams)

