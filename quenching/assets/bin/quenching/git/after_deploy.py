"""`cq git release steps|confirm|step` — what runs once a release or a hotfix is deployed (spec 3306).

`specs.release.afterDeploy` declares it: `confirm`, the command that says the deploy is there; `steps`,
the target's own, on every delivery; `specSteps`, the file, with `{id}`, where a spec declares its own.
The configuration and those files are read from the commit on the primary, never from the checkout: what
runs against production is what was reviewed, and a release older than the declaration owes nothing.

* `steps` lists the steps of a delivery in order, the specs' first (as they entered the integration
  branch) and the target's last, with their commands and state. It writes nothing.
* `confirm` runs the declared command. Exit 0 of it records the deploy; before that no step is recorded.
  With `runner: pipeline` it also runs `results` and records what the target's pipeline did.
* `step` records how far one step got. `cq` runs neither `preview` nor `apply`: the flow announces them
  and the agent runs them under its own permissions. `applying` needs a preview, a person's yes
  (`--approved`) and every earlier step settled, and goes in before the apply: a session that dies there
  leaves a step of unknown result, which a person settles and nothing repeats.

The record is a git ref on `origin`, `refs/quenching/after-deploy/<delivery>`, built and swapped as the
release window is (`window.py`), so of two sessions only one starts a step. A delivery is
`release-<id>`, `hotfix-<id>` (a spec whose `branch.base` is the primary) or, for a release no spec
conducts, `commit-<sha>`. A spec's step settled in one delivery is not owed by another.

`confirm`, a preview and an apply are refused in a checkout that lacks the commit deployed.

Exit 0 ok · 1 not deployed yet, a step out of order or failed, the swap lost · 2 refusal."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import tempfile

from quenching.common import revision
from quenching.common.config import (CONFIG_FILE, CONFIG_FILES_IN_GIT, DEFAULT_PROVIDER, GitFlowRefusal,
                                     active_provider, load_config)
from quenching.common.git import _git, _git_run
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err
from quenching.common.tools import program_from_root, top_program_hint
from quenching.git import window
from quenching.git.base import branch_flow
from quenching.git.inventory import InventoryRefusal
from quenching.git.release import VERSION_RE
from quenching.specs import claims
from quenching.specs.backends.base import BackendRefusal, stamp_refusal
from quenching.specs.commands.testcost import _run_tree
from quenching.specs.parse.fields import has_email
from quenching.specs.parse.records import record_of
from quenching.specs.selective import load_after_deploy, resolve_steps

REFS = "refs/quenching/after-deploy"
FILE = "after-deploy.json"
STAGE = "after-deploy"
KEY = "afterDeploy"
SETTLED = ("done", "skipped")
STATES = ("pending", "previewed", "applying", "failed", *SETTLED)
STDERR_LIMIT = 500
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
# `${id}` is the shell's and `{{id}}` another template's
_PLACEHOLDER = re.compile(r"(?<![${])\{(id|sha|version|kind)\}(?!\})")


class AfterDeployRefusal(Exception):
    def __init__(self, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.err = {"code": code, "exit": REFUSAL, "message": message, **extra}


def _named_at(repo: str, sha: str) -> bool:
    """Whether a configuration file of the commit, wherever it sits, names the key at all. Asked first, so
    a commit that never names it is never refused for how its configuration is kept."""
    names = sorted({f":(top,glob)**/{path.rpartition('/')[2]}" for path in CONFIG_FILES_IN_GIT})
    code, out, err = _git_run(repo, "grep", "--quiet", "--text", "-F", "-e", KEY, sha, "--", *names)
    if code not in (0, 1):
        raise window.WindowError(f"git grep failed: {(err or out).strip()}")
    return code == 0


def declared_at(repo: str, sha: str) -> dict | None:
    """`specs.release.afterDeploy` as the commit declares it, None when it does not."""
    provider = active_provider()[0]
    if provider is not None and provider.name == DEFAULT_PROVIDER and not _named_at(repo, sha):
        return None
    with tempfile.TemporaryDirectory(prefix="cq-after-deploy-") as folder:
        try:
            snapshot = revision.materialize(repo, sha, folder, only=revision.is_configuration)
        except revision.Unreadable as failed:
            raise AfterDeployRefusal("git-after-deploy-unreadable", str(failed)) from failed
        if why := revision.hidden(snapshot):
            raise AfterDeployRefusal("git-after-deploy-unreadable", why)
        declared, error = load_after_deploy(revision.policy_root(snapshot, repo))
        error = revision.named(error, snapshot)
    if error:
        raise AfterDeployRefusal(**{k: v for k, v in error.items() if k != "exit"})
    return declared


def _spec_steps(repo: str, sha: str, base: str, declared: dict,
                specs: list[str] | None) -> list[tuple[str, dict]]:
    """`[(spec, step)]` of the files the commit holds, for `specs` (None: every one), in the order the
    files entered `base`; one that never did goes last, by id."""
    if not declared["specSteps"]:
        return []
    head, *rest = map(re.escape, declared["specSteps"].split("{id}"))
    shape = re.compile(head + r"(?P<id>[0-9]+)" + "(?P=id)".join(rest))
    names = window._run(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", sha, raw=True)
    found = {name: m["id"] for name in names.split("\0") if (m := shape.fullmatch(name))
             and (specs is None or m["id"] in specs)}
    if not found:
        return []
    entered = window._run(repo, "log", "--first-parent", "-m", "--diff-filter=A", "--reverse", "-z",
                          "--name-only", "--format=", base, "--", *found, raw=True).split("\0")
    order = {name.strip("\n"): at for at, name in reversed(list(enumerate(entered)))}
    rows = []
    for name in sorted(found, key=lambda n: (order.get(n, len(entered)), int(found[n]))):
        raw = window._run(repo, "cat-file", "blob", f"{sha}:{name}", raw=True)
        where = f"`{name}` at {sha[:12]}"
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError):
            document = None
        if not isinstance(document, dict) or set(document) != {"version", "steps"} \
                or document["version"] != 1:
            raise AfterDeployRefusal("git-after-deploy-steps-invalid",
                                     f'{where} must be `{{"version": 1, "steps": [...]}}`')
        steps, error = resolve_steps(document["steps"], where, commands=declared["runner"] == "flow")
        if steps is None:
            raise AfterDeployRefusal("git-after-deploy-steps-invalid", error["message"])
        rows += [(found[name], step) for step in steps]
    return rows


def _record(raw: str | None) -> dict | None:
    try:
        found = json.loads(raw or "")
    except (ValueError, RecursionError):
        return None
    if not (isinstance(found, dict) and _SHA.fullmatch(str(found.get("commit")))
            and isinstance(found.get("steps"), dict)
            and all(isinstance(row, dict) and row.get("state") in STATES
                    for row in found["steps"].values())):
        return None
    return found


def records(repo: str) -> dict[str, tuple[str, dict]]:
    """`{delivery: (sha, record)}` as `origin` holds them now. One nobody can read is a refusal: taken
    as absent, its steps would run again."""
    if not window._has_remote(repo):
        return {}
    listed = window._run(repo, "ls-remote", "--", window.REMOTE, f"{REFS}/*").splitlines()
    refs = {ref: sha for sha, _, ref in (line.partition("\t") for line in listed)}
    lacking = [ref for ref, sha in refs.items() if not window._has(repo, sha)]
    if lacking:
        window._run(repo, "fetch", "--quiet", "--no-tags", "--", window.REMOTE, *lacking)
    found = {}
    for ref, sha in refs.items():
        record = _record(window._content(repo, sha, FILE))
        if record is None:
            raise AfterDeployRefusal("git-after-deploy-record-unreadable",
                                     f"{ref} on {window.REMOTE} holds no readable {FILE}",
                                     remedy="a person reads the ref and decides what already ran")
        found[ref.removeprefix(f"{REFS}/")] = (sha, record)
    return found


def _filled(command: str | None, values: dict[str, str | None]) -> str | None:
    """The command with its placeholders filled, None when one has no value for this delivery."""
    if command is None or any(values[name] is None for name in _PLACEHOLDER.findall(command)):
        return None
    return _PLACEHOLDER.sub(lambda m: str(values[m[1]]), command)


def plan(repo: str, *, key: str, kind: str, spec: str | None, specs: list[str] | None, commit: str,
         base: str, delivered: bool, version: str | None = None) -> dict | None:
    """Where one delivery stands, None when its commit declares nothing. `specs` are the ones it
    carries, None for whatever no other delivery settled."""
    declared = declared_at(repo, commit)
    if declared is None:
        return None
    known = records(repo)
    record = known.get(key, (None, None))[1]
    if record is None and kind == "release":
        # The same commit under another name: a release read once with its spec and once without, or,
        # with no spec, the hotfix that put this commit on the primary.
        key, record = next(((name, row) for name, (_sha, row) in known.items() if row["commit"] == commit
                            and (spec is None or name.startswith("commit-"))), (key, None))
        kind = record.get("kind", kind) if record else kind
        spec = spec or (None if key.startswith("commit-") else key.partition("-")[2])
    if record and record["commit"] != commit:
        commit = record["commit"]
        declared = declared_at(repo, commit)
        if declared is None:
            raise AfterDeployRefusal("git-after-deploy-record-unreadable", f"the record of {key} names "
                                     f"{commit[:12]}, which declares no steps after a deploy")
    if specs is None and record:
        specs = sorted({name.partition("/")[0] for name in record["steps"]} - {"target"})
    elsewhere = {name: row["state"] for other, (_sha, held) in known.items() if other != key
                 for name, row in held["steps"].items()
                 if not name.startswith("target/") and row["state"] in (*SETTLED, "applying")}
    own = record["steps"] if record else {}
    values = {"id": spec, "sha": commit, "version": version, "kind": kind}
    rows = [(f"{owner}/{step['name']}", owner, step) for owner, step
            in _spec_steps(repo, commit, base, declared, specs)]
    rows += [(f"target/{step['name']}", None, step) for step in declared["steps"] if kind in step["on"]]
    steps = []
    for name, owner, step in rows:
        if name not in own and elsewhere.get(name) in SETTLED:
            continue
        held = own.get(name) or {"state": elsewhere.get(name, "pending")}
        filled = {part: _filled(step[part], {**values, "id": owner or spec})
                  for part in ("preview", "apply")}
        unfilled = {part: step[part] for part in filled if step[part] and filled[part] is None}
        steps.append({"step": name, "spec": owner, "state": held["state"], **filled,
                      **({"templates": unfilled} if unfilled else {}),
                      **({"reason": held["reason"]} if held.get("reason") else {})})
    pending = [row["step"] for row in steps if row["state"] not in SETTLED]
    return {"delivery": key, "kind": kind, "commit": commit, "delivered": delivered,
            "confirmed": bool(record), "runner": declared["runner"],
            "id": spec, "version": version, "confirm": _filled(declared["confirm"], values), "steps": steps, "pending": pending,
            "next": "confirm" if not record else pending[0] if pending else None}


def stage(repo: str, remote: str, flow: dict, conductor: dict | None, enabled: dict, signals: dict,
          tags: dict[str, str]) -> tuple[dict | None, bool]:
    """`(the stage's signal, a release with no spec still owes it)` for `cq git release status`."""
    release, base = f"{remote}/{flow['releaseBranch']}", f"{remote}/{flow['base']}"
    if not (enabled["promote"][0] or enabled["publish"][0]):
        return None, False
    promoted = signals["promote"][0] or not enabled["promote"][0]
    published = signals["publish"][0] or not enabled["publish"][0]
    seen = signals["publish"][1]
    tip = window._run(repo, "rev-parse", "--verify", f"{release}^{{commit}}").strip()
    if conductor:
        spec, members = str(conductor["info"]["id"]), [row["spec"] for row in conductor["members"]]
        versions = {row["version"] for row in conductor["members"]}
        version = versions.pop() if len(versions) == 1 else None
        delivered, key = promoted and published, f"release-{spec}"
        commit = tags.get(version, tip) if version else tip
        if conductor["composite"] and conductor["info"]["phase"] == "archive" and key not in records(repo):
            return None, False   # closed before it could owe anything
    else:
        spec, members, key, commit = None, None, f"commit-{tip}", tip
        # the integration branch may have moved on: the release under way is what the primary holds
        delivered = seen["commitsAfter"] == 0 and published if enabled["publish"][0] else True
        version = seen["tag"] if delivered and enabled["publish"][0] else None
    version = version if version and VERSION_RE.match(version) else None
    if delivered:
        found = plan(repo, key=key, kind="release", spec=spec, specs=members, commit=commit, base=base,
                     delivered=True, version=version)
        if found and (conductor or found["next"] or promoted):
            return found, not conductor and found["next"] is not None
        if conductor:
            return None, False
    branch = signals["promote"][1].get("branch")
    ahead = tip if promoted else window._run(
        repo, "rev-parse", "--verify", f"{f'{remote}/{branch}' if branch else base}^{{commit}}").strip()
    if not conductor:
        key = f"commit-{ahead}"
    return plan(repo, key=key, kind="release", spec=spec, specs=members, commit=ahead, base=base,
                delivered=False), False


def _hotfix(repo: str, remote: str, spec: str) -> dict | None:
    """The plan of a hotfix, or `{}` when `spec` is none: a spec whose `branch.base` is the primary under
    the integration flow. None when the primary declares no steps."""
    from quenching.git.release_status import _conductor

    flow = branch_flow(repo, load_config(repo, detect_provider_info=False), remote=remote)
    conductor = _conductor(repo, spec)
    if (flow["flow"] != "integration" or conductor["composite"]
            or record_of(conductor["info"], "branch").get("base") != flow["releaseBranch"]):
        return {}
    window._run(repo, "fetch", "--quiet", "--no-tags", "--", remote)
    tip = window._run(repo, "rev-parse", "--verify",
                      f"{remote}/{flow['releaseBranch']}^{{commit}}").strip()
    spec = str(conductor["info"]["id"])
    return plan(repo, key=f"hotfix-{spec}", kind="hotfix", spec=spec, specs=[spec], commit=tip,
                base=f"{remote}/{flow['base']}", delivered=bool(conductor["members"][0]["date"]))


def _find(repo: str, remote: str, spec: str | None) -> dict | None:
    found = _hotfix(repo, remote, spec) if spec else {}
    if found != {}:
        return found
    from quenching.git.release_status import release_status

    return next((s["signal"] for s in release_status(repo, remote, spec)["stages"]
                 if s["name"] == STAGE), None)


def _finding(args, reason: str, message: str, found: dict, **extra) -> int:
    emit(args.json, {"ok": False, "reason": reason, "message": message, **extra, **found}, message)
    return FINDINGS


def _save(repo: str, found: dict, commit: str, steps: dict[str, dict], at: str) -> bool:
    """Swap the record of the delivery; False when another session moved it first."""
    held = records(repo).get(found["delivery"], (None, None))
    if bool(held[0]) != found["confirmed"] or (held[1] and any(
            held[1]["steps"].get(row["step"], row)["state"] != row["state"] for row in found["steps"])):
        return False
    kept = held[1] or {"kind": found["kind"], "confirmedAt": at,
                       "confirmedBy": claims.holder_of(claims.machine_id(repo), claims.session_id())}
    document = {**kept, "version": 1, "commit": commit, "steps": {**kept.get("steps", {}), **steps}}
    new = window._make(repo, document, FILE, f"after deploy {found['delivery']}")
    return window._swap(repo, new, held[0], f"{REFS}/{found['delivery']}")


def _behind(args, repo: str, commit: str, found: dict) -> int | None:
    """The finding of a checkout that lacks the commit: a command run in it would take older files."""
    if _git_run(repo, "merge-base", "--is-ancestor", commit, "HEAD")[0] == 0:
        return None
    return _finding(args, "checkout-behind", f"this checkout does not hold {commit[:12]}, the commit "
                    "deployed: run the commands from a clean checkout that does", found)


def _called(repo: str, command: str, found: dict, timeout: int) -> tuple[str | None, str]:
    """`(stdout, "")` of a command that ended 0, `(None, why)` otherwise."""
    request = {"version": 1, **{k: found[k] for k in ("delivery", "kind", "commit")},
               "steps": [row["step"] for row in found["steps"]]}
    try:
        argv = program_from_root(shlex.split(command), repo)
        code, out, err = _run_tree(argv, json.dumps(request), repo, timeout)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s"
    except (OSError, ValueError) as exc:
        hint = top_program_hint(argv[0], repo) if isinstance(exc, FileNotFoundError) else ""
        return None, f"could not run: {exc}{hint}"
    said = (err.strip() or out.strip())[-STDERR_LIMIT:]
    return (out, "") if code == 0 else (None, f"exited {code}" + (f": {said}" if said else ""))


def _answered(raw: str, found: dict) -> tuple[dict[str, dict] | None, str]:
    """`{step: {state, reason?}}` of what the pipeline says of the steps not settled yet."""
    try:
        answer = json.loads(raw)
        rows = {row["step"]: row for row in answer["steps"]} if answer["version"] == 1 else None
    except (ValueError, KeyError, TypeError, RecursionError):
        rows = None
    if rows is None or any(row.get("state") not in ("pending", "done", "failed") for row in rows.values()):
        return None, "`results` did not answer version 1 rows of `step` and `state`"
    states = {}
    for name in found["pending"]:
        if name in rows:
            why = rows[name].get("reason")
            states[name] = {"state": rows[name]["state"],
                            **({"reason": why} if isinstance(why, str) and not has_email(why) else {})}
    return states, ""


def _confirm(args, repo: str, spec: str | None, found: dict) -> int:
    if not found["delivered"]:
        return _finding(args, "not-delivered", "the primary does not hold this delivery yet, or an "
                        "earlier stage is open", found)
    commit = found["commit"]
    if found["confirmed"] and found["id"]:   # asked again: a step may have been fixed on the primary since
        flow = branch_flow(repo, load_config(repo, detect_provider_info=False), remote=args.remote)
        tip = window._run(repo, "rev-parse", "--verify",
                          f"{args.remote}/{flow['releaseBranch']}^{{commit}}").strip()
        commit = tip if declared_at(repo, tip) else commit
    declared = declared_at(repo, commit)
    values = {**{name: found[name] for name in ("id", "kind", "version")}, "sha": commit}
    command = _filled(declared["confirm"], values)
    if command is None:
        return _finding(args, "template", "`confirm` carries a placeholder this delivery has no value "
                        f"for: {declared['confirm']}", found)
    if (behind := _behind(args, repo, commit, found)) is not None:
        return behind
    _out, why = _called(repo, command, {**found, "commit": commit}, declared["timeoutSeconds"])
    if why:
        return _finding(args, "not-deployed", f"the deploy is not confirmed: `{command}` {why}", found)
    at = claims._stamp(claims.now())
    moved = commit != found["commit"]
    states = {row["step"]: {"state": "pending" if moved and row["state"] == "previewed" else row["state"],
                            "at": at} for row in found["steps"]
              if not found["confirmed"] or (moved and row["state"] == "previewed")}
    if not _save(repo, found, commit, states, at):
        return _finding(args, "lost", "another session moved the record first; read the steps again", found)
    found = _find(repo, args.remote, spec)
    if found["runner"] == "pipeline" and found["pending"]:
        results = _filled(declared["results"], values)
        raw, why = (_called(repo, results, found, declared["timeoutSeconds"]) if results
                    else (None, "`results` carries a placeholder this delivery has no value for"))
        states, why = _answered(raw, found) if raw is not None else (None, why)
        if states is None:
            return _finding(args, "results-unknown", f"the pipeline's results could not be read: {why}",
                            found)
        if not _save(repo, found, commit, {k: {**v, "at": at} for k, v in states.items()}, at):
            return _finding(args, "lost", "another session moved the record first; read the steps again",
                            found)
        found = _find(repo, args.remote, spec)
        if found["pending"]:
            return _finding(args, "pipeline-pending", "the pipeline has not finished: "
                            f"{', '.join(found['pending'])}", found)
    emit(args.json, {"ok": True, **found}, _human(found))
    return OK


def _out_of_order(args, row: dict, found: dict) -> str | None:
    """Why the step cannot take this result now, None when it can."""
    state, result = row["state"], args.result
    if state in SETTLED:
        return f"{row['step']} is already {state}: it does not run again"
    if result == "skipped":
        return None if args.approved and args.reason else \
            "a step is skipped only by a person: pass --approved and --reason"
    if found["runner"] == "pipeline":
        return "the target's pipeline runs the steps: `cq git release confirm` reads their results"
    if result == "previewed":
        return "its result is unknown: a person says whether the apply finished" if state == "applying" else None
    if result == "applying":
        if row.get("templates"):
            return f"a command carries a placeholder with no value here: {row['templates']}"
        if state == "applying":
            return "it was already started and its result is unknown: a person says whether it finished"
        if state != "previewed":
            return "run its preview first and record `previewed`"
        if found["next"] != row["step"]:
            return f"{found['next']} comes before it"
        return None if args.approved else \
            "an apply against production needs a person's yes over its preview: pass --approved"
    if result == "done" and state != "applying":
        return "record `applying` before the apply runs"
    return None


def _step(args, repo: str, spec: str | None, found: dict) -> int:
    if not found["confirmed"]:
        return _finding(args, "not-confirmed", "the deploy is not confirmed: run `cq git release confirm` "
                        "first", found)
    row = next((row for row in found["steps"] if row["step"] == args.step), None)
    if row is None:
        raise AfterDeployRefusal("git-after-deploy-step-unknown", f"no step {args.step!r} in "
                                 f"{found['delivery']}", steps=[r["step"] for r in found["steps"]])
    reason = " ".join((args.reason or "").split())
    if has_email(reason):
        raise AfterDeployRefusal("git-after-deploy-reason", "the reason carries no e-mail: it is stored "
                                 "in a ref every clone reads")
    if why := _out_of_order(args, row, found):
        return _finding(args, "out-of-order", why, found)
    if args.result in ("previewed", "applying"):
        if (behind := _behind(args, repo, found["commit"], found)) is not None:
            return behind
    at = claims._stamp(claims.now())
    state = {"state": args.result, "at": at, **({"reason": reason} if reason else {}),
             **({"approvedBy": "human-in-context"} if args.approved else {})}
    if not _save(repo, found, found["commit"], {row["step"]: state}, at):
        return _finding(args, "lost", "another session moved the record first; read the steps again", found)
    found = _find(repo, args.remote, spec)
    if args.result == "failed":
        return _finding(args, "failed", f"{args.step} failed: the next steps wait for it", found)
    emit(args.json, {"ok": True, **found}, _human(found))
    return OK


def _human(found: dict) -> str:
    lines = [f"{found['delivery']} at {found['commit'][:12]}: "
             f"{'deploy confirmed' if found['confirmed'] else 'deploy not confirmed'}"]
    lines += [f"{row['state']:<9} {row['step']}" + (f" ({row['reason']})" if "reason" in row else "")
              for row in found["steps"]]
    return "\n".join([*lines, f"next: {found['next'] or 'nothing'}"])


def cmd_after_deploy(args) -> int:
    from quenching.git.release_status import StatusRefusal

    if args.action != "steps" and (locked := stamp_refusal("the record of the steps after a deploy")):
        return emit_err(args.json, locked)
    repo = _git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if not repo:
        return emit_err(args.json, {"code": "git-release-no-repo", "exit": REFUSAL,
                                    "message": "not inside a git repository"})
    spec = str(args.spec) if args.spec else None
    try:
        found = _find(repo, args.remote, spec)
        if args.action == "steps":
            emit(args.json, {"ok": True, "declared": found is not None, **(found or {})},
                 _human(found) if found else "no steps after a deploy are declared for this delivery")
            return OK
        if found is None:
            raise AfterDeployRefusal("git-after-deploy-undeclared", "this delivery's commit declares no "
                                     "`specs.release.afterDeploy`", config=CONFIG_FILE)
        if not window._has_remote(repo):
            raise AfterDeployRefusal("git-after-deploy-no-remote", "the record lives on the "
                                     f"`{window.REMOTE}` remote, and there is none here")
        return {"confirm": _confirm, "step": _step}[args.action](args, repo, spec, found)
    except (AfterDeployRefusal, StatusRefusal, GitFlowRefusal, InventoryRefusal, BackendRefusal) as exc:
        return emit_err(args.json, exc.err)
    except (window.WindowError, claims.ClaimError) as exc:
        return emit_err(args.json, {"code": "git-after-deploy-git", "exit": REFUSAL, "message": str(exc)})
