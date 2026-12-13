from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, HTTPException, Response
from psycopg.rows import dict_row

app = FastAPI(title="Reviews Analyzer storage")


def connect():
    return psycopg.connect(connect_timeout=3, row_factory=dict_row)


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT analyzed FROM batch_reviews LIMIT 1")
    return {"status": "ok"}


@app.post("/internal/batches", status_code=201)
def confirm(data: dict, x_seller_session: str = Header()):
    with connect() as db:
        batch = db.execute(
            """
            INSERT INTO review_batches (seller_session, confirmation_key, content_digest)
            VALUES (%s, %s, %s)
            ON CONFLICT (seller_session, confirmation_key) DO NOTHING
            RETURNING id
            """,
            (x_seller_session, UUID(data["confirmation_key"]), data["digest"]),
        ).fetchone()
        if batch is None:
            batch = db.execute(
                """
                SELECT id, content_digest FROM review_batches
                WHERE seller_session=%s AND confirmation_key=%s
                """,
                (x_seller_session, data["confirmation_key"]),
            ).fetchone()
            if batch["content_digest"] != data["digest"]:
                raise HTTPException(409, "Файл изменился. Проверьте его заново.")
        else:
            # Lock reviews in a stable order when two uploads share several review IDs.
            for record in sorted(
                data["reviews"], key=lambda row: (row["platform"], row["review_id"])
            ):
                store_review(db, batch["id"], record)
    return {"batch_id": str(batch["id"])}


