from copy import deepcopy
import unittest

from AI.compare_normalization import compare
from AI.media_intelligence.transcript_normalizer import matching_view, normalize_transcript


def quantities(text):
    return [q["canonical"] for q in matching_view(text)["quantities"]]


class NormalizationTests(unittest.TestCase):
    def test_script_and_phrase_boundaries(self):
        view = matching_view("కప్ వాటర్ సాల్ట్ మీడియం ఫ్లేమ్")
        self.assertEqual([x["canonical"] for x in view["items"]],
                         ["cup", "water", "salt", "medium flame"])
        self.assertEqual(matching_view("salted waterfall")["ingredients"], [])

    def test_romanized(self):
        self.assertEqual(matching_view("Biyyam neellu UPPU")["ingredients"], ["rice", "water", "salt"])
        self.assertEqual(quantities("rendu kappulu"), ["2 cup"])

    def test_quantities(self):
        for expression in ("One cup", "1 cup", "A cup", "ఒక కప్", "౧ కప్పు"):
            self.assertEqual(quantities(expression), ["1 cup"])
        for expression in ("two cups", "2 cups", "టూ కప్స్", "రెండు కప్పుల"):
            self.assertEqual(quantities(expression), ["2 cup"])
        for n in ("ఫైవ్", "five", "ఐదు", "aidu", "౫"):
            self.assertEqual(quantities(n + " cups"), ["5 cup"])

    def test_approximate(self):
        for phrase in ("కొంచెం", "a pinch", "handful", "andaaz se"):
            item = matching_view(phrase)["quantities"][0]
            self.assertEqual(item["original"], phrase)
            self.assertTrue(item["approximate"])
            self.assertIsNone(item["amount"])

    def test_unknown_and_ambiguous(self):
        view = normalize_transcript({"text": "రాస్ UnknownFood", "source_language": "en"})
        self.assertEqual(view["matching"]["ambiguous"], ["రాస్"])
        self.assertEqual(view["matching"]["unmapped"], ["UnknownFood"])
        self.assertNotIn("rice", view["matching"]["ingredients"])
        self.assertIn("ambiguous_expression", view["review_reasons"])

    def test_no_mutation_or_invented_ids(self):
        raw = {"text": "కప్", "segments": [{"id": "007", "start": 0.123456, "end": 2,
                "text": "కప్", "unknown": [1]}, {"text": "..." }]}
        before = deepcopy(raw)
        result = normalize_transcript(raw)
        self.assertEqual(result["raw"], before)
        result["raw"]["segments"][0]["unknown"].append(2)
        self.assertEqual(raw, before)

    def test_no_inferred_amount(self):
        for phrase in ("salt", "cup water", "about 2 cups", "1-2 cups", "1 1/2 cups"):
            result = normalize_transcript({"text": phrase, "source_language": "en"})
            self.assertIn("missing_or_uncertain_quantity", result["review_reasons"])
            self.assertNotIn("2 cup", quantities(phrase))

    def test_review_independent_of_confidence(self):
        for lang, style in (("te", "single"), ("English", "code_switched")):
            result = normalize_transcript({"text": "1 cup rice", "source_language": lang,
                                           "segments": [{"uncertain": False}]}, language_style=style)
            self.assertTrue(result["requires_review"])

    def test_metrics_separate_from_manual_verification(self):
        record = {"sample": {"ingredients": ["water"], "quantities": ["one cup"]},
                  "result": {"transcript": {"text": "a cup వాటర్"}},
                  "scores": {"wer": .9, "cer": .5, "ingredients": {"water": False},
                             "quantities": {"one cup": False}}}
        before = deepcopy(record)
        row = compare(record)
        self.assertEqual((row["wer"], row["cer"]), (.9, .5))
        self.assertIsNone(row["manual"]["preserved_fraction"])
        self.assertTrue(row["matches"]["ingredients"][0]["equivalent"])
        self.assertEqual(compare(record, verified={"water": True, "one cup": False})
                         ["manual"]["preserved_fraction"], .5)
        self.assertEqual(record, before)

