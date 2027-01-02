"""How a write lands in Postgres: different sections join, the same one refuses, and what read more than it
changed is judged again."""
import hashlib
import unittest
from unittest import mock

import _postgres
from _store_cases import F1, document, finding

from quenching.specs.backends import postgres
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_rows import merge_documents
from quenching.specs.backends.pg_transport import Address
from quenching.specs.backends.postgres import PostgresBackend

BODY = document("One", "x", more="\n## Design\n\nd\n\n## Tasks\n\n- [ ] 1.1 Do\n- [ ] 1.2 Do more\n")


class Merge(unittest.TestCase):
    def merged(self, mine: str, current: str) -> tuple:
        return merge_documents(BODY, mine, current)

    def test_different_sections_join(self):
        text, clash = self.merged(BODY.replace("\nx\n", "\nmine\n"), BODY.replace("\nd\n", "\ntheirs\n"))
        self.assertEqual((BODY.replace("\nx\n", "\nmine\n").replace("\nd\n", "\ntheirs\n"), []), (text, clash))

    def test_the_same_section_or_the_frontmatter_does_not(self):
        retitled = BODY.replace("title: One", "title: Two")
        for mine, current, clash in (
                (BODY.replace("\nd\n", "\n1\n"), BODY.replace("\nd\n", "\n2\n"), ["## Design"]),
                (retitled, BODY.replace("\nd\n", "\n2\n"), ["the frontmatter"]),
                (BODY.replace("\nd\n", "\n1\n"), retitled, ["the frontmatter"])):
            with self.subTest(clash):
                self.assertEqual((None, clash), self.merged(mine, current))

    def test_added_sections_go_where_their_writer_put_them(self):
        mine = BODY.replace("## Design", "## Impact\n\ni\n\n## Design")
        current = BODY + "\n## Handoff\n\nh\n"
        self.assertEqual((mine + "\n## Handoff\n\nh\n", []), self.merged(mine, current))
        self.assertEqual((None, ["## Impact"]), self.merged(mine, BODY.replace("## Design", "## Impact\n\nj\n\n## Design")))

    def test_one_added_after_a_section_that_went_away_follows_the_one_before_it(self):
        mine = BODY.replace("## Design\n\nd\n\n", "## Design\n\nd\n\n## Risks\n\nr\n\n")
        current = BODY.replace("## Design\n\nd\n\n", "")
        self.assertEqual((current.replace("## Tasks", "## Risks\n\nr\n\n## Tasks"), []), self.merged(mine, current))

    def test_one_added_with_nothing_left_before_it_comes_first(self):
        mine = BODY.replace("## Design", "## Risks\n\nr\n\n## Design")
        current = BODY.replace("## Problem\n\nx\n\n", "")
        self.assertEqual((current.replace("## Design", "## Risks\n\nr\n\n## Design"), []), self.merged(mine, current))

    def test_a_section_added_at_the_end_is_no_change_of_the_one_before(self):
        mine = BODY.replace("- [ ] 1.1", "- [x] 1.1")
        current = BODY + "\n## Outcome\n\no\n"
        self.assertEqual((mine + "\n## Outcome\n\no\n", []), self.merged(mine, current))
        self.assertEqual((current, []), merge_documents(BODY, BODY, current, ("Tasks",)))

    def test_the_layout_stands_when_nobody_else_wrote(self):
        read = BODY.replace("\nx\n\n", "\nx\n\n\n").replace("\nd\n\n", "\nd\n")
        for mine in (read.replace("1.1 Do", "1.1 Done"), read.replace("\nx\n\n\n", "\nx\n\n")):
            with self.subTest(mine):
                self.assertEqual((mine, []), merge_documents(read, mine, read))

    def test_one_added_before_a_section_the_other_renamed_is_refused(self):
        mine = BODY.replace("## Design", "## Risks\n\nr\n\n## Design")
        current = BODY.replace("## Problem", "## Context")
        self.assertEqual((None, ["the order of the sections"]), self.merged(mine, current))

    def test_two_first_sections_added_at_once_are_refused(self):
        """Problem beside Proposal: with no section before either, which goes first is not known."""
        for read in (BODY.replace("## Problem\n\nx\n\n", ""), BODY[:BODY.index("## Problem")]):
            at = read.index("## Design") if "## Design" in read else len(read)
            mine, current = (f"{read[:at]}## {name}\n\nn\n\n{read[at:]}" for name in ("Problem", "Proposal"))
            with self.subTest(read):
                self.assertEqual((None, ["the order of the sections"]), merge_documents(read, mine, current))
                self.assertEqual((mine, []), merge_documents(read, mine, read))

    def test_a_section_taken_out(self):
        mine = BODY.replace("## Design\n\nd\n\n", "")
        text, clash = self.merged(mine, BODY.replace("\nx\n", "\ntheirs\n"))
        self.assertEqual((mine.replace("\nx\n", "\ntheirs\n"), []), (text, clash))

    def test_sections_in_another_order_do_not_join(self):
        mine = document("One", "x", more="\n## Tasks\n\n- [ ] 1.1 Do\n- [ ] 1.2 Do more\n\n## Design\n\nd\n")
        mine = mine.replace("- [ ] 1.2 Do more\n\n", "- [ ] 1.2 Do more\n").replace("\nd\n", "\nd\n\n")
        self.assertEqual((None, ["the order of the sections"]), self.merged(mine, BODY.replace("\nx\n", "\ny\n")))

    def test_a_join_that_would_read_as_other_sections_does_not(self):
        """An open fence swallows what comes after it."""
        mine = BODY.replace("\nx\n", "\n```\nopen\n")
        self.assertIsNone(self.merged(mine, BODY + "\n## Handoff\n\nh\n")[0])


