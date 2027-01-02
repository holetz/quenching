"""What the specs pillar lends the portal (`cq` lends this module as `portal.store`).

The portal pillar never imports `specs` (`quenching.common.lent`): it borrows this module, which
opens the store through the same layer the verbs use, says whether the store takes writes, and
runs the role policy for a person clicking in the browser."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
import threading
import time
from contextvars import ContextVar

from quenching.common import store_mark
from quenching.common.config import find_repo_root, keeps_git_store, repository_document, store_declaration
from quenching.common.dates import today
from quenching.common.git import remotes_read_once, unattended
from quenching.common.output import PLAIN, own_streams, say
from quenching.common.refusal import refusal_kind
from quenching.common.remote import commit_base
from quenching.specs import claims, directory, members, roles
from quenching.specs.backends import forget_backend, open_backend, reset_listing_cache
from quenching.specs.backends.base import (READ_ONLY_ENV, READING_ONLY, BackendRefusal, SpecBackend,
                                          locked, transport_read_only)
from quenching.specs.backends.git import GitBackend, origin_url
from quenching.specs.commands import epic as epic_commands
from quenching.specs.commands.epic import composition_view, defer_lookups, deferred_lookups
from quenching.specs.completeness import derive
from quenching.specs.commands.notes import _reader
from quenching.specs.commands.plan import fetch_first
from quenching.specs.config import load_config
from quenching.specs.directory import ACTING
from quenching.specs.milestone_scope import read_infos, store_index
from quenching.specs.parse import edit
from quenching.specs.parse.epics import hold_blocked, member_state, parse_items
from quenching.specs.parse.sections import OMITTED_LINE
from quenching.specs.store import host_login

# The store's listing, its derived documents and the page being read are kept by the process: one verb at a time.
_STDIO = threading.RLock()
# The verbs that only read (`section` with `--write` is a write), whose answer may be reused.
_READS = frozenset({"activity", "effort", "findings", "flow", "forecast", "list", "milestones", "notes", "okrs", "projects", "rank",
                    "schedule", "section", "show", "status", "steps", "waiting",
                    "compositions", "verdicts", "scopes", "closings",
                    "holds"})
# (root, argv, reader or caller) -> (signature, foreign stores read, payload as JSON, PR answers it was built on or None)
_ANSWERS: dict = {}
#: Who the request being served is for, where a host answers for people (`acting`): keys every kept answer.
_CALLER: ContextVar[str | None] = ContextVar("quenching_loan_caller", default=None)
#: The verbs the write being served declared (`writing`): the guard of `acting` is lifted for them alone.
_OPEN: ContextVar[frozenset[str]] = ContextVar("quenching_loan_open", default=frozenset())
_PAGE: tuple[str, tuple | None] | None = None      # (root, signature) while a page is read, `one_read`
#: How many answers are kept, and how many bytes of them: the oldest goes first.
MAX_ANSWERS, MAX_ANSWERS_BYTES = 512, 64_000_000


@contextlib.contextmanager
def acting(caller: str, person: str = ""):
    """The verbs run inside answer for `caller`, whom an embedding host vouches for: `person` is their id in
    `specs.people`, or "" when the directory does not know them, and the identity of the process answers nothing. No
    kept answer passes between callers, whichever verb gave it, and nothing inside writes to the store but the verbs of
    a `writing`."""
    given = [(_CALLER, caller), (ACTING, person), (READING_ONLY, True)]
    held = [(var, var.set(value)) for var, value in given]
    try:
        yield
    finally:
        for var, token in reversed(held):
            var.reset(token)


@contextlib.contextmanager
def writing(verbs):
    """Inside `acting`, the store takes the writes of `verbs` and of no other: the names a route of the portal declares,
    each as `_named` says it, over a store that commits at once. Who calls has judged the person; the store itself stops
    what is not in the list."""
    held = _OPEN.set(frozenset(verbs))
    try:
        yield
    finally:
        _OPEN.reset(held)


def _named(argv: list[str]) -> str:
    """The name of a call in the list of `writing`: the verb, with what tells a narrow write of it from every other,
    the subverb of `link` and the record of `record`."""
    at = {"link": 1, "record": 2}.get(argv[0] if argv else "")
    return " ".join([*argv[:1], *(argv[at:at + 1] if at else ())])


def _signature(root: str) -> tuple | None:
    """What a read of the store at `root` depends on: the store's refs, the day, the live
    reservations and the config files. None when the backend cannot tell when it changed. The PR
    answers are not here: only a read that asked for one depends on them (`_ANSWERS`)."""
    backend, err = open_backend(root)
    index = None if err else getattr(backend, "index_signature", None)
    if index is None:
        return None
    try:
        refs = index()
    except BackendRefusal:
        return None
    snap = claims.snapshot(root, max_age=claims.LIST_TTL)
    held = []
    for spec_id in sorted(snap["leases"]):
        lease = claims.reading(snap, spec_id)
        held.append((spec_id, lease["holder"], lease["label"], lease["live"]))
    config = []
    for name in ("quenching.json", "quenching.local.json"):
        try:
            config.append(os.stat(os.path.join(root, ".agents", name)).st_mtime_ns)
        except OSError:
            config.append(None)
    return (refs, today(), tuple(held), tuple(config))


@contextlib.contextmanager
def one_read(root: str):
    """One page of the portal: every verb inside answers from the store as the first one found it,
    asked of git once instead of once per verb. For reads only; a write runs outside it."""
    global _PAGE
    with _STDIO, remotes_read_once():
        if _PAGE is not None:
            yield
            return
        reset_listing_cache()
        _PAGE = (root, _signature(root))
        store = open_backend(root)[0]
        holds = hasattr(store, "hold_heads")
        try:
            if holds:
                store.hold_heads = True
            yield
        finally:
            _PAGE = None
            if holds:
                store.hold_heads = False


def _keep(key: tuple, answer: tuple) -> None:
    """Keep `answer`, whose third part is its text, and let the oldest go while they are too many or too large."""
    _ANSWERS.pop(key, None)
    if sys.getsizeof(answer[2]) > MAX_ANSWERS_BYTES:
        return
    _ANSWERS[key] = answer
    held = sum(sys.getsizeof(kept[2]) for kept in _ANSWERS.values())
    while len(_ANSWERS) > MAX_ANSWERS or held > MAX_ANSWERS_BYTES:
        held -= sys.getsizeof(_ANSWERS.pop(next(iter(_ANSWERS)))[2])


def _reads(argv: list[str]) -> bool:
    """`effort` reads with the spec alone and writes with any flag beside it."""
    if not argv or argv[0] not in _READS or "--write" in argv:
        return False
    return argv[0] != "effort" or len(argv) == 2


def _compositions(root: str, ids: list[str]) -> int:
    """Prints `{"ok": true, "compositions": {id: composition}}` of `ids`, each as `status <id>` composes it, from one
    read of what they list and one PR lookup for all of it: asked one by one, each composite costs its own."""
    backend, err = open_backend(root)
    if not err:
        try:
            holders = {k: info for k, info in backend.read_specs(ids).items() if info}
            listed = {k: [str(i["spec"]) for i in parse_items(info) if i["spec"]] for k, info in holders.items()}
            members_, unreadable = members.read_members(
                backend, list(dict.fromkeys(s for held in listed.values() for s in held)), root)
            states = epic_commands.pr_states(members_, root)
            inherited = members.open_blocks(backend)
            found = {}
            for k, held in listed.items():
                derived = derive(backend, holders[k], {s: members_.get(s) for s in held}, unreadable & set(held),
                                 root, {s: states[s] for s in held if s in states})
                found[k] = composition_view(holders[k], hold_blocked(holders[k], derived, inherited))
        except BackendRefusal as refused:
            err = refused.err
    if err:
        say(json.dumps({**err, "ok": False}, ensure_ascii=False))
        return 2
    say(json.dumps({"ok": True, "compositions": found}, ensure_ascii=False))
    return 0


def _verdicts(root: str, ids: list[str]) -> int:
    """Prints `{"ok": true, "verdicts": {id: state}}` of `ids`, each as a composition listing it would judge it
    (`member_state`, with its PR looked up), from one read and one PR lookup for all of them."""
    backend, err = open_backend(root)
    if not err:
        try:
            held, unreadable = members.read_members(backend, ids, root)
            states = epic_commands.pr_states(held, root)
            found = {k: "unverified" if k in unreadable
                     else member_state(held.get(k), states.get(k), looked_up=True) for k in ids}
        except BackendRefusal as refused:
            err = refused.err
    if err:
        say(json.dumps({**err, "ok": False}, ensure_ascii=False))
        return 2
    say(json.dumps({"ok": True, "verdicts": found}, ensure_ascii=False))
    return 0


def _scopes(root: str, ids: list[str]) -> int:
    """Prints `{"ok": true, "scopes": {milestone: rows}}` of the milestones `ids`, each row the `id`, `phase`, `story`
    and `done` that `milestones <id>` answers, from one read of the config and of the store for all of them: the home
    card asks only whether anything is left."""
    backend, err = open_backend(root)
    if not err:
        try:
            infos = read_infos(backend)
            index = store_index(backend, infos, load_config(root))
            found = {k: [{"id": key, "phase": infos[key]["phase"], "story": index.is_story(key),
                          "done": index.done(key)} for key in index.of(k)] for k in ids}
        except BackendRefusal as refused:
            err = refused.err
    if err:
        say(json.dumps({**err, "ok": False}, ensure_ascii=False))
        return 2
    say(json.dumps({"ok": True, "scopes": found}, ensure_ascii=False))
    return 0


def _closings(root: str, ids: list[str]) -> int:
    """Prints `{"ok": true, "closings": {id: day}}`: the local day of each spec's last `archive` event, from the one
    kept read of the activity feed (`forecast.feed_events`). `ids` is not used."""
    from quenching.specs.forecast import departure_of, feed_events
    backend, err = open_backend(root)
    if not err:
        try:
            found = {spec: day for spec, events in feed_events(backend).items()
                     if (day := departure_of({}, events)[0])}
        except BackendRefusal as refused:
            err = refused.err
    if err:
        say(json.dumps({**err, "ok": False}, ensure_ascii=False))
        return 2
    say(json.dumps({"ok": True, "closings": found}, ensure_ascii=False))
    return 0


def _holds(root: str, ids: list[str]) -> int:
    """Prints `{"ok": true, "holds": {step: spec ids}}`: what each human step holds (`steps.held_specs`), the same
    answer `milestones <id>` judges its steps by. `ids` is not used."""
    from quenching.specs.commands.steps import read_steps, reader
    from quenching.specs.steps import held_specs
    backend, err = open_backend(root)
    if not err:
        try:
            read = reader(backend)
            found = {str(i["id"]): sorted(held_specs(i, read)) for i in read_steps(backend)[0]}
        except BackendRefusal as refused:
            err = refused.err
    if err:
        say(json.dumps({**err, "ok": False}, ensure_ascii=False))
        return 2
    say(json.dumps({"ok": True, "holds": found}, ensure_ascii=False))
    return 0


def verb(root: str, argv: list[str], stdin: str | None = None) -> tuple[int, dict]:
    """`_verb`, and once more when a write of a hosted person lost a race (`refusal_kind`): it wrote nothing, and the
    verb judges again over what the store holds now."""
    code, payload = _verb(root, argv, stdin)
    if code and _OPEN.get() and _named(argv) in _OPEN.get() and refusal_kind(payload) == "stale":
        code, payload = _verb(root, argv, stdin)
    return code, payload


def _verb(root: str, argv: list[str], stdin: str | None = None) -> tuple[int, dict]:
    """`(exit, payload)` of `cq specs <argv> --json` on the store at `root`, run in this process
    the way the MCP server runs it: the same parser, role check and refusal codes as the CLI.
    Output that is not one JSON object is the refusal `sp-portal-verb`. `compositions <id>...`, `verdicts <id>...`,
    `scopes <milestone>...`, `closings` and `holds` are the loan's own reads, no verbs of `cq specs` (`_compositions`,
    `_verdicts`, `_scopes`, `_closings`, `_holds`)."""
    from quenching.specs.commands.cli import main
    from quenching.specs.notehint import muted     # a panel shows no hint, so none is spent
    out, err = io.StringIO(), io.StringIO()
    with _STDIO:
        paged = _PAGE is not None and _PAGE[0] == root
        if not paged:
            reset_listing_cache()   # what another process wrote since the last verb is seen
        reading = stdin is None and _reads(argv)
        signature = None if not reading else _PAGE[1] if paged else _signature(root)
        lookups = deferred_lookups()
        answers, asked = (lookups.answers, lookups.reads) if lookups else (0, 0)
        # `notes` answers for one person: another identity never gets the kept answer. Under a host no verb's
        # answer is shared, so none has to be proved free of who asked.
        caller = _CALLER.get()
        who = ("caller", caller, ACTING.get()) if caller is not None else \
            _reader(root, load_config(root)) if argv[:1] == ["notes"] else None
        key = (root, tuple(argv), who)
        if signature is not None:
            kept = _ANSWERS.get(key)
            if kept and kept[0] == signature and kept[3] in (None, answers) \
                    and all(members.foreign_signature(url) == was for url, was in kept[1].items()):
                members.used(kept[1])
                return 0, json.loads(kept[2])
        store = open_backend(root)[0] if reading else None
        plain = PLAIN.set(True)
        # asked of the store of now: the one of the start may be another by this request
        opened = not reading and ACTING.get() is not None and _named(argv) in _OPEN.get() \
            and getattr(open_backend(root)[0], "commits_at_once", False)
        guard = READING_ONLY.set(False) if opened else None
        try:
            if hasattr(store, "keep_derived"):      # a write derives every document it judges
                store.keep_derived = True
            with own_streams(out, err, io.StringIO(stdin or "")), muted(), members.recording() as foreign:
                try:
                    # `--json` right after the verb (and its subverb), so an argv that ends in `-- <text>` stays text
                    head = 2 if argv[:1] == ["link"] else 1
                    own = {"compositions": _compositions, "verdicts": _verdicts, "scopes": _scopes,
                           "closings": _closings, "holds": _holds}.get(argv[0] if argv else "")
                    code = own(root, argv[1:]) if own else \
                        main(["--root", root, *argv[:head], "--json", *argv[head:]])
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 2
        finally:
            if guard is not None:
                READING_ONLY.reset(guard)
            PLAIN.reset(plain)
            if hasattr(store, "keep_derived"):
                store.keep_derived = False
        # an answer built on a read that failed is asked again, never reused as good
        if signature is not None and code == 0 and '"storeRead": {' not in out.getvalue():
            _keep(key, (signature, foreign, out.getvalue(), answers if lookups and lookups.reads != asked else None))
    try:
        payload = json.loads(out.getvalue())
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        message = (err.getvalue() or out.getvalue()).strip()[-300:] or "the verb produced no result"
        return (code or 2), {"ok": False, "code": "sp-portal-verb", "message": message}
    return (code if isinstance(code, int) else 0), payload


def commit_pages(root: str) -> str:
    """The address of a commit page of the repository at `root`, from its `origin` (`remote.commit_base`), or ""."""
    return commit_base(origin_url(find_repo_root(root)) or "")


def has_code(root: str) -> bool:
    """Whether the project at `root` is a clone that git can read here: a host over a Postgres store may run in a
    folder with only `.agents/`, or on a machine with no git."""
    at = os.path.abspath(find_repo_root(root))
    while not os.path.exists(os.path.join(at, ".git")):
        at, below = os.path.dirname(at), at
        if at == below:
            return False
    return shutil.which("git") is not None


def agent_run() -> bool:
    """Whether this server runs inside an agent: then a note written here is an agent's and closes
    no question."""
    return roles.is_agent_run()


def fetch(root: str) -> None:
    """One fetch before a write that judges what the remote holds."""
    backend, err = open_backend(root)
    if not err and backend is not None:
        fetch_first(backend)


def open_store(root: str, database=None):
    """`(backend, refusal)`: the store of the repository at `root`, opened as `cq specs` opens it, or with the
    Postgres login that the function `database` answers at each connection. One given to a store that is no
    Postgres is refused: the host believes its people read a database."""
    if database is not None:
        if store_declaration(repository_document(root)[0]) != "postgres":
            return None, {"code": "sp-store-invalid", "exit": 2,
                          "message": "the host gives a database credential, and the configuration of this project does "
                                     "not declare a Postgres store; nothing was read"}
        host_login(root, database)
        forget_backend(root)
    return open_backend(root)


def hold(root: str, backend) -> None:
    """From now on no read of this store waits on the network: `refresh` is what fetches. A clone
    with no local copy of the store fetches once first, or the first page would be empty."""
    if hasattr(backend, "fetch_on_read"):
        if not (backend.has_local_ref() or members.fetching_off()):
            with unattended():
                backend.refresh_remote()
        backend.fetch_on_read = False
    claims.keep(root)


# -- bringing the store up to date, when a person asks ------------------------ #
_REFRESHES: dict = {}       # root -> the thread of its refresh, running or the last one
_REFRESHED: dict = {}       # root -> epoch in ms of the last refresh whose store answered
_REFRESHES_LOCK = threading.Lock()


def _start_refresh(root: str) -> threading.Thread:
    with _REFRESHES_LOCK:
        running = _REFRESHES.get(root)
        if running is None or not running.is_alive():
            running = _REFRESHES[root] = threading.Thread(target=_refresh, args=(root,), daemon=True,
                                                          name="quenching-store-refresh")
            running.start()
    return running


def refresh(root: str) -> None:
    """Fetch the store, the reservations and the foreign stores in use, and wait for them. One runs
    at a time: who asks meanwhile waits for the one running. It holds no lock a read needs, so the
    pages go on answering from what is held, and a failure keeps it."""
    _start_refresh(root).join()


def _refresh(root: str) -> None:
    def store() -> None:
        backend, err = open_backend(root)
        if err:
            return
        if hasattr(backend, "refresh_remote") and not members.fetching_off():
            backend.refresh_remote()
        if not getattr(backend, "read_notice", lambda: None)():
            _REFRESHED[root] = int(time.time() * 1000)

    for step in (store, lambda: claims.refresh(root), members.renew):
        try:
            with unattended():
                step()
        except Exception as exc:  # noqa: BLE001 — a network failure keeps what is held
            print(f"cq portal serve: refresh failed: {type(exc).__name__}: {exc}", file=sys.__stderr__)


def refresh_state(root: str) -> dict:
    """`{refreshing, refreshedAt}`: whether one is running, and when the store last answered (ms)."""
    running = _REFRESHES.get(root)
    return {"refreshing": bool(running and running.is_alive()), "refreshedAt": _REFRESHED.get(root)}


# -- sending what the portal wrote ------------------------------------------- #
#: How long the first write waits for the ones right behind it, so they leave in one push.
SEND_DELAY = 1.5
#: A push still running after this long is said on the screen.
SLOW_AFTER = 5.0
#: What git itself prints when a remote wanted a credential it was not given.
_AUTH_SAID = ("terminal prompts disabled", "Authentication failed", "could not read Username",
              "could not read Password", "Permission denied (publickey", "Permission denied (password",
              "Permission denied (keyboard-interactive")
_SENDERS: dict = {}     # root -> _Sender
_SENDERS_LOCK = threading.Lock()


def _outbox(root: str) -> GitBackend | None:
    """A git store of its own for `root`, so sending shares no instance with the verbs and no read
    waits on the network; None when there is nothing to send to (no git store, no remote) or the clone
    used Postgres and its file does not say `git`."""
    document, _, refusal = repository_document(root)
    if refusal or not keeps_git_store(document) or store_mark.refusal(root):
        return None
    repo = find_repo_root(root)
    url = origin_url(repo)
    return GitBackend(repo, remote_url=url) if url else None


def _send(root: str) -> tuple[str, str] | None:
    """Push the store branch once if anything is pending: None when it went (or there was nothing),
    else `(code, one line)`. A push that fails leaves the pending writes where they are, as does one whose pending
    ref could not be closed."""
    try:
        backend = _outbox(root)
        if backend is None or writes_blocked() or backend.pending_state() is None:
            return None
        with unattended():
            left = backend.push(collapse=False).get("unclosed")
    except BackendRefusal as exc:
        code, message = str(exc.err.get("code") or "sp-portal-send"), str(exc.err.get("message") or "")
    except Exception as exc:  # noqa: BLE001 — a background thread: the screen says it, nothing is lost
        code, message = "sp-portal-send", f"{type(exc).__name__}: {exc}"
    else:
        if not left:
            return None
        code, message = left["code"], left["message"]     # sent, and the pending ref stayed
    return _cause(code, message), " ".join(message.split())[:300]


def _cause(code: str, message: str) -> str:
    """`code`, or the narrower one of a cause git itself names; what the remote says is not read."""
    said = "\n".join(line for line in message.splitlines() if not line.lstrip().startswith("remote:"))
    if any(marker in said for marker in _AUTH_SAID):
        return "sp-portal-auth"
    if "[remote rejected]" in said and "hook declined)" in said:
        return "sp-portal-refused"
    return code


class _Sender:
    """The sends of one store: one waiting timer at a time, one push at a time."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.failure: tuple[str, str] | None = None
        self.busy = 0                               # sends scheduled or running
        self.started: float | None = None           # when the push now running began
        self._waiting: threading.Timer | None = None
        self._guard, self._one = threading.Lock(), threading.Lock()

    def soon(self, delay: float) -> None:
        with self._guard:
            if self._waiting is not None and delay > 0:
                return                              # the send already waiting takes this write too
            self.busy += 1
            self._waiting = threading.Timer(delay, self._run)
            self._waiting.daemon = True
            self._waiting.start()

    def _run(self) -> None:
        with self._guard:
            if self._waiting is threading.current_thread():
                self._waiting = None
        try:
            with self._one:
                self.started = time.monotonic()
                try:
                    self.failure = _send(self.root)
                finally:
                    self.started = None
        finally:
            with self._guard:
                self.busy -= 1


