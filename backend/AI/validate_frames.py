"""Offline dataset validation. All generated artifacts remain in AI/output."""
import json
from pathlib import Path
import tempfile
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.core.config import get_settings
from .media_intelligence.frame_extractor import extract_frames
from .media_intelligence.image_processor import OUTPUT
from .media_intelligence.media_validator import run
from .transcribe import _binary


def contact_sheet(path, name, frames):
    canvas = Image.new("RGB", (1080, 84 + 258*((len(frames)+2)//3)), "#132429")
    draw = ImageDraw.Draw(canvas)
    def font(size):
        try:
            return ImageFont.truetype("segoeui.ttf", size)
        except OSError:
            return ImageFont.load_default(size=size)
    draw.text((24, 14), name, fill="#fff6e6", font=font(24))
    draw.text((24, 49), "ANDAAZ SE    /    SOURCE FRAME TIMES    /    SECONDS",
              fill="#8bdacf", font=font(15))
    for i, frame in enumerate(frames):
        x, y = 18 + 354*(i%3), 84 + 258*(i//3)
        with Image.open(frame.path) as source:
            tile = ImageOps.contain(source, (336, 206))
            canvas.paste(tile, (x+(336-tile.width)//2, y+(206-tile.height)//2))
        draw.text((x, y+210), f"{i+1:02}     {frame.timestamp_seconds:.3f} s",
                  fill="#fff6e6", font=font(19))
    canvas.save(path, quality=91)


def validate(video, report, settings):
    start = perf_counter()
    job = extract_frames(video, settings=settings)
    elapsed = perf_counter()-start
    probe = json.loads(run("ffprobe", "-select_streams", "V:0", "-show_frames",
                           "-show_entries", "frame=pts_time:format=start_time", "-of", "json",
                           str(video), binary=_binary(settings.ffprobe_binary, "ffprobe"),
                           timeout=settings.media_extract_timeout_seconds))
    origin = float(probe["format"].get("start_time", 0))
    stats = job.stats
    sizes = set()
    if not job.frames or len(job.frames) > 12 or len(probe["frames"]) != stats["decoded"]:
        raise ValueError("Frame counts disagree")
    for frame, index in zip(job.frames, stats["source_indices"], strict=True):
        actual = float(probe["frames"][index]["pts_time"]) - origin
        if frame.timestamp_seconds is None or abs(actual-frame.timestamp_seconds) > .000001:
            raise ValueError("Source timestamp mismatch")
        with Image.open(frame.path) as image:
            image.load()
            if image.format != "JPEG" or max(image.size) > 768:
                raise ValueError("Unexpected output image")
            sizes.add(f"{image.width}x{image.height}")
    preview = video.stem + ".jpg"
    contact_sheet(report / preview, video.name, job.frames)
    info = dict(stats=stats, **job.as_internal_result(), elapsed_seconds=elapsed)
    (report / (video.stem+".json")).write_text(json.dumps(info, indent=2), encoding="utf8")
    size = sum(f.path.stat().st_size for f in job.frames)
    return (f"| [{video.name}]({preview}) | {stats['media']['duration_seconds']:.3f} | "
            f"{stats['width']}x{stats['height']} | {stats['candidates']} | {stats['duplicates']} | "
            f"{stats['capped']} | {len(job.frames)} | {', '.join(sorted(sizes))} | {size:,} | "
            f"{elapsed:.3f} | {len(job.frames)}/{len(job.frames)} | PASS |")


def main():
    settings = get_settings()
    dataset = Path(__file__).resolve().parents[1]/"data"/"AndaazSe_Dataset_Telugu_English_With_Videos"
    videos = sorted(p for p in dataset.rglob("*") if p.suffix.lower() in {".webm", ".mp4"})
    if len(videos) != 6:
        raise ValueError("Expected six cooking videos")
    OUTPUT.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="phase3-", dir=OUTPUT))
    print(folder, flush=True)
    lines = ["# Andaaz Se | Phase 3 validation", "",
             "File links open contact sheets. Each timestamp was compared by decoded frame index "
             "with FFprobe presentation time minus the container start, within one microsecond. "
             "Extraction time excludes independent verification and previews. Bytes count retained JPEGs only.",
             "", "| File | Duration s | Source px | Candidates | Duplicates | Over cap | Selected | JPEG px | Bytes | Seconds | Times matched | Result |",
             "|---|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---|"]
    failed = False
    for video in videos:
        try:
            line = validate(video, folder, settings)
        except Exception as exc:
            failed = True
            line = f"| {video.name} | - | - | - | - | - | - | - | - | - | {type(exc).__name__} | FAIL |"
        print(line, flush=True)
        lines.append(line)
    for preview in sorted(folder.glob("*.jpg")):
        lines.extend(["", f"![{preview.stem}]({preview.name})"])
    (folder/"report.md").write_text("\n".join(lines), encoding="utf8")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

