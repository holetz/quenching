"""`cq bootstrap`, the per-user setup: read-only `--check`, listed and backed-up
`--write`, idempotence, and JSON with comments left alone.

Every run is a child with an environment built from scratch, every home under one temporary folder,
and an audit hook (`GUARD`) that stops it at a write outside that folder, a connection or a command
other than `git` and the stand-ins. No test reads the person's own home."""

import _paths  # noqa: F401
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.common import access  # noqa: E402
from quenching.deploy import opencode_rules  # noqa: E402
from quenching.deploy import tree as deploy_tree  # noqa: E402

MODULE = "assets/bin/quenching/deploy/bootstrap.py"
POSIX = os.name != "nt"


# Runs the script given as argv[2] under an audit hook: argv[1] is the only folder it may write in,
# and the only one, `git` aside, a command may come from.
GUARD = r"""
import os, runpy, shutil, sys

root = os.path.realpath(sys.argv[1])
git = os.path.realpath(shutil.which("git") or "git")
WRITES = {"os.mkdir": (0,), "os.rename": (0, 1), "os.remove": (0,), "os.rmdir": (0,),
          "os.link": (0, 1), "os.symlink": (1,), "os.chmod": (0,), "os.chown": (0,),
          "os.truncate": (0,), "os.utime": (0,), "shutil.rmtree": (0,), "shutil.move": (0, 1)}


def inside(path):
    path = os.path.join(os.path.realpath(os.path.dirname(os.fsdecode(path)) or "."),
                        os.path.basename(os.fsdecode(path)))
    return path == root or path.startswith(root + os.sep)


def refuse(event, what):
    sys.stderr.write(f"GUARD: {event} {what}\\n")
    sys.stderr.flush()
    os._exit(97)


def hook(event, args):
    if event == "open":
        path, _mode, flags = args
        writes = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
        if writes and not isinstance(path, int) and path != os.devnull and not inside(path):
            refuse(event, path)
    elif event in WRITES:
        for at in WRITES[event]:
            if not isinstance(args[at], int) and not inside(args[at]):
                refuse(event, args[at])
    elif event.startswith("socket.") and event not in ("socket.__new__", "socket.gethostname"):
        refuse(event, args[1:])
    elif event in ("subprocess.Popen", "os.posix_spawn"):  # `subprocess` may start its child by the second
        found = shutil.which(os.fsdecode(args[0])) or os.fsdecode(args[0])
        if not inside(found) and os.path.realpath(found) != git:
            refuse(event, args[1])
    elif event in ("os.system", "os.exec", "os.spawn"):
        refuse(event, args[0])


sys.argv = sys.argv[2:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))  # as the interpreter does for a script it is given
sys.addaudithook(hook)
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def module():
    """The names of the module, loaded apart so that a test may replace them."""
    path = PLUGIN_ROOT / MODULE
    namespace = {"__name__": "bootstrap_under_test", "__file__": str(path)}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
    return namespace


def guarded(root, script, *args, env):
    return subprocess.run([sys.executable, "-I", "-B", "-c", GUARD, str(root), str(script), *args],
                          env=env, cwd=root, capture_output=True, text=True, encoding="utf-8")


class Machine:
    """A throwaway home, repository and PATH, with a deployed payload of its own under it."""

    def __init__(self, harnesses, vscode=False, version="test", beside=None, plugins=False):
        """`beside`: another machine whose home and PATH this repository shares. `plugins` False: a
        person who already left both OpenCode plugins out, so no other item's test installs them."""
        self._tmp = tempfile.TemporaryDirectory() if beside is None else None
        self.root = pathlib.Path(self._tmp.name) if beside is None else beside.root
        self.home, self.bin = self.root / "home", self.root / "bin"
        self.repo = self.root / ("repo" if beside is None else "other")
        for folder in (self.home, self.repo, self.bin):
            folder.mkdir(parents=True, exist_ok=True)
        payload = self.repo / ".agents" / "quenching"
        shutil.copytree(PLUGIN_ROOT / "assets" / "bin", payload / "assets" / "bin",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(PLUGIN_ROOT / "assets" / "modules.json", payload / "assets")
        (payload / "assets/bin/quenching/common/version.py").write_text(f"VERSION = {version!r}\n", encoding="utf-8")
        self.launcher = payload / "bin" / "cq"
        self.launcher.parent.mkdir()
        self.launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        self.launcher.chmod(0o755)
        self.script, self.entry = payload / MODULE, payload / "assets" / "bin" / "cq"
        (self.repo / ".agents" / ".quenching-deploy.json").write_text(
            json.dumps({"harnesses": harnesses or ["none"], "version": version}), encoding="utf-8")
        self.backups = self.home / ".local" / "share" / "quenching" / "backups"
        if vscode:
            (self.repo / ".agents" / "quenching.json").write_text(
                json.dumps({"shared": {"workspace": {"vscode": True}}}), encoding="utf-8")
        if "opencode" in harnesses:
            for name in deploy_tree.BANDS:
                for rel, (data, _mode) in deploy_tree.band_plugin_files(PLUGIN_ROOT, name).items():
                    path = self.repo / ".agents" / "quenching" / "assets" / name / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
            if not plugins:
                state = self.home / ".local" / "share" / "quenching" / "plugins" / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text('{"quenching-cache": "removed", "quenching-quota": "removed"}', encoding="utf-8")
        self.launcher_dir = self.home / ".local" / "bin"
        self.on_path = [str(self.launcher_dir)]
        self.calls = self.root / "calls.txt"
        self.forbidden = self.root / "forbidden.txt"
        self.env = {}
        if beside is None and POSIX:
            (self.bin / "git").symlink_to(shutil.which("git"))
            for name in ("npm", "opencode"):
                self.fake(name, self.forbidden)
            self.fake("python3").write_text("#!/bin/sh\necho /stand-in/python3\n", encoding="utf-8")

    def fake(self, name, record=None):
        """A stand-in executable on PATH that records its argv."""
        path = self.bin / name
        path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{record or self.calls}"\n', encoding="utf-8")
        path.chmod(0o755)
        return path

    def environment(self):
        """Every home the script or a child of it may look for, and nothing inherited."""
        home = self.home
        return {"HOME": str(home), "USERPROFILE": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_HOME": str(home / ".local" / "share"),
                "XDG_STATE_HOME": str(home / ".local" / "state"),
                "XDG_CACHE_HOME": str(home / ".cache"),
                "APPDATA": str(home / "AppData" / "Roaming"),
                "LOCALAPPDATA": str(home / "AppData" / "Local"),
                "CLAUDE_CONFIG_DIR": str(home / ".claude"),
                "QUENCHING_OPENCODE_DB": str(home / "no-opencode.db"),
                "PATH": os.pathsep.join([*self.on_path, str(self.bin)]), **self.env}

    def run(self, *args):
        done = guarded(self.root, self.entry, "bootstrap", *args, env=self.environment())
        if done.returncode == 97 or self.forbidden.exists():
            raise AssertionError(f"the script left its sandbox: {done.stderr}"
                                 + (self.forbidden.read_text() if self.forbidden.exists() else ""))
        return done

    def tree(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*"))

    def close(self):
        if self._tmp:
            self._tmp.cleanup()


@unittest.skipUnless(POSIX, "the POSIX stand-ins")
class TheGuard(unittest.TestCase):
    """The proof that no test of the script touches the person's machine: the hook does fire."""

    def attempt(self, code):
        """`code`, run as the script is, with `outside` a second temporary folder."""
        with tempfile.TemporaryDirectory() as outside:
            machine = Machine([])
            self.addCleanup(machine.close)
            script = machine.root / "attempt.py"
            script.write_text(f"import os, pathlib, shutil, socket, subprocess\n"
                              f"outside = pathlib.Path({outside!r})\n"
                              f"inside = pathlib.Path({str(machine.home)!r})\n{code}\n", encoding="utf-8")
            done = guarded(machine.root, script, env=machine.environment())
            self.assertEqual([], os.listdir(outside))
            return done

    def test_a_write_a_connection_or_a_command_outside_stops_the_run(self):
        for code in ("(outside / 'x').write_text('x')", "open(outside / 'x', 'a')",
                     "(outside / 'x').mkdir()", "os.symlink(inside, outside / 'x')",
                     "(inside / 'x').write_text('x'); os.replace(inside / 'x', outside / 'x')",
                     "(inside / 'x').write_text('x'); shutil.copy2(inside / 'x', outside / 'x')",
                     "(inside / 'x').symlink_to(outside); (inside / 'x' / 'y').write_text('x')",
                     "os.chmod(outside, 0o700)", "shutil.rmtree(outside)",
                     "socket.create_connection(('127.0.0.1', 9), 1)",
                     "socket.getaddrinfo('localhost', 80)",
                     "subprocess.run(['/bin/sh', '-c', 'true'])", "os.system('true')",
                     "os.posix_spawn('/bin/sh', ['sh', '-c', 'true'], {})"):
            with self.subTest(code=code):
                done = self.attempt(code)
                self.assertEqual(97, done.returncode, done.stderr)
                self.assertIn("GUARD: ", done.stderr)

    def test_a_write_inside_git_and_a_stand_in_go_through(self):
        done = self.attempt("(inside / 'x').write_text('x'); subprocess.run(['git', '--version'], check=True)\n"
                            "subprocess.run(['python3'], check=True); print(sorted(os.environ))\n"
                            "os.waitpid(os.posix_spawn(shutil.which('python3'), ['python3'], {}), 0)")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertNotIn("USER'", done.stdout)

    def test_a_call_to_npm_or_opencode_fails_the_test(self):
        machine = Machine([])
        self.addCleanup(machine.close)
        machine.script.write_text("import subprocess; subprocess.run(['opencode', '--version'])\n",
                                  encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "opencode --version"):
            machine.run()


@unittest.skipUnless(POSIX, "the POSIX launcher and `#!/bin/sh` stand-ins")
class TheBootstrapScript(unittest.TestCase):
    def machine(self, *args, **kwargs):
        machine = Machine(*args, **kwargs)
        self.addCleanup(machine.close)
        return machine

    def test_check_is_read_only_and_reports_the_launcher(self):
        machine = self.machine(["claude"])
        before = machine.tree()
        done = machine.run("--check")
        self.assertEqual(1, done.returncode, done.stdout)
        self.assertIn("todo   launcher", done.stdout)
        self.assertEqual(before, machine.tree())

    def test_default_mode_is_check(self):
        machine = self.machine([])
        self.assertEqual(1, machine.run().returncode)
        self.assertFalse((machine.launcher_dir / "cq").exists())

    def test_write_lists_before_it_writes_and_is_idempotent(self):
        machine = self.machine([])
        first = machine.run("--write")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        self.assertLess(first.stdout.index("about to write outside the repository"),
                        first.stdout.index("done   launcher"))
        launcher = machine.launcher_dir / "cq"
        self.assertTrue(launcher.stat().st_mode & stat.S_IXUSR)
        self.assertIn(str(machine.repo), launcher.read_text(encoding="utf-8"))
        after = machine.tree()
        second = machine.run("--write")
        self.assertEqual(0, second.returncode)
        self.assertIn("nothing to write", second.stdout)
        self.assertEqual(after, machine.tree())

    def test_a_different_launcher_is_backed_up_before_it_is_replaced(self):
        machine = self.machine([])
        machine.launcher_dir.mkdir(parents=True)
        (machine.launcher_dir / "cq").write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        saved = list(machine.backups.rglob("*cq"))
        self.assertEqual(1, len(saved))
        self.assertEqual("#!/bin/sh\necho mine\n", saved[0].read_text(encoding="utf-8"))
        self.assertIn("exec", (machine.launcher_dir / "cq").read_text(encoding="utf-8"))

    def test_two_repositories_settle_on_one_launcher(self):
        first = self.machine([])
        second = self.machine([], beside=first)
        launcher = first.launcher_dir / "cq"
        self.assertEqual(0, first.run("--write").returncode)
        written = launcher.read_bytes()
        for machine in (second, first, second):
            done = machine.run("--write")
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)
            self.assertIn("nothing to write", done.stdout)
            self.assertEqual(0, machine.run("--check").returncode)
        self.assertEqual(written, launcher.read_bytes())
        self.assertIn(f"runs the `cq` of {first.repo}", second.run("--check").stdout)

    def test_a_rewrite_keeps_a_valid_fallback_and_replaces_one_that_is_gone(self):
        first = self.machine([])
        second = self.machine([], beside=first)
        first.run("--write")
        launcher = first.launcher_dir / "cq"
        written = launcher.read_text(encoding="utf-8")
        launcher.write_text(written.replace("dir=$PWD", "dir=$(pwd)"), encoding="utf-8")
        self.assertIn("todo   launcher", second.run("--check").stdout)
        second.run("--write")
        self.assertEqual(written, launcher.read_text(encoding="utf-8"))
        first.launcher.unlink()
        self.assertIn("todo   launcher", second.run("--check").stdout)
        second.run("--write")
        self.assertIn(f'exec "{second.repo}/', launcher.read_text(encoding="utf-8"))
        self.assertEqual(0, second.run("--check").returncode)

    def test_a_launcher_dir_off_path_is_manual_and_never_edits_a_profile(self):
        machine = self.machine([])
        machine.on_path = []
        done = machine.run("--write")
        self.assertEqual(1, done.returncode)
        self.assertIn("manual launcher-path", done.stdout)
        self.assertFalse((machine.home / ".bashrc").exists())

    def test_the_global_opencode_depth_is_set_in_strict_json(self):
        machine = self.machine(["opencode"])
        config = machine.home / ".config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"experimental": {"todo": True}}), encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout)
        document = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual({"todo": True, "subagent_depth": 4}, document["experimental"])
        self.assertEqual(1, len(list(machine.backups.rglob("*opencode.json"))))

    def test_the_global_files_keep_their_own_lines(self):
        """Only the key the item sets is new: CRLF, LF and mixed endings, tabs and inline arrays stay."""
        for ending, other in (("\r\n", "\r\n"), ("\n", "\n"), ("\r\n", "\n")):
            machine = self.machine(["opencode"], vscode=True)
            opencode = machine.home / ".config" / "opencode" / "opencode.json"
            code = machine.home / ".config" / "Code" / "User" / "settings.json"
            if os.name == "nt" or sys.platform == "darwin":
                code = None  # the user settings live elsewhere there; `opencode.json` covers the edit
            before = (f'{{{ending}\t"list": ["a", "b"],{other}\t"experimental": {{{ending}'
                      f'\t\t"todo": true{ending}\t}}{ending}}}{ending}')
            for path in filter(None, (opencode, code)):
                path.parent.mkdir(parents=True)
                path.write_bytes(before.encode("utf-8"))
            machine.run("--write")
            self.assertEqual(
                before.replace(f'true{ending}\t}}{ending}',
                               f'true,{ending}\t\t"subagent_depth": 4{ending}\t}}{ending}'),
                opencode.read_bytes().decode("utf-8"))
            if code:
                self.assertEqual(
                    before.replace(f'\t}}{ending}}}', f'\t}},{ending}\t"chat.agent.maxRequests": 100{ending}}}'),
                    code.read_bytes().decode("utf-8"))
            written = opencode.read_bytes()
            machine.run("--write")
            self.assertEqual(written, opencode.read_bytes())

    def test_a_global_config_with_comments_is_edited_and_keeps_them(self):
        machine = self.machine(["opencode"])
        config = machine.home / ".config" / "opencode" / "opencode.jsonc"
        config.parent.mkdir(parents=True)
        text = '{\n  // mine\n  "experimental": {"todo": true}\n}\n'
        config.write_text(text, encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("done   opencode-depth", done.stdout)
        self.assertEqual(text.replace("true}", 'true, "subagent_depth": 4}'), config.read_text(encoding="utf-8"))
        self.assertIn("nothing to write", machine.run("--write").stdout)

    def test_no_global_experimental_block_needs_nothing(self):
        machine = self.machine(["opencode"])
        done = machine.run("--check")
        self.assertIn("ok     opencode-depth", done.stdout)

    def retired_config(self, machine, extra=None):
        """A global config that lists a retired plugin, one of the person's and their own checkout of
        the two bands, which exists."""
        root = machine.root / "x"
        self.kept = [str(root / "mine"), f"{root}/integrations/opencode-quota/",
                     str(root / "integrations" / "opencode-cache")]
        for name in ("quota", "cache"):
            package = root / "integrations" / f"opencode-{name}" / "package.json"
            package.parent.mkdir(parents=True)
            package.write_text(json.dumps({"name": f"quenching-{name}-opencode"}), encoding="utf-8")
        config = machine.home / ".config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        self.retired = str(root / "integrations" / "opencode-vitrine")
        document = {"experimental": {"todo": True}, "plugins": [self.retired, *self.kept]}
        document.update(extra or {})
        config.write_text(json.dumps(document), encoding="utf-8")
        return config

    def test_a_retired_plugin_is_only_a_hint_and_the_persons_own_bands_are_kept(self):
        machine = self.machine(["opencode", "claude"])
        machine.fake("claude")
        config = self.retired_config(machine)
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("rerun with --cleanup-plugins", done.stdout)
        for name, entry in zip(("cache", "quota"), reversed(self.kept)):
            self.assertIn(f"ok     opencode-plugins: quenching-{name} — listed in {config} as `{entry}`", done.stdout)
        self.assertNotIn("claude-plugins", done.stdout)
        self.assertFalse(machine.calls.exists(), "the bootstrap ran `claude` without being asked to clean up")
        self.assertEqual([self.retired, *self.kept],
                         json.loads(config.read_text(encoding="utf-8"))["plugins"])

    def test_the_cleanup_unlists_only_the_retired_opencode_plugins_and_backs_the_file_up_once(self):
        machine = self.machine(["opencode"])
        config = self.retired_config(machine)
        original = config.read_text(encoding="utf-8")
        done = machine.run("--write", "--cleanup-plugins")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("todo   opencode-cleanup", done.stdout)
        self.assertNotIn("rerun with --cleanup-plugins", done.stdout)
        document = json.loads(config.read_text(encoding="utf-8"))
        # The restored bands are not retired: the cleanup leaves them listed.
        self.assertEqual(self.kept, document["plugins"])
        self.assertEqual(4, document["experimental"]["subagent_depth"])
        saved = list(machine.backups.rglob("*opencode.json"))
        self.assertEqual(1, len(saved))
        self.assertEqual(original, saved[0].read_text(encoding="utf-8"))
        self.assertIn("nothing to write", machine.run("--write", "--cleanup-plugins").stdout)

    def test_the_cleanup_keeps_the_comments_of_the_config(self):
        machine = self.machine(["opencode"])
        config = machine.home / ".config" / "opencode" / "opencode.jsonc"
        config.parent.mkdir(parents=True)
        text = '{\n  // mine\n  "plugins": ["/x/integrations/opencode-vitrine", "/x/mine"]\n}\n'
        config.write_text(text, encoding="utf-8")
        done = machine.run("--write", "--cleanup-plugins")
        self.assertIn("done   opencode-cleanup", done.stdout)
        self.assertEqual('{\n  // mine\n  "plugins": ["/x/mine"]\n}\n', config.read_text(encoding="utf-8"))

    def test_the_cleanup_uninstalls_only_the_retired_claude_plugins_that_are_installed(self):
        machine = self.machine(["claude"])
        machine.fake("claude")
        plugins = machine.home / ".claude" / "plugins"
        plugins.mkdir(parents=True)
        installed = plugins / "installed_plugins.json"
        installed.write_text(json.dumps({"plugins": {
            "quenching-hud@quenching": [{}], "quenching-cache@quenching": [{}], "other@elsewhere": [{}]}}),
            encoding="utf-8")
        check = machine.run("--check", "--cleanup-plugins")
        self.assertIn("todo   claude-cleanup", check.stdout)
        self.assertFalse(machine.calls.exists(), "--check must not run `claude`")
        machine.run("--write", "--cleanup-plugins")
        calls = machine.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(["claude plugin uninstall quenching-hud@quenching --scope user",
                          "claude plugin uninstall quenching-cache@quenching --scope user"], calls)
        saved = list(machine.backups.rglob("*installed_plugins.json"))
        self.assertEqual(1, len(saved))

    def test_nothing_retired_means_no_cleanup_item_and_no_hint(self):
        machine = self.machine(["claude", "opencode"])
        done = machine.run("--check", "--cleanup-plugins")
        self.assertNotIn("cleanup", done.stdout)
        self.assertNotIn("--cleanup-plugins", machine.run("--check").stdout)

    def test_vscode_items_only_when_declared(self):
        machine = self.machine(["claude"])
        self.assertNotIn("vscode", machine.run("--check").stdout)
        declared = self.machine([], vscode=True)
        declared.fake("code")
        done = declared.run("--write")
        settings = declared.home / ".config" / "Code" / "User" / "settings.json"
        self.assertEqual(100, json.loads(settings.read_text(encoding="utf-8"))["chat.agent.maxRequests"])
        self.assertIn("code --install-extension GitHub.copilot-chat", done.stdout)
        self.assertNotIn("GitHub.copilot;", done.stdout)
        self.assertNotIn("--install-extension GitHub.copilot\n", done.stdout)

    def test_a_built_in_copilot_chat_counts_as_installed(self):
        machine = self.machine([], vscode=True)
        machine.fake("code")
        # the stand-in `code` lives in <root>/bin, so <root> is its install, versioned as on Windows
        extensions = machine.bin.parent / "0a1b2c3d4e" / "resources" / "app" / "extensions" / "copilot"
        extensions.mkdir(parents=True)
        (extensions / "package.json").write_text(
            json.dumps({"publisher": "GitHub", "name": "copilot-chat", "version": "0.76.0"}), encoding="utf-8")
        done = machine.run("--check")
        self.assertIn("ok     vscode-extensions", done.stdout)
        calls = machine.calls.read_text(encoding="utf-8").splitlines()
        self.assertFalse([c for c in calls if "--install-extension" in c], calls)

    def refusing_code(self, machine, message):
        """A `code` that lists nothing and refuses every install with `message`, exit 1."""
        machine.fake("code")
        path = machine.bin / "code"
        path.write_text(path.read_text(encoding="utf-8")
                        + f'case "$*" in *--install-extension*) echo "{message}" >&2; exit 1;; esac\n',
                        encoding="utf-8")

    def test_a_built_in_refusal_counts_as_installed(self):
        machine = self.machine([], vscode=True)
        self.refusing_code(machine, "Error while installing extension github.copilot-chat: Extension "
                                    "'github.copilot-chat' is a built-in extension with version '0.76.0' "
                                    "and cannot be downgraded to version '0.48.1'.")
        done = machine.run("--write")
        self.assertNotEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("done   vscode-extensions", done.stdout)
        self.assertNotIn("failed vscode-extensions", done.stderr)

    def test_a_failed_install_is_manual_not_an_error(self):
        machine = self.machine([], vscode=True)
        self.refusing_code(machine, "network unreachable")
        done = machine.run("--write")
        self.assertNotEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertNotIn("failed vscode-extensions", done.stderr)
        calls = machine.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(["code --install-extension GitHub.copilot-chat"],
                         [c for c in calls if "--install-extension" in c])


class TheDesktopAppIsGone(unittest.TestCase):
    def test_the_check_no_longer_offers_the_desktop_app(self):
        machine = Machine([], version="8.1.0")
        self.addCleanup(machine.close)
        done = machine.run("--check")
        self.assertNotIn("--desktop", done.stdout)
        self.assertNotIn("desktop-app", done.stdout)


class ThePythonItem(unittest.TestCase):
    """`QUENCHING_PYTHON`: the interpreter that really runs, never the WindowsApps alias."""

    STORE = "C:/Users/u/AppData/Local/Microsoft/WindowsApps/python3.exe"
    REAL = "C:/Users/u/AppData/Roaming/uv/python/cpython-3.12/python.exe"

    def load(self, which, runs, windows=False, env=None, registry=None, repo=None):
        namespace = module()
        self.calls = []

        def run(argv):
            self.calls.append(argv)
            return runs.get(tuple(argv[:-2]) if argv[-2:-1] == ["-c"] else tuple(argv))

        namespace["_which"] = which.get
        namespace["_run"] = run
        namespace["WINDOWS"] = windows
        namespace["_user_variable"] = lambda: registry
        if repo is None:
            namespace["registered_prefix"] = lambda: (["python3"], True)
        else:
            namespace["REPO"] = pathlib.Path(repo)
        namespace["os"] = type("os", (), {"environ": env or {}, "path": os.path})
        return namespace

    def test_uv_python_find_wins_and_the_store_alias_is_never_chosen(self):
        ns = self.load({"uv": "/bin/uv", "python3": self.STORE, "python": self.STORE},
                       {("uv", "python", "find"): self.REAL, (self.REAL,): self.REAL})
        self.assertEqual(self.REAL, ns["find_python"]())
        self.assertFalse(any(call[0] == self.STORE for call in self.calls))

    def test_without_uv_py_launcher_then_python(self):
        ns = self.load({"py": "C:/Windows/py.exe", "python": self.STORE},
                       {("py", "-3"): self.REAL})
        self.assertEqual(self.REAL, ns["find_python"]())
        ns = self.load({"python": self.STORE}, {})
        self.assertIsNone(ns["find_python"]())

    @unittest.skipUnless(POSIX, "links the interpreter")
    def test_a_path_with_an_accent_is_read_whole_under_an_ansi_code_page(self):
        with tempfile.TemporaryDirectory() as folder:
            python = pathlib.Path(folder, "Usu\u00e1rio", "python3")
            python.parent.mkdir()
            python.symlink_to(sys.executable)
            with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
                self.assertEqual(str(python), module()["python_runs"]([str(python)]))

    def test_an_alias_that_reports_a_windowsapps_executable_is_refused(self):
        ns = self.load({"python": "C:/tools/python.exe"}, {("python",): self.STORE})
        self.assertIsNone(ns["python_runs"](["python"]))

    def test_on_windows_the_item_writes_the_user_variable(self):
        ns = self.load({"uv": "/bin/uv", "python3": self.STORE},
                       {("uv", "python", "find"): self.REAL, (self.REAL,): self.REAL}, windows=True)
        item, = ns["plan_python"]()
        self.assertEqual("todo", item["state"])
        self.assertIn(f"QUENCHING_PYTHON={self.REAL}", item["detail"])
        self.assertEqual(["HKCU\\Environment\\QUENCHING_PYTHON"], item["writes"])

    def test_a_prefix_that_runs_needs_nothing(self):
        ns = self.load({"python3": "/usr/bin/python3"}, {("python3",): "/usr/bin/python3.12"})
        self.assertEqual("ok", ns["plan_python"]()[0]["state"])

    def test_an_empty_or_invalid_variable_is_reported(self):
        runs = {("python3",): "/usr/bin/python3.12", ("/usr/bin/python3",): "/usr/bin/python3.12"}
        which = {"python3": "/usr/bin/python3"}
        for value, said in (("", "set but empty"), ("/nope/python", "does not run")):
            with self.subTest(value=value):
                item, = self.load(which, runs, env={"QUENCHING_PYTHON": value})["plan_python"]()
                self.assertEqual("manual", item["state"])
                self.assertIn(said, item["detail"])
                self.assertIn('export QUENCHING_PYTHON="/usr/bin/python3.12"', item["snippet"])
        item, = self.load(which, runs, env={"QUENCHING_PYTHON": "/usr/bin/python3"})["plan_python"]()
        self.assertEqual("ok", item["state"])

    def test_the_registered_default_is_read_from_the_mcp_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            namespace = module()
            namespace["REPO"] = pathlib.Path(tmp)
            self.assertEqual((["python3"], True), namespace["registered_prefix"]())
            (pathlib.Path(tmp) / ".mcp.json").write_text(json.dumps({"mcpServers": {"quenching": {
                "command": "${QUENCHING_PYTHON:-/opt/py/bin/python3}"}}}), encoding="utf-8")
            self.assertEqual((["/opt/py/bin/python3"], True), namespace["registered_prefix"]())

    def mcp_json(self, tmp, command, args):
        (pathlib.Path(tmp) / ".mcp.json").write_text(json.dumps({"mcpServers": {"quenching": {
            "type": "stdio", "command": command, "args": args}}}), encoding="utf-8")

    def test_a_literal_prefix_of_several_words_is_read_whole_and_reads_no_variable(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.mcp_json(tmp, "py", ["-3", ".agents/quenching/assets/bin/cq", "mcp"])
            ns = self.load({}, {}, repo=tmp)
            self.assertEqual((["py", "-3"], False), ns["registered_prefix"]())

    def test_a_literal_prefix_that_runs_is_ok_and_the_variable_is_neither_proposed_nor_set(self):
        # Windows, `python3` only the Store alias, `py -3` real: the server the `.mcp.json` starts
        # runs, so nothing is wrong and no HKCU write is planned for a variable it never reads.
        with tempfile.TemporaryDirectory() as tmp:
            self.mcp_json(tmp, "py", ["-3", ".agents/quenching/assets/bin/cq", "mcp"])
            ns = self.load({"py": "C:/Windows/py.exe", "python3": self.STORE},
                           {("py", "-3"): self.REAL}, windows=True, repo=tmp)
            item, = ns["plan_python"]()
            self.assertEqual("ok", item["state"], item["detail"])
            self.assertEqual([], item.get("writes") or [])
            self.assertIn("does not read QUENCHING_PYTHON", item["detail"])

    def test_no_python_found_says_none_inside_was_checked_and_names_the_variable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ns = self.load({}, {}, repo=tmp)
            item, = ns["plan_python"]()
            self.assertEqual("manual", item["state"])
            self.assertIn("none inside it was checked: set QUENCHING_PYTHON", item["detail"])

    def test_a_literal_prefix_that_does_not_run_is_manual_with_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.mcp_json(tmp, "py", ["-3", ".agents/quenching/assets/bin/cq", "mcp"])
            ns = self.load({"uv": "/bin/uv"}, {("uv", "python", "find"): self.REAL,
                                               (self.REAL,): self.REAL}, windows=True, repo=tmp)
            item, = ns["plan_python"]()
            self.assertEqual("manual", item["state"])
            self.assertEqual([], item.get("writes") or [])
            self.assertIn("`py -3` does not run here", item["detail"])
            self.assertIn("was not checked inside it", item["detail"])
            self.assertIn("does not read QUENCHING_PYTHON", item["detail"])


@unittest.skipUnless(POSIX, "the `#!/bin/sh` stand-ins")
class TheAccessItems(unittest.TestCase):
    """The slot and store grants name this machine's checkout, so the bootstrap writes them into
    the user's Claude Code settings and global OpenCode config, never into a versioned file."""

    def machine(self, harnesses):
        machine = Machine(harnesses)
        self.addCleanup(machine.close)
        subprocess.run(["git", "init", "-q", str(machine.repo)], check=True, capture_output=True)
        primary = os.path.realpath(machine.repo).replace(os.sep, "/")
        self.patterns = [f"{primary}-slot-*",
                         f"{primary}/.worktrees/{os.path.basename(str(primary))}-slot-*", f"{primary}.*"]
        self.rules = [f"{tool}(//{pattern.lstrip('/')}/**)" for pattern in self.patterns
                      for tool in ("Read", "Edit", "Write")]
        return machine

    def test_claude_rules_land_in_the_user_settings_and_a_second_run_writes_nothing(self):
        machine = self.machine(["claude"])
        settings = machine.home / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"permissions": {"allow": ["Bash(mine:*)"]}}), encoding="utf-8")
        self.assertIn("todo   claude-access", machine.run("--check").stdout)
        done = machine.run("--write")
        self.assertIn("done   claude-access", done.stdout, done.stdout + done.stderr)
        self.assertEqual(["Bash(mine:*)", *self.rules],
                         json.loads(settings.read_text(encoding="utf-8"))["permissions"]["allow"])
        self.assertTrue(list(machine.backups.rglob("*settings.json")))
        again = machine.run("--check")
        self.assertIn("ok     claude-access", again.stdout)
        self.assertFalse((machine.repo / ".claude").exists())

    def test_a_v2_global_opencode_config_gets_rules_in_its_list(self):
        machine = self.machine(["opencode"])
        config = machine.home / ".config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        mine = {"action": "*", "resource": "*", "effect": "ask"}
        config.write_text(json.dumps({"permissions": [mine]}), encoding="utf-8")
        done = machine.run("--write")
        self.assertIn("done   opencode-access", done.stdout, done.stdout + done.stderr)
        rules = json.loads(config.read_text(encoding="utf-8"))["permissions"]
        self.assertEqual([*({"action": "external_directory", "resource": p, "effect": "allow"}
                            for p in self.patterns), mine], rules)
        self.assertIn("`*`: ask prevail", done.stdout)
        again = machine.run("--check")
        self.assertIn("ok     opencode-access", again.stdout)
        self.assertIn("`*`: ask prevail", again.stdout)

    def test_an_allow_for_everything_needs_no_rule_of_ours(self):
        machine = self.machine(["opencode"])
        config = machine.home / ".config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"permissions": [
            {"action": "*", "resource": "*", "effect": "allow"}]}), encoding="utf-8")
        self.assertIn("ok     opencode-access", machine.run("--check").stdout)

    def test_no_global_opencode_config_gets_the_v1_object(self):
        machine = self.machine(["opencode"])
        done = machine.run("--write")
        self.assertIn("done   opencode-access", done.stdout, done.stdout + done.stderr)
        config = machine.home / ".config" / "opencode" / "opencode.json"
        document = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual({p: "allow" for p in self.patterns},
                         document["permission"]["external_directory"])

    def test_a_file_that_is_not_utf8_is_manual_and_untouched(self):
        for encoding in ("cp1252", "utf-16"):
            machine = Machine(["opencode", "claude"], vscode=True)
            self.addCleanup(machine.close)
            subprocess.run(["git", "init", "-q", str(machine.repo)], check=True, capture_output=True)
            data = '{"experimental": {"nota": "configura\u00e7\u00e3o"}}'.encode(encoding)
            paths = [machine.home / ".config" / "opencode" / "opencode.json",
                     machine.home / ".claude" / "settings.json",
                     machine.home / ".config" / "Code" / "User" / "settings.json"]
            for path in paths:
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
            done = machine.run("--write")
            self.assertNotIn("Traceback", done.stderr)
            self.assertEqual(1, done.returncode, done.stderr)
            for item, path in zip(("opencode-access", "claude-access", "vscode-settings"), paths):
                if item == "vscode-settings" and sys.platform == "darwin":
                    continue
                self.assertIn(f"manual {item}: {path} "
                              "could not be read (not valid UTF-8; save it as UTF-8)", done.stdout)
                self.assertEqual(data, path.read_bytes())

    def test_comments_stay_in_the_opencode_config_and_leave_the_claude_settings_to_the_person(self):
        machine = self.machine(["opencode", "claude"])
        config = machine.home / ".config" / "opencode" / "opencode.jsonc"
        settings = machine.home / ".claude" / "settings.json"
        for path in (config, settings):
            path.parent.mkdir(parents=True)
            path.write_text('{\n  // mine\n  "theme": "dark"\n}\n', encoding="utf-8")
        done = machine.run("--write")
        self.assertIn("manual claude-access", done.stdout)
        self.assertEqual('{\n  // mine\n  "theme": "dark"\n}\n', settings.read_text(encoding="utf-8"))
        self.assertIn("done   opencode-access", done.stdout)
        text = config.read_text(encoding="utf-8")
        self.assertTrue(text.startswith('{\n  // mine\n  "theme": "dark",\n  "permission": {\n'), text)
        for pattern in self.patterns:
            self.assertIn(f'"{pattern}": "allow"', text)
        self.assertIn("ok     opencode-access", machine.run("--check").stdout)

    def access(self, document, other=None):
        """`--write` over `document` as the global config (and `other` as a second file)."""
        machine = self.machine(["opencode"])
        folder = machine.home / ".config" / "opencode"
        folder.mkdir(parents=True)
        config = folder / "opencode.json"
        config.write_text(json.dumps(document(self.patterns)), encoding="utf-8")
        if other is not None:
            (folder / "config.json").write_text(json.dumps(other(self.patterns)), encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return machine, json.loads(config.read_text(encoding="utf-8")), done.stdout

    def test_a_deny_or_ask_on_the_pattern_is_never_replaced(self):
        machine, document, out = self.access(lambda p: {"permission": {"external_directory": {
            p[0]: "deny", p[2]: "ask"}}})
        held = document["permission"]["external_directory"]
        self.assertEqual([self.patterns[1], self.patterns[0], self.patterns[2]], list(held))
        self.assertEqual(["allow", "deny", "ask"], list(held.values()))
        self.assertIn(f"`{self.patterns[0]}`: deny, `{self.patterns[2]}`: ask prevail", out)
        again = machine.run("--check")
        self.assertIn("ok     opencode-access", again.stdout)
        self.assertIn("without effect", again.stdout)

    def test_a_v2_deny_on_the_pattern_gets_no_allow_after_it(self):
        _machine, document, out = self.access(lambda p: {"permissions": [
            {"action": "external_directory", "resource": p[0], "effect": "deny"}]})
        rules = document["permissions"]
        self.assertEqual([(self.patterns[1], "allow"), (self.patterns[2], "allow"),
                          (self.patterns[0], "deny")],
                         [(rule["resource"], rule["effect"]) for rule in rules])
        self.assertIn(f"without effect, your rule(s) `{self.patterns[0]}`: deny", out)

    def test_a_broader_rule_read_after_the_new_allow_prevails_and_is_named(self):
        _machine, document, out = self.access(
            lambda p: {"permission": {"external_directory": {"*": "deny"}}})
        held = document["permission"]["external_directory"]
        self.assertEqual([*self.patterns, "*"], list(held))
        self.assertIn("`*`: deny prevail for paths of: " + ", ".join(self.patterns), out)

    def test_an_allow_that_would_be_read_after_a_refusal_is_not_written(self):
        for before, other in (
                (lambda p: {"permission": {"*": "ask", "external_directory": {}}}, None),
                (lambda p: {"permission": {"*": "deny"}, "permissions": []}, None),
                (lambda p: {"permission": {"external_directory": "deny"}}, None),
                (lambda p: {}, lambda p: {"permission": {"external_directory": {"*": "deny"}}})):
            with self.subTest(document=before([]), other=other and other([])):
                _machine, document, out = self.access(before, other)
                self.assertEqual(before(self.patterns), document)
                self.assertIn("without effect", out)

    def test_a_null_permission_is_written_as_if_absent(self):
        for before in ({"permission": None}, {"permission": {"external_directory": None}}):
            with self.subTest(document=before):
                _machine, document, out = self.access(lambda p: before)
                self.assertIn("done   opencode-access", out)
                self.assertEqual({p: "allow" for p in self.patterns},
                                 document["permission"]["external_directory"])

    def test_the_doctor_lists_as_missing_what_the_script_writes(self):
        for before in (lambda p: {}, lambda p: {"permission": None},
                       lambda p: {"permission": {"external_directory": {p[0]: "deny"}}},
                       lambda p: {"permission": {"external_directory": {p[1]: "allow"}}},
                       lambda p: {"permission": {"external_directory": "ask"}},
                       lambda p: {"permission": {"external_directory": {
                           p[0].replace("-*", "-x/*"): "deny"}}}):
            machine = self.machine(["opencode"])
            config = machine.home / ".config" / "opencode" / "opencode.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps(before(self.patterns)), encoding="utf-8")
            env = {"HOME": str(machine.home), "XDG_CONFIG_HOME": str(machine.home / ".config"),
                   "CLAUDE_CONFIG_DIR": str(machine.home / ".claude")}
            with self.subTest(document=before(self.patterns)), mock.patch.dict(os.environ, env):
                os.environ.pop("OPENCODE_CONFIG", None)
                missing = access.report(str(machine.repo))["opencode"]["missingPatterns"]
                held = access.opencode_allowed(before(self.patterns))
                machine.run("--write")
                written = access.opencode_allowed(json.loads(config.read_text(encoding="utf-8")))
                self.assertEqual(sorted(missing), sorted(set(written) - set(held)))

    DENY = '{"permission": {"external_directory": {"*": "deny"}}}'
    UNREADABLE = {
        "latin-1": ('{ // n\u00e3o\n' + DENY[1:]).encode("latin-1"),
        "invalid JSON": DENY[:-1].encode(),
        "not an object": f"[{DENY}]".encode(),
        "no read permission": DENY.encode()}

    def beside_an_unreadable_file(self, form, target):
        """A machine whose first global file holds `target` and whose second one, with the
        person's refusal, cannot be read; and a check that no byte or file of it changed."""
        if form == "no read permission" and os.geteuid() == 0:
            self.skipTest("root reads every file")
        machine = self.machine(["opencode"])
        folder = machine.home / ".config" / "opencode"
        folder.mkdir(parents=True)
        (folder / "opencode.json").write_text(json.dumps(target(self.patterns)), encoding="utf-8")
        refusal = folder / "opencode.jsonc"
        refusal.write_bytes(self.UNREADABLE[form])
        if form == "no read permission":
            refusal.chmod(0)

        def files():
            return {path.name: (path.stat().st_ino, path.stat().st_mtime_ns, path.stat().st_size)
                    for path in folder.iterdir()}
        before = files()

        def untouched():
            self.assertEqual(before, files())
            self.assertEqual(json.dumps(target(self.patterns)),
                             (folder / "opencode.json").read_text(encoding="utf-8"))
        return machine, refusal, untouched

    def doctor(self, machine):
        env = {"HOME": str(machine.home), "XDG_CONFIG_HOME": str(machine.home / ".config"),
               "CLAUDE_CONFIG_DIR": str(machine.home / ".claude")}
        settings = machine.repo / ".claude" / "settings.local.json"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text(json.dumps({"permissions": {"allow": self.rules}}), encoding="utf-8")
        with mock.patch.dict(os.environ, env):
            os.environ.pop("OPENCODE_CONFIG", None)
            value = access.report(str(machine.repo))
        return value["opencode"], access.human(value)

    def test_no_allow_is_written_while_another_global_file_cannot_be_read(self):
        for form in self.UNREADABLE:
            with self.subTest(form=form):
                machine, refusal, untouched = self.beside_an_unreadable_file(form, lambda p: {})
                for mode in ("--check", "--write"):
                    done = machine.run(mode)
                    self.assertEqual(1, done.returncode, done.stdout + done.stderr)
                    self.assertIn(f"manual opencode-access: {refusal} could not be read (", done.stdout)
                    self.assertIn("nothing is written: repair it first", done.stdout)
                    self.assertIn("paste: add at the start", done.stdout)
                    untouched()
                item, text = self.doctor(machine)
                self.assertEqual(self.patterns, item["missingPatterns"])
                self.assertEqual(self.patterns, item["unwrittenPatterns"])
                self.assertIn(f"remedy: repair {refusal} first", text)
                self.assertNotIn("cq bootstrap --write", text)

    def test_every_unreadable_global_file_is_named(self):
        machine, refusal, _untouched = self.beside_an_unreadable_file("invalid JSON", lambda p: [])
        out = machine.run("--write").stdout
        target = refusal.with_name("opencode.json")
        self.assertIn(f"manual opencode-access: {target} could not be read (the root must be an "
                      f"object); {refusal} could not be read (not JSON: ", out)
        self.assertIn(f"remedy: repair {target}, {refusal} first", self.doctor(machine)[1])

    def test_with_nothing_to_add_the_unreadable_file_is_still_named(self):
        for form in self.UNREADABLE:
            with self.subTest(form=form):
                machine, refusal, untouched = self.beside_an_unreadable_file(
                    form, lambda p: {"permission": {"external_directory": dict.fromkeys(p, "allow")}})
                for mode in ("--check", "--write"):
                    out = machine.run(mode).stdout
                    self.assertIn("ok     opencode-access", out)
                    self.assertIn(f"{refusal} could not be read (", out)
                    self.assertIn("a refusal in it may prevail", out)
                    untouched()
                item, text = self.doctor(machine)
                self.assertEqual([], item["missingPatterns"])
                self.assertIn(f"also read: {refusal} (unreadable)", text)
                self.assertNotIn("remedy:", text)

    def test_a_rule_in_another_case_changes_no_byte_of_what_is_written_on_any_platform(self):
        other = lambda p: {"permission": {"external_directory": {  # noqa: E731
            p[1]: "allow", p[2]: "allow", p[0].replace("repo-slot", "Repo-slot"): "deny"}}}
        machine, document, _out = self.access(other)
        before = other(self.patterns)["permission"]["external_directory"]
        expected = {"permission": {"external_directory": {self.patterns[0]: "allow", **before}}}
        config = machine.home / ".config" / "opencode" / "opencode.json"
        self.assertEqual(json.dumps(expected), config.read_text(encoding="utf-8").rstrip("\n"))
        for platform in ("linux", "darwin", "win32"):
            with self.subTest(platform=platform), mock.patch.object(
                    opencode_rules, "sys", mock.Mock(platform=platform), create=True):
                mine = other(self.patterns)
                missing, _lost = opencode_rules.external_access(
                    [(True, mine)], mine, self.patterns, str(machine.home))
                self.assertEqual([self.patterns[0]], missing)
                opencode_rules.allow_directories(mine, missing)
                self.assertEqual(json.dumps(expected), json.dumps(mine))

    def test_outside_git_there_is_nothing_to_grant(self):
        machine = Machine(["claude", "opencode"])
        self.addCleanup(machine.close)
        done = machine.run("--check")
        self.assertIn("n/a    claude-access", done.stdout)
        self.assertIn("n/a    opencode-access", done.stdout)


class ThePathHelper(unittest.TestCase):
    def load(self):
        namespace = module()
        return namespace

    def test_an_entry_already_present_is_not_appended_again(self):
        helper = self.load()["with_path_entry"]
        sep = os.pathsep
        self.assertEqual(f"a{sep}b", helper("a", "b"))
        self.assertEqual("a", helper("a", "a"))

    def test_the_windows_launcher_names_its_fallback_while_it_exists(self):
        namespace = self.load()
        namespace["WINDOWS"] = True
        with tempfile.TemporaryDirectory() as tmp:
            text = namespace["launcher_text"](tmp)
            self.assertIsNone(namespace["launcher_fallback"](text))
            cq = pathlib.Path(tmp) / ".agents/quenching/bin/cq.cmd"
            cq.parent.mkdir(parents=True)
            cq.touch()
            self.assertEqual(tmp, namespace["launcher_fallback"](text))
            self.assertIsNone(namespace["launcher_fallback"](text.replace("installed by", "of")))

    def test_the_windows_launcher_resolves_the_nearest_repository_first(self):
        namespace = self.load()
        text = namespace["WINDOWS_LAUNCHER"].replace("@REPO@", "C:\\repo")
        self.assertLess(text.index("goto run"), text.index(":fallback"))
        self.assertIn('set "dir=C:\\repo"', text)
        self.assertTrue(all(line.endswith("\r") for line in text.split("\n")[:-1]))


if __name__ == "__main__":
    unittest.main()
