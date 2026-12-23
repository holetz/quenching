"""A pending write that cites a milestone removed in the meantime is not sent (spec 2862). Two
clones of a temporary bare remote."""

import json
import re
import shlex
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


if __name__ == "__main__":
    unittest.main()
