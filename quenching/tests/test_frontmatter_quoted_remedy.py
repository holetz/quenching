"""`specs validate` suggests, for each anomaly kind, the fix that kind takes."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import LOSS_DETAILS
from quenching.specs.commands.validate import ANOMALY_REMEDIES

# The kinds `frontmatter_anomalies` raises without a `LOSS_DETAILS` sentence.
OTHER_KINDS = {"duplicate-key", "swallowed-key", "indented-continuation"}


class Remedies(unittest.TestCase):
    def test_every_kind_has_one(self):
        self.assertEqual(set(LOSS_DETAILS) | OTHER_KINDS, set(ANOMALY_REMEDIES))

    def test_an_open_list_is_closed_not_quoted(self):
        self.assertIn("close the `[`", ANOMALY_REMEDIES["unterminated-list"])


if __name__ == "__main__":
    unittest.main()
