"""Static C3 findings over the delivery workflow inventory."""
from __future__ import annotations

import re
import shlex

from quenching.common.config import CONFIG_FILE
from quenching.common.front import register_checks
from quenching.delivery.model import DeliveryInventory, Finding, Workflow


_BANDS = {
    "delivery-trigger-unreachable": "Structural",
    "delivery-stage-unreachable": "Structural",
    "delivery-checkout-missing": "Structural",
    "delivery-setup-missing": "Structural",
    "delivery-runtime-drift": "Structural",
    "delivery-release-unreachable": "Structural",
    "delivery-provider-policy": "Judgement",
    "delivery-environment-policy": "Judgement",
    "delivery-publish-scope": "Judgement",
    "delivery-permission-policy": "Judgement",
}


def _finding(code: str, message: str, path: str, *, severity: str | None = None) -> Finding:
    band = _BANDS[code]
    return Finding(code, severity or ("warning" if band == "Judgement" else "error"), message,
                   path=path, band=band)


_RUNTIME_COMMANDS = frozenset({
    "python", "python3", "pip", "pip3", "uv", "uvx", "pytest", "poetry", "ruff", "mypy",
    "node", "npm", "npx", "yarn", "pnpm", "bun", "ruby", "bundle", "gem", "java", "mvn",
    "gradle", "go", "cargo", "rustc", "dotnet",
})


def _logical(commands: tuple[str, ...]) -> list[str]:
    """Join the lines a trailing backslash continues, so one command is one string."""
    joined: list[str] = []
    carry = ""
    for command in commands:
        text = carry + command.strip()
        carry = text[:-1].rstrip() + " " if text.endswith("\\") else ""
        if not carry:
            joined.append(text)
    if carry:
        joined.append(carry)
    return joined


def _split(command: str) -> list[str]:
    """Split on ``&&``, ``||``, ``;`` and ``|`` outside quotes."""
    parts: list[str] = []
    current: list[str] = []
    quote = ""
    index = 0
    while index < len(command):
        char = command[index]
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in ";|&" and (char != "&" or command[index + 1:index + 2] == "&"):
            parts.append("".join(current))
            current = []
            index += 2 if command[index + 1:index + 2] == char else 1
            continue
        current.append(char)
        index += 1
    parts.append("".join(current))
    return parts


def _parts(commands: tuple[str, ...]) -> list[str]:
    return [part for command in _logical(commands) for part in _split(command)]


def _runtime_words(commands: tuple[str, ...]) -> list[list[str]]:
    """The words of every command part whose first word is a language runtime or its package tool."""
    found: list[list[str]] = []
    for part in _parts(commands):
        words = [word for word in part.split() if not re.match(r"^\w+=", word)]
        if words and words[0].rsplit("/", 1)[-1] in _RUNTIME_COMMANDS:
            found.append(words)
    return found


def _needs_runtime(commands: tuple[str, ...]) -> bool:
    return bool(_runtime_words(commands))


def _only_python_scripts(commands: tuple[str, ...]) -> bool:
    """True when every runtime command is ``python``/``python3`` running a ``.py`` file."""
    runtime = _runtime_words(commands)
    return bool(runtime) and all(
        words[0].rsplit("/", 1)[-1] in ("python", "python3") and len(words) > 1
        and words[1].strip("'\"").endswith(".py") for words in runtime)


_GH_REDIRECTS = re.compile(r"\d*>\s*/dev/null|\d*>&\d")


def _gh_is_repo_independent(command: str, downloads: tuple[str, ...]) -> bool:
    """True only for a ``gh`` command that names its repository and reads no file of this one.

    A file argument must sit under a directory an ``actions/download-artifact`` step filled;
    anything this parser cannot place (a substitution, a redirect, an unknown value) reads the repo.
    """
    command = _GH_REDIRECTS.sub(" ", command)
    if any(mark in command for mark in ("$(", "`", "<", ">")):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or words[0] != "gh":
        return False

    def downloaded(word: str) -> bool:
        return any(word == d or word.startswith(d + "/") for d in downloads)

    named = after_flag = skip = False
    positionals = 0
    for word in words[1:]:
        if skip:
            skip = False
        elif word in ("--repo", "-R"):
            named = skip = True
            after_flag = False
        elif word.startswith("--repo="):
            named = True
            after_flag = False
        elif word.startswith("-"):
            if re.search(r"file|input|^-F$", word):
                return False
            after_flag = True
        elif after_flag:
            after_flag = False
            free_text = bool(re.search(r"\s", word))
            if not (free_text or re.fullmatch(r"\$\w+|\d+", word) or downloaded(word)):
                return False
        else:
            positionals += 1
            if positionals > 3 and not downloaded(word):
                return False
    return named


def _reads_repo(commands: tuple[str, ...], downloads: tuple[str, ...]) -> bool:
    """False only when every command is provably independent of the checked-out repository."""
    return not all(_gh_is_repo_independent(part, downloads) for part in _parts(commands) if part.strip())


def _reachable(workflow: Workflow) -> set[str]:
    jobs = {job.name: job for job in workflow.job_details}
    reachable: set[str] = set()
    changed = True
    while changed:
        changed = False
        for job in jobs.values():
            if not job.active or job.name in reachable:
                continue
            if all(need in reachable for need in job.needs):
                reachable.add(job.name)
                changed = True
    return reachable


