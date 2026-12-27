"""Static checks over the operations inventory.

The functions in this module consume an :class:`Inventory` and read only the source files named
by its rows.  They never discover another file, import a target module, or execute a subprocess.
The disabled-gate check is deliberately kept for task 3.2, where its tokenizer half is added.
"""
from __future__ import annotations

import ast
import io
import os
import re
import tokenize
from pathlib import Path
from typing import Callable

from quenching.common.front import register_checks
from quenching.ops import registry
from quenching.ops.inventory import SCRIPT_ERRORS, read_script
from quenching.ops.model import EntryPoint, Finding, Inventory

# Kept as a compatibility export for callers that used the pre-generator helper.
inventory_digest = registry.inventory_digest


_ARCHIVE_PART = "_archive"
_ENTRY_SUFFIXES = (".py", ".sh", ".bash", ".cmd", ".bat", ".ps1")
_ROOT_NAMES = re.compile(r"(?:^|_)(?:base|project|repo|repository|workspace|ops)?root(?:$|_)", re.I)
_ROOT_CALLS = frozenset({"abspath", "cwd", "dirname", "getcwd", "realpath", "resolve"})
_WRITE_METHODS = frozenset({
    "copy", "create", "delete", "dump", "insert", "merge", "publish", "remove", "run",
    "to_csv", "to_json", "to_pickle", "unlink", "update", "write", "write_bytes",
    "write_text",
})
_ARMING_FLAGS = frozenset({
    "--apply", "--armed", "--confirm", "--execute", "--force", "--write", "--yes",
})
def _finding(code: str, message: str, path: str | None = None,
             entry_point: str | None = None) -> Finding:
    return Finding(code, "error", message, path=path, entry_point=entry_point)


def _script(inventory: Inventory, entry: EntryPoint) -> tuple[str, ast.Module] | None:
    if entry.language != "python":
        return None
    try:
        return read_script(Path(inventory.root) / entry.path)
    except SCRIPT_ERRORS:
        return None


def _tree(inventory: Inventory, entry: EntryPoint) -> ast.Module | None:
    script = _script(inventory, entry)
    return script[1] if script else None


def check_unreadable_script(inventory: Inventory) -> list[Finding]:
    """A Python entry point the other checks cannot analyse is named, never passed as empty."""
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        if entry.language == "python" and _script(inventory, entry) is None:
            findings.append(_finding(
                "op-unreadable-script",
                f"entry point `{entry.path}` cannot be read or parsed as Python",
                path=entry.path, entry_point=entry.path,
            ))
    return findings


def _registry_path(inventory: Inventory) -> Path:
    from quenching.ops.config import load_ops_config

    config, _ = load_ops_config(inventory.root)
    return Path(config["registry"]) if config else Path(inventory.root) / "registry.md"


def _registry_text(inventory: Inventory) -> str | None:
    try:
        return _registry_path(inventory).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _registry_rows(inventory: Inventory, text: str) -> set[str]:
    """Extract entry-point paths already named by a registry without trusting its prose."""
    rows: set[str] = set()
    known = {entry.path for entry in inventory.entry_points}
    for line in text.splitlines():
        for entry in known:
            if re.search(rf"(?<![A-Za-z0-9_./-]){re.escape(entry)}(?![A-Za-z0-9_./-])", line):
                rows.add(entry)
        for match in re.finditer(r"`([^`]+)`", line):
            candidate = match.group(1).replace("\\", "/").removeprefix("./")
            if candidate.endswith(_ENTRY_SUFFIXES):
                rows.add(candidate)
    return rows


def check_undocumented(inventory: Inventory) -> list[Finding]:
    """Active entries must be named in the generated registry."""
    text = _registry_text(inventory)
    rows = _registry_rows(inventory, text) if text is not None else set()
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        if entry.lifecycle == "archived":
            continue
        if text is None or entry.path not in rows:
            findings.append(_finding(
                "op-undocumented",
                f"active entry point `{entry.path}` is not named by registry.md",
                path=entry.path, entry_point=entry.path,
            ))
    return findings


