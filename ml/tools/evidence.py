"""Read-only literal evidence verification. No files, network or executable commands."""

import argparse
import json
import sys

VERSION = "evidence.verify/v1"
CAPABILITY = "evidence.verify"


def verify(payload, capabilities):
    if CAPABILITY not in capabilities:
        raise PermissionError("TOOL_FORBIDDEN")
    if not isinstance(payload, dict) or set(payload) != {"text", "quotes"}:
        raise ValueError("TOOL_INVALID_INPUT")
    text, quotes = payload["text"], payload["quotes"]
    if (
        not isinstance(text, str)
        or len(text) > 4000
        or not isinstance(quotes, list)
        or len(quotes) > 20
    ):
        raise ValueError("TOOL_INVALID_INPUT")
    spans = []
    for quote in quotes:
        if not isinstance(quote, str) or not quote or len(quote) > 4000:
            raise ValueError("TOOL_INVALID_INPUT")
        start = text.find(quote)
        spans.append(
            {
                "text": quote,
                "start": start,
                "end": start + len(quote) if start >= 0 else -1,
            }
        )
    return {
        "version": VERSION,
        "valid": all(s["start"] >= 0 for s in spans),
        "spans": spans,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capability", action="append", default=[])
    args = parser.parse_args()
    raw = sys.stdin.buffer.read(131073)
    if len(raw) > 131072:
        raise ValueError("TOOL_INPUT_TOO_LARGE")
    result = verify(json.loads(raw), frozenset(args.capability))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
