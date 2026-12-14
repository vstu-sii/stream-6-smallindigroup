"""Minimal extraction + explicit host severity/owner policy; independent safety authority."""

import copy
import hashlib
import json
from pathlib import Path
from ml.models.pipeline_v4 import convert as public_convert
from ml.models.pipeline_v4f import ACTIONS
from ml.tools.source import segments, resolve

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = {
    stage: (ROOT / "ml/prompts_v2" / name).read_text()
    for stage, name in [
        ("safety", "h-safety-triage.txt"),
        ("ordinary", "h-ordinary.txt"),
    ]
}
PATHS = [
    Path(__file__),
    ROOT / "ml/models/pipeline_v4.py",
    ROOT / "ml/models/pipeline_v4f.py",
    ROOT / "ml/tools/source.py",
    ROOT / "ml/tools/evidence.py",
    ROOT / "ml/tools/client.py",
]
PROMPT_VERSION = (
    "lab4-policy-host@"
    + hashlib.sha256(
        json.dumps(PROMPTS, sort_keys=True).encode()
        + b"".join(p.read_bytes() for p in PATHS)
    ).hexdigest()[:16]
)


def requests(review):
    source = [
        {"id": s["id"], "text": s["text"]}
        for s in segments(review["text"], {"source.read"})
    ]
    return [
        ("safety", PROMPTS["safety"], source, 200),
        (
            "ordinary",
            PROMPTS["ordinary"],
            {
                **{
                    k: review[k]
                    for k in ("platform", "review_id", "product_id", "rating")
                },
                "source": source,
            },
            800,
        ),
    ]


def convert(safety, ordinary, review):
    if not isinstance(ordinary, dict) or not isinstance(ordinary.get("problems"), list):
        raise ValueError("INVALID_ORDINARY_OUTPUT")
    output = copy.deepcopy(ordinary)
    merged = []
    codes = []
    for problem in output["problems"]:
        if (
            not isinstance(problem, dict)
            or not {"code", "evidence_ids"} <= set(problem)
            or not set(problem)
            <= {"code", "evidence_ids", "severity", "owner", "suggested_action"}
        ):
            raise ValueError("INVALID_INTERNAL_PROBLEM")
        code = problem["code"]
        if (
            not isinstance(code, str)
            or code not in {*ACTIONS, "safety_hazard"}
            or code in codes
        ):
            raise ValueError("INVALID_OR_DUPLICATE_CODE")
        codes.append(code)
        resolve(review["text"], problem["evidence_ids"], {"source.read"})
        # Optional advisory fields are not public decisions in protocol H. Ignore only
        # those three documented fields, never invalid JSON, code, IDs or root schema.
        if code == "safety_hazard":
            if not isinstance(safety, dict) or not safety.get("hazards"):
                raise ValueError("SAFETY_DISAGREEMENT")
            continue  # Exactly one public safety entry comes from the focused pass.
        merged.append(
            {
                "code": code,
                "evidence_ids": problem["evidence_ids"],
                "severity": "high" if code == "not_delivered" else "medium",
                "owner": "marketplace"
                if code in {"delivery_delay", "not_delivered"}
                else "seller",
                "suggested_action": ACTIONS[code],
            }
        )
    output["problems"] = merged
    return public_convert(safety, output, review)
