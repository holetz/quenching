"""`agent-time` — the active time the agent spent building a spec, from this machine's sessions.

The measure is written to the `agentTime` record, session by session, so a measure from one
machine is added to what another stored and never erases it. A plain write adds a session or grows
it; lowering or dropping one of this machine's takes `--replace`. A record with no `bySession` does
not name its sessions: `--replace` rewrites it only when this machine reproduces its numbers, and
`--overwrite ID` rewrites it anyway. Every record left as it was is listed with the reason.
The person's engaged time in the same sessions is stored beside it, as `humanTime`: numbers only.
The time of commands left running in the background is kept apart (`background`, outside the active
time) and a job with no result is counted in `backgroundOpen`, never as zero minutes. A spec
with no session here, or whose store cannot be read, gets no measure and the reason, never a zero:
a run of one spec stores that reason as `agentTime: {reason, date}`, which the next measure replaces.
`--coverage` writes nothing: it counts the `done` specs with a measure by builder and month, and lists
the ones without it that this machine's sessions can still measure.
`--all` covers the concluded (archived) specs in one local write. With one spec, a Claude Code
session, or an OpenCode session tree, last written before the spec's `date` is not read: it cannot
hold work on it.
Reading the sessions has a time limit (`--time-limit`): reached, nothing is measured or written, never a partial number."""
from __future__ import annotations

import hashlib
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from itertools import accumulate
from pathlib import Path

from quenching.common.dates import today
from quenching.common.frontmatter import parse_frontmatter
from quenching.common.output import FINDINGS, OK
from quenching.session import active_time, spec_sessions
from quenching.session.commands import cache
from quenching.session.opencode_transcript import (malformed_rows, opencode_jobs, opencode_moments,
                                                   opencode_timeline)
from quenching.session.transcript import claude_timeline, person_moment, session_folder, started_in
from quenching.session.worktrees import removed_slot, same_repository
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter
from quenching.specs.effort import builder_of
from quenching.specs.forecast import departure_of, feed_events
from quenching.specs.parse.fields import drop_frontmatter_record, set_frontmatter_record
from quenching.specs.parse.records import record_of
from quenching.specs.schema import is_done

MEASURED = ("total", "elapsed", "sessions", "runtime")
BACKGROUND = ("background", "backgroundOpen", "backgroundBySession")
COMPARED = (*MEASURED, "permissionWait", "bySession", *BACKGROUND)
RUNTIMES = {"o": "opencode", "c": "claude"}
KEPT = {"no-detail": "no per-session detail (--replace rewrites it when reproduced here)",
        "not-reproduced": "not reproduced here (--overwrite ID discards the stored numbers)",
        "unreadable-detail": "unreadable per-session detail",
        "no-session-here": "no measurable session on this machine",
        "session-read-shorter": "a session reads shorter or empty here (--replace lowers it)",
        "unreadable-source": "a session store could not be read",
        "time-limit": "the time limit was reached before the sessions were read",
        "unchanged": "unchanged"}
IGNORED = {"no-record": "there is no stored record to overwrite",
           "has-detail": "the record has per-session detail, which --replace lowers",
           "unreadable-spec": "the spec could not be read"}


class _OutOfTime(Exception):
    """The reading of the sessions passed its time limit."""


class _Deadline:
    """`seconds` from now; 0 is no limit."""

    def __init__(self, seconds: float):
        self.at = time.monotonic() + seconds if seconds else None

    def passed(self) -> bool:
        return self.at is not None and time.monotonic() > self.at

    def check(self) -> None:
        if self.passed():
            raise _OutOfTime


