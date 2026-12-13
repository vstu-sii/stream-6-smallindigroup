"""Contract fixture for Delivery integration tests. Never used by the default stack."""

import json
from pathlib import Path

from fastapi import FastAPI, Header

app = FastAPI()
records = [
    json.loads(line)
    for line in Path("/golden/golden-v2.0.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
    if line
]
by_review = {
    (row["input"]["platform"], row["input"]["review_id"]): row for row in records
}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/internal/ai/reviews/analyze")
def analyze(data: dict, idempotency_key: str = Header()):
    return {
        "batch_id": data["batch_id"],
        "model_version": "test-fixture",
        "prompt_version": "test-fixture",
        "results": [review_result(review) for review in data["reviews"]],
    }


def review_result(review):
    source = by_review.get((review["platform"], review["review_id"]))
    result = {key: review[key] for key in ("platform", "product_id", "review_id")}
    if source is None or any(
        review[key] != source["input"][key] for key in ("product_id", "rating", "text")
    ):
        return {
            **result,
            "status": "needs_review",
            "review_reason": "AMBIGUOUS_ANALYSIS",
            "sentiment": "neutral",
            "problems": [],
            "suspicious": False,
            "has_instruction": False,
        }
    expected = source["expected"]
    problems = []
    for problem in expected["problems"]:
        evidence = []
        for excerpt in problem["evidence"].split(" ... "):
            start = review["text"].index(excerpt)
            evidence.append(
                {"text": excerpt, "start": start, "end": start + len(excerpt)}
            )
        problems.append(
            {
                **problem,
                "evidence": evidence,
                "suggested_action": "Проверить исходный отзыв.",
            }
        )
    return {
        **result,
        "status": "analyzed",
        "problems": problems,
        **{
            key: expected[key] for key in ("sentiment", "suspicious", "has_instruction")
        },
    }
