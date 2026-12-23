"""One definition of a complete epic (spec 2860): the live stories under an abandoned feature count.

Epic 1 lists feature 2 and stories 5 and 6; feature 2 lists 3 and 4. With 6, 2 and 4 abandoned and
5 done, story 3 is still open."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.common.config import find_repo_root
from quenching.portal.panel import PortalContext
from quenching.portal.panels.portfolio import Portfolio
from quenching.specs import backends, members, store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_mod
from quenching.specs.commands import next as next_mod
from quenching.specs.commands import promote as promote_mod

from test_specs_milestone_scope import Store, doc, run_verb

GONE = "outcome: abandoned"
APPROVED = "approved: yes"


def epic_doc(level: str, listed: str) -> str:
    rest = ("Proposal", "Out of Scope", "Impact", "Validation", "Design", "Alternatives Considered",
            "Open Decisions", "Risks", "Outcome")
    return doc("the epic", level, listed) + "".join(f"\n## {h}\n\n- none — a fixture.\n" for h in rest)


def refs(*ids: object) -> str:
    return "\n".join(f"- [ ] S{n} Item {i} — spec: {i if '#' in str(i) else f'#{i}'}"
                     for n, i in enumerate(ids, 1))


def items(*ids: int) -> str:
    return "\n".join(f"- [ ] S{n} Item {i} — spec: #{i}" for n, i in enumerate(ids, 1))


class Epic(Store):
    LEVEL = "level: epic"

    def setUp(self):
        super().setUp()
        b = self.backend
        b.__init__()                                      # the milestone store, emptied: ids restart at 1
        b.create_spec("plans", epic_doc(self.LEVEL, items(2, 5, 6)))          # 1
        b.create_spec("archive", doc("the feature", GONE, items(3, 4)))             # 2
        b.create_spec("plans", doc("still open", APPROVED))                          # 3
        b.create_spec("archive", doc("given up", GONE))                              # 4
        b.create_spec("archive", doc("delivered", "outcome: done"))                  # 5
        b.create_spec("archive", doc("also given up", GONE))                         # 6
        for target in (next_mod, epic_mod, promote_mod):
            patcher = mock.patch.object(target, "open_backend", return_value=(b, None))
            patcher.start()
            self.addCleanup(patcher.stop)

    def portfolio(self) -> dict:
        subprocess.run(["git", "init", "-q", self.root], check=True)
        root = find_repo_root(os.path.realpath(self.root))
        backends._BACKEND_CACHE.clear()
        backends._BACKEND_CACHE[root] = self.backend
        self.addCleanup(backends._BACKEND_CACHE.clear)
        return Portfolio(loan=store_loan).portfolio(PortalContext(root, "p"), {})

    def status(self) -> dict:
        return run_verb(epic_mod.cmd_epic_status, self.root, epic="1")

    def next(self, **flags) -> dict:
        return run_verb(next_mod.cmd_next, self.root,
                        **{"front": False, "spec": None, "epic": None, "milestone": None,
                           "limit": None, **flags})

    def promote(self, outcome: str = "done", force: bool = False) -> dict:
        return run_verb(promote_mod.cmd_promote, self.root, spec="1", to="archive",
                        outcome=outcome, force=force, dry_run=True, remote=None)


class AbandonedSubEpic(Epic):
    def test_next_says_where_the_story_is_and_the_way_out(self):
        b = self.backend
        b.__init__()
        b.create_spec("plans", epic_doc(self.LEVEL, items(2)))                        # 1
        b.create_spec("archive", doc("sub epic", f"level: epic\n{GONE}", items(3)))   # 2
        b.create_spec("plans", doc("still open", APPROVED))                          # 3
        row = next(r for r in self.next(epic="1")["leftOut"] if r["spec"] == "3")
        self.assertIn("abandoned spec 2", row["why"])
        self.assertIn('specs_write(verb="link_add", epic=', row["why"])


class Declared(Epic):
    def test_status_counts_the_open_story(self):
        got = self.status()
        self.assertEqual((1, 2), (got["progress"]["done"], got["progress"]["total"]))
        self.assertEqual(["3"], [r["spec"] for r in got["under"] if r["status"] != "done"])

    def test_next_counts_it_and_no_abandoned_member(self):
        got = self.next(spec="1")
        self.assertEqual(("blocked", ["3"]), (got["action"], [m["spec"] for m in got["members"]]))
        self.assertIn("1 still open", got["message"])

    def test_next_epic_counts_it(self):
        got = self.next(epic="1")
        self.assertEqual((1, False, ["3"]), (got["remaining"], got["finished"], got["order"]))

    def test_done_is_refused_naming_it(self):
        got = self.promote()
        self.assertEqual("sp-open-tasks", got["code"])
        self.assertEqual((1, ["S1.S1"]), (got["open"], [t["id"] for t in got["openTasks"]]))
        self.assertIn("Item 3", got["openTasks"][0]["text"])

    def test_force_archives_past_it_as_past_any_open_member(self):
        self.assertTrue(self.promote(force=True)["ok"])

    def test_abandoned_is_not_refused(self):
        self.assertTrue(self.promote(outcome="abandoned")["ok"])

    def test_once_the_story_is_done_every_reader_says_complete(self):
        self.backend.docs[3] = ("archive", doc("still open", "outcome: done"))
        self.assertEqual((2, 2), (self.status()["progress"]["done"],
                                  self.status()["progress"]["total"]))
        self.assertIn("every member is done or abandoned", self.next(spec="1")["message"])
        self.assertTrue(self.next(epic="1")["finished"])
        self.assertTrue(self.promote()["ok"])

    def test_a_story_that_moved_to_a_live_feature_follows_it(self):
        self.backend.create_spec("plans", doc("new home", "", items(3)))             # 7
        self.assertEqual((1, 1), (self.status()["progress"]["done"],
                                  self.status()["progress"]["total"]))
        self.assertEqual((0, True), (self.next(epic="1")["remaining"],
                                     self.next(epic="1")["finished"]))
        self.assertTrue(self.promote()["ok"])

    def test_a_release_that_lists_it_is_no_new_home(self):
        self.backend.create_spec("plans", doc("Release 2026-12-01", "", items(3)))   # 7
        self.assertEqual("sp-open-tasks", self.promote()["code"])
        self.assertEqual(1, self.next(epic="1")["remaining"])

    def test_a_missing_story_under_the_abandoned_feature_blocks(self):
        self.backend.docs[2] = ("archive", doc("the feature", GONE, items(3, 99)))
        self.backend.docs[3] = ("archive", doc("still open", "outcome: done"))
        got = self.promote()
        self.assertEqual(["missing"], [t["state"] for t in got["openTasks"]])

    def test_all_members_abandoned_still_closes_as_abandoned(self):
        self.backend.docs[3] = ("archive", doc("still open", GONE))
        self.backend.docs[5] = ("archive", doc("delivered", GONE))
        self.assertEqual(0, self.status()["progress"]["total"])
        self.assertTrue(self.promote(outcome="abandoned")["ok"])

    def test_the_portfolio_counts_it_and_does_not_suggest_closing(self):
        row = self.portfolio()["rows"][0]
        self.assertEqual({"done": 1, "design": 0, "build": 1, "blocked": 0},
                         {k: row["segments"][k] for k in ("done", "design", "build", "blocked")})
        self.assertNotEqual("Concluir o épico", row["next"]["text"])


class Below(Epic):
    """Whatever is live, missing or unreadable below the epic, at any depth, keeps it open, and
    every reader says so. Each test builds its own epic 1; `acme/other` is another repository."""

    REMOTE = "acme/other"

    def setUp(self):
        super().setUp()
        self.backend.__init__()
        self.other = MemoryBackend()
        self.other.index_signature = lambda: ()             # the portal signs what it reads
        for name, value in (("origin_url", "https://example.invalid/acme/here.git"),
                            ("_foreign", self.other)):
            patcher = mock.patch.object(members, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def epic(self, *listed: object) -> None:
        self.backend.create_spec("plans", epic_doc("level: epic", refs(*listed)))

    def add(self, *listed: object, phase: str = "plans", extra: str = APPROVED,
            title: str = "member") -> None:
        self.backend.create_spec(phase, doc(title, extra, refs(*listed)))

    def gone(self, *listed: object, extra: str = "", title: str = "given up") -> None:
        self.add(*listed, phase="archive", extra=f"{GONE}\n{extra}", title=title)

    def done(self, *listed: object) -> None:
        self.add(*listed, phase="archive", extra="outcome: done")

    def assert_open(self, named: str) -> None:
        status = self.status()
        self.assertLess(status["progress"]["done"], status["progress"]["total"])
        promote = self.promote()
        self.assertEqual("sp-open-tasks", promote.get("code"), promote)
        ran = self.next(epic="1")
        self.assertFalse(ran["finished"])
        said = " ".join(t["text"] for t in promote["openTasks"])
        self.assertTrue(f"spec {named}" in said or f"Item {named}" in said, said)
        self.assertGreaterEqual(ran["remaining"], 1)
        self.assertIn(named, [r["spec"] for r in ran["leftOut"]] + ran["order"])
        one = self.next(spec="1")
        self.assertNotIn("every member is", one["message"])
        self.assertNotEqual("promote", one["action"])
        self.assertNotEqual("Concluir o épico", self.portfolio()["rows"][0]["next"]["text"])

    def assert_complete(self) -> None:
        status = self.status()
        self.assertEqual(status["progress"]["done"], status["progress"]["total"])
        self.assertTrue(self.promote()["ok"])
        ran = self.next(epic="1")
        self.assertEqual((0, True), (ran["remaining"], ran["finished"]))
        self.assertIn("every member is", self.next(spec="1")["message"])

    def test_e_a_missing_story_below_a_live_feature_under_an_abandoned_one(self):
        self.epic(2)
        self.gone(3)
        self.add(99)
        self.assert_open("99")

    def test_f_another_repository_s_story_below_a_live_feature_under_an_abandoned_one(self):
        self.epic(2)
        self.gone(3)
        self.add(f"{self.REMOTE}#1", 4)
        self.done()
        self.other.create_spec("plans", doc("far story"))
        self.assert_open(f"{self.REMOTE}#1")

    def test_g_an_abandoned_feature_that_lists_only_another_repository(self):
        self.epic(2, 3)
        self.gone(f"{self.REMOTE}#1")
        self.done()
        self.other.create_spec("plans", doc("far story"))
        self.assert_open(f"{self.REMOTE}#1")

    def test_h_a_missing_direct_member(self):
        self.epic(2, 99)
        self.done()
        self.assert_open("99")

    def test_i_a_live_story_under_an_abandoned_sub_epic(self):
        self.epic(2)
        self.gone(3, extra="level: epic")
        self.add()
        self.assert_open("3")

    def test_j_an_abandoned_release_owns_no_story(self):
        self.epic(2, 4)
        self.gone(3, title="Release 2026-12-01")
        self.add()
        self.done()
        self.assert_complete()

    def test_k_an_abandoned_feature_of_another_repository_is_unknown(self):
        self.epic(f"{self.REMOTE}#1", 2)
        self.done()
        self.other.create_spec("archive", doc("far feature", GONE, refs(2)))
        self.assert_open(f"{self.REMOTE}#1")

    def test_a_live_feature_under_an_abandoned_one_is_open_itself(self):
        self.epic(2)
        self.gone(3)
        self.add(4)
        self.done()
        self.assert_open("3")

    def test_a_missing_story_below_a_delivered_feature(self):
        self.epic(2)
        self.done(99)
        self.assert_open("99")


class MalformedBelow(Epic):
    """A delivered feature whose line for a story does not parse: that story is not walked."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("still open", APPROVED))                       # 7
        self.lost = b.create_spec("archive", doc("delivered feature", "outcome: done",
                                                 "- [] S1 Lost — spec: #7"))      # 8
        b.create_spec("plans", epic_doc(self.LEVEL, items(8)))                    # 9

    def test_the_composite_stays_open_and_names_the_line(self):
        out = run_verb(epic_mod.cmd_epic_status, self.root, epic="9")
        self.assertIn("malformed", str(out["blocked"]))
        self.assertLess(out["progress"]["done"], out["progress"]["total"])


