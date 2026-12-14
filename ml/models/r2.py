"""Self-contained instruct classifier: frozen training prefix, strict model grades and tool."""

import copy
import hashlib
import json
from pathlib import Path
from ml.tools.source import segments

ROOT = Path(__file__).resolve().parents[2]
SELECTION = ROOT / "ml/prompts_v2/r2-selection.json"
CONTEXT = ROOT / "ml/prompts_v2/r2-contexts.json"


def configuration():
    choice = json.loads(SELECTION.read_text())
    if choice["variant"] not in {"p", "q", "r"}:
        raise ValueError("INVALID_PROMPT_VARIANT")
    return choice


def versions():
    choice = configuration()
    paths = [
        Path(__file__),
        SELECTION,
        CONTEXT,
        ROOT / "ml/models/prefix_state.py",
        ROOT / "ml/models/candidate_v4r2.py",
        ROOT / "ml/models/extraction_cache.py",
        ROOT / "ml/tools/source.py",
        ROOT / "ml/tools/client.py",
        ROOT / "ml/tools/evidence.py",
        ROOT / "ml/models/pipeline_v4f.py",
        ROOT / "ml/models/advisory_core.py",
        ROOT / "ml/models/review_guards.py",
    ]
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()[:16]
    return choice["model"]["id"] + "@" + choice["model"][
        "revision"
    ], "lab4-instruct@" + digest


def messages(review):
    context = json.loads(CONTEXT.read_text())[configuration()["variant"]]
    result = copy.deepcopy(context["messages"])
    payload = {
        "source": [
            {"id": s["id"], "text": s["text"]}
            for s in segments(review["text"], {"source.read"})
        ]
    }
    if context["metadata_in_query"]:
        payload.update(
            {k: review[k] for k in ("platform", "review_id", "product_id", "rating")}
        )
    result.append(
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        }
    )
    return result


def convert(parsed, review):
    from ml.models.advisory_core import convert as core_convert
    from ml.models.review_guards import apply

    return apply(review, core_convert(parsed, review))[0]
