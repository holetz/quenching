"""Read an epic's members wherever they live — this store, or another repository's git store.

A cross-repository key (`owner/repo#id`, see `parse/epics.py`) names a sibling of this
repository's `origin`: the same URL with its trailing `<owner>/<repo>` swapped. That store is
read through the read-only `GitBackend` mirror under the cache, so nothing is ever written into
either repository's `.git`. A store that cannot be read makes its keys `unreadable`, never
`missing`: a network failure is not a defect of the epic.

On the Postgres store a sibling registered in the same database is read there instead, with no
mirror and no write. What an `origin` URL says of a repository (`origin_identity`) is here too."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

from quenching.common.output import say as print, stderr
from quenching.common.git import unattended
from quenching.common.cache import cache_path
from quenching.common.config import TRACKER_STORES, find_repo_root
from quenching.specs.backends.base import NO_FETCH_ENV, BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.git import origin_url as _origin_url
from quenching.specs.parse.epics import inherited_blocks, local_key, split_ref

# `<owner>/<repo>[.git][/]` at the end of a URL, after `/` or the scp-like `:`; a local-path
# remote on Windows (`C:\stores\owner\repo.git`) separates with `\`.
_TAIL_RE = re.compile(
    r"(?P<sep>[/:\\])(?P<owner>[^/:\\]+)(?P<mid>[/\\])(?P<repo>[^/\\]+?)(?P<git>\.git)?[/\\]?$")

_FOREIGN: dict[str, GitBackend] = {}
# True in a long-lived server that renews the foreign stores itself (`hold`, `renew`).
_RENEWED = False
_SIGNATURES: dict[str, tuple] = {}  # url -> the signature last taken, so a check runs no git
_OPENED: dict | None = None     # url -> signature of each store read under `recording`
# A renewal still running after this, over a mirror older than STALE_SECONDS, answers `unreadable`.
OVERDUE_SECONDS = 25.0
STALE_SECONDS = 60.0
_USED: set[str] = set()          # the stores an answer needed since the last renewal
_STARTED: dict[str, float] = {}  # url -> when its last renewal started
_FETCHED: dict[str, float] = {}  # url -> when its mirror was last brought up to date
_RUNNING: set[str] = set()
_clock = time.monotonic
#: `postgres:<owner>/<repo>@<database>` -> how to ask again what a lookup there found.
_LOOKUPS: dict[str, tuple] = {}
#: `<owner>/<repo>` -> why its members were last read as unreadable, where there is more to say.
WHY: dict[str, str] = {}

# `[user@]host:path`, git's short form of ssh; a Windows drive letter is no host.
_SCP_RE = re.compile(r"^(?:[^/\\@]*@)?(?P<host>\[[^\]]+\]|[^/\\:@]{2,}):(?P<path>.*)$")
_AZURE_HOSTS = ("dev.azure.com", "ssh.dev.azure.com", "vs-ssh.visualstudio.com")


def fetching_off() -> bool:
    return os.environ.get(NO_FETCH_ENV, "") not in ("", "0")


def hold() -> None:
    """From now on a foreign store already read is never fetched by a read: `renew` does it when
    the person asks, and one that stands refused answers `unreadable`."""
    global _RENEWED
    _RENEWED = True


def used(urls) -> None:
    """An answer needed these stores: the next renewal takes them."""
    _USED.update(url for url in urls if url in _FOREIGN)


def _spawn(work) -> threading.Thread:
    thread = threading.Thread(target=work, daemon=True, name="quenching-members-fetch")
    thread.start()
    return thread


def renew(spawn=_spawn) -> None:
    """Fetch every store an answer needed since the last renewal, each on its own thread so a remote
    that hangs holds only itself, and wait at most `OVERDUE_SECONDS` for them all."""
    started, until = [], _clock() + OVERDUE_SECONDS
    for url, store in list(_FOREIGN.items()):
        # one whose first read is running fetches on its own
        if store.fetch_on_read or url in _RUNNING or url not in _USED:
            continue
        _USED.discard(url)
        _STARTED[url] = _clock()
        _RUNNING.add(url)
        started.append(spawn(lambda url=url, store=store: _renew(url, store)))
    for thread in filter(None, started):
        thread.join(max(0.0, until - _clock()))


def _renew(url: str, store: GitBackend) -> None:
    try:
        if not fetching_off():
            with unattended():
                store.refresh_remote()
        _FETCHED[url] = _clock()
        _sign(url, store)    # also without a fetch: another process may have moved the mirror
    except Exception as exc:  # noqa: BLE001 — a failure keeps what is held
        print(f"cq portal serve: refresh failed: {type(exc).__name__}: {exc}", file=sys.__stderr__)
    finally:
        _RUNNING.discard(url)


def _overdue(url: str) -> bool:
    if url not in _RUNNING or _clock() - _STARTED[url] < OVERDUE_SECONDS:
        return False
    fetched = _FETCHED.get(url)
    return fetched is None or _clock() - fetched >= STALE_SECONDS


def _sign(url: str, store: GitBackend) -> tuple:
    _SIGNATURES[url] = signature = store.index_signature()
    return signature


def foreign_signature(url: str) -> tuple | None:
    """What a read of the foreign store at `url` depends on; None when it is not open. A store
    this process renews answers the signature of its last renewal or read, without running git."""
    if url in _LOOKUPS:
        backend, repo = _LOOKUPS[url]
        try:
            return _lookup_signature(backend.registered(repo))
        except BackendRefusal as refused:
            return (refused.err.get("code"),)
    store = _FOREIGN.get(url)
    if store is None:
        return None
    if _overdue(url):
        return ("overdue",)
    if not store.fetch_on_read and url in _SIGNATURES:
        return _SIGNATURES[url]
    try:
        return _sign(url, store)
    except BackendRefusal as refused:
        return (refused.err.get("code"),)


@contextlib.contextmanager
def recording():
    """Collect `{url: signature}` of the foreign stores read inside, each signature taken BEFORE
    the read, so a renewal in between never pairs an old answer with a new signature."""
    global _OPENED
    held, _OPENED = _OPENED, {}
    try:
        yield _OPENED
    finally:
        _OPENED = held


def _record(url: str, signature: tuple) -> None:
    if _OPENED is not None:
        _OPENED.setdefault(url, signature)


def _origin_parts(url: str, base: str | None = None) -> tuple[str, str, str]:
    """`(transport, host, path)` of a remote URL, with no user, password, query or port; the host of
    a local path is empty, and a relative one is read from `base`."""
    url = url.strip()
    transport, host, path = "file", "", url
    if "://" in url:
        try:
            at = urlsplit(url)
            host = at.hostname or ""
        except ValueError:      # no host can be told from it: nothing of it but its path is kept
            return "file", "", url.split("://", 1)[1].rpartition("@")[2]
        transport = "ssh" if "ssh" in at.scheme else at.scheme.lower()
        path = unquote(at.path)
    elif (scp := _SCP_RE.match(url)) and not url.startswith(("/", ".")):
        transport, host, path = "ssh", scp.group("host").strip("[]"), scp.group("path")
    elif base and not os.path.isabs(url):
        path = os.path.normpath(os.path.join(base, url))
    path = path.replace("\\", "/").rstrip("/")
    return transport, host.lower(), path.lower().removesuffix(".git").rstrip("/")


def _azure_path(host: str, path: str) -> str | None:
    """`<org>/<project>/<repo>` of an Azure Repos address, in any of the forms it has."""
    legacy = host.endswith(".visualstudio.com") and host != "vs-ssh.visualstudio.com"
    if not (legacy or host in _AZURE_HOSTS):
        return None
    parts = [unquote(p).lower() for p in path.split("/") if p]    # the ssh form is encoded too
    if legacy:
        parts = parts[1:] if parts[:1] == ["defaultcollection"] else parts
        parts = [host.split(".", 1)[0], *parts]
    elif parts[:1] == ["v3"]:
        return "/".join(parts[1:]) if len(parts) == 4 else None
    if "_git" not in parts:
        return None
    at = parts.index("_git")
    if len(parts) != at + 2 or at not in (1, 2):
        return None
    org, repo = parts[0], parts[-1]
    return f"{org}/{parts[1] if at == 2 else repo}/{repo}"


def origin_identity(url: str | None, base: str | None = None) -> str:
    """`<host>/<path>` of a remote URL, lower-cased: one for ssh and https, and no credential in it.
    A local path is itself. Empty for no URL."""
    if not url:
        return ""
    _, host, path = _origin_parts(url, base)
    if (azure := _azure_path(host, path)) is not None:
        return f"dev.azure.com/{azure}"
    if ":" in host:         # an IPv6 literal: without brackets what is kept reads back as another host
        host = f"[{host}]"
    return f"{host}/{path.lstrip('/')}" if host else path


def origin_address(url: str | None, base: str | None = None) -> str:
    """The identity of `url` as `prepare` keeps it, with its transport: http is kept as https."""
    identity = origin_identity(url, base)
    if not identity:
        return ""
    transport, host, _ = _origin_parts(url, base)
    return f"{'https' if transport == 'http' else transport}://{identity}" if host else identity


def _is_azure(host: str) -> bool:
    """A host of Azure Repos, whether the path of the address can be read or not."""
    host = host.rstrip(".")
    return host in _AZURE_HOSTS or host == "visualstudio.com" or host.endswith(".visualstudio.com")


def _same_path(kept: str, seen: str, transports: set[str]) -> bool:
    """One path; or, between http(s) and ssh, one that ends in the other by whole parts, two or more of
    them: what a server serves below a prefix over one of the two and without it over the other."""
    short, long = sorted((kept.split("/"), seen.split("/")), key=len)
    if short == long:
        return True
    prefixed = "ssh" in transports and bool(transports & {"http", "https"})
    return prefixed and len(short) >= 2 and long[-len(short):] == short


def compare_origins(held: str | None, here: str | None, base: str | None = None) -> str:
    """`same` (or nothing was kept to compare with), `unknown` (this clone has none), `alias` (the path
    is the same and the host or a prefix of it is not: another address of the server, or another server)
    or `other`. A local path, a `file:` address and an address of Azure Repos are compared whole."""
    kept, seen = origin_identity(held), origin_identity(here, base)
    if not kept:
        return "same"
    if not seen:
        return "unknown"
    if kept == seen:
        return "same"
    (kept_by, kept_host, kept_path), (by, host, path) = _origin_parts(held), _origin_parts(here, base)
    whole = "file" in (kept_by, by) or not (kept_host and host) or _is_azure(kept_host) or _is_azure(host)
    return "alias" if not whole and _same_path(kept_path.lstrip("/"), path.lstrip("/"), {kept_by, by}) \
        else "other"


def own_name(backend, root: str | None = None) -> str | None:
    """`owner/repo`, lower-cased, of this repository: the declared name on Postgres, where a clone's
    `origin` is not what chose it, and the one of `origin` on git."""
    if getattr(backend, "name", "") == "postgres":
        return backend.repository.lower()
    return own_repo(origin_url(root))


def origin_url(root: str | None) -> str | None:
    return _origin_url(find_repo_root(root or os.getcwd()))


def own_repo(url: str | None) -> str | None:
    """`owner/repo`, lower-cased, of a URL with that path shape; None otherwise (Azure `/_git/`)."""
    if not url or "/_git/" in url:
        return None
    m = _TAIL_RE.search(url)
    return f"{m.group('owner').lower()}/{m.group('repo').lower()}" if m else None


def sibling_url(url: str | None, repo: str) -> str | None:
    """`url` with its trailing `<owner>/<repo>` replaced by `repo`, keeping `.git` as it was."""
    if own_repo(url) is None:
        return None
    m = _TAIL_RE.search(url)
    swapped = repo.replace("/", m.group("mid"))
    return f"{url[:m.start()]}{m.group('sep')}{swapped}{m.group('git') or ''}"


def _foreign(root: str, url: str) -> GitBackend:
    if url not in _FOREIGN:
        digest = hashlib.sha256(url.encode()).hexdigest()[:32]
        mirror = cache_path("mirrors", f"{digest}.git")
        _FOREIGN[url] = GitBackend(root, mirror_dir=mirror, remote_url=url)
    return _FOREIGN[url]


def _lookup_signature(row: dict | None) -> tuple:
    return tuple(sorted(row.items())) if row else ()


def _in_database(backend, repo: str, wanted: dict[str, str]) -> tuple[bool, dict | None]:
    """`(answered, specs)` of `repo` in the database of `backend`. It answers for a repository that
    is registered there, open and holding specs: a prepared one that did not move yet has a row and
    nothing in it, and would report its specs as missing. `specs` is None when it cannot be read."""
    key = f"postgres:{repo}@{id(backend)}"
    try:
        row = backend.registered(repo)
        _LOOKUPS[key] = backend, repo
        _record(key, _lookup_signature(row))
        if not (row and row["open"] and row["holds"]):
            return False, None
        return True, backend.sibling(row["name"]).read_specs(sorted(set(wanted.values())))
    except BackendRefusal as refused:
        _record(key, (refused.err.get("code"),))
        return True, None


def _say_why(backend, repo: str, refusal: dict) -> None:
    """A store that was left says where its specs went; say it where the member reads as unreadable."""
    if refusal.get("code") != "sp-store-moved" or not refusal.get("to"):
        return
    here = " and are not in this database" if getattr(backend, "name", "") == "postgres" else ""
    why = f"the specs of {repo} moved to {refusal['to']}{here}"
    if WHY.get(repo) != why:
        print(f"warning: {why}; its members read as unreadable", file=stderr())
    WHY[repo] = why


def read_members(backend, keys, root: str | None = None) -> tuple[dict, set[str]]:
    """`(members, unreadable)` for a mixed list of local and cross-repository keys: `members`
    maps every key to its info or None (absent from a store that was read), and `unreadable`
    names the keys whose store could not be read. One `read_specs` per store."""
    keys = [str(k) for k in keys]
    crossing = any(split_ref(k)[0] for k in keys)
    url = origin_url(root) if crossing else None
    self_repo = own_name(backend, root) if crossing else None
    local: dict[str, str] = {}
    foreign: dict[str, dict[str, str]] = {}
    for key in keys:
        bare = local_key(key, self_repo)
        repo, spec_id = split_ref(bare)
        if repo is None:
            local[key] = bare
        else:
            foreign.setdefault(repo, {})[key] = spec_id
    members: dict = {}
    unreadable: set[str] = set()
    if local:
        got = backend.read_specs(sorted(set(local.values())))
        members.update({key: got.get(bare) for key, bare in local.items()})
    no_fetch = fetching_off()
    for repo, wanted in foreign.items():
        if getattr(backend, "name", "") == "postgres":
            answered, got = _in_database(backend, repo, wanted)
            if answered:
                if got is None:
                    unreadable.update(wanted)
                members.update({key: (got or {}).get(spec_id) for key, spec_id in wanted.items()})
                continue
        target = sibling_url(url, repo)
        # A tracker's own numbers are no specs of a sibling store: there they are unreadable by contract.
        if getattr(backend, "name", "") in TRACKER_STORES:
            target = None
        store = _foreign(find_repo_root(root or os.getcwd()), target) if target else None
        got = None
        if store is not None:
            # A renewal that failed leaves the old mirror behind: it is not read as good.
            late = _overdue(target)
            refused_before = _RENEWED and (late or store.read_refusal)
            try:
                if _OPENED is not None:
                    _record(target, ("overdue",) if late else _sign(target, store))
                if not (refused_before or no_fetch and not store.has_local_ref()):
                    got = store.read_specs(sorted(set(wanted.values())))
                    # From a database, a sibling with no store branch may keep its specs anywhere.
                    if getattr(backend, "name", "") == "postgres" and not store.has_local_ref():
                        got = None
            except BackendRefusal as refused:
                _record(target, (refused.err.get("code"),))
                _say_why(backend, repo, refused.err)
                if _RENEWED:        # kept, so only the renewal goes to the network again
                    store.read_refusal = refused.err
                    _sign(target, store)
                else:
                    # A failed fetch still counts as fresh to this instance, which would then
                    # read an empty mirror as "missing": the next read starts from a new one.
                    _FOREIGN.pop(target, None)
            if _RENEWED:
                store.fetch_on_read = False
                if store._fetched_at is not None:       # a first read that fetched
                    _FETCHED.setdefault(target, _clock())
                used([target])
        if got is None:
            unreadable.update(wanted)
        members.update({key: (got or {}).get(spec_id) for key, spec_id in wanted.items()})
    return members, unreadable


def open_blocks(backend, infos: dict[str, dict] | None = None) -> dict[str, tuple[str, str]]:
    """`inherited_blocks` over the store. `infos`: every open spec, when the caller read them; a
    member outside them is read only below a blocked one. A kept answer is not edited."""
    if infos is None:
        return backend.kept_by_heads("open_blocks", lambda: _inherited_over(backend, None))
    return _inherited_over(backend, infos)


def _inherited_over(backend, infos: dict[str, dict] | None) -> dict[str, tuple[str, str]]:
    def batch(ids: list) -> dict:
        return backend.read_specs([int(i) if str(i).isdigit() else i for i in ids]) if ids else {}

    if infos is None:
        got = batch([s["id"] for s in backend.list_specs("plans")])
        infos = {str(k): v for k, v in got.items() if v}

    def read(ids: list[str]) -> dict:
        return {**{i: infos[i] for i in ids if i in infos}, **batch([i for i in ids if i not in infos])}

    return inherited_blocks(infos, read)