def send_soon(root: str, delay: float | None = None) -> None:
    """Send the store's pending writes in the background, after `delay` (`SEND_DELAY` when None)."""
    with _SENDERS_LOCK:
        sender = _SENDERS.setdefault(root, _Sender(root))
    sender.soon(SEND_DELAY if delay is None else delay)


def send_state(root: str) -> dict | None:
    """`{sending, slow, writes, since, code, message}` while the clone holds writes the remote lacks, else None.
    What is pending is read from the store, so it survives a restart; only the last failure's
    reason lives in this process."""
    try:
        backend = _outbox(root)
        pending = None if backend is None else backend.pending_state()
    except BackendRefusal:
        return None
    if pending is None:
        return None
    sender = _SENDERS.get(root)
    code, message = (sender and sender.failure) or ("", "")
    started = sender and sender.started
    return {"sending": bool(sender and sender.busy), "slow": bool(started and time.monotonic() - started >= SLOW_AFTER),
            "writes": backend.pending_writes(pending["commit"]), "since": pending["since"], "code": code, "message": message}


def pending_lookups() -> int:
    """How many PRs are still being asked for the first time."""
    lookups = deferred_lookups()
    return lookups.unanswered() if lookups else 0


def failed_lookups() -> int:
    """How many PRs hold a lookup that did not answer."""
    lookups = deferred_lookups()
    return lookups.failed() if lookups else 0


