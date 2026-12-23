"""`agent-time` — the active time the agent spent building a spec, from this machine's sessions.

The measure is written to the `agentTime` record, session by session, so a measure from one
machine is added to what another stored and never erases it. A record with no `bySession` cannot
be added to: it is kept, unless `--replace` rewrites it from at least as many sessions as it
counted. A spec with no session here, or whose store cannot be read, gets no record and the reason,
never a zero. `--all` covers the concluded (archived) specs in one local write."""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from quenching.common.output import FINDINGS, OK
from quenching.session import active_time, spec_sessions
from quenching.session.commands import cache
from quenching.session.opencode_transcript import opencode_timeline
from quenching.session.transcript import claude_timeline, started_in
from quenching.session.worktrees import same_repository
from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.fields import set_frontmatter_record
from quenching.specs.parse.records import record_of

MEASURED = ("total", "elapsed", "sessions", "runtime")
COMPARED = (*MEASURED, "permissionWait", "bySession")
RUNTIMES = {"o": "opencode", "c": "claude"}


def _opencode(path: Path, root: Path) -> list:
    """`(spec, session, intervals, unseen)` of every attributed OpenCode session of this
    repository. The store says nothing about approvals, so any call of work leaves `unseen` true."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = cache._tables(db)
        if "session_message" not in tables:
            raise sqlite3.DatabaseError("no session_message table this reader knows")
        parents = {sid: row[0] for sid, row in cache._sessions(db, tables).items()}
        specs = spec_sessions.opencode_specs(db, tables, parents)
        found = []
        for sid in spec_sessions.opencode_repository(db, tables, root):
            if specs.get(sid):
                messages, tools = opencode_timeline(db, tables, sid)
                found.append((specs[sid], sid, active_time.active(messages, tools),
                              any(active_time.is_work(name) for name, _, _ in tools)))
        return found
    finally:
        db.close()


def _ran_in(where: str | None, root: Path, known: dict) -> bool:
    """A removed directory is judged by its nearest ancestor still on disk."""
    if where not in known:
        here = Path(where) if where else None
        while here is not None and not here.exists() and here != here.parent:
            here = here.parent
        known[where] = here is not None and same_repository(here, root)
    return known[where]


def _claude(root: Path) -> list:
    """`(spec, path, role, agent, intervals, unseen)` of every attributed Claude Code transcript."""
    files, _, _ = cache.claude_files(None)
    found, known = [], {}
    for role, agent, path in files:
        main = path if role == "main" else path.parent.parent.with_suffix(".jsonl")
        if not _ran_in(started_in(main if main.is_file() else path), root, known):
            continue
        if spec := spec_sessions.claude_spec(path):
            asked: list = []
            intervals = active_time.active(*claude_timeline(path, asked))
            found.append((spec, path, role, agent, intervals, any(map(active_time.is_work, asked))))
    return found


def measure(root: Path, database: Path) -> tuple[dict, dict]:
    """`(spec -> [(harness, session, intervals, unseen)], source -> why it could not be read)`.

    A session is named by what every machine holding a copy of it agrees on, never by a path."""
    unavailable: dict = {}
    opencode, claude = [], []
    try:
        if database.is_file():
            opencode = _opencode(database, root)
    except (sqlite3.Error, OSError) as exc:
        unavailable["opencode"] = str(exc)
    try:
        claude = _claude(root)
        if opencode and claude:
            # One harness running through the other writes both stores: count the session once.
            anomalies: list = []
            requests = cache.opencode_requests(database, None, anomalies)[0]
            for _, path, role, agent, _, _ in claude:
                requests += cache._claude_file(path, role, agent, anomalies)
            kept = {r.session for r in cache.dedupe(requests)[0] if r.harness == "claude"}
            mirrored = {r.session for r in requests if r.harness == "claude"} - kept
            claude = [row for row in claude if str(row[1]) not in mirrored]
    except (sqlite3.Error, OSError) as exc:
        unavailable["claude"] = str(exc)
    by_spec: dict = {}
    for spec, sid, intervals, unseen in opencode:
        by_spec.setdefault(spec, []).append(("opencode", sid, intervals, unseen))
    for spec, path, role, _, intervals, unseen in claude:
        name = path.stem if role == "main" else f"{path.parent.parent.name}/{path.stem}"
        by_spec.setdefault(spec, []).append(("claude", name, intervals, unseen))
    return by_spec, unavailable


def session_key(harness: str, session: str) -> str:
    """The opaque name of one session in the public store: a digest of its random id."""
    return hashlib.sha256(f"{harness}:{session}".encode()).hexdigest()[:12]


def entries(sessions: list) -> tuple[dict, set]:
    """`(key -> (seconds, elapsed seconds, runtime, unseen), every key seen)`.

    A session's elapsed seconds are those of its intervals no earlier session covered, so the
    entries of one machine add up to the clock they cover."""
    found, seen, covered = {}, set(), []
    keyed = [(sorted(i), session_key(h, s), h, unseen) for h, s, i, unseen in sessions]
    for intervals, key, harness, unseen in sorted(keyed):
        seen.add(key)
        if not intervals:
            continue
        before = sum(end - start for start, end in covered)
        covered = active_time.merge([*covered, *intervals])
        found[key] = (round(sum(end - start for start, end in intervals)),
                      round(sum(end - start for start, end in covered) - before),
                      harness[0], int(unseen))
    return found, seen


def stored_entries(old: dict) -> dict | None:
    """The entries of a stored record, or None when its `bySession` is absent or unreadable."""
    try:
        found = {}
        for item in str(old["bySession"]).split():
            key, seconds, elapsed, flags = item.split(":")
            found[key] = (int(seconds), int(elapsed), flags[0] if flags[0] in RUNTIMES else "",
                          int(flags[1]))
            if not found[key][2]:
                return None
        return found or None
    except (KeyError, ValueError, IndexError):
        return None


def record(found: dict) -> dict | None:
    """The record of one spec's entries, or None when they hold no measurable time."""
    total = round(sum(e[0] for e in found.values()) / 60, 1)
    if not total:
        return None
    return {"total": total, "elapsed": round(sum(e[1] for e in found.values()) / 60, 1),
            "sessions": len(found),
            "runtime": "+".join(sorted({RUNTIMES[e[2]] for e in found.values()})), "scope": "build",
            "date": datetime.now(timezone.utc).date().isoformat(),
            "permissionWait": "not-discounted" if any(e[3] for e in found.values()) else "none",
            "bySession": " ".join(f"{key}:{s}:{w}:{r}{u}"
                                  for key, (s, w, r, u) in sorted(found.items()))}


