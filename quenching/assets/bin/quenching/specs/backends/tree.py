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

from quenching.specs.backends.base import BackendRefusal, SpecBackend

SPECS_DIR = "specs"
PHASE_DIRS = {"plans": "specs", "archive": "specs/archive"}
ARTIFACTS_DIR = "specs/artifacts"
# The append-only logs (`quenching.specs.notes`): notes per day and clone, read marks per clone.
# Every point of the sync unites them by line id, so no side's line is ever dropped.
LOG_DIRS = {kind: f"{ARTIFACTS_DIR}/_{kind}" for kind in ("notes", "reads")}
COUNTER_PATH = "specs/.next-id"
CONFIG_PATH = "quenching.json"
RECORD_PATH = ".migration.json"


def _refusal(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


def blob_id(data: str | bytes, algo: str = "sha1") -> str:
    """The id git gives a text, calculated with no git: the version of a document on every store.
    It names the content and counts nothing, so what is cached under it holds on any store."""
    data = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.new(algo, f"blob {len(data)}".encode() + b"\0" + data).hexdigest()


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
