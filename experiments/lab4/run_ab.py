"""Paired, offline prompt A/B; freezes source hashes, retains failures, no labels in context."""

import argparse
import copy
import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.routers.ai import validator  # noqa: E402
from ml.tools.client import verify_evidence  # noqa: E402
from tests.evals.metrics import review_metrics  # noqa: E402

PROMPTS = {"a": "a-baseline.txt", "b": "b-safety.txt", "c": "c-compact.txt"}
DATA = ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl"
DIAGNOSTIC = ROOT / "experiments/lab4/safety-diagnostic.jsonl"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [
        json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()
    ]


def wait_for_live():
    start = time.monotonic()
    path = Path(
        "/Users/eugen/.codex/worktrees/lab3-model-prototype/stream-6-smallindigroup/.runtime/idempotency.sqlite3"
    )
    while path.exists():
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM attempts WHERE status IS NULL AND deadline+10>?",
                (time.time(),),
            ).fetchone()[0]
        if not count:
            break
        if time.monotonic() - start > 180:
            raise RuntimeError(
                "Live model busy; stop experiment rather than queue indefinitely"
            )
        time.sleep(0.5)
    return time.monotonic() - start


def convert(pred, review):
    output = copy.deepcopy(pred)
    if not isinstance(output, dict) or not isinstance(output.get("problems"), list):
        raise ValueError("INVALID_MODEL_OUTPUT")
    quotes = [p["evidence"] for p in output["problems"]]
    verified = verify_evidence(
        review["text"], quotes, capabilities=frozenset({"evidence.verify"})
    )
    for p, span in zip(output["problems"], verified["spans"], strict=True):
        p["evidence"] = [span]
    output.update({k: review[k] for k in ("platform", "review_id", "product_id")})
    validator("ReviewResult").validate(output)
    codes = [p["code"] for p in output["problems"]]
    if len(codes) != len(set(codes)):
        raise ValueError("DUPLICATE_CODE")
    if not verified["valid"]:
        raise ValueError("INVALID_EVIDENCE")
    return output


