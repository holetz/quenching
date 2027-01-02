"""The spec store in a Postgres database: what carries the rules of `tree.py` there.

The shape is `assets/specs/postgres/`. A document is held in parts (`pg_rows`), everything else as the
paths the rules know. A read sees one revision of the repository; a write is one call of a function of the
database, which compares what was read with what is there and lands everything or nothing."""
from __future__ import annotations

import contextlib
import datetime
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

from quenching.common import store_mark
from quenching.common.cache import cache_path
from quenching.common.config import (DEFAULT_PROVIDER, find_repo_root, governed_checkouts, origin_remote,
                                     repository_document, store_declaration)
from quenching.common.frontmatter import parse_frontmatter
from quenching.common.output import say, shell_line, stderr
from quenching.common.version import VERSION
from quenching.specs import activity, claims, elements
from quenching.specs.backends.base import (STATED, BackendRefusal, require_store_writes, sections_of,
                                          unread_notice)
from quenching.specs.backends.pg_rows import (derived_columns, derived_event, derived_file, derived_links,
                                                merge_documents, split_document)
from quenching.specs.backends.lean_cache import PRINT, HeldRows, LeanCache, lean_key
from quenching.specs.backends.pg_transport import RETRY_STATES, Address, Psql, Unanswered, run_script
from quenching.specs.backends.tree import (ARTIFACTS_DIR, BASE, CONFIG_PATH, COUNTER_PATH, LEAN_FIELDS, LOG_DIRS,
                                           MOVED_PATH, OPEN_STATE, PHASE_DIRS, SPECS_DIR, Snapshot, TreeBackend, _is_log,
                                           _spec_id, _text_of, blob_id, closed_store, listed_milestones, read_mark)
from quenching.specs.parse import derive_info
from quenching.specs.parse.epics import member_state, own_status, parse_items
from quenching.specs.parse.fields import set_frontmatter_record
from quenching.specs.parse.records import spec_item
from quenching.specs.requests import pending_text

MAX_ATTEMPTS = 5
RACE_S = 10         # past its attempts, a command that other writers keep beating goes on this long
PART_BYTES = 8_000_000  # of text in one call of a store that is written whole
#: An answer is one `jsonb`, which the database holds to 268435455 bytes: a file above this is not given back.
LARGEST_FILE = 268_000_000
TOO_LARGE = "54000"     # the SQLSTATE of an answer above that
LARGEST_ID = 2 ** 31 - 1
INDEXED_BYTES = 2000  # a heading no longer than this is never what the index refuses
HEADING_INDEX = "spec_section_pkey"     # the key that holds a heading, which takes some 2,600 bytes of one
#: The public methods that read, each over one revision from its first statement to its last.
READS = ("list_specs", "read_spec", "documents", "read_specs", "archive_key", "read_archived_marked",
         "fetch_now", "read_spec_fetched", "import_conflicts", "migration_record", "list_artifacts",
         "read_artifact", "write_artifact", "remove_artifact", "list_elements", "read_elements",
         "list_findings", "near_findings", "end_findings", "read_spec_artifacts", "read_log", "read_config",
         "held_config", "events_key", "list_events", "author", "read_whole")
_LOG_ROOTS = (activity.EVENTS_DIR, *LOG_DIRS.values())
#: The steps of the shape, one file each.
SHAPE_DIR = pathlib.Path(__file__).resolve().parents[4] / "specs" / "postgres"
PREPARE = "cq specs database prepare --write"
REBUILD = "cq specs database rebuild --write"
#: The first step of the shape with the derived rows and the views.
DERIVED_STEP = 3
REBUILD_BATCH = 200
#: The sources of derived rows of `$1`, of another `derived_by` than `$2`.
_STALE = ("select jsonb_build_object("
          "'specs', (select count(*) from quenching.spec where repository = $1 and derived_by is distinct from $2), "
          "'files', (select count(*) from quenching.store_file where repository = $1 and derived_by is distinct "
          "from $2), "
          f"'events', (select count(*) from quenching.store_log where repository = $1 and path like "
          f"'{activity.EVENTS_DIR}/%' and derived_by is distinct from $2))")
#: `psql` says a table or a schema is not there.
NO_SHAPE_STATES = ("42P01", "3F000")


