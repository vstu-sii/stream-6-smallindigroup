from pathlib import Path

import psycopg

SQL_DIR = Path("/app/sql")


def migrate(sql_dir=SQL_DIR):
    with psycopg.connect(connect_timeout=5) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(48302911)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        # A Lab 2 volume can already contain the baseline without the migration ledger.
        if not conn.execute("SELECT to_regclass('public.analysis_runs')").fetchone()[0]:
            baseline = (sql_dir / "schema.sql").read_text(encoding="utf-8").strip()
            conn.execute(baseline.removeprefix("BEGIN;").removesuffix("COMMIT;"))
        conn.execute(
            "INSERT INTO schema_migrations (version) VALUES ('001') ON CONFLICT DO NOTHING"
        )
        for path in sorted(sql_dir.glob("[0-9][0-9][0-9]_*.sql")):
            version = path.name.split("_", 1)[0]
            if conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version=%s", (version,)
            ).fetchone():
                continue
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations (version) VALUES (%s)", (version,)
            )


if __name__ == "__main__":
    migrate()
