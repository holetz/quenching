"""Two retirement fixtures from the pre-refactor OKF validator script's `run_selftest`: proof
that a checker DROPPED cleanly, not partially.

Both prove a NEGATIVE — "this used to fire, and must not anymore" — which a plain absence-of-
error test cannot distinguish from "the fixture stopped exercising the code path at all". Each
fixture is therefore run against a bundle the retired behaviour used to judge, with a second
assertion that the rest of that same bundle stays clean — a fixture that drifted quiet for the
wrong reason must not pass either.

The canonical frontmatter cases (`CANONICAL_CASES`/`canonical_case_failures`) are NOT here —
they moved to `test_frontmatter.py` with the parser they prove, per that module's docstring.
"""
import os
import pathlib
import contextlib
import io
import json
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.knowledge.schema import RESERVED
from quenching.knowledge import cli as knowledge_cli
from quenching.knowledge.validate import validate_tree


def _validated(fixture: dict) -> list[tuple[str, str, str, str]]:
    with tempfile.TemporaryDirectory() as tmp:
        for relpath, text in fixture.items():
            path = os.path.join(tmp, *relpath.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            pathlib.Path(path).write_text(text, encoding="utf-8")
        return validate_tree(tmp)


_GOOD_DOC = "---\ntype: concept\ntitle: T\ndescription: %s\nresource: x\ntimestamp: 2026-10-07\n---\nbody %s\n"
_ROOT_INDEX = "---\nokf_version: 0.1\n---\n# Index\n- [a](a.md)\n"


class StrictYamlAndDocLinks(unittest.TestCase):
    def _codes(self, description, body=""):
        fixture = {"index.md": _ROOT_INDEX, "a.md": _GOOD_DOC % (description, body)}
        return {f[2] for f in _validated(fixture)}

    def test_dead_prose_link_is_a_warning(self):
        fixture = {"index.md": _ROOT_INDEX,
                   "a.md": _GOOD_DOC % ("plain", "see [x](missing.md)")}
        hits = [f for f in _validated(fixture) if f[2] == "doc-broken-link"]
        self.assertEqual([h[0] for h in hits], ["WARN"])

    def test_live_prose_link_is_clean(self):
        fixture = {"index.md": _ROOT_INDEX + "- [b](b.md)\n",
                   "a.md": _GOOD_DOC % ("plain", "see [b](b.md)"),
                   "b.md": _GOOD_DOC % ("plain", "")}
        self.assertNotIn("doc-broken-link", {f[2] for f in _validated(fixture)})

    def test_colon_space_in_plain_scalar_is_an_error(self):
        self.assertIn("frontmatter-not-yaml", self._codes("measured: yes"))

    def test_backtick_opening_is_an_error(self):
        self.assertIn("frontmatter-not-yaml", self._codes("`cq` runs it"))

    def test_quoted_value_is_clean(self):
        self.assertNotIn("frontmatter-not-yaml", self._codes('"measured: yes"'))

    def test_plain_value_is_clean(self):
        self.assertNotIn("frontmatter-not-yaml", self._codes("plain words"))


class KnowledgeCliContract(unittest.TestCase):
    def test_validate_resolves_bundle_under_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with (mock.patch.object(knowledge_cli, "_load_config", return_value={}),
                  mock.patch.object(knowledge_cli, "_project_dir", return_value=tmp),
                  mock.patch.object(knowledge_cli, "validate_tree", return_value=[]) as validate,
                  contextlib.redirect_stdout(output)):
                code = knowledge_cli.main(["--root", tmp, "validate", "--json"])

        self.assertEqual(code, 0)
        self.assertEqual(validate.call_args.args[0], os.path.join(tmp, "docs"))
        self.assertEqual(json.loads(output.getvalue()), [])

    def test_validate_accepts_root_after_the_verb(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (mock.patch.object(knowledge_cli, "_load_config", return_value={}),
                  mock.patch.object(knowledge_cli, "_project_dir", return_value=tmp),
                  mock.patch.object(knowledge_cli, "validate_tree", return_value=[]) as validate,
                  contextlib.redirect_stdout(io.StringIO())):
                code = knowledge_cli.main(["validate", "--root", tmp, "--json"])

        self.assertEqual(code, 0)
        self.assertEqual(validate.call_args.args[0], os.path.join(tmp, "docs"))

    def test_help_is_argparse_help(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(SystemExit) as raised:
                knowledge_cli.main(["--help"])

        self.assertEqual(raised.exception.code, 0)
        self.assertIn("usage: cq knowledge", output.getvalue())

    def test_doctor_is_a_read_only_molded_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "docs").mkdir()
            output = io.StringIO()
            with (mock.patch.object(knowledge_cli, "validate_tree", return_value=[]),
                  contextlib.redirect_stdout(output)):
                code = knowledge_cli.main(["doctor", "--root", tmp, "--json"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["state"], "conformant")
        self.assertEqual(payload["findings"], [])
        self.assertTrue(payload["ok"])

    def test_status_adds_density_without_turning_figures_into_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "docs").mkdir()
            output = io.StringIO()
            with (mock.patch.object(knowledge_cli, "validate_tree", return_value=[]),
                  contextlib.redirect_stdout(output)):
                code = knowledge_cli.main(["status", "--root", tmp, "--json"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["findingCodes"], {})
        self.assertIn("density", payload)
        self.assertNotIn("code", payload["density"])


# --------------------------------------------------------------------------- #
# the retired `log.md` checker — `log.md` lost its checker, never its reservation
#
# With `check_log` gone, nothing else in the pillar would notice if `log.md` also fell out of
# `RESERVED` or out of the hard gate's skip list, and the damage would not announce itself:
# every log surviving in an already-aligned bundle would quietly start reporting `missing-type`
# at ERROR and, under `hardBlock`, become unwritable. So the fixture validates a real bundle
# holding the worst log this tool ever accepted — a `type` in its frontmatter, date headings in
# ascending order, the three things the retired codes used to fire on — and demands silence
# about it.
# --------------------------------------------------------------------------- #
RETIRED_LOG_FIXTURE = {
    # Both shapes a surviving log actually takes, because they fail differently: the typed one
    # is what `log-has-type` used to catch, and the bare one falls to `missing-type` at ERROR —
    # the failure the retiring spec named — if the dispatch branch is ever brought back.
    "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n\n- [Log](log.md)\n'
                "- [Standards](standards/index.md)\n",
    "log.md": ("---\ntype: standard\n---\n\n"
               "## 2026-01-01\n\n- typed, and oldest first\n\n"
               "## 2026-07-28\n\n- newest last\n"),
    "standards/index.md": "# Standards\n\n- [Log](log.md)\n",
    "standards/log.md": "# Log\n\n- an entry under no date heading at all\n",
}


class NavRefusalsAndConfigTolerance(unittest.TestCase):
    def _nav(self, tmp, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = knowledge_cli.main(["nav", "--root", tmp, "--check", *extra])
        return code, out.getvalue(), err.getvalue()

    def test_missing_bundle_is_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = self._nav(tmp)
        self.assertEqual(code, 2)
        self.assertIn("is not a directory", err)

    def test_missing_config_is_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "docs"))
            code, out, _ = self._nav(tmp, "--json")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "nav-config-unreadable")

    def test_non_utf8_nav_config_is_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "docs"))
            pathlib.Path(tmp, "zensical.toml").write_bytes(b"\xff\xfe\x00nav = [")
            code, out, _ = self._nav(tmp, "--json")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["code"], "nav-config-unreadable")

    def test_unclosed_nav_is_a_refusal_in_check_and_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "docs"))
            pathlib.Path(tmp, "docs", "index.md").write_text("# Home\n")
            config = pathlib.Path(tmp, "zensical.toml")
            raw = b'[project]\nnav = [\n  "index.md",\n'
            config.write_bytes(raw)
            for mode in ("--check", "--write"):
                with self.subTest(mode=mode):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                        code = knowledge_cli.main(["nav", "--root", tmp, mode, "--json"])
                    self.assertEqual(code, 2)
                    self.assertEqual(json.loads(out.getvalue())["code"], "nav-unclosed")
                    self.assertEqual(config.read_bytes(), raw)

    def _validate_with_config(self, raw: bytes):
        with tempfile.TemporaryDirectory() as tmp:
            hooks = pathlib.Path(tmp, ".claude", "hooks")
            hooks.mkdir(parents=True)
            cfg = hooks / "hooks-config.json"
            cfg.write_bytes(raw)
            os.mkdir(os.path.join(tmp, "docs"))
            out, err = io.StringIO(), io.StringIO()
            with (mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": tmp}),
                  contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
                code = knowledge_cli.main(["validate", "--json", "--root", tmp, "docs"])
            return code, out.getvalue(), str(cfg)

    def _assert_refused(self, raw: bytes):
        code, out, cfg = self._validate_with_config(raw)
        self.assertEqual(code, 2)
        payload = json.loads(out)
        self.assertEqual(payload["code"], "config-unreadable")
        self.assertIn(cfg, payload["message"])

    def test_non_utf8_hooks_config_is_a_refusal(self):
        self._assert_refused(b'{"okfValidate":{"warnAsError":true},"x":"caf\xe9"}')

    def test_array_hooks_config_is_a_refusal(self):
        self._assert_refused(b'[{"okfValidate":{"warnAsError":true}}]')

    def test_null_hooks_config_is_a_refusal(self):
        self._assert_refused(b"null")

    def test_truncated_hooks_config_is_a_refusal(self):
        self._assert_refused(b'{"okfValidate":{"warnAs')

    def test_absent_okf_section_still_uses_defaults(self):
        from quenching.knowledge.config import DEFAULTS, _load_config
        with tempfile.TemporaryDirectory() as tmp:
            hooks = pathlib.Path(tmp, ".claude", "hooks")
            hooks.mkdir(parents=True)
            (hooks / "hooks-config.json").write_bytes(b"{}")
            self.assertEqual(_load_config(tmp), DEFAULTS)


class RetiredLogChecker(unittest.TestCase):
    """Prove the retirement in all three places it has to hold at once."""

    @classmethod
    def setUpClass(cls):
        cls.findings = _validated(RETIRED_LOG_FIXTURE)

    def test_a_populated_log_md_is_judged_by_nothing(self):
        judged = sorted(f"{rel}:{sev}/{code}" for sev, rel, code, msg in self.findings
                        if os.path.basename(rel) == "log.md")
        self.assertEqual(judged, [])

    def test_the_rest_of_the_fixture_is_otherwise_clean(self):
        # A drifted fixture could go silent on `log.md` for the wrong reason (e.g. the whole
        # bundle failing to parse) and still pass the assertion above — this is the control.
        rest = sorted(f"{rel}:{code}" for sev, rel, code, msg in self.findings
                      if os.path.basename(rel) != "log.md")
        self.assertEqual(rest, [])

    def test_log_md_stays_reserved_so_a_surviving_log_is_never_read_as_a_concept_doc(self):
        self.assertIn("log.md", RESERVED)


# --------------------------------------------------------------------------- #
# the retired `--listing-root` mode
#
# `plans/index.md` was retired whole, and with it the only caller of the mode that scanned a
# non-bundle tree. The mode's failure is the mirror of the log's: re-adding it is a one-line
# change nothing else complains about, and the tree it used to skip would go silently
# unjudged again. So the fixture is a tree the OLD mode validated CLEAN — a spec beside a
# plain listing — and demands the checker judge it now, because a bundle is the only thing
# this pillar validates.
# --------------------------------------------------------------------------- #
RETIRED_LISTING_ROOT_FIXTURE = {
    # The root listing carries `okf_version` because this fixture IS a bundle — that is the
    # premise the test below rests on. Without the signature the tree is just a directory, and
    # `not-an-okf-bundle` withholds the per-file verdict this test is asserting.
    "index.md": "---\nokf_version: \"0.1\"\n---\n\n# Plans\n\n- [a spec](2026-07-28-a-spec.md)\n",
    "2026-07-28-a-spec.md": ("---\nslug: a-spec\ntitle: A spec\n"
                             "verification: per-section\n---\n\n# A spec\n"),
}


class RetiredListingRootMode(unittest.TestCase):
    """Prove the mode is gone, and that retiring it did not touch the reservation."""

    def test_a_spec_shaped_file_outside_the_bundle_is_judged_not_skipped(self):
        findings = _validated(RETIRED_LISTING_ROOT_FIXTURE)
        codes = {code for sev, rel, code, msg in findings if rel == "2026-07-28-a-spec.md"}
        self.assertIn("missing-type", codes)

    def test_validate_tree_takes_no_listing_root_parameter(self):
        # The parameter is the mode; a caller cannot reach a mode the signature cannot express.
        params = validate_tree.__code__.co_varnames[:validate_tree.__code__.co_argcount]
        self.assertNotIn("listing_root", params)

    def test_index_md_stays_reserved_retiring_a_mode_is_never_unreserving_a_name(self):
        self.assertIn("index.md", RESERVED)


class OkfSignatureGate(unittest.TestCase):
    """`not-an-okf-bundle` — the gate that keeps a target repo's ordinary `docs/` from
    reporting one ERROR per file. It earns its place from the root's own name: while the root
    was dotted nobody had one by accident; `docs/` is the commonest doc folder there is."""

    PLAIN_DOCS = {
        "index.md": "# Read me\n",
        "arquitetura.md": "# Arquitetura\n\ntexto\n",
        "guias/deploy.md": "# Deploy\n\ntexto\n",
    }

    def test_a_directory_without_the_signature_is_reported_once_not_per_file(self):
        findings = _validated(self.PLAIN_DOCS)
        codes = [code for sev, rel, code, msg in findings]
        self.assertEqual(codes.count("not-an-okf-bundle"), 1)
        self.assertNotIn("missing-type", codes)
        self.assertNotIn("no-frontmatter", codes)

    def test_a_signed_bundle_is_judged_per_file_as_before(self):
        signed = dict(self.PLAIN_DOCS)
        signed["index.md"] = "---\nokf_version: \"0.1\"\n---\n\n# Read me\n"
        codes = {code for sev, rel, code, msg in _validated(signed)}
        self.assertNotIn("not-an-okf-bundle", codes)
        # A file with no frontmatter at all is `no-frontmatter`; `missing-type` is the
        # narrower verdict on frontmatter that parses but declares no `type`.
        self.assertIn("no-frontmatter", codes)

    def test_broken_root_frontmatter_still_counts_as_a_signature(self):
        # A bundle whose root listing has malformed YAML is a broken bundle, not a non-bundle;
        # answering "this is not an OKF bundle" would send the operator down the wrong path.
        broken = dict(self.PLAIN_DOCS)
        broken["index.md"] = "---\nokf_version: \"0.1\"\n\n# Read me\n"
        codes = {code for sev, rel, code, msg in _validated(broken)}
        self.assertNotIn("not-an-okf-bundle", codes)


# --------------------------------------------------------------------------- #
# `okf-legacy-*` — pre-rename layout debt (renomear-docs-para-knowledge, task 2.2)
#
# Each detector checks exactly one site; a fixture proves it fires on the old name and
# stays silent once that one site is renamed, without the other three sites in play.
# --------------------------------------------------------------------------- #
class LegacyRootDetector(unittest.TestCase):
    def test_fires_when_new_root_absent_and_old_root_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".docs"))
            findings = validate_tree(os.path.join(tmp, "docs"))
        codes = {code for sev, rel, code, msg in findings}
        self.assertEqual(codes, {"okf-legacy-root"})

    def test_no_bundle_survives_when_neither_root_exists(self):
        # Regression guard on the branch this task edited: a target with no bundle at
        # all — migrated or not — must still get the original finding, not a silent drop.
        with tempfile.TemporaryDirectory() as tmp:
            findings = validate_tree(os.path.join(tmp, "docs"))
        codes = {code for sev, rel, code, msg in findings}
        self.assertEqual(codes, {"no-bundle"})


