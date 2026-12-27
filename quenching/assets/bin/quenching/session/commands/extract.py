"""`unread`, `extract`, `check` and `done`: one bounded batch of what the person wrote, and the mark behind it.

`extract` writes the batch for one explorer to read, `done` moves the mark past it once the person
answered, and `unread` says what a run would take. None answers a text of a conversation: `extract`
gives a path and counts, and says that the value of the last line is not in its answer, because that
value is what proves the explorer reached the end. `check` judges what the explorer answered
(`session/patterns.py`) and writes nothing.

Everything is in git's common directory, `quenching/`, shared by the worktrees and never committed:
`sessions.json` (the marks and what was declined or refused), `sessions/open.json` (the one run at a
time) and `sessions/<run>/` (the batch). Files are 0600 and folders 0700."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from quenching.common.output import FINDINGS, OK, emit, refuse, stdin
from quenching.session import patterns, person
from quenching.session.worktrees import _common_dir

CEILING = 30_000
CHARS_PER_TOKEN = 4
LINE_CHARS = 1900
BUSY_MS = 2 * 3600 * 1000
KEPT_MS = 90 * 24 * 3600 * 1000
RUN = re.compile(r"[0-9a-f]{32}")
# A rule of the check, or the code the findings' store refused a text with.
RULE = re.compile("|".join(patterns.RULES) + r"|sp-[a-z]{2,12}(?:-[a-z]{2,12}){0,3}")


class Refused(Exception):
    """Exit 2 with a code, and nothing changed."""

    def __init__(self, code: str, message: str, **extra):
        super().__init__(message)
        self.payload = {"code": code, "message": message, **extra}


def now_ms() -> int:
    return int(time.time() * 1000)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the files ----------------------------------------------------------------------------------- #

class Places(NamedTuple):
    state: Path       # the marks and the records
    batches: Path     # one folder per run
    open: Path        # the reservation


def places(cwd: Path) -> Places:
    common = _common_dir(os.fspath(cwd))
    if common is None:
        raise Refused("se-sessions-no-repository", "not inside a git repository, so there is no "
                      "place for the mark")
    home = Path(common) / "quenching"
    return Places(home / "sessions.json", home / "sessions", home / "sessions" / "open.json")


def _object(path: Path) -> dict:
    """The JSON object a file holds, or an empty one when it is absent or damaged."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _create(path: Path, text: str) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                   encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read_state(where: Places) -> dict:
    """`{marks, declined, refused}`. A lost or damaged file reads the window again."""
    held = _object(where.state)
    marks = held.get("marks")
    return {"marks": {key: at for key, at in marks.items() if isinstance(at, int)}
            if isinstance(marks, dict) else {},
            **{name: [row for row in held.get(name) or () if isinstance(row, dict)
                      and isinstance(row.get("at"), int)] for name in ("declined", "refused")}}


def _write_state(where: Places, state: dict) -> None:
    fresh = where.state.with_name(f"sessions.{secrets.token_hex(8)}.tmp")
    try:
        _create(fresh, json.dumps(state, ensure_ascii=False, indent=1) + "\n")
        os.replace(fresh, where.state)
    finally:
        fresh.unlink(missing_ok=True)


# --- the reservation ------------------------------------------------------------------------------ #

def _held(where: Places, now: int) -> tuple[str | None, int] | None:
    """`(run, age)` of the reservation, or None. One that cannot be read, or that is dated in the
    future, takes its age from the file."""
    try:
        written = int(where.open.stat().st_mtime * 1000)
    except FileNotFoundError:
        return None
    held = _object(where.open)
    at, run = held.get("at"), held.get("run")
    return (run if isinstance(run, str) and RUN.fullmatch(run) else None,
            now - (at if isinstance(at, int) and at <= now else written))


def owns(where: Places, run: str) -> bool:
    return bool(RUN.fullmatch(run)) and _object(where.open).get("run") == run


def require_owner(where: Places, run: str) -> None:
    if not owns(where, run):
        raise Refused("se-sessions-lost", "this run no longer holds the reading: another one took it "
                      "over, or it ended. Nothing was recorded; `session done <run> --drop` ends it")


