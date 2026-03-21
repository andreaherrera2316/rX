-- Max Brain — SQLite schema
-- Applied automatically on startup by MaxMemory.__init__()
-- Adding a column: ALTER TABLE ... ADD COLUMN ... (SQLite supports this)

CREATE TABLE IF NOT EXISTS speakers (
    id          INTEGER PRIMARY KEY,
    name        TEXT    UNIQUE NOT NULL,
    enrolled_at TEXT    NOT NULL    -- ISO 8601 UTC timestamp
);

CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY,
    timestamp   TEXT    NOT NULL,   -- ISO 8601 UTC
    speaker_id  INTEGER REFERENCES speakers(id),
    role        TEXT    NOT NULL,   -- 'user' | 'max'
    text        TEXT    NOT NULL,
    language    TEXT                -- BCP 47 code: en, es, fr, etc.
);

CREATE INDEX IF NOT EXISTS idx_conversations_time ON conversations(timestamp);

CREATE TABLE IF NOT EXISTS facts (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS preferences (
    speaker_id  INTEGER NOT NULL REFERENCES speakers(id),
    key         TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    PRIMARY KEY (speaker_id, key)
);

CREATE TABLE IF NOT EXISTS spatial_maps (
    id          INTEGER PRIMARY KEY,
    captured_at TEXT    NOT NULL,
    location    TEXT,               -- free-text description ("living room")
    data        TEXT    NOT NULL    -- JSON blob from Air Scout scan
);
