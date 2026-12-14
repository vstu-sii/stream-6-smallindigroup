"""Atomic internal AI endpoint with persistent idempotency and cancellable MLX jobs."""

import asyncio
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import httpx
import yaml
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from jsonschema import Draft202012Validator, FormatChecker

from ml.models.baseline import MODEL_VERSION, PROMPT_VERSION
from ml.tracing.local import append

ROOT = Path(__file__).resolve().parents[2]
router = APIRouter()
KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
SPEC = yaml.safe_load((ROOT / "api/openapi.yaml").read_text())


def validator(name):
    return Draft202012Validator(
        {"$ref": "#/components/schemas/" + name, "components": SPEC["components"]},
        format_checker=FormatChecker(),
    )


INPUT = validator("AnalyzeRequest")
OUTPUT = validator("AnalyzeResponse")


def error(code, message, status, batch=None, retry=False, pause=0):
    payload = {
        "batch_id": batch,
        "error": {"code": code, "message": message, "retryable": retry},
    }
    headers = {}
    if retry:
        payload["error"]["retry_after_ms"] = pause
    if pause:
        headers["Retry-After"] = str(max(1, pause // 1000))
    return JSONResponse(payload, status_code=status, headers=headers)


class Store:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS attempts (key TEXT PRIMARY KEY, digest TEXT NOT NULL, expires REAL NOT NULL, deadline REAL NOT NULL, status INTEGER, body TEXT)"
            )
            db.commit()
        path.chmod(0o600)

    def claim(self, key, digest, timeout):
        now = time.time()
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM attempts WHERE expires < ?", (now,))
            row = db.execute(
                "SELECT digest,status,body,deadline FROM attempts WHERE key=?", (key,)
            ).fetchone()
            if row:
                db.commit()
                return row
            if db.execute(
                "SELECT COUNT(*) FROM attempts WHERE status IS NULL"
            ).fetchone()[0]:
                db.commit()
                return "busy"
            db.execute(
                "INSERT INTO attempts VALUES (?,?,?,?,NULL,NULL)",
                (key, digest, now + 86400, now + timeout),
            )
            db.commit()
            return None

    def finish(self, key, status, body):
        with closing(sqlite3.connect(self.path)) as db:
            if status == 422:
                db.execute("DELETE FROM attempts WHERE key=?", (key,))
            else:
                db.execute(
                    "UPDATE attempts SET status=?,body=?,expires=? WHERE key=?",
                    (
                        status,
                        json.dumps(body, ensure_ascii=False),
                        time.time() + 86400,
                        key,
                    ),
                )
            db.commit()

    def recover(self):
        # A dead parent's child exits via watchdog. Never expire a live lease early.
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                "SELECT key FROM attempts WHERE status IS NULL AND deadline+10 < ?",
                (time.time(),),
            ).fetchall()
        for (key,) in rows:
            response = error(
                "MODEL_UNAVAILABLE",
                "Предыдущая попытка прервана; используйте новый ключ для новой генерации.",
                503,
                retry=True,
            )
            self.finish(key, 503, json.loads(response.body))


