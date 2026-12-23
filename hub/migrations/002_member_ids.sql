-- Never give a new member the id of a deleted one. Modules file things under a member's id
-- (Our Life files pages), so a reused id would hand them to somebody else.
BEGIN;
DROP TABLE IF EXISTS users_new;
CREATE TABLE users_new (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    color      TEXT NOT NULL DEFAULT '#2f6f5e',
    pin_hash   TEXT NOT NULL,
    created_at TEXT NOT NULL
);
INSERT INTO users_new (id, name, color, pin_hash, created_at) SELECT id, name, color, pin_hash, created_at FROM users ORDER BY id;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
COMMIT;
