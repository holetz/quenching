"""The spec store in a Postgres database: what carries the rules of `tree.py` there.

The shape is `assets/specs/postgres/`. A document is held in parts (`pg_rows`), everything else as the
paths the rules know. A read sees one revision of the repository; a write is one call of a function of the
database, which compares what was read with what is there and lands everything or nothing."""
from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import pathlib
import random
import re
import threading
import time
import uuid
from collections.abc import Iterator, Mapping

from quenching.common.cache import cache_path
from quenching.common.config import find_repo_root
from quenching.common.frontmatter import parse_frontmatter
from quenching.common.output import shell_line
from quenching.common.version import VERSION
from quenching.specs import activity, elements
from quenching.specs.backends.base import STATED, BackendRefusal, sections_of
from quenching.specs.backends.pg_rows import derived_columns, merge_documents, split_document
from quenching.specs.backends.lean_cache import PRINT, HeldRows, LeanCache, lean_key
from quenching.specs.backends.pg_transport import RETRY_STATES, Address, Psql, Unanswered
from quenching.specs.backends.tree import (ARTIFACTS_DIR, BASE, CONFIG_PATH, COUNTER_PATH, LEAN_FIELDS, LOG_DIRS,
                                           OPEN_STATE, PHASE_DIRS, SPECS_DIR, Snapshot, TreeBackend, _is_log,
                                           _spec_id, _text_of, blob_id, closed_store, listed_milestones)
from quenching.specs.requests import pending_text

MAX_ATTEMPTS = 5
RACE_S = 10         # past its attempts, a command that other writers keep beating goes on this long
INDEXED_BYTES = 2000  # a heading no longer than this is never what the index refuses
HEADING_INDEX = "spec_section_pkey"     # the key that holds a heading, which takes some 2,600 bytes of one
#: The public methods that read, each over one revision from its first statement to its last.
READS = ("list_specs", "read_spec", "documents", "read_specs", "archive_key", "read_archived_marked",
         "fetch_now", "read_spec_fetched", "import_conflicts", "migration_record", "list_artifacts",
         "read_artifact", "write_artifact", "remove_artifact", "list_elements", "read_elements",
         "list_findings", "near_findings", "end_findings", "read_spec_artifacts", "read_log", "read_config",
         "held_config", "events_key", "list_events", "author")
_LOG_ROOTS = (activity.EVENTS_DIR, *LOG_DIRS.values())
#: The steps of the shape, one file each.
SHAPE_DIR = pathlib.Path(__file__).resolve().parents[4] / "specs" / "postgres"
PREPARE = "cq specs database prepare --write"
#: `psql` says a table or a schema is not there.
NO_SHAPE_STATES = ("42P01", "3F000")


