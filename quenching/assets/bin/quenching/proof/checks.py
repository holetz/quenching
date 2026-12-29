"""The static shape-and-gate checks for the proof front.

Each function consumes the frozen inventory model and returns findings without opening a second
interpretation of the target. The checks deliberately grade declarations and structure only; the
suite itself runs only through `cq proof run`, never from a check.
"""
from __future__ import annotations

import configparser
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

from quenching.config import ci as ci_config
from quenching.ops.config import load_ops_config
from quenching.common.front import register_checks
from quenching.ops.inventory import build_inventory as build_ops_inventory
from quenching.proof.ci import runs_declared
from quenching.proof.inventory import _toml, has_manifest_file, manifest_languages
from quenching.proof.model import Finding, ProofInventory, References
from quenching.proof.ratchet import _coverage_candidates, measured_percentages, read_coverage
from quenching.proof.readme import ReadmeError, read_readme, readme_path, render_readme_document


def _error(code: str, message: str, *, path: str | None = None,
           layer: str | None = None) -> Finding:
    return Finding(code, "error", message, path=path, layer=layer)


def check_unlayered(inventory: ProofInventory) -> list[Finding]:
    return [_error("pf-unlayered", "test module is not inside a declared layer",
                    path=item.path)
            for item in inventory.test_modules if item.layer is None]


def check_unmarked(inventory: ProofInventory) -> list[Finding]:
    if inventory.runner != "pytest":
        return []
    findings: list[Finding] = []
    registered = set(inventory.gate.markers)
    if inventory.test_modules and not inventory.gate.strict_markers:
        findings.append(_error("pf-unmarked", "pytest strict markers are not enabled",
                               path=inventory.gate.path))
    for item in inventory.test_modules:
        if item.layer and item.marker != item.layer:
            findings.append(_error("pf-unmarked", "derived marker disagrees with its layer",
                                   path=item.path, layer=item.layer))
        if item.marker and item.marker not in registered:
            findings.append(_error("pf-unmarked", f"derived marker `{item.marker}` is not registered",
                                   path=item.path, layer=item.layer))
    return findings


def check_loose_fixture(inventory: ProofInventory) -> list[Finding]:
    locations: dict[tuple[str, str], list[str]] = {}
    for fixture in inventory.fixtures:
        if not fixture.library:
            for definition in fixture.definitions:
                locations.setdefault((fixture.name, definition), []).append(fixture.path)
    findings: list[Finding] = []
    for (name, _), paths in sorted(locations.items()):
        if len(paths) > 1:
            findings.append(_error("pf-loose-fixture",
                                   f"fixture `{name}` is copied across {len(paths)} test modules",
                                   path=paths[0]))
    return findings


def check_fat_conftest(inventory: ProofInventory) -> list[Finding]:
    findings: list[Finding] = []
    for item in inventory.conftests:
        if not item.library and item.fixture_names:
            findings.append(_error("pf-fat-conftest",
                                   "root conftest defines domain fixtures; move them to fixtures/",
                                   path=item.path))
    return findings


def check_unmeasured_surface(inventory: ProofInventory) -> list[Finding]:
    measured = {item.rstrip("/").split("/")[0] for item in inventory.measured_roots}
    excluded = {item.rstrip("/").split("/")[0] for item in inventory.exclusions}
    return [_error("pf-unmeasured-surface",
                   f"source surface `{surface}` is not in measuredRoots or proofExclusions",
                   path=surface)
            for surface in inventory.source_surfaces
            if surface not in measured and surface not in excluded]


def _floor_undeclared(inventory: ProofInventory) -> bool:
    return bool(inventory.measured_roots) and not (
        inventory.gate.coverage_floor is not None or inventory.gate.ratchet_exists)


def _ratchet_artifacts(inventory: ProofInventory) -> list:
    return _coverage_candidates({"repoRoot": inventory.repo_root,
                                 "proofRoot": inventory.proof_root})


