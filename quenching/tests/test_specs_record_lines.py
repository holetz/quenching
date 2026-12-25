"""A filled record is not proof that the document's record was read (spec 2519): the last of two
copies, a half-read block, or a key spelled so the reader skips it archived unmerged work, and a
`merge` nobody could read ended another machine's lease. Every case goes through its verb."""
import argparse
import contextlib
import importlib
import io
import json
import os
import random
import subprocess
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_claims as claims_fixture
import test_specs_promote_gate as gate
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs import claims
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import promote, reconcile
from quenching.specs.commands.output import Emitter
from quenching.specs.parse import fields
from quenching.specs.parse.derive import derive_info
from quenching.specs.parse.epics import member_state
from quenching.specs.parse.records import record_defect

next_module = importlib.import_module("quenching.specs.commands.next")
read_module = importlib.import_module("quenching.specs.commands.read")

WORK = "branch: {base: main, work: plan/1-x}\n"

# The unmerged work is on record in each, whole, in a form YAML accepts: read, so `sp-not-merged`.
READ = {
    "blank line, then the block": "branch:\n\n  base: main\n  work: plan/1-x\n",
    "blank line inside the block": "branch:\n  base: main\n\n  work: plan/1-x\n",
    "comment before the block": "branch:\n# cut by hand\n  base: main\n  work: plan/1-x\n",
    "indented comment in the block": "branch:\n  base: main\n  # cut by hand\n  work: plan/1-x\n",
    "double-quoted key": '"branch": {base: main, work: plan/1-x}\n',
    "single-quoted key": "'branch': {base: main, work: plan/1-x}\n",
}
# The document names the work and the reader returns something else: `sp-record-unreadable`.
REFUSED = {
    "broken branch, then a copy": "branch: {base: main, work: plan/1-x\nbranch: {base: main, work: main}\n",
    "good branch, then a copy": f"{WORK}branch: {{base: main, work: main}}\n",
    "good branch, then a blank copy": f"{WORK}branch:\n",
    "broken merge, then a copy": f"{WORK}merge: {{strategy: merge\nmerge: {{strategy: merge}}\n",
    "two work in the map": "branch: {base: main, work: plan/1-x, work: main}\n",
    "two work in the block": "branch:\n  base: main\n  work: plan/1-x\n  work: main\n",
    "indented under the title": " branch: {base: main, work: plan/1-x}\n",
    "indented block": " branch:\n   base: main\n   work: plan/1-x\n",
    "nested in another record": "refined:\n  mode: compose\n  branch: {base: main, work: plan/1-x}\n",
    "under a list": "tags:\n  - a\n  branch: {base: main, work: plan/1-x}\n",
    "capital": "Branch: {base: main, work: plan/1-x}\n",
    "no colon": "branch {base: main, work: plan/1-x}\n",
    "no colon, plain": "branch plan/1-x\n",
    "unindented block": "branch:\nbase: main\nwork: plan/1-x\n",
    "nested block after a blank line": "branch:\n\n  base: main\n  work:\n    plan/1-x\n",
    "unindented map": "branch:\n{base: main, work: plan/1-x}\n",
    "below the closed fence": f"---\n\n{WORK}",
    "line after the map": "branch: {base: main, work: main}\n  work: plan/1-x\n",
    "line the block stops at": "branch:\n  base: main\n  work: main\n  then plan/1-x\n",
    "a null": "branch: null\n",
    "unindented list": "branch:\n- base: main\n- work: plan/1-x\n",
    "list on several lines": "branch: [\n  base: main,\n  work: plan/1-x\n]\n",
    "part without a key": "branch: {base: main, work: main, plan/1-x}\n",
    "sub-keys cut at the first colon": f'{WORK}merge: {{commit: abc1234, "k:x": 1, "k:y": 2}}\n',
    "a colon with no space after a sub-key": "branch: {base: main, work: plan/1-x, work://b: c}\n",
    "block sub-keys cut at the first colon": f"{WORK}merge:\n  commit: abc1234\n  k l:x: 1\n  k l:y: 2\n",
}
# Text that mentions a record and is not one: the spec archives.
PROSE = (
    "description: >\n  branch: the word, in prose\n  merge: {strategy: merge}\n",
    "description: |\n  pr: 42\n  approved: by nobody\n",
    'description: "quoted text\n  merge: and more"\n',
    "tags: [branch, merge]\n",
    "branch-policy: keep\n",
    "subject: merge the branch\n",
    "branch:\napproved: {date: 2026-07-27, by: human}\nreviewed:\n",
    "approved:\ntype: x\n",
    "branch: {}\nmerge: { }\npr: ''\n",
)


