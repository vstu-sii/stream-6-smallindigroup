# ruff: noqa: E402
"""Same S2 application policy for P/R: verify context reduction without target regression."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha
from experiments.lab4.report import diagnostic
from experiments.lab4.revision2.check import evaluate, OPS
from tests.evals.metrics import batch_metrics
from ml.models.advisory_core import convert
from ml.models.review_guards import apply


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--session", default="r2-guard-context-v1")
    args = p.parse_args()
    source = ROOT / "docs/experiments/results/lab4/r2-instruct-pqr-v1"
    evaluate(source.name)
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    data = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    lookup = {r["id"]: r for r in data + diag}
    original = rows(source / "responses.jsonl")
    files = [
        Path(__file__),
        ROOT / "ml/models/advisory_core.py",
        ROOT / "ml/models/review_guards.py",
        source / "responses.jsonl",
    ]
    (out / "protocol.json").write_text(
        json.dumps(
            {
                "source_sha256": {str(f.relative_to(ROOT)): sha(f) for f in files},
                "new_generation_calls": 0,
                "reused_real_generation_calls": 154,
                "cloud_api_cost_rub": 0,
                "policy": "Identical S2 guards on real P full-metadata and R source-only model outputs. Post-hoc policy iteration, original predictions unchanged. Primary metrics exclude training replay.",
            },
            indent=2,
        )
        + "\n"
    )
    saved = []
    for r in (r for r in original if r["arm"] in {"p", "r"}):
        prediction = None
        audit = []
        errors = []
        try:
            if r["finish_reason"] != "stop":
                raise ValueError("OUTPUT_TRUNCATED")
            prediction, audit = apply(
                lookup[r["id"]]["input"],
                convert(json.loads(r["raw_text"]), lookup[r["id"]]["input"]),
            )
            if prediction["status"] != "analyzed":
                errors.append("NEEDS_REVIEW")
        except Exception as exc:
            errors.append(type(exc).__name__ + ": " + str(exc)[:180])
        row = {
            "id": r["id"],
            "group": r["group"],
            "source_arm": r["arm"],
            "prediction": prediction,
            "accepted": not errors,
            "validation_errors": errors,
            "guard_audit": audit,
            "source_prompt_tokens": r["prompt_tokens"],
            "source_prefill_tokens": r["prefill_tokens"],
        }
        with (out / "responses.jsonl").open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        saved.append(row)
    summary = {}
    for arm in ["p", "r"]:
        test = [r for r in saved if r["source_arm"] == arm and r["group"] == "test"]
        report = metrics([r for r in data if r["split"] == "test"], test)
        preds = {
            r["id"]: r["prediction"] if r["accepted"] else {}
            for r in saved
            if r["source_arm"] == arm and r["group"] != "diagnostic"
        }
        bm, errs = batch_metrics(
            rows(ROOT / "docs/quality/golden-dataset/batches-v2.0.jsonl"),
            {r["id"]: r for r in data},
            preds,
        )
        report["batch_metrics"] = bm
        report["batch_errors"] = errs
        report["diagnostic"] = diagnostic(
            diag,
            [r for r in saved if r["source_arm"] == arm and r["group"] == "diagnostic"],
        )
        report["logical_test_input_tokens"] = sum(
            r["source_prompt_tokens"] for r in test
        )
        summary[arm] = report
    targets = json.loads((ROOT / "tests/evals/thresholds.json").read_text())["targets"]
    degraded = []
    for key, rule in targets.items():
        values = {
            a: {**summary[a]["metrics"], **summary[a]["batch_metrics"]}[key]["value"]
            for a in ["p", "r"]
        }
        if values["p"] is not None and (
            values["r"] is None or not OPS[rule["op"]](values["r"], values["p"])
        ):
            degraded.append(key)
    summary["target_metrics_degraded"] = degraded
    assert not degraded, degraded
    assert (
        summary["r"]["logical_test_input_tokens"]
        < summary["p"]["logical_test_input_tokens"]
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "completed.json").write_text('{"complete":true}\n')
    print(
        "Context input:",
        summary["p"]["logical_test_input_tokens"],
        "->",
        summary["r"]["logical_test_input_tokens"],
        "target regressions:",
        degraded,
    )


if __name__ == "__main__":
    main()
