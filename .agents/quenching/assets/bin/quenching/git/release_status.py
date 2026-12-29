"""`cq git release status` — where a release stands, read from durable signals (spec 2701).

A release runs up to six stages: `select`, `test`, `promote`, `publish`, `after-deploy` and `return`. The
configuration turns each one on, and nothing records its progress: the verb reads what the stages
leave behind, so any session resumes a release from the answer.

* `select` (`shared.git.promotion: selective`): the release spec has members, or one spec was given.
* `test` (`specs.release.testCost` or `run`, under the integration flow, on a store that holds
  artifacts): `test-cost.json`, `testCost.by`, and `testCost.actual` (without a declared
  `testCost`, `verdict: pass`); no member reopened. A release already promoted counts as tested.
* `promote` (integration flow): every member carries `released.date` and none has a commit waiting on
  the integration branch, `reverted` there or not, or undone on the primary after a promote
  (`undone`, `undoneDoubtful`, spec 2816); without a spec, the primary holds what the integration
  branch carries and undoes nothing a promote brought.
* `publish` (`specs.release.publish`, else `CHANGELOG.md` on the base or the primary): every
  member's `released.version` is a tag of the remote; without a spec, nothing on the primary follows
  its last version tag. The provider is asked too: on GitHub a release `gh` does not show, or cannot
  answer for, is not published (spec 2891). A local version tag the remote lacks is `unpushed` when
  it is on the local primary's own line, else only named in `otherTags` (spec 2895).
  Without a spec, a release waiting for its push or back-merge is `next` whatever the integration
  branch received since; one the provider lacks is `next` only while there is nothing new to
  release.
* `after-deploy` (`specs.release.afterDeploy` in the commit being released, spec 3306): the target's
  command confirmed the deploy and every step is done or skipped. Undeclared, the stage is not listed.
  Without a spec, one the primary's tip still owes is `next` as a release under way is.
* `return` (integration flow): the integration branch holds the primary, the release's window is
  closed and the release spec is archived.

A stage counts as done only when every enabled stage before it is, so the previous release's tag
never reads as this one's; `signal` keeps what was seen either way. `next` is the first enabled
stage not done, None when the release is over.

`vulnerabilityCheck` says the release owes `cq toolchain outdated --rev <vulnerabilityCommit>` before
`next`. That commit, not the checkout, is where `blockVulnerabilityFrom` is read. With `select` off it
is due before `test` and `promote` (the integration branch of `<remote>`), and before `publish` where
nothing is promoted (the primary); with `select` on, only before the PR of a pushed promotion branch.
A promotion branch is looked for only under `promotion: selective`: otherwise `branch`, `missing` and
`partial` are empty. A pushed branch with copies of only part of the members is not that branch:
`promote`'s signal names it in `partial`, under the code `git-release-branch-partial`.
This verb never runs it.

Without a spec, `openReleases` lists the release specs still open (spec 3257): the stages answered
are then those of no release, and the reader passes one of them as `--spec`.

It fetches `<remote>` and reads its refs, the window (always on `origin`, where it lives; a clone
without that remote has none) and the store; it writes nothing else. A branch flow declared with a
wrong type is refused, never read as the trunk flow. A git call that fails is a refusal, never an
answer: an empty output read as "no commit after the tag" would call a release over.

Exit 0 ok · 1 the configuration asks for a stage that cannot run (`findings`) · 2 refusal."""
from __future__ import annotations

import os
import tempfile

from quenching.common import revision
from quenching.common.config import (GitFlowRefusal, check_flow_branches, load_config,
                                     resolve_promotion)
from quenching.common.git import _git, _git_run
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err, shell_line
from quenching.git import after_deploy, window
from quenching.git.base import branch_flow
from quenching.git.inventory import (TRAILER_RE, InventoryRefusal, build_inventory, joint, named_in,
                                     undone_in)
from quenching.git.release import (CHANGELOG, VERSION_RE, no_primary_checkout, person_push,
                                   provider_release)
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.commands.testcost import ARTIFACT
from quenching.specs.members import read_members
from quenching.specs.parse.epics import RELEASE_TITLE, parse_items
from quenching.specs.parse.records import record_of
from quenching.specs.selective import (load_release_stages, load_vulnerability_policy,
                                     release_commands)