def _floor_out_of_reach(inventory: ProofInventory) -> bool:
    """No Python at all and no coverage artifact: the ratchet has nothing it could ever read."""
    if inventory.runner != "other" or not has_manifest_file(inventory.repo_root):
        return False
    return (not any(os.path.lexists(path) for path in _ratchet_artifacts(inventory))
            and inventory.python_free)


def check_no_floor(inventory: ProofInventory) -> list[Finding]:
    if not _floor_undeclared(inventory) or _floor_out_of_reach(inventory):
        return []
    return [_error("pf-no-floor", "measured roots have no coverage floor or ratchet file",
                   path=inventory.gate.ratchet_path)]


def check_stop_first(inventory: ProofInventory) -> list[Finding]:
    return [_error("pf-stop-first", "pytest addopts stops after the first failure",
                   path=inventory.gate.path)
            for option in inventory.gate.addopts if option.startswith("--maxfail")]


def check_empty_layer(inventory: ProofInventory) -> list[Finding]:
    if inventory.runner == "other":
        return []
    present = {item.layer for item in inventory.test_modules if item.layer}
    return [_error("pf-empty-layer", "required layer has no collected test module",
                   path=item.path, layer=item.name)
            for item in inventory.layers if item.required and item.name not in present]


def check_no_ci(inventory: ProofInventory) -> list[Finding]:
    """An error only with no CI definition at all. With definitions and no recognised command the
    front cannot tell, and `conditional_status` says so."""
    if inventory.ci:
        return []
    return [_error("pf-no-ci", "no CI definition invokes the proof gate")]


# What every hosted runner carries: a skip on the absence of one of these never happens there.
HOSTED_TOOLS = frozenset({"az", "bash", "curl", "docker", "gh", "git", "jq", "node", "npm",
                          "python", "python3", "sh"})


def check_skip_tool(inventory: ProofInventory) -> list[Finding]:
    """A required-layer test that skips without a tool no CI file names: a green pipeline may
    hold a check that never ran. The tree shows the naming, not the run."""
    if inventory.runner != "pytest" or not inventory.ci:
        return []
    required = {item.name for item in inventory.layers if item.required}
    skipped: dict[str, list[tuple[str, str]]] = {}
    for module in inventory.test_modules:
        if module.layer in required:
            for tool, test in module.tool_skips:
                skipped.setdefault(tool, []).append((module.path, test))
    # A conftest that asks for the tool may be what fails in CI without it.
    asked = {tool for item in inventory.conftests for tool in item.probes}
    findings: list[Finding] = []
    for tool, tests in sorted(skipped.items()):
        word = re.compile(rf"(?<!\w){re.escape(tool)}(?!\w)")
        if "*" in asked or tool in HOSTED_TOOLS | asked or any(word.search(item.text) for item in inventory.ci):
            continue
        findings.append(Finding("pf-skip-tool", "warning",
                                f"`{tool}`: {len(tests)} test(s) of a required layer skip when it "
                                "is absent, and no CI file names it", path=tests[0][0]))
    return findings


def _ops_root_module(repo_root: str, operations_root: str) -> str | None:
    relative = os.path.relpath(operations_root, repo_root)
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        return None
    parts = relative.replace(os.sep, "/").split("/")
    return ".".join(part for part in parts if part not in {"", "."}) or None


def check_order_unproven(inventory: ProofInventory) -> list[Finding]:
    if inventory.order_proof or any(
            item.randomizes_order for item in inventory.ci if item.runs_gate):
        return []
    return [_error("pf-order-unproven",
                   "no proof-gate invocation declares randomized test order; where no flag can be "
                   "read, declare how order is proven in `proof.orderProof`",
                   path=inventory.ci[0].path if inventory.ci else None)]


