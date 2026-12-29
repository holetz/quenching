"""The shipped action that moves the specs of a tracker onto the git store, asked through the real
`cq deploy` of a target that still has an old store, over the fakes of `gh` and `az`."""
import json
import pathlib
import shlex
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import CQ, DOCS, AzureStore, GitHubStore
from test_specs_legacy_crash import MIGRATE, RAISING
from quenching.common import upgrade
from quenching.common.output import shell_line
from quenching.deploy import upgrade as deploy_upgrade

SOURCE = pathlib.Path(__file__).resolve().parents[1]
ID = "3119-specs-to-git"


class SpecsToGit:
    def setUp(self):
        super().setUp()
        self.change(self.others)
        self.hold(DOCS)
        (self.repo / upgrade.PENDING_LIST).parent.mkdir(exist_ok=True)
        (self.repo / upgrade.PENDING_LIST).write_text(
            json.dumps({"schemaVersion": 1, "pending": [ID]}), encoding="utf-8")

    def deploy(self, mode):
        """`(exit code, the upgrade report, the whole answer)` of `cq deploy --<mode>` here."""
        code, said = self.cq("deploy", "--target", str(self.repo), f"--{mode}")
        return code, said["upgrade"]["actions"], said

    def still_pending(self):
        code, (action,), said = self.deploy("settle-actions")
        self.assertEqual((1, "pending", []), (code, action["status"], said["settled"]), said)
        return action

    def run_line(self, command):
        """The words of the printed line after the launcher, run with the payload's own `cq`."""
        return self.cq(*shlex.split(command)[1:])

    def settles(self):
        self.assertEqual(0, self.cq("specs", "tracker-store")[0])
        code, actions, said = self.deploy("settle-actions")
        self.assertEqual((0, [], [ID]), (code, actions, said["settled"]), said)

    def test_the_action_prints_the_line_that_moves_the_specs_and_is_dropped(self):
        for declared in ({"backend": self.BACKEND, "specs": self.SPECS}, {"specs": self.SPECS}):
            with self.subTest(declared="backend" in declared):
                self.configure(declared)
                code, (action,), _ = self.deploy("actions")
                line = shell_line([deploy_upgrade.LAUNCHER, "specs", "migrate", "--to", "git", "--write"])
                self.assertEqual((1, "pending", line), (code, action["status"], action.get("command")))
                self.assertEqual([], self.commits(), "the deploy ran the line")
        self.configure({"backend": self.BACKEND, "specs": self.SPECS})
        code, said = self.run_line(action["command"])
        self.assertEqual(0, code, said)
        self.assertEqual(DOCS, self.branch_docs())
        self.settles()
        self.assertEqual([], self.writes(), "the old store was written to")

    def test_an_interrupted_run_stays_pending_and_the_same_line_finishes_it(self):
        line = self.still_pending()["command"]
        cut = subprocess.run(
            [sys.executable, "-c", RAISING, CQ, MIGRATE, "_finish_key", "before", *shlex.split(line)[1:]],
            cwd=self.repo, env=self.env, capture_output=True, text=True, encoding="utf-8",
            stdin=subprocess.DEVNULL)
        self.assertNotEqual(0, cut.returncode, cut.stdout)
        self.assertEqual(line, self.still_pending()["command"])
        code, said = self.run_line(line)
        self.assertEqual(0, code, said)
        self.assertEqual(DOCS, self.branch_docs())
        self.settles()

    def test_a_refused_migration_leaves_the_action_pending_and_the_old_store_as_it_was(self):
        def displace(state):
            item = state[self.ITEMS]["12"]
            fields, key = (item, "body") if self.TOOL == "gh" else (item["fields"], "System.Description")
            fields[key] = "\n" + fields[key]

        self.change(displace)
        before, key = self.tracker(), self.config.read_bytes()
        line = self.still_pending()["command"]
        code, said = self.run_line(line)
        self.assertEqual(2, code, said)
        self.assertEqual(line, self.still_pending()["command"])
        self.assertEqual((before, key, [], []),
                         (self.tracker(), self.config.read_bytes(), self.commits(), self.writes()))


class OnGitHub(SpecsToGit, GitHubStore):
    ITEMS = "issues"


class OnAzure(SpecsToGit, AzureStore):
    ITEMS = "items"


class Checks(unittest.TestCase):
    def test_applies_and_done_are_one_question_asked_both_ways(self):
        action = deploy_upgrade.load(SOURCE)[ID]
        self.assertEqual(("command", ("specs", "migrate", "--to", "git", "--write")),
                         (action.runner, action.run))
        self.assertEqual(action.applies["cq"], action.done["cq"])
        self.assertEqual({0, 1}, {action.applies["yes"], action.done["yes"]})

    def test_a_done_that_could_not_answer_beside_an_applies_that_said_no_drops_the_action(self):
        # The two checks are one verb, so this pair needs a first run that failed and a second that
        # answered. That `applies` said no is `tracker-store` answering 0, "no tracker store is in
        # use": the very answer `done` was asking for, so dropping the action is right.
        action = deploy_upgrade.load(SOURCE)[ID]
        answers = [(upgrade.UNKNOWN, None), (deploy_upgrade.NO, 0)]
        with mock.patch.object(deploy_upgrade, "run_check", side_effect=answers):
            self.assertEqual((upgrade.NOT_APPLICABLE, None), deploy_upgrade.answer(action, SOURCE))


if __name__ == "__main__":
    unittest.main()
