from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from AI.media_intelligence.frame_extractor import Candidate, _select, extract_frames
from AI.media_intelligence.image_processor import OUTPUT
from AI.media_intelligence.media_validator import MediaError, run


class FrameTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make(self, name, graph):
        path = self.root / name
        run("ffmpeg", "-f", "lavfi", "-i", graph, "-an", str(path))
        return path

    def test_short_muted_mp4_and_webm(self):
        for ext in ("mp4", "webm"):
            video = self.make("clip." + ext, "testsrc2=s=160x90:r=10:d=0.8")
            with extract_frames(video) as job:
                self.assertFalse(job.stats["media"]["has_audio"])
                self.assertEqual(len({f.frame_id for f in job.frames}), 3)
                self.assertEqual([f.timestamp_seconds for f in job.frames], [0, .3, .7])
                for f in job.frames:
                    with Image.open(f.path) as image:
                        image.verify()
            self.assertFalse(job.directory.exists())
            self.assertTrue(video.exists())

    def test_duplicate_frames(self):
        path = self.make("still.mp4", "color=blue:s=64x48:r=5:d=6")
        with extract_frames(path, interval=1) as job:
            self.assertEqual(len(job.frames), 1)
            self.assertGreaterEqual(job.stats["duplicates"], 2)
            self.assertEqual(len(list(job.directory.iterdir())), 1)

    def test_scene_cut_between_samples(self):
        path = self.make("cut.mp4", "color=black:s=96x64:r=10:d=1[a];"
                         "color=white:s=96x64:r=10:d=4[b];[a][b]concat=n=2:v=1:a=0")
        with extract_frames(path) as job:
            self.assertIn(1.0, [f.timestamp_seconds for f in job.frames
                                if f.extraction_method == "scene_change"])

    def test_long_and_unknown_timestamps(self):
        frames = [Candidate(i, i, i/10, 0) for i in range(36001)]
        chosen, _ = _select(frames, 5, 12, .35)
        self.assertEqual(len(chosen), 12)
        self.assertEqual((chosen[0].seconds, chosen[-1].seconds), (0, 3600))
        undated = [Candidate(i, None, None, 0) for i in range(25)]
        selected, _ = _select(undated, 5, 12, .35)
        self.assertTrue(all(f.seconds is None for f in selected))

    def test_invalid_and_partial_cleanup(self):
        bad = self.root / "bad.mp4"
        bad.write_bytes(b"corrupt")
        with self.assertRaises(MediaError):
            extract_frames(bad)
        video = self.make("clip.mp4", "testsrc2=s=96x64:r=5:d=1")
        before = set(OUTPUT.glob("frames-*"))
        with patch("AI.media_intelligence.frame_extractor.validate_image", side_effect=ValueError):
            with self.assertRaises(ValueError):
                extract_frames(video)
        self.assertEqual(set(OUTPUT.glob("frames-*")), before)

