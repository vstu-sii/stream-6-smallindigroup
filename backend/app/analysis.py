import os
import time
from collections import Counter
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

TITLES = {
    "delivery_delay": "Задержка доставки",
    "not_delivered": "Заказ не доставлен",
    "wrong_item": "Получен другой товар",
    "defect_on_arrival": "Дефект при получении",
    "defect_after_use": "Дефект при использовании",
    "material_quality": "Качество материала",
    "size_mismatch": "Несоответствие размера",
    "description_mismatch": "Несоответствие описанию",
    "smell": "Запах",
    "safety_hazard": "Возможная угроза безопасности",
}
RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
PORTION = 10
DEADLINE_SECONDS = 180
MAX_COST_RUB = Decimal("50")
IDENTITY = ("platform", "review_id", "product_id")


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(ContractModel):
    text: str = Field(min_length=1, pattern=r"\S")
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Problem(ContractModel):
    code: str
    severity: Literal["critical", "high", "medium", "low"]
    owner: Literal["seller", "marketplace"] | None
    evidence: list[Evidence] = Field(min_length=1)
    suggested_action: str = Field(min_length=1, pattern=r"\S")


class ReviewResult(ContractModel):
    platform: str
    review_id: str
    product_id: str
    status: Literal["analyzed", "needs_review"]
    sentiment: Literal["positive", "neutral", "negative", "mixed"]
    problems: list[Problem] = Field(max_length=10)
    suspicious: bool
    has_instruction: bool
    review_reason: Literal["UNKNOWN_PROBLEM", "AMBIGUOUS_ANALYSIS"] | None = None


class AnalysisResponse(ContractModel):
    batch_id: str
    model_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    results: list[ReviewResult] = Field(min_length=1, max_length=10)


class AnalysisFailure(Exception):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def decode_results(response, body):
    try:
        result = AnalysisResponse.model_validate(response.json())
    except ValueError as exc:
        raise AnalysisFailure("INVALID_MODEL_OUTPUT", retryable=True) from exc
    if result.batch_id != body["batch_id"] or len(result.results) != len(
        body["reviews"]
    ):
        raise AnalysisFailure("INVALID_MODEL_OUTPUT", retryable=True)
    for source, output in zip(body["reviews"], result.results, strict=True):
        codes = [item.code for item in output.problems]
        if (
            any(getattr(output, key) != source[key] for key in IDENTITY)
            or len(codes) != len(set(codes))
            or any(code not in TITLES for code in codes)
            or (output.status == "needs_review" and output.review_reason is None)
            or (
                output.status == "analyzed"
                and "review_reason" in output.model_fields_set
            )
        ):
            raise AnalysisFailure("INVALID_MODEL_OUTPUT", retryable=True)
    return result.results


def error_code(response):
    try:
        error = response.json().get("error") or {}
    except (ValueError, AttributeError):
        return "MODEL_HTTP_ERROR"
    known = {
        "REQUEST_IN_PROGRESS",
        "RATE_LIMITED",
        "MODEL_TIMEOUT",
        "INVALID_MODEL_OUTPUT",
        "MODEL_UNAVAILABLE",
        "INVALID_INPUT",
        "UNAUTHORIZED",
        "FORBIDDEN",
        "IDEMPOTENCY_CONFLICT",
    }
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(code, str) and code in known:
        return code
    return "MODEL_HTTP_ERROR"


def call_model(client, body, key, deadline):
    headers = {"Idempotency-Key": key}
    if token := os.getenv("AI_API_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            response = client.post(
                "/internal/ai/reviews/analyze",
                json=body,
                headers=headers,
                timeout=httpx.Timeout(remaining, connect=min(3, remaining)),
            )
        except httpx.TimeoutException:
            pause = 0.4
        except httpx.RequestError as exc:
            raise AnalysisFailure("MODEL_UNAVAILABLE") from exc
        else:
            if response.status_code == 200:
                return decode_results(response, body)
            code = error_code(response)
            if code not in {"REQUEST_IN_PROGRESS", "RATE_LIMITED"}:
                retryable = (
                    response.status_code == 502
                    and code == "INVALID_MODEL_OUTPUT"
                    or response.status_code == 503
                    and code == "MODEL_UNAVAILABLE"
                    or response.status_code == 504
                    and code == "MODEL_TIMEOUT"
                )
                raise AnalysisFailure(code, retryable=retryable)
            retry_after = response.headers.get("Retry-After", "")
            pause = (
                int(retry_after)
                if retry_after.isdecimal() and len(retry_after) < 6
                else 1
            )
        if time.monotonic() + pause >= deadline:
            break
        time.sleep(max(pause, 0.4))
    raise AnalysisFailure("MODEL_TIMEOUT")


