# ruff: noqa: E402
"""Real native HTTP verification + cold-prefix AI-stage runtime100, no extraction-cache reuse."""

import argparse
import copy
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, sha, wait_for_live
from ml.models.r2 import versions, configuration


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--session", default="r2-runtime-v1")
    args = p.parse_args()
    if not args.session.replace("-", "").isalnum():
        p.error("Invalid session name")
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    runtime = ROOT / ".runtime/lab4-r2" / args.session
    runtime.mkdir(parents=True, exist_ok=False)
    paths = [
        Path(__file__),
        ROOT / "backend/routers/ai.py",
        ROOT / "ml/models/candidate_v4r2.py",
        ROOT / "ml/models/r2.py",
        ROOT / "ml/models/prefix_state.py",
        ROOT / "ml/models/advisory_core.py",
        ROOT / "ml/models/review_guards.py",
        ROOT / "ml/models/extraction_cache.py",
        ROOT / "ml/prompts_v2/r2-contexts.json",
        ROOT / "ml/prompts_v2/r2-selection.json",
    ]
    (out / "protocol.json").write_text(
        json.dumps(
            {
                "source_sha256": {str(f.relative_to(ROOT)): sha(f) for f in paths},
                "configuration": configuration(),
                "versions": versions(),
                "cloud_api_cost_rub": 0,
                "policy": "Fresh real localhost HTTP, pinned instruct weights. Runtime100 is AI stage only, serial 10x10 synthetic inputs, unique review IDs and batch IDs (zero extraction hits). Static-prefix disk cache deliberately removed before runtime100, so first-batch prefix build is timed. Server/health ready before timer. No CSV/Render/UI/report latency claim.",
            },
            indent=2,
        )
        + "\n"
    )
    token = secrets.token_urlsafe(32)
    env = {
        **os.environ,
        "AI_MODE": "local",
        "AI_WORKER_TOKEN": token,
        "AI_RUNTIME_DIR": str(runtime),
        "AI_MODEL_MODULE": "ml.models.candidate_v4r2",
        "AI_MODEL_DIR": args.model_dir,
        "AI_MODEL_PYTHON": sys.executable,
        "AI_ATTEMPT_TIMEOUT_SECONDS": "90",
        "TRACE_CAPTURE_CONTENT": "1",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log = (runtime / "server.log").open("w")
    process = None

    def start():
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.model_app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "1",
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Test server exited; inspect private .runtime log")
            try:
                h = httpx.get(url + "/health", timeout=10, trust_env=False)
                if h.status_code == 200:
                    assert h.json()["model_version"] == versions()[0]
                    return proc
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        proc.terminate()
        proc.wait(timeout=10)
        raise RuntimeError("Startup timeout")

    client = httpx.Client(timeout=170, trust_env=False)
    observations = []

    def post(body, key, case):
        wait_for_live()
        began = time.perf_counter()
        response = client.post(
            url + "/internal/ai/reviews/analyze",
            headers={"Authorization": "Bearer " + token, "Idempotency-Key": key},
            json=body,
        )
        elapsed = time.perf_counter() - began
        result = response.json()
        row = {
            "case": case,
            "batch_id": body["batch_id"],
            "review_count": len(body["reviews"]),
            "http_status": response.status_code,
            "latency_seconds": elapsed,
            "result": result,
        }
        observations.append(row)
        with (out / "http.jsonl").open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if response.status_code != 200:
            raise RuntimeError(
                "HTTP model failed: " + json.dumps(result, ensure_ascii=False)
            )
        assert len(result["results"]) == len(body["reviews"]) and all(
            r["status"] == "analyzed" for r in result["results"]
        )
        return result, elapsed

    data = rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
    tests = [r for r in data if r["split"] == "test"]
    expected = {
        r["id"]: r["prediction"]
        for r in rows(
            ROOT / "docs/experiments/results/lab4/r2-guardrails-s-v2/responses.jsonl"
        )
    }
    crit = [
        r
        for r in tests
        if any(p["severity"] == "critical" for p in r["expected"]["problems"])
    ]
    body = {"batch_id": "r2-four-critical", "reviews": [r["input"] for r in crit]}
    try:
        process = start()
        first = None
        for label, key in [
            ("cold4", "attempt-1"),
            ("same_key", "attempt-1"),
            ("new_attempt_cached", "attempt-2"),
            ("restart_cached", "attempt-3"),
            ("different_batch", "attempt-4"),
        ]:
            if label == "restart_cached":
                process.terminate()
                process.wait(timeout=10)
                process = start()
            payload = (
                {**body, "batch_id": "r2-other-batch"}
                if label == "different_batch"
                else body
            )
            result, elapsed = post(payload, key, label)
            if first is None:
                first = result
            assert (
                result["results"]
                == first["results"]
                == [expected[r["id"]] for r in crit]
            )
            print(label, 200, round(elapsed, 3), flush=True)
        denied = client.post(
            url + "/internal/ai/reviews/analyze",
            json=body,
            headers={"Idempotency-Key": "no-token"},
        )
        assert denied.status_code == 401
        # Derived private cache only; never delete model weights, user content or a live runtime.
        prefix_files = list((runtime / "prefix").glob("static-prefix-*.safetensors"))
        prefix_bytes = sum(p.stat().st_size for p in prefix_files)
        for path in prefix_files:
            path.unlink()
        before = [
            s for s in rows(runtime / "traces.jsonl") if s.get("event") == "span_end"
        ]
        count_before = sum(s["name"] == "llm.generate" for s in before)
        time100 = time.perf_counter()
        batches = []
        for b in range(10):
            originals = [tests[(b * 10 + i) % len(tests)] for i in range(10)]
            inputs = []
            for i, record in enumerate(originals):
                inp = copy.deepcopy(record["input"])
                inp["review_id"] = f"r2-throughput-{b * 10 + i:03d}"
                inputs.append(inp)
            result, elapsed = post(
                {"batch_id": f"r2-load-{b:02d}", "reviews": inputs},
                f"load-{b:02d}",
                "runtime100",
            )
            for inp, original, actual in zip(
                inputs, originals, result["results"], strict=True
            ):
                target = {**expected[original["id"]], "review_id": inp["review_id"]}
                assert actual == target, (
                    "Fresh runtime differs from frozen selected result"
                )
            batches.append(elapsed)
            print("runtime100", b + 1, "/10", round(elapsed, 3), flush=True)
        elapsed100 = time.perf_counter() - time100
        spans = [
            s for s in rows(runtime / "traces.jsonl") if s.get("event") == "span_end"
        ]
        generates = [s for s in spans if s["name"] == "llm.generate"]
        hits = [s for s in spans if s["name"] == "cache.hit"]
        prefix_spans = [s for s in spans if s["name"] == "prefix.prepare"]
        assert (
            len(generates) - count_before == 100
            and len(generates) == 108
            and len(hits) == 8
        )
        assert sum(s["attributes"]["cache.event"] == "built" for s in prefix_spans) == 2
        assert (
            sum(s["attributes"]["cache.event"] == "disk_hit" for s in prefix_spans)
            == 10
        )
        report = {
            "versions": versions(),
            "smoke_cases": [
                {k: v for k, v in row.items() if k != "result"}
                for row in observations
                if row["case"] != "runtime100"
            ],
            "runtime100_seconds": elapsed100,
            "runtime100_batch_seconds": batches,
            "runtime100_new_generations": 100,
            "runtime100_extraction_hits": 0,
            "runtime100_cold_prefix": True,
            "prefix_disk_bytes": prefix_bytes,
            "sdk_generation_spans": len(generates),
            "sdk_cache_hit_spans": len(hits),
            "prefix_builds": 2,
            "prefix_disk_hits": 10,
            "unauthorized_status": denied.status_code,
            "all_results_equal_frozen_selected": True,
            "cloud_api_cost_rub": 0,
            "scope": "AI API stage only, not full user CSV-to-report pipeline",
            "ai_stage_budget_passed": elapsed100 <= 180,
        }
        (out / "summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        shutil.copyfile(runtime / "traces.jsonl", out / "traces.jsonl")
        (out / "completed.json").write_text('{"complete":true}\n')
        print(
            "runtime100", round(elapsed100, 3), "budget", elapsed100 <= 180, flush=True
        )
        if elapsed100 > 180:
            raise SystemExit(1)
    finally:
        client.close()
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    main()
