"""`agent-time` — the active time the agent spent building a spec, from this machine's sessions.

The measure is written to the `agentTime` record. A record already there is kept unless
`--replace`; a spec with no session here, or whose store cannot be read, gets no record and the
reason, never a zero. `--all` covers the concluded (archived) specs in one local write."""
from __future__ import annotations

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


def _opencode(path: Path, root: Path) -> list:
    """`(spec, session, intervals)` of every attributed OpenCode session of this repository."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = cache._tables(db)
        if "session_message" not in tables:
            raise sqlite3.DatabaseError("no session_message table this reader knows")
        parents = {sid: row[0] for sid, row in cache._sessions(db, tables).items()}
        specs = spec_sessions.opencode_specs(db, tables, parents)
        return [(specs[sid], sid, active_time.active(*opencode_timeline(db, tables, sid)))
                for sid in spec_sessions.opencode_repository(db, tables, root) if specs.get(sid)]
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
    """`(spec, path, role, agent, intervals)` of every attributed Claude Code transcript here."""
    files, _, _ = cache.claude_files(None)
    found, known = [], {}
    for role, agent, path in files:
        main = path if role == "main" else path.parent.parent.with_suffix(".jsonl")
        if not _ran_in(started_in(main if main.is_file() else path), root, known):
            continue
        if spec := spec_sessions.claude_spec(path):
            found.append((spec, path, role, agent, active_time.active(*claude_timeline(path))))
    return found


def measure(root: Path, database: Path) -> tuple[dict, dict]:
    """`(spec -> [(harness, intervals)], source -> why it could not be read)`."""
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
            for _, path, role, agent, _ in claude:
                requests += cache._claude_file(path, role, agent, anomalies)
            kept = {r.session for r in cache.dedupe(requests)[0] if r.harness == "claude"}
            mirrored = {r.session for r in requests if r.harness == "claude"} - kept
            claude = [row for row in claude if str(row[1]) not in mirrored]
    except (sqlite3.Error, OSError) as exc:
        unavailable["claude"] = str(exc)
    by_spec: dict = {}
    for spec, _, intervals in opencode:
        by_spec.setdefault(spec, []).append(("opencode", intervals))
    for spec, _, _, _, intervals in claude:
        by_spec.setdefault(spec, []).append(("claude", intervals))
    return by_spec, unavailable


def record(sessions: list) -> dict | None:
    """The record of one spec's sessions, or None when none of them holds measurable time."""
    timed = [(harness, intervals) for harness, intervals in sessions if intervals]
    total = round(sum(sum(end - start for start, end in i) for _, i in timed) / 60, 1)
    if not total:
        return None
    elapsed = active_time.minutes(active_time.merge(pair for _, i in timed for pair in i))
    return {"total": total, "elapsed": elapsed, "sessions": len(timed),
            "runtime": "+".join(sorted({harness for harness, _ in timed})), "scope": "build",
            "date": datetime.now(timezone.utc).date().isoformat()}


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
    measured, kept, pending = [], [], []
    unmeasured: dict = {}
    for sid in ids:
        info = infos.get(sid)
        old = record_of(info, "agentTime") if info else {}
        new = None if unavailable else record(sessions.get(sid, []))
        if old and (not args.replace or (new and all(str(new[k]) == str(old.get(k)) for k in MEASURED))):
            kept.append(sid)
        elif not info or new is None:
            why = ("unreadable-spec" if not info else "unreadable-source" if unavailable
                   else "no-time" if sessions.get(sid) else "no-session")
            unmeasured.setdefault(why, []).append(sid)
        else:
            measured.append({"id": sid, **{k: new[k] for k in MEASURED}})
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
               "kept": kept, "unmeasured": unmeasured, "unavailable": unavailable}
    lines = [f"  {m['id']:<8}{m['total']:>8} min total {m['elapsed']:>8} min elapsed "
             f"{m['sessions']:>3} session(s)  {m['runtime']}" for m in measured]
    lines.append(f"{'written' if args.write else 'would write'}: {written if args.write else len(measured)}; "
                 f"already measured: {len(kept)}; unmeasured: "
                 + (", ".join(f"{why} {len(found)}" for why, found in unmeasured.items()) or "0"))
    lines += [f"  ! {name} unreadable: {why}" for name, why in unavailable.items()]
    out.emit(args.json, payload, "\n".join(lines))
    return FINDINGS if unavailable else OK
