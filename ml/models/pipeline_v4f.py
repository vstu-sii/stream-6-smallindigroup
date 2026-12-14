"""Structured extraction: model decisions plus fixed neutral host actions."""

import copy
import hashlib
import json
from pathlib import Path
from ml.models.pipeline_v4 import convert as public_convert
from ml.tools.source import segments

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = {
    stage: (ROOT / "ml/prompts_v2" / name).read_text()
    for stage, name in [
        ("safety", "f-safety-triage.txt"),
        ("ordinary", "f-ordinary.txt"),
    ]
}
PATHS = [
    Path(__file__),
    ROOT / "ml/models/pipeline_v4.py",
    ROOT / "ml/tools/source.py",
    ROOT / "ml/tools/evidence.py",
    ROOT / "ml/tools/client.py",
]
PROMPT_VERSION = (
    "lab4-fixed-actions@"
    + hashlib.sha256(
        json.dumps(PROMPTS, sort_keys=True).encode()
        + b"".join(p.read_bytes() for p in PATHS)
    ).hexdigest()[:16]
)
ACTIONS = {
    "delivery_delay": "Сверить обещанную и фактическую даты доставки по заказу.",
    "not_delivered": "Проверить статус доставки и подтверждение получения.",
    "wrong_item": "Сверить полученный товар и комплектацию с заказом.",
    "defect_on_arrival": "Проверить описанный дефект при получении и фотографии.",
    "defect_after_use": "Проверить описанное повреждение и условия использования.",
    "material_quality": "Проверить свойства ткани и условия ухода.",
    "size_mismatch": "Сверить замеры изделия с размерной сеткой.",
    "description_mismatch": "Сверить свойства полученного изделия с описанием карточки.",
    "smell": "Проверить описанный запах и условия хранения.",
}
CODES = {
    "delivery_delay",
    "not_delivered",
    "wrong_item",
    "defect_on_arrival",
    "defect_after_use",
    "material_quality",
    "size_mismatch",
    "description_mismatch",
    "smell",
}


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
    for problem in output["problems"]:
        if (
            not isinstance(problem, dict)
            or set(problem) != {"code", "severity", "owner", "evidence_ids"}
            or problem["code"] not in CODES
        ):
            raise ValueError("INVALID_INTERNAL_PROBLEM")
        # Fixed action policy is part of this variant's contract, not repair of older outputs.
        problem["suggested_action"] = ACTIONS[problem["code"]]
    return public_convert(safety, output, review)