def valid_evidence(review, result):
    return all(
        quote.start < quote.end <= len(review["text"])
        and review["text"][quote.start : quote.end] == quote.text
        for problem in result.problems
        for quote in problem.evidence
    )


def build_groups(results):
    groups = {}
    owners = {}
    members = {}
    for review, result in results:
        for problem in result.problems:
            key = (review["platform"], review["product_id"], problem.code)
            group = groups.setdefault(
                key,
                {
                    "platform": key[0],
                    "product_id": key[1],
                    "code": key[2],
                    "title": TITLES[key[2]],
                    "severity": problem.severity,
                    "recommendation": problem.suggested_action,
                    "evidence": [],
                },
            )
            if RANK[problem.severity] < RANK[group["severity"]]:
                group["severity"] = problem.severity
                group["recommendation"] = problem.suggested_action
            owners.setdefault(key, Counter())[problem.owner] += 1
            members.setdefault(key, set()).add(review["internal_id"])
            spans = {}
            for quote in problem.evidence:
                spans[quote.start, quote.end] = {
                    "internal_id": review["internal_id"],
                    **quote.model_dump(),
                }
            group["evidence"].extend(spans.values())
    for key, group in groups.items():
        zones = owners[key].most_common(2)
        group["owner"] = (
            zones[0][0] if len(zones) == 1 or zones[0][1] > zones[1][1] else None
        )
    order = sorted(
        groups,
        key=lambda key: (
            RANK[groups[key]["severity"]],
            -len(members[key]),
            key,
        ),
    )
    return [groups[key] for key in order]


def analyze(job, ai_url, cost_per_call=None):
    reviews = job["reviews"]
    accepted = []
    reason = None
    spent = Decimal(0)
    deadline = time.monotonic() + DEADLINE_SECONDS
    if not ai_url:
        reason = "MODEL_NOT_CONFIGURED"
    else:
        batch_id = str(job["batch_id"])
        with httpx.Client(base_url=ai_url, trust_env=False) as client:
            for start in range(0, len(reviews), PORTION):
                part = reviews[start : start + PORTION]
                body = {
                    "batch_id": batch_id,
                    "reviews": [
                        {
                            key: value
                            for key, value in review.items()
                            if key != "internal_id"
                        }
                        for review in part
                    ],
                }
                key = f"batch-{batch_id}:chunk-{start // PORTION + 1:02}"
                for attempt in range(1, 3):
                    if cost_per_call is not None:
                        if spent + cost_per_call > MAX_COST_RUB:
                            reason = "BUDGET_EXHAUSTED"
                            break
                        spent += cost_per_call
                    try:
                        results = call_model(
                            client, body, f"{key}:attempt-{attempt}", deadline
                        )
                    except AnalysisFailure as exc:
                        if not (
                            exc.retryable and attempt == 1 and cost_per_call is not None
                        ):
                            reason = exc.code
                            break
                    else:
                        for row, result in zip(part, results, strict=True):
                            if result.status == "analyzed" and valid_evidence(
                                row, result
                            ):
                                accepted.append((row, result))
                            else:
                                reason = reason or (
                                    "NEEDS_REVIEW"
                                    if result.status == "needs_review"
                                    else "INVALID_EVIDENCE"
                                )
                        break
                if reason and reason not in {"NEEDS_REVIEW", "INVALID_EVIDENCE"}:
                    break

    return {
        "status": "completed"
        if len(accepted) == len(reviews)
        else ("partial" if accepted else "failed"),
        "error_code": reason,
        "attempt_count": job["attempt_count"],
        "analyzed": [
            {"internal_id": row["internal_id"], "suspicious": result.suspicious}
            for row, result in accepted
        ],
        "groups": build_groups(accepted),
    }