class Service:
    def __init__(self):
        self.token = os.getenv("AI_WORKER_TOKEN", "")
        self.model_module = os.getenv("AI_MODEL_MODULE", "ml.models.baseline")
        if self.model_module not in {
            "ml.models.baseline",
            "ml.models.candidate_v4",
            "ml.models.candidate_v4r2",
        }:
            raise ValueError("AI_MODEL_MODULE must be an allowlisted model runtime")
        self.prompt_version = PROMPT_VERSION
        self.model_version = MODEL_VERSION
        self.expected_model_sha = None
        if self.model_module == "ml.models.candidate_v4":
            from ml.models.pipeline_v4i import PROMPT_VERSION as candidate_version

            self.prompt_version = candidate_version
        elif self.model_module == "ml.models.candidate_v4r2":
            from ml.models.r2 import versions, configuration

            self.model_version, self.prompt_version = versions()
            self.expected_model_sha = configuration()["model"]["weights_sha256"]
        self.mode = os.getenv("AI_MODE", "local")
        self.timeout = float(os.getenv("AI_ATTEMPT_TIMEOUT_SECONDS", "90"))
        if not 1 <= self.timeout <= 170:
            raise ValueError("AI_ATTEMPT_TIMEOUT_SECONDS must be 1..170")
        self.runtime = Path(
            os.getenv("AI_RUNTIME_DIR", str(ROOT / ".runtime"))
        ).resolve()
        self.trace = self.runtime / "traces.jsonl"
        self.store = Store(self.runtime / "idempotency.sqlite3")
        self.tasks = set()
        self.verified_model = False

    def model_ready(self):
        if self.mode == "relay":
            return bool(os.getenv("AI_RELAY_AGENT_TOKEN"))
        if self.mode == "proxy":
            return bool(os.getenv("AI_UPSTREAM_URL") and os.getenv("AI_UPSTREAM_TOKEN"))
        model_dir = Path(os.getenv("AI_MODEL_DIR", "/nonexistent"))
        if not (model_dir / "model.safetensors").is_file():
            return False
        if not self.verified_model:
            protocol = json.loads(
                (
                    ROOT
                    / "docs/experiments/results/lab1/local-qwen3-4b-p2/protocol.json"
                ).read_text()
            )
            with (model_dir / "model.safetensors").open("rb") as weights:
                digest = hashlib.file_digest(weights, "sha256").hexdigest()
            self.verified_model = hmac.compare_digest(
                digest, self.expected_model_sha or protocol["weights_sha256"]
            )
        return self.verified_model

    async def proxy(self, body, key):
        url = os.getenv("AI_UPSTREAM_URL", "").rstrip("/")
        if not url.startswith("https://") and not re.match(
            r"^http://(127\.0\.0\.1|localhost|host\.docker\.internal)(:|/)", url
        ):
            return error(
                "MODEL_UNAVAILABLE",
                "Upstream требует HTTPS (HTTP разрешён только локально).",
                503,
                body["batch_id"],
                True,
            )
        headers = {
            "Authorization": "Bearer " + os.getenv("AI_UPSTREAM_TOKEN", ""),
            "Idempotency-Key": key,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, follow_redirects=False, trust_env=False
            ) as client:
                response = await client.post(
                    url + "/internal/ai/reviews/analyze", json=body, headers=headers
                )
            result = response.json()
            if response.status_code == 200:
                validate_output(body, result)
            else:
                validator("ErrorResponse").validate(result)
            if response.status_code not in (
                200,
                401,
                403,
                409,
                422,
                429,
                502,
                503,
                504,
            ):
                raise ValueError("UNEXPECTED_STATUS")
            return JSONResponse(
                result,
                status_code=response.status_code,
                headers={
                    k: response.headers[k]
                    for k in ("Retry-After",)
                    if k in response.headers
                },
            )
        except (httpx.TimeoutException, httpx.NetworkError):
            # Closing the connection does not prove remote generation stopped.
            return error(
                "REQUEST_IN_PROGRESS",
                "Статус upstream неизвестен; повторите доставку с прежним ключом.",
                409,
                body["batch_id"],
                True,
                1000,
            )
        except Exception as exc:
            # No upstream response content, URL tokens or tracebacks are returned.
            return error(
                "MODEL_UNAVAILABLE",
                "Некорректный ответ upstream: " + type(exc).__name__,
                503,
                body["batch_id"],
                True,
            )

    async def local(self, body, key_hash):
        command = [
            os.getenv("AI_MODEL_PYTHON", sys.executable),
            "-m",
            self.model_module,
        ]
        job = {
            "reviews": body["reviews"],
            "batch_id": body["batch_id"],
            "attempt_id": key_hash,
            "model_dir": os.environ["AI_MODEL_DIR"],
            "trace_file": str(self.trace),
            "capture_content": os.getenv("TRACE_CAPTURE_CONTENT", "0") == "1",
            "max_input_tokens": 8192,
            "cache_namespace": hashlib.sha256(self.token.encode()).hexdigest(),
        }
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=ROOT,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(json.dumps(job, ensure_ascii=False).encode()),
                self.timeout,
            )
            if process.returncode:
                if b"INPUT_TOKEN_LIMIT" in stderr:
                    response = error(
                        "INVALID_INPUT",
                        "Превышен лимит 8192 входных токенов на отзыв.",
                        422,
                        body["batch_id"],
                    )
                elif any(
                    x in stderr for x in (b"ValueError", b"KeyError", b"TypeError")
                ):
                    response = error(
                        "INVALID_MODEL_OUTPUT",
                        "Модель вернула невалидный JSON, поля или цитату.",
                        502,
                        body["batch_id"],
                        True,
                    )
                else:
                    response = error(
                        "MODEL_UNAVAILABLE",
                        "Локальный runtime модели недоступен.",
                        503,
                        body["batch_id"],
                        True,
                    )
            else:
                result = json.loads(stdout)
                validate_output(body, result)
                response = JSONResponse(result)
        except asyncio.TimeoutError:
            process.kill()
            await process.communicate()
            append(
                self.trace,
                {
                    "event": "attempt_stopped",
                    "attempt_id": key_hash,
                    "reason": "timeout",
                    "batch_id": body["batch_id"],
                },
            )
            response = error(
                "MODEL_TIMEOUT",
                "Попытка остановлена по deadline.",
                504,
                body["batch_id"],
                True,
            )
        except asyncio.CancelledError:
            if process and process.returncode is None:
                process.kill()
                await process.communicate()
            response = error(
                "MODEL_UNAVAILABLE",
                "Попытка остановлена при завершении сервиса.",
                503,
                body["batch_id"],
                True,
            )
            self.store.finish(key_hash, response.status_code, json.loads(response.body))
            raise
        except (OSError, RuntimeError):
            response = error(
                "MODEL_UNAVAILABLE",
                "Не удалось запустить локальную модель.",
                503,
                body["batch_id"],
                True,
            )
        except Exception:
            response = error(
                "INVALID_MODEL_OUTPUT",
                "Выход не соответствует AI-контракту.",
                502,
                body["batch_id"],
                True,
            )
        finally:
            # Even an I/O failure must not leave a GPU job running behind a terminal error.
            if process and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()
        self.store.finish(key_hash, response.status_code, json.loads(response.body))
        return response


