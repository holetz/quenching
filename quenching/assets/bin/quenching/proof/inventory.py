"""Build the proof front's static read model.

The walker reads files and parses Python ASTs only. It never imports a target module and never
starts a test runner; later checks receive this one inventory so a finding cannot come from a
second, subtly different traversal.
"""
from __future__ import annotations

import ast
import configparser
import os
import re
import shlex
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from quenching.proof.config import load_proof_config
from quenching.proof.ci import discover_ci
from quenching.proof.model import (
    Conftest,
    CostContract,
    Fixture,
    GateConfig,
    Layer,
    ProofInventory,
    References,
    TestModule,
)


# pytest's default `norecursedirs` (plus tool caches): the test walk skips these at any depth.
_SKIP_DIRS = frozenset({
    ".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__",
    ".tox", ".venv", "venv", "node_modules", "build", "dist", ".eggs", ".worktrees",
})
# Dependency folders pytest does not skip: never a top-level surface, but not skipped deeper.
_SURFACE_SKIP_TOP = _SKIP_DIRS | {"vendor"}
# Environments and caches are never source, however deep: the surface walk prunes them at any depth.
_ENV_DIRS = frozenset({".venv", "venv", ".tox", "__pycache__", "node_modules"})
_TEST_RE = re.compile(r"(?:^test_.*\.py$|^.*_test\.py$)")
_PYTEST_FIXTURE = re.compile(r"(?:^|\.)fixture$")


def _rel(path: str, root: str) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _parse(path: Path) -> ast.AST:
    try:
        return ast.parse(_read(path), filename=str(path))
    except (SyntaxError, ValueError):
        return ast.Module(body=[], type_ignores=[])


def _imports(tree: ast.AST) -> tuple[str, ...]:
    values: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            values.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            values.add(node.module)
    return tuple(sorted(values))


_LOADERS = frozenset({"import_module", "run_module", "run_path", "spec_from_file_location",
                      "__import__"})


def _called(node: ast.Call) -> str:
    return getattr(node.func, "attr", getattr(node.func, "id", ""))


def _bindings(tree: ast.AST) -> dict[str, list[ast.expr]]:
    bound: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            pairs = [(node.optional_vars, node.context_expr)]
        else:
            continue
        for target, value in pairs:
            bound.setdefault(ast.unparse(target), []).append(value)
    return bound


def _choices(tree: ast.AST) -> dict[str, list[ast.expr]]:
    """What each loop variable and parametrized argument of `tree` takes its values from."""
    choices: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            choices.setdefault(ast.unparse(node.target), []).append(node.iter)
        elif (isinstance(node, ast.Call) and _called(node) == "parametrize" and len(node.args) > 1
              and isinstance(node.args[0], ast.Constant)):
            choices.setdefault(str(node.args[0].value), []).append(node.args[1])
    return choices


def _listed(node: ast.AST, choices: dict[str, list[ast.expr]],
            bound: dict[str, list[ast.expr]]) -> set[str]:
    """The modules `node` can name, when a variable of it takes them from literal lists only;
    empty when that cannot be told."""
    for name in (item.id for item in ast.walk(node) if isinstance(item, ast.Name)):
        values: set[str] = set()
        for source in choices.get(name, []):
            if isinstance(source, ast.Name) and len(bound.get(source.id, [])) == 1:
                source = bound[source.id][0]
            items = source.elts if isinstance(source, (ast.List, ast.Tuple, ast.Set)) else []
            if not items or not all(isinstance(getattr(item, "value", None), str) for item in items):
                break
            values.update(item.value for item in items)
        else:
            if values:
                return values
    return set()


