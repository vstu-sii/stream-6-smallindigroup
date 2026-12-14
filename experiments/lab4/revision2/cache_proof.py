# ruff: noqa: E402
"""Real byte-for-byte greedy proof on four preselected TRAINING records, not an eval."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.lab4.revision2.prefix_cache import PrefixCache
from experiments.lab4.run_ab import wait_for_live, sha


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-dir", required=True)
    p.add_argument("--arm", choices=["j", "l", "m", "n", "p", "q", "r"], required=True)
    p.add_argument("--session", required=True)
    args = p.parse_args()
    if args.arm in {"p", "q", "r"}:
        from experiments.lab4.revision2.pipeline_instruct import (
            messages,
            rows,
            fingerprint,
        )
    elif args.arm in {"m", "n"}:
        from experiments.lab4.revision2.pipeline_m import messages, rows, fingerprint
    elif args.arm == "l":
        from experiments.lab4.revision2.pipeline_l import messages, rows, fingerprint
    else:
        from experiments.lab4.revision2.pipeline import messages, rows, fingerprint
    out = ROOT / "docs/experiments/results/lab4" / args.session
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler

    protocol = {
        "source_sha256": {
            **fingerprint(),
            str(Path(__file__).relative_to(ROOT)): sha(__file__),
            "experiments/lab4/revision2/prefix_cache.py": sha(
                ROOT / "experiments/lab4/revision2/prefix_cache.py"
            ),
        },
        "arm": args.arm,
        "weights_sha256": sha(Path(args.model_dir) / "model.safetensors"),
        "ids": ["gd-0001", "gd-0006", "gd-0009", "gd-0011"],
        "purpose": "Cache correctness on training records, not model validation. Uncached vs cached identical complete logical messages. No raw JSON repair.",
        "cloud_api_cost_rub": 0,
    }
    (out / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")
    model, tok = load(args.model_dir, trust_remote_code=False)
    cache = PrefixCache(model, tok)
    saved = []
    for r in [r for r in rows() if r["id"] in protocol["ids"]]:
        msg, _ = messages(r["input"], args.arm)
        pair = []
        for mode in ["uncached", "cached"]:
            wait_for_live()
            mx.random.seed(0)
            tok.detokenizer.reset()
            setup = time.perf_counter()
            if mode == "cached":
                encoded, kv, total, prefix, built = cache.prepare(msg)
            else:
                encoded = tok.apply_chat_template(
                    msg,
                    tokenize=True,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
                kv = None
                total = len(encoded)
                prefix = 0
                built = False
            setup = time.perf_counter() - setup
            start = time.perf_counter()
            parts = []
            for item in stream_generate(
                model,
                tok,
                encoded,
                prompt_cache=kv,
                max_tokens=800,
                sampler=make_sampler(temp=0),
            ):
                parts.append(item.text)
            row = {
                "id": r["id"],
                "mode": mode,
                "raw_text": "".join(parts),
                "logical_prompt_tokens": total,
                "cached_prefix_tokens": prefix,
                "prefill_tokens": len(encoded),
                "output_tokens": item.generation_tokens,
                "prefix_setup_seconds": setup,
                "generation_seconds": time.perf_counter() - start,
                "prefix_built": built,
                "finish_reason": item.finish_reason,
            }
            assert (
                all(layer.offset == len(cache.tokens) for layer in cache.cache)
                if cache.cache is not None
                else True
            )
            with (out / "responses.jsonl").open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            pair.append(row)
            saved.append(row)
        assert (
            pair[0]["raw_text"] == pair[1]["raw_text"]
            and pair[0]["finish_reason"] == pair[1]["finish_reason"] == "stop"
        ), "Cached output differs; reject optimization"
        print(
            r["id"],
            "identical",
            round(pair[0]["generation_seconds"], 2),
            round(pair[1]["generation_seconds"], 2),
            flush=True,
        )
    (out / "summary.json").write_text(
        json.dumps(
            {
                "identical_pairs": 4,
                "new_generation_calls": 8,
                "cloud_api_cost_rub": 0,
                "input_tokens_uncached": sum(
                    r["prefill_tokens"] for r in saved if r["mode"] == "uncached"
                ),
                "input_tokens_cached_including_prefix_build": sum(
                    r["prefill_tokens"]
                    + (r["cached_prefix_tokens"] if r["prefix_built"] else 0)
                    for r in saved
                    if r["mode"] == "cached"
                ),
            },
            indent=2,
        )
        + "\n"
    )
    (out / "completed.json").write_text('{"complete":true}\n')


if __name__ == "__main__":
    main()
