# Phase 2.1 | Speech quality

Install AI/requirements.txt alongside the backend dependencies. Only the local AI
transcription command uses these checks. The existing backend worker is unchanged.
Automatic language detection is the default. An optional --language te or
--language en guides known monolingual audio. --prompt supplies vocabulary.
A language returned after a hint is conditioned on that hint. A single language
label cannot establish whether both languages in a mixed clip were recognized.
Keep the original script and do not translate predictions.

## Decision rules

For each prepared chunk, use aggressive WebRTC VAD on 30 ms frames of mono
16 kHz PCM. Ignore frames below -55 dBFS RMS. Skip quiet chunks, fewer than
240 ms of voice-like frames, or a nearly constant level and zero-crossing
count consistent with a steady tone. This can miss soft or brief speech.
Music can pass. Flag sparse or sustained activity, weak levels and clipping.
Skipped chunks retain timeline offsets. The review decision applies to the
whole recording. A transcribed status only indicates that text was returned.
Never consume a result as verified speech when requires_review is true.

Keep raw segment indicators separate from overlap-merged text. Flag missing
indicators, no_speech_prob >= 0.6, avg_logprob <= -1, compression_ratio > 2.4,
repetition, suspicious times, preparation warnings and unexpected languages.
These are heuristic cutoffs, not calibrated probabilities of accuracy.
Confidence checks occur after each provider response becomes available.
The shared response parser can reject invalid timestamps or empty text.

## Evaluation protocol

AI.evaluate.evaluate takes a list of dictionaries with file and reference.
For the two known monolingual clips set language to te or en for an additional
hint trial. Omit language for mixed speech and set test_prompt to true for
a second automatic trial with fixed regional vocabulary. This gives six
submissions for three usable single-chunk samples. No reference text is
sent as a prompt. Compare each variant with its own automatic baseline.
Do not infer a general improvement from one recording.
Outputs include original text, timings, review flags, errors and latency
in a unique ignored AI/output directory. Do not commit personal recordings.

For short samples, normalize both strings using case folding and Unicode NFC,
retain Telugu vowel signs, map decimal digits to ASCII, preserve decimal
points and fraction slashes between digits, remove joiners and internal
apostrophes, and collapse punctuation and whitespace. Romanized Telugu
remains Latin script. Do not treat transliterations or synonyms as identical.
WER is the minimum word insertions, deletions and substitutions divided by
reference words. CER uses Unicode code points excluding spaces, divided by
reference code points. Insertions are possible hallucinations, not proof.
Optional ingredients, quantities and pairs lists are scored by exact normalized
phrase presence. Manually review alternate spellings, unit equivalences and
ingredient associations. Missing labels remain unscored.

Segment order and bounds are structural checks with 100 ms end tolerance.
Supply times as aligned [start, end] pairs in seconds for the same segmentation
to measure mean absolute boundary error. Without aligned timing labels, actual
word or segment alignment accuracy is unknown. Latency measures local
processing plus the provider request, excluding scoring and report writing.