def combine(old: dict, sessions: list, replace: bool) -> tuple[str, dict | None]:
    """What this machine's sessions make of a stored record: `("write", record)`, `("kept", None)`,
    `("partial", None)` for a record without `bySession` they cannot safely rewrite, or
    `("none", None)` when there is neither a record nor measurable time."""
    local, seen = entries(sessions)
    if not old:
        new = record(local)
        return ("write", new) if new else ("none", None)
    stored = stored_entries(old)
    if stored is None:
        # Unreadable detail is never rewritten: whose sessions it holds is unknown.
        if "bySession" in old or not replace or not local:
            return "kept", None
        count = str(old.get("sessions", ""))
        if not count.isdigit() or len(local) < int(count):
            return "partial", None
        new = record(local)
    else:
        new = record({**{k: v for k, v in stored.items() if k not in seen}, **local}) if local else None
    if new is None or all(str(new[k]) == str(old.get(k)) for k in COMPARED):
        return "kept", None
    return "write", new


def cmd_agent_time(args, root: str, out: Emitter) -> int:
    spec = args.spec or args.spec_id
    if bool(spec) == args.all:
        return out.emit_err(args.json, {"code": "sp-agent-time-scope", "exit": 2,
                                        "message": "name one spec id or pass --all, not both"})
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    ids = [str(spec)] if spec else [str(row["id"]) for row in backend.list_specs(phase="archive")]
    infos = backend.read_specs(ids)
    if spec and not infos.get(str(spec)):
        return out.emit_err(args.json, {"code": "sp-unknown-id", "exit": 2, "id": spec,
                                        "message": f"no spec with id '{spec}'"})
    sessions, unavailable = measure(Path(root).resolve(), cache.opencode_db(args.opencode_db))
    measured, kept, partial, pending = [], [], [], []
    unmeasured: dict = {}
    for sid in ids:
        info = infos.get(sid)
        old = record_of(info, "agentTime") if info else {}
        what, new = (("none", None) if unavailable or not info
                     else combine(old, sessions.get(sid, []), args.replace))
        if old and what != "write":
            (partial if what == "partial" else kept).append(sid)
        elif new is None:
            why = ("unreadable-spec" if not info else "unreadable-source" if unavailable
                   else "no-time" if sessions.get(sid) else "no-session")
            unmeasured.setdefault(why, []).append(sid)
        else:
            measured.append({"id": sid, **{k: new[k] for k in (*MEASURED, "permissionWait")}})
            pending.append((info, set_frontmatter_record(info["text"], "agentTime", new)))
    written = 0
    if args.write and pending:
        try:
            writer = getattr(backend, "write_specs", None)
            if writer is not None:
                writer(pending)
            else:
                for info, text in pending:
                    backend.write_spec(info, text)
            written = len(pending)
        except Exception as exc:  # noqa: BLE001 — the store's own refusal, reported as one
            return out.emit_err(args.json, {"code": "sp-agent-time-write-failed", "exit": 2,
                                            "message": str(exc)})
    payload = {"ok": True, "write": bool(args.write), "written": written, "measured": measured,
               "kept": kept, "partial": partial, "unmeasured": unmeasured, "unavailable": unavailable}
    lines = [f"  {m['id']:<8}{m['total']:>8} min total {m['elapsed']:>8} min elapsed "
             f"{m['sessions']:>3} session(s)  {m['runtime']}"
             + ("  (permission wait not discounted)" if m["permissionWait"] != "none" else "")
             for m in measured]
    lines.append(f"{'written' if args.write else 'would write'}: {written if args.write else len(measured)}; "
                 f"already measured: {len(kept)}; fewer sessions here than stored: {len(partial)}; "
                 "unmeasured: "
                 + (", ".join(f"{why} {len(found)}" for why, found in unmeasured.items()) or "0"))
    lines += [f"  ! {name} unreadable: {why}" for name, why in unavailable.items()]
    out.emit(args.json, payload, "\n".join(lines))
    return FINDINGS if unavailable else OK
