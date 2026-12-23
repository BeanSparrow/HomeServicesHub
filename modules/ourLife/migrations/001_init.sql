-- People are copied from the hub at sign-in, so old pages keep their names even if a member is removed there.
CREATE TABLE people (
    id    INTEGER PRIMARY KEY,           -- the hub's user id
    name  TEXT NOT NULL,
    color TEXT NOT NULL
);

-- One page per person per day.
CREATE TABLE pages (
    id             INTEGER PRIMARY KEY,
    person_id      INTEGER NOT NULL REFERENCES people (id),
    day            TEXT NOT NULL,        -- YYYY-MM-DD, the day the page is about
    text           TEXT NOT NULL DEFAULT '',
    seed           INTEGER NOT NULL DEFAULT 1,   -- photo arrangement; shuffling adds one
    version        INTEGER NOT NULL DEFAULT 0,   -- goes up with every text save, to catch two devices editing at once
    saved_at       TEXT,                 -- first saved; the week until it locks runs from here. NULL = still empty
    updated_at     TEXT,
    reopened_until TEXT,                 -- set from the Admin page
    UNIQUE (person_id, day)
);
CREATE INDEX idx_pages_day ON pages (day);

CREATE TABLE photos (
    id         INTEGER PRIMARY KEY,
    page_id    INTEGER NOT NULL REFERENCES pages (id),
    caption    TEXT NOT NULL DEFAULT '',
    file       TEXT NOT NULL UNIQUE,     -- original, relative to the photos folder; the copies are named after it
    kind       TEXT NOT NULL,            -- JPEG, PNG, WEBP or HEIF
    w          INTEGER NOT NULL,         -- as displayed (after rotation)
    h          INTEGER NOT NULL,
    taken      TEXT,                     -- YYYY-MM-DDTHH:MM:SS from the camera, when known
    bytes      INTEGER NOT NULL,         -- original plus copies
    added_at   TEXT NOT NULL,
    deleted_at TEXT                      -- removed photos can be put back for 30 days
);
CREATE INDEX idx_photos_page ON photos (page_id);

CREATE TABLE stars (
    day TEXT PRIMARY KEY
);

CREATE TABLE yearbooks (
    year           INTEGER PRIMARY KEY,
    cover_photo_id INTEGER REFERENCES photos (id)
);

CREATE TABLE closing_notes (
    year       INTEGER NOT NULL,
    person_id  INTEGER NOT NULL REFERENCES people (id),
    text       TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (year, person_id)
);
