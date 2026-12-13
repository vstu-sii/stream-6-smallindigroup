"""Render relay preserves original keys and only accepts a separately authenticated agent."""

import asyncio
import copy
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.model_app import app  # noqa: E402
from backend.routers import ai, relay  # noqa: E402


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_MODE", "relay")
    monkeypatch.setenv("AI_WORKER_TOKEN", "client-secret")
    monkeypatch.setenv("AI_RELAY_AGENT_TOKEN", "agent-secret")
    monkeypatch.setenv("AI_RUNTIME_DIR", str(tmp_path))
    ai.service.cache_clear()
    relay.jobs.clear()
    relay.last_seen = 0
    yield
    ai.service.cache_clear()
    relay.jobs.clear()
    relay.last_seen = 0


def test_offline_agent_and_separate_access(setup):
    with TestClient(app) as c:
        body = copy.deepcopy(ai.SPEC["components"]["examples"]["BatchRequest"]["value"])
        r = c.post(
            "/internal/ai/reviews/analyze",
            json=body,
            headers={
                "Authorization": "Bearer client-secret",
                "Idempotency-Key": "key-1",
            },
        )
        assert r.status_code == 503
        assert (
            c.get(
                "/internal/ai/relay/next",
                headers={"Authorization": "Bearer client-secret"},
            ).status_code
            == 401
        )
        assert not relay.jobs


def test_complete_roundtrip_cache_conflict_and_relay_restart(setup):
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            agent = {"Authorization": "Bearer agent-secret"}
            client = {
                "Authorization": "Bearer client-secret",
                "Idempotency-Key": "stable-key",
            }
            body = copy.deepcopy(
                ai.SPEC["components"]["examples"]["BatchRequest"]["value"]
            )
            output = copy.deepcopy(
                ai.SPEC["components"]["examples"]["BatchResponse"]["value"]
            )
            assert (
                await c.get("/internal/ai/relay/heartbeat", headers=agent)
            ).status_code == 200
            first = asyncio.create_task(
                c.post("/internal/ai/reviews/analyze", json=body, headers=client)
            )
            await asyncio.sleep(0.01)
            job = (await c.get("/internal/ai/relay/next", headers=agent)).json()
            assert job["idempotency_key"] == "stable-key"
            assert job["request"] == body
            assert (
                await c.get("/internal/ai/relay/next", headers=agent)
            ).status_code == 204
            result = {**job, "status": 200, "response": output}
            assert (
                await c.post("/internal/ai/relay/result", json=result, headers=client)
            ).status_code == 401
            assert (
                await c.post("/internal/ai/relay/result", json=result, headers=agent)
            ).status_code == 204
            assert (await first).json() == output
            assert (
                await c.post("/internal/ai/reviews/analyze", json=body, headers=client)
            ).json() == output
            changed = copy.deepcopy(body)
            changed["reviews"][0]["text"] += "!"
            assert (
                await c.post(
                    "/internal/ai/reviews/analyze", json=changed, headers=client
                )
            ).status_code == 409
            # Free Render memory may be lost. Re-created job delivers the ORIGINAL key to native SQLite.
            relay.jobs.clear()
            after_restart = asyncio.create_task(
                c.post("/internal/ai/reviews/analyze", json=body, headers=client)
            )
            await asyncio.sleep(0.01)
            restored = (await c.get("/internal/ai/relay/next", headers=agent)).json()
            assert restored["idempotency_key"] == "stable-key"
            await c.post(
                "/internal/ai/relay/result",
                json={**restored, "status": 200, "response": output},
                headers=agent,
            )
            assert (await after_restart).json() == output

    asyncio.run(scenario())


def test_bad_result_is_not_published_and_expired_lease_redelivers_same_key(setup):
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            agent = {"Authorization": "Bearer agent-secret"}
            client = {
                "Authorization": "Bearer client-secret",
                "Idempotency-Key": "lease-key",
            }
            body = copy.deepcopy(
                ai.SPEC["components"]["examples"]["BatchRequest"]["value"]
            )
            await c.get("/internal/ai/relay/heartbeat", headers=agent)
            task = asyncio.create_task(
                c.post("/internal/ai/reviews/analyze", json=body, headers=client)
            )
            await asyncio.sleep(0.01)
            job = (await c.get("/internal/ai/relay/next", headers=agent)).json()
            bad = copy.deepcopy(
                ai.SPEC["components"]["examples"]["BatchResponse"]["value"]
            )
            bad["results"][0]["problems"][0]["evidence"][0]["start"] += 1
            r = await c.post(
                "/internal/ai/relay/result",
                json={**job, "status": 200, "response": bad},
                headers=agent,
            )
            assert r.status_code == 422
            relay.jobs[job["job_id"]].leased_at = time.monotonic() - 111
            again = (await c.get("/internal/ai/relay/next", headers=agent)).json()
            assert again["idempotency_key"] == job["idempotency_key"]
            assert again["lease"] != job["lease"]
            stale = await c.post(
                "/internal/ai/relay/result",
                json={**job, "status": 200, "response": bad},
                headers=agent,
            )
            assert stale.status_code == 409
            good = copy.deepcopy(
                ai.SPEC["components"]["examples"]["BatchResponse"]["value"]
            )
            await c.post(
                "/internal/ai/relay/result",
                json={**again, "status": 200, "response": good},
                headers=agent,
            )
            assert (await task).status_code == 200

    asyncio.run(scenario())
