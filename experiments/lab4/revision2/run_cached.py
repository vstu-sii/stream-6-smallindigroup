# ruff: noqa: E402
"""Frozen paired checkpoint/context A/B with static-prefix cache and all 53+24 records."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.revision2.pipeline_instruct import (
    messages,
    convert,
    rows,
    fingerprint,
    MODEL,
)
from experiments.lab4.revision2.prefix_cache import PrefixCache
from experiments.lab4.run_ab import wait_for_live, metrics, sha
from experiments.lab4.report import diagnostic
from tests.evals.metrics import batch_metrics
from ml.tracing.local import tracer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--session", required=True)
    p.add_argument(
        "--arms", nargs="+", choices=["p", "q", "r"], default=["p", "q", "r"]
    )
    args = p.parse_args()
    if not args.session.replace("-", "").isalnum():
        p.error("Invalid session name")
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler
    from importlib.metadata import version

    records = rows()
    diag = [
        json.loads(line)
        for line in (ROOT / "experiments/lab4/safety-diagnostic.jsonl")
        .read_text()
        .splitlines()
    ]
    sets = [
        ("training_replay", [r for r in records if r["split"] == "tune"]),
        ("test", [r for r in records if r["split"] == "test"]),
        ("diagnostic", diag),
    ]
    files = [
        Path(__file__),
        ROOT / "experiments/lab4/revision2/prefix_cache.py",
        ROOT / "experiments/lab4/safety-diagnostic.jsonl",
        ROOT / "tests/evals/thresholds.json",
        ROOT / "docs/quality/golden-dataset/batches-v2.0.jsonl",
    ]
    assert sha(Path(args.model_dir) / "model.safetensors") == MODEL["weights_sha256"], (
        "Wrong model checkpoint"
    )
    protocol = {
        "source_sha256": {
            **fingerprint(),
            **{str(f.relative_to(ROOT)): sha(f) for f in files},
        },
        "model": MODEL,
        "environment": {n: version(n) for n in ("mlx", "mlx-lm", "transformers")},
        "arms": args.arms,
        "temperature": 0,
        "seed": 0,
        "thinking": False,
        "max_output_tokens": 800,
        "cloud_api_cost_rub": 0,
        "policy": "All 12 team tune and one agent-authored low-severity example used as training. training_replay is not validation. Primary test is the same already-inspected 41 development cases. Diagnostic is agent-authored, not human holdout. P full guide+metadata, Q compact guide+source only, R full guide+source only. Rotating paired order. Private static-prefix caches contain training only, cloned per review. Strict JSON/schema/evidence; no repair.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    tracing, provider = tracer(out / "traces.jsonl")
    model, tok = load(args.model_dir, trust_remote_code=False)
    caches = {"full": PrefixCache(model, tok), "compact": PrefixCache(model, tok)}
    saved = []
    started = time.perf_counter()
    try:
        for group, group_records in sets:
            for i, record in enumerate(group_records):
                ordered = (
                    args.arms[i % len(args.arms) :] + args.arms[: i % len(args.arms)]
                )
                for arm in ordered:
                    msg, shots = messages(record["input"], arm)
                    wait = wait_for_live()
                    mx.random.seed(0)
                    tok.detokenizer.reset()
                    setup = time.perf_counter()
                    suffix, kv, total, prefix, built = caches[
                        "compact" if arm == "q" else "full"
                    ].prepare(msg)
                    setup = time.perf_counter() - setup
                    if total > 8192:
                        raise ValueError("INPUT_TOKEN_LIMIT")
                    start = time.perf_counter()
                    with tracing.start_as_current_span(
                        "llm.generate",
                        attributes={
                            "arm": arm,
                            "split": group,
                            "review_id": record["id"],
                            "gen_ai.request.model": MODEL["id"],
                            "gen_ai.usage.input_tokens": total,
                            "prefill.input_tokens": len(suffix),
                            "cache.prefix_tokens": prefix,
                            "cost_rub": 0.0,
                        },
                    ) as span:
                        parts = []
                        for item in stream_generate(
                            model,
                            tok,
                            suffix,
                            prompt_cache=kv,
                            max_tokens=800,
                            sampler=make_sampler(temp=0),
                        ):
                            parts.append(item.text)
                        raw = "".join(parts)
                        generation = time.perf_counter() - start
                        span.set_attribute(
                            "gen_ai.usage.output_tokens", item.generation_tokens
                        )
                        span.set_attribute("latency_seconds", generation)
                    start = time.perf_counter()
                    prediction = None
                    errors = []
                    try:
                        if item.finish_reason != "stop":
                            raise ValueError("OUTPUT_TRUNCATED")
                        prediction = convert(json.loads(raw), record["input"], arm)
                        if prediction["status"] != "analyzed":
                            errors.append("NEEDS_REVIEW")
                    except Exception as exc:
                        errors.append(type(exc).__name__ + ": " + str(exc)[:180])
                    row = {
                        "id": record["id"],
                        "group": group,
                        "arm": arm,
                        "shot_ids": shots,
                        "raw_text": raw,
                        "prediction": prediction,
                        "accepted": not errors,
                        "validation_errors": errors,
                        "prompt_tokens": total,
                        "prefill_tokens": len(suffix),
                        "cached_prefix_tokens": prefix,
                        "prefix_built": built,
                        "prefix_setup_seconds": setup,
                        "output_tokens": item.generation_tokens,
                        "generation_seconds": generation,
                        "validation_seconds": time.perf_counter() - start,
                        "live_service_wait_seconds": wait,
                        "finish_reason": item.finish_reason,
                        "peak_mlx_memory_gb": mx.get_peak_memory() / 1e9,
                    }
                    with (out / "responses.jsonl").open("a") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    saved.append(row)
                    print(
                        group,
                        record["id"],
                        arm,
                        row["accepted"],
                        round(generation, 2),
                        errors,
                        flush=True,
                    )
        batches = [
            json.loads(line)
            for line in (ROOT / "docs/quality/golden-dataset/batches-v2.0.jsonl")
            .read_text()
            .splitlines()
        ]
        summary = {}
        for arm in args.arms:
            summary[arm] = {}
            for group, group_records in sets:
                selected = [r for r in saved if r["arm"] == arm and r["group"] == group]
                result = (
                    diagnostic(group_records, selected)
                    if group == "diagnostic"
                    else metrics(group_records, selected)
                )
                result["usage"] = {
                    k: sum(r[k] for r in selected)
                    for k in (
                        "prompt_tokens",
                        "prefill_tokens",
                        "output_tokens",
                        "generation_seconds",
                        "validation_seconds",
                        "prefix_setup_seconds",
                    )
                }
                summary[arm][group] = result
            predictions = {
                r["id"]: r["prediction"] if r["accepted"] else {}
                for r in saved
                if r["arm"] == arm and r["group"] != "diagnostic"
            }
            bm, errors = batch_metrics(
                batches, {r["id"]: r for r in records}, predictions
            )
            summary[arm]["batches"] = {"metrics": bm, "errors": errors}
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
        )
        (out / "completed.json").write_text(
            json.dumps(
                {"complete": True, "wall_seconds": time.perf_counter() - started}
            )
            + "\n"
        )
    finally:
        provider.shutdown()


if __name__ == "__main__":
    main()
