"""`cq specs card-choice`: whether the card choice is owed, for each state a repository may be in, with
the real `cq` over the old stores of `_legacy_store`."""
import json
import sys
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import DOCS, GitHubStore, spec_doc


class CardChoice(GitHubStore):
    def choice(self):
        code, said = self.cq("specs", "card-choice")
        return code, {key: said.get(key) for key in ("ok", "owed", "provider", "reason", "count")}

    def says(self, code, reason, provider=None, count=None):
        self.assertEqual((code, {"ok": True, "owed": code == 1, "provider": provider, "reason": reason,
                                 "count": count}), self.choice())

    def unsure(self):
        code, said = self.cq("specs", "card-choice")
        self.assertEqual((2, "sp-clone-unsure"), (code, said["code"]))

    def carded(self):
        """A git store with one spec that has a card and one that has none."""
        self.configure({"backend": "git"})
        for title in ("Uma", "Outra"):
            self.assertEqual(0, self.cq("specs", "new", title)[0])
        self.assertEqual(0, self.cq("specs", "record", "1", "card", "--set", "number=1", "--set",
                                    "provider=github")[0])

    def declare(self, provider, path=None):
        document = {"backend": "git", "specs": {"card": {"provider": provider}}}
        if path is None:
            return self.configure(document)
        path.write_text(json.dumps(document), encoding="utf-8")

    def test_a_card_and_no_declaration_owe_the_choice(self):
        self.carded()
        self.says(1, "undeclared", count=1)
        self.configure({"specs": {}})
        self.says(1, "undeclared", count=1)
        self.declare("jira")
        self.says(1, "undeclared", count=1)
        self.assertEqual(([], []), (self.writes(), self.calls()), "the tracker was asked")

    def test_a_declared_card_none_included_settles_it(self):
        self.carded()
        for provider in ("none", "github", "azure-boards"):
            with self.subTest(provider):
                self.declare(provider)
                self.says(0, "declared", provider)

    def test_a_personal_layer_does_not_decide_for_the_repository(self):
        self.carded()
        personal = self.base / "home" / "none.json"
        self.declare("none", personal)
        self.says(1, "undeclared", count=1)

    def test_no_card_and_no_github_owe_nothing(self):
        self.configure({"backend": "git"})
        self.assertEqual(0, self.cq("specs", "new", "Uma")[0])
        self.unsure()                               # the spec was not sent
        self.assertEqual(0, self.cq("specs", "push")[0])
        self.says(0, "no-card", count=0)
        self.git("config", "remote.origin.url", "git@gitlab.example.test:org/repo.git")
        self.says(0, "no-github")
        self.carded()
        self.assertEqual(0, self.cq("specs", "push")[0])
        self.unsure()

    def test_the_key_that_declares_an_ssh_alias_is_the_choice_itself(self):
        self.carded()
        self.git("config", "remote.origin.url", "git@work:org/repo.git")
        self.unsure()
        self.declare("github")
        self.says(0, "declared", "github")

    def test_a_store_that_is_refused_or_unread_answers_nothing(self):
        self.hold(DOCS)
        code, said = self.cq("specs", "card-choice")
        self.assertEqual((2, "sp-store-tracker-retired"), (code, said["code"]))
        self.configure({"backend": "git"})
        self.git("config", "remote.origin.url", "file:///nowhere/store.git")
        code, said = self.cq("specs", "card-choice")
        self.assertEqual((2, False), (code, said["ok"]))

    def test_right_after_a_migration_the_old_items_are_no_cards(self):
        self.hold(DOCS)
        self.assertEqual(2, self.cq("specs", "card-choice")[0])
        code, said = self.migrate("--write")
        self.assertEqual(0, code, said)
        self.says(0, "no-card", count=0)

    def test_right_after_a_migration_of_a_spec_that_had_a_card(self):
        self.hold({**DOCS, 15: ("plans", spec_doc("Five", "card: {provider: github, number: 9}"))})
        code, said = self.migrate("--write")
        self.assertEqual(0, code, said)
        self.says(1, "undeclared", count=1)


if __name__ == "__main__":
    unittest.main()
