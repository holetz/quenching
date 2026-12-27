"""The `review` rows of `cq config check`: what is declared put beside what is used.

Local evidence only, and nothing is written: no fetch, no optional git lock, no cache. A row has
numbers and, only where its sample is large enough, a `proposal` with the `declineAs` string that
remembers a refusal. A key that widens a permission or changes who may do what is listed (`part:
"rights"`) and never carries a proposal. A refusal stored in `shared.align.declined` as
`<code>|<key>|<proposal>|<sample>`, a guard's with `|<newest case>`, keeps its row out until the
evidence changes. `docs/standards/architecture/align-surface.md` holds the rule.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import time

from quenching.common.config import (GitFlowRefusal, config_path, find_repo_root, load_config,
                                     posix_path, resolve_flow)
from quenching.common.frontmatter import parse_frontmatter
from quenching.common.git import _git_run, origin_head_branch
from quenching.common.slot_paths import FREE_REASON, slot_number
from quenching.common.worktree_list import worktree_list
from quenching.config.effective import effective
from quenching.config.schema import REGISTRY, near_keys, registry_leaves, unknown_leaves
from quenching.config.seed import flatten, read_repository, seed_document, unset_leaf
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import NO_FETCH_ENV, open_git_backend

MAX_BYTES = 2048
GUARDS = ("shared.git.protectBranches", "shared.git.worktreeGuard")
# keys a REMOVE never targets: `backend` (absent, it is inferred), guards, and what widens a
# permission or changes who may do what
PROTECTED = (*GUARDS, "backend", "shared.git.leakCheck", "shared.git.testRequired", "shared.git.subjectPatterns",
             "shared.git.branchPattern", "shared.ci.", "shared.gitIdentity.", "shared.machineGuard.",
             "shared.autonomy.runAloneUpTo", "shared.autonomy.merge", "specs.people", "specs.teams",
             "specs.rolePolicy")
DECLINED = "shared.align.declined"
CATALOGS = {"specs.subjects": ("subject",), "specs.areas": ("area",),
            "specs.milestones": ("milestone", "milestones")}
AUTONOMY_KEYS = ("shared.autonomy.runAloneUpTo", "shared.autonomy.merge")
PEOPLE_KEYS = ("specs.people", "specs.teams", "specs.rolePolicy")
SPEC_DAYS, COMMIT_DAYS = 90, 30
MIN_SPECS = MIN_APPROVALS = MIN_COMMITS = 50
MIN_WORKTREES = 3


@contextlib.contextmanager
def _no_fetch():
    before = os.environ.get(NO_FETCH_ENV)
    os.environ[NO_FETCH_ENV] = "1"
    try:
        yield
    finally:
        if before is None:
            del os.environ[NO_FETCH_ENV]
        else:
            os.environ[NO_FETCH_ENV] = before


def _read(cwd: str, *argv: str) -> str | None:
    code, out, _err = _git_run(cwd, "--no-optional-locks", *argv)
    return out if code == 0 else None


def _declared(document: dict, key: str):
    node = document
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _same(one, other) -> bool:
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def _value(root: str, document: dict, key: str):
    for row in effective(root, repository=document)["values"]:
        if row["key"] == key:
            return row["value"]
    return REGISTRY[key]["default"]


def _proposal(code: str, key: str, proposal: str, sample: int, part: str, evidence: dict,
              newest: int | None = None) -> dict:
    stored = f"{code}|{key}|{proposal}|{sample}" + ("" if newest is None else f"|{newest}")
    return {"code": code, "key": key, "part": part, "proposal": proposal, "evidence": evidence,
            "declineAs": stored, "sample": sample}


def _redundant(root: str, document: dict) -> list[dict]:
    seeded = flatten(seed_document(root))
    renames = set(near_keys(unknown_leaves(document)).values())
    rows = []
    for key, value in registry_leaves(document):
        spec = REGISTRY.get(key)
        if (spec is None or not spec["editable"] or spec["scope"] not in ("project", "either")
                or key in seeded or key.startswith(PROTECTED)
                or any(name == key or name.startswith(key + ".") for name in renames)
                or not _same(value, spec["default"])):
            continue
        without = json.loads(json.dumps(document))
        unset_leaf(without, key)
        if _same(_value(root, document, key), _value(root, without, key)):
            rows.append(_proposal("flow-config-redundant", key, "remove", 1, "run",
                                  {"equalsDefault": True}))
    return rows


def _specs(root: str) -> list[dict] | None:
    """The frontmatter of every spec of the store as this clone holds it; None without a store."""
    backend, err = open_git_backend(root)
    if err or backend is None:
        return None
    return [parse_frontmatter(text) for text in backend.documents()]


def _recent(value, since: str) -> bool:
    return str(value or "").strip()[:10] >= since


def _declared_then(root: str, key: str) -> bool:
    """Whether the repository file declared `key` `SPEC_DAYS` days ago."""
    repo = find_repo_root(root)
    before = int(time.time()) - SPEC_DAYS * 86400
    sha = (_read(repo, "rev-list", "-1", f"--before={before}", "HEAD") or "").strip()
    if not sha:
        return False
    text = _read(repo, "show", f"{sha}:{posix_path(os.path.relpath(config_path(repo), repo))}")
    try:
        then = json.loads(text or "")
    except (json.JSONDecodeError, RecursionError):
        return False
    return bool(_declared(then, key))


def _catalogs(root: str, document: dict, recent: list[dict]) -> list[dict]:
    if len(recent) < MIN_SPECS:
        return []
    close = set(near_keys(unknown_leaves(document)).values())
    return [_proposal("flow-catalog-unused", key, "remove", len(recent), "own",
                      {"specs": len(recent), "uses": 0})
            for key, fields in CATALOGS.items()
            if _declared(document, key) and key not in close
            and not any(fm.get(field) for fm in recent for field in fields)
            and _declared_then(root, key)]


def _autonomy(specs: list[dict], since: str) -> list[dict]:
    by: dict[str, int] = {}
    for fm in specs:
        record = fm.get("approved")
        if isinstance(record, dict) and _recent(record.get("date"), since):
            who = str(record.get("by") or "unnamed")[:32]
            by[who] = by.get(who, 0) + 1
    total = sum(by.values())
    if total < MIN_APPROVALS:
        return []
    return [{"code": "flow-rights-autonomy", "key": key, "part": "rights",
             "evidence": {"approvals": total, "by": by}} for key in AUTONOMY_KEYS]


def _people(document: dict, recent: list[dict]) -> list[dict]:
    declared = _declared(document, "specs.people")
    if len(recent) < MIN_SPECS or not isinstance(declared, list):
        return []
    named: set[str] = set()
    for fm in recent:
        for value in (fm.get("owner"), fm.get("assignee"), fm.get("assignees")):
            named.update(str(v).lower() for v in (value if isinstance(value, list) else [value]) if v)
    unused = 0
    for person in declared:
        if not isinstance(person, dict):
            continue
        handles = person.get("handles")
        known = [person.get("id"), person.get("name"),
                 *(handles.values() if isinstance(handles, dict) else ())]
        unused += not any(str(v).lower() in named for v in known if v)
    if not unused:
        return []
    evidence = {"people": len(declared), "unused": unused, "specs": len(recent)}
    return [{"code": "flow-rights-people", "key": key, "part": "rights", "evidence": evidence}
            for key in PEOPLE_KEYS if _declared(document, key) is not None]


def _day(stamp: int) -> str | None:
    return datetime.date.fromtimestamp(stamp).isoformat() if stamp else None


def _protect(repo: str, branches: list[str]) -> dict:
    since = int(time.time()) - COMMIT_DAYS * 86400
    seen: dict[str, tuple[int, int]] = {}
    for branch in dict.fromkeys(branches):
        for ref in (f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"):
            out = _read(repo, "log", "--first-parent", f"--since={since}", "--format=%H %ct %P",
                        ref, "--")
            if out is not None:
                for line in out.splitlines():
                    sha, stamp, *parents = line.split()
                    seen[sha] = int(stamp), len(parents)
                break
    merges = sum(parents > 1 for _, parents in seen.values())
    direct = [stamp for stamp, parents in seen.values() if parents == 1]
    evidence = {"commits": len(seen), "merges": merges, "direct": len(direct),
                "newest": _day(max((stamp for stamp, _ in seen.values()), default=0))}
    row = {"code": "flow-guard-off", "key": GUARDS[0], "part": "own", "evidence": evidence}
    newest = max(direct, default=0)
    if len(seen) >= MIN_COMMITS and merges * 2 >= len(seen) and not direct:
        row = _proposal(row["code"], row["key"], "true", len(seen), "own", evidence, newest)
    return {**row, "cases": newest, "sample": len(seen)}


def _moves(primary: str, integration: str) -> list[int]:
    since = int(time.time()) - COMMIT_DAYS * 86400
    out = _read(primary, "reflog", "show", "--date=unix", "--format=%gd%x09%gs", "HEAD", "--") or ""
    found = []
    for line in out.splitlines():
        selector, _, said = line.partition("\t")
        words = said.split()
        if words[:3] != ["checkout:", "moving", "from"] or len(words) != 6:
            continue
        stamp = selector.partition("@{")[2].rstrip("}")
        if words[3] == integration and words[5] != integration and stamp.isdigit() \
                and int(stamp) >= since:
            found.append(int(stamp))
    return found


def _worktree(trees: list[dict], integration: str) -> dict:
    moves = _moves(trees[0]["path"], integration)
    linked = len(trees) - 1
    evidence = {"linked": linked, "moves": len(moves)}
    row = {"code": "flow-guard-off", "key": GUARDS[1], "part": "own", "evidence": evidence}
    newest = max(moves, default=0)
    if linked >= MIN_WORKTREES:
        row = _proposal(row["code"], row["key"], "true", linked, "own", evidence, newest)
    return {**row, "cases": newest, "sample": linked}


def _guards(root: str, document: dict) -> list[dict]:
    off = [key for key in GUARDS if _declared(document, key) is not True]
    if not off:
        return []
    try:
        trees = worktree_list(root)
        if not trees:
            return []
        flow = resolve_flow(load_config(root, detect_provider_info=False), origin_head_branch(root),
                            (_read(root, "config", "init.defaultBranch") or "").strip() or None)
    except GitFlowRefusal:
        return [{"code": "flow-guard-off", "notAnswered": "git"}]
    rows = []
    if GUARDS[0] in off:
        rows.append(_protect(trees[0]["path"], [flow["base"], flow["releaseBranch"]]))
    if GUARDS[1] in off:
        rows.append(_worktree(trees, flow["base"]))
    return rows


def _slots(root: str) -> list[dict]:
    try:
        trees = worktree_list(root)
    except GitFlowRefusal:
        return []
    slots = [t for t in trees[1:] if slot_number(trees[0]["path"], t["path"]) is not None]
    if not slots:
        return []
    primary = trees[0]["path"]      # the pool's limit is the primary checkout's, its local layer in
    limit = _value(primary, read_repository(primary) or {}, "shared.worktreeSlots.max")
    return [{"key": "shared.worktreeSlots.max", "part": "told",
             "evidence": {"limit": limit, "slots": len(slots),
                          "free": sum(t["locked"] in (None, FREE_REASON) for t in slots)}}]


def _declined(row: dict, document: dict) -> bool:
    """Whether `shared.align.declined` still answers `row`: the same proposal, a sample under twice
    the one declined and, for a guard, no case newer than the newest there was then."""
    stored = _declared(document, DECLINED)
    for entry in reversed(stored if isinstance(stored, list) else []):
        code, key, proposal, sample, *newest = (str(entry).split("|") + [""] * 3)[:5]
        if (code, key) != (row.get("code"), row.get("key")) or not sample.isdigit():
            continue
        newer = "cases" in row and row["cases"] > int(newest[0] if newest[0].isdigit() else 0)
        return row.get("proposal", proposal) == proposal and row["sample"] < 2 * int(sample) \
            and not newer
    return False


def _fit(rows: list[dict]) -> list[dict]:
    """At most `MAX_BYTES` as printed: redundant rows leave first, counted in one last row."""
    def size(found):
        return len(json.dumps(found, indent=2, ensure_ascii=False).encode())

    spare = [row for row in rows if row.get("code") == "flow-config-redundant"]
    kept, more = list(rows), 0
    while spare and size(kept + ([{"code": "flow-config-redundant", "more": more}] if more else [])) \
            > MAX_BYTES:
        kept.remove(spare.pop())
        more += 1
    return kept + ([{"code": "flow-config-redundant", "more": more}] if more else [])


def review_rows(root: str, document: dict) -> list[dict]:
    """The rows for the repository file `document` of `root`; `[]` when there is nothing to say."""
    today = datetime.date.today()
    since = (today - datetime.timedelta(days=SPEC_DAYS)).isoformat()
    with _no_fetch():
        rows = _guards(root, document) + _slots(root)
        try:
            specs = _specs(root)
            if specs is not None:
                recent = [fm for fm in specs if _recent(fm.get("date"), since)]
                rows += _catalogs(root, document, recent) + _autonomy(specs, since) \
                    + _people(document, recent)
        except BackendRefusal:
            rows += [{"code": code, "notAnswered": "the spec store"}
                     for code in ("flow-catalog-unused", "flow-rights-autonomy", "flow-rights-people")]
        rows += _redundant(root, document)
    rows = [row for row in rows if not _declined(row, document)]
    for row in rows:
        row.pop("cases", None)
        row.pop("sample", None)
    return _fit(rows)
