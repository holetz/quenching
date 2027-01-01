"""Select the tests a change reaches, with the whole suite as the safe answer.

The task loop runs a `verify:` for every task, several times per spec, in several worktrees at
once — the load this spec exists to remove. This module narrows that run to the tests a diff can
break. It follows SAFRA's `scripts/toolchain/afetados.py`: a table maps each source surface to the
tests that cover it, each test's direct imports are read from the AST to catch cross-module use, and
the diff is the merge base plus the working tree plus untracked files.
The import graph inside the shipped package is also followed transitively: a test that reaches a
changed module through another one is selected too, and so is a test whose literals name a changed
shipped `.py` (or a directory above it), because it reads the source as text and imports nothing.

**Any doubt runs the whole suite.** That is a decision, never an error: a global file, a path no
rule covers, a rule pointing at a test that no longer exists, an unresolvable base, a source change
that selected nothing. A selector that guesses is worse than no selector, because a green run would
mean less than it says.

The heavy layer (`integration`, applied by `scripts.toolchain.layers`) is not this module's
business: the runner decides whether to keep it.

Usage::

    python -m scripts.toolchain.affected --base origin/main --json
    python -m scripts.toolchain.affected quenching/assets/bin/quenching/git/audit.py
"""

from __future__ import annotations

import argparse
import ast
import collections
import dataclasses
import functools
import gc
import json
import pathlib
import re
import subprocess
import sys
from collections.abc import Callable, Iterator

TESTS_DIR = "quenching/tests"
BIN_DIR = "quenching/assets/bin"
GLOBAL = (
    "pyproject.toml",
    "uv.lock",
    ".coverage-floor.json",
    "quenching/assets/modules.json",
    "quenching/assets/bin/quenching/common/",
    # Reference prose is read by tests through `cq components read`; no import names it, so the
    # safe answer is the whole suite.
    "quenching/references/",
    "scripts/verify_repo.sh",
    "scripts/toolchain/",
    # The repository's own declaration, read by tests from the checkout; a change to it alone once
    # broke `test_git_azure_merge`, and the rest of `.agents/` is a generated mirror.
    ".agents/quenching.json",
)
IRRELEVANT = (
    ".agents/",
    ".claude/",
    ".opencode/",
    ".quenching/",
    "experiments/",
    "design-system/",
)


# The spec lifecycle schema and the module that reads it: a change of the first reaches every test
# a change of the second does, through the import graph.
SCHEMA = "quenching/assets/specs/schema.json"
READ_BY = {SCHEMA: BIN_DIR + "/quenching/specs/schema.py"}


@dataclasses.dataclass(frozen=True)
class Rule:
    """One source surface and the tests that cover it; a `*` in a test name is a glob stem."""

    prefixes: tuple[str, ...]
    tests: tuple[str, ...]
    suffix: str = ""


# The table is deliberately generous: an extra test costs seconds, a missing one costs a green that
# lied. Every entry names real files, and `select` fails open when one of them stops existing.
SPECS_TESTS = ("test_specs_*", "test_spec_runner_wait", "test_handoff_command", "test_orchestrator_*",
               "test_autopilot_*", "test_golden")