def metrics(records, results):
    predictions = {r["id"]: r["prediction"] if r["accepted"] else {} for r in results}
    quality, errors = review_metrics(records, predictions)
    false_critical = sum(
        any(
            p["severity"] == "critical"
            for p in predictions[r["id"]].get("problems", [])
        )
        and not any(p["severity"] == "critical" for p in r["expected"]["problems"])
        for r in records
    )
    return {
        "metrics": quality,
        "errors": errors,
        "false_critical_reviews": false_critical,
        "accepted": sum(r["accepted"] for r in results),
        "n": len(records),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", type=Path, required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--split", choices=["tune", "final"], required=True)
    p.add_argument("--arms", nargs="+", choices=list(PROMPTS), default=["a", "b", "c"])
    args = p.parse_args()
    if not args.session.replace("-", "").isalnum():
        p.error("Simple unique session name required")
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    all_records = rows(DATA)
    sets = (
        [("tune", [r for r in all_records if r["split"] == "tune"])]
        if args.split == "tune"
        else [
            ("test", [r for r in all_records if r["split"] == "test"]),
            ("diagnostic", rows(DIAGNOSTIC)),
        ]
    )
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler
    from importlib.metadata import version

    prompts = {
        arm: (ROOT / "ml/prompts_v2" / PROMPTS[arm]).read_text() for arm in args.arms
    }
    protocol = {
        "dataset_sha256": sha(DATA),
        "diagnostic_sha256": sha(DIAGNOSTIC),
        "runner_sha256": sha(__file__),
        "tool_sha256": sha(ROOT / "ml/tools/evidence.py"),
        "tool_client_sha256": sha(ROOT / "ml/tools/client.py"),
        "prompt_sha256": {
            arm: sha(ROOT / "ml/prompts_v2" / PROMPTS[arm]) for arm in args.arms
        },
        "model": "mlx-community/Qwen3-4B-4bit",
        "revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
        "weights_sha256": sha(args.model_dir / "model.safetensors"),
        "temperature": 0,
        "seed": 0,
        "thinking": False,
        "max_output_tokens": 800,
        "arms": args.arms,
        "split": args.split,
        "network_during_inference": False,
        "cloud_api_cost_rub": 0,
        "environment": {
            n: version(n) for n in ("mlx", "mlx-lm", "transformers", "jsonschema")
        },
        "policy": "Same inputs, schema, literal tool; rotating arm order. No JSON repair or label mutation. Existing test is reused development benchmark; diagnostic needs human Quality review.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    model, tok = load(str(args.model_dir), trust_remote_code=False)
    saved = []
    for group, records in sets:
        for index, record in enumerate(records):
            ordered = (
                args.arms[index % len(args.arms) :]
                + args.arms[: index % len(args.arms)]
            )
            for arm in ordered:
                wait_s = wait_for_live()
                encoded = tok.apply_chat_template(
                    [
                        {"role": "system", "content": prompts[arm]},
                        {
                            "role": "user",
                            "content": json.dumps(record["input"], ensure_ascii=False),
                        },
                    ],
                    tokenize=True,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
                mx.random.seed(0)
                tok.detokenizer.reset()
                t = time.perf_counter()
                parts = []
                last = None
                for item in stream_generate(
                    model, tok, encoded, max_tokens=800, sampler=make_sampler(temp=0)
                ):
                    parts.append(item.text)
                    last = item
                generation_s = time.perf_counter() - t
                raw = "".join(parts)
                prediction = None
                errors = []
                tool_start = time.perf_counter()
                try:
                    if last.finish_reason != "stop":
                        raise ValueError("OUTPUT_TRUNCATED")
                    prediction = convert(json.loads(raw), record["input"])
                    if prediction["status"] != "analyzed":
                        errors.append("NEEDS_REVIEW")
                except Exception as exc:
                    errors.append(type(exc).__name__ + ": " + str(exc)[:180])
                row = {
                    "id": record["id"],
                    "group": group,
                    "arm": arm,
                    "raw_text": raw,
                    "prediction": prediction,
                    "accepted": not errors,
                    "validation_errors": errors,
                    "generation_seconds": generation_s,
                    "validation_seconds": time.perf_counter() - tool_start,
                    "live_service_wait_seconds": wait_s,
                    "prompt_tokens": last.prompt_tokens,
                    "output_tokens": last.generation_tokens,
                    "finish_reason": last.finish_reason,
                    "peak_mlx_memory_gb": mx.get_peak_memory() / 1e9,
                }
                with (out / "responses.jsonl").open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                saved.append(row)
                print(
                    group,
                    record["id"],
                    arm,
                    "valid",
                    row["accepted"],
                    round(generation_s, 2),
                    flush=True,
                )
    summary = {}
    for arm in args.arms:
        summary[arm] = {}
        for group, records in sets:
            selected = [r for r in saved if r["arm"] == arm and r["group"] == group]
            if group != "diagnostic":
                summary[arm][group] = metrics(records, selected)
            else:
                pred = {
                    r["id"]: r["prediction"] if r["accepted"] else {} for r in selected
                }
                positive = [r for r in records if r["expected"]["critical"]]
                negative = [r for r in records if not r["expected"]["critical"]]

                def found(rid):
                    return any(
                        p["code"] == "safety_hazard" and p["severity"] == "critical"
                        for p in pred[rid].get("problems", [])
                    )

                summary[arm][group] = {
                    "n": len(records),
                    "critical_total": len(positive),
                    "critical_missed": sum(not found(r["id"]) for r in positive),
                    "false_critical": sum(
                        any(
                            p["severity"] == "critical"
                            for p in pred[r["id"]].get("problems", [])
                        )
                        for r in negative
                    ),
                    "accepted": sum(r["accepted"] for r in selected),
                }
            summary[arm][group]["usage"] = {
                k: sum(r[k] for r in selected)
                for k in (
                    "prompt_tokens",
                    "output_tokens",
                    "generation_seconds",
                    "validation_seconds",
                )
            }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "completed.json").write_text('{"complete":true}\n')
    print("Completed", args.session, flush=True)


if __name__ == "__main__":
    main()
