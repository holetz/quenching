"""The epic verbs — `epic add`, `status --epic` and `next --epic`.

An epic is a spec whose `## Tasks` items reference member specs (`parse/epics.py` owns the
grammar and the derivation, which is pure). This module is only the backend plumbing: read the
epic and its members in ONE `read_specs` call, hand them to the derivation, print the answer.
Nothing here is written back on a read, so a member's state is never stored twice."""
from __future__ import annotations

import json
import re
import os
import subprocess
import threading
import time
from queue import Queue

from quenching.common.output import say as print, stdin
from quenching.common.config import (azure_detect, azure_repository, declared_alias_provider, detect_provider,
                                      origin_remote)
from quenching.common.git import run_network
from quenching.common.remote import alias_provider, azure_target, normalize_remote, remote_host
from quenching.common.tools import spawn_argv
from quenching.specs import requests
from quenching.specs import claims
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter, front_fields
from quenching.specs.config import load_config
from quenching.specs.contract import CONTRACTS, envelope
from quenching.specs.members import WHY, open_blocks, own_name, read_members
from quenching.specs.parse import derive_info
from quenching.specs.parse.deps import find_cycle_through
from quenching.specs.parse.edit import upsert_section
from quenching.specs.parse.epics import (closed_past, composition_edges, derive_epic, given_up, group_titles, is_remote, still_open,
                                         local_key, member_key, next_label, parse_items,
                                         is_declared_epic, open_block, organises_work, presentation_level, pr_number,
                                         render_item, split_ref, block_of, block_said, hold_blocked, unblock_command)
from quenching.specs.parse.fields import scalar_break
from quenching.specs.parse.records import unreadable_reason
from quenching.specs.parse.sections import parse_sections
from quenching.specs.parse.tasks import (malformed_field, malformed_lines,
                                         malformed_tasks_error)
from quenching.specs.parse.text import HEADING_RE, mask_comments, split_lines

LABEL_RE = re.compile(r"^[A-Za-z0-9][\w.-]*$")
GROUP_NUMBER_RE = re.compile(r"^\d+\.\s*")
# The item states `status --epic` lists as blocked, each with its reasons.
HELD = ("blocked", "dropped", "missing", "unmerged", "unverified", "unreadable")
# `az repos pr` `status` in `gh pr view`'s `state` vocabulary, so the derivation reads one.
AZURE_PR_STATE = {"completed": "MERGED", "active": "OPEN", "abandoned": "CLOSED"}
# The most PR lookups `pr_states` keeps in flight at once.
PR_LOOKUPS = 8
# The same behind a page of the portal: `az` spends seconds of CPU per call, and eight at once take
# it from the page being read.
DEFERRED_LOOKUPS = 3
# `(provider, repo, root, target) -> (state, head)` of the PRs already seen MERGED, a terminal
# state whose head never changes either. None keeps it off: only a long-lived server turns it on
# (`remember_merged`), because a one-shot CLI process would never read it back.
_MERGED: dict | None = None


def remember_merged() -> None:
    """Keep every MERGED PR lookup for the rest of this process."""
    global _MERGED
    if _MERGED is None:
        _MERGED = {}


class _Answers(int):
    """How many answers changed, as one read saw it: the count, and the keys the read then asked.
    Two are equal while the counts are and none of those keys is due to be asked again, so a
    caller that keeps a read until this changes also lets it fall by age."""

    def __new__(cls, count: int, lookups: DeferredLookups):
        self = super().__new__(cls, count)
        self.lookups, self.keys = lookups, set()
        return self

    def __eq__(self, other):
        if not isinstance(other, int):
            return NotImplemented
        keys = self.keys | getattr(other, "keys", set())
        return int(self) == int(other) and not any(map(self.lookups.due, keys))

    def __ne__(self, other):
        equal = self.__eq__(other)
        return equal if equal is NotImplemented else not equal

    __hash__ = int.__hash__


class DeferredLookups:
    """PR lookups answered from memory and asked on background threads, for a server whose pages
    never wait on the provider. `MERGED` is final, and kept for the next run too (`merged_prs`); an
    open or failed answer is asked again after `RETRY_S`, the last one standing meanwhile. `reads`
    counts the questions and `answers` the answers that changed one (`_Answers`), so a caller that
    caches a read knows whether it depends on them and when to redo it."""

    RETRY_S = 600.0

    def __init__(self) -> None:
        self._changed = 0
        self._seen = _Answers(0, self)      # what the read running now asked
        self.reads = 0
        self._merged: dict[str, dict] = {}      # repository -> what earlier runs saw merged or closed
        self._known: dict = {}      # key -> (answer or None, monotonic instant)
        self._asking: set = set()
        self._queue: Queue = Queue()
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)     # no first lookup is left
        self.finished = 0                                # lookups ended, ever
        self._workers = 0

    @property
    def answers(self) -> int:
        """The count, taken before a read: the keys asked from now on are that read's."""
        self._seen = _Answers(self._changed, self)
        return self._seen

    @answers.setter
    def answers(self, count: int) -> None:
        self._changed = int(count)

    def due(self, key) -> bool:
        """Whether `key` holds an open or failed answer older than `RETRY_S` nobody is asking."""
        with self._lock:
            held = self._known.get(key)
            if held is None or key in self._asking:
                return False
            got, at = held
            return (got is None or got[0] == "OPEN") and time.monotonic() - at >= self.RETRY_S

    def get(self, key, ask, repository: str = "", pr: str = ""):
        """The answer held for `key`, or None; `ask` is queued when there is none worth keeping.
        `repository` and `pr` name the PR outside this process; without them nothing is kept."""
        from quenching.specs import merged_prs
        with self._lock:
            self.reads += 1
            if repository and repository not in self._merged:
                self._merged[repository] = merged_prs.load(repository)
            kept = self._merged.get(repository, {}).get(pr)
            if kept and kept[0] == "MERGED":
                return kept
            self._seen.keys.add(key)
            if kept and key not in self._known:     # closed may be reopened: it answers and is asked again
                self._known[key] = (kept, float("-inf"))
            held = self._known.get(key)
            if held is not None:
                got, at = held
                if (got and got[0] == "MERGED") or time.monotonic() - at < self.RETRY_S:
                    return got
            if key not in self._asking:
                self._asking.add(key)
                self._queue.put((key, ask, repository, pr))
                if self._workers < DEFERRED_LOOKUPS:
                    self._workers += 1
                    threading.Thread(target=self._work, daemon=True,
                                     name="quenching-pr-lookup").start()
            return held[0] if held is not None else None

    def unanswered(self) -> int:
        """How many PRs are being asked for the first time: what still reads as unverified."""
        with self._lock:
            return self._first()

    def _first(self) -> int:
        return len(self._asking - set(self._known))

    def failed(self) -> int:
        """How many PRs hold a lookup that did not answer."""
        with self._lock:
            return sum(1 for got, _ in self._known.values() if got is None)

    def wait(self, timeout: float) -> int:
        """Block until no PR is being asked for the first time, or `timeout`; how many still are."""
        with self._idle:
            self._idle.wait_for(lambda: not self._first(), timeout)
            return self._first()

    def _work(self) -> None:
        from quenching.specs import merged_prs
        while True:
            key, ask, repository, pr = self._queue.get()
            try:
                got = ask()
            except Exception:  # noqa: BLE001 — a failed lookup is an answer to retry later
                got = None
            with self._lock:
                before = self._known.get(key, (None, 0))[0]
                self._known[key] = (got, time.monotonic())
                self._asking.discard(key)
                self.finished += 1
                if not self._first():
                    self._idle.notify_all()
                self._changed += got != before      # the same answer changes no read
                if got and repository:
                    merged_prs.keep(repository, pr, got)


