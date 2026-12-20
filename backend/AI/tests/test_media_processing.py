import tempfile
import unittest
import wave
from pathlib import Path

from AI.media_intelligence.media_validator import run
from AI.media_intelligence.processor import process_media


def fixture(path, silent=False):
    args = []
    if path.suffix in (".mp4", ".webm"):
        args += ["-f", "lavfi", "-i", "color=navy:size=96x64:rate=10"]
    if not silent:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-ac", "2"]
    run("ffmpeg", "-n", *args, "-t", "2.4", str(path))


class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "results"

    def verify(self, ext, chunk=600):
        path = self.root / ("test clip." + ext)
        fixture(path)
        result = process_media(path, self.out, chunk_seconds=chunk)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["metadata"]["has_audio"])
        self.assertEqual(result["metadata"]["has_video"], ext in ("mp4", "webm"))
        self.assertAlmostEqual(result["metadata"]["duration_seconds"], 2.4, delta=.1)
        self.assertEqual(len(result["chunks"]), 3 if chunk == 1 else 1)
        total = 0
        for item in result["chunks"]:
            self.assertEqual(item["start_seconds"], total / 16000)
            with wave.open(str(Path(result["output_dir"]) / item["file"])) as wav:
                self.assertEqual(wav.getparams()[:3], (1, 2, 16000))
                self.assertEqual(wav.getcomptype(), "NONE")
                self.assertTrue(any(wav.readframes(wav.getnframes())))
                total += wav.getnframes()
        self.assertAlmostEqual(total / 16000, 2.4, delta=.08)

    def test_mp4(self):
        self.verify("mp4")

    def test_webm(self):
        self.verify("webm")

    def test_audio(self):
        for ext in ("wav", "mp3", "m4a"):
            with self.subTest(ext=ext):
                self.verify(ext)

    def test_split(self):
        self.verify("wav", 1)

    def check_error(self, path, code, **kwargs):
        result = process_media(path, self.out, **kwargs)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["code"], code, result)
        self.assertFalse(self.out.exists() and any(self.out.iterdir()))
        return result

    def test_silent_video(self):
        path = self.root / "silent.mp4"
        fixture(path, silent=True)
        self.assertFalse(self.check_error(path, "no_audio")["metadata"]["has_audio"])

    def test_invalid_inputs(self):
        path = self.root / "broken.mp4"
        self.check_error(path, "missing_file")
        path.touch()
        self.check_error(path, "invalid_size")
        path.write_bytes(b"broken data")
        self.check_error(path, "invalid_size", max_bytes=2)
        self.check_error(path, "invalid_media")
        self.check_error(path.rename(path.with_suffix(".txt")), "unsupported")

    def test_mismatch(self):
        path = self.root / "input.wav"
        fixture(path)
        self.check_error(path.rename(path.with_suffix(".mp3")), "format_mismatch")

    def test_truncated_audio(self):
        path = self.root / "short.wav"
        fixture(path)
        path.write_bytes(path.read_bytes()[:10001])
        self.check_error(path, "invalid_media")