def _workflow_findings(workflow: Workflow) -> list[Finding]:
    findings: list[Finding] = []
    jobs = {job.name: job for job in workflow.job_details}
    reachable = _reachable(workflow)

    if not workflow.triggers or not workflow.jobs:
        findings.append(_finding(
            "delivery-trigger-unreachable",
            "workflow does not expose a trigger-to-job path",
            workflow.path,
        ))

    for job in workflow.job_details:
        missing = sorted(set(job.needs) - set(jobs))
        if missing or (job.active and job.needs and job.name not in reachable):
            dependency = ", ".join(missing or job.needs)
            findings.append(_finding(
                "delivery-stage-unreachable",
                f"job `{job.name}` cannot reach its declared predecessor(s): {dependency}",
                workflow.path,
            ))
        if not job.active and job.release:
            findings.append(_finding(
                "delivery-release-unreachable",
                f"release job `{job.name}` is disabled by its condition",
                workflow.path,
            ))
        if job.active and job.commands and not job.checkout and (
                _reads_repo(job.commands, job.downloads)
                or any(action.startswith("./") for action in job.actions)):
            findings.append(_finding(
                "delivery-checkout-missing",
                f"job `{job.name}` runs commands without checkout provenance",
                workflow.path,
            ))
        if job.active and _needs_runtime(job.commands) and not job.setup:
            findings.append(_finding(
                "delivery-setup-missing",
                f"job `{job.name}` runs commands without setup provenance",
                workflow.path,
                severity="warning" if _only_python_scripts(job.commands) else None,
            ))

    for job in workflow.job_details:
        if job.release and job.name not in reachable:
            findings.append(_finding(
                "delivery-release-unreachable",
                f"release job `{job.name}` is not reachable from the workflow root",
                workflow.path,
            ))

    scalar_values: dict[str, set[str]] = {}
    matrix_values: dict[str, set[str]] = {}
    for job in workflow.job_details:
        for declaration in job.runtimes:
            language, _, value = declaration.partition(":")
            if value.startswith("matrix:"):
                matrix_values.setdefault(language, set()).add(value[len("matrix:"):])
            else:
                scalar_values.setdefault(language, set()).add(value)
    for language, values in sorted(scalar_values.items()):
        # A matrix axis is deliberate multi-version coverage; a scalar disagrees only with
        # another scalar or with a version the matrix does not cover.
        covered = matrix_values.get(language, set())
        if len(values) > 1 or (covered and not values <= covered):
            rendered = ", ".join(f"{language}={value}" for value in sorted(values | covered))
            findings.append(_finding(
                "delivery-runtime-drift",
                f"workflow runtime declarations disagree: {rendered}",
                workflow.path,
            ))

    return findings


def check_provider_policy(inventory: DeliveryInventory) -> list[Finding]:
    providers = {workflow.provider for workflow in inventory.workflows}
    if not providers:
        return [_finding(
            "delivery-provider-policy",
            "delivery is applicable but no recognized provider-equivalent workflow is measured",
            CONFIG_FILE,
        )]
    if inventory.applicability.provider == "multiple" or len(providers) > 1:
        return [_finding(
            "delivery-provider-policy",
            "multiple delivery providers are present; the target owner must choose the policy",
            next(iter(inventory.workflows)).path,
        )]
    return []


_READ_ONLY_LEVELS = frozenset({"read", "none"})
_READ_ONLY_INLINE = frozenset({"read-all", "{}"})


def _elevated_permissions(grants: tuple[str, ...]) -> tuple[str, ...]:
    """Return the grants above read; a level static reading cannot prove read-only counts."""
    return tuple(grant for grant in grants
                 if grant not in _READ_ONLY_INLINE
                 and grant.partition(":")[2] not in _READ_ONLY_LEVELS)


def check_judgement_policy(inventory: DeliveryInventory) -> list[Finding]:
    findings: list[Finding] = []
    for workflow in inventory.workflows:
        for job in workflow.job_details:
            if job.environment:
                findings.append(_finding(
                    "delivery-environment-policy",
                    f"job `{job.name}` declares environment `{job.environment}`",
                    workflow.path,
                ))
            if elevated := _elevated_permissions(job.permission_grants):
                findings.append(_finding(
                    "delivery-permission-policy",
                    f"job `{job.name}` declares permissions above read "
                    f"({', '.join(elevated)}) requiring security review",
                    workflow.path,
                ))
            if job.release and any(
                    any(word in command.lower() for word in ("publish", "upload", "push", "release"))
                    for command in job.commands):
                findings.append(_finding(
                    "delivery-publish-scope",
                    f"release job `{job.name}` exposes a publish command whose scope is owner-decided",
                    workflow.path,
                ))
        if elevated := _elevated_permissions(workflow.permission_grants):
            findings.append(_finding(
                "delivery-permission-policy",
                f"workflow permissions above read ({', '.join(elevated)}) "
                "require the read-only security audit",
                workflow.path,
            ))
    return findings


def run_checks(inventory: DeliveryInventory) -> list[Finding]:
    return CHECK_REGISTRY.run(inventory)


def check_workflows(inventory: DeliveryInventory) -> list[Finding]:
    return [finding for workflow in inventory.workflows
            for finding in _workflow_findings(workflow)]


CHECK_REGISTRY = register_checks(
    ("provider-policy", check_provider_policy),
    ("workflows", check_workflows),
    ("judgement-policy", check_judgement_policy),
)