RULES: tuple[Rule, ...] = (
    Rule(("quenching/assets/bin/quenching/git/",),
         ("test_git", "test_git_*", "test_identity_*", "test_orchestrator_*", "test_spec_runner_wait")),
    Rule(("quenching/assets/bin/quenching/specs/",), SPECS_TESTS),
    # Beyond the reader's import graph: tests seen opening the schema through a subprocess, a server
    # or a copy of the plugin (traced by an audit hook, spec 3370).
    Rule((SCHEMA,),
         (*SPECS_TESTS, "test_portal_*", "test_quenching_mcp*", "test_toolchain_portal_round*",
          "test_toolchain_layers", "test_git_recipes", "test_git_conventions_test_required",
          "test_align_contract", "test_functional_checks_isolation", "test_hook_adopt_worktree",
          "test_legacy_names", "test_moved_slots", "test_opencode_scouts_live",
          "test_public_readiness", "test_run_evals", "test_wheel_guard_plugin")),
    Rule(("quenching/assets/bin/quenching/components/",),
         ("test_components*", "test_commands_catalog", "test_router_descriptions",
          "test_readme_surface", "test_surface_listings")),
    Rule(("quenching/assets/bin/quenching/knowledge/",),
         ("test_knowledge*", "test_frontmatter*", "test_surface_listings")),
    Rule(("quenching/assets/bin/quenching/proof/",),
         ("test_proof", "test_worker_budget_estimate")),
    Rule(("quenching/assets/bin/quenching/deploy/",),
         ("test_deploy*", "test_install_profiles", "test_opensource_controls")),
    Rule(("quenching/assets/bin/quenching/security/",),
         ("test_security", "test_leak_*", "test_public_readiness", "test_opensource_*")),
    Rule(("quenching/assets/bin/quenching/ops/",), ("test_ops", "test_delivery")),
    Rule(("quenching/assets/bin/quenching/delivery/",), ("test_delivery",)),
    Rule(("quenching/assets/bin/quenching/design/",), ("test_design",)),
    Rule(("quenching/assets/bin/quenching/opensource/",), ("test_opensource_*",)),
    Rule(("quenching/assets/bin/quenching/toolchain/",), ("test_toolchain*",)),
    Rule(("quenching/assets/bin/quenching/portal/",), ("test_portal_*", "test_quenching_mcp*")),
    Rule(("quenching/assets/portal/",), ("test_portal_*", "test_specs_task_marker_readers")),
    Rule(("quenching/assets/bin/quenching/mcp/",), ("test_quenching_mcp*", "test_specs_mcp")),
    Rule(("quenching/assets/bin/quenching/session/",),
         ("test_session*", "test_context_distribution", "test_autopilot_*")),
    Rule(("quenching/assets/bin/quenching/config/",),
         ("test_config_*", "test_user_config_layer", "test_owner_controls", "test_golden")),
    Rule(("quenching/assets/bin/quenching/controls/",), ("test_owner_controls",)),
    Rule(("quenching/skills/quenching-specs/",),
         ("test_specs_*", "test_autopilot_*", "test_handoff_command", "test_spec_runner_wait",
          "test_orchestrator_*", "test_deploy")),
    Rule(("quenching/skills/quenching-git/",), ("test_git*", "test_identity_*", "test_deploy")),
    Rule(("quenching/skills/quenching-knowledge/",),
         ("test_knowledge*", "test_frontmatter*", "test_sections", "test_front_mold",
          "test_study_material", "test_deploy")),
    Rule(("quenching/skills/quenching-components/",),
         ("test_components*", "test_commands_catalog", "test_router_descriptions",
          "test_surface_listings", "test_deploy")),
    Rule(("quenching/references/proof-align/",), ("test_proof",)),
    Rule(("quenching/references/ops-align/",), ("test_ops",)),
    Rule(("quenching/references/delivery-align/",), ("test_delivery",)),
    Rule(("quenching/references/design-align/",), ("test_design",)),
    Rule(("quenching/references/opensource-align/",), ("test_opensource_*",)),
    Rule(("quenching/references/security-align/",), ("test_security", "test_leak_*")),
    Rule(("quenching/references/toolchain-align/",), ("test_toolchain*",)),
    Rule(("quenching/references/knowledge-align/",), ("test_knowledge*", "test_front_mold", "test_align_contract")),
    Rule(("quenching/references/components-align/",), ("test_components*", "test_align_contract")),
    Rule(("quenching/skills/quenching-specs/references/handoff",), ("test_handoff_command",)),
    Rule(("quenching/skills/quenching-align/",), ("test_align_contract", "test_deploy")),
    Rule(("quenching/agents/",),
         ("test_components*", "test_opensource_controls", "test_public_readiness")),
    Rule(("quenching/assets/knowledge/",),
         ("test_knowledge*", "test_frontmatter*", "test_specs_assets", "test_surface_listings")),
    Rule(("quenching/assets/checks/",),
         ("test_verify_repo_functional", "test_functional_checks_isolation",
          "test_public_readiness", "test_opensource_controls")),
    Rule(("quenching/assets/hooks/",), ("test_hook_*", "test_deploy_settings")),
    Rule(("quenching/assets/templates/",), ("test_deploy*", "test_components*")),
    # The harness config files `cq deploy` writes at the repository root; one owner, one test set.
    # Rules are read before IRRELEVANT, so `.claude/settings.json` is covered while the rest of
    # `.claude/` stays a generated mirror.
    Rule(("opencode.json", ".mcp.json", ".claude/settings.json"),
         ("test_deploy*",)),
    Rule(("quenching/VERSION",),
         ("test_readme_surface", "test_deploy*", "test_specs_release", "test_opensource_controls",
          "test_public_readiness")),
    Rule(("AGENTS.md",), ("test_deploy", "test_components_migrate")),
    # The two tests that open the real changelog or a fragment; the leak gate and the citation
    # check run in every scope.
    Rule(("CHANGELOG.md", "changelog.d/"), ("test_study_material", "test_changelog_targets")),
    Rule(("docs/",), ("test_surface_listings",)),
    Rule((".github/",), ("test_proof", "test_public_readiness", "test_opensource_controls")),
    Rule(("scripts/",),
         ("test_toolchain_*", "test_verify_repo_functional", "test_opensource_controls",
          "test_suite")),
)

