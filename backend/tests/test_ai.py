"""Model API contract, restart-safe idempotency, admission and cancellation tests."""

import asyncio
import copy
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.model_app import app  # noqa: E402
from backend.routers import ai  # noqa: E402


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_WORKER_TOKEN", "test-worker")
    monkeypatch.setenv("AI_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("AI_MODEL_DIR", str(tmp_path))
    ai.service.cache_clear()
    svc = ai.service()
    monkeypatch.setattr(svc, "model_ready", lambda: True)
    yield TestClient(app), svc
    ai.service.cache_clear()


def headers(key="attempt-1"):
    return {"Authorization": "Bearer test-worker", "Idempotency-Key": key}


def body():
    return copy.deepcopy(ai.SPEC["components"]["examples"]["BatchRequest"]["value"])


def output():
    return copy.deepcopy(ai.SPEC["components"]["examples"]["BatchResponse"]["value"])


class Process:
    returncode = 0

    def __init__(self, value=None, delay=0, stderr=b""):
        self.value = value if value is not None else output()
        self.delay = delay
        self.stderr = stderr
        self.killed = False

    async def communicate(self, payload=None):
        if not self.killed:
            await asyncio.sleep(self.delay)
        return json.dumps(self.value).encode(), self.stderr

    def kill(self):
        self.killed = True
        self.returncode = -9


def fake_process(monkeypatch, process):
    calls = []

    async def create(*args, **kwargs):
        calls.append(args)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    return calls


def test_contract_and_cached_delivery_survives_service_restart(api, monkeypatch):
    client, svc = api
    calls = fake_process(monkeypatch, Process())
    first = client.post("/internal/ai/reviews/analyze", json=body(), headers=headers())
    assert first.status_code == 200
    ai.OUTPUT.validate(first.json())
    # New Service object with same SQLite store: no second generation.
    ai.service.cache_clear()
    second_svc = ai.service()
    monkeypatch.setattr(second_svc, "model_ready", lambda: False)
    repeat = client.post("/internal/ai/reviews/analyze", json=body(), headers=headers())
    assert repeat.json() == first.json()
    assert len(calls) == 1
    changed = body()
    changed["reviews"][0]["text"] += "!"
    conflict = client.post(
        "/internal/ai/reviews/analyze", json=changed, headers=headers()
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.parametrize("bad", ["auth", "key", "duplicate", "length", "date", "json"])
def test_invalid_requests_never_generate(api, monkeypatch, bad):
    client, _ = api
    calls = fake_process(monkeypatch, Process())
    value = body()
    hs = headers()
    if bad == "auth":
        hs["Authorization"] = "Bearer wrong"
    if bad == "key":
        hs.pop("Idempotency-Key")
    if bad == "duplicate":
        value["reviews"].append(value["reviews"][0])
    if bad == "length":
        value["reviews"][0]["text"] = "a" * 4001
    if bad == "date":
        value["reviews"][0]["date"] = "not-a-date"
    if bad == "json":
        response = client.post("/internal/ai/reviews/analyze", content="{", headers=hs)
    else:
        response = client.post("/internal/ai/reviews/analyze", json=value, headers=hs)
    assert response.status_code == (401 if bad == "auth" else 422)
    ai.validator("ErrorResponse").validate(response.json())
    assert not calls


def test_bad_evidence_is_atomic_error_not_empty_success(api, monkeypatch):
    client, _ = api
    value = output()
    value["results"][0]["problems"][0]["evidence"][0]["start"] += 1
    calls = fake_process(monkeypatch, Process(value))
    response = client.post(
        "/internal/ai/reviews/analyze", json=body(), headers=headers()
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "INVALID_MODEL_OUTPUT"
    repeat = client.post("/internal/ai/reviews/analyze", json=body(), headers=headers())
    assert repeat.json() == response.json()
    assert len(calls) == 1


def test_timeout_only_after_child_is_killed(api, monkeypatch):
    client, svc = api
    svc.timeout = 0.01
    process = Process(delay=0.1)
    fake_process(monkeypatch, process)
    response = client.post(
        "/internal/ai/reviews/analyze", json=body(), headers=headers()
    )
    assert response.status_code == 504
    assert process.killed
    ai.validator("ErrorResponse").validate(response.json())


def test_pending_poll_and_capacity_do_not_duplicate_generation(api, monkeypatch):
    _, _svc = api
    calls = fake_process(monkeypatch, Process(delay=0.05))

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            task = asyncio.create_task(
                client.post(
                    "/internal/ai/reviews/analyze", json=body(), headers=headers()
                )
            )
            await asyncio.sleep(0.01)
            pending = await client.post(
                "/internal/ai/reviews/analyze", json=body(), headers=headers()
            )
            busy = await client.post(
                "/internal/ai/reviews/analyze", json=body(), headers=headers("another")
            )
            assert pending.status_code == 409
            assert pending.json()["error"]["code"] == "REQUEST_IN_PROGRESS"
            assert pending.headers["Retry-After"] == "1"
            assert busy.status_code == 429
            assert (await task).status_code == 200

    asyncio.run(scenario())
    assert len(calls) == 1


@pytest.mark.parametrize("network_error", [httpx.ReadTimeout, httpx.ConnectError])
def test_proxy_timeout_preserves_remote_attempt_key(api, monkeypatch, network_error):
    client, svc = api
    svc.mode = "proxy"
    monkeypatch.setenv("AI_UPSTREAM_URL", "https://model.example")
    monkeypatch.setenv("AI_UPSTREAM_TOKEN", "test-upstream")
    seen = []

    async def post(self, url, **kwargs):
        seen.append(kwargs["headers"]["Idempotency-Key"])
        raise network_error("network timeout")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post(
        "/internal/ai/reviews/analyze", json=body(), headers=headers()
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REQUEST_IN_PROGRESS"
    assert seen == ["attempt-1"]


def test_trace_sdk_exports_start_and_end_without_cloud(tmp_path):
    from ml.tracing.local import mark_started, tracer

    path = tmp_path / "traces.jsonl"
    tracing, provider = tracer(path)
    with tracing.start_as_current_span(
        "llm.generate", attributes={"gen_ai.input.messages": "synthetic"}
    ) as span:
        mark_started(path, span, {"attempt_id": "test"})
        span.set_attribute("gen_ai.output.text", '{"problems":[]}')
    provider.shutdown()
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["event"] for r in records] == ["span_start", "span_end"]
    assert records[1]["attributes"]["gen_ai.output.text"] == '{"problems":[]}'


def test_worker_retries_transport_with_same_key_and_only_one_new_attempt():
    from ml.client import analyze_batch

    keys = []

    class Client:
        async def post(self, url, **kwargs):
            keys.append(kwargs["headers"]["Idempotency-Key"])
            if len(keys) == 1:
                raise httpx.ReadTimeout("unknown status")
            return httpx.Response(
                502,
                json={
                    "error": {
                        "code": "INVALID_MODEL_OUTPUT",
                        "retryable": True,
                        "retry_after_ms": 0,
                    }
                },
            )

    response = asyncio.run(
        analyze_batch(Client(), "http://test", "token", body(), "chunk-1", 180, 1)
    )
    assert response.status_code == 502
    assert keys == ["chunk-1:attempt-1", "chunk-1:attempt-1", "chunk-1:attempt-2"]


def test_child_io_failure_is_stopped_before_terminal_error(api, monkeypatch):
    client, _ = api
    process = Process()
    process.returncode = None
    communicate = process.communicate

    async def broken_pipe(payload=None):
        if not process.killed:
            raise OSError("broken model pipe")
        return await communicate(payload)

    monkeypatch.setattr(process, "communicate", broken_pipe)
    fake_process(monkeypatch, process)
    response = client.post(
        "/internal/ai/reviews/analyze", json=body(), headers=headers()
    )
    assert response.status_code == 503
    assert process.killed
    ai.validator("ErrorResponse").validate(response.json())