class LegacyHomeDetector(unittest.TestCase):
    def test_fires_on_both_pre_rename_homes(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "knowledge/index.md": "# Knowledge\n",
            "reference/index.md": "# Reference\n",
        }
        findings = _validated(fixture)
        legacy = {(rel, code) for sev, rel, code, msg in findings if code == "okf-legacy-home"}
        self.assertEqual(legacy, {("knowledge/", "okf-legacy-home"), ("reference/", "okf-legacy-home")})

    def test_explanation_home_is_told_to_become_documentation(self):
        # 2026-11-04: the `explanation/` home renamed to `documentation/`. A bundle still on the
        # old name gets `okf-legacy-home` with the rename as its remedy.
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "explanation/index.md": "# Explanation\n",
        }
        legacy = [(rel, msg) for sev, rel, code, msg in _validated(fixture) if code == "okf-legacy-home"]
        self.assertEqual(len(legacy), 1)
        rel, msg = legacy[0]
        self.assertEqual(rel, "explanation/")
        self.assertIn("rename it to `documentation/`", msg)

    def test_a_flat_documentation_home_validates(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "documentation/index.md": "# Documentation\n",
        }
        codes = {code for sev, rel, code, msg in _validated(fixture)}
        self.assertFalse(codes & {"okf-legacy-home", "okf-legacy-documentation-home",
                                  "okf-legacy-doc-quadrant"})

    def test_silent_once_renamed(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "concepts/index.md": "# Concepts\n",
            "external/index.md": "# External\n",
        }
        findings = _validated(fixture)
        codes = {code for sev, rel, code, msg in findings}
        self.assertNotIn("okf-legacy-home", codes)


