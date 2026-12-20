"""Offline speech screening and conservative Whisper review flags."""
from array import array
from collections import Counter
import math

import webrtcvad

from .media_intelligence.media_validator import run


def screen(chunk, settings):
    pcm = run("ffmpeg", "-nostdin", "-i", str(chunk.path), "-ac", "1",
              "-ar", "16000", "-f", "s16le", "-", binary=settings.ffmpeg_binary,
              timeout=settings.audio_preparation_timeout_seconds)
    vad = webrtcvad.Vad(3)
    active = []
    levels = []
    crossings = []
    peak = -100
    clipped = 0
    # 30 ms, mono signed 16-bit samples.
    for start in range(0, len(pcm) - 959, 960):
        frame = pcm[start:start + 960]
        samples = array("h", frame)
        db = 10 * math.log10(max(1, sum(x*x for x in samples) / 480) / 32768**2)
        peak = max(peak, db)
        if db >= -55:
            levels.append(db)
            crossings.append(sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:])))
        clipped += sum(abs(x) >= 32760 for x in samples)
        active.append(vad.is_speech(frame, 16000) and db >= -55)
    seconds = sum(active) * .03
    ratio = sum(active) / max(1, len(active))
    reason = None
    if peak < -55:
        reason = "silent_or_too_quiet"
    elif seconds < .24:
        reason = "insufficient_voice"
    elif max(levels) - min(levels) < .5 and max(crossings) - min(crossings) <= 2:
        reason = "stationary_tone"
    flags = []
    if ratio < .1:
        flags.append("sparse_voice")
    if ratio > .95 and seconds > 10:
        flags.append("continuous_activity")
    if peak < -35:
        flags.append("low_level")
    if clipped > .01 * len(pcm) / 2:
        flags.append("clipping")
    return dict(index=chunk.index, start=chunk.start_seconds, end=chunk.end_seconds,
                voice_seconds=round(seconds, 3), voice_fraction=round(ratio, 4),
                max_frame_dbfs=round(peak, 1), skip=reason, flags=flags)


def review(transcript, diagnostics):
    flags = set()
    languages = transcript["detected_languages"]
    if not languages:
        flags.add("unknown_language")
    if any(lang.casefold() not in {"te", "telugu", "en", "english"} for lang in languages):
        flags.add("unexpected_language")
    segments = transcript["segments"]
    if not segments or not diagnostics or transcript.get("processing_info", {}).get("chunks_without_segments"):
        flags.add("missing_segment_metadata")
    counts = Counter(s["text"].casefold().strip() for s in segments)
    if any(n >= 3 for n in counts.values()):
        flags.add("repeated_segment")
    for item in diagnostics:
        if item["no_speech_prob"] is None or item["avg_logprob"] is None:
            flags.add("missing_confidence")
        if (item["no_speech_prob"] or 0) >= .6:
            flags.add("possible_non_speech")
        if (item["avg_logprob"] or 0) <= -1:
            flags.add("low_confidence")
        if (item["compression_ratio"] or 0) > 2.4:
            flags.add("high_repetition")
        if item["end"] <= item["start"] or item["end"] > item["chunk_end"] + .1:
            flags.add("suspect_timing")
    return flags