def finished_lookups() -> int:
    """How many lookups have ended since this process started."""
    lookups = deferred_lookups()
    return lookups.finished if lookups else 0


def await_lookups(timeout: float) -> int:
    """Wait until every first lookup answered, or `timeout`; how many are still being asked."""
    lookups = deferred_lookups()
    return lookups.wait(timeout) if lookups else 0


def serve_in_background(root: str, backend) -> None:
    """What a long-lived server turns on so no read waits on the network, plus one refresh: after
    it, only a person asks for another."""
    defer_lookups()
    members.hold()
    hold(root, backend)
    _start_refresh(root)


def warm(root: str, backend) -> None:
    """Derive the whole store on a thread, ahead of the first page. The verb answers on streams of its own, so what
    the server prints meanwhile is not mixed with it."""
    if hasattr(backend, "keep_derived"):
        threading.Thread(target=verb, args=(root, ["list", "--full", "--phase", "all"]), daemon=True,
                         name="quenching-store-warm").start()


def nested_heading(text: str) -> str | None:
    """The line of `text` that would open a section of its own inside a section body, else None: a panel asks before
    it creates the spec that would carry it."""
    return edit.nested_heading(text)


def omitted_line(text: str) -> str | None:
    """The notice of a shortened read that `text` carries, else None: asked, like `nested_heading`, before the
    spec is created."""
    found = OMITTED_LINE.search(text)
    return found.group(0).strip() if found else None