class StatusRefusal(Exception):
    def __init__(self, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.err = {"code": code, "exit": REFUSAL, "message": message, **extra}


def _ask(repo: str, *argv: str, answers: tuple[int, ...] = (0,)) -> tuple[int, str]:
    """`(exit code, stdout)` of a git call whose exit code is one of `answers`; any other, a missing
    git and a timeout included, raises: git did not answer."""
    code, out, err = _git_run(repo, *argv)
    if code not in answers:
        raise StatusRefusal("git-release-git-failed",
                            f"git {argv[0]} failed: {(err or out).strip() or f'exit {code}'}")
    return code, out


def _contained(repo: str, inner: str, outer: str) -> bool:
    return _ask(repo, "merge-base", "--is-ancestor", inner, outer, answers=(0, 1))[0] == 0


def _remote_refs(repo: str, remote: str) -> tuple[set[str], dict[str, str]]:
    """`(branches, {version tag: commit})` as `remote` holds them now."""
    code, out, err = _git_run(repo, "ls-remote", "--heads", "--tags", "--", remote)
    if code != 0:
        raise StatusRefusal("git-release-remote-unreadable",
                            f"git could not read the refs of {remote}: {err.strip()}")
    heads, tags = set(), {}
    for line in out.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/"):
            heads.add(ref[len("refs/heads/"):])
        elif ref.startswith("refs/tags/"):
            # An annotated tag comes twice; the peeled line, `^{}`, is second and names the commit.
            name = ref[len("refs/tags/"):].removesuffix("^{}")
            if VERSION_RE.match(name):
                tags[name] = sha
    return heads, tags


def _last_tag(repo: str, release: str, tags: dict[str, str]) -> tuple[str | None, int | None]:
    """The version tag nearest to the tip of `release`, and how many commits follow it there."""
    by_sha = {sha: name for name, sha in sorted(tags.items())}
    for sha in _ask(repo, "rev-list", "--topo-order", release)[1].split():
        if sha in by_sha:
            return by_sha[sha], int(_ask(repo, "rev-list", "--count", f"{sha}..{release}")[1])
    return None, None


def _version_key(tag: str) -> tuple:
    core, dash, _ = tag.lstrip("v").partition("-")
    return [int(part) for part in core.split(".")], not dash


def _unpushed_tags(repo: str, release: str, primary: str, tags: dict[str, str]) -> tuple[str | None, list[str]]:
    """`(the release under way, the other names)` among the local annotated version tags the remote
    lacks. Ours is on the local primary's own line (a merge of an upstream brings its tags in by the
    side) and either unknown to the remote primary or newer than every tag of the remote; the one at
    the tip wins."""
    newest = max(map(_version_key, tags), default=None)
    listed = _ask(repo, "for-each-ref", "--format=%(objecttype) %(*objectname) %(refname:strip=2)",
                  "refs/tags")[1]
    local = {name: commit for kind, commit, name in (line.split(" ", 2) for line in listed.splitlines())
             if kind == "tag" and VERSION_RE.match(name) and name not in tags}
    ref = f"refs/heads/{primary}"
    if not local or _ask(repo, "rev-parse", "--verify", "--quiet", ref, answers=(0, 1))[0]:
        return None, sorted(local, key=_version_key)
    line = _ask(repo, "rev-list", "--first-parent", ref)[1].split()
    ahead = set(_ask(repo, "rev-list", f"{release}..{ref}")[1].split())
    ours = [name for name, commit in local.items() if commit in line
            and (commit in ahead or newest is None or _version_key(name) > newest)]
    found = max(ours, key=lambda name: (local[name] == line[0], _version_key(name)), default=None)
    return found, sorted(set(local) - {found}, key=_version_key)


def _way_out(repo: str, remote: str, primary: str, tag: str) -> dict:
    """`push`, the line that sends `tag`, only where the push takes it: on the tip of the local
    primary, with nothing on the remote's it lacks. Else `blocked`, naming what a person decides."""
    release, ref = f"{remote}/{primary}", f"refs/heads/{primary}"
    code, tip = _ask(repo, "rev-parse", "--verify", "--quiet", ref, answers=(0, 1))
    tagged = _ask(repo, "rev-parse", f"refs/tags/{tag}^{{commit}}")[1].strip()
    current = not code and _contained(repo, release, ref)
    if current and tip.strip() == tagged:
        line = person_push(repo, primary, tag, remote)
        return {"push": line} if line else {"blocked": no_primary_checkout(primary)}
    said = [f"the push of {tag} would refuse"]
    if not current:
        said.append(f"bring {release} into {primary} first")
    again = person_push(repo, primary, tag, "origin", "tag")
    said.append(f"then a person decides about the tag, which no flow moves or deletes: "
                f"`{shell_line(['git', '-C', repo, 'tag', '-d', tag])}`"
                + (f" and `{again}`, or drop this version" if again else f"; {no_primary_checkout(primary)}"))
    if _contained(repo, tagged, release):
        said.append(f"its commit is on {release} already, so a person may also send it as it is: "
                    f"`{shell_line(['git', '-C', repo, 'push', remote, tag])}`")
    return {"blocked": "; ".join(said)}


def _publication(repo: str, remote: str, primary: str, tags: dict[str, str], tag: str | None,
                 versions: list[str]) -> tuple[bool, dict]:
    """What keeps a release the tags call published from being over: `(nothing does, signal)`."""
    seen, ok = {}, True
    for version in versions or ([tag] if tag else []):
        state, reason = provider_release(repo, version)
        seen["release"] = state
        if state not in ("present", "none"):
            seen.update(pending=version, **({"reason": reason} if reason else {}))
            ok = False
            break
    local, others = _unpushed_tags(repo, f"{remote}/{primary}", primary, tags)
    if others:
        seen["otherTags"] = others
        newest = max(map(_version_key, tags), default=None)
        newer = [name for name in others if newest is None or _version_key(name) > newest]
        if newer:   # a release the primary lost to a rebase or reset looks like a foreign tag
            seen["newerTags"] = newer
    if local:
        seen.update(unpushed=local, **_way_out(repo, remote, primary, local))
        ok = False
    return ok, seen


def _promotion_branch(repo: str, remote: str, flow: dict, heads: set[str],
                      wanted: dict[str, set[str]]) -> tuple[str | None, list[str], dict | None]:
    """The branch of `remote` that carries copies of every spec in `wanted` (`{spec: pending
    shas}`), and the pending commits it does not carry: a fix not brought yet, or an empty copy.
    With no such branch, the third value names the one that carries the most specs, and those it
    carries no copy of: a copy discarded in a conflict, or a branch not built to the end."""
    if not wanted:
        return None, [], None
    refs = [f"^refs/remotes/{remote}/{flow[key]}" for key in ("releaseBranch", "base")]
    found, part = [], []
    for head in sorted(heads - {flow["releaseBranch"], flow["base"]}):
        _code, out = _ask(repo, "log", "--grep=cherry picked from commit", "--format=%B",
                          f"refs/remotes/{remote}/{head}", *refs, "--")
        copied = set(TRAILER_RE.findall(out))
        absent = [spec for spec, shas in wanted.items() if not copied & shas]
        if not absent:
            found.append((sorted(set().union(*wanted.values()) - copied), head))
        elif len(absent) < len(wanted):
            part.append((len(absent), head, sorted(absent)))
    if found:
        missing, head = min(found, key=lambda row: (len(row[0]), row[1]))
        return head, missing, None
    if not part:
        return None, [], None
    _count, head, absent = min(part)
    return None, [], {"code": "git-release-branch-partial", "branch": head, "specs": absent}


def _member(key: str, info: dict | None) -> dict:
    released = record_of(info, "released") if info else {}
    return {"spec": key, "phase": info["phase"] if info else None,
            "date": released.get("date"), "version": released.get("version")}


def _conductor(repo: str, spec: str) -> dict:
    """The spec that conducts the release: a composite (the release spec), or the one spec that
    conducts its own."""
    backend, error = open_backend(repo)
    if error:
        raise BackendRefusal(error)
    info = backend.read_specs([spec]).get(spec)
    if info is None:
        raise StatusRefusal("git-release-spec-unknown", f"no spec with id '{spec}'", spec=spec)
    keys = [item["spec"] for item in parse_items(info) if item["spec"]]
    title = str(info["frontmatter"].get("title") or "")
    composite = bool(keys) or bool(RELEASE_TITLE.match(title))
    if composite:
        found, _unreadable = read_members(backend, keys, repo)
        members = [_member(key, found.get(key)) for key in keys]
    else:
        members = [_member(spec, info)]
    return {"info": info, "backend": backend, "composite": composite, "members": members}


def _open_releases(repo: str) -> dict:
    """`openReleases`, the release specs still open, for a status read with no spec (spec 3257). A
    store that does not answer is said in `openReleasesError`, never read as "no release open": the
    stages are told from git and still stand."""
    try:
        backend, error = open_backend(repo)
        if error:
            raise BackendRefusal(error)
        rows = backend.list_specs(lean=True)
    except BackendRefusal as exc:
        return {"openReleases": None, "openReleasesError": exc.err["message"]}
    return {"openReleases": [{"spec": str(row["id"]), "title": row["title"]} for row in rows
                             if row["phase"] != "archive" and RELEASE_TITLE.match(str(row.get("title") or ""))]}


def _holds_artifacts(repo: str) -> bool:
    backend, error = open_backend(repo)
    if error:
        raise BackendRefusal(error)
    return type(backend).list_artifacts is not SpecBackend.list_artifacts


def _enabled(repo: str, remote: str, flow: dict, promotion: str,
             config: dict) -> tuple[dict[str, tuple[bool, str]], list[dict]]:
    """`{stage: (enabled, why)}` in order, and what the configuration asks for in vain."""
    integration = flow["flow"] == "integration"
    findings = []
    asked = [f"specs.release.{key}" for key in ("testCost", "run") if config[key]]
    test = (bool(asked), f"{' and '.join(asked)} declared" if asked
            else "neither specs.release.testCost nor specs.release.run is declared")
    if asked and not integration:
        test = (False, "the trunk flow has no integration branch to test a release on")
        findings.append({"code": "git-release-test-trunk", "message": f"{asked[0]} is declared, "
                         "yet the test stage is off: it needs shared.git.integrationBranch"})
    elif asked and not _holds_artifacts(repo):
        test = (False, f"this spec store holds no artifacts ({ARTIFACT})")
        findings.append({"code": "git-release-test-no-artifacts",
                         "message": f"{asked[0]} is declared, yet the test stage is off: this spec "
                                    f"store cannot hold {ARTIFACT}; only `backend: git` does"})
    flow_why = f"{flow['flow']} flow"
    if config["publish"] is not None:
        publish = (config["publish"], f"specs.release.publish is {str(config['publish']).lower()}")
    else:
        holds = any(_ask(repo, "ls-tree", "--name-only", f"{remote}/{branch}", "--", CHANGELOG)[1].strip()
                    for branch in (flow["base"], flow["releaseBranch"]))
        publish = (holds, f"{CHANGELOG} {'exists' if holds else 'does not exist'}")
    return {"select": (promotion == "selective", f"shared.git.promotion is {promotion}"
                       if integration else flow_why),
            "test": test, "promote": (integration, flow_why), "publish": publish,
            "return": (integration, flow_why)}, findings


def _signals(repo: str, remote: str, refs: tuple[set[str], dict[str, str]], cfg: dict, flow: dict,
             config: dict, conductor: dict | None, windowed: bool,
             publishing: bool) -> dict[str, tuple[bool, dict]]:
    """`{stage: (its own signal is there, what was seen)}`, whatever is enabled."""
    heads, tags = refs
    release, base = f"{remote}/{flow['releaseBranch']}", f"{remote}/{flow['base']}"
    opened = window.read(repo)[1] if windowed and flow["flow"] == "integration" else None
    holder = opened["spec"] if opened else None
    members = conductor["members"] if conductor else []
    ids = [row["spec"] for row in members]
    inventory = (build_inventory(repo, cfg, flow, remote) if members
                 else {"specs": [], "doubtful": [], "reverted": []})
    rows = inventory["specs"] + inventory["doubtful"] + inventory["reverted"]
    pending = {row["spec"]: {c["sha"] for c in row["commits"]} for row in rows if row["spec"] in ids}
    # only a selective release has a promotion branch: under `merge` the head of the release PR is the
    # integration branch, whatever copies exist
    selective = resolve_promotion(cfg, flow) == "selective"
    branch, missing, partial = _promotion_branch(repo, remote, flow, heads, pending if selective else {})

    signals = {"select": (bool(members), {"members": ids})}
    if members:
        # a member with a part in the merge of a spec that is no member waits for that spec
        elsewhere = [part for part in joint(inventory, ids) if part["id"] in ids]
        waiting = sorted({*pending, *(part["id"] for part in elsewhere)})
        landed = not waiting and all(row["date"] for row in members)
        undone = list(dict.fromkeys(i for r in inventory["undone"] for i in named_in(r) if i in ids))
        unsure = [r["sha"] for r in inventory["undoneDoubtful"]
                  if not r["specs"] or set(r["specs"]) & set(ids)]
        promoted = landed and not undone and not unsure
        seen = {"branch": branch, "missing": missing, "waiting": waiting,
                "reverted": [row["spec"] for row in inventory["reverted"] if row["spec"] in pending],
                "doubtful": [row["spec"] for row in rows if row.get("doubts") and row["spec"] in pending],
                "pr": record_of(conductor["info"], "pr").get("url") if conductor["composite"] else None,
                "unreleased": [row["spec"] for row in members if not row["date"]]}
        if partial:
            seen["partial"] = partial
        if elsewhere:
            seen["joint"] = elsewhere
    else:
        same = _ask(repo, "diff", "--quiet", release, base, "--", answers=(0, 1))[0] == 0
        landed = not conductor and (same or _contained(repo, base, release))
        doubtful, undone, unsure = [], [], []
        if not conductor and flow["flow"] == "integration":
            if landed and resolve_promotion(cfg, flow) == "selective":
                left = build_inventory(repo, cfg, flow, remote)
                doubtful = [r["spec"] for r in left["specs"] + left["doubtful"] if r["doubts"]]
                doubtful += [r["sha"] for r in left["unownedDoubtful"]]
                gone, maybe = left["undone"], left["undoneDoubtful"]
            else:
                gone, maybe = undone_in(repo, release, base,
                                        resolve_promotion(cfg, flow) == "selective")
            undone = [r["spec"] or r["commits"][0]["sha"] for r in gone]
            unsure = [r["sha"] for r in maybe]
        landed = landed and not doubtful
        promoted = landed and not undone and not unsure
        seen = {"ahead": not landed, **({"doubtful": doubtful} if doubtful else {})}
    seen.update({key: found for key, found in (("undone", undone), ("undoneDoubtful", unsure))
                 if found})
    signals["promote"] = (promoted, seen)

    if conductor:
        cost = record_of(conductor["info"], "testCost")
        table = _holds_artifacts(repo) and any(
            row["name"] == ARTIFACT
            for row in conductor["backend"].list_artifacts(conductor["info"]["id"]))
        reopened = [row["spec"] for row in members if row["phase"] != "archive"]
        ran = (cost.get("actual") is not None if config["testCost"]
               else cost.get("verdict") == "pass")
        # an undone promote was tested: what is left to do is to promote it again
        signals["test"] = (landed or bool(table and cost.get("by") and ran and not reopened),
                           {"table": table, "approvedBy": cost.get("by"),
                            "verdict": cost.get("verdict"), "actual": cost.get("actual"),
                            "branch": branch, "window": holder, "reopened": reopened})
    else:
        signals["test"] = (False, {})

    tag, after = _last_tag(repo, release, tags)
    versions = [row["version"] for row in members]
    published = bool(versions) and all(v in tags for v in versions) if conductor else after == 0
    seen = {"tag": tag, "commitsAfter": after,
            "unstamped": [row["spec"] for row in members if not row["version"]]}
    if publishing:
        settled, found = _publication(repo, remote, flow["releaseBranch"], tags, tag,
                                      sorted(set(versions)) if published and conductor else [])
        published, seen = published and settled, seen | found
        if "pending" in seen and tag:   # unreleased work: the old release is asked about, not waited for
            seen["newCommits"] = int(_ask(repo, "rev-list", "--count", "--no-merges", "--cherry-pick",
                                          "--right-only", f"{tags[tag]}...{base}")[1])
    signals["publish"] = (published, seen)

    held = holder == str(conductor["info"]["id"]) if conductor else holder is not None
    closed = not (conductor and conductor["composite"]) or conductor["info"]["phase"] == "archive"
    holds = _contained(repo, release, base)
    signals["return"] = (holds and not held and closed,
                         {"contained": holds, "window": holder, "specClosed": closed})
    return signals


def _checked_commit(repo: str, remote: str, flow: dict, enabled: dict, signals: dict,
                    pending: str | None) -> str | None:
    """The commit `cq toolchain outdated` is owed about before `pending`, None when no stage owes
    it: with `select` off, what is about to be tested, promoted or tagged; with it on, the pushed
    promotion branch before its PR."""
    due = ("test", "promote") + (() if enabled["promote"][0] else ("publish",))
    if pending not in due:
        return None
    if enabled["select"][0]:
        branch = signals["promote"][1].get("branch") if pending == "promote" else None
        if not branch:
            return None
        ref = f"refs/remotes/{remote}/{branch}"
    elif pending == "publish":
        ref = f"refs/remotes/{remote}/{flow['releaseBranch']}"
        local = f"refs/heads/{flow['releaseBranch']}"
        if (not _ask(repo, "rev-parse", "--verify", "--quiet", local, answers=(0, 1))[0]
                and _contained(repo, ref, local)):
            ref = local
    else:
        ref = f"refs/remotes/{remote}/{flow['base']}"
    return _ask(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")[1].strip()


def _policy_at(repo: str, sha: str) -> tuple[str | None, dict]:
    """The vulnerability policy `sha` declares, or a refusal."""
    with tempfile.TemporaryDirectory(prefix="cq-policy-") as folder:
        try:
            snapshot = revision.materialize(repo, sha, folder, only=revision.is_configuration)
        except revision.Unreadable as failed:
            return None, {"code": "tc-revision-unreadable", "message": str(failed)}
        if why := revision.hidden(snapshot):
            return None, {"code": "tc-revision-unreadable", "message": why}
        policy, refusal = load_vulnerability_policy(revision.policy_root(snapshot, repo))
        return policy, revision.named(refusal, snapshot)


def release_status(repo: str, remote: str, spec: str | None) -> dict:
    """The payload; raises `StatusRefusal`, or the refusal of what it reads."""
    config, error = load_release_stages(repo)
    if config is None:
        raise StatusRefusal(**{k: v for k, v in error.items() if k != "exit"})
    cfg = load_config(repo, detect_provider_info=False)
    check_flow_branches(cfg)   # the answer every release verb gives, before the flow-shape check
    malformed = window._malformed_flow(cfg)
    if malformed:
        raise StatusRefusal("git-release-config-invalid", f"{cfg['path']}: {malformed}",
                            remedy="fix the declaration; the branch flow cannot be told from it")
    remotes = _ask(repo, "remote")[1].split()
    if remote not in remotes:
        raise StatusRefusal("git-release-remote-unknown", f"no remote named {remote!r}")
    refs = _remote_refs(repo, remote)   # before the fetch, so every branch read here is fetched
    code, _out, err = _git_run(repo, "fetch", "--quiet", "--no-tags", "--", remote)
    if code != 0:
        raise StatusRefusal("git-release-fetch-failed", f"could not fetch {remote}: {err.strip()}")
    flow = branch_flow(repo, cfg, remote=remote)
    promotion = resolve_promotion(cfg, flow)
    if not _git(repo, "rev-parse", "--verify", "--quiet",
                f"refs/remotes/{remote}/{flow['releaseBranch']}").strip():
        raise StatusRefusal("git-release-primary-missing",
                            f"{remote} has no branch {flow['releaseBranch']}",
                            remedy="declare shared.git.releaseBranch")
    enabled, findings = _enabled(repo, remote, flow, promotion, config)
    conductor = _conductor(repo, spec) if spec else None
    signals = _signals(repo, remote, refs, cfg, flow, config, conductor, window.REMOTE in remotes,
                       enabled["publish"][0])
    after, owed = after_deploy.stage(repo, remote, flow, conductor, enabled, signals, refs[1])
    if after:
        last = enabled.pop("return")
        enabled |= {after_deploy.STAGE: (True, "specs.release.afterDeploy declared"), "return": last}
        signals[after_deploy.STAGE] = (after["delivered"] and after["next"] is None, after)
    stages, reached = [], True
    for name, (on, why) in enabled.items():
        own, seen = signals[name]
        done = on and reached and own
        reached = reached and (done or not on)
        stages.append({"name": name, "enabled": on, "why": why, "done": done, "signal": seen})
    pending = next((s["name"] for s in stages if s["enabled"] and not s["done"]), None)
    pub = signals["publish"][1]
    if not conductor:   # a release under way comes before what reached the integration branch since
        if "unpushed" in pub or (pub["commitsAfter"] == 0 and "pending" in pub
                                 and not pub.get("newCommits")):
            pending = "publish"
        elif owed:
            pending = after_deploy.STAGE
        elif (flow["flow"] == "integration" and pub["commitsAfter"] == 0
              and not signals["return"][1]["contained"]):
            pending = "return"
    commit = _checked_commit(repo, remote, flow, enabled, signals, pending)
    policy, error = _policy_at(repo, commit) if commit else (None, {})
    if error:
        raise StatusRefusal(**{k: v for k, v in error.items() if k != "exit"})
    check = policy is not None
    run, templates = release_commands({"run": config["run"]},
                                      str(conductor["info"]["id"]) if conductor else None)
    settings = {k: config[k] for k in ("testIndex", "executorRoot", "run", "workItemType")} | run
    return {"ok": not findings, "spec": spec,
            "members": conductor["members"] if conductor else [],
            **({} if conductor else _open_releases(repo)),
            "flow": flow["flow"], "promotion": promotion, "base": flow["base"],
            "releaseBranch": flow["releaseBranch"], "stages": stages,
            "next": pending, "vulnerabilityCheck": check,
            "vulnerabilityCommit": commit if check else None,
            "settings": settings | ({"templates": templates} if templates else {}),
            "findings": findings}


def _human(payload: dict) -> str:
    width = max(8, *(len(s["name"]) for s in payload["stages"]))
    lines = [f"{'done' if s['done'] else 'open' if s['enabled'] else 'off':<5} {s['name']:<{width}} "
             f"{s['why']}" for s in payload["stages"]]
    seen = next(s["signal"] for s in payload["stages"] if s["name"] == "promote")
    lines += [f"{said} on the primary: {', '.join(seen[key])} (`cq git inventory` says how)"
              for key, said in (("undone", "undone"), ("undoneDoubtful", "maybe undone")) if key in seen]
    pub = next(s["signal"] for s in payload["stages"] if s["name"] == "publish")
    if "unpushed" in pub:
        lines.append(f"tag {pub['unpushed']} is not on the remote: {pub.get('push') or pub.get('blocked')}")
    if "otherTags" in pub:
        lines.append(f"version tags the remote lacks, not counted: {', '.join(pub['otherTags'][-5:])}")
    lines += [f"tag {name} is newer than any published version; if it is an abandoned release of this "
              "repository, a person decides" for name in pub.get("newerTags", [])]
    if "pending" in pub:
        lines.append(f"provider release of {pub['pending']}: {pub['release']}"
                     + (f" ({pub['reason']})" if "reason" in pub else ""))
    after = next((s["signal"] for s in payload["stages"] if s["name"] == after_deploy.STAGE), None)
    if after and after["pending"]:
        lines.append(f"steps after the deploy still to run: {', '.join(after['pending'])}")
    lines += [f"open release spec {r['spec']}: {r['title']} (pass --spec to resume it)"
              for r in payload.get("openReleases") or []]
    if "openReleasesError" in payload:
        lines.append(f"open release specs not read: {payload['openReleasesError']}")
    lines.append(f"next: {payload['next'] or 'nothing: the release is over'}")
    return "\n".join([*lines, *(f"finding: {f['message']}" for f in payload["findings"])])


def cmd_status(args) -> int:
    repo = _git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if not repo:
        return emit_err(args.json, {"code": "git-release-no-repo", "exit": REFUSAL,
                                    "message": "not inside a git repository"})
    try:
        payload = release_status(repo, args.remote, str(args.spec) if args.spec else None)
    except (StatusRefusal, after_deploy.AfterDeployRefusal, GitFlowRefusal, InventoryRefusal, BackendRefusal) as exc:
        return emit_err(args.json, exc.err)
    except window.WindowError as exc:
        return emit_err(args.json, {"code": "git-window-git", "exit": REFUSAL, "message": str(exc)})
    emit(args.json, payload, _human(payload))
    return FINDINGS if payload["findings"] else OK
