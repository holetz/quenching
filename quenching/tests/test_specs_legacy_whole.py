"""An old store that was not read whole moves nothing: each answer that lost something, with exit 0,
refuses the migration by name and is never "not in use" for `tracker-store`."""
import datetime
import json
import subprocess
import sys
import unittest

from _legacy_store import CQ, DOCS, AzureStore, GitHubStore, hybrid_split, hybrid_wrap_part
from _legacy_hybrid import GH_PART_MAX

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

    def start_again(self):
        """Undo what an earlier case moved, so that it is not taken for this one's."""
        if self.commits():
            self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
        self.configure({"backend": self.BACKEND, "specs": self.SPECS})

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
                self.start_again()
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


    def displaced(self, marked):
        """`marked`, the text of a spec in the tracker, with its marker out of place."""
        marker, _, rest = marked.partition("\n")
        return {"after a BOM": "\ufeff" + marked, "after a blank line": "\n" + marked,
                "after a space": " " + marked, "after a note": "See the board.\n\n" + marked,
                "after a note on its line": "Note: " + marked,
                "before a note on its line": f"{marker} a note\n{rest}",
                "in a quotation": "> " + marked, "with nothing below": marker,
                "never closed": marked.replace("-->", "").replace("</div>", ""),
                "after a code span": "See `x` and `y`.\n" + marked}

    def test_a_marker_out_of_its_place_is_named_and_moves_nothing(self):
        for number in (12, 14):
            held = self.text_of(number)
            for name, text in self.displaced(held).items():
                with self.subTest(name, number=number):
                    self.start_again()
                    self.write(number, text)
                    said = self.refuses(self.ITEM, str(number))
                    self.assertRegex(said["message"], "very first.*code block")
                    self.configure({"specs": self.SPECS})
                    code, said = self.cq("specs", "tracker-store")
                    self.assertEqual((2, self.ITEM), (code, said.get("code")), said)
                    self.configure({"backend": self.BACKEND, "specs": self.SPECS})
            self.write(number, held)
        self.start_again()
        self.write(12, "\n" + self.text_of(12))
        self.write(14, "\n" + self.text_of(14))
        self.refuses(self.ITEM, "12", "14")

    def test_a_quoted_marker_and_a_card_are_no_spec(self):
        marked = self.text_of(12)
        marker = marked.partition("\n")[0]
        quotes = {"a fence": f"The form is:\n\n```html\n{marked}\n```\nand so on.",
                  "a fence of tildes": f"~~~\n{marked}\n~~~\n", "a fence never closed": f"```\n{marked}",
                  "a fence in a list": f"- so:\n\n  ```\n  {marker}\n  ```\n",
                  "a span": f"It starts with `{marker}` and goes on.", "a double span": f"``{marker}``",
                  "an indented block": f"The form is:\n\n    {marker}\n",
                  "its name": "quenching-spec is the word, <!-- quenching-specs --> another.",
                  "a card": marker.replace("quenching-spec", "quenching-card") + f"\nSpec: x\n{marker}\n"}
        for name, text in quotes.items():
            with self.subTest(name):
                self.write(1, text)
                code, said = self.migrate()
                quoted = [] if name in ("its name", "a card") else [1]
                self.assertEqual((0, quoted), (code, said["quoted"]), said)
                line = "only quote the spec marker inside code, not moved: 1"
                self.assertEqual(bool(quoted), line in "\n".join(self.printed()))
        self.assertIn("code block", self.moves_whole())

    def test_a_quoted_marker_on_what_the_tool_marked_is_named(self):
        self.write(12, f"```\n{self.text_of(12)}\n```\n")
        self.refuses(self.ITEM, "12")

    def printed(self):
        """What a dry run prints for a person."""
        done = subprocess.run(
            [sys.executable, CQ, "specs", "migrate", "--to", "git", "--from", self.BACKEND],
            cwd=self.repo, env=self.env, capture_output=True, text=True, encoding="utf-8",
            stdin=subprocess.DEVNULL)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return done.stdout.splitlines()

    def moves_whole(self):
        code, said = self.migrate("--write")
        self.assertEqual((0, True), (code, said["ok"]), said)
        self.assertEqual(DOCS, self.branch_docs())
        self.assertEqual(said["notChecked"], [line.split("not checked: ")[1] for line in
                                              self.printed()[-4:] if "not checked: " in line])
        return " ".join(said["notChecked"])


def opened(count):
    """The answer of `gh repo view` in a repository with `count` open issues."""
    return {"raw": json.dumps({"nameWithOwner": "org/repo", "url": "https://github.com/org/repo",
                               "issues": {"totalCount": count}})}


def malformed(kind, prefix, code, fields):
    """One fault per `(field, value)`: spec 11 comes back with that value, which no host documents."""
    return {f"{field}: {held}": ({kind: {"set": {"11": {prefix + field: held}}}}, code, ("11", field))
            for field, held in fields}


