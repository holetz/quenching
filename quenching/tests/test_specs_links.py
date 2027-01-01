"""The composition verbs, offline: `link add|remove`, the `epic add` alias, the renamed
findings and the many-to-many rules. The memory fake is enough — no store is under test."""
import argparse
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import members as members_module
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import validate as validate_cmd
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.epics import parse_items
from quenching.specs.parse.fields import set_frontmatter_key


def doc(title="Spec", fm="", tasks="## Tasks\n\n"):
    return f"---\ntitle: {title}\ndate: 2026-01-01\n{fm}---\n\n## Problem\n\nx\n\n" + tasks


def run(fn, backend, **kw):
    args = argparse.Namespace(json=True, **kw)
    buf = io.StringIO()
    with contextlib.ExitStack() as stack:
        for mod in (epic_cmd, validate_cmd):
            stack.enter_context(mock.patch.object(mod, "open_backend",
                                                  return_value=(backend, {})))
        stack.enter_context(contextlib.redirect_stdout(buf))
        code = fn(args, tempfile.gettempdir(), Emitter())
    text = buf.getvalue().strip()
    return code, (json.loads(text) if text else {})


def link(backend, composite, member, **kw):
    kw.setdefault("after", None)
    kw.setdefault("group", None)
    kw.setdefault("label", None)
    return run(epic_cmd.cmd_epic, backend, link_cmd="add", epic=composite, spec=member, **kw)


def remove(backend, composite, member):
    return run(epic_cmd.cmd_epic, backend, link_cmd="remove", epic=composite, spec=member)