def _refusal(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


def shape_steps() -> dict[int, pathlib.Path]:
    """`{number: file}` of the steps this `cq` knows, in order."""
    return {int(path.name.split("-")[0]): path for path in sorted(SHAPE_DIR.glob("*.sql"))}


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def too_old_refusal(step: int, writer: str) -> BackendRefusal | None:
    """The refusal of a database whose shape is ahead of this `cq`, and no longer takes it."""
    if step <= max(shape_steps()) or _numbers(VERSION) >= _numbers(writer):
        return None
    return _refusal("sp-pg-cq-too-old", f"the database is at shape {step}, which `cq` {VERSION} can neither "
                    f"read nor write; install `cq` {writer} or later. Nothing was read or written",
                    step=step, writer=writer)


class _Moved(Exception):
    """The repository moved while a snapshot of it was being read: start again."""


def _is_line_file(path: str) -> bool:
    """Whether `path` is held as lines: the feed, the notes and the read marks."""
    return _is_log(path) or activity.is_event_path(path)


def _touches(prefix: str, root: str) -> bool:
    return prefix.startswith(root) or root.startswith(prefix)


class _State(Snapshot):
    """One revision of the repository. Each part is read when it is first asked for; one that finds
    what was listed gone raises `_Moved`."""

    def __init__(self, store: PostgresBackend) -> None:
        self.store = store
        self.state = self
        self.revision: int | None = None
        self.next_id = 1
        self._specs: dict[int, tuple[str, str]] | None = None           # id -> (phase, version)
        self._lean: dict[str, dict] | None = None                       # the rows a listing may trust
        self._files: dict[str, str] | None = None                       # path -> version
        self._logs: dict[str, tuple[int, int]] | None = None            # path -> (lines, last revision)
        self._one: dict[str, str | None] = {}                           # version of a file asked for alone
        self._texts: dict[str, str] = {}
        self._raws: dict[str, bytes] = {}

    def _ask(self, rows: str, *values: str, moved: bool = True) -> list:
        """The `jsonb` array `rows` answers about repository `r`. With `moved` it must be of the
        revision this snapshot already saw."""
        said = self.store.psql.ask(
            "select jsonb_build_object('revision', r.revision, 'next', r.next_id, 'rows', "
            f"coalesce(({rows}), '[]'::jsonb)) from quenching.repository r where r.name = $1",
            self.store.repository, *values)
        if said is None:
            raise self.store.no_repository()
        if self.revision is None:
            self.revision, self.next_id = said["revision"], said["next"]
        elif moved and said["revision"] != self.revision:
            raise _Moved()
        self.store.read_refusal = None
        return said["rows"]

    def ensure(self) -> _State:
        if self.revision is None:
            self._ask("select '[]'::jsonb")
        return self

    # -- what is there ------------------------------------------------------------ #
    def specs(self) -> dict[int, tuple[str, str]]:
        if self._specs is None:
            rows = self._ask("select jsonb_agg(jsonb_build_array(s.id, s.phase, s.version) order by s.id) "
                             "from quenching.spec s where s.repository = r.name")
            self._specs = {i: (phase, version) for i, phase, version in rows}
        return self._specs

    def lean(self) -> dict[str, dict]:
        """`lean_key -> row` of the listing, of the documents this `cq` or an equal one derived."""
        if self._lean is None:
            self.listing()
        return self._lean

    def listing(self, headings: list[str] | None = None, phase: str | None = None) -> list:
        """The index and its rows in one statement: `[id, phase, head, {heading: text}]` of each spec, the last
        two only with `headings`. The head comes where nothing else says whether it is a pending request."""
        sections = head = "null"
        values = [PRINT]
        if headings is not None:
            values += [json.dumps(headings), phase or ""]
            head = "case when s.phase = 'plans' and s.derived_by is distinct from $2 then s.head end"
            sections = ("case when $4 in ('', s.phase) then (select jsonb_object_agg(p.heading, p.text) from "
                        "quenching.spec_section p where p.repository = s.repository and p.spec = s.id and "
                        "p.repeat = 0 and p.heading in (select jsonb_array_elements_text($3::jsonb))) end")
        rows = self._ask("select jsonb_agg(jsonb_build_array(s.id, s.phase, s.version, case when s.derived_by = $2 "
                         f"then s.lean end, {head}, {sections}) order by s.id) from quenching.spec s "
                         "where s.repository = r.name", *values)
        self._specs = {i: (held, version) for i, held, version, *_ in rows}
        self._lean = {lean_key(held, version): lean for _, held, version, lean, *_ in rows if lean is not None}
        return [(i, held, head, text) for i, held, _, _, head, text in rows]

    def files(self) -> dict[str, str]:
        if self._files is None:
            self._files = dict(self._ask("select jsonb_agg(jsonb_build_array(f.path, f.version) order by f.path) "
                                         "from quenching.store_file f where f.repository = r.name"))
        return self._files

    def logs(self) -> dict[str, tuple[int, int]]:
        if self._logs is None:
            rows = self._ask("select jsonb_agg(jsonb_build_array(g.path, g.lines, g.last)) from (select l.path, "
                             "count(*) as lines, max(l.revision) as last from quenching.store_log l "
                             "where l.repository = r.name group by l.path order by l.path) g")
            self._logs = {path: (lines, last) for path, lines, last in rows}
        return self._logs

    def paths(self, prefix: str = "", deep: bool = True) -> list[str]:
        found: list[str] = []
        if _touches(prefix, SPECS_DIR + "/") and not prefix.startswith((ARTIFACTS_DIR, activity.EVENTS_DIR)):
            found += [f"{PHASE_DIRS[phase]}/{i}.md" for i, (phase, _) in self.specs().items()]
            found += [COUNTER_PATH] if self.next_id > 1 else []
        inside = deep or not _touches(prefix, SPECS_DIR + "/")
        if inside or prefix.startswith(ARTIFACTS_DIR):
            found += self.files()
        if inside and any(_touches(prefix, root + "/") for root in _LOG_ROOTS):
            found += self.logs()
        start = len(prefix)
        return sorted(p for p in found if p.startswith(prefix) and (deep or "/" not in p[start:]))

    def version(self, path: str) -> str | None:
        if (spec_id := _spec_id(path)) is not None:
            phase, version = self.specs().get(spec_id, (None, None))
            return version if phase and path.startswith(f"{PHASE_DIRS[phase]}/{spec_id}.") else None
        if path == COUNTER_PATH:
            return blob_id(self.text(path)) if self.ensure().next_id > 1 else None
        if _is_line_file(path):
            return self._log_version(path)
        if self._files is not None:
            return self._files.get(path)
        if path not in self._one:
            self._read_files([path])
        return self._one[path]

    def _log_version(self, path: str) -> str | None:
        """The blob id of a file of lines, calculated from them: the database holds lines, not files."""
        held, known = self.logs(), self.store.log_versions
        if path not in held:
            return None
        if (path, *held[path]) not in known:
            root = path.rsplit("/", 2 if activity.is_event_path(path) else 1)[0]
            cold = [p for p in held if p.startswith(root + "/") and (p, *held[p]) not in known]
            for one, raw in self.raws(cold).items():
                known[(one, *held[one])] = blob_id(raw)
        return known[(path, *held[path])]

    # -- what it says ------------------------------------------------------------- #
    def texts(self, paths: list[str]) -> dict[str, str]:
        cold = [p for p in dict.fromkeys(paths) if p not in self._texts]
        documents = [p for p in cold if _spec_id(p) is not None]
        lines = [p for p in cold if _is_line_file(p)]
        files = [p for p in cold if p != COUNTER_PATH and p not in documents and p not in lines]
        if documents:
            self._read_documents(documents)
        if files:
            self._read_files(files)
        for path, raw in self.raws(lines).items() if lines else ():
            self._texts[path] = raw.decode("utf-8")
        if COUNTER_PATH in cold:
            self._texts[COUNTER_PATH] = f"{self.ensure().next_id}\n"
        return {path: self._texts[path] for path in paths}

    def _read_documents(self, paths: list[str]) -> None:
        """Their text, joined from the parts. A document whose version still is the listed one is the
        one of this snapshot, whatever else moved."""
        listed = self.specs()
        wanted = {_spec_id(path): path for path in paths}
        rows = self._ask(
            "select jsonb_agg(jsonb_build_array(s.id, s.phase, s.version, s.head || coalesce((select "
            "string_agg(p.text, '' order by p.position) from quenching.spec_section p where "
            "p.repository = s.repository and p.spec = s.id), ''))) from quenching.spec s "
            "where s.repository = r.name and s.id in (select g::integer from jsonb_array_elements_text($2::jsonb) g)",
            json.dumps(list(wanted)), moved=False)
        for i, phase, version, text in rows:
            if listed.get(i) == (phase, version):
                self._texts[wanted[i]] = text
        if any(i in listed and path not in self._texts for i, path in wanted.items()):
            raise _Moved()

    def _read_files(self, paths: list[str]) -> None:
        """Text and version of some files, None for one that is not there."""
        rows = self._ask("select jsonb_agg(jsonb_build_array(f.path, f.version, f.text)) from quenching.store_file f "
                         "where f.repository = r.name and f.path in (select jsonb_array_elements_text($2::jsonb))",
                         json.dumps(paths), moved=self._files is None)
        found = {path: (version, text) for path, version, text in rows}
        for path in paths:
            version, text = found.get(path, (None, None))
            if self._files is not None and self._files.get(path) != version:
                raise _Moved()
            self._one[path] = version
            if version is not None:
                self._texts[path] = text

    def raws(self, paths: list[str]) -> dict[str, bytes]:
        lines = [p for p in dict.fromkeys(paths) if _is_line_file(p) and p not in self._raws]
        if lines:
            self.ensure()
            # A line is never changed, so the ones of this revision are there however much was added.
            rows = self._ask(
                "select jsonb_agg(jsonb_build_array(l.path, l.text, encode(l.damaged, 'hex')) order by l.path, "
                "l.position) from quenching.store_log l where l.repository = r.name and l.revision <= $3::bigint "
                "and l.path in (select jsonb_array_elements_text($2::jsonb))",
                json.dumps(lines), str(self.revision), moved=False)
            held: dict[str, list[bytes]] = {}
            for path, text, damaged in rows:
                held.setdefault(path, []).append(
                    (bytes.fromhex(damaged) if text is None else text.encode("utf-8")) + b"\n")
            self._raws.update({path: b"".join(parts) for path, parts in held.items()})
        rest = [p for p in paths if not _is_line_file(p)]
        return {**{p: self._raws[p] for p in paths if p in self._raws},
                **{p: text.encode("utf-8") for p, text in (self.texts(rest) if rest else {}).items()}}

    def readable(self, paths: list[str]) -> dict[str, str | None]:
        whole = [p for p in paths if not _is_line_file(p)]
        out: dict[str, str | None] = dict(self.texts(whole)) if whole else {}
        for path, raw in self.raws([p for p in paths if _is_line_file(p)]).items():
            try:
                out[path] = raw.decode("utf-8")
            except UnicodeDecodeError:
                out[path] = None
        return out


class _Judged(Snapshot):
    """The snapshot a write is judged on, which remembers what was read of it: `expected` is what has
    to be still so when the write lands. A file of lines reads as empty, because a write only ever adds
    to one; so nobody waits for another's lines."""

    def __init__(self, state: _State) -> None:
        self.base = state
        self.state = self
        self._specs: set[int] = set()
        self._files: set[str] = set()
        self.whole = False              # something was listed, so the whole revision was read

    def _read(self, path: str) -> None:
        if (spec_id := _spec_id(path)) is not None:
            self._specs.add(spec_id)
        elif path != COUNTER_PATH:      # a number only ever grows, and the function keeps the larger
            self._files.add(path)

    def paths(self, prefix: str = "", deep: bool = True) -> list[str]:
        self.whole = True
        return self.base.paths(prefix, deep)

    def version(self, path: str) -> str | None:
        if _is_line_file(path):
            return None
        self._read(path)
        return self.base.version(path)

    def _asked(self, paths: list[str]) -> list[str]:
        for path in paths:
            self._read(path)
        return paths

    def texts(self, paths: list[str]) -> dict[str, str]:
        return self.base.texts(self._asked(paths))

    def raws(self, paths: list[str]) -> dict[str, bytes]:
        return self.base.raws(self._asked(paths))

    def readable(self, paths: list[str]) -> dict[str, str | None]:
        return self.base.readable(self._asked(paths))

    def expected(self) -> dict:
        specs = self.base.specs() if self._specs else {}
        return {"specs": {str(i): ":".join(specs[i]) if i in specs else None for i in self._specs},
                "files": {path: self.base.version(path) for path in self._files},
                **({"revision": self.base.ensure().revision} if self.whole else {})}


class _Index(Mapping):
    """`id -> (phase, path)` for a write: one id asked for is one document read, and a walk over them
    is the whole listing."""

    def __init__(self, judged: _Judged) -> None:
        self._judged = judged
        self._held = {i: (phase, f"{PHASE_DIRS[phase]}/{i}.md") for i, (phase, _) in judged.base.specs().items()}

    def __getitem__(self, spec_id: int) -> tuple[str, str]:
        if spec_id is not None:
            self._judged._specs.add(int(spec_id))
        return self._held[spec_id]

    def __iter__(self) -> Iterator[int]:
        self._judged.whole = True
        return iter(self._held)

    def __len__(self) -> int:
        self._judged.whole = True
        return len(self._held)


def _over_one_revision(name: str):
    """A rule of the store that reads, run over one snapshot and run again when it moved."""
    rule = getattr(TreeBackend, name)

    @functools.wraps(rule)
    def read(self, *args, **kwargs):
        return self.over_one_revision(lambda: rule(self, *args, **kwargs))
    return read


class PostgresBackend(TreeBackend):
    """The specs of one repository of a database."""

    name = "postgres"
    place, where, called = "the Postgres store", "in the Postgres store", "the Postgres store"
    commits_at_once = True

    def __init__(self, address: Address, repository: str, repo_root: str | None = None) -> None:
        super().__init__(repo_root)
        self.repository = repository
        self.psql = Psql(address)
        #: `(path, lines, last revision) -> blob id` of the files of lines this process has read.
        self.log_versions: dict[tuple[str, int, int], str] = {}
        self._last: _State | None = None
        self._here = threading.local()          # `state`: the snapshot this thread is working on

    def close(self) -> None:
        self.psql.close()

    def opens(self) -> None:
        """Refuse a database that is not prepared, is too new for this `cq`, does not hold this
        repository or holds it closed. One prepared for an older `cq` is read, and takes no write."""
        try:
            held = self.psql.ask(
                "select jsonb_build_object('step', s.step, 'writer', s.writer, 'state', (select r.state from "
                "quenching.repository r where r.name = $1)) from quenching.shape s order by s.step desc "
                "limit 1", self.repository)
        except BackendRefusal as refused:
            if refused.err.get("sqlstate") not in NO_SHAPE_STATES:
                raise
            held = None
        if held is None:
            raise _refusal("sp-pg-unprepared", "the database is not prepared for the spec store; a person "
                           f"runs `{PREPARE}`. Nothing was read or written", remedy=PREPARE)
        if refused := too_old_refusal(held["step"], held["writer"]):
            raise refused
        if held["state"] is None:
            raise self.no_repository()
        if held["state"] != OPEN_STATE:
            raise closed_store(held["state"], self.where)
        if held["step"] < max(shape_steps()):
            self.undecided = {"code": "sp-pg-shape-old", "exit": 2, "step": held["step"], "remedy": PREPARE,
                              "message": f"the database is at shape {held['step']}, older than this `cq` "
                                         f"writes; nothing was written — a person runs `{PREPARE}`"}

    # -- one revision ------------------------------------------------------------- #
    def _current(self) -> _State:
        """The snapshot of now: the last one while the repository has not moved."""
        last = self._last
        if last is None or last.revision is None or self._revision() != last.revision:
            last = self._last = _State(self)
        return last

    def _revision(self) -> int | None:
        return self.psql.ask("select to_jsonb(r.revision) from quenching.repository r where r.name = $1",
                             self.repository)

    @contextlib.contextmanager
    def _working_on(self, state: _State):
        before, self._here.state = getattr(self._here, "state", None), state
        try:
            yield state
        finally:
            self._here.state = before

    def over_one_revision(self, read):
        """`read()` with every snapshot it asks for being the same one."""
        if getattr(self._here, "state", None) is not None:
            return read()
        for _ in self._laps("the store kept changing while it was read"):
            with self._working_on(self._current()):
                try:
                    return read()
                except _Moved:
                    self._last = None

    @staticmethod
    def _laps(what: str) -> Iterator[int]:
        """The attempts of something other writers may beat; past the last one it refuses."""
        stop = time.monotonic() + RACE_S
        attempt = 0
        while attempt < MAX_ATTEMPTS or time.monotonic() < stop:
            if attempt:
                time.sleep(random.uniform(0, min(0.01 * 2 ** attempt, 0.3)))
            yield attempt
            attempt += 1
        raise _refusal("sp-pg-stale-write", f"{what}: {attempt} attempts were beaten by other writers; "
                       "nothing was written, so run the command again", attempts=attempt)

    def _view(self) -> _State:
        return getattr(self._here, "state", None) or self._current()

    def _fresh(self, spec_id: int | None = None) -> _State:
        return self._view().ensure()

    def _index(self, snapshot: Snapshot) -> Mapping[int, tuple[str, str]]:
        return _Index(snapshot) if isinstance(snapshot, _Judged) else super()._index(snapshot)

    def no_repository(self) -> BackendRefusal:
        return _refusal("sp-pg-denied", f"the database holds no repository '{self.repository}'; "
                        f"nothing was read or written — a person registers it with `{PREPARE}`", remedy=PREPARE)

    def _merge(self, path: str, read: str | None, mine: str, current: str, stated: tuple = ()) -> str | None:
        """Two writers of different sections both land."""
        return None if read is None else merge_documents(read, mine, current, stated)[0]

    def _stale(self, spec_id: int, info: dict, mine: str, current: str, version: str | None) -> BackendRefusal:
        remedy = "read the spec again and make the change over what it says now"
        _, clash = merge_documents(info[BASE], mine, current, info.get(STATED, ()))
        where = " and ".join(f"`{name}`" if name.startswith("## ") else name for name in clash) or "another phase"
        return _refusal("sp-pg-stale-write", f"spec {spec_id} changed {self.where} after it was read, in {where}; "
                        f"nothing was written: {remedy}", id=spec_id, expectedBlob=info["_version"],
                        actualBlob=version, remedy=remedy)

    # -- what a write is ---------------------------------------------------------- #
    def _land(self, apply, message, sync: bool = True, **how) -> dict[str, str]:
        """Every write is everybody's when it answers, so `sync` says nothing here."""
        for _ in self._laps("this write kept losing to others"):
            judged = _Judged(self._current())
            try:
                with self._working_on(judged.base):
                    changes, _extra = apply(judged)
                    if not changes:
                        return {}
                    if not sync:        # what git checks when a write that waited is sent
                        self._guard_milestones(judged, changes)
                    said = self._send(judged.expected(), self._encoded(changes))
            except _Moved:
                said = {}
            self._last = None
            if "revision" in said:
                return {path: blob_id(value) for path, value in changes.items() if value is not None}
            if "state" in said:
                if said["state"] is None:
                    raise self.no_repository()
                raise _refusal("sp-pg-denied", f"the repository '{self.repository}' is marked "
                               f"`{said['state']}` in the database and takes no write; nothing was written")

    def _send(self, read: dict, changes: dict) -> dict:
        """One call of `store_write`: `{"revision": n}` when it landed, and anything else when it did
        not. An answer that was lost is asked for by the id of the write."""
        ident = str(uuid.uuid4())
        try:
            return self.psql.send("select quenching.store_write($1, $2::uuid, $3::jsonb, $4::jsonb)",
                                  self.repository, ident, json.dumps(read), json.dumps(changes, ensure_ascii=False))
        except Unanswered as lost:
            return self._ask_landed(ident, lost)
        except BackendRefusal as refused:
            if refused.err.get("sqlstate") in RETRY_STATES:
                return {}
            if HEADING_INDEX in refused.err["message"]:
                raise _long_heading(refused.err, changes) from None
            raise

    def _guard_milestones(self, judged: _Judged, changes: dict) -> None:
        """Refuse a document that newly cites a milestone nobody declares. What is read of it here has to be
        still so when the write lands, so one that is being removed is not cited either."""
        from quenching.specs.iterations import declared_milestones
        index = self._index(judged)
        for path, text in changes.items():
            spec_id = _spec_id(path)
            if spec_id is None or text is None:
                continue
            was = declared_milestones(parse_frontmatter(judged.text(index[spec_id][1]))) if spec_id in index else []
            for ident in declared_milestones(parse_frontmatter(text)):
                if ident in was or elements.valid_id(ident) and \
                        _text_of(judged, elements.element_path("milestone", ident)) is not None:
                    continue
                config = changes.get(CONFIG_PATH) or _text_of(judged, CONFIG_PATH)
                if ident not in listed_milestones(config, self.repo_root):
                    remedy = shell_line(["cq", "specs", "milestone-set", ident]) + " --name <name>"
                    raise _refusal("sp-milestone-gone", f"spec {spec_id} cites milestone `{ident}`, which does not "
                                   f"exist; nothing was written. Choose another, or create it: `{remedy}`",
                                   ids=[spec_id], remedy=remedy)

    def _create(self, phase: str, text: str, spec_id: int | str | None, push: bool | str = True) -> str:
        """Every creation reserves its number first, so two of them never wait for each other."""
        return super()._create(phase, text, spec_id, "alone" if spec_id is None else push)

    def _reserve(self) -> tuple[int, str | None]:
        """A number nobody else gets. One whose answer was lost is skipped, like one never used."""
        if self.undecided:
            raise BackendRefusal(self.undecided)
        unanswered = 0
        for _ in self._laps("reserving an id for the spec kept losing to others"):
            try:
                number = self.psql.send("update quenching.repository set next_id = next_id + 1 where name = $1 "
                                        "and state = 'open' returning to_jsonb(next_id - 1)", self.repository)
                return number or 0, None        # no row: the write that follows says why
            except Unanswered as lost:
                unanswered += 1
                if unanswered > 1:
                    raise BackendRefusal({**lost.err, "code": "sp-pg-unreachable",
                                          "message": f"{lost.err['message']}; no spec was created"}) from None
            except BackendRefusal as refused:
                if refused.err.get("sqlstate") not in RETRY_STATES:
                    raise

    def _ask_landed(self, ident: str, lost: Unanswered) -> dict:
        for _ in range(2):
            try:
                return self.psql.send("select quenching.store_asked($1, $2::uuid)", self.repository, ident)
            except BackendRefusal:
                continue
        raise _refusal("sp-pg-unanswered", f"{lost.err['message']}; whether the write landed is not "
                       "known. Read the store before you run the command again: it is a new write each time",
                       write=ident)

    def _encoded(self, changes: dict[str, str | bytes | None]) -> dict:
        """The changes as `store_write` takes them."""
        out: dict = {"specs": [], "gone": [], "files": [], "gone_files": [], "logs": [], "gone_logs": []}
        for path, value in changes.items():
            if "\0" in value if isinstance(value, str) else b"\0" in (value or b""):
                raise _refusal("sp-pg-nul", f"{path} holds a NUL character, which Postgres cannot store; "
                               "take it out and run the command again. Nothing was written", path=path)
            spec_id = _spec_id(path)
            if spec_id is not None:
                if value is not None:
                    out["specs"].append(self._document(spec_id, path, value))
                elif not any(value is not None and _spec_id(other) == spec_id for other, value in changes.items()):
                    out["gone"].append(spec_id)
            elif path == COUNTER_PATH:
                out["next_id"] = int(value)
            elif _is_line_file(path):
                if value is None:
                    out["gone_logs"].append(path)
                else:
                    out["logs"].append({"path": path, "lines": [_line(raw) for raw in value.split(b"\n")[:-1]]})
            elif value is None:
                out["gone_files"].append(path)
            else:
                out["files"].append({"path": path, "version": blob_id(value), "text": value})
        return out

    def _document(self, spec_id: int, path: str, text: str) -> dict:
        head, sections = split_document(text)
        phase = "archive" if path.startswith(PHASE_DIRS["archive"] + "/") else "plans"
        columns, tasks, info = derived_columns(spec_id, phase, text)
        lean = {name: derive(info) for name, derive in LEAN_FIELDS.items()}
        return {"id": spec_id, "phase": phase, "version": blob_id(text), "head": head,
                "sections": [list(section) for section in sections],
                "derived": {**columns, "lean": lean, "derived_by": PRINT}, "tasks": tasks}

    def _lean_rows(self, snapshot: _State) -> LeanCache:
        held = snapshot.lean()
        return HeldRows(self._lean_cache_dir(), held, len(held) == len(snapshot.specs()))

    def read_sections(self, headings: list[str], phase: str | None = None) -> dict[int, dict[str, str]]:
        """One statement, which brings no other section."""
        out = {}

        def read() -> None:
            state = self._view()
            rows = state.listing(headings, phase)
            for i, held, head, sections in rows:
                if phase not in (None, held):
                    continue
                lean = state.lean().get(lean_key(held, state.specs()[i][1]))
                if held == "plans" and (lean["pendingRequest"] if lean else pending_text(head)):
                    continue
                out[i] = {h: sections_of(sections[h], [h])[h] for h in headings if h in (sections or {})}
        self.over_one_revision(read)
        return out

    # -- this machine ------------------------------------------------------------- #
    def _locator(self, path: str) -> str:
        return f"postgres:{path}"

    def _writer(self) -> str:
        import socket                   # only a write needs it; kept off the import budget
        return activity.writer_token(f"{socket.gethostname()}\0{self.repo_root or ''}")

    def _signature(self) -> tuple[str, str]:
        """Git's author where there is a git, asked once per instance."""
        if not hasattr(self, "_signed"):
            from quenching.specs.directory import git_identity
            name, email = git_identity(self.repo_root or ".")
            self._signed = name or "", email or ""
        return self._signed

    def _lean_cache_dir(self) -> str | None:
        at = self.psql.address
        digest = hashlib.sha256(f"{at.host}\0{at.port}\0{at.database}\0{self.repository}".encode()).hexdigest()[:32]
        folder = cache_path("postgres", digest)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            return None
        return folder

    def _finding_index(self) -> str | None:
        folder = self._lean_cache_dir()
        return folder and os.path.join(folder, "quenching-specs-findings.sqlite")

    def kept_by_heads(self, name: str, make):
        return self.kept(name, self._revision(), make) if self.keep_derived else make()

    def read_notice(self) -> dict | None:
        err = self.read_refusal or self.element_refusal
        return err and {"code": "sp-store-read-refused", "refusal": err.get("code"),
                        "message": "the store read was refused, so what the store holds (configuration, "
                                   f"milestones, objectives) may be missing: {err.get('message')}"}


def _long_heading(err: dict, changes: dict) -> BackendRefusal:
    """The database's refusal of a heading too long for its key, said by the heading: git takes any. It does
    not say which, so every one of a size that the index may refuse is named."""
    found = sorted(((section[0], doc["id"]) for doc in changes["specs"] for section in doc["sections"]),
                   key=lambda item: len(item[0].encode("utf-8")), reverse=True)
    long = [item for item in found if len(item[0].encode("utf-8")) > INDEXED_BYTES] or found[:1]
    named = [f"spec {spec_id}: `## {heading[:80]}…` ({len(heading.encode('utf-8'))} bytes)"
             for heading, spec_id in long]
    what = (f"{named[0]} is a heading too long for the Postgres store" if len(long) == 1 else
            f"the Postgres store cannot hold a heading as long as one or more of these: {'; '.join(named)}")
    remedy = "shorten " + ("that heading line" if len(long) == 1 else "those heading lines") + \
             " and run the command again"
    return BackendRefusal({**err, "message": f"{what}; nothing was written: {remedy}", "remedy": remedy,
                           "id": long[0][1]})


for _name in READS:
    setattr(PostgresBackend, _name, _over_one_revision(_name))


#: `(root, address, password, repository) -> (store, refusal)`: each is opened once, and one that
#: did not open is not tried again by the same command.
_OPENED: dict[tuple, tuple] = {}


def open_postgres_backend(root: str) -> tuple[PostgresBackend | None, dict]:
    """The Postgres store the repository of `root` declares, or why it did not open."""
    from quenching.specs.store import postgres_address     # store imports this package
    address, repository, refusal = postgres_address(root)
    if refusal:
        return None, refusal
    key = (root, address.conninfo(), address.password, repository)
    if key not in _OPENED:
        store = PostgresBackend(address, repository, find_repo_root(root))
        try:
            store.opens()
            _OPENED[key] = store, {}
        except BackendRefusal as refused:
            store.close()
            _OPENED[key] = None, refused.err
    return _OPENED[key]


def forget_failures() -> None:
    """Let the next command try again: a long-lived process outlives a database that was away."""
    for key, (store, _) in list(_OPENED.items()):
        if store is None or store.undecided:
            del _OPENED[key]


def opened_notice(root: str) -> dict | None:
    """The `read_notice` of the Postgres store of `root`, one that did not open included."""
    for key, (store, refusal) in _OPENED.items():
        if key[0] != root:
            continue
        if store is not None:
            return store.read_notice()
        return {"code": "sp-store-read-refused", "refusal": refusal.get("code"),
                "message": "the configuration of the store was not read (milestones, objectives and "
                           f"roles included): {refusal.get('message')}"}
    return None


def _line(raw: bytes) -> list[str | None]:
    """`[text, None]`, or `[None, hex]` of a line with a byte that is no UTF-8."""
    try:
        return [raw.decode("utf-8"), None]
    except UnicodeDecodeError:
        return [None, raw.hex()]
