"""Every command a message suggests is pasted by someone: what the store or the repository put in it
stays one word (spec 2878). Each producer is walked with hostile text."""
from __future__ import annotations

import ast
import functools
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401

from quenching.git import backmerge, build_policy, pull, window
from quenching.mcp import catalog, coverage
from quenching.mcp import cli as mcp_cli
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import doctor, runset

EVIL = "a;touch${IFS}PWNED"


def words(command: str) -> list[str]:
    """The words a shell reads; a `;` outside quotes comes out as a word of its own."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    return list(lexer)


class SuggestedCommands(unittest.TestCase):
    def one_word(self, command: str, *values: str):
        got = words(command)
        self.assertNotIn(";", got, command)
        for value in values:
            self.assertTrue(any(value in w for w in got), (value, command))

    def milestone_remedy(self, ident: str) -> str:
        backend = SimpleNamespace(list_specs=lambda phase: [{"id": 1}],
                                  read_specs=lambda ids: {"1": {"id": 1, "frontmatter":
                                                                {"milestones": [ident]}}})
        cfg = {"milestones": [], "classesOfService": {"expedite": {"wipLimit": 1},
                                                      "fixed-date": {"leadDays": 1}}}
        service = {"classOfService": "standard", "due": None, "dueVia": None, "dueState": None}
        with mock.patch.object(doctor, "open_backend", return_value=(backend, None)), \
                mock.patch.object(doctor, "load_scope"), \
                mock.patch.object(doctor, "unread_milestone", return_value=False), \
                mock.patch.object(doctor, "spec_service", return_value=service):
            found = doctor._service_findings(".", cfg)
        return next(f["remedy"] for f in found if f["code"] == "sp-milestone-unknown")

    def test_doctor_milestone(self):
        for command in re.findall(r"`(cq [^`]*)`", self.milestone_remedy(EVIL)):
            self.one_word(command)
        self.assertIn("--remove=-x", words(self.milestone_remedy("-x").split("`")[1]))

    def test_doctor_okr_and_project(self):
        issue = {"code": "x", "message": "m", "id": EVIL}
        with mock.patch.object(doctor, "issues", return_value=[issue]), \
                mock.patch.object(doctor.projects, "issues", return_value=[issue]):
            found = doctor._okr_findings(".", {"backend": "files"}) \
                + doctor._project_findings(".", {"backend": "files"})
        self.assertEqual(2, len(found))
        for finding in found:
            self.one_word(finding["remedy"].split("`")[1], EVIL)

    def test_push_before_the_pr(self):
        self.one_word(pull._head_missing(EVIL, "up;id")["remedy"], EVIL, "up;id")

    def test_the_az_remedy(self):
        verdict = {"state": "absent", "repositoryId": "r"}
        url = "https://dev.azure.com/o/$(touch%20B)/_git/r"
        warning = build_policy.describe(verdict, url, "$(touch B2)")[1]
        got = shlex.split(warning[warning.index("az repos"):])
        self.assertIn("--branch=$(touch B2)", got)
        self.assertIn("'--branch=$(touch B2)'", warning)

    def test_the_window_close_hint(self):
        held = {"spec": "1;touch W", "members": [], "openedAt": "t", "openedBy": "a"}
        hint = window._close_command(held["spec"])
        self.one_word(hint, "1;touch W")

    def test_back_merge_recipe(self):
        for command in backmerge.recipe("o;id", "r;id", "i;id"):
            if command.startswith(("git ", "cq ")):
                command = command.replace("<title>", "t").replace("<body>", "b")
                got = words(command.replace("git add them, git commit", ""))
                self.assertNotIn(";", got, command)

    def test_store_recovery(self):
        fake = SimpleNamespace(mirror_dir=None, remote="o;id", branch="b;id",
                               _git=lambda *a: (0, b"git version 2.40.0"))
        self.one_word(GitBackend._recovery(fake).split("`")[1], "o;id", "b;id")

    def test_abandoned_dependency_exit(self):
        dep = {"phase": "archive", "frontmatter": {"outcome": "abandoned"}}
        index = SimpleNamespace(infos={EVIL: dep, "2": {"frontmatter": {"dependsOn": [EVIL]}}})
        row = {"spec": "2", "waitingOn": [EVIL]}
        with mock.patch.object(runset, "deps_of", return_value=[EVIL]):
            runset._say_abandoned(index, {}, row)
        self.one_word(row["exit"].split("`")[1], EVIL)


class McpPushRoot(unittest.TestCase):
    """The call a refusal of `pr_create` suggests, asked for through the MCP surface."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_CONFIG_GLOBAL": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        self.repo, bare = os.path.join(tmp.name, "repo"), os.path.join(tmp.name, "origin.git")
        self.git(tmp.name, "init", "-q", "-b", "main", self.repo)
        self.git(tmp.name, "init", "-q", "--bare", bare)
        self.git(self.repo, "remote", "add", "origin", bare)
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "checkout", "-q", "-b", "feat")
        self.workspace = tmp.name

    def git(self, cwd, *argv):
        subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c",
                        "user.email=t@example.invalid", *argv], check=True, capture_output=True)

    def remedy(self, workspace, **extra) -> str:
        args = {"verb": "pr_create", "base": "main", "head": "feat", "title": "t", "body": "b",
                **extra}
        with mock.patch.object(pull, "_provider", return_value="github"), \
                mock.patch.object(pull, "boards_gate", return_value={}), \
                mock.patch.object(pull, "_gh", side_effect=AssertionError("never opened")):
            got, _ = mcp_cli.surface().call_tool("git_external", args, workspace, None)
        self.assertEqual("git-pr-head-not-on-remote", got.get("code"), got)
        return got["remedy"]

    def test_the_root_of_the_call_is_kept(self):
        self.assertEqual('git_external(verb="push", branch="feat", root="repo")',
                         self.remedy(self.workspace, root="repo"))

    def test_a_call_without_root_gains_none(self):
        self.remedy(self.workspace, root="repo")
        self.assertEqual('git_external(verb="push", branch="feat")', self.remedy(self.repo))


