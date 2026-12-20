"""Bounded local frame selection using decoded presentation timestamps."""
from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import re

from PIL import Image, ImageChops, ImageStat

from app.core.config import get_settings
from app.services.visual_media import VisualMediaError
from ..transcribe import _binary
from .image_processor import FrameJob, check_dimension, validate_image
from .media_validator import inspect_media, input_args, run


@dataclass(frozen=True)
class Candidate:
    index: int
    pts: int | None
    seconds: float | None
    score: float


def _scan(path, settings, ffmpeg, ffprobe):
    info = json.loads(run("ffprobe", "-select_streams", "V:0", "-show_entries",
                          "stream=time_base:format=start_time", "-of", "json",
                          *input_args(path), binary=ffprobe, timeout=settings.media_probe_timeout_seconds))
    tick = Fraction(info["streams"][0]["time_base"])
    origin = float(info["format"].get("start_time", 0))
    # Decode a reduced stream for cut scores. Only metadata leaves this pass.
    graph = ("scale=160:-2,select='gte(scene,0)',"
             "metadata=print:key=lavfi.scene_score:file=-")
    data = run("ffmpeg", "-nostdin", "-xerror", "-copyts", *input_args(path),
               "-map", "0:V:0", "-vf", graph, "-f", "null", "-",
               binary=ffmpeg, timeout=settings.media_extract_timeout_seconds)
    frames = []
    for n, raw, score in re.findall(rb"frame:(\d+)\s+pts:(\S+)[^\n]*\nlavfi.scene_score=([\d.]+)", data):
        if int(n) != len(frames):
            raise VisualMediaError("frame_scan", "Incomplete frame metadata")
        pts = None if raw == b"NOPTS" else int(raw)
        seconds = None if pts is None else round(float(pts * tick) - origin, 9)
        frames.append(Candidate(int(n), pts, seconds, float(score)))
    if not frames:
        raise VisualMediaError("no_video_frames", "No decoded video frames")
    return frames


def _select(frames, interval, maximum, threshold):
    timed = all(f.seconds is not None for f in frames)
    def position(f):
        return f.seconds if timed else f.index

    start, end = position(frames[0]), position(frames[-1])
    span = end - start
    count = min(len(frames), maximum, max(3, math.ceil(span / interval) + 1) if timed else maximum)
    targets = [start + span * i / (count-1) for i in range(count)] if count > 1 else [(start+end)/2]
    chosen = {min(frames, key=lambda f: abs(position(f)-t)) for t in targets}
    anchors = {min(chosen, key=lambda f: abs(position(f)-t)) for t in (start, (start+end)/2, end)}
    # Keep extra cut candidates near distinct stages and reserve the endpoints.
    spacing = span / max(1, count-1) * .15
    for f in sorted((f for f in frames if f.score >= threshold), key=lambda f: -f.score):
        if len(chosen) >= maximum * 2:
            break
        if all(abs(position(f)-position(c)) > spacing for c in chosen):
            chosen.add(f)
    return sorted(chosen, key=position), anchors


def _decode(path, candidates, job, dimension, settings, ffmpeg):
    selection = "+".join(f"eq(n,{f.index})" for f in candidates)
    graph = (f"select='{selection}',metadata=add:key=selected:value=1,"
             "metadata=print:key=selected:file=-,"
             f"scale='min(iw,{dimension})':'min(ih,{dimension})':force_original_aspect_ratio=decrease")
    raw = run("ffmpeg", "-nostdin", "-xerror", "-copyts", *input_args(path),
              "-map", "0:V:0", "-vf", graph, "-fps_mode", "passthrough", "-q:v", "3",
              "-map_metadata", "-1", str(job.directory / "frame_%04d.jpg"),
              binary=ffmpeg, timeout=settings.media_extract_timeout_seconds)
    pts = re.findall(rb"frame:\d+\s+pts:(\S+)", raw)
    paths = sorted(job.directory.glob("frame_*.jpg"))
    if len(paths) != len(candidates) or len(pts) != len(paths):
        raise VisualMediaError("frame_count", "Decoded frame count mismatch")
    for f, stamp, image in zip(candidates, pts, paths):
        if f.pts is not None and str(f.pts).encode() != stamp:
            raise VisualMediaError("frame_time", "Decoded frame timestamp changed")
        validate_image(image, settings)
    return dict(zip(candidates, paths))


def _deduplicate(files):
    kept = {}
    previous = None
    for frame, path in files.items():
        with Image.open(path) as image:
            pixels = image.convert("RGB")
        if previous is not None and pixels.size == previous.size:
            diff = ImageChops.difference(pixels, previous)
            # Only adjacent candidates, with tight global and local limits.
            if max(v for _, v in diff.getextrema()) <= 6 and max(ImageStat.Stat(diff).mean) < .35:
                path.unlink()
                continue
        kept[frame] = path
        previous = pixels
    return kept


def extract_frames(source, *, interval=5, max_frames=12, max_dimension=768,
                   scene_threshold=None, settings=None):
    settings = settings or get_settings()
    check_dimension(max_dimension, settings)
    threshold = settings.visual_scene_threshold if scene_threshold is None else scene_threshold
    if not (math.isfinite(interval) and interval > 0 and 0 < threshold <= 1
            and type(max_frames) is int and 1 <= max_frames <= 128):
        raise ValueError("Invalid interval, scene threshold or frame cap")
    path = Path(source).resolve()
    if path.suffix.lower() not in {".webm", ".mp4"}:
        raise VisualMediaError("unsupported_video", "Expected MP4 or WebM")
    ffmpeg = _binary(settings.ffmpeg_binary, "ffmpeg")
    ffprobe = _binary(settings.ffprobe_binary, "ffprobe")
    media = inspect_media(path, settings.max_upload_size_bytes, binary=ffprobe,
                          timeout=settings.media_probe_timeout_seconds)
    if not media["has_video"] or media["duration_seconds"] > settings.media_max_duration_seconds:
        raise VisualMediaError("invalid_video", "Missing video stream or duration exceeds backend limit")
    stream = next(s for s in media["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic"))
    if stream["width"] * stream["height"] > settings.image_max_pixels:
        raise VisualMediaError("invalid_dimensions", "Video exceeds pixel limit")
    frames = _scan(path, settings, ffmpeg, ffprobe)
    candidates, anchors = _select(frames, interval, max_frames, threshold)
    job = FrameJob()
    try:
        files = _decode(path, candidates, job, max_dimension, settings, ffmpeg)
        unique = _deduplicate(files)
        keep = set(anchors).intersection(unique)
        # Fill the largest remaining gaps, with a modest preference for cuts.
        while len(keep) < min(max_frames, len(unique)):
            def priority(f):
                distance = min((abs(f.index-k.index) for k in keep), default=1)
                return (distance * (1.5 if f.score >= threshold else 1), -f.index)
            keep.add(max(unique.keys()-keep, key=priority))
        for f, image in unique.items():
            if f in keep:
                job.add(image, f.seconds, "scene_change" if f.score >= threshold else "periodic")
            else:
                image.unlink()
        job.stats = dict(media=media, width=stream["width"], height=stream["height"],
                         candidates=len(files), duplicates=len(files)-len(unique),
                         capped=len(unique)-len(keep), decoded=len(frames),
                         source_indices=[f.index for f in unique if f in keep])
        return job
    except BaseException:
        job.cleanup()
        raise

