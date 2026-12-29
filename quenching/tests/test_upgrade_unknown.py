"""The report of an unknown upgrade check: its exit, the code of its refusal and the line that runs it by
hand. The report repeats no advice; following the line shows the whole refusal."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import GitHubStore
from quenching.common import upgrade
from quenching.common.deploy import MANIFEST
from quenching.common.output import shell_line
from quenching.deploy import upgrade as deploy_upgrade
from quenching.mcp import catalog
from test_deploy_upgrade import Base, action

IDS = ["3119-specs-to-git", "3127-extract-old-findings", "3131-keep-the-cards", "3289-findings-log"]
DONE = {"cq": ["config", "check"], "yes": 0}
APPLIES = {"cq": ["config", "check", "shared.guidance.develop"], "yes": 0}
KEYS = ["id", "title", "runner", "status", "check", "exit"]
# Stands for `cq`: prints and exits as `answers.json` says for the words it was asked.
FAKE_CQ = """import json, pathlib, sys
answer = json.loads(pathlib.Path("answers.json").read_text())[" ".join(sys.argv[1:-1])]
sys.stdout.write(answer[1])
sys.exit(answer[0])
"""


def refusal(code="sp-clone-unsure") -> list:
    return [2, json.dumps({"ok": False, "code": code, "message": "why", "remedy": "declare `a.key`"})]


def line(*words) -> str:
    """The line of a check while nothing is written: the `cq` that ran it."""
    return shell_line([sys.executable, catalog.ROUTER_PATH, *words, "--json"])


class Deployed(GitHubStore):
    """The real deploy, and the line it prints run as a person would."""

    def setUp(self):
        super().setUp()
        self.configure({"specs": {}})
        self.assertEqual(0, self.cq("deploy", "--target", str(self.repo), "--harness", "claude", "--write")[0])
        manifest = self.repo / MANIFEST
        document = json.loads(manifest.read_text(encoding="utf-8"))
        manifest.write_text(json.dumps({**document, "upgradePending": IDS}), encoding="utf-8")

    def follow(self, code):
        """Every action is unknown with `code`, and its line prints that refusal and its reason."""
        _, said = self.cq("deploy", "--target", str(self.repo), "--actions")
        report = said["upgrade"]["actions"]
        self.assertEqual([(ident, "unknown", 2, code) for ident in IDS],
                         [(item["id"], item["status"], item["exit"], item["code"]) for item in report])
        yield from self.run_lines(report, code)

    def run_lines(self, report, code):
        for item in report:
            self.assertEqual({*KEYS, "code"}, set(item))
            done = subprocess.run(item["check"], shell=True, cwd=self.repo, env=self.env,
                                  capture_output=True, text=True, encoding="utf-8")
            told = json.loads(done.stdout)
            self.assertEqual((2, code), (done.returncode, told["code"]))
            yield told

    def test_the_line_answers_where_the_installed_cq_lacks_the_verb(self):
        launcher = self.repo / ".agents/quenching/bin/cq"
        current = launcher.read_text(encoding="utf-8")
        launcher.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        self.git("config", "remote.origin.url", "git@work:org/repo.git")
        _, preview = self.cq("deploy", "--target", str(self.repo))
        self.assertEqual(len(IDS), len(list(self.run_lines(preview["upgrade"]["actions"], "sp-clone-unsure"))))
        launcher.write_text(current, encoding="utf-8")
        _, written = self.cq("deploy", "--target", str(self.repo), "--write", "--force")
        report = written["upgrade"]["actions"]
        self.assertEqual([True] * len(IDS),
                         [item["check"].startswith(deploy_upgrade.LAUNCHER + " ") for item in report])
        self.assertEqual(len(IDS), len(list(self.run_lines(report, "sp-clone-unsure"))))

    def test_the_line_of_every_unknown_action_says_why(self):
        self.git("config", "remote.origin.url", "git@work:org/repo.git")
        for told in self.follow("sp-clone-unsure"):
            self.assertIn("a no needs one of these proofs", told["remedy"])
        self.config.write_text('{"backend": "git",', encoding="utf-8")
        for told in self.follow("sp-config-unparseable"):
            self.assertIn(".agents/quenching.json could not be read", told["message"])


class Entries(Base):
    def setUp(self):
        super().setUp()
        script = self.target.parent / "cq.py"
        script.write_text(FAKE_CQ)
        patch = mock.patch.object(catalog, "ROUTER_PATH", str(script))
        patch.start()
        self.addCleanup(patch.stop)

    def entry(self, done, applies=None) -> dict:
        """The report entry of one action whose checks answer `done` and `applies`."""
        (self.target / "answers.json").write_text(json.dumps(
            {"config check": done, "config check shared.guidance.develop": applies}))
        one = {"1-a": upgrade.parse("1-a", action("person", done=DONE, applies=APPLIES if applies else DONE))}
        _, report = deploy_upgrade.evaluate(one, ["1-a"], self.target)
        return report[0] if report else {}

    def test_the_check_that_is_unknown_gives_the_code_and_the_line(self):
        yes, no = [0, "{}"], [1, "{}"]
        of_done, of_applies = line("config", "check"), line("config", "check", "shared.guidance.develop")
        for done, applies, expected in (
                (refusal("of-done"), yes, ("of-done", of_done)),
                (refusal("of-done"), refusal("of-applies"), ("of-done", of_done)),
                (no, refusal("of-applies"), ("of-applies", of_applies)),
                (refusal("of-done"), no, (None, None)), (yes, refusal("of-applies"), (None, None))):
            with self.subTest(done=done, applies=applies):
                item = self.entry(done, applies)
                self.assertEqual(expected, (item.get("code"), item.get("check")))

    def test_what_is_not_shaped_like_a_code_is_left_out(self):
        for value in ("a\nb", "a\n", "a b", "\x1b[31mred", "", "A", "a" * 81, 7, None, ["a"], {"a": 1}):
            with self.subTest(value=value):
                self.assertEqual(KEYS, list(self.entry(refusal(value))))

    def test_no_json_object_and_a_timeout_have_no_code(self):
        for body in ([1, "Traceback (most recent call last):"], [2, "[1]"], [2, ""], [0, "no"], [2, "{}"]):
            with self.subTest(body=body):
                self.assertEqual(KEYS, list(self.entry(body)))
        pathlib.Path(catalog.ROUTER_PATH).write_text("import time; time.sleep(30)")
        with mock.patch.object(deploy_upgrade, "CHECK_SECONDS", 0.5):
            item = self.entry([0, "{}"])
        self.assertEqual((KEYS, None), (list(item), item["exit"]))

    def test_the_text_has_the_code_and_the_line_and_no_advice(self):
        for body, said in ((refusal(), "exit 2, sp-clone-unsure"), ([1, "Traceback"], "exit 1")):
            with self.subTest(said):
                self.assertEqual([f"    its check answered {said}: steps withheld",
                                  f"    to see why, run in the target: {line('config', 'check')}"],
                                 deploy_upgrade.lines([self.entry(body)], [], 0)[1:])


if __name__ == "__main__":
    unittest.main()
