"""A local key is written under a `.git/info/exclude` that is not UTF-8."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.config import _exclude_local  # noqa: E402


class ExcludeBytes(unittest.TestCase):
    def test_the_layer_is_added_after_the_bytes_that_were_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            exclude = pathlib.Path(tmp, ".git/info/exclude")
            exclude.write_bytes(b"caf\xe9/\n")

            self.assertIsNotNone(_exclude_local(tmp))
            self.assertIsNone(_exclude_local(tmp))

            data = exclude.read_bytes()
            self.assertTrue(data.startswith(b"caf\xe9/\n"))
            self.assertEqual(1, data.count(b"/.agents/quenching.local.json\n"))


if __name__ == "__main__":
    unittest.main()
