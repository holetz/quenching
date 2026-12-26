"""The spec backends, and the one factory that opens the declared one.

`open_backend` and its cache live in the package `__init__` because they are the package's
whole public surface: every caller wants `from quenching.specs.backends import open_backend`,
and this is the ONLY place that may know the external implementations at once.

This is therefore the one directory under `quenching/` that is a regular package rather than a
PEP 420 namespace one — an `__init__.py` that carries the factory, never an empty file added
for its own sake."""
from __future__ import annotations

import contextlib

from quenching.common.config import (CONFIG_FILE, alias_remedy, enclosing_repository, load_config,
                                     posix_path, repository_document)
from quenching.common.output import shell_line
from quenching.specs.backends.azure import open_azure_backend
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.git import GitBackend, open_git_backend
from quenching.specs.backends.github import open_github_backend


_BACKEND_CACHE: dict[str, SpecBackend] = {}
#: Root -> the backend the file named when this process opened a tracker for it; None when the
#: tracker was inferred from the remote. It outlives the cached object, which a reset may drop.
_TRACKERS: dict[str, str | None] = {}
#: The refusal of a store that did not open for the guarded command now running, by root.
_SHUT: dict[str, dict] = {}


def backend_root(root: str, cfg: dict) -> str | None:
    """External backends keep their canonical documents outside the local filesystem."""
    return None


def reset_listing_cache() -> None:
    """Drop the full listing every cached backend holds, keeping the backends themselves —
    except one marked `_forget_on_reset` (it refused a listing as short), which is dropped so
    the retry reopens it.

    A one-shot CLI process lists once per command; a long-lived server dispatches many commands
    in one process, and what another process wrote (the CLI, another worktree) would never
    show. The server calls this before each verb, so the listing lives within one command."""
    for root, opened_by in list(_TRACKERS.items()):
        named = named_backend(repository_document(root)[0])
        if named and named != opened_by:   # the file names a store now, and not this one
            del _TRACKERS[root]
            _BACKEND_CACHE.pop(root, None)
    for root, backend in list(_BACKEND_CACHE.items()):
        if getattr(backend, "_forget_on_reset", False):
            del _BACKEND_CACHE[root]   # refused on a stale count: reopen with a fresh one
            continue
        invalidate = getattr(backend, "_invalidate", None)
        if callable(invalidate):
            invalidate()


def named_backend(document: dict | None) -> str | None:
    """The backend a repository file names, or None."""
    name = (document or {}).get("backend")
    return name.strip() or None if isinstance(name, str) else None


def held_store(root: str) -> tuple[bool, str | None]:
    """`(held, backend)`: whether this process opened a store for `root`, whose verbs go on writing
    there whatever the file says now, and the backend the file named then (None: inferred)."""
    if isinstance(_BACKEND_CACHE.get(root), GitBackend):
        return True, "git"
    return root in _TRACKERS, _TRACKERS.get(root)


@contextlib.contextmanager
def opened_once(root: str, guarded: bool):
    """For the length of one command. A guarded write opens its store here, before the role check,
    and gets the configuration to judge: the one read that opened the store. A store that did not
    open stays shut until the command ends, so a file that comes back after the check opens none.
    Yields None, the check reading the configuration itself, when the store was already open."""
    if not guarded or root in _BACKEND_CACHE:
        yield None
        return
    from quenching.specs.config import load_config as load_policy   # config imports this package
    envelope, cfg = load_config(root), None
    try:
        _, refusal = open_backend(root, envelope)
        cfg = load_policy(root, envelope=envelope)
    except BackendRefusal as refused:
        refusal = refused.err
    if refusal:
        _SHUT[root] = refusal
    try:
        yield cfg
    finally:
        _SHUT.pop(root, None)


def open_backend(root: str, envelope: dict | None = None) -> tuple[SpecBackend | None, dict]:
    """Open the provider selected from the repository remote, or return a refusal.

    Memoised per root because resolving it reads the config from disk, and a single command
    asks for it more than once. The cache holds the backend, and a backend may hold a full
    listing: `reset_listing_cache` drops it between the commands of a long-lived process.
    `envelope` is the configuration already read (`opened_once`)."""
    if root in _BACKEND_CACHE:
        return _BACKEND_CACHE[root], {}
    if root in _SHUT:
        return None, _SHUT[root]
    nested = enclosing_repository(root)
    if nested:
        repository, enclosing = map(posix_path, nested)
        return None, {
            "code": "sp-store-nested-repository", "exit": 2,
            "repository": repository, "enclosing": enclosing,
            "message": f"{repository} declares no {posix_path(CONFIG_FILE)} and sits inside another "
                       f"repository, {enclosing}, whose store is not its own — no spec was read or "
                       "written",
            "remedy": f"declare {posix_path(CONFIG_FILE)} in {repository}, or pass "
                      f"{shell_line(['--root', enclosing])} to act on the enclosing repository",
        }
    cfg = load_config(root) if envelope is None else envelope
    if cfg.get("providerRefusal"):
        # An unknown configuration provider leaves the envelope empty: the declared backend is
        # never read, so going on would infer one from the remote.
        return None, cfg["providerRefusal"]
    name = cfg.get("provider") or cfg.get("backend")
    declared = cfg.get("unknownBackend")
    raw_backend = cfg.get("data", {}).get("backend")
    if not declared and isinstance(raw_backend, str) and raw_backend.strip() \
            and raw_backend.strip() not in ("github", "azure-boards", "git"):
        declared = raw_backend.strip()
    if declared:
        if declared == "files":
            return None, {
                "code": "sp-backend-removed", "exit": 2, "backend": declared,
                "message": "backend 'files' was removed; configure a supported external "
                           "provider instead — no local store was created",
            }
        return None, {
            "code": "sp-config-unknown-backend", "exit": 2, "backend": declared,
            "message": f"backend '{declared}' is not supported; the backend is selected "
                       "from the repository provider",
        }
    from quenching.specs.config import remember_file_roles   # config imports this package
    if isinstance(raw_backend, str) and raw_backend.strip() == "git":
        # Declared, never derived: the git store follows the code host whatever it is, so it
        # wins over the provider the remote URL implies.
        store, err = open_git_backend(root)
        if err:
            return None, err
        backend = store                                     # type: ignore[assignment]
        _TRACKERS.pop(root, None)
        remember_file_roles(root, cfg.get("document"))
    elif name == "github":
        gh, err = open_github_backend(root)
        if err:
            return None, err
        backend = gh                                        # type: ignore[assignment]
    elif name == "azure-boards":
        az, err = open_azure_backend(root)
        if err:
            return None, err
        from quenching.specs.sync import wrap_if_enabled   # local: sync imports this package
        backend = wrap_if_enabled(az)                       # type: ignore[assignment]
    else:
        provider = cfg.get("unknownProvider") or "no recognized repository provider"
        remedy = alias_remedy(root) if cfg.get("unknownProvider") else ""
        return None, {
            "code": "sp-provider-unknown", "exit": 2, "provider": provider,
            "message": f"repository provider '{provider}' is not recognized; supported "
                       "providers are GitHub and Azure DevOps — no spec was read or written"
                       + (f"; {remedy}" if remedy else ""),
            **({"remedy": remedy} if remedy else {}),
        }
    if not isinstance(backend, GitBackend) and (cfg.get("present") or root not in _TRACKERS):
        # Opened again with no file, a tracker keeps what the file said when it was there.
        _TRACKERS[root] = named_backend(cfg.get("document"))
        remember_file_roles(root, cfg.get("document"))
    _BACKEND_CACHE[root] = backend
    return backend, {}