def _opencode(path: Path, root: Path, seen: dict, deadline: _Deadline, since: float = 0) -> list:
    """`(spec, session, intervals, unseen, before)` of every attributed OpenCode session of this
    repository. The store says nothing about approvals, so any call of work leaves `unseen` true.
    `before` is what a record with no `bySession` counted: aborted calls left in their messages.
    `seen` takes every session of the repository, attributed or not, the trees that were read and the
    rows passed over. A tree last written before `since` is listed in `seen` and not read."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        # Interrupts a long query: it fails as a `sqlite3.OperationalError`.
        db.set_progress_handler(deadline.passed, 10_000)
        deadline.check()
        tables = cache._tables(db)
        if "session_message" not in tables:
            raise sqlite3.DatabaseError("no session_message table this reader knows")
        parents = {sid: row[0] for sid, row in cache._sessions(db, tables).items()}
        here = spec_sessions.opencode_repository(db, tables, root)
        # A store that does not say when a session was written has it read.
        stale: set = set()
        for table in ("session", "session_v2"):
            if since and table in tables and "time_updated" in spec_sessions._columns(db, table):
                stale.update(sid for sid, in db.execute(
                    f"SELECT id FROM {table} WHERE time_updated < ?", (int(since * 1000),)))  # noqa: S608
        trees = seen["trees"] = spec_sessions.session_trees(parents, here - stale)
        proven: dict = {}
        specs = spec_sessions.opencode_specs(db, tables, parents, root, trees, proven=proven)
        found = []
        seen["skipped"] = malformed_rows(db, tables, here & trees if since else here)
        for sid in here:
            deadline.check()
            seen["sessions"][session_key("opencode", sid)] = [("opencode", sid)]
            if since and sid not in trees:
                continue
            seen["proven"].setdefault(session_key("opencode", sid), set()).update(proven.get(sid, ()))
            if specs.get(sid):
                _add_jobs(seen, session_key("opencode", sid), opencode_jobs(db, tables, sid))
                messages, tools = opencode_timeline(db, tables, sid)
                # A child session's user messages are its parent agent's.
                if not parents.get(sid):
                    seen["person"].setdefault(session_key("opencode", sid), set()).update(
                        [*opencode_moments(db, sid), *active_time.answered(tools)])
                before = [call for call in tools if call[0] != active_time.ABORTED]
                found.append((specs[sid], sid, active_time.active(messages, tools),
                              any(active_time.is_work(name) for name, _, _ in tools),
                              active_time.active(messages, before)))
        return found
    finally:
        db.close()


def _add_jobs(seen: dict, key: str, jobs: dict) -> None:
    """Copies of one session hold the same jobs: a result seen in any of them ends the job."""
    held = seen["jobs"].setdefault(key, {})
    for job, span in jobs.items():
        if job not in held or held[job][1] is None:
            held[job] = span


def clock_of(keys: set, seen: dict) -> dict:
    """`key -> intervals` this machine holds of sessions a record counts, whoever they are now."""
    found: dict = {}
    db = None
    try:
        for key in keys:
            for harness, where in seen["sessions"].get(key, []):
                if harness == "claude":
                    spans = active_time.active(*claude_timeline(where))
                else:
                    if db is None:
                        db = sqlite3.connect(f"file:{seen['database']}?mode=ro", uri=True)
                        tables = cache._tables(db)
                    spans = active_time.active(*opencode_timeline(db, tables, where))
                found[key] = active_time.merge([*found.get(key, []), *spans])
    finally:
        if db is not None:
            db.close()
    return found


def _ran_in(where: str | None, root: Path, known: dict) -> bool:
    """A removed directory is judged by its nearest ancestor still on disk."""
    if where not in known:
        here = Path(where) if where else None
        slot = here is not None and removed_slot(here, root)
        while here is not None and not here.exists() and here != here.parent:
            here = here.parent
        known[where] = slot or (here is not None and same_repository(here, root))
    return known[where]


def cutoff(created) -> float:
    """The instant before which no session worked a spec created on `created`: the start of the day
    before it, in UTC, whatever zone the date was written in. 0 (read everything) with no date."""
    try:
        day = date.fromisoformat(str(created)[:10])
        start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        return (start - timedelta(days=1)).timestamp()
    except (ValueError, OverflowError):
        return 0


def _claude(root: Path, seen: dict, deadline: _Deadline, only: str | None, since: float) -> list:
    """`(spec, path, role, agent, intervals, unseen, requests)` of every attributed Claude Code
    transcript, or of `only` that spec's. A session last written before `since` is listed in `seen`
    and not read."""
    files, _, _ = cache.claude_files(None)
    found, known = [], {}
    for role, agent, path in files:
        deadline.check()
        main = path if role == "main" else session_folder(path).with_suffix(".jsonl")
        if not _ran_in(started_in(main if main.is_file() else path), root, known):
            continue
        name = path.stem if role == "main" else f"{session_folder(path).name}/{path.stem}"
        seen["sessions"].setdefault(session_key("claude", name), []).append(("claude", path))
        # A subagent may take the spec its session works later: the session's last write counts.
        if since and max(p.stat().st_mtime for p in (path, main if main.is_file() else path)) < since:
            continue
        seen["proven"].setdefault(session_key("claude", name), set()).update(
            spec_sessions.claude_evidence(path, root))
        # A verifier is not a builder, whatever spec its transcript names.
        if spec_sessions.is_verifier(agent) or not (spec := spec_sessions.claude_spec(path, root)):
            continue
        if only is None or spec == only:
            asked: list = []
            jobs: dict = {}
            typed: list = []
            messages, tools, requests = cache.claude_timeline_requests(
                path, asked, jobs, lambda rec: typed.append(person_moment(rec)))
            if role == "main":
                seen["person"].setdefault(session_key("claude", name), set()).update(
                    [at for at in typed if at is not None], active_time.answered(tools))
            _add_jobs(seen, session_key("claude", name), jobs)
            found.append((spec, path, role, agent, active_time.active(messages, tools),
                          any(map(active_time.is_work, asked)), requests))
    return found


def measure(root: Path, database: Path, seen: dict | None = None, limit: float = 0,
            only: str | None = None, since: float = 0) -> tuple[dict, dict]:
    """`(spec -> [(harness, session, intervals, unseen, before)], source -> why unreadable)`.
    `seen` is filled for `clock_of`, with the specs each session's own calls work and with the count of
    rows passed over. `only` narrows the Claude Code reading to one spec, and `since` both readings
    to what was written from then on (`cutoff`). Past `limit` seconds nothing is measured, and the
    source is `time-limit`.

    A session is named by what every machine holding a copy of it agrees on, never by a path."""
    seen = {} if seen is None else seen
    seen.update(sessions={}, proven={}, jobs={}, person={}, skipped=0, database=database)
    deadline = _Deadline(limit)
    try:
        return _measure(root, database, seen, deadline, only, since)
    except _OutOfTime:
        return {}, {"time-limit": f"reached {limit:g} s: agent time was not measured, and nothing is "
                                  "written; run agent-time again with a larger --time-limit (0: none)"}


def _measure(root: Path, database: Path, seen: dict, deadline: _Deadline, only: str | None,
             since: float) -> tuple[dict, dict]:
    unavailable: dict = {}
    opencode, claude = [], []
    try:
        if database.is_file():
            opencode = _opencode(database, root, seen, deadline, since)
    except (sqlite3.Error, OSError) as exc:
        if deadline.passed():
            raise _OutOfTime from exc
        unavailable["opencode"] = str(exc)
    try:
        claude = _claude(root, seen, deadline, only, since)
        if opencode and claude:
            # One harness running through the other writes both stores: count the session once.
            anomalies: list = []
            requests = cache.opencode_requests(database, None, anomalies, attributed=False,
                                               only=seen.get("trees"), progress=deadline.passed)[0]
            requests += [req for row in claude for req in row[6]]
            kept = {r.session for r in cache.dedupe(requests)[0] if r.harness == "claude"}
            mirrored = {r.session for r in requests if r.harness == "claude"} - kept
            claude = [row for row in claude if str(row[1]) not in mirrored]
    except (sqlite3.Error, OSError) as exc:
        if deadline.passed():
            raise _OutOfTime from exc
        unavailable["claude"] = str(exc)
    by_spec: dict = {}
    for spec, sid, intervals, unseen, before in opencode:
        by_spec.setdefault(spec, []).append(("opencode", sid, intervals, unseen, before))
    for spec, path, role, _, intervals, unseen, _ in claude:
        name = path.stem if role == "main" else f"{session_folder(path).name}/{path.stem}"
        by_spec.setdefault(spec, []).append(("claude", name, intervals, unseen, intervals))
    return by_spec, unavailable


def session_key(harness: str, session: str) -> str:
    """The opaque name of one session in the public store: a digest of its random id."""
    return hashlib.sha256(f"{harness}:{session}".encode()).hexdigest()[:12]


def _length(intervals) -> float:
    return sum(end - start for start, end in intervals)


def shares(merged: dict, local: dict, clock: dict) -> dict:
    """`merged` with each elapsed share computed over every session the record keeps. A session this
    machine reads whole takes the clock no earlier one covered; any other keeps its stored share,
    what is left of its clock here counting as covered. No share passes its session's seconds."""
    spans = {key: active_time.merge([*local.get(key, []), *clock.get(key, [])]) for key in merged}
    whole = {key for key in merged if spans[key] and round(_length(spans[key])) >= merged[key][0]}
    covered = active_time.merge(pair for key in merged if key not in whole for pair in spans[key])
    found = dict(merged)
    for intervals, key in sorted((spans[key], key) for key in whole):
        before = _length(covered)
        covered = active_time.merge([*covered, *intervals])
        found[key] = (merged[key][0], round(_length(covered) - before), *merged[key][2:])
    # A session no longer read as the spec's may have grown past what the record counts of it.
    return {key: (entry[0], min(entry[1], entry[0]), *entry[2:]) for key, entry in found.items()}


