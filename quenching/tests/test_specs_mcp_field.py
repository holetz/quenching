"""A record field name is one whole identifier: `a=b` would write the key `a`."""
import unittest

import _paths  # noqa: F401

from quenching.specs import mcp


class RecordFieldNames(unittest.TestCase):
    def test_a_key_that_holds_an_equals_or_a_blank_is_refused(self):
        for key in ("a=b", "a b", "a.b", "a-b"):
            with self.subTest(key=key), self.assertRaises(mcp.ToolArgs):
                mcp._rec_fields({"fields": {key: "x"}})
        self.assertEqual(mcp._rec_fields({"fields": {"a_1": "x"}}), ["--set", "a_1=x"])


if __name__ == "__main__":
    unittest.main()
