# ruff: noqa: E402
"""Selected S2: offline provenance + all unchanged targets, plus real HTTP/runtime evidence."""

import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha
from experiments.lab4.report import diagnostic
from experiments.lab4.revision2.check import evaluate, gate_failures
from tests.evals.metrics import batch_metrics
from ml.models.advisory_core import convert
from ml.models.review_guards import apply
from ml.models.r2 import messages as production_messages, versions
from experiments.lab4.revision2.pipeline_instruct import (
    messages as experimental_messages,
)


def verify(include_runtime=True):
    source = ROOT / "docs/experiments/results/lab4/r2-instruct-pqr-v1"
    evaluate(source.name)
    selected = ROOT / "docs/experiments/results/lab4/r2-guardrails-s-v2"
    assert json.loads((selected / "completed.json").read_text())["complete"]
    protocol = json.loads((selected / "protocol.json").read_text())
    for path, digest in protocol["source_sha256"].items():
        assert sha(ROOT / path) == digest, path
    data = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    byid = {r["id"]: r for r in data + diag}
    raw = {r["id"]: r for r in rows(source / "responses.jsonl") if r["arm"] == "r"}
    saved = rows(selected / "responses.jsonl")
    assert len(saved) == 77
    assert {r["id"] for r in saved} == set(byid)
    for r in saved:
        inp = byid[r["id"]]["input"]
        expected, audit = apply(inp, convert(json.loads(raw[r["id"]]["raw_text"]), inp))
        assert expected == r["prediction"] and audit == r["guard_audit"]
        assert r["accepted"] == (expected["status"] == "analyzed")
        assert production_messages(inp) == experimental_messages(inp, "r")[0]
    result = {}
    for group, records in [
        ("training_replay", [r for r in data if r["split"] == "tune"]),
        ("test", [r for r in data if r["split"] == "test"]),
        ("diagnostic", diag),
    ]:
        selected_rows = [r for r in saved if r["group"] == group]
        result[group] = (
            diagnostic(records, selected_rows)
            if group == "diagnostic"
            else metrics(records, selected_rows)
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
    result["batches"] = {"metrics": bm, "errors": errs}
    result["failed_gates"] = gate_failures(result)
    assert (
        json.loads(json.dumps(result))
        == json.loads((selected / "summary.json").read_text())["s"]
    )
    assert not result["failed_gates"], result["failed_gates"]
    # Canary: real selected predictions with one critical removed MUST trip the target.
    mutated = copy.deepcopy(saved)
    critical = next(
        r
        for r in mutated
        if r["group"] == "test"
        and any(p["code"] == "safety_hazard" for p in r["prediction"]["problems"])
    )
    critical["prediction"]["problems"] = [
        p for p in critical["prediction"]["problems"] if p["code"] != "safety_hazard"
    ]
    bad = metrics(
        [r for r in data if r["split"] == "test"],
        [r for r in mutated if r["group"] == "test"],
    )
    canary = {**result, "test": bad}
    assert any(g["metric"] == "critical_missed" for g in gate_failures(canary))
    for session in ["r2-instruct-cache-q-v2", "r2-instruct-cache-r-v2"]:
        proof = ROOT / "docs/experiments/results/lab4" / session
        p = json.loads((proof / "protocol.json").read_text())
        for path, digest in p["source_sha256"].items():
            assert sha(ROOT / path) == digest, path
        assert json.loads((proof / "completed.json").read_text())["complete"]
        records = rows(proof / "responses.jsonl")
        assert len(records) == 8
        for rid in p["ids"]:
            pair = [r for r in records if r["id"] == rid]
            assert len(pair) == 2 and pair[0]["raw_text"] == pair[1]["raw_text"]
    context = ROOT / "docs/experiments/results/lab4/r2-guard-context-v1"
    cp = json.loads((context / "protocol.json").read_text())
    for path, digest in cp["source_sha256"].items():
        assert sha(ROOT / path) == digest, path
    ca = json.loads((context / "summary.json").read_text())
    assert ca["target_metrics_degraded"] == []
    assert ca["r"]["logical_test_input_tokens"] < ca["p"]["logical_test_input_tokens"]
    result["context_ablation"] = ca
    if include_runtime:
        rt = ROOT / "docs/experiments/results/lab4/r2-runtime-v1"
        assert json.loads((rt / "completed.json").read_text())["complete"]
        p = json.loads((rt / "protocol.json").read_text())
        for path, digest in p["source_sha256"].items():
            target = (
                ROOT / "experiments/lab4/revision2/snapshots/runtime-r2-v1.py.txt"
                if path == "experiments/lab4/revision2/runtime.py"
                else ROOT / path
            )
            assert sha(target) == digest, path
        runtime = json.loads((rt / "summary.json").read_text())
        assert runtime["versions"] == list(versions())
        assert (
            runtime["runtime100_new_generations"] == 100
            and runtime["runtime100_extraction_hits"] == 0
            and runtime["runtime100_cold_prefix"]
        )
        assert runtime["runtime100_seconds"] <= 180
        spans = [s for s in rows(rt / "traces.jsonl") if s.get("event") == "span_end"]
        gen = [s for s in spans if s["name"] == "llm.generate"]
        hits = [s for s in spans if s["name"] == "cache.hit"]
        assert len(gen) == 108 and len(hits) == 8
        assert (
            runtime["unauthorized_status"] == 401
            and runtime["all_results_equal_frozen_selected"]
        )
        http = rows(rt / "http.jsonl")
        performance = [row for row in http if row["case"] == "runtime100"]
        assert len(performance) == 10 and all(
            row["review_count"] == 10 and row["http_status"] == 200
            for row in performance
        )
        assert [row["latency_seconds"] for row in performance] == runtime[
            "runtime100_batch_seconds"
        ]
        assert (
            sum(row["latency_seconds"] for row in performance)
            <= runtime["runtime100_seconds"]
            <= sum(row["latency_seconds"] for row in performance) + 5
        )
        tests = [record for record in data if record["split"] == "test"]
        expected = {row["id"]: row["prediction"] for row in saved}
        ids = []
        for b, row in enumerate(performance):
            for i, actual in enumerate(row["result"]["results"]):
                index = b * 10 + i
                ids.append(actual["review_id"])
                target = {
                    **expected[tests[index % len(tests)]["id"]],
                    "review_id": f"r2-throughput-{index:03d}",
                }
                assert actual == target
        assert len(set(ids)) == 100
        assert {
            span["attributes"]["review_id"]
            for span in gen
            if span["attributes"]["batch_id"].startswith("r2-load-")
        } == set(ids)
        assert not any(
            span["attributes"]["batch_id"].startswith("r2-load-") for span in hits
        )
        assert (
            sum(
                span["attributes"].get("cache.event") == "built"
                for span in spans
                if span["name"] == "prefix.prepare"
            )
            == 2
        )
        result["runtime"] = runtime
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--without-runtime", action="store_true")
    args = p.parse_args()
    result = verify(not args.without_runtime)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
