"""What the person wrote in the sessions of one repository, on Claude Code and on OpenCode.

The one reader that lets conversation text out of a transcript: each new turn of the person, with the
end of the answer before it, for the align step that looks for what keeps coming back (spec 3126).
`digest` cannot serve it: its parser builds a model per command and drops the answers on purpose.

Everything else stays out: subagents, runs a program started, another repository, the session still
running, what was read before, and turns older than the window. What is left out is counted by reason,
never guessed. The text is cleaned whole and cut last, so no cut leaves half a secret behind.

Both stores are undocumented. One that cannot be read says why in `Reading.why`, and the other goes
on. A prompt typed while Claude Code works is an `attachment` record there."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from quenching.common.git import _git
from quenching.common.identity import current_session
from quenching.common.leak_patterns import GENERIC_PATTERNS
from quenching.session.commands.cache import _host, _tables, opencode_db
from quenching.session.commands.cost import parse_instant
from quenching.session.parse import blocks, classify_user_turn
from quenching.session.spec_sessions import _SHARED_PROJECTS
from quenching.session.transcript import agent_files, project_dirs, projects_root, ran_here
from quenching.session.worktrees import list_worktrees, same_repository

CLAUDE, OPENCODE = "claude", "opencode"
WINDOW_MS = 30 * 24 * 3600 * 1000
RECENT_MS = 10 * 60 * 1000
PERSON_CHARS, ANSWER_CHARS = 1500, 400
# The hosts a person types in. OpenCode on the Claude provider and the SDKs write the same files.
PERSON_HOSTS = frozenset(("cli", "claude-desktop", "claude-vscode"))
REDACTED = "[redacted]"

_PASTED = re.compile(r"<(/?)(file|pasted_content|system-reminder)(?=[\s>])[^>]*>", re.IGNORECASE)
_FENCED = re.compile(r"(`{3,}|~{3,}).*?(?:\1[`~]*|\Z)", re.DOTALL)
_PRIVATE_KEY = re.compile(GENERIC_PATTERNS["private-key"].pattern
                          + r".*?(?:-----END [^\n-]*-----|\Z)", re.DOTALL)
_DIGITS = re.compile(r"\d(?:[\W_]*\d){8,}")


class Turn(NamedTuple):
    """One sentence of the person. `sessions` are the keys (`<harness>:<id>`) of every session that
    holds it, since a fork copies it: the mark of each moves past `at` (milliseconds)."""
    harness: str
    sessions: tuple[str, ...]
    at: int
    person: str
    answer_end: str


@dataclass
class Reading:
    """One harness: its new turns oldest first, what was left out by reason, or why it is unread."""
    harness: str
    turns: list[Turn] = field(default_factory=list)
    sessions_out: Counter = field(default_factory=Counter)
    turns_out: Counter = field(default_factory=Counter)
    why: str | None = None


class _Said(NamedTuple):
    """A turn as its store holds it, before anything is removed."""
    session: str
    at: int
    text: str
    answer: str


# --- what leaves -------------------------------------------------------------------------------- #

def _visible(text: str) -> str:
    """Without invisible characters, which split a token in two halves, and lone surrogates."""
    return "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Cs"))


def without_pasted(text: str) -> str:
    """Without the blocks a harness marks as pasted, and fenced code. One that never closes goes to
    the end of the text, and a block inside another goes with it."""
    kept, depth, last, name = [], 0, 0, ""
    for tag in _PASTED.finditer(text):
        closes, this = bool(tag[1]), tag[2].lower()
        if not depth and not closes:
            kept.append(text[last:tag.start()])
            name, depth = this, 1
        elif depth and this == name:
            depth += -1 if closes else 1
            last = tag.end()
    if not depth:
        kept.append(text[last:])
    return _FENCED.sub("\n", "\n".join(kept))


def redact(text: str) -> str:
    """`text` with `[redacted]` for each leak pattern, e-mail and run of 9 digits or more."""
    from quenching.specs.parse.fields import redact_email    # `session` needs `specs` only here
    text = _PRIVATE_KEY.sub(REDACTED, text)
    for pattern in GENERIC_PATTERNS.values():
        text = pattern.sub(REDACTED, text)
    return _DIGITS.sub(REDACTED, redact_email(text).replace("<e-mail>", REDACTED))


def _turns(harness: str, said: Iterable[_Said], marks: dict, since: int, out: Counter) -> list[Turn]:
    """The new turns of one harness, oldest first. A fork copies turns with their time and text, so
    equal ones are one, and one copy at or behind its session's mark means it was read."""
    groups: dict[tuple[int, str], list[_Said]] = {}
    for one in said:
        groups.setdefault((one.at, one.text), []).append(one)
    turns = []
    for (at, text), copies in sorted(groups.items()):
        keys = tuple(sorted({f"{harness}:{one.session}" for one in copies}))
        out["copy"] += len(keys) - 1
        if any(at <= marks.get(key, -1) for key in keys):
            out["read"] += 1
            continue
        if at < since:
            out["older"] += 1
            continue
        person = redact(without_pasted(_visible(text))).strip()
        if not person:
            out["pasted"] += 1
            continue
        answer = redact(_visible(copies[0].answer)).strip()
        turns.append(Turn(harness, keys, at, person[:PERSON_CHARS], answer[-ANSWER_CHARS:]))
    out += Counter()        # a reason that left nothing out is not reported
    return turns


