-- Install once in the PostgreSQL database selected for Context Engine.
-- This schema is separate from Alice's canonical conversation transcript.

CREATE SCHEMA IF NOT EXISTS alice_context;

CREATE TABLE IF NOT EXISTS alice_context.checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    start_sequence BIGINT NOT NULL CHECK (start_sequence >= 0),
    end_sequence BIGINT NOT NULL CHECK (end_sequence >= start_sequence),
    content TEXT NOT NULL CHECK (btrim(content) <> ''),
    format_version INTEGER NOT NULL CHECK (format_version >= 1),
    created_at TIMESTAMPTZ NOT NULL,
    validated BOOLEAN NOT NULL CHECK (validated = TRUE)
);

CREATE INDEX IF NOT EXISTS checkpoints_conversation_range_idx
    ON alice_context.checkpoints (conversation_id, end_sequence DESC);

CREATE TABLE IF NOT EXISTS alice_context.checkpoint_heads (
    conversation_id TEXT PRIMARY KEY,
    checkpoint_id TEXT NULL
        REFERENCES alice_context.checkpoints (checkpoint_id)
        ON DELETE RESTRICT
);