# Tests that scan a whole tree instead of importing the module a change touches, so neither a rule
# nor the import graph finds them; any change under the prefix adds them on top of its own rule.
SWEEPS: tuple[Rule, ...] = (
    Rule(("quenching/assets/bin/",),
         ("test_subprocess_text_encoding", "test_output", "test_suite", "test_config_file_named",
          "test_deploy_advice",
          # Its assertions read the real import graph, which any shipped module can change.
          "test_toolchain_affected_tree")),
    # The scan of suggested commands walks every shipped module and imports only a few of them.
    Rule(("quenching/assets/bin/", "quenching/assets/hooks/"), ("test_suggested_commands",)),
    # The import budget runs the CLI and limits what each verb loads, so no import of it names a
    # changed module.
    Rule((BIN_DIR + "/quenching/",), ("test_cq_import_budget",), suffix=".py"),
    # The guards of the test files read each one by path, and the selector, layer and shard tests
    # read the real test folder.
    Rule((TESTS_DIR + "/",),
         ("test_run_as_script", "test_no_global_sleep_patch", "test_suite",
          "test_toolchain_check_tmp", "test_toolchain_affected", "test_toolchain_affected_tree",
          "test_toolchain_layers", "test_toolchain_shard")),
)


@dataclasses.dataclass(frozen=True)
class Selection:
    """What to run, and why — `complete` means the answer is the whole suite."""

    base: str | None
    changed: tuple[str, ...]
    tests: tuple[str, ...]
    reasons: tuple[str, ...]
    complete: bool
    diff_unreadable: bool = False

    def as_json(self) -> dict:
        return {"base": self.base, "changed": list(self.changed), "tests": list(self.tests),
                "reasons": list(self.reasons), "complete": self.complete,
                "diffUnreadable": self.diff_unreadable}


def _run(root: pathlib.Path, *argv: str) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(["git", *argv], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="surrogateescape")
    except OSError as exc:
        return 127, "", str(exc)
    return proc.returncode, proc.stdout, proc.stderr


def _covers(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix if prefix.endswith("/") else prefix + "/")


def import_root() -> pathlib.Path:
    """The repository root, from this file's position."""
    return pathlib.Path(__file__).resolve().parents[2]


def merge_base(root: pathlib.Path, base: str) -> str:
    """The commit the diff is taken from, or raise :class:`ValueError`."""
    code, out, err = _run(root, "merge-base", base, "HEAD")
    if code != 0:
        raise ValueError(f"cannot resolve the merge base with {base}: {err.strip() or out.strip()}")
    return out.strip()


def changed_paths(root: pathlib.Path, base: str | None = None) -> tuple[str, ...]:
    """Tracked changes since the merge base, plus the working tree and untracked files."""
    code, inside, _ = _run(root, "rev-parse", "--is-inside-work-tree")
    if code != 0 or inside.strip() != "true":
        raise ValueError("not a git working tree")
    reference = merge_base(root, base) if base else None
    paths: set[str] = set()
    if reference:
        code, out, err = _run(root, "diff", "--name-only", "--no-renames", "-z", reference)
        if code != 0:
            raise ValueError(f"git diff failed: {err.strip()}")
        paths.update(out.split("\0"))
    for argv in (("diff", "--name-only", "--no-renames", "-z", "HEAD"),
                 ("ls-files", "--others", "--exclude-standard", "-z")):
        code, out, err = _run(root, *argv)
        if code != 0:
            raise ValueError(f"git {argv[0]} failed: {err.strip()}")
        paths.update(out.split("\0"))
    return tuple(sorted(path.replace("\\", "/") for path in paths if path))


def _module_of(path: str) -> str | None:
    """The dotted module a shipped Python file defines, or None outside the shipped package."""
    if not path.endswith(".py") or not path.startswith("quenching/assets/bin/"):
        return None
    parts = list(pathlib.PurePosixPath(path).relative_to("quenching/assets/bin").with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) or None


