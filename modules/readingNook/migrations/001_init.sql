CREATE TABLE books (
    id         INTEGER PRIMARY KEY,
    title      TEXT NOT NULL,
    author     TEXT NOT NULL DEFAULT '',
    published  INTEGER,                        -- year first published
    pages      INTEGER,
    ol_key     TEXT,                           -- Open Library work, e.g. OL29226517W
    status     TEXT NOT NULL DEFAULT 'want' CHECK (status IN ('want', 'reading', 'finished')),
    started    TEXT,                           -- YYYY, YYYY-MM or YYYY-MM-DD (as exact as remembered)
    finished   TEXT,                           -- same; NULL with status 'finished' = read, date unknown
    rating     REAL CHECK (rating IS NULL OR (rating >= 0.5 AND rating <= 5)),
    review     TEXT NOT NULL DEFAULT '',
    cover      TEXT,                           -- file name in /data/covers, NULL = drawn cover
    spine      TEXT NOT NULL,                  -- colours taken from the cover
    ink        TEXT NOT NULL,
    accent     TEXT NOT NULL,
    requested_at TEXT,                         -- asked for through Discord
    ready_at   TEXT,                           -- loaded onto the e-reader
    added_at   TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT                            -- set = removed from the shelf (kept, so it can be undone)
);

CREATE INDEX idx_books_shelf ON books (deleted_at, status);
