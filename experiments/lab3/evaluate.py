"""Real HTTP eval, no label access by service. API token read from environment."""

import argparse
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.evals import dataset  # noqa: E402
from tests.evals.metrics import batch_metrics, review_metrics  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--slice", choices=["fast", "full"], default="fast")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "docs/experiments/results/lab3/http-fast"
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    token = os.environ["AI_API_TOKEN"]
    records, batches = dataset.select(args.slice)
    by_id = {r["id"]: r for r in dataset.reviews()}
    needed = sorted(
        {r["id"] for r in records} | {rid for b in batches for rid in b["reviews"]}
    )
    predictions = {}
    runs = []
    session = uuid.uuid4().hex[:12]
    with httpx.Client(timeout=100, trust_env=False) as client:
        for rid in needed:
            request = {
                "batch_id": f"lab3-{session}-{rid}",
                "reviews": [by_id[rid]["input"]],
            }
            key = request["batch_id"] + ":attempt-1"
            headers = {"Authorization": "Bearer " + token, "Idempotency-Key": key}
            start = time.perf_counter()
            response = client.post(
                args.url.rstrip("/") + "/internal/ai/reviews/analyze",
                json=request,
                headers=headers,
            )
            row = {
                "id": rid,
                "request": request,
                "attempt_key_sha256": hashlib.sha256(key.encode()).hexdigest(),
                "status": response.status_code,
                "response": response.json(),
                "latency_seconds": time.perf_counter() - start,
            }
            # Measure transport retry: same response, no second generation.
            repeat = client.post(
                args.url.rstrip("/") + "/internal/ai/reviews/analyze",
                json=request,
                headers=headers,
            )
            assert (
                repeat.status_code == response.status_code
                and repeat.json() == response.json()
            )
            row["cached_repeat_identical"] = True
            results = row["response"].get("results", [])
            predictions[rid] = (
                results[0]
                if response.status_code == 200 and results[0]["status"] == "analyzed"
                else {}
            )
            runs.append(row)
            with (args.out / "responses.jsonl").open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(
                rid, response.status_code, round(row["latency_seconds"], 2), flush=True
            )
    metrics, errors = review_metrics(records, predictions)
    bm, be = batch_metrics(batches, by_id, predictions)
    summary = {
        "slice": args.slice,
        "n_eval_reviews": len(records),
        "n_http_first_attempts": len(runs),
        "n_cached_repeats": len(runs),
        "n_success": sum(r["status"] == 200 for r in runs),
        "dataset_sha256": dataset.sha256(dataset.REVIEWS_FILE),
        "metrics": {**metrics, **bm},
        "errors": {"reviews": errors, "batches": be},
        "cloud_api_cost_rub": 0,
        "note": "No semantic retries or JSON repair. Failed records retained in recall denominator. Cached transport repetitions do not generate.",
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (args.out / "completed.json").write_text(json.dumps({"complete": True}) + "\n")


if __name__ == "__main__":
    main()