# A command word followed by what a command line holds, up to an interpolated value: words, options,
# `<placeholders>` and quoted text. Between backticks anything may stand between them.
_SUGGESTED = re.compile(r"(?<![\w./-])(?:cq|git|gh|az) (?:(?:[a-z][\w-]*|--?[A-Za-z][\w-]*|--|<[^<>]*>|\x00"
                        r"|\"[^\"`\n]*\"|'[^'`\n]*')(?:[ =/]|$)[\"']?)*"
                        r"(?:\"[^\"`\n\x00]*|'[^'`\n\x00]*|[\"'])?\x00")
_TICKED = r"(?<=`)(?:[^`\n \x00]*/)?(?:cq|git|gh|az) [^`\n\x00]*\x00"
_COMMAND = re.compile(r"(?:\S*/)?(?:cq|git|gh|az)(?: |$)")
_HELPERS = ("shell_line", "mcp_call")        # and `shlex.quote`, `shlex.join`
_INTEGER = "a spec number"
_OWN = "a name from cq's own tables"
_SAID = "says what happened: nothing to paste"
# why -> file -> each command line as written that needs no quoting. A reworded line, or a new one
# that reuses a name, is judged again. An UPPER_CASE constant needs no entry.
_WHY = {
    _INTEGER: {
        'portal/panels/tarefas.py': [      # checked by `spec_ref`, or read from the store
         'cq specs status --epic {epic_id} --effort --json',
         'cq specs effort {spec_id} --json',
         "cq specs status {status['id']} --json",
         "cq specs show {status['id']} --json",
         'cq specs record {spec_id} approved --set=by=human',
         'cq specs record {status[\'id\']} approved --revoke "<motivo>"',
        ],
        'specs/commands/delegate.py': [
         '.agents/quenching/bin/cq specs show {spec_id} --full',
         '.agents/quenching/bin/cq specs task --spec {spec_id} --check <task-id> --subject '
         '"<subject>" --commit <sha>',
        ],
        'specs/commands/create.py': [
         'cq specs validate {target}',
        ],
        'specs/commands/doctor.py': [
         'cq specs record {sid} integrationDecision --set decision=include',
         'cq specs due {sid} <YYYY-MM-DD>',
        ],
        'specs/commands/granular.py': [
         'cq specs findings --spec {spec}',
         'cq specs section {obj[\'id\']} "<Heading>,<Heading>"',
         "cq specs show --spec {obj['id']} --task <id>   (--full for the whole document)",
        ],
        'specs/commands/next.py': [
         "cq specs validate --spec {info['id']}",
        ],
        'specs/commands/promote.py': [
         'cq specs record {sid} merge --set strategy=<strategy> --set subject=<merge '
         'subject>',
         'cq specs promote {sid} --outcome abandoned',
         "cq git worktree acquire --branch plan/{sid}-<new-name> {shell_line(['--base', "
         'base])} --spec {sid}',
         'cq specs task {sid} --check <task>',
         'cq specs promote {sid} --to archive --outcome done',
         "cq specs record {info['id']} pr --set number=<n>",
         "cq specs task {info['id']}",
         "cq specs promote {info['id']} --to archive --outcome done --force",
         "cq specs promote {info['id']} --to archive --outcome abandoned",
        ],
        'specs/commands/read.py': [
         "cq specs validate --spec {obj['id']}",
        ],
        'specs/commands/task.py': [
         "cq specs finding-new --stage build --spec {info['id']}",
         "cq specs status --spec {info['id']}",
        ],
        'specs/commands/validate.py': [
         'cq specs promote {spec_id} --outcome abandoned',
         'cq specs record {spec_id} merge --set strategy=<strategy> --set '
         'subject=<subject>',
         'cq specs promote {spec_id} --outcome done',
        ],
    },
    "a spec number or full shas, both matched by a regex": {
        'git/inventory.py': [
         "git revert {mainline}{' '.join(order)}",
         'git commit --allow-empty -m "settle {who}" {lines}',
         "git cherry-pick -x --allow-empty --keep-redundant-commits {' '.join(pending)}",
         'git commit --allow-empty -m "declare {who} already promoted" {\' \'.join((f\'-m '
         '"(cherry picked from commit {sha})"\' for sha in group))}',
        ],
    },
    "a constant of the deploy, or a count of its files": {
        'deploy/cli.py': [
         'git tracks {len(tracked)} bytecode file(s) under {folder}/, which the '
         'generated {folder}/.gitignore does not untrack; run ',
         'git rm -r --cached --ignore-unmatch -- {specs}',
        ],
    },
    _OWN: {
        'common/output.py': [
         'cq {command}',
        ],
        'components/cq_calls.py': [
         'cq {tokens[0]}',
        ],
        'components/mcp_citations.py': [
         "cq {' '.join(cli)}",
        ],
        'deploy/citations.py': [
         "cq {row.pillar} {' '.join(row.path)}",
        ],
        'mcp/catalog.py': [
         "cq {row.pillar} {' '.join(row.path)}",
        ],
        'mcp/grouped.py': [
         'cq {pillar}',
        ],
        'session/commands/digest.py': [
         'cq {verb}',
        ],
        'specs/commands/doctor.py': [
         'cq specs {verb} <id>',
        ],
        'specs/commands/fields.py': [
         'cq specs {verb}',
        ],
    },
    _SAID: {
        'common/identity.py': [
         'git var {var}',
        ],
        'common/worktree_list.py': [
         "git listed {row['path']}, which is not a registered worktree",
        ],
        'components/bench_cycle.py': [
         "git {' '.join(args)}: {without_credentials(result.stderr).strip()[:300]}",
        ],
        'config/__init__.py': [
         'cq config {verb} works on {config_name_for(resolve_root(args.root))}, and '
         '{PROVIDER_ENV}={provider.name} is active',
        ],
        'git/commit.py': [
         'git commit exited {done.returncode}: {detail}',
        ],
        'git/promotion.py': [
         "git cannot tell whether applying {', '.join(unsure)} would change the primary "
         '(',
        ],
        'git/carried.py': [
         'git log exited {code}',
        ],
        'git/pull.py': [
         'az reads a {at} value starting with ',
         'git exited {code}',
         'az exited {code}',
        ],
        'git/refresh.py': [
         'git refused the fast-forward in {holder}: {err.strip()}',
        ],
        'git/release.py': [
         'git could not read the tags of {args.remote}',
         'git could not read {args.remote}: {_shown(err.strip())}',
        ],
        'git/release_status.py': [
         'git could not read the refs of {remote}: {err.strip()}',
        ],
        'git/window.py': [
         'git could not move {REF}: {(err or out).strip()}',
        ],
        'specs/backends/git.py': [
         "git store needs a '{DEFAULT_REMOTE}' remote in {normalize_paths(repo)}; no "
         'spec was read or written',
         'git var {var}',
         "git did not answer for '{ref}': {err.strip() or code}",
         "git did not say whether '{self.pending_ref}' holds unsent writes ({err.strip()"
         ' or code}); any that it holds stay local to this clone — run ',
         "git did not say what '{self.tracking_ref}' holds ({err.strip() or code})",
        ],
        'specs/claims.py': [
         "git could not move {ref}: {said or f'git push exited {code}'}",
         'git push exited {code}',
        ],
        'specs/finding_return.py': [       # why the return stays, as `Kept` tells it
         'git {argv[0]} exited {run.returncode}',
         'git {*GIT_NEEDED}.{*GIT_NEEDED} or newer',
        ],
    },
    "a hook's own words: a fixed verb, a matched spec id, or the command it refused": {
        'hooks/guard-shell.py': [
         'az repos pr {args[1]} --bypass-policy',
         'gh pr edit --base {release}',
         'git {subcommand}',
        ],
        'hooks/spec-pointer.py': [
         'cq specs status {spec}',
        ],
    },
    "the portal's own placeholder, in the language of the page": {
        'portal/panels/portfolio.py': [
         "cq specs status {tr('<épico>')} --json",
        ],
    },
    "already built by the helper, a line above": {
        'hooks/warn-surface-version.py': [      # `word` is `shlex.quote(ref)`
         'git merge {word}',
         'git rebase {word}',
        ],
        'specs/claims.py': [
         'git could not move {ref}: the pre-push hook {said} — to see its whole output, run in '
         'this worktree (it publishes nothing): {again}',
        ],
    },
}
_EXCEPTIONS = {(name, line) for files in _WHY.values()
               for name, lines in files.items() for line in lines}


