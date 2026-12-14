"""Clean few-shot classifier; evidence IDs and the same explicit host policy as I."""

import copy
import hashlib
import json
from pathlib import Path
from ml.models.pipeline_v4h import convert as convert_i
from ml.tools.source import segments

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl"
GUIDE = ROOT / "ml/prompts_v2/r2-taxonomy.txt"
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
    "j": 'Output exactly sentiment, problems, suspicious, has_instruction, status (and review_reason only for needs_review). problems is a list of {"code": taxonomy code, "evidence_ids": list of source IDs}. Boolean flags may be true or false: decide from the text.',
    "k": "Output exactly sentiment, codes, suspicious, has_instruction, status (and review_reason only for needs_review). codes is an object containing ALL TEN taxonomy codes, each mapped to the list of supporting source IDs, [] if absent. Boolean flags may be true or false: decide from the text.",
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
        problems.append({"code": p["code"], "evidence_ids": sorted(set(ids))})
    output = {k: expected[k] for k in ("sentiment", "suspicious", "has_instruction")}
    output["status"] = "analyzed"
    if arm == "j":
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
    return result, [r["id"] for r in shots]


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
        if not isinstance(problem, dict) or set(problem) != {"code", "evidence_ids"}:
            raise ValueError("INVALID_INTERNAL_PROBLEM")
        code = problem["code"]
        if not isinstance(code, str) or code not in CODES or code in codes:
            raise ValueError("INVALID_OR_DUPLICATE_CODE")
        codes.append(code)
        if code == "safety_hazard":
            hazards = [{"evidence_ids": problem["evidence_ids"]}]
        else:
            ordinary.append(problem)
    output["problems"] = ordinary
    return convert_i({"hazards": hazards}, output, review)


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
