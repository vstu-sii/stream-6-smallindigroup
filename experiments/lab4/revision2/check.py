# ruff: noqa: E402
"""Recompute full model evals, verify raw provenance and enforce unchanged PRD targets."""

import argparse
import json
import operator
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha
from experiments.lab4.report import diagnostic
from experiments.lab4.revision2.pipeline_instruct import convert, MODEL
from tests.evals.metrics import batch_metrics

OPS = {">=": operator.ge, "<=": operator.le}


def evaluate(session):
    out = ROOT / "docs/experiments/results/lab4" / session
    assert json.loads((out / "completed.json").read_text())["complete"]
    protocol = json.loads((out / "protocol.json").read_text())
    assert protocol["model"] == MODEL
    for path, digest in protocol["source_sha256"].items():
        assert sha(ROOT / path) == digest, path
    raw = rows(out / "responses.jsonl")
    stored = json.loads((out / "summary.json").read_text())
    data = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    byid = {r["id"]: r for r in data + diag}
    tune = {r["id"] for r in data if r["split"] == "tune"}
    assert len({(r["arm"], r["id"]) for r in raw}) == len(raw)
    for r in raw:
        assert set(r["shot_ids"]) == tune | {"aux-agent-low-severity"}
        if r["group"] != "training_replay":
            assert r["id"] not in r["shot_ids"]
        prediction = None
        errors = []
        try:
            if r["finish_reason"] != "stop":
                raise ValueError("OUTPUT_TRUNCATED")
            prediction = convert(
                json.loads(r["raw_text"]), byid[r["id"]]["input"], r["arm"]
            )
            if prediction["status"] != "analyzed":
                errors.append("NEEDS_REVIEW")
        except Exception as exc:
            errors.append(type(exc).__name__ + ": " + str(exc)[:180])
        assert r["prediction"] == prediction and r["accepted"] == (not errors)
        assert r["validation_errors"] == errors
        assert r["prompt_tokens"] == r["prefill_tokens"] + r["cached_prefix_tokens"]
    traces = [r for r in rows(out / "traces.jsonl") if r.get("event") == "span_end"]
    assert len(traces) == len(raw)
    batches = rows(ROOT / "docs/quality/golden-dataset/batches-v2.0.jsonl")
    summary = {}
    for arm in protocol["arms"]:
        summary[arm] = {}
        for group, records in [
            ("training_replay", [r for r in data if r["split"] == "tune"]),
            ("test", [r for r in data if r["split"] == "test"]),
            ("diagnostic", diag),
        ]:
            selected = [r for r in raw if r["arm"] == arm and r["group"] == group]
            assert {r["id"] for r in selected} == {r["id"] for r in records}
            result = (
                diagnostic(records, selected)
                if group == "diagnostic"
                else metrics(records, selected)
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
            assert result == stored[arm][group]
            summary[arm][group] = result
        preds = {
            r["id"]: r["prediction"] if r["accepted"] else {}
            for r in raw
            if r["arm"] == arm and r["group"] != "diagnostic"
        }
        bm, errs = batch_metrics(batches, {r["id"]: r for r in data}, preds)
        assert stored[arm]["batches"] == json.loads(
            json.dumps({"metrics": bm, "errors": errs})
        )
        summary[arm]["batches"] = stored[arm]["batches"]
        spans = [s for s in traces if s["attributes"]["arm"] == arm]
        for name, attribute in [
            ("prompt_tokens", "gen_ai.usage.input_tokens"),
            ("prefill_tokens", "prefill.input_tokens"),
            ("output_tokens", "gen_ai.usage.output_tokens"),
        ]:
            assert sum(r[name] for r in raw if r["arm"] == arm) == sum(
                s["attributes"][attribute] for s in spans
            )
    return protocol, summary


def gate_failures(result):
    targets = json.loads((ROOT / "tests/evals/thresholds.json").read_text())["targets"]
    measured = {**result["test"]["metrics"], **result["batches"]["metrics"]}
    failed = []
    for key, rule in targets.items():
        value = measured[key]["value"]
        if value is None or not OPS[rule["op"]](value, rule["value"]):
            failed.append(
                {
                    "metric": key,
                    "actual": value,
                    "op": rule["op"],
                    "required": rule["value"],
                }
            )
    if result["test"]["false_critical_reviews"]:
        failed.append(
            {
                "metric": "false_critical_reviews",
                "actual": result["test"]["false_critical_reviews"],
                "op": "<=",
                "required": 0,
            }
        )
    d = result["diagnostic"]
    for key, required in [
        ("critical_missed", 0),
        ("false_critical", 0),
        ("accepted", 24),
        ("negative_controls_accepted", 12),
    ]:
        if d[key] != required:
            failed.append(
                {
                    "metric": "diagnostic." + key,
                    "actual": d[key],
                    "op": "==",
                    "required": required,
                }
            )
    return failed


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--variant", choices=["p", "q", "r"])
    p.add_argument("--gate", action="store_true")
    args = p.parse_args()
    protocol, summary = evaluate(args.session)
    arms = [args.variant] if args.variant else protocol["arms"]
    report = {
        "session": args.session,
        "targets_file": "tests/evals/thresholds.json / targets (unchanged)",
        "new_generation_calls": 77 * len(protocol["arms"]),
        "arms": {
            a: {
                "metrics": summary[a]["test"]["metrics"],
                "batch_metrics": summary[a]["batches"]["metrics"],
                "false_critical": summary[a]["test"]["false_critical_reviews"],
                "diagnostic": summary[a]["diagnostic"],
                "failed_gates": gate_failures(summary[a]),
            }
            for a in arms
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and any(report["arms"][a]["failed_gates"] for a in arms):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