class MalformedOnly(Epic):
    """An abandoned composite whose only member line does not parse is not a story given up."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("still open", APPROVED))                       # 7
        b.create_spec("archive", doc("abandoned feature", GONE, "- [] S1 Lost — spec: #7"))  # 8
        b.create_spec("plans", epic_doc(self.LEVEL, items(8)))                    # 9

    def test_the_composite_stays_open_and_names_the_line(self):
        out = run_verb(epic_mod.cmd_epic_status, self.root, epic="9")
        self.assertIn("malformed", str(out["blocked"]))
        self.assertLess(out["progress"]["done"], out["progress"]["total"])


class Undeclared(Epic):
    LEVEL = ""

    def test_next_counts_only_the_open_story(self):
        got = self.next(spec="1")
        self.assertEqual(["3"], [m["spec"] for m in got["members"]])
        self.assertIn("1 still open", got["message"])

    def test_next_epic_counts_only_the_open_story(self):
        got = self.next(epic="1")
        self.assertEqual((1, False, ["3"]),
                         (got["remaining"], got["finished"], [r["spec"] for r in got["leftOut"]]))

    def test_every_member_done_is_said_after_an_abandonment(self):
        self.backend.docs[3] = ("archive", doc("still open", "outcome: done"))
        self.assertIn("every task and every member is done or abandoned",
                      self.next(spec="1")["message"])
        got = self.next(epic="1")
        self.assertEqual((0, True, []), (got["remaining"], got["finished"], got["leftOut"]))


if __name__ == "__main__":
    unittest.main()
