"""Same L examples/grades, explicit checkpoint; full / compact / metadata-only ablation."""

import hashlib
import json
from pathlib import Path
from experiments.lab4.revision2.pipeline_l import (
    messages as messages_l,
    convert as convert_l,
    fingerprint as fingerprint_l,
    rows as rows,
)

ROOT = Path(__file__).resolve().parents[3]
COMPACT = ROOT / "ml/prompts_v2/r2-instruct-compact.txt"
MODEL = {
    "id": "mlx-community/Qwen3-4B-Instruct-2507-4bit",
    "revision": "50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b",
    "weights_sha256": "2a73c6c248601ab904e035548abd8e6abb65ea27dcb5f342fb0a8910eb44173f",
    "license": "Apache-2.0",
    "weights_bytes": 2263022417,
}


def messages(review, arm, exclude_id=None, compact=None):
    result, shots = messages_l(review, "l", exclude_id, False)
    if arm == "q":
        result[0]["content"] = COMPACT.read_text()
    if arm in {"q", "r"}:
        payload = json.loads(result[-1]["content"])
        result[-1]["content"] = json.dumps(
            {"source": payload["source"]}, ensure_ascii=False, separators=(",", ":")
        )
    return result, shots


def convert(parsed, review, arm):
    return convert_l(parsed, review, "l")


def fingerprint():
    return {
        **fingerprint_l(),
        str(Path(__file__).relative_to(ROOT)): hashlib.sha256(
            Path(__file__).read_bytes()
        ).hexdigest(),
        str(COMPACT.relative_to(ROOT)): hashlib.sha256(
            COMPACT.read_bytes()
        ).hexdigest(),
    }
