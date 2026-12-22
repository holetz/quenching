"""The level of a spec: `level: epic` declares an epic, composition answers feature or story."""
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
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import fields as fields_cmd
from quenching.specs.commands import next as next_cmd
from quenching.specs.commands import read as read_cmd
from quenching.specs.commands import validate as validate_cmd
from quenching.specs.commands.output import Emitter
from quenching.specs.parse import derive_info
from quenching.specs.parse.epics import (level_findings, presentation_level,
                                         shared_feature_findings)
from quenching.specs.parse.records import derive_labels
from quenching.specs.parse.sections import ready_report

TWO_WAVES = """## Tasks

### 1. One

- [ ] S1 A — spec: #2

### 2. Two

- [ ] S2 B — spec: #3
"""


def info(fm="", tasks=""):
    return derive_info({"id": 1, "phase": "plans"},
                       f"---\ntitle: X\ndate: 2026-01-01\n{fm}---\n\n## Problem\n\nWhy.\n\n{tasks}")


class Level(unittest.TestCase):
    def test_two_waves_without_the_key_read_as_feature(self):
        self.assertEqual("feature", presentation_level(info(tasks=TWO_WAVES)))

    def test_a_declared_epic_is_one_with_zero_one_or_many_items(self):
        for tasks in ("", "## Tasks\n\n- [ ] S1 A — spec: #2\n", TWO_WAVES):
            spec = info("level: epic\n", tasks)
            self.assertEqual("epic", presentation_level(spec))
            self.assertIn("spec:epic", derive_labels(spec))

    def test_the_work_item_type_does_not_make_an_epic(self):
        self.assertEqual("story", presentation_level(info("workItemType: epic\n")))
        self.assertEqual("feature", presentation_level(info("workItemType: epic\n", TWO_WAVES)))

    def test_any_other_value_does_not_make_an_epic(self):
        self.assertEqual("story", presentation_level(info("level: feature\n")))

    def test_the_ready_gate_does_not_apply_to_an_epic(self):
        got = ready_report(info("level: epic\n"))
        self.assertEqual((False, False, []), (got["ok"], got["applies"], got["missing"]))


def doc(fm="", tasks=""):
    return f"---\ntitle: X\ndate: 2026-01-01\n{fm}---\n\n## Problem\n\nWhy.\n\n{tasks}"


def run(fn, backend, **kw):
    args = argparse.Namespace(json=True, **kw)
    buf = io.StringIO()
    with contextlib.ExitStack() as stack:
        for mod in (epic_cmd, fields_cmd, next_cmd, read_cmd, validate_cmd):
            stack.enter_context(mock.patch.object(mod, "open_backend",
                                                  return_value=(backend, {})))
        stack.enter_context(contextlib.redirect_stdout(buf))
        code = fn(args, tempfile.gettempdir(), Emitter())
    text = buf.getvalue().strip()
    return code, (json.loads(text) if text else {})


def one(member):
    return f"## Tasks\n\n- [ ] S1 A — spec: #{member}\n"


class Surfaces(unittest.TestCase):
    def setUp(self):
        self.b = MemoryBackend()
        self.b.create_spec("plans", doc("level: epic\n"))       # 1: an empty epic
        self.b.create_spec("plans", doc())                       # 2: a story
        self.b.create_spec("plans", doc(tasks=one(2)))           # 3: a feature
        self.b.create_spec("plans", doc(tasks=one(2)))           # 4: a second feature
        self.b.create_spec("plans", doc("level: epic\n", one(2)))  # 5: an epic over the story

    def test_status_and_the_lean_list_carry_the_level(self):
        code, got = run(read_cmd.cmd_status, self.b, spec=1, epic=None, no_fetch=False)
        self.assertEqual((0, "epic", False), (code, got["level"], got["ready"]["applies"]))
        self.assertEqual(0, got["composition"]["progress"]["total"])
        rows = {r["id"]: r["level"] for r in self.b.list_specs(lean=True)}
        self.assertEqual({1: "epic", 2: "story", 3: "feature", 4: "feature", 5: "epic"}, rows)

    def test_next_never_hands_over_work_of_an_epic(self):
        code, got = run(next_cmd.cmd_next, self.b, spec=1, epic=None, front=False, limit=None)
        self.assertEqual((0, "blocked"), (code, got["action"]))
        self.b.create_spec("plans", doc("level: epic\n", "## Tasks\n\n- [ ] 1.1 build\n"))
        code, got = run(next_cmd.cmd_next, self.b, spec=6, epic=None, front=False, limit=None)
        self.assertEqual((0, "blocked"), (code, got["action"]))

    def test_an_epic_takes_no_approval(self):
        code, got = run(fields_cmd.cmd_record, self.b, spec=1, name="approved",
                        set=["by=session"], guard=None, supersede=None)
        self.assertEqual((2, "sp-epic-level-no-approval"), (code, got["code"]))

    def test_a_story_in_two_features_warns_and_the_epic_is_no_feature(self):
        infos = {str(i): v for i, v in self.b.read_specs([1, 2, 3, 4, 5]).items()}
        found = shared_feature_findings(infos)
        self.assertEqual([("sp-feature-shared", "2", ["3", "4"])],
                         [(f["code"], f["spec"], f["features"]) for f in found])
        code, got = run(validate_cmd.cmd_validate, self.b, spec=None, full=True, by_code=False,
                        with_specs=False, no_fetch=False)
        self.assertEqual(["2"], [f["spec"] for f in got["findings"]
                                 if f["code"] == "sp-feature-shared"])

    def test_the_findings_of_the_key(self):
        def codes(spec):
            return [f["code"] for f in level_findings(spec)]
        self.assertEqual(["sp-bad-level"], codes(info("level: feature\n")))
        self.assertEqual(["sp-epic-has-tasks"],
                         codes(info("level: epic\n", "## Tasks\n\n- [ ] 1.1 a\n")))
        self.assertEqual([], codes(info("level: epic\n", TWO_WAVES)))


if __name__ == "__main__":
    unittest.main()
