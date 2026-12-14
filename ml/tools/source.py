"""Read-only bounded source segmentation and evidence resolution by exact source IDs."""

import re

VERSION = "source-evidence/v1"
CAPABILITY = "source.read"


def segments(text, capabilities):
    if CAPABILITY not in capabilities:
        raise PermissionError("TOOL_FORBIDDEN")
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise ValueError("TOOL_INVALID_INPUT")
    result = []
    # Sentence/clause boundaries retain original characters. No case/whitespace normalization.
    for match in re.finditer(r"[^.!?;\n]+(?:[.!?;]+|\n|$)", text):
        start, end = match.span()
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            result.append(
                {"id": len(result), "text": text[start:end], "start": start, "end": end}
            )
    return result


def resolve(text, ids, capabilities):
    source = segments(text, capabilities)
    if (
        not isinstance(ids, list)
        or not ids
        or any(type(i) is not int or i < 0 or i >= len(source) for i in ids)
    ):
        raise ValueError("TOOL_INVALID_SOURCE_ID")
    if len(set(ids)) != len(ids):
        raise ValueError("TOOL_DUPLICATE_SOURCE_ID")
    return [{k: source[i][k] for k in ("text", "start", "end")} for i in ids]
