"""Isolated offline MLX process. One job, pinned weights, no cloud calls."""

import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

from ml.tracing.local import mark_started, tracer

ROOT = Path(__file__).resolve().parents[2]
REVISION = "4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25"
MODEL_VERSION = f"qwen3-4b-4bit@{REVISION}"
PROMPT = ROOT / "experiments/lab2/prompt.txt"
PROMPT_VERSION = (
    "lab2-object-v2@" + hashlib.sha256(PROMPT.read_bytes()).hexdigest()[:16]
)


def watch_parent(parent):
    while True:
        time.sleep(0.25)
        if os.getppid() != parent:
            os._exit(1)


def main():
    parent = os.getppid()
    threading.Thread(target=watch_parent, args=(parent,), daemon=True).start()
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    job = json.load(sys.stdin)
    tracing, provider = tracer(job["trace_file"])
    import mlx.core as mx
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler

    model, tokenizer = load(job["model_dir"], trust_remote_code=False)
    results = []
    try:
        for review in job["reviews"]:
            data = {
                k: review[k]
                for k in ("platform", "review_id", "product_id", "rating", "text")
            }
            messages = [
                {"role": "system", "content": PROMPT.read_text()},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ]
            encoded = tokenizer.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                enable_thinking=False,
            )
            if len(encoded) > job["max_input_tokens"]:
                raise ValueError("INPUT_TOKEN_LIMIT")
            attrs = {
                "gen_ai.request.model": MODEL_VERSION,
                "prompt_version": PROMPT_VERSION,
                "batch_id": job["batch_id"],
                "attempt_id": job["attempt_id"],
                "review_id": review["review_id"],
                "platform": review["platform"],
                "gen_ai.usage.input_tokens": len(encoded),
                "cost_rub": 0.0,
            }
            if job["capture_content"]:
                attrs["gen_ai.input.messages"] = json.dumps(
                    messages, ensure_ascii=False
                )
            with tracing.start_as_current_span(
                "llm.generate", attributes=attrs
            ) as span:
                mark_started(job["trace_file"], span, attrs)
                mx.random.seed(0)
                tokenizer.detokenizer.reset()
                start = time.perf_counter()
                parts = []
                last = None
                for item in stream_generate(
                    model,
                    tokenizer,
                    encoded,
                    max_tokens=800,
                    sampler=make_sampler(temp=0),
                ):
                    parts.append(item.text)
                    last = item
                raw = "".join(parts)
                span.set_attribute("latency_seconds", time.perf_counter() - start)
                span.set_attribute("gen_ai.usage.output_tokens", last.generation_tokens)
                span.set_attribute("finish_reason", last.finish_reason)
                span.set_attribute("peak_mlx_memory_gb", mx.get_peak_memory() / 1e9)
                if job["capture_content"]:
                    span.set_attribute("gen_ai.output.text", raw)
                if last.finish_reason != "stop":
                    raise ValueError("OUTPUT_TRUNCATED")
                try:
                    pred = json.loads(raw)
                except json.JSONDecodeError as error:
                    raise ValueError("INVALID_JSON") from error
                if not isinstance(pred, dict):
                    raise ValueError("EXPECTED_OBJECT")
                for problem in pred.get("problems", []):
                    quote = problem["evidence"]
                    pos = (
                        review["text"].find(quote)
                        if isinstance(quote, str) and quote
                        else -1
                    )
                    if pos < 0:
                        raise ValueError("INVALID_EVIDENCE")
                    problem["evidence"] = [
                        {"text": quote, "start": pos, "end": pos + len(quote)}
                    ]
                # Identifiers are copied from validated input, never invented by the LLM.
                pred.update(
                    {k: review[k] for k in ("platform", "review_id", "product_id")}
                )
                results.append(pred)
        print(
            json.dumps(
                {
                    "batch_id": job["batch_id"],
                    "model_version": MODEL_VERSION,
                    "prompt_version": PROMPT_VERSION,
                    "results": results,
                },
                ensure_ascii=False,
            )
        )
    finally:
        provider.shutdown()


if __name__ == "__main__":
    main()