def _spells(node: ast.AST, bound: dict[str, list[ast.expr]], seen: tuple[str, ...] = ()) -> bool:
    """A literal module or file: itself, the end of a path, or a name bound only to one."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _spells(node.right, bound, seen)
    if isinstance(node, ast.Call) and _called(node) in {"Path", "str", "join", "joinpath", "resolve"}:
        last = node.args[-1] if node.args else getattr(node.func, "value", None)
        return last is not None and _spells(last, bound, seen)
    if not isinstance(node, (ast.Name, ast.Attribute)):
        return False
    name = ast.unparse(node)
    values = bound.get(name, [])
    return name not in seen and bool(values) and all(
        _spells(value, bound, (*seen, name)) for value in values)


def _reads(node: ast.AST, bound: dict[str, list[ast.expr]]) -> set[str]:
    """The names `node` is built from, through what each is bound to."""
    pending, found = [node], set()
    while pending:
        for item in ast.walk(pending.pop()):
            if isinstance(item, ast.Name) and item.id not in found:
                found.add(item.id)
                pending.extend(bound.get(item.id, []))
    return found


def _loader_target(call: ast.Call) -> ast.expr | None:
    by_path = _called(call) == "spec_from_file_location"
    if len(call.args) > by_path:
        return call.args[by_path]
    keys = {"location"} if by_path else {"name", "path_name", "mod_name"}
    return next((item.value for item in call.keywords if item.arg in keys), None)


# What names a place the test itself fills: a load from there reaches no file of the project.
_TEMPORARY = frozenset({
    "tmp_path", "tmp_path_factory", "tmpdir", "tempfile", "TemporaryDirectory", "NamedTemporaryFile",
    "mkdtemp", "mkstemp", "gettempdir",
})


def _computed_imports(trees: list[ast.AST]) -> tuple[bool, set[str]]:
    """Whether a test loads a module it spells nowhere, so it may reach any file, and the modules
    that loads over literal lists name. A helper that loads what its parameter names is judged where
    it is called."""
    shared: dict[str, list[ast.expr]] = {}
    modules = []
    for tree in trees:
        bound = _bindings(tree)
        for name, values in bound.items():
            shared.setdefault(name, []).extend(values)
        modules.append((tree, bound))
    calls = []
    for tree, bound in modules:
        imported = {alias.asname or alias.name for node in ast.walk(tree)
                    if isinstance(node, ast.ImportFrom) for alias in node.names}
        scope = {**{name: shared[name] for name in imported if name in shared}, **bound}
        owner: dict[ast.AST, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        for function in ast.walk(tree):
            if isinstance(function, _Functions):
                owner.update((node, function) for node in ast.walk(function) if node is not function)
        choices = _choices(tree)
        calls += [(node, owner.get(node), scope, choices) for node in ast.walk(tree)
                  if isinstance(node, ast.Call)]
    helpers: set[str] = set()
    while True:
        known, computed, named = len(helpers), False, set()
        for node, function, scope, choices in calls:
            if _called(node) in _LOADERS:
                targets = [_loader_target(node)]
            elif isinstance(node.func, ast.Name) and node.func.id in helpers:
                targets = [*node.args, *(item.value for item in node.keywords)]
            else:
                continue
            targets = [item for item in targets if item is not None]
            if not targets or any(_spells(item, scope) for item in targets):
                continue
            reads = set().union(*(_reads(item, scope) for item in targets))
            if reads & _TEMPORARY:
                continue
            if (function is not None and not function.name.startswith("test")
                    and not any(map(_is_fixture_decorator, function.decorator_list))
                    and {item.arg for item in ast.walk(function.args) if isinstance(item, ast.arg)}
                    & reads):
                helpers.add(function.name)
                continue
            listed = set().union(*(_listed(item, choices, scope) for item in targets))
            named |= listed
            computed = computed or not listed
        if len(helpers) == known:
            return computed, named


def _references(trees: list[ast.AST]) -> References:
    """What `trees` import, spell and load; a function of theirs that calls a loader is one."""
    loaders = set(_LOADERS)
    names: set[str] = set()
    strings: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module)
                names.update(f"{node.module}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.add(node.value)
            elif (isinstance(node, _Functions) and not node.name.startswith("test")
                  and any(isinstance(item, ast.Call) and _called(item) in _LOADERS
                          for item in ast.walk(node))):
                loaders.add(node.name)
    loaded = {item.value
              for tree in trees for node in ast.walk(tree)
              if isinstance(node, ast.Call) and _called(node) in loaders
              for argument in (*node.args, *(keyword.value for keyword in node.keywords))
              for item in ast.walk(argument)
              if isinstance(item, ast.Constant) and isinstance(item.value, str)}
    computed, named = _computed_imports(trees)
    return References(frozenset(names), frozenset(strings), frozenset(loaded | named), computed)


def _is_fixture_decorator(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "fixture"
    if isinstance(node, ast.Attribute):
        return node.attr == "fixture"
    if isinstance(node, ast.Call):
        return _is_fixture_decorator(node.func)
    return False


def _fixture_definitions(tree: ast.AST) -> dict[str, tuple[str, ...]]:
    """Fixture name to its definitions, as syntax trees that ignore formatting and comments."""
    values: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(_is_fixture_decorator(decorator) for decorator in node.decorator_list):
            values.setdefault(node.name, set()).add(ast.dump(node))
    return {name: tuple(sorted(values[name])) for name in sorted(values)}


def _test_count(tree: ast.AST) -> int:
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            count += 1
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            count += 1
    return count


# The skip read reports only what the module alone makes certain; any doubt is silence.
_Functions = (ast.FunctionDef, ast.AsyncFunctionDef)


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def _probe(node: ast.AST) -> str | None:
    """The tool of a plain `shutil.which("<tool>")`: a `path=` asks about another place."""
    if (isinstance(node, ast.Call) and _dotted(node.func) == "shutil.which"
            and len(node.args) == 1 and not node.keywords
            and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
        return node.args[0].value
    return None


def _absent(condition: ast.AST) -> list[ast.AST]:
    """The probes whose tool's absence alone makes `condition` true, so an `and` has none."""
    if isinstance(condition, ast.BoolOp) and isinstance(condition.op, ast.Or):
        return [probe for value in condition.values for probe in _absent(value)]
    if isinstance(condition, ast.UnaryOp) and isinstance(condition.op, ast.Not):
        operand = condition.operand
    elif (isinstance(condition, ast.Compare) and len(condition.ops) == 1
            and isinstance(condition.ops[0], (ast.Is, ast.Eq))
            and isinstance(condition.comparators[0], ast.Constant)
            and condition.comparators[0].value is None):
        operand = condition.left
    else:
        return []
    return [operand] if _probe(operand) else []


