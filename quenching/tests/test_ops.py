"""Focused proofs for the ops verifier's registry boundary.

Over `references/ops-align/` the tests pin structure only, per
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin: step order,
Done-when markers, the published `ops_read` calls and the band table's finding codes.
"""
from __future__ import annotations

import importlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from _surface import assert_done_when, assert_step_order, assert_tool_call, tool_calls, workflow_steps
from capture_golden import strip_messages
from quenching.common.front import (Finding as FrontFinding, CheckRegistry, build_parser,
                                    doctor as front_doctor, register_checks, resolve_root)
from quenching.ops.checks import (
    check_adhoc_root,
    check_disabled_check,
    check_no_router,
    check_orphan,
    check_registry_stale,
    check_unarmed_write,
    check_undocumented,
    check_unreadable_script,
    check_untyped_exit,
    run_checks,
)
from quenching.ops.cli import _status_payload
from quenching.ops.doctor import doctor, inspect_ops
from quenching.ops.inventory import _registry_lifecycle, build_inventory
from quenching.ops.model import EntryPoint, Inventory, Router
from quenching.ops.registry import (
    REGISTRY_END,
    REGISTRY_START,
    render_registry_document,
    write_registry,
)


HERE = pathlib.Path(__file__).resolve().parent
GOLDEN = HERE / "fixtures" / "golden" / "ops-registry-absent.json"
ALIGN_BODY = HERE.parent / "references" / "ops-align" / "align.md"
STATUS_BODY = HERE.parent / "references" / "ops-align" / "status.md"


class FrontKernel(unittest.TestCase):
    def test_finding_preserves_optional_evidence_without_empty_fields(self):
        finding = FrontFinding("pf-example", "error", "layer is empty", path="tests/unit",
                               layer="unit", band="Structural")
        self.assertEqual(finding.as_dict(), {
            "code": "pf-example", "severity": "error", "message": "layer is empty",
            "band": "Structural", "path": "tests/unit", "layer": "unit",
        })

    def test_registry_runs_declared_checks_in_order_and_rejects_duplicates(self):
        calls = []

        def first(inventory):
            calls.append("first")
            return [FrontFinding("one", "warning", inventory.value)]

        def second(inventory):
            calls.append("second")
            return [{"code": "two", "severity": "error", "message": inventory.value}]

        registry = register_checks(("first", first), ("second", second))
        self.assertEqual(registry.names, ("first", "second"))
        self.assertEqual([item["code"] if isinstance(item, dict) else item.code
                          for item in registry.run(SimpleNamespace(value="seen"))], ["one", "two"])
        self.assertEqual(calls, ["first", "second"])
        with self.assertRaises(ValueError):
            CheckRegistry((("first", first), ("first", second)))

    def test_generic_doctor_builds_one_payload_and_typed_exit(self):
        class Inventory:
            def as_dict(self):
                return {"root": "/repo", "entries": 2}

        def build(root):
            return Inventory(), {}

        registry = register_checks(("clean", lambda inventory: []))
        payload, error, code = front_doctor("/repo", build, registry,
                                            enrich=lambda inventory: {"scanned": 2})
        self.assertEqual((error, code), ({}, 0))
        self.assertEqual(payload, {"root": "/repo", "entries": 2, "scanned": 2,
                                   "findings": [], "errors": 0, "warnings": 0, "ok": True})

    def test_common_parser_has_root_json_doctor_and_status(self):
        parser = build_parser("cq example", "example front", (("doctor", "check"), "status"))
        args = parser.parse_args(["--root", "repo", "doctor", "--json"])
        self.assertEqual((args.cmd, args.root, args.json), ("doctor", "repo", True))
        self.assertEqual(resolve_root(None), str(pathlib.Path.cwd()))


def bash_commands(transcript):
    return " ".join(call for tool, call in transcript if tool == "Bash")


class AlignCleanPath(unittest.TestCase):
    def test_conformant_fixture_stops_after_two_calls_before_inventory(self):
        """The clean branch proves the probe-first stop, not just a prose substring.

        The body is a Markdown workflow rather than executable Python, so the fixture runs the
        real doctor and the assertions bind its clean result to the body's first branch. The
        transcript contains the body read and the probe; inventory is explicitly absent.
        """
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'run:main'\n", encoding="utf-8")
            (scripts / "run.py").write_text(
                "def main():\n    return 0\n\n"
                "if __name__ == '__main__':\n    raise SystemExit(main())\n",
                encoding="utf-8")
            registry = scripts / "README.md"
            registry.write_text("`run.py` — active\n", encoding="utf-8")
            inventory, inventory_error = build_inventory(str(scripts))
            self.assertEqual(inventory_error, {})
            assert inventory is not None
            registry.write_text(
                render_registry_document("`run.py` \u2014 active\n", inventory), encoding="utf-8")

            payload, err, exit_code = doctor(str(root))
            self.assertEqual(err, {})
            self.assertIsNotNone(payload)
            self.assertEqual(exit_code, 0)
            self.assertEqual(payload["findings"], [])

            # Structure: step 1 publishes the doctor probe and no inventory call; the inventory
            # call lives in step 2, after it. The clean-branch stop itself is behavior, moved to
            # evals (spec 2618 task 1.5).
            assert_step_order(self, ALIGN_BODY, 1, 2)
            assert_done_when(self, ALIGN_BODY, 1, 2)
            steps = workflow_steps(ALIGN_BODY)
            assert_tool_call(self, steps[1]["body"], "ops_read", verb="doctor",
                             contains=('root="$TARGET_ROOT"',))
            self.assertEqual(
                [], [call for call in tool_calls(steps[1]["body"], "ops_read") if "inventory" in call],
                "ops inventory is called before the inventory stage")
            assert_tool_call(self, steps[2]["body"], "ops_read", verb="inventory",
                             contains=('root="$TARGET_ROOT"',))

    def test_read_path_containing_inventory_is_not_an_inventory_call(self):
        body_path = "/work/quenching-inventory/quenching/references/ops-align/align.md"
        probe = 'cq --root "$TARGET_ROOT" ops doctor --json'
        clean = [("Read", body_path), ("Bash", probe)]
        self.assertNotIn("inventory", bash_commands(clean))
        called = clean + [("Bash", 'cq --root "$TARGET_ROOT" ops inventory --json')]
        self.assertIn("inventory", bash_commands(called))


