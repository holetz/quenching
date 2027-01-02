"""The `memory` backend: the spec store in a dict, the other side of the equivalence check."""
from __future__ import annotations

import threading
from collections.abc import MutableMapping

from quenching.specs.backends.tree import (ARTIFACTS_DIR, MOVED_PATH, OPEN_STATE, PHASE_DIRS, Snapshot, TreeBackend, blob_id, read_mark,
                                           index_of)


class _Files(Snapshot):
    """One state of the fake: a dict that is replaced by a write, never changed."""

    def __init__(self, files: dict[str, str | bytes]) -> None:
        self.files = self.state = files

    def paths(self, prefix: str = "", deep: bool = True) -> list[str]:
        start = len(prefix)
        return sorted(path for path in self.files
                      if path.startswith(prefix) and (deep or "/" not in path[start:]))

    def version(self, path: str) -> str | None:
        held = self.files.get(path)
        return None if held is None else blob_id(held)

    def texts(self, paths: list[str]) -> dict[str, str]:
        return {path: held.decode("utf-8") if isinstance(held := self.files[path], bytes) else held
                for path in paths}

    def raws(self, paths: list[str]) -> dict[str, bytes]:
        return {path: held if isinstance(held := self.files[path], bytes) else held.encode("utf-8")
                for path in paths}

    def readable(self, paths: list[str]) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for path in paths:
            try:
                out[path] = self.text(path)
            except UnicodeDecodeError:
                out[path] = None
        return out


class _Docs(MutableMapping):
    """`id -> (phase, text)` over the files of a fake: how a test plants a document, or reads one,
    with no rule of the store in the way."""

    def __init__(self, store: MemoryBackend) -> None:
        self._store = store

    def _held(self) -> dict[int, tuple[str, str]]:
        view = self._store._view()
        return {i: (phase, view.text(path)) for i, (phase, path) in index_of(view.files).items()}

    def __getitem__(self, spec_id: int) -> tuple[str, str]:
        return self._held()[spec_id]

    def __setitem__(self, spec_id: int, doc: tuple[str, str]) -> None:
        phase, text = doc
        self._store._replace({**{f"{d}/{spec_id}.md": None for d in PHASE_DIRS.values()},
                              f"{PHASE_DIRS[phase]}/{spec_id}.md": text})

    def __delitem__(self, spec_id: int) -> None:
        self._store._replace({index_of(self._store._view().files)[spec_id][1]: None})

    def __iter__(self):
        return iter(self._held())

    def __len__(self) -> int:
        return len(self._held())

    def __eq__(self, other) -> bool:
        return self._held() == (other._held() if isinstance(other, _Docs) else other)

    def __repr__(self) -> str:
        return repr(self._held())

    def __deepcopy__(self, memo) -> dict[int, tuple[str, str]]:
        return self._held()


class MemoryBackend(TreeBackend):
    """Specs in a dict. No disk, no network, no repository to stage.

    This exists to be the OTHER side of the equality of the stores: one list of cases runs over the
    git store and over this one, and the two must agree. It inherits every rule of the store
    (`TreeBackend`) and gives only what a transport gives, so a rule that reaches around the contract
    to git is where it shows up, immediately and without a fixture.

    It is deliberately NOT a cache and never reachable from the config: nothing a human can
    declare selects it, because a store that forgets on exit must never be somewhere real
    work can land."""

    name = "memory"
    place, where, called = "the memory store", "in the memory store", "the memory store"
    commits_at_once = True

    def __init__(self) -> None:
        super().__init__()
        self._snapshot = _Files({})
        self._writing = threading.RLock()

    @property
    def docs(self) -> _Docs:
        return _Docs(self)

    @docs.setter
    def docs(self, docs: dict[int, tuple[str, str]]) -> None:
        with self._writing:
            self.docs.clear()
            self.docs.update(docs)

    def _view(self) -> _Files:
        return self._snapshot

    def _replace(self, changes: dict[str, str | bytes | None]) -> None:
        with self._writing:
            files = {**self._snapshot.files, **changes}
            self._snapshot = _Files({path: held for path, held in files.items() if held is not None})

    def _land(self, apply, message, sync: bool = True, **how) -> dict[str, str]:
        """One writer at a time, so no race is ever lost."""
        with self._writing:
            changes, _ = apply(self._snapshot)
            # Before the write: a text that has no bytes raises here, and nothing of it may stay.
            versions = {path: blob_id(held) for path, held in changes.items() if held is not None}
            if changes:
                self._replace(changes)
        return versions

    def _standing(self):
        held = self._snapshot
        mark = read_mark(held.text(MOVED_PATH) if MOVED_PATH in held else None)
        return mark.get("state", OPEN_STATE), mark, held, held

    def _put_once(self, at, changes, said: str) -> bool:
        with self._writing:
            if at is not self._snapshot:
                return False
            self._replace(changes)
        return True

    def _writer(self) -> str:
        return "0" * 12

    def _locator(self, path: str) -> str:
        for phase, phase_dir in PHASE_DIRS.items():
            if path.startswith(phase_dir + "/") and path[len(phase_dir) + 1:-3].isdigit():
                return f"memory://{phase}/{path[len(phase_dir) + 1:-3]}"
        return "memory://" + path.replace(ARTIFACTS_DIR, "artifacts", 1)