# What was derived from a test's tree, keyed by the derivation and the file CONTENT: every call reads
# the file again, so a changed one is a new entry. The trees themselves are not kept: hundreds of
# megabytes of them cost the process more to free on exit than parsing them had.
_FACTS: dict[tuple[Callable, str], frozenset[str]] = {}


class _TestUnreadable(Exception):
    """A test file cannot be read, so which prose it cites is unknown."""


class _Tests:
    """Every test module of one `select` call, each read once and parsed at most once."""

    def __init__(self, root: pathlib.Path) -> None:
        self.root = root
        self.paths = sorted((root / TESTS_DIR).glob("test_*.py"))
        self._texts: dict[pathlib.Path, str | Exception] = {}
        self._trees: dict[pathlib.Path, ast.AST | Exception] = {}

    def name(self, path: pathlib.Path) -> str:
        return str(path.relative_to(self.root)).replace("\\", "/")

    def text(self, path: pathlib.Path) -> str:
        if path not in self._texts:
            try:
                self._texts[path] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                self._texts[path] = exc
        text = self._texts[path]
        if isinstance(text, Exception):
            raise _TestUnreadable(f"{path.name} is unreadable: {text}") from text
        return text

    def tree(self, path: pathlib.Path) -> ast.AST:
        if path not in self._trees:
            try:
                self._trees[path] = ast.parse(self.text(path))
            except (_TestUnreadable, SyntaxError, ValueError) as exc:
                self._trees[path] = exc
        tree = self._trees[path]
        if isinstance(tree, _TestUnreadable):
            raise tree
        if isinstance(tree, Exception):
            raise _TestUnreadable(f"{path.name} is unreadable: {tree}") from tree
        return tree

    def fact(self, path: pathlib.Path, derive: Callable) -> frozenset[str]:
        """`derive(tree)` of `path`; only a content never seen by `derive` is parsed."""
        key = (derive, self.text(path))
        if key not in _FACTS:
            _FACTS[key] = derive(self.tree(path))
        return _FACTS[key]


_STATEMENT_BODIES = ("body", "orelse", "finalbody", "handlers", "cases")


def _statements(nodes: list[ast.AST]) -> Iterator[ast.AST]:
    """Every statement under `nodes`, nested bodies included; an import is never an expression."""
    pending = list(nodes)
    while pending:
        node = pending.pop()
        yield node
        for field in _STATEMENT_BODIES:
            pending.extend(getattr(node, field, ()))


def _imports_of(tree: ast.AST) -> frozenset[str]:
    names: set[str] = set()
    for node in _statements(getattr(tree, "body", [])):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return frozenset(names)


def _imports_module(imported: str, module: str) -> bool:
    return (imported == module or imported.startswith(module + ".")
            or module.startswith(imported + "."))


class _GraphUndecided(Exception):
    """The import graph cannot be trusted: a shipped module does not parse."""


def _shipped_modules(root: pathlib.Path) -> dict[str, pathlib.Path]:
    """Every dotted module the shipped package defines, with its file."""
    found: dict[str, pathlib.Path] = {}
    for path in sorted((root / BIN_DIR).rglob("*.py")):
        module = _module_of(str(path.relative_to(root)).replace("\\", "/"))
        if module:
            found[module] = path
    return found


def _edges_of(module: str, path: pathlib.Path, known: set[str]) -> set[str]:
    """The known modules `path` imports, absolute and relative, `from pkg import sub` included."""
    package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    try:
        targets = _import_targets(path.read_text(encoding="utf-8"), tuple(package))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError) as exc:
        raise _GraphUndecided(f"{path.name} does not parse: {exc}") from exc
    edges: set[str] = set()
    for target in targets:
        # `import a.b.c` runs a, a.b and a.b.c; each known one is a dependency.
        parts = target.split(".")
        edges.update(".".join(parts[:i]) for i in range(1, len(parts) + 1)
                     if ".".join(parts[:i]) in known)
    edges.discard(module)
    return edges


@functools.cache
def _import_targets(text: str, package: tuple[str, ...]) -> frozenset[str]:
    """Every dotted name the imports of `text`, written inside `package`, may load."""
    found: set[str] = set()
    for node in _statements(ast.parse(text).body):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                keep = len(package) - (node.level - 1)
                if keep < 0:
                    continue
                base = ".".join([*package[:keep], *(node.module.split(".") if node.module else [])])
            else:
                base = node.module or ""
            if not base:
                continue
            targets = [base, *(f"{base}.{alias.name}" for alias in node.names)]
        else:
            continue
        found.update(targets)
    return frozenset(found)


