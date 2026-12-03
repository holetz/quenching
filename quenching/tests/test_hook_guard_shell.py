"""`guard-shell.py` — the PreToolUse guard of the git flow rules a shell call can break."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  (temp root and git isolation)

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "guard-shell.py"
FLOW = {"integrationBranch": "develop", "releaseBranch": "main"}


def run(command, cwd, key="tool_input"):
    payload = json.dumps({"tool_name": "Bash", key: {"command": command}, "cwd": str(cwd)})
    done = subprocess.run([sys.executable, "-I", str(HANDLER)], input=payload,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


class Repository(unittest.TestCase):
    settings = FLOW
    branch = "plan/7-x"

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = pathlib.Path(holder.name, "repo")
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", self.branch)
        self.declare(self.settings)

    def declare(self, settings):
        home = self.root / ".agents"
        home.mkdir(exist_ok=True)
        (home / "quenching.json").write_text(json.dumps({"shared": {"git": settings}}),
                                             encoding="utf-8")

    def assertDenied(self, command, text, cwd=None):
        out = run(command, cwd or self.root)
        inner = out.get("hookSpecificOutput", {})
        self.assertEqual("deny", inner.get("permissionDecision"), (command, out))
        self.assertIn(text, inner["permissionDecisionReason"])

    def assertWarned(self, command, text, cwd=None):
        out = run(command, cwd or self.root)
        self.assertIn(text, out.get("systemMessage", ""), command)
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"], command)

    def assertSilent(self, command, cwd=None):
        self.assertEqual({}, run(command, cwd or self.root), command)


class ForcedPush(Repository):
    def test_a_forced_push_without_lease_is_denied(self):
        for command in ("git push --force", "git push -f origin x", "git push -uf origin x",
                        "cd . && git push --force", "git -C . push origin x --force",
                        "GIT_SSH=x git push -f", "echo a # note\ngit push -f"):
            with self.subTest(command=command):
                self.assertDenied(command, "--force-with-lease")

    def test_a_lease_or_a_mention_passes(self):
        for command in ("git push --force-with-lease", "git push --force-with-lease=x origin x",
                        "git push origin x", "git push -o ci.skip origin x",
                        "git push --force-if-includes", 'echo "git push --force"',
                        "git commit -m 'never git push -f'", "ls # git push --force",
                        "cat <<'EOF'\ngit push --force\nEOF",
                        'git commit -m "$(cat <<\'EOF\'\nsay "no\ngit push -f\nEOF\n)"',
                        "git commit -F - <<EOF\ngit push -f\nEOF\ngit push"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_copilot_shape_and_an_unparseable_command(self):
        out = run("git push -f", self.root, key="toolArgs")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertSilent('git push -f "unterminated')


class PullRequests(Repository):
    def test_admin_merge_is_denied_and_a_raw_merge_warned(self):
        self.assertDenied("gh pr merge 3 --admin --squash", "--admin")
        self.assertDenied("gh -R o/r pr merge --admin", "--admin")
        self.assertWarned("gh pr merge 3 --merge", "cq git pr merge")
        self.assertSilent("gh pr view 3")
        self.assertSilent('echo "gh pr merge --admin"')

    def test_a_spec_branch_may_not_target_the_release_branch(self):
        for command in ("gh pr create --base main", "gh pr create --base=main --fill",
                        "gh pr create -B main", "gh pr create -Bmain"):
            with self.subTest(command=command):
                self.assertDenied(command, "targets `develop`")
        for command in ("gh pr create --base develop", "gh pr create --fill",
                        'gh pr create --base develop --title "--base main"'):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_the_integration_branch_promotes(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/develop")
        self.assertSilent("gh pr create --base main")

    def test_the_branch_follows_a_cd(self):
        other = self.root.parent
        self.assertDenied(f"cd {self.root} && gh pr create --base main", "develop", cwd=other)
        self.assertSilent("cd $WHERE && gh pr create --base main")

    def test_the_trunk_flow_has_no_base_rule(self):
        self.declare({"releaseBranch": "main"})
        self.assertSilent("gh pr create --base main")


if __name__ == "__main__":
    unittest.main()