def store_review(db, batch_id, record):
    platform, product, external_id = (
        record[k] for k in ("platform", "product_id", "review_id")
    )
    db.execute(
        "INSERT INTO products (platform, external_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (platform, product),
    )
    saved = db.execute(
        """
        INSERT INTO reviews (platform, product_external_id, external_id)
        VALUES (%s, %s, %s) ON CONFLICT (platform, external_id) DO NOTHING
        RETURNING id, product_external_id
        """,
        (platform, product, external_id),
    ).fetchone()
    if saved is None:
        saved = db.execute(
            "SELECT id, product_external_id FROM reviews WHERE platform=%s AND external_id=%s",
            (platform, external_id),
        ).fetchone()
    if saved["product_external_id"] != product:
        raise HTTPException(
            409, f"Отзыв {external_id} уже сохранён для другого товара."
        )
    db.execute(
        """
        INSERT INTO batch_reviews
            (batch_id, review_id, platform, product_external_id, rating, body, published_on)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            batch_id,
            saved["id"],
            platform,
            product,
            record["rating"],
            record["text"],
            record["date"],
        ),
    )


def batch_status(db, batch_id, owner):
    state = db.execute(
        """
        SELECT COALESCE(a.status, 'confirmed') AS status, a.error_code,
               (SELECT count(*) FROM batch_reviews WHERE batch_id=b.id) AS accepted,
               (SELECT count(*) FROM batch_reviews WHERE batch_id=b.id AND analyzed) AS analyzed
        FROM review_batches b LEFT JOIN analysis_runs a ON a.batch_id=b.id
        WHERE b.id=%s AND b.seller_session=%s
        """,
        (batch_id, owner),
    ).fetchone()
    if state is None:
        raise HTTPException(404, "Пакет не найден.")
    state["batch_id"] = str(batch_id)
    state["unanalyzed"] = state["accepted"] - state["analyzed"]
    return state


@app.get("/internal/batches/{batch_id}")
def status(batch_id: int, x_seller_session: str = Header()):
    with connect() as db:
        return batch_status(db, batch_id, x_seller_session)


@app.post("/internal/batches/{batch_id}/start", status_code=202)
def start(batch_id: int, x_seller_session: str = Header()):
    with connect() as db:
        batch_status(db, batch_id, x_seller_session)
        db.execute(
            "INSERT INTO analysis_runs (batch_id) VALUES (%s) ON CONFLICT (batch_id) DO NOTHING",
            (batch_id,),
        )
        return batch_status(db, batch_id, x_seller_session)


@app.get("/internal/batches/{batch_id}/report")
def report(batch_id: int, x_seller_session: str = Header()):
    with connect() as db:
        state = batch_status(db, batch_id, x_seller_session)
        if state["status"] not in {"completed", "partial"}:
            raise HTTPException(409, state["status"])
        return assemble_report(db, batch_id, state)


def assemble_report(db, batch_id, state):
    products = {}
    for row in db.execute(
        """
        SELECT platform, product_external_id AS product_id, count(*) AS review_count,
               count(*) FILTER (WHERE suspicious) AS flagged_review_count
        FROM batch_reviews WHERE batch_id=%s GROUP BY 1, 2 ORDER BY 1, 2
        """,
        (batch_id,),
    ):
        products[row["platform"], row["product_id"]] = {**row, "groups": []}
    for row in db.execute(
        """
        SELECT r.platform, r.product_external_id AS product_id, r.external_id AS review_id, br.body AS source_text
        FROM batch_reviews br JOIN reviews r ON r.id=br.review_id
        WHERE br.batch_id=%s AND br.suspicious ORDER BY r.external_id
        """,
        (batch_id,),
    ):
        products[row.pop("platform"), row.pop("product_id")].setdefault(
            "flagged_reviews", []
        ).append(row)

    evidence = {}
    for row in db.execute(
        """
        SELECT e.group_id, r.external_id AS review_id, e.excerpt AS text,
               e.start_offset AS start, e.end_offset AS end, br.body AS source_text
        FROM problem_evidence e JOIN reviews r ON r.id=e.review_id
        JOIN batch_reviews br ON br.batch_id=e.batch_id AND br.review_id=e.review_id
        WHERE e.batch_id=%s ORDER BY r.external_id, e.start_offset
        """,
        (batch_id,),
    ):
        evidence.setdefault(row.pop("group_id"), []).append(row)

    top = []
    for group in db.execute(
        """
        SELECT id, platform, product_external_id AS product_id,
               problem_code AS code, title, severity, owner, recommendation
        FROM problem_groups WHERE batch_id=%s ORDER BY priority
        """,
        (batch_id,),
    ):
        platform, product_id = group.pop("platform"), group.pop("product_id")
        product = products[platform, product_id]
        quotes = evidence[group.pop("id")]
        count = len({quote["review_id"] for quote in quotes})
        product["groups"].append(
            {
                **group,
                "review_count": count,
                "review_share": count / product["review_count"],
                "evidence": quotes,
            }
        )
        top.append([platform, product_id, group["code"]])
    return {
        "batch_id": str(batch_id),
        "incomplete": state["status"] == "partial",
        "analyzed": state["analyzed"],
        "unanalyzed": state["unanalyzed"],
        "error_code": state["error_code"],
        "top": top,
        "products": list(products.values()),
    }


@app.post("/internal/jobs/claim")
def claim():
    with connect() as db:
        db.execute("""
            UPDATE analysis_runs SET status='failed', error_code='WORKER_TIMEOUT', lease_until=NULL
            WHERE status='running' AND lease_until < now()
        """)
        run = db.execute("""
            UPDATE analysis_runs SET status='running', started_at=now(),
                lease_until=now() + interval '210 seconds', attempt_count=attempt_count + 1
            WHERE id=(SELECT id FROM analysis_runs WHERE status='queued'
                      ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id, batch_id, attempt_count
        """).fetchone()
        if run is None:
            return Response(status_code=204)
        run["reviews"] = db.execute(
            """
            SELECT r.platform, r.external_id AS review_id, br.product_external_id AS product_id,
                   br.rating, br.body AS text, r.id AS internal_id
            FROM batch_reviews br JOIN reviews r ON r.id=br.review_id
            WHERE br.batch_id=%s ORDER BY r.id
            """,
            (run["batch_id"],),
        ).fetchall()
    return run


@app.put("/internal/jobs/{run_id}/result")
def finish(run_id: int, result: dict):
    with connect() as db:
        run = db.execute(
            """
            UPDATE analysis_runs SET status=%s, lease_until=NULL, error_code=%s
            WHERE id=%s AND status='running' AND attempt_count=%s AND lease_until >= now()
            RETURNING batch_id
            """,
            (result["status"], result["error_code"], run_id, result["attempt_count"]),
        ).fetchone()
        if run is None:
            raise HTTPException(409, "Срок обработки задания истёк.")
        batch_id = run["batch_id"]
        for outcome in result["analyzed"]:
            db.execute(
                "UPDATE batch_reviews SET analyzed=true, suspicious=%s WHERE batch_id=%s AND review_id=%s",
                (outcome["suspicious"], batch_id, outcome["internal_id"]),
            )
        for rank, group in enumerate(result["groups"], 1):
            persist_group(db, run_id, batch_id, rank, group)
    return {"status": "saved"}


def persist_group(db, run_id, batch_id, rank, group):
    platform, product = group["platform"], group["product_id"]
    row = db.execute(
        """
        INSERT INTO problem_groups (
            run_id, batch_id, platform, product_external_id, problem_code,
            title, severity, priority, owner, recommendation
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (
            run_id,
            batch_id,
            platform,
            product,
            group["code"],
            group["title"],
            group["severity"],
            rank,
            group["owner"],
            group["recommendation"],
        ),
    ).fetchone()
    for quote in group["evidence"]:
        db.execute(
            """
            INSERT INTO problem_evidence
                (group_id, review_id, batch_id, platform, product_external_id, start_offset, end_offset, excerpt)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                row["id"],
                quote["internal_id"],
                batch_id,
                platform,
                product,
                quote["start"],
                quote["end"],
                quote["text"],
            ),
        )
