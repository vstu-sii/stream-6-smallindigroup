"""Post-A/D development iteration: contrastive attribution of skin reactions."""

import hashlib
import json
from pathlib import Path
from ml.models.pipeline_v4 import convert  # noqa: F401
from ml.tools.source import segments

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = {
    stage: (ROOT / "ml/prompts_v2" / name).read_text()
    for stage, name in [
        ("safety", "e-safety-triage.txt"),
        ("ordinary", "e-ordinary.txt"),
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
    "lab4-contrastive@"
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