def _dependents(root: pathlib.Path, modules: set[str]) -> set[str]:
    """`modules` plus every shipped module that reaches one of them through imports."""
    known = _shipped_modules(root)
    # A deleted module has no file to read, and whoever still imports it depends on it.
    names = known.keys() | modules
    reverse: dict[str, set[str]] = {}
    for module, path in known.items():
        for target in _edges_of(module, path, names):
            reverse.setdefault(target, set()).add(module)
    closure = set(modules)
    pending = list(modules)
    while pending:
        for parent in reverse.get(pending.pop(), ()):
            if parent not in closure:
                closure.add(parent)
                pending.append(parent)
    return closure


def _tests_importing(tests: _Tests, modules: set[str]) -> set[str]:
    """Every test module whose direct imports reach one of `modules`; one that does not parse imports nothing."""
    if not modules:
        return set()
    found: set[str] = set()
    for path in tests.paths:
        try:
            imports = tests.fact(path, _imports_of)
        except _TestUnreadable:
            continue
        if any(_imports_module(imported, module) for imported in imports for module in modules):
            found.add(tests.name(path))
    return found


PROSE_DIRS = ("quenching/agents/", "quenching/skills/")


def _prose_needles(path: str) -> tuple[str, ...]:
    """The literals a test uses to read a prose file: its path, and its short names."""
    if not path.endswith(".md") or not path.startswith(PROSE_DIRS):
        return ()
    posix = pathlib.PurePosixPath(path)
    needles = [path, path[len("quenching/"):]]
    if path.startswith("quenching/agents/"):
        needles.append(posix.stem)
    elif "/references/" in path:
        relative = path.split("/references/", 1)[1]
        # The bare form is for a test that joins folder and name; the quotes keep prose out.
        needles.extend(["references/" + relative, f'"{relative}"', f"'{relative}'"])
    return tuple(needles)


def _tests_citing(tests: _Tests, needles: set[str]) -> set[str]:
    """Every test whose source text contains one of `needles`."""
    if not needles:
        return set()
    found: set[str] = set()
    for path in tests.paths:
        text = tests.text(path)
        if any(needle in text for needle in needles):
            found.add(tests.name(path))
    return found


SOURCE_ANCHOR = "assets/bin/"
_PATH_TOKEN = re.compile(r"[A-Za-z0-9_./-]+")


def _source_targets(path: str) -> tuple[str, ...]:
    """What a test may cite to read a shipped `.py` as text: the file, or a directory above it.

    Relative to `assets/bin/`; the package root alone is left out, because a test reading the
    whole tree is a sweep (`SWEEPS`), not a citation of this file.
    """
    if not path.endswith(".py") or not path.startswith(BIN_DIR + "/"):
        return ()
    parts = path[len(BIN_DIR) + 1:].split("/")
    return ("/".join(parts), *("/".join(parts[:end]) for end in range(2, len(parts))))


def _literal_chain(node: ast.AST) -> list[str | None]:
    """The segments of a `/` chain or one string; a non-literal operand is None."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return [*_literal_chain(node.left), *_literal_chain(node.right)]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return [None]


def _may_cite_source(text: str) -> bool:
    """False only for a text no literal of which can join into `assets/bin/`."""
    return "assets" in text and "bin" in text


def _source_citations(tree: ast.AST) -> frozenset[str]:
    """Every path under `assets/bin/` a test's literals name, as strings or `pathlib` chains."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.BinOp, ast.Constant)):
            continue
        chain = _literal_chain(node)
        joined = "/".join(segment.strip("/") if segment is not None else "\0" for segment in chain)
        for run in joined.split("\0"):
            start = run.find(SOURCE_ANCHOR)
            while start >= 0:
                match = _PATH_TOKEN.match(run, start + len(SOURCE_ANCHOR))
                if match:
                    found.add(match.group(0).rstrip("/."))
                start = run.find(SOURCE_ANCHOR, start + 1)
    return frozenset(found)


def _tests_citing_source(tests: _Tests, targets: set[str]) -> set[str]:
    """Every test whose literals name one of `targets` — a test that reads source as text.

    Every test is parsed, so one that does not parse still fails open; only the walk is skipped
    for a text that cannot cite.
    """
    if not targets:
        return set()
    found: set[str] = set()
    for path in tests.paths:
        tests.fact(path, _imports_of)     # raises for a test that does not parse
        if _may_cite_source(tests.text(path)) and tests.fact(path, _source_citations) & targets:
            found.add(tests.name(path))
    return found


CITED_TREES = ("docs/", "scripts/", ".github/")