def entries(sessions: list) -> tuple[dict, set]:
    """`(key -> (seconds, elapsed seconds, runtime, unseen), every key seen)`.

    Copies of one session (the same transcript under two project folders) are one session, the
    union of what each holds. A session's elapsed seconds are those of its intervals no earlier
    session covered, so the entries of one machine add up to the clock they cover."""
    copies: dict = {}
    for harness, session, intervals, unseen, _ in sessions:
        held = copies.setdefault(session_key(harness, session), [[], harness, False])
        held[0] += intervals
        held[2] = held[2] or unseen
    found, seen, covered = {}, set(), []
    keyed = [(active_time.merge(i), key, h, unseen) for key, (i, h, unseen) in copies.items()]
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


def background_of(sessions: list, jobs: dict) -> dict:
    """`key -> (seconds, open jobs)`: what each session's background jobs add to the clock the
    spec's active time does not cover, each instant in one session only."""
    spans: dict = {}
    for harness, session, intervals, *_ in sessions:
        spans.setdefault(session_key(harness, session), []).extend(intervals)
    covered = active_time.merge(pair for held in spans.values() for pair in held)
    mine = {key: list(jobs.get(key, {}).values()) for key, held in spans.items() if held}
    found = {}
    for key in sorted(mine, key=lambda k: (min((s for s, _ in mine[k]), default=0), k)):
        ended = [(start, end) for start, end in mine[key] if end is not None]
        found[key] = (round(_length(active_time.subtract(ended, covered))),
                      sum(end is None for _, end in mine[key]))
        covered = active_time.merge([*covered, *ended])
    return found


