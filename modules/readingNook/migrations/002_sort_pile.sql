-- Books found on an e-reader, waiting for "read it / reading it / up next / not mine".
-- Kept apart from books, so nothing counts until it has been sorted.
CREATE TABLE sort_pile (
    id        INTEGER PRIMARY KEY,
    title     TEXT NOT NULL,
    author    TEXT NOT NULL DEFAULT '',
    published INTEGER,
    pages     INTEGER,
    ol_key    TEXT,
    cover     TEXT,
    spine     TEXT NOT NULL,
    ink       TEXT NOT NULL,
    accent    TEXT NOT NULL,
    loaded    TEXT,                 -- day the file was copied to the e-reader
    opened    TEXT,                 -- day it was last opened there, when known
    answer    TEXT CHECK (answer IN ('finished', 'reading', 'want', 'skip')),   -- NULL = not sorted yet
    book_id   INTEGER REFERENCES books (id),
    made_book INTEGER NOT NULL DEFAULT 0,       -- 1 = sorting created book_id (0 = it was already there)
    UNIQUE (title, author)
);
