"""A call's `root` is the checkout it writes to, through the real `cq mcp` process: neither the
server's cwd nor a git variable inherited from a hook or a parent process moves it (spec 2826).

Every repository here is throwaway."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import server

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
ENV = {k: v for k, v in os.environ.items() if k not in server.GIT_LOCATION_ENV}


def git(cwd, *argv):
    return subprocess.run(["git", *argv], cwd=cwd, env=ENV, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def call(cwd, leaked, tool, arguments):
    """One `tools/call` against a `cq mcp` started in `cwd` with `leaked` in its environment."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": tool, "arguments": arguments}}
    done = subprocess.run([sys.executable, str(CQ), "mcp", "--only", "specs,git"], cwd=cwd,
                          env={**ENV, **leaked}, input=json.dumps(message) + "\n",
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    return json.loads(json.loads(done.stdout.splitlines()[-1])["result"]["content"][0]["text"])


class Checkouts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = os.path.realpath(folder.name)
        self.main = os.path.join(self.base, "main")
        os.mkdir(self.main)
        git(self.main, "init", "-q", "-b", "develop")
        git(self.main, "config", "user.email", "t@example.invalid")
        git(self.main, "config", "user.name", "t")
        self.stage(self.main, "seed")
        git(self.main, "commit", "-qm", "seed")

    def stage(self, checkout, name):
        pathlib.Path(checkout, name).write_text(name, encoding="utf-8")
        git(checkout, "add", name)

    def worktree(self, name, inside=False):
        path = os.path.join(self.main if inside else self.base, ".wt", name)
        git(self.main, "worktree", "add", "-q", "-b", name, path)
        self.stage(path, f"{name}.txt")
        return path

    def leaks(self):
        """What a hook of the main checkout can hand down to the server."""
        dot = os.path.join(self.main, ".git")
        each = {"GIT_DIR": dot, "GIT_INDEX_FILE": os.path.join(dot, "index"),
                "GIT_WORK_TREE": self.main}
        return [{}, *({key: value} for key, value in each.items()), each,
                {"GIT_INDEX_FILE": ".git/index"}]

    def test_the_commit_lands_in_root_and_leaves_the_server_checkout_alone(self):
        number = 0
        for inside in (False, True):
            for relative in (False, True):
                for leaked in self.leaks():
                    number += 1
                    name = f"w{number}"
                    with self.subTest(inside=inside, relative=relative, leaked=sorted(leaked)):
                        self.stage(self.main, f"other-{name}.txt")   # the index a leak would take
                        head = git(self.main, "rev-parse", "HEAD")
                        held = git(self.main, "diff", "--cached", "--name-only")
                        path = self.worktree(name, inside)
                        root = os.path.relpath(path, self.main) if relative else path
                        payload = call(self.main, leaked, "git_write",
                                       {"verb": "commit", "subject": name, "root": root})
                        self.assertTrue(payload.get("ok"), payload)
                        self.assertEqual(git(path, "show", "--name-only", "--format=%s").split(),
                                         [name, f"{name}.txt"])
                        self.assertEqual(git(self.main, "rev-parse", "HEAD"), head)
                        self.assertEqual(git(self.main, "diff", "--cached", "--name-only"), held)

    def test_a_call_without_root_acts_on_the_workspace_despite_a_leaked_git_dir(self):
        path = self.worktree("elsewhere")
        self.stage(self.main, "here.txt")
        leaked = {"GIT_DIR": git(path, "rev-parse", "--absolute-git-dir")}
        payload = call(self.main, leaked, "git_write", {"verb": "commit", "subject": "here"})
        self.assertTrue(payload.get("ok"), payload)
        self.assertEqual(git(self.main, "log", "-1", "--format=%s"), "here")
        self.assertEqual(git(path, "log", "-1", "--format=%s"), "seed")

    def test_a_root_that_is_missing_or_no_repository_refuses_every_write(self):
        self.stage(self.main, "staged.txt")
        plain = os.path.join(self.base, "plain")
        os.mkdir(plain)
        head = git(self.main, "rev-parse", "HEAD")
        calls = [("git_write", {"verb": "commit", "subject": "s"}),
                 ("git_external", {"verb": "push", "branch": "develop"}),
                 ("specs_write", {"verb": "discover", "spec": "1", "text": "t"}),
                 ("specs_external", {"verb": "claim_acquire", "claim_id": "1"})]
        for root in (plain, os.path.join(self.base, "missing")):
            for tool, arguments in calls:
                with self.subTest(tool=tool, root=os.path.basename(root)):
                    payload = call(self.main, {}, tool, {**arguments, "root": root})
                    self.assertEqual(payload.get("code"), "mcp-bad-arguments", payload)
                    self.assertIn("`root`", payload["message"])
        self.assertEqual(git(self.main, "rev-parse", "HEAD"), head)


class Dispatch(unittest.TestCase):
    def test_the_variables_are_gone_during_the_verb_and_back_after_it(self):
        seen = []
        held = os.environ.get("GIT_DIR")
        os.environ["GIT_DIR"] = "/nowhere"
        self.addCleanup(lambda: os.environ.pop("GIT_DIR", None) if held is None
                        else os.environ.__setitem__("GIT_DIR", held))
        server.dispatch(lambda argv: seen.append(os.environ.get("GIT_DIR")) or 0, [])
        self.assertEqual(seen, [None])
        self.assertEqual(os.environ["GIT_DIR"], "/nowhere")


if __name__ == "__main__":
    unittest.main()
