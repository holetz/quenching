"""An old store that was not read whole moves nothing: each answer that lost something, with exit 0,
refuses the migration by name and is never "not in use" for `tracker-store`."""
import unittest

from _legacy_store import DOCS, AzureStore, GitHubStore, hybrid_split, hybrid_wrap_part
from quenching.specs.backends.hybrid import GH_PART_MAX

#: The branch as a server that rewrites it leaves it: another tree, or nothing.
HOOKS = {
    "changed": """tree=$(git mktree </dev/null)
commit=$(git -c user.name=s -c user.email=s@example.test commit-tree "$tree" -m server)
git update-ref refs/heads/quenching "$commit"
""",
    "deleted": "git update-ref -d refs/heads/quenching\n",
}


class Whole:
    #: name -> (what the answers lose, the refusal, what its message names)
    FAULTS: dict = {}

    def setUp(self):
        super().setUp()
        self.change(self.others)
        self.hold(DOCS)

    def tearDown(self):
        self.assertEqual([], self.writes(), "the old store was written to")

    def spoil(self, **how):
        self.change(lambda state: state.update(spoil=how, log=[]))

    def refuses(self, code, *named, write=True):
        key = self.config.read_bytes()
        exit_code, said = self.migrate(*(["--write"] if write else []))
        self.assertEqual((2, code), (exit_code, said.get("code")), said)
        for word in named:
            self.assertIn(word, said["message"])
        self.assertEqual(([], key), (self.commits(), self.config.read_bytes()))
        return said

    def test_each_fault_moves_nothing_and_is_never_not_in_use(self):
        declared = {"backend": self.BACKEND, "specs": self.SPECS}
        for name, (how, code, named) in self.FAULTS.items():
            with self.subTest(name):
                self.configure(declared)
                self.spoil(**how)
                self.refuses(code, *named)
                self.spoil(**how)
                self.refuses(code, *named, write=False)
                self.configure({"specs": self.SPECS})
                self.spoil(**how)
                exit_code, said = self.cq("specs", "tracker-store")
                self.assertEqual((2, code), (exit_code, said.get("code")), said)
        self.spoil()
        self.configure(declared)
        self.assertEqual(0, self.migrate("--write")[0])
        self.assertEqual(DOCS, self.branch_docs())

    def empty(self):
        """Leave the tracker with no spec."""
        rows = "issues" if self.TOOL == "gh" else "items"
        self.change(lambda state: [state[rows].pop(str(number)) for number in DOCS])

    def test_a_store_with_no_spec_does_not_set_the_key(self):
        self.empty()
        self.refuses("sp-migrate-empty-source", '"backend": "git"')
        self.configure({"specs": self.SPECS})
        self.assertEqual((0, "none"), (lambda c, a: (c, a["reason"]))(*self.cq("specs", "tracker-store")))

    def test_a_branch_the_server_rewrote_after_the_push_leaves_the_key(self):
        hook = self.bare / "hooks" / "post-receive"
        hook.parent.mkdir(exist_ok=True)
        for name, text in HOOKS.items():
            with self.subTest(name):
                hook.write_text("#!/bin/sh\n" + text, encoding="utf-8")
                hook.chmod(0o755)
                key = self.config.read_bytes()
                code, said = self.migrate("--write")
                self.assertEqual((1, False, "sp-migrate-branch-moved"),
                                 (code, said["ok"], said.get("code")), said)
                self.assertEqual((key, False), (self.config.read_bytes(), said["configChange"]["applied"]))
                hook.unlink()
                self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
        self.assertEqual(0, self.migrate("--write")[0])
        self.assertEqual(DOCS, self.branch_docs())