class Store(unittest.TestCase):
    def setUp(self):
        self.repository = _postgres.repository()
        self.a, self.b = self.connect(), self.connect()

    def connect(self) -> PostgresBackend:
        server = _postgres.server()
        store = PostgresBackend(Address(server.host, server.database, server.user, server.port, server.password,
                                        psql=server.psql), self.repository)
        self.addCleanup(store.close)
        return store

    def info(self, store: PostgresBackend, spec_id: int = 1) -> dict:
        info, err = store.read_spec(spec_id)
        self.assertEqual({}, err)
        return info

    def text(self, spec_id: int = 1) -> str:
        return self.info(self.connect(), spec_id)["text"]

    def refused(self, code: str, call) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        self.assertEqual(code, caught.exception.err["code"], caught.exception.err)
        return caught.exception.err

    def between(self, store: PostgresBackend, other, times: int = 1) -> list:
        """Run `other()` after `store` judged a write and before it lands, `times` times. Answers the list each
        call of the database is added to."""
        sent, send = [], store._send

        def late(read, changes):
            if len(sent) < times:
                other()
            sent.append(read)
            return send(read, changes)
        patcher = mock.patch.object(store, "_send", late)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sent


class Writes(Store):
    def test_two_writers_of_different_sections_both_land(self):
        self.a.create_spec("plans", BODY)
        one, two = self.info(self.a), self.info(self.b)
        self.a.write_spec(one, BODY.replace("\nd\n", "\ntheirs\n"))
        self.b.write_spec(two, BODY.replace("\nx\n", "\nmine\n"))
        self.assertEqual(BODY.replace("\nd\n", "\ntheirs\n").replace("\nx\n", "\nmine\n"), self.text())
        # The writer goes on from its own text, and what the other one wrote still stands.
        self.b.write_spec(two, BODY.replace("\nx\n", "\nmine again\n"))
        self.assertEqual(BODY.replace("\nd\n", "\ntheirs\n").replace("\nx\n", "\nmine again\n"), self.text())

    def test_the_join_happens_when_the_other_one_comes_in_between(self):
        self.a.create_spec("plans", BODY)
        one, two = self.info(self.a), self.info(self.b)
        sent = self.between(self.b, lambda: self.a.write_spec(one, BODY.replace("\nd\n", "\ntheirs\n")))
        self.b.write_spec(two, BODY.replace("1.1 Do", "1.1 Done"))
        self.assertEqual(2, len(sent))
        self.assertEqual(BODY.replace("\nd\n", "\ntheirs\n").replace("1.1 Do", "1.1 Done"), self.text())
        self.assertEqual(["create", "section", "section"], [e["kind"] for e in self.a.list_events()[0]])

    def test_the_second_writer_of_a_section_is_refused_by_name(self):
        self.a.create_spec("plans", BODY)
        one, two = self.info(self.a), self.info(self.b)
        theirs = BODY.replace("\nd\n", "\ntheirs\n")
        self.a.write_spec(one, theirs)
        err = self.refused("sp-pg-stale-write", lambda: self.b.write_spec(two, BODY.replace("\nd\n", "\nmine\n")))
        self.assertIn("spec 1", err["message"])
        self.assertIn("## Design", err["message"])
        self.assertEqual(theirs, self.text())

    def test_a_record_needs_the_whole_document_as_it_was_read(self):
        self.a.create_spec("plans", BODY)
        one, two = self.info(self.a), self.info(self.b)
        self.a.write_spec(one, BODY.replace("\nd\n", "\ntheirs\n"))
        approved = BODY.replace("---\n\n# One", "approved: {date: 2027-01-01}\n---\n\n# One")
        err = self.refused("sp-pg-stale-write", lambda: self.b.write_spec(two, approved))
        self.assertIn("frontmatter", err["message"])

    def test_a_batch_with_one_refused_document_writes_none(self):
        self.a.create_spec("plans", BODY)
        self.a.create_spec("plans", BODY)
        one, two, other = self.info(self.b), self.info(self.b, 2), self.info(self.a)
        self.a.write_spec(other, BODY.replace("\nd\n", "\ntheirs\n"))
        mine = BODY.replace("\nd\n", "\nmine\n")
        self.refused("sp-pg-stale-write", lambda: self.b.write_specs([(two, mine), (one, mine)]))
        self.assertEqual(BODY, self.text(2))

    def test_a_write_is_one_call_of_the_database(self):
        self.a.create_spec("plans", BODY)
        info = self.info(self.a)
        before = self.a.psql.statements
        self.a.write_spec(info, BODY.replace("\nd\n", "\n1\n"))
        self.assertLessEqual(self.a.psql.statements - before, 3)        # the revision, the directory, the write


