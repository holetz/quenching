"""A local index of the findings that left the open ones, for the search of a repeat (spec 3289).

`finding-new` compares a finding with every one the registry ever held, and reading ten thousand
texts takes seconds. This SQLite file holds, per blob, what `findings.similar` compares: the title,
the long words, the places, the `about` and the key. It answers which blobs MAY match; the caller
reads those and judges them by the same rule, so a wrong answer needs a wrong row and a row is never
changed: a blob is immutable and a file of another version is built again.

It sits in the git directory: never in the store, never merged, shared by the worktrees. Every
failure is a `sqlite3.Error` or an `OSError`, and the caller then reads every text."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from collections.abc import Callable, Iterable

from quenching.specs import elements, findings

_WAIT_S = 2.0               # for another process that writes; past it, every text is read
_TABLES = """
CREATE TABLE print (value TEXT);
CREATE TABLE held (n INTEGER PRIMARY KEY, blob TEXT UNIQUE, bad INTEGER, title TEXT, key TEXT,
                   flow TEXT, code TEXT, words INTEGER);
CREATE INDEX held_title ON held (title);
CREATE TABLE word (word TEXT, n INTEGER, PRIMARY KEY (word, n)) WITHOUT ROWID;
CREATE TABLE place (path TEXT, line INTEGER, n INTEGER, PRIMARY KEY (path, line, n)) WITHOUT ROWID;
"""


def _fingerprint() -> str:
    """The code that makes a row, as it was loaded: a change in it drops the file."""
    digest = hashlib.sha256(_TABLES.encode())
    for module in (findings, elements):
        with open(module.__file__, "rb") as handle:
            digest.update(handle.read())
    return digest.hexdigest()


class FindingIndex:
    def __init__(self, path: str) -> None:
        self._db = sqlite3.connect(path, timeout=_WAIT_S, isolation_level=None)
        try:
            self._db.execute("PRAGMA synchronous=OFF")      # derived: a lost write is built again
            self._version = _fingerprint()
        except BaseException:
            self._db.close()
            raise

    def __enter__(self) -> "FindingIndex":
        return self

    def __exit__(self, *_) -> None:
        self._db.close()

    def _current(self) -> bool:
        tables = {name for name, in self._db.execute("SELECT name FROM sqlite_master")}
        return "print" in tables and self._db.execute(
            "SELECT value FROM print").fetchone() == (self._version,)

    def fill(self, blobs: Iterable[str], read: Callable[[list[str]], dict[str, dict | None]]) -> None:
        """Make the index hold exactly `blobs`. `read` gives the finding of each missing one, None
        for one nobody can read."""
        wanted = set(blobs)
        if self._current() and {b for b, in self._db.execute("SELECT blob FROM held")} == wanted:
            return
        self._db.execute("BEGIN IMMEDIATE")
        try:
            if not self._current():
                for name, in self._db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    self._db.execute(f'DROP TABLE "{name}"')
                for statement in _TABLES.split(";"):
                    self._db.execute(statement)
                self._db.execute("INSERT INTO print VALUES (?)", (self._version,))
            held = dict(self._db.execute("SELECT blob, n FROM held"))
            gone = [(n,) for blob, n in held.items() if blob not in wanted]
            if gone:
                self._db.execute("CREATE TEMP TABLE gone (n INTEGER PRIMARY KEY)")
                self._db.executemany("INSERT INTO gone VALUES (?)", gone)
                for table in ("word", "place", "held"):
                    self._db.execute(f"DELETE FROM {table} WHERE n IN (SELECT n FROM temp.gone)")
                self._db.execute("DROP TABLE temp.gone")
            missing = sorted(wanted - held.keys())
            if missing:
                self._add(read(missing), 1 + max(held.values(), default=0))
            self._db.execute("COMMIT")
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def _add(self, found: dict[str, dict | None], first: int) -> None:
        rows, words, places = [], [], []
        for n, (blob, finding) in enumerate(sorted(found.items()), first):
            if finding is None:
                rows.append((n, blob, 1, None, None, None, None, 0))
                continue
            marks = findings.marks(finding)
            rows.append((n, blob, 0, marks["title"], marks["key"], marks["flow"], marks["code"],
                         len(marks["words"])))
            words += [(word, n) for word in marks["words"]]
            places += [(path, line, n) for path, line in marks["places"]]
        self._db.executemany("INSERT INTO held VALUES (?,?,?,?,?,?,?,?)", rows)
        self._db.executemany("INSERT INTO word VALUES (?,?)", sorted(words))
        self._db.executemany("INSERT OR IGNORE INTO place VALUES (?,?,?)", places)

    def unreadable(self) -> set[str]:
        return {blob for blob, in self._db.execute("SELECT blob FROM held WHERE bad")}

    def near(self, item: dict) -> set[str]:
        """The blobs that may be `item` again: every one `findings.similar` names, and the ones
        with its key."""
        marks = findings.marks(item)
        found = {blob for blob, in self._db.execute(
            "SELECT blob FROM held WHERE title = ? OR key = ? OR (code = ? AND flow IS ?)",
            (marks["title"], marks["key"], marks["code"], marks["flow"]))}
        for path, line in marks["places"]:
            found.update(blob for blob, in self._db.execute(
                "SELECT blob FROM place JOIN held USING (n) WHERE path = ? AND line BETWEEN ? AND ?",
                (path, line - findings.NEAR_LINES, line + findings.NEAR_LINES)))
        shared: dict[int, int] = {}
        for word in marks["words"]:
            for n, in self._db.execute("SELECT n FROM word WHERE word = ?", (word,)):
                shared[n] = shared.get(n, 0) + 1
        mine = len(marks["words"])
        for n, both in shared.items():
            # Of two sets, what both hold over all they hold is at most this for the larger one.
            if both >= findings.SAME_WORDS * mine:
                found.update(blob for blob, in self._db.execute(
                    "SELECT blob FROM held WHERE n = ? AND ? >= ? * words",
                    (n, both, findings.SAME_WORDS)))
        return found
