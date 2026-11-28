CREATE TABLE users (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    color      TEXT NOT NULL DEFAULT '#2f6f5e',
    pin_hash   TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE audit_log (
    id      INTEGER PRIMARY KEY,
    ts      TEXT NOT NULL,
    user    TEXT NOT NULL,
    module  TEXT NOT NULL,
    action  TEXT NOT NULL,
    detail  TEXT
);

CREATE INDEX idx_audit_ts ON audit_log (ts DESC);
