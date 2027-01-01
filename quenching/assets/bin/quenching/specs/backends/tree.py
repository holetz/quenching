"""The rules of the spec store, over whatever carries it.

The store is a set of paths, each holding one text:

    specs/<id>.md          an open spec (`plans`)
    specs/archive/<id>.md  an archived spec (`archive`)
    specs/artifacts/       what stands beside the documents: artifacts, elements, findings, logs
    specs/events/          the activity feed
    specs/.next-id         the next ID to allocate when no tracker owns identity
    quenching.json         the specs-axis configuration, under the `specs` namespace
    .migration.json        where the specs were moved from, with a hash per id (`migrate --to git`)

`TreeBackend` holds what a store does with them, once: a rule reads a `Snapshot` and hands `_store`
a function from a snapshot to the paths it changes. A transport inherits from it and answers the
contract, which docs/standards/architecture/spec-backend.md names under "What a store has to answer"."""
from __future__ import annotations

import hashlib
import json

from quenching.common.leak import guard_store_name, guard_store_write
from quenching.specs import requests as request_model
from quenching.specs.backends.base import (BackendRefusal, SpecBackend, artifact_owner,
                                           check_artifact, require_store_writes)
from quenching.specs.backends.lean_cache import LeanCache, lean_key
from quenching.specs.parse import PHASES, derive_info, derive_labels, resolve_one
from quenching.specs.parse.epics import presentation_level
from quenching.specs.requests import TRIAGE

SPECS_DIR = "specs"
PHASE_DIRS = {"plans": "specs", "archive": "specs/archive"}
ARTIFACTS_DIR = "specs/artifacts"
# The append-only logs (`quenching.specs.notes`): notes per day and clone, read marks per clone.
# Every point of the sync unites them by line id, so no side's line is ever dropped.
LOG_DIRS = {kind: f"{ARTIFACTS_DIR}/_{kind}" for kind in ("notes", "reads")}
COUNTER_PATH = "specs/.next-id"
CONFIG_PATH = "quenching.json"
RECORD_PATH = ".migration.json"
LOCATOR_PREFIX = "quenching:"

# Every derived field of a lean row: derived, demanded of a cached row and read from this one table,
# so a new field is recomputed instead of missing from a row another version cached.
LEAN_FIELDS = {
    "title": lambda info: info["frontmatter"].get("title", ""),
    "records": derive_labels,
    "epic": lambda info: info["frontmatter"].get("epic"),
    "workItemType": lambda info: info["frontmatter"].get("workItemType"),
    "level": presentation_level,
    "pendingRequest": lambda info: request_model.pending(info["frontmatter"]),
}