def _called(node) -> str:
    return ast.unparse(node.func) if isinstance(node, ast.Call) else ""


def _quoted(node) -> bool:
    name = _called(node)
    return name in ("shlex.quote", "shlex.join") or name.rsplit(".", 1)[-1] in _HELPERS


def _filled(template: str, spec: str, values: list) -> list:
    """`template` as text and values, in the order its `spec` places take them."""
    parts, given = [], iter(values)
    for index, piece in enumerate(re.split(spec, template)):
        parts.append(next(given, values[-1] if values else piece) if index % 2 else piece)
    return parts


def _is_text(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _parts(node) -> list:
    return [node.value] if _is_text(node) else composed(node) or [node]


def composed(node) -> list | None:
    """A string a command puts together, as its texts and the expressions between them."""
    if isinstance(node, ast.JoinedStr):
        return [p.value for p in node.values]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        joined = _parts(node.left) + _parts(node.right)
        return joined if any(isinstance(p, str) for p in joined) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _is_text(node.left):
        right = node.right
        return _filled(node.left.value, r"(%(?:\([^)]*\))?[#0 +-]*[\d*]*(?:\.\d+)?[diouxXeEfgGcrsa])",
                       list(right.elts) if isinstance(right, ast.Tuple) else [right])
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    base = node.func.value
    if node.func.attr == "format" and _is_text(base):
        return _filled(base.value, r"(\{[^{}]*\})", [*node.args, *(k.value for k in node.keywords)])
    if node.func.attr == "join" and _is_text(base) and len(node.args) == 1 \
            and isinstance(node.args[0], (ast.List, ast.Tuple)):
        joined = []
        for element in node.args[0].elts:
            joined += [base.value] if joined else []
            joined += [element] if isinstance(element, ast.Starred) else _parts(element)
        return joined
    return None


def _command_constants(tree) -> dict[str, str]:
    """The names a module gives to a command word, as `CQ = "cq specs"`."""
    return {target.id: node.value.value for node in getattr(tree, "body", [])
            if isinstance(node, ast.Assign) and _is_text(node.value) and _COMMAND.match(node.value.value)
            for target in node.targets if isinstance(target, ast.Name)}


def suggested_values(tree) -> list[tuple[str, str]]:
    """(the command as written, the value) for each value a command interpolates without a helper."""
    commands = _command_constants(tree)
    found, pending = [], [tree]
    while pending:
        node = pending.pop()
        parts = composed(node)
        if parts is None:
            pending += ast.iter_child_nodes(node)
            continue
        parts = [commands.get(p.id, p) if isinstance(p, ast.Name) else p for p in parts]
        values = [p for p in parts if not isinstance(p, str)]
        pending += values
        text = "".join(p if isinstance(p, str) else "\0" for p in parts)
        seen = set()
        matches = [*re.finditer(_TICKED, text), *_SUGGESTED.finditer(text)]
        for match in sorted(matches, key=lambda match: match.start()):
            said = match[0] + text[match.end():match.end() + 60].split("`")[0]
            if not text[:match.start()].endswith("`") and re.search(r"\b(?:failed|timed out)\b", said):
                continue        # unquoted and says what ran: it suggests nothing
            start = text[:match.start()].count("\0")
            line = text[match.start():].split("`")[0].split("\n")[0]
            written = iter(values[start:])
            shown = re.sub("\0", lambda _: "{" + ast.unparse(next(written)) + "}", line)
            for index in range(start, start + line.count("\0")):
                value = values[index]
                if index in seen or getattr(value, "id", "").isupper() or _quoted(value):
                    continue
                seen.add(index)
                found.append((shown, ast.unparse(value)))
    return found


_CALLED = re.compile(r"(?:^|`|/bin/)cq ([a-z][\w-]*(?: [a-z][\w-]*)*)(?![\w:-])")   # `x:` is a label


@functools.cache
def _verbs(group: str):
    """The verbs of one group, its parser built once; None for a group that takes none."""
    verbs = catalog._subparsers(catalog._pillar_parser(group))
    return None if verbs is None else frozenset(verbs.choices)


def _exists(words: list[str]) -> bool:
    """Whether the group and the verb that open `words` are ones the launcher takes."""
    if words[0] == "doctor" or words[0] in coverage.ROUTER_VERBS:
        return True
    if words[0] not in catalog.router().PILLARS:
        return False
    verbs = _verbs(words[0])
    return len(words) == 1 or verbs is None or words[1] in verbs


def unknown_commands(tree) -> list[str]:
    """Each `cq` command a string of the module names that the launcher does not take."""
    commands, found, pending = _command_constants(tree), [], [tree]
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  and node.body and isinstance(node.body[0], ast.Expr)}
    while pending:
        node = pending.pop()
        parts = composed(node) or ([node.value] if _is_text(node) and id(node) not in docstrings else None)
        if parts is None:
            pending += ast.iter_child_nodes(node)
            continue
        parts = [commands.get(p.id, p) if isinstance(p, ast.Name) else p for p in parts]
        pending += [p for p in parts if not isinstance(p, str)]
        text = "".join(p if isinstance(p, str) else "\0" for p in parts)
        found += [f"cq {m[1]}" for m in _CALLED.finditer(text) if not _exists(m[1].split())]
    return found