def _refusal(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


def unregistered(repository: str) -> str:
    """What to do about a name the database does not hold. It may be the old one of a rename."""
    return (f"if `{repository}` was renamed, write its new name in `specs.store.postgres.repository`; for a "
            f"repository that is new, a person registers it with `{PREPARE}` (`--share` beside others), which "
            "starts it empty")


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
        self.standing = OPEN_STATE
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
            "select jsonb_build_object('revision', r.revision, 'next', r.next_id, 'state', r.state, 'rows', "
            f"coalesce(({rows}), '[]'::jsonb)) from quenching.repository r where r.name = $1",
            self.store.repository, *values)
        if said is None:
            raise self.store.no_repository()
        self.standing = said["state"]
        if self.revision is None:
            self.revision, self.next_id = said["revision"], said["next"]
        elif moved and said["revision"] != self.revision:
            raise _Moved()
        self.store.read_refusal = None
        return said["rows"]

    def _ask_halving(self, rows: str, paths: list[str], *values: str, moved: bool = True) -> list:
        """`_ask` about `paths`, which are `$2`: in halves when one answer would be too large."""
        try:
            return self._ask(rows, json.dumps(paths), *values, moved=moved)
        except BackendRefusal as refused:
            if refused.err.get("sqlstate") != TOO_LARGE or len(paths) < 2:
                raise
        half = len(paths) // 2
        return (self._ask_halving(rows, paths[:half], *values, moved=moved)
                + self._ask_halving(rows, paths[half:], *values, moved=moved))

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
        rows = self._ask_halving(
            "select jsonb_agg(jsonb_build_array(s.id, s.phase, s.version, s.head || coalesce((select "
            "string_agg(p.text, '' order by p.position) from quenching.spec_section p where "
            "p.repository = s.repository and p.spec = s.id), ''))) from quenching.spec s "
            "where s.repository = r.name and s.id in (select g::integer from jsonb_array_elements_text($2::jsonb) g)",
            list(wanted), moved=False)
        for i, phase, version, text in rows:
            if listed.get(i) == (phase, version):
                self._texts[wanted[i]] = text
        if any(i in listed and path not in self._texts for i, path in wanted.items()):
            raise _Moved()

    def _read_files(self, paths: list[str]) -> None:
        """Text and version of some files, None for one that is not there."""
        rows = self._ask_halving("select jsonb_agg(jsonb_build_array(f.path, f.version, f.text)) from "
                                 "quenching.store_file f where f.repository = r.name and f.path in "
                                 "(select jsonb_array_elements_text($2::jsonb))", paths, moved=self._files is None)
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
            rows = self._ask_halving(
                "select jsonb_agg(jsonb_build_array(l.path, l.text, encode(l.damaged, 'hex')) order by l.path, "
                "l.position) from quenching.store_log l where l.repository = r.name and l.revision <= $3::bigint "
                "and l.path in (select jsonb_array_elements_text($2::jsonb))",
                lines, str(self.revision), moved=False)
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
    judge_again = False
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
        repository or holds it closed. One prepared for an older `cq` is read, and takes no write; so
        is one registered from another `origin` than the one of this clone."""
        try:
            held = self.psql.ask(
                "select jsonb_build_object('step', s.step, 'writer', s.writer, 'state', (select r.state from "
                "quenching.repository r where r.name = $1), 'origin', (select r.origin from "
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
        self.opened_open = held["state"] == OPEN_STATE
        if held["state"] != OPEN_STATE and self.heeds_mark:
            raise closed_store(held["state"], self.where, self._mark()[2])
        if held["step"] < max(shape_steps()):
            self.undecided = {"code": "sp-pg-shape-old", "exit": 2, "step": held["step"], "remedy": PREPARE,
                              "message": f"the database is at shape {held['step']}, older than this `cq` "
                                         f"writes; nothing was written — a person runs `{PREPARE}`"}
        self._check_origin(held["origin"])
        #: A refusal of writes is judged again by the next command of a long-lived process.
        self.judge_again = bool(self.undecided)

    def _check_origin(self, held: str | None) -> None:
        """A copied configuration file names a repository somebody else registered: with another
        `origin` this clone reads it and writes nothing. One that cannot be compared is only said."""
        if not (held and self.repo_root):
            return
        from quenching.specs.members import compare_origins, origin_identity    # members imports git
        here = origin_remote(self.repo_root)
        verdict = compare_origins(held, here, self.repo_root)
        if verdict == "same":
            return
        kept, seen = origin_identity(held), origin_identity(here, self.repo_root)
        if verdict == "other":
            rename = shell_line(["cq", "specs", "database", "rename-repository", self.repository,
                                 self.repository]) + " --write"
            message = (f"the repository `{self.repository}` was registered from {kept} and `origin` here is "
                       f"{seen}: nothing was written. Register this one under its own name (`specs.store."
                       f"postgres.repository`, then `{PREPARE} --share`), or a person accepts the new address "
                       f"with `{rename}`")
            self.undecided = {"code": "sp-pg-repository-origin", "exit": 2, "message": message,
                              "remedy": rename, "kept": kept, "origin": seen}
            say(f"warning: {message}", file=stderr())
        else:
            why = "this clone has no `origin`" if verdict == "unknown" else \
                (f"`origin` here is {seen}, which differs only in the host or in a prefix of the path: an alias, "
                 "another address of the server or another server")
            say(f"warning: the repository `{self.repository}` was registered from {kept} and {why}: it "
                "cannot be told whether this is the same repository", file=stderr())

    # -- the other repositories of the database ----------------------------------- #
    def registered(self, name: str) -> dict | None:
        """`{name, open, revision, holds}` of the repository `name` in this database, whatever its case, or
        None: none, or two that differ in case alone and neither is `name`."""
        rows = self.psql.ask(
            "select coalesce(jsonb_agg(jsonb_build_object('name', r.name, 'open', r.state = $2, 'revision', "
            "r.revision, 'holds', "
            "exists (select 1 from quenching.spec s where s.repository = r.name)) order by r.name), '[]') "
            "from quenching.repository r where lower(r.name) = $1", name, OPEN_STATE)
        exact = [row for row in rows if row["name"] == name]
        return (exact or rows)[0] if exact or len(rows) == 1 else None

    def sibling(self, name: str) -> PostgresBackend:
        """The specs of another repository of this database, over the same connection, to read
        alone: every write of it is refused."""
        other = PostgresBackend(self.psql.address, name)
        other.psql = self.psql
        other.undecided = {"code": "sp-pg-foreign", "exit": 2,
                           "message": f"`{name}` is another repository: its specs are read here and never "
                                      "written"}
        return other

    # -- the store whole ---------------------------------------------------------- #
    def _mark(self) -> tuple[str, int, dict]:
        """`(state, revision, mark)`. The mark is the file `moved.json`, which no open store has."""
        said = self.psql.ask(
            "select jsonb_build_object('state', r.state, 'revision', r.revision, 'mark', (select f.text from "
            "quenching.store_file f where f.repository = r.name and f.path = $2)) from quenching.repository r "
            "where r.name = $1", self.repository, MOVED_PATH)
        if said is None:
            raise self.no_repository()
        return said["state"], said["revision"], read_mark(said["mark"])

    def _standing(self):
        state, revision, mark = self._mark()
        view = self._view().ensure()
        if view.revision != revision:
            raise _Moved()
        return state, mark, (state, revision), view

    def _put_once(self, at, changes: dict[str, bytes | None], said: str) -> bool:
        """One transaction, which starts by comparing the state and the revision under the lock of a write."""
        state = read_mark((changes.get(MOVED_PATH) or b"{}").decode("utf-8")).get("state", OPEN_STATE)
        name, parts, ident = _literal(self.repository), list(self._parts(changes)), str(uuid.uuid4())
        counter = f", next_id = {int(changes[COUNTER_PATH] or 1)}" if COUNTER_PATH in changes else ""
        script = [
            "set local standard_conforming_strings = on;",
            f"do $move$ begin update quenching.repository set state = '{OPEN_STATE}'{counter} where name = {name} and "
            f"state = {_literal(at[0])} and revision = {int(at[1])}; if not found then raise exception "
            "'the store moved'; end if; end $move$;",
            *(f"select quenching.store_write({name}, gen_random_uuid(), '{{}}', "
              f"{_literal(json.dumps(part, ensure_ascii=False))});" for part in parts),
            f"select quenching.store_write({name}, '{ident}', '{{}}', '{{}}');",
            f"update quenching.repository set state = {_literal(state)} where name = {name};"]
        try:
            run_script(self.psql.address, "\n".join(script) + "\n")
            return True
        except BackendRefusal as refused:
            # Whatever the script said, the id of its last write says whether it landed.
            if "revision" in self._ask_landed(ident, refused):
                return True
            if self._mark()[:2] != tuple(at):
                return False
            if _heading_refused(refused):
                raise _long_heading(refused.err, {"specs": [d for part in parts for d in part["specs"]]}) from None
            raise
        finally:
            self._last = None

    def _parts(self, changes: dict[str, bytes | None]) -> Iterator[dict]:
        """`changes` as `store_write` takes them, in calls of some megabytes: what goes away first, so
        that a file of lines is written anew."""
        gone = {path: None for path, raw in changes.items()
                if path != COUNTER_PATH and (raw is None or _is_line_file(path))}
        if gone:
            yield self._encoded(gone)
        part: dict[str, str | bytes] = {}
        size = 0
        for path, raw in changes.items():
            if raw is None or path == COUNTER_PATH:
                continue
            if part and size + len(raw) > PART_BYTES:      # a large file goes in a call of its own
                yield self._encoded(part)
                part, size = {}, 0
            part[path] = raw if _is_line_file(path) else raw.decode("utf-8")
            size += len(raw)
            if size >= PART_BYTES:
                yield self._encoded(part)
                part, size = {}, 0
        if part:
            yield self._encoded(part)

    def _unheld(self, files: dict[str, bytes]) -> list[tuple[str, str]]:
        found = []
        for path, raw in sorted(files.items()):
            spec_id = _spec_id(path)
            if b"\0" in raw:
                why = "it holds a NUL character"
            elif len(raw) > LARGEST_FILE:
                why = f"it is larger than the {LARGEST_FILE} bytes the database gives back in one answer"
            elif _is_line_file(path):
                why = "" if raw.endswith(b"\n") else "its last line has no end, or it is empty"
            elif path == COUNTER_PATH:
                number = raw.strip()
                plain = number.isdigit() and raw == b"%d\n" % int(number)
                why = "" if plain and 1 < int(number) <= LARGEST_ID else "it is not a number on a line of its own"
            elif not _is_utf8(raw):
                why = "it is not UTF-8 text"
            elif spec_id is None:
                why = ""
            elif path not in [f"{folder}/{spec_id}.md" for folder in PHASE_DIRS.values()] or spec_id > LARGEST_ID:
                why = "its name is not the id of a spec"
            else:
                open_, archived = (f"{PHASE_DIRS[phase]}/{spec_id}.md" for phase in ("plans", "archive"))
                why = "the spec is both open and archived" if path == archived and open_ in files else ""
            if why:
                found.append((path, why))
        return found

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

    def index_signature(self) -> tuple:
        """What changes with every write to the store, whoever makes it: an answer built on it serves until then."""
        return (self.name, self.repository, self._revision())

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
            with self._working_on(self._current()) as state:
                try:
                    said = read()
                except _Moved:
                    self._last = None
                    continue
            if state.standing != OPEN_STATE and self.heeds_mark:    # it moved while this process held it open
                self.met_closed = True
                raise closed_store(state.standing, self.where, self._mark()[2])
            return said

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
        return _refusal("sp-pg-denied", f"the database holds no repository '{self.repository}'; nothing was "
                        f"read or written — {unregistered(self.repository)}", remedy=PREPARE)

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
    # -- the card ------------------------------------------------------------------- #
    def _open_card(self):
        if not self.repo_root:      # a host with no repository declares no card
            return None
        from quenching.specs import cards          # deferred: cards imports the trackers
        client = cards.resolve_card_client(self.repo_root)
        if client is not None:
            client.in_database = True
        return client

    def _card_of(self, client, info: dict) -> int | None:
        """Only a card the spec records as its own, by this provider. A number of this database says
        nothing of a tracker: an issue that happens to have it is somebody else's."""
        item = spec_item(info, self.name)
        if not item or (client is not None and item["provider"] != client.provider):
            return None
        return item["number"]

    def _not_rewritten(self, client, number: int) -> dict | None:
        """Who writes the database chooses the number, and the credential of whoever writes next
        rewrites that item: only one that carries the mark of a card."""
        if client.marked(number):
            return None
        return {"code": "sp-card-not-a-card", "way": client.mark_way(number),
                "message": f"the item #{number} does not carry the mark of a card, so nothing was written to it"}

    def _with_card(self, text: str, card: int | None) -> str:
        if card is None:
            return text
        client = self.card()
        if client is None:
            return super()._with_card(text, card)
        return set_frontmatter_record(text, "card", {"number": int(card), "provider": client.provider})

    def _card_new_spec(self, locator: str, card: int | None, spec_id: int | str | None) -> None:
        """A card is created after the spec is written, and recorded on it in a second write; an
        adopted item is rewritten as the card. A spec brought in with its own id gets none."""
        if card is not None or spec_id is None:
            new_id = int(locator.rsplit("/", 1)[1][:-3])
            if card is not None:
                self._adopt_card(new_id, card)
            else:
                self._create_card(new_id)

    def _create_card(self, spec_id: int) -> None:
        from quenching.specs import cards
        client = number = None
        try:
            client = self.card()
            if client is None:
                return
            number = client.create(cards.card_state(self._newest([spec_id])[0][spec_id]))
            self.write_spec_now(spec_id, lambda info: set_frontmatter_record(
                info["text"], "card", {"number": number, "provider": client.provider}))
        except Exception as exc:    # the spec is written: nothing about its card undoes that
            cause = exc.err if isinstance(exc, BackendRefusal) else {"message": str(exc)}
            if number is not None and cause.get("code") != "sp-pg-unanswered":  # it may be recorded
                closed = client.close_orphan(number)
                cause = {**cause, "message": f"{cause.get('message')}; the card #{number} "
                         + ("was closed as not planned" if closed else "is an orphan to close by hand")}
            cards.report([cards.card_refusal(spec_id, "created", cause, self.place).err])

    def _adopt_card(self, spec_id: int, number: int) -> None:
        from quenching.specs import cards
        client = None
        try:
            info = self._newest([spec_id])[0][spec_id]
            client = self.card()
            client.update(number, cards.card_state(info))
        except Exception as exc:
            cause = exc.err if isinstance(exc, BackendRefusal) else {"message": str(exc)}
            if client is not None:
                cause = {**cause, "way": client.mark_way(number)}
            cards.report([cards.card_refusal(spec_id, "rewritten as a thin card", cause, self.place).err])

    def _newest(self, ids: list[int], holding: list[int] = ()) -> tuple[dict[int, dict], dict, list[int]]:
        """`(info of each, the index, the composites)` as everybody sees them now, read for a card:
        `ids`, the open specs whose task rows list one of `holding`, and the members of all of them."""
        self._last = None
        state = self._current()
        with self._working_on(state):
            def derive(wanted) -> dict[int, dict]:
                held = [(i, state.specs()[i][0]) for i in sorted(wanted) if i in state.specs()]
                state.texts([f"{PHASE_DIRS[phase]}/{i}.md" for i, phase in held])
                return {i: self._derive(state, i, phase, f"{PHASE_DIRS[phase]}/{i}.md") for i, phase in held}

            holders = state._ask(
                "select jsonb_agg(distinct t.spec) from quenching.spec_task t join quenching.spec s on "
                "s.repository = t.repository and s.id = t.spec where t.repository = r.name and s.phase = "
                "'plans' and t.member in (select jsonb_array_elements_text($2::jsonb))",
                json.dumps([str(i) for i in holding])) if holding else []
            docs = derive(set(ids) | set(holders))
            members = {int(k) for info in docs.values() for i in parse_items(info)
                       if (k := str(i["spec"])).isdigit() and str(int(k)) == k}
            docs.update(derive(members - docs.keys()))
            return docs, state.specs(), holders

    def _follow_cards(self, written: list[tuple[int, str, str, str]]) -> None:
        """The cards of one write that landed: `written` is `(id, its path before, its text before,
        its text after)` of each document it changed. The same facts decide as on git. What the
        card says is read again, so that of two processes the later one leaves the newest."""
        from quenching.specs import cards

        def facts(info: dict) -> tuple[bool, bool]:
            status = own_status(info, member_state(info))
            return status in ("in-progress", "ready", "unmerged"), status == "done"

        def derive(spec_id: int, path: str, text: str) -> dict:
            phase = "archive" if path.startswith(PHASE_DIRS["archive"] + "/") else "plans"
            return derive_info(self._descriptor(spec_id, phase, path), text)

        changed: dict[int, dict] = {}
        moved: list[int] = []
        for spec_id, path, before, after in written:
            old, new = derive(spec_id, path, before), derive(spec_id, path, after)
            turned = facts(old) != facts(new) or old["phase"] != new["phase"]
            if turned:
                moved.append(spec_id)
            if turned or cards.lifecycle_key(old) != cards.lifecycle_key(new) or \
                    parse_items(old) != parse_items(new):
                changed[spec_id] = old
        if not changed:
            return
        unresolved = client = None
        try:
            client = self.card()
            if client is None:
                return
        except BackendRefusal as exc:
            unresolved = exc.err
        docs, index, holders = self._newest(list(changed), moved)
        pairs = [(old, docs[i]) for i, old in changed.items() if i in docs]
        # A reviewed or executing composite keeps its lane whatever its members do.
        pairs += [(docs[i], docs[i]) for i in holders if i not in changed and i in docs
                  and not docs[i]["frontmatter"].get("reviewed") and docs[i]["stage"] != "executing"]
        pairs.sort(key=lambda pair: int(pair[1]["id"]))
        cards.report(self._card_transitions(
            pairs, unresolved, cards.member_rows([new for _, new in pairs], index, docs),
            cards.member_rows([old for old, _ in pairs], index, {**docs, **changed})))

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
                    before = self._documents_before(judged, changes)
                    said = self._send(judged.expected(), self._encoded(changes))
            except _Moved:
                said = {}
            self._last = None
            if "revision" in said:
                try:
                    self._follow_cards(before)
                except Exception as exc:    # the write landed, whatever becomes of its cards
                    from quenching.specs import cards
                    cause = exc.err if isinstance(exc, BackendRefusal) else {"message": str(exc)}
                    cards.report([cards.card_refusal(spec_id, "updated", cause, self.place).err
                                  for spec_id, *_ in before])
                return {path: blob_id(value) for path, value in changes.items() if value is not None}
            if "state" in said:
                if said["state"] is None:
                    raise self.no_repository()
                self.met_closed = True
                raise _refusal("sp-pg-denied", f"the repository '{self.repository}' is marked "
                               f"`{said['state']}` in the database and takes no write; nothing was written")

    def _documents_before(self, judged: _Judged, changes: dict) -> list[tuple[int, str, str, str]]:
        """`(id, path, text before, text after)` of each document the write changes that was there,
        as the snapshot of the write read it. A store with no repository writes no card."""
        if not self.repo_root:
            return []
        out = []
        held = judged.base.specs()
        for path, text in changes.items():
            spec_id = _spec_id(path)
            if spec_id is None or text is None or spec_id not in held:
                continue
            old = f"{PHASE_DIRS[held[spec_id][0]]}/{spec_id}.md"
            out.append((spec_id, path, judged.base.text(old), text))
        return out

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
            if _heading_refused(refused):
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
        require_store_writes()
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

    def _ask_landed(self, ident: str, lost: BackendRefusal) -> dict:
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
                    lines = [_line(raw) for raw in value.split(b"\n")[:-1]]
                    out["logs"].append({"path": path, "lines": lines, **_derived_lines(path, [t for t, _ in lines])})
            elif value is None:
                out["gone_files"].append(path)
            else:
                out["files"].append({"path": path, "version": blob_id(value), "text": value,
                                     "derived": {**derived_file(path, value), "derived_by": PRINT}})
        return out

    def _document(self, spec_id: int, path: str, text: str) -> dict:
        head, sections = split_document(text)
        phase = "archive" if path.startswith(PHASE_DIRS["archive"] + "/") else "plans"
        columns, tasks, info = derived_columns(spec_id, phase, text)
        lean = {name: derive(info) for name, derive in LEAN_FIELDS.items()}
        return {"id": spec_id, "phase": phase, "version": blob_id(text), "head": head,
                "sections": [list(section) for section in sections], "links": derived_links(info),
                "derived": {**columns, "lean": lean, "derived_by": PRINT}, "tasks": tasks}

    # -- the derived rows ----------------------------------------------------------- #
    def stale(self) -> dict:
        """`{specs, files, events}`: how many sources have no derived rows of this code."""
        return self.psql.ask(_STALE, self.repository, PRINT)

    def rebuild(self) -> dict:
        """Derive every row of the repository again, in batches. The documents are only read. One written
        meanwhile was derived by its own write, and its batch leaves it alone."""
        require_store_writes()
        if self.undecided:
            raise BackendRefusal(self.undecided)
        done = {"specs": 0, "files": 0, "events": 0}
        for name, query, cursor, derive in self._sources():
            last = None
            while batch := self.psql.ask(query, self.repository, *cursor(last)):
                self._send_derived({name: derive(batch)})
                done["events" if name == "logs" else name] += len(batch)
                last = batch[-1]
        return done

    def _sources(self):
        """`(key of the batch, its query, the cursor after a row, its rows)` of each kind of source."""
        size = REBUILD_BATCH
        specs = ("select coalesce(jsonb_agg(jsonb_build_array(g.id, g.phase, g.text) order by g.id), '[]') from "
                 "(select s.id, s.phase, s.head || coalesce((select string_agg(p.text, '' order by p.position) "
                 "from quenching.spec_section p where p.repository = s.repository and p.spec = s.id), '') as text "
                 "from quenching.spec s where s.repository = $1 and s.id > $2::integer order by s.id "
                 f"limit {size}) g")
        files = ("select coalesce(jsonb_agg(jsonb_build_array(g.path, g.version, g.text) order by g.path), '[]') "
                 "from (select f.path, f.version, f.text from quenching.store_file f where f.repository = $1 and "
                 f"f.path > $2 order by f.path limit {size}) g")
        logs = ("select coalesce(jsonb_agg(jsonb_build_array(g.path, g.position, g.text) order by g.path, "
                "g.position), '[]') from (select l.path, l.position, l.text from quenching.store_log l where "
                f"l.repository = $1 and l.path like '{activity.EVENTS_DIR}/%' and (l.path, l.position) > "
                f"($2, $3::integer) order by l.path, l.position limit {size}) g")

        def documents(batch: list) -> list[dict]:
            return [self._document(i, f"{PHASE_DIRS[phase]}/{i}.md", text) for i, phase, text in batch]

        def held_files(batch: list) -> list[dict]:
            return [{"path": path, "version": version,
                     "derived": {**derived_file(path, text), "derived_by": PRINT}}
                    for path, version, text in batch]

        def lines(batch: list) -> list[dict]:
            return [{"path": path, "from": position, **_derived_lines(path, [text])}
                    for path, position, text in batch]

        return (("specs", specs, lambda row: (str(row[0]) if row else "0",), documents),
                ("files", files, lambda row: (row[0] if row else "",), held_files),
                ("logs", logs, lambda row: (row[0], str(row[1])) if row else ("", "0"), lines))

    def _send_derived(self, rows: dict) -> None:
        """One batch of `store_rebuild`. It replaces what it writes, so a lost answer is sent again."""
        unanswered = 0
        for _ in self._laps("the rebuild kept losing to other writers"):
            try:
                said = self.psql.send("select quenching.store_rebuild($1, $2::jsonb)", self.repository,
                                      json.dumps(rows, ensure_ascii=False))
            except Unanswered as lost:
                unanswered += 1
                if unanswered > 1:
                    raise BackendRefusal(lost.err) from None
                continue
            except BackendRefusal as refused:
                if refused.err.get("sqlstate") in RETRY_STATES:
                    continue
                raise
            if "state" in said:
                if said["state"] is None:
                    raise self.no_repository()
                raise closed_store(said["state"], self.where)
            return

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


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _utc(column: str) -> str:
    """SQL for `column` written as a lease writes a moment."""
    return f"to_char({column} at time zone 'utc', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"