#: What an issue closed a moment ago carries.
JUST_CLOSED = {"state": "closed", "closed_at": datetime.datetime.now(
    datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


class OnGitHub(Whole, GitHubStore):
    def text_of(self, number):
        return self.FAKE.load(self.state)["issues"][str(number)]["body"].replace("\r\n", "\n")

    def write(self, number, text):
        self.change(lambda state: state["issues"][str(number)].update(body=text.replace("\n", "\r\n")))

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
        "both listings omit an open spec": (
            {"list": {"omit": [12]}, "index": {"omit": [12]}}, "sp-gh-short-listing", ()),
        "both listings empty": (
            {"list": {"raw": "[[]]"}, "index": {"raw": "[]"}}, "sp-gh-short-listing", ()),
        "as many omitted by both as were just closed": (
            {"list": {"omit": [12, 13], "set": {"4": JUST_CLOSED, "14": JUST_CLOSED}},
             "index": {"omit": [12, 13]}}, "sp-gh-short-listing", ("5", "3", "closed", "minutes")),
        "a count that still has a closed issue": (
            {"view": opened(6), "list": {"set": {"4": JUST_CLOSED}}}, "sp-gh-short-listing",
            ("closed", "minutes")),
        "no open count": ({"view": {"raw": ""}}, "sp-gh-count-unread", ()),
        **{f"an open count of {count!r}": ({"view": opened(count)}, "sp-gh-count-unread", ())
           for count in (-1, None, "5", True)},
        **malformed("list", "", ITEM, [("state", held) for held in ([], {}, None, 1, "", "OPEN")]),
        "no state": ({"list": {"drop": {"1": ["state"]}}}, ITEM, ("#1", "state")),
        **malformed("list", "", ITEM, (("labels", [{}]), ("labels", [None]), ("labels", [{"name": ""}]),
                                       ("labels", {}), ("assignees", [{}]), ("assignees", [None]),
                                       ("assignees", [{"login": 1}]), ("assignees", []))),
        "no labels": ({"list": {"drop": {"11": ["labels"]}}}, ITEM, ("#11", "labels")),
        "no assignees": ({"list": {"drop": {"11": ["assignees"]}}}, ITEM, ("#11", "assignees")),
        "neither form of the assignee": (
            {"list": {"drop": {"12": ["assignees", "assignee"]}}}, ITEM, ("#12", "assignees")),
    }

    def test_fields_absent_as_github_documents_them_are_no_fault(self):
        self.spoil(list={"drop": {"4": ["body", "assignees"], "12": ["assignees"], "14": ["assignee"]},
                         "set": {"11": {"labels": ["alpha", "front:specs", "spec:approved"]}}})
        self.assertIn("emptied", self.moves_whole())

    def test_an_issue_opened_after_the_count_is_no_fault(self):
        # Issues 1, 2 and the open specs are 5; pull request 3 is in no count.
        self.assertEqual(5, json.loads(self.FAKE.run(self.state, ["repo", "view"])[1])
                         ["issues"]["totalCount"])
        self.spoil(view=opened(4))
        self.moves_whole()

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
    def text_of(self, number):
        return self.FAKE.load(self.state)["items"][str(number)]["fields"]["System.Description"]

    def write(self, number, text):
        self.change(lambda state: state["items"][str(number)]["fields"].update(
            {"System.Description": text}))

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
        "a tagged item with no tags": (
            {"batch": {"drop": {"12": ["fields/System.Tags"]}}}, ITEM, ("12", "System.Tags")),
        "a tagged item with other tags": (
            {"batch": {"set": {"12": {"fields/System.Tags": "alpha"}}}}, ITEM, ("12", "System.Tags")),
        **malformed("batch", "fields/", ITEM, (
            ("System.AssignedTo", {}), ("System.AssignedTo", {"uniqueName": 1}),
            ("System.AssignedTo", ""), ("System.Tags", ["quenching-spec"]),
            ("Microsoft.VSTS.Scheduling.StartDate", "soon"),
            ("Microsoft.VSTS.Scheduling.TargetDate", 1))),
    }

    def test_a_field_of_another_type_is_unreadable(self):
        for name in ("System.Description", "System.Tags", "System.AssignedTo"):
            with self.subTest(name):
                self.assertIn(name, self.FAKE.load(self.state)["items"]["11"]["fields"])
                self.spoil(batch={"set": {"11": {"fields/" + name: None}}})
                self.refuses(self.ITEM, "11", name)

    def test_fields_absent_as_azure_documents_them_are_no_fault(self):
        self.assertNotIn("System.AssignedTo", self.FAKE.load(self.state)["items"]["12"]["fields"])
        self.spoil(batch={"set": {"11": {"fields/System.AssignedTo": "ana"}}})
        self.assertIn("assignee", self.moves_whole())

    def test_a_spec_whose_tag_a_person_removed_is_named(self):
        self.change(lambda state: state["items"]["12"]["fields"].pop("System.Tags"))
        self.refuses(self.LISTING, "12", "quenching-spec")


if __name__ == "__main__":
    unittest.main()