def _guard(node: ast.AST) -> list[ast.AST]:
    """`if <tool absent>: pytest.skip(...)`, with nothing else in the body."""
    if (isinstance(node, ast.If) and len(node.body) == 1 and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Call)
            and _dotted(node.body[0].value.func) == "pytest.skip"):
        return _absent(node.test)
    return []


def _mark(node: ast.AST, marks: dict[str, list[ast.AST]]) -> list[ast.AST]:
    """The probes a `skipif` mark waits for: written in place, listed, or held in a name."""
    if isinstance(node, ast.Name):
        return marks.get(node.id, [])
    if isinstance(node, (ast.List, ast.Tuple)):
        return [probe for item in node.elts for probe in _mark(item, marks)]
    if not (isinstance(node, ast.Call) and _dotted(node.func) == "pytest.mark.skipif"
            and any(item.arg == "reason" for item in node.keywords)):
        return []
    conditions = node.args[:1] or [item.value for item in node.keywords if item.arg == "condition"]
    return [probe for item in conditions for probe in _absent(item)]


def _bound(tree: ast.AST):
    """Every name `tree` binds, deletes or declares global, in any scope."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            yield node.id
        elif isinstance(node, (*_Functions, ast.ClassDef)):
            yield node.name
        elif isinstance(node, ast.arg):
            yield node.arg
        elif isinstance(node, ast.alias):
            yield node.asname or node.name.split(".")[0]
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            yield from node.names
        else:  # `except ... as name` and the captures of `match`
            captured = getattr(node, "name", None) or getattr(node, "rest", None)
            if isinstance(captured, str):
                yield captured


def _is_the_module(tree: ast.AST, names: Counter, module: str) -> bool:
    """Every binding of `module` in the file is a plain `import <module>`."""
    imported = sum(alias.name == module and alias.asname is None
                   for node in ast.walk(tree) if isinstance(node, ast.Import)
                   for alias in node.names)
    patched = any(isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load)
                  and _dotted(node.value) == module for node in ast.walk(tree))
    return names[module] == imported and not patched


def _scope_skips(body: list[ast.stmt], marks: dict[str, list[ast.AST]], inherited: list[ast.AST],
                 read: set[ast.AST], prefix: str) -> set[tuple[ast.AST, str]]:
    """`(probe, test)` for the tests pytest collects from a module or a `Test*` class."""
    names = Counter(name for statement in body for name in (
        [statement.name] if isinstance(statement, (*_Functions, ast.ClassDef))
        else _bound(statement)))
    result: set[tuple[ast.AST, str]] = set()
    for statement in body:
        if (not isinstance(statement, (*_Functions, ast.ClassDef)) or names[statement.name] != 1
                or any(_is_fixture_decorator(item) for item in statement.decorator_list)):
            continue
        probes = inherited + [probe for item in statement.decorator_list
                              for probe in _mark(item, marks)]
        read.update(probes)
        if isinstance(statement, ast.ClassDef):
            if statement.name.startswith("Test") and not any(
                    isinstance(item, _Functions) and item.name in ("__init__", "__new__")
                    for item in statement.body):
                result |= _scope_skips(statement.body, marks, probes, read,
                                       f"{prefix}{statement.name}.")
        elif statement.name.startswith("test"):
            if isinstance(statement, ast.FunctionDef):
                # Only the first statement: anything before it may return, fail or raise.
                first = statement.body[1 if ast.get_docstring(statement) is not None else 0:][:1]
                guarded = [probe for item in first for probe in _guard(item)]
                read.update(guarded)
                probes = probes + guarded
            result |= {(probe, prefix + statement.name) for probe in probes}
    return result


def _tool_skips(tree: ast.Module) -> tuple[tuple[str, str], ...]:
    """The tests that surely skip when a tool is absent. A tool the module also probes some
    other way is left out: that other probe may be what fails in CI instead."""
    names = Counter(_bound(tree))
    if (names["*"] or names["__test__"]
            or any(isinstance(node, ast.Attribute) and node.attr == "__test__"
                   for node in ast.walk(tree))
            or not all(_is_the_module(tree, names, module) for module in ("pytest", "shutil"))):
        return ()
    marks: dict[str, list[ast.AST]] = {}
    inherited: list[ast.AST] = []
    read: set[ast.AST] = set()
    plain = True  # only the docstring and plain imports so far: a module guard is reached
    for index, statement in enumerate(tree.body):
        targets = (statement.targets if isinstance(statement, ast.Assign)
                   else [statement.target] if isinstance(statement, ast.AnnAssign) else [])
        if (len(targets) == 1 and isinstance(targets[0], ast.Name) and names[targets[0].id] == 1
                and statement.value is not None):
            probes = _mark(statement.value, marks)
            if targets[0].id == "pytestmark":
                inherited += probes
            else:
                marks[targets[0].id] = probes
            read.update(probes)
        elif plain and _guard(statement) and any(
                item.arg == "allow_module_level" and isinstance(item.value, ast.Constant)
                and item.value.value is True for item in statement.body[0].value.keywords):
            inherited += _guard(statement)
            read.update(_guard(statement))
        plain = plain and (isinstance(statement, (ast.Import, ast.ImportFrom))
                           or index == 0 and ast.get_docstring(tree) is not None)
    found = _scope_skips(tree.body, marks, inherited, read, "")
    otherwise = set(_probes(tree, read))
    return tuple(sorted({(_probe(probe), test) for probe, test in found
                         if not otherwise & {_probe(probe), "*"}}))


def _probes(tree: ast.AST, excluded: set[ast.AST] = frozenset()) -> tuple[str, ...]:
    """What `tree` asks any `which` for, outside `excluded`; `*` where the name is not a literal."""
    whiches = {"which"} | {alias.asname for node in ast.walk(tree)
                           if isinstance(node, ast.ImportFrom) and node.module == "shutil"
                           for alias in node.names if alias.name == "which" and alias.asname}
    asked: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and node not in excluded
                and _dotted(node.func).split(".")[-1] in whiches):
            first = node.args[0] if node.args else None
            literal = isinstance(first, ast.Constant) and isinstance(first.value, str)
            asked.add(first.value if literal else "*")
    return tuple(sorted(asked))


# What lets a `conftest.py` or a test helper skip or drop a test by itself.
_SKIP_WORDS = frozenset({"skip", "skipif", "importorskip", "xfail", "collect_ignore",
                         "collect_ignore_glob", "pytest_ignore_collect"})


def _words(tree: ast.AST):
    """The identifiers and literal strings of `tree`."""
    for node in ast.walk(tree):
        for field in ("id", "attr", "name", "value"):
            word = getattr(node, field, None)
            if isinstance(word, str):
                yield word


def _helpers(test: Path, repo_root: str, sources: list[Path]) -> set[Path]:
    """The files of `sources` that `test` imports. An absolute name matches the end of a path,
    whatever `sys.path` holds."""
    dotted = {}
    for path in sources:
        parts = Path(_rel(str(path), repo_root)).with_suffix("").parts
        dotted[path] = "." + ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
    found: set[Path] = set()
    for node in ast.walk(_parse(test)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                base = test.parents[node.level - 1] if node.level <= len(test.parents) else test
                module = ".".join(
                    part for part in (*Path(_rel(str(base), repo_root)).parts, module)
                    if part not in ("", "."))
            names = [module] + [f"{module}.{alias.name}".lstrip(".") for alias in node.names]
        else:
            continue
        found.update(path for path, value in dotted.items()
                     if any(name and value.endswith("." + name) for name in names))
    return found - {test}


def _unsilenced(skips: tuple[tuple[str, str], ...], test: Path, repo_root: str,
                sources: list[Path]) -> tuple[tuple[str, str], ...]:
    """`skips` less what a `conftest.py` above the test, or a helper it imports, could change:
    one that names the tool silences the tool, one that can skip or drop silences the module."""
    above = [parent / "conftest.py" for parent in test.parents
             if parent.is_relative_to(repo_root)]
    for path in {item for item in above if item.is_file()} | _helpers(test, repo_root, sources):
        if _SKIP_WORDS.intersection(_words(_parse(path))):
            return ()
        text = _read(path)
        skips = tuple((tool, name) for tool, name in skips
                      if not re.search(rf"(?<!\w){re.escape(tool)}(?!\w)", text))
    return skips


def _layer_for(relative: str, layers: dict[str, dict[str, Any]]) -> str | None:
    parts = relative.split("/")
    return parts[0] if parts and parts[0] in layers else None


def _marker_for(layer: str | None) -> str | None:
    return layer


def _layer_models(proof_root: str, declarations: dict[str, dict[str, Any]]) -> tuple[Layer, ...]:
    result: list[Layer] = []
    for name, declaration in declarations.items():
        result.append(Layer(
            name=name,
            path=name,
            reach=declaration.get("reach"),
            budget=declaration.get("budget"),
            required=bool(declaration.get("required", False)),
        ))
    return tuple(result)


def _toml(path: Path) -> dict[str, Any]:
    try:
        import tomllib
        return tomllib.loads(_read(path))
    except (ImportError, TypeError, ValueError):
        return {}


def _gate_from_toml(data: dict[str, Any]) -> dict[str, Any]:
    pytest = data.get("tool", {}).get("pytest", {}).get("ini_options", {})
    coverage_run = data.get("tool", {}).get("coverage", {}).get("run", {})
    coverage_report = data.get("tool", {}).get("coverage", {}).get("report", {})
    return {
        "addopts": pytest.get("addopts", ""),
        "markers": pytest.get("markers", []),
        "strict_markers": pytest.get("strict_markers", False),
        "coverage_sources": coverage_run.get("source", []),
        "coverage_floor": coverage_report.get("fail_under"),
    }


def _gate_from_ini(path: Path, section_name: str = "pytest") -> dict[str, Any]:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, UnicodeError, configparser.Error):
        return {}
    section = section_name if parser.has_section(section_name) else None
    if not section:
        return {"unconfigured": True}
    return {
        "addopts": parser.get(section, "addopts", fallback=""),
        "markers": [line.strip() for line in parser.get(section, "markers", fallback="").splitlines()
                    if line.strip()],
        "strict_markers": "--strict-markers" in parser.get(section, "addopts", fallback=""),
    }


def _tokens(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        try:
            return tuple(shlex.split(value))
        except ValueError:
            return tuple(value.split())
    if isinstance(value, list):
        return tuple(str(item) for item in value if isinstance(item, (str, int, float)))
    return ()


def _markers(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = [item for item in value if isinstance(item, str)]
    else:
        values = []
    return tuple(sorted(set(item.split(":", 1)[0].strip() for item in values if item.strip())))


def _gate(repo_root: str, ratchet_path: str) -> GateConfig:
    root = Path(repo_root)
    path: str | None = None
    raw: dict[str, Any] = {}
    pyproject = root / "pyproject.toml"
    data = _toml(pyproject) if pyproject.is_file() else {}
    from_toml = _gate_from_toml(data) if data else {}
    for name in ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"):
        candidate = root / name
        if not candidate.is_file():
            continue
        if name == "pyproject.toml":
            if not isinstance(data.get("tool", {}).get("pytest", {}).get("ini_options"), dict):
                continue
            found = from_toml
        else:
            found = _gate_from_ini(
                candidate, "tool:pytest" if name == "setup.cfg" else "pytest")
            if name in ("tox.ini", "setup.cfg") and found.get("unconfigured"):
                continue
        raw, path = found, _rel(str(candidate), repo_root)
        break
    for key in ("coverage_sources", "coverage_floor"):
        if key not in raw and key in from_toml:
            raw = {**raw, key: from_toml[key]}
    coverage_sources = raw.get("coverage_sources", [])
    if isinstance(coverage_sources, str):
        coverage_sources = [coverage_sources]
    return GateConfig(
        path=path,
        addopts=_tokens(raw.get("addopts", "")),
        markers=_markers(raw.get("markers", [])),
        strict_markers=bool(raw.get("strict_markers", False)) or
                       "--strict-markers" in _tokens(raw.get("addopts", "")),
        coverage_sources=tuple(str(value) for value in coverage_sources
                               if isinstance(value, str) and value.strip()),
        coverage_floor=(float(raw["coverage_floor"])
                        if isinstance(raw.get("coverage_floor"), (int, float))
                        and not isinstance(raw.get("coverage_floor"), bool) else None),
        ratchet_path=ratchet_path,
        ratchet_exists=Path(ratchet_path).is_file(),
    )


def _source_surfaces(repo_root: str, proof_root: str) -> tuple[str, ...]:
    """Find top-level directories that contain source-like files, excluding the proof root.

    Dependency and build directories are never a surface. The front stays static, so it asks no
    subprocess (git included) which files are tracked.
    """
    suffixes = {".c", ".cpp", ".go", ".java", ".js", ".py", ".rs", ".scala", ".sh",
                ".sql", ".ts", ".tsx"}
    result: list[str] = []
    root = Path(repo_root)
    proof_name = Path(proof_root).name
    for child in sorted(root.iterdir()):
        if (not child.is_dir() or child.name.startswith(".") or child.name == proof_name
                or child.name in _SURFACE_SKIP_TOP):
            continue
        found = False
        for directory, dirnames, filenames in os.walk(child):
            dirnames[:] = sorted(name for name in dirnames if name not in _ENV_DIRS)
            if any(Path(name).suffix.lower() in suffixes for name in filenames):
                found = True
                break
        if found:
            result.append(child.name)
    return tuple(result)


# A manifest of another language at the repository root.
_FOREIGN_MANIFESTS = {"package.json": "Node", "go.mod": "Go", "pom.xml": "JVM",
                      "build.gradle": "JVM", "build.gradle.kts": "JVM", "Cargo.toml": "Rust",
                      "Gemfile": "Ruby", "composer.json": "PHP", "mix.exs": "Elixir",
                      "*.sln": ".NET", "*.slnx": ".NET", "*.csproj": ".NET"}


def manifest_languages(repo_root: str) -> list[str]:
    """The languages whose manifest the root holds, Python aside."""
    return sorted({language for name, language in _FOREIGN_MANIFESTS.items()
                   if any(Path(repo_root).glob(name))})


_PYTHON_SUFFIXES = (".py", ".pyw", ".pyi", ".pyx", ".ipynb")
_PYTHON_FILES = frozenset({"pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "Pipfile",
                           "Pipfile.lock", "poetry.lock", "uv.lock", ".coveragerc",
                           ".python-version", "SConstruct", "SConscript"})
_CONDA_FILES = ("environment.yml", "environment.yaml")


def _raise(error: OSError) -> None:
    raise error


def python_free(repo_root: str) -> bool:
    """No Python source, script or manifest anywhere, and every file of the tree was read.

    Stricter than the runner reading: only environments, `.git` and the deployed quenching payload
    are left out, and a link to a folder or anything unreadable answers False."""
    try:
        for directory, dirnames, filenames in os.walk(repo_root, onerror=_raise):
            dirnames[:] = [name for name in dirnames
                           if name != ".git" and name not in _ENV_DIRS
                           and not (name == "quenching" and Path(directory).name == ".agents")]
            if any(os.path.islink(os.path.join(directory, name)) for name in dirnames):
                return False
            for name in filenames:
                path = Path(directory) / name
                if (name.lower().endswith(_PYTHON_SUFFIXES) or name in _PYTHON_FILES
                        or (name.endswith(".txt") and (name.startswith("requirements")
                                                      or path.parent.name == "requirements"))
                        or not path.is_file()):
                    return False
                with path.open("rb") as handle:
                    first = handle.readline(128)
                if first.startswith(b"#!") and any(
                        word in first for word in (b"python", b"pypy", b"uv run")):
                    return False
                if name in _CONDA_FILES and b"python" in path.read_bytes().lower():
                    return False
    except OSError:
        return False
    return True


def has_manifest_file(repo_root: str) -> bool:
    """A manifest of another language that is a file, not a folder of that name."""
    return any(path.is_file() for name in _FOREIGN_MANIFESTS for path in Path(repo_root).glob(name))


def _has_pytest_files(repo_root: str) -> bool:
    """A `conftest.py`, or a test module that imports pytest, anywhere outside dependencies."""
    for directory, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(name for name in dirnames
                             if not name.startswith(".") and name not in _SURFACE_SKIP_TOP)
        for name in filenames:
            if name == "conftest.py":
                return True
            if _TEST_RE.match(name) and any(
                    item.split(".")[0] == "pytest"
                    for item in _imports(_parse(Path(directory) / name))):
                return True
    return False


def _runner(repo_root: str, gate: GateConfig, tests: list[TestModule],
            conftests: list[Conftest]) -> str:
    """`pytest`, `unittest` or `other`: which Python-only checks have something to read.

    `other` takes positive evidence: no pytest configuration, no Python test under the proof root,
    a manifest of another language, and no pytest file elsewhere."""
    imports = {name.split(".")[0] for module in tests for name in module.imports}
    if gate.path or conftests or "pytest" in imports:
        return "pytest"
    if tests:
        return "unittest" if "unittest" in imports else "pytest"
    foreign = manifest_languages(repo_root)
    return "other" if foreign and not _has_pytest_files(repo_root) else "pytest"


def build_inventory(root: str) -> tuple[ProofInventory | None, dict]:
    """Walk one configured proof root and return a single static inventory."""
    config, err = load_proof_config(root)
    if err:
        return None, err
    assert config is not None
    repo_root = config["repoRoot"]
    proof_root = config["proofRoot"]
    if not os.path.isdir(proof_root):
        return None, {
            "code": "pf-root-missing",
            "exit": 2,
            "path": config["declaredProofRoot"],
            "message": f"configured proofRoot `{config['declaredProofRoot']}` does not exist",
        }

    layers = _layer_models(proof_root, config["layers"])
    tests: list[TestModule] = []
    fixtures: list[Fixture] = []
    conftests: list[Conftest] = []
    sources: list[Path] = []
    trees: list[ast.AST] = []
    for directory, dirnames, filenames in os.walk(proof_root):
        dirnames[:] = sorted(name for name in dirnames if name not in _SKIP_DIRS)
        for filename in sorted(filenames):
            if not filename.endswith(".py"):
                continue
            absolute = Path(directory) / filename
            sources.append(absolute)
            relative = _rel(str(absolute), proof_root)
            tree = _parse(absolute)
            trees.append(tree)
            imports = _imports(tree)
            definitions = _fixture_definitions(tree)
            fixture_names = tuple(definitions)
            is_library = relative == "fixtures/conftest.py" or relative.startswith("fixtures/")
            for name, dumps in definitions.items():
                fixtures.append(Fixture(name, relative, is_library, definitions=dumps))
            if filename == "conftest.py":
                conftests.append(Conftest(relative, relative.startswith("fixtures/"),
                                           fixture_names, imports, _probes(tree)))
            if _TEST_RE.match(filename) and not relative.startswith("fixtures/"):
                layer = _layer_for(relative, config["layers"])
                tests.append(TestModule(relative, layer, _marker_for(layer), imports,
                                        _test_count(tree), _tool_skips(tree)))

    # After the walk: a test may import a helper the walk had not reached.
    tests = [replace(item, tool_skips=_unsilenced(
        item.tool_skips, Path(proof_root) / item.path, repo_root, sources))
        if item.tool_skips else item for item in tests]

    gate = _gate(repo_root, config["ratchetPath"])
    measured = tuple(item["relative"] for item in config["measuredRoots"])
    exclusions = tuple(item["relative"] for item in config["proofExclusions"])
    declared_cost = config.get("cost")
    cost = (CostContract(temp_root=declared_cost.get("tempRoot"),
                         workers=declared_cost.get("workers"),
                         scopes=dict(declared_cost.get("scopes") or {}))
            if declared_cost is not None else None)
    declared_config = config.get("config")
    config_path = (_rel(declared_config, repo_root) if declared_config else None)
    runner = _runner(repo_root, gate, tests, conftests)
    return ProofInventory(
        repo_root, proof_root, layers, tuple(tests), tuple(fixtures), tuple(conftests), gate,
        discover_ci(repo_root, proof_root, cost.scopes.get("ci") if cost else None, runner),
        cost=cost,
        runner=runner,
        order_proof=config.get("orderProof"),
        config_path=config_path,
        measured_roots=measured,
        exclusions=exclusions,
        source_surfaces=_source_surfaces(repo_root, proof_root),
        references=_references(trees),
    ), {}


def inventory(root: str) -> tuple[ProofInventory | None, dict]:
    """Public alias for callers that use the operation's noun."""
    return build_inventory(root)
