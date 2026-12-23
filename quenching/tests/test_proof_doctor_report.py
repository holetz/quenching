"""The size and the order of the `cq proof doctor` and `cq proof inventory` reports, on the CLI and
through the MCP server."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.mcp import catalog, grouped, server
from quenching.proof import cli
from _surface import assert_tool_call

PLUGIN = Path(__file__).resolve().parents[1]
MODULES = 1500


def target(root: Path, *, layered: bool, fixtures: bool = False) -> None:
    layers = {"unit": {"reach": "nothing", "budget": 2, "required": True}} if layered else {}
    (root / ".claude").mkdir()
    (root / ".claude" / "quenching.json").write_text(json.dumps({"proof": {
        "proofRoot": "tests", "layers": layers, "measuredRoots": ["src"]}}), encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\naddopts = '--strict-markers'\nmarkers = ['unit']\n",
        encoding="utf-8")
    home = root / "tests" / "unit"
    home.mkdir(parents=True)
    for number in range(MODULES):
        body = "import src.app\n\ndef test_it(): pass\n"
        if fixtures:
            body = f"import pytest\n\n@pytest.fixture\ndef value_{number}(): return 1\n" + body
        (home / f"test_module_number_{number:05}.py").write_text(body, encoding="utf-8")


def run_cli(root: str, *args: str, verb: str = "doctor") -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["--root", root, verb, *args])
    return code, out.getvalue()


def run_mcp(root: str, verb: str = "doctor", **args) -> dict:
    surface = grouped.GroupedSurface(catalog.surface())
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "proof_read", "arguments": {"verb": verb, **args}}}, root, None, surface)
    return json.loads(reply["result"]["content"][0]["text"])


def read_all(call, name: str) -> list:
    """Every page of one list, following `omitted` the way a reader does."""
    items: list = []
    while True:
        page = call(detail=name, offset=len(items))
        if page.get("truncated") or not page[name]:
            raise AssertionError(f"page at {len(items)} cannot be read on")
        items += page[name]
        if not page["omitted"]:
            return items


class TheDoctorReport(unittest.TestCase):
    def test_the_verdict_and_the_findings_lead_and_the_modules_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=True)
            code, out = run_cli(tmp, "--json")
            payload = run_mcp(tmp)
        self.assertEqual(1, code)
        self.assertEqual(payload, json.loads(out))
        self.assertEqual(["ok", "errors", "warnings", "omitted", "hint", "gate", "findings"],
                         list(payload)[:7])
        self.assertLess(len(server.dump(payload)), server.MAX_CHARS)
        self.assertIn("pf-no-ci", {item["code"] for item in payload["findings"]})
        self.assertNotIn("testModules", payload)
        self.assertEqual({"unit": MODULES}, payload["testModulesByLayer"])
        self.assertEqual({"testModules": MODULES}, payload["omitted"])

    def test_findings_above_the_ceiling_are_paged_whole_over_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=False)
            first = run_mcp(tmp)
            self.assertFalse(first.get("truncated"))
            shown = len(first["findings"])
            self.assertGreater(shown, 0)
            self.assertEqual(first["errors"], shown + first["omitted"]["findings"])
            self.assertIn(f"`--detail findings --offset {shown}`", first["hint"])
            whole = read_all(lambda **args: run_mcp(tmp, **args), "findings")
        self.assertEqual(first["errors"], len(whole))
        self.assertEqual(first["findings"], whole[:shown])
        self.assertEqual(MODULES, len({item["path"] for item in whole
                                       if item["code"] == "pf-unlayered"}))

    def test_every_list_left_out_is_declared_and_readable_over_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=True, fixtures=True)
            report = run_mcp(tmp)
            self.assertFalse(report.get("truncated"))
            for name, total in (("testModules", MODULES), ("fixtures", MODULES)):
                with self.subTest(name):
                    self.assertEqual(total, report["omitted"][name] + len(report.get(name, ())))
                    whole = read_all(lambda **args: run_mcp(tmp, **args), name)
                    self.assertEqual(total, len({json.dumps(item) for item in whole}))

    def test_the_text_still_prints_every_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=False)
            _, out = run_cli(tmp)
            code, page = run_cli(tmp, "--offset", "1")
        self.assertEqual(MODULES, out.count("(pf-unlayered)"))
        self.assertEqual(1, code)
        self.assertIn("proof doctor — findings from 1 ", page)
        self.assertIn("--detail findings --offset", page)

    def test_a_negative_offset_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=True)
            code, out = run_cli(tmp, "--offset", "-1", "--json")
        self.assertEqual(2, code)
        self.assertEqual("pf-offset-negative", json.loads(out)["code"])


class TheInventoryReport(unittest.TestCase):
    def test_the_gate_and_the_ci_reach_the_agent_whatever_the_suite_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=True, fixtures=True)
            workflows = Path(tmp, ".github", "workflows")
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("run: pytest tests\n", encoding="utf-8")
            code, out = run_cli(tmp, "--json", verb="inventory")
            payload = run_mcp(tmp, "inventory")
            self.assertFalse(payload.get("truncated"))
            self.assertEqual((0, payload), (code, json.loads(out)))
            self.assertLess(len(server.dump(payload)), server.MAX_CHARS)
            self.assertEqual(["omitted", "hint", "gate"], list(payload)[:3])
            self.assertEqual(["unit"], payload["gate"]["markers"])
            self.assertEqual([".github/workflows/ci.yml"], [item["path"] for item in payload["ci"]])
            self.assertLessEqual({"cost", "config", "layers", "measuredRoots"}, set(payload))
            self.assertNotIn("testModules", payload)
            self.assertEqual({"unit": MODULES}, payload["testModulesByLayer"])
            self.assertEqual({"fixtures", "testModules"}, set(payload["omitted"]))
            for name in payload["omitted"]:
                with self.subTest(name):
                    shown = len(payload.get(name, ()))
                    self.assertEqual(MODULES, payload["omitted"][name] + shown)
                    self.assertIn(f"`--detail {name} --offset {shown}`", payload["hint"])
                    whole = read_all(lambda **args: run_mcp(tmp, "inventory", **args), name)
                    self.assertEqual(MODULES, len({item["path"] for item in whole}))

    def test_the_text_counts_the_modules_and_an_offset_alone_pages_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            target(Path(tmp), layered=True)
            _, out = run_cli(tmp, verb="inventory")
            code, page = run_cli(tmp, "--offset", "1", verb="inventory")
            refused, _ = run_cli(tmp, "--offset", "-1", verb="inventory")
        self.assertIn(f"test modules: {MODULES}", out)
        self.assertEqual((0, 2), (code, refused))
        self.assertIn("proof inventory — testModules from 1 ", page)


class TheFlowsThatReadTheDoctor(unittest.TestCase):
    # Structure only (`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may
    # pin): the paging call each flow publishes and the payload fields it reads. That a list
    # `omitted` names is read before classifying or reporting is behavior, moved to evals
    # (spec 2618 task 1.5).
    def test_each_flow_reads_the_findings_left_out(self):
        align = (PLUGIN / "references/proof-align/align.md").read_text(encoding="utf-8")
        assert_tool_call(self, align, "proof_read", verb="doctor",
                         contains=('detail="findings"', "offset="))
        mint = (PLUGIN / "skills/quenching-components/references/layer-new.md").read_text(
            encoding="utf-8")
        for text in (align, mint):
            self.assertIn("`omitted`", text)
        # The mint names the paging arguments inline, after its closing doctor call.
        self.assertIn('detail="findings"', mint)
        self.assertIn("`offset=", mint)

    def test_the_mint_asks_for_the_modules_and_the_align_reads_the_summary(self):
        mint = (PLUGIN / "skills/quenching-components/references/layer-new.md").read_text(
            encoding="utf-8")
        align = (PLUGIN / "references/proof-align/align.md").read_text(encoding="utf-8")
        assert_tool_call(self, mint, "proof_read", verb="inventory",
                         contains=('detail="testModules"', "offset="))
        assert_tool_call(self, align, "proof_read", verb="inventory")
        self.assertIn("`testModulesByLayer`", align)


if __name__ == "__main__":
    unittest.main()
