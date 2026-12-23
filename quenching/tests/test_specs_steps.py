"""Human steps (`quenching.specs.steps`): the element's rules. Every step and person here is
invented."""

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import elements, steps

DONE = {"outcome": "done", "by": "ana", "date": "2027-01-10", "result": "aprovado"}


def _composite(*members) -> dict:
    lines = "\n".join(f"- [ ] S{n} spec: {m}" for n, m in enumerate(members, 1))
    return {"text": f"## Tasks\n\n### 1. Onda\n\n{lines}\n", "frontmatter": {}}


class Rules(unittest.TestCase):
    def test_the_state_is_derived_from_the_closing_and_the_proposal(self):
        for item, state in (({}, "open"), ({"proposed": True}, "proposed"),
                            ({"closed": DONE, "proposed": True}, "done"),
                            ({"closed": {**DONE, "outcome": "dropped"}}, "dropped")):
            self.assertEqual(state, steps.state_of(item))

    def test_a_step_needs_a_name_and_something_that_waits_for_it(self):
        missing, wrong = steps.problems({"due": "amanhã", "owner": "ana@exemplo.co"})
        self.assertEqual((["name"], 3), (missing, len(wrong)), wrong)
        for key in steps.LINKS:
            self.assertEqual(([], []), steps.problems({"name": "n", key: ["1"]}))

    def test_two_closings_are_never_mixed(self):
        other = {**DONE, "by": "bia", "result": "recusado"}
        merged, conflicts = elements.merge({"id": "s"}, {"id": "s", "closed": DONE},
                                           {"id": "s", "closed": other})
        self.assertEqual((DONE, ["closed"]),
                         (merged["closed"], [c["field"] for c in conflicts]))

    def test_two_writers_of_one_link_list_keep_both(self):
        merged, _ = elements.merge(None, {"id": "s", "projects": ["a"]},
                                   {"id": "s", "projects": ["b"]})
        self.assertEqual(["b", "a"], merged["projects"])


if __name__ == "__main__":
    unittest.main()