def _reserve(where: Places, now: int) -> str:
    """Take the one reservation. It appears whole, by a link to a file already written: an empty one
    would have no age to tell. Two takeovers at once both replace it, and `owns` tells who stayed."""
    where.batches.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(where.batches, 0o700)
    run = secrets.token_hex(16)
    fresh = where.batches / f"{run}.tmp"
    _create(fresh, json.dumps({"run": run, "at": now}) + "\n")
    try:
        try:
            os.link(fresh, where.open)
        except FileExistsError:
            other, age = _held(where, now) or (None, BUSY_MS)
            if abs(age) < BUSY_MS:
                raise Refused("se-sessions-busy", f"another run is reading: {other or 'unnamed'}, "
                              f"started {max(age, 0) // 60_000} min ago; it can be taken over after "
                              f"{BUSY_MS // 3_600_000} h", run=other,
                              minutes=max(age, 0) // 60_000) from None
            os.replace(fresh, where.open)
    finally:
        fresh.unlink(missing_ok=True)
    return run


def _release(where: Places, run: str) -> bool:
    """End a run: its folder, and the reservation when it is still its own."""
    if RUN.fullmatch(run):
        shutil.rmtree(where.batches / run, ignore_errors=True)
    mine = owns(where, run)
    if mine:
        where.open.unlink(missing_ok=True)
    return mine


# --- the batch ------------------------------------------------------------------------------------ #

def _json(value: dict) -> str:
    """One JSON line that no reader splits: `json.dumps` leaves the Unicode separators raw."""
    return "".join(f"\\u{ord(c):04x}" if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
                   for c in json.dumps(value, ensure_ascii=False))


def _line(turn_id: str, session_id: str, turn: person.Turn) -> str:
    """One turn, of at most `LINE_CHARS`: the longer text is cut, the answer from its start."""
    said, answer = turn.person, turn.answer_end
    while True:
        line = _json({"t": turn_id, "s": session_id, "answer_end": answer, "person": said})
        over = len(line) - LINE_CHARS
        if over <= 0:
            return line
        cut = over // 6 + 1      # one character is at most six on the line
        if len(said) >= len(answer):
            said = said[:-cut]
        else:
            answer = answer[cut:]


class Batch(NamedTuple):
    lines: list[str]
    turns: dict[str, dict]     # local id -> {sessions, at}, never given to the explorer
    taken: list[person.Turn]
    chars: int


def tokens(chars: int) -> int:
    return -(-chars // CHARS_PER_TOKEN)


def build(readings: list[person.Reading], end: str) -> Batch:
    """The oldest turns of both harnesses under the ceiling. It stops at the first instant that does
    not fit, so nothing is skipped behind a mark, and the turns of one instant are never split."""
    waiting = sorted((turn for reading in readings for turn in reading.turns),
                     key=lambda turn: (turn.at, turn.sessions))
    lines, turns, taken = [], {}, []
    sessions: dict[str, str] = {}
    last = _json({"end": end})
    chars = len(last) + 1
    while waiting:
        group = [turn for turn in waiting if turn.at == waiting[0].at]
        fresh = []
        for number, turn in enumerate(group, len(taken) + 1):
            local = sessions.setdefault(turn.sessions[0], f"S{len(sessions) + 1:02}")
            fresh.append((f"T{number:03}", turn, _line(f"T{number:03}", local, turn)))
        size = sum(len(line) + 1 for _, _, line in fresh)
        if taken and tokens(chars + size) > CEILING:
            break
        for ident, turn, line in fresh:
            lines.append(line)
            turns[ident] = {"sessions": list(turn.sessions), "at": turn.at}
            taken.append(turn)
        chars += size
        waiting = waiting[len(group):]
    return Batch([*lines, last], turns, taken, chars)


def _counts(readings: list[person.Reading], batch: Batch) -> dict:
    """What a run takes and leaves, per harness. Numbers and reasons, no text."""
    rows = []
    for reading in readings:
        took = [turn for turn in batch.taken if turn.harness == reading.harness]
        rows.append({"harness": reading.harness, "sessions": len({t.sessions[0] for t in reading.turns}),
                     "turns": len(reading.turns), "waiting": len(reading.turns) - len(took),
                     "leftOut": {"sessions": dict(reading.sessions_out), "turns": dict(reading.turns_out)},
                     **({"unread": reading.why} if reading.why else {})})
    return {"turns": sum(row["turns"] for row in rows), "taken": len(batch.taken),
            "waiting": sum(row["waiting"] for row in rows),
            "tokens": tokens(batch.chars) if batch.taken else 0, "ceiling": CEILING, "harnesses": rows}


def _human(counts: dict) -> str:
    out = [f"{counts['turns']} new turn(s); a run takes {counts['taken']}, about {counts['tokens']} "
           f"tokens (ceiling {counts['ceiling']}), and {counts['waiting']} wait"]
    for row in counts["harnesses"]:
        left = ", ".join(f"{count} {reason}" for kind in ("sessions", "turns")
                         for reason, count in row["leftOut"][kind].items())
        out.append(f"  {row['harness']}: " + (f"not read: {row['unread']}" if "unread" in row else
                   f"{row['turns']} turn(s) of {row['sessions']} session(s)"
                   + (f"; left out: {left}" if left else "")))
    return "\n".join(out)


def _readings(where: Places, cwd: Path, session: str | None, now: int) -> list[person.Reading]:
    readings = person.read(cwd, read_state(where)["marks"], session, now)
    if all(reading.why for reading in readings):
        raise Refused("se-sessions-unreadable", "; ".join(f"{r.harness}: {r.why}" for r in readings))
    return readings


def _answered(run):
    """The verb with its refusals, and a file system that refuses one, as exit 2."""
    def verb(args) -> int:
        try:
            return run(args, Path.cwd())
        except Refused as error:
            return refuse(error.payload, args.json)
        except OSError as error:
            return refuse({"code": "se-sessions-io", "message": f"{error.strerror or error}: "
                           f"{error.filename or 'the folder of the mark'}"}, args.json)
    return verb


@_answered
def cmd_unread(args, cwd: Path) -> int:
    readings = _readings(places(cwd), cwd, args.session, now_ms())
    counts = _counts(readings, build(readings, "0" * 8))
    emit(args.json, {"ok": True, **counts}, _human(counts))
    return OK


@_answered
def cmd_extract(args, cwd: Path) -> int:
    where, now = places(cwd), now_ms()
    run, kept = _reserve(where, now), False
    try:
        # The marks are read under the reservation, or a run that ends meanwhile is read twice.
        readings = _readings(where, cwd, args.session, now)
        for left in where.batches.iterdir():
            if left.is_dir() and left.name != run:
                shutil.rmtree(left, ignore_errors=True)
        end = secrets.token_hex(4)
        batch = build(readings, end)
        counts = _counts(readings, batch)
        if not batch.taken:
            emit(args.json, {"ok": True, "run": None, **counts}, "nothing new\n" + _human(counts))
            return FINDINGS
        folder = where.batches / run
        folder.mkdir(mode=0o700)
        _create(folder / "extract.jsonl", "\n".join(batch.lines) + "\n")
        _create(folder / "batch.json", json.dumps({"end": end, "turns": batch.turns}) + "\n")
        require_owner(where, run)
        kept = True
    finally:
        if not kept:
            _release(where, run)
    path = os.fspath(folder / "extract.jsonl")
    note = ("the value of the last line is not given here: the explorer reads the file to its end and "
            "answers it")
    emit(args.json, {"ok": True, "run": run, "path": path, "note": note, **counts},
         f"run {run}\n{path}\n{note}\n{_human(counts)}")
    return OK


# --- what comes back ------------------------------------------------------------------------------ #

def answer_text(args) -> str:
    """`--answer`, else stdin; a terminal and an MCP call have none."""
    if args.answer is not None:
        return args.answer
    stream = stdin()
    return "" if stream.isatty() else stream.read()


def read_answer(where: Places, run: str, text: str) -> tuple[dict, dict]:
    """`(answer, batch)` when the answer holds the value of the extract's last line. An explorer that
    was denied, failed or stopped early looks like one that found nothing; this tells them apart."""
    require_owner(where, run)
    batch = _object(where.batches / run / "batch.json")
    bare = re.sub(r"\A\s*```\w*\n|\n```\s*\Z", "", text)
    try:
        answer = json.loads(bare)
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or not batch.get("end") or answer.get("end") != batch["end"]:
        raise Refused("se-sessions-unread", "the answer does not hold the value of the extract's last "
                      "line, so nothing says the extract was read; nothing was recorded")
    return answer, batch


def _outcome(message: str) -> Refused:
    return Refused("se-sessions-outcome", f"{message}; nothing was recorded")


def _rows(answer: dict, name: str, fields: set) -> list[dict]:
    rows = answer.get(name, [])
    if not isinstance(rows, list) or not all(isinstance(r, dict) and set(r) == fields for r in rows):
        raise _outcome(f"`{name}` is a list of {{{', '.join(sorted(fields))}}}")
    return rows


def _records(answer: dict, batch: dict, now: int) -> dict:
    """The outcomes as they are kept: a declined pattern by title, a refused one with no text."""
    if set(answer) - {"end", "declined", "refused"}:
        raise _outcome("an outcome has `end`, `declined` and `refused` alone")
    declined = _rows(answer, "declined", {"title", "kind", "theme"})
    refused = _rows(answer, "refused", {"kind", "rule", "turns"})
    for row in declined:
        if row["kind"] not in patterns.KINDS or not all(
                isinstance(row[key], str) and row[key].strip() and row[key].isprintable()
                and len(row[key]) <= patterns.LIMITS["title"] for key in ("title", "theme")):
            raise _outcome("a declined pattern has a known kind, and a title and a theme of one line")
    for row in refused:
        if not (row["kind"] is None or row["kind"] in patterns.KINDS) or not isinstance(row["rule"], str) \
                or not RULE.fullmatch(row["rule"]) or not isinstance(row["turns"], list) \
                or not all(isinstance(t, str) and t in batch["turns"] for t in row["turns"]):
            raise _outcome("a refused pattern has a kind or null, the name of a rule and turns of "
                           "this batch")
    return {"declined": [{**row, "at": now} for row in declined],
            "refused": [{"kind": row["kind"], "rule": row["rule"], "at": now,
                         "turns": sources(batch, row["turns"])} for row in refused]}


def sources(batch: dict, turns: list[str]) -> list[dict]:
    """The session and time of each cited turn, so the person can open them."""
    return [{"session": batch["turns"][t]["sessions"][0], "at": iso(batch["turns"][t]["at"])}
            for t in sorted(set(turns))]


@_answered
def cmd_check(args, cwd: Path) -> int:
    from quenching.specs.findings import NOTICE, norm
    where = places(cwd)
    answer, batch = read_answer(where, args.run, answer_text(args))
    if set(answer) != {"end", "patterns"} or not isinstance(answer["patterns"], list):
        raise Refused("se-sessions-answer", "the answer is {end, patterns}, and `patterns` a list")
    texts = [text for line in (where.batches / args.run / "extract.jsonl").read_text(
        encoding="utf-8").split("\n")[:-2] for row in [json.loads(line)]
        for text in (row["answer_end"], row["person"])]
    judged = patterns.judge(answer["patterns"], batch["turns"], patterns.said_in(texts),
                            patterns.known_names(cwd))
    before = read_state(where)["declined"]
    told = {(norm(row["theme"]), norm(row["title"])) for row in before}
    payload = {"ok": not judged.refused, "run": args.run, "notice": NOTICE,
               "accepted": [{**row, "declinedBefore": (norm(row["theme"]), norm(row["reported"]["title"]))
                             in told} for row in judged.accepted],
               "refused": [{**row, "sources": sources(batch, row["turns"])} for row in judged.refused],
               "declined": [{"kind": row["kind"], "theme": row["theme"], "at": iso(row["at"]),
                             "reported": {"title": row["title"]}} for row in before]}
    emit(args.json, payload, "\n".join([NOTICE, *(
        f"{row['number']}  {row['key']}  {row['severity']}  {json.dumps(row['reported'], ensure_ascii=False)}"
        + ("  declined before" if row["declinedBefore"] else "") for row in payload["accepted"]),
        *(f"{row['number']}  refused: {row['rule']}" for row in payload["refused"])]))
    return FINDINGS if judged.refused else OK


@_answered
def cmd_done(args, cwd: Path) -> int:
    where, now = places(cwd), now_ms()
    if args.drop:
        released = _release(where, args.run)
        emit(args.json, {"ok": True, "run": args.run, "dropped": True, "released": released},
             "dropped; the same turns are read again next time")
        return OK
    answer, batch = read_answer(where, args.run, answer_text(args))
    new = _records(answer, batch, now)
    state = read_state(where)
    marks = state["marks"]
    for turn in batch["turns"].values():
        for key in turn["sessions"]:
            marks[key] = max(marks.get(key, 0), turn["at"])
    kept = {"marks": {key: at for key, at in sorted(marks.items()) if at >= now - person.WINDOW_MS},
            **{name: [row for row in state[name] if row["at"] >= now - KEPT_MS] + new[name]
               for name in ("declined", "refused")}}
    require_owner(where, args.run)
    _write_state(where, kept)
    _release(where, args.run)
    counts = {"turns": len(batch["turns"]), "declined": len(new["declined"]),
              "refused": len(new["refused"])}
    emit(args.json, {"ok": True, "run": args.run, **counts},
         "  ".join(f"{name}: {count}" for name, count in counts.items()))
    return OK