class LegacyDocumentationHomeDetector(unittest.TestCase):
    """`documentation/` was a wrapper home holding the four Diátaxis quadrants. Once the bundle
    root itself became the site's source that level stopped earning its keep, and the quadrants
    became homes. A target still carrying the wrapper has to be told, structurally."""

    BUNDLE = '---\nokf_version: "0.1"\n---\n\n# Bundle\n'

    def test_fires_while_the_wrapper_home_survives(self):
        fixture = {"index.md": self.BUNDLE,
                   "documentation/index.md": "# Documentation\n",
                   "documentation/how-to/index.md": "# How-to\n"}
        codes = {code for sev, rel, code, msg in _validated(fixture)}
        self.assertIn("okf-legacy-documentation-home", codes)

    def test_silent_once_dissolved(self):
        fixture = {"index.md": self.BUNDLE,
                   "how-to/index.md": "# How-to\n",
                   "tutorials/index.md": "# Tutorials\n",
                   "documentation/index.md": "# Documentation\n",
                   "project/index.md": "# Project\n"}
        codes = {code for sev, rel, code, msg in _validated(fixture)}
        self.assertNotIn("okf-legacy-documentation-home", codes)

    def test_fires_on_a_wrapper_that_still_holds_the_old_explanation_quadrant(self):
        fixture = {"index.md": self.BUNDLE,
                   "documentation/index.md": "# Documentation\n",
                   "documentation/explanation/index.md": "# Explanation\n"}
        codes = {code for sev, rel, code, msg in _validated(fixture)}
        self.assertIn("okf-legacy-documentation-home", codes)

    def test_a_canonical_concepts_home_is_never_read_as_a_quadrant(self):
        # `LEGACY_QUADRANTS` names `concepts`. Re-aiming the quadrant check at the
        # bundle root — the obvious move once the quadrants live there — would report the bundle's
        # own canonical `concepts/` home as pre-rename debt. This is the guard on that.
        fixture = {"index.md": self.BUNDLE,
                   "concepts/index.md": "# Concepts\n",
                   "documentation/index.md": "# Documentation\n"}
        codes = {code for sev, rel, code, msg in _validated(fixture)}
        self.assertNotIn("okf-legacy-doc-quadrant", codes)