# None keeps every lookup inline, as the CLI and the MCP server read.
_DEFERRED: DeferredLookups | None = None


def defer_lookups() -> DeferredLookups:
    """Answer PR states from memory and ask the provider in the background from now on: only the
    portal turns it on."""
    global _DEFERRED
    if _DEFERRED is None:
        _DEFERRED = DeferredLookups()
    return _DEFERRED


def deferred_lookups() -> DeferredLookups | None:
    return _DEFERRED


def _merge_record_names_the_pr(member: dict) -> bool:
    rec = member["frontmatter"].get("merge")
    named = str(rec.get("pr", "")).strip() if isinstance(rec, dict) else ""
    return bool(named) and named == pr_number(member)


def _refuse(out: Emitter, args, code: str, message: str, **extra) -> int:
    return out.emit_err(args.json, {"code": code, "exit": 2, "message": message, **extra})


def _pr_target(member: dict) -> str:
    """What `gh pr view` is given: the recorded `pr.url` when it is a URL (it names the repository
    itself), else the bare number, which `gh` resolves against the working directory."""
    rec = member["frontmatter"].get("pr")
    url = str(rec.get("url", "")).strip() if isinstance(rec, dict) else ""
    return url if url.startswith(("http://", "https://")) else pr_number(member)


def _provider(root: str | None) -> str | None:
    """`github`, `azure-boards`, or None when the origin names neither host."""
    try:
        root = root or os.getcwd()
        return detect_provider(root)[0] or declared_alias_provider(root)
    except Exception:  # an unreadable origin keeps the GitHub route
        return None


def _pr_view(member: dict, provider: str | None, root: str | None,
             timeout: int, repo: str | None = None) -> tuple[str, str, str] | None:
    """`(state, head branch, head commit)` of the member's PR as its provider reports it, or None. Azure is read
    with `az repos pr show`, in the organization `root`'s origin names (`azure_detect`); a
    member of another repository's store is read with `gh pr view --repo <owner>/<repo>`."""
    if repo:
        argv = ["gh", "pr", "view", _pr_target(member), "--repo", repo,
                "--json", "state,headRefName,headRefOid"]
    elif provider == "azure-boards":
        argv = ["az", "repos", "pr", "show", f"--id={pr_number(member)}",
                *azure_detect(root or os.getcwd()), "--output=json"]
    else:
        argv = ["gh", "pr", "view", _pr_target(member), "--json", "state,headRefName,headRefOid"]
    try:
        r = subprocess.run(spawn_argv(argv), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=root)
        got = json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return _read_view(got, provider)


def _read_view(got: object, provider: str | None) -> tuple[str, str, str] | None:
    """`(state, head branch, head commit)` of one PR as its provider answered it, or None."""
    if not isinstance(got, dict):
        return None
    if provider == "azure-boards":
        state = AZURE_PR_STATE.get(str(got.get("status") or "").strip().lower(), "")
        head = str(got.get("sourceRefName") or "").removeprefix("refs/heads/")
        source = got.get("lastMergeSourceCommit")
        commit = source.get("commitId") if isinstance(source, dict) else None
    else:
        state, head = str(got.get("state") or "").strip(), got.get("headRefName")
        commit = got.get("headRefOid")
    return (state, head, str(commit or "")) if state else None


# A PR's web page on GitHub and on Azure DevOps, with whatever a person copied after the number.
_PR_WEB = re.compile(r"https?://([^/?#]+)/([\w.-]+)/([\w.-]+)/pull/(\d+)(?:[/?#].*)?")
_AZURE_WEB = re.compile(r"(https?://[^?#]+/_git/[^/?#]+)/pullrequest/\d+(?:[/?#].*)?", re.IGNORECASE)


def _github_host(host: str) -> str:
    return "github.com" if host == "github.com" or host.endswith(".github.com") else host


def pr_url_of_origin(url: str, origin: str, declared: str | None = None) -> bool:
    """Whether the PR address `url` is in the repository `origin` names: the same provider, host, organisation or
    owner, project and repository. Only then is its number this repository's to look up. `declared` is the provider
    the repository declares for an origin behind an SSH alias, whose own host says nothing."""
    web = _PR_WEB.fullmatch(url)
    if web:
        here = normalize_remote(origin)
        host, _, path = here.removeprefix("https://").partition("/")
        there = _github_host(remote_host(url))
        return path == f"{web[2]}/{web[3]}".lower() and (
            there == _github_host(host)
            or there == "github.com" and declared == "github" and alias_provider(origin) == "github")
    azure = _AZURE_WEB.fullmatch(url)
    named = [azure_target(azure[1]), azure_target(origin)] if azure else [None]
    return all(named) and len({tuple(part.casefold() for part in found) for found in named}) == 1


