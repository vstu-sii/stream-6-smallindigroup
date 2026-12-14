# ruff: noqa: E402
"""LOO tune comparison and frozen development retest; offline, no label repair."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.revision2.pipeline_m import messages, convert, rows, fingerprint
from experiments.lab4.run_ab import wait_for_live, metrics, sha
from experiments.lab4.report import diagnostic
from ml.tracing.local import tracer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--split", choices=["loo-tune", "final"], required=True)
    p.add_argument("--arms", nargs="+", choices=["m", "n"], default=["m", "n"])
    p.add_argument("--compact", action="store_true")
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
    sets = (
        [("tune", [r for r in records if r["split"] == "tune"])]
        if args.split == "loo-tune"
        else [
            ("test", [r for r in records if r["split"] == "test"]),
            ("diagnostic", diag),
        ]
    )
    protocol = {
        "source_sha256": {
            **fingerprint(),
            str(Path(__file__).relative_to(ROOT)): sha(__file__),
        },
        "model": "mlx-community/Qwen3-4B-4bit",
        "revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
        "weights_sha256": sha(Path(args.model_dir) / "model.safetensors"),
        "environment": {n: version(n) for n in ("mlx", "mlx-lm", "transformers")},
        "arms": args.arms,
        "split": args.split,
        "compact_metadata": args.compact,
        "temperature": 0,
        "seed": 0,
        "thinking": False,
        "max_output_tokens": 800,
        "cloud_api_cost_rub": 0,
        "new_model_downloads": False,
        "policy": "12 team tune plus 12 explicitly agent-authored auxiliary training examples. M full instructions and metadata; N compact instructions and source only. On LOO tune exclude the current record; on development test use all 12 tune examples. Existing test was already inspected, not independent holdout. Same bounded host policy, plus evidence-clause minor-remark low severity and explicit needs_review for unclassified non-promotional negative reviews. No model-specific IDs/expected test labels in context; no JSON repair.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    tracing, provider = tracer(out / "traces.jsonl")
    model, tok = load(args.model_dir, trust_remote_code=False)
    saved = []
    try:
        for group, group_records in sets:
            for i, record in enumerate(group_records):
                ordered = (
                    args.arms[i % len(args.arms) :] + args.arms[: i % len(args.arms)]
                )
                for arm in ordered:
                    msg, shots = messages(
                        record["input"],
                        arm,
                        record["id"] if args.split == "loo-tune" else None,
                        args.compact,
                    )
                    encoded = tok.apply_chat_template(
                        msg,
                        tokenize=True,
                        add_generation_prompt=True,
                        enable_thinking=False,
                    )
                    if len(encoded) > 8192:
                        raise ValueError("INPUT_TOKEN_LIMIT")
                    waiting = wait_for_live()
                    mx.random.seed(0)
                    tok.detokenizer.reset()
                    start = time.perf_counter()
                    with tracing.start_as_current_span(
                        "llm.generate",
                        attributes={
                            "arm": arm,
                            "split": group,
                            "review_id": record["id"],
                            "prompt_version": "lab4-r2-" + arm,
                            "cost_rub": 0.0,
                        },
                    ) as span:
                        parts = []
                        for item in stream_generate(
                            model,
                            tok,
                            encoded,
                            max_tokens=800,
                            sampler=make_sampler(temp=0),
                        ):
                            parts.append(item.text)
                        raw = "".join(parts)
                        generation = time.perf_counter() - start
                        span.set_attribute(
                            "gen_ai.usage.input_tokens", item.prompt_tokens
                        )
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
                        "prompt_tokens": item.prompt_tokens,
                        "output_tokens": item.generation_tokens,
                        "generation_seconds": generation,
                        "validation_seconds": time.perf_counter() - start,
                        "live_service_wait_seconds": waiting,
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
                        "output_tokens",
                        "generation_seconds",
                        "validation_seconds",
                    )
                }
                summary[arm][group] = result
        (out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
        )
        (out / "completed.json").write_text('{"complete":true}\n')
    finally:
        provider.shutdown()


if __name__ == "__main__":
    main()
