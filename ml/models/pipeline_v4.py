"""Frozen two-pass candidate; model decisions, source-ID resolution, strict public schema."""

import copy
import hashlib
import json
from pathlib import Path
from ml.tools.source import segments, resolve
from ml.tools.client import verify_evidence

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = {
    name: (ROOT / "ml/prompts_v2" / filename).read_text()
    for name, filename in (
        ("safety", "d-safety-triage.txt"),
        ("ordinary", "d-ordinary.txt"),
    )
}


def version():
    paths = [
        ROOT / "ml/models/pipeline_v4.py",
        ROOT / "ml/tools/source.py",
        ROOT / "ml/tools/evidence.py",
        ROOT / "ml/tools/client.py",
    ]
    material = json.dumps(PROMPTS, sort_keys=True).encode() + b"".join(
        p.read_bytes() for p in paths
    )
    return "lab4-two-pass@" + hashlib.sha256(material).hexdigest()[:16]


PROMPT_VERSION = version()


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
    from backend.routers.ai import validator

    if (
        not isinstance(safety, dict)
        or set(safety) != {"hazards"}
        or type(safety["hazards"]) is not list
        or len(safety["hazards"]) > 1
    ):
        raise ValueError("INVALID_SAFETY_OUTPUT")
    output = copy.deepcopy(ordinary)
    if not isinstance(output, dict) or type(output.get("problems")) is not list:
        raise ValueError("INVALID_ORDINARY_OUTPUT")
    for problem in output["problems"]:
        if (
            problem.get("code") == "safety_hazard"
            or problem.get("severity") == "critical"
        ):
            raise ValueError("UNEXPECTED_ORDINARY_SAFETY")
        problem["evidence"] = resolve(
            review["text"], problem.pop("evidence_ids"), {"source.read"}
        )
    for hazard in safety["hazards"]:
        if not isinstance(hazard, dict) or set(hazard) != {"evidence_ids"}:
            raise ValueError("INVALID_HAZARD")
        output["problems"].append(
            {
                "code": "safety_hazard",
                "severity": "critical",
                "owner": "seller",
                "evidence": resolve(
                    review["text"], hazard["evidence_ids"], {"source.read"}
                ),
                "suggested_action": "Проверить риск для здоровья и передать человеку для срочного рассмотрения.",
            }
        )
    # Literal existence is independent of semantic support. Both are evaluated separately.
    quotes = [ev["text"] for p in output["problems"] for ev in p["evidence"]]
    if not verify_evidence(review["text"], quotes, capabilities={"evidence.verify"})[
        "valid"
    ]:
        raise ValueError("INVALID_EVIDENCE")
    output.update({k: review[k] for k in ("platform", "review_id", "product_id")})
    validator("ReviewResult").validate(output)
    codes = [p["code"] for p in output["problems"]]
    if len(codes) != len(set(codes)):
        raise ValueError("DUPLICATE_CODE")
    return output