def check_registry_stale(inventory: Inventory) -> list[Finding]:
    """An existing registry must match the generator's current output exactly."""
    registry_path = _registry_path(inventory)
    if not registry_path.is_file():
        return []
    path = os.path.relpath(registry_path, inventory.root).replace(os.sep, "/")
    try:
        text = registry.read_registry(registry_path)
        expected = registry.render_registry_document(text, inventory)
    except registry.RegistryError as exc:
        return [_finding("op-registry-malformed", str(exc), path=path)]
    if expected == text:
        return []
    return [_finding(
        "op-registry-stale",
        "the registry differs from the generator's current output",
        path=os.path.relpath(_registry_path(inventory), inventory.root).replace(os.sep, "/"),
    )]


def _contains_root_derivation(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in {"__file__", "__package__"}:
            return True
        if isinstance(child, ast.Attribute) and child.attr in {"parent", "parents", "resolve"}:
            return True
        if isinstance(child, ast.Attribute) and child.attr in _ROOT_CALLS:
            return True
        if isinstance(child, ast.Name) and child.id in {"cwd", "getcwd"}:
            return True
    return False


def _assigned_names(statement: ast.stmt) -> list[str]:
    targets: list[ast.AST] = []
    if isinstance(statement, (ast.Assign, ast.AnnAssign)):
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    names: list[str] = []
    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            names.extend(element.id for element in target.elts if isinstance(element, ast.Name))
    return names


def check_adhoc_root(inventory: Inventory) -> list[Finding]:
    """Module-level root derivations belong in the shared bootstrap module."""
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        if entry.language != "python" or Path(entry.path).stem in {"bootstrap", "config"}:
            continue
        tree = _tree(inventory, entry)
        if not isinstance(tree, ast.Module):
            continue
        for statement in tree.body:
            names = _assigned_names(statement)
            value = statement.value if isinstance(statement, (ast.Assign, ast.AnnAssign)) else None
            if value is not None and any(_ROOT_NAMES.search(name) for name in names):
                if _contains_root_derivation(value):
                    findings.append(_finding(
                        "op-adhoc-root",
                        f"entry point `{entry.path}` derives a repository root outside the shared bootstrap",
                        path=entry.path, entry_point=entry.path,
                    ))
                    break
    return findings


def _is_main_guard(statement: ast.stmt) -> bool:
    if not isinstance(statement, ast.If):
        return False
    test = statement.test
    return isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq) \
        and isinstance(test.left, ast.Name) and test.left.id == "__name__" \
        and len(test.comparators) == 1 and isinstance(test.comparators[0], ast.Constant) \
        and test.comparators[0].value == "__main__"


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _rebinds(tree: ast.Module, name: str) -> bool:
    """The module binds `name` otherwise than by `def`: what a call of it runs is then unknown."""
    if any(isinstance(node, ast.Global) and name in node.names for node in ast.walk(tree)):
        return True
    pending: list[ast.AST] = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.alias):
            if node.name == "*" or (node.asname or node.name.split(".")[0]) == name:
                return True
        elif isinstance(node, ast.Name):
            if node.id == name and not isinstance(node.ctx, ast.Load):
                return True
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and name in (getattr(node, "name", None), getattr(node, "rest", None)):
            return True     # class, except and match names; `rest` is a match mapping's
        # A function, class or lambda body binds in its own scope; the rest of the node does not.
        scope = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
        body = node.body if scope else []
        inner = body if isinstance(body, list) else [body]
        pending.extend(child for child in ast.iter_child_nodes(node) if child not in inner)
    return False


def _is_text(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (str, bytes))
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod, ast.Mult)):
        return _is_text(node.left) or _is_text(node.right)
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
        and node.func.attr in ("format", "join") and _is_text(node.func.value)


_NON_INTEGER_DISPLAYS = (ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.SetComp,
                         ast.DictComp, ast.GeneratorExp)
_NON_INTEGER_BUILTINS = {"str", "repr", "bool", "float"}


