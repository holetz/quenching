"""The command-retro step 6 classifies each finding by the layer that caused it: the step keeps its
owner table and its Done-when gate. That every finding names one layer and its closing command is a
behavior, carried by an eval case."""
import pathlib
import unittest

from _surface import assert_done_when, workflow_steps

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
RETRO = (PLUGIN_ROOT / "skills" / "quenching-components" / "references"
         / "command-retro.md")


class RetroLayerRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.step = workflow_steps(RETRO)[6]["body"]

    def test_each_layer_names_its_owner(self):
        for owner in ("/quenching-specs develop", "/quenching-knowledge add",
                      "/quenching-specs handoff",
                      "/quenching-components command-new"):
            self.assertIn(f"`{owner}`", self.step)

    def test_classification_step_is_gated(self):
        assert_done_when(self, RETRO, 6)


if __name__ == "__main__":
    unittest.main()