#: The database's clock, to the second, as every claim statement reads it.
_CLOCK = "date_trunc('second', clock_timestamp())"
#: One claim row as the `jsonb` a lease is read from.
_CLAIM = ("jsonb_build_object('spec', c.spec, 'holder', c.holder, 'label', c.label, 'stage', c.stage, "
          f"'acquired', {_utc('c.acquired')}, 'renewed', {_utc('c.renewed')}, 'expires', {_utc('c.expires')}, "
          "'version', c.version)")


class _Lease(claims.Lease):
    """A lease one clock writes and judges: no tolerance."""
    skew = datetime.timedelta(0)


def _lease(row: dict) -> _Lease:
    held = row.pop("version")
    lease = _Lease({key: value for key, value in row.items() if key != "label" or value})
    lease.held = held
    return lease


class PostgresClaims:
    """The claims of one repository, a row each (`claims.open_store`). What `read` answers beside a
    lease is the version of its row."""

    scope = "store"

    def __init__(self, store: PostgresBackend) -> None:
        self.store = store

    def _ask(self, sql: str, *values: str):
        try:
            return self.store.psql.ask(sql, self.store.repository, *values)
        except BackendRefusal as refused:
            raise claims.ClaimError(refused.err["message"], code=refused.err.get("code")) from None

    def now(self) -> datetime.datetime:
        said = self._ask(f"select to_jsonb({_utc(_CLOCK)}) from (select $1::text) as unused")
        return claims._parse(said)

    def _rows(self, spec_id: str | None = None) -> dict[str, _Lease]:
        where = "" if spec_id is None else " and c.spec = $2"
        rows = self._ask(f"select coalesce(jsonb_agg({_CLAIM} order by c.spec), '[]') from quenching.claim c "
                         f"where c.repository = $1{where}",
                         *(() if spec_id is None else (claims.canonical(spec_id),)))
        return {row["spec"]: _lease(row) for row in rows}

    def heads(self, spec_id: str | None = None) -> dict[str, str]:
        return {name: lease.held for name, lease in self._rows(spec_id).items()}

    def read(self, spec_id: str, me: str = "", own: bool = False) -> tuple[str | None, dict]:
        lease = self._rows(spec_id).get(claims.canonical(spec_id))
        return (None, {}) if lease is None else (lease.held, lease)

    def read_all(self) -> dict[str, tuple[str, dict]]:
        return {name: (lease.held, lease) for name, lease in self._rows().items()}

    def drop_others(self, spec_id: str) -> None:
        """A spec has one row, so there is no other."""

    def swap(self, spec_id: str, new: claims.Lease | None, expected: str | None) -> bool:
        """Compare-and-swap the row: True when it was written, False when another writer got there
        first. `new=None` deletes; `expected=None` demands there be no row. A lease read before
        goes back with its own moments; one just made gets them from the database's clock."""
        require_store_writes()
        if self.store.undecided:
            raise claims.ClaimError(self.store.undecided["message"], code=self.store.undecided["code"])
        spec = claims.canonical(spec_id)
        version = uuid.uuid4().hex
        try:
            written = self._send(spec, new, expected, version)
        finally:
            claims.invalidate()
        if written is None:
            self._refuse_closed()
            return False
        if new is not None:
            new.update(written)
            new.pop("version", None)
            new.held = version
            new.skew = _Lease.skew
        return True

    def _send(self, spec: str, new: claims.Lease | None, expected: str | None, version: str) -> dict | None:
        """The row as written, `{}` once deleted, None when nothing matched."""
        where = "c.repository = $1 and c.spec = $2"
        if new is None:
            sql = (f"delete from quenching.claim c where {where} and c.version = $3 "
                   "returning jsonb_build_object()")
            values = (spec, expected or "")
        else:
            whole = new.held is not None        # one read before keeps its moments
            minutes = round((claims._parse(new["expires"]) - claims._parse(new["renewed"])).total_seconds() / 60)
            values = (spec, new["holder"], new.get("label") or "", new["stage"], str(minutes), new["acquired"],
                      new["renewed"] if whole else "", new["expires"] if whole else "", version)
            renewed = "coalesce(nullif($8, '')::timestamptz, t.at)"
            expires = "coalesce(nullif($9, '')::timestamptz, t.at + make_interval(mins => $6::integer))"
            columns = "holder, label, stage, minutes, acquired, renewed, expires, version"
            given = f"$3, nullif($4, ''), $5, $6::integer, $7::timestamptz, {renewed}, {expires}, $10"
            open_ = f"r.name = $1 and r.state = '{OPEN_STATE}'"
            clock = f"(select {_CLOCK} as at) t"
            returning = f"returning {_CLAIM}"
            if expected is None:
                sql = (f"insert into quenching.claim as c (repository, spec, {columns}) select r.name, $2, "
                       f"{given} from quenching.repository r, {clock} where {open_} on conflict do nothing "
                       f"{returning}")
            else:
                sql = (f"update quenching.claim c set ({columns}) = row({given}) from quenching.repository r, "
                       f"{clock} where {where} and c.version = $11 and {open_} {returning}")
                values += (expected,)
        try:
            return self.store.psql.send(sql, self.store.repository, *values)
        except Unanswered as lost:
            unknown = claims.ClaimError(f"{lost.err['message']}; whether the claim was written is not known",
                                        code="sp-pg-unanswered")
            try:
                held = self._rows(spec).get(spec)
            except (BackendRefusal, claims.ClaimError):
                raise unknown from None
            if new is None and held is None:
                return {}
            if new is not None and held is not None and held.held == version:
                return {**held, "version": version}
            raise unknown from None
        except BackendRefusal as refused:
            if refused.err.get("sqlstate") in RETRY_STATES:
                return None
            raise claims.ClaimError(refused.err["message"], code=refused.err.get("code")) from None

    def _refuse_closed(self) -> None:
        """A swap that matched nothing on a repository that takes no write did not lose a race."""
        state = self._ask("select to_jsonb(r.state) from quenching.repository r where r.name = $1")
        if state is None:
            refused = self.store.no_repository().err
        elif state != OPEN_STATE:
            refused = closed_store(state, self.store.where).err
        else:
            return
        raise claims.ClaimError(refused["message"], code=refused.get("code"))


