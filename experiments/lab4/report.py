# ruff: noqa: E402
"""Recompute published Lab4 numbers from immutable raw files, without an LLM."""

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, metrics, sha

BASE = ROOT / "docs/experiments/results/lab4"


def diagnostic(records, selected):
    by_id = {r["id"]: r for r in selected}

    def found(r):
        p = by_id[r["id"]]
        return p["accepted"] and any(
            x["severity"] == "critical" for x in p["prediction"]["problems"]
        )

    positive = [r for r in records if r["expected"]["critical"]]
    negative = [r for r in records if not r["expected"]["critical"]]
    return {
        "n": len(records),
        "critical_total": len(positive),
        "critical_missed": sum(not found(r) for r in positive),
        "false_critical": sum(found(r) for r in negative),
        "accepted": sum(r["accepted"] for r in selected),
        "negative_controls_accepted": sum(by_id[r["id"]]["accepted"] for r in negative),
    }


def load_report():
    golden = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    diag = rows(ROOT / "experiments/lab4/safety-diagnostic.jsonl")
    control_protocol = json.loads((BASE / "final-ad-v1/protocol.json").read_text())
    protocol = json.loads((BASE / "assembly-i-v1/protocol.json").read_text())
    for path, digest in control_protocol["source_sha256"].items():
        assert sha(ROOT / path) == digest, "Frozen A/D source changed: " + path
    for path, digest in protocol["source_sha256"].items():
        assert sha(ROOT / path) == digest, "Frozen source changed: " + path
    for session, snapshot in [
        ("tune-v1", "run_ab-tune-v1.py.txt"),
        ("tune-d-v1", "run_candidate-tune-d-v1.py.txt"),
    ]:
        p = json.loads((BASE / session / "protocol.json").read_text())
        expected = (
            p.get("runner_sha256")
            or p["source_sha256"]["experiments/lab4/run_candidate.py"]
        )
        assert sha(ROOT / "experiments/lab4/snapshots" / snapshot) == expected
    for session in [
        "tune-e-v1",
        "tune-f-v1",
        "final-f-v1",
        "tune-h-v1",
        "context-tune-v1",
    ]:
        saved_protocol = json.loads((BASE / session / "protocol.json").read_text())
        for path, digest in saved_protocol["source_sha256"].items():
            assert sha(ROOT / path) == digest, session + ": " + path
    triage = rows(BASE / "triage-tune-v1/responses.jsonl")
    assert len(triage) == 12 and all(row["error"] is None for row in triage)
    report = {
        "protocol": protocol,
        "sessions": {},
        "critical_examples": [],
        "control_protocol": control_protocol,
    }
    for session, arms, groups in [
        ("tune-v1", ["a", "b", "c"], ["tune"]),
        ("tune-d-v1", ["d"], ["tune"]),
        ("final-ad-v1", ["a", "d"], ["test", "diagnostic"]),
        ("tune-e-v1", ["e"], ["tune"]),
        ("tune-f-v1", ["f"], ["tune"]),
        ("final-f-v1", ["f"], ["test", "diagnostic"]),
        ("tune-h-v1", ["h"], ["tune"]),
        ("assembly-i-v1", ["i"], ["tune", "test", "diagnostic"]),
        ("context-tune-v1", ["g"], ["tune"]),
    ]:
        assert json.loads((BASE / session / "completed.json").read_text())["complete"]
        raw = rows(BASE / session / "responses.jsonl")
        stored = json.loads((BASE / session / "summary.json").read_text())
        assert len({(r["arm"], r["id"]) for r in raw}) == len(raw)
        reports = {}
        for arm in arms:
            reports[arm] = {}
            for group in groups:
                records = (
                    diag
                    if group == "diagnostic"
                    else [r for r in golden if r["split"] == group]
                )
                selected = [r for r in raw if r["arm"] == arm and r["group"] == group]
                assert {r["id"] for r in selected} == {r["id"] for r in records}
                computed = (
                    diagnostic(records, selected)
                    if group == "diagnostic"
                    else metrics(records, selected)
                )
                for key, value in computed.items():
                    assert stored[arm][group][key] == value, (session, arm, key)
                usage = {
                    k: sum(r[k] for r in selected)
                    for k in (
                        "prompt_tokens",
                        "output_tokens",
                        "generation_seconds",
                        "validation_seconds",
                    )
                }
                assert stored[arm][group]["usage"] == usage
                computed["usage"] = usage
                computed["mean_seconds"] = statistics.mean(
                    (
                        r["source_usage"]["generation_seconds"]
                        if arm == "i"
                        else r["generation_seconds"]
                    )
                    + r["validation_seconds"]
                    for r in selected
                )
                computed["max_seconds"] = max(
                    (
                        r["source_usage"]["generation_seconds"]
                        if arm == "i"
                        else r["generation_seconds"]
                    )
                    + r["validation_seconds"]
                    for r in selected
                )
                if arm == "i":
                    reused = {
                        k: sum(row["source_usage"][k] for row in selected)
                        for k in (
                            "prompt_tokens",
                            "output_tokens",
                            "generation_seconds",
                        )
                    }
                    assert stored[arm][group]["reused_usage"] == reused
                    computed["reused_usage"] = reused
                reports[arm][group] = computed
        report["sessions"][session] = reports
    final = rows(BASE / "final-ad-v1/responses.jsonl")
    traces = [
        r
        for r in rows(BASE / "final-ad-v1/traces.jsonl")
        if r.get("event") == "span_end"
    ]
    assert len(traces) == sum(len(r["calls"]) for r in final) == 195
    for arm in ["a", "d"]:
        calls = [c for r in final if r["arm"] == arm for c in r["calls"]]
        spans = [s for s in traces if s["attributes"]["arm"] == arm]
        for rawkey, tracekey in [
            ("prompt_tokens", "gen_ai.usage.input_tokens"),
            ("output_tokens", "gen_ai.usage.output_tokens"),
        ]:
            assert sum(c[rawkey] for c in calls) == sum(
                s["attributes"][tracekey] for s in spans
            )
    extra = rows(BASE / "assembly-i-v1/responses.jsonl")
    # Assembly I reuses real F calls; no extra inference or duplicate token charging.
    assert len(extra) == 77 and all(row["calls"] == [] for row in extra)
    from ml.models.pipeline_v4i import convert as convert_i

    for row in extra:
        source = next(
            r
            for r in rows(BASE / row["source_session"] / "responses.jsonl")
            if r["id"] == row["id"]
        )
        record = next(r for r in golden + diag if r["id"] == row["id"])
        try:
            parsed = {c["stage"]: json.loads(c["raw_text"]) for c in source["calls"]}
            assert all(c["finish_reason"] == "stop" for c in source["calls"])
            result = convert_i(parsed["safety"], parsed["ordinary"], record["input"])
            errors = [] if result["status"] == "analyzed" else ["NEEDS_REVIEW"]
        except Exception as exc:
            result = None
            errors = [type(exc).__name__ + ": " + str(exc)[:180]]
        assert row["prediction"] == result and row["accepted"] == (not errors)
        assert row["validation_errors"] == errors
    failed_f = rows(BASE / "final-f-v1/responses.jsonl")
    failed_f_spans = [
        r
        for r in rows(BASE / "final-f-v1/traces.jsonl")
        if r.get("event") == "span_end"
    ]
    assert len(failed_f_spans) == sum(len(r["calls"]) for r in failed_f) == 130
    for rawkey, tracekey in [
        ("prompt_tokens", "gen_ai.usage.input_tokens"),
        ("output_tokens", "gen_ai.usage.output_tokens"),
    ]:
        assert sum(r[rawkey] for r in failed_f) == sum(
            s["attributes"][tracekey] for s in failed_f_spans
        )
    critical_ids = {
        r["id"]
        for r in golden
        if r["split"] == "test"
        and any(p["severity"] == "critical" for p in r["expected"]["problems"])
    }
    for r in final + rows(BASE / "final-f-v1/responses.jsonl") + extra:
        if r["id"] in critical_ids:
            report["critical_examples"].append(
                {
                    "id": r["id"],
                    "arm": r["arm"],
                    "accepted": r["accepted"],
                    "problems": r["prediction"]["problems"] if r["accepted"] else [],
                    "errors": r["validation_errors"],
                }
            )
    runtime_protocol = json.loads((BASE / "runtime-v1/protocol.json").read_text())
    for path, digest in runtime_protocol["source_sha256"].items():
        snapshot = (
            ROOT / "experiments/lab4/snapshots/ai-runtime-v1.py.txt"
            if path == "backend/routers/ai.py"
            else ROOT / path
        )
        assert sha(snapshot) == digest, "Runtime source snapshot changed: " + path
    smoke = json.loads((BASE / "runtime-v1/summary.json").read_text())
    spans = [
        s
        for s in rows(BASE / "runtime-v1/traces.jsonl")
        if s.get("event") == "span_end"
    ]
    assert (
        smoke["sdk_generation_spans"]
        == sum(s["name"] == "llm.generate" for s in spans)
        == 16
    )
    assert (
        smoke["sdk_cache_hit_spans"]
        == sum(s["name"] == "cache.hit" for s in spans)
        == 8
    )
    assert all(o["http_status"] == 200 for o in smoke["observations"])
    assert all(
        o["result"]["results"] == smoke["observations"][0]["result"]["results"]
        for o in smoke["observations"]
    )
    assert smoke["prompt_version"] == protocol["candidate_version"]
    total = len(triage) + smoke["sdk_generation_spans"]
    for session in report["sessions"]:
        total += sum(
            len(row.get("calls", [None]))
            for row in rows(BASE / session / "responses.jsonl")
        )
    assert total == 509
    critical_predictions = {
        row["prediction"]["review_id"]: row["prediction"]
        for row in extra
        if row["group"] == "test" and row["accepted"]
    }
    for result in smoke["observations"][0]["result"]["results"]:
        assert result == critical_predictions[result["review_id"]]
    report["real_generation_calls"] = total
    report["runtime"] = smoke
    return report


if __name__ == "__main__":
    result = load_report()
    print(json.dumps(result, ensure_ascii=False, indent=2))
