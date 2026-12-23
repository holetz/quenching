"""What an error message may show: no whole home path, also when `$HOME` is a symlink."""

import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.leak import normalize_paths


class LinkedHome(unittest.TestCase):
    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-home-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.real = os.path.join(tmp, "real", "ana")
        self.link = os.path.join(tmp, "ana")
        os.makedirs(self.real)
        try:
            os.symlink(self.real, self.link)
        except OSError:
            self.skipTest("no symlinks here")
        patcher = mock.patch.dict(os.environ, {"HOME": self.link, "USERPROFILE": self.link})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_both_spellings_of_the_home_are_rewritten(self):
        self.assertEqual("'~/r.git' and ~/w", normalize_paths(f"'{self.real}/r.git' and {self.link}/w"))

    def test_a_longer_name_is_another_directory(self):
        for text in (self.real + "2/x", self.link + "2/x"):
            self.assertEqual(text, normalize_paths(text))


if __name__ == "__main__":
    unittest.main()