# --- Claude Code -------------------------------------------------------------------------------- #

def _millis(stamp) -> int | None:
    when = parse_instant(stamp)
    return round(when.timestamp() * 1000) if when else None


def _typed(record: dict) -> str | None:
    """What the person typed in one record, or None: a notice, an injection or a tool result."""
    if any(record.get(flag) for flag in ("isMeta", "isSidechain", "isCompactSummary")):
        return None
    kind = record.get("type")
    if kind == "attachment":
        inner = record.get("attachment")
        if not (isinstance(inner, dict) and inner.get("type") == "queued_command"
                and inner.get("commandMode") == "prompt") or inner.get("isMeta"):
            return None
        content = inner.get("prompt")
    elif kind == "user" and isinstance(record.get("message"), dict):
        content = record["message"].get("content")
    else:
        return None
    parts = blocks({"message": {"content": content}})
    if any(b.get("type") == "tool_result" for b in parts):
        return None
    text = content if isinstance(content, str) else "\n".join(
        b["text"] for b in parts if b.get("type") == "text" and isinstance(b.get("text"), str))
    # A paste may come first; a reminder the harness wrote may too, and what follows it is its own.
    judged = text if text.lstrip().startswith("<system-reminder") else without_pasted(text)
    return text if classify_user_turn(judged) == "interjection" else None


def _claude_said(path: Path, out: Counter) -> Iterator[_Said]:
    answer = ""
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                record = None
            if not isinstance(record, dict):
                out["unreadable"] += 1
                continue
            if record.get("type") == "assistant":
                if not record.get("isSidechain") and isinstance(record.get("message"), dict):
                    texts = [b["text"] for b in blocks(record)
                             if b.get("type") == "text" and isinstance(b.get("text"), str)]
                    answer = next((t for t in reversed(texts) if t.strip()), answer)
                continue
            text = _typed(record)
            if text is None:
                continue
            at = _millis(record.get("timestamp"))
            if at is None:
                out["unreadable"] += 1
            else:
                yield _Said(path.stem, at, text, answer)
            answer = ""


def read_claude(cwd: Path, marks: dict, now: int, running: str | None = None) -> Reading:
    """The turns of the sessions under the folder of each live worktree, confirmed by the directory
    each session recorded. The folder of a checkout that moved or went is not guessed by its name."""
    reading = Reading(CLAUDE)
    root = projects_root()
    if not root.is_dir():
        reading.why = "no Claude Code transcripts on this machine"
        return reading
    folders = project_dirs(root)
    places = [row["path"] for row in list_worktrees(os.fspath(cwd))] or [cwd]
    found = list(dict.fromkeys(folder for place in places for folder in folders(place)))
    if not found:
        reading.why = "no Claude Code transcript folder of this repository"
        return reading
    newest: dict[str, tuple[float, Path]] = {}
    for path in (file for folder in found for file in folder.glob("*.jsonl")):
        written = path.stat().st_mtime
        if path.name not in newest or written > newest[path.name][0]:
            newest[path.name] = (written, path)
    out, said = reading.sessions_out, []
    for written, path in newest.values():
        if not ran_here(path, cwd):
            out["other-repository"] += 1
        elif _host(path) not in PERSON_HOSTS:
            out["unattended"] += 1
        elif path.stem == running or written * 1000 > now - RECENT_MS:
            out["running"] += 1
        else:
            said.extend(_claude_said(path, reading.turns_out))
    out["subagent"] += sum(len(agent_files(sub)) for folder in found for sub in folder.glob("*/subagents"))
    out += Counter()
    reading.turns = _turns(CLAUDE, said, marks, now - WINDOW_MS, reading.turns_out)
    return reading


# --- OpenCode ----------------------------------------------------------------------------------- #

class _Session(NamedTuple):
    id: str
    parent: str | None
    project: str | None
    directory: str | None
    metadata: str | None
    created: int
    updated: int


