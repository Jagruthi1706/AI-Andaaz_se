import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from AI.transcribe import transcribe_file
from AI.media_intelligence.media_validator import run
from app.core.config import Settings


class WhisperTests(unittest.TestCase):
    def start_patch(self, target):
        replacement = patch(target)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "sample.wav"
        # Vary the level so this transport fixture isn't a stationary tone.
        run("ffmpeg", "-f", "lavfi", "-i", "sine=duration=3", "-af", "tremolo=f=4:d=0.6", str(self.source))
        self.config = self.start_patch("AI.transcribe.get_settings")
        self.config.return_value = Settings(
            groq_api_key="offline-placeholder", groq_request_timeout_seconds=9,
            groq_transcription_model="whisper-large-v3-turbo",
            audio_chunk_max_duration_seconds=2, audio_chunk_overlap_seconds=0.5)
        self.post = self.start_patch("app.services.transcription_provider.httpx.post")

    def test_real_flac_and_timeline(self):
        paths = []

        def reply(url, **kwargs):
            self.assertEqual(kwargs["timeout"], 9)
            self.assertEqual(kwargs["data"]["model"], "whisper-large-v3-turbo")
            _, stream, mime = kwargs["files"]["file"]
            paths.append(Path(stream.name))
            self.assertEqual(mime, "audio/flac")
            self.assertEqual(stream.read(4), b"fLaC")
            text = "ఉప్పు" if len(paths) == 1 else "mix"
            return httpx.Response(200, json={"text": text, "language": "te",
                "segments": [{"start": 0, "end": 0.4, "text": text}]})

        self.post.side_effect = reply
        result = transcribe_file(self.source)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["transcript"]["text"], "ఉప్పు mix")
        self.assertEqual(result["transcript"]["segments"][1]["start_seconds"], 1.5)
        self.assertFalse(any(p.exists() for p in paths))

    def test_missing_key(self):
        self.config.return_value = Settings(groq_api_key=None)
        self.assertEqual(transcribe_file(self.source)["error"]["code"], "provider_not_configured")
        self.post.assert_not_called()

    def test_timeout_is_safe(self):
        self.post.side_effect = httpx.ReadTimeout("offline-placeholder")
        response = transcribe_file(self.source)
        self.assertEqual(response["error"]["code"], "provider_timeout")
        self.assertNotIn("offline-placeholder", json.dumps(response))
        self.assertFalse(Path(self.post.call_args.kwargs["files"]["file"][1].name).exists())

    def test_dataset_offline(self):
        root = Path(__file__).resolve().parents[2] / "data" / "AndaazSe_Dataset_Telugu_English_With_Videos"
        if not root.exists():
            self.skipTest("Local recipe dataset unavailable")
        self.config.return_value = Settings(groq_api_key="offline-placeholder")
        self.post.return_value = httpx.Response(200, json={"text": "fixture", "language": "te"})
        videos = sorted(root.rglob("*.webm")) + sorted(root.rglob("*visual_only.mp4"))
        self.assertEqual(len(videos), 6)
        for video in videos:
            with self.subTest(video=video.name):
                self.post.reset_mock()
                result = transcribe_file(video)
                self.assertTrue(result["ok"], result)
                muted = video.suffix == ".mp4"
                self.assertEqual(result["status"], "no_audio" if muted else "transcribed")
                self.assertEqual(self.post.call_count, 0 if muted else 1)

