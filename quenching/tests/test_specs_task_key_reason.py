"""A task that holds a private key header takes no reason: the reason may be the body of the key,
which the leak gate does not know by itself (specs 3405 and 3422)."""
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
HEAD = "---\ntitle: One\ndate: 2026-12-01\n---\n\n## Problem\n\nx\n\n## Tasks\n\n### 1. A\n\n"


class TheReason(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, ".agents"))
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"specs": {}}, fh)
        self.backend = BareStore()
        patcher = mock.patch.object(task_mod, "open_backend", return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, action: str, reason: str, task: str) -> tuple:
        spec = HEAD + task
        self.backend.docs[1] = ("plans", spec)
        payload, failed = mcp_cli.surface().call_tool(
            "specs_write", {"verb": "task", "spec": "1", "action": action, "task": "1.1",
                            "reason": reason}, self.root, None)
        return spec, payload, failed

    def refused(self, reason: str, task: str) -> None:
        for action in ("uncheck", "block", "descope"):
            with self.subTest(action=action, task=task):
                spec, payload, failed = self.write(action, reason, task)
                self.assertEqual((True, "sp-leak"), (failed, payload["code"]), payload)
                self.assertNotIn(BODY, json.dumps(payload))
                self.assertEqual(spec, self.backend.read_specs(["1"])["1"]["text"])

    def test_no_reason_is_stored_or_repeated(self):
        self.refused(BODY, f"- [ ] 1.1 Rotate {HEADER}\n      files: a.py\n")

    def test_a_header_anywhere_in_the_task_refuses_the_reason(self):
        self.refused(BODY, f"- [ ] 1.1 Rotate\n      files: a.py\n      verify: grep -c '{HEADER}' a.py\n")

    def test_a_header_cut_between_two_lines_or_the_line_and_the_reason_is_seen(self):
        for start, end in (("-----BEGIN PRIVATE", "KEY-----"), ("-----BEGIN PRIV", "ATE KEY-----")):
            self.refused(f"{end} {BODY}", f"- [ ] 1.1 Rotate {start}\n      files: a.py\n")
        self.refused(BODY, "- [ ] 1.1 Rotate -----BEGIN PRIVATE\n      KEY-----\n      files: a.py\n")

    def test_a_header_after_a_blank_line_of_the_task_text_refuses_the_reason(self):
        self.refused(BODY, f"- [ ] 1.1 Rotate\n      files: a.py\n\n      the key starts {HEADER}\n")
        self.refused(BODY, f"- [ ] 1.1 Rotate\n\nat the margin {HEADER}\n- [ ] 1.2 Next\n")

    def test_a_header_past_the_next_task_or_heading_is_not_of_this_task(self):
        for after in ("- [ ] 1.2 Next\n", "### 2. B\n\n", "## Handoff\n\n"):
            with self.subTest(after):
                _, payload, failed = self.write("block", "the key is absent",
                                                f"- [ ] 1.1 Rotate\n\n{after}{HEADER}\n")
                self.assertFalse(failed, payload)

    def test_a_header_in_the_reason_alone_is_named_by_its_line_and_repeats_no_body(self):
        for action in ("uncheck", "block", "descope"):
            with self.subTest(action=action):
                _, payload, failed = self.write(action, f"{HEADER} {BODY}", "- [ ] 1.1 Rotate\n")
                self.assertEqual((True, "sp-leak"), (failed, payload["code"]), payload)
                self.assertNotIn(BODY, json.dumps(payload))

    def test_an_approved_task_that_holds_a_header_names_a_way_out_that_exists(self):
        task = f"- [ ] 1.1 Rotate\n      files: a.py\n      verify: grep -c '{HEADER}' a.py\n"
        approved = "date: 2026-12-01\napproved:\n  date: 2026-12-01\n  by: human\n"
        for record, named in (("", "specs record 1 approved --revoke"),
                              ("branch:\n  base: develop\n  work: fix/1-x\n", "specs discover 1 \"blocked: <why>\"")):
            self.backend.docs[1] = ("plans", HEAD.replace("date: 2026-12-01\n", approved + record) + task)
            payload, failed = mcp_cli.surface().call_tool(
                "specs_write", {"verb": "task", "spec": "1", "action": "block", "task": "1.1",
                                "reason": BODY}, self.root, None)
            self.assertEqual((True, "sp-leak"), (failed, payload["code"]), payload)
            self.assertIn(named, payload["message"])
            self.assertEqual(bool(record), "takes no block" in payload["message"], payload)
            self.assertNotIn(BODY, json.dumps(payload))

    def test_a_task_with_no_key_takes_its_reason_as_written(self):
        _, payload, failed = self.write("block", "the key is absent", "- [ ] 1.1 Rotate\n      files: a.py\n")
        self.assertFalse(failed, payload)
        self.assertIn("1.1 Rotate — blocked: the key is absent\n", self.backend.read_specs(["1"])["1"]["text"])


if __name__ == "__main__":
    unittest.main()
