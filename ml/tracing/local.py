"""OpenTelemetry SDK with a local JSONL exporter, no external telemetry."""

import json
import os
import time
from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)


def append(path, record):
    import fcntl

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()


class JsonExporter(SpanExporter):
    def __init__(self, path):
        self.path = path

    def export(self, spans):
        for span in spans:
            record = json.loads(span.to_json())
            record["event"] = "span_end"
            append(self.path, record)
        return SpanExportResult.SUCCESS


def tracer(path):
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(JsonExporter(path)))
    return provider.get_tracer("reviews.baseline", "0.3.0"), provider


def mark_started(path, span, attributes):
    append(
        path,
        {
            "event": "span_start",
            "at_unix": time.time(),
            "trace_id": f"{span.get_span_context().trace_id:032x}",
            "span_id": f"{span.get_span_context().span_id:016x}",
            "attributes": attributes,
        },
    )