class LegacyDocQuadrantDetector(unittest.TestCase):
    def test_fires_on_both_pre_rename_quadrants(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "documentation/getting-started/index.md": "# Getting started\n",
            "documentation/concepts/index.md": "# Concepts\n",
        }
        findings = _validated(fixture)
        legacy = {rel for sev, rel, code, msg in findings if code == "okf-legacy-doc-quadrant"}
        self.assertEqual(legacy, {"documentation/getting-started/", "documentation/concepts/"})

    def test_silent_once_renamed(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "documentation/tutorials/index.md": "# Tutorials\n",
            "documentation/explanation/index.md": "# Explanation\n",
        }
        findings = _validated(fixture)
        codes = {code for sev, rel, code, msg in findings}
        self.assertNotIn("okf-legacy-doc-quadrant", codes)


class LegacyGlossaryDetector(unittest.TestCase):
    def test_fires_only_on_the_nested_copy(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "glossary.md": "# Glossary\n\n- [Term](standards/term.md)\n",
            "concepts/glossary.md": "# Glossary\n",
        }
        findings = _validated(fixture)
        legacy = {rel for sev, rel, code, msg in findings if code == "okf-legacy-glossary"}
        self.assertEqual(legacy, {"concepts/glossary.md"})

    def test_silent_when_only_the_root_copy_exists(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "glossary.md": "# Glossary\n",
        }
        findings = _validated(fixture)
        codes = {code for sev, rel, code, msg in findings}
        self.assertNotIn("okf-legacy-glossary", codes)

    def test_allows_the_generated_documentation_projection(self):
        fixture = {
            "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n',
            "glossary.md": "# Glossary\n",
            "documentation/reference/glossary.md": (
                "---\ntype: documentation\ngenerated: true\n"
                "source: /docs/glossary.md\n---\n\n# Glossary\n"
            ),
        }
        findings = _validated(fixture)
        codes = {code for sev, rel, code, msg in findings}
        self.assertNotIn("okf-legacy-glossary", codes)


