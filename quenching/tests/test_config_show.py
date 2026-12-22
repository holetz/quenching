"""`cq config show` without `--effective` prints the layered configuration instead of failing."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.config import main


class BareShow(unittest.TestCase):
    def test_show_without_effective_succeeds_and_prints_the_layers(self):
        with tempfile.TemporaryDirectory() as root, mock.patch("sys.stdout") as out:
            code = main(["--root", root, "show"])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(0, code)
        self.assertIn("layers", printed)


if __name__ == "__main__":
    unittest.main()
