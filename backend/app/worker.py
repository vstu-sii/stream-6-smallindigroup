import logging
import os
from contextlib import asynccontextmanager
from decimal import Decimal
from threading import Event, Thread

import httpx
from fastapi import FastAPI, HTTPException, Request

from .analysis import analyze

log = logging.getLogger("uvicorn.error")


def process(stop, storage_url, ai_url, cost):
    with httpx.Client(base_url=storage_url, timeout=5, trust_env=False) as storage:
        while not stop.is_set():
            try:
                response = storage.post("/internal/jobs/claim")
                if response.status_code == 204:
                    stop.wait(0.5)
                    continue
                response.raise_for_status()
                job = response.json()
                result = analyze(job, ai_url, cost)
                save = storage.put(f"/internal/jobs/{job['id']}/result", json=result)
                save.raise_for_status()
            except httpx.HTTPError as error:
                log.warning("Storage request failed: %s", type(error).__name__)
                stop.wait(2)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    cost = os.getenv("AI_COST_PER_CALL_CAP_RUB")
    cap = Decimal(cost) if cost else None
    if cap is not None and (not cap.is_finite() or cap < 0):
        raise ValueError(
            "AI_COST_PER_CALL_CAP_RUB must be a non-negative finite number"
        )
    thread = Thread(
        target=process,
        args=(stop, os.environ["STORAGE_URL"], os.getenv("AI_API_URL"), cap),
        daemon=True,
    )
    thread.start()
    app.state.worker = thread
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


app = FastAPI(title="Reviews Analyzer worker", lifespan=lifespan)


@app.get("/health")
def health(request: Request):
    if not request.app.state.worker.is_alive():
        raise HTTPException(503, "Worker stopped")
    return {"status": "ok"}
