"""Read the keys of `specs.release` (specs 2697, 2698, 2700 and 2701), or refuse a shape nothing can run on.

`specs.release.testCost` declares the target's estimator (and, optionally, the reader of the
actual cost) that `cq specs test-cost` runs before a release; `specs.release.testIndex` is the
path, with `{id}`, of one spec's test index in the target's repository.
`specs.release.maxAgeDays` and `cadence` feed the alert of `cq specs flow`, `context` and
`doctor` (`load_release_calendar`). `specs.release.window` (spec 2698) declares what the target does
around the release window: the flow announces both commands and nothing here runs them; its `ignore`
globs (spec 2739) are the shared files `git/window.py` leaves out of the comparison.
`executorRoot`, `run`, `publish` and `workItemType` (`load_release_stages`) feed
`cq git release status`, which turns the stages of `/quenching-git release` on.
`afterDeploy` (`load_after_deploy`, spec 3306) declares what runs once a release or a hotfix is
deployed; `git/after_deploy.py` reads it from the commit on the primary.
`blockVulnerabilityFrom` (spec 3063) is the severity from which `cq toolchain outdated` stops a
release, and `uncheckedExceptions` (spec 3160) names the dependencies that could not be checked
and are let through, each with its reason. All are
`project` keys, read from the repository document alone and never from the user or local layer: the
commands run code of the target, and the calendar is the target's delivery process. Each reader
judges its own keys only.

Molded on `proof/config.py:_cost`: every value of the wrong shape and every unknown sub-key of
`testCost` is a refusal (`sp-selective-config-invalid`, exit 2), so a typo never reads back as an
honest declaration.
"""
from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from typing import Any

from quenching.common.config import (CONFIG_FILE, DEFAULT_PROVIDER, UNREADABLE, config_name,
                                     find_repo_root, hidden_config, repeated_key,
                                     repository_document, something_at)
from quenching.common.io import loads_noting_duplicates, read_text
from quenching.common.output import printable
from quenching.specs.iterations import _day

CODE_INVALID = "sp-selective-config-invalid"
TEST_COST_KEYS = ("threshold", "currency", "estimate", "actual", "timeoutSeconds")
CADENCE_KEYS = ("days", "anchor")
WINDOW_COMMANDS = ("open", "close")
WINDOW_KEYS = (*WINDOW_COMMANDS, "ignore")
DEFAULT_TIMEOUT_SECONDS = 600
AFTER_DEPLOY_KEYS = ("confirm", "steps", "specSteps", "runner", "results", "timeoutSeconds")
STEP_COMMANDS = ("preview", "apply")
DELIVERIES = ("release", "hotfix")
RUNNERS = ("flow", "pipeline")
STEP_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
# From the least to the most serious, in the words of the GitHub advisories.
SEVERITIES = ("low", "moderate", "high", "critical")
_POLICY = "blockVulnerabilityFrom"
_EXCEPTIONS = "uncheckedExceptions"
EXCEPTION_KEYS = ("dependency", "reason")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
# `{id}` alone: `${id}` is the shell's and `{{id}}` another template's
_PLACEHOLDER = re.compile(r"(?<!\$)(?!(?<=\{)\{id\}\})\{id\}")


