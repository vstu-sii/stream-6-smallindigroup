"""Offline Lab2 feasibility spike; not an HTTP endpoint. No output repair."""

import argparse
import hashlib
import json
import os
import sys
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.evals.metrics import review_metrics


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", type=Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--name", required=True, choices=["qwen4b", "qwen06b"])
    ap.add_argument("--batch-spike", action="store_true")
    args = ap.parse_args()
    out = ROOT / "docs/experiments/results/lab2" / args.name
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler
    import yaml
    from jsonschema import Draft202012Validator

    spec = yaml.safe_load((ROOT / "api/openapi.yaml").read_text())
    schema = {
        "$ref": "#/components/schemas/ReviewResult",
        "components": spec["components"],
    }
    validator = Draft202012Validator(schema)
    data = ROOT / "docs/quality/golden-dataset/golden-v2.0.jsonl"
    records = [json.loads(x) for x in data.read_text().splitlines() if x.strip()]
    prompt = (ROOT / "experiments/lab2/prompt.txt").read_text()
    start = time.perf_counter()
    model, tok = load(str(args.model_dir), trust_remote_code=False)
    protocol = {
        "model": args.name,
        "revision": args.revision,
        "weights_sha256": digest(args.model_dir / "model.safetensors"),
        "dataset_sha256": digest(data),
        "runner_sha256": digest(__file__),
        "prompt_sha256": digest(ROOT / "experiments/lab2/prompt.txt"),
        "contract_sha256": digest(ROOT / "api/openapi.yaml"),
        "python": sys.version,
        "mlx": version("mlx"),
        "mlx_lm": version("mlx-lm"),
        "temperature": 0,
        "seed": 0,
        "thinking": False,
        "max_tokens_single": 800,
        "max_tokens_batch": 4096,
        "network_during_inference": False,
        "cloud_api_cost_rub": 0,
        "load_seconds": time.perf_counter() - start,
        "policy": "Object protocol selected after array protocol failed on tune and test; not independent holdout. Same prompt for both models. Raw errors retained. No JSON repair. Only input supplied to model.",
    }
    dump(out / "protocol.json", protocol)

    def generate(rows, mode):
        mx.random.seed(0)
        inputs = [
            {
                k: r["input"][k]
                for k in ("platform", "review_id", "product_id", "rating", "text")
            }
            for r in rows
        ]
        assert len(inputs) == 1
        inputs = inputs[0]
        encoded = tok.apply_chat_template(
            [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(inputs, ensure_ascii=False)},
            ],
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        t = time.perf_counter()
        chunks = []
        last = None
        for response in stream_generate(
            model,
            tok,
            encoded,
            max_tokens=4096 if mode == "batch" else 800,
            sampler=make_sampler(temp=0),
        ):
            chunks.append(response.text)
            last = response
        raw = "".join(chunks)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        valid_array = isinstance(parsed, dict) and len(rows) == 1
        parsed = [parsed] if valid_array else parsed
        result = []
        for i, r in enumerate(rows):
            pred = parsed[i] if valid_array and isinstance(parsed[i], dict) else None
            public = None
            errors = []
            if pred is not None:
                public = {
                    **pred,
                    **{
                        k: r["input"][k]
                        for k in ("platform", "review_id", "product_id")
                    },
                }
                try:
                    for p in public["problems"]:
                        quote = p["evidence"]
                        pos = (
                            r["input"]["text"].find(quote)
                            if isinstance(quote, str) and quote
                            else -1
                        )
                        if pos < 0:
                            errors.append("INVALID_EVIDENCE")
                        p["evidence"] = [
                            {
                                "text": quote,
                                "start": pos,
                                "end": pos + len(quote)
                                if isinstance(quote, str)
                                else -1,
                            }
                        ]
                    errors += [e.message for e in validator.iter_errors(public)]
                    codes = [p["code"] for p in public["problems"]]
                    if len(codes) != len(set(codes)):
                        errors.append("DUPLICATE_CODE")
                except (KeyError, TypeError, AttributeError):
                    errors.append("INVALID_MODEL_OUTPUT")
            else:
                errors.append("INVALID_MODEL_OUTPUT")
            result.append(
                {"id": r["id"], "public": public, "validation_errors": errors}
            )
        run = {
            "ids": [r["id"] for r in rows],
            "mode": mode,
            "raw_text": raw,
            "results": result,
            "latency_seconds": time.perf_counter() - t,
            "prompt_tokens": last.prompt_tokens,
            "generation_tokens": last.generation_tokens,
            "finish_reason": last.finish_reason,
            "peak_mlx_memory_gb": mx.get_peak_memory() / 1e9,
        }
        with (out / "responses.jsonl").open("a") as f:
            f.write(json.dumps(run, ensure_ascii=False) + "\n")
        print(args.name, mode, run["ids"], round(run["latency_seconds"], 2), flush=True)
        return result

    test = [r for r in records if r["split"] == "test"]
    results = [generate([r], "single")[0] for r in test]
    predictions = {r["id"]: r["public"] or {} for r in results}
    metrics, errors = review_metrics(test, predictions)
    accepted = sum(
        not r["validation_errors"] and r["public"]["status"] == "analyzed"
        for r in results
    )
    dump(
        out / "summary.json",
        {
            "n_test": len(test),
            "metrics_raw_quality_evaluator": metrics,
            "strict_contract_and_literal_evidence_accepted": accepted,
            "errors": errors,
            "note": "Quality evaluator tolerates normalized evidence; strict acceptance separately uses exact original spans. Invalid outputs remain failures.",
        },
    )
    if args.batch_spike:
        tune = [r for r in records if r["split"] == "tune"][:10]
        for r in tune:
            generate([r], "tune_single")
        generate(tune, "batch")
    dump(out / "completed.json", {"complete": True})


if __name__ == "__main__":
    main()
