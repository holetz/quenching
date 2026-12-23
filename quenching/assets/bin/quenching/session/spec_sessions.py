"""Which spec a session worked on, for both harnesses, inside one repository.

What the session recorded beats what it was told. The strong evidence is a call that works one
spec: its build claim (`claim_acquire`), its worktree (`worktree_acquire`/`worktree_add` with
`spec=`) or one of its tasks (`specs_write(verb="task")`). One spec there is the answer; two or more
leave the session unmeasured, its time never split. Without any, three signals are read: its title
(`Build spec <id>`), its first request (`Spec: <id>`, else `plan/<id>`) and, on Claude Code, the
branches it ran on; signals that disagree leave the session with no spec. A child session with
neither takes its parent's. A verifier is not a builder: it and its children have no spec. Only ids
leave this module, never a title, a prompt or a call."""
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
# The calls that are evidence: (tool, verb) -> the argument that names the spec.
_EVIDENCE = {("specs_external", "claim_acquire"): "claim_id", ("git_write", "worktree_acquire"): "spec",
             ("git_write", "worktree_add"): "spec", ("specs_write", "task"): "spec"}
_TOOLS = "|".join(sorted({tool for tool, _ in _EVIDENCE}))
# One such call inside a Code Mode script, whatever name the script gave the namespace.
_SCRIPT_CALL = re.compile(rf"\b({_TOOLS})(?![\w])[\"'\]]*\s*\(\s*\{{([^{{}}]*)\}}")
_VERB_ARG = re.compile(r"\bverb[\"']?\s*:\s*[\"'](\w+)[\"']")
_ID_ARG = {name: re.compile(rf"\b{name}[\"']?\s*:\s*[\"']?#?(\d+)\b")
           for name in set(_EVIDENCE.values())}
# The same three on the CLI, for a session with no server. Only a command in command position: the
# same words inside a quoted string or a search are not a call.
_CQ = r"(?:^|&&|;)[ \t]*(?:python3?[ \t]+)?(?:[^\s\"';|&]*/)?cq(?:\.cmd)?[ \t]+(?:--root[ \t]+\S+[ \t]+)?"
_SHELL = tuple(re.compile(_CQ + tail, re.MULTILINE) for tail in (
    r"specs[ \t]+claim[ \t]+acquire[ \t]+(\d+)\b",
    r"git[ \t]+worktree[ \t]+(?:acquire|add)\b[^\n;&|]*?--spec[ \t=]+(\d+)\b",
    r"specs[ \t]+task[ \t]+(?:--spec[ \t=]+)?(\d+)\b"))
_SHELL_TOOLS = ("bash", "shell", "powershell")
VERIFIER = "spec-verifier"
# A call aimed at a temporary directory works a fixture's specs, whose ids are not this store's.
_FIXTURE = re.compile(r"(?:\bcd[ \t]+|--root[ =]|-C[ \t]+|\broot[\"']?[ \t]*[:=][ \t]*)[\"']?(?:/tmp/|\$\(mktemp)")
# Spares parsing every other call's line: the substrings are cheap, the pattern narrows them.
_WORDS = ("claim", "worktree", "task")
_MAYBE_EVIDENCE = re.compile(r"claim.{0,3}acquire|worktree.{0,3}(?:acquire|add)|specs task|task\\?[\"']")


def title_ids(title) -> set:
    found = TITLE_RE.match(title) if isinstance(title, str) else None
    return {found[1]} if found else set()


def request_ids(text) -> set:
    """What the first request declares: a `Spec:` line wins over the branches it merely mentions."""
    if not isinstance(text, str):
        return set()
    return set(DECLARED_RE.findall(text)) or set(BRANCHED_RE.findall(text))


def call_ids(name, args) -> set:
    """The specs one tool call is evidence of: a direct `<pillar>_<class>` call, a Code Mode script
    or a `cq` command."""
    if not isinstance(args, dict) or str(args.get("root") or "").startswith("/tmp/") or any(
            isinstance(text, str) and _FIXTURE.search(text) for text in (args.get("command"), args.get("code"))):
        return set()
    bare = (name or "").rpartition("__")[2].removeprefix("quenching_").lower()
    if bare in _SHELL_TOOLS:
        command = args.get("command")
        if not isinstance(command, str) or "<<" in command:     # a heredoc's lines are not commands
            return set()
        return {found for pattern in _SHELL for found in pattern.findall(command)}
    if key := _EVIDENCE.get((bare, args.get("verb"))):
        value = str(args.get(key) or "").lstrip("#")
        return {value} if value.isdigit() else set()
    found: set = set()
    if isinstance(code := args.get("code"), str):
        for tool, body in _SCRIPT_CALL.findall(code):
            verb = _VERB_ARG.search(body)
            key = verb and _EVIDENCE.get((tool, verb[1]))
            if key and (value := _ID_ARG[key].search(body)):
                found.add(value[1])
    return found