def validate_output(body, result):
    OUTPUT.validate(result)
    if result["batch_id"] != body["batch_id"] or len(result["results"]) != len(
        body["reviews"]
    ):
        raise ValueError("OUTPUT_ID_MISMATCH")
    for inp, out in zip(body["reviews"], result["results"], strict=True):
        if any(out[k] != inp[k] for k in ("platform", "review_id", "product_id")):
            raise ValueError("OUTPUT_ID_MISMATCH")
        codes = [p["code"] for p in out["problems"]]
        if len(set(codes)) != len(codes):
            raise ValueError("DUPLICATE_CODE")
        for problem in out["problems"]:
            for ev in problem["evidence"]:
                if (
                    not 0 <= ev["start"] < ev["end"] <= len(inp["text"])
                    or inp["text"][ev["start"] : ev["end"]] != ev["text"]
                ):
                    raise ValueError("INVALID_EVIDENCE")


@lru_cache(maxsize=1)
def service():
    return Service()


@router.get("/health")
def health():
    svc = service()
    ready = (
        bool(svc.token)
        and svc.mode in ("local", "proxy", "relay")
        and svc.model_ready()
    )
    from backend.routers.relay import connected

    return JSONResponse(
        {
            "model_connected": connected() if svc.mode == "relay" else None,
            "status": "ok" if ready else "unavailable",
            "mode": svc.mode,
            "model_version": svc.model_version,
            "prompt_version": svc.prompt_version,
        },
        status_code=200 if ready else 503,
    )


@router.post("/internal/ai/reviews/analyze")
async def analyze(request: Request):
    svc = service()
    if not svc.token or not hmac.compare_digest(
        request.headers.get("authorization", "").encode(),
        ("Bearer " + svc.token).encode(),
    ):
        return error("UNAUTHORIZED", "Требуется действительный токен воркера.", 401)
    key = request.headers.get("idempotency-key", "")
    if not KEY.fullmatch(key):
        return error("INVALID_INPUT", "Требуется корректный Idempotency-Key.", 422)
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 262144:
            return error("INVALID_INPUT", "Лимит тела запроса 256 KiB.", 422)
    body = None
    try:
        body = json.loads(raw)
        INPUT.validate(body)
        if len({(r["platform"], r["review_id"]) for r in body["reviews"]}) != len(
            body["reviews"]
        ):
            raise ValueError("Duplicate IDs")
        if any(len(r["text"]) > 4000 for r in body["reviews"]):
            raise ValueError("Text length")
    except Exception:
        batch = (
            body.get("batch_id")
            if isinstance(body, dict) and isinstance(body.get("batch_id"), str)
            else None
        )
        return error(
            "INVALID_INPUT",
            "Проверьте схему, дату, уникальность ID и длину text (не более 4000 символов).",
            422,
            batch,
        )
    if svc.mode == "relay":
        from backend.routers.relay import enqueue

        return await enqueue(body, key)
    if svc.mode == "proxy":
        if not svc.model_ready():
            return error(
                "MODEL_UNAVAILABLE",
                "Upstream не настроен.",
                503,
                body["batch_id"],
                True,
            )
        return await svc.proxy(body, key)
    if svc.mode != "local":
        return error(
            "MODEL_UNAVAILABLE", "Неизвестный AI_MODE.", 503, body["batch_id"], True
        )
    key_hash = hashlib.sha256(key.encode()).hexdigest()
    digest = hashlib.sha256(
        json.dumps(
            body, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    svc.store.recover()
    old = svc.store.claim(key_hash, digest, svc.timeout)
    if old == "busy":
        return error(
            "RATE_LIMITED",
            "Одновременно обрабатывается одна порция.",
            429,
            body["batch_id"],
            True,
            1000,
        )
    if old:
        previous_digest, status, saved, _ = old
        if previous_digest != digest:
            return error(
                "IDEMPOTENCY_CONFLICT",
                "Для ключа уже принято другое тело.",
                409,
                body["batch_id"],
            )
        if status is not None:
            return JSONResponse(json.loads(saved), status_code=status)
        return error(
            "REQUEST_IN_PROGRESS",
            "Попытка с этим ключом выполняется.",
            409,
            body["batch_id"],
            True,
            1000,
        )
    if not svc.model_ready():
        response = error(
            "MODEL_UNAVAILABLE",
            "Модель не настроена или веса не совпадают.",
            503,
            body["batch_id"],
            True,
        )
        svc.store.finish(key_hash, response.status_code, json.loads(response.body))
        return response
    task = asyncio.create_task(svc.local(body, key_hash))
    svc.tasks.add(task)
    task.add_done_callback(svc.tasks.discard)
    return await asyncio.shield(task)
