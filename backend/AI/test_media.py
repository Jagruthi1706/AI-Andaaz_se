"""Run from backend with python -m AI.test_media [file]."""
import json
import sys
from pathlib import Path

from .media_intelligence.processor import process_media
from .tests.test_media_processing import fixture


def main():
    if len(sys.argv) > 1:
        source = Path(sys.argv[1])
    else:
        source = Path(__file__).parent / "samples" / "tone.mp4"
        source.parent.mkdir(exist_ok=True)
        if not source.exists():
            fixture(source)
    print(f"Input: {source}")
    result = process_media(source)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

