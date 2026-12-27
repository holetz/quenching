"""`cq toolchain outdated`: the newer versions and the known vulnerabilities of what a repository
depends on (spec 3063). It reports; only the target's own policy makes it answer exit 1."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from quenching.common.ecosystems import ACTIONS, NPM, UV, Declared, declared
from quenching.specs.selective import (SEVERITIES, load_unchecked_exceptions,
                                       load_vulnerability_policy)
from quenching.toolchain.sources import UNKNOWN, Answer, actions_answer, npm_answer, uv_answer

# A version younger than this may still be withdrawn, or turn out to be an attack.
WAIT_DAYS = 7
POLICY_KEY = "specs.release.blockVulnerabilityFrom"
EXCEPTIONS_KEY = "specs.release.uncheckedExceptions"
COMMAND = "cq toolchain outdated"
_READERS = {UV: uv_answer, NPM: npm_answer}


def _ask(root: Path, ecosystem: str, item: Declared, cutoff: str) -> Answer:
    answer = Answer()
    exact = item.exact
    if ecosystem not in (*_READERS, ACTIONS):
        why = "this check reads uv, npm and GitHub Actions only"
        answer.reasons.append(why)
        for path in (*exact, *item.loose):
            answer.skip(path, [path], why)
        return answer
    if ecosystem == ACTIONS:
        for entry in item.loose:
            path, _, use = entry.partition(": ")
            answer.skip(path, [use.partition("@")[0]], "pinned by tag or branch, not by SHA")
    else:
        for path in item.loose:
            answer.skip(path, [path], "declared without a lock")
    if not exact:
        answer.reasons.append("no action is pinned by SHA" if ecosystem == ACTIONS
                              else "declared without a lock")
    elif ecosystem == ACTIONS:
        answer.add(actions_answer(root, exact, cutoff))
    else:
        for lock in exact:
            answer.add(_READERS[ecosystem](root, lock, cutoff))
    return answer


def _blocks(row: dict[str, Any], policy: str) -> bool:
    """An unknown severity blocks too: nothing shows it is below the declared one."""
    return (row["severity"] == UNKNOWN
            or SEVERITIES.index(row["severity"]) >= SEVERITIES.index(policy))


def _except(unchecked: list[dict], exceptions: list[dict]) -> tuple[list[dict], dict]:
    """What is still unchecked, and which exceptions answered for the rest. It reads `unchecked`
    alone, so no exception reaches a vulnerability that was found."""
    reasons = {item["dependency"]: item["reason"] for item in exceptions}
    left, used = [], []
    for entry in unchecked:
        used += [{"dependency": name, "reason": reasons[name], "ecosystem": entry["ecosystem"],
                  "source": entry["source"], "unchecked": entry["reason"]}
                 for name in entry["dependencies"] if name in reasons]
        if names := [name for name in entry["dependencies"] if name not in reasons]:
            left.append({**entry, "dependencies": names})
    matched = {row["dependency"] for row in used}
    return left, {"used": used,
                  "unused": [item for item in exceptions if item["dependency"] not in matched]}


def check(root: str, now: datetime | None = None) -> tuple[dict[str, Any] | None, dict]:
    """The payload, or a refusal of the declared policy."""
    policy, refusal = load_vulnerability_policy(root)
    if refusal:
        return None, refusal
    exceptions: list[dict] = []
    if policy:   # without it nothing stops, so there is nothing to except
        declared_exceptions, refusal = load_unchecked_exceptions(root)
        if declared_exceptions is None:
            return None, refusal
        exceptions = declared_exceptions
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=WAIT_DAYS)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    rows = []
    unchecked = []
    for name, item in declared(root).items():
        answer = _ask(Path(root), name, item, cutoff)
        unchecked += [{"ecosystem": name, **entry} for entry in answer.unchecked]
        rows.append({
            "ecosystem": name,
            "state": "not-measured" if answer.reasons else "measured",
            "reasons": list(dict.fromkeys(answer.reasons)),
            "sources": item.exact,
            "notCompared": [*item.loose, *answer.not_compared],
            "updates": answer.updates,
            "vulnerabilities": answer.vulnerabilities,
        })
    blocking = [f"{row['name']} {row['current']}: {row['id']}" for part in rows
                for row in part["vulnerabilities"] if policy and _blocks(row, policy)]
    unchecked, excepted = _except(unchecked, exceptions)
    return {"ok": not (blocking or policy and unchecked), "root": root, "waitDays": WAIT_DAYS, "publishedBefore": cutoff,
            "policy": {"key": POLICY_KEY, "from": policy}, "blocking": blocking,
            "unchecked": unchecked, "exceptions": excepted, "ecosystems": rows}, {}


def _place(row: dict[str, Any], part: dict[str, Any]) -> str:
    """Which lock a row is about, where the ecosystem has more than one."""
    return f" [{row['path']}]" if "path" in row and len(part["sources"]) > 1 else ""


def _unused(payload: dict[str, Any]) -> list[str]:
    return [f"exception that matches nothing: {row['dependency']} — {row['reason']}"
            for row in payload["exceptions"]["unused"]]


def human(payload: dict[str, Any]) -> str:
    if not payload["ecosystems"]:
        return "\n".join(["toolchain outdated — no dependency ecosystem is declared",
                          *_unused(payload)])
    lines = [f"toolchain outdated — versions published before {payload['publishedBefore']} "
             f"({payload['waitDays']}-day wait)"]
    for part in payload["ecosystems"]:
        lines.append(f"{part['ecosystem']}: {part['state']}; {len(part['updates'])} update(s), "
                     f"{len(part['vulnerabilities'])} vulnerability(ies)")
        lines += [f"  not measured: {reason}" for reason in part["reasons"]]
        lines += [f"  {row['level']:<5} {row['name']} {row['current']} -> {row['target']}"
                  f"{_place(row, part)}"
                  for row in part["updates"]]
        lines += [f"  {row['severity']:<8} {row['name']} {row['current']} {row['id']} "
                  f"(fixed in {row['fixedIn'] or 'no known version'})"
                  f"{_place(row, part)}"
                  for row in part["vulnerabilities"]]
        lines += [f"  not compared: {item}" for item in part["notCompared"]]
    if payload["blocking"]:
        lines.append(f"BLOCKED by {payload['policy']['key']}: {payload['policy']['from']} — "
                     f"{len(payload['blocking'])} vulnerability(ies)")
    if payload["policy"]["from"] and payload["unchecked"]:
        lines.append(f"BLOCKED by {payload['policy']['key']}: {payload['policy']['from']} — "
                     "not checked for vulnerabilities:")
        lines += [f"  {entry['ecosystem']} {name} [{entry['source']}]: {entry['reason']}"
                  for entry in payload["unchecked"] for name in entry["dependencies"]]
        lines.append(f"  to check: fix the reason, then run `{COMMAND}` again; what cannot be checked "
                     f"is declared, with a reason, in {EXCEPTIONS_KEY}")
    lines += [f"exception used: {row['dependency']} [{row['source']}], not checked: "
              f"{row['unchecked']} — {row['reason']}" for row in payload["exceptions"]["used"]]
    lines += _unused(payload)
    return "\n".join(lines)
