-- Additive and idempotent. Existing documents are deliberately not backfilled.
CREATE TABLE IF NOT EXISTS document_fulltexts (
    document_id BIGINT PRIMARY KEY REFERENCES project_documents(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    markdown TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    completeness TEXT NOT NULL CHECK (completeness IN ('complete', 'partial', 'unknown')),
    tool TEXT NOT NULL,
    notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_ranges JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