def _refusal(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


def blob_id(data: str | bytes, algo: str = "sha1") -> str:
    """The id git gives a text, calculated with no git: the version of a document on every store.
    It names the content and counts nothing, so what is cached under it holds on any store."""
    data = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.new(algo, f"blob {len(data)}".encode() + b"\0" + data).hexdigest()


def stale_write_refusal(spec_id: int, expected: str, actual: str | None, where: str) -> BackendRefusal:
    """The document changed in the store after the caller read it."""
    return _refusal(
        "sp-git-stale-write",
        f"spec {spec_id} changed {where} after it was read — expected blob "
        f"{expected[:12]}, found {(actual or 'none')[:12]}; re-read the spec and reapply the "
        "change instead of merging two documents automatically",
        id=spec_id, expectedBlob=expected, actualBlob=actual,
        remedy="re-read the spec and reapply the change")


def _is_log(path: str) -> bool:
    return path.startswith(tuple(d + "/" for d in LOG_DIRS.values()))


def _is_named(path: str) -> bool:
    """Whether a person chose the last segment of `path`: an artifact's name or an element's id.
    Every other path of the store is made of numbers, dates and the writer's token."""
    return path.startswith(ARTIFACTS_DIR + "/") and not _is_log(path)


def _spec_id(path: str) -> int | None:
    """The spec a store path belongs to: `specs/<id>.md` and `specs/archive/<id>.md` are one."""
    for phase_dir in PHASE_DIRS.values():
        rest = path[len(phase_dir) + 1:] if path.startswith(phase_dir + "/") else ""
        if rest.endswith(".md") and rest[:-3].isdigit() and "/" not in rest:
            return int(rest[:-3])
    return None


def _spec_paths(spec_id: int) -> tuple[str, ...]:
    return tuple(f"{phase_dir}/{spec_id}.md" for phase_dir in PHASE_DIRS.values())


def _path_owner(path: str) -> int | None:
    """The spec a store path belongs to: one of its two documents, or anything under its
    artifact subtree. `_handoffs` and every other path belong to no spec."""
    spec_id = _spec_id(path)
    if spec_id is not None:
        return spec_id
    rest = path[len(ARTIFACTS_DIR) + 1:] if path.startswith(ARTIFACTS_DIR + "/") else ""
    owner = rest.split("/", 1)[0]
    return int(owner) if owner.isdigit() else None


def index_of(paths) -> dict[int, tuple[str, str]]:
    """`id -> (phase, path)` of the documents among `paths`; an open copy wins over an archived one
    of the same ID."""
    found: dict[int, tuple[str, str]] = {}
    for phase in ("archive", "plans"):
        prefix = PHASE_DIRS[phase] + "/"
        for path in paths:
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):]
            if "/" in rest or not rest.endswith(".md") or not rest[:-3].isdigit():
                continue
            found[int(rest[:-3])] = (phase, path)
    return found


class Snapshot:
    """One state of the store, which never changes under its reader. What was read from it is
    remembered, so asking twice costs one read."""

    #: What two snapshots of the same state share, compared with `is`.
    state: object = None

    def paths(self, prefix: str = "", deep: bool = True) -> list[str]:
        """The paths that start with `prefix`; without `deep`, only those with no folder after it."""
        raise NotImplementedError

    def version(self, path: str) -> str | None:
        """The `blob_id` of what `path` holds, or None when nothing is there."""
        raise NotImplementedError

    def texts(self, paths: list[str]) -> dict[str, str]:
        """`path -> text` in one batch. Every path is one the snapshot holds."""
        raise NotImplementedError

    def raws(self, paths: list[str]) -> dict[str, bytes]:
        """`path -> bytes` in one batch: a log that a hand edit left with bytes that are no UTF-8
        is read, and written back, as it was."""
        raise NotImplementedError

    def readable(self, paths: list[str]) -> dict[str, str | None]:
        """`texts`, with None for one that nobody can read, which leaves the others."""
        raise NotImplementedError

    def text(self, path: str) -> str:
        return self.texts([path])[path]

    def raw(self, path: str) -> bytes:
        return self.raws([path])[path]

    def __contains__(self, path: str) -> bool:
        return self.version(path) is not None


def _text_of(snapshot: Snapshot, path: str) -> str | None:
    """The text at `path`, None when nothing is there."""
    return snapshot.text(path) if path in snapshot else None


def _config_document(snapshot: Snapshot) -> dict:
    held = _text_of(snapshot, CONFIG_PATH) or ""
    return json.loads(held) if held.strip() else {}


