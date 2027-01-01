"""Whether the git governance a repository declares actually runs in this clone, for `cq doctor`.

`shared.git.protectBranches`, `shared.git.subjectPatterns`, `shared.gitIdentity.allowedEmails` and
`shared.git.leakCheck: block` are judged only by the githooks `cq deploy` ships, and the deploy writes no git configuration; the
OpenCode harness refuses nothing without the `quenching-guard` plugin. A declared control that
does not run here is a finding, one per control, each with the command that activates it. Report
only: nothing here writes."""
from __future__ import annotations

import os

from quenching.common.config import (UNREADABLE, config_name, find_repo_root, hidden_config,
                                     load_config, lost_config, namespace, passed_over_config,
                                     repeated_key, repository_document)
from quenching.common.opencode_guard import (GITHOOKS, _hooks_path, _hooks_text, guard_report,
                                             hooks_call)

HOOKS_COMMAND = ".agents/quenching/bin/cq git hooks --write"
PLUGIN_COMMAND = "cq deploy --write"
LEAK_KEY = "shared.git.leakCheck"
LEAK_MODES = ("warn", "block")
HOOK_CONTROLS = (
    ("protectBranches", "shared.git.protectBranches (pre-commit and pre-push githooks)"),
    ("subjectPatterns", "shared.git.subjectPatterns (commit-msg githook)"),
    ("gitIdentity", "shared.gitIdentity.allowedEmails (pre-commit and pre-push githooks)"),
    ("leakCheck", f"{LEAK_KEY}: block (pre-commit and pre-push githooks)"),
)


def _lost_block_mode(root: str) -> str | None:
    """The cause, when the file is gone and the version `HEAD` tracks declares `block`."""
    held = lost_config(root)
    if not held:
        return None
    name, document, restore = held
    try:
        if document["shared"]["git"]["leakCheck"] != "block":
            return None
    except (KeyError, TypeError):
        return None
    return (f"{name} is gone from the working tree and HEAD still declares {LEAK_KEY} `block` (run "
            f"`{restore}`, or commit the deletion if it was meant)")


def leak_mode(root: str) -> tuple[str, list[str], str | None]:
    """`(mode, warnings, unreadable)` of `shared.git.leakCheck`, read raw from the repository's own
    file so no user or local layer relaxes a declared block. A file that is there and cannot be read
    may declare `block`, so it counts as `block`, and `unreadable` names it as the cause."""
    document, info, refusal = repository_document(root)
    if refusal:
        return "warn", [f"the configuration cannot be read, so {LEAK_KEY} is unknown"], None
    path, reason = info.get("path"), info.get("unparseable")
    if not reason and info.get("name") == "file" and not info.get("present"):
        if hidden := hidden_config(find_repo_root(root)):
            path, reason = hidden, UNREADABLE
        elif lost := _lost_block_mode(find_repo_root(root)):
            return "block", [f"{lost}, so the leak check counts as `block`"], lost
    document = document or {}
    if not reason and "shared" in document:
        if not isinstance(document["shared"], dict):
            reason = "`shared` is not an object"
        elif not isinstance(document["shared"].get("git", {}), dict):
            reason = "`shared.git` is not an object"
    if reason:
        cause = f"{config_name(path)} cannot be read ({reason})"
        return "block", [f"{cause}, so the leak check counts as `block`"], cause
    warnings = []
    if twice := repeated_key(info.get("duplicateKeys"), LEAK_KEY):
        warnings.append(f"`{twice}` is declared more than once, so {LEAK_KEY} may not be the one "
                        "meant; join the declarations")
    value = document.get("shared", {}).get("git", {}).get("leakCheck", "warn")
    if value not in LEAK_MODES:
        warnings.append(f"{LEAK_KEY} is not one of {', '.join(LEAK_MODES)}; it only warns")
        value = "warn"
    return value, warnings, None


