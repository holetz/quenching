"""Executable proofs for the ``cq opensource`` front: aggregation, level, applicability, apply."""
from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.controls.evaluate import COMMUNITY_FILES, load_catalog
from quenching.opensource.aggregate import TEMPLATES, _level, doctor, load_sources, status, template_integrity
from quenching.opensource.apply import Refusal, apply

DOCS = "docs" + "/"  # joined so the citation check reads no fixture path as a citation
CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"


def _cq(*args: str) -> tuple[int, dict]:
    run = subprocess.run([sys.executable, str(CQ), *args], capture_output=True, text=True)
    return run.returncode, json.loads(run.stdout)


def _block(*requirements: tuple[str, list[int], str]) -> dict:
    return {"controls": [{"id": "C", "requirements": [
        {"id": rid, "levels": levels, "state": state} for rid, levels, state in requirements]}]}


class AggregateTest(unittest.TestCase):
    def test_every_catalog_owner_has_one_block_built_by_owner_controls(self):
        with tempfile.TemporaryDirectory() as root:
            payload = status(root)
        self.assertTrue(payload["readOnly"])
        self.assertEqual(load_catalog()["owners"], [block["owner"] for block in payload["owners"]])
        for block in payload["owners"]:
            self.assertTrue(block["readOnly"])
            self.assertTrue(block["command"].startswith("/quenching-"))

    def test_an_empty_root_reports_the_license_and_contributing_findings(self):
        with tempfile.TemporaryDirectory() as root:
            code, payload = _cq("--root", root, "opensource", "status", "--json")
        self.assertEqual(1, code)
        codes = {row["code"] for row in payload["findings"]}
        self.assertTrue({"os-license-missing", "os-contributing-missing"} <= codes, codes)
        self.assertNotIn("os-conduct-missing", codes)
        self.assertIn("os-conduct-missing", {row["code"] for row in payload["advisories"]})

    def test_findings_only_name_controls_this_front_owns(self):
        catalog = load_catalog()
        owned = {c["id"] for c in catalog["controls"] if c["owner"] == "opensource"}
        with tempfile.TemporaryDirectory() as root:
            payload = status(root)
        self.assertTrue(all(row["control"] in owned for row in payload["findings"]))

    def test_language_contract_is_declarative_and_routes_other_owners(self):
        with tempfile.TemporaryDirectory() as root:
            target = pathlib.Path(root)
            (target / ".claude").mkdir()
            (target / ".claude/quenching.json").write_text(
                json.dumps({"artifactLanguage": "pt-BR"}))
            (target / "LICENSE").write_text("MIT\n")
            for name in ("CONTRIBUTING.md", "README.md", "SECURITY.md"):
                (target / name).write_text("Este projeto aceita contribuições em português.\n")
            for verb in ("status", "doctor"):
                code, payload = _cq("--root", root, "opensource", verb, "--json")
                self.assertIn(code, (0, 1))
                contract = payload["artifactLanguage"]
                self.assertEqual("en", contract["language"])
                self.assertEqual("template-declaration", contract["basis"])
                self.assertFalse(contract["contentVerified"])
                self.assertEqual([
                    {"artifact": "readme", "owner": "knowledge",
                     "command": "/quenching-align knowledge"},
                    {"artifact": "security", "owner": "security",
                     "command": "/quenching-align status security"},
                ], contract["handoffs"])
                self.assertTrue(all(row["language"] == "en" for row in payload["artifacts"]))
                self.assertNotIn("os-artifact-not-english",
                                 {row["code"] for row in payload["findings"] + payload["advisories"]})
            self.assertEqual("Este projeto aceita contribuições em português.\n",
                             (target / "CONTRIBUTING.md").read_text())

    def test_the_level_climbs_only_over_met_levels(self):
        met = _block(("a", [1], "present"), ("b", [2], "not-measured"), ("c", [3], "missing"))
        result = _level([met], set())
        self.assertEqual(1, result["level"])
        self.assertEqual(["met", "unknown", "unmet"],
                         [result["levels"][str(n)]["state"] for n in (1, 2, 3)])
        self.assertEqual(["b"], result["levels"]["2"]["blocking"])

    def test_optional_and_retired_requirements_never_block_a_level(self):
        block = _block(("a", [1], "retired"))
        block["controls"].append({"id": "OPT", "requirements": [
            {"id": "o", "levels": [1], "state": "missing"}]})
        self.assertEqual(3, _level([block], {"OPT"})["level"])

    def test_an_unknown_level_stops_the_climb(self):
        result = _level([_block(("a", [1], "not-measured"), ("b", [2], "present"))], set())
        self.assertEqual(0, result["level"])
        self.assertEqual("met", result["levels"]["2"]["state"])