class TreeBackend(SpecBackend):
    """A spec store as its rules see it. A transport answers the methods of this first part, and
    inherits everything below them."""

    repo_root: str | None = None
    #: How a message names the store: what it is, where a thing in it is, and the short of it.
    place, where, called = "the store", "in the store", "the store"
    #: Whether a write is everybody's when it answers. False: it waits in this clone for a sync.
    commits_at_once = False

    def _view(self) -> Snapshot:
        """The state this process works on, its own unsent writes included."""
        raise NotImplementedError

    def _held(self) -> Snapshot | None:
        """What this store has with nobody asked, or None when it is known that there is none. It
        refuses when nobody can tell."""
        return self._view()

    def _fresh(self, spec_id: int | None = None) -> Snapshot:
        """What everybody sees now. Of a spec whose unsent write conflicts with it, `spec_id`, the
        document everybody sees."""
        return self._view()

    def _land(self, apply, message, sync: bool = True, **how) -> dict[str, str]:
        """Run `apply` over a snapshot and make its changes the store's, all or none: `_store` with
        its guards done. `apply` runs again when another writer came first, and a race that is lost
        for good refuses. Answers `path -> version` of each text written. A change is a text, None
        for a removal, or the bytes of a log."""
        raise NotImplementedError

    def _merge(self, path: str, read: str | None, mine: str, current: str) -> str | None:
        """The text to write at `path` when the document there moved since `mine` was made from
        `read`, or None to refuse the write."""
        return None

    def _reserve(self) -> tuple[int, str | None]:
        """`(the next id, why it may still collide)`, unique for every clone. An id of 0: this store
        allocates it with the document."""
        return 0, None

    def _writer(self) -> str:
        """The token of who writes, which names its files of the feed and of the logs."""
        raise NotImplementedError

    def _lean_cache_dir(self) -> str | None:
        """A folder of this machine for what is derived from the store, or None for no such cache."""
        return None

    def _land_new(self, apply, message, push: bool | str, unreserved: str | None) -> None:
        """Land a creation: sent at once when `push` is True. `unreserved`: why `_reserve` could not
        give an id of its own."""
        self._store(apply, message, sync=push is True)

    def _version_of(self, value: str | bytes, snapshot: Snapshot) -> str:
        """The version `value` will have once it is written over `snapshot`."""
        return blob_id(value)

    def _judged_again(self, apply, message: str, what: str, written: list[bool],
                      codes: tuple[str, ...]) -> None:
        """Send `apply` at once. A store that may have judged an old state judges again what was
        refused with one of `codes`, or needed no write (`written` stayed empty)."""
        self._send_at_once(apply, message, what)

    def _send_at_once(self, apply, message, what: str) -> None:
        """`_store` of a write that never waits in this clone; `what` names it in a refusal."""
        self._store(apply, message)

    # -- what every store inherits --------------------------------------------- #
    #: Why nobody knows that this store is the right one (`open_backend`): every write refuses with it.
    undecided: dict | None = None
    provisional: str | None = None      # why the last capture's id was not published
    # True while a long-lived reader answers a read: `read_specs` then derives only the documents whose
    # version changed since it last did. A version names one text, so nothing here is ever invalidated.
    keep_derived = False

    def __init__(self, repo_root: str | None = None) -> None:
        self.repo_root = repo_root
        self._reads = 0
        self._derived: dict[int, tuple[tuple[str, str], dict]] = {}   # spec id -> ((version, path), info)
        self._kept: dict[str, tuple] = {}       # name -> (key, what was made from it), `kept`
        self._indexed: tuple[object, dict] | None = None    # (state of a snapshot, its `_index`)
        self.ended_findings: list[dict] = []    # what the last `move_spec` did to the findings
        self.unsettled_findings: list[str] = [] # and the ids of its log it could not read

    def _store(self, apply, message, sync: bool = True, now: bool = False, **how) -> dict[str, str]:
        """The one write path. `apply(snapshot)` answers `(changes, None)`, the paths it changes, and
        raises to write nothing. `sync=False` lets the write wait in this clone, where the store has
        such a wait; `now` is judged on what everybody sees and never waits. Every `apply` records
        the activity events of what it changes in the same write (`_recording`), and the lock and
        the names are judged here, so no transport can forget them."""
        require_store_writes()
        if self.undecided:
            raise BackendRefusal(self.undecided)
        if apply is not None:
            apply = self._recording(apply)
        return self._land(apply, message, sync or now, **how)

    def _unknown(self, spec_id) -> BackendRefusal:
        return _refusal("sp-unknown-id", f"no spec with id '{spec_id}' {self.where}", id=spec_id)

    # -- the read model -------------------------------------------------------- #
    @staticmethod
    def _path(phase: str, spec_id: int) -> str:
        return f"{PHASE_DIRS[phase]}/{spec_id}.md"

    def _locator(self, path: str) -> str:
        """What a report shows a human of where `path` is."""
        return LOCATOR_PREFIX + path

    def _index(self, snapshot: Snapshot) -> dict[int, tuple[str, str]]:
        """`index_of` a snapshot."""
        return index_of([path for phase in ("archive", "plans")
                         for path in snapshot.paths(PHASE_DIRS[phase] + "/", deep=False)])

    def _read_index(self, snapshot: Snapshot) -> dict[int, tuple[str, str]]:
        """`_index` of a snapshot being read, made once while the same state is read again."""
        held = self._indexed
        if held is None or held[0] is not snapshot.state:
            held = self._indexed = (snapshot.state, self._index(snapshot))
        return held[1]

    def _descriptor(self, spec_id: int, phase: str, path: str) -> dict:
        return {"id": spec_id, "phase": phase, "folder": phase, "legacy": False,
                "path": self._locator(path)}

    def _derive(self, snapshot: Snapshot, spec_id: int, phase: str, path: str) -> dict:
        """The `info` of one document of `snapshot`; under `keep_derived` its derivation is reused
        while the version stands."""
        seen = (snapshot.version(path), path)
        held = self._derived.get(spec_id) if self.keep_derived else None
        if held is None or held[0] != seen:
            info = derive_info(self._descriptor(spec_id, phase, path), snapshot.text(path))
            info["_version"] = seen[0]
            if not self.keep_derived:
                return info
            held = self._derived[spec_id] = (seen, info)
        return {**held[1], "frontmatter": dict(held[1]["frontmatter"])}

    def kept(self, name: str, key, make, always: bool = False):
        """One value per `name`, only under `keep_derived`: a write and the CLI make their own.
        `always` keeps it without that."""
        if key is None or not (self.keep_derived or always):
            return make()
        held = self._kept.get(name)
        if held is None or held[0] != key:
            held = self._kept[name] = (key, make())
        return held[1]

    # -- the five primitives --------------------------------------------------- #
    def list_specs(self, phase: str | None = None, lean: bool = False,
                   requests: bool = False) -> list[dict]:
        """A pending request is left out unless `requests` asks for it (spec 3361)."""
        snapshot = self._view()
        index = self._read_index(snapshot)
        cache = None
        if lean:
            cache = LeanCache(self._lean_cache_dir())
            # Only what the cache has not derived yet is read: a warm listing loads no text.
            cold = [path for spec_phase, path in index.values()
                    if phase in (None, spec_phase)
                    and cache.get(lean_key(spec_phase, snapshot.version(path)), LEAN_FIELDS) is None]
            if cold:
                snapshot.texts(cold)
        rows = []
        texts = None
        if not requests and not lean and phase in (None, "plans"):
            # One batch for the open documents: what tells a request is in the text.
            texts = snapshot.texts([path for spec_phase, path in index.values()
                                    if spec_phase == "plans"])
        for spec_id, (spec_phase, path) in index.items():
            if phase is not None and spec_phase != phase:
                continue
            if texts is not None and spec_phase == "plans" and request_model.pending_text(texts[path]):
                continue
            row = self._descriptor(spec_id, spec_phase, path)
            if lean:
                key = lean_key(spec_phase, snapshot.version(path))
                fields = cache.get(key, LEAN_FIELDS)
                if fields is None:
                    info = self._derive(snapshot, spec_id, spec_phase, path)
                    fields = {name: derive(info) for name, derive in LEAN_FIELDS.items()}
                    cache.put(key, fields)
                if fields["pendingRequest"] and not requests and spec_phase == "plans":
                    continue
                row.update({"title": fields["title"],
                            "state": "closed" if spec_phase == "archive" else "open",
                            **{name: fields[name] for name in LEAN_FIELDS},
                            "records": list(fields["records"])})
            rows.append(row)
        if cache is not None:
            cache.save({lean_key(ph, snapshot.version(p)) for ph, p in index.values()})
        return sorted(rows, key=lambda r: (PHASES.index(r["phase"]), r["id"]))

    def read_spec(self, spec_id: str | int) -> tuple[dict | None, dict]:
        snapshot = self._view()
        # A second read in one process means a sweep (list --json, validate): load every document in
        # one batch instead of one at a time. An artifact is read only when something asks for it.
        self._reads += 1
        if self._reads == 2:
            snapshot.texts([path for phase_dir in PHASE_DIRS.values()
                            for path in snapshot.paths(phase_dir + "/", deep=False)
                            if _spec_id(path) is not None])
        spec, err = resolve_one(self.list_specs(requests=True), spec_id)
        if err:
            return None, err
        path = self._read_index(snapshot)[spec["id"]][1]
        info = derive_info(spec, snapshot.text(path))
        info["_version"] = snapshot.version(path)
        return info, {}

    def documents(self) -> list[str]:
        """The text of every spec of one snapshot, in one batch and underived."""
        snapshot = self._view()
        paths = [path for _, path in self._read_index(snapshot).values()]
        texts = snapshot.texts(paths)
        return [texts[path] for path in paths]

    def read_specs(self, spec_ids: list) -> dict[str, dict | None]:
        """N reads from ONE snapshot: one index, one batch of texts, no per-spec listing."""
        snapshot = self._view()
        index = self._read_index(snapshot)
        wanted = {str(s): index.get(int(s)) if str(s).isdigit() else None for s in spec_ids}
        snapshot.texts([hit[1] for hit in wanted.values() if hit])
        return {key: None if hit is None else self._derive(snapshot, int(key), *hit)
                for key, hit in wanted.items()}

    def archive_key(self) -> tuple[tuple[int, str], ...]:
        """`(id, version)` of every archived document."""
        snapshot = self._view()
        return tuple((i, snapshot.version(path))
                     for i, (phase, path) in self._read_index(snapshot).items() if phase == "archive")

    def read_archived_marked(self, marker: str) -> list[dict]:
        """One snapshot and one batch of texts; a document without `marker` is never parsed."""
        snapshot = self._view()
        hits = [(i, path) for i, (phase, path) in self._index(snapshot).items()
                if phase == "archive"]
        texts = snapshot.texts([path for _, path in hits])
        return [self._derive(snapshot, spec_id, "archive", path) for spec_id, path in hits
                if marker in texts[path]]

    def fetch_now(self) -> None:
        """Bring here what everybody sees, before a write judges what it expects. A store that
        cannot refuses, so nothing is written."""
        self._fresh()

    def read_spec_fetched(self, spec_id: int) -> dict | None:
        """The spec as everybody sees it now, this clone's unsent writes over it; everybody's own
        document when the two conflict. None when the store holds none. A store that does not
        answer refuses."""
        snapshot = self._fresh(spec_id)
        index = self._index(snapshot)
        if spec_id not in index:
            return None
        phase, path = index[spec_id]
        return derive_info(self._descriptor(spec_id, phase, path), snapshot.text(path))

    def write_spec_now(self, spec_id: int, judge) -> None:
        """One document rewritten and sent at once, nothing of it left in this clone when it is
        not: `judge(info)` answers the new text from what everybody sees with the unsent writes
        over it, again on every attempt, and raises to write nothing."""
        def apply(snapshot):
            index = self._index(snapshot)
            if spec_id not in index:
                raise self._unknown(spec_id)
            phase, path = index[spec_id]
            info = derive_info(self._descriptor(spec_id, phase, path), snapshot.text(path))
            if request_model.pending_text(info["text"]):
                raise BackendRefusal(request_model.refusal(spec_id))
            text = guard_store_write(judge(info), self.repo_root, info["text"], BackendRefusal)
            return {path: text}, None

        self._store(apply, f"write {spec_id}", now=True)

    def rewrite_specs(self, judge) -> None:
        """Several documents in ONE write sent at once: `judge({id: info})` gets every spec of
        the store, answers `{id: text}` and raises to write nothing. It runs again on a lost race,
        over the newer view, so it judges what everybody sees with the unsent writes over it."""
        written: list[bool] = []

        def apply(snapshot):
            index = self._index(snapshot)
            snapshot.texts([path for _, path in index.values()])
            docs = {str(i): self._derive(snapshot, i, *hit) for i, hit in index.items()}
            edited = judge(docs)
            for i, text in edited.items():
                if text != docs[i]["text"] and request_model.pending_text(docs[i]["text"]):
                    raise BackendRefusal(request_model.refusal(int(i)))
            changes = {index[int(i)][1]: guard_store_write(text, self.repo_root, docs[i]["text"],
                                                           BackendRefusal)
                       for i, text in edited.items()}
            if changes:
                written.append(True)
            return changes, None

        self._judged_again(apply, "rewrite", "a move", written,
                           ("sp-link-", "sp-epic-", "sp-unknown-", "sp-task", "sp-place-"))

    def write_spec(self, info: dict, text: str) -> None:
        self.write_specs([(info, text)])

    def write_specs(self, items: list[tuple[dict, str]]) -> None:
        """Replace N documents in ONE write — the batch a release stamp, a scrub or an agent-time
        run writes with; where a write waits for a sync, everybody sees it at the next one.

        Each item is checked against the version its `info` was read at, on every attempt: a
        document that changed under the caller refuses the whole batch, unless `_merge` joins it."""
        items = [(info, guard_store_write(text, self.repo_root, info.get("text"), BackendRefusal))
                 for info, text in items]

        def apply(snapshot):
            index = self._index(snapshot)
            changes: dict[str, str | None] = {}
            for info, text in items:
                spec_id = int(info["id"])
                if spec_id not in index:
                    raise self._unknown(spec_id)
                path = index[spec_id][1]
                current, version = snapshot.text(path), snapshot.version(path)
                expected = info.get("_version")
                if expected and version != expected:
                    text = self._merge(path, info.get("text"), text, current)
                    if text is None:
                        raise stale_write_refusal(spec_id, expected, version, self.where)
                if current != text:
                    if not info.get(TRIAGE) and request_model.pending_text(current):
                        raise BackendRefusal(request_model.refusal(spec_id))
                    changes[path] = text
            return changes, None

        ids = " ".join(str(int(info["id"])) for info, _ in items)
        versions = self._store(apply, f"write {ids}", sync=False)
        for info, _ in items:
            for path, version in versions.items():
                if path.endswith(f"/{int(info['id'])}.md"):
                    info["_version"] = version

    def create_spec(self, phase: str, text: str, spec_id: int | str | None = None,
                    push: bool | str = True) -> str:
        """Store a new spec and answer its locator. `spec_id` is for an ID the caller already owns;
        with none the counter allocates one in the same write.

        `push=False` lets the document wait in this clone for a sync, where the store has such a
        wait. `push="alone"` is the capture path: the document waits too, and its id is first
        reserved for every clone; when it cannot be, `provisional` says why it may still collide."""
        return self._create(phase, guard_store_write(text, self.repo_root, None, BackendRefusal),
                            spec_id, push)

    def _create(self, phase: str, text: str, spec_id: int | str | None,
                push: bool | str = True) -> str:
        allocated: dict[str, int] = {}
        number, unreserved = self._reserve() if push == "alone" and spec_id is None else (0, None)

        def apply(snapshot):
            ids = set(self._index(snapshot))
            highest = max(ids, default=0)
            held = (_text_of(snapshot, COUNTER_PATH) or "").strip()
            counter = int(held) if held.isdigit() else highest + 1
            if spec_id is None:
                new_id = number if number and number not in ids else max(counter, highest + 1)
            else:
                new_id = int(spec_id)
                if new_id in ids:
                    raise _refusal("sp-git-id-taken", f"spec {new_id} already exists {self.where}; "
                                   "nothing was written", id=new_id)
            allocated["id"] = new_id
            return {self._path(phase, new_id): text,
                    COUNTER_PATH: f"{max(counter, new_id + 1)}\n"}, None

        self._land_new(apply, lambda: f"create {allocated['id']}", push, unreserved)
        if number and number != allocated["id"]:
            unreserved = f"another write of this clone took id {number} first"
        if unreserved:
            self.provisional = unreserved
        return self._locator(self._path(phase, allocated["id"]))

    def _taken(self, snapshot: Snapshot, items: list[tuple[int, str, str]]) -> list[int]:
        """The ids of `items` under which `snapshot` holds another document or phase."""
        index = self._index(snapshot)
        texts = snapshot.texts([index[i][1] for i, _, _ in items if i in index])
        return [i for i, phase, text in items if i in index
                and (index[i][1] != self._path(phase, i) or texts[index[i][1]] != text)]

    def import_conflicts(self, items: list[tuple[int, str, str]]) -> list[int]:
        """The ids `import_specs` would refuse, without writing."""
        return self._taken(self._view(), items)

    def import_specs(self, items: list[tuple[int, str, str]],
                     config: dict | None = None, record: dict | None = None) -> list[str]:
        """Write N documents under THEIR OWN IDs in ONE write — the migration batch.

        `items` is `[(id, phase, text)]`. A document already there with the same text and phase is
        left alone, so a re-run is a no-op; one that differs refuses the whole batch, because a
        migration must never overwrite what the store already holds. `config`, when given, is the
        `specs` namespace written to the store's `quenching.json` in the SAME write; the file's
        other keys stay. `record`, when given, is what `migration_record` answers from then on,
        joined to the hashes already there; one that adds nothing leaves the date it has. Returns
        the paths written."""
        items = [(spec_id, phase, guard_store_write(text, self.repo_root, None, BackendRefusal))
                 for spec_id, phase, text in items]

        def apply(snapshot):
            conflicts = self._taken(snapshot, items)
            if conflicts:
                raise _refusal("sp-git-id-taken", f"{self.called} already holds different "
                               f"documents for spec(s) {', '.join(map(str, conflicts))}; "
                               "nothing was written", ids=conflicts)
            index = self._index(snapshot)
            changes: dict[str, str | None] = {self._path(phase, spec_id): text
                                              for spec_id, phase, text in items
                                              if spec_id not in index}
            if config is not None:
                rendered = json.dumps({**_config_document(snapshot), "specs": config},
                                      indent=2, ensure_ascii=False) + "\n"
                if _text_of(snapshot, CONFIG_PATH) != rendered:
                    changes[CONFIG_PATH] = rendered
            if any(path != CONFIG_PATH for path in changes):
                try:
                    counter = int((_text_of(snapshot, COUNTER_PATH) or "").strip())
                except ValueError:
                    counter = 0
                top = max([int(i) for i, _, _ in items] + list(index) + [0])
                changes[COUNTER_PATH] = f"{max(counter, top + 1)}\n"
            if record is not None:
                held = self._record(snapshot) or {}
                hashes = {**held.get("specs", {}), **record["specs"]}
                if any(held.get(k) != v for k, v in {**record, "specs": hashes}.items()
                       if k != "date"):
                    changes[RECORD_PATH] = json.dumps({**record, "specs": hashes}, indent=2,
                                                      ensure_ascii=False) + "\n"
            return changes, None

        written = self._store(apply, f"import {len(items)} specs")
        return sorted(path for path in written if _spec_id(path) is not None)

    def move_spec(self, info: dict, dest_phase: str) -> str:
        spec_id = int(info["id"])
        dest = self._path(dest_phase, spec_id)

        def apply(snapshot):
            index = self._index(snapshot)
            if spec_id not in index:
                raise self._unknown(spec_id)
            path = index[spec_id][1]
            if path == dest:
                return {}, None
            text = snapshot.text(path)
            if request_model.pending_text(text):
                raise BackendRefusal(request_model.refusal(spec_id))
            changes = {path: None, dest: text}
            self.ended_findings = self._end_findings(snapshot, changes, spec_id,
                                                      (dest_phase, text))
            return changes, None

        self.ended_findings, self.unsettled_findings = [], []
        verb = "archive" if dest_phase == "archive" else "restore"
        self._store(apply, f"{verb} {spec_id}")
        return self._locator(dest)

    def migration_record(self) -> dict | None:
        """What `migrate --to git` left in the store about the specs it moved: `{provider,
        source, date, specs: {id: hash}}`. None: no migration was made here. A record that cannot
        be read still says that one was, with no hash to compare."""
        return self._record(self._view())

    @staticmethod
    def _record(snapshot: Snapshot) -> dict | None:
        if RECORD_PATH not in snapshot:
            return None
        try:
            held = json.loads(snapshot.text(RECORD_PATH))
        except (ValueError, RecursionError):
            held = {}
        held = held if isinstance(held, dict) else {}
        return {**held, "specs": held["specs"] if isinstance(held.get("specs"), dict) else {}}

    # -- the artifact capability ----------------------------------------------- #
    @staticmethod
    def _artifact_path(spec_id: str | int | None, name: str) -> str:
        return f"{ARTIFACTS_DIR}/{artifact_owner(spec_id)}/{name}"

    def _attached(self, spec_id: str | int | None) -> None:
        """An artifact with no spec to attach to is a typo, never a standalone one."""
        if spec_id is not None and self.read_spec(spec_id)[1]:
            raise _refusal("sp-unknown-id", f"no spec with id '{spec_id}' to attach the "
                           "artifact to", id=spec_id)

    def _no_artifact(self, spec_id: str | int | None, name: str) -> BackendRefusal:
        return _refusal("sp-artifact-unknown", f"no artifact '{name}' for "
                        f"{artifact_owner(spec_id)} {self.where}")

    def list_artifacts(self, spec_id: str | int | None = None) -> list[dict]:
        self._attached(spec_id)
        prefix = self._artifact_path(spec_id, "")
        rows = [{"spec": None if spec_id is None else int(spec_id),
                 "name": path[len(prefix):], "path": self._locator(path)}
                for path in self._view().paths(prefix)]
        return sorted(rows, key=lambda row: row["name"])

    def read_artifact(self, spec_id: str | int | None, name: str) -> str:
        self._attached(spec_id)
        path = self._artifact_path(spec_id, name)
        snapshot = self._view()
        if path not in snapshot:
            raise self._no_artifact(spec_id, name)
        try:
            return snapshot.text(path)
        except UnicodeDecodeError:
            # The API refuses to write one, but a hand-made file can still be there.
            raise _refusal("sp-artifact-binary", f"artifact '{name}' for "
                           f"{artifact_owner(spec_id)} is not UTF-8 text; the store carries "
                           "text artifacts only")

    def write_artifact(self, spec_id: str | int | None, name: str, text: str) -> str:
        """One write that may wait for a sync, like a document: the next read sees it. The name and
        the size are refused before anything is hashed, and the text passes the same leak guard the
        document does."""
        self._attached(spec_id)
        path = self._artifact_path(spec_id, name)
        snapshot = self._view()
        if path not in snapshot:        # before the shape: that refusal repeats the name
            guard_store_name(name, self.repo_root, BackendRefusal)
        check_artifact(name, text)
        text = guard_store_write(text, self.repo_root, _text_of(snapshot, path), BackendRefusal)
        owner = artifact_owner(spec_id)
        self._store(lambda view: ({path: text}, None), f"artifact {owner} {name}", sync=False)
        return self._locator(path)

    def remove_artifact(self, spec_id: str | int | None, name: str) -> str:
        self._attached(spec_id)
        path = self._artifact_path(spec_id, name)
        if path not in self._view():
            raise self._no_artifact(spec_id, name)
        owner = artifact_owner(spec_id)
        self._store(lambda view: ({path: None}, None), f"artifact {owner} {name}", sync=False)
        return self._locator(path)
