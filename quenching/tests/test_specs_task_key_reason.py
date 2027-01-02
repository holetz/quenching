"""A task line that holds a private key header takes no reason: the reason may be the body of the key,
which the leak gate does not know by itself (spec 3405)."""
import json
import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from _bare_store import BareStore
from quenching.mcp import cli as mcp_cli
from quenching.specs.commands import task as task_mod

HEADER = "-----BEGIN PRIVATE" + " KEY-----"
BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKc"
SPEC = ("---\ntitle: One\ndate: 2026-12-01\n---\n\n## Problem\n\nx\n\n## Tasks\n\n### 1. A\n\n"
        f"- [ ] 1.1 Rotate {HEADER}\n      files: a.py\n")


class TheReason(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, ".agents"))
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"specs": {}}, fh)
        self.backend = BareStore()
        self.backend.docs[1] = ("plans", SPEC)            # a line older than the gate
        patcher = mock.patch.object(task_mod, "open_backend", return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_reason_is_stored_or_repeated(self):
        for action in ("uncheck", "block", "descope"):
            with self.subTest(action=action):
                payload, failed = mcp_cli.surface().call_tool(
                    "specs_write", {"verb": "task", "spec": "1", "action": action, "task": "1.1",
                                    "reason": BODY}, self.root, None)
                self.assertEqual((True, "sp-leak"), (failed, payload["code"]), payload)
                self.assertNotIn(BODY, json.dumps(payload))
                self.assertEqual(SPEC, self.backend.read_specs(["1"])["1"]["text"])


if __name__ == "__main__":
    unittest.main()