def _wrong_call(name: str, tree: ast.Module, guard: ast.stmt) -> bool:
    defs = [node for node in tree.body[:tree.body.index(guard)]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    if _rebinds(tree, name):
        return False
    if not defs:
        return name in _NON_INTEGER_BUILTINS
    function = defs[-1]
    if function.decorator_list:
        return False
    if isinstance(function, ast.AsyncFunctionDef):
        return True
    returns = function.returns
    declared = returns.value if isinstance(returns, ast.Constant) else _call_name(returns)
    return declared not in ("int", "NoReturn", "Never")


def _wrong_exit_value(node: ast.AST | None, tree: ast.Module, guard: ast.stmt) -> bool:
    """The file itself shows the value to be outside the exit contract; what it cannot show is not."""
    if node is None:
        return False
    if isinstance(node, ast.IfExp):
        return any(_wrong_exit_value(branch, tree, guard) for branch in (node.body, node.orelse))
    if isinstance(node, ast.BoolOp):
        short = isinstance(node.op, ast.Or)     # the truth value that ends the evaluation
        for operand in node.values[:-1]:
            if not isinstance(operand, ast.Constant):
                if _wrong_exit_value(operand, tree, guard):
                    return True
            elif bool(operand.value) is short:  # it ends here: a literal is skipped otherwise
                return _wrong_exit_value(operand, tree, guard)
        return _wrong_exit_value(node.values[-1], tree, guard)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return True
    if isinstance(node, ast.Constant):
        return node.value is not None and type(node.value) is not int
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, ast.Not) or _wrong_exit_value(node.operand, tree, guard)
    if isinstance(node, (ast.Compare, *_NON_INTEGER_DISPLAYS)) or _is_text(node):
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
        and node.func.id != "main" and _wrong_call(node.func.id, tree, guard)


def check_untyped_exit(inventory: Inventory) -> list[Finding]:
    """The main guard must carry a main result or an explicit integer exit code."""
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        if entry.language != "python":
            continue
        tree = _tree(inventory, entry)
        if not isinstance(tree, ast.Module):
            continue
        for statement in tree.body:
            if not _is_main_guard(statement):
                continue
            for child in statement.body:
                if isinstance(child, ast.Expr) and isinstance(child.value, ast.Call):
                    call = child.value
                    if _call_name(call.func) == "main":
                        findings.append(_finding(
                            "op-untyped-exit",
                            f"entry point `{entry.path}` discards main()'s exit status",
                            path=entry.path, entry_point=entry.path,
                        ))
                    elif ast.unparse(call.func) in {"sys.exit", "exit", "SystemExit"} \
                            and _wrong_exit_value(
                                call.args[0] if call.args else None, tree, statement):
                        findings.append(_finding(
                            "op-untyped-exit",
                            f"entry point `{entry.path}` exits with a non-contractual value",
                            path=entry.path, entry_point=entry.path,
                        ))
                elif isinstance(child, ast.Raise) and isinstance(child.exc, ast.Call):
                    if _call_name(child.exc.func) == "SystemExit" and _wrong_exit_value(
                            child.exc.args[0] if child.exc.args else None, tree, statement):
                        findings.append(_finding(
                            "op-untyped-exit",
                            f"entry point `{entry.path}` raises SystemExit with a non-contractual value",
                            path=entry.path, entry_point=entry.path,
                        ))
            break
    return findings


