"""The profile contract is conduction scope, not a host-residency promise.

The tests over the instruction surface pin structure only, per
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin: the conductor's
`specs_read(verb="config")` call, the `shared.profiles.installed` key it reads and the
`shared.profiles` row of the configuration reference. The behaviors once pinned as sentences — a
front outside the profile reported as skipped, a profile that never removes a command, an absent
profile leaving every local front eligible — move to evals (spec 2618 task 1.5).
"""
from __future__ import annotations

import json
import pathlib
import re
import unittest

import _paths  # noqa: F401
from _surface import assert_tool_call

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
STANDARD = REPO_ROOT / "docs" / "standards" / "architecture" / "install-profiles.md"
ALIGN = REPO_ROOT / "quenching" / "skills" / "quenching-align" / "SKILL.md"
CONFIG_REFERENCE = (REPO_ROOT / "quenching" / "references" /
                    "specs-align" / "plugin-configuration.md")
REPO_CONFIG = _paths.repository_config(REPO_ROOT)


class InstallProfileContract(unittest.TestCase):
    def test_standard_does_not_claim_host_residency_or_context_control(self):
        standard = STANDARD.read_text(encoding="utf-8").lower()
        self.assertIn("conduction scope", standard)
        self.assertIn("does not remove, shorten, hide or rewrite", standard)
        for forbidden in ("disable-model-invocation", "always-on context",
                          "stop being carried in every session"):
            self.assertNotIn(forbidden, standard)

    def test_root_align_consumes_profile_as_conductor_scope(self):
        # Structure: the conductor reads the config through the published call, and names the key
        # `cq`'s config reader (`quenching.specs.config._read_profiles`) parses.
        align = ALIGN.read_text(encoding="utf-8")
        assert_tool_call(self, align, "specs_read", verb="config")
        self.assertIn("`shared.profiles.installed`", align)

    def test_a_profile_made_before_flows_keeps_it_in(self):
        # Structure: the three entries of the rule, in the conductor and in the standard.
        for text in (ALIGN.read_text(encoding="utf-8"), STANDARD.read_text(encoding="utf-8")):
            self.assertRegex(" ".join(text.split()), r"`flows` is in when [^.]*`flows`, `specs` or `git`")

    def test_manifest_v3_is_one_module_per_vertical_and_front(self):
        from quenching.common import modules
        manifest = modules.load_manifest(REPO_ROOT)
        names = {m["name"] for m in manifest["modules"]}
        self.assertEqual(3, manifest["schemaVersion"])
        self.assertLessEqual({"quenching-git", "quenching-knowledge", "quenching-components"}, names)
        self.assertNotIn("quenching-align", names)
        heads = modules.namespace_map(REPO_ROOT, manifest)
        self.assertEqual("quenching-specs", heads["specs"])
        self.assertEqual("quenching-specs", heads["align"])
        self.assertEqual("quenching-git", heads["git"])
        self.assertEqual("quenching-design", heads["design"])
        installed = sorted(skill for m in manifest["modules"] for skill in m["owned"]["skills"])
        on_disk = sorted(p.name for p in (REPO_ROOT / "quenching" / "skills").iterdir())
        self.assertEqual(on_disk, installed)

    def test_module_without_skill_is_valid_and_answers_to_its_name(self):
        from quenching.common import modules
        manifest = modules.load_manifest(REPO_ROOT)
        design = next(m for m in manifest["modules"] if m["name"] == "quenching-design")
        design["owned"]["skills"] = []
        self.assertEqual("quenching-design", modules.namespace_map(REPO_ROOT, manifest)["design"])
        del design["owned"]["skills"]
        self.assertEqual("quenching-design", modules.namespace_map(REPO_ROOT, manifest)["design"])

    def test_config_reference_documents_the_profiles_key(self):
        # Structure: the configuration table keeps a `shared.profiles` row whose shape is the
        # `installed` list `cq`'s config reader parses.
        reference = CONFIG_REFERENCE.read_text(encoding="utf-8")
        row = re.search(r"(?m)^\| `shared\.profiles` \|([^\n]*)$", reference)
        self.assertIsNotNone(row, "no `shared.profiles` row in the configuration table")
        self.assertIn('"installed"', row.group(1))

    def test_this_repository_profile_declares_every_current_entry(self):
        config = json.loads(REPO_CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(set(config["shared"]["profiles"]["installed"]), {
            "knowledge", "specs", "design", "components", "ops", "proof", "toolchain",
            "delivery", "security", "git",
        })


if __name__ == "__main__":
    unittest.main()
