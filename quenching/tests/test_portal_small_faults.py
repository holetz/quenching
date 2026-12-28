"""Small faults of the portal's screens (spec 3315): each rule is read from the shipped module, run in node."""
import _paths  # noqa: F401
import shutil
import unittest
from pathlib import Path

from test_portal_screens import OWN, STUBS, run

SHELL = Path(__file__).resolve().parent.parent / "assets" / "portal" / "shell"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BulkProjects(unittest.TestCase):
    def test_a_project_every_chosen_spec_only_inherits_is_not_offered(self):
        line = next(l for l in (SHELL / "js" / "projects.js").read_text("utf-8").splitlines()
                    if l.startswith("export const heldThrough"))
        run("portfolio.js", """
const inherited = {direct: false}, direct = {direct: true};
const holding = {projects: [{id: "all", holds: {1: inherited, 2: inherited}}, {id: "one", holds: {1: inherited}},
                            {id: "own", holds: {1: direct, 2: inherited}}, {id: "none", holds: {}}]};
const all = holding.projects.map((p) => ({id: p.id}));
assert.deepEqual(bulkProjects(all, holding, ["1", "2"]).map((p) => p.id), ["one", "own", "none"]);
assert.deepEqual(bulkProjects(all, null, ["1"]), []);
""" , stubs=STUBS + line.removeprefix("export ") + "\n", own=OWN + ("heldThrough",))


if __name__ == "__main__":
    unittest.main()
