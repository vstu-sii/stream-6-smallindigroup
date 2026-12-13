"""Free Render relay: Mac polls outbound HTTPS; canonical idempotency stays on Mac."""

import asyncio
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass

from fastapi import APIRouter, Request, Response

from backend.routers import ai

router = APIRouter()


@dataclass
class Job:
    body: dict
    key: str
    digest: str
    created: float
    lease: str = ""
    leased_at: float = 0
    status: int | None = None
    result: dict | None = None


jobs: dict[str, Job] = {}
last_seen = 0.0


def connected():
    return time.monotonic() - last_seen < 20


def authorize(request):
    expected = os.getenv("AI_RELAY_AGENT_TOKEN", "")
    return (
        ai.service().mode == "relay"
        and bool(expected)
        and hmac.compare_digest(
            request.headers.get("authorization", "").encode(),
            ("Bearer " + expected).encode(),
        )
    )


def response(job):
    pause = job.result.get("error", {}).get("retry_after_ms", 0)
    headers = {"Retry-After": str(max(1, pause // 1000))} if pause else {}
    return ai.JSONResponse(job.result, status_code=job.status, headers=headers)


async def enqueue(body, key):
    now = time.monotonic()
    for key_hash, job in list(jobs.items()):
        if now - job.created > 86400:
            del jobs[key_hash]
    key_hash = hashlib.sha256(key.encode()).hexdigest()
    digest = hashlib.sha256(
        json.dumps(
            body, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    job = jobs.get(key_hash)
    if job:
        if job.digest != digest:
            return ai.error(
                "IDEMPOTENCY_CONFLICT",
                "Для ключа принято другое тело.",
                409,
                body["batch_id"],
            )
        if job.status is not None:
            return response(job)
    else:
        if not connected():
            return ai.error(
                "MODEL_UNAVAILABLE",
                "Агент модели на Mac не подключён.",
                503,
                body["batch_id"],
                True,
                1000,
            )
        if any(j.status is None for j in jobs.values()):
            return ai.error(
                "RATE_LIMITED",
                "Другая порция ещё выполняется.",
                429,
                body["batch_id"],
                True,
                1000,
            )
        # Bounded relay cache. Native SQLite is authoritative after relay eviction/restart.
        if len(jobs) >= 500:
            oldest = next(k for k, j in jobs.items() if j.status is not None)
            del jobs[oldest]
        job = Job(body=body, key=key, digest=digest, created=now)
        jobs[key_hash] = job
    until = time.monotonic() + 25
    while job.status is None and time.monotonic() < until:
        await asyncio.sleep(0.1)
    if job.status is not None:
        return response(job)
    return ai.error(
        "REQUEST_IN_PROGRESS",
        "Попытка ожидает или выполняется на Mac; сохраните прежний ключ.",
        409,
        body["batch_id"],
        True,
        1000,
    )


@router.get("/internal/ai/relay/heartbeat")
async def heartbeat(request: Request):
    global last_seen
    if not authorize(request):
        return ai.error("UNAUTHORIZED", "Требуется токен агента модели.", 401)
    last_seen = time.monotonic()
    return {"connected": True}


@router.get("/internal/ai/relay/next")
async def next_job(request: Request):
    global last_seen
    if not authorize(request):
        return ai.error("UNAUTHORIZED", "Требуется токен агента модели.", 401)
    last_seen = time.monotonic()
    now = time.monotonic()
    for key_hash, job in jobs.items():
        if job.status is None and (not job.lease or now - job.leased_at > 110):
            job.lease = uuid.uuid4().hex
            job.leased_at = now
            return {
                "job_id": key_hash,
                "lease": job.lease,
                "idempotency_key": job.key,
                "request": job.body,
            }
    return Response(status_code=204)


@router.post("/internal/ai/relay/result")
async def finish_job(request: Request):
    if not authorize(request):
        return ai.error("UNAUTHORIZED", "Требуется токен агента модели.", 401)
    try:
        raw = await request.body()
        if len(raw) > 1048576:
            raise ValueError("Result limit")
        item = json.loads(raw)
        job = jobs.get(item["job_id"])
        if job is None or not hmac.compare_digest(job.lease, item["lease"]):
            return ai.error(
                "IDEMPOTENCY_CONFLICT", "Задание или lease уже не существует.", 409
            )
        if job.status is not None:
            return Response(status_code=204)
        status = item["status"]
        result = item["response"]
        if status == 200:
            ai.validate_output(job.body, result)
        else:
            if status not in (401, 403, 409, 422, 429, 502, 503, 504):
                raise ValueError("Unexpected status")
            ai.validator("ErrorResponse").validate(result)
        if status in (409, 429):
            # Native attempt is not terminal. Re-delivery MUST keep its original key.
            job.lease = ""
            job.leased_at = 0
            return Response(status_code=204)
        job.status = status
        job.result = result
        if status == 422:
            jobs.pop(item["job_id"], None)  # INVALID_INPUT does not reserve the key.
        return Response(status_code=204)
    except Exception:
        return ai.error("INVALID_INPUT", "Неверный результат агента.", 422)
