# Internal transcript matching

Use `AI.media_intelligence.transcript_normalizer.normalize_transcript(transcript)`
on the stored Whisper transcript dictionary. Supply `language_style="code_switched"`
when the recording is known to be mixed and pass through any prior review_reasons.
This local utility is separate from MediaAnalysisResult 1.0 and RecipeResult.
No API, worker or recipe consumer is connected to it.

- raw is a deep copy of the entire input, including any segment IDs, times,
  uncertainty and provider fields. Missing IDs and times stay absent.
- matching.items records the original substring, start and exclusive end
  offsets in the raw text, kind and canonical form. Offsets count Python
  Unicode characters, never seconds. Use raw for display and playback.
- matching.ingredients and matching.quantities are independent candidate
  lists. A null amount indicates no resolved number. Approximate expressions
  retain their own labels, without conversion to measured amounts.
- ambiguous lists known risky forms. unmapped includes ordinary words outside
  the vocabulary. Neither list supplies inferred ingredients. Review flags
  are intentionally conservative and can include harmless function words.
- The vocabulary in transcript_normalizer.py contains whole tokens and
  two-word expressions. It supports numbers one to ten and decimal digits.
  An article before a singular English measurement such as a cup maps to one.
  This is a lookup utility, not a general parser for ranges, fractions,
  negation, compound numbers or ingredient associations.

## Offline comparison

From backend, run `python -m AI.compare_normalization AI/output/quality-q8haow_5`.
A fresh ignored directory contains report.md and one JSON sidecar per trial.
The tool reads Phase 2.1 JSON only. It never sends audio or changes source files.

WER, CER and strict matches are copied from the earlier evaluation. Equivalent
matches count reference phrases present anywhere in the lookup view. A hit
does not establish that every mention, numeric relationship or word sense is
correct. A null match means no supported lookup for that reference.
For human review use `compare(record, verified=judgements)` with an explicit
mapping from reference phrases to boolean reviewer decisions for that trial.
The manual fraction counts true decisions over reviewed phrases only.
It remains null without labels. The evaluator never derives human decisions
from the dictionary. No normalized transcript replaces the original.