def open_claims(root: str) -> PostgresClaims:
    store, refusal = open_postgres_backend(root)
    if refusal:
        raise claims.ClaimError(refusal["message"], code=refusal.get("code"))
    return PostgresClaims(store)


def _heading_refused(refused: BackendRefusal) -> bool:
    """A heading over a page of the index is refused without the name of the index."""
    return any(said in refused.err["message"] for said in (HEADING_INDEX, "index row requires"))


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


#: `(root, address, password or the login of a host, repository) -> (store, refusal)`: each is opened once, and one that
#: did not open is not tried again by the same command. A root with no address has one of `None`.
_OPENED: dict[tuple, tuple] = {}


def open_postgres_backend(root: str) -> tuple[PostgresBackend | None, dict]:
    """The Postgres store the repository of `root` declares, or why it did not open."""
    from quenching.specs.store import postgres_address     # store imports this package
    address, repository, refusal = postgres_address(root)
    unaddressed = (root, None, None, None)
    if refusal:                                 # kept as one that did not open, for `opened_notice`
        _OPENED[unaddressed] = None, refusal
        return None, refusal
    _OPENED.pop(unaddressed, None)
    key = (root, address.conninfo(), address.login or address.password, repository)
    if key not in _OPENED:
        store = PostgresBackend(address, repository, find_repo_root(root))
        try:
            store.opens()
            _OPENED[key] = store, {}
        except BackendRefusal as refused:
            store.close()
            _OPENED[key] = None, refused.err
    if _OPENED[key][0] is not None:
        _OPENED[key][0].psql.idle_after(address.idle)
        _remember(root)
    return _OPENED[key]


