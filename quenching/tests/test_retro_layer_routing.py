"""The command-retro step 6 classifies each finding by the layer that caused it."""
import pathlib
import unittest

import _paths  # noqa: F401
# must precede the `quenching` import

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
RETRO = (PLUGIN_ROOT / "skills" / "quenching-components" / "references"
         / "command-retro.md")


class RetroLayerRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = " ".join(RETRO.read_text(encoding="utf-8").split())
        start = text.index("### 6.")
        cls.step = text[start:text.index("### 7.")]

    def test_each_layer_names_its_owner(self):
        for owner in ("/quenching-specs develop", "/quenching-knowledge add",
                      "/quenching-specs handoff",
                      "/quenching-components command-new"):
            self.assertIn(owner, self.step)

    def test_done_when_requires_layer_and_owner(self):
        self.assertIn("each finding names its layer and the one command that closes it",
                      self.step)


if __name__ == "__main__":
    unittest.main()
