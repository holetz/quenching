"""A repair finding that no task title names is reported by `validate` and by the ready gate, so
`approved` is refused before the build (spec 3298). Every finding and spec here is invented."""

import unittest

import _paths  # noqa: F401
import _ready
import test_specs_repair_open as open_test
from quenching.specs.backends.git import GitBackend


def tasks(*titles):
    rows = "".join(f"- [ ] 1.{n} {title}\n      files: a.txt\n      verify: true\n"
                   for n, title in enumerate(titles, 1))
    return f"### 1. A\n\n{rows}"


class TheFindingWithNoTask(open_test.Opening):
    def setUp(self):
        super().setUp()
        self.named, self.missing = self.seen("one"), self.seen("two")
        self.open("2", self.named)

    def body(self, spec, markdown):
        backend = GitBackend(self.path)
        info = backend.read_spec(int(spec))[0]
        front = info["text"].split("---\n", 2)[1]
        backend.write_spec(info, f"---\n{front}---\n\n{markdown}")

    def reported(self, spec="2"):
        _, said = self.fresh("validate", "--spec", spec)
        return [f["finding"] for f in said["findings"] if f["code"] == "sp-repair-untasked"]

    def ready(self, spec="2"):
        return self.ok("status", "--spec", spec)["ready"]

    def test_the_gate_and_validate_name_it_and_approval_is_refused(self):
        self.body("2", _ready.markdown(Tasks=tasks(f"Fix {self.named}")))
        self.assertEqual([self.missing], self.reported())
        ready = self.ready()
        self.assertEqual((False, ["Tasks"], [self.missing]),
                         (ready["ok"], ready["missing"], ready["untasked"]))
        said = self.refused("mcp-not-ready", "record", "2", "approved", "--set", "by=session")
        self.assertIn(self.missing, said["message"])
        action = self.ok("next", "--spec", "2")
        self.assertEqual(("write_section", "Tasks"), (action["action"], action["heading"]))
        self.assertIn(self.missing, action["message"])

    def test_a_task_for_each_finding_passes(self):
        self.body("2", _ready.markdown(Tasks=tasks(f"Fix {self.named}", f"Fix {self.missing}")))
        self.assertEqual(([], True), (self.reported(), self.ready()["ok"]))
        self.ok("record", "2", "approved", "--set", "by=session")

    def test_an_approved_repair_is_never_locked(self):
        both = tasks(f"Fix {self.named}", f"Fix {self.missing}")
        for state in (" ", "x"):
            with self.subTest(tasks="in build" if state == " " else "all checked"):
                self.body("2", _ready.markdown(Tasks=both.replace("[ ]", f"[{state}]")))
                if state == " ":
                    self.ok("record", "2", "approved", "--set", "by=session")
                before = self.ok("next", "--spec", "2"), self.ready()
                self.body("2", _ready.markdown(
                    Tasks=both.replace("[ ]", f"[{state}]").replace(self.missing, "other")))
                after, ready = self.ok("next", "--spec", "2"), self.ready()
                self.assertEqual((before[0]["action"], True), (after["action"], ready["ok"]))
                self.assertEqual(before[1], {k: v for k, v in ready.items() if k != "untasked"})
                self.assertEqual([self.missing], self.reported())

    def test_nothing_is_reported_before_tasks_is_written(self):
        self.body("2", _ready.markdown("Tasks"))
        self.assertEqual([], self.reported())
        self.assertNotIn("untasked", self.ready())

    def test_a_spec_that_is_no_repair_is_not_judged(self):
        self.body("3", _ready.markdown())
        self.assertEqual(([], True), (self.reported("3"), self.ready("3")["ok"]))


if __name__ == "__main__":
    unittest.main()
