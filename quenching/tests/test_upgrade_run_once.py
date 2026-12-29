"""One deploy runs a check once for each set of words, and reads each `yes` from that one exit."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import upgrade
from quenching.deploy import upgrade as deploy_upgrade
from quenching.mcp import catalog

# Stands for `cq`: logs the words it was asked and exits as `exits.json` says for them.
FAKE_CQ = """import json, pathlib, sys
words = " ".join(sys.argv[1:-1])
with open("calls.log", "a") as log:
    log.write(words + "\\n")
print("{}")
sys.exit(json.loads(pathlib.Path("exits.json").read_text())[words])
"""


def action(ident: str, done: str, applies: str, done_yes=0, applies_yes=1, replaces=()):
    return upgrade.parse(ident, {
        "version": "next", "title": "t", "runner": "person", "do": ["Step"], "replaces": list(replaces),
        "applies": {"cq": applies.split(), "yes": applies_yes},
        "done": {"cq": done.split(), "yes": done_yes}})


class Deploy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        script = self.target / "cq.py"
        script.write_text(FAKE_CQ)
        patch = mock.patch.object(catalog, "ROUTER_PATH", str(script))
        patch.start()
        self.addCleanup(patch.stop)

    def deploy(self, exits: dict, *actions) -> tuple[dict, list[str]]:
        """`({id: status}, the words of each run)` of one deploy over `actions`."""
        log = self.target / "calls.log"
        log.unlink(missing_ok=True)
        (self.target / "exits.json").write_text(json.dumps(exits))
        shipped = {a.id: a for a in actions}
        _, report = deploy_upgrade.evaluate(shipped, list(shipped), self.target)
        return ({item["id"]: item["status"] for item in report},
                log.read_text().splitlines())


class SameWords(Deploy):
    def test_an_unknown_check_runs_once(self):
        self.assertEqual(({"1-a": "unknown"}, ["a b"]),
                         self.deploy({"a b": 2}, action("1-a", "a b", "a b")))

    def test_each_yes_is_read_from_the_one_exit(self):
        for exit_, done_yes, applies_yes, expected in (
                (0, 0, 1, {}), (1, 0, 1, {"1-a": "pending"}), (1, 1, 0, {}),
                (0, 1, 0, {"1-a": "pending"}), (1, 0, 0, {}), (0, 1, 1, {}),
                (1, 1, 1, {}), (0, 0, 0, {})):
            with self.subTest(exit=exit_, done=done_yes, applies=applies_yes):
                self.assertEqual((expected, ["a b"]), self.deploy(
                    {"a b": exit_}, action("1-a", "a b", "a b", done_yes, applies_yes)))

    def test_two_actions_with_the_same_words_run_it_once(self):
        self.assertEqual(({"1-a": "unknown", "2-b": "unknown"}, ["a b"]), self.deploy(
            {"a b": 2}, action("1-a", "a b", "a b"), action("2-b", "a b", "a b")))

    def test_nothing_is_kept_between_deploys(self):
        one = action("1-a", "a b", "a b")
        self.assertEqual(({"1-a": "unknown"}, ["a b"]), self.deploy({"a b": 2}, one))
        self.assertEqual(({"1-a": "pending"}, ["a b"]), self.deploy({"a b": 1}, one))


class DifferentWords(Deploy):
    def test_both_run_and_done_is_first(self):
        for done, applies, expected in (
                (0, 0, {}), (1, 1, {"1-a": "pending"}), (1, 0, {}), (2, 1, {"1-a": "unknown"}),
                (1, 2, {"1-a": "unknown"}), (2, 2, {"1-a": "unknown"}), (2, 0, {})):
            with self.subTest(done=done, applies=applies):
                ran = ["d"] if done == 0 else ["d", "a"]
                self.assertEqual((expected, ran), self.deploy(
                    {"d": done, "a": applies}, action("1-a", "d", "a")))

    def test_one_more_word_is_another_check(self):
        self.assertEqual(({"1-a": "unknown"}, ["a", "a b"]), self.deploy(
            {"a": 2, "a b": 2}, action("1-a", "a", "a b")))

    def test_an_action_that_replaces_another_shares_the_run(self):
        self.assertEqual(({"2-b": "unknown"}, ["a b"]), self.deploy(
            {"a b": 2}, action("1-a", "a b", "a b"),
            action("2-b", "a b", "a b", replaces=["1-a"])))


if __name__ == "__main__":
    unittest.main()
