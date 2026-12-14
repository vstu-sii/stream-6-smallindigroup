# ruff: noqa: E402
"""S: explicit new application policy on unchanged real R outputs; original results remain."""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha
from experiments.lab4.report import diagnostic
from experiments.lab4.revision2.check import evaluate, gate_failures
from tests.evals.metrics import batch_metrics
from ml.models.advisory_core import convert
from ml.models.review_guards import apply


def main():
    source = ROOT / "docs/experiments/results/lab4/r2-instruct-pqr-v1"
    evaluate(source.name)
    out = ROOT / "docs/experiments/results/lab4/r2-guardrails-s-v2"
    out.mkdir(parents=True, exist_ok=False)
    data = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    byid = {r["id"]: r for r in data + diag}
    files = [
        Path(__file__),
        ROOT / "ml/models/advisory_core.py",
        ROOT / "ml/models/review_guards.py",
        source / "responses.jsonl",
        source / "protocol.json",
        ROOT / "tests/evals/thresholds.json",
    ]
    protocol = {
        "source_sha256": {str(f.relative_to(ROOT)): sha(f) for f in files},
        "source_session": source.name,
        "source_arm": "r",
        "new_generation_calls": 0,
        "reused_real_generation_calls": 77,
        "cloud_api_cost_rub": 0,
        "policy": "Post-hoc application-policy S, same raw R outputs. Severity is explicitly advisory in S internal contract; JSON/code/IDs/root remain strict, not repaired. Text-grounded finite guards contain no record IDs or expected labels. All original R errors remain. Known development benchmark, not independent holdout; fresh HTTP verification follows.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    saved = []
    for original in (r for r in rows(source / "responses.jsonl") if r["arm"] == "r"):
        record = byid[original["id"]]
        start = time.perf_counter()
        errors = []
        prediction = None
        audit = []
        try:
            if original["finish_reason"] != "stop":
                raise ValueError("OUTPUT_TRUNCATED")
            prediction, audit = apply(
                record["input"],
                convert(json.loads(original["raw_text"]), record["input"]),
            )
            if prediction["status"] != "analyzed":
                errors.append("NEEDS_REVIEW")
        except Exception as exc:
            errors.append(type(exc).__name__ + ": " + str(exc)[:180])
        row = {
            "id": original["id"],
            "group": original["group"],
            "arm": "s",
            "prediction": prediction,
            "accepted": not errors,
            "validation_errors": errors,
            "guard_audit": audit,
            "source_session": source.name,
            "source_arm": "r",
            "new_generation_calls": 0,
            "validation_seconds": time.perf_counter() - start,
            "source_usage": {
                k: original[k]
                for k in (
                    "prompt_tokens",
                    "prefill_tokens",
                    "output_tokens",
                    "generation_seconds",
                    "prefix_setup_seconds",
                )
            },
        }
        with (out / "responses.jsonl").open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        saved.append(row)
    summary = {"s": {}}
    for group, records in [
        ("training_replay", [r for r in data if r["split"] == "tune"]),
        ("test", [r for r in data if r["split"] == "test"]),
        ("diagnostic", diag),
    ]:
        selected = [r for r in saved if r["group"] == group]
        summary["s"][group] = (
            diagnostic(records, selected)
            if group == "diagnostic"
            else metrics(records, selected)
        )
    bm, errs = batch_metrics(
        rows(ROOT / "docs/quality/golden-dataset/batches-v2.0.jsonl"),
        {r["id"]: r for r in data},
        {
            r["id"]: r["prediction"] if r["accepted"] else {}
            for r in saved
            if r["group"] != "diagnostic"
        },
    )
    summary["s"]["batches"] = {"metrics": bm, "errors": errs}
    summary["s"]["failed_gates"] = gate_failures(summary["s"])
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "completed.json").write_text('{"complete":true}\n')
    print("failed gates:", summary["s"]["failed_gates"])
    print("diagnostic:", summary["s"]["diagnostic"])
    if summary["s"]["failed_gates"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
