-- networkMonitor schema v1. Timestamps are local ISO-8601 strings (container TZ).

-- ---------- devices ----------
CREATE TABLE devices (
    mac          TEXT PRIMARY KEY,          -- aa:bb:cc:dd:ee:ff
    name         TEXT,                      -- user-set friendly name
    owner        TEXT,                      -- household member name (future presence)
    type         TEXT,                      -- user-set or seeded from client_type
    known        INTEGER NOT NULL DEFAULT 0,
    notes        TEXT,
    vendor       TEXT,
    private_mac  INTEGER NOT NULL DEFAULT 0,
    hostname     TEXT,                      -- as reported by the Deco
    client_type  TEXT,                      -- Deco: phone / pc / other
    last_ip      TEXT,
    band         TEXT,                      -- 2g / 5g / 6g / wired
    network      TEXT,                      -- main / guest / iot
    online       INTEGER NOT NULL DEFAULT 0,
    down_rate    INTEGER,                   -- raw Deco value, units unconfirmed (likely KB/s)
    up_rate      INTEGER,
    last_source  TEXT,                      -- deco / arp / ping
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);

CREATE TABLE device_events (
    id     INTEGER PRIMARY KEY,
    ts     TEXT NOT NULL,
    mac    TEXT NOT NULL,
    event  TEXT NOT NULL,                   -- new / online / offline / ip_change
    detail TEXT
);
CREATE INDEX idx_device_events_mac_ts ON device_events (mac, ts);
CREATE INDEX idx_device_events_ts ON device_events (ts);

CREATE TABLE usage_hourly (
    mac       TEXT NOT NULL,
    hour      TEXT NOT NULL,                -- YYYY-MM-DDTHH
    samples   INTEGER NOT NULL DEFAULT 0,
    sum_down  INTEGER NOT NULL DEFAULT 0,
    sum_up    INTEGER NOT NULL DEFAULT 0,
    max_down  INTEGER NOT NULL DEFAULT 0,
    max_up    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (mac, hour)
);

-- ---------- mesh nodes ----------
CREATE TABLE nodes (
    mac            TEXT PRIMARY KEY,
    name           TEXT,
    model          TEXT,
    role           TEXT,                    -- master / slave
    ip             TEXT,
    fw             TEXT,
    hw             TEXT,
    parent_mac     TEXT,
    backhaul_bands TEXT,                    -- e.g. "2g,5g"
    status         TEXT,                    -- Deco group_status
    inet_status    TEXT,
    level_2g       INTEGER,                 -- backhaul bars
    level_5g       INTEGER,
    online         INTEGER NOT NULL DEFAULT 1,
    first_seen     TEXT NOT NULL,
    last_seen      TEXT NOT NULL
);

CREATE TABLE node_samples (
    id          INTEGER PRIMARY KEY,
    ts          TEXT NOT NULL,
    mac         TEXT NOT NULL,
    status      TEXT,
    inet_status TEXT,
    level_2g    INTEGER,
    level_5g    INTEGER
);
CREATE INDEX idx_node_samples_ts ON node_samples (ts);

CREATE TABLE node_events (
    id     INTEGER PRIMARY KEY,
    ts     TEXT NOT NULL,
    mac    TEXT NOT NULL,
    event  TEXT NOT NULL,                   -- new / offline / online / status / inet / fw_change
    detail TEXT
);
CREATE INDEX idx_node_events_ts ON node_events (ts);

-- ---------- Wi-Fi / Deco health ----------
CREATE TABLE wifi_state (                   -- written on change only; NULL = unknown
    id       INTEGER PRIMARY KEY,
    ts       TEXT NOT NULL,
    host_2g  INTEGER,
    host_5g  INTEGER,
    guest_2g INTEGER,
    guest_5g INTEGER,
    iot      INTEGER
);

CREATE TABLE deco_health (
    ts  TEXT NOT NULL,
    cpu REAL,
    mem REAL
);
CREATE INDEX idx_deco_health_ts ON deco_health (ts);

-- ---------- internet ----------
CREATE TABLE internet_checks (
    ts       TEXT NOT NULL,
    gw_ms    REAL,                          -- NULL = gateway unreachable
    gw_loss  REAL,
    ext_ms   REAL,                          -- avg RTT of reachable external targets
    ext_loss REAL,                          -- avg loss across external targets (0..1)
    dns_ms   REAL,                          -- NULL = DNS lookup failed
    up       INTEGER NOT NULL
);
CREATE INDEX idx_internet_checks_ts ON internet_checks (ts);

CREATE TABLE outages (
    id         INTEGER PRIMARY KEY,
    start      TEXT NOT NULL,
    end        TEXT,                        -- NULL while ongoing
    duration_s INTEGER,
    cause      TEXT                         -- upstream / local
);

CREATE TABLE speedtests (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    requested_by TEXT,
    status       TEXT NOT NULL,             -- ok / failed
    down_mbps    REAL,
    up_mbps      REAL,
    ping_ms      REAL,
    jitter_ms    REAL,
    server       TEXT,
    isp          TEXT,
    result_url   TEXT,
    error        TEXT
);

-- ---------- collector plumbing ----------
CREATE TABLE commands (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    type         TEXT NOT NULL,             -- speedtest / reboot
    args         TEXT,
    requested_by TEXT,
    status       TEXT NOT NULL DEFAULT 'queued',  -- queued / running / done / failed
    result       TEXT,
    started_at   TEXT,
    finished_at  TEXT
);
CREATE INDEX idx_commands_status ON commands (status, id);

CREATE TABLE collector_status (
    job                  TEXT PRIMARY KEY,
    last_run             TEXT,
    last_ok              TEXT,
    last_error           TEXT,
    duration_ms          INTEGER,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    runs                 INTEGER NOT NULL DEFAULT 0,
    failures             INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE kv (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL
);

-- ---------- daily summaries (kept indefinitely) ----------
CREATE TABLE internet_daily (
    day            TEXT PRIMARY KEY,
    checks         INTEGER,
    uptime_pct     REAL,
    avg_ms         REAL,
    p95_ms         REAL,
    outages        INTEGER,
    outage_minutes REAL
);

CREATE TABLE device_daily (
    mac            TEXT NOT NULL,
    day            TEXT NOT NULL,
    online_minutes REAL,
    PRIMARY KEY (mac, day)
);

CREATE TABLE node_daily (
    mac           TEXT NOT NULL,
    day           TEXT NOT NULL,
    samples       INTEGER,
    connected_pct REAL,
    avg_level_2g  REAL,
    avg_level_5g  REAL,
    PRIMARY KEY (mac, day)
);
