-- mcpGateway schema v1. Timestamps are local ISO-8601 strings.

CREATE TABLE clients (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    owner         TEXT,                          -- household member
    key_hash      TEXT UNIQUE,                   -- sha256 of the client key (key shown once at pairing)
    key_prefix    TEXT,                          -- first chars, for display
    default_level TEXT NOT NULL DEFAULT 'read',  -- applies to modules without an explicit grant
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    created_by    TEXT,
    last_seen     TEXT,
    last_ip       TEXT
);

CREATE TABLE grants (
    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    module    TEXT NOT NULL,
    level     TEXT NOT NULL,                     -- none / read / write / protected
    PRIMARY KEY (client_id, module)
);

CREATE TABLE pairing_codes (
    id            INTEGER PRIMARY KEY,
    code_hash     TEXT NOT NULL UNIQUE,
    client_name   TEXT,
    owner         TEXT,
    default_level TEXT NOT NULL DEFAULT 'read',
    created_by    TEXT,
    created_at    TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    used_at       TEXT,
    client_id     INTEGER
);

CREATE TABLE approvals (
    id          INTEGER PRIMARY KEY,
    client_id   INTEGER NOT NULL,
    client_name TEXT NOT NULL,
    module      TEXT NOT NULL,
    tool        TEXT NOT NULL,
    args        TEXT NOT NULL,                   -- JSON
    status      TEXT NOT NULL DEFAULT 'pending', -- pending / executed / failed / denied / expired
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    decided_by  TEXT,
    decided_at  TEXT,
    result      TEXT,                            -- JSON
    error       TEXT
);
CREATE INDEX idx_approvals_status ON approvals (status, id);

CREATE TABLE calls (
    id          INTEGER PRIMARY KEY,
    ts          TEXT NOT NULL,
    client_id   INTEGER,
    client_name TEXT,
    tool        TEXT NOT NULL,
    tier        TEXT,
    status      TEXT NOT NULL,                   -- ok / error / denied / pending
    ms          INTEGER,
    error       TEXT
);
CREATE INDEX idx_calls_ts ON calls (ts);