class DoctorTest(unittest.TestCase):
    def test_no_signal_is_not_applicable_and_not_drift(self):
        with tempfile.TemporaryDirectory() as root:
            code, payload = _cq("--root", root, "opensource", "doctor", "--json")
        self.assertEqual(0, code)
        self.assertEqual("not-applicable", payload["applicability"]["state"])
        self.assertEqual([], payload["findings"])

    def test_a_license_file_makes_the_front_applicable(self):
        with tempfile.TemporaryDirectory() as root:
            pathlib.Path(root, "LICENSE").write_text("MIT\n")
            payload = doctor(root)
        self.assertEqual("applicable", payload["applicability"]["state"])
        self.assertEqual(["LICENSE"], payload["applicability"]["signals"])
        self.assertIn("os-contributing-missing", {row["code"] for row in payload["findings"]})

    def test_the_pinned_templates_are_intact(self):
        self.assertEqual([], template_integrity())

    def test_a_missing_root_is_a_refusal(self):
        code, payload = _cq("--root", "/nonexistent/quenching-root", "opensource", "status", "--json")
        self.assertEqual(2, code)
        self.assertEqual("os-root-missing", payload["code"])


class ApplyTest(unittest.TestCase):
    def test_every_template_declares_english(self):
        for entry in load_sources()["templates"]:
            with self.subTest(path=entry["path"]):
                self.assertEqual("en", entry["language"])

    def test_apply_reports_english_and_warns_without_rejecting_owner_values(self):
        values = {"project": "Projeto", "discussion": "Converse com os mantenedores"}
        with tempfile.TemporaryDirectory() as root:
            for dry_run in (True, False):
                result = apply(root, "contributing", values, dry_run=dry_run)
                self.assertEqual("en", result["language"])
                self.assertFalse(result["contentVerified"])
                self.assertEqual([{
                    "code": "os-var-language-unverified", "severity": "info",
                    "placeholders": ["discussion", "project"],
                    "message": "Owner-supplied placeholder prose must be English; values are not language-verified.",
                }], result["warnings"])
            written = pathlib.Path(root, "CONTRIBUTING.md").read_bytes()
        expected = (TEMPLATES / "authored/CONTRIBUTING.md").read_bytes()
        for key, value in values.items():
            expected = expected.replace(("{{" + key + "}}").encode(), value.encode())
        self.assertEqual(expected, written)
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual([], apply(root, "pr-template", {}, dry_run=True)["warnings"])

    def test_every_upstream_template_matches_its_pinned_sha256(self):
        pinned = [e for e in load_sources()["templates"] if e.get("sha256")]
        self.assertEqual({"license", "conduct", "dco"}, {e["artifact"] for e in pinned})
        for entry in pinned:
            with self.subTest(path=entry["path"]):
                digest = hashlib.sha256((TEMPLATES / entry["path"]).read_bytes()).hexdigest()
                self.assertEqual(entry["sha256"], digest)
                self.assertTrue(entry["url"].startswith("https://"))

    def test_the_upstream_text_is_copied_with_only_its_declared_placeholder_filled(self):
        upstream = (TEMPLATES / "upstream" / "code_of_conduct.md").read_bytes()
        with tempfile.TemporaryDirectory() as root:
            code, payload = _cq("--root", root, "opensource", "apply", "--artifact", "conduct",
                                "--var", "contact=conduct@example.org", "--json")
            written = pathlib.Path(root, "CODE_OF_CONDUCT.md").read_bytes()
            again, refusal = _cq("--root", root, "opensource", "apply", "--artifact", "conduct",
                                 "--var", "contact=other@example.org", "--json")
            unchanged = pathlib.Path(root, "CODE_OF_CONDUCT.md").read_bytes()
        self.assertEqual(0, code)
        self.assertTrue(payload["written"])
        self.assertEqual(upstream.replace(b"[INSERT CONTACT METHOD]", b"conduct@example.org"), written)
        self.assertEqual(2, again)
        self.assertEqual("os-target-exists", refusal["code"])
        self.assertEqual(written, unchanged)

    def test_a_file_github_reads_elsewhere_counts_and_is_never_shadowed(self):
        cases = (("codeowners", "CODEOWNERS", {"owners": "@ada"}),
                 ("codeowners", DOCS + "CODEOWNERS", {"owners": "@ada"}),
                 ("conduct", ".github/CODE_OF_CONDUCT.md", {"contact": "a@example.org"}),
                 ("contributing", DOCS + "contributing.rst", {"project": "p", "discussion": "d"}),
                 ("support", ".github/SUPPORT.md", {"discussion": "d"}),
                 ("pr-template", DOCS + "pull_request_template.md", {}),
                 ("issue-bug", ".github/ISSUE_TEMPLATE/bug_report.yml", {}),
                 ("license", "LICENSE.md", {"spdx": "MIT", "year": "2026", "holders": "Ada"}))
        for artifact, existing, values in cases:
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as root:
                path = pathlib.Path(root, existing)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("mine\n", encoding="utf-8")
                payload = status(root)
                row = next(r for r in payload["artifacts"] if r["artifact"] == artifact)
                self.assertEqual((True, existing), (row["present"], row["found"]))
                self.assertNotIn(artifact, [a.get("artifact") for a in payload["advisories"]])
                with self.assertRaises(Refusal) as caught:
                    apply(root, artifact, values)
                self.assertEqual(("os-target-exists", existing),
                                 (caught.exception.payload["code"], caught.exception.payload["target"]))
                self.assertEqual([path], [p for p in pathlib.Path(root).rglob("*") if p.is_file()])

    def test_the_control_evidence_agrees_with_the_artifacts(self):
        with tempfile.TemporaryDirectory() as root:
            for existing in (DOCS + "CODEOWNERS", ".github/CONTRIBUTING.md", DOCS + "CODE_OF_CONDUCT.md",
                             "pull_request_template.md"):
                path = pathlib.Path(root, existing)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("mine\n", encoding="utf-8")
            payload = status(root)
        codes = {row["code"] for row in payload["findings"] + payload["advisories"]}
        self.assertFalse(codes & {"os-contributing-missing", "os-conduct-missing",
                                  "os-codeowners-missing"})
        evidence = {item["id"]: item["evidence"] for block in payload["owners"]
                    for control in block["controls"] for item in control["requirements"]}
        self.assertEqual([DOCS + "CODEOWNERS"], evidence["OSPS-GV-01.01"])
        self.assertEqual(["pull_request_template.md"], evidence["COMMUNITY-PR-TEMPLATE.01"])

    def test_artifact_control_and_apply_agree_for_every_community_file(self):
        values = {"codeowners": {"owners": "@ada"}, "conduct": {"contact": "a@example.org"},
                  "contributing": {"project": "p", "discussion": "d"}, "support": {"discussion": "d"},
                  "license": {"spdx": "MIT", "year": "2026", "holders": "Ada"}}
        catalog = load_catalog()
        asked = {}
        for control in catalog["controls"]:
            for item in control["requirements"]:
                if item.get("state") == "retired" or item.get("provider_required"):
                    continue
                for pattern in item["evidence"].get("paths", []):
                    directory, _, name = pattern.rpartition("/")
                    for artifact, (places, names, _extensions) in COMMUNITY_FILES.items():
                        named = directory in places and name.rstrip("*").lower() in [n.lower() for n in names]
                        issue = pattern == ".github/ISSUE_TEMPLATE/**" and pattern[:-3] in places
                        if named or issue:
                            asked.setdefault(artifact, set()).add(item["id"])
        self.assertEqual(set(COMMUNITY_FILES), set(asked))
        self.assertLessEqual(set(COMMUNITY_FILES), {entry["artifact"] for entry in load_sources()["templates"]})

        def read(root: str, artifact: str) -> tuple[bool, set[str], bool]:
            payload = status(root)
            row = next(r for r in payload["artifacts"] if r["artifact"] == artifact)
            met = {item["id"] for block in payload["owners"] for control in block["controls"]
                   for item in control["requirements"] if item["state"] == "present"}
            try:
                apply(root, artifact, values.get(artifact, {}), dry_run=True)
                refused = False
            except Refusal as refusal:
                self.assertEqual("os-target-exists", refusal.payload["code"])
                refused = True
            return row["present"], met & asked[artifact], refused

        for artifact, (places, names, extensions) in COMMUNITY_FILES.items():
            with tempfile.TemporaryDirectory() as root:
                self.assertEqual((False, set(), False), read(root, artifact), artifact)
            exact = artifact == "codeowners"
            files = [name + extension for name in names for extension in extensions[:2] + extensions[-1:]]
            if not exact:
                files += [f.upper() for f in files] + [f.title() for f in files]
            for place in places:
                for file in sorted(set(files)):
                    with self.subTest(artifact=artifact, place=place, file=file), \
                            tempfile.TemporaryDirectory() as root:
                        path = pathlib.Path(root, place, file)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text("mine\n", encoding="utf-8")
                        self.assertEqual((True, asked[artifact], True), read(root, artifact))

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            result = apply(root, "pr-template", {}, dry_run=True)
            self.assertFalse(pathlib.Path(root, ".github").exists())
        self.assertFalse(result["written"])
        self.assertEqual(".github/PULL_REQUEST_TEMPLATE.md", result["target"])

    def test_the_license_is_selected_by_spdx_and_unvendored_ids_refuse(self):
        with tempfile.TemporaryDirectory() as root:
            apply(root, "license", {"spdx": "MIT", "year": "2026", "holders": "Ada"})
            self.assertIn("Copyright (c) 2026 Ada", pathlib.Path(root, "LICENSE").read_text())
            with self.assertRaises(Refusal) as caught:
                apply(root, "license", {"spdx": "GPL-3.0-only"}, dry_run=True)
        self.assertEqual("os-license-unvendored", caught.exception.payload["code"])

    def test_missing_and_undeclared_values_refuse(self):
        with tempfile.TemporaryDirectory() as root:
            for values, code in (({}, "os-var-missing"),
                                 ({"contact": "a", "extra": "b"}, "os-var-unknown")):
                with self.subTest(code=code), self.assertRaises(Refusal) as caught:
                    apply(root, "conduct", values)
                self.assertEqual(code, caught.exception.payload["code"])
            self.assertEqual([], list(pathlib.Path(root).iterdir()))

    def test_status_reads_without_writing(self):
        with tempfile.TemporaryDirectory() as root:
            status(root)
            doctor(root)
            self.assertEqual([], list(pathlib.Path(root).iterdir()))