def _object(raw) -> dict | None:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _own_projects(sessions: list[_Session], cwd: Path) -> tuple[set, str | None, dict]:
    """The project ids this repository's sessions carry, the one a session with no directory may
    have, and `directory -> whether it is of this repository`, None when it is gone.

    An id is the root commit, or depends on the remote, so another clone may share it. That is why a
    directory that exists is asked, and one that is gone counts only under the newest id, never when
    that is a root commit: a removed private copy would have the same one."""
    here: dict = {}
    for where in {s.directory for s in sessions}:
        gone = not where or not os.path.isdir(where)
        here[where] = None if gone else same_repository(where, cwd)
    own = [s for s in sessions if here[s.directory] and s.project not in _SHARED_PROJECTS]
    newest = max(own, key=lambda s: s.created).project if own else None
    roots = _git(os.fspath(cwd), "rev-list", "--max-parents=0", "--all").split() if own else []
    return {s.project for s in own}, newest if roots and newest not in roots else None, here


def _root_of(sid: str | None, sessions: dict[str, _Session]) -> str | None:
    """The session that `sid` descends from: a subagent asks on behalf of its root."""
    seen = set()
    while sid in sessions and sessions[sid].parent and sid not in seen:
        seen.add(sid)
        sid = sessions[sid].parent
    return sid


def _answer_before(db: sqlite3.Connection, tables: set, sid: str, after: int, seq: int) -> str:
    """The last text of the answers between two turns. A message in flight has it in its parts."""
    for mid, raw in db.execute(
            "SELECT id, data FROM session_message WHERE session_id = ? AND type = 'assistant' "
            "AND seq > ? AND seq < ? ORDER BY seq DESC", (sid, after, seq)):
        content = (_object(raw) or {}).get("content")
        if not content and "session_part" in tables:
            content = [_object(part) for (part,) in db.execute(
                "SELECT data FROM session_part WHERE message_id = ? AND session_id = ? "
                "ORDER BY ordinal", (mid, sid))]
        for block in reversed(content if isinstance(content, list) else []):
            text = block.get("text") if isinstance(block, dict) and block.get("type") == "text" else None
            if isinstance(text, str) and text.strip():
                return text
    return ""


def _opencode_said(db: sqlite3.Connection, tables: set, sid: str, since: int, out: Counter
                   ) -> Iterator[_Said]:
    after = -1
    for seq, raw in db.execute("SELECT seq, data FROM session_message WHERE session_id = ? "
                               "AND type = 'user' ORDER BY seq", (sid,)).fetchall():
        data = _object(raw) or {}
        text, when = data.get("text"), data.get("time")
        at = when.get("created") if isinstance(when, dict) else None
        if not isinstance(text, str) or not isinstance(at, (int, float)):
            out["unreadable"] += 1
        elif text.strip():
            answer = _answer_before(db, tables, sid, after, seq) if at >= since else ""
            yield _Said(sid, int(at), text, answer)
        after = seq


def read_opencode(cwd: Path, marks: dict, now: int, running: str | None = None,
                  explicit_db: str | None = None) -> Reading:
    """The turns of the root sessions of this repository, chosen by OpenCode's project id: most of
    them ran in a checkout path that no longer exists."""
    reading = Reading(OPENCODE)
    path = opencode_db(explicit_db)
    if not path.is_file():
        reading.why = "no OpenCode database on this machine"
        return reading
    out, said = reading.sessions_out, []
    try:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            tables = _tables(db)
            rows = [_Session(*row) for row in db.execute(
                "SELECT id, parent_id, project_id, directory, metadata, time_created, time_updated "
                "FROM session_v2")]
            projects, newest, here = _own_projects(rows, cwd)
            root = _root_of(running, {row.id: row for row in rows})
            for row in rows:
                if row.project not in projects:
                    continue
                own = here[row.directory]
                if row.parent:
                    out["subagent"] += 1
                elif (_object(row.metadata) or {}).get("sessionOrigin"):
                    out["unattended"] += 1
                elif own is False or (own is None and row.project != newest):
                    out["other-repository"] += 1
                elif row.id == root or row.updated > now - RECENT_MS:
                    out["running"] += 1
                elif row.updated < now - WINDOW_MS:
                    out["older"] += 1       # none of its turns is in the window: not opened
                else:
                    said.extend(_opencode_said(db, tables, row.id, now - WINDOW_MS, reading.turns_out))
        finally:
            db.close()
    except (sqlite3.Error, TypeError) as error:
        return Reading(OPENCODE, why=f"the OpenCode database has a schema this reader does not know: {error}")
    out += Counter()
    reading.turns = _turns(OPENCODE, said, marks, now - WINDOW_MS, reading.turns_out)
    return reading


def read(cwd: Path, marks: dict | None = None, session: str | None = None, now: int | None = None,
         explicit_db: str | None = None) -> list[Reading]:
    """Both harnesses. `marks` is `{"<harness>:<id>": time of the last turn read}` and `session` the
    running one, else the one the environment names."""
    marks = marks or {}
    now = int(time.time() * 1000) if now is None else now
    running = current_session(session)
    return [read_claude(cwd, marks, now, running), read_opencode(cwd, marks, now, running, explicit_db)]
