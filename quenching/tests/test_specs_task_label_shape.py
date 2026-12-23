"""`S<n>` written as a task's label in a spec with no member (spec 2424).

The label is reserved for a composite's `— spec:` items. On a plain task it hides the id the
commit subjects carry: `next` returned no task and `task --check 1.1` refused it. `validate` and
`section --write` on `## Tasks` now refuse the shape; a composite's spec items stay legal."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.commands.validate import validate_spec
from quenching.specs.parse.tasks import parse_tasks, spec_label_tasks
from test_specs_section_write import _Workspace

BAD = "### 1. A\n\n- [ ] S1 Primeira\n  verify: true\n- [ ] S2 Segunda\n  verify: true\n"
GOOD = "### 1. A\n\n- [ ] 1.1 Primeira\n  verify: true\n- [ ] 1.2 Segunda\n  verify: true\n"
COMPOSITE = "### 1. A\n\n- [ ] S1 Membro — spec: #5\n- [ ] S2 Outro — spec: #6 — after: S1\n"


def codes(backend, root):
    s = {"id": 1, "folder": "plans", "path": "plans/1", "phase": "plans"}
    return [f["code"] for f in validate_spec(backend, s, repo=None)]


class TheShape(unittest.TestCase):
    def test_parser_helper_flags_only_memberless_specs(self):
        self.assertEqual(len(spec_label_tasks(parse_tasks("## Tasks\n\n" + BAD))), 2)
        self.assertEqual(spec_label_tasks(parse_tasks("## Tasks\n\n" + GOOD)), [])
        self.assertEqual(spec_label_tasks(parse_tasks("## Tasks\n\n" + COMPOSITE)), [])


class TheRefusal(_Workspace):
    def test_write_refuses_and_leaves_the_spec(self):
        code, obj = self.run_section(heading="Tasks", write=True, stdin=BAD)
        self.assertEqual((code, obj["code"]), (2, "sp-task-label-shape"))
        self.assertEqual(self.state("Tasks"), "absent")

    def test_write_accepts_dotted_ids_and_composites(self):
        for body in (GOOD, COMPOSITE):
            code, obj = self.run_section(heading="Tasks", write=True, stdin=body)
            self.assertEqual(code, 0, obj)

    def test_validate_flags_a_spec_already_carrying_the_shape(self):
        info, _ = self.backend.read_spec(1)
        self.backend.write_spec(info, info["text"].rstrip("\n") + "\n\n## Tasks\n\n" + BAD)
        self.assertIn("sp-task-label-shape", codes(self.backend, self.root))


if __name__ == "__main__":
    unittest.main()