class OnGitHub(Whole, GitHubStore):
    LISTING, ITEM = "sp-gh-listing-mismatch", "sp-gh-item-unreadable"
    FAULTS = {
        "nothing printed": ({"list": {"raw": ""}}, "sp-gh-empty-listing", ()),
        "zero pages": ({"list": {"raw": "[]"}}, "sp-gh-empty-listing", ()),
        "one empty page": ({"list": {"raw": "[[]]"}}, LISTING, ("#14",)),
        "an error object": ({"list": {"raw": '{"message": "x"}'}}, ITEM, ("page",)),
        "a page that is null": ({"list": {"raw": "[null]"}}, ITEM, ("page",)),
        "a closed spec omitted": ({"list": {"omit": [14]}}, LISTING, ("#14",)),
        "an open spec omitted": ({"list": {"omit": [12]}}, LISTING, ("#12",)),
        "one listed twice, one omitted": ({"list": {"omit": [14], "twice": [12]}}, LISTING, ("#14",)),
        "another state": ({"list": {"set": {"14": {"state": "open"}}}}, LISTING, ("#14",)),
        "an entry that is null": ({"list": {"null": [12]}}, ITEM, ("page",)),
        "a null text": ({"list": {"set": {"12": {"body": None}}}}, ITEM, ("#12",)),
        "a blank text": ({"list": {"set": {"12": {"body": " "}}}}, ITEM, ("#12",)),
        "no text": ({"list": {"drop": {"12": ["body"]}}}, ITEM, ("#12",)),
        "a text of another type": ({"list": {"set": {"12": {"body": {}}}}}, ITEM, ("#12",)),
        "no number": ({"list": {"drop": {"12": ["number"]}}}, ITEM, ("page",)),
        "a null title": ({"list": {"set": {"12": {"title": None}}}}, ITEM, ("#12",)),
        "null labels": ({"list": {"set": {"11": {"labels": None}}}}, ITEM, ("#11",)),
        "null assignees": ({"list": {"set": {"11": {"assignees": None}}}}, ITEM, ("#11",)),
        "the second listing prints nothing": ({"index": {"raw": ""}}, "sp-gh-empty-listing", ()),
        "the second listing omits one": ({"index": {"omit": [14]}}, LISTING, ("#14",)),
        "the second listing holds a null": ({"index": {"null": [14]}}, ITEM, ()),
    }

    def test_a_spec_emptied_in_both_answers_is_named_by_its_label(self):
        self.change(lambda state: state["issues"]["12"].update(body=None))
        self.refuses(self.ITEM, "#12")

    def test_only_closed_specs_are_not_an_empty_store(self):
        self.change(lambda state: [i.update(state="closed") for i in state["issues"].values()])
        for raw, code in (("[]", "sp-gh-empty-listing"), ("[[]]", self.LISTING)):
            with self.subTest(raw):
                self.spoil(list={"raw": raw})
                self.refuses(code)

    def test_parts_are_matched_by_index_and_total(self):
        body = DOCS[13][1]
        parts = 1 + max(i["id"] % 1000 for i in self.FAKE.load(self.state)["comments"]["13"])
        self.assertGreater(parts, 3, body[:20])
        whole = self.FAKE.load(self.state)["comments"]["13"]
        chunk, eol = hybrid_split(DOCS[13][1], GH_PART_MAX)[1]

        def other_total(rows):
            rows[1]["body"] = hybrid_wrap_part(2, parts + 1, chunk, eol)

        def null(rows):
            rows[2]["body"] = None
        for name, change in (
                ("one twice, one missing", lambda rows: rows.__setitem__(2, {**rows[1], "id": 9})),
                ("one twice", lambda rows: rows.append({**rows[1], "id": 9})),
                ("another total", other_total), ("one missing", lambda rows: rows.pop(2)),
                ("a null text", null)):
            with self.subTest(name):
                rows = [dict(row) for row in whole]
                change(rows)
                self.change(lambda state: state["comments"].update({"13": rows}))
                said = self.refuses("sp-gh-item-unreadable" if name == "a null text"
                                    else "sp-gh-parts-missing", "#13")
                self.assertEqual(13, said["issue"])
        self.change(lambda state: state["comments"].update({"13": whole}))
        self.spoil(comments={"raw": ""})
        self.refuses("sp-gh-empty-listing")


class OnAzure(Whole, AzureStore):
    LISTING, ITEM, EMPTY = "sp-az-listing-mismatch", "sp-az-item-unreadable", "sp-az-empty-listing"
    FAULTS = {
        "the first query prints nothing": ({"query:1": {"raw": ""}}, LISTING, ("11", "14")),
        "no query prints anything": ({"query": {"raw": ""}}, EMPTY, ("areaPath",)),
        "the query omits one": ({"query:1": {"omit": [14]}}, LISTING, ("14",)),
        "the area query omits one": ({"query:2": {"omit": [14]}}, LISTING, ("14",)),
        "the query names one with no id": ({"query:1": {"drop": {"14": ["id"]}}}, ITEM, ()),
        "the query answers an object": ({"query:1": {"raw": "{}"}}, ITEM, ()),
        "the batch prints nothing": ({"batch": {"raw": ""}}, "sp-az-empty-response", ()),
        "the batch answers a list": ({"batch": {"raw": "[]"}}, "sp-az-batch-short", ()),
        "the batch omits one": ({"batch": {"omit": [12]}}, "sp-az-batch-short", ("12",)),
        "the batch holds a null": ({"batch": {"null": [12]}}, ITEM, ()),
        "an item listed twice": ({"batch": {"twice": [12]}}, ITEM, ("12",)),
        "an item with no fields": ({"batch": {"drop": {"12": ["fields"]}}}, ITEM, ("12",)),
        "an item with no text": ({"batch": {"drop": {"12": ["fields/System.Description"]}}}, ITEM, ("12",)),
        "an item with no title": ({"batch": {"drop": {"12": ["fields/System.Title"]}}}, ITEM, ("12",)),
        "an item with no state": ({"batch": {"drop": {"14": ["fields/System.State"]}}}, ITEM, ("14",)),
        "an item with null fields": ({"batch": {"set": {"12": {"fields": None}}}}, ITEM, ("12",)),
    }

    def test_a_field_of_another_type_is_unreadable(self):
        for name in ("System.Description", "System.Tags", "System.AssignedTo"):
            with self.subTest(name):
                self.assertIn(name, self.FAKE.load(self.state)["items"]["11"]["fields"])
                self.spoil(batch={"set": {"11": {"fields/" + name: None}}})
                self.refuses(self.ITEM, "11", name)

    def test_a_spec_whose_tag_a_person_removed_is_named(self):
        self.change(lambda state: state["items"]["12"]["fields"].pop("System.Tags"))
        self.refuses(self.LISTING, "12", "quenching-spec")


if __name__ == "__main__":
    unittest.main()