def _doc(records, tasks="- [x] 1.1 Done\n"):
    return gate._document(tasks).replace("date: 2026-08-11\n", f"date: 2026-08-11\n{records}", 1)


class TheArchive(unittest.TestCase):
    git = gate.ArchiveWaitsForMerge.git

    def setUp(self):
        gate.ArchiveWaitsForMerge.setUp(self)

    def archive(self, text, force=False):
        self.backend.create_spec("plans", text)
        sid = max(self.backend.docs)
        args = argparse.Namespace(json=True, spec=sid, to="archive", outcome="done", force=force,
                                  dry_run=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = promote.cmd_promote(args, self.root, Emitter())
        return code, json.loads(buf.getvalue()), self.backend.docs[sid]

    def refuses(self, text, want):
        for force in (False, True):
            code, payload, doc = self.archive(text, force)
            self.assertEqual((code, payload.get("code")), (2, want), payload)
            self.assertEqual(doc, ("plans", text))

    def test_a_block_with_blank_and_comment_lines_is_read(self):
        for label, records in READ.items():
            with self.subTest(label):
                self.assertEqual(parse_frontmatter(_doc(records))["branch"],
                                 {"base": "main", "work": "plan/1-x"})
                self.refuses(_doc(records), "sp-not-merged")

    def test_a_record_the_reader_did_not_return_whole_refuses(self):
        for label, records in REFUSED.items():
            with self.subTest(label):
                self.refuses(_doc(records), "sp-record-unreadable")

    def test_a_record_before_the_first_key_refuses(self):
        self.refuses(_doc("").replace("---\n", f"---\n {WORK}", 1), "sp-record-unreadable")

    def test_a_fence_the_reader_does_not_see_refuses(self):
        doc = _doc(WORK)
        for label, text in (("blank line", "\n" + doc), ("byte order mark", chr(0xFEFF) + doc),
                            ("long fence", "-" + doc), ("no fence", doc[4:])):
            with self.subTest(label):
                self.refuses(text, "sp-record-unreadable")

    def test_prose_that_mentions_a_record_archives(self):
        for records in PROSE:
            with self.subTest(records):
                code, payload, _ = self.archive(_doc(records))
                self.assertEqual(code, 0, payload)


class TheWriter(unittest.TestCase):
    def test_a_block_with_a_blank_line_is_replaced_whole(self):
        for label, records in READ.items():
            with self.subTest(label):
                out = fields.set_frontmatter_record(_doc(records), "branch",
                                                    {"base": "main", "work": "plan/1-y"})
                self.assertEqual(out, _doc("branch: {base: main, work: plan/1-y}\n"))


BROKEN_MERGE = f"{WORK}merge: {{strategy: merge\n"


class TheLease(claims_fixture.ClaimFixture):
    """Two clones of one remote: what the holder keeps while the store's `merge` cannot be read."""

    def setUp(self):
        super().setUp()
        patch.stopall()
        for k in ("AUTHOR", "COMMITTER"):
            for part, v in (("NAME", "fixture"), ("EMAIL", "fixture@example.test")):
                patch.dict(os.environ, {f"GIT_{k}_{part}": v}).start()
        self.addCleanup(patch.stopall)
        self.backend = MemoryBackend()
        self.a, self.b = self.clone("a"), self.clone("b")
        patch("quenching.specs.backends.open_backend", return_value=(self.backend, {})).start()
        for module in (reconcile, next_module, read_module):
            patch.object(module, "open_backend", return_value=(self.backend, {})).start()

    def create(self, records):
        self.backend.create_spec("plans", _doc(records, "- [ ] 1.1 Open\n"))
        return str(max(self.backend.docs))

    def verb(self, fn, *argv, **kw):
        buf = io.StringIO()
        claims.invalidate()
        with contextlib.redirect_stdout(buf):
            code = fn(argparse.Namespace(**{"json": True, **kw}), *argv, Emitter())
        return code, buf.getvalue()

    def holds(self, sid):
        return subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/quenching/claims/{sid}"],
                              cwd=self.remote, capture_output=True).returncode == 0

    def test_an_unreadable_merge_does_not_free_the_lease(self):
        sid = self.create(BROKEN_MERGE)
        self.assertEqual(0, self.claim(self.a, "acquire", sid, "--session", "s1")[0])
        code, got = self.claim(self.b, "acquire", sid, "--session", "s2")
        self.assertEqual((1, "held"), (code, got.get("reason")), got)
        self.assertIn("`merge`", got["unreadable"])
        _, listed = self.claim(self.b, "list")
        row = listed["claims"][0]
        self.assertEqual((False, True), (row["terminal"], row["live"]))
        self.assertIn("`merge`", row["unreadable"])

    def test_reconcile_keeps_the_lease_and_names_the_record(self):
        sid = self.create(BROKEN_MERGE)
        self.claim(self.a, "acquire", sid, "--session", "s1")
        _, text = self.verb(reconcile.cmd_reconcile, self.b, write=True, remote="origin")
        row = json.loads(text)["claims"]["released"][0]
        self.assertEqual((sid, "kept"), (row["spec"], row["action"]))
        self.assertIn("`merge`", row["why"])
        self.assertTrue(self.holds(sid))

    def test_a_readable_merge_still_ends_the_lease(self):
        sid = self.create(f"{WORK}merge: {{strategy: merge, subject: 'Merge #7'}}\n")
        self.claim(self.a, "acquire", sid, "--session", "s1")
        self.assertEqual(0, self.claim(self.b, "acquire", sid, "--session", "s2")[0])
        self.verb(reconcile.cmd_reconcile, self.b, write=True, remote="origin")
        self.assertFalse(self.holds(sid))

    def test_next_names_the_spec_and_does_not_offer_it(self):
        broken, good = self.create(BROKEN_MERGE), self.create("")
        for flags in ({}, {"include_claimed": True}):
            _, text = self.verb(next_module._next_front, self.b, **flags)
            got = json.loads(text)
            self.assertEqual([good], [str(c["id"]) for c in got["candidates"]])
            self.assertEqual([broken], [str(u["id"]) for u in got["unreadableExcluded"]])
            self.assertIn("`merge`", got["unreadableExcluded"][0]["reason"])
        _, text = self.verb(next_module._next_front, self.b, json=False)
        self.assertIn(f"{broken} left out: the `merge` record", text)

    def test_status_keeps_the_lease_live_and_the_promote_dry_run_not_ready(self):
        sid = self.create(BROKEN_MERGE)
        self.claim(self.a, "acquire", sid, "--session", "s1")
        _, text = self.verb(read_module.cmd_status, self.b, spec=sid, no_fetch=False, epic=None)
        got = json.loads(text)
        self.assertTrue(got["claim"]["live"])
        self.assertFalse(got["promote"]["ok"])
        self.assertIn("`merge`", got["promote"]["unreadable"])

    def test_a_composite_does_not_offer_the_member(self):
        for records in (BROKEN_MERGE, "branch: plan/1-x\n", "pr: 42\n"):
            info = derive_info({"id": 1, "phase": "plans"}, _doc(records, "- [ ] 1.1 Open\n"))
            self.assertEqual(member_state(info), "unverified", records)


class OddSubKeys(unittest.TestCase):
    """Generated `merge` records: whatever the reader collapses into one key is reported."""

    SUB_KEYS = ("commit", "k", "k:x", "k:y", "k l:x", "k l:y", "k://a", "k://b", '"k"', "'k'",
                '"k:x"', '"k:y"', '"k l"', "k l", '"commit"', "commit://c")

    def test_two_parts_that_end_as_one_key_are_reported(self):
        draw = random.Random(3006)
        for _ in range(4000):
            keys = draw.sample(self.SUB_KEYS, draw.randint(2, 4))
            parts = [f"{key}: v{at}" for at, key in enumerate(keys)]
            for record in (f"merge: {{{', '.join(parts)}}}\n",
                           "merge:\n" + "".join(f"  {part}\n" for part in parts)):
                text = f"---\n{record}---\n"
                if len(parse_frontmatter(text).get("merge", {})) < len(parts):
                    self.assertIsNotNone(record_defect(text, "merge"), record)


if __name__ == "__main__":
    unittest.main()