# --------------------------------------------------------------------------- #
# `generated-listing-missing` / `generated-listing-drift` — the GENERATED zone of
# `standards/index.md` against the docs on disk (validar-a-zona-generated-contra-o-disco)
#
# Both directions are proved, because a check with only the positive arm cannot be told apart
# from one that fires on everything. The two arms are the SAME bundle — identical file set,
# identical prose — differing only inside the zone, so the control below can assert that every
# OTHER finding is identical between them: a fixture that drifted into firing for an unrelated
# reason fails that assertion even while the positive arm still passes.
# --------------------------------------------------------------------------- #
_ZONE_MOLD = ("<!-- BEGIN GENERATED: rebuilt from disk — DO NOT edit by hand.\n"
              "     Row model per subfolder:\n"
              "       | [imports.md](code/imports.md) | <the doc's description:> |\n"
              "-->\n")

_ROWS = {
    "imports.md": "| [imports.md](code/imports.md) | {} |",
    # Written WITHOUT the closing pipe, which GFM makes optional and this bundle's own zone
    # already does. A parser that requires it drops the row and reports the doc it lists as
    # unlisted — the one false positive a membership check cannot afford.
    "exports.md": "| [exports.md](code/exports.md) | How we export",
}


def _standard(title: str, description: str) -> str:
    return f"---\ntype: standard\ntitle: {title}\ndescription: {description}\n---\n\n# {title}\n"


def _generated_fixture(listed: tuple[str, ...], imports_row: str) -> dict:
    """The same four-doc bundle every time; only the zone's rows move.

    `exports.md` is linked from `standards/code/index.md` in BOTH arms, so dropping its row
    from the zone never makes it an `index-orphan` — that is the measured case this check
    exists for (`architecture/bundle-root.md`, cited by four siblings and absent from the
    listing, with the validator green throughout).
    """
    table = "\n".join(_ROWS[name].format(imports_row) for name in listed)
    return {
        "index.md": '---\nokf_version: "0.1"\n---\n\n# Bundle\n\n- [Standards](standards/index.md)\n',
        "standards/index.md": ("# Standards\n\n## Current docs\n\n" + _ZONE_MOLD +
                               "\n### code/\n\n| Doc | Covers |\n| --- | --- |\n" + table +
                               "\n\n<!-- END GENERATED -->\n"),
        "standards/code/index.md": "# code/\n\n- [imports.md](imports.md)\n- [exports.md](exports.md)\n",
        "standards/code/imports.md": _standard("Imports", "How we import"),
        "standards/code/exports.md": _standard("Exports", "How we export"),
    }


CONFORMANT_ZONE = _generated_fixture(("imports.md", "exports.md"), "How we import")
STALE_ZONE = _generated_fixture(("imports.md",), "How we imported, once")