def stored_background(old: dict) -> dict:
    try:
        return {key: (int(seconds), int(left)) for key, seconds, left in
                (item.split(":") for item in str(old.get("backgroundBySession") or "").split())}
    except ValueError:
        return {}


def background_fields(keys, background: dict) -> dict:
    """The record's background fields over its sessions. `background` is left out, never zero, while
    a session was not read for it or only open jobs stand behind it."""
    held = {key: background[key] for key in sorted(keys) if key in background}
    if not held:
        return {}
    seconds, left = (sum(e[n] for e in held.values()) for n in (0, 1))
    found = {"backgroundBySession": " ".join(f"{key}:{s}:{o}" for key, (s, o) in held.items())}
    if left:
        found["backgroundOpen"] = left
    if len(held) == len(keys) and (seconds or not left):
        found["background"] = round(seconds / 60, 1)
    return found


def record(found: dict, background: dict | None = None) -> dict | None:
    """The record of one spec's entries, or None when they hold no measurable time."""
    total = round(sum(e[0] for e in found.values()) / 60, 1)
    if not total:
        return None
    return {"total": total, "elapsed": round(sum(e[1] for e in found.values()) / 60, 1),
            "sessions": len(found),
            "runtime": "+".join(sorted({RUNTIMES[e[2]] for e in found.values()})), "scope": "build",
            "date": today(),
            "permissionWait": "not-discounted" if any(e[3] for e in found.values()) else "none",
            "bySession": " ".join(f"{key}:{s}:{w}:{r}{u}"
                                  for key, (s, w, r, u) in sorted(found.items())),
            **background_fields(found, background or {})}


def attention_of(moments: set) -> list:
    """The engaged intervals of one session, in whole seconds; a lone moment is one of no length."""
    return joined([(round(start), round(end)) for start, end in active_time.engaged(moments)]
                  or [(round(min(moments)),) * 2])


def joined(intervals: list) -> list:
    """The union of a session's intervals, which keeps one of no length when there is no other."""
    return active_time.merge(intervals) or [min(intervals)]


def attention_item(key: str, held: list | int) -> str:
    """`digest:start+length`, then `+gap+length` for each further interval; an old share as it was."""
    if isinstance(held, int):
        return f"{key}:{held}"
    edges = [edge for pair in held for edge in pair]
    return f"{key}:" + "+".join(map(str, [edges[0], *(b - a for a, b in zip(edges, edges[1:]))]))


def stored_attention(old: dict) -> dict:
    """`key -> intervals` of a stored `humanTime`, or `key -> seconds` for an item of the format
    before them (spec 3282), a share that does not say which minutes it covered. Raises `ValueError`
    on unreadable detail."""
    found: dict = {}
    for item in str(old.get("bySession") or "").split():
        key, held = item.split(":")
        steps = [int(step) for step in held.split("+")]
        if min(steps) < 0 or len(steps) % 2 and len(steps) > 1:
            raise ValueError(item)
        edges = list(accumulate(steps))
        found[key] = list(zip(edges[::2], edges[1::2])) or steps[0]
    return found


def measured_attention(stored: dict, keys: set, moments: dict, replace: bool) -> dict:
    """`stored` over the sessions of `keys`, with what this machine reads of them joined to it, or in
    its place under `replace`. While an old share is not read here whole, nothing is added to the
    record: a minute the share covered could count twice."""
    kept = {key: held for key, held in stored.items() if key in keys}
    read = {key: attention_of(moments[key]) for key in keys if moments.get(key)}
    gone = {key for key in kept if replace and key in moments and key not in read}
    shares = {key: held for key, held in kept.items() if isinstance(held, int)}
    if any(key not in gone and (key not in read or not replace and _length(read[key]) < share)
           for key, share in shares.items()):
        return kept
    for key, intervals in read.items():
        was = [] if replace or key in shares else kept.get(key, [])
        kept[key] = joined([*was, *intervals])
    return {key: held for key, held in kept.items() if key not in gone}


