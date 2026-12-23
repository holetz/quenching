"""Which spec a session worked on, for both harnesses, inside one repository.

Three signals, read from the session itself: its title (`Build spec <id>`), its first request
(`Spec: <id>`, else `plan/<id>`) and, on Claude Code, the branches it ran on. Signals that disagree
leave the session with no spec; a child session with no signal of its own takes its parent's. Only
ids leave this module, never a title or a prompt."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from quenching.common.workref import branch_spec

TITLE_RE = re.compile(r"^\s*Build spec #?(\d+)\b")
DECLARED_RE = re.compile(r"\bSpec:\s*#?(\d+)\b")
BRANCHED_RE = re.compile(r"\bplan/(\d+)\b")
# The first request of a Claude Code transcript is looked for in this many records.
SPEC_SCAN = 60
_BRANCH_FIELD = re.compile(r'"gitBranch"\s*:\s*"([^"]+)"')
_SHARED_PROJECTS = (None, "", "global")     # OpenCode's bucket for directories outside git


def title_ids(title) -> set:
    found = TITLE_RE.match(title) if isinstance(title, str) else None
    return {found[1]} if found else set()


def request_ids(text) -> set:
    """What the first request declares: a `Spec:` line wins over the branches it merely mentions."""
    if not isinstance(text, str):
        return set()
    return set(DECLARED_RE.findall(text)) or set(BRANCHED_RE.findall(text))


def attribute(*signals: set) -> str | None:
    """The one spec the signals name; "" when they disagree, None when there is none."""
    found = set().union(*signals)
    if not found:
        return None
    return found.pop() if len(found) == 1 else ""


def inherit(own: dict, parents: dict) -> dict:
    """session -> spec ("" for none): a session with no signal of its own takes its parent's."""
    out = {}
    for sid in parents:
        seen, cur = set(), sid
        while cur in parents and cur not in seen and own.get(cur) is None:
            seen.add(cur)
            cur = parents[cur]
        out[sid] = own.get(cur) or ""
    return out


def _columns(db: sqlite3.Connection, table: str) -> set:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}  # noqa: S608 — fixed names


def opencode_specs(db: sqlite3.Connection, tables: set, parents: dict) -> dict:
    """session id -> spec id of an OpenCode store; `parents` is session id -> parent id."""
    titles: dict = {}
    for table in ("session", "session_v2"):
        if table in tables and "title" in _columns(db, table):
            titles.update(db.execute(f"SELECT id, title FROM {table}"))  # noqa: S608 — fixed names
    prompts: dict = {}
    if "session_message" in tables:
        query = ("SELECT session_id, json_extract(data, '$.text') FROM session_message "
                 "WHERE type = 'user' ORDER BY session_id, seq")
        for sid, text in db.execute(query):
            prompts.setdefault(sid, text)
    own = {sid: attribute(title_ids(titles.get(sid)), request_ids(prompts.get(sid))) for sid in parents}
    return inherit(own, parents)


def opencode_repository(db: sqlite3.Connection, tables: set, cwd: Path) -> set:
    """The ids of the sessions of `cwd`'s repository.

    A directory still on disk answers for itself; a removed worktree is recognised by the project id
    it shares with a session that does. A session outside any project follows its parent."""
    from quenching.session.worktrees import same_repository

    rows: dict = {}
    for table in ("session", "session_v2"):
        if table in tables:
            project = "project_id" if "project_id" in _columns(db, table) else "NULL"
            query = f"SELECT id, parent_id, directory, {project} FROM {table}"  # noqa: S608
            for sid, parent, directory, pid in db.execute(query):
                rows[sid] = (parent, directory, pid)
    here: dict = {}
    for _, directory, _ in rows.values():
        if directory not in here:
            here[directory] = bool(directory) and same_repository(directory, cwd)
    projects = {pid for _, directory, pid in rows.values()
                if here[directory] and pid not in _SHARED_PROJECTS}
    kept = set()
    for sid in rows:
        seen, cur = set(), sid
        while cur in rows and cur not in seen:
            seen.add(cur)
            parent, directory, pid = rows[cur]
            if here[directory] or pid in projects:
                kept.add(sid)
            elif pid in _SHARED_PROJECTS:
                cur = parent
                continue
            break
    return kept


def _claude_signal(path: Path) -> str | None:
    title = request = None
    branches: set = set()
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh):
                if found := _BRANCH_FIELD.search(line):
                    name = found[1]
                    spec = branch_spec(name)
                    branches.update([spec] if spec else BRANCHED_RE.findall(name))
                wanted = '"custom-title"' in line or (request is None and n < SPEC_SCAN)
                if not wanted:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if rec.get("type") == "custom-title":
                    title = rec.get("customTitle")
                elif request is None and rec.get("type") == "user" and not rec.get("isMeta"):
                    msg = rec.get("message")
                    content = msg.get("content") if isinstance(msg, dict) else None
                    if isinstance(content, list):
                        content = " ".join(str(b.get("text") or "") for b in content
                                           if isinstance(b, dict) and b.get("type") == "text")
                    request = content if isinstance(content, str) and content.strip() else None
    except OSError:
        return None
    return attribute(title_ids(title), request_ids(request), branches)


def claude_spec(path: Path) -> str:
    """The spec a Claude Code transcript worked on, a subagent's falling back to its session's."""
    found = _claude_signal(path)
    if found is None and path.parent.name == "subagents":
        return claude_spec(path.parent.parent.with_suffix(".jsonl"))
    return found or ""
