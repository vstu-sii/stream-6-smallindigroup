"""Few-shot classifier with model severity, literal IDs and host owner/action policy."""

import copy
import hashlib
import json
from pathlib import Path
from ml.models.pipeline_v4 import convert as convert_public
from ml.models.pipeline_v4f import ACTIONS
from ml.tools.source import segments

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl"
GUIDE = ROOT / "ml/prompts_v2/r2-l-taxonomy.txt"
CODES = [
    "delivery_delay",
    "not_delivered",
    "wrong_item",
    "defect_on_arrival",
    "defect_after_use",
    "material_quality",
    "size_mismatch",
    "description_mismatch",
    "smell",
    "safety_hazard",
]
FORMAT = {
    "l": 'Output exactly sentiment, problems, suspicious, has_instruction, status (and review_reason only for needs_review). problems is a list of {"code": taxonomy code, "severity": low/medium/high/critical, "evidence_ids": list of source IDs}. Boolean flags may be true or false: decide from the text.'
}


def rows():
    return [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]


def source(review):
    return [
        {"id": p["id"], "text": p["text"]}
        for p in segments(review["text"], {"source.read"})
    ]


def example(record, arm):
    pieces = segments(record["input"]["text"], {"source.read"})
    expected = record["expected"]
    problems = []
    for p in expected["problems"]:
        fragments = (
            p["evidence"].split(" ... ")
            if isinstance(p["evidence"], str)
            else p["evidence"]
        )
        ids = []
        for fragment in fragments:
            if isinstance(fragment, dict):
                fragment = fragment["text"]
            found = [
                s["id"]
                for s in pieces
                if " ".join(fragment.split()) in " ".join(s["text"].split())
            ]
            if not found:
                raise ValueError(
                    "Example quote does not fit a source fragment: " + record["id"]
                )
            ids.extend(found)
        problems.append(
            {
                "code": p["code"],
                "severity": p["severity"],
                "evidence_ids": sorted(set(ids)),
            }
        )
    output = {k: expected[k] for k in ("sentiment", "suspicious", "has_instruction")}
    output["status"] = "analyzed"
    if arm == "l":
        output["problems"] = problems
    else:
        output["codes"] = {
            c: next((p["evidence_ids"] for p in problems if p["code"] == c), [])
            for c in CODES
        }
    return output


def messages(review, arm, exclude_id=None, compact=False):
    shots = [r for r in rows() if r["split"] == "tune" and r["id"] != exclude_id]
    result = [{"role": "system", "content": GUIDE.read_text() + "\n" + FORMAT[arm]}]
    for record in shots:
        result.extend(
            [
                {
                    "role": "user",
                    "content": json.dumps(
                        {"source": source(record["input"])},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
                {
                    "role": "assistant",
                    "content": json.dumps(
                        example(record, arm), ensure_ascii=False, separators=(",", ":")
                    ),
                },
            ]
        )
    auxiliary = {
        "sentiment": "negative",
        "problems": [
            {"code": "description_mismatch", "severity": "low", "evidence_ids": [0]}
        ],
        "suspicious": False,
        "has_instruction": False,
        "status": "analyzed",
    }
    result.extend(
        [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "source": [
                            {
                                "id": 0,
                                "text": "Узор чуть бледнее картинки, это небольшая неприятность, пользоваться можно.",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
            },
            {
                "role": "assistant",
                "content": json.dumps(
                    auxiliary, ensure_ascii=False, separators=(",", ":")
                ),
            },
        ]
    )
    payload = {"source": source(review)}
    if not compact:
        payload.update(
            {k: review[k] for k in ("platform", "product_id", "review_id", "rating")}
        )
    result.append(
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        }
    )
    return result, [r["id"] for r in shots] + ["aux-agent-low-severity"]


def convert(parsed, review, arm):
    output = copy.deepcopy(parsed)
    if not isinstance(output, dict):
        raise ValueError("EXPECTED_OBJECT")
    if arm == "k":
        matrix = output.pop("codes")
        if not isinstance(matrix, dict) or set(matrix) != set(CODES):
            raise ValueError("INCOMPLETE_CODE_MATRIX")
        if any(not isinstance(ids, list) for ids in matrix.values()):
            raise ValueError("INVALID_SOURCE_IDS")
        output["problems"] = [
            {"code": c, "evidence_ids": ids} for c, ids in matrix.items() if ids
        ]
    if not isinstance(output.get("problems"), list):
        raise ValueError("INVALID_PROBLEMS")
    hazards = []
    ordinary = []
    codes = []
    for problem in output["problems"]:
        if not isinstance(problem, dict) or set(problem) != {
            "code",
            "severity",
            "evidence_ids",
        }:
            raise ValueError("INVALID_INTERNAL_PROBLEM")
        code = problem["code"]
        if not isinstance(code, str) or code not in CODES or code in codes:
            raise ValueError("INVALID_OR_DUPLICATE_CODE")
        codes.append(code)
        severity = problem["severity"]
        if severity not in {"low", "medium", "high", "critical"} or (
            code == "safety_hazard"
        ) != (severity == "critical"):
            raise ValueError("INVALID_SEVERITY")
        if code == "safety_hazard":
            hazards = [{"evidence_ids": problem["evidence_ids"]}]
        else:
            ordinary.append(
                {
                    **problem,
                    "owner": "marketplace"
                    if code in {"delivery_delay", "not_delivered"}
                    else "seller",
                    "suggested_action": ACTIONS[code],
                }
            )
    output["problems"] = ordinary
    return convert_public({"hazards": hazards}, output, review)


def fingerprint():
    paths = [
        Path(__file__),
        GUIDE,
        DATA,
        ROOT / "ml/models/pipeline_v4.py",
        ROOT / "ml/models/pipeline_v4h.py",
        ROOT / "ml/models/pipeline_v4f.py",
        ROOT / "ml/tools/source.py",
        ROOT / "ml/tools/client.py",
        ROOT / "ml/tools/evidence.py",
    ]
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in paths
    }
