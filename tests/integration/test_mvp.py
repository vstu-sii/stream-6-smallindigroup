import csv
import io
import json
import os
import time
import uuid
from pathlib import Path

import httpx
import pytest

BASE = os.getenv("MVP_TEST_URL")
pytestmark = pytest.mark.skipif(
    not BASE, reason="Set MVP_TEST_URL to the fixture Compose stack"
)
GOLDEN = Path(__file__).resolve().parents[2] / "docs" / "quality" / "golden-dataset"
TERMINAL = {"completed", "partial", "failed"}
PATH = "/api/v1/batches"


def read_jsonl(path):
    return {
        row["id"]: row
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
        for row in [json.loads(line)]
    }


def csv_bytes(reviews):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(
        stream,
        fieldnames=["platform", "review_id", "product_id", "rating", "text", "date"],
    )
    writer.writeheader()
    writer.writerows(reviews)
    return stream.getvalue().encode("utf-8")


def check(response, status):
    assert response.status_code == status, response.text
    return response.json()


def confirm_and_start(client, reviews):
    raw = csv_bytes(reviews)
    preview = check(client.post(PATH + "/validate", content=raw), 200)
    assert preview["accepted"] == len(reviews)
    headers = {"X-Confirmation-Key": str(uuid.uuid4())}
    confirmed = check(client.post(PATH, content=raw, headers=headers), 201)
    assert check(client.post(PATH, content=raw, headers=headers), 201) == confirmed
    path = PATH + "/" + confirmed["batch_id"]
    assert check(client.get(path), 200)["status"] == "confirmed"
    check(client.get(path + "/report"), 409)
    with httpx.Client(base_url=BASE, trust_env=False) as other:
        check(other.get(path), 401)
        check(other.post(PATH + "/validate", content=raw), 200)
        check(other.get(path), 404)
    check(client.post(path + "/start"), 202)
    check(client.post(path + "/start"), 202)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        data = check(client.get(path), 200)
        if data["status"] in TERMINAL:
            return path, data
        time.sleep(0.1)
    pytest.fail("Worker did not complete the run")


@pytest.mark.parametrize("case", ["gb-01", "gb-03", "gb-05"])
def test_golden_reports(case):
    records = read_jsonl(GOLDEN / "golden-v2.0.jsonl")
    fixture = read_jsonl(GOLDEN / "batches-v2.0.jsonl")[case]
    original = [records[key]["input"] for key in fixture["reviews"]]
    with httpx.Client(base_url=BASE, trust_env=False) as client:
        path, state = confirm_and_start(client, original)
        assert state["status"] == "completed", state
        report = check(client.get(path + "/report"), 200)
        assert report == check(client.get(path + "/report"), 200)
        assert report["analyzed"] == len(original) and not report["incomplete"]
    groups = {
        (product["platform"], product["product_id"], group["code"]): (product, group)
        for product in report["products"]
        for group in product["groups"]
    }
    expected = fixture["expected"]
    assert len(groups) == len(expected["groups"])
    if case == "gb-01":
        assert report["top"] == expected["top"]
    for spec in expected["groups"]:
        key = (spec["platform"], spec["product_id"], spec["code"])
        product, group = groups[key]
        assert group["severity"] == spec["severity"]
        assert group["owner"] == spec["owner"]
        assert group["review_count"] == len(spec["members"])
        assert group["review_share"] == len(spec["members"]) / product["review_count"]
        for member in spec["members"]:
            record = records[member]
            matching = [
                quote
                for quote in group["evidence"]
                if quote["review_id"] == record["input"]["review_id"]
            ]
            expected_evidence = next(
                p["evidence"]
                for p in record["expected"]["problems"]
                if p["code"] == spec["code"]
            )
            assert {quote["text"] for quote in matching} == set(
                expected_evidence.split(" ... ")
            )
            for quote in matching:
                assert (
                    quote["source_text"][quote["start"] : quote["end"]] == quote["text"]
                )
    flagged = {
        flag["review_id"]
        for product in report["products"]
        for flag in product.get("flagged_reviews", [])
    }
    assert flagged == {
        records[key]["input"]["review_id"] for key in expected["flagged"]
    }


def test_partial_report_keeps_the_accepted_denominator():
    records = read_jsonl(GOLDEN / "golden-v2.0.jsonl")
    known = records["gd-0014"]["input"]
    unknown = {
        **known,
        "review_id": "integration-needs-review",
        "text": "Отзыв для ручной проверки.",
    }
    with httpx.Client(base_url=BASE, trust_env=False) as client:
        path, state = confirm_and_start(client, [known, unknown])
        assert state["status"] == "partial", state
        report = check(client.get(path + "/report"), 200)
        assert report["incomplete"] and report["unanalyzed"] == 1
        assert report["products"][0]["groups"][0]["review_share"] == 0.5


def test_invalid_and_duplicate_rows_are_visible():
    original = read_jsonl(GOLDEN / "golden-v2.0.jsonl")["gd-0014"]["input"]
    invalid = {**original, "review_id": "integration-bad", "rating": 6, "text": ""}
    with httpx.Client(base_url=BASE, trust_env=False) as client:
        result = check(
            client.post(
                PATH + "/validate", content=csv_bytes([original, original, invalid])
            ),
            200,
        )
        assert result["accepted"] == 1
        assert [error["line"] for error in result["errors"]] == [3, 4]
        check(
            client.post(
                PATH,
                content=csv_bytes([invalid]),
                headers={"X-Confirmation-Key": str(uuid.uuid4())},
            ),
            422,
        )
