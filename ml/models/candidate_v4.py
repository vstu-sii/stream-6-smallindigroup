"""Opt-in Lab4 runtime. Local-only two-pass inference and validated retry cache."""

import json
import os
import sys
import threading
import time
from pathlib import Path

from ml.models.baseline import MODEL_VERSION, watch_parent
from ml.models.extraction_cache import ExtractionCache
from ml.models.pipeline_v4i import PROMPT_VERSION, convert, requests
from ml.tracing.local import mark_started, tracer


def main():
    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    job = json.load(sys.stdin)
    tracing, provider = tracer(job["trace_file"])
    cache = ExtractionCache(Path(job["trace_file"]).parent / "extraction-v4.sqlite3")
    engine = None
    results = []
    try:
        for review in job["reviews"]:
            key = cache.key(
                job["cache_namespace"],
                job["batch_id"],
                review,
                MODEL_VERSION + PROMPT_VERSION,
            )
            saved = cache.get(key)
            attrs = {
                "batch_id": job["batch_id"],
                "attempt_id": job["attempt_id"],
                "review_id": review["review_id"],
                "prompt_version": PROMPT_VERSION,
                "gen_ai.request.model": MODEL_VERSION,
                "cost_rub": 0.0,
            }
            if saved is not None:
                with tracing.start_as_current_span(
                    "cache.hit", attributes=attrs
                ) as span:
                    parsed = json.loads(saved)
                    # Even cached outputs must still pass the current schema and evidence tool.
                    results.append(
                        convert(parsed["safety"], parsed["ordinary"], review)
                    )
                    span.set_attribute("gen_ai.usage.input_tokens", 0)
                    span.set_attribute("gen_ai.usage.output_tokens", 0)
                continue
            if engine is None:
                import mlx.core as mx
                from mlx_lm import load, stream_generate
                from mlx_lm.sample_utils import make_sampler

                engine = load(job["model_dir"], trust_remote_code=False)
            model, tok = engine
            parsed = {}
            for stage, prompt, payload, limit in requests(review):
                messages = [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ]
                encoded = tok.apply_chat_template(
                    messages,
                    tokenize=True,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
                if len(encoded) > job["max_input_tokens"]:
                    raise ValueError("INPUT_TOKEN_LIMIT")
                with tracing.start_as_current_span(
                    "llm.generate",
                    attributes={
                        **attrs,
                        "stage": stage,
                        "gen_ai.usage.input_tokens": len(encoded),
                    },
                ) as span:
                    mark_started(job["trace_file"], span, attrs)
                    if job["capture_content"]:
                        span.set_attribute(
                            "gen_ai.input.messages",
                            json.dumps(messages, ensure_ascii=False),
                        )
                    mx.random.seed(0)
                    tok.detokenizer.reset()
                    start = time.perf_counter()
                    parts = []
                    for item in stream_generate(
                        model,
                        tok,
                        encoded,
                        max_tokens=limit,
                        sampler=make_sampler(temp=0),
                    ):
                        parts.append(item.text)
                    raw = "".join(parts)
                    span.set_attribute("latency_seconds", time.perf_counter() - start)
                    span.set_attribute(
                        "gen_ai.usage.output_tokens", item.generation_tokens
                    )
                    span.set_attribute("finish_reason", item.finish_reason)
                    span.set_attribute("peak_mlx_memory_gb", mx.get_peak_memory() / 1e9)
                    if job["capture_content"]:
                        span.set_attribute("gen_ai.output.text", raw)
                    if item.finish_reason != "stop":
                        raise ValueError("OUTPUT_TRUNCATED")
                    parsed[stage] = json.loads(raw)
            result = convert(parsed["safety"], parsed["ordinary"], review)
            results.append(result)
            if result["status"] == "analyzed":
                cache.put(key, json.dumps(parsed, ensure_ascii=False))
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
