ALTER TABLE review_batches ADD COLUMN seller_session text;
ALTER TABLE review_batches ADD COLUMN confirmation_key uuid;
ALTER TABLE review_batches ADD COLUMN content_digest text;
ALTER TABLE review_batches ADD CONSTRAINT review_batches_confirmation_unique
    UNIQUE (seller_session, confirmation_key);

ALTER TABLE analysis_runs ADD COLUMN started_at timestamptz;
ALTER TABLE batch_reviews ADD COLUMN analyzed boolean NOT NULL DEFAULT false;