def _refusal(message: str) -> tuple[None, dict]:
    return None, {"code": CODE_INVALID, "exit": 2, "config": CONFIG_FILE, "message": message}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _days(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _command(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def resolve_test_cost(raw: Any) -> tuple[dict | None, dict]:
    """`(testCost, {})` resolved with its defaults, `(None, {})` when undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return _refusal("`specs.release.testCost` must be an object when declared")
    unknown = sorted(set(raw) - set(TEST_COST_KEYS))
    if unknown:
        return _refusal(f"`specs.release.testCost.{unknown[0]}` is not a key of the test-cost "
                        f"contract ({', '.join(TEST_COST_KEYS)})")
    threshold = raw.get("threshold")
    if not _number(threshold) or threshold < 0:
        return _refusal("`specs.release.testCost.threshold` must be a number ≥ 0")
    currency = raw.get("currency")
    if not isinstance(currency, str) or not _CURRENCY.match(currency):
        return _refusal("`specs.release.testCost.currency` must be a 3-letter code (`BRL`)")
    if not _command(raw.get("estimate")):
        return _refusal("`specs.release.testCost.estimate` must be a non-empty command")
    actual = raw.get("actual")
    if actual is not None and not _command(actual):
        return _refusal("`specs.release.testCost.actual` must be a non-empty command when "
                        "declared")
    timeout = raw.get("timeoutSeconds", DEFAULT_TIMEOUT_SECONDS)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1:
        return _refusal("`specs.release.testCost.timeoutSeconds` must be an integer ≥ 1")
    return {"threshold": threshold, "currency": currency, "estimate": raw["estimate"].strip(),
            "actual": actual.strip() if actual is not None else None,
            "timeoutSeconds": timeout}, {}


def resolve_test_index(raw: Any) -> tuple[str | None, dict]:
    """`(pattern, {})` for a path carrying `{id}`, `(None, {})` when undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, str) or "{id}" not in raw or not raw.strip():
        return _refusal("`specs.release.testIndex` must be a repository-relative path carrying "
                        "`{id}`")
    return raw.strip(), {}


def resolve_max_age(raw: Any) -> tuple[int | None, dict]:
    """`(days, {})`, `(None, {})` when undeclared (no alert), else a refusal."""
    if raw is None or _days(raw):
        return raw, {}
    return _refusal("`specs.release.maxAgeDays` must be an integer ≥ 1")


def resolve_cadence(raw: Any) -> tuple[dict | None, dict]:
    """`({days, anchor}, {})`, `(None, {})` when undeclared (no reminder), else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict) or set(raw) != set(CADENCE_KEYS):
        return _refusal("`specs.release.cadence` must be an object with exactly `days` and "
                        "`anchor`")
    if not _days(raw["days"]):
        return _refusal("`specs.release.cadence.days` must be an integer ≥ 1")
    anchor = _day(raw["anchor"])
    if anchor is None:
        return _refusal("`specs.release.cadence.anchor` must be a real YYYY-MM-DD date")
    return {"days": raw["days"], "anchor": anchor}, {}


def resolve_window(raw: Any) -> tuple[dict | None, dict]:
    """`({open, close, ignore}, {})` with None for an undeclared command and `[]` for undeclared
    globs, `(None, {})` when the block is undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return _refusal("`specs.release.window` must be an object when declared")
    unknown = sorted(set(raw) - set(WINDOW_KEYS))
    if unknown:
        return _refusal(f"`specs.release.window.{unknown[0]}` is not a key of the window "
                        f"({', '.join(WINDOW_KEYS)})")
    for key in WINDOW_COMMANDS:
        if key in raw and not _command(raw[key]):
            return _refusal(f"`specs.release.window.{key}` must be a non-empty command")
    ignore = raw.get("ignore", [])
    if not isinstance(ignore, list) or not all(map(_command, ignore)):
        return _refusal("`specs.release.window.ignore` must be a list of non-empty globs")
    return {**{key: raw[key].strip() if key in raw else None for key in WINDOW_COMMANDS},
            "ignore": [glob.strip() for glob in ignore]}, {}


def release_commands(declared: dict[str, str | None],
                     release: str | None) -> tuple[dict[str, str | None], dict[str, str]]:
    """`(ready, templates)` of the commands a release announces. A bare `{id}` (neither `${id}`
    nor `{{id}}`) becomes `release`, only when that is digits; otherwise a command carrying it is
    None in `ready` and goes to `templates` as declared, so it is never read as ready to run."""
    known = release if release and re.fullmatch(r"[0-9]+", release) else None
    ready, templates = dict(declared), {}
    for key, command in declared.items():
        if command and _PLACEHOLDER.search(command):
            ready[key] = _PLACEHOLDER.sub(known, command) if known else None
            if not known:
                templates[key] = command
    return ready, templates


def resolve_steps(raw: Any, where: str, *, commands: bool,
                  scoped: bool = False) -> tuple[list[dict] | None, dict]:
    """The steps of a list, `{name, preview, apply}` each, or a refusal naming `where`. With
    `commands` off (a pipeline runs them) the two commands may be absent; `scoped` accepts `on`, the
    deliveries a step of the target covers."""
    if not isinstance(raw, list):
        return _refusal(f"{where} must be a list of steps")
    allowed = ("name", *STEP_COMMANDS, *(("on",) if scoped else ()))
    steps: list[dict] = []
    for index, entry in enumerate(raw):
        at = f"{where}[{index}]"
        if not isinstance(entry, dict) or set(entry) - set(allowed):
            return _refusal(f"{at} must be an object with {', '.join(allowed)} alone")
        name = entry.get("name")
        if not isinstance(name, str) or not STEP_NAME.fullmatch(name):
            return _refusal(f"{at} needs a `name` of lower-case letters, digits and hyphens")
        if any(step["name"] == name for step in steps):
            return _refusal(f"{at} repeats the name `{name}`")
        for key in STEP_COMMANDS:
            if (commands or key in entry) and not _command(entry.get(key)):
                return _refusal(f"{at} needs a non-empty `{key}` command")
        step = {"name": name, **{key: entry[key].strip() if key in entry else None
                                 for key in STEP_COMMANDS}}
        if scoped:
            on = entry.get("on", list(DELIVERIES))
            if not isinstance(on, list) or not on or any(one not in DELIVERIES for one in on):
                return _refusal(f"{at} takes in `on` a list of {' and '.join(DELIVERIES)}")
            step["on"] = on
        steps.append(step)
    return steps, {}


def resolve_after_deploy(raw: Any) -> tuple[dict | None, dict]:
    """`specs.release.afterDeploy` with its defaults, `(None, {})` when undeclared, else a refusal."""
    where = "specs.release.afterDeploy"
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return _refusal(f"`{where}` must be an object when declared")
    unknown = sorted(set(raw) - set(AFTER_DEPLOY_KEYS))
    if unknown:
        return _refusal(f"`{where}.{unknown[0]}` is not a key of the steps after a deploy "
                        f"({', '.join(AFTER_DEPLOY_KEYS)})")
    if not _command(raw.get("confirm")):
        return _refusal(f"`{where}.confirm` must be a non-empty command: nothing runs before it says "
                        "the deploy is there")
    runner = raw.get("runner", RUNNERS[0])
    if runner not in RUNNERS:
        return _refusal(f"`{where}.runner` must be one of {', '.join(RUNNERS)}")
    results = raw.get("results")
    if (runner == "pipeline") != _command(results) or (results is not None and not _command(results)):
        return _refusal(f"`{where}.results` is the command that reads what the pipeline ran: "
                        "declare it with `runner: pipeline`, and only then")
    steps, error = resolve_steps(raw.get("steps", []), f"`{where}.steps`", commands=runner == "flow",
                                 scoped=True)
    if error:
        return None, error
    pattern, error = _path_with_id(raw.get("specSteps"), f"{where}.specSteps")
    if error:
        return None, error
    timeout = raw.get("timeoutSeconds", DEFAULT_TIMEOUT_SECONDS)
    if not _days(timeout):
        return _refusal(f"`{where}.timeoutSeconds` must be an integer ≥ 1")
    return {"confirm": raw["confirm"].strip(), "steps": steps, "specSteps": pattern, "runner": runner,
            "results": results.strip() if results else None, "timeoutSeconds": timeout}, {}


def resolve_executor_root(raw: Any) -> tuple[str | None, dict]:
    return _path_with_id(raw, "specs.release.executorRoot")


def _path_with_id(raw: Any, key: str) -> tuple[str | None, dict]:
    """`(path, {})` for a path inside the repository carrying `{id}`, else None or a refusal."""
    if raw is None:
        return None, {}
    path = raw.strip().replace("\\", "/") if isinstance(raw, str) else ""
    if "{id}" not in path or re.match(r"/|[A-Za-z]:", path) or ".." in path.split("/"):
        return _refusal(f"`{key}` must be a repository-relative path carrying `{{id}}`")
    return path, {}


def _release_block(root: str) -> tuple[dict | None, dict]:
    document, info, refusal = repository_document(root)
    if refusal:
        return None, refusal
    if info.get("unparseable"):   # read as undeclared, it would turn every key here off in silence
        return _refusal(f"{info['path']} cannot be read: {info['unparseable']}")
    if document is None and info.get("name") == DEFAULT_PROVIDER:
        if hidden := hidden_config(find_repo_root(root)):
            return _refusal(f"{hidden} cannot be read: {UNREADABLE}")
    twice = [key for key in info.get("duplicateKeys") or []
             if key == "specs" or re.match(r"specs\.release(?![^.\[])", key)]
    if twice:   # the reader keeps the last one, which may be the one without the policy
        return _refusal(f"`{twice[0]}` is declared twice in {info['path']}")
    specs = (document or {}).get("specs", {})
    if not isinstance(specs, dict):
        return _refusal("`specs` must be an object when declared")
    block = specs.get("release")
    if block is None:
        return {}, {}
    if not isinstance(block, dict):
        return _refusal("`specs.release` must be an object when declared")
    return block, {}


def load_release_window(root: str) -> tuple[dict | None, dict]:
    """The resolved `specs.release.window` of the repository document, or a refusal."""
    block, error = _release_block(root)
    return (None, error) if block is None else resolve_window(block.get("window"))


def load_after_deploy(root: str) -> tuple[dict | None, dict]:
    """The resolved `specs.release.afterDeploy` of the repository document, or a refusal."""
    block, error = _release_block(root)
    return (None, error) if block is None else resolve_after_deploy(block.get("afterDeploy"))


def load_release_test_config(root: str) -> tuple[dict | None, dict]:
    """The resolved `{testCost, testIndex}` of the repository document, or a refusal."""
    block, error = _release_block(root)
    if block is None:
        return None, error
    test_cost, error = resolve_test_cost(block.get("testCost"))
    if error:
        return None, error
    test_index, error = resolve_test_index(block.get("testIndex"))
    if error:
        return None, error
    return {"testCost": test_cost, "testIndex": test_index}, {}


def load_release_stages(root: str) -> tuple[dict | None, dict]:
    """What turns the stages of a release on and what they announce, of the repository document:
    `{testCost, testIndex, executorRoot, run, publish, workItemType}`, each None when undeclared,
    or a refusal."""
    config, error = load_release_test_config(root)
    if config is None:
        return None, error
    block, _error = _release_block(root)
    executor, error = resolve_executor_root(block.get("executorRoot"))
    if error:
        return None, error
    for key in ("run", "workItemType"):
        value = block.get(key)
        if value is not None and not _command(value):
            return _refusal(f"`specs.release.{key}` must be a non-empty string when declared")
        config[key] = value.strip() if value is not None else None
    publish = block.get("publish")
    if publish is not None and not isinstance(publish, bool):
        return _refusal("`specs.release.publish` must be true or false when declared")
    return {**config, "executorRoot": executor, "publish": publish}, {}


def _policy_like(document: dict) -> str | None:
    """The path of a null release block, or of a key that is the policy's or looks like it."""
    from quenching.config.schema import registry_leaves   # deferred: the registry is heavy to import
    for path, value in registry_leaves(document):
        if path == "specs.release" and value is None:
            return path
        for name in path.split("."):
            alike = SequenceMatcher(None, re.sub(r"[\W_]", "", name).lower(), _POLICY.lower())
            if alike.real_quick_ratio() >= 0.75 and alike.ratio() >= 0.75:
                return printable(path)
    return None


def _lost_policy(root: str) -> str | None:
    """Why a policy that reads as undeclared was declared, or emptied, all the same."""
    document, info, _refusal = repository_document(root)
    if found := _policy_like(document or {}):
        if found == "specs.release":
            return f"`{found}` is null, which is not the same as absent; remove it, or declare the block"
        return f"`{found}` is read by nothing; the key is `specs.release.{_POLICY}`"
    home = os.path.join(find_repo_root(root), CONFIG_FILE)
    if info["name"] != DEFAULT_PROVIDER or info["path"] == home or not something_at(home):
        return None
    # The legacy file is the one read, and it hides whatever the home declares.
    unread = f"is not read while {config_name(info['path'])} exists; join the two files"
    try:
        hidden, twice = loads_noting_duplicates(read_text(home) or "")
    except ValueError:
        hidden, twice = None, None
    if not isinstance(hidden, dict):
        return f"{home} cannot be read, and {unread}"
    found = repeated_key(twice, f"specs.release.{_POLICY}") or _policy_like(hidden)
    return f"`{found}` is declared in {home}, which {unread}" if found else None


def load_vulnerability_policy(root: str) -> tuple[str | None, dict]:
    """The severity from which a known vulnerability stops a release, None when undeclared (nothing
    stops it), or a refusal. Declared and unreadable, null included, is never undeclared."""
    block, error = _release_block(root)
    if block is None:
        return None, error
    if _POLICY not in block:
        lost = _lost_policy(root)
        return _refusal(lost) if lost else (None, {})
    if block[_POLICY] not in SEVERITIES:
        return _refusal(f"`specs.release.{_POLICY}` must be one of {', '.join(SEVERITIES)}")
    return block[_POLICY], {}


def load_unchecked_exceptions(root: str) -> tuple[list[dict] | None, dict]:
    """`specs.release.uncheckedExceptions` of the repository document, `[]` when undeclared, or a
    refusal."""
    block, error = _release_block(root)
    if block is None:
        return None, error
    raw = block.get(_EXCEPTIONS, [])
    if not isinstance(raw, list):
        return _refusal(f"`specs.release.{_EXCEPTIONS}` must be a list when declared")
    for index, entry in enumerate(raw):
        where = f"`specs.release.{_EXCEPTIONS}[{index}]`"
        if not isinstance(entry, dict) or set(entry) - set(EXCEPTION_KEYS):
            return _refusal(f"{where} must be an object with `dependency` and `reason` alone")
        for key in EXCEPTION_KEYS:
            if not _command(entry.get(key)):
                return _refusal(f"{where} needs a non-empty `{key}`")
    return [{key: entry[key].strip() for key in EXCEPTION_KEYS} for entry in raw], {}


def load_release_calendar(root: str) -> tuple[dict | None, dict]:
    """The resolved `{maxAgeDays, cadence}` of the repository document, each None when
    undeclared, or a refusal."""
    block, error = _release_block(root)
    if block is None:
        return None, error
    max_age, error = resolve_max_age(block.get("maxAgeDays"))
    if error:
        return None, error
    cadence, error = resolve_cadence(block.get("cadence"))
    if error:
        return None, error
    return {"maxAgeDays": max_age, "cadence": cadence}, {}
