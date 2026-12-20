"""Short reference-based ASR comparisons. Results stay in AI/output."""
import json
import tempfile
import time
import unicodedata
from pathlib import Path

from .transcribe import transcribe_file

VOCAB = "పోపు, జీలకర్ర, పసుపు, కరివేపాకు, teaspoon, tablespoon, simmer."


def normalize(text):
    chars = []
    text = unicodedata.normalize("NFC", text.casefold())
    for i, ch in enumerate(text):
        if ch in "\u200c\u200d":
            continue
        if ch.isdecimal():
            chars.append(str(unicodedata.decimal(ch)))
        elif ch in "./" and i and text[i-1].isdecimal() and text[i+1:i+2].isdecimal():
            chars.append(ch)
        elif ch in "'’" and i and text[i-1].isalpha() and text[i+1:i+2].isalpha():
            continue
        elif unicodedata.category(ch)[0] in "LMN":
            chars.append(ch)
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def edits(ref, hyp, trace=False):
    # Unit-cost Levenshtein distance with optional word-level backtracking.
    prev = list(range(len(hyp)+1))
    rows = [prev]
    for i, a in enumerate(ref, 1):
        row = [i]
        for j, b in enumerate(hyp, 1):
            row.append(min(prev[j]+1, row[-1]+1, prev[j-1]+(a != b)))
        if trace:
            rows.append(row)
        prev = row
    if not trace:
        return prev[-1]
    i, j = len(ref), len(hyp)
    changes = []
    while i or j:
        if i and j and ref[i-1] == hyp[j-1]:
            i -= 1
            j -= 1
        elif i and j and rows[i][j] == rows[i-1][j-1]+1:
            changes.append(["substitution", ref[i-1], hyp[j-1]])
            i -= 1
            j -= 1
        elif i and rows[i][j] == rows[i-1][j]+1:
            changes.append(["missing", ref[i-1], ""])
            i -= 1
        else:
            changes.append(["insertion", "", hyp[j-1]])
            j -= 1
    return changes[::-1]


def score(sample, transcript, duration):
    ref, hyp = map(normalize, (sample["reference"], transcript["text"]))
    if not ref:
        raise ValueError("Reference must contain words")
    changes = edits(ref.split(), hyp.split(), True)
    a, b = ref.replace(" ", ""), hyp.replace(" ", "")
    segments = transcript["segments"]
    times = [(s["start_seconds"], s["end_seconds"]) for s in segments]
    timing = {"ordered_and_in_bounds": (all(0 <= x < y <= duration+.1 for x,y in times)
                                        and times == sorted(times)) if times else None}
    expected = sample.get("times")
    if expected and len(expected) == len(times):
        timing["boundary_mae_seconds"] = sum(abs(x-y) for pair, target in zip(times, expected)
                                              for x,y in zip(pair, target)) / (2*len(times))
    terms = {kind: {term: f" {normalize(term)} " in f" {hyp} " for term in sample[kind]}
             if sample.get(kind) else None for kind in ("ingredients", "quantities", "pairs")}
    return dict(wer=len(changes)/len(ref.split()), cer=edits(a,b)/len(a),
                word_edits=changes, timing=timing, **terms)


def evaluate(samples):
    """One automatic request per short clip, plus explicitly selected comparisons."""
    root = Path(__file__).parent / "output"
    root.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root, prefix="quality-"))
    for i, sample in enumerate(samples):
        if not normalize(sample["reference"]):
            raise ValueError("Missing reference")
        variants = {"auto": {}}
        if sample.get("language") in ("te", "en"):
            variants["hint"] = {"language": sample["language"]}
        if sample.get("test_prompt"):
            variants["prompt"] = {"prompt": VOCAB}
        for name, options in variants.items():
            start = time.perf_counter()
            result = transcribe_file(sample["file"], **options)
            record = dict(sample=sample, variant=name, options=options, result=result,
                          latency_seconds=time.perf_counter()-start)
            if result.get("transcript"):
                record["scores"] = score(sample, result["transcript"], result["metadata"]["duration_seconds"])
            with (folder / f"{i}-{name}.json").open("x", encoding="utf8") as file:
                json.dump(record, file, ensure_ascii=False, indent=2)
            if not result.get("transcript"):
                break
    return folder