class GeneratedListingChecker(unittest.TestCase):
    """The zone against disk — fires on a stale copy, silent on a conformant one."""

    @classmethod
    def setUpClass(cls):
        cls.stale = _validated(STALE_ZONE)
        cls.clean = _validated(CONFORMANT_ZONE)

    @staticmethod
    def _new_codes(findings):
        return {(rel, code, msg) for sev, rel, code, msg in findings
                if code.startswith("generated-listing")}

    def test_a_doc_the_zone_does_not_link_is_reported_against_the_listing(self):
        missing = [(rel, msg) for rel, code, msg in self._new_codes(self.stale)
                   if code == "generated-listing-missing"]
        self.assertEqual(len(missing), 1, missing)
        rel, msg = missing[0]
        self.assertEqual(rel, "standards/index.md")   # the file the fix is made in
        self.assertIn("standards/code/exports.md", msg)

    def test_that_doc_is_not_an_orphan_which_is_why_index_orphan_never_saw_it(self):
        orphans = {rel for sev, rel, code, msg in self.stale if code == "index-orphan"}
        self.assertEqual(orphans, set())

    def test_a_row_whose_description_no_longer_matches_the_doc_is_reported(self):
        drift = [(rel, msg) for rel, code, msg in self._new_codes(self.stale)
                 if code == "generated-listing-drift"]
        self.assertEqual(len(drift), 1, drift)
        rel, msg = drift[0]
        self.assertEqual(rel, "standards/index.md")
        self.assertIn("standards/code/imports.md", msg)

    def test_a_conformant_zone_says_nothing(self):
        self.assertEqual(self._new_codes(self.clean), set())

    def test_the_two_arms_differ_by_the_new_codes_and_by_nothing_else(self):
        # The control. Without it the positive arm cannot distinguish "the check fired" from
        # "the stale fixture broke in some unrelated way and the check fired on the wreckage".
        def rest(findings):
            return sorted(f for f in findings if not f[2].startswith("generated-listing"))
        self.assertEqual(rest(self.stale), rest(self.clean))

    def test_the_row_mold_inside_the_opening_comment_is_never_read_as_a_row(self):
        # The mold links `code/imports.md` for real. Counted as a row, it would vouch for a doc
        # the zone does not actually list — and the drift check would compare against the mold's
        # `<the doc's description:>` slot.
        findings = _validated(_generated_fixture((), ""))
        missing = {msg for sev, rel, code, msg in findings
                   if code == "generated-listing-missing"}
        self.assertEqual(len(missing), 2, missing)
        self.assertTrue(any("standards/code/imports.md" in m for m in missing), missing)

    def test_a_loose_private_file_is_owed_no_row(self):
        # The site-source never publishes a `_`/`.`-named file (site_source.py prunes it), so a
        # row for it would point at a page that is not there. The corpus still reads it.
        fixture = dict(CONFORMANT_ZONE)
        fixture["standards/code/_rascunho.md"] = _standard("Rascunho", "rascunho privado")
        fixture["standards/code/.oculto.md"] = _standard("Oculto", "dot file")
        missing = {msg for sev, rel, code, msg in _validated(fixture)
                   if code == "generated-listing-missing"}
        self.assertEqual(missing, set())

    def test_whitespace_around_a_cell_is_not_drift(self):
        fixture = _generated_fixture(("imports.md",), "How we import   ")
        drift = {code for sev, rel, code, msg in _validated(fixture)
                 if code == "generated-listing-drift"}
        self.assertEqual(drift, set())


class SourceAndGlossaryLint(unittest.TestCase):
    ROOT = "---\nokf_version: \"0.1\"\n---\n# Root\n"

    def _doc(self, source):
        return ("---\ntype: concept\ntitle: T\ndescription: D\nresource: x\n"
                f"timestamp: 2026-01-01\nsource: {source}\n---\n# T\n")

    def _codes(self, fixture):
        return [c for _s, _r, c, _m in _validated({"index.md": self.ROOT, **fixture})]

    def test_a_source_over_forty_words_warns(self):
        self.assertIn("source-too-long", self._codes({"a.md": self._doc(" ".join(["w"] * 41))}))

    def test_a_source_of_forty_words_is_clean(self):
        self.assertNotIn("source-too-long", self._codes({"a.md": self._doc(" ".join(["w"] * 40))}))

    def test_glossary_duplicates_and_order_warn(self):
        gl = ("---\ntype: concept\ntitle: G\ndescription: D\nresource: x\ntimestamp: 2026-01-01\n---\n"
              "# G\n\n## Terms\n\n- **Beta** - b.\n- **Alpha** - a.\n- **Alpha** - a again.\n")
        codes = self._codes({"glossary.md": gl})
        self.assertIn("glossary-order", codes)
        self.assertIn("glossary-duplicate", codes)

    def test_the_documented_star_mold_warns_on_duplicates_and_order(self):
        # The skeleton, `define` and `glossary-backfill` publish `* **Term** —` and
        # `* [Term](path.md) —`; both must be read as entries.
        head = ("---\ntype: concept\ntitle: G\ndescription: D\nresource: x\ntimestamp: 2026-01-01\n---\n"
                "# G\n\n## Terms\n\n")
        for alpha in ("* **Alpha** — a.", "* [Alpha](a.md) — a."):
            with self.subTest(alpha=alpha):
                gl = head + f"* **Zeta** — z.\n{alpha}\n* **Alpha** — a again.\n"
                codes = self._codes({"glossary.md": gl})
                self.assertIn("glossary-order", codes)
                self.assertIn("glossary-duplicate", codes)

    def test_glossary_order_compares_accented_letters_by_their_base_letter(self):
        head = ("---\ntype: concept\ntitle: G\ndescription: D\nresource: x\ntimestamp: 2026-01-01\n---\n"
                "# G\n\n## Terms\n\n")
        terms = ("acao", "ação", "acaso"), ("epico", "épico", "ffmpeg"), ("indice", "índice", "job")
        for _plain, accented, following in terms:
            with self.subTest(term=accented):
                gl = head + f"- **{accented}** — a.\n- **{following}** — b.\n"
                self.assertNotIn("glossary-order", self._codes({"glossary.md": gl}))
        for plain, accented, _following in terms:
            with self.subTest(duplicate=accented):
                gl = head + f"- **{plain}** — a.\n- **{accented}** — b.\n"
                self.assertIn("glossary-duplicate", self._codes({"glossary.md": gl}))

    def test_a_long_star_entry_warns(self):
        gl = ("---\ntype: concept\ntitle: G\ndescription: D\nresource: x\ntimestamp: 2026-01-01\n---\n"
              "# G\n\n## Terms\n\n* **Alpha** — " + " ".join(["w"] * 80) + "\n")
        self.assertIn("glossary-entry-long", self._codes({"glossary.md": gl}))

    def test_a_sorted_glossary_with_a_core_block_is_clean(self):
        gl = ("---\ntype: concept\ntitle: G\ndescription: D\nresource: x\ntimestamp: 2026-01-01\n---\n"
              "# G\n\n## Core vocabulary\n\n- **Zed** - z.\n- **Alpha** - a.\n\n"
              "## Terms\n\n- **Alpha** - a.\n- **Zed** - z.\n")
        codes = self._codes({"glossary.md": gl})
        self.assertFalse([c for c in codes if c.startswith("glossary-")], codes)