def _remember(root: str) -> None:
    """A store that opened has answered a read, so this clone used Postgres (`store_mark`) when it is
    the repository's file that names it. A file that names it and was never answered leaves nothing."""
    document, info, _ = repository_document(root)
    if info["name"] == DEFAULT_PROVIDER and store_declaration(document) == "postgres":
        store_mark.note(*governed_checkouts(find_repo_root(root)))


def open_postgres_to_move(root: str, write: bool = False) -> tuple[PostgresBackend | None, dict]:
    """The Postgres store for who moves a store: an instance of its own, which reads a closed one too.
    Only a move that writes leaves the note of the clone, and only of an open store."""
    from quenching.specs.store import postgres_address
    address, repository, refusal = postgres_address(root)
    if refusal:
        return None, refusal
    store = PostgresBackend(address, repository, find_repo_root(root))
    store.heeds_mark = False
    try:
        store.opens()
    except BackendRefusal as refused:
        store.close()
        return None, refused.err
    if write and store.opened_open:
        _remember(root)
    return store, {}


def forget_failures() -> None:
    """Let the next command try again: a long-lived process outlives a database that was away."""
    for key, (store, _) in list(_OPENED.items()):
        if store is None or store.undecided or store.judge_again or store.met_closed:
            del _OPENED[key]


def opened_notice(root: str) -> dict | None:
    """The `read_notice` of the Postgres store of `root`, one that did not open included."""
    for key, (store, refusal) in _OPENED.items():
        if key[0] != root:
            continue
        if store is not None:
            return store.read_notice()
        return unread_notice(refusal)
    return None


def _derived_lines(path: str, texts: list[str | None]) -> dict:
    """What `store_derive` takes of the lines `texts` of a file: nothing for one that is not of the feed."""
    if activity.path_day(path) is None:
        return {}
    return {"derived_by": PRINT, "events": [None if text is None else derived_event(text) for text in texts]}


def _line(raw: bytes) -> list[str | None]:
    """`[text, None]`, or `[None, hex]` of a line with a byte that is no UTF-8."""
    try:
        return [raw.decode("utf-8"), None]
    except UnicodeDecodeError:
        return [None, raw.hex()]
