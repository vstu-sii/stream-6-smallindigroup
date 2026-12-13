"""Private TTL cache scoped by worker account, logical batch and immutable model/prompt/tool."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path


class ExtractionCache:
    def __init__(self, path, ttl=86400):
        self.path = Path(path)
        self.ttl = ttl
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS extraction (key TEXT PRIMARY KEY, expires REAL NOT NULL, raw TEXT NOT NULL)"
            )
            db.commit()
        self.path.chmod(0o600)

    @staticmethod
    def key(namespace, batch, review, version):
        payload = json.dumps(
            [namespace, batch, review, version],
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def get(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT raw FROM extraction WHERE key=? AND expires>?",
                (key, time.time()),
            ).fetchone()
        return row[0] if row else None

    def put(self, key, raw):
        # Caller must complete strict schema + evidence verification BEFORE this write.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM extraction WHERE expires<=?", (time.time(),))
            db.execute(
                "INSERT OR REPLACE INTO extraction VALUES (?,?,?)",
                (key, time.time() + self.ttl, raw),
            )
            db.execute(
                "DELETE FROM extraction WHERE key IN (SELECT key FROM extraction ORDER BY expires DESC LIMIT -1 OFFSET 1000)"
            )
            db.commit()