def is_verifier(agent) -> bool:
    return isinstance(agent, str) and agent.rsplit(":", 1)[-1].removeprefix("quenching-") == VERIFIER


def decide(evidence: set, *signals: set) -> str | None:
    """The evidence, when there is any, else what the signals name."""
    return attribute(set(evidence)) if evidence else attribute(*signals)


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


def _opencode_evidence(db: sqlite3.Connection, tables: set) -> dict:
    """session id -> the specs its calls are evidence of; a call that errored is none."""
    queries = []
    maybe = "({0} LIKE '%claim%' OR {0} LIKE '%worktree%' OR {0} LIKE '%task%')"    # spares decoding
    pick = ("json_extract({0}, '$.name'), json_extract({0}, '$.state.input'), "
            "json_extract({0}, '$.state.status')")
    if "session_part" in tables:
        queries.append(f"SELECT session_id, {pick.format('data')} FROM session_part "
                       f"WHERE {maybe.format('data')} AND json_extract(data, '$.type') = 'tool'")
    if "session_message" in tables:
        queries.append(
            f"SELECT m.session_id, {pick.format('block.value')} FROM session_message AS m, "
            "json_each(CASE WHEN json_type(m.data, '$.content') = 'array' THEN "
            "json_extract(m.data, '$.content') ELSE '[]' END) AS block "
            f"WHERE m.type = 'assistant' AND {maybe.format('m.data')} AND json_extract(block.value, '$.type') = 'tool'")
    found: dict = {}
    for query in queries:
        for sid, name, raw, status in db.execute(query):    # noqa: S608 — fixed text
            if status == "error" or not raw:
                continue
            try:
                args = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if ids := call_ids(name, args):
                found.setdefault(sid, set()).update(ids)
    return found


def opencode_specs(db: sqlite3.Connection, tables: set, parents: dict) -> dict:
    """session id -> spec id of an OpenCode store; `parents` is session id -> parent id."""
    titles: dict = {}
    verifiers: set = set()
    for table in ("session", "session_v2"):
        if table in tables and "title" in _columns(db, table):
            titles.update(db.execute(f"SELECT id, title FROM {table}"))  # noqa: S608 — fixed names
        if table in tables and "agent" in _columns(db, table):
            verifiers.update(sid for sid, agent in db.execute(f"SELECT id, agent FROM {table}")  # noqa: S608
                             if is_verifier(agent))
    prompts: dict = {}
    if "session_message" in tables:
        query = ("SELECT session_id, json_extract(data, '$.text') FROM session_message "
                 "WHERE type = 'user' ORDER BY session_id, seq")
        for sid, text in db.execute(query):
            prompts.setdefault(sid, text)
    evidence = _opencode_evidence(db, tables)
    own = {sid: "" if sid in verifiers else
           decide(evidence.get(sid, set()), title_ids(titles.get(sid)), request_ids(prompts.get(sid)))
           for sid in parents}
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


def _claude_calls(line: str, calls: dict, failed: set) -> None:
    try:
        content = json.loads(line)["message"]["content"]
    except (ValueError, KeyError, TypeError):
        return
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use" and (ids := call_ids(block.get("name"), block.get("input"))):
            calls[block.get("id")] = ids
        elif block.get("type") == "tool_result" and block.get("is_error"):
            failed.add(block.get("tool_use_id"))


def _claude_signal(path: Path) -> str | None:
    title = request = None
    branches: set = set()
    calls: dict = {}            # tool_use id -> the specs it is evidence of
    failed: set = set()
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh):
                if found := _BRANCH_FIELD.search(line):
                    name = found[1]
                    spec = branch_spec(name)
                    branches.update([spec] if spec else BRANCHED_RE.findall(name))
                if (calls and '"is_error"' in line) or (
                        '"tool_use"' in line and any(w in line for w in _WORDS) and _MAYBE_EVIDENCE.search(line)):
                    _claude_calls(line, calls, failed)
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
    evidence = set().union(*(ids for use, ids in calls.items() if use not in failed))
    return decide(evidence, title_ids(title), request_ids(request), branches)


def claude_spec(path: Path) -> str:
    """The spec a Claude Code transcript worked on, a subagent's falling back to its session's."""
    found = _claude_signal(path)
    if found is None and path.parent.name == "subagents":
        return claude_spec(path.parent.parent.with_suffix(".jsonl"))
    return found or ""