def leak_hooks(root: str) -> dict:
    """What the leak check does in this clone: `{deployed, hooksPath, active, mode, declared,
    warnings, command}`; `active` when the hooks git runs call it, `None` when git could not answer."""
    readable, hooks_path = _hooks_path(root)
    active = None if readable is None else bool(hooks_path) and hooks_call(
        root, hooks_path, "git leak", "security leak", "assets/githooks/{name}")
    mode, warnings, _ = leak_mode(root)
    try:    # an explicit value is the project's answer; the mode alone does not say it was given
        declared = repository_document(root)[0]["shared"]["git"]["leakCheck"] in LEAK_MODES
    except (KeyError, TypeError):
        declared = False
    return {"deployed": os.path.isdir(os.path.join(root, GITHOOKS)), "hooksPath": hooks_path,
            "active": active, "mode": mode, "declared": declared, "warnings": warnings,
            "command": None if active else HOOKS_COMMAND if not hooks_path
            else f"the hooks in core.hooksPath {hooks_path} must call {GITHOOKS}"}


def declared_controls(root: str) -> tuple[dict, str | None]:
    """`(declared, unreadable)`: each control, `None` (unknown) while the file cannot be read."""
    config = load_config(root, detect_provider_info=False)
    shared = [namespace(config, "shared")]
    # A lost file leaves `rules.json` judging by what `HEAD` declares.
    if not config["present"] and (held := lost_config(find_repo_root(root))):
        if isinstance(held[1].get("shared"), dict):
            shared.append(held[1]["shared"])
    gits = [block["git"] for block in shared if isinstance(block.get("git"), dict)]
    mode, _, unreadable = leak_mode(root)
    # The identity check refuses over a file the one read hides, so nothing here is known either.
    if not unreadable and (passed := passed_over_config(root)):
        unreadable = f"{passed[1] or config_name(passed[0])} cannot be read ({UNREADABLE})"
    declared = {"protectBranches": any(git.get("protectBranches") is True for git in gits),
                "subjectPatterns": any(git.get("subjectPatterns") for git in gits),
                "gitIdentity": any(isinstance(block.get("gitIdentity"), dict)
                                   and "allowedEmails" in block["gitIdentity"] for block in shared),
                "leakCheck": mode == "block"}
    return (dict.fromkeys(declared) if unreadable else declared), unreadable


def _hooks_command(githooks_report: dict) -> str:
    if githooks_report.get("hooksPath"):
        # A set core.hooksPath is never overwritten: name what its hooks must call.
        return (f"core.hooksPath {githooks_report['hooksPath']} holds no executable shipped hook; "
                f"its hooks must call {GITHOOKS}")
    return HOOKS_COMMAND


def report(root: str, env: dict | None = None, *, harnesses: list[str] | None = None) -> dict:
    """`{declared, active, findings}`: what the repository declares, what runs, what does not;
    plus `unreadable`, the cause, while the declared controls are unknown."""
    declared, unreadable = declared_controls(root)
    guard = guard_report(root, env, harnesses=harnesses)
    githooks, hooks_path = _hooks_path(root)
    declared["opencode"] = guard is not None
    active = {"githooks": githooks, "hooksPath": hooks_path,
              "guardPlugin": None if guard is None else guard["installed"]}
    findings = []
    if githooks is False:
        command = _hooks_command({"hooksPath": hooks_path})
        findings = [{"control": key, "message": f"{label} is declared but its githook does not "
                                                 "run in this clone",
                     "command": command} for key, label in HOOK_CONTROLS if declared[key]]
    if guard is not None and not guard["installed"]:
        findings.append({"control": "opencode",
                         "message": "the opencode harness is deployed without the "
                                    "quenching-guard plugin; " + _hooks_text(guard),
                         "command": PLUGIN_COMMAND})
    return {"declared": declared, "active": active, "findings": findings,
            **({"unreadable": unreadable} if unreadable else {})}


def lines(governance: dict) -> list[str]:
    unknown = governance.get("unreadable")
    head = [f"governance: declared controls unknown — {unknown}; repair it and run cq doctor "
            "again"] if unknown else []
    return head + [f"governance: {item['control']} inert — {item['message']}; run: {item['command']}"
            for item in governance["findings"]]