#: Some 4,000 characters that no compression shortens enough for an index.
LONG = "".join(hashlib.sha256(bytes([n])).hexdigest() for n in range(63))


class LongHeading(Store):
    def test_it_is_refused_by_name(self):
        err = self.refused("sp-pg-denied", lambda: self.a.create_spec("plans", BODY + f"\n## {LONG}\n\nz\n"))
        self.assertIn(f"## {LONG[:60]}", err["message"])
        self.assertIn("shorten", err["message"])
        self.assertEqual([], self.b.list_specs())

    def test_two_are_both_named(self):
        """The index holds the longer one, which compresses, and refuses the other."""
        err = self.refused("sp-pg-denied", lambda: self.a.create_spec(
            "plans", BODY + f"\n## {'a' * 5000}\n\nz\n\n## {LONG[:3000]}\n\nz\n"))
        for heading in ("a" * 60, LONG[:60]):
            self.assertIn(f"## {heading}", err["message"])
        self.assertIn("one or more", err["message"])

    def test_one_added_to_a_spec_leaves_it_as_it_was(self):
        self.a.create_spec("plans", BODY)
        info = self.info(self.a)
        err = self.refused("sp-pg-denied", lambda: self.a.write_spec(info, BODY + f"\n## {LONG}\n\nz\n"))
        self.assertIn("spec 1", err["message"])
        self.assertEqual(BODY, self.text())

    def test_a_long_one_that_the_index_holds_lands(self):
        for heading in (LONG[:2000], "a" * 4000):
            with self.subTest(len(heading)):
                text = BODY + f"\n## {heading}\n\nz\n"
                locator = self.a.create_spec("plans", text)
                self.assertEqual(text, self.text(int(locator.rsplit("/", 1)[1].removesuffix(".md"))))


