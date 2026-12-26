"""The shipped action that asks a person whether to keep the cards, run by the real deploy's checks in
each state a target may be in."""
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import DOCS, GitHubStore, spec_doc
from quenching.deploy import upgrade as deploy_upgrade

SOURCE = pathlib.Path(__file__).resolve().parents[1]
ID = "3131-keep-the-cards"
CARDED = {15: ("plans", spec_doc("Five", "card: {provider: github, number: 9}"))}


class KeepTheCards(GitHubStore):
    def report(self):
        """What a deploy says of the action here: `(ids still pending, the report)`."""
        actions = deploy_upgrade.load(SOURCE)
        with mock.patch.dict(os.environ, self.env, clear=True):
            return deploy_upgrade.evaluate(actions, [ID], self.repo)

    def test_the_payload_ships_it_for_a_person(self):
        action = deploy_upgrade.load(SOURCE)[ID]
        self.assertEqual(("person", ()), (action.runner, action.run))
        steps = " ".join(action.do)
        for said in ("specs.card.provider", ".agents/quenching.json", '"github"', '"none"', "Commit"):
            self.assertIn(said, steps)

    def test_it_waits_for_the_migration_then_for_the_person(self):
        self.hold({**DOCS, **CARDED})
        kept, (said,) = self.report()
        self.assertEqual(([ID], "unknown", 2), (kept, said["status"], said["exit"]))
        self.assertNotIn("do", said)
        code, answer = self.migrate("--write")
        self.assertEqual(0, code, answer)
        kept, (said,) = self.report()
        self.assertEqual(([ID], "pending", "person"), (kept, said["status"], said["runner"]))
        self.assertTrue(said["do"])
        for provider in ("none", "github"):
            with self.subTest(provider):
                document = json.loads(self.config.read_text(encoding="utf-8"))
                document.setdefault("specs", {})["card"] = {"provider": provider}
                self.configure(document)
                self.assertEqual(([], []), self.report())

    def test_a_repository_with_no_card_is_asked_nothing(self):
        self.hold(DOCS)
        self.assertEqual(0, self.migrate("--write")[0])
        self.assertEqual(([], []), self.report())


if __name__ == "__main__":
    unittest.main()
