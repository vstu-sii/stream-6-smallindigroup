# ruff: noqa: E402
"""Real loopback HTTP + MLX + persistent-cache experiment, never touches live Render."""

import argparse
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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.lab4.run_ab import rows, wait_for_live, sha
from ml.models.pipeline_v4i import PROMPT_VERSION


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--session", default="runtime-v1")
    args = p.parse_args()
    if not args.session.replace("-", "").isalnum():
        p.error("Invalid session")
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    runtime = ROOT / ".runtime/lab4" / args.session
    runtime.mkdir(parents=True, exist_ok=False)
    paths = [
        Path(__file__),
        ROOT / "ml/models/candidate_v4.py",
        ROOT / "ml/models/extraction_cache.py",
        ROOT / "backend/routers/ai.py",
        ROOT / "api/openapi.yaml",
    ]
    (out / "protocol.json").write_text(
        json.dumps(
            {
                "source_sha256": {str(p.relative_to(ROOT)): sha(p) for p in paths},
                "model_revision": "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25",
                "prompt_version": PROMPT_VERSION,
                "model_python": "existing local MLX venv",
                "cloud_api_cost_rub": 0,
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
        "AI_MODEL_MODULE": "ml.models.candidate_v4",
        "AI_MODEL_DIR": args.model_dir,
        "AI_MODEL_PYTHON": sys.executable,
        "AI_ATTEMPT_TIMEOUT_SECONDS": "90",
        "TRACE_CAPTURE_CONTENT": "0",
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
                raise RuntimeError("Smoke server exited; inspect local .runtime log")
            try:
                health = httpx.get(url + "/health", timeout=10, trust_env=False)
                if health.status_code == 200:
                    return proc
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        proc.terminate()
        proc.wait(timeout=10)
        raise RuntimeError("Server startup timeout")

    records = [
        r
        for r in rows(ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl")
        if r["split"] == "test"
        and any(p["severity"] == "critical" for p in r["expected"]["problems"])
    ]
    assert len(records) == 4
    body = {
        "batch_id": "lab4-cache-synthetic",
        "reviews": [r["input"] for r in records],
    }
    # Match the public request schema, including the canonical review date.
    observations = []
    responses = []
    try:
        process = start()
        for label, key in [
            ("cold", "attempt-1"),
            ("same_key", "attempt-1"),
            ("new_attempt_cached", "attempt-2"),
            ("restart_cached", "attempt-3"),
            ("different_batch_no_cache", "attempt-4"),
        ]:
            if label == "restart_cached":
                process.terminate()
                process.wait(timeout=10)
                process = start()
            payload = (
                {**body, "batch_id": "lab4-other-batch"}
                if label == "different_batch_no_cache"
                else body
            )
            wait_for_live()
            t = time.perf_counter()
            response = httpx.post(
                url + "/internal/ai/reviews/analyze",
                headers={"Authorization": "Bearer " + token, "Idempotency-Key": key},
                json=payload,
                timeout=170,
                trust_env=False,
            )
            elapsed = time.perf_counter() - t
            result = response.json()
            observations.append(
                {
                    "case": label,
                    "http_status": response.status_code,
                    "latency_seconds": elapsed,
                    "result": result,
                }
            )
            responses.append(result)
            if response.status_code != 200:
                raise RuntimeError("HTTP smoke failed: " + json.dumps(result))
            assert all(
                any(
                    p["code"] == "safety_hazard" and p["severity"] == "critical"
                    for p in result["problems"]
                )
                for result in result["results"]
            )
            if len(responses) > 1:
                assert result["results"] == responses[0]["results"]
            print(label, response.status_code, round(elapsed, 3), flush=True)
        denied = httpx.post(
            url + "/internal/ai/reviews/analyze",
            json=body,
            headers={"Idempotency-Key": "no-token"},
            timeout=10,
            trust_env=False,
        )
        assert denied.status_code == 401
        trace = rows(runtime / "traces.jsonl")
        spans = [r for r in trace if r.get("event") == "span_end"]
        generates = [r for r in spans if r["name"] == "llm.generate"]
        hits = [r for r in spans if r["name"] == "cache.hit"]
        assert len(generates) == 16 and len(hits) == 8
        report = {
            "prompt_version": PROMPT_VERSION,
            "observations": observations,
            "unauthorized_status": denied.status_code,
            "sdk_generation_spans": len(generates),
            "sdk_cache_hit_spans": len(hits),
            "input_tokens": sum(
                s["attributes"]["gen_ai.usage.input_tokens"] for s in generates
            ),
            "output_tokens": sum(
                s["attributes"]["gen_ai.usage.output_tokens"] for s in generates
            ),
            "cloud_api_cost_rub": 0,
            "render_changed": False,
            "all_results_identical": True,
        }
        (out / "summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        shutil.copyfile(runtime / "traces.jsonl", out / "traces.jsonl")
        (out / "completed.json").write_text('{"complete":true}\n')
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    main()