def check_untested_entrypoint(inventory: ProofInventory) -> list[Finding]:
    """Compare what the tests name with the ops inventory, or stay silent when ops is not configured."""
    if inventory.runner == "other":
        return []
    operations, err = build_ops_inventory(inventory.repo_root)
    if err:
        if err.get("code") == "op-config-missing":
            return []
        return [_error("pf-untested-entrypoint",
                       f"ops inventory could not be read: {err.get('message', 'unknown error')}")]
    assert operations is not None
    refs = inventory.references
    declared = _toml(Path(inventory.repo_root) / "pyproject.toml")
    prefixes = _package_prefixes(inventory.repo_root, operations.root, declared)
    root_module = _ops_root_module(inventory.repo_root, operations.root)
    if root_module:
        prefixes.add(root_module)
    consoles: dict[str, set[str]] = {}
    for name, target in _table(declared, "project", "scripts").items():
        consoles.setdefault(str(target).split(":", 1)[0], set()).add(name)
    words = {word for text in refs.strings for word in re.findall(r"\w+", text)}
    relative_root = os.path.relpath(operations.root, inventory.repo_root).replace(os.sep, "/")
    basenames = Counter(entry.path.rsplit("/", 1)[-1] for entry in operations.entry_points)
    findings: list[Finding] = []
    untold: list[str] = []
    for entry in operations.entry_points:
        if not entry.module:
            continue
        modules = {entry.module} | {f"{prefix}.{entry.module}" for prefix in prefixes}
        if any(name == module or name.startswith(module + ".")
               for module in modules for name in refs.names):
            continue
        if _spelled(entry.path, relative_root, modules, consoles, basenames, refs):
            continue
        stem = entry.module.rsplit(".", 1)[-1]
        if any(text == stem or text.endswith("." + stem) and " " not in text for text in refs.loaded):
            continue
        if refs.computed or stem in words:
            untold.append(entry.path)
            continue
        findings.append(_error("pf-untested-entrypoint",
                               f"operations entry point `{entry.module}` is not imported by a test",
                               path=entry.path))
    if untold:
        why = ("the tests import modules by a computed name, which may reach them" if refs.computed
               else "their name is only mentioned in a string of the tests")
        findings.append(Finding(
            "pf-untested-entrypoint", "warning",
            f"{len(untold)} operations entry point(s) cannot be told tested or not, since {why}: "
            f"{', '.join(sorted(untold))}"))
    return findings


def _table(data: object, *keys: str) -> dict:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def _package_prefixes(repo_root: str, operations_root: str, declared: dict) -> set[str]:
    """What a module of the operations tree is called under each package root the project declares."""
    roots: list[object] = [_table(declared, "tool", "setuptools", "package-dir").get("")]
    for value in (_table(declared, "tool", "setuptools", "packages", "find").get("where"),
                  _table(declared, "tool", "pytest", "ini_options").get("pythonpath")):
        roots += value.split() if isinstance(value, str) else value if isinstance(value, list) else []
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read(os.path.join(repo_root, "pytest.ini"), encoding="utf-8")
        roots += ini.get("pytest", "pythonpath", fallback="").split()
    except (configparser.Error, UnicodeDecodeError):
        pass
    prefixes = set()
    for root in roots:
        if isinstance(root, str):
            prefix = _ops_root_module(os.path.join(repo_root, root), operations_root)
            if prefix:
                prefixes.add(prefix)
    return prefixes


def _spelled(path: str, relative_root: str, modules: set[str], consoles: dict[str, set[str]],
             basenames: Counter, refs: References) -> bool:
    """A string of the tests names the module, its file or its console script."""
    base = path.rsplit("/", 1)[-1]
    dotted = {module for module in modules if "." in module}
    if any(text in dotted or text.split(":", 1)[0] in dotted for text in refs.strings):
        return True
    if any(consoles.get(module, set()) & refs.strings for module in modules):
        return True
    if base == "__init__.py":
        return False
    files = {f"{relative_root}/{path}"} | ({path} if "/" in path else set())
    if basenames[base] == 1:
        files.add(base)
    return any(text == name or text.endswith("/" + name)
               for name in files for text in refs.strings)


COST_REQUIRED = ("tempRoot", "workers", "scopes.task", "scopes.close", "scopes.ci")