class RegenerateListing(unittest.TestCase):
    """`regenerate_listing` repairs exactly what `validate` reports, and nothing else."""

    @staticmethod
    def _bundle(tmp: str, fixture: dict) -> None:
        for relpath, text in fixture.items():
            path = os.path.join(tmp, *relpath.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            pathlib.Path(path).write_text(text, encoding="utf-8")

    @staticmethod
    def _codes(tmp: str) -> set:
        return {c for _s, _r, c, _m in validate_tree(tmp) if c.startswith("generated-listing")}

    def test_stale_and_missing_rows_are_repaired_and_validate_goes_quiet(self):
        from quenching.knowledge.structure import regenerate_listing
        fixture = dict(STALE_ZONE)
        fixture["standards/code/index.md"] += "- [new.md](new.md)\n"
        fixture["standards/code/new.md"] = _standard("New", "A new doc")
        fixture["standards/fresh/new2.md"] = _standard("New2", "In a new subfolder")
        fixture["standards/code/gone.md"] = _standard("Gone", "Soon removed")
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, fixture)
            listing = os.path.join(tmp, "standards", "index.md")
            pathlib.Path(listing).write_text(
                pathlib.Path(listing).read_text(encoding="utf-8").replace(
                    "\n\n<!-- END GENERATED", "\n| [gone.md](code/gone.md) | Soon removed |\n\n<!-- END GENERATED"),
                encoding="utf-8")
            os.remove(os.path.join(tmp, "standards", "code", "gone.md"))
            self.assertTrue(self._codes(tmp))
            dry = regenerate_listing(tmp)
            self.assertTrue(dry["changed"] and not dry["written"])
            self.assertTrue(self._codes(tmp), "a dry run must not write")
            report = regenerate_listing(tmp, write=True)
            self.assertEqual(report["updated"], ["code/imports.md"])
            self.assertEqual(sorted(report["added"]), ["code/exports.md", "code/new.md", "fresh/new2.md"])
            self.assertEqual(report["removed"], ["code/gone.md"])
            self.assertEqual(self._codes(tmp), set())
            text = pathlib.Path(listing).read_text(encoding="utf-8")
            self.assertIn("### fresh/", text)
            self.assertTrue(text.startswith("# Standards\n\n## Current docs"))

    def test_second_run_is_a_no_op_and_prose_outside_the_zone_is_untouched(self):
        from quenching.knowledge.structure import regenerate_listing
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, STALE_ZONE)
            listing = os.path.join(tmp, "standards", "index.md")
            before = pathlib.Path(listing).read_text(encoding="utf-8")
            regenerate_listing(tmp, write=True)
            after = pathlib.Path(listing).read_text(encoding="utf-8")
            self.assertEqual(before.split("<!-- BEGIN")[0], after.split("<!-- BEGIN")[0])
            self.assertFalse(regenerate_listing(tmp, write=True)["changed"])

    def test_a_pipe_in_a_description_converges(self):
        from quenching.knowledge.structure import regenerate_listing
        fixture = _generated_fixture(("imports.md", "exports.md"), "How we import")
        fixture["standards/code/imports.md"] = _standard("Imports", "Read | write paths")
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, fixture)
            for _ in range(3):
                regenerate_listing(tmp, write=True)
            self.assertFalse(regenerate_listing(tmp, write=True)["changed"])
            text = pathlib.Path(tmp, "standards", "index.md").read_text(encoding="utf-8")
            self.assertEqual(text.count("[imports.md]"), 2)   # the mold comment + one row
            self.assertEqual(self._codes(tmp), set())

    def test_an_anchored_row_is_kept_not_recreated(self):
        from quenching.knowledge.structure import regenerate_listing
        fixture = _generated_fixture(("imports.md", "exports.md"), "How we import")
        fixture["standards/index.md"] = fixture["standards/index.md"].replace(
            "(code/imports.md)", "(code/imports.md#rules)")
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, fixture)
            report = regenerate_listing(tmp, write=True)
            self.assertEqual((report["removed"], report["added"]), ([], []))
            self.assertFalse(report["changed"])

    def test_an_emptied_subfolder_keeps_one_heading(self):
        from quenching.knowledge.structure import regenerate_listing
        fixture = _generated_fixture(("imports.md",), "How we import")
        fixture["standards/code/index.md"] = "# code/\n\n- [renamed.md](renamed.md)\n"
        del fixture["standards/code/exports.md"]
        del fixture["standards/code/imports.md"]
        fixture["standards/code/renamed.md"] = _standard("Renamed", "A renamed doc")
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, fixture)
            regenerate_listing(tmp, write=True)
            text = pathlib.Path(tmp, "standards", "index.md").read_text(encoding="utf-8")
            self.assertEqual(text.count("### code/"), 1)
            self.assertFalse(regenerate_listing(tmp, write=True)["changed"])
            self.assertEqual(self._codes(tmp), set())

    def test_the_listing_verb_checks_then_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, {f"docs_x/{k}": v for k, v in STALE_ZONE.items()})
            def run(*argv):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    return knowledge_cli.main(["--root", tmp, "listing", "docs_x", *argv]), out.getvalue()
            self.assertEqual(run("--check")[0], 1)
            self.assertEqual(run("--write")[0], 0)
            code, out = run("--json")
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out)["ok"])

    def test_the_listing_verb_refuses_a_bundle_with_no_zone(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, {"docs_y/standards/index.md": "# Standards\n"})
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(knowledge_cli.main(["--root", tmp, "listing", "docs_y"]), 2)


    def test_a_listing_without_a_zone_is_refused_not_invented(self):
        from quenching.knowledge.structure import regenerate_listing
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp, {"standards/index.md": "# Standards\n"})
            with self.assertRaises(ValueError):
                regenerate_listing(tmp, write=True)


