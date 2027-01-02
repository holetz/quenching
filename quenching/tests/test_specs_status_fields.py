"""`cq specs status --fields`: the asked paths of the payload, one line of JSON."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import backends as backends_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli, read
from quenching.specs.commands.read import IDENTITY_FIELDS, STATUS_FIELDS
from quenching.specs.contract import CONTRACTS

DOC = ("---\ntitle: {title}\ndate: 2026-01-01\n"
       "run: {{state: continue, verifier: not-run, date: 2026-01-02}}\n---\n\n"
       "## Problem\n\nSomething.\n\n## Tasks\n\n### 1. First\n\n- [x] 1.1 one\n- [ ] 1.2 two\n")


class StatusFields(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-fields-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta"):
            backend.create_spec("plans", DOC.format(title=title))

    def run_cq(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--root", self.tmp, "status", *argv])
        return code, out.getvalue()

    def test_one_line_with_the_id_and_the_asked_paths(self):
        code, out = self.run_cq("1", "--fields", "stage,tasks.checked,records.run")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("\n"), 1)
        self.assertLessEqual(len(out), 300)
        row = json.loads(out)
        self.assertEqual(list(row), ["id", "stage", "tasks.checked", "records.run"])
        full = json.loads(self.run_cq("1", "--json")[1])
        self.assertEqual(row["tasks.checked"], full["tasks"]["checked"])
        self.assertEqual(row["records.run"], full["records"]["run"])

    def test_a_path_through_null_reads_null(self):
        code, out = self.run_cq("1", "--fields", "records.pr.url,stage.x,composition.progress")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"id": 1, "records.pr.url": None, "stage.x": None,
                                           "composition.progress": None})

    def test_an_unknown_top_field_is_refused_with_the_list(self):
        for argv in (("1",), ("--specs", "9")):
            code, out = self.run_cq(*argv, "--fields", "stege")
            payload = json.loads(out)
            self.assertEqual((code, payload["code"]), (2, "sp-unknown-field"))
            self.assertIn("stage", payload["message"])

    def test_the_declared_fields_are_the_payload_keys(self):
        full = json.loads(self.run_cq("1", "--json")[1])
        self.assertEqual(set(full) | {"composition", "objectives", "notes", "openBlock", "repair", "afterApproval", "revoked",
                                      "steps", "stepsUnread", "request"}, set(STATUS_FIELDS))

    def test_steps_is_a_field_though_a_spec_without_steps_has_none(self):
        code, out = self.run_cq("1", "--fields", "steps,stepsUnread")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"id": 1, "steps": None, "stepsUnread": None})

    def test_notes_is_a_field_though_a_spec_without_notes_has_none(self):
        for argv in (("1",), ("--specs", "1")):
            code, out = self.run_cq(*argv, "--fields", "notes.open")
            self.assertEqual(code, 0, out)
            self.assertIn('"notes.open":null', out)

    def test_specs_give_one_line_each_and_keep_the_missing_one(self):
        code, out = self.run_cq("--specs", "1,2,42", "--fields", "stage,records.run")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.splitlines()), 5)
        first, second, missing = json.loads(out)["specs"]
        self.assertEqual((first["id"], second["id"]), (1, 2))
        self.assertEqual(first["records.run"]["state"], "continue")
        self.assertEqual(missing, {"id": "42", "found": False})

    def test_the_fields_of_the_document_read_as_the_full_payload_does(self):
        backend = backends_mod._BACKEND_CACHE[self.tmp]
        backend.create_spec("archive", "---\ntitle: Done\noutcome: done\napproved: banana\n---\n")
        backend.create_spec("plans", "no frontmatter at all\n")
        backend.create_spec("plans", "---\ntitle: Epic\nlevel: epic\n---\n\n## Tasks\n\n"
                                     "- [ ] S1 a — spec: #1\n- [ ] S2 broken — spec #2\n"
                                     "- [ ] S3 gone — spec: #99\n")
        fields = sorted(IDENTITY_FIELDS) + ["records.run.state", "records.approved", "title.x"]
        for ident in ("1", "2", "3", "4", "5"):
            short = json.loads(self.run_cq("--specs", ident, "--fields", ",".join(fields))[1])
            full = json.loads(self.run_cq(ident, "--fields", ",".join(fields))[1])
            self.assertEqual(json.dumps(full), json.dumps(short["specs"][0]), ident)

    def test_the_fields_of_the_document_build_no_full_payload(self):
        with mock.patch.object(read, "_status_object", side_effect=AssertionError("built")), \
                mock.patch.object(read, "open_blocks", side_effect=AssertionError("read")):
            for field in sorted(IDENTITY_FIELDS):
                self.assertEqual(0, self.run_cq("--specs", "1,2", "--fields", field)[0], field)
            with self.assertRaises(AssertionError):
                self.run_cq("--specs", "1", "--fields", "title,openBlock")

    def test_a_batch_reads_the_config_and_the_unsent_writes_once(self):
        with mock.patch.object(read, "_pending", wraps=read._pending) as pending:
            self.assertEqual(0, self.run_cq("--specs", "1,2", "--fields", "stage,pending")[0])
        self.assertEqual(1, pending.call_count)

    def test_fields_does_not_compose_with_the_contract(self):
        code, out = self.run_cq("1", "--fields", "stage", "--contract", CONTRACTS[0])
        self.assertEqual((code, json.loads(out)["code"]), (2, "sp-fields-conflict"))


if __name__ == "__main__":
    unittest.main()