def _has_session_or_client_import(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [alias.name for alias in node.names]
        else:
            continue
        if any(re.search(r"(?:client|session|connection|spark|boto|databricks|requests)", name, re.I)
               for name in names):
            return True
    return False


def _has_write_call(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node.func)
            if name in _WRITE_METHODS:
                return True
    return False


def _has_parser_and_arming_flag(tree: ast.AST) -> bool:
    has_parser = False
    has_flag = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if name == "ArgumentParser":
            has_parser = True
        if name == "add_argument":
            values = [arg.value for arg in node.args
                      if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
            has_flag = has_flag or bool(_ARMING_FLAGS.intersection(values))
    return has_parser and has_flag


def _leaves(statement: ast.stmt) -> bool:
    if isinstance(statement, (ast.Return, ast.Raise)):
        return True
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
            and _call_name(statement.value.func) == "exit")


def _preview_guards(tree: ast.AST) -> list[ast.If]:
    """Each `if not args.<flag>:` that leaves, on a `store_true` flag of the script."""
    flags: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _call_name(node.func) != "add_argument":
            continue
        keywords = {item.arg: getattr(item.value, "value", None) for item in node.keywords}
        names = [arg.value for arg in node.args
                 if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        if keywords.get("action") != "store_true" or not names or not names[0].startswith("-"):
            continue
        long = next((name for name in names if name.startswith("--")), names[0])
        flags.add(keywords.get("dest") or long.lstrip("-").replace("-", "_"))
    return [
        node for node in ast.walk(tree)
        if isinstance(node, ast.If) and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not) and isinstance(node.test.operand, ast.Attribute)
        and node.test.operand.attr in flags and _leaves(node.body[-1])]


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _owners(tree: ast.AST, kinds: tuple[type, ...]) -> dict[ast.AST, ast.AST]:
    """The innermost function of `kinds` holding each node."""
    owner: dict[ast.AST, ast.AST] = {}
    for function in ast.walk(tree):  # outer functions come first, so the innermost one stays
        if isinstance(function, kinds):
            owner.update((node, function) for node in ast.walk(function) if node is not function)
    return owner


def _uncovered_calls(tree: ast.Module, guards: list[ast.If]) -> list[ast.Call]:
    """The calls no guard clearly covers. A guard covers what comes after it where it stands directly
    in the module or function, and a module function called nowhere but in covered places."""
    owner = _owners(tree, (*_FUNCTIONS, ast.Lambda))
    top = [node for scope in ast.walk(tree) if isinstance(scope, (ast.Module, *_FUNCTIONS))
           for node in scope.body if node in guards]
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    called = {call.func for call in calls}

    def covered(node: ast.AST, seen: frozenset) -> bool:
        function = owner.get(node)
        if any(owner.get(guard) is function and node.lineno > guard.end_lineno for guard in top):
            return True
        if function not in tree.body or function in seen or function.decorator_list:
            return False
        uses = [item for item in ast.walk(tree)
                if isinstance(item, ast.Name) and item.id == function.name]
        return bool(uses) and all(
            use in called and covered(use, seen | {function}) for use in uses)

    return [call for call in calls if not covered(call, frozenset())]


# A receiver, or what it is bound to, that reaches outside the machine.
_EXTERNAL = re.compile(r"client|session|cursor|connection|conn\b|volume|spark|workspace|dbutils|bucket"
                       r"|blob|s3|requests|httpx|dbfs:|abfss?:|/Volumes/", re.I)
_REMOTE_PATH = re.compile(r"s3:|dbfs:|abfss?:|/Volumes/")
# What builds a value that lives and dies with the script.
_LOCAL_VALUES = frozenset({
    "BytesIO", "Counter", "NamedTemporaryFile", "OrderedDict", "StringIO", "TemporaryFile", "defaultdict",
    "deque", "dict", "list", "md5", "open", "set", "sha1", "sha256", "sha512",
})
_CONTAINERS = (ast.Dict, ast.DictComp, ast.List, ast.ListComp, ast.Set, ast.SetComp)


def _is_local_value(value: ast.expr) -> bool:
    if isinstance(value, _CONTAINERS):
        return True
    if not isinstance(value, ast.Call):
        return False
    if _call_name(value.func) == "setdefault" and len(value.args) == 2:
        return _is_local_value(value.args[1])
    return _call_name(value.func) in _LOCAL_VALUES


def _bindings(tree: ast.AST, owner: dict) -> dict[tuple, list[ast.expr | None]]:
    """What each name is given in each function, and each attribute anywhere. None marks a name
    given some other way, such as a parameter or a loop variable."""
    bound: dict[tuple, list[ast.expr | None]] = {}
    targets: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            pairs = [(node.target, node.value)]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            pairs = [(node.optional_vars, node.context_expr)]
        else:
            continue
        for target, value in pairs:
            if isinstance(target, (ast.Name, ast.Attribute)):
                scope = owner.get(target) if isinstance(target, ast.Name) else None
                bound.setdefault((scope, ast.unparse(target)), []).append(value)
                targets.add(target)
    for node in ast.walk(tree):
        if node not in targets and (isinstance(node, ast.arg) or isinstance(node, ast.Name)
                                    and isinstance(node.ctx, ast.Store)):
            name = node.arg if isinstance(node, ast.arg) else node.id
            bound.setdefault((owner.get(node), name), []).append(None)
    return bound


def _bound_to(receiver: ast.expr, owner: dict, bound: dict) -> list[ast.expr]:
    """The values of `receiver` where it is read: its own function's, else an enclosing one's."""
    text = ast.unparse(receiver)
    scope = owner.get(receiver) if isinstance(receiver, ast.Name) else None
    while scope is not None and (scope, text) not in bound:
        scope = owner.get(scope)
    values = bound.get((scope, text), [])
    return [] if None in values else values


def _destination(call: ast.Call, owner: dict, bound: dict) -> str:
    """`local`, `external` or `unknown`: where one write call lands."""
    if not isinstance(call.func, ast.Attribute):
        return "unknown"
    receiver = call.func.value
    text = ast.unparse(receiver)
    if text.startswith(("sys.", "self.wfile")) or text.endswith((".stdin", ".stdout", ".stderr")):
        return "local"
    values = _bound_to(receiver, owner, bound) or (
        [receiver] if isinstance(receiver, ast.Call) else [])
    sources = [ast.unparse(value) for value in values]
    if values and all(map(_is_local_value, values)) and not any(
            _REMOTE_PATH.search(source) or source.startswith("open(") and _EXTERNAL.search(source)
            for source in sources):
        return "local"
    return "external" if any(map(_EXTERNAL.search, (text, *sources))) else "unknown"


_PROCESS_CALLS = {
    "os": re.compile(r"system|popen|startfile|(posix_)?spawn\w*|exec[lv]\w*"),
    "subprocess": re.compile(r"run|call|check_call|check_output|Popen|getoutput|getstatusoutput"),
}
# Methods of asyncio and of its event loop, under whatever name they are reached.
_ASYNC_PROCESS = frozenset({
    "create_subprocess_exec", "create_subprocess_shell", "subprocess_exec", "subprocess_shell",
})


def _process_names(tree: ast.AST) -> set[str]:
    """How the script spells a call that starts a process through `os` or `subprocess`."""
    modules: dict[str, str] = {}
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update((alias.asname or alias.name, alias.name) for alias in node.names
                           if alias.name in _PROCESS_CALLS)
        elif isinstance(node, ast.ImportFrom) and node.module in _PROCESS_CALLS:
            pattern = _PROCESS_CALLS[node.module]
            for alias in node.names:
                if alias.name == "*":
                    names.update(pattern.pattern.split("|") if node.module == "subprocess"
                                 else ("system", "popen"))
                elif pattern.fullmatch(alias.name):
                    names.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in modules
                and _PROCESS_CALLS[modules[node.value.id]].fullmatch(node.attr)):
            names.add(ast.unparse(node))
    return names