class LinkCommands(unittest.TestCase):
    def setUp(self):
        self.b = MemoryBackend()
        self.b.create_spec("plans", doc("Composite"))                 # 1
        self.b.create_spec("plans", doc("Other"))                     # 2
        self.b.create_spec("plans", doc("Member one"))                # 3
        self.b.create_spec("plans", doc("Member two"))                # 4

    def labels(self, composite=1):
        return [i["label"] for i in parse_items(self.b.read_spec(composite)[0])]

    def write_item(self, composite, member):
        """The item as a hand edit of `## Tasks` leaves it: no verb judged it."""
        info, _ = self.b.read_spec(composite)
        self.b.write_spec(info, epic_cmd.insert_item(
            info, f"- [ ] H{member} By hand — spec: {member}", None))

    def assert_refused(self, composite, member, cycle, **kw):
        before = self.b.read_spec(composite)[0]["text"]
        code, got = link(self.b, composite, member, **kw)
        self.assertEqual((2, "sp-link-member-cycle", cycle),
                         (code, got.get("code"), got.get("cycle")), got)
        self.assertIn(" -> ".join(cycle), got["message"])
        self.assertEqual(before, self.b.read_spec(composite)[0]["text"])

    def batch(self, members, composite=1):
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(members))):
            return link(self.b, composite, None, batch=True)

    def test_batch_links_in_one_write_and_keeps_a_linked_member(self):
        link(self.b, 1, 2)
        code, got = self.batch([{"spec": 2}, {"spec": 3, "group": "Wave 1"},
                                {"spec": 4, "after": "2,3"}])
        self.assertEqual(0, code, got)
        self.assertEqual([(m["label"], m["changed"]) for m in got["members"]],
                         [("S1", False), ("S2", True), ("S3", True)])
        self.assertEqual(["S1", "S2", "S3"], self.labels())
        after = {i["label"]: i["after"] for i in parse_items(self.b.read_spec(1)[0])}
        self.assertEqual(["S1", "S2"], after["S3"])

    def test_batch_refuses_whole_on_any_member(self):
        before = self.b.read_spec(1)[0]["text"]
        for members, code in (([{"spec": 3}, {"spec": 3}], "sp-link-batch-duplicate"),
                              ([{"spec": 3}, {"spec": 1}], "sp-link-self"),
                              ([{"spec": 3}, {"spec": 4, "after": ["S9"]}],
                               "sp-link-unknown-dependency"),
                              ([{"spec": 3, "bogus": 1}], "sp-link-batch-bad"),
                              ([], "sp-link-batch-bad")):
            got = self.batch(members)
            self.assertEqual((2, code), (got[0], got[1].get("code")), members)
        self.assertEqual(before, self.b.read_spec(1)[0]["text"])

    def test_link_add_is_the_verb_and_epic_add_is_an_alias(self):
        code, got = link(self.b, 1, 3, group="Wave 1")
        self.assertEqual((0, "S1"), (code, got["label"]), got)
        code, got = run(epic_cmd.cmd_epic, self.b, epic_cmd="add", epic=1, spec=4,
                        after="S1", group="Wave 2", label=None, move=False)
        self.assertEqual((0, "S2"), (code, got["label"]), got)
        self.assertEqual(["S1", "S2"], self.labels())
        text = self.b.read_spec(1)[0]["text"]
        self.assertIn("- [ ] S1 Member one — spec: #3", text)
        self.assertIn("- [ ] S2 Member two — spec: #4 — after: S1", text)

    def test_link_add_is_idempotent(self):
        link(self.b, 1, 3)
        before = self.b.read_spec(1)[0]["text"]
        code, got = link(self.b, 1, 3)
        self.assertEqual((0, False), (code, got["changed"]))
        self.assertEqual(before, self.b.read_spec(1)[0]["text"])

    def test_a_member_may_belong_to_several_composites_and_move_is_a_no_op(self):
        link(self.b, 1, 3)
        link(self.b, 2, 3)
        self.assertEqual(["S1"], self.labels(1))
        self.assertEqual(["S1"], self.labels(2))
        code, got = run(epic_cmd.cmd_epic, self.b, epic_cmd="add", epic=2, spec=4,
                        after=None, group=None, label=None, move=True)
        self.assertEqual(0, code, got)
        self.assertEqual(["S1"], self.labels(1))
        self.assertEqual(["S1", "S2"], self.labels(2))

    def test_remove_refuses_a_dependent_and_then_removes(self):
        link(self.b, 1, 3)
        link(self.b, 1, 4, after="S1")
        code, got = remove(self.b, 1, 3)
        self.assertEqual((2, "sp-epic-move-dependents"), (code, got["code"]))
        self.assertEqual(["S1", "S2"], self.labels())
        code, got = remove(self.b, 1, 4)
        self.assertEqual((0, True), (code, got["changed"]))
        self.assertEqual(["S1"], self.labels())
        code, got = remove(self.b, 1, 4)
        self.assertEqual((0, False), (code, got["changed"]))

    def test_validate_allows_nesting_and_reports_the_renamed_codes(self):
        self.b.create_spec("plans", doc("Child",
                                        tasks="## Tasks\n\n- [ ] S1 Leaf — spec: #3\n"))  # 5
        link(self.b, 1, 5)                                            # 1 -> child 5 -> 3
        _, got = run(validate_cmd.cmd_validate, self.b, spec=None, phase=None, by_code=False)
        codes = {f["code"] for f in got["findings"]}
        self.assertNotIn("sp-link-nested", codes)
        self.assertNotIn("sp-link-missing-member", codes)
        info, _ = self.b.read_spec(3)
        self.b.write_spec(info, set_frontmatter_key(info["text"], "epic", "1"))
        _, got = run(validate_cmd.cmd_validate, self.b, spec=None, phase=None, by_code=False)
        self.assertIn("sp-epic-key-deprecated", {f["code"] for f in got["findings"]})
        info, _ = self.b.read_spec(1)
        self.b.write_spec(info, info["text"] + "- [ ] S9 Ghost — spec: #900\n")
        _, got = run(validate_cmd.cmd_validate, self.b, spec=None, phase=None, by_code=False)
        self.assertIn("sp-link-missing-member", {f["code"] for f in got["findings"]})

    def test_a_cross_document_cycle_is_a_finding(self):
        link(self.b, 1, 2)
        self.write_item(2, 1)
        _, got = run(validate_cmd.cmd_validate, self.b, spec=None, phase=None, by_code=False)
        cycles = [f for f in got["findings"] if f["code"] == "sp-link-member-cycle"]
        self.assertEqual(1, len(cycles))
        self.assertEqual(["1", "2", "1"], cycles[0]["cycle"])
        self.assertFalse(got["ok"])

    def test_a_link_that_closes_a_cycle_is_refused_and_writes_nothing(self):
        link(self.b, 1, 2)
        self.assert_refused(2, 1, ["1", "2", "1"])
        link(self.b, 2, 3)
        link(self.b, 3, 4)
        self.assert_refused(4, 1, ["1", "2", "3", "4", "1"])
        before = self.b.read_spec(3)[0]["text"]
        code, got = run(epic_cmd.cmd_epic, self.b, epic_cmd="add", epic=3, spec=1,
                        after=None, group=None, label=None, move=False)
        self.assertEqual((2, "sp-link-member-cycle", ["1", "2", "3", "1"]),
                         (code, got.get("code"), got.get("cycle")), got)
        self.assertEqual(before, self.b.read_spec(3)[0]["text"])

    def test_a_shared_member_without_a_cycle_is_accepted(self):
        for composite, member in ((1, 2), (1, 3), (2, 4), (3, 4), (1, 4)):
            code, got = link(self.b, composite, member)
            self.assertEqual((0, True), (code, got.get("changed")), got)

    def test_a_cycle_already_in_the_store_blocks_neither_its_removal_nor_other_links(self):
        link(self.b, 1, 2)
        self.write_item(2, 1)
        self.b.create_spec("plans", doc("Leaf"))                      # 5
        self.assertEqual(0, link(self.b, 3, 1)[0])                    # reaches the cycle
        self.assertEqual(0, link(self.b, 3, 4)[0])
        self.assertEqual(0, link(self.b, 1, 5)[0])                    # a composite inside it
        code, got = link(self.b, 2, 1)                                # already listed
        self.assertEqual((0, False), (code, got["changed"]), got)
        self.assert_refused(2, 3, ["1", "2", "3", "1"])
        code, got = remove(self.b, 2, 1)
        self.assertEqual((0, True), (code, got["changed"]), got)
        remove(self.b, 3, 1)                                          # 3 led back to 2 through 1
        self.assertEqual(0, link(self.b, 2, 3)[0])

    def test_the_search_reads_no_leaf_and_never_another_repository(self):
        self.write_item(2, "acme/other#1")
        self.write_item(2, "acme/here#3")
        self.write_item(2, 900)                                       # absent from the store
        asked = []
        real_members, real_specs = epic_cmd.read_members, self.b.read_specs

        def members(backend, keys, root=None):
            asked.append(("members", [str(k) for k in keys]))
            return real_members(backend, keys, root)

        def specs(ids):
            asked.append(("specs", [str(i) for i in ids]))
            return real_specs(ids)

        with mock.patch.object(members_module, "origin_url", return_value="https://x.test/acme/here"), \
                mock.patch.object(epic_cmd, "read_members", members), \
                mock.patch.object(self.b, "read_specs", specs):
            self.assertEqual(0, link(self.b, 1, 2)[0])
            self.assertEqual([["2"]], [k for kind, k in asked if kind == "members" and k])
            self.assertEqual([["1"], ["2"], ["3", "900"]],
                             [k for kind, k in asked if kind == "specs"])
            asked.clear()
            self.assertEqual(0, link(self.b, 1, 4)[0])                # a leaf: no extra read
            self.assertNotIn(("specs", []), asked)
            self.assert_refused(3, 2, ["2", "3", "2"])                # own repository, by name

    def test_a_remote_member_skips_the_search(self):
        remote = dict(self.b.read_spec(3)[0])
        with mock.patch.object(epic_cmd, "read_members",
                               side_effect=lambda b, keys, root=None: (
                                   {k: remote for k in keys}, set())), \
                mock.patch.object(epic_cmd, "composition_edges",
                                  side_effect=AssertionError("searched")):
            code, got = link(self.b, 1, "acme/other#7")
        self.assertEqual((0, True), (code, got.get("changed")), got)


if __name__ == "__main__":
    unittest.main()
