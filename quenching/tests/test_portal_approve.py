"""Approving stamps only the text the page showed (spec 2578).

The disposable repository, the two real servers and the simulated `gh` and `az` are those of
`test_portal_reorder.py`.
"""

import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_portal_reorder as order
from quenching.specs import backends as backends_mod
from quenching.specs.parse.sections import ready_gate

READY = {h: f"The {h}." for h in ready_gate()["sections"] if h not in ("Problem", "Tasks")}
READY["Tasks"] = "### 1. Do\n\n- [ ] 1.1 Do it\n      verify: true"


def shown(page):
    """What the page sends for the detail it drew."""
    return {"spec": str(page["spec"]["id"]), "title": page["spec"]["title"],
            "versions": {s["heading"]: s["version"] for s in page["sections"]
                         if s["state"] == "filled"}}


def fixture(case):
    """`case` without its own tests, which already run in `test_portal_reorder.py`."""
    return type(case.__name__, (case,), {n: None for n in dir(case) if n.startswith("test_")})


class Written:
    """The writes another person makes from the terminal, over `OrderCase`."""

    def prepare(self):
        self.spec = self.ids[0]
        for heading, body in READY.items():
            self.write(heading, body)

    def write(self, heading, body):
        self.cq("specs", "section", self.spec, heading, "--write", stdin=body + "\n")

    def text(self):
        return self.cq("specs", "show", self.spec, "--full")


class OverTheServers(Written, order.OverTheServers):
    def check(self):
        self.prepare()
        page = shown(self.call(f"specs/{self.spec}?refresh=1")[1])
        self.write("Proposal", "Another text.")
        before = self.refs()
        for _ in range(2):
            status, body = self.call("approve", page)
            self.assertEqual((409, "sp-approve-changed"), (status, body["code"]), body)
        self.assertEqual([("Proposal", "Another text.")],
                         [(c["section"], c["current"]) for c in body["changed"]])
        status, old = self.call("approve", {"spec": self.spec})
        self.assertEqual((409, "sp-approve-versions-missing"), (status, old["code"]), old)
        self.assertIn("recarregue a página", old["remedy"])
        self.assertEqual(before, self.refs())

        page["versions"] |= {c["section"]: c["version"] for c in body["changed"]}
        status, body = self.call("approve", page)
        self.assertEqual((200, "approved", "human"),
                         (status, body.get("record"), body.get("value", {}).get("by")), body)
        self.assertIn("by: human", self.text())


class UnderTheLock(Written, fixture(order.UnderTheLock)):
    def setUp(self):
        super().setUp()
        self.prepare()
        self.page = shown(self.call(f"specs/{self.spec}?refresh=1")[1])

    def approve(self, **changes):
        return self.call("approve", {**self.page, **changes})

    def between(self, act):
        """`act` runs in another process after the server checked and before it stamps."""
        backend = backends_mod.open_backend(self.repo)[0]
        write, acts = backend.write_spec, [act]

        def late(info, text):
            if acts:
                acts.pop()()
            return write(info, text)
        return mock.patch.object(backend, "write_spec", late)

    def test_what_the_page_does_not_show_never_refuses(self):
        self.level(self.spec, 3)
        with self.between(lambda: self.level(self.spec, 4)):
            self.assertEqual(200, self.approve()[0])
        self.assertIn("level: 4", self.text())

    def test_a_text_written_between_the_check_and_the_stamp_refuses(self):
        with self.between(lambda: self.write("Risks", "A new risk.")):
            status, body = self.approve()
        self.assertEqual((409, ["Risks"]), (status, [c["section"] for c in body["changed"]]), body)
        self.assertNotIn("by: human", self.text())

    def test_a_new_section_an_erased_one_and_a_new_title_refuse(self):
        self.cq("specs", "discover", self.spec, "found")
        self.cq("specs", "title", self.spec, "Renamed")
        erased = {**self.page["versions"], "Handoff": "0123456789abcdef"}
        status, body = self.approve(versions=erased)
        self.assertEqual((409, "Renamed", ["Handoff", "Discoveries"]),
                         (status, body["title"], [c["section"] for c in body["changed"]]), body)
        self.assertEqual(("", ""), (body["changed"][0]["version"], body["changed"][0]["current"]))
        agreed = {**erased, **{c["section"]: c["version"] for c in body["changed"]}}
        self.assertEqual(200, self.approve(versions=agreed, title=body["title"])[0])

    def test_a_bad_request_and_an_unknown_spec(self):
        for bad in ({"versions": []}, {"versions": {"Problem": 1}}, {"title": None}):
            with self.subTest(bad=bad):
                status, body = self.approve(**bad)
                self.assertEqual((400, "sp-portal-bad-input"), (status, body["code"]))
        self.assertEqual(404, self.approve(spec="999")[0])


class WithoutABatchWrite:
    """GitHub and Azure Boards: the check reads the provider, not the listing in memory."""

    def open_page(self):
        doc = self.remote.document(11)
        self.remote.put(11, doc + "".join(f"\n## {h}\n\n{b}\n" for h, b in READY.items()))
        self.call("specs?refresh=1")
        self.page = shown(self.call("specs/11")[1])

    def test_a_text_changed_outside_refuses_and_is_approved_once_shown(self):
        self.remote.edit(11, text="Theirs.")
        before = self.remote.listings()
        status, body = self.call("approve", self.page)
        self.assertEqual((409, [("Problem", "Theirs.")]),
                         (status, [(c["section"], c["current"]) for c in body["changed"]]), body)
        self.assertEqual((0, 1), (self.remote.writes, self.remote.listings() - before))
        self.page["versions"]["Problem"] = body["changed"][0]["version"]
        self.assertEqual(200, self.call("approve", self.page)[0])
        self.assertIn("by: human", self.remote.document(11))
        self.assertIn("Theirs.", self.remote.document(11))

    def test_a_priority_changed_outside_does_not_refuse(self):
        self.remote.edit(11, level=4)
        self.assertEqual(200, self.call("approve", self.page)[0])
        self.assertIn("level: 4", self.remote.document(11))

    def test_a_text_changed_during_the_write_is_not_stamped(self):
        self.remote.at, self.remote.between = 1, lambda: self.remote.edit(11, text="Theirs.")
        self.assertEqual(409, self.call("approve", self.page)[0])
        self.assertNotIn("by: human", self.remote.document(11))
        self.assertEqual("sp-approve-changed", self.call("approve", self.page)[1]["code"])


class OnGitHub(WithoutABatchWrite, fixture(order.OnGitHub)):
    pass


class OnAzure(WithoutABatchWrite, fixture(order.OnAzure)):
    pass


class OnAzureWithTheLocalCache(WithoutABatchWrite, fixture(order.OnAzureWithTheLocalCache)):
    pass


if __name__ == "__main__":
    unittest.main()