def _asked(argv: list[str], root: str | None, timeout: float) -> object:
    """The JSON `argv` printed, or None. Past `timeout` the command and all it started are killed."""
    try:
        r = run_network(spawn_argv(argv), timeout=timeout, cwd=root, input=b"")
        return json.loads(r.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _one_call(wanted: list, provider: str | None, root: str | None, timeout: float) -> list:
    """The views of the PRs of `wanted` from ONE provider call, None where it gave none.

    GitHub: one GraphQL query with an alias for each PR; a PR with no URL is read in the repository of `root`, and
    only the PRs of one host fit. Azure DevOps: `az repos pr list` takes no ids, so one call reads the newest 1000
    PRs of the repository and one older than those gets none."""
    if provider == "azure-boards":
        rows = _asked(["az", "repos", "pr", "list", "--status=all", "--top=1000",
                       *azure_repository(root or os.getcwd()), "--output=json"], root, timeout)
        held = {str(r.get("pullRequestId")): r for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
        return [_read_view(held.get(pr_number(m)), provider) for _, m, _ in wanted]
    aliases, host, local = {}, None, False
    for n, (_, member, repo) in enumerate(wanted):
        web = _PR_WEB.fullmatch(_pr_target(member))
        if web:
            if web[1].lower() != (host := host or web[1].lower()):
                continue
            owner, name, number = json.dumps(web[2]), json.dumps(web[3]), web[4]
        else:
            number = pr_number(member)
            if not number.isdigit():
                continue
            if repo:
                owner, name = map(json.dumps, repo.split("/", 1))
            else:
                owner, name, local = "$owner", "$name", True
        aliases[n] = (f"p{n}: repository(owner: {owner}, name: {name}) "
                      f"{{ pullRequest(number: {number}) {{ state headRefName headRefOid }} }}")
    if not aliases:
        return [None] * len(wanted)
    declared = "query($owner: String!, $name: String!) " if local else "query "
    argv = ["gh", "api", "graphql", "-f", f"query={declared}{{ {' '.join(aliases.values())} }}"]
    if local:
        argv += ["-F", "owner={owner}", "-F", "name={repo}"]
    if host and host != "github.com":
        argv += ["--hostname", host]
    # `gh` exits 1 when one PR of the query is not found, and still prints the others.
    got = _asked(argv, root, timeout)
    data = got.get("data") if isinstance(got, dict) else None
    data = data if isinstance(data, dict) else {}
    return [_read_view((data.get(f"p{n}") or {}).get("pullRequest"), provider) for n in range(len(wanted))]


def _merge_record_explains_the_head(member: dict, state: str) -> bool:
    """Whether a `branch.work` that no longer matches the PR's head is explained by the member's own
    `merge:` record: the PR is the one the record names and it is merged. `branch:` is write-once, so
    a branch renamed after the stamp keeps the old name on record; refusing the state there would
    hide a delivery the merge record itself proves."""
    pr = pr_number(member) or ""
    rec = member["frontmatter"].get("merge")
    named = str(rec.get("pr", "")).strip() if isinstance(rec, dict) else ""
    return bool(pr) and state == "MERGED" and named == pr


def pr_states(members: dict, root: str | None = None, timeout: int = 15, *,
              one_call: bool = False) -> dict[str, str]:
    """`member id -> PR state` for every archived member carrying a `pr:` record, read from `root`
    (the repository `--root` names, not the process cwd) with `gh pr view`, or `az repos pr show`
    when the origin is Azure DevOps. A lookup that fails, or whose head is not the member's
    recorded `branch.work`, is left out, and the derivation then marks it `unverified` — unless the
    member's `merge:` record names that same merged PR, which is what a branch renamed after the
    write-once `branch:` stamp looks like. A member with no `branch.work` has nothing to
    contradict. The lookups run concurrently (each is one network round trip), so a composite
    pays the slowest of them rather than their sum; the answer keeps the members' order.

    Under `defer_lookups` nothing waits: a member whose `merge:` record names its PR is `MERGED`
    with no lookup, and the rest answer from memory, unverified until the background answers. With `one_call`, a
    process that does not defer asks the provider once for all of them, `timeout` bounding that call."""
    wanted = [(str(sid), m, split_ref(sid)[0]) for sid, m in members.items()
              if m and m["phase"] == "archive" and pr_number(m)]
    deferred = _DEFERRED
    recorded = {sid for sid, m, _ in wanted
                if deferred is not None and _merge_record_names_the_pr(m)}
    out: dict[str, str] = dict.fromkeys(recorded, "MERGED")
    wanted = [w for w in wanted if w[0] not in recorded]
    provider = (_provider(root) or "github") if any(r is None for _, _, r in wanted) else None
    origin = origin_remote(root or os.getcwd()) if deferred is not None and provider else ""

    def key(w):
        return (None if w[2] else provider, w[2], root, _pr_target(w[1]))

    def view(w):
        if deferred is not None:
            return deferred.get(key(w), lambda: _pr_view(w[1], key(w)[0], root, timeout, w[2]),
                                w[2] or origin, _pr_target(w[1]))
        if _MERGED is not None and key(w) in _MERGED:
            return _MERGED[key(w)]
        return _pr_view(w[1], key(w)[0], root, timeout, w[2])

    if deferred is None and one_call:
        views = _one_call(wanted, provider, root, timeout) if wanted else []
    elif deferred is None and len(wanted) > 1:
        from concurrent.futures import ThreadPoolExecutor   # lazy: a leaf status never pays it
        with ThreadPoolExecutor(max_workers=min(PR_LOOKUPS, len(wanted))) as pool:
            views = list(pool.map(view, wanted))
    else:
        views = [view(w) for w in wanted]
    for w, got in zip(wanted, views):
        sid, m = w[0], w[1]
        if got is None:
            continue
        if _MERGED is not None and got[0] == "MERGED":
            _MERGED[key(w)] = got
        rec = m["frontmatter"].get("branch")
        work = str(rec.get("work", "")).strip() if isinstance(rec, dict) else ""
        if work and got[1] != work and not _merge_record_explains_the_head(m, got[0]):
            continue
        out[sid] = got[0]
    return out


def _why(keys) -> str:
    """What is known of why the stores of `keys` could not be read."""
    said = dict.fromkeys(WHY[repo] for key in keys if (repo := split_ref(key)[0]) in WHY)
    return f": {'; '.join(said)}" if said else ""


def load_epic(backend, epic_id, args, out: Emitter, root: str | None = None):
    """`(info, derived, None)` for a readable spec, or `(None, None, exit_code)` after a
    refusal. Any spec may be a composite; a spec with no member derives an empty composition."""
    got = backend.read_specs([epic_id])
    info = got.get(str(epic_id))
    if info is None:
        return None, None, _refuse(out, args, "sp-unknown-id", f"no spec with id '{epic_id}'",
                                   id=epic_id)
    ids = [i["spec"] for i in parse_items(info) if i["spec"]]
    members, unreadable = read_members(backend, ids, root)
    from quenching.specs.completeness import derive   # it imports this module
    return info, derive(backend, info, members, unreadable, root, pr_states(members, root)), None


def _find_group(titles: list[str], wanted: str) -> int | None:
    want = wanted.strip().casefold()
    for n, title in enumerate(titles, 1):
        bare = GROUP_NUMBER_RE.sub("", title).casefold()
        if want in (title.casefold(), bare) or bare.startswith(want + " —"):
            return n
    return None


def _group_heading(group: str, number: int) -> str:
    """A group label that already opens with "N." is used as is; any other gets `number`."""
    return group if GROUP_NUMBER_RE.match(group) else f"{number}. {group}"


def insert_item(info: dict, line: str, group: str | None) -> str:
    """The epic's document with `line` added under `## Tasks` — after the last item of `group`
    (a new `### N.` heading when the group is new), else after the last item overall."""
    text = info["text"]
    sec = parse_sections(mask_comments(text)).get("Tasks")
    if sec is None:
        body = "## Tasks\n\n" + (f"### {_group_heading(group, 1)}\n" if group else "") + line + "\n"
        return upsert_section(info, "Tasks", body)[0]
    lines = split_lines(text, keepends=True)
    base = sec["lineno"] + 1
    end = base + len(sec["lines"])
    while end > base and not lines[end - 1].strip():
        end -= 1
    items, titles = parse_items(info), group_titles(info)
    add = [line + "\n"]
    pos = end
    if group is None:
        pos = items[-1]["blockEndLineno"] if items else end
    else:
        n = _find_group(titles, group)
        if n is None:
            heading = _group_heading(group, len(titles) + 1)
            add = [] if not lines[end - 1].strip() else ["\n"]
            add += [f"### {heading}\n", line + "\n"]
        else:
            mine = [i for i in items if i["group"] == n]
            if mine:
                pos = mine[-1]["blockEndLineno"]
            else:
                heads = [i for i in range(base, end)
                         if (m := HEADING_RE.match(lines[i])) and len(m.group(1)) == 3]
                pos = heads[n - 1] + 1
    if pos > 0 and not lines[pos - 1].endswith("\n"):
        lines[pos - 1] += "\n"
    lines[pos:pos] = add
    return "".join(lines)


def _without_item(old: dict, spec_id: str, args, out: Emitter, self_repo: str | None = None):
    """`(text, None)`: `old` without the item that lists `spec_id` (`text` is `None` when it lists
    none), or `(None, exit_code)` when another item waits on that item."""
    items = parse_items(old)
    mine = next((i for i in items if i["spec"] and local_key(i["spec"], self_repo) == spec_id),
                None)
    if mine is None:
        return None, None
    waiting = [i["label"] for i in items if i is not mine and mine["label"] in i["after"]]
    if waiting:
        return None, _refuse(out, args, "sp-epic-move-dependents",
                             f"{', '.join(waiting)} in epic {old['id']} wait on {mine['label']} — "
                             "resolve the dependency before moving it", waiting=waiting)
    lines = split_lines(old["text"], keepends=True)
    del lines[mine["lineno"]:mine["blockEndLineno"]]
    return "".join(lines), None


def cmd_epic(args, root: str, out: Emitter) -> int:
    """`link add|remove <composite> <spec>` — list a spec as a member, or take it out; `link move`
    takes members from one composite to another.

    `epic add` is the historical spelling of `link add`. Composition is a property of the
    document, not a type: the composite needs no `workItemType: epic`, a member may belong to
    several composites, and a composite may itself be a member. `--move` is accepted and
    ignored — there is no single parent to move out of."""
    action = getattr(args, "link_cmd", None) or getattr(args, "epic_cmd", None)
    if action == "move":
        return _link_move(args, root, out)
    if action not in ("add", "remove"):
        return _refuse(out, args, "sp-no-command",
                       "choose a link command: add, remove or move")
    if action == "remove":
        return _link_remove(args, root, out)
    if getattr(args, "batch", False):
        return _link_add_batch(args, root, out)
    if not getattr(args, "spec", None):
        return _refuse(out, args, "sp-no-target", "name the member spec, or pass --batch")
    return _link_add(args, root, out)


def _closing_cycle(backend, composite_id: str, spec_id: str, member: dict,
                   self_repo: str | None) -> list[str] | None:
    """The composition cycle that listing `spec_id` in `composite_id` would close, or `None`.

    Only the new edge leaves the composite, so a cycle already in the store refuses nothing it
    does not take part in. Reads one level of local members per `read_specs` call, starting from
    the `member` already in hand: a spec with no member costs no read."""
    if is_remote(spec_id):
        return None
    edges = {composite_id: [spec_id]}
    level = {spec_id: member}
    while level:
        found = composition_edges(level, self_repo)
        edges.update(found)
        missing = sorted({m for ids in found.values() for m in ids} - set(edges))
        # An id the store lacks keeps an empty entry, so it is never asked for twice.
        edges.update({m: [] for m in missing})
        level = backend.read_specs(missing) if missing else {}
    return find_cycle_through(edges, composite_id)


def _link_add(args, root: str, out: Emitter) -> int:
    # The group becomes a `### N.` heading line: a break would forge the lines after it.
    bad = scalar_break(args.group or "")
    if bad:
        return _refuse(out, args, "sp-bad-scalar",
                       f"--group is one line with no control character — got {bad}",
                       field="group", char=bad)
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    composite_id, spec_id = str(args.epic), member_key(str(args.spec))
    if split_ref(spec_id)[0]:
        spec_id = local_key(spec_id, own_name(backend, root))
    if composite_id == spec_id:
        return _refuse(out, args, "sp-link-self", "a spec cannot be its own member")
    composite, _, code = load_epic(backend, composite_id, args, out, root)
    if code is not None:
        return code
    got, unreadable = read_members(backend, [spec_id], root)
    if unreadable:
        return _refuse(out, args, "sp-link-member-unreadable",
                       f"the store holding {spec_id} could not be read{_why([spec_id])}", id=spec_id)
    member = got.get(spec_id)
    if member is None:
        return _refuse(out, args, "sp-unknown-id", f"no spec with id '{spec_id}'", id=spec_id)
    if requests.pending(member.get("frontmatter") or {}):
        return out.emit_err(args.json, requests.refusal(spec_id))
    items = parse_items(composite)
    mine = own_name(backend, root)
    existing = next((i for i in items
                     if i["spec"] and local_key(i["spec"], mine) == spec_id), None)
    if existing:
        out.emit(args.json, {"ok": True, "composite": composite_id, "spec": spec_id,
                             "label": existing["label"], "changed": False},
                 f"spec {composite_id}: {existing['label']} -> spec {spec_id} (already linked)")
        return 0
    # The next free label is read off the items, so an unread one would be given twice.
    if composite.get("malformed"):
        return out.emit_err(args.json, malformed_tasks_error(
            composite, f"nothing was added to '{composite_id}'"))
    after = [a.strip() for a in (args.after or "").split(",") if a.strip()]
    known = {i["label"] for i in items}
    label = args.label or next_label(items)
    if not LABEL_RE.match(label) or label in known:
        return _refuse(out, args, "sp-link-bad-label",
                       f"label '{label}' is used or not a plain token")
    unknown = [a for a in after if a not in known]
    if unknown:
        return _refuse(out, args, "sp-link-unknown-dependency",
                       f"--after names no item of spec {composite_id}: "
                       f"{', '.join(unknown)}", unknown=unknown)
    cycle = _closing_cycle(backend, composite_id, spec_id, member, mine)
    if cycle:
        return _refuse(out, args, "sp-link-member-cycle",
                       f"composition cycle {' -> '.join(cycle)}", cycle=cycle)
    title = str(member["frontmatter"].get("title") or "").strip() or f"Spec {spec_id}"
    text = insert_item(composite, render_item(label, title, spec_id, after), args.group)
    backend.write_spec(composite, text)
    out.emit(args.json, {"ok": True, "composite": composite_id, "spec": spec_id,
                         "label": label, "changed": True},
             f"spec {composite_id}: {label} -> spec {spec_id}")
    return 0


MAX_BATCH = 50
BATCH_KEYS = {"spec", "group", "after", "label"}


def _batch_entries(args, out: Emitter):
    """`(entries, None)` read off stdin — a JSON list of `{spec, group?, after?, label?}` — or
    `(None, exit_code)` after a refusal. `after` is a list or a comma-separated string."""
    try:
        raw = json.loads(stdin().read() or "null")
    except ValueError as exc:
        return None, _refuse(out, args, "sp-link-batch-bad", f"--batch reads a JSON list: {exc}")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_BATCH:
        return None, _refuse(out, args, "sp-link-batch-bad",
                             f"--batch takes a JSON list of 1 to {MAX_BATCH} members")
    entries = []
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict) or "spec" not in item or set(item) - BATCH_KEYS:
            return None, _refuse(out, args, "sp-link-batch-bad",
                                 f"member {n} is an object with `spec` and optional "
                                 "`group`, `after`, `label`", index=n)
        after = item.get("after") or []
        if isinstance(after, str):
            after = after.split(",")
        if not isinstance(after, list) or not all(isinstance(a, (str, int)) for a in after):
            return None, _refuse(out, args, "sp-link-batch-bad",
                                 f"member {n}: `after` is a list of labels or specs", index=n)
        group, label = item.get("group"), item.get("label")
        for key, value in (("group", group), ("label", label)):
            if value is not None and not isinstance(value, str):
                return None, _refuse(out, args, "sp-link-batch-bad",
                                     f"member {n}: `{key}` is a string", index=n)
        bad = scalar_break(group or "")
        if bad:
            return None, _refuse(out, args, "sp-bad-scalar",
                                 f"member {n}: group is one line with no control character — "
                                 f"got {bad}", field="group", char=bad, index=n)
        entries.append({"spec": str(item["spec"]).strip().lstrip("#"),
                        "group": group or None, "label": label or None,
                        "after": [str(a).strip() for a in after if str(a).strip()]})
    return entries, None


def _link_add_batch(args, root: str, out: Emitter) -> int:
    """`link add <composite> --batch` — N members from a JSON list on stdin, in ONE write.

    Each member is placed as `link add` places it, in list order, over the document the
    previous one left, so a fresh `S<n>` follows the last and `after` may name a label or a
    member spec id — one already listed or earlier in the same list. Any refusal refuses the
    whole list and writes nothing."""
    if any(getattr(args, key, None) for key in ("spec", "after", "group", "label")):
        return _refuse(out, args, "sp-link-batch-bad",
                       "--batch carries every member on stdin: give no spec, --after, --group "
                       "or --label beside it")
    entries, code = _batch_entries(args, out)
    if code is not None:
        return code
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    composite_id, mine = str(args.epic), own_name(backend, root)
    ids = []
    for entry in entries:
        spec_id = member_key(entry["spec"])
        if split_ref(spec_id)[0]:
            spec_id = local_key(spec_id, mine)
        if spec_id == composite_id:
            return _refuse(out, args, "sp-link-self", "a spec cannot be its own member")
        if spec_id in ids:
            return _refuse(out, args, "sp-link-batch-duplicate",
                           f"spec {spec_id} appears twice in the list", id=spec_id)
        ids.append(spec_id)
    composite, _, code = load_epic(backend, composite_id, args, out, root)
    if code is not None:
        return code
    if composite.get("malformed"):
        return out.emit_err(args.json, malformed_tasks_error(
            composite, f"nothing was added to '{composite_id}'"))
    got, unreadable = read_members(backend, ids, root)
    if unreadable:
        first = sorted(unreadable)[0]
        return _refuse(out, args, "sp-link-member-unreadable",
                       f"the store holding {first} could not be read{_why([first])}", id=first)
    descriptor = {k: composite[k] for k in ("id", "phase", "folder", "legacy", "path")
                  if k in composite}
    for spec_id in ids:
        if requests.pending((got.get(spec_id) or {}).get("frontmatter") or {}):
            return out.emit_err(args.json, requests.refusal(spec_id))
    working, rows = composite, []
    for entry, spec_id in zip(entries, ids):
        member = got.get(spec_id)
        if member is None:
            return _refuse(out, args, "sp-unknown-id", f"no spec with id '{spec_id}'", id=spec_id)
        items = parse_items(working)
        by_spec = {local_key(i["spec"], mine): i["label"] for i in items if i["spec"]}
        if spec_id in by_spec:
            rows.append({"spec": spec_id, "label": by_spec[spec_id], "changed": False})
            continue
        known = {i["label"] for i in items}
        after = [a if a in known else by_spec.get(member_key(a), a) for a in entry["after"]]
        unknown = [a for a in after if a not in known]
        if unknown:
            return _refuse(out, args, "sp-link-unknown-dependency",
                           f"spec {spec_id}: `after` names no item of spec {composite_id}: "
                           f"{', '.join(unknown)}", unknown=unknown, id=spec_id)
        label = entry["label"] or next_label(items)
        if not LABEL_RE.match(label) or label in known:
            return _refuse(out, args, "sp-link-bad-label",
                           f"label '{label}' is used or not a plain token", id=spec_id)
        cycle = _closing_cycle(backend, composite_id, spec_id, member, mine)
        if cycle:
            return _refuse(out, args, "sp-link-member-cycle",
                           f"composition cycle {' -> '.join(cycle)}", cycle=cycle)
        title = str(member["frontmatter"].get("title") or "").strip() or f"Spec {spec_id}"
        text = insert_item(working, render_item(label, title, spec_id, after), entry["group"])
        working = derive_info(descriptor, text)
        rows.append({"spec": spec_id, "label": label, "changed": True})
    changed = any(row["changed"] for row in rows)
    if changed:
        backend.write_spec(composite, working["text"])
    out.emit(args.json, {"ok": True, "composite": composite_id, "members": rows,
                         "changed": changed},
             "\n".join(f"spec {composite_id}: {row['label']} -> spec {row['spec']}"
                       + ("" if row["changed"] else " (already linked)") for row in rows))
    return 0


def _link_remove(args, root: str, out: Emitter) -> int:
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    composite_id, spec_id = str(args.epic), member_key(str(args.spec))
    if split_ref(spec_id)[0]:
        spec_id = local_key(spec_id, own_name(backend, root))
    composite, _, code = load_epic(backend, composite_id, args, out, root)
    if code is not None:
        return code
    text, code = _without_item(composite, spec_id, args, out, own_name(backend, root))
    if code is not None:
        return code
    if text is None:
        out.emit(args.json, {"ok": True, "composite": composite_id, "spec": spec_id,
                             "changed": False},
                 f"spec {composite_id}: spec {spec_id} is not listed")
        return 0
    from quenching.specs.roles import is_agent_run
    if is_agent_run():     # taking a story out would release what only a person releases
        from quenching.common.output import shell_line
        from quenching.specs.commands.steps import waits_of
        from quenching.specs.steps import said
        if waits := waits_of(backend, composite_id):
            call = shell_line(["cq", "specs", "link", "remove", composite_id, spec_id])
            return _refuse(out, args, "sp-step-needs-person",
                           f"spec {composite_id} waits for {'; '.join(map(said, waits))}: an agent "
                           f"takes no member out of what a step holds; a person runs `{call}`")
    backend.write_spec(composite, text)
    out.emit(args.json, {"ok": True, "composite": composite_id, "spec": spec_id,
                         "changed": True},
             f"spec {composite_id}: removed spec {spec_id}")
    return 0


def _no(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


def _held_elsewhere(root: str, ids: list[str], session: str | None = None) -> None:
    """Refuse when another session than the caller's (`session`, else the client's) holds a live
    claim on one of `ids`."""
    snap = claims.snapshot(root)
    session = claims.session_id(session)
    for spec_id in ids:
        lease = claims.reading(snap, spec_id)
        if not lease or not lease["live"]:
            continue
        theirs = str(lease["holder"]).partition(":")[2]
        if not lease["mine"] or theirs not in (claims.NONE, session):
            raise _no("sp-link-claimed",
                      f"spec {spec_id} is claimed by {lease['label'] or lease['holder']} until "
                      f"{lease['expires']}; nothing was moved", id=spec_id, holder=lease["holder"])


class _Docs:
    """`read_specs` over documents already read, for the cycle walk."""

    def __init__(self, docs: dict):
        self.read_specs = lambda ids: {str(i): docs.get(str(i)) for i in ids}


def _title(info: dict) -> str:
    return str(info["frontmatter"].get("title") or "").strip()


def _moved(docs: dict, remote: dict, ids: list[str], source: str | None, dest: str | None,
           after: list[str], group: str | None, mine: str | None) -> tuple[dict, list[dict]]:
    """`({composite id: new text}, rows)` of one move over `docs`, or the refusal of the whole."""
    listed = {cid: {local_key(i["spec"], mine) for i in parse_items(info) if i["spec"]}
              for cid, info in docs.items() if organises_work(_title(info))}

    def homes(spec_id: str) -> list[str]:
        return sorted(c for c, held in listed.items() if spec_id in held and c != spec_id)

    def where(found: list[str]) -> str:
        return f"it is in {', '.join(f'#{c}' for c in found)}" if found else "it is in no parent"

    def refuse_archived(spec_id: str, info: dict) -> None:
        if info.get("phase") == "archive":
            raise _no("sp-place-closed", f"spec {spec_id} is archived, and an archived spec is never "
                      "rewritten or moved; nothing was moved", id=spec_id)

    for cid in filter(None, (source, dest)):
        if cid not in docs:
            raise _no("sp-unknown-id", f"no spec with id '{cid}'", id=cid)
        refuse_archived(cid, docs[cid])
        if not organises_work(_title(docs[cid])):
            raise _no("sp-link-level", f"#{cid} is a release or an autopilot composite: it lists "
                      "specs without being their home", id=cid)
        if docs[cid].get("malformed"):
            raise BackendRefusal(malformed_tasks_error(docs[cid], f"nothing was moved in '{cid}'"))
    if dest in ids:
        raise _no("sp-link-self", "a spec cannot be its own member")
    epic = dest is not None and is_declared_epic(docs[dest])
    if dest and not epic:
        under = [c for c in homes(dest) if not is_declared_epic(docs[c])]
        if under:
            raise _no("sp-link-level", f"#{dest} is under the feature #{under[0]}, so it takes no "
                      "member", id=dest)
    for spec_id in ids:
        member = remote.get(spec_id) or docs.get(spec_id)
        if member is None:
            raise _no("sp-unknown-id", f"no spec with id '{spec_id}'", id=spec_id)
        refuse_archived(spec_id, member)
        held = homes(spec_id)
        if source and source not in held or not source and [c for c in held if c != dest]:
            raise _no("sp-link-moved", f"spec {spec_id} is not where it was shown: {where(held)}; "
                      "nothing was moved — read it again and run the move again from there",
                      id=spec_id, homes=held)
        if dest is None:
            continue
        level = presentation_level(member)
        if level in ("epic", "release") or not organises_work(_title(member)):
            raise _no("sp-link-level", f"spec {spec_id} is a {level}: it goes into no composite",
                      id=spec_id)
        if level == "feature" and not epic:
            raise _no("sp-link-level", f"a feature takes stories, and spec {spec_id} is a feature",
                      id=spec_id)
        cycle = _closing_cycle(_Docs(docs), dest, spec_id, member, mine)
        if cycle:
            raise _no("sp-link-member-cycle", f"composition cycle {' -> '.join(cycle)}",
                      cycle=cycle)
    texts, rows = {}, {spec_id: {"spec": spec_id, "changed": bool(source)} for spec_id in ids}
    if source:
        old = docs[source]
        items = parse_items(old)
        going = [i for i in items if i["spec"] and local_key(i["spec"], mine) in ids]
        labels = {i["label"] for i in going}
        waiting = [f"{i['label']} (#{i['spec']})" if i["spec"] else i["label"]
                   for i in items if i not in going and labels & set(i["after"])]
        if waiting:
            raise _no("sp-epic-move-dependents",
                      f"{', '.join(waiting)} in #{source} wait on {', '.join(sorted(labels))} — "
                      "resolve the dependency before moving", waiting=waiting)
        lines = split_lines(old["text"], keepends=True)
        for item in sorted(going, key=lambda i: i["lineno"], reverse=True):
            del lines[item["lineno"]:item["blockEndLineno"]]
        texts[source] = "".join(lines)
    if dest:
        working = docs[dest]
        descriptor = {k: working[k] for k in ("id", "phase", "folder", "legacy", "path")
                      if k in working}
        unknown = [a for a in after if a not in {i["label"] for i in parse_items(working)}]
        if unknown:
            raise _no("sp-link-unknown-dependency",
                      f"--after names no item of spec {dest}: {', '.join(unknown)}",
                      unknown=unknown)
        for spec_id in ids:
            items = parse_items(working)
            there = next((i for i in items
                          if i["spec"] and local_key(i["spec"], mine) == spec_id), None)
            if there:
                rows[spec_id]["label"] = there["label"]
                continue
            label = next_label(items)
            title = _title(remote.get(spec_id) or docs[spec_id]) or f"Spec {spec_id}"
            working = derive_info(descriptor, insert_item(
                working, render_item(label, title, spec_id, after), group))
            rows[spec_id].update(label=label, changed=True)
        if working is not docs[dest]:
            texts[dest] = working["text"]
    return texts, list(rows.values())


def _link_move(args, root: str, out: Emitter) -> int:
    """`link move <spec>... [--from P] [--to P]` — every parent it touches in ONE write. `--from` is
    what the person saw: without it the spec must have no home; without `--to` it is left loose."""
    source = str(args.source or "").strip().lstrip("#") or None
    dest = str(args.dest or "").strip().lstrip("#") or None
    after = [a.strip() for a in (args.after or "").split(",") if a.strip()]
    if source == dest:
        return _refuse(out, args, "sp-link-move-nothing",
                       "give --from, --to or both, and two different composites")
    if (after or args.group) and not dest:
        return _refuse(out, args, "sp-link-move-nothing", "--after and --group need --to")
    bad = scalar_break(args.group or "")
    if bad:
        return _refuse(out, args, "sp-bad-scalar",
                       f"--group is one line with no control character — got {bad}",
                       field="group", char=bad)
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    mine = own_name(backend, root)
    ids = []
    for raw in args.specs:
        spec_id = member_key(str(raw))
        if split_ref(spec_id)[0]:
            spec_id = local_key(spec_id, mine)
        if spec_id in ids:
            return _refuse(out, args, "sp-link-batch-duplicate",
                           f"spec {spec_id} appears twice", id=spec_id)
        ids.append(spec_id)
    outside = [i for i in ids if split_ref(i)[0]]
    remote, unreadable = read_members(backend, outside, root) if outside else ({}, set())
    if unreadable:
        first = sorted(unreadable)[0]
        return _refuse(out, args, "sp-link-member-unreadable",
                       f"the store holding {first} could not be read{_why([first])}", id=first)
    from quenching.specs.roles import is_agent_run
    if source and is_agent_run():   # taking a story out would release what only a person releases
        from quenching.specs.commands.steps import waits_of
        from quenching.specs.steps import said
        if waits := waits_of(backend, source):
            return _refuse(out, args, "sp-step-needs-person",
                           f"spec {source} waits for {'; '.join(map(said, waits))}: an agent takes "
                           "no member out of what a step holds; a person runs this move")
    _held_elsewhere(root, [i for i in (source, dest, *ids) if i and not split_ref(i)[0]],
                    getattr(args, "session", None))
    rows: list[dict] = []

    def judge(docs: dict) -> dict:
        texts, rows[:] = _moved(docs, remote, ids, source, dest, after, args.group, mine)
        return texts

    backend.rewrite_specs(judge)
    changed = any(row["changed"] for row in rows)
    out.emit(args.json, {"ok": True, "from": source, "to": dest, "members": rows,
                         "changed": changed},
             "\n".join(f"spec {row['spec']}: {'#' + source if source else 'loose'} -> "
                       f"{'#' + dest if dest else 'loose'}" for row in rows))
    return 0


def _row(i: dict) -> dict:
    m = i["member"]
    return {"label": i["label"], "title": i["title"], "spec": i["spec"], "group": i["group"],
            "status": i["status"], "after": i["after"], "waitingOn": i["waitingOn"],
            "stage": m["stage"] if m else None}


def open_rows(info: dict, derived: dict | None) -> tuple[list[dict], int]:
    """`(open, total)`: what `done` still waits for, off a composite's `derived` (None without
    members). Its spec items are never ticked: what is open is what the members have not finished,
    beside its own ordinary tasks."""
    still = [t for t in info["tasks"] if not t["checked"]]
    total = len(info["tasks"]) + sum(1 for i in parse_items(info) if i["spec"])
    if derived:
        # A row from below the items says which spec it is: its label is a path nobody wrote.
        below = [i["label"] for i in derived.get("under", ())]
        still += [{"id": i["label"], "state": i["status"], "spec": i["spec"],
                   "text": f"{i['label']} {i['title']}"
                           + (f" (spec {i['spec']})" if i["label"] in below else "")}
                  for i in still_open(derived)]
        total += len(below)
    return still, total


def composition_view(info: dict, derived: dict) -> dict:
    """The derived block a composite's status carries: level, progress, waves, members, the
    held items with their reasons, and the critical path. Pure projection of `derived`. A
    malformed line of the composite counts in the total and is named in `malformedTasks`."""
    items, under = derived["items"], derived.get("under", [])
    counted = [i for i in (*items, *under) if not closed_past(i)]
    done = sum(1 for i in counted if i["status"] == "done")
    blocked = [{**_row(i), "reasons": [t["reason"] or t["text"] for t in i["member"]["tasks"]
                                       if t["blocked"]] + malformed_lines(i["member"])
                + [f"blocked: {why}" for why in [open_block(i["member"])] if why is not None]
                + ([i["inherited"]] if "inherited" in i else [])
                if i["member"] else [i["why"]] if "why" in i else []}
               for i in counted if i["status"] in HELD]
    for b, i in zip(blocked, [i for i in counted if i["status"] in HELD]):
        if "why" in i and i["status"] == "unreadable":
            b["reasons"] = [i["why"]]
        elif i["status"] == "unreadable":
            b["reasons"] = [f"the store of {split_ref(i['spec'])[0]} could not be read"]
        elif i["status"] == "unmerged":
            b["reasons"] = [f"PR #{pr_number(i['member'])} is {i['prState']}"]
        elif i["status"] == "unverified":
            b["reasons"] = [unreadable_reason(i["member"], "branch", "merge", "pr")
                            or f"PR #{pr_number(i['member'])} state could not be read"]
    return {"level": presentation_level(info),
            "progress": {"done": done, "total": len(counted) + len(info.get("malformed") or []), "blocked": len(blocked),
                         "ready": len(derived["ready"])},
            "groups": derived["groups"], "items": [_row(i) for i in items],
            "blocked": blocked, "criticalPath": derived["criticalPath"],
            **({"under": [_row(i) for i in under]} if under else {}),
            "cycle": derived["cycle"], **malformed_field(info)}


class _Held:
    """A backend answering the specs already read, so a composite and its totals read once."""

    def __init__(self, backend, infos: dict):
        self._backend, self._infos = backend, infos

    def __getattr__(self, name):
        return getattr(self._backend, name)

    def read_specs(self, spec_ids: list) -> dict:
        unread = [i for i in spec_ids if str(i) not in self._infos]
        got = self._backend.read_specs(unread) if unread else {}
        return {**got, **{str(i): self._infos[str(i)] for i in spec_ids if str(i) in self._infos}}


def _epic_effort(backend, infos: dict, epic_id: str, root: str) -> dict:
    """The effort totals over the stories of the composite's scope, the one `forecast --epic`
    and a project that links it walk."""
    from quenching.specs.commands.effort import scope_effort
    from quenching.specs.milestone_scope import ScopeIndex
    index = ScopeIndex(infos, load_config(root))
    scope = index.of_epic(epic_id)
    return scope_effort(backend, infos, [k for k in scope if index.is_story(k)])[0]


def cmd_epic_status(args, root: str, out: Emitter) -> int:
    """`status --epic <id>` — progress per group, what is blocked, and the critical path."""
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    # Asked for: the whole store is read, once, and its history replayed.
    infos = None
    if getattr(args, "effort", False):
        from quenching.specs.milestone_scope import read_infos
        infos = read_infos(backend)
    info, d, code = load_epic(_Held(backend, infos) if infos else backend, args.epic, args, out,
                              root)
    if code is not None:
        return code
    from quenching.specs.commands.steps import unheld
    opened = {k: v for k, v in infos.items() if v.get("phase") == "plans"} if infos else None
    d = hold_blocked(info, d, open_blocks(backend, opened))
    d = {**d, "ready": unheld(backend, root, d["ready"])[0]}
    view = composition_view(info, d)
    blocked = view["blocked"]
    total = _epic_effort(backend, infos, str(info["id"]), root) if infos else None
    obj = {"ok": True, **front_fields(root), "id": info["id"],
           "title": info["frontmatter"].get("title", ""), "phase": info["phase"], **view,
           **({"effort": total} if total else {})}
    if args.json:
        name = getattr(args, "contract", None)
        print(json.dumps(envelope(obj, "epic", name) if name in CONTRACTS else obj, indent=2,
                         ensure_ascii=False))
        return 0
    p = obj["progress"]
    print(f"spec {info['id']} ({obj['level']}) — {obj['title']}: {p['done']}/{p['total']} "
          f"done, {p['blocked']} blocked, {p['ready']} ready")
    for g in d["groups"]:
        name = g["title"] or "(no group)"
        print(f"  {name}: {g['done']}/{g['total']} done"
              + (f", {g['blocked']} blocked" if g["blocked"] else ""))
    for b in blocked:
        print(f"  [{b['status']}] {b['label']} spec {b['spec']}: {'; '.join(b['reasons'])}")
    for line in malformed_lines(info):
        print(f"  {line}")
    if total:
        from quenching.specs.effort import totals_text
        print(totals_text(total))
    if d["cycle"]:
        print(f"  cycle: {' -> '.join(d['cycle'])}")
    elif d["criticalPath"]:
        print(f"  critical path: {' -> '.join(d['criticalPath'])}")
    return 0


# Why a feature's member that cannot run now was left out.
LEFT_OUT = {"not-ready": "needs-design", "waiting": "waiting", "unmerged": "waiting"}


def cmd_next_epic(args, root: str, out: Emitter) -> int:
    """`next --epic <id> [--limit N] [--offset N]` — the ready set of a composite.

    A feature (any composite that declares no level): dependencies done, member approved or ready,
    not blocked; in-flight members first, then item order (wave, position). A declared epic
    answers the run set of `runset` instead. Both name what they left out and why."""
    from quenching.specs.commands.read import _window   # next and read import this module
    limit = getattr(args, "limit", None)
    if limit is not None and limit < 1:
        return _refuse(out, args, "sp-bad-limit", "--limit takes a positive number")
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, d, code = load_epic(backend, args.epic, args, out, root)
    if code is not None:
        return code
    if is_declared_epic(info):
        from quenching.specs.commands import runset
        built = runset.epic_set(backend, str(info["id"]), load_config(root), root,
                                getattr(args, "autonomous", False))
        from quenching.specs.commands.steps import unread_note
        head = {"spec": info["id"], "level": "epic", **unread_note(backend, args.json)}
        return runset.emit(args, out, head, built, bool(d["items"]))
    order = {i["label"]: n for n, i in enumerate(d["items"])}
    # Under declared autonomy a member the worker will develop first is eligible too.
    develop = [i for i in d["items"]
               if i["status"] == "not-ready" and not is_declared_epic(i["member"])] \
        if getattr(args, "autonomous", False) else []
    from quenching.specs.commands.steps import holding_waits, unread_note, waits_by_spec
    named = waits_by_spec(backend, {str(i["spec"]): i["member"] for i in d["items"] if i["member"]})
    waits = holding_waits(root, named)
    # Its own open block holds every member; else the one of a composite that reaches the member.
    inherited = open_blocks(backend)
    own = block_of(info, inherited)
    asked = {i["label"]: held for i in d["items"]      # label -> (the composite that asks, its reason)
             if (held := own or inherited.get(str(i["spec"])))}
    ready = sorted((i for i in d["ready"] + develop
                    if i["label"] not in asked and str(i["spec"]) not in waits), key=lambda i: (
        i["status"] != "in-progress", i["group"], order[i["label"]]))
    taken = {i["label"] for i in ready}
    left_out = [{"spec": i["spec"], "label": i["label"], "title": i["title"],
                 "reason": "waiting" if str(i["spec"]) in waits
                 else "blocked" if i["label"] in asked
                 else LEFT_OUT.get(i["status"], "blocked"), "waitingOn": i["waitingOn"],
                 **({"why": block_said(*asked[i["label"]])} if i["label"] in asked else {}),
                 **({"waitsFor": waits[str(i["spec"])]} if str(i["spec"]) in waits else {})}
                for i in still_open(d) if i["label"] not in taken]
    dropped = {i["label"] for i in d["items"] if given_up(i)}
    for row in left_out:
        if gone := [label for label in row["waitingOn"] if label in dropped]:
            row["abandoned"] = gone
            row["exit"] = (f"{', '.join(gone)} was abandoned: remove it from the `after:` of "
                           f"{row['label']}, or wait on the item that replaced it")
    shown, page = _window(ready, args)
    rows = [{**_row(i), "executing": i["status"] == "in-progress",
             "needsDevelop": i["status"] == "not-ready",
             "priority": i["member"]["frontmatter"].get("priority") or None,
             **({"waitsFor": named[str(i["spec"])]} if str(i["spec"]) in named else {})}
            for i in shown]
    unread = malformed_lines(info)
    left = len(still_open(d)) + len(unread)
    obj = {"ok": True, "spec": info["id"], "level": presentation_level(info),
           "count": len(rows), "readyTotal": len(ready), **page,
           "remaining": left, "finished": not left and bool(d["items"]),
           "cycle": d["cycle"], "ready": rows, "leftOut": left_out, **malformed_field(info),
           **unread_note(backend, args.json)}
    if args.json:
        print(json.dumps(obj, indent=2, ensure_ascii=False))
        return 0
    for row in left_out:
        print(f"  left out {row['label']:<5} spec {row['spec']}: {row['reason']}"
              + "".join(f" for {s['name']}" for s in row.get("waitsFor", ()))
              + (f" — {row['why'].removeprefix(row['reason'] + ': ')}" if "why" in row else "")
              + (f" — {row['exit']}" if "exit" in row else ""))
    if not ready:
        print(f"spec {info['id']}: nothing ready — {left} item(s) remaining"
              if left else f"spec {info['id']}: every item is done")
        for line in unread:
            print(f"  {line}")
        return 0
    print(f"spec {info['id']}: {len(rows)} of {len(ready)} ready to run")
    for r in rows:
        print(f"  {r['label']:<5} spec {r['spec']:<8} {r['title']}"
              + ("  (in progress)" if r["executing"] else ""))
    for line in unread:
        print(f"  {line}")
    return 0
