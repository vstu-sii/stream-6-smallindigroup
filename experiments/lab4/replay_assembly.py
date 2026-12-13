# ruff: noqa: E402
"""A/B assembly on IDENTICAL real F outputs; never regenerates or rewrites source data."""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha
from experiments.lab4.report import diagnostic
from ml.models.pipeline_v4i import convert, PROMPT_VERSION


def main():
    out = ROOT / "docs/experiments/results/lab4/assembly-i-v1"
    out.mkdir(parents=True, exist_ok=False)
    base = ROOT / "docs/experiments/results/lab4"
    all_records = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    sources = [base / "tune-f-v1/responses.jsonl", base / "final-f-v1/responses.jsonl"]
    files = [
        Path(__file__),
        ROOT / "ml/models/pipeline_v4i.py",
        ROOT / "ml/models/pipeline_v4h.py",
        ROOT / "ml/models/pipeline_v4f.py",
        ROOT / "ml/models/pipeline_v4.py",
        ROOT / "ml/tools/source.py",
        ROOT / "ml/tools/evidence.py",
        ROOT / "ml/tools/client.py",
        *sources,
        *sorted((ROOT / "ml/prompts_v2").glob("*.txt")),
    ]
    protocol = {
        "source_sha256": {str(f.relative_to(ROOT)): sha(f) for f in files},
        "candidate_version": PROMPT_VERSION,
        "model": "mlx-community/Qwen3-4B-4bit",
        "revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
        "new_generation_calls": 0,
        "reused_real_generation_calls": 154,
        "cloud_api_cost_rub": 0,
        "policy": "Assembly A/B: exactly the same raw F model outputs; parse JSON without repair, apply NEW explicitly defined I contract. Original F outcomes remain unchanged. I uses the identical F requests and H host metadata policy. Quality is development retest; new end-to-end inference is checked separately by real HTTP smoke.",
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    saved = []
    lookup = {r["id"]: r for r in all_records + diag}
    for source in sources:
        for original in rows(source):
            record = lookup[original["id"]]
            error = []
            prediction = None
            start = time.perf_counter()
            try:
                parsed = {}
                for call in original["calls"]:
                    if call["finish_reason"] != "stop":
                        raise ValueError("OUTPUT_TRUNCATED")
                    parsed[call["stage"]] = json.loads(call["raw_text"])
                prediction = convert(
                    parsed["safety"], parsed["ordinary"], record["input"]
                )
                if prediction["status"] != "analyzed":
                    error.append("NEEDS_REVIEW")
            except Exception as exc:
                error.append(type(exc).__name__ + ": " + str(exc)[:180])
            row = {
                "id": original["id"],
                "group": original["group"],
                "arm": "i",
                "source_session": source.parent.name,
                "calls": [],
                "reused_real_calls": len(original["calls"]),
                "prediction": prediction,
                "accepted": not error,
                "validation_errors": error,
                "validation_seconds": time.perf_counter() - start,
                "generation_seconds": 0.0,
                "prompt_tokens": 0,
                "output_tokens": 0,
                "source_usage": {
                    k: original[k]
                    for k in ("generation_seconds", "prompt_tokens", "output_tokens")
                },
            }
            with (out / "responses.jsonl").open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            saved.append(row)
    summary = {"i": {}}
    for group in ["tune", "test", "diagnostic"]:
        records = (
            diag
            if group == "diagnostic"
            else [r for r in all_records if r["split"] == group]
        )
        selected = [r for r in saved if r["group"] == group]
        report = (
            diagnostic(records, selected)
            if group == "diagnostic"
            else metrics(records, selected)
        )
        report["usage"] = {
            k: sum(r[k] for r in selected)
            for k in (
                "prompt_tokens",
                "output_tokens",
                "generation_seconds",
                "validation_seconds",
            )
        }
        report["reused_usage"] = {
            k: sum(r["source_usage"][k] for r in selected)
            for k in ("prompt_tokens", "output_tokens", "generation_seconds")
        }
        report["new_generation_calls"] = 0
        summary["i"][group] = report
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "completed.json").write_text('{"complete":true}\n')
    print(
        json.dumps(
            {
                group: {
                    k: report[k]
                    for k in ["accepted", "critical_missed", "false_critical"]
                    if k in report
                }
                for group, report in summary["i"].items()
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
