"""Upgrade actions: what a release asks of a repository that deploys it.

Three things live here, all without running anything: the format of the action files the payload
ships (`assets/upgrades/<spec>-<slug>.json`), the pending list a target keeps (ids only, under
`upgradePending` in its deploy manifest) and the selection that decides which actions a deploy
asks about. Running the checks is `quenching.deploy.upgrade`'s.

The list is in the manifest because that file is tracked: a list of its own was ignored by a target
that ignores dotfiles, so it stayed in the worktree the deploy ran in.

The instructions and the commands of an action come from the payload alone. The target's file
holds ids, so nothing read from it is ever an instruction: an id the payload does not ship is
reported as an id, and a value that is not shaped like one is counted and not repeated."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import NamedTuple

from quenching.common.deploy import MANIFEST, dumps_hash_manifest, read_manifest
from quenching.common.git import _git_run
from quenching.common.io import write_text

# Where an earlier version kept the list: read still, and moved to the manifest by the next write.
PENDING_LIST = ".agents/.quenching-upgrade.json"
MANIFEST_KEY = "upgradePending"
# In the git directory of the clone: the ids its main checkout settled.
SETTLED_RECORD = "quenching-upgrade.json"
ACTIONS_DIR = "assets/upgrades"
NEXT = "next"
RUNNERS = ("command", "agent", "person")
REQUIRED = ("version", "title", "runner", "applies", "done")
OPTIONAL = ("run", "do", "replaces")
ID = re.compile(r"(?=.{3,80}\Z)([0-9]+)(?:-[a-z0-9]+)+")
VERSION_SHAPE = re.compile(r"([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})")
# A `run` line never accepts a loss or forces its way: a refusal leaves the action pending.
FORBIDDEN_RUN = ("--force", "--allow", "--accept", "--discard", "--yes")
# What a settled check says of one action.
DONE, NOT_APPLICABLE, YES, UNKNOWN = "done", "not-applicable", "yes", "unknown"


class PayloadError(ValueError):
    """A shipped action file that does not hold the format."""


class StateError(ValueError):
    """The target's pending file cannot be read."""


class Action(NamedTuple):
    id: str
    version: str
    title: str
    runner: str
    applies: dict
    done: dict
    run: tuple[str, ...]
    do: tuple[str, ...]
    replaces: tuple[str, ...]


def version_key(version: str) -> tuple:
    """Orders `X.Y.Z` numerically, and `next` after every number."""
    if version == NEXT:
        return (1,)
    found = VERSION_SHAPE.fullmatch(version)
    return (0, *map(int, found.groups()))


def order_key(action: Action) -> tuple:
    return (version_key(action.version), int(ID.fullmatch(action.id)[1]), action.id)


