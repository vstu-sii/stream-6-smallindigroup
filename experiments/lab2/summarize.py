"""Re-evaluate saved raw trials without model downloads or API calls."""

import json
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "docs/experiments/results/lab2"


def summarize():
    comparisons = {}
    for name in ("qwen4b", "qwen06b"):
        folder = BASE / name
        summary = json.loads((folder / "summary.json").read_text())
        runs = [
            json.loads(line)
            for line in (folder / "responses.jsonl").read_text().splitlines()
        ]
        singles = [r for r in runs if r["mode"] == "single"]
        times = sorted(r["latency_seconds"] for r in singles)
        summary["latency_mean_s"] = statistics.mean(times)
        summary["latency_p95_s"] = times[
            max(0, __import__("math").ceil(0.95 * len(times)) - 1)
        ]
        summary["measured_test_wall_inference_s"] = sum(times)
        summary["projected_100_single_s"] = 100 * statistics.mean(times)
        summary["peak_mlx_memory_gb"] = max(r["peak_mlx_memory_gb"] for r in singles)
        summary["tokens"] = {
            k: sum(r[k] for r in singles)
            for k in ("prompt_tokens", "generation_tokens")
        }
        summary["n_generations"] = len(runs)
        summary["batch_spike"] = []
        for mode in ("tune_single", "batch"):
            group = [r for r in runs if r["mode"] == mode]
            if group:
                results = [item for r in group for item in r["results"]]
                summary["batch_spike"].append(
                    {
                        "mode": mode,
                        "n_reviews": len(results),
                        "latency_s": sum(r["latency_seconds"] for r in group),
                        "accepted": sum(
                            not r["validation_errors"]
                            and r["public"]["status"] == "analyzed"
                            for r in results
                        ),
                        "finish_reasons": [r["finish_reason"] for r in group],
                    }
                )
        comparisons[name] = summary
    (BASE / "comparison.json").write_text(
        json.dumps(comparisons, ensure_ascii=False, indent=2) + "\n"
    )
    return comparisons


if __name__ == "__main__":
    for name, s in summarize().items():
        print(name, json.dumps(s, ensure_ascii=False))
