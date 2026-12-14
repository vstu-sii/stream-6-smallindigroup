"""Isolated offline instruct runtime with persistent static-prefix and extraction caches."""

import json
import os
import sys
import threading
import time
from pathlib import Path
from ml.models.baseline import watch_parent
from ml.models.extraction_cache import ExtractionCache
from ml.models.prefix_state import PrefixCache
from ml.models.r2 import messages, convert, versions
from ml.tracing.local import mark_started, tracer

MODEL_VERSION, PROMPT_VERSION = versions()


def main():
    threading.Thread(target=watch_parent, args=(os.getppid(),), daemon=True).start()
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    job = json.load(sys.stdin)
    tracing, provider = tracer(job["trace_file"])
    runtime = Path(job["trace_file"]).parent
    cache = ExtractionCache(runtime / "extraction-r2.sqlite3")
    engine = None
    prefix = None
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
                "gen_ai.request.model": MODEL_VERSION,
                "prompt_version": PROMPT_VERSION,
                "cost_rub": 0.0,
            }
            if saved is not None:
                with tracing.start_as_current_span(
                    "cache.hit",
                    attributes={
                        **attrs,
                        "gen_ai.usage.input_tokens": 0,
                        "gen_ai.usage.output_tokens": 0,
                    },
                ):
                    results.append(convert(json.loads(saved), review))
                continue
            if engine is None:
                from mlx_lm import load, stream_generate
                from mlx_lm.sample_utils import make_sampler
                import mlx.core as mx

                engine = load(job["model_dir"], trust_remote_code=False)
                prefix = PrefixCache(
                    *engine,
                    directory=runtime / "prefix",
                    signature=MODEL_VERSION + PROMPT_VERSION,
                )
            model, tok = engine
            msg = messages(review)
            mx.random.seed(0)
            tok.detokenizer.reset()
            start = time.perf_counter()
            suffix, kv, total, cached, built = prefix.prepare(msg)
            if total > job["max_input_tokens"]:
                raise ValueError("INPUT_TOKEN_LIMIT")
            with tracing.start_as_current_span(
                "prefix.prepare",
                attributes={
                    **attrs,
                    "cache.event": prefix.last_event,
                    "cache.prefix_tokens": cached,
                    "prefix_seconds": time.perf_counter() - start,
                },
            ):
                pass
            with tracing.start_as_current_span(
                "llm.generate",
                attributes={
                    **attrs,
                    "gen_ai.usage.input_tokens": total,
                    "prefill.input_tokens": len(suffix),
                    "cache.prefix_tokens": cached,
                },
            ) as span:
                mark_started(job["trace_file"], span, attrs)
                start = time.perf_counter()
                parts = []
                if job["capture_content"]:
                    span.set_attribute(
                        "gen_ai.input.messages", json.dumps(msg, ensure_ascii=False)
                    )
                for item in stream_generate(
                    model,
                    tok,
                    suffix,
                    prompt_cache=kv,
                    max_tokens=800,
                    sampler=make_sampler(temp=0),
                ):
                    parts.append(item.text)
                raw = "".join(parts)
                span.set_attribute("gen_ai.usage.output_tokens", item.generation_tokens)
                span.set_attribute("latency_seconds", time.perf_counter() - start)
                span.set_attribute("finish_reason", item.finish_reason)
                if job["capture_content"]:
                    span.set_attribute("gen_ai.output.text", raw)
                if item.finish_reason != "stop":
                    raise ValueError("OUTPUT_TRUNCATED")
                parsed = json.loads(raw)
                result = convert(parsed, review)
                results.append(result)
                if result["status"] == "analyzed":
                    cache.put(key, raw)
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
