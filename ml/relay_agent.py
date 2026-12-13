"""Mac -> Render HTTPS relay agent. No inbound tunnel or cloud model required."""

import argparse
import asyncio
import json
import signal
from pathlib import Path

import httpx


async def serve(args):
    headers = {"Authorization": "Bearer " + args.token_file.read_text().strip()}
    local_headers = {
        "Authorization": "Bearer " + args.local_token_file.read_text().strip()
    }
    base = args.render_url.rstrip("/")
    local = args.local_url.rstrip("/")
    if not base.startswith("https://") and not base.startswith("http://127.0.0.1:"):
        raise ValueError("Render URL requires HTTPS; HTTP allowed only for local tests")
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)
    async with (
        httpx.AsyncClient(
            timeout=15, trust_env=False, follow_redirects=False
        ) as remote,
        httpx.AsyncClient(timeout=100, trust_env=False) as model,
    ):

        async def heartbeat():
            while not stopping.is_set():
                try:
                    await remote.get(
                        base + "/internal/ai/relay/heartbeat", headers=headers
                    )
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(5)

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            while not stopping.is_set():
                try:
                    r = await remote.get(
                        base + "/internal/ai/relay/next", headers=headers
                    )
                    if r.status_code == 204:
                        await asyncio.sleep(1)
                        continue
                    r.raise_for_status()
                    task = r.json()
                    # No expected labels or remote executable commands enter the local runtime.
                    local_headers["Idempotency-Key"] = task["idempotency_key"]
                    while not stopping.is_set():
                        try:
                            result = await model.post(
                                local + "/internal/ai/reviews/analyze",
                                json=task["request"],
                                headers=local_headers,
                            )
                            payload = {
                                "job_id": task["job_id"],
                                "lease": task["lease"],
                                "status": result.status_code,
                                "response": result.json(),
                            }
                            break
                        except (httpx.HTTPError, ValueError):
                            # Unknown local status. Retry delivery of the SAME key, never a new generation key.
                            await asyncio.sleep(1)
                    else:
                        break
                    while not stopping.is_set():
                        try:
                            delivered = await remote.post(
                                base + "/internal/ai/relay/result",
                                headers=headers,
                                json=payload,
                            )
                            if delivered.status_code in (204, 409):
                                break
                            delivered.raise_for_status()
                        except httpx.HTTPError:
                            await asyncio.sleep(2)
                    print(
                        json.dumps(
                            {
                                "event": "relay_result",
                                "job_id": task["job_id"],
                                "status": payload["status"],
                            }
                        ),
                        flush=True,
                    )
                except (httpx.HTTPError, ValueError, KeyError):
                    print(
                        "Relay temporarily unavailable; retrying with unchanged native keys.",
                        flush=True,
                    )
                    await asyncio.sleep(2)
        finally:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--render-url", required=True)
    p.add_argument("--local-url", default="http://127.0.0.1:8001")
    p.add_argument("--token-file", type=Path, required=True)
    p.add_argument("--local-token-file", type=Path, required=True)
    asyncio.run(serve(p.parse_args()))


if __name__ == "__main__":
    main()