class AlignThreeBands(unittest.TestCase):
    def test_fixture_has_one_finding_per_band_and_body_routes_each_disposition(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'run:main'\n", encoding="utf-8")
            (scripts / "run.py").write_text(
                "from pathlib import Path\n\n"
                "def verify():\n    return None\n\n"
                "ROOT = Path(__file__).resolve()\n\n"
                "def main():\n    # verify()\n    return 0\n\n"
                "if __name__ == '__main__':\n    raise SystemExit(main())\n",
                encoding="utf-8")
            registry = scripts / "README.md"
            registry.write_text("`run.py` — active\n", encoding="utf-8")

            payload, err, exit_code = doctor(str(root))
            self.assertEqual(err, {})
            self.assertIsNotNone(payload)
            self.assertEqual(exit_code, 1)
            self.assertEqual(
                {finding["code"] for finding in payload["findings"]},
                {"op-registry-stale", "op-adhoc-root", "op-disabled-check"},
            )
            self.assertEqual(len(payload["findings"]), 3)

            # Structure: step 3's band table puts each code the fixture trips in exactly one band
            # row, the bands in order, and the gate (4) and the apply (5) follow it. What the gate
            # asks and what the apply refuses is behavior, moved to evals (spec 2618 task 1.5).
            assert_step_order(self, ALIGN_BODY, 3, 4, 5, 6)
            assert_done_when(self, ALIGN_BODY, 3, 4, 5, 6)
            classification = workflow_steps(ALIGN_BODY)[3]["body"]
            bands = ("Mechanical", "Structural", "Judgement")
            rows = {band: next(line for line in classification.splitlines()
                               if line.startswith(f"| {band} |")) for band in bands}
            positions = [classification.index(rows[band]) for band in bands]
            self.assertEqual(sorted(positions), positions)
            for finding in payload["findings"]:
                owners = [band for band in bands if f"`{finding['code']}`" in rows[band]]
                self.assertEqual(1, len(owners), finding["code"])


class StatusReadOnly(unittest.TestCase):
    def test_status_reports_all_bands_without_dirtying_a_git_target(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'run:main'\n", encoding="utf-8")
            (scripts / "run.py").write_text(
                "from pathlib import Path\n\n"
                "def verify():\n    return None\n\n"
                "ROOT = Path(__file__).resolve()\n\n"
                "def main():\n    # verify()\n    return 0\n\n"
                "if __name__ == '__main__':\n    raise SystemExit(main())\n",
                encoding="utf-8")
            (scripts / "README.md").write_text(
                "<!-- quenching-ops-registry-sha256 " + "0" * 64 + " -->\n"
                "`run.py` — active\n",
                encoding="utf-8")

            subprocess.run(["git", "init", "-q", str(root)], check=True,
                           capture_output=True, text=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(root), "-c", "user.name=ops-fixture",
                 "-c", "user.email=ops-fixture@example.invalid", "commit", "-qm", "fixture"],
                check=True,
                capture_output=True,
                text=True,
            )
            before = subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout

            result = subprocess.run(
                [sys.executable, str(HERE.parent / "assets" / "bin" / "cq"),
                 "--root", str(root), "ops", "status", "--json"],
                cwd=HERE.parent,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            status = json.loads(result.stdout)
            self.assertEqual(set(status["findings"]),
                             {"op-registry-stale", "op-adhoc-root", "op-disabled-check"})
            self.assertEqual(sum(status["findings"].values()), 3)

            after = subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertEqual(before, "")
            self.assertEqual(after, "")

            # Structure: the flow reads through `ops_read(verb="status")` and publishes no write
            # call. The read-only promise is covered by the clean `git status` above.
            body = STATUS_BODY.read_text(encoding="utf-8")
            assert_tool_call(self, body, "ops_read", verb="status", contains=('root="$TARGET_ROOT"',))
            self.assertEqual([], tool_calls(body, "ops_write"))
            self.assertNotIn("registry --write", body)


class RegistryStale(unittest.TestCase):
    def _inventory(self, root: pathlib.Path) -> Inventory:
        return Inventory(
            str(root),
            Router("pyproject.toml", "python-console-script", True),
            (EntryPoint("run.py", "run", "/run", "Run the job.", lifecycle="active"),),
        )

    def _write_source(self, root: pathlib.Path) -> None:
        (root / "run.py").write_text(
            '"""Run the job."""\n\n'
            "def main():\n    return 0\n",
            encoding="utf-8",
        )

    def test_registry_write_is_idempotent(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            self._write_source(root)
            path = root / "registry.md"
            inventory = self._inventory(root)
            self.assertTrue(write_registry(path, inventory))
            first = path.read_text(encoding="utf-8")
            self.assertFalse(write_registry(path, inventory))
            self.assertEqual(path.read_text(encoding="utf-8"), first)

    def test_registry_write_preserves_authored_prose_outside_generated_zone(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            self._write_source(root)
            prefix = "# Hand-written registry notes\n\n| `manual.py` | not generated |\n"
            suffix = "\n## Notes\nKeep this paragraph.\n"
            old_zone = f"{REGISTRY_START}\nold rows\n{REGISTRY_END}"
            path = root / "registry.md"
            path.write_text(prefix + old_zone + suffix, encoding="utf-8")

            write_registry(path, self._inventory(root))
            updated = path.read_text(encoding="utf-8")
            start = updated.index(REGISTRY_START)
            end = updated.index(REGISTRY_END) + len(REGISTRY_END)
            self.assertEqual(updated[:start], prefix)
            self.assertEqual(updated[end:], suffix)

    def _lifecycle_of(self, text):
        with tempfile.TemporaryDirectory() as raw:
            path = pathlib.Path(raw) / "registry.md"
            path.write_text(text, encoding="utf-8")
            return _registry_lifecycle(raw, str(path))

    def test_archived_with_reason_is_read_in_cell_and_declaration(self):
        table = (
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n"
            "| `prune.py` | Prune | archived (2026-08-30, replaced by run) |\n"
            "| `run.py` | Run | active - main job |\n"
        )
        self.assertEqual(self._lifecycle_of(table), {"prune.py": "archived", "run.py": "active"})
        declared = (
            "`prune.py` \u2014 archived (2026-08-30, replaced by run)\n"
            "- `run.py` \u2014 active\n"
            "* `old.sh` \u2014 archived: superseded\n"
        )
        self.assertEqual(
            self._lifecycle_of(declared),
            {"prune.py": "archived", "run.py": "active", "old.sh": "archived"},
        )

    def test_state_word_followed_by_prose_is_not_a_lifecycle(self):
        table = (
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n"
            "| `run.py` | Run | active sessions |\n"
        )
        self.assertEqual(self._lifecycle_of(table), {"run.py": "active"})
        self.assertEqual(self._lifecycle_of("`run.py` \u2014 active sessions\n"), {})

    def test_styled_and_cased_forms_are_read(self):
        cases = {
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n| `run.py` | R | `active` |\n": {"run.py": "active"},
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n| `a.py` | R | archived 2026-08-30 |\n": {"a.py": "archived"},
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n| `a.py` | R | archived since 2026-08-30 |\n": {"a.py": "archived"},
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n| `a.py` | R | **archived** |\n": {"a.py": "archived"},
            "| Purpose | Entry | Lifecycle |\n| --- | --- | --- |\n| R | `a.py` | Active |\n": {"a.py": "active"},
            "`old.py` \u2014 Archived (2026-08-30)\n": {"old.py": "archived"},
            "- `run.py` \u2014 Active\n": {"run.py": "active"},
            "- `run.py` \u2014 `active`\n": {"run.py": "active"},
            "`a.py` \u2014 **archived** 2026-08-30\n": {"a.py": "archived"},
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self._lifecycle_of(text), expected)

    def test_column_index_does_not_leak_into_a_headerless_table(self):
        text = (
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n"
            "| `a.py` | A | active |\n\n"
            "| `b.py` | B | archived |\n"
        )
        self.assertEqual(self._lifecycle_of(text), {"a.py": "active"})

    def test_purpose_word_does_not_invent_a_lifecycle(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "prune.py").write_text("def main():\n    return 0\n", encoding="utf-8")
            inventory = Inventory(
                str(root),
                Router("pyproject.toml", "python-console-script", True),
                (EntryPoint("prune.py", "prune", "/prune", "Delete active sessions"),),
            )
            path = root / "registry.md"
            write_registry(path, inventory)
            self.assertEqual(_registry_lifecycle(str(root), str(path)), {})
            self.assertFalse(write_registry(path, inventory))

    def test_write_then_check_with_active_in_purpose_is_not_stale(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude").mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nprune = 'prune:main'\n", encoding="utf-8"
            )
            (scripts / "prune.py").write_text(
                '"""Delete active sessions."""\n\n'
                "def main():\n"
                "    return 0\n",
                encoding="utf-8",
            )
            registry_path = scripts / "README.md"
            first, err = build_inventory(str(root))
            self.assertEqual(err, {})
            assert first is not None
            write_registry(registry_path, first)
            self.assertIn("Delete active sessions.", registry_path.read_text(encoding="utf-8"))
            second, err = build_inventory(str(root))
            self.assertEqual(err, {})
            assert second is not None
            self.assertFalse(write_registry(registry_path, second))
            self.assertEqual(check_registry_stale(second), [])

    def test_leading_dot_of_hidden_directory_is_preserved(self):
        table = (
            "| Entry | Purpose | Lifecycle |\n| --- | --- | --- |\n"
            "| `.github/scripts/old.sh` | Old | archived |\n"
            "| `./tools/x.py` | X | archived |\n"
        )
        self.assertEqual(self._lifecycle_of(table),
                         {".github/scripts/old.sh": "archived", "tools/x.py": "archived"})

    def test_lifecycle_is_read_from_its_column_only(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            path = root / "registry.md"
            path.write_text(
                "| Entry point | Purpose | Invocation | Lifecycle | Writes | Flags |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| `a.py` | Keep active and archived | `/a` | archived | no | — |\n"
                "| `b.py` | Plain | `/b` | active | no | — |\n",
                encoding="utf-8",
            )
            self.assertEqual(_registry_lifecycle(str(root), str(path)),
                             {"a.py": "archived", "b.py": "active"})

    def test_generated_zone_is_never_read_as_a_declaration(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            path = root / "registry.md"
            inventory = Inventory(
                str(root),
                Router("pyproject.toml", "python-console-script", True),
                (EntryPoint("run.py", "run", "/run", "Run", lifecycle="active"),),
            )
            write_registry(path, inventory)
            self.assertIn("| active |", path.read_text(encoding="utf-8"))
            self.assertEqual(_registry_lifecycle(str(root), str(path)), {})
            path.write_text("`run.py` \u2014 archived\n\n" + path.read_text(encoding="utf-8"),
                            encoding="utf-8")
            self.assertEqual(_registry_lifecycle(str(root), str(path)), {"run.py": "archived"})

    def test_stale_check_delegates_to_registry_generator(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            source = "def main():\n    return 0\n"
            (root / "run.py").write_text(source, encoding="utf-8")
            inventory = Inventory(
                str(root),
                Router("pyproject.toml", "python-console-script", True),
                (EntryPoint("run.py", "run", "/run", "", lifecycle="active"),),
            )
            registry = "`run.py` — active\n"
            (root / "registry.md").write_text(registry, encoding="utf-8")
            with mock.patch("quenching.ops.registry.render_registry_document",
                            return_value="different") as generator:
                findings = check_registry_stale(inventory)
            generator.assert_called_once_with(registry, inventory)
            self.assertEqual([finding.code for finding in findings], ["op-registry-stale"])

    def test_absent_registry_is_silent_until_a_generator_can_create_one(self):
        expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "run.py").write_text(
                "def main():\n    return 0\n\n"
                "if __name__ == '__main__':\n    raise SystemExit(main())\n",
                encoding="utf-8",
            )
            inventory = Inventory(
                str(root),
                Router("../pyproject.toml", "python-console-script", False),
                (EntryPoint("run.py", "run", "/run", "", language="python"),),
            )
            self.assertFalse((root / "registry.md").exists())
            self.assertEqual(check_registry_stale(inventory), expected["findings"])


class MintedEntryPoints(unittest.TestCase):
    def _doctor_minted_source(self, source: str) -> dict:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude").mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'run:main'\n", encoding="utf-8"
            )
            (scripts / "run.py").write_text(source, encoding="utf-8")
            # The lifecycle is authored before the generator owns the rest of the document.
            (scripts / "README.md").write_text("`run.py` — active\n", encoding="utf-8")

            inventory, inventory_err = build_inventory(str(root))
            self.assertEqual(inventory_err, {})
            assert inventory is not None
            self.assertTrue(write_registry(scripts / "README.md", inventory))

            payload, err, exit_code = doctor(str(root))
            self.assertEqual(err, {})
            self.assertEqual(exit_code, 0)
            assert payload is not None
            self.assertEqual(payload["findings"], [])
            return payload

    def test_mold_without_external_write_is_conformant(self):
        payload = self._doctor_minted_source(
            "from __future__ import annotations\n"
            "import argparse\n"
            "import json\n"
            "import sys\n"
            "from pathlib import Path\n"
            "from bootstrap import add_common_arguments, repository_root\n\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser(description='Run the operation',\n"
            "                                 epilog='Example: run --json')\n"
            "    add_common_arguments(parser)\n"
            "    parser.add_argument('--json', action='store_true')\n"
            "    return parser\n\n"
            "def run(args: argparse.Namespace, root: Path) -> tuple[dict, list[str], int]:\n"
            "    return {'root': str(root)}, [], 0\n\n"
            "def main() -> int:\n"
            "    args = build_parser().parse_args()\n"
            "    data, diagnostics, exit_code = run(args, repository_root())\n"
            "    if args.json:\n"
            "        print(json.dumps(data))\n"
            "    else:\n"
            "        print(data)\n"
            "    for message in diagnostics:\n"
            "        print(message, file=sys.stderr)\n"
            "    return int(exit_code)\n\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main())\n"
        )
        self.assertEqual(payload["entryPoints"][0]["writesOutsideRepo"], False)

    def test_mold_with_external_write_is_conformant_when_armed(self):
        payload = self._doctor_minted_source(
            "from __future__ import annotations\n"
            "import argparse\n"
            "from pathlib import Path\n"
            "from bootstrap import add_common_arguments, repository_root\n"
            "from external_client import client\n\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser(description='Publish the operation',\n"
            "                                 epilog='Example: run --json')\n"
            "    add_common_arguments(parser)\n"
            "    parser.add_argument('--json', action='store_true')\n"
            "    parser.add_argument('--apply', action='store_true')\n"
            "    return parser\n\n"
            "def run(args: argparse.Namespace, root: Path) -> tuple[dict, list[str], int]:\n"
            "    if not args.apply:\n"
            "        return {'preview': True}, ['pass --apply to publish'], 0\n"
            "    client.write({'root': str(root)})\n"
            "    return {'preview': False}, [], 0\n\n"
            "def main() -> int:\n"
            "    args = build_parser().parse_args()\n"
            "    data, diagnostics, exit_code = run(args, repository_root())\n"
            "    print(data)\n"
            "    for message in diagnostics:\n"
            "        print(message, file=__import__('sys').stderr)\n"
            "    return int(exit_code)\n\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main())\n"
        )
        self.assertEqual(payload["entryPoints"][0]["writesOutsideRepo"], True)

    def test_mint_boundary_refuses_without_a_declared_router(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            (root / "scripts").mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts"}}), encoding="utf-8"
            )

            payload, err, exit_code = doctor(str(root))
            self.assertIsNone(payload)
            self.assertEqual(exit_code, 2)
            self.assertEqual(err["code"], "op-config-missing")
            self.assertEqual(err["missing"], ["router"])
            self.assertIn("`router`", err["message"])


class UnarmedWrite(unittest.TestCase):
    def _found(self, *sources: str) -> list[tuple[str, str | None]]:
        with tempfile.TemporaryDirectory() as raw:
            entries = []
            for index, source in enumerate(sources):
                name = f"run{index}.py"
                (pathlib.Path(raw) / name).write_text("import requests\n" + source, encoding="utf-8")
                entries.append(EntryPoint(name, name[:-3], name, "", language="python"))
            inventory = Inventory(raw, Router("pyproject.toml", "python-console-script", True),
                                  tuple(entries))
            return [(item.severity, item.path) for item in check_unarmed_write(inventory)]

    def test_a_flag_the_script_leaves_without_arms_it_whatever_its_name(self):
        head = ("import argparse\np = argparse.ArgumentParser()\n"
                "p.add_argument('--go-now', action='store_true')\nargs = p.parse_args()\n")
        for leave in ("return 0", "raise SystemExit(0)", "sys.exit(0)"):
            with self.subTest(leave):
                self.assertEqual([], self._found(
                    head + f"def main():\n    if not args.go_now:\n        {leave}\n"
                    "    requests.write(1)\n"))
        self.assertEqual([("error", "run0.py")], self._found(
            head + "if args.go_now:\n    pass\nrequests.write(1)\n"))

    _GUARDED = ("import argparse\np = argparse.ArgumentParser()\n"
                "p.add_argument('--go', action='store_true')\n"
                "p.add_argument('--verbose', action='store_true')\nargs = p.parse_args()\n")

    def test_a_process_name_taken_from_os_is_never_silent(self):
        self.assertEqual([("warning", None)], self._found(
            self._GUARDED + "from os import system\nd = {}\nd.update({})\nsystem('tool rm')\n"))

    def test_an_asyncio_process_is_never_silent(self):
        self.assertEqual([("warning", None)], self._found(
            self._GUARDED + "import asyncio\nd = {}\nd.update({})\n"
            "async def main():\n    await asyncio.create_subprocess_exec('tool', 'rm')\n"))

    def test_only_a_write_the_guard_clearly_covers_is_silent(self):
        guard = "if not args.go:\n    raise SystemExit(0)\n"
        main = "def main():\n    if not args.go:\n        return\n"
        push = "def push():\n    client.delete('u')\n"
        for source in (guard + "client.delete('u')\n", main + "    client.delete('u')\n",
                       push + guard + "push()\n", push + main + "    push()\nmain()\n",
                       "import sys\nsys.path.insert(0, 'x')\n" + guard):
            with self.subTest(source):
                self.assertEqual([], self._found(self._GUARDED + source))
        for source in ("client.delete('u')\n" + guard,
                       "def main():\n    client.delete('u')\n    if not args.go:\n        return\n",
                       main + "client.delete('u')\n",
                       "if not args.go:\n    client.delete('u')\n    raise SystemExit(0)\n",
                       push + "push()\n" + guard,
                       push + main + "    push()\npush()\n",
                       main + push,
                       "def main():\n    if args.verbose:\n        if not args.go:\n"
                       "            return\n    client.delete('u')\n",
                       "def main(rows):\n    for row in rows:\n        if not args.go:\n"
                       "            return\n    client.delete('u')\n"):
            with self.subTest(source):
                self.assertEqual([("warning", None)], self._found(self._GUARDED + source))

    def test_a_local_name_of_one_function_says_nothing_of_another(self):
        self.assertEqual([("error", "run0.py")], self._found(
            "def count():\n    client = []\n    return client\n"
            "def drop(client):\n    client.delete('u')\n"))

    def test_a_write_that_stays_in_the_script_is_silent(self):
        for source in ("import sys\nsys.path.insert(0, 'x')\n", "seen = set()\nseen.update([1])\n",
                       "a.setdefault('k', set()).update([1])\n",
                       "with open('out', 'w') as handle:\n    handle.write('x')\n",
                       "class H:\n    def do(self):\n        self.wfile.write(b'x')\n",
                       "proc.stdin.write('x')\n"):
            with self.subTest(source):
                self.assertEqual([], self._found(source))

    def test_a_write_through_a_remote_receiver_is_one_error_per_file(self):
        for source in ("volume.write_bytes(b'x')\n", "c = WorkspaceClient()\nc.delete('x')\n",
                       "with open('/Volumes/a/b', 'w') as handle:\n    handle.write('x')\n",
                       "with open(volume_path, 'w') as handle:\n    handle.write('x')\n"):
            with self.subTest(source):
                self.assertEqual([("error", "run0.py")], self._found(source))

    def test_what_cannot_be_told_and_what_starts_a_process_are_one_warning(self):
        found = self._found("target.write_text('x')\n",
                            "import subprocess\nsubprocess.run(['tool', 'push'])\n",
                            "import subprocess\nimport sys\nsys.path.insert(0, 'x')\n"
                            "subprocess.check_call(cli)\n",
                            "from subprocess import check_output\nx = set()\nx.update([check_output(c)])\n")
        self.assertEqual([("warning", None)], found)


class GoldenPayloads(unittest.TestCase):
    def test_doctor_and_status_match_the_frozen_inventory_shape(self):
        doctor_expected = json.loads(
            (HERE / "fixtures" / "golden" / "ops-doctor.json").read_text(encoding="utf-8"))
        status_expected = json.loads(
            (HERE / "fixtures" / "golden" / "ops-status.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            scripts = root / "scripts" / "pkg"
            scripts.mkdir(parents=True)
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'pkg.run:main'\n", encoding="utf-8")
            (scripts / "run.py").write_text(
                '"""Run a job."""\nimport argparse\n'
                'parser = argparse.ArgumentParser()\nparser.add_argument("--json")\n',
                encoding="utf-8")
            (scripts / "deploy.sh").write_text("#!/bin/sh\n", encoding="utf-8")

            payload, err = inspect_ops(str(root / "scripts"))
            self.assertEqual(err, {})
            assert payload is not None
            payload["root"] = "<OPS_ROOT>"
            self.assertEqual(strip_messages(payload), strip_messages(doctor_expected))
            self.assertEqual(strip_messages(_status_payload(payload)),
                             strip_messages(status_expected))


class FindingFixtures(unittest.TestCase):
    def _inventory(self, source: str, *, lifecycle: str | None = "active",
                   router: Router | None = None, registry: str | None = None) -> Inventory:
        root = pathlib.Path(self.raw.name)
        (root / "run.py").write_text(source, encoding="utf-8")
        if registry is not None:
            (root / "registry.md").write_text(registry, encoding="utf-8")
        return Inventory(
            str(root),
            router or Router("pyproject.toml", "python-console-script", True),
            (EntryPoint("run.py", "run", "/run", "", lifecycle=lifecycle),),
        )

    def setUp(self):
        self.raw = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.raw.cleanup()

    def test_one_minimal_fixture_trips_each_code(self):
        cases = (
            ("op-undocumented", check_undocumented,
             "def main():\n    return 0\n", "active", None, ""),
            ("op-registry-stale", check_registry_stale,
             "def main():\n    return 0\n", "active", None,
             "<!-- quenching-ops-registry-sha256 " + "0" * 64 + " -->\n`run.py`\n"),
            ("op-adhoc-root", check_adhoc_root,
             "from pathlib import Path\nROOT = Path(__file__).resolve()\n", "active", None, None),
            ("op-untyped-exit", check_untyped_exit,
             "def main():\n    return 0\n\n"
             "if __name__ == '__main__':\n    main()\n", "active", None, None),
            ("op-unarmed-write", check_unarmed_write,
             "import requests\nrequests.write('payload')\n", "active", None, None),
            ("op-disabled-check", check_disabled_check,
             "def main():\n    # verify()\n    return 0\n", "active", None, None),
            ("op-orphan", check_orphan,
             "def main():\n    return 0\n", None, None, None),
            ("op-no-router", check_no_router,
             "def main():\n    return 0\n", "active",
             Router("pyproject.toml", "python-console-script", False), None),
        )
        for code, check, source, lifecycle, router, registry in cases:
            with self.subTest(code=code):
                inventory = self._inventory(source, lifecycle=lifecycle,
                                            router=router, registry=registry)
                self.assertEqual([finding.code for finding in check(inventory)], [code])

    def test_a_conformant_fixture_is_silent_for_all_nine_checks(self):
        source = (
            "from argparse import ArgumentParser\n"
            "def main():\n"
            "    parser = ArgumentParser()\n"
            "    parser.add_argument('--write')\n"
            "    return 0\n\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main())\n"
        )
        inventory = self._inventory(source)
        registry = render_registry_document("", inventory)
        inventory = self._inventory(source, registry=registry)
        self.assertEqual(run_checks(inventory), [])

    def test_each_finding_fixture_stops_after_its_minimal_mutation(self):
        cases = (
            (check_undocumented,
             "def main():\n    return 0\n",
             lambda inv: self._inventory(
                 "def main():\n    return 0\n", registry="`run.py` — active\n")),
            (check_adhoc_root,
             "from pathlib import Path\nROOT = Path(__file__).resolve()\n",
             lambda inv: self._inventory("ROOT = 'configured'\n")),
            (check_untyped_exit,
             "def main():\n    return 0\n\nif __name__ == '__main__':\n    main()\n",
             lambda inv: self._inventory(
                 "def main():\n    return 0\n\n"
                 "if __name__ == '__main__':\n    raise SystemExit(main())\n")),
            (check_unarmed_write,
             "import requests\nrequests.write('payload')\n",
             lambda inv: self._inventory(
                 "import requests\nfrom argparse import ArgumentParser\n"
                 "parser = ArgumentParser()\nparser.add_argument('--write')\n"
                 "requests.write('payload')\n")),
            (check_disabled_check,
             "def main():\n    # verify()\n    return 0\n",
             lambda inv: self._inventory(
                 "def verify():\n    return None\n\n"
                 "def main():\n    verify()\n    return 0\n")),
            (check_orphan,
             "def main():\n    return 0\n", lambda inv: self._inventory(
                 "def main():\n    return 0\n", lifecycle="active")),
        )
        for check, source, corrected in cases:
            with self.subTest(check=check.__name__):
                broken = self._inventory(source, lifecycle=None if check is check_orphan else "active")
                self.assertEqual(len(check(broken)), 1)
                fixed = corrected(broken)
                self.assertEqual(check(fixed), [])

        stale = self._inventory(
            "def main():\n    return 0\n",
            registry="<!-- quenching-ops-registry-sha256 " + "0" * 64 + " -->\n`run.py`\n",
        )
        self.assertEqual([finding.code for finding in check_registry_stale(stale)],
                         ["op-registry-stale"])
        good_registry = render_registry_document("", stale)
        corrected = self._inventory("def main():\n    return 0\n", registry=good_registry)
        self.assertEqual(check_registry_stale(corrected), [])

        no_router = self._inventory(
            "def main():\n    return 0\n",
            router=Router("pyproject.toml", "python-console-script", False),
        )
        self.assertEqual([finding.code for finding in check_no_router(no_router)],
                         ["op-no-router"])
        good_router = self._inventory(
            "def main():\n    return 0\n",
            router=Router("pyproject.toml", "python-console-script", True),
        )
        self.assertEqual(check_no_router(good_router), [])

    def test_a_module_function_annotated_int_is_a_typed_exit(self):
        guard = "if __name__ == '__main__':\n    raise SystemExit(run())\n"
        typed = "def run() -> int:\n    return 0\n\n"
        silent = {
            "typed": typed + guard,
            "after another call": "def z(other):\n    local = print(end=other)\n\n" + typed + guard,
            "local elsewhere": typed + "def y():\n    run = 1\n" + guard,
            "parameter elsewhere": typed + "def z(run):\n    pass\n" + guard,
            "method elsewhere": "class Box:\n    def run(self):\n        pass\n" + typed + guard,
            "imported": "from tool import run\n" + guard,
            "method": "class Box:\n    def run(self) -> int:\n        return 0\n" + guard,
            "attribute": typed + guard.replace("run()", "box.run()"),
            "rebound": typed + "run = print\n" + guard,
            "rebound in guard": typed + guard.replace("    raise", "    run = print\n    raise"),
            "shadowed by import": typed + "from tool import run\n" + guard,
            "star import": typed + "from tool import *\n" + guard,
            "global": typed + "def swap():\n    global run\n    run = print\n" + guard,
            "int rebound": "int = str\n" + typed + guard,
            "decorated": "@wrap\n" + typed + guard,
            "conditional": "if True:\n    def run() -> int:\n        return 0\n" + guard,
            "defined after": guard + typed,
            "in a default": typed + "def z(a=(run := print)):\n    pass\n" + guard,
            "quoted annotation": typed.replace("-> int", "-> 'int'") + guard,
            "never returns": typed.replace("-> int", "-> NoReturn") + guard,
            "unannotated but rebound": "def run():\n    return 0\nrun = make()\n" + guard,
        }
        flagged = {
            "unannotated": "def run():\n    return 0\n" + guard,
            "optional": "def run() -> int | None:\n    return 0\n" + guard,
            "other type": "def run() -> str:\n    return ''\n" + guard,
            "redefined": typed + "def run():\n    return None\n" + guard,
            "async": "async " + typed + guard,
            "local of the same name": "def run():\n    return 0\ndef y():\n    run = 1\n" + guard,
        }
        for name, source in silent.items():
            with self.subTest(name):
                self.assertEqual(check_untyped_exit(self._inventory(source)), [])
        for name, source in flagged.items():
            with self.subTest(name):
                self.assertEqual([f.code for f in check_untyped_exit(self._inventory(source))],
                                 ["op-untyped-exit"])

    def test_a_bare_exit_call_in_the_guard_is_judged(self):
        guard = "import sys\nif __name__ == '__main__':\n    "
        typed = "def run() -> int:\n    return 0\n\n"
        untyped = "def run():\n    return 0\n\n"
        for call in ("sys.exit('error')", "exit('error')", "SystemExit('error')", "sys.exit(run())"):
            with self.subTest(call):
                source = untyped + guard + call
                self.assertEqual([f.code for f in check_untyped_exit(self._inventory(source))],
                                 ["op-untyped-exit"])
        for call in ("sys.exit(main())", "sys.exit(0)", "sys.exit()", "sys.exit(run())",
                     "parser.exit('error')"):
            with self.subTest(call):
                self.assertEqual(check_untyped_exit(self._inventory(typed + guard + call)), [])

    def test_an_exit_value_is_accused_only_when_the_file_shows_it_wrong(self):
        head = ("import sys, subprocess\nfrom tool import cli, EXIT_OK\n"
                "def run() -> int:\n    return 0\n\nif __name__ == '__main__':\n    ")
        kept = ("1 if bad else 0", "None", "EXIT_OK", "cli()", "-1", "int(x)", "code or 0",
                "subprocess.call(['a'])", "run() if bad else None", "cli() or 0", "x and 2", "'' or 0",
                "0 and 'never'", "7 // 2")
        wrong = ("'error'", "b'error'", "f'bad {x}'", "'bad: ' + x", "'bad %s' % x",
                 "'bad {}'.format(x)", "str(x)", "True", "not ok", "a == b", "1.5", "-1.5",
                 "[1]", "0 if ok else 'error'", "'error' if bad else 0",
                 "failed and 'checks failed'", "ok or False", "a == b or 1", "3 / 2")
        for value in (*kept, *wrong):
            sources = (head + f"rc = run()\n    {call}({value})" for call in
                       ("sys.exit", "exit", "raise SystemExit", "SystemExit"))
            for source in sources:
                with self.subTest(source.splitlines()[-1]):
                    self.assertEqual([f.code for f in check_untyped_exit(self._inventory(source))],
                                     ["op-untyped-exit"] if value in wrong else [])
        self.assertEqual(check_untyped_exit(self._inventory(head + "rc = run(); sys.exit(rc)")), [])

    def test_a_bom_changes_no_finding(self):
        source = (
            b"import requests\n"
            b"def main():\n"
            b"    requests.write('payload')\n\n"
            b"if __name__ == '__main__':\n"
            b"    main()\n"
        )
        script = pathlib.Path(self.raw.name) / "run.py"
        inventory = self._inventory("")
        found = []
        for prefix in (b"", b"\xef\xbb\xbf"):
            script.write_bytes(prefix + source)
            found.append(sorted(finding.code for finding in run_checks(inventory)))
        self.assertEqual(found[0], found[1])
        self.assertIn("op-unarmed-write", found[1])
        self.assertIn("op-untyped-exit", found[1])

    def test_a_script_python_cannot_load_is_named(self):
        script = pathlib.Path(self.raw.name) / "run.py"
        inventory = self._inventory("")
        for name, content in (("syntax", b"def (:\n"), ("encoding", b"X = '\xff'\n"),
                              ("cookie", b"# -*- coding: nope -*-\n"), ("nul", b"X = 1\0\n")):
            with self.subTest(name):
                script.write_bytes(content)
                self.assertEqual([(f.code, f.path) for f in check_unreadable_script(inventory)],
                                 [("op-unreadable-script", "run.py")])
        script.write_bytes(b"# -*- coding: latin-1 -*-\nX = '\xff'\n")
        self.assertEqual(check_unreadable_script(inventory), [])

    def test_doctor_never_imports_or_executes_target_code(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            scripts = root / "scripts"
            scripts.mkdir()
            (root / ".claude" / "quenching.json").write_text(
                json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
                encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[project.scripts]\nrun = 'run:main'\n", encoding="utf-8")
            (scripts / "run.py").write_text(
                "import importlib\nimport subprocess\n"
                "def main():\n    subprocess.run(['dangerous'])\n    return 0\n",
                encoding="utf-8")
            with mock.patch.object(importlib, "import_module", side_effect=AssertionError("imported")), \
                    mock.patch.object(subprocess, "run", side_effect=AssertionError("executed")):
                payload, err, code = doctor(str(scripts))
            self.assertEqual(err, {})
            self.assertIsNotNone(payload)
            self.assertEqual(code, 1)


class MalformedRegistry(unittest.TestCase):
    """A registry the generator cannot read is a typed refusal or a finding, never a traceback."""

    def _target(self, readme: bytes) -> pathlib.Path:
        root = pathlib.Path(self.raw.name)
        (root / ".claude").mkdir()
        (root / "scripts").mkdir()
        (root / ".claude" / "quenching.json").write_text(
            json.dumps({"ops": {"opsRoot": "scripts", "router": "pyproject.toml"}}),
            encoding="utf-8")
        (root / "pyproject.toml").write_text("[project.scripts]\nrun = 'run:main'\n",
                                             encoding="utf-8")
        (root / "scripts" / "run.py").write_text(
            "from pathlib import Path\n\nROOT = Path(__file__).resolve()\n\n"
            "def main():\n    return 0\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n",
            encoding="utf-8")
        (root / "scripts" / "README.md").write_bytes(readme)
        return root

    def setUp(self):
        self.raw = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.raw.cleanup()

    def _cq(self, root: pathlib.Path, *args: str):
        from quenching.ops.cli import main
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(root), *args])
        return code, out.getvalue(), err.getvalue()

    def _duplicated(self) -> bytes:
        zone = f"{REGISTRY_START}\nrows\n{REGISTRY_END}\n"
        return (zone + "\n" + zone).encode()

    def test_duplicate_zones_refuse_registry_with_exit_2(self):
        root = self._target(self._duplicated())
        for args in (("registry",), ("registry", "--write")):
            with self.subTest(args=args):
                code, _, err = self._cq(root, *args)
                self.assertEqual(code, 2)
                self.assertIn("more than one generated zone", err)

    def test_unpaired_markers_refuse_both_writes_and_keep_the_bytes(self):
        cases = {
            "start only": f"{REGISTRY_START}\nMY PROSE\n",
            "end only": f"MY PROSE\n{REGISTRY_END}\n",
            "end before start": f"{REGISTRY_END}\nMY PROSE\n{REGISTRY_START}\n",
            "extra start": f"{REGISTRY_START}\nMY PROSE\n{REGISTRY_START}\n{REGISTRY_END}\n",
        }
        root = self._target(b"")
        readme = root / "scripts" / "README.md"
        for name, text in cases.items():
            with self.subTest(name):
                readme.write_bytes(text.encode())
                for _ in range(2):
                    code, _, err = self._cq(root, "registry", "--write")
                    self.assertEqual(code, 2)
                    self.assertIn("unpaired", err)
                self.assertEqual(readme.read_bytes(), text.encode())

    def test_a_non_text_path_key_refuses_with_its_name_and_exit_2(self):
        root = self._target(b"")
        for key in ("opsRoot", "router"):
            with self.subTest(key):
                declared = {"opsRoot": "scripts", "router": "pyproject.toml", key: ["scripts"]}
                (root / ".claude" / "quenching.json").write_text(
                    json.dumps({"ops": declared}), encoding="utf-8")
                for command in ("doctor", "registry"):
                    code, _, err = self._cq(root, command)
                    self.assertEqual(code, 2)
                    self.assertIn(f"`{key}` must be", err)

    def test_invalid_utf8_refuses_registry_with_exit_2(self):
        root = self._target(b"\xff\xfe not utf-8\n")
        for args in (("registry",), ("registry", "--write")):
            with self.subTest(args=args):
                code, _, err = self._cq(root, *args)
                self.assertEqual(code, 2)
                self.assertIn("not valid UTF-8", err)

    def test_doctor_reports_malformed_zone_and_keeps_unrelated_findings(self):
        root = self._target(self._duplicated())
        code, out, _ = self._cq(root, "doctor", "--json")
        codes = {item["code"] for item in json.loads(out)["findings"]}
        self.assertIn("op-registry-malformed", codes)
        self.assertIn("op-adhoc-root", codes)
        self.assertNotIn("op-registry-stale", codes)
        self.assertEqual(code, 1)

    def test_doctor_reports_invalid_utf8_registry_as_malformed(self):
        root = self._target(b"\xff\xfe not utf-8\n")
        code, out, _ = self._cq(root, "doctor", "--json")
        findings = json.loads(out)["findings"]
        malformed = [item for item in findings if item["code"] == "op-registry-malformed"]
        self.assertEqual(len(malformed), 1)
        self.assertIn("not valid UTF-8", malformed[0]["message"])
        self.assertNotIn("op-registry-stale", {item["code"] for item in findings})
        self.assertEqual(code, 1)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file")
    @unittest.skipIf(os.name == "nt", "chmod(0) clears only the write bit on Windows; "
                                      "the file stays readable, so no unreadable file exists")
    def test_unreadable_registry_is_malformed_finding_and_exit_2(self):
        root = self._target(b"# readme\n")
        readme = root / "scripts" / "README.md"
        readme.chmod(0)
        try:
            code, out, _ = self._cq(root, "doctor", "--json")
            codes = {item["code"] for item in json.loads(out)["findings"]}
            code2, _, err = self._cq(root, "registry")
        finally:
            readme.chmod(0o644)
        self.assertIn("op-registry-malformed", codes)
        self.assertEqual(code, 1)
        code = code2
        self.assertEqual(code, 2)
        self.assertIn("cannot be read", err)


if __name__ == "__main__":
    unittest.main()
