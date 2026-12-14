"""S protocol: strict JSON/code/IDs, model severity is advisory; application owns final priority."""

import copy
from ml.models.pipeline_v4f import ACTIONS
from ml.tools.source import resolve
from ml.tools.client import verify_evidence


def convert(parsed, review):
    from backend.routers.ai import validator

    required = {"sentiment", "problems", "suspicious", "has_instruction", "status"}
    if (
        not isinstance(parsed, dict)
        or not required <= set(parsed)
        or not set(parsed) <= required | {"review_reason"}
    ):
        raise ValueError("INVALID_ROOT_FIELDS")
    out = copy.deepcopy(parsed)
    if not isinstance(out["problems"], list):
        raise ValueError("INVALID_PROBLEMS")
    items = []
    seen = set()
    for p in out["problems"]:
        if not isinstance(p, dict) or set(p) != {"code", "severity", "evidence_ids"}:
            raise ValueError("INVALID_INTERNAL_PROBLEM")
        c = p["code"]
        g = p["severity"]
        if not isinstance(c, str) or c not in {*ACTIONS, "safety_hazard"} or c in seen:
            raise ValueError("INVALID_OR_DUPLICATE_CODE")
        if not isinstance(g, str) or g not in {"low", "medium", "high", "critical"}:
            raise ValueError("INVALID_ADVISORY_GRADE")
        seen.add(c)
        items.append(
            {
                "code": c,
                "severity": g,
                "owner": "marketplace"
                if c in {"delivery_delay", "not_delivered"}
                else "seller",
                "suggested_action": ACTIONS.get(
                    c,
                    "Проверить риск для здоровья и передать человеку для срочного рассмотрения.",
                ),
                "evidence": resolve(review["text"], p["evidence_ids"], {"source.read"}),
            }
        )
    out["problems"] = [p for p in items if p["code"] != "safety_hazard"] + [
        p for p in items if p["code"] == "safety_hazard"
    ]
    if not verify_evidence(
        review["text"],
        [e["text"] for p in out["problems"] for e in p["evidence"]],
        capabilities={"evidence.verify"},
    )["valid"]:
        raise ValueError("INVALID_EVIDENCE")
    out.update({k: review[k] for k in ("platform", "review_id", "product_id")})
    validator("ReviewResult").validate(out)
    return out