@functools.cache
def sources():
    """(name, tree) of every file whose messages are read: the shipped package, by its path inside it,
    and the hooks, as `hooks/<file>`."""
    package = pathlib.Path(pull.__file__).parents[1]
    hooks = package.parents[1] / "hooks"
    return tuple((path.relative_to(root).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
                 for root, files in ((package, package.rglob("*.py")), (hooks.parent, hooks.glob("*.py")))
                 for path in sorted(files))


class NoCommandIsBuiltByHand(unittest.TestCase):
    """What the scan does not read: a command assembled with `+=`; an argv list held in a variable
    and joined later; a command whose words a `join` over a generator puts together; a command word
    from a variable or from a constant of another module; outside backticks, a command with unquoted
    punctuation before its first value; and a line without backticks that goes on to say "failed" or
    "timed out", taken for a report of what ran."""

    def values(self, code: str) -> list[str]:
        return sorted(value for _, value in suggested_values(ast.parse(code)))

    def test_the_scan_sees_each_form(self):
        code = ('f"run `git push {a}` then {b}"; "cq x --y={}".format(c); f"git {d} failed: {e}"\n'
                '"git push %s" % g; "git merge %(x)s" % h; "git rm " + i; "run `cq x " + j + "`"\n'
                '" ".join(["git", "push", k]); "git add " + " ".join(m); f"git add {os.path.join(n)}"')
        self.assertEqual(["' '.join(m)", "a", "c", "g", "h", "i", "j", "k", "os.path.join(n)"],
                         self.values(code))

    def test_the_helpers_are_not_reported(self):
        self.assertEqual([], self.values(
            'f"git push {shell_line(a)} {shlex.quote(b)}"; "git add " + shlex.join(c)'))

    def test_an_exception_holds_for_its_line_only(self):
        said = [line for line, _ in suggested_values(ast.parse(
            'f"`cq specs task {sid}`"; f"`cq specs section {sid}`"'))]
        self.assertEqual(["cq specs section {sid}", "cq specs task {sid}"], sorted(said))

    def test_a_reworded_command_is_still_read(self):
        code = ("""f'`git commit -m "settle: {a}"`'; f'git commit -m "settle: {b}" {c}'\n"""
                'f"`git push origin HEAD:{d}`"; f"`git log v1.2 {e}`"')
        self.assertEqual(["a", "b", "c", "d", "e"], self.values(code))

    def test_a_command_word_from_a_constant_is_read(self):
        self.assertEqual(["a"], self.values('CQ = "cq specs"\nf"{CQ} due {a}"'))

    def test_the_hooks_are_read(self):
        self.assertIn("hooks/guard-shell.py", [name for name, _ in sources()])

    def test_the_source(self):
        found = {}
        for name, tree in sources():
            for line, value in suggested_values(tree):
                found.setdefault((name, line), set()).add(value)
        self.assertEqual({}, {key: found[key] for key in found.keys() - _EXCEPTIONS},
                         "Quote each value with `shell_line`, or add the line to `_WHY` with a reason.")
        self.assertEqual(set(), _EXCEPTIONS - found.keys(), "an exception nothing needs")


class EverySuggestedCommandExists(unittest.TestCase):
    """Read: `cq` opening a string or a backtick, or called by its launcher path. Only the group and
    the verb are checked, not options or arguments; a command named mid-sentence is not read."""

    def test_the_check_sees_an_unknown_command(self):
        code = ('CQ = "cq specs"\nf"`cq record {a} approved`"; "cq specs recrd x"; f"`{CQ} recorde`"\n'
                '"`cq doctor --x`, `cq deploy --write`, `cq specs` and `cq specs record`"')
        self.assertEqual(["cq record", "cq specs recorde", "cq specs recrd x"],
                         sorted(unknown_commands(ast.parse(code))))

    def test_the_source(self):
        found = {(name, command) for name, tree in sources() for command in unknown_commands(tree)}
        self.assertEqual(set(), found, "Name a group and a verb that `cq <group> --help` lists.")


if __name__ == "__main__":
    unittest.main()
