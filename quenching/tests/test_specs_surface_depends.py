import _paths  # noqa: F401
import pathlib
import unittest

SURFACE = pathlib.Path(__file__).resolve().parents[1] / "references/specs-develop/specs-surface.md"


class Depends(unittest.TestCase):
    def test_the_depends_line_says_what_is_refused(self):
        line = next(x for x in SURFACE.read_text(encoding="utf-8").splitlines()
                    if x.startswith('| `specs_write(verb="depends")`'))
        self.assertNotIn("idempotent", line)
        self.assertIn("only absent ids", line)


if __name__ == "__main__":
    unittest.main()
