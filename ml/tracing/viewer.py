"""Local-only trace dashboard: python -m ml.tracing.viewer --file .runtime/traces.jsonl."""

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path, default=Path(".runtime/traces.jsonl"))
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            lines = (
                args.file.read_text().splitlines()[-200:] if args.file.exists() else []
            )
            rows = []
            for line in reversed(lines):
                record = json.loads(line)
                attrs = record.get("attributes", {})
                rows.append(
                    "<details><summary>"
                    + html.escape(str(record.get("name", record.get("event"))))
                    + " · "
                    + html.escape(str(attrs.get("review_id", "")))
                    + "</summary><pre>"
                    + html.escape(json.dumps(record, ensure_ascii=False, indent=2))
                    + "</pre></details>"
                )
            body = (
                '<!doctype html><meta charset="utf-8"><title>Local LLM traces</title>'
                "<style>body{font:16px system-ui;max-width:1100px;margin:32px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}details{padding:10px;border-bottom:1px solid #ccc}</style>"
                "<h1>Local LLM traces</h1><p>OpenTelemetry SDK · последние 200 событий. "
                "Промпты/ответы видны при TRACE_CAPTURE_CONTENT=1. Обновите страницу для новых событий.</p>"
                + "".join(rows)
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'",
            )
            self.end_headers()
            self.wfile.write(body)

    print(f"Trace dashboard: http://127.0.0.1:{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
