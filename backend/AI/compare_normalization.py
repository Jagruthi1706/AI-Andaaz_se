"""Offline comparison of stored Phase 2.1 results. No speech provider dependency."""
from pathlib import Path
import json
import tempfile

from .media_intelligence.transcript_normalizer import GROUPS, matching_view, normalize_transcript


def compare(record, *, verified=None):
    sample, result = record["sample"], record["result"]
    raw = record["scores"]
    sidecar = normalize_transcript(result["transcript"], language_style=sample.get("language_style"),
                                   review_reasons=result.get("review_reasons", ()))
    view = sidecar["matching"]
    matches = {}
    for kind in ("ingredients", "quantities"):
        available = view[kind] if kind == "ingredients" else [q["canonical"] for q in view[kind]]
        matches[kind] = []
        for phrase in sample[kind]:
            parsed = matching_view(phrase)
            targets = parsed[kind]
            value = None
            if len(targets) == 1 and not parsed["unmapped"] and not parsed["ambiguous"]:
                value = targets[0] if kind == "ingredients" else targets[0]["canonical"]
            matches[kind].append(dict(reference=phrase, canonical=value,
                                      strict=raw[kind][phrase],
                                      equivalent=value in available if value else None))
        if any(not entry["equivalent"] for entry in matches[kind]):
            sidecar["requires_review"] = True
            sidecar["review_reasons"].append("unresolved_" + kind)
    # Manual labels are independent of lookup hits. Never infer them from references.
    labels = verified or {}
    terms = {x["reference"] for group in matches.values() for x in group}
    if not labels.keys() <= terms or any(type(x) is not bool for x in labels.values()):
        raise ValueError("Expected explicit boolean judgements for reference terms")
    return dict(wer=raw["wer"], cer=raw["cer"], matches=matches, sidecar=sidecar,
                manual={"labels": labels, "reviewed": len(labels),
                        "preserved_fraction": sum(labels.values()) / len(labels) if labels else None})


def count(row, kind, metric):
    return sum(x[metric] is True for x in row["matches"][kind])


def run(folder):
    folder = Path(folder)
    rows = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_bytes())
        if "synthetic" in data["sample"]["file"].lower():
            continue
        rows.append((path, data, compare(data)))
    if not rows:
        raise ValueError("No stored human results")
    root = Path(__file__).parent / "output"
    root.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="normalization-", dir=root))
    lines = ["# Phase 2.1 | Offline transcript comparison", "",
             "Human recordings only. Raw WER and CER use the unchanged Phase 2.1 scores. "
             "Arrows compare exact phrase hits with dictionary matches. Each group has three reference phrases per recording.",
             "", "| Sample | Trial | Raw WER | Raw CER | Ingredients | Quantities |",
             "|---|---|---:|---:|---:|---:|"]
    details = []
    for path, data, row in rows:
        target = dest / path.name
        target.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf8")
        assert json.loads(target.read_bytes())["sidecar"]["raw"] == data["result"]["transcript"]
        title = Path(data["sample"]["file"]).stem
        results = [f"{count(row,k,'strict')} → {count(row,k,'equivalent')}" for k in row["matches"]]
        lines.append(f"| [{title}]({target.name}) | {data['variant']} | {row['wer']:.2%} | {row['cer']:.2%} | " + " | ".join(results) + " |")
        view = row["sidecar"]["matching"]
        details.extend(["", "### " + title + " / " + data["variant"], "",
                        row["sidecar"]["raw"]["text"], "",
                        "- Ambiguous expressions — " + (", ".join(view["ambiguous"]) or "none"),
                        "- Outside vocabulary — " + (", ".join(view["unmapped"]) or "none"),
                        "- Review flags — " + ", ".join(row["sidecar"]["review_reasons"])])
        for kind, entries in row["matches"].items():
            details.append("- " + kind.title() + " — " + ", ".join(
                x["reference"] + (" (strict and equivalent)" if x["strict"] and x["equivalent"]
                else " (equivalent only)" if x["equivalent"] else " (strict only)" if x["strict"]
                else " (unresolved)") for x in entries))
    baseline = [r for _, d, r in rows if d["variant"] == "auto"]
    lines.extend(["", "## Automatic trials only", ""])
    for kind in ("ingredients", "quantities"):
        total = sum(len(r["matches"][kind]) for r in baseline)
        hits = [sum(count(r,kind,m) for r in baseline) for m in ("strict", "equivalent")]
        lines.append(f"- {kind.title()} — {hits[0]}/{total} strict, {hits[1]}/{total} dictionary matches.")
    lines.extend(["", "Manual meaning preservation is unscored. The references confirm the spoken script, "
                  "but no reviewer has labelled the predicted terms. Dictionary hits measure lexical coverage only. "
                  "They cannot verify ingredient–quantity associations, word sense or overall accuracy. "
                  "The vocabulary was developed with these examples in view. This is an in-sample check.",
                  "", "## Review details", *details, "", "## Vocabulary", ""])
    for kind, group in GROUPS.items():
        lines.extend(["### " + kind.title(), ""])
        lines.extend(f"- {value} ← " + ", ".join(aliases) for value, aliases in group.items())
        lines.append("")
    (dest / "report.md").write_text("\n".join(lines), encoding="utf8")
    print(dest)
    print("\n".join(lines[4:16]))
    return dest


if __name__ == "__main__":
    import sys
    run(sys.argv[1])

