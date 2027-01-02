"""The configuration file goes missing while `HEAD` tracks it (spec 3337): the identity and leak
checks go on judging by it, from a folder below the git top too, the printed command brings it back
in a sparse checkout, and `cq doctor` says what it does not know."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import config as config_mod
from quenching.common import governance, identity

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
NAME = ".agents/quenching.json"
IDENTITY = {"shared": {"gitIdentity": {"allowedEmails": ["ok@example.org"]}}}
BLOCK = {"shared": {"git": {"leakCheck": "block"}}}


class Repository(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = os.path.realpath(temporary.name)
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "QUENCHING_USER_CONFIG": os.path.join(self.root, "no-user.json")}
        self.git("init", "--quiet")
        self.git("config", "user.name", "n")
        self.git("config", "user.email", "out@example.org")

    def git(self, *argv, cwd=None):
        return subprocess.run(["git", *argv], cwd=cwd or self.root, env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, name, text):
        path = pathlib.Path(self.root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def committed(self, document, name=NAME):
        self.write(name, json.dumps(document))
        self.git("add", name)
        self.git("commit", "--quiet", "--no-verify", "-m", "declare")

    def lose(self, name=NAME):
        os.remove(os.path.join(self.root, name))

    def cq(self, *argv):
        return subprocess.run([sys.executable, str(CQ), *argv], cwd=self.root, env=self.env,
                              capture_output=True, text=True)


class LostFile(Repository):
    def test_an_outside_email_is_still_refused_and_the_restore_named(self):
        self.committed(IDENTITY)
        self.lose()
        done = self.cq("git", "identity", "--staged")
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("git restore", done.stderr)

    def test_the_commit_that_deletes_it_passes_with_an_allowed_email(self):
        self.committed(IDENTITY)
        self.git("rm", "--quiet", NAME)
        self.git("config", "user.email", "ok@example.org")
        self.assertEqual(0, self.cq("git", "identity", "--staged").returncode)
        self.git("commit", "--quiet", "--no-verify", "-m", "drop")
        self.git("config", "user.email", "out@example.org")
        done = self.cq("git", "identity", "--staged")
        self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_a_malformed_list_lets_only_the_staged_deletion_pass(self):
        self.committed({"shared": {"gitIdentity": {"allowedEmails": []}}})
        self.lose()
        self.assertEqual(2, self.cq("git", "identity", "--staged").returncode)
        self.git("rm", "--quiet", "--cached", NAME)
        done = self.cq("git", "identity", "--staged")
        self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_a_declared_block_still_refuses_a_token(self):
        self.committed(BLOCK)
        self.lose()
        self.write("t", 'token = "ghp_%s"\n' % ("1234567890abcdefghij" + "1234567890ABCDEF"))
        self.git("add", "t")
        done = self.cq("git", "leak", "--staged")
        self.assertEqual(10, done.returncode, done.stderr)
        self.assertIn("git restore", done.stderr)


class BelowTheTop(Repository):
    def test_the_folder_goes_on_governing_and_its_list_judging(self):
        self.committed(IDENTITY, f"sub/{NAME}")
        self.write("sub/deep/main.py", "")
        self.lose(f"sub/{NAME}")
        deep = os.path.join(self.root, "sub", "deep")
        self.assertEqual(os.path.join(self.root, "sub"), config_mod.find_repo_root(deep))
        self.assertEqual(["ok@example.org"], identity.load_allowlist(deep))

    def test_a_folder_head_tracks_nothing_for_answers_the_top(self):
        self.committed(IDENTITY)
        self.write("src/main.py", "")
        self.lose()
        self.assertEqual(self.root, config_mod.find_repo_root(os.path.join(self.root, "src")))


class SparseCheckout(Repository):
    def test_the_printed_command_brings_the_file_back(self):
        self.committed(IDENTITY)
        self.write("keep/f", "k")
        self.git("add", "keep")
        self.git("commit", "--quiet", "--no-verify", "-m", "keep")
        self.git("sparse-checkout", "set", "--no-cone", "/keep/")
        self.assertFalse(os.path.exists(os.path.join(self.root, NAME)))
        command = config_mod.lost_config(self.root)[2]
        subprocess.run(command, shell=True, cwd=self.root, env=self.env, check=True,
                       capture_output=True)
        self.assertTrue(os.path.isfile(os.path.join(self.root, NAME)))


class Doctor(Repository):
    def test_an_unreadable_legacy_file_leaves_the_controls_unknown(self):
        self.committed(IDENTITY)
        os.makedirs(os.path.join(self.root, ".claude", "quenching.json"))
        declared, unreadable = governance.declared_controls(self.root)
        self.assertEqual({None}, set(declared.values()))
        self.assertIn(".claude", unreadable)

    def test_the_controls_head_declares_stay_declared(self):
        self.committed({"shared": {**IDENTITY["shared"],
                                   "git": {"protectBranches": True, "subjectPatterns": ["^a: "]}}})
        self.lose()
        declared, unreadable = governance.declared_controls(self.root)
        self.assertIsNone(unreadable)
        self.assertEqual((True, True, True), (declared["protectBranches"], declared["subjectPatterns"],
                                              declared["gitIdentity"]))


class Deploy(Repository):
    def deploy(self, *argv, target=None):
        return self.cq("deploy", "--target", target or self.root, "--json", *argv)

    def test_a_deploy_over_the_lost_file_writes_nothing_and_names_the_restore(self):
        self.committed({"shared": {"git": {"protectBranches": True}}})
        self.lose()
        for argv in ((), ("--write",), ("--write", "--force")):
            done = self.deploy(*argv)
            self.assertEqual(2, done.returncode, done.stdout + done.stderr)
            self.assertIn("ct-deploy-config-lost", done.stdout)
            self.assertIn("git restore", done.stdout)
        self.assertEqual(([".agents", ".git"], []),
                         (sorted(os.listdir(self.root)), os.listdir(os.path.join(self.root, ".agents"))))

    def test_a_committed_deletion_and_a_folder_above_do_not_refuse(self):
        self.committed({"shared": {"git": {"protectBranches": True}}})
        self.write("sub/main.py", "")
        self.lose()
        done = self.deploy(target=os.path.join(self.root, "sub"))
        self.assertNotIn("ct-deploy-config-lost", done.stdout)
        self.git("rm", "--quiet", NAME)
        self.git("commit", "--quiet", "--no-verify", "-m", "drop")
        self.assertNotIn("ct-deploy-config-lost", self.deploy().stdout)

    PROTECT = '{"shared": {"git": {"protectBranches": true}}}'

    def refused(self, done):
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("ct-deploy-config-lost", done.stdout)
        self.assertIn("git restore", done.stdout)

    def test_a_lost_file_head_tracks_refuses_whatever_its_content(self):
        for label, text in (("byte order mark", "\ufeff" + self.PROTECT), ("broken", "{"), ("empty", ""),
                            ("a list", "[]"), ("nested too deep", "[" * 100000)):
            with self.subTest(label):
                self.write(NAME, text)
                self.git("add", NAME)
                self.git("commit", "--quiet", "--no-verify", "-m", label)
                self.lose()
                self.refused(self.deploy("--write", "--force"))
                self.assertFalse(os.path.lexists(os.path.join(self.root, NAME)))

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_tracked_symlink_that_is_lost_refuses_with_its_target_there_or_gone(self):
        self.write("conf/q.json", self.PROTECT)
        link = os.path.join(self.root, NAME)
        os.makedirs(os.path.dirname(link))
        os.symlink("../conf/q.json", link)
        self.git("add", NAME, "conf/q.json")
        self.git("commit", "--quiet", "--no-verify", "-m", "a link")
        self.lose()
        self.refused(self.deploy("--write"))
        os.remove(os.path.join(self.root, "conf", "q.json"))
        self.refused(self.deploy("--write"))

    def test_a_repository_with_no_commit_or_that_never_tracked_the_file_deploys_as_before(self):
        self.assertNotIn("ct-deploy-config-lost", self.deploy().stdout)
        self.git("commit", "--quiet", "--no-verify", "--allow-empty", "-m", "first")
        for argv in (("--write",), ("--write",), ("--remove", "--write")):
            done = self.deploy(*argv, "--harness", "none")
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def _lost_below(self):
        self.committed({"shared": {"git": {"protectBranches": True}}}, f"sub/{NAME}")
        self.lose(f"sub/{NAME}")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        return os.path.realpath(outside.name)

    def test_a_subproject_named_by_a_relative_path_or_by_dot_dot_refuses(self):
        self._lost_below()
        for target in ("sub", os.path.join("sub", "..", "sub"), os.path.join(self.root, "sub", ".", "")):
            with self.subTest(target):
                self.refused(self.deploy(target=target))

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_subproject_named_by_a_symlink_refuses(self):
        outside = self._lost_below()
        link = os.path.join(outside, "lnk")
        os.symlink(os.path.join(self.root, "sub"), link)
        self.refused(self.deploy("--write", target=link))
        self.git("init", "--quiet", cwd=outside)     # the link now sits inside another repository
        self.refused(self.deploy("--write", target=link))

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_symlink_to_a_folder_head_tracks_nothing_for_does_not_refuse(self):
        outside = self._lost_below()
        os.mkdir(os.path.join(self.root, "src"))
        os.symlink(os.path.join(self.root, "src"), os.path.join(outside, "lnk"))
        self.assertNotIn("ct-deploy-config-lost", self.deploy(target=os.path.join(outside, "lnk")).stdout)

    def test_a_linked_worktree_that_lost_the_file_refuses(self):
        outside = self._lost_below()
        linked = os.path.join(outside, "linked")
        self.git("worktree", "add", "--quiet", "--detach", linked)
        os.remove(os.path.join(linked, "sub", NAME))
        self.refused(self.deploy(target=os.path.join(linked, "sub")))


if __name__ == "__main__":
    unittest.main()