def _write_reach(tree: ast.AST, calls: list[ast.Call]) -> str | None:
    """`external` when one of `calls` certainly writes outside the script, `unknown` when it cannot be told
    (a process it starts included: a command line tool can write remotely), else None."""
    processes = _process_names(tree)
    owner = _owners(tree, (*_FUNCTIONS, ast.Lambda))
    bound = _bindings(tree, owner)
    reach: set[str] = set()
    for node in calls:
        if ast.unparse(node.func) in processes or _call_name(node.func) in _ASYNC_PROCESS:
            reach.add("unknown")
        elif _call_name(node.func) in _WRITE_METHODS:
            reach.add(_destination(node, owner, bound))
    return next((item for item in ("external", "unknown") if item in reach), None)


def check_unarmed_write(inventory: Inventory) -> list[Finding]:
    """Potential external writes need a parser flag that visibly arms them."""
    findings: list[Finding] = []
    untold: list[str] = []
    for entry in inventory.entry_points:
        if entry.language != "python":
            continue
        tree = _tree(inventory, entry)
        if tree is None or not _has_session_or_client_import(tree) or not _has_write_call(tree):
            continue
        if _has_parser_and_arming_flag(tree):
            continue
        guards = _preview_guards(tree)
        reach = _write_reach(tree, _uncovered_calls(tree, guards))
        if reach == "external" and not guards:
            findings.append(_finding(
                "op-unarmed-write",
                f"entry point `{entry.path}` can write through a session/client without an arming flag",
                path=entry.path, entry_point=entry.path,
            ))
        elif reach:
            untold.append(entry.path)
    if untold:
        findings.append(Finding(
            "op-unarmed-write", "warning",
            f"{len(untold)} entry point(s) may write outside without being armed, through a receiver "
            f"or a process that cannot be told local from remote, or past what a preview guard "
            f"clearly covers: {', '.join(sorted(untold))}"))
    return findings