def with_human_time(info: dict, text: str, moments: dict, replace: bool) -> str:
    """`text` with `humanTime` over the sessions its `agentTime` holds, so a session is divided
    between specs as the agent's time is. `minutes` is the length of the union of their intervals, so
    a minute counts once. A session not read here, or read shorter without `replace`, keeps its stored
    intervals; `outside`, a person's number, is never touched."""
    old = record_of(info, "humanTime")
    keys = set(stored_entries(record_of({**info, "frontmatter": parse_frontmatter(text)},
                                        "agentTime")) or {})
    try:
        stored = stored_attention(old)
    except ValueError:
        return text         # unreadable detail is never rewritten
    kept = measured_attention(stored, keys, moments, replace)
    if kept == stored:
        return text
    shares = [held for held in kept.values() if isinstance(held, int)]
    spans = active_time.merge(pair for held in kept.values() if not isinstance(held, int) for pair in held)
    new = {"minutes": round((_length(spans) + sum(shares)) / 60, 1), "scope": "session", "date": today(),
           "bySession": " ".join(attention_item(key, kept[key]) for key in sorted(kept))} if kept else {}
    if "outside" in old:
        new["outside"] = old["outside"]
    return (set_frontmatter_record(text, "humanTime", new) if new
            else drop_frontmatter_record(text, "humanTime"))


def measure_of(info: dict) -> dict:
    """The stored measure; a record that only says why there is none holds none."""
    rec = record_of(info, "agentTime")
    return {} if "reason" in rec else rec


def coverage(backend, infos: dict) -> list[dict]:
    """`{builder, month, done, measured}` of the `done` specs, with the stored `reasons` counted."""
    try:
        events = feed_events(backend)
    except BackendRefusal:
        events = {}
    rows: dict = {}
    for sid, info in infos.items():
        if not info or not is_done(info.get("frontmatter") or {}):
            continue
        mine = events.get(sid, [])
        month = (departure_of(info, mine)[0] or "unknown")[:7]
        key = month, builder_of(info, mine) or "unknown"
        row = rows.setdefault(key, {"builder": key[1], "month": month, "done": 0, "measured": 0})
        row["done"] += 1
        row["measured"] += bool(measure_of(info).get("total"))
        if reason := record_of(info, "agentTime").get("reason"):
            row.setdefault("reasons", {})
            row["reasons"][reason] = row["reasons"].get(reason, 0) + 1
    return [rows[key] for key in sorted(rows)]


def _emit_coverage(args, out: Emitter, rows: list, recoverable: list | None, unavailable: dict) -> int:
    lines = [f"  {r['month']:<9}{r['builder']:<20}{r['measured']:>4} of {r['done']:<4} measured"
             + "".join(f"  {why} {n}" for why, n in r.get("reasons", {}).items()) for r in rows]
    if recoverable is not None:
        lines.append(f"recoverable here: {', '.join(recoverable) or 'none'}")
    lines += [f"  ! {name}: {why}" for name, why in unavailable.items()]
    out.emit(args.json, {"ok": True, "coverage": rows, "recoverable": recoverable,
                         "unavailable": unavailable}, "\n".join(lines))
    return FINDINGS if unavailable else OK


def reproduces(old: dict, sessions: list) -> bool:
    """Whether this machine's sessions give a record with no `bySession` its exact numbers, counted
    as they were then: every copy a session, aborted calls left in their messages."""
    timed = [(harness, before) for harness, _, _, _, before in sessions if before]
    if not timed:
        return False
    total = round(sum(end - start for _, i in timed for start, end in i) / 60, 1)
    elapsed = active_time.minutes(active_time.merge(pair for _, i in timed for pair in i))
    runtime = "+".join(sorted({harness for harness, _ in timed}))
    return ((str(total), str(elapsed), str(len(timed)), runtime)
            == tuple(str(old.get(k)) for k in MEASURED))


def combine(old: dict, sessions: list, replace: bool, overwrite: bool, clock=lambda keys: {},
            jobs: dict | None = None) -> tuple:
    """`(record to write or None, why the stored one stays, sessions held above this reading)`."""
    local, seen = entries(sessions)
    background = background_of(sessions, jobs or {})
    if not old:
        return record(local, background), None, 0
    stored = stored_entries(old)
    held = 0
    if stored is None:
        if "bySession" in old:
            # Unreadable detail is never rewritten: whose sessions it holds is unknown.
            return None, "unreadable-detail", 0
        new = record(local, background)
        if new is None:
            return None, "no-session-here", 0
        if not overwrite:
            if not replace:
                return None, "no-detail", 0
            if not reproduces(old, sessions):
                return None, "not-reproduced", 0
    else:
        merged = dict(stored)
        for key in seen:
            was, now = stored.get(key), local.get(key)
            if was and not replace and (now is None or now[0] < was[0]):
                held += 1
            elif now is None:
                merged.pop(key, None)
            else:
                # A wait once declared stays declared until the measure is replaced.
                merged[key] = now if replace or not was else (*now[:3], max(now[3], was[3]))
        if not local and not held:
            return None, "no-session-here", 0
        came_in = replace or any(key not in stored or merged[key][0] != stored[key][0] for key in merged)
        mine: dict = {}
        for harness, session, intervals, _, _ in sessions:
            mine.setdefault(session_key(harness, session), []).extend(intervals)
        if not came_in:
            # A plain write moves no number unless a builder's time came in: at most a wait is declared.
            merged = {key: (*stored[key][:3], merged[key][3]) for key in merged}
        elif local:
            merged = shares(merged, mine, clock(set(merged)))
        # An entry follows this reading of a session read whole: active time that came in since may
        # cover a job, which counts once. A session read shorter keeps what is stored.
        kept = stored_background(old)
        for key, now in background.items():
            if replace or key not in kept or (key in stored and local[key][0] >= stored[key][0]):
                kept[key] = now
        # An older record is not rewritten only to say that no job ran.
        if "backgroundBySession" not in old and not any(map(any, kept.values())):
            kept = {}
        new = record(merged, kept) if local else None
    if new is None or all(str(new.get(k)) == str(old.get(k)) for k in COMPARED):
        return None, "unchanged", held
    return new, None, held


