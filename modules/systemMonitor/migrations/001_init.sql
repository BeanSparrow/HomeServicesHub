-- systemMonitor schema v1. Timestamps are local ISO-8601 strings (container TZ).
CREATE TABLE samples (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    name       TEXT NOT NULL,          -- container name, e.g. hsh-network-network-1
    project    TEXT NOT NULL,          -- compose project, e.g. hsh-network
    service    TEXT NOT NULL,          -- compose service, e.g. network
    state      TEXT NOT NULL,          -- running | exited | restarting | paused | created | dead
    health     TEXT,                   -- healthy | unhealthy | starting | NULL (no healthcheck)
    cpu_pct    REAL,                   -- % of the whole machine; NULL when not running
    mem_bytes  INTEGER,
    mem_limit  INTEGER,
    restarts   INTEGER NOT NULL DEFAULT 0,
    exit_code  INTEGER
);
CREATE INDEX samples_name_ts ON samples (name, ts);
CREATE INDEX samples_ts ON samples (ts);
