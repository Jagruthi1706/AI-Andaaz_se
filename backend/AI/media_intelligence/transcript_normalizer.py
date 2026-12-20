"""Internal matching view. No inference, provider calls or schema changes."""
from copy import deepcopy
import re
import unicodedata


# Canonical forms are also accepted. Match complete tokens only.
INGREDIENTS = {
    "rice": ("బియ్యం", "biyyam", "రైస్"),
    "water": ("వాటర్", "నీళ్లు", "నీళ్ళు", "నీరు", "neellu", "neeru"),
    "salt": ("సాల్ట్", "ఉప్పు", "uppu"),
    "turmeric": ("పసుపు", "pasupu"),
    "cumin": ("జీలకర్ర", "jeelakarra"),
}
UNITS = {
    "cup": ("cups", "కప్", "కప్స్", "కప్పు", "కప్పుల", "కప్పులు", "kappu", "kappula", "kappulu"),
    "teaspoon": ("teaspoons", "tsp", "టీస్పూన్"),
    "tablespoon": ("tablespoons", "tbsp", "టేబుల్‌స్పూన్"),
}
APPROX = {
    "కొంచెం": ("కొంచం", "konchem", "koncham"),
    "pinch": ("చిటికెడు", "chitikedu"),
    "handful": ("గుప్పెడు", "guppedu"),
    "andaaz se": ("andaz se",),
}
TERMS = {
    "medium flame": ("మీడియం ఫ్లేమ్", "మిడియం ఫ్లేమ్", "medium ఫ్లేమ్", "మీడియం flame"),
    "mix": ("కలపండి", "kalapandi"),
    "add": ("వేయండి", "veyandi"),
}
NUMBERS = {
    "1": ("one", "ఒక", "ఒకటి", "oka", "okati", "వన్"),
    "2": ("two", "రెండు", "rendu", "టూ"),
    "3": ("three", "మూడు", "moodu", "mudu", "త్రీ"),
    "4": ("four", "నాలుగు", "naalugu", "nalugu", "ఫోర్"),
    "5": ("five", "ఐదు", "aidu", "ఫైవ్"),
    "6": ("six", "ఆరు", "aaru"),
    "7": ("seven", "ఏడు", "edu"),
    "8": ("eight", "ఎనిమిది", "enimidi"),
    "9": ("nine", "తొమ్మిది", "tommidi"),
    "10": ("ten", "పది", "padi"),
}
AMBIGUOUS = {"రాస్", "రాఇస్", "నిల్", "బియం", "కుంచము", "సల్ట్", "rich"}
GROUPS = {"ingredient": INGREDIENTS, "unit": UNITS, "approximate": APPROX,
          "term": TERMS, "number": NUMBERS}


def _key(text):
    text = unicodedata.normalize("NFC", text.casefold())
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c
                   for c in text if c not in "\u200c\u200d")


LOOKUP = {_key(alias): (kind, value) for kind, group in GROUPS.items()
          for value, aliases in group.items() for alias in (value, *aliases)}
TOKEN = re.compile(r"\d+(?:[./]\d+)?|[\w\u0300-\u036f\u0c00-\u0c7f\u200c\u200d]+")


def matching_view(text):
    """Keep source spans in Python character offsets. Unknown words remain intact."""
    tokens = list(TOKEN.finditer(text))
    items = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        key = _key(token.group())
        end = token.end()
        following = tokens[i+1] if i+1 < len(tokens) else None
        adjacent = following and text[end:following.start()].isspace()
        if adjacent:
            pair = key + " " + _key(following.group())
            if pair in LOOKUP:
                key, end = pair, following.end()
                i += 1
        kind, value = LOOKUP.get(key, ("unmapped", token.group()))
        if key in AMBIGUOUS:
            kind, value = "ambiguous", token.group()
        elif re.fullmatch(r"\d+(?:[./]\d+)?", key):
            kind, value = "number", key
        elif key == "a" and adjacent:
            next_kind = LOOKUP.get(_key(following.group()), ("",))[0]
            if next_kind == "unit" and _key(following.group()) in {"cup", "teaspoon", "tablespoon"}:
                kind, value = "number", "1"
            elif next_kind == "approximate":
                kind, value = "article", ""
        items.append(dict(original=text[token.start():end], start=token.start(),
                          end=end, kind=kind, canonical=value))
        i += 1

    amounts = []
    for idx, item in enumerate(items):
        if item["kind"] == "approximate":
            start = items[idx-1]["start"] if idx and items[idx-1]["kind"] == "article" else item["start"]
            amounts.append(dict(original=text[start:item["end"]], canonical=item["canonical"],
                                approximate=True, amount=None))
        elif item["kind"] == "unit":
            prev = items[idx-1] if idx else None
            has_number = (prev and prev["kind"] == "number"
                          and text[prev["end"]:item["start"]].isspace())
            if has_number:
                # Do not turn a range, mixed fraction or qualified amount into
                # its trailing number. Keep the source visible for review.
                before = text[:prev["start"]].rstrip()
                if (before.endswith(("-", "–", "—", "/")) or text[:prev["start"]].endswith(".")
                        or (idx >= 2 and (items[idx-2]["kind"] in {"number", "approximate"}
                            or _key(items[idx-2]["original"]) in
                            {"to", "or", "about", "around", "roughly", "approximately", "దాదాపు"}))):
                    has_number = False
            amount = prev["canonical"] if has_number else None
            start = prev["start"] if has_number else item["start"]
            amounts.append(dict(original=text[start:item["end"]], amount=amount,
                                canonical=f"{amount} {item['canonical']}" if amount else None,
                                approximate=False))
    return {"items": items, "quantities": amounts,
            "ingredients": [i["canonical"] for i in items if i["kind"] == "ingredient"],
            "ambiguous": [i["original"] for i in items if i["kind"] == "ambiguous"],
            "unmapped": [i["original"] for i in items if i["kind"] == "unmapped"]}


def normalize_transcript(transcript, *, language_style=None, review_reasons=()):
    """Return a sidecar, leaving the caller's payload and segment list untouched."""
    view = matching_view(transcript["text"])
    reasons = set(review_reasons)
    languages = list(transcript.get("detected_languages") or [])
    if transcript.get("source_language"):
        languages.append(transcript["source_language"])
    if not languages or any(lang.casefold() not in {"english", "en"} for lang in languages):
        reasons.add("language_review")
    if language_style in {"mixed", "code_switched"} or re.search(r"[\u0c00-\u0c7f]", transcript["text"]):
        reasons.add("script_review")
    if view["ambiguous"]:
        reasons.add("ambiguous_expression")
    if view["unmapped"]:
        reasons.add("unmapped_tokens")
    if not view["ingredients"]:
        reasons.add("no_matched_ingredient")
    if not view["quantities"] or any(q["canonical"] is None for q in view["quantities"]):
        reasons.add("missing_or_uncertain_quantity")
    if any(q["approximate"] for q in view["quantities"]):
        reasons.add("approximate_quantity")
    if any(s.get("uncertain") for s in transcript.get("segments", [])):
        reasons.add("uncertain_segment")
    return dict(raw=deepcopy(transcript), matching=view, requires_review=bool(reasons),
                review_reasons=sorted(reasons))

