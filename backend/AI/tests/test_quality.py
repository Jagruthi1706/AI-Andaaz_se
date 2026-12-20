import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from AI.evaluate import score, normalize
from AI.media_intelligence.media_validator import run
from AI.speech_quality import review
from AI.transcribe import transcribe_file
from app.core.config import Settings


class QualityTests(unittest.TestCase):
    def test_skip_unusable(self):
        with tempfile.TemporaryDirectory() as tmp, patch("httpx.post") as post, patch(
                "AI.transcribe.get_settings", return_value=Settings(groq_api_key="offline")):
            for idx, source in enumerate(("anullsrc=d=1", "sine=duration=1",
                                           "anoisesrc=d=1:a=0.0001")):
                p = Path(tmp) / f"{idx}.wav"
                run("ffmpeg", "-f", "lavfi", "-i", source, str(p))
                result = transcribe_file(p)
                self.assertEqual(result["status"], "no_usable_speech")
                self.assertIsNone(result["transcript"])
            post.assert_not_called()

    def test_languages(self):
        for lang in ("Norwegian Nynorsk", "Javanese", "fr", "English"):
            flags = review({"detected_languages": ["te", lang], "segments": []}, [])
            self.assertEqual("unexpected_language" in flags, lang != "English")
        self.assertIn("unknown_language", review({"detected_languages": [], "segments": []}, []))

    def test_hints_and_confidence(self):
        with tempfile.TemporaryDirectory() as tmp, patch("httpx.post") as post, patch(
                "AI.transcribe.get_settings", return_value=Settings(groq_api_key="offline")):
            p = Path(tmp) / "clip.wav"
            run("ffmpeg", "-f", "lavfi", "-i", "sine=duration=2", "-af", "tremolo=f=4:d=0.6", str(p))
            post.return_value = httpx.Response(200, json={"text": "ఉప్పు mix", "language": "te",
                "segments": [{"text": "ఉప్పు mix", "start": 0, "end": 1,
                              "no_speech_prob": .8, "avg_logprob": -1.5, "compression_ratio": 3}]})
            for lang in (None, "te", "en"):
                result = transcribe_file(p, language=lang, prompt="ఉప్పు" if lang else None)
                data = post.call_args.kwargs["data"]
                self.assertEqual(data.get("language"), lang)
                self.assertEqual("prompt" in data, bool(lang))
                self.assertTrue(result["requires_review"])
                self.assertEqual(result["transcript"]["text"], "ఉప్పు mix")
                self.assertTrue({"low_confidence", "possible_non_speech", "high_repetition"}
                                <= set(result["review_reasons"]))

    def test_normalization(self):
        self.assertEqual(normalize("ఉప్పు, UPPU! ౧.౫ tsp."), "ఉప్పు uppu 1.5 tsp")
        self.assertNotEqual(normalize("1/2"), normalize("12"))

    def test_scores(self):
        result = score({"reference": "add salt now", "ingredients": ["salt"], "times": [[0,1]]},
                       {"text": "add malt now", "segments": [{"start_seconds": 0, "end_seconds": .8}]}, 1)
        self.assertAlmostEqual(result["wer"], 1/3)
        self.assertAlmostEqual(result["cer"], 1/10)
        self.assertAlmostEqual(result["timing"]["boundary_mae_seconds"], .1)
        self.assertFalse(result["ingredients"]["salt"])
        self.assertEqual(result["word_edits"], [["substitution", "salt", "malt"]])

