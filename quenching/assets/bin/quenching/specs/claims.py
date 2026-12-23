"""A build's reservation of a spec, visible to every machine that shares the `origin`.

The lease is the ref `refs/quenching/claims/<id>` on the remote. Its commit has no parent and a
tree holding one `lease.json`; creating, replacing and deleting it are pushes with
`--force-with-lease`, so the server compares and swaps and two machines can never both win. With
no remote the same ref lives in the local repository and `git update-ref <ref> <new> <old>` is the
compare-and-swap (`scope: local`).

Pure git: nothing here opens the specs backend. Whether a spec is terminal is the caller's answer,
passed in as `terminal`.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import tempfile
import time

from quenching.common.config import load_config, namespace
from quenching.common.git import _git_run
from quenching.common.identity import CLAIM_REFS, LEASE_EMAIL, NONE, current_session
from quenching.common.remote import without_credentials
from quenching.specs.backends.base import require_store_writes

CLAIMS = CLAIM_REFS
REMOTE_CLAIMS = "refs/quenching/remote-claims/"
LEASE_FILE = "lease.json"
SKEW = datetime.timedelta(minutes=2)
# How long a snapshot is reused: one command reads several times in milliseconds, while a
# long-lived process (the MCP server) must not freeze the leases and their `at` for its lifetime.
SNAPSHOT_TTL = 5.0
# What a listing that only marks reservations accepts: the portal polls `list --full` every 30 s.
LIST_TTL = 120.0
# What a refused push shows: the last lines of each stream, of the last ones looked at, each cut.
TAIL_LINES, LOOKED_AT, LINE_MAX = 8, 40, 300
# A line longer than this is left out unread: cutting it could part a value from its name.
LONG_LINE = 2000
# What a terminal obeys rather than shows; a line is judged with it removed and read as a space.
_CONTROL_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
                         r"|[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# A line is left out on the look of a credential, not on proof: losing a harmless one is cheaper
# than one value in a transcript.
_SECRET_WORD = r"key|token|secret|pass|pwd|auth|cookie|credential|bearer|signature|sig\b|session"
_WORD_RE = re.compile(rf"(?i){_SECRET_WORD}")
_VALUE_RE = re.compile(r"[=:]\s*\S")            # anywhere after the word
_CREDENTIAL_RE = re.compile(
    rf"(?i:--[\w-]*(?:{_SECRET_WORD})[\w-]*\s+\S)|(?i:bearer\s+\S)"
    r"|(?:^|\s)(?:-u|--user)[\s=]*[^\s:]+:\S|://[^/\s]*@"
    r"|gh[pousr]_|github_pat_|glpat-|[sr]k[-_](?:live|test|ant|proj)|AKIA|ASIA|AIza|npm_|xox[a-z]-"
    r"|ya29\.|eyJ|PRIVATE KEY|\*\*\*")
_RUN_RE = re.compile(r"[A-Za-z0-9+=]{16,}")     # a path or a name is broken by `/ . - _`
_URLSAFE_RE = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# The lease travels to the remote: its commit never carries the user's identity. The allowlist
# exempts this one address on the claims namespace (`common/identity.py`).
IDENTITY = {"GIT_AUTHOR_NAME": "quenching", "GIT_AUTHOR_EMAIL": LEASE_EMAIL,
            "GIT_COMMITTER_NAME": "quenching", "GIT_COMMITTER_EMAIL": LEASE_EMAIL}
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ClaimError(Exception):
    """git could not answer: a refusal (exit 2), never a lost lease."""


def valid_id(spec_id: str) -> bool:
    return bool(_ID.match(str(spec_id))) and ".." not in str(spec_id)


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def _stamp(moment: datetime.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(stamp: str | None) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def claim_minutes(root: str) -> int:
    # deferred: the config package loads the session pillar, and a read asks for no minutes
    from quenching.config.autonomy import coerce as coerce_autonomy

    block = namespace(load_config(root), "shared").get("autonomy")
    return coerce_autonomy(block)[0]["claimMinutes"]


def _mixed(run: str, *kinds) -> bool:
    return all(any(map(kind, run)) for kind in kinds)


def _secret_like(line: str) -> bool:
    word = _WORD_RE.search(line)
    if (word and _VALUE_RE.search(line, word.end())) or _CREDENTIAL_RE.search(line):
        return True
    return (any(_mixed(run, str.isalpha, str.isdigit) and not _SHA_RE.fullmatch(run)
                for run in _RUN_RE.findall(line))
            or any(_mixed(run, str.islower, str.isupper, str.isdigit)
                   for run in _URLSAFE_RE.findall(line)))


def _shown_lines(text: str) -> tuple[list[str], int]:
    """The last lines of one stream that may be shown, and how many were left out. A line that
    looks like a credential takes its neighbours with it, and two that only look like one joined
    go too: a value can be parted from its name, or in two, by a line break."""
    # deferred: only a refused push needs the masks, and most commands never push a claim
    from quenching.common.leak import shown_error
    from quenching.specs.parse.fields import redact_email

    every = [line for line in re.split(r"[\r\n]+", text) if line.strip() not in ("", "Done")]
    lines = every[-LOOKED_AT:]
    long = [len(line) > LONG_LINE for line in lines]
    joined = ["" if big else _CONTROL_RE.sub("", line).strip() for line, big in zip(lines, long)]
    spaced = ["" if big else _CONTROL_RE.sub(" ", line).strip() for line, big in zip(lines, long)]
    found = {i for i in range(len(lines))
             if long[i] or _secret_like(joined[i]) or _secret_like(spaced[i])}
    parted = {k for i in range(len(lines) - 1)
              if not {i, i + 1} & found and _secret_like(joined[i] + joined[i + 1])
              for k in (i, i + 1)}
    out = {k for i in found | parted for k in (i - 1, i, i + 1) if 0 <= k < len(lines)}
    # The first line looked at may be the value of a name that was not looked at.
    first = 1 if len(every) > len(lines) else 0
    kept = [redact_email(shown_error(spaced[i]))[:LINE_MAX]
            for i in range(first, len(lines)) if i not in out]
    return kept[-TAIL_LINES:], len(out)


def _tail(*streams: str) -> list[str]:
    """What a message carries of a refused push: each stream's last lines, then one count of the
    lines left out."""
    shown, dropped = [], 0
    for kept, out in map(_shown_lines, streams):
        shown += kept
        dropped += out
    if dropped:
        shown.append(f"{dropped} line{'s' if dropped > 1 else ''} left out: "
                     f"{'they' if dropped > 1 else 'it'} may hold a secret")
    return shown


def _pre_push_exit(trace: str) -> int | None:
    """The exit code of a `pre-push` that failed, as git's own trace2 events of one push record it,
    or `None`: not run, passed, or not recorded. Only the first process of the trace is read, so a
    hook of a local remote, or of a push the hook itself runs, is never taken for this one."""
    try:
        with open(trace, encoding="utf-8", errors="replace") as fh:
            events = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return None
    hooks, sid = set(), events[0].get("sid") if events else None
    for event in events:
        if event.get("sid") != sid:
            continue
        if event.get("event") == "child_start" and event.get("hook_name") == "pre-push":
            hooks.add(event.get("child_id"))
        elif event.get("event") == "child_exit" and event.get("child_id") in hooks:
            return event.get("code") or None
    return None


def machine_id(root: str) -> str:
    """The random id of this clone, generated once into its local git config — never a hostname
    or an email, because the holder goes to the remote."""
    code, out, _ = _git_run(root, "config", "--local", "--get", "quenching.machineId")
    if code == 0 and out.strip():
        return out.strip()
    value = secrets.token_hex(8)
    code, _, err = _git_run(root, "config", "--local", "quenching.machineId", value)
    if code != 0:
        raise ClaimError(f"git could not store quenching.machineId: {err.strip()}")
    return value


def session_id(explicit: str | None = None) -> str:
    return current_session(explicit) or NONE


def holder_of(machine: str, session: str) -> str:
    return f"{machine}:{session}"


def machine_of(holder: str | None) -> str:
    return str(holder or "").partition(":")[0]


class Store:
    """The claim refs of one repository: on `remote` when it is configured, else local."""

    def __init__(self, root: str, remote: str = "origin"):
        self.root = root
        self.remote = remote
        code, _, _ = _git_run(root, "remote", "get-url", "--", remote)
        if code not in (0, 2):
            raise ClaimError(f"git could not read the remote: {without_credentials(remote)}")
        self.scope = "remote" if code == 0 else "local"

    def _git(self, *argv: str) -> str:
        code, out, err = _git_run(self.root, *argv)
        if code != 0:
            raise ClaimError(f"git {argv[0]} failed: {without_credentials(err or out).strip()}")
        return out

    # — reading —
    def heads(self, spec_id: str | None = None) -> dict[str, str]:
        """`{id: sha}` of the claim refs, one id or all, read from the remote (or locally)."""
        pattern = CLAIMS + (str(spec_id) if spec_id is not None else "*")
        if self.scope == "local":
            out = self._git("for-each-ref", "--format=%(objectname) %(refname)", pattern)
        else:
            out = self._git("ls-remote", "--", self.remote, pattern)
        found = {}
        for line in out.splitlines():
            sha, _, ref = line.strip().partition(" " if self.scope == "local" else "\t")
            if ref.startswith(CLAIMS):
                found[ref[len(CLAIMS):]] = sha
        return found

    def _fetch(self, ids: list[str]) -> None:
        if self.scope == "local" or not ids:
            return
        self._git("fetch", "--quiet", "--no-tags", "--", self.remote,
                  *(f"+{CLAIMS}{i}:{REMOTE_CLAIMS}{i}" for i in ids))

    def lease(self, sha: str) -> dict:
        code, out, _ = _git_run(self.root, "cat-file", "blob", f"{sha}:{LEASE_FILE}")
        if code != 0:
            return {}
        try:
            value = json.loads(out)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def read(self, spec_id: str) -> tuple[str | None, dict]:
        sha = self.heads(spec_id).get(str(spec_id))
        if sha is None:
            return None, {}
        self._fetch([str(spec_id)])
        return sha, self.lease(sha)

    def read_all(self) -> dict[str, tuple[str, dict]]:
        heads = self.heads()
        self._fetch(sorted(heads))
        return {i: (sha, self.lease(sha)) for i, sha in heads.items()}

    # — writing —
    def make(self, lease: dict) -> str:
        require_store_writes()
        code, blob, err = _git_run(self.root, "hash-object", "-w", "--stdin",
                                   stdin=json.dumps(lease, indent=2, sort_keys=True) + "\n")
        if code != 0:
            raise ClaimError(f"git hash-object failed: {err.strip()}")
        code, tree, err = _git_run(self.root, "mktree",
                                   stdin=f"100644 blob {blob.strip()}\t{LEASE_FILE}\n")
        if code != 0:
            raise ClaimError(f"git mktree failed: {err.strip()}")
        env = {**os.environ, **IDENTITY}
        code, sha, err = _git_run(self.root, "commit-tree", tree.strip(), "-m",
                                  f"claim {lease.get('spec')} {lease.get('holder')}", env=env)
        if code != 0:
            raise ClaimError(f"git commit-tree failed: {err.strip()}")
        return sha.strip()

    def swap(self, spec_id: str, new: str | None, expected: str | None) -> bool:
        """Compare-and-swap the claim ref: True when it moved, False when another writer got
        there first. `new=None` deletes; `expected=None` demands the ref be absent."""
        require_store_writes()
        try:
            return self._swap(spec_id, new, expected)
        finally:
            invalidate()  # won or lost, the claim refs moved: no cached snapshot is current

    def _swap(self, spec_id: str, new: str | None, expected: str | None) -> bool:
        ref = CLAIMS + str(spec_id)
        refused_by = None
        if self.scope == "local":
            if new is None:
                argv = ("update-ref", "-d", ref, *((expected,) if expected else ()))
            else:
                argv = ("update-ref", ref, new, expected or "0" * 40)
            code, out, err = _git_run(self.root, *argv)
        else:
            lease = f"--force-with-lease={ref}:{expected or ''}"
            with tempfile.TemporaryDirectory(prefix="quenching-push-") as tmp:
                trace = os.path.join(tmp, "trace2.json")
                code, out, err = _git_run(self.root, "push", "--quiet", "--porcelain", lease,
                                          "--", self.remote, f"{new or ''}:{ref}",
                                          env={**os.environ, "GIT_TRACE2_EVENT": trace})
                refused_by = _pre_push_exit(trace) if code != 0 else None
        if code == 0:
            return True
        # Refused: the swap lost when the ref no longer holds what was expected (another writer
        # moved it); a ref still at the expected value means git refused for another reason.
        if self.heads(spec_id).get(str(spec_id)) != expected:
            return False
        if refused_by:
            why = f"the pre-push hook refused the push (exit {refused_by})"
            todo = ("fix what the hook asks for and claim again; run the hook by hand to see "
                    "its full output")
        else:
            verb = "update-ref" if self.scope == "local" else "push"
            why, todo = f"git {verb} exited {code}", "fix what git reports and claim again"
        raise ClaimError(f"git could not move {ref}: {why}: {' | '.join(_tail(out, err))}"
                         f" — next: {todo}")


def view(lease: dict, me: str, at: datetime.datetime, terminal: bool = False) -> dict:
    """The lease as a caller reads it: `live` is unexpired (past the clock skew) on a spec that is
    not terminal; `mine` is the same machine."""
    expires = _parse(lease.get("expires"))
    expired = expires is None or at > expires + SKEW
    return {"spec": lease.get("spec"), "holder": lease.get("holder"),
            "label": lease.get("label"), "stage": lease.get("stage"),
            "acquired": lease.get("acquired"), "renewed": lease.get("renewed"),
            "expires": lease.get("expires"), "expired": expired, "terminal": terminal,
            "mine": bool(me) and machine_of(lease.get("holder")) == machine_of(me),
            "live": not expired and not terminal}


def new_lease(spec_id: str, holder: str, label: str | None, minutes: int,
              at: datetime.datetime, acquired: str | None = None) -> dict:
    lease = {"spec": str(spec_id), "holder": holder, "stage": "execute",
             "acquired": acquired or _stamp(at), "renewed": _stamp(at),
             "expires": _stamp(at + datetime.timedelta(minutes=minutes))}
    if label:
        lease["label"] = label
    return lease


_SNAPSHOTS: dict[tuple[str, str], dict] = {}
_TAKEN: dict[tuple[str, str], float] = {}  # monotonic instant each snapshot was stored


# Roots whose snapshot a background thread renews (`keep`), with the write generation seen then.
_KEPT: dict[tuple[str, str], int] = {}
_GENERATION = 0  # claim writes of this process


def keep(root: str, remote: str = "origin") -> None:
    """From now on a read of `root` never fetches: it answers the snapshot held, however old,
    or the refs mirrored by the last fetch; `refresh` renews it. A claim write of this process
    still invalidates at once, and the read that follows fetches."""
    _KEPT[(os.path.abspath(root), remote)] = _GENERATION


def release(root: str, remote: str = "origin") -> None:
    _KEPT.pop((os.path.abspath(root), remote), None)


def refresh(root: str, remote: str = "origin") -> None:
    """Take a new snapshot and only then swap the old one; a failed fetch keeps what is held."""
    key, generation = (os.path.abspath(root), remote), _GENERATION
    snap = _read(root, remote, fetch=True)
    if snap["available"] and generation == _GENERATION:
        _SNAPSHOTS[key], _TAKEN[key] = snap, time.monotonic()


def invalidate() -> None:
    """Drop every cached snapshot. `Store.swap` calls it on each claim write of this process
    (acquire, renew, release, take): every root of a repository reads the same remote, so one write
    makes any key stale. Writes of other processes stay bounded by the reader's `max_age`:
    `SNAPSHOT_TTL`, or `LIST_TTL` for `list --full`."""
    global _GENERATION
    _GENERATION += 1
    _SNAPSHOTS.clear()
    _TAKEN.clear()


def existing_machine(root: str) -> str:
    """The id of this clone when it has one; a read never generates it."""
    code, out, _ = _git_run(root, "config", "--local", "--get", "quenching.machineId")
    return out.strip() if code == 0 else ""


def snapshot(root: str, remote: str = "origin", max_age: float = SNAPSHOT_TTL) -> dict:
    """Every lease, read once per `max_age` seconds: `{available, scope, me, at, leases}`. Past
    `SNAPSHOT_TTL` a cached read carries the present `at`, so its leases still expire on time.

    One fetch (`--prune`) mirrors `refs/quenching/claims/*` into `refs/quenching/remote-claims/*`
    and the rest is local. A repository that git cannot read answers `available: False` with no
    leases: reading the reservations never fails the caller.

    `unreadable` lists the ids whose `lease.json` is absent, corrupt or empty: `Store.lease` answers
    `{}` for them, which `view` reads as expired, so a chooser that must not free what it cannot read
    (`cq git stale`) asks this list instead."""
    key = (os.path.abspath(root), remote)
    taken = _TAKEN.get(key)
    held = _SNAPSHOTS.get(key)
    if key in _KEPT and held is not None:
        return {**held, "at": now()}
    if key in _SNAPSHOTS and taken is not None:
        age = time.monotonic() - taken
        if age < SNAPSHOT_TTL:
            return _SNAPSHOTS[key]
        if age < max_age:
            return {**_SNAPSHOTS[key], "at": now()}
    snap = _read(root, remote, fetch=_KEPT.get(key) != _GENERATION)
    _SNAPSHOTS[key] = snap
    _TAKEN[key] = time.monotonic()
    return snap


def _read(root: str, remote: str, fetch: bool) -> dict:
    """One snapshot of the claim refs; `fetch=False` reads the refs as the last fetch left them."""
    me = existing_machine(root)
    snap = {"available": False, "scope": None, "me": me, "at": now(), "leases": {},
            "unreadable": []}
    try:
        store = Store(root, remote)
        if store.scope == "local":
            found = store.read_all()
        else:
            if fetch:
                store._git("fetch", "--quiet", "--no-tags", "--prune", "--", remote,
                           f"+{CLAIMS}*:{REMOTE_CLAIMS}*")
            out = store._git("for-each-ref", "--format=%(objectname) %(refname)", REMOTE_CLAIMS)
            found = {}
            for line in out.splitlines():
                sha, _, ref = line.strip().partition(" ")
                if ref.startswith(REMOTE_CLAIMS):
                    found[ref[len(REMOTE_CLAIMS):]] = (sha, store.lease(sha))
        snap.update(available=True, scope=store.scope,
                    leases={i: lease for i, (_, lease) in found.items()},
                    unreadable=sorted(i for i, (_, lease) in found.items() if not lease))
    except ClaimError:
        pass
    return snap


def reading(snap: dict, spec_id, terminal: bool = False) -> dict | None:
    """What a chooser needs of one spec's lease — `{holder, label, expires, mine, live}` — or
    `None` when the spec holds none (or the snapshot could not be read)."""
    lease = snap["leases"].get(str(spec_id))
    if lease is None:
        return None
    v = view({**lease, "spec": str(spec_id)}, snap["me"], snap["at"], terminal)
    return {k: v[k] for k in ("holder", "label", "expires", "mine", "live")}