def _cost_missing(inventory: ProofInventory) -> list[str]:
    """Name the keys the cost contract still needs, in the order the contract reads them."""
    cost = inventory.cost
    if cost is None:
        return list(COST_REQUIRED)
    missing: list[str] = []
    if cost.temp_root is None:
        missing.append("tempRoot")
    if cost.workers is None:
        missing.append("workers")
    for name in ("task", "close", "ci"):
        if name not in cost.scopes:
            missing.append(f"scopes.{name}")
    return missing


# What a CI file writes before the command on its line.
_CI_KEY = re.compile(r"^(?:-\s+)?(?:(?:run|script|bash|command):\s*)?")


def check_cost_undeclared(inventory: ProofInventory) -> list[Finding]:
    """Ask a target that declared layers what a run costs, like the generated README check; and any
    target whose merge may rest on the local gate which command that gate is."""
    missing = _cost_missing(inventory)
    if not inventory.layers:
        missing = [key for key in missing if key == "scopes.ci"
                   and ci_config.read(inventory.repo_root)[0] != ci_config.DEFAULTS["enforce"]]
    if not missing:
        return []
    message = f"the cost contract is undeclared; missing: {', '.join(missing)}"
    if not inventory.layers:
        message += "; `shared.ci.enforce` lets a merge rest on the record of `cq proof run ci`, which has no command"
    if "scopes.ci" in missing:
        runs = next((item.command for item in inventory.ci if item.runs_gate), "")
        if command := _CI_KEY.sub("", runs.split(" | ")[0]):
            message += f"; the CI runs `{command}`, a candidate for `scopes.ci`"
    return [_error("pf-cost-undeclared", message, path=inventory.config_path)]


def check_temp_shared(inventory: ProofInventory) -> list[Finding]:
    cost = inventory.cost
    if cost is None or cost.temp_root != "system":
        return []
    return [_error("pf-temp-shared",
                   "`cost.tempRoot` is `system`: every run writes the machine's disk",
                   path=inventory.config_path)]


def check_scope_wide(inventory: ProofInventory) -> list[Finding]:
    cost = inventory.cost
    if cost is None:
        return []
    close = cost.scopes.get("close")
    ci = cost.scopes.get("ci")
    if not close or not ci or close != ci:
        return []
    return [_error("pf-scope-wide",
                   "the close scope is the CI scope: every local run pays the whole suite",
                   path=inventory.config_path)]


# Where a task scope names its target: `<word>` or `{word}`, one name with no space or comma inside
# and no `$` before it. The OpenCode guard's `SLOT` is the same rule.
_TARGET_SLOT = re.compile(r"(?<!\$)(?:<[\w.-]+>|\{[\w.-]+\})")


def check_task_wide(inventory: ProofInventory) -> list[Finding]:
    cost = inventory.cost
    if cost is None:
        return []
    task = cost.scopes.get("task")
    close = cost.scopes.get("close")
    if not task:
        return []
    if task == close:
        message = "the task scope is the close scope: every task pays the close's selection"
    elif not _TARGET_SLOT.search(unicodedata.normalize("NFC", task)):
        message = ("the task scope has no slot for the target, such as `<path>`: every task runs the "
                   "same command, whatever it touched")
    else:
        return []
    return [_error("pf-task-wide", message, path=inventory.config_path)]


def check_readme_stale(inventory: ProofInventory) -> list[Finding]:
    """Check the generated README only when the target declares layers to describe."""
    if not inventory.layers:
        return []
    path = readme_path(inventory)
    relative = str(path.relative_to(inventory.repo_root)).replace("\\", "/")
    try:
        current = read_readme(path)
        if current == render_readme_document(current, inventory):
            return []
    except ReadmeError as exc:
        return [_error("pf-readme-invalid", str(exc), path=relative)]
    return [_error("pf-readme-stale", "generated proof README is absent or stale",
                   path=relative)]


