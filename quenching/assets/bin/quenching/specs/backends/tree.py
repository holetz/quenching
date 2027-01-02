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
a function from a snapshot to the paths it changes. A transport inherits from it and answers
the methods of its first part."""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass

from quenching.common.leak import guard_store_name, guard_store_write
from quenching.common.output import say as print, shell_line, stderr
from quenching.specs import activity, elements
from quenching.specs import requests as request_model
from quenching.specs.backends.base import (STATED, BackendRefusal, SpecBackend, artifact_owner,
                                           check_artifact, require_store_writes, sections_of)
from quenching.specs.backends.lean_cache import LeanCache, lean_key
from quenching.specs.parse import PHASES, derive_info, derive_labels, resolve_one
from quenching.specs.parse import board_state_of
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
#: On the store branch, what marks a store that moved or is being filled: `{"state": …}`.
MOVED_PATH = "moved.json"
OPEN_STATE = "open"


#: Of a store that is being filled, and of one whose specs are in the other store by now.
RECEIVING_STATE, MOVED_STATE = "receiving", "moved"
#: The stores specs move between, by the word the repository's file names them with.
STORE_KINDS = ("git", "postgres")


def read_mark(text: str | None) -> dict:
    """The object of a `moved.json`, {} for none or for one nobody can read."""
    try:
        held = json.loads(text) if text is not None else {}
    except (ValueError, RecursionError):
        return {}
    return held if isinstance(held, dict) else {}


def closed_store(state: str | None, where: str, mark: dict | None = None) -> BackendRefusal:
    """The refusal of a store whose `state` is not the open one, one this `cq` does not know included.
    `mark` is its `moved.json`, of which only the name of a store and a date are ever repeated."""
    said = f"marked `{state}`" if state else "marked closed by a mark this `cq` cannot read"
    other = (mark or {}).get("to" if state == MOVED_STATE else "from")
    other = other if other in STORE_KINDS and state in (MOVED_STATE, RECEIVING_STATE) else None
    message = (f"the store {where} is {said}: its specs moved, or are being moved, to another store, so "
               "no spec was read or written here. Take the project configuration that names the new "
               "store, or update `cq` when it does not know the mark; writes this clone has not sent are kept")
    if other:
        day = str(mark.get("at"))
        day = f" on {day}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else ""
        here = next(kind for kind in STORE_KINDS if kind != other)
        to = other if state == MOVED_STATE else here
        finish = f"`{shell_line(['cq', 'specs', 'move-store', '--to', to, '--write'])}`"
        message = (f"the store {where} is {said}: its specs moved to the `{other}` store{day}, so no spec was "
                   f"read or written here. Take the project configuration that names `{other}`, or, when the "
                   f"move stopped halfway, run {finish}; writes this clone has not sent are kept, and "
                   "`cq specs move-store --carry` takes them there" if state == MOVED_STATE else
                   f"the store {where} is {said}: it is being filled from the `{other}` store, so no spec was "
                   f"read or written here. If that move stopped halfway, run {finish}")
    return BackendRefusal({"code": "sp-store-moved", "exit": 2, "state": state, "message": message,
                           **({"other": other} if other else {})})


RECORD_PATH = ".migration.json"
LOCATOR_PREFIX = "quenching:"
#: `info[BASE]`: the text the store gave with `info["_version"]`, which a merge starts from. No command changes it;
#: `info["text"]` is the command's to edit.
BASE = "_base"

#: What `surrogateescape` leaves of a byte that is not UTF-8.
_UNDECODED = re.compile("[\udc80-\udcff]")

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


def _specs_namespace(text: str | None) -> dict:
    """The `specs` object of a `quenching.json` text, or {}."""
    try:
        value = json.loads(text) if text is not None else {}
    except ValueError:
        return {}
    specs = value.get("specs") if isinstance(value, dict) else None
    return specs if isinstance(specs, dict) else {}


def _holds_config(text: str | None) -> bool:
    """Whether a `quenching.json` text can be read for its `specs` object; a blank one declares nothing."""
    try:
        value = json.loads(text) if text and text.strip() else {}
    except ValueError:
        return False
    specs = value.get("specs") if isinstance(value, dict) else False
    return specs is None or isinstance(specs, dict)


def _as_text(raw: bytes) -> str:
    """The text of a log. A byte that is no UTF-8 comes as a surrogate, and `_as_bytes` puts it back."""
    return raw.decode("utf-8", "surrogateescape")


def _as_bytes(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def unheld_refusal(unheld: list[tuple[str, str]], place: str) -> BackendRefusal:
    shown = "; ".join(f"{path}: {why}" for path, why in unheld[:20])
    more = f"; and {len(unheld) - 20} more" if len(unheld) > 20 else ""
    return _refusal("sp-move-unheld", f"{place} cannot hold, byte for byte, {len(unheld)} file(s) — {shown}{more}; "
                    "nothing was written: repair them in the store they are in",
                    paths=[path for path, _ in unheld])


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


def listed_milestones(config: str | None, repo_root: str | None) -> set[str]:
    """The milestones a configuration lists: the `quenching.json` of the store, else the repository file."""
    listed = _specs_namespace(config).get("milestones")
    if listed is None and repo_root:
        from quenching.common.config import repository_document
        obj, _info, _err = repository_document(repo_root)
        listed = (obj.get("specs") or {}).get("milestones") if isinstance(obj, dict) else None
    return {str(m.get("id")).strip() for m in listed if isinstance(m, dict)} if isinstance(listed, list) else set()


@dataclass(frozen=True)
class Whole:
    """Everything one store holds, as it was at one version of it."""
    state: str | None           # None: there is no such store yet
    mark: dict                  # its `moved.json`
    at: object                  # what `put_once` takes to say which version this was
    files: dict[str, bytes]     # the paths of the contract, `moved.json` apart
    versions: dict[str, str]    # `path -> version`, as the store itself names it


#: How many texts of a whole store are asked for at once: no answer of a server gets too large.
READ_AT_ONCE = 100


def _text_of(snapshot: Snapshot, path: str) -> str | None:
    """The text at `path`, None when nothing is there."""
    return snapshot.text(path) if path in snapshot else None


def _config_document(snapshot: Snapshot) -> dict:
    held = _text_of(snapshot, CONFIG_PATH) or ""
    return json.loads(held) if held.strip() else {}


def _element_paths(snapshot: Snapshot, kind: str) -> dict[str, str]:
    """`id -> path` of the elements of `kind`."""
    return {ident: path for path in snapshot.paths(elements.prefix(kind))
            if (ident := elements.ident_of(kind, path))}


#: What every folder a finding may be in starts with.
_FINDINGS = elements.prefix("finding")[:-1]


def _finding_places(snapshot: Snapshot) -> dict[str, list[str]]:
    return elements.finding_files(snapshot.paths(_FINDINGS))


class TreeBackend(SpecBackend):
    """A spec store as its rules see it. A transport answers the methods of this first part, and
    inherits everything below them."""

    holds_elements = True
    repo_root: str | None = None
    #: How a message names the store: what it is, where a thing in it is, and the short of it.
    place, where, called = "the store", "in the store", "the store"
    #: Whether a write is everybody's when it answers. False: it waits in this clone for a sync.
    commits_at_once = False

    # -- the card -------------------------------------------------------------- #
    def card(self):
        """The configured card client, or None when this store keeps no card."""
        return self._open_card()

    def _open_card(self):
        """The transport of `card`."""
        return None

    def _card_of(self, client, info: dict) -> int | None:
        """The number of the card to write for `info`, or None to write none. `client` is None when
        the declared one could not be resolved."""
        from quenching.specs import cards
        return cards.card_number(info)

    def read_card(self, number: int) -> dict:
        """`{title, body, closed}` of an existing tracker item, for `new --card <n>`."""
        client = self.card()
        if client is None:
            raise _refusal("sp-card-none", "no card provider is configured, so there is no "
                           "issue or work item to adopt; set `card` in the branch config")
        return client.read(int(number))

    def _card_transitions(self, pairs: list[tuple[dict, dict]],
                          unresolved: dict | None = None,
                          member_states: dict[str, list[dict]] | None = None,
                          old_states: dict[str, list[dict]] | None = None) -> list[dict]:
        """One request per spec whose lifecycle facts changed — after the write reached everybody, so
        a tracker failure never undoes the document and never turns the push into a failure: it
        is returned, one `sp-card-failed` entry per spec, for the caller to report beside it.
        `unresolved` is the refusal of a card client that could not be resolved: every
        transition fails with it as its cause, and no request is made.

        `member_states` maps a composite id to its member rows at the pushed commit and
        `old_states` at the previous tip: a composite is also asked when its lane differs."""
        from quenching.specs import cards
        client = None if unresolved else self.card()
        if client is None and not unresolved:
            return []
        failures = []
        for old, new in pairs:
            rows = (member_states or {}).get(str(new["id"]))
            if cards.lifecycle_key(old, rows) == cards.lifecycle_key(new, rows) \
                    and board_state_of(old, (old_states or {}).get(str(old["id"]))) \
                    == board_state_of(new, rows):
                continue
            number = self._card_of(client, new)
            if number is None:
                continue
            cause = unresolved
            if client is not None:
                try:
                    if not (cause := self._not_rewritten(client, number)):
                        client.update(number, cards.card_state(new, rows))
                except BackendRefusal as exc:
                    cause = exc.err
            if cause:
                failures.append(cards.card_refusal(new["id"], "updated", cause, self.place).err)
        return failures

    def _not_rewritten(self, client, number: int) -> dict | None:
        """Why the card `number` is left as it is, or None. A store that trusts its numbers asks nothing."""
        return None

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

    def _standing(self) -> tuple[str | None, dict, object, Snapshot]:
        """`(state, mark, at, snapshot)` of what everybody sees now, a store that is not open included,
        and with no unsent write over it."""
        return OPEN_STATE, {}, None, self._view()

    def _put_once(self, at: object, changes: dict[str, bytes | None], said: str) -> bool:
        """Make `changes` the store's in ONE attempt, only while it is still at `at`: never again over a
        newer state. False when it was no longer there; a refusal when nobody knows, or when the store
        would not take it. A file of lines is replaced, and `moved.json` decides the state."""
        raise NotImplementedError

    def _unheld(self, files: dict[str, bytes]) -> list[tuple[str, str]]:
        """`(path, why)` of each file this store cannot give back with the same bytes."""
        return []

    def _merge(self, path: str, read: str | None, mine: str, current: str, stated: tuple = ()) -> str | None:
        """The text to write at `path` when the document there moved since `mine` was made from
        `read`, or None to refuse the write. `stated`: the sections the write says, changed or not."""
        return None

    def _lean_rows(self, snapshot: Snapshot) -> LeanCache:
        """Where the rows of a lean listing are kept, by phase and version."""
        return LeanCache(self._lean_cache_dir())

    def _stale(self, spec_id: int, info: dict, mine: str, current: str, version: str | None) -> BackendRefusal:
        """The refusal of a write over a document that moved since `info` was read, and that `_merge` could not
        join."""
        return stale_write_refusal(spec_id, info["_version"], version, self.where)

    def _reserve(self) -> tuple[int, str | None]:
        """`(the next id, why it may still collide)`, unique for every clone. An id of 0: this store
        allocates it with the document."""
        return 0, None

    def _writer(self) -> str:
        """The token of who writes, which names its files of the feed and of the logs."""
        raise NotImplementedError

    def _config_text(self, ask: bool = False) -> str | None:
        """The raw `quenching.json` as a read sees it, or None; with `ask`, as of a read that may
        ask everybody."""
        return _text_of(self._view(), CONFIG_PATH)

    def _signature(self) -> tuple[str, str]:
        """`(name, e-mail)` this machine signs a write with, "" for what it does not say."""
        return "", ""

    def _finding_index(self) -> str | None:
        """The file of this machine for the index of the findings that left the open ones
        (`finding_index`), or None to read them all."""
        return None

    def _lean_cache_dir(self) -> str | None:
        """A folder of this machine for what is derived from the store, or None for no such cache."""
        return None

    def read_notice(self) -> dict | None:
        """The refused read that still stands, as a command shows it, or None."""
        return None

    def shown_refusal(self, message: str) -> str:
        """A refusal's message with nothing that is only this machine's."""
        return message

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
    #: False in the one instance that moves a store, which reads and writes one that is closed.
    heeds_mark = True
    #: This process met the store closed: its next command opens what the repository's file names by then.
    met_closed = False
    provisional: str | None = None      # why the last capture's id was not published
    # True while a long-lived reader answers a read: `read_specs` then derives only the documents whose
    # version changed since it last did. A version names one text, so nothing here is ever invalidated.
    keep_derived = False

    read_refusal: dict | None = None    # the refused read that still stands, for `read_notice`
    #: The text `read_config` or `held_config` last answered from.
    config_read: str | None = None
    _config_warned = False
    # What the elements read could not give. A store that answers again says nothing about it, so it
    # is kept apart and only a new read of the elements clears it.
    element_refusals: dict = {}      # kind -> refusal; replaced, never mutated

    def __init__(self, repo_root: str | None = None) -> None:
        self.repo_root = repo_root
        self._reads = 0
        self._derived: dict[int, tuple[tuple[str, str], dict]] = {}   # spec id -> ((version, path), info)
        self._kept: dict[str, tuple] = {}       # name -> (key, what was made from it), `kept`
        self._indexed: tuple[object, dict] | None = None    # (state of a snapshot, its `_index`)
        self._actor_memo: tuple[tuple, dict] | None = None
        self._filed: tuple[object, dict] | None = None      # (state of a snapshot, its findings)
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
            info["_version"], info[BASE] = seen[0], info["text"]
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
        cache = self._lean_rows(snapshot) if lean else None
        index = self._read_index(snapshot)
        if cache is not None:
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
        info["_version"], info[BASE] = snapshot.version(path), info["text"]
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

    def read_sections(self, headings: list[str], phase: str | None = None) -> dict[int, dict[str, str]]:
        """One snapshot and one batch of texts, and no document is derived."""
        snapshot = self._view()
        paths = {i: path for i, (held, path) in self._read_index(snapshot).items()
                 if phase in (None, held)}
        texts = snapshot.texts(list(paths.values()))
        return {i: sections_of(texts[path], headings) for i, path in sorted(paths.items())
                if path.startswith(PHASE_DIRS["archive"]) or not request_model.pending_text(texts[path])}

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
        return self._spec_in(self._fresh(spec_id), spec_id)

    def _spec_in(self, snapshot: Snapshot, spec_id: int) -> dict | None:
        """The spec as `snapshot` holds it, or None."""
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
        items = [(info, guard_store_write(text, self.repo_root, info.get(BASE), BackendRefusal))
                 for info, text in items]

        joined: dict[int, str] = {}         # what a writer wrote of a document that now says more

        def apply(snapshot):
            joined.clear()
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
                    mine, text = text, self._merge(path, info.get(BASE), text, current, info.get(STATED, ()))
                    if text is None:
                        raise self._stale(spec_id, info, mine, current, version)
                    joined[spec_id] = mine
                if current != text:
                    if not info.get(TRIAGE) and request_model.pending_text(current):
                        raise BackendRefusal(request_model.refusal(spec_id))
                    changes[path] = text
            return changes, None

        ids = " ".join(str(int(info["id"])) for info, _ in items)
        versions = self._store(apply, f"write {ids}", sync=False)
        for info, text in items:
            info.pop(STATED, None)          # of this write alone
            spec_id = int(info["id"])
            # The writer goes on from its own text: read as the joined one, its next write would undo the other's.
            mine = joined.get(spec_id)
            version = blob_id(mine) if mine is not None else next(
                (v for path, v in versions.items() if path.endswith(f"/{spec_id}.md")), None)
            if version is not None:
                info.update({"text": text if mine is None else mine, "_version": version,
                             BASE: text if mine is None else mine})

    def create_spec(self, phase: str, text: str, spec_id: int | str | None = None,
                    card: int | None = None, push: bool | str = True) -> str:
        """Store a new spec and answer its locator. `spec_id` is for an ID the caller already owns;
        with none the counter allocates one in the same write.

        `push=False` lets the document wait in this clone for a sync, where the store has such a
        wait. `push="alone"` is the capture path: the document waits too, and its id is first
        reserved for every clone; when it cannot be, `provisional` says why it may still collide.
        `card=<n>` adopts that tracker item as the spec's card."""
        text = guard_store_write(self._with_card(text, card), self.repo_root, None, BackendRefusal)
        locator = self._create(phase, text, spec_id, push)
        self._card_new_spec(locator, card, spec_id)
        return locator

    def _with_card(self, text: str, card: int | None) -> str:
        """`text` naming the adopted item `card`, where this store keeps cards."""
        if card is not None:
            raise _refusal("sp-card-none", "--card needs a card provider; none is configured")
        return text

    def _card_new_spec(self, locator: str, card: int | None, spec_id: int | str | None) -> None:
        """The card of a spec just written, where this store keeps cards."""

    def _create(self, phase: str, text: str, spec_id: int | str | None,
                push: bool | str = True) -> str:
        allocated: dict[str, int] = {}
        number, unreserved = self._reserve() if push == "alone" and spec_id is None else (0, None)

        def apply(snapshot):
            ids = self._index(snapshot)
            held = (_text_of(snapshot, COUNTER_PATH) or "").strip()
            counter = int(held) if held.isdigit() else max(ids, default=0) + 1
            if spec_id is None:         # a reserved number asks for one id, and not for all of them
                new_id = number if number and number not in ids else max(counter, max(ids, default=0) + 1)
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

    def move_spec(self, info: dict, dest_phase: str, text: str | None = None) -> str:
        spec_id = int(info["id"])
        dest = self._path(dest_phase, spec_id)
        if text is not None:
            text = guard_store_write(text, self.repo_root, info.get(BASE), BackendRefusal)

        def apply(snapshot):
            index = self._index(snapshot)
            if spec_id not in index:
                raise self._unknown(spec_id)
            path = index[spec_id][1]
            if path == dest and text is None:
                return {}, None
            current, version = snapshot.text(path), snapshot.version(path)
            if path == dest:            # somebody else moved it, with other words
                raise self._stale(spec_id, info, text, current, version)
            if request_model.pending_text(current):
                raise BackendRefusal(request_model.refusal(spec_id))
            new = current
            if text is not None:
                new = text if version == info["_version"] else self._merge(path, info.get(BASE), text, current)
                if new is None:
                    raise self._stale(spec_id, info, text, current, version)
            changes = {path: None, dest: new}
            self.ended_findings = self._end_findings(snapshot, changes, spec_id,
                                                      (dest_phase, new))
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

    # -- the store whole --------------------------------------------------------- #
    def read_whole(self, texts: bool = True) -> Whole:
        """Everything the store holds, whatever its state; without `texts`, only the versions."""
        state, mark, at, snapshot = self._standing()
        paths = sorted(path for path in snapshot.paths() if path != MOVED_PATH)
        files: dict[str, bytes] = {}
        for start in range(0, len(paths) if texts else 0, READ_AT_ONCE):
            files.update(snapshot.raws(paths[start:start + READ_AT_ONCE]))
        return Whole(state, mark, at, files, {path: snapshot.version(path) for path in paths})

    def _judge_sent(self, at: object, changes: dict[str, bytes | None]) -> None:
        """Refuse what the repository's own list keeps out of a store that anyone may read."""

    def standing(self) -> Snapshot:
        """What everybody sees now, with no unsent write over it."""
        return self._standing()[3]

    def judge(self, held: Whole, files: dict[str, bytes]) -> dict[str, bytes | None]:
        """What changes when `files` become all the store holds, or the refusal of what it cannot take."""
        if self.undecided:
            raise BackendRefusal(self.undecided)
        if unheld := self._unheld(files):
            raise unheld_refusal(unheld, self.place)
        changes = {path: files.get(path) for path in held.files.keys() | files.keys()
                   if held.files.get(path) != files.get(path)}
        self._judge_sent(held.at, changes)
        return changes

    def put_once(self, held: Whole, mark: dict | None, files: dict[str, bytes] | None = None) -> bool:
        """Put `mark` on the store that was read as `held`, or take its mark off with None, and with
        `files` make them all it holds, in ONE attempt: False when the store is no longer as it was
        read, and then nothing of it changed. No event is recorded and no text is changed: a move
        gives back the bytes it took."""
        require_store_writes()
        if self.undecided:
            raise BackendRefusal(self.undecided)
        changes = {} if files is None else self.judge(held, files)
        if mark is not None or held.mark or held.state not in (OPEN_STATE, None):
            changes[MOVED_PATH] = None if mark is None else \
                (json.dumps(mark, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        said = "open the store" if mark is None else f"mark the store {mark['state']}"
        return self._put_once(held.at, changes, said)

    def land_waiting(self, changes: dict[str, bytes | None], seen: dict[str, str | None]) -> bool:
        """Land the writes another store kept waiting, while each document is at the version `seen` says;
        False when one is not. They bring their own events, so none is recorded."""
        require_store_writes()
        if self.undecided:
            raise BackendRefusal(self.undecided)
        if unheld := self._unheld({path: raw for path, raw in changes.items() if raw}):
            raise unheld_refusal(unheld, self.place)
        lines = {path for path in changes if _is_log(path) or activity.is_event_path(path)}
        ready = {path: raw if raw is None or path in lines else raw.decode("utf-8")
                 for path, raw in changes.items() if raw is None or raw or path not in lines}
        moved = []

        def apply(snapshot):
            moved[:] = [path for path in ready if path not in lines and path != COUNTER_PATH
                        and snapshot.version(path) != seen[path]]
            return ({} if moved else ready), None

        self._land(apply, "carry", sync=False)
        return not moved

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

    # -- elements -------------------------------------------------------------- #
    def list_elements(self, kind: str) -> tuple[list[dict], list[str]]:
        """`(elements, unreadable ids)` of one kind, by id, read in one batch."""
        snapshot = self._view()
        found = sorted(_element_paths(snapshot, kind).items())
        texts = snapshot.texts([path for _, path in found])
        rows = [(ident, elements.parse(texts[path], ident)) for ident, path in found]
        return ([row for _, row in rows if row is not None],
                [ident for ident, row in rows if row is None])

    def update_element(self, kind: str, ident: str, change, sync: bool = True,
                       reads: str | None = None, beside: str | None = None) -> None:
        """Write one element, and the `specs` configuration with it, in ONE write.

        `change(element, specs)` gets the element (None when there is none) and the `specs`
        namespace of the store's `quenching.json`, and returns `(element, specs)`: an element
        of None removes the file, a `specs` of None leaves the configuration alone. It runs
        again on a lost race, over the newer view, so it must derive everything from its
        arguments. `sync=False` leaves the write pending, like a spec's. With `reads`, the name
        of a spec artifact, `change` also gets `{spec id: text}` of that artifact, from the same
        view the write lands on; with `beside`, another kind, `{id: element or None}` of it."""
        path = elements.element_path(kind, ident)

        def apply(snapshot):
            previous = _text_of(snapshot, path)
            current = elements.parse(previous, ident)
            if previous is not None and current is None:
                raise _refusal("sp-element-unreadable", f"{path} {self.where} is "
                               "no JSON object; nothing was written")
            document = _config_document(snapshot)
            extra = (self._spec_artifacts(snapshot, reads),) if reads else ()
            if beside:
                paths = _element_paths(snapshot, beside)
                texts = snapshot.texts(list(paths.values()))
                extra += ({other: elements.parse(texts[p], other) for other, p in paths.items()},)
            element, specs = change(current, dict(document.get("specs") or {}), *extra)
            changes: dict[str, str | None] = {}
            self._element_change(changes, path, ident, previous, current, element)
            self._config_change(changes, document, specs)
            return changes, None

        if sync:
            self._send_at_once(apply, f"element {kind} {ident}", "an element write")
        else:
            self._store(apply, f"element {kind} {ident}", sync=False)

    def update_elements(self, kind: str, change, label: str) -> None:
        """Write any number of elements, and the `specs` configuration with them, in ONE write
        sent at once.

        `change(elements, specs)` gets every element of the kind by id and returns
        `({id: element}, specs)`, read as `update_element` reads them; it runs again on a lost
        race. One element nobody can read refuses the whole write: it can be neither kept in
        place nor moved."""
        def apply(snapshot):
            paths = _element_paths(snapshot, kind)
            texts = snapshot.texts(list(paths.values()))
            held = {ident: (path, texts[path]) for ident, path in paths.items()}
            current = {ident: elements.parse(text, ident) for ident, (_, text) in held.items()}
            unread = sorted(ident for ident, element in current.items() if element is None)
            if unread:
                raise _refusal("sp-element-unreadable", f"the element of {kind} "
                               f"`{'`, `'.join(unread)}` {self.where} is no JSON "
                               "object; nothing was written", ids=unread)
            document = _config_document(snapshot)
            wanted, specs = change(dict(current), dict(document.get("specs") or {}))
            changes: dict[str, str | None] = {}
            for ident, element in wanted.items():
                path, previous = held.get(ident, (elements.element_path(kind, ident), None))
                self._element_change(changes, path, ident, previous, current.get(ident), element)
            self._config_change(changes, document, specs)
            return changes, None

        self._send_at_once(apply, label, "an element write")

    def _element_change(self, changes: dict, path: str, ident: str, previous: str | None,
                        current: dict | None, element: dict | None, moved: bool = False) -> None:
        if element is None and previous is not None:
            changes[path] = None
        elif element is not None and (moved or element != current):
            # Each text is judged as it was given: inside the JSON a line break is `\n`, whose
            # letter hides the start of a token from the gate. What was held already stays.
            held: set[str] = set()
            elements.map_texts(current, held.add)
            element = elements.map_texts(element, lambda said: said if said in held else
                                         guard_store_write(said, self.repo_root, None,
                                                           BackendRefusal))
            text = guard_store_write(elements.render(element), self.repo_root, previous,
                                     BackendRefusal)
            check_artifact(ident + ".json", text)
            changes[path] = text

    @staticmethod
    def _config_change(changes: dict, document: dict, specs: dict | None) -> None:
        if specs is not None and specs != (document.get("specs") or {}):
            changes[CONFIG_PATH] = json.dumps({**document, "specs": specs}, indent=2,
                                              ensure_ascii=False) + "\n"

    def author(self) -> str | None:
        """Who an element's history names: the directory person, else the name this machine signs with, which is
        never given where a host answers for the person of the request."""
        from quenching.specs.directory import ACTING
        person = self._event_actor().get("actor") or {}
        if person.get("id") or ACTING.get() is not None:
            return person.get("id")
        name = self._signature()[0]
        return name if name and "@" not in name else None

    @property
    def element_refusal(self) -> dict | None:
        """What `read_elements` still could not give, over every kind, or None."""
        said = [self.element_refusals[kind] for kind in sorted(self.element_refusals)]
        if not said:
            return None
        return {**said[0], "message": "; ".join(str(r.get("message")) for r in said)}

    def _element_read(self, kind: str, refusal: dict | None) -> None:
        others = {k: v for k, v in self.element_refusals.items() if k != kind}
        self.element_refusals = {**others, kind: refusal} if refusal else others

    def read_elements(self, kind: str) -> tuple[list[dict], list[str]]:
        """`list_elements` that never raises: what the store cannot give is left out and said by
        `read_notice`, a refused fetch as `read_refusal`, the rest under the kind in
        `element_refusals`, so reading one kind never clears what another could not read."""
        try:
            rows = self.list_elements(kind)
            self._element_read(kind, None)
            return rows
        except BackendRefusal as refused:
            if refused.kind == "unreachable":
                self.read_refusal = refused.err     # only a fetch that answers clears it
        # One element the store cannot give must not empty the list: read them one by one.
        texts, lost = {}, {}
        try:
            snapshot = self._view()
            for ident, path in _element_paths(snapshot, kind).items():
                try:
                    texts[ident] = snapshot.text(path)
                except BackendRefusal as refused:
                    lost[ident] = refused.err
        except BackendRefusal as refused:
            if refused.kind == "unreachable":
                self.read_refusal = refused.err
            else:
                self._element_read(kind, refused.err)
            return [], []
        if lost:
            first = next(iter(lost.values()))
            self._element_read(kind, {
                "code": first.get("code"), "remedy": first.get("remedy"), "ids": sorted(lost),
                "message": f"{kind} {', '.join(f'`{i}`' for i in sorted(lost))} could not be "
                           f"read and is left out: {first.get('message')}"})
        else:
            self._element_read(kind, None)
        rows = [(ident, elements.parse(texts[ident], ident)) for ident in sorted(texts)]
        return ([row for _, row in rows if row is not None],
                [ident for ident, row in rows if row is None])

    # -- findings (`quenching.specs.findings`) ---------------------------------- #
    def list_findings(self, closed: bool = False, ident: str | None = None,
                      spec: int | None = None, most: int | None = None,
                      before_log: bool = False, log: bool = False, held: bool = False) -> dict:
        """The files of the open findings and, with `closed`, all the others, or with `spec` the ones
        the log holds for it, the newest `most` of them; or the one named. `before_log` adds every one
        closed out of the log: before there was one, only its text says which spec proves it. `log`
        adds the whole log and `held` the one of the open specs alone. In one
        batch: `{open, closed, unreadable, ids, both, phases, more}`. `more` counts what `most` left
        out, `ids` names every finding and `both` those with more than one file, off the paths alone;
        `phases` is the folder of each spec in the same view."""
        taken: list[str] = []
        if spec is not None and not closed:
            start = elements.prefix("finding-log") + f"{spec}."
            taken = self._view().paths(start)
        shown = set(sorted(taken, reverse=True)[:most])
        before = elements.prefix("finding-closed")
        kept = elements.prefix("finding-log")
        opened: tuple[str, ...] = ()
        if held:
            opened = tuple(f"{kept}{i}." for i, (phase, _) in self._read_index(self._view()).items()
                           if phase == "plans")
        view = self._findings_view(lambda path: bool(
            closed or ident or path in shown or before_log and path.startswith(before)
            or log and path.startswith(kept) or path.startswith(opened)), ident)
        return {**view, "more": len(taken) - len(shown)}

    def _finding_files(self, snapshot: Snapshot) -> dict[str, list[str]]:
        """`elements.finding_files` of a snapshot being read, made once while it is read again."""
        held = self._filed
        if held is None or held[0] is not snapshot.state:
            held = self._filed = (snapshot.state, _finding_places(snapshot))
        return held[1]

    def near_findings(self, item: dict) -> dict:
        """`list_findings` with every open finding and, of the others, the ones the local index says
        may be `item` again and the unreadable ones. With no index, all of them."""
        snapshot = self._view()
        left = {snapshot.version(held[-1]): held[-1] for held in self._finding_files(snapshot).values()
                if not elements.is_open_finding(held[-1])}
        index = self._finding_index()
        if not left or index is None:
            return self.list_findings(closed=True)

        def read(versions: list[str]) -> dict[str, str | None]:
            texts = snapshot.readable([left[version] for version in versions])
            return {version: texts[left[version]] for version in versions}

        try:
            from quenching.specs.backends.finding_index import search   # deferred: it loads SQLite
            near = search(index, set(left), read, item)
        except Exception:       # whatever a derived file does to its reader, the store has the answer
            return self.list_findings(closed=True)
        return self._findings_view(lambda path: snapshot.version(path) in near)

    def _findings_view(self, left_too, ident: str | None = None) -> dict:
        """What `list_findings` answers, reading of the findings that left the open ones only those
        `left_too(path)` asks for."""
        snapshot = self._view()
        files = self._finding_files(snapshot)
        wanted = []
        for one in sorted(files) if ident is None else {ident} & files.keys():
            path = files[one][-1]
            left = not elements.is_open_finding(path)
            if not left or left_too(path):
                wanted.append((left, one, path))
        texts = snapshot.readable([path for _, _, path in wanted])
        rows = []
        for left, i, path in wanted:
            found = elements.parse(texts[path], i)
            if found is not None:
                found["taken"] = elements.log_spec(path)    # a fact of the path, never stored
            rows.append((left, i, found))
        return {"open": [r for left, _, r in rows if r is not None and not left],
                "closed": [r for left, _, r in rows if r is not None and left],
                "unreadable": [i for _, i, r in rows if r is None], "ids": sorted(files),
                "both": sorted(i for i, held in files.items() if len(held) > 1),
                "phases": {i: phase for i, (phase, _) in self._read_index(snapshot).items()}}

    def update_finding(self, ident: str, change, proof: int | None = None) -> None:
        """`update_findings` of one finding, whose `change` takes no id and whose refusal is the
        answer of the call."""
        self.update_findings([ident], lambda _, *view: change(*view), proof=proof)

    def update_findings(self, idents: list[str], change, proof: int | None = None,
                        refused=None, label: str | None = None) -> None:
        """Change findings, and move each to its folder, in ONE write sent at once.

        `change(ident, finding, closed, phases, delivered)` gets the finding (None when there is
        none) and whether it left the open ones, the folder of each spec, and the frontmatter of the spec
        `proof` names when it is archived (None when it is not, or nobody can read it), all from
        the view the write lands on. It returns `(finding, closed)`, or None to write nothing,
        and runs again on a lost race, over the newer view. A write leaves one file. A finding
        this clone cannot read refuses the call, or goes to `refused(ident, refusal)` when that
        is given, and the others go on. An answer that writes nothing has no push to prove its
        view, so one judged on a cached view is judged again after a fetch."""
        written: list[bool] = []
        label = label or f"element finding {idents[0]}"

        def apply(snapshot):
            index = self._index(snapshot)
            phase, document = index.get(proof, (None, None))
            files = _finding_places(snapshot)
            held = {i: files[i][-1] if i in files else None for i in idents}
            texts = snapshot.readable(
                [p for p in (*held.values(), document if phase == "archive" else None) if p])
            delivered = self._derive(snapshot, proof, phase, document)["frontmatter"] \
                if phase == "archive" and texts[document] is not None else None
            phases = {i: entry[0] for i, entry in index.items()}
            changes: dict[str, str | None] = {}
            for ident in idents:
                path = held[ident]
                previous = texts[path] if path else None
                current = elements.parse(previous, ident)
                if path and current is None:
                    unread = _refusal("sp-element-unreadable",
                                      f"{path} {self.where} is not in this clone or "
                                      "is no JSON object; nothing was written")
                    if refused is None:
                        raise unread
                    refused(ident, unread)
                    continue
                left = bool(path) and not elements.is_open_finding(path)
                wrote = change(ident, current, left, phases, delivered)
                if wrote is None:
                    continue
                finding, closed = wrote
                written.append(True)
                self._finding_change(changes, files.get(ident, ()), ident, previous, current,
                                     finding, closed)
            return changes, None

        self._judged_again(apply, label, "a change of a finding", written,
                           ("sp-finding-", "sp-unknown-"))

    def end_findings(self, spec_id: int | None = None, write: bool = True) -> list[dict]:
        """`_end_findings` of an archived spec whose outcome came later, or of every spec, sent at
        once. With nothing to change nothing is sent, and without `write` nothing ever is."""
        def apply(snapshot):
            changes: dict[str, str | None] = {}
            self.ended_findings = self._end_findings(snapshot, changes, spec_id)
            return changes, None
        if write:
            require_store_writes()
        if apply(self._view())[0] and write:
            label = "the findings specs took" if spec_id is None else f"the findings of spec {spec_id}"
            self._send_at_once(apply, label, "what the end of a spec does to its findings")
        return self.ended_findings

    def _end_findings(self, snapshot, changes: dict, spec_id: int | None = None,
                      moving: tuple[str, str] | None = None) -> list[dict]:
        """Add to `changes` what the phase of the specs that took a finding does to it
        (`findings.ended`), and the move of one an older `cq` left among the open: `[{id, spec,
        state}]` of what changes. `spec_id`: of that spec alone; `moving`: the `(phase, document)`
        it is about to have. One nobody can read stays as it is, and the id of one in the log is kept
        in `unsettled_findings`."""
        from quenching.specs import findings as model  # deferred: only the end of a spec needs them
        from quenching.specs.parse.fields import parse_frontmatter
        from quenching.specs.roles import is_agent_run
        prefix = elements.prefix("finding-log")
        ours = prefix if spec_id is None else f"{prefix}{spec_id}."
        files = {i: held for i, held in _finding_places(snapshot).items()
                 if elements.is_open_finding(held[-1]) or held[-1].startswith(ours)}
        texts = snapshot.readable([held[-1] for held in files.values()])
        taken, self.unsettled_findings = [], []
        for ident, held in sorted(files.items()):
            previous, left = texts[held[-1]], not elements.is_open_finding(held[-1])
            finding = elements.parse(previous, ident)
            if finding is None or not model.readable(finding, left):
                if left:
                    self.unsettled_findings.append(ident)
                continue
            spec = model.taker({**finding, "taken": elements.log_spec(held[-1])})
            if spec is not None and spec_id in (None, spec):
                taken.append((ident, held, previous, finding, left, spec))
        if not taken:
            return []
        index = self._index(snapshot)
        paths = {spec: index[spec][1] for *_, spec in taken if spec in index and not moving}
        read = snapshot.readable(list(paths.values()))
        specs = {spec: (index[spec][0], read[path]) for spec, path in paths.items()}
        if moving:
            specs[spec_id] = moving
        records = {spec: None if text is None else parse_frontmatter(text)
                   for spec, (_, text) in specs.items()}
        at, by, agent = activity.stamp(activity.now_utc()), self.author(), is_agent_run()
        out = []
        for ident, held, previous, finding, left, spec in taken:
            wrote = model.ended(finding, specs.get(spec, (None,))[0], records.get(spec), at=at, by=by,
                                agent=agent)
            if wrote is None:
                if left or finding["status"]["state"] != "spec":
                    continue
                wrote = finding, True
            self._finding_change(changes, held, ident, previous, finding, *wrote)
            out.append({"id": ident, "spec": spec, "state": wrote[0]["status"]["state"]})
        return out

    def _finding_change(self, changes: dict, files, ident: str, previous: str | None,
                        current: dict | None, finding: dict, closed: bool) -> None:
        """The `changes` that leave `finding` in one file, where it belongs. `current` was read from
        the last of `files`."""
        taken = elements.log_spec(files[-1]) if files else None
        if taken is None and current and current["status"].get("state") == "spec":
            taken = current["status"].get("ref")        # left among the open ones by an older `cq`
        home = elements.finding_home(ident, finding, closed, taken)
        changes.update({p: None for p in files if p != home})
        self._element_change(changes, home, ident, previous, current, finding,
                             moved=not files or files[-1] != home)

    def add_findings(self, items: dict[str, dict], ours) -> dict[str, dict | None]:
        """Create the open findings `{id: finding}` in ONE write sent at once, and answer what the
        store already holds under some of these ids, in any folder: `{id: finding}`, None for one
        nobody can read. That one stands as it is.

        Looking for the ids is part of the write, on the view it lands on, so of two writers of one
        id the first stands. When `ours(finding)` is false for one that is there, nothing is
        written. No other finding is read, and a store that is not there, or is empty, is never
        created (`sp-finding-return-no-store`)."""
        held: dict[str, dict | None] = {}

        def apply(snapshot):
            if not snapshot.paths():
                raise _refusal("sp-finding-return-no-store", f"{self.place} is not there "
                               "or holds no store; nothing was written")
            files = _finding_places(snapshot)
            places = {ident: files[ident][-1] if ident in files else None for ident in items}
            texts = snapshot.readable([p for p in places.values() if p])
            held.clear()
            held.update({ident: elements.parse(texts[p], ident)
                         for ident, p in places.items() if p})
            changes: dict[str, str | None] = {}
            if all(ours(f) for f in held.values() if f is not None):
                for ident in items.keys() - held.keys():
                    self._element_change(changes, elements.element_path("finding", ident), ident,
                                         None, None, items[ident])
            return changes, None

        self._send_at_once(apply, lambda: "return " + " ".join(sorted(items.keys() - held.keys())),
                           "a returned finding")
        return held

    def open_repair(self, spec_id: int, change) -> None:
        """One spec's document and the findings its repair takes, in ONE write sent at once.

        `change(document, findings, phases, look)` gets the document, `{id: (finding, closed)}` with
        None for one nobody can read, the folder of each spec and `look(spec)`, the `(folder,
        frontmatter)` of another one or None. It returns `(document, {id: finding})`, or None to
        write nothing, and runs again on a lost race, over the newer view."""
        written: list[bool] = []

        def apply(snapshot):
            index = self._index(snapshot)
            if spec_id not in index:
                raise self._unknown(spec_id)
            places = {i: files[-1] for i, files in _finding_places(snapshot).items()}
            texts = snapshot.readable(list(places.values()))
            held = {i: (elements.parse(texts[path], i),
                        not elements.is_open_finding(path)) for i, path in places.items()}

            def look(other: int):
                return (index[other][0], self._derive(snapshot, other, *index[other])[
                    "frontmatter"]) if other in index else None

            doc_path = index[spec_id][1]
            document = snapshot.text(doc_path)
            wrote = change(document, held, {i: phase for i, (phase, _) in index.items()}, look)
            if wrote is None:
                return {}, None
            text, moved = wrote
            written.append(True)
            changes: dict[str, str | None] = {}
            if text != document:
                changes[doc_path] = guard_store_write(text, self.repo_root, document,
                                                      BackendRefusal)
            for ident, finding in moved.items():
                path = places[ident]
                self._element_change(changes, path, ident, texts[path],
                                     held[ident][0], finding)
            return changes, None

        self._judged_again(apply, f"repair {spec_id}", "a repair", written,
                           ("sp-repair-", "sp-finding-", "sp-unknown-"))

    # -- one artifact across the specs ------------------------------------------ #
    def _spec_artifacts(self, snapshot, name: str) -> dict[int, str]:
        """`{spec id: text}` of the artifact `name` of every spec that has one."""
        found = {owner: path for path in snapshot.paths(ARTIFACTS_DIR + "/")
                 if (owner := _path_owner(path)) is not None
                 and path == self._artifact_path(owner, name)}
        texts = snapshot.texts(list(found.values()))
        return {owner: texts[path] for owner, path in found.items()}

    def read_spec_artifacts(self, name: str) -> dict[int, str] | None:
        """`_spec_artifacts` over what a read sees, never raising: None when the store cannot give it,
        which `read_notice` then says."""
        try:
            rows = self._spec_artifacts(self._view(), name)
        except BackendRefusal as refused:
            if refused.kind == "unreachable":
                self.read_refusal = refused.err
            else:
                self._element_read(name, refused.err)
            return None
        self._element_read(name, None)
        return rows

    def update_spec_artifact(self, spec_id: int, name: str, change, what: str = "a contribution",
                             judged: str | None = None) -> None:
        """One spec's document and one of its artifacts, in ONE write sent at once.

        `change(document, artifact, held, specs)` gets the document, the artifact's text (None
        when there is none), the objectives the store holds as elements and the `specs`
        namespace of the configuration, and returns `(document, artifact)`, or None to write nothing.
        It runs again on a lost race, over the newer view, so two writers of one artifact keep
        both rows. With `judged`, a refusal whose code starts with it, or an answer that writes
        nothing, is judged again after a fetch when the view was a cached one."""
        path = self._artifact_path(spec_id, name)
        written: list[bool] = []

        def apply(snapshot):
            index = self._index(snapshot)
            if int(spec_id) not in index:
                raise self._unknown(spec_id)
            doc_path = index[int(spec_id)][1]
            document = snapshot.text(doc_path)
            previous = _text_of(snapshot, path)
            okrs = _element_paths(snapshot, "okr")
            texts = snapshot.texts(list(okrs.values()))
            held = [elements.parse(texts[p], ident) for ident, p in okrs.items()]
            wrote = change(document, previous, [e for e in held if e is not None],
                           dict(_config_document(snapshot).get("specs") or {}))
            if wrote is None:
                return {}, None
            text, artifact = wrote
            written.append(True)
            changes: dict[str, str | None] = {}
            if text != document:
                changes[doc_path] = guard_store_write(text, self.repo_root, document,
                                                      BackendRefusal)
            if artifact != previous:
                check_artifact(name, artifact)
                changes[path] = guard_store_write(artifact, self.repo_root, previous,
                                                  BackendRefusal)
            return changes, None

        message = f"artifact {int(spec_id)} {name}"
        if judged:
            self._judged_again(apply, message, what, written, (judged,))
        else:
            self._send_at_once(apply, message, what)

    def write_batch(self, documents: dict, projects: dict, label: str, check=None) -> None:
        """Write spec documents and project elements in ONE write sent at once: all of them or
        none.

        `documents` is `{open spec id: edit(text) -> text}`; `projects` is `{id: change(element,
        specs)}`, read as `update_element` reads it. Both run again on a lost race, over the
        newer view, so nothing read before the call is written back over it. `check(specs,
        milestones)` gets that view's `specs` namespace and the ids of its readable milestone
        elements, and refuses what the documents may no longer point at."""
        def apply(snapshot):
            if check:
                paths = _element_paths(snapshot, "milestone")
                texts = snapshot.texts(list(paths.values()))
                check(dict(_config_document(snapshot).get("specs") or {}),
                      {i for i, path in paths.items() if elements.parse(texts[path], i) is not None})
            index = self._index(snapshot)
            changes: dict[str, str | None] = {}
            for spec_id, edit in documents.items():
                if spec_id not in index:
                    raise self._unknown(spec_id)
                phase, path = index[spec_id]
                if phase != "plans":
                    raise _refusal("sp-place-closed", f"spec {spec_id} is closed; nothing was "
                                   "written", id=spec_id)
                text = snapshot.text(path)
                if request_model.pending_text(text):
                    raise BackendRefusal(request_model.refusal(spec_id))
                new = guard_store_write(edit(text), self.repo_root, text, BackendRefusal)
                if new != text:
                    changes[path] = new
            document = _config_document(snapshot)
            specs = dict(document.get("specs") or {})
            for ident, change in projects.items():
                path = elements.element_path("project", ident)
                previous = _text_of(snapshot, path)
                current = elements.parse(previous, ident)
                if previous is not None and current is None:
                    raise _refusal("sp-element-unreadable", f"{path} {self.where} "
                                   "is no JSON object; nothing was written")
                element, replaced = change(current, dict(specs))
                self._element_change(changes, path, ident, previous, current, element)
                specs = specs if replaced is None else replaced
            self._config_change(changes, document, specs)
            return changes, None

        self._send_at_once(apply, label, "a batch write")

    # -- the append-only logs ---------------------------------------------------- #
    def read_log(self, kind: str) -> list[str]:
        """The text of every file of one log (`LOG_DIRS`), pending writes included."""
        snapshot = self._view()
        paths = sorted(snapshot.paths(LOG_DIRS[kind] + "/"))
        held = snapshot.raws(paths)
        return [_as_text(held[path]) for path in paths]

    def append_log(self, kind: str, at: str, rows) -> list[dict]:
        """Append to this clone's file of a log, as one write that may wait for a sync.
        `rows(writer)` returns the rows; it runs again when the race is lost. Returns them."""
        day = f"{at[:10]}." if kind == "notes" else ""
        path = f"{LOG_DIRS[kind]}/{day}{self._writer()}.jsonl"
        written: list[dict] = []

        def apply(snapshot):
            written[:] = rows(self._writer())
            if not written:
                return {}, None
            held = _as_text(snapshot.raw(path)) if path in snapshot else ""
            held = held if not held or held.endswith("\n") else held + "\n"
            # Only the new lines are judged and normalized: what the file held stays as it is.
            new = guard_store_write(activity.render_lines(written), self.repo_root, None,
                                    BackendRefusal)
            return {path: _as_bytes(held + new)}, None

        self._store(apply, f"{kind} append", sync=False)
        return written

    # -- configuration in the store ---------------------------------------------- #
    def read_config(self) -> dict:
        """The `specs` namespace of the store's `quenching.json`, or {} when absent."""
        try:
            self.config_read = self._config_text(ask=True)
            return _specs_namespace(self.config_read)
        except BackendRefusal as refused:
            if not self._config_warned:             # one command asks several times
                self._config_warned = True
                print("warning: the store's quenching.json could not be read, so what it sets is "
                      f"not applied: {refused.err['message']}", file=stderr())
            raise

    def held_config(self) -> dict:
        """The `specs` namespace of what this store has with nobody asked (`_held`). It refuses when
        nobody can tell, or when what is there is no configuration; {} says that there is none."""
        snapshot = self._held()
        if snapshot is None:
            return {}
        text = _text_of(snapshot, CONFIG_PATH)
        if not _holds_config(text):
            raise _refusal("sp-git-failed", f"quenching.json {self.where} is not a "
                           f"JSON object with an object `specs`; fix it on {self.called}")
        self.config_read = text
        return _specs_namespace(text)

    def write_config(self, specs_namespace: dict) -> None:
        """Replace the store's `quenching.json` with `{"specs": specs_namespace}`."""
        text = json.dumps({"specs": specs_namespace}, indent=2, ensure_ascii=False) + "\n"
        self._store(lambda snapshot: ({CONFIG_PATH: text}, None), "configure")

    def update_config(self, apply) -> None:
        """Rewrite the `specs` namespace of the store's `quenching.json` as `apply(specs)`,
        keeping every other key, and send it at once: a pending config edit is lost to an older
        `cq` sharing this clone, whose sync drops what it cannot merge."""
        def change(snapshot):
            value = _config_document(snapshot)
            merged = {**value, "specs": apply(dict(value.get("specs") or {}))}
            return ({CONFIG_PATH: json.dumps(merged, indent=2, ensure_ascii=False) + "\n"}, None)
        self._send_at_once(change, "configure", "a config edit")

    # -- the activity feed ------------------------------------------------------- #
    def _recording(self, apply):
        """`apply` plus the events of the spec documents it changes, appended to this writer's
        file of the day. The time and the ids are fixed once per call, outside `apply`, so a
        retry of a lost race re-applies the same events over the new view."""
        moment = activity.now_utc()
        at = activity.stamp(moment)
        prefix = moment.strftime("%Y%m%dT%H%M%S%fZ")

        def recorded(snapshot):
            changes, extra = apply(snapshot)
            if not changes:
                return changes, extra
            for name in changes:
                if changes[name] is not None and _is_named(name) and name not in snapshot:
                    guard_store_name(name, self.repo_root, BackendRefusal)
            events = self._events_for(snapshot, changes, at, prefix)
            if not events:
                return changes, extra
            path = activity.event_path(at, self._writer())
            held = _as_text(snapshot.raw(path)) if path in snapshot else ""
            if held and not held.endswith("\n"):
                held += "\n"
            return {**changes, path: _as_bytes(held + activity.render_lines(events))}, extra
        return recorded

    def _events_for(self, snapshot: Snapshot, changes: dict, at: str, prefix: str) -> list[dict]:
        wrote: dict[int, dict] = {}     # spec -> what this write leaves in each path it changes
        for path, value in changes.items():
            if (owner := _path_owner(path)) is None:
                continue
            version = None if value is None else self._version_of(value, snapshot)
            if version != snapshot.version(path):
                wrote.setdefault(owner, {})[activity.path_key(path)] = version
        ids = sorted({sid for p in changes if (sid := _spec_id(p)) is not None} | set(wrote))
        if not ids:
            return []
        index = self._index(snapshot)
        override = activity.current_override()
        if override:                            # the reason is a person's text, like a note's
            override = {**override, "reason": guard_store_write(
                override["reason"], self.repo_root, None, BackendRefusal)}
        events: list[dict] = []
        for spec_id in ids:
            before_phase, before_path = index.get(spec_id, (None, None))
            before = snapshot.text(before_path) if before_path else None
            after_phase = after = None
            for phase in ("plans", "archive"):          # an open copy wins, as in `_index`
                path = self._path(phase, spec_id)
                if changes[path] if path in changes else path in snapshot:
                    after_phase = phase
                    after = changes[path] if path in changes else snapshot.text(path)
                    break
            first = len(events)
            for kind, fields, scope in activity.diff_events(before, after, before_phase,
                                                             after_phase):
                if "decisions" in scope:
                    from quenching.specs.roles import is_agent_run
                    scope = {**scope, "agent": is_agent_run()}
                events.append(activity.make_event(
                    event_id=f"{prefix}-{self._writer()}-{len(events):02d}", at=at, kind=kind,
                    spec=spec_id, actor=self._event_actor(), fields=fields, scope=scope,
                    override=override))
            if spec_id in wrote:
                if len(events) == first:
                    events.append(activity.trace(f"{prefix}-{self._writer()}-{first:02d}", at,
                                                 spec_id))
                events[first]["wrote"] = wrote[spec_id]
        return events

    def _event_actor(self) -> dict:
        """`match_actor` over the directory (the store's `specs.people`, else the repository
        file's) with what signs a write on this machine (`_signature`) — once per instance,
        `QUENCHING_ACTOR` value and person of the request. A request a host answers for is that
        person, by id (`via: host`), or nobody: never the identity of the process. Only the person
        id and `via` reach an event."""
        from quenching.specs.directory import ACTING, ACTOR_ENV, match_actor, read_directory
        acting = ACTING.get()
        key = (os.environ.get(ACTOR_ENV), acting)
        if self._actor_memo is not None and self._actor_memo[0] == key:
            return self._actor_memo[1]
        specs = None
        text = self._config_text()
        try:
            loaded = json.loads(text) if text else None
            specs = loaded.get("specs") if isinstance(loaded, dict) else None
        except ValueError:
            specs = None
        if not (isinstance(specs, dict) and "people" in specs):
            from quenching.common.config import repository_document
            obj = repository_document(self.repo_root)[0] if self.repo_root else None
            specs = obj.get("specs") if isinstance(obj, dict) else None
        people_raw = specs.get("people") if isinstance(specs, dict) else None
        people = read_directory({"people": people_raw or []})[0]
        if acting is not None:
            person = next((p for p in people if p["id"] == acting), None)
            found = {"actor": person, "via": "host" if person else None, "ambiguous": []}
            self._actor_memo = (key, found)
            return found
        name, email = self._signature()
        found = match_actor(people, override=key[0], name=name or None, email=email or None)
        self._actor_memo = (key, found)
        return found

    def events_key(self) -> tuple[str, ...] | None:
        """The versions of the feed, in path order: what every event of the store is read from."""
        snapshot = self._view()
        return tuple(snapshot.version(p) for p in sorted(snapshot.paths(activity.EVENTS_DIR + "/"))
                     if activity.path_day(p) is not None)

    def list_events(self, since: str | None = None,
                    until: str | None = None) -> tuple[list[dict], int]:
        """`(events, skipped)` of the days `since..until` (`YYYY-MM-DD`, inclusive, None open),
        this clone's unsent writes included, ordered by `(at, id)`.
        Only the files of the asked days are loaded, in one batch."""
        snapshot = self._view()
        paths = sorted(p for p in snapshot.paths(activity.EVENTS_DIR + "/")
                       if (day := activity.path_day(p)) is not None
                       and (since is None or day >= since) and (until is None or day <= until))
        try:
            texts = snapshot.texts(paths)
        except UnicodeDecodeError:          # a hand edit or a damaged copy: read around its lines
            texts = {path: _as_text(raw) for path, raw in snapshot.raws(paths).items()}
        events: list[dict] = []
        skipped = 0
        for path in paths:
            lines = texts[path].splitlines()
            whole = [line for line in lines if not _UNDECODED.search(line)]
            rows, bad = activity.parse_lines("\n".join(whole))
            skipped += len(lines) - len(whole)
            events.extend({k: v for k, v in row.items() if k != "wrote"} for row in rows
                          if row["kind"] != activity.TRACE_KIND)
            skipped += bad
        events.sort(key=lambda e: (e["at"], e["id"]))
        return events, skipped