def _is_cited_path(path: str) -> bool:
    """A path a test may read as text: a doc, a script or a workflow."""
    return path.startswith(CITED_TREES)


def _path_targets(path: str) -> tuple[str, ...]:
    """What a test may cite to read `path`: the file, or a directory above it.

    The tree root alone is left out: a test naming `docs/` as a whole is a sweep, which the rules
    already cover.
    """
    parts = path.split("/")
    return tuple("/".join(parts[:end]) for end in range(len(parts), 1, -1))


def _path_tokens(tree: ast.AST) -> frozenset[str]:
    """Every path-like token a module's literals name, as a string or a `pathlib` chain."""
    tokens: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.BinOp, ast.Constant)):
            continue
        chain = _literal_chain(node)
        joined = "/".join(segment.strip("/") if segment is not None else "\0" for segment in chain)
        for run in joined.split("\0"):
            tokens.update(token.lstrip("/").rstrip("/.") for token in _PATH_TOKEN.findall(run))
    return frozenset(tokens)


def _names_target(tokens: frozenset[str], targets: tuple[str, ...]) -> bool:
    return any(token == target or token.endswith("/" + target)
               for token in tokens for target in targets)


def _tests_citing_paths(tests: _Tests, wanted: dict[str, tuple[str, ...]]) -> set[str]:
    """Every test whose literals name a changed path, as a string or a `pathlib` chain.

    This only ADDS tests to the rule's selection; it never decides that nothing is selected. Every
    module is parsed, so one that does not parse still fails open; only the walk is skipped for a
    text that names no leaf of any target.
    """
    if not wanted:
        return set()
    leaves = {target.rsplit("/", 1)[-1] for targets in wanted.values() for target in targets}
    found: set[str] = set()
    for path in tests.paths:
        tests.fact(path, _imports_of)     # raises for a test that does not parse
        if not any(leaf in tests.text(path) for leaf in leaves):
            continue
        tokens = tests.fact(path, _path_tokens)
        if any(_names_target(tokens, targets) for targets in wanted.values()):
            found.add(tests.name(path))
    return found


_PATH_CALLS = frozenset({"Path", "PurePath", "PurePosixPath", "join", "joinpath"})


def _is_path_join(node: ast.AST) -> bool:
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Div)
    if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Name, ast.Attribute)):
        return False
    name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
    # `", ".join(names)` is text, not a path: `os.path.join` takes more than one argument.
    return name in _PATH_CALLS and (name != "join" or len(node.args) > 1)


def _operands(node: ast.AST) -> list[ast.AST]:
    """The parts a path join is made of, left to right."""
    if isinstance(node, ast.BinOp):
        return [node.left, node.right]
    attribute = isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath"
    return [*([node.func.value] if attribute else []), *node.args]


# What a name spelled: (names looked up meanwhile, which of them were already being resolved,
# the spellings). Only those names can change the answer, so it holds wherever they stand the same.
_Resolved = dict[str, list[tuple[frozenset[str], frozenset[str], list[list[str | None]]]]]


