"""A Python that does not run is probed outside the repository, and the deploy says so."""
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.deploy import mcpfiles


class NotCheckedInside(unittest.TestCase):
    def test_the_warning_says_the_repository_was_not_checked(self):
        mcpfiles.forget_probes()
        self.addCleanup(mcpfiles.forget_probes)
        with mock.patch.object(mcpfiles, "_runs", return_value=False):
            warning = mcpfiles.unrunnable_warning(["python3"], ".")
        self.assertIn("outside the repository (it was not checked inside it)", warning)
        self.assertIn("fail to start unless it runs inside it", warning)
        self.assertIn("runs there either", warning)
        self.assertIn(mcpfiles.ENV, warning)


if __name__ == "__main__":
    unittest.main()
