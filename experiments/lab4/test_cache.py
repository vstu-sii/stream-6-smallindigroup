"""Cache isolation and invalidation are necessary for safe cross-attempt reuse."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ml.models.extraction_cache import ExtractionCache  # noqa: E402


def test_scope_and_version_invalidation(tmp_path):
    c = ExtractionCache(tmp_path / "cache.db")
    review = {"text": "same text", "review_id": "r1"}
    key = c.key(
        "worker-a", "batch-1", review, {"model": "pinned", "prompt": "v2", "tool": "v1"}
    )
    c.put(key, '{"problems":[]}')
    assert c.get(key) == '{"problems":[]}'
    assert (
        c.get(
            c.key(
                "worker-b",
                "batch-1",
                review,
                {"model": "pinned", "prompt": "v2", "tool": "v1"},
            )
        )
        is None
    )
    assert (
        c.get(
            c.key(
                "worker-a",
                "batch-2",
                review,
                {"model": "pinned", "prompt": "v2", "tool": "v1"},
            )
        )
        is None
    )
    assert (
        c.get(
            c.key(
                "worker-a",
                "batch-1",
                review,
                {"model": "pinned", "prompt": "v3", "tool": "v1"},
            )
        )
        is None
    )
    assert (
        c.get(
            c.key(
                "worker-a",
                "batch-1",
                {"text": "changed", "review_id": "r1"},
                {"model": "pinned", "prompt": "v2", "tool": "v1"},
            )
        )
        is None
    )


def test_ttl_and_private_file(tmp_path):
    c = ExtractionCache(tmp_path / "cache.db", ttl=0.001)
    c.put("key", "raw")
    time.sleep(0.005)
    assert c.get("key") is None
    assert c.path.stat().st_mode & 0o777 == 0o600
