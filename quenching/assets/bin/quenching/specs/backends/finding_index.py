"""A local index of the findings that left the open ones, for the search of a repeat (spec 3289).

`finding-new` compares a finding with every one the registry ever held, and reading ten thousand
texts takes seconds. This SQLite file holds, per blob, what `findings.similar` compares: the title,
the long words, the places, the `about` and the key. It answers which blobs MAY match; the caller
reads those and judges them by the same rule, so a wrong answer needs a wrong row and a row is never
changed: a blob is immutable and a file of another version is built again.

It sits in the git directory: never in the store, never merged, shared by the worktrees. One call is
one transaction: the index is made to hold exactly the blobs of the caller's view, checked, and
asked, so a process with another view cannot take a row away in between. A file that is damaged, or
that misses rows it should hold, is built again. A failure that a new file does not mend is a
`sqlite3.Error` or an `OSError`, and the caller then reads every text."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from collections.abc import Callable

from quenching.specs import elements, findings

_WAIT_S = 2.0               # for another process that writes; past it, every text is read
_TABLES = """
CREATE TABLE print (value TEXT);
CREATE TABLE held (n INTEGER PRIMARY KEY, blob TEXT UNIQUE, bad INTEGER, title TEXT, key TEXT,
                   flow TEXT, code TEXT, words INTEGER, places INTEGER);
CREATE TABLE word (word TEXT, n INTEGER, PRIMARY KEY (word, n)) WITHOUT ROWID;
CREATE TABLE place (path TEXT, line INTEGER, n INTEGER, PRIMARY KEY (path, line, n)) WITHOUT ROWID;
"""


def _fingerprint() -> str:
    """The code that makes and reads a row, this file included: a change in it drops the index."""
    digest = hashlib.sha256()
    for path in (__file__, findings.__file__, elements.__file__):
        with open(path, "rb") as handle:
            digest.update(handle.read())
    return digest.hexdigest()


# A long-running `cq mcp` outlives edits: a later read of the disk would vouch for code it never loaded.
_VERSION = _fingerprint()


def search(path: str, blobs: set[str], read: Callable[[list[str]], dict[str, str | None]],
           item: dict) -> set[str]:
    """Of `blobs`, the ones that may be `item` again and the ones nobody can read. `read` gives the
    text of each blob asked for. A damaged file is removed and built again, once."""
    try:
        return _asked(path, blobs, read, item)
    except sqlite3.Error as failure:
        if not _damaged(failure):
            raise
    for name in (path, path + "-journal"):
        if os.path.exists(name):
            os.remove(name)
    return _asked(path, blobs, read, item)


def _damaged(failure: sqlite3.Error) -> bool:
    """Whether a new file mends it. A lock, a full disk or a folder nobody can write is an
    `OperationalError` too, and none of them says so."""
    return not isinstance(failure, sqlite3.OperationalError) \
        or str(failure).startswith(("no such ", "malformed", "table ", "index "))


def _asked(path: str, blobs: set[str], read, item: dict) -> set[str]:
    db = sqlite3.connect(path, timeout=_WAIT_S, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=OFF")        # derived: a lost write is built again
        db.execute("BEGIN")
        if not _holds(db, blobs):
            db.execute("ROLLBACK")
            db.execute("BEGIN IMMEDIATE")
            if not _holds(db, blobs):
                _fill(db, blobs, read)
        found = _near(db, item)
        db.execute("COMMIT")
        return found
    finally:
        db.close()                                  # an open transaction is rolled back


def _current(db: sqlite3.Connection) -> bool:
    tables = {name for name, in db.execute("SELECT name FROM sqlite_master")}
    return "print" in tables and db.execute("SELECT value FROM print").fetchone() == (_VERSION,)


def _whole(db: sqlite3.Connection) -> bool:
    """Whether the rows each finding says it has are there."""
    said = db.execute("SELECT coalesce(sum(words), 0), coalesce(sum(places), 0) FROM held").fetchone()
    return said == db.execute("SELECT (SELECT count(*) FROM word), "
                              "(SELECT count(*) FROM place)").fetchone()


def _holds(db: sqlite3.Connection, blobs: set[str]) -> bool:
    return _current(db) and {b for b, in db.execute("SELECT blob FROM held")} == blobs \
        and _whole(db)


def _fill(db: sqlite3.Connection, blobs: set[str], read) -> None:
    """Make the index hold exactly `blobs`; from nothing when it is of another version or misses
    rows."""
    if not _current(db) or not _whole(db):
        for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            db.execute(f'DROP TABLE "{name}"')
        for statement in _TABLES.split(";"):
            db.execute(statement)
        db.execute("INSERT INTO print VALUES (?)", (_VERSION,))
    held = dict(db.execute("SELECT blob, n FROM held"))
    gone = [(n,) for blob, n in held.items() if blob not in blobs]
    if gone:
        db.execute("CREATE TEMP TABLE gone (n INTEGER PRIMARY KEY)")
        db.executemany("INSERT INTO gone VALUES (?)", gone)
        for table in ("word", "place", "held"):
            db.execute(f"DELETE FROM {table} WHERE n IN (SELECT n FROM temp.gone)")
        db.execute("DROP TABLE temp.gone")
    missing = sorted(blobs - held.keys())
    if missing:
        _add(db, read(missing), 1 + max(held.values(), default=0))


def _add(db: sqlite3.Connection, texts: dict[str, str | None], first: int) -> None:
    rows, words, places = [], [], []
    for n, (blob, text) in enumerate(sorted(texts.items()), first):
        finding = elements.parse(text, blob)
        if finding is None or not findings.readable(finding, True):
            rows.append((n, blob, 1, None, None, None, None, 0, 0))
            continue
        marks = findings.marks(finding)
        where = set(marks["places"])
        rows.append((n, blob, 0, marks["title"], marks["key"], marks["flow"], marks["code"],
                     len(marks["words"]), len(where)))
        words += [(word, n) for word in marks["words"]]
        places += [(path, line, n) for path, line in where]
    db.executemany("INSERT INTO held VALUES (?,?,?,?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO word VALUES (?,?)", sorted(words))
    db.executemany("INSERT INTO place VALUES (?,?,?)", places)


def _near(db: sqlite3.Connection, item: dict) -> set[str]:
    """The blobs nobody can read and the ones that may be `item` again: every one
    `findings.similar` names, and the ones with its key."""
    marks = findings.marks(item)
    found = {blob for blob, in db.execute(
        "SELECT blob FROM held WHERE bad OR title = ? OR key = ? OR (code = ? AND flow IS ?)",
        (marks["title"], marks["key"], marks["code"], marks["flow"]))}
    for path, line in marks["places"]:
        found.update(blob for blob, in db.execute(
            "SELECT blob FROM place JOIN held USING (n) WHERE path = ? AND line BETWEEN ? AND ?",
            (path, line - findings.NEAR_LINES, line + findings.NEAR_LINES)))
    shared: dict[int, int] = {}
    for word in marks["words"]:
        for n, in db.execute("SELECT n FROM word WHERE word = ?", (word,)):
            shared[n] = shared.get(n, 0) + 1
    mine = len(marks["words"])
    for n, both in shared.items():
        # Of two sets, what both hold over all they hold is at most this for the larger one.
        if both >= findings.SAME_WORDS * mine:
            found.update(blob for blob, in db.execute(
                "SELECT blob FROM held WHERE n = ? AND ? >= ? * words",
                (n, both, findings.SAME_WORDS)))
    return found
