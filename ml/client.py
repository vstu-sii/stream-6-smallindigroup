"""Delivery worker helper: one new generation maximum, transport retries reuse key."""

import asyncio
import time

import httpx


async def analyze_batch(
    client,
    url,
    token,
    body,
    base_key,
    remaining_seconds=180,
    attempt_reserve_seconds=90,
):
    """Caller persists base_key and supplies remaining time of the WHOLE job.

    Return HTTP response (including terminal error), never invent empty results.
    Raises TimeoutError if delivery cannot complete before the job deadline.
    """
    deadline = time.monotonic() + min(180, remaining_seconds)
    attempt = 1
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("AI job deadline exhausted; preserve incomplete status")
        key = f"{base_key}:attempt-{attempt}"
        try:
            response = await client.post(
                url.rstrip("/") + "/internal/ai/reviews/analyze",
                json=body,
                headers={"Authorization": "Bearer " + token, "Idempotency-Key": key},
                timeout=min(90, left),
            )
        except (httpx.TimeoutException, httpx.NetworkError):
            await asyncio.sleep(min(1, max(0, deadline - time.monotonic())))
            continue  # Status unknown: NEVER a new attempt key.
        if response.status_code == 200:
            return response
        error = response.json()["error"]
        if not error["retryable"]:
            return response
        if error["code"] not in ("REQUEST_IN_PROGRESS", "RATE_LIMITED"):
            if attempt == 2 or deadline - time.monotonic() < attempt_reserve_seconds:
                return response
            attempt += 1
        pause = min(10, max(0, error["retry_after_ms"] / 1000))
        await asyncio.sleep(min(pause, max(0, deadline - time.monotonic())))