def check_orphan(inventory: Inventory) -> list[Finding]:
    """Every entry point needs a lifecycle, and archived rows belong under `_archive/`."""
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        in_archive = _ARCHIVE_PART in Path(entry.path).parts
        if entry.lifecycle is None:
            findings.append(_finding(
                "op-orphan",
                f"entry point `{entry.path}` has no declared lifecycle",
                path=entry.path, entry_point=entry.path,
            ))
        elif entry.lifecycle == "archived" and not in_archive:
            findings.append(_finding(
                "op-orphan",
                f"archived entry point `{entry.path}` is outside `_archive/`",
                path=entry.path, entry_point=entry.path,
            ))
    return findings


def check_no_router(inventory: Inventory) -> list[Finding]:
    """The configured router must resolve to one supported file."""
    if inventory.router.exists and inventory.router.kind:
        return []
    return [_finding(
        "op-no-router",
        "the configured canonical router does not exist or is not a supported router",
        path=inventory.router.path,
    )]


def _function_spans(tree: ast.AST) -> list[tuple[int, int, int]]:
    spans: list[tuple[int, int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append((node.lineno, getattr(node, "end_lineno", node.lineno), node.col_offset))
    return spans


def _comment_is_call(comment: str) -> bool:
    source = comment.partition("#")[2].strip()
    if not source:
        return False
    try:
        expression = ast.parse(source, mode="eval")
    except SyntaxError:
        return False
    return isinstance(expression.body, ast.Call)


def check_disabled_check(inventory: Inventory) -> list[Finding]:
    """Find call-shaped comments inside AST-identified entry-point control flow."""
    findings: list[Finding] = []
    for entry in inventory.entry_points:
        if entry.language != "python":
            continue
        script = _script(inventory, entry)
        if script is None:
            continue
        source, tree = script
        spans = _function_spans(tree)
        try:
            tokens = tokenize.generate_tokens(io.StringIO(source).readline)
            for token in tokens:
                if token.type != tokenize.COMMENT or not _comment_is_call(token.string):
                    continue
                line, column = token.start
                if any(start <= line <= end and column > indent
                       for start, end, indent in spans):
                    findings.append(_finding(
                        "op-disabled-check",
                        f"entry point `{entry.path}` comments out a verification call",
                        path=entry.path, entry_point=entry.path,
                    ))
        except (IndentationError, tokenize.TokenError):
            continue
    return findings


CHECKS: tuple[Callable[[Inventory], list[Finding]], ...] = (
    check_undocumented,
    check_registry_stale,
    check_adhoc_root,
    check_untyped_exit,
    check_unarmed_write,
    check_orphan,
    check_no_router,
    check_unreadable_script,
)

AST_CHECK_REGISTRY = register_checks(*(tuple((check.__name__, check) for check in CHECKS)))
CHECK_REGISTRY = register_checks(
    *(tuple((check.__name__, check) for check in CHECKS) +
      (("disabled-check", check_disabled_check),))
)


def run_ast_checks(inventory: Inventory) -> list[Finding]:
    """Run the eight non-tokenize checks in their stable code order."""
    return AST_CHECK_REGISTRY.run(inventory)


def run_checks(inventory: Inventory) -> list[Finding]:
    """Run all nine checks in the declared registry order."""
    return CHECK_REGISTRY.run(inventory)
