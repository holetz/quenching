"""The `flows` front (spec 3149): its one table of checks, the reads behind it and where it ships.

Structure only, per `docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin:
finding codes, the payload fields each one reads, held against the verbs that emit them, and who
authorizes each remedy.
"""
from __future__ import annotations

import pathlib
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _surface import assert_tool_call, headings
from quenching.common import modules
from quenching.config.schema import REGISTRY
from quenching.mcp.catalog import CATALOG

ROOT = pathlib.Path(__file__).resolve().parents[2]
FRONT = ROOT / "quenching" / "references" / "flows-align"
BIN = ROOT / "quenching" / "assets" / "bin" / "quenching"

READS = {"git_read": ("preflight", "release_status", "release_proof", "release_files", "conventions"),
         "config_read": ("check",), "specs_read": ("doctor",)}
# code → (payload fields its row reads, the module that emits them)
FIELDS = {
    "flow-push": (("push",), "git/preflight.py"),
    "flow-store": (("store",), "git/preflight.py"),
    "flow-host-auth": (("ghAuth",), "git/preflight.py"),
    "flow-ci-idle": (("unavailable",), "git/preflight.py"),
    "flow-checks-optional": (("requiredChecks", "buildPolicy"), "git/preflight.py"),
    "flow-gate-unnamed": ((), None),
    "flow-release-config": (("findings",), "git/release_status.py"),
    "flow-release-stuck": (("unpushed", "pending", "undone", "undoneDoubtful"), "git/release_status.py"),
    "flow-proof-repeated": (("repeated",), "git/release_proof.py"),
    "flow-changelog-shared": (("shared",), "git/release_files.py"),
    "flow-version-behind": (("behind",), "git/release_files.py"),
    "flow-guard-off": (("review",), "config/__init__.py"),
    "flow-githooks-inactive": ((), None),
    "flow-conventions-unread": (("configUnknown", "configBad", "namingRefusedBy"), "git/conventions.py"),
    "flow-key-dead": (("unknown", "malformed"), "config/__init__.py"),
    **{code: (("review",), "config/__init__.py") for code in
       ("flow-config-redundant", "flow-catalog-unused", "flow-rights-autonomy", "flow-rights-people")},
}
RIGHTS = ("flow-rights-autonomy", "flow-rights-people")
NEVER_UNDER_THE_RUN = ("flow-push", "flow-store", "flow-host-auth", "flow-ci-idle", "flow-checks-optional",
                       "flow-gate-unnamed", "flow-release-stuck", "flow-proof-repeated", "flow-guard-off",
                       "flow-changelog-shared", "flow-version-behind",
                       "flow-githooks-inactive")