def _git(root: str, *args: str) -> None:
    subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)


def _showcase_target(root: str) -> pathlib.Path:
    """A Flask-shaped target: Python code, an HTML template and a vendored theme larger than both."""
    target = pathlib.Path(root)
    files = {
        "LICENSE": "MIT\n",
        "README.md": "# Painel\n\n![build](https://img.shields.io/badge/build-ok-green)\n",
        "app/views.py": "def index():\n    return 'ok'\n" * 40,
        "app/templates/index.html": "<html><body>{{ x }}</body></html>\n" * 10,
        "app/static/assets/theme.js": "var theme = function () { return 1; };\n" * 400,
        "app/static/assets/theme.css": ".box { color: red; }\n" * 200,
    }
    for name, text in files.items():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_text(text, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    return target


def _showcase(root: str) -> dict:
    return {row["code"]: row for row in status(root)["advisories"]
            if row["code"] in ("os-language-skew", "os-readme-media-missing", "os-readme-visual-missing")}


class ShowcaseTest(unittest.TestCase):
    def test_a_vendored_theme_and_a_readme_without_image_are_advisories(self):
        with tempfile.TemporaryDirectory() as root:
            _showcase_target(root)
            rows = _showcase(root)
            code, payload = _cq("--root", root, "opensource", "status", "--json")
        skew = rows["os-language-skew"]
        self.assertEqual(("JavaScript", "Python"), (skew["language"], skew["honest"]))
        self.assertEqual(["app/static/"], skew["paths"])
        self.assertEqual(["app/static/** linguist-vendored"], skew["gitattributes"])
        media = rows["os-readme-media-missing"]
        self.assertEqual(("README.md", "knowledge"), (media["path"], media["owner"]))
        self.assertNotIn("command", media)  # no align writes the README
        self.assertEqual({"info"}, {skew["severity"], media["severity"]})
        self.assertNotIn("os-language-skew", {row["code"] for row in payload["findings"]})
        self.assertEqual(1 if payload["findings"] else 0, code)

    def test_the_owner_correction_clears_both_advisories(self):
        with tempfile.TemporaryDirectory() as root:
            target = _showcase_target(root)
            (target / ".gitattributes").write_text("app/static/** linguist-vendored\n", encoding="utf-8")
            with (target / "README.md").open("a", encoding="utf-8") as readme:
                readme.write("\n![Painel](.design/assets/painel.png)\n")
            _git(root, "add", "-A")
            self.assertEqual({}, _showcase(root))

    def test_no_repository_stays_silent(self):
        with tempfile.TemporaryDirectory() as root:
            target = pathlib.Path(root)
            (target / "README.md").write_text("# Lib\n", encoding="utf-8")
            (target / "lib.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual({}, _showcase(root))

    def _lib(self, root, readme):
        target = pathlib.Path(root)
        (target / "README.md").write_text(readme, encoding="utf-8")
        (target / "lib.py").write_text("x = 1\n", encoding="utf-8")
        _git(root, "init", "-q")
        _git(root, "add", "-A")

    def test_a_library_readme_without_visual_gets_the_guide(self):
        with tempfile.TemporaryDirectory() as root:
            self._lib(root, "# Lib\n\n[![CI](https://img.shields.io/x.svg)](https://x)\n")
            rows = _showcase(root)
            code, payload = _cq("--root", root, "opensource", "status", "--json")
        row = rows["os-readme-visual-missing"]
        self.assertEqual(("info", "knowledge", "README.md"), (row["severity"], row["owner"], row["path"]))
        self.assertTrue(row["guide"].endswith("opensource-align/readme-story.md"))
        self.assertNotIn("command", row)
        self.assertNotIn("os-readme-visual-missing", {r["code"] for r in payload["findings"]})
        self.assertEqual(1 if payload["findings"] else 0, code)

    def test_a_mermaid_block_or_an_image_clears_it(self):
        for text in ("# Lib\n\n```mermaid\nflowchart LR\n  a --> b\n```\n", "# Lib\n\n![Fluxo](d.png)\n"):
            with tempfile.TemporaryDirectory() as root:
                self._lib(root, text)
                self.assertEqual({}, _showcase(root))

    def test_an_interface_asks_for_the_capture_with_the_guide(self):
        with tempfile.TemporaryDirectory() as root:
            _showcase_target(root)
            rows = _showcase(root)
        self.assertNotIn("os-readme-visual-missing", rows)
        self.assertTrue(rows["os-readme-media-missing"]["guide"].endswith("readme-story.md"))


class ReadinessRouteTest(unittest.TestCase):
    def test_the_route_reports_an_unmeasured_assessment_as_inconclusive(self):
        with tempfile.TemporaryDirectory() as root:
            code, payload = _cq("--root", root, "opensource", "readiness", "--json")
            self.assertEqual([], list(pathlib.Path(root).iterdir()))
        self.assertEqual(2, code)
        self.assertFalse(payload["grantsPublication"])
        self.assertEqual({"refused"}, {row["state"] for row in payload["coverage"]})

    def test_the_human_rendering_names_what_stayed_unmeasured(self):
        with tempfile.TemporaryDirectory() as root:
            run = subprocess.run([sys.executable, str(CQ), "--root", root, "opensource", "readiness"],
                                 capture_output=True, text=True)
        self.assertEqual(2, run.returncode)
        self.assertIn("unmeasured: secrets", run.stdout)
        self.assertIn("never a publication approval", run.stdout)


if __name__ == "__main__":
    unittest.main()