def _line(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _words(value) -> bool:
    return isinstance(value, list) and bool(value) and all(_line(word) for word in value)


def _check(value) -> bool:
    return (isinstance(value, dict) and set(value) == {"cq", "yes"} and _words(value["cq"])
            and type(value["yes"]) is int and value["yes"] in (0, 1))


def parse(action_id: str, document) -> Action:
    """One action from its parsed file; `PayloadError` names the first thing wrong."""
    def bad(why: str):
        raise PayloadError(f"upgrade action {action_id}: {why}")

    if not ID.fullmatch(action_id):
        raise PayloadError("an upgrade action file is named <spec>-<slug>.json, in lower case")
    if not isinstance(document, dict):
        bad("the file is not a JSON object")
    unknown = sorted(set(document) - {*REQUIRED, *OPTIONAL})
    if unknown:
        bad(f"unknown key(s): {', '.join(unknown)}")
    missing = [key for key in REQUIRED if key not in document]
    if missing:
        bad(f"missing key(s): {', '.join(missing)}")
    version, runner = document["version"], document["runner"]
    if not (isinstance(version, str) and (version == NEXT or VERSION_SHAPE.fullmatch(version))):
        bad("`version` is X.Y.Z or `next`")
    if not _line(document["title"]):
        bad("`title` is one line")
    if runner not in RUNNERS:
        bad(f"`runner` is one of {', '.join(RUNNERS)}")
    for key in ("applies", "done"):
        if not _check(document[key]):
            bad(f"`{key}` is {{\"cq\": [words], \"yes\": 0 or 1}}")
    needs, refuses = ("run", "do") if runner == "command" else ("do", "run")
    if not _words(document.get(needs)):
        bad(f"`runner: {runner}` needs `{needs}`, a list of lines")
    if refuses in document:
        bad(f"`runner: {runner}` takes no `{refuses}`")
    forced = [word for word in document.get("run", []) if word.startswith(FORBIDDEN_RUN)]
    if forced:
        bad(f"`run` carries no flag that accepts a loss or forces: {', '.join(forced)}")
    replaces = document.get("replaces", [])
    if not (isinstance(replaces, list) and all(isinstance(item, str) for item in replaces)):
        bad("`replaces` is a list of ids")
    return Action(action_id, version, document["title"], runner, document["applies"],
                  document["done"], tuple(document.get("run", ())), tuple(document.get("do", ())),
                  tuple(replaces))


def replaced_by(actions: dict[str, Action], action_id: str) -> set[str]:
    """Every id `action_id` replaces, through the whole chain."""
    found: set[str] = set()
    todo = list(actions[action_id].replaces)
    while todo:
        current = todo.pop()
        if current not in found:
            found.add(current)
            todo.extend(actions[current].replaces)
    return found


def load(root: Path) -> dict[str, Action]:
    """The actions of the payload at `root`; an absent folder ships none."""
    actions: dict[str, Action] = {}
    for path in sorted((Path(root) / ACTIONS_DIR).glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            raise PayloadError(f"upgrade action {path.stem}: cannot be read: {exc}") from exc
        actions[path.stem] = parse(path.stem, document)
    for action in actions.values():
        for older in action.replaces:
            if older not in actions:
                raise PayloadError(f"upgrade action {action.id}: replaces an id the payload "
                                   f"does not ship: {older!r}")
            if version_key(actions[older].version) > version_key(action.version):
                raise PayloadError(f"upgrade action {action.id}: replaces a newer version, {older}")
    for action in actions.values():
        if action.id in replaced_by(actions, action.id):
            raise PayloadError(f"upgrade action {action.id}: replaces itself through a cycle")
    return actions


class Pending(NamedTuple):
    ids: tuple[str, ...] = ()
    ignored: int = 0  # values that are not ids: counted, never repeated


def read_pending(target: Path, versioned: bool = True) -> Pending:
    """What is pending in the target: the manifest's ids and those of the old list, less the ones
    this clone settled. `StateError` when a file that is there cannot be read. `versioned=False`
    leaves the manifest out, for a deploy that already read it as no manifest."""
    values = _old_list(Path(target))
    if versioned:
        manifest = read_manifest(str(target))
        if manifest is None and os.path.lexists(Path(target) / MANIFEST):
            raise StateError(f"{MANIFEST} is not readable JSON")
        recorded = (manifest or {}).get(MANIFEST_KEY, [])
        values = [*values, *(recorded if isinstance(recorded, list) else [recorded])]
    ids = {value for value in values if _is_id(value)}
    ignored = sum(not _is_id(value) for value in values)
    return Pending(tuple(sorted(ids - settled(target) if ids else ids)), ignored)


def _is_id(value) -> bool:
    return isinstance(value, str) and bool(ID.fullmatch(value))


def _old_list(target: Path) -> list:
    path = target / PENDING_LIST
    if not os.path.lexists(path):
        return []
    if path.is_symlink() or not path.is_file():
        raise StateError(f"{PENDING_LIST} is not a regular file")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise StateError(f"{PENDING_LIST} is not readable JSON") from exc
    if not (isinstance(document, dict) and document.get("schemaVersion") == 1
            and isinstance(document.get("pending"), list)):
        raise StateError(f'{PENDING_LIST} is not {{"schemaVersion": 1, "pending": [ids]}}')
    return document["pending"]


def _clone(target: Path) -> tuple[Path, str, bool] | None:
    """`(record, key, main)`: the clone's settled record, the target's place in it, and whether the
    target is in the main checkout. `None` where git does not answer."""
    code, out, _err = _git_run(str(target), "rev-parse", "--git-dir", "--git-common-dir",
                               "--show-prefix", raw=True)
    lines = out.split("\n")
    if code != 0 or len(lines) < 3:
        return None
    own, common = (os.path.realpath(os.path.join(target, line)) for line in lines[:2])
    return Path(common) / SETTLED_RECORD, lines[2] or ".", own == common


def _settled_record(path: Path) -> dict:
    """An absent or unreadable record settles nothing: more is asked, nothing is hidden."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    found = document.get("settled") if isinstance(document, dict) else None
    return {key: [value for value in values if _is_id(value)]
            for key, values in found.items() if isinstance(values, list)} \
        if isinstance(found, dict) else {}


def settled(target: Path) -> set[str]:
    """The ids the main checkout of this clone settled, which no worktree of it asks again."""
    clone = _clone(target)
    return set(_settled_record(clone[0]).get(clone[1], ())) if clone else set()


def settle_ids(target: Path, ids: list[str], keep: list[str]) -> None:
    """Take `ids` out of what is pending, leaving `keep`.

    In the main checkout the clone's record takes them, so clearing a notice never dirties a
    protected branch. In a linked worktree the manifest does: what a branch did may never be
    merged, and there the edit travels with it."""
    clone = _clone(target)
    if clone and clone[2]:
        if ids:
            record = _settled_record(clone[0])
            record[clone[1]] = sorted({*record.get(clone[1], ()), *ids})
            write_text(str(clone[0]), json.dumps({"schemaVersion": 1, "settled": record},
                                                 indent=2) + "\n")
        return
    manifest = read_manifest(str(target))
    if manifest is None or MANIFEST_KEY not in manifest:
        return
    record_pending(manifest, keep)
    write_text(str(Path(target) / MANIFEST), dumps_hash_manifest(manifest))


def record_pending(manifest: dict, ids) -> None:
    """Put `ids` in the manifest document, and no key when there is none."""
    manifest.pop(MANIFEST_KEY, None)
    if ids:
        manifest[MANIFEST_KEY] = sorted(set(ids))


def pending_text(ids) -> str:
    return json.dumps({"schemaVersion": 1, "pending": sorted(set(ids))}, indent=2) + "\n"


def candidates(actions: dict[str, Action], installed: str | None, new: str,
               pending=(), settled=()) -> list[str]:
    """The ids a deploy asks about, going from `installed` to `new`.

    No installed version is a fresh install, which is asked nothing. A version of another shape
    asks about every action, and the checks decide. A newer one adds nothing to what was pending.
    One of `settled` is never asked again."""
    if installed is None:
        return []
    kept = {action_id for action_id in pending if action_id in actions}
    if not VERSION_SHAPE.fullmatch(installed):
        kept.update(actions)
    elif version_key(installed) <= version_key(new):
        kept.update(
            action.id for action in actions.values()
            if action.version == NEXT
            or version_key(installed) < version_key(action.version) <= version_key(new))
    return sorted(kept - set(settled), key=lambda action_id: order_key(actions[action_id]))


def settle(actions: dict[str, Action], answers: dict[str, str]) -> list[str]:
    """The ids still pending, in order, from one answer per candidate.

    A candidate that is done, applicable or unknown hides every action it replaces; one that does
    not apply replaces nothing."""
    hidden: set[str] = set()
    for action_id, answer in answers.items():
        if answer != NOT_APPLICABLE:
            hidden |= replaced_by(actions, action_id)
    return sorted((action_id for action_id, answer in answers.items()
                   if answer in (YES, UNKNOWN) and action_id not in hidden),
                  key=lambda action_id: order_key(actions[action_id]))