def changes(old: dict, new: dict) -> dict:
    """What a new record takes from a stored one: its numbers, and the sessions lowered or removed."""
    was = {k: old.get(k) for k in ("total", "elapsed", "sessions")}
    before, after = stored_entries(old), stored_entries({k: str(v) for k, v in new.items()})
    if before:
        was["lowered"] = sum(1 for key, e in before.items() if key in after and after[key][0] < e[0])
        was["removed"] = sum(1 for key in before if key not in after)
    return was


def _was(was: dict) -> str:
    text = f"was {was['total']} min total, {was['elapsed']} min elapsed, {was['sessions']} session(s)"
    if was.get("lowered") or was.get("removed"):
        text += f"; lowered {was['lowered']}, removed {was['removed']} session(s)"
    return f"  ({text})"


def held_elsewhere(backend) -> tuple[dict, dict]:
    """`(session key -> the specs whose stored record already counts it, spec -> its document)`."""
    ids = [str(row["id"]) for row in backend.list_specs()]
    held: dict = {}
    infos = backend.read_specs(ids)
    for sid, info in infos.items():
        for key in (stored_entries(record_of(info, "agentTime") if info else {}) or {}):
            held.setdefault(key, set()).add(sid)
    return held, infos


def taken_back(sid: str, others: dict, local: dict, proven: dict, documents: dict) -> set:
    """The sessions another record holds that go to `sid`: its own calls work that spec and no other,
    and this machine reads them no shorter than each holder stored them."""
    return {key for key, holders in others.items()
            if proven.get(key) == {sid} and key in local
            and all(local[key][0] >= stored_entries(record_of(documents[h], "agentTime"))[key][0]
                    for h in holders)}


def give_up(info: dict, text: str, keys: set) -> tuple[str, dict | None]:
    """`(text, record)`: the record in `text` without `keys`, and with no session left there is no
    record. A kept entry, `date` and `scope` stay as stored, and no clock is read: only what sums or
    names the kept entries changes."""
    old = record_of({**info, "frontmatter": parse_frontmatter(text)}, "agentTime")
    rest = {key: entry for key, entry in stored_entries(old).items() if key not in keys}
    if not rest:
        return drop_frontmatter_record(text, "agentTime"), None
    sums = {"total": round(sum(e[0] for e in rest.values()) / 60, 1),
            "elapsed": round(sum(min(e[1], e[0]) for e in rest.values()) / 60, 1), "sessions": len(rest),
            "runtime": "+".join(sorted({RUNTIMES[e[2]] for e in rest.values()})),
            "permissionWait": "not-discounted" if any(e[3] for e in rest.values()) else "none"}
    new = {**{k: v for k, v in old.items() if k not in BACKGROUND},
           **{k: v for k, v in sums.items() if k in old},
           "bySession": " ".join(item for item in old["bySession"].split()
                                 if item.split(":")[0] in rest),
           **background_fields(rest, stored_background(old))}
    return set_frontmatter_record(text, "agentTime", new), new


def measured_row(sid: str, rec: dict) -> dict:
    return {"id": sid, **{k: rec.get(k) for k in (*MEASURED, "permissionWait")},
            **{k: rec[k] for k in ("background", "backgroundOpen") if k in rec}}


def _background_text(row: dict) -> str:
    text = f"  + {row['background']} min background" if "background" in row else ""
    return text + (f"  ({row['backgroundOpen']} job(s) with no result)" if "backgroundOpen" in row else "")


def field_changes(pending: list) -> list:
    """Every record field each pending write changes: what a dry run lists and a write does."""
    rows = []
    for info, text in pending:
        for name in ("agentTime", "humanTime"):
            old = record_of(info, name)
            new = record_of({"frontmatter": parse_frontmatter(text)}, name)
            fields = {k: {"was": old.get(k), "now": new.get(k)} for k in {**old, **new}
                      if old.get(k) != new.get(k)}
            if fields:
                rows.append({"id": str(info["id"]), "record": name, "fields": fields})
    return rows


