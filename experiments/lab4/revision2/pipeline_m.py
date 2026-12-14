"""Balanced few-shot training, four-field extraction, explicit bounded host policies."""

import hashlib
import json
import re
from pathlib import Path
from experiments.lab4.revision2.pipeline import (
    rows,
    source,
    example,
    convert as convert_j,
)

ROOT = Path(__file__).resolve().parents[3]
AUX = ROOT / "experiments/lab4/revision2/aux-training.jsonl"
GUIDES = {
    a: ROOT / "ml/prompts_v2" / f"r2-{name}.txt"
    for a, name in [("m", "m-full"), ("n", "n-compact")]
}
MINOR = re.compile(r"\b(?:немного|слегка|чуть|небольш\w*)\b", re.I)


def messages(review, arm, exclude_id=None, compact=None):
    training = [r for r in rows() if r["split"] == "tune" and r["id"] != exclude_id]
    training += [json.loads(line) for line in AUX.read_text().splitlines()]
    result = [{"role": "system", "content": GUIDES[arm].read_text()}]
    for r in training:
        output = example(r, "j")
        output.pop("status")
        result.extend(
            [
                {
                    "role": "user",
                    "content": json.dumps(
                        {"source": source(r["input"])},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
                {
                    "role": "assistant",
                    "content": json.dumps(
                        output, ensure_ascii=False, separators=(",", ":")
                    ),
                },
            ]
        )
    payload = {"source": source(review)}
    if arm == "m":
        payload.update(
            {k: review[k] for k in ("platform", "review_id", "product_id", "rating")}
        )
    result.append(
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        }
    )
    return result, [r["id"] for r in training]


def convert(parsed, review, arm):
    if not isinstance(parsed, dict) or set(parsed) != {
        "sentiment",
        "problems",
        "suspicious",
        "has_instruction",
    }:
        raise ValueError("INVALID_ROOT_FIELDS")
    result = convert_j({**parsed, "status": "analyzed"}, review, "j")
    # Minor non-physical quality remarks use their own cited clause, not an instruction flag.
    # This is explicit host severity policy, not hidden model-output repair.
    for problem in result["problems"]:
        if problem["code"] in {
            "material_quality",
            "description_mismatch",
            "smell",
        } and any(MINOR.search(e["text"]) for e in problem["evidence"]):
            problem["severity"] = "low"
    if (
        not result["problems"]
        and result["sentiment"] in {"negative", "mixed"}
        and not result["suspicious"]
    ):
        result["status"] = "needs_review"
        result["review_reason"] = "UNKNOWN_PROBLEM"
    from backend.routers.ai import validator

    validator("ReviewResult").validate(result)
    return result


def fingerprint():
    from experiments.lab4.revision2.pipeline import fingerprint as base_fingerprint

    paths = [Path(__file__), AUX, *GUIDES.values()]
    return {
        **base_fingerprint(),
        **{
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in paths
        },
    }