def _floor_note(inventory: ProofInventory) -> str:
    """Why no run here measures the floor; empty when `cq proof ratchet` reads an artifact."""
    if not inventory.measured_roots:
        return ""
    coverage, err = read_coverage({"repoRoot": inventory.repo_root,
                                   "proofRoot": inventory.proof_root})
    if coverage:
        _, err = measured_percentages(coverage["payload"],
                                      [{"relative": root} for root in inventory.measured_roots])
    if not err:
        return ""
    declared = ("so no run here measures the floor; a floor file is taken as declared, "
                "not as met")
    if err["code"] != "pf-coverage-missing":
        path = os.path.relpath(coverage["path"] if coverage else err["path"], inventory.repo_root)
        return (f"undetermined — `cq proof ratchet` refuses `{path}` ({err['message']}), "
                f"{declared}")
    if _floor_undeclared(inventory) and _floor_out_of_reach(inventory):
        floor_file = os.path.relpath(inventory.gate.ratchet_path, inventory.repo_root)
        return ("undetermined — no Python and no coverage artifact were found, and `cq proof "
                "ratchet` reads only coverage.py output, so no floor is required here. A floor "
                f"measured by another tool is declared in `{floor_file}` as "
                '`{"floors": {"<measured root>": <percent>}}`; it is taken as declared, not '
                "as met")
    return f"undetermined — `cq proof ratchet` reads only coverage.py output, {declared}"


def conditional_status(inventory: ProofInventory) -> dict[str, str]:
    """State, once per code, what did not run or could not be told, and why."""
    result: dict[str, str] = {}
    _, err = load_ops_config(inventory.repo_root)
    if err.get("code") == "op-config-missing":
        result["pf-untested-entrypoint"] = "not-applicable — ops is not configured"
    if inventory.runner == "unittest":
        result["pf-unmarked"] = "not-applicable — the tests are unittest, with no pytest markers"
        result["pf-skip-tool"] = "not-applicable — only pytest skips are read"
    if inventory.runner == "other":
        reason = ("not-applicable — no Python test under the proof root, and the root holds "
                  "another language's manifest")
        for code in ("pf-empty-layer", "pf-skip-tool", "pf-unmarked", "pf-untested-entrypoint"):
            result[code] = reason
        floor_note = _floor_note(inventory)
        if floor_note:
            result["pf-no-floor"] = floor_note
        languages = manifest_languages(inventory.repo_root)
        declared = inventory.cost.scopes.get("ci") if inventory.cost else None
        gates = [item.command for item in inventory.ci if item.runs_gate]
        if len(languages) > 1 and gates and not any(runs_declared(line, declared)
                                                    for line in gates):
            result["pf-no-ci"] = (
                f"undetermined — the root holds manifests of {', '.join(languages)}, and which "
                "suite the CI runs could not be told; declaring the `ci` scope settles it")
    if inventory.ci and not any(item.runs_gate for item in inventory.ci):
        known = "known test runner" if inventory.runner == "other" else "Python test runner"
        result["pf-no-ci"] = (
            f"undetermined — could not tell: no line of the {len(inventory.ci)} CI definition(s) "
            f"runs the declared `ci` scope or a {known}")
        if any(item.other_language for item in inventory.ci):
            result["pf-no-ci"] += "; another runner was seen and does not count"
    return result


CHECK_REGISTRY = register_checks(
    ("unlayered", check_unlayered),
    ("unmarked", check_unmarked),
    ("loose-fixture", check_loose_fixture),
    ("fat-conftest", check_fat_conftest),
    ("unmeasured-surface", check_unmeasured_surface),
    ("no-floor", check_no_floor),
    ("stop-first", check_stop_first),
    ("empty-layer", check_empty_layer),
    ("no-ci", check_no_ci),
    ("order-unproven", check_order_unproven),
    ("untested-entrypoint", check_untested_entrypoint),
    ("cost-undeclared", check_cost_undeclared),
    ("temp-shared", check_temp_shared),
    ("scope-wide", check_scope_wide),
    ("task-wide", check_task_wide),
    ("readme-stale", check_readme_stale),
    ("skip-tool", check_skip_tool),
)


def run_checks(inventory: ProofInventory) -> list[Finding]:
    findings = CHECK_REGISTRY.run(inventory)
    return sorted(findings, key=lambda item: (item.code, item.path or "", item.message))
