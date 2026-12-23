"""A pending write that cites a milestone removed in the meantime is not sent (spec 2862). Two
clones of a temporary bare remote."""

import json
import os
import re
import shlex
import subprocess
import sys
import unittest

import _paths  # noqa: F401
from test_specs_notes import Store
from quenching.mcp import cli as mcp_cli
from quenching.specs.backends.git import GitBackend


class GoneMilestone(Store):
    def setUp(self):
        super().setUp()
        self.ok(self.a, "milestone-set", "m9", "--name", "Nine")
        self.push(self.a)
        self.b = self.repo("b", [{"id": "ana", "name": "Ana", "roles": ["po"]}])

    def ok(self, path, *argv):
        code, got = self.run_cli(path, *argv, "--json")
        self.assertEqual(0, code, got)
        return got

    def test_the_push_refuses_naming_the_milestone_and_keeps_the_queue(self):
        self.ok(self.a, "milestone", "1", "m9")
        self.ok(self.a, "title", "2", "Renamed")
        self.ok(self.b, "milestone-set", "m9", "--remove")
        tip = self.remote_tip()
        code, got = self.run_cli(self.a, "push", "--json")
        self.assertEqual((2, "sp-milestone-gone"), (code, got["code"]), got)
        for said in ("m9", "cq specs milestone 1 --remove m9", "cq specs milestone-set m9",
                     'specs_write(verb="milestone", spec="1", remove=["m9"])',
                     'specs_external(verb="push")'):
            self.assertIn(said, got["message"])
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual([1, 2], GitBackend(self.a).pending_state()["specs"])

        self.ok(self.a, "milestone", "1", "--remove", "m9")
        self.ok(self.a, "push")
        self.assertIn("Renamed", self.remote_file("specs/2.md"))
        self.assertNotIn("m9", self.remote_file("specs/1.md"))

    def test_doctor_names_the_stuck_queue_and_the_milestone(self):
        self.refusal()
        _, got = self.run_cli(self.a, "doctor", "--json")
        found = [f for f in got["findings"] if f["code"] == "sp-milestone-gone"]
        self.assertEqual(1, len(found), got)
        for said in ("spec 1", "m9", "nothing", "cq specs milestone 1 --remove m9"):
            self.assertIn(said, found[0]["message"])

    def refusal(self) -> str:
        self.ok(self.a, "milestone", "1", "m9")
        self.ok(self.a, "title", "2", "Renamed")
        self.ok(self.b, "milestone-set", "m9", "--remove")
        code, got = self.run_cli(self.a, "push", "--json")
        self.assertEqual((2, "sp-milestone-gone"), (code, got["code"]), got)
        return got["message"]

    def drained(self):
        self.assertFalse((GitBackend(self.a).pending_state() or {}).get("specs"))
        self.assertIn("Renamed", self.remote_file("specs/2.md"))

    def commands(self, message) -> list[list[str]]:
        return [shlex.split(c.replace("<name>", "Again"))[2:]
                for quoted in re.findall(r"`(cq specs [^`]*)`", message)
                for c in quoted.split("; ")]

    def test_the_mcp_calls_the_message_gives_run_and_drain_the_queue(self):
        message = self.refusal()
        calls = re.findall(r'(specs_\w+)\(([^()]*)\)', message)
        self.assertEqual(2, len(calls), message)
        for tool, said in calls:
            args = {name: json.loads(value)
                    for name, value in re.findall(r'(\w+)=("[^"]*"|\[[^\]]*\])', said)}
            payload, failed = mcp_cli.surface().call_tool(tool, args, self.a, None)
            self.assertFalse(failed, (tool, args, payload))
        self.drained()

    def test_the_commands_that_take_the_citation_off_run_and_drain_the_queue(self):
        off, _, push = self.commands(self.refusal())
        for argv in (off, push):
            self.ok(self.a, *argv)
        self.drained()

    def test_the_commands_that_create_it_again_run_and_drain_the_queue(self):
        _, again, push = self.commands(self.refusal())
        for argv in (again, push):
            self.ok(self.a, *argv)
        self.drained()
        self.assertIn("m9", self.remote_file("specs/1.md"))

    def test_creating_the_milestone_again_is_not_refused(self):
        self.ok(self.a, "milestone", "1", "m9")
        self.ok(self.b, "milestone-set", "m9", "--remove")
        self.ok(self.a, "milestone-set", "m9", "--name", "Nine again")
        self.assertIn("m9", self.remote_file("specs/1.md"))

    def test_a_milestone_the_repository_file_declares_is_sent(self):
        self.ok(self.a, "milestone", "1", "m1")
        self.ok(self.a, "push")
        self.assertIn("m1", self.remote_file("specs/1.md"))


CQ = os.path.join(os.path.dirname(__file__), os.pardir, "assets", "bin", "cq")


class GoneMilestoneWithAnOddId(Store):
    """An id from the shared store reaches the suggested commands quoted, never as shell text."""

    def refusal(self, ident) -> str:
        self.declare(self.a, ident)
        self.ok(self.a, "milestone", "1", ident)
        self.b = self.repo("b", [{"id": "ana", "name": "Ana", "roles": ["po"]}])
        self.ok(self.b, "milestone-set", ident, "--remove")
        code, got = self.run_cli(self.a, "push", "--json")
        self.assertEqual((2, "sp-milestone-gone"), (code, got["code"]), got)
        return got["message"]

    def declare(self, path, ident):
        store = GitBackend(path)
        store.write_config({**store.read_config(), "milestones": [{"id": ident, "name": "Odd"}]})
        self.push(path)

    def ok(self, path, *argv):
        code, got = self.run_cli(path, *argv, "--json")
        self.assertEqual(0, code, got)
        return got

    def bash(self, command):
        script = f'cq() {{ {shlex.quote(sys.executable)} {shlex.quote(CQ)} "$@"; }}\n{command}'
        done = subprocess.run(["bash", "-ec", script], cwd=self.a, capture_output=True, text=True,
                              env={**os.environ, "QUENCHING_AGENT": "0"})
        self.assertEqual(0, done.returncode, (command, done.stdout, done.stderr))

    def check(self, ident):
        message = self.refusal(ident)
        self.assertNotIn("create it again", message)
        for command in re.findall(r"`(cq specs [^`]*)`", message):
            self.bash(command)
        self.assertFalse(os.path.exists(os.path.join(self.a, "PWNED")), message)
        self.assertFalse((GitBackend(self.a).pending_state() or {}).get("specs"), message)
        said = message.split('specs_write(verb="milestone", spec="1", remove=', 1)[1]
        self.assertEqual([ident], json.JSONDecoder().raw_decode(said)[0])

    def test_a_blank(self):
        self.check("Sprint 9")

    def test_an_apostrophe(self):
        self.check("ana's")

    def test_double_quotes(self):
        self.check('the "big" one')

    def test_a_shell_command(self):
        self.check("a;touch PWNED")


if __name__ == "__main__":
    unittest.main()
