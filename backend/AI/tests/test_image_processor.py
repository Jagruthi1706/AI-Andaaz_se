from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from app.core.config import Settings
from app.services.visual_media import VisualMediaError
from AI.media_intelligence.image_processor import process_photo


class PhotoTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_jpeg_exif_and_lifetime(self):
        source = self.root / "portrait.jpeg"
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private author"
        Image.new("RGB", (1600, 800), "red").save(source, exif=exif)
        original = source.read_bytes()
        job = process_photo(source)
        self.addCleanup(job.cleanup)
        frame = job.as_internal_result()["frames"][0]
        self.assertEqual(set(frame), {"frame_id", "timestamp_seconds", "image_path"})
        self.assertIsNone(frame["timestamp_seconds"])
        with Image.open(frame["image_path"]) as result:
            self.assertEqual(result.size, (384, 768))
            self.assertFalse(result.getexif())
        job.cleanup()
        self.assertFalse(job.directory.exists())
        self.assertEqual(source.read_bytes(), original)
        with self.assertRaises(RuntimeError):
            job.as_internal_result()

    def test_png_transparency_and_small_images(self):
        source = self.root / "input.png"
        Image.new("RGBA", (91, 39), (0, 0, 0, 0)).save(source)
        with process_photo(source) as job:
            with Image.open(job.frames[0].path) as result:
                self.assertEqual(result.size, (91, 39))
                self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))

    def test_corrupt_mismatch_and_limits(self):
        source = self.root / "input.jpg"
        Image.new("RGB", (200, 100)).save(source)
        with self.assertRaises(VisualMediaError):
            process_photo(source, settings=Settings(image_max_pixels=100))
        source.write_bytes(source.read_bytes()[:-100])
        with self.assertRaises(VisualMediaError):
            process_photo(source)
        Image.new("RGB", (20, 20)).save(source, format="PNG")
        with self.assertRaises(VisualMediaError):
            process_photo(source)