def writes_blocked() -> str:
    """Why the store takes no write, or "" when it does."""
    if SpecBackend.read_only or transport_read_only():
        return "the specs backend is read-only"
    return ""


def store_locked() -> str:
    """Why this process takes no write for anybody, or "": what `writes_blocked` says without the guard of the one
    request being served (`acting`), which `writing` lifts for the verbs of a write that was judged."""
    return "the specs backend is read-only" if locked() else ""


def configured_identity(root: str) -> tuple[str, str]:
    """The `(name, email)` git is configured with at `root`, "" for what is not."""
    return directory.configured_identity(root)


def person_name(root: str, name: str, email: str, person: str = "") -> str:
    """What the directory calls `person`, or, with none given, the person that git identity is, matched as
    `cq specs whoami` does; "" when it has nobody."""
    people = load_config(root).get("people") or []
    actor = next((p for p in people if p["id"] == person), None) if person else directory.match_actor(
        people, override=os.environ.get(directory.ACTOR_ENV), name=name, email=email)["actor"]
    return str(actor["name"] or actor["id"]) if actor else ""


def guard(action: str, root: str) -> tuple[dict | None, dict | None]:
    """`(warning, refusal)` of the role policy for `action`: a person clicking, never an agent run,
    and no override from the browser."""
    return roles.guard_action(action, root, agent=False)