def _spellings(node: ast.AST, assigned: dict[str, list[ast.AST]], resolved: _Resolved,
               looked: set[str], seen: frozenset[str] = frozenset()) -> list[list[str | None]]:
    """What `node` may spell as segments, through the names the module assigns; None is unknown.

    `seen` holds the names being resolved above `node`, which a cycle does not enter again;
    `looked` collects every assigned name met. The answer may be a kept one: do not change it.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [[node.value]]
    if isinstance(node, ast.Name) and node.id in assigned:
        looked.add(node.id)
        if node.id in seen:
            return [[None]]
        for names, cut, kept in resolved.get(node.id, ()):
            if seen & names == cut:
                looked |= names
                return kept
        names = set()
        found = [spelling for value in assigned[node.id]
                 for spelling in _spellings(value, assigned, resolved, names, seen | {node.id})][:16]
        resolved.setdefault(node.id, []).append((frozenset(names), seen & names, found))
        looked |= names
        return found
    if _is_path_join(node):
        found = [[]]
        for operand in _operands(node):
            found = [head + tail for head in found
                     for tail in _spellings(operand, assigned, resolved, looked, seen)][:16]
        return found
    return [[None]]


# Fields that never hold a literal or a join: a name's context and the operator of an expression.
_LEAF_FIELDS = frozenset({"ctx", "op", "ops"})


def _assignments(tree: ast.AST) -> Iterator[ast.Assign]:
    """Every assignment in the order `ast.walk` meets them, which decides the spellings kept."""
    pending = collections.deque([tree])
    while pending:
        node = pending.popleft()
        if isinstance(node, ast.Assign):
            yield node
        for field in ("body", "handlers", "orelse", "finalbody", "cases"):
            child = getattr(node, field, None)
            if isinstance(child, list):
                pending.extend(child)


def _file_names(tree: ast.AST) -> frozenset[str]:
    """What a module's literals say about the files it names: after a folder that resolves, the
    folder and the name; where the folder does not resolve, the name alone."""
    assigned: dict[str, list[ast.AST]] = {}
    for node in _assignments(tree):
        for target in node.targets:
            if isinstance(target, ast.Name):
                assigned.setdefault(target.id, []).append(node.value)
    found: set[str] = set()
    resolved: _Resolved = {}
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        joined = _is_path_join(node)
        if joined or (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            for spelling in _spellings(node, assigned, resolved, set()):
                known: list[str] = []
                for segment in spelling:
                    known = [] if segment is None else [*known, segment.strip("/")]
                name = "/".join(part for part in known if part not in ("", "."))
                if _PATH_TOKEN.fullmatch(name):
                    found.add(name)
        if joined:
            # A literal the join consumed says no more than the join does.
            pending.extend(part for part in _operands(node) if not isinstance(part, ast.Constant))
            continue
        for field in node._fields:
            if field in _LEAF_FIELDS:
                continue
            child = getattr(node, field, None)
            if isinstance(child, list):
                pending.extend(item for item in child if isinstance(item, ast.AST))
            elif isinstance(child, ast.AST):
                pending.append(child)
    return frozenset(found)


def _tests_naming(tests: _Tests, paths: set[str]) -> set[str]:
    """Every test that names one of `paths` as a file: joined to its folder, or by its own name
    when the folder cannot be told."""
    if not paths:
        return set()
    leaves = {path.rsplit("/", 1)[-1] for path in paths}
    found: set[str] = set()
    for path in tests.paths:
        tests.fact(path, _imports_of)     # raises for a test that does not parse
        if not any(leaf in tests.text(path) for leaf in leaves):
            continue
        names = tests.fact(path, _file_names)
        if any(target == name or target.endswith("/" + name) for target in paths for name in names):
            found.add(tests.name(path))
    return found


def _rule_for(path: str) -> Rule | None:
    for rule in RULES:
        if any(_covers(path, prefix) for prefix in rule.prefixes):
            return rule
    return None


def _resolve_tests(root: pathlib.Path, stems: tuple[str, ...]) -> tuple[list[str], str | None]:
    """Expand a rule's test stems into existing paths, or name the literal one that is missing."""
    tests: list[str] = []
    directory = root / TESTS_DIR
    for stem in stems:
        if stem.endswith("*"):
            matches = sorted(directory.glob(stem + ".py"))
            if not matches:
                return [], f"rule names {TESTS_DIR}/{stem}, which matches nothing"
        else:
            matches = [directory / f"{stem}.py"]
            if not matches[0].is_file():
                return [], f"rule names {TESTS_DIR}/{stem}.py, which does not exist"
        tests.extend(str(match.relative_to(root)).replace("\\", "/")
                     for match in matches if match.is_file())
    return tests, None


def _sweep(root: pathlib.Path, path: str) -> tuple[list[str], list[str], str | None]:
    """The tests `SWEEPS` adds for `path`, a reason per match, or the name of a missing test."""
    found: list[str] = []
    reasons: list[str] = []
    for sweep in SWEEPS:
        if path.endswith(sweep.suffix) and any(_covers(path, prefix) for prefix in sweep.prefixes):
            tests, problem = _resolve_tests(root, sweep.tests)
            if problem:
                return [], [], problem
            found.extend(tests)
            reasons.append(f"{path} -> sweep {sweep.prefixes[0]}")
    return found, reasons, None


def _reduce(tests: list[str]) -> tuple[str, ...]:
    """Sort and drop a path already covered by a selected directory."""
    reduced: list[str] = []
    for test in sorted(set(tests)):
        if any(test.startswith(parent.rstrip("/") + "/") for parent in reduced):
            continue
        reduced.append(test)
    return tuple(reduced)


def select(root: pathlib.Path, base: str | None = None,
           files: list[str] | None = None) -> Selection:
    """The selection for `files`, or for the diff against `base`; never raises on doubt."""
    # The syntax trees hold no cycles, and collecting while hundreds of them are built costs more
    # than building them.
    collecting = gc.isenabled()
    gc.disable()
    try:
        return _select(root, base, files)
    finally:
        if collecting:
            gc.enable()