class FlowsFront(unittest.TestCase):
    def setUp(self):
        self.align = (FRONT / "align.md").read_text(encoding="utf-8")
        self.status = (FRONT / "status.md").read_text(encoding="utf-8")
        self.rows, remedies = self.table("The checks"), self.table("The remedies")
        self.assertEqual(set(self.rows), set(remedies))
        for code, cells in remedies.items():
            self.rows[code] = [*self.rows[code], *cells[1:]]

    def table(self, title: str) -> dict:
        section = self.align.split(f"## {title}", 1)[1].split("\n## ", 1)[0].split("### ", 1)[0]
        found = {}
        for line in section.splitlines():
            cells = [cell.strip() for cell in line.strip("|").split(" | ")]
            if code := re.match(r"`(flow-[a-z-]+)`$", cells[0]):
                found[code.group(1)] = cells
        return found

    def test_each_code_reads_a_field_its_verb_emits(self):
        self.assertEqual(set(FIELDS), set(self.rows))
        for code, (fields, module) in FIELDS.items():
            for field in fields:
                with self.subTest(code=code, field=field):
                    self.assertIn(f"{field}`", self.rows[code][1])
                    self.assertIn(field, (BIN / module).read_text(encoding="utf-8"))

    def test_the_probe_calls_only_published_reads(self):
        probe = self.align.split("## The probe", 1)[1].split("## The checks", 1)[0]
        for tool, verbs in READS.items():
            for verb in verbs:
                assert_tool_call(self, probe, tool, verb=verb)
                self.assertEqual("read", CATALOG[f"{tool.removesuffix('_read')}_{verb}"].cls)

    def test_the_files_are_read_after_the_status_fetched(self):
        probe = self.align.split("## The probe", 1)[1].split("## The checks", 1)[0]
        self.assertLess(probe.index('verb="release_status"'), probe.index('verb="release_files"'))
        self.assertIn("after `release_status`", " ".join(probe.split()))

    def test_the_guard_keys_exist(self):
        for key in re.findall(r"`(shared\.git\.\w+)`", self.rows["flow-guard-off"][1]):
            self.assertIn(key, REGISTRY)

    def test_only_the_recorded_rows_run_under_the_one_ok(self):
        for code in NEVER_UNDER_THE_RUN:
            with self.subTest(code=code):
                self.assertTrue(self.rows[code][3].startswith("own"), self.rows[code][3])
        self.assertEqual({"flow-release-config", "flow-conventions-unread", "flow-config-redundant"},
                         {code for code, cells in self.rows.items() if cells[3] == "run"})

    def test_a_key_of_rights_has_no_remedy_and_no_ok(self):
        for code in RIGHTS:
            with self.subTest(code=code):
                self.assertEqual("never", self.rows[code][3])
                self.assertNotIn("config_write", self.rows[code][2])
                self.assertNotIn("cq config", self.rows[code][2])

    def test_each_review_code_and_part_is_one_the_rows_carry(self):
        source = (BIN / "config" / "review.py").read_text(encoding="utf-8")
        rule = self.align.split("### The review rows", 1)[1].split("### ", 1)[0]
        for code in (*RIGHTS, "flow-guard-off", "flow-config-redundant", "flow-catalog-unused"):
            self.assertIn(f'"{code}"', source)
        for field in ("run", "own", "rights", "told", "notAnswered", "declineAs", "more"):
            with self.subTest(field=field):
                self.assertIn(f"`{field}`", rule)
                self.assertIn(f'"{field}"', source)
        self.assertIn("`shared.align.declined`", rule)
        self.assertIn("shared.align.declined", REGISTRY)

    def test_a_close_key_has_its_own_rule_and_reads_near(self):
        rule = self.align.split("### A key nothing reads", 1)[1].split("### ", 1)[0]
        self.assertIn("`near`", rule)
        self.assertIn('named["near"]', (BIN / "config" / "__init__.py").read_text(encoding="utf-8"))

    def test_a_row_without_a_proposal_is_information_and_that_is_said_once(self):
        text = " ".join(self.align.split())
        self.assertEqual(1, text.count("without one it is information"))
        self.assertNotIn("a row without `proposal`", text)

    def test_the_local_gate_refusal_and_the_declined_changelog_answer_their_rows(self):
        self.assertIn("local gate closes the specs", self.rows["flow-gate-unnamed"][1])
        self.assertIn("`changelog.declined` false", self.rows["flow-changelog-shared"][1])

    def test_status_reads_the_one_table_and_never_writes(self):
        titles = {title for _, title in headings(self.align)}
        for section in ("The probe", "The checks"):
            self.assertIn(section, titles)
            self.assertIn(f"§{section}", self.status)
        self.assertNotIn("| `flow-", self.status)
        grants = self.status.split("---", 2)[1]
        for write in ("Write", "Edit"):
            self.assertNotIn(write, grants)

    def test_it_ships_with_the_mandatory_module(self):
        manifest = modules.load_manifest(ROOT)
        specs = next(m for m in manifest["modules"] if m["name"] == "quenching-specs")
        self.assertIn("flows-align", specs["generatedSupport"]["references"])


if __name__ == "__main__":
    unittest.main()
