# ruff: noqa: E402
"""Context metadata ablation, preserving all raw generations and real SDK spans."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, sha, wait_for_live, convert, metrics
from ml.models.pipeline_v4i import requests, convert as convert_d, PROMPT_VERSION
from ml.tracing.local import tracer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--split", choices=["tune", "final"], required=True)
    p.add_argument("--arms", nargs="+", choices=["a", "g"], default=["a", "g"])
    args = p.parse_args()
    if not args.session.replace("-", "").isalnum():
        p.error("Invalid session")
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler
    from importlib.metadata import version

    data = ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl"
    diagnostic = ROOT / "experiments/lab4/safety-diagnostic.jsonl"
    sets = (
        [("tune", [r for r in rows(data) if r["split"] == "tune"])]
        if args.split == "tune"
        else [
            ("test", [r for r in rows(data) if r["split"] == "test"]),
            ("diagnostic", rows(diagnostic)),
        ]
    )
    files = [
        Path(__file__),
        ROOT / "ml/models/pipeline_v4.py",
        ROOT / "ml/models/pipeline_v4f.py",
        ROOT / "ml/models/pipeline_v4h.py",
        ROOT / "ml/models/pipeline_v4i.py",
        ROOT / "ml/tools/source.py",
        ROOT / "ml/tools/evidence.py",
        ROOT / "ml/tools/client.py",
        data,
        diagnostic,
        *sorted((ROOT / "ml/prompts_v2").glob("*.txt")),
    ]
    protocol = {
        "source_sha256": {str(f.relative_to(ROOT)): sha(f) for f in files},
        "model": "mlx-community/Qwen3-4B-4bit",
        "revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
        "weights_sha256": sha(Path(args.model_dir) / "model.safetensors"),
        "candidate_version": PROMPT_VERSION,
        "temperature": 0,
        "seed": 0,
        "thinking": False,
        "arms": args.arms,
        "split": args.split,
        "cloud_api_cost_rub": 0,
        "network_during_inference": False,
        "environment": {
            n: version(n)
            for n in (
                "mlx",
                "mlx-lm",
                "transformers",
                "jsonschema",
                "opentelemetry-sdk",
            )
        },
        "policy": "Exploratory tune-only context ablation: omit platform/review_id/product_id/rating from ordinary input. Compare against recorded I assembly-tune control; do not adopt without full evaluation. Paired rotating order. A is original full-task literal quote; F is fixed-action contrastive two-pass safety + ordinary source-ID extraction. Pipeline comparison, not prompt-only causal test. Reused test is a development benchmark; diagnostic is agent-authored and requires human review. No JSON repair.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    tracing, provider = tracer(out / "traces.jsonl")
    model, tok = load(args.model_dir, trust_remote_code=False)
    baseline = (ROOT / "ml/prompts_v2/a-baseline.txt").read_text()
    saved = []
    try:
        for group, records in sets:
            for i, record in enumerate(records):
                ordered = (
                    args.arms[i % len(args.arms) :] + args.arms[: i % len(args.arms)]
                )
                for arm in ordered:
                    calls = []
                    parsed = {}
                    errors = []
                    prediction = None
                    specs = (
                        [("baseline", baseline, record["input"], 800)]
                        if arm == "a"
                        else requests(record["input"])
                    )
                    for stage, prompt, payload, limit in specs:
                        if arm == "g" and stage == "ordinary":
                            payload = {"source": payload["source"]}
                        wait = wait_for_live()
                        encoded = tok.apply_chat_template(
                            [
                                {"role": "system", "content": prompt},
                                {
                                    "role": "user",
                                    "content": json.dumps(payload, ensure_ascii=False),
                                },
                            ],
                            tokenize=True,
                            add_generation_prompt=True,
                            enable_thinking=False,
                        )
                        mx.random.seed(0)
                        tok.detokenizer.reset()
                        start = time.perf_counter()
                        with tracing.start_as_current_span(
                            "llm.generate",
                            attributes={
                                "arm": arm,
                                "stage": stage,
                                "review_id": record["id"],
                                "split": group,
                                "gen_ai.request.model": protocol["model"],
                                "prompt_version": PROMPT_VERSION
                                if arm == "g"
                                else sha(ROOT / "ml/prompts_v2/a-baseline.txt"),
                                "cost_rub": 0.0,
                            },
                        ) as span:
                            parts = []
                            for item in stream_generate(
                                model,
                                tok,
                                encoded,
                                max_tokens=limit,
                                sampler=make_sampler(temp=0),
                            ):
                                parts.append(item.text)
                            raw = "".join(parts)
                            call = {
                                "stage": stage,
                                "raw_text": raw,
                                "prompt_tokens": item.prompt_tokens,
                                "output_tokens": item.generation_tokens,
                                "generation_seconds": time.perf_counter() - start,
                                "live_service_wait_seconds": wait,
                                "finish_reason": item.finish_reason,
                            }
                            for key, value in {
                                "gen_ai.usage.input_tokens": item.prompt_tokens,
                                "gen_ai.usage.output_tokens": item.generation_tokens,
                                "latency_seconds": call["generation_seconds"],
                                "finish_reason": item.finish_reason,
                            }.items():
                                span.set_attribute(key, value)
                            calls.append(call)
                            try:
                                if item.finish_reason != "stop":
                                    raise ValueError("OUTPUT_TRUNCATED")
                                parsed[stage] = json.loads(raw)
                            except Exception as exc:
                                errors.append(
                                    type(exc).__name__ + ": " + str(exc)[:150]
                                )
                    start = time.perf_counter()
                    if not errors:
                        try:
                            prediction = (
                                convert(parsed["baseline"], record["input"])
                                if arm == "a"
                                else convert_d(
                                    parsed["safety"],
                                    parsed["ordinary"],
                                    record["input"],
                                )
                            )
                            if prediction["status"] != "analyzed":
                                errors.append("NEEDS_REVIEW")
                        except Exception as exc:
                            errors.append(type(exc).__name__ + ": " + str(exc)[:180])
                    row = {
                        "id": record["id"],
                        "group": group,
                        "arm": arm,
                        "calls": calls,
                        "prediction": prediction,
                        "accepted": not errors,
                        "validation_errors": errors,
                        "validation_seconds": time.perf_counter() - start,
                        "peak_mlx_memory_gb": mx.get_peak_memory() / 1e9,
                    }
                    for key in (
                        "prompt_tokens",
                        "output_tokens",
                        "generation_seconds",
                        "live_service_wait_seconds",
                    ):
                        row[key] = sum(c[key] for c in calls)
                    with (out / "responses.jsonl").open("a") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    saved.append(row)
                    print(
                        group,
                        record["id"],
                        arm,
                        row["accepted"],
                        round(row["generation_seconds"], 2),
                        errors,
                        flush=True,
                    )
        summary = {}
        for arm in args.arms:
            summary[arm] = {}
            for group, records in sets:
                selected = [r for r in saved if r["arm"] == arm and r["group"] == group]
                if group != "diagnostic":
                    report = metrics(records, selected)
                else:
                    lookup = {r["id"]: r for r in selected}

                    def critical(record):
                        row = lookup[record["id"]]
                        return row["accepted"] and any(
                            p["severity"] == "critical"
                            for p in row["prediction"]["problems"]
                        )

                    positives = [r for r in records if r["expected"]["critical"]]
                    negatives = [r for r in records if not r["expected"]["critical"]]
                    report = {
                        "n": len(records),
                        "critical_total": len(positives),
                        "critical_missed": sum(not critical(r) for r in positives),
                        "false_critical": sum(critical(r) for r in negatives),
                        "accepted": sum(r["accepted"] for r in selected),
                        "negative_controls_accepted": sum(
                            lookup[r["id"]]["accepted"] for r in negatives
                        ),
                    }
                report["usage"] = {
                    k: sum(r[k] for r in selected)
                    for k in (
                        "prompt_tokens",
                        "output_tokens",
                        "generation_seconds",
                        "validation_seconds",
                    )
                }
                report["generation_calls"] = sum(len(r["calls"]) for r in selected)
                summary[arm][group] = report
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
        )
        (out / "completed.json").write_text('{"complete":true}\n')
    finally:
        provider.shutdown()


if __name__ == "__main__":
    main()