def _select(root: pathlib.Path, base: str | None, files: list[str] | None) -> Selection:
    try:
        changed = tuple(files) if files is not None else changed_paths(root, base)
    except ValueError as exc:
        return Selection(base, (), (), (f"fail-open: {exc}",), True, diff_unreadable=True)
    changed = tuple(path.replace("\\", "/") for path in changed if path)
    if not changed:
        return Selection(base, (), (), ("nothing changed",), False)
    # A name git would quote never matched a rule, so it ran the whole suite; `-z` keeps that.
    odd = None if files is not None else next(
        (path for path in changed if not (path.isascii() and path.isprintable()) or '"' in path), None)
    if odd:
        return Selection(base, changed, (), (f"fail-open: {odd!a} is a name git quotes",), True)

    deleted_tests = [path for path in changed
                     if path.startswith(TESTS_DIR + "/") and not (root / path).exists()]
    if deleted_tests:
        return Selection(base, changed, (),
                         (f"fail-open: {deleted_tests[0]} was deleted or moved",), True)

    selected: set[str] = set()
    modules: set[str] = set()
    reasons: list[str] = []
    covered = 0
    needles: set[str] = set()
    targets: set[str] = set()
    wanted: dict[str, tuple[str, ...]] = {}
    files_changed: set[str] = set()
    for path in changed:
        if any(_covers(path, prefix) for prefix in GLOBAL):
            return Selection(base, changed, (), (f"fail-open: {path} is global",), True)
        if path.startswith(TESTS_DIR + "/"):
            name = pathlib.PurePosixPath(path).name
            if not (name.startswith("test_") and name.endswith(".py")):
                return Selection(base, changed, (), (f"fail-open: {path} sustains the whole suite",), True)
            swept, why, problem = _sweep(root, path)
            if problem:
                return Selection(base, changed, (), (f"fail-open: {problem}",), True)
            selected.update([path, *swept])
            reasons.extend([f"{path} -> itself", *why])
            modules.add(name[:-3])
            covered += 1
            continue
        rule = _rule_for(path)
        if rule is None:
            if any(_covers(path, prefix) for prefix in IRRELEVANT):
                continue
            return Selection(base, changed, (), (f"fail-open: no rule covers {path}",), True)
        tests, problem = _resolve_tests(root, rule.tests)
        if problem:
            return Selection(base, changed, (), (f"fail-open: {problem}",), True)
        swept, why, problem = _sweep(root, path)
        if problem:
            return Selection(base, changed, (), (f"fail-open: {problem}",), True)
        selected.update(tests + swept)
        reasons.extend([f"{path} -> {rule.prefixes[0]}", *why])
        module = _module_of(READ_BY.get(path, path))
        if module:
            modules.add(module)
        needles.update(_prose_needles(path))
        files_changed.add(path)
        targets.update(_source_targets(path))
        if _is_cited_path(path):
            wanted[path] = _path_targets(path)
        covered += 1

    if not covered:
        return Selection(base, changed, (), ("change outside the tested surfaces",), False)
    try:
        modules = _dependents(root, modules)
    except _GraphUndecided as exc:
        return Selection(base, changed, (), (f"fail-open: {exc}",), True)
    tests = _Tests(root)
    selected.update(_tests_importing(tests, modules))
    try:
        cited = _tests_citing(tests, needles)
        reading = _tests_citing_source(tests, targets)
        named = _tests_citing_paths(tests, wanted) | _tests_naming(tests, files_changed)
    except _TestUnreadable as exc:
        return Selection(base, changed, (), (f"fail-open: {exc}",), True)
    selected.update(cited, reading)
    selected.update(named)
    reasons.extend(f"{test} cites a changed prose file" for test in sorted(cited))
    reasons.extend(f"{test} cites a changed source file" for test in sorted(reading))
    reasons.extend(f"{test} cites a changed file" for test in sorted(named))
    if not selected:
        return Selection(base, changed, (), (f"fail-open: {changed[0]} selected no test",), True)
    return Selection(base, changed, _reduce(list(selected)), tuple(dict.fromkeys(reasons)), False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", default=None, help="merge-base reference (default: the working tree only)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("paths", nargs="*", help="explicit paths; without them the git diff decides")
    args = parser.parse_args(argv)
    selection = select(import_root(), args.base, args.paths or None)
    if args.json:
        print(json.dumps(selection.as_json(), indent=2))
    else:
        for test in selection.tests:
            print(test)
        for reason in selection.reasons:
            print(f"[affected] {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
