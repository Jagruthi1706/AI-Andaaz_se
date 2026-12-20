"""Local photo preparation and ownership of private frame directories."""
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from PIL import Image, ImageOps

from app.core.config import get_settings
from app.services.visual_media import PreparedImage, VideoFrame, VisualMediaError


OUTPUT = Path(__file__).resolve().parents[1] / "output"
FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}


class FrameJob:
    """Keep files until the owner explicitly closes the job after all consumers finish."""

    def __init__(self):
        OUTPUT.mkdir(exist_ok=True)
        self._directory = Path(tempfile.mkdtemp(prefix="frames-", dir=OUTPUT))
        self.frames = []
        self.stats = {}
        self.closed = False

    @property
    def directory(self):
        return self._directory

    def add(self, path, timestamp, method):
        if self.closed or path.resolve().parent != self.directory or not path.is_file():
            raise ValueError("Frame outside active job")
        self.frames.append(VideoFrame(uuid4().hex, path, timestamp, method))

    def as_internal_result(self):
        if self.closed:
            raise RuntimeError("Frame job is closed")
        return {"frames": [dict(frame_id=f.frame_id, timestamp_seconds=f.timestamp_seconds,
                                image_path=str(f.path)) for f in self.frames]}

    def cleanup(self):
        if not self.closed:
            if self.directory.resolve().parent != OUTPUT or not self.directory.name.startswith("frames-"):
                raise ValueError("Invalid job location")
            shutil.rmtree(self.directory)
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cleanup()


def check_dimension(limit, settings):
    if type(limit) is not int or not 1 <= limit <= settings.image_max_dimension:
        raise ValueError("Invalid output dimension")


def validate_image(path, settings):
    path = Path(path)
    expected = FORMATS.get(path.suffix.lower())
    if not expected or not path.is_file() or not 0 < path.stat().st_size <= settings.image_max_size_bytes:
        raise VisualMediaError("invalid_image", "Expected a readable JPEG or PNG within the size limit")
    try:
        with Image.open(path, formats=[expected]) as image:
            if (max(image.size) > settings.image_max_dimension or
                    image.width * image.height > settings.image_max_pixels or
                    getattr(image, "is_animated", False)):
                raise VisualMediaError("invalid_dimensions", "Unsupported dimensions or animated image")
            image.verify()
        with Image.open(path, formats=[expected]) as image:
            image.load()
            return PreparedImage(path, image.width, image.height, Image.MIME[expected])
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise VisualMediaError("invalid_image", "Image cannot be decoded") from exc


def process_photo(source, *, max_dimension=768, settings=None):
    settings = settings or get_settings()
    check_dimension(max_dimension, settings)
    photo = validate_image(source, settings)
    job = FrameJob()
    try:
        output = job.directory / "photo.jpg"
        with Image.open(photo.path) as original:
            oriented = ImageOps.exif_transpose(original)
            oriented.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            rgba = oriented.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            clean.save(output, quality=88, optimize=True)
        validate_image(output, settings)
        job.add(output, None, "photo")
        return job
    except BaseException:
        job.cleanup()
        raise