def cmd_agent_time(args, root: str, out: Emitter) -> int:
    spec = args.spec or args.spec_id
    if args.coverage:
        if spec or args.write or args.replace or args.overwrite:
            return out.emit_err(args.json, {"code": "sp-agent-time-scope", "exit": 2,
                                            "message": "--coverage reads the whole history and "
                                                       "writes nothing: pass it alone"})
        args.all = True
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
    overwrite = {sid.strip() for value in args.overwrite or [] for sid in value.split(",") if sid.strip()}
    if unnamed := sorted(overwrite - set(ids)):
        return out.emit_err(args.json, {"code": "sp-agent-time-scope", "exit": 2,
                                        "message": "--overwrite names specs outside this run: "
                                                   + ", ".join(unnamed)})
    seen: dict = {"sessions": {}, "skipped": 0}
    created = (infos[str(spec)].get("frontmatter") or {}).get("date") if spec else None
    sessions, unavailable = measure(Path(root).resolve(), cache.opencode_db(args.opencode_db), seen,
                                    args.time_limit, str(spec) if spec else None, cutoff(created))
    unread = "time-limit" if "time-limit" in unavailable else "unreadable-source"
    measured, kept, pending, overwritten = [], [], [], []
    held_by, documents = held_elsewhere(backend) if sessions else ({}, {})
    elsewhere: list = []
    moves: dict = {}            # (holder, spec that takes) -> session keys
    unmeasured: dict = {}
    for sid in ids:
        info = infos.get(sid)
        old = measure_of(info) if info else {}
        own = sessions.get(sid, [])
        # One session is counted once: a record of another spec that already holds it keeps it.
        mine = stored_entries(old) or {} if old else {}
        local, read = entries(own)
        others = {key: held_by.get(key, set()) - {sid} for key in read if key not in mine}
        others = {key: specs for key, specs in others.items() if specs}
        taken = taken_back(sid, others, local, seen.get("proven", {}), documents)
        left = {key: specs for key, specs in others.items() if key not in taken}
        # Already counted here and still elsewhere (a take-back whose other write was dropped): the
        # other record loses it, whether or not this one changes.
        twice = {key: specs for key in read if key in mine and (specs := held_by.get(key, set()) - {sid})}
        if info and not unavailable:
            for key in taken_back(sid, twice, local, seen.get("proven", {}), documents):
                for holder in twice[key]:
                    moves.setdefault((holder, sid), set()).add(key)
        if left:
            own = [row for row in own if session_key(row[0], row[1]) not in left]
            sessions[sid] = own
        new, why, held = ((None, unread if unavailable else None, 0)
                          if unavailable or not info
                          else combine(old, own, args.replace, sid in overwrite,
                                       lambda keys: clock_of(keys, seen), seen.get("jobs")))
        if new:
            for key in taken:
                for holder in others[key]:
                    moves.setdefault((holder, sid), set()).add(key)
        else:
            left = others           # nothing is taken by a record that is not written
        if left:
            elsewhere.append({"id": sid, "sessions": len(left),
                              "in": sorted(set().union(*left.values()))})
        if sid in overwrite:
            if new and old and "bySession" not in old:
                overwritten.append({"id": sid, "discarded": changes(old, new)})
            else:
                reason = ("unreadable-spec" if not info else "no-record" if not old and not unavailable
                          else "has-detail" if stored_entries(old) else why or unread)
                overwritten.append({"id": sid, "ignored": reason})
        if old and (new is None or held):
            local = entries(sessions.get(sid, []))[0]
            kept.append({"id": sid, "why": "session-read-shorter" if held else why, "held": held,
                         "total": old.get("total"), "sessions": old.get("sessions"),
                         "here": {"total": round(sum(e[0] for e in local.values()) / 60, 1),
                                  "sessions": len(local)},
                         "permissionWait": old.get("permissionWait") or "unknown"})
        if new:
            row = measured_row(sid, new)
            if old:
                row["was"] = changes(old, new)
            measured.append(row)
            pending.append((info, set_frontmatter_record(info["text"], "agentTime", new)))
        elif not old:
            reason = ("unreadable-spec" if not info else unread if unavailable
                      else "held-elsewhere" if left and len(left) == len(read)
                      else "no-time" if sessions.get(sid) else "no-session")
            unmeasured.setdefault(reason, []).append(sid)
            # One spec only: a run over all would stamp this machine's gaps on everybody's specs.
            if spec and info and record_of(info, "agentTime").get("reason") != reason:
                pending.append((info, set_frontmatter_record(info["text"], "agentTime",
                                                             {"reason": reason, "date": today()})))
    moved: list = []
    texts = {str(info["id"]): (info, text) for info, text in pending}
    gone: dict = {}             # holder -> session keys it loses
    for (holder, _), keys in moves.items():
        gone.setdefault(holder, set()).update(keys)
    for holder, keys in gone.items():
        measured_here = holder in texts
        info = texts[holder][0] if measured_here else documents[holder]
        text, rest = give_up(info, info["text"], keys)
        if measured_here:
            # Its own measure runs over what is left, as if the take-back had come first.
            left_over = record_of({"frontmatter": parse_frontmatter(text)}, "agentTime")
            new = combine(left_over, sessions.get(holder, []), args.replace, False,
                          lambda keys: clock_of(keys, seen), seen.get("jobs"))[0]
            if new:
                text, rest = set_frontmatter_record(text, "agentTime", new), new
            measured = [m for m in measured if m["id"] != holder]
            if rest:
                measured.append({**measured_row(holder, rest),
                                 "was": changes(record_of(info, "agentTime"), rest)})
        texts[holder] = (info, text)
    for (holder, taker), keys in moves.items():
        info, text = texts[holder]
        now = record_of({"frontmatter": parse_frontmatter(text)}, "agentTime").get("total")
        moved.append({"from": holder, "to": taker, "sessions": len(keys),
                      "was": record_of(info, "agentTime")["total"],
                      "total": float(now) if now else None})
    if not unavailable:
        for sid in dict.fromkeys([*ids, *texts]):
            info, text = texts.get(sid) or (infos.get(sid), None)
            if not info:
                continue
            updated = with_human_time(info, text or info["text"], seen.get("person", {}), args.replace)
            if updated != (text or info["text"]):
                texts[sid] = (info, updated)
    pending = list(texts.values())
    if args.coverage:
        # A session that could not be read leaves what can be recovered unknown, never empty.
        recoverable = None if unavailable else sorted(
            (m["id"] for m in measured if "was" not in m
             and is_done(infos[m["id"]].get("frontmatter") or {})), key=int)
        return _emit_coverage(args, out, coverage(backend, infos), recoverable, unavailable)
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
        except BackendRefusal as exc:
            if exc.err.get("code") == "sp-read-only":
                raise
            return out.emit_err(args.json, {"code": "sp-agent-time-write-failed", "exit": 2,
                                            "message": str(exc)})
        except Exception as exc:  # noqa: BLE001 — the store's own refusal, reported as one
            return out.emit_err(args.json, {"code": "sp-agent-time-write-failed", "exit": 2,
                                            "message": str(exc)})
    payload = {"ok": True, "write": bool(args.write), "written": written, "measured": measured,
               "kept": kept, "unmeasured": unmeasured, "unavailable": unavailable,
               "overwrite": overwritten, "elsewhere": elsewhere, "moved": moved,
               "skipped": seen["skipped"], "changes": field_changes(pending)}
    lines = [f"  {m['id']:<8}{m['total']:>8} min total {m['elapsed']:>8} min elapsed "
             f"{m['sessions']:>3} session(s)  {m['runtime']}"
             + _background_text(m)
             + (_was(m["was"]) if "was" in m else "")
             + ("  (permission wait not discounted)" if m["permissionWait"] == "not-discounted" else "")
             for m in measured]
    lines += [f"  {k['id']:<8}kept, {KEPT[k['why']]}: stored {k['total']} min / {k['sessions']} "
              f"session(s), here {k['here']['total']} min / {k['here']['sessions']}"
              + ("  (permission wait unknown)" if k["permissionWait"] == "unknown" else "")
              for k in kept if k["why"] != "unchanged"]
    lines += [f"  {o['id']:<8}--overwrite ignored: {IGNORED.get(o['ignored']) or KEPT[o['ignored']]}"
              if "ignored" in o else
              f"  {o['id']:<8}--overwrite {'discarded' if args.write else 'would discard'} "
              f"the stored numbers{_was(o['discarded'])}"
              for o in overwritten]
    lines += [f"  {e['id']:<8}{e['sessions']} session(s) left out, already in the record of "
              + ", ".join(e["in"]) for e in elsewhere]
    lines += [f"  {m['from']:<8}{m['sessions']} session(s) {'moved' if args.write else 'would move'} "
              f"to {m['to']}, whose calls name it: was {m['was']} min total, now {m['total'] or 0} min"
              for m in moved]
    lines += [f"  {c['id']:<8}{c['record']}.{name}: {f['was'] or '-'} -> {f['now'] or '-'}"
              for c in payload["changes"] for name, f in c["fields"].items()]
    lines.append(f"{'written' if args.write else 'would write'}: {written if args.write else len(pending)}; "
                 f"kept: {len(kept)}; unmeasured: "
                 + (", ".join(f"{why} {len(found)}" for why, found in unmeasured.items()) or "0"))
    if seen["skipped"]:
        lines.append(f"  ! {seen['skipped']} malformed row(s) of the OpenCode store skipped")
    lines += [f"  ! {name}{'' if name == 'time-limit' else ' unreadable'}: {why}"
              for name, why in unavailable.items()]
    out.emit(args.json, payload, "\n".join(lines))
    return FINDINGS if unavailable else OK