if __name__ == "__main__":
    unittest.main()


class TargetRootConfiguration(unittest.TestCase):
    """The checker's settings come from the target root, whatever the cwd or the `--root` placement."""

    def _target(self, tmp, config):
        hooks = pathlib.Path(tmp, ".claude", "hooks")
        hooks.mkdir(parents=True)
        (hooks / "hooks-config.json").write_text(json.dumps(config), encoding="utf-8")
        docs = pathlib.Path(tmp, "docs")
        (docs / "external").mkdir(parents=True)
        (docs / "index.md").write_text(_ROOT_INDEX, encoding="utf-8")
        (docs / "a.md").write_text(_GOOD_DOC % ("a", "a"), encoding="utf-8")
        (docs / "external" / "bad.md").write_text("no frontmatter\n", encoding="utf-8")

    def _run(self, argv, cwd):
        out = io.StringIO()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        old = os.getcwd()
        os.chdir(cwd)
        try:
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = knowledge_cli.main(argv)
        finally:
            os.chdir(old)
        return code, out.getvalue()

    def test_ignore_globs_hold_for_every_verb_and_placement(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            self._target(tmp, {"okfValidate": {"ignoreGlobs": ["external"]}})
            for argv in (["validate", "--json", "--root", tmp],
                         ["--root", tmp, "validate", "--json"],
                         ["doctor", "--json", "--root", tmp],
                         ["--root", tmp, "doctor", "--json"],
                         ["status", "--json", "--root", tmp],
                         ["--root", tmp, "status", "--json"]):
                for cwd in (tmp, other):
                    with self.subTest(argv=argv[:3], cwd=cwd == tmp):
                        _, out = self._run(argv, cwd)
                        self.assertEqual(self._paths(out), ["a.md"])

    @staticmethod
    def _paths(out):
        data = json.loads(out)
        findings = data if isinstance(data, list) else data["findings"]
        return sorted(item["path"] for item in findings)

    def test_unrelated_findings_remain_in_doctor(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._target(tmp, {"okfValidate": {"ignoreGlobs": ["external"]}})
            pathlib.Path(tmp, "docs", "b.md").write_text("no frontmatter\n", encoding="utf-8")
            code, out = self._run(["doctor", "--json", "--root", tmp], tmp)
        self.assertEqual(code, 1)
        self.assertEqual(sorted(set(self._paths(out))), ["a.md", "b.md"])

    def test_warn_as_error_follows_the_target_not_the_cwd(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            self._target(tmp, {"okfValidate": {"warnAsError": True, "ignoreGlobs": ["external"]}})
            pathlib.Path(tmp, "docs", "w.md").write_text(
                _GOOD_DOC % ("w", "w") + "[x](nowhere.md)\n", encoding="utf-8")
            codes = {cwd: self._run(["validate", "--json", "--root", tmp], cwd)[0]
                     for cwd in (tmp, other)}
        self.assertEqual(codes[tmp], 1)
        self.assertEqual(codes[other], 1)
