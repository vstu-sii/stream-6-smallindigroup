# ruff: noqa: E402
"""Tune-only spike: can a focused model pass detect safety and cite source IDs?"""

import json
import os
import sys
import time
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ml.tools.source import segments, resolve

os.environ.update(
    HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
)
from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_sampler
import mlx.core as mx

out = ROOT / "docs/experiments/results/lab4/triage-tune-v1"
out.mkdir(parents=True, exist_ok=False)
prompt = (ROOT / "ml/prompts_v2/d-safety-triage.txt").read_text()
records = [
    json.loads(line)
    for line in (ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    .read_text()
    .splitlines()
    if line.strip()
]
model, tok = load(
    "/Users/eugen/Documents/ChatGPT/СИИ/.local-llm/models/Qwen3-4B-4bit",
    trust_remote_code=False,
)
for r in (r for r in records if r["split"] == "tune"):
    source = [
        {"id": s["id"], "text": s["text"]}
        for s in segments(r["input"]["text"], {"source.read"})
    ]
    encoded = tok.apply_chat_template(
        [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(source, ensure_ascii=False)},
        ],
        tokenize=True,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    mx.random.seed(0)
    tok.detokenizer.reset()
    parts = []
    start = time.perf_counter()
    for item in stream_generate(
        model, tok, encoded, max_tokens=200, sampler=make_sampler(temp=0)
    ):
        parts.append(item.text)
    raw = "".join(parts)
    parsed = None
    error = None
    try:
        parsed = json.loads(raw)
        assert (
            set(parsed) == {"hazards"}
            and type(parsed["hazards"]) is list
            and len(parsed["hazards"]) <= 1
        )
        for hazard in parsed["hazards"]:
            resolve(r["input"]["text"], hazard["evidence_ids"], {"source.read"})
    except Exception as exc:
        error = str(exc)
    row = {
        "id": r["id"],
        "raw_text": raw,
        "parsed": parsed,
        "error": error,
        "prompt_tokens": item.prompt_tokens,
        "output_tokens": item.generation_tokens,
        "latency_seconds": time.perf_counter() - start,
        "finish_reason": item.finish_reason,
    }
    with (out / "responses.jsonl").open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(r["id"], raw, error, flush=True)
(out / "protocol.json").write_text(
    json.dumps(
        {
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "split": "tune",
            "model_revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
            "temperature": 0,
            "seed": 0,
            "thinking": False,
            "max_output_tokens": 200,
            "cloud_api_cost_rub": 0,
        },
        indent=2,
    )
    + "\n"
)