class Again(Store):
    """A second write from the `info` of the first."""

    def setUp(self):
        super().setUp()
        self.a.create_spec("plans", BODY)
        self.mine = self.info(self.a)
        self.a.write_spec(self.mine, BODY.replace("\nx\n", "\nfirst\n"))

    def theirs(self, old: str, new: str) -> None:
        info = self.info(self.b)
        self.b.write_spec(info, info["text"].replace(old, new))

    def test_the_text_put_back_is_stored(self):
        self.theirs("\nd\n", "\ntheirs\n")
        self.a.write_spec(self.mine, BODY)
        self.assertEqual(BODY.replace("\nd\n", "\ntheirs\n"), self.text())

    def test_another_text_lands_beside_what_the_other_wrote(self):
        self.theirs("\nd\n", "\ntheirs\n")
        self.a.write_spec(self.mine, BODY.replace("\nx\n", "\nsecond\n"))
        self.assertEqual(BODY.replace("\nd\n", "\ntheirs\n").replace("\nx\n", "\nsecond\n"), self.text())

    def test_a_section_the_other_changed_since_is_refused(self):
        self.theirs("\nfirst\n", "\ntheirs\n")
        stored = self.text()
        self.refused("sp-pg-stale-write", lambda: self.a.write_spec(self.mine, BODY.replace("\nx\n", "\nsecond\n")))
        self.assertEqual(stored, self.text())

    def test_with_nobody_else_both_writes_land(self):
        self.a.write_spec(self.mine, BODY)
        self.assertEqual(BODY, self.text())


class Judged(Store):
    def test_a_write_waits_for_nobody_elses_document(self):
        self.a.create_spec("plans", BODY)
        self.a.create_spec("plans", BODY)
        info, other = self.info(self.a), self.info(self.b, 2)
        sent = self.between(self.a, lambda: self.b.write_spec(other, BODY.replace("\nd\n", "\n2\n")))
        self.a.write_spec(info, BODY.replace("\nd\n", "\n1\n"))
        self.assertEqual(1, len(sent))
        sent = self.between(self.a, lambda: self.b.create_spec("plans", BODY))
        self.a.create_spec("plans", BODY)
        self.assertEqual(1, len(sent))
        self.assertEqual([1, 2, 3, 4], [r["id"] for r in self.b.list_specs()])

    def test_an_archive_settles_the_finding_the_spec_took_meanwhile(self):
        self.a.create_spec("plans", BODY)
        self.a.add_findings({F1: finding(F1)}, lambda _: True)

        def take():
            self.b.update_finding(F1, lambda held, *_: ({**held, "status": {
                "state": "spec", "ref": 1, "at": "2027-01-01T12:00:00Z", "agent": False}}, False))
        sent = self.between(self.a, take)
        info = self.info(self.a)
        self.a.move_spec(info, "archive", BODY.replace("---\n\n# One", "outcome: done\n---\n\n# One"))
        self.assertEqual(2, len(sent))
        self.assertIn("revision", sent[0])
        self.assertEqual([F1], [f["id"] for f in self.a.ended_findings])

    def test_an_element_is_changed_over_what_it_says_now(self):
        self.a.update_element("milestone", "m", lambda *_: ({"id": "m", "n": 0}, None))

        def more(held, _):
            return {**held, "n": held["n"] + 1}, None
        sent = self.between(self.a, lambda: self.b.update_element("milestone", "m", more))
        self.a.update_element("milestone", "m", more)
        self.assertEqual((2, 2), (len(sent), self.a.list_elements("milestone")[0][0]["n"]))

    def test_a_milestone_that_went_away_is_cited_by_nobody(self):
        self.a.create_spec("plans", BODY)
        self.a.update_element("milestone", "m", lambda *_: ({"id": "m", "name": "M"}, None))
        citing = BODY.replace("---\n\n# One", "milestones: [m]\n---\n\n# One")
        info = self.info(self.a)
        sent = self.between(self.a, lambda: self.b.update_element("milestone", "m", lambda *_: (None, None)))
        err = self.refused("sp-milestone-gone", lambda: self.a.write_spec(info, citing))
        self.assertEqual(1, len(sent))
        self.assertIn("`m`", err["message"])
        self.assertEqual(BODY, self.text())

    def test_a_write_that_always_loses_stops(self):
        self.a.update_element("milestone", "m", lambda *_: ({"id": "m", "n": 0}, None))
        seen = iter(range(1, 100))
        sent = self.between(self.a, lambda: self.b.update_element(
            "milestone", "m", lambda *_: ({"id": "m", "n": next(seen)}, None)), times=99)
        with mock.patch.object(postgres, "RACE_S", 0):
            err = self.refused("sp-pg-stale-write", lambda: self.a.update_element(
                "milestone", "m", lambda held, _: ({**held, "mine": True}, None)))
        self.assertEqual((postgres.MAX_ATTEMPTS, postgres.MAX_ATTEMPTS), (len(sent), err["attempts"]))
        self.assertNotIn("mine", self.b.list_elements("milestone")[0][0])

    def test_a_read_sees_one_revision(self):
        """A document that changes between the listing and its text starts the read again."""
        self.a.create_spec("plans", BODY)
        ask, done = self.a.psql.ask, []

        def late(sql, *values):
            if "string_agg" in sql and not done:
                done.append(1)
                self.b.write_spec_now(1, lambda info: info["text"] + "\nlater\n")
                self.b.create_spec("plans", BODY)
            return ask(sql, *values)
        with mock.patch.object(self.a.psql, "ask", late):
            held = self.a.read_specs([1, 2])
        self.assertTrue(held["1"]["text"].endswith("later\n"))
        self.assertIsNotNone(held["2"])


class Refused(Store):
    def test_a_nul_is_refused_by_name(self):
        self.assertIn("specs/1.md", self.refused("sp-pg-nul", lambda: self.a.create_spec(
            "plans", document("One", "a\0b")))["message"])
        self.assertEqual([], self.a.list_specs())

    def test_a_repository_that_takes_no_write(self):
        self.a.create_spec("plans", BODY)
        _postgres.server().run("update quenching.repository set state = 'moved' where name = "
                               + _postgres.literal(self.repository))
        for call in (lambda: self.a.create_spec("plans", BODY), lambda: self.a.write_config({})):
            self.assertIn("moved", self.refused("sp-pg-denied", call)["message"])
        self.repository = "nobody"
        lost = self.connect()
        for call in (lost.list_specs, lambda: lost.create_spec("plans", BODY)):
            self.assertIn("nobody", self.refused("sp-pg-denied", call)["message"])

    def test_the_leak_guard_and_the_lock_refuse_here_too(self):
        secret = "gh" + "p_" + "a1B2c3D4e5" * 4
        self.refused("sp-leak", lambda: self.a.create_spec("plans", document("One", secret)))
        self.refused("sp-leak", lambda: self.a.write_artifact(None, "a.md", secret))
        with mock.patch.dict("os.environ", {"QUENCHING_SPECS_READ_ONLY": "1"}):
            self.refused("sp-read-only", lambda: self.a.create_spec("plans", BODY))
        self.assertEqual(([], []), (self.a.list_specs(), self.a.list_artifacts()))


if __name__ == "__main__":
    unittest.main()
