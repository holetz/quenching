"""The `management/v1` contract: the published schema, the envelope and the stdlib validator."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import backends as backends_mod
from quenching.specs import contract
from quenching.specs import mcp
from quenching.common.output import USAGE
from quenching.specs import store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import read as read_module
from quenching.specs.commands.cli import DISPATCH, build_parser
from quenching.specs.commands.output import Emitter

ENTITIES = ("specList", "specRow", "specStatus", "epic", "person", "team", "area", "iteration",
            "milestone", "event",
            "keyResult", "okr", "okrList", "okrDetail",
            "project", "projectList", "projectDetail")


class PublishedSchema(unittest.TestCase):
    def test_the_schema_is_json_and_declares_every_entity(self):
        with open(contract.schema_path(), encoding="utf-8") as fh:
            schema = json.load(fh)
        self.assertEqual("management/v1", schema["$id"])
        self.assertRegex(schema["x-version"], r"^1\.\d+\.\d+$")
        for name in ENTITIES:
            self.assertIn(name, schema["$defs"])

    def test_the_forecast_declares_the_what_if_comparison(self):
        with open(contract.schema_path(), encoding="utf-8") as fh:
            block = json.load(fh)["$defs"]["forecast"]["properties"]["forecast"]["properties"]
        self.assertLessEqual({"scenario", "milestones", "worse"}, set(block))

    def test_the_iterations_stay_declared_and_marked_deprecated(self):
        """Spec 2613: nothing emits them any more, and v1 keeps them optional and says so."""
        schema = contract.load_contract()
        self.assertGreaterEqual(tuple(int(n) for n in schema["x-version"].split(".")), (1, 11, 0))
        defs = schema["$defs"]
        for name in ("iteration", "iterationList", "iterationDetail", "capacity"):
            self.assertIn("DEPRECATED in spec 2613", defs[name]["description"], name)
        for entity in ("specRow", "specStatus"):
            props = defs[entity]["properties"]
            self.assertIn("DEPRECATED in spec 2613", props["iteration"]["description"], entity)
            self.assertNotIn("iteration", defs[entity].get("required", []), entity)

    def test_the_okr_keys_of_spec_2798_are_declared(self):
        schema = contract.load_contract()
        self.assertGreaterEqual(tuple(int(n) for n in schema["x-version"].split(".")), (1, 22, 0))
        defs = schema["$defs"]
        self.assertIn("version", defs["okr"]["properties"])
        self.assertIn("contributions", defs["keyResult"]["properties"])
        self.assertLessEqual({"spec", "version", "left"}, set(defs["contribution"]["properties"]))
        self.assertLessEqual({"count", "progress", "abandoned"},
                             set(defs["keyResult"]["properties"]["totals"]["properties"]))
        result = {"id": "k", "name": "K", "kind": "measure", "when": "w"}
        for bad in ({"totals": {"count": "1"}}, {"totals": {"abandoned": 3}},
                    {"totals": {"progress": {"measured": "half"}}},
                    {"contributions": [{"spec": 1, "version": 2}]}):
            with self.subTest(bad=bad):
                self.assertTrue(contract.validate({**result, **bad}, "keyResult"))

    def test_every_entity_is_open_so_v1_stays_additive(self):
        for name, node in contract.load_contract()["$defs"].items():
            if node.get("type") == "object":
                self.assertIs(True, node.get("additionalProperties"), name)

    def test_the_validator_understands_every_keyword_the_schema_uses(self):
        self.assertEqual(set(), contract.unknown_keywords())

    def test_an_unknown_contract_is_refused(self):
        with self.assertRaises(ValueError):
            contract.load_contract("management/v0")


class Envelope(unittest.TestCase):
    def test_the_envelope_adds_three_keys_and_keeps_every_other(self):
        payload = {"ok": True, "count": 0, "specs": []}
        wrapped = contract.envelope(payload, "specList")
        self.assertEqual(["schema", "version", "kind"], list(wrapped)[:3])
        self.assertEqual(("management/v1", "specList"), (wrapped["schema"], wrapped["kind"]))
        self.assertEqual(payload, {k: wrapped[k] for k in payload})
        self.assertNotIn("schema", payload)

    def test_a_clashing_key_is_refused_never_overwritten(self):
        with self.assertRaises(ValueError):
            contract.envelope({"kind": "x"}, "specList")


class Validator(unittest.TestCase):
    def _list(self, **row):
        return contract.envelope({"ok": True, "count": 1, "specs": [
            {"id": 1, "title": "t", "phase": "plans", "path": "p", **row}]}, "specList")

    def test_a_conforming_payload_has_no_errors(self):
        self.assertEqual([], contract.validate(self._list(team="core", future="tolerated")))

    def test_a_wrong_type_is_reported_with_its_path(self):
        errors = contract.validate(self._list(title=3))
        self.assertEqual(1, len(errors))
        self.assertIn("$.specs[0].title", errors[0])

    def test_a_missing_required_key_is_reported(self):
        payload = self._list()
        del payload["specs"][0]["title"]
        self.assertTrue(any("`title`" in e for e in contract.validate(payload)))

    def test_an_enum_outside_the_list_is_reported(self):
        self.assertTrue(contract.validate(self._list(classOfService="urgent")))

    def test_a_bool_is_not_an_integer(self):
        self.assertTrue(contract.validate(self._list(id=True)))

    def test_a_wrong_envelope_is_reported(self):
        payload = self._list()
        payload["schema"] = "management/v2"
        self.assertTrue(contract.validate(payload))

    def test_the_effort_range_is_declared_with_and_without_a_basis(self):
        from quenching.specs import effort
        rows = [{"spec": n, "minutes": 30, "complexity": "low", "tasks": None,
                 "start": f"2026-01-{n:02}", "end": f"2026-01-{n:02}T~",
                 "captured": "2026-01-01"} for n in range(2, 22)]
        info = {"id": 1, "frontmatter": {"priority": {"complexity": "low"}}}
        for history in (rows, []):
            view = effort.effort_of(info, {"agent": effort.estimate(history, info)})
            self.assertEqual([], contract.validate(view, "effort"), view)
            self.assertIn("p85", view["agent"])
        self.assertEqual({"p50", "p85", "method", "group", "scaledFor", "samples", "examples",
                          "warnings", "backtest", "covers"},
                         set(effort.RANGE))
        declared = contract.load_contract()["$defs"]["effort"]["properties"]["agent"]["properties"]
        self.assertLessEqual(set(effort.RANGE), set(declared))

    def test_the_default_origin_of_the_attention_is_declared(self):
        from quenching.specs import effort
        info = {"id": 1, "tasks": []}
        view = effort.effort_of(info, {"human": effort.default_attention(info)})
        self.assertEqual([], contract.validate(view, "effort"), view)
        self.assertEqual("default", view["human"]["origin"])
        declared = contract.load_contract()
        self.assertIn("default", declared["$defs"]["effort"]["description"])
        self.assertEqual("1.35.0", declared["x-version"])

    def test_an_entity_is_validated_by_name(self):
        self.assertEqual([], contract.validate(
            {"id": "ana", "name": "Ana", "handles": {"github": "ana"}, "roles": ["po"]}, "person"))
        self.assertTrue(contract.validate({"id": "ana"}, "person"))
        self.assertTrue(contract.validate({}, "nothing"))


def _backend() -> MemoryBackend:
    backend = MemoryBackend()
    for n in range(3):
        backend.create_spec("plans", f"---\ntitle: Spec {n}\ndate: 2026-01-01\n---\n\n"
                            f"# Spec {n}\n\n## Problem\n\nO problema {n}.\n\n"
                            "## Tasks\n\n### 1. Um\n- [ ] 1.1 Fazer\n")
    return backend


def _run(verb: str, *argv: str, backend: MemoryBackend | None = None) -> dict:
    backend = backend or _backend()
    args = build_parser()[0].parse_args([verb, *argv])
    buf = io.StringIO()
    with mock.patch.object(read_module, "open_backend", lambda _root: (backend, {})), \
            contextlib.redirect_stdout(buf):
        DISPATCH[verb](args, "/nowhere", Emitter())
    return json.loads(buf.getvalue())


class CliEmitsTheContract(unittest.TestCase):
    def assertAdditive(self, plain: dict, contracted: dict, kind: str):
        self.assertEqual([], contract.validate(contracted))
        self.assertEqual(kind, contracted["kind"])
        self.assertNotIn("schema", plain)
        self.assertEqual(plain, {k: contracted[k] for k in plain})
        self.assertEqual({"schema", "version", "kind"}, set(contracted) - set(plain))

    def test_lean_list(self):
        self.assertAdditive(_run("list", "--json"),
                            _run("list", "--json", "--contract", "management/v1"), "specList")

    def test_full_list(self):
        self.assertAdditive(_run("list", "--json", "--full"),
                            _run("list", "--json", "--full", "--contract", "management/v1"),
                            "specList")

    def test_status(self):
        backend = _backend()
        spec = backend.list_specs(None, lean=True)[0]["id"]
        plain = _run("status", "--spec", str(spec), "--json", backend=backend)
        contracted = _run("status", "--spec", str(spec), "--json", "--contract", "management/v1",
                          backend=backend)
        self.assertAdditive(plain, contracted, "specStatus")

    def test_an_unknown_contract_is_refused_by_the_parser(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            build_parser()[0].parse_args(["list", "--json", "--contract", "management/v9"])


class StoreCase(unittest.TestCase):
    """A real temporary root whose backend is the memory fake, as the MCP and portal tests do."""
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-contract-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = _backend()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)


class McpServesTheContract(StoreCase):
    def test_list_and_status_carry_the_envelope_only_when_asked(self):
        for name, args, kind in (("specs_list", {}, "specList"),
                                 ("specs_status", {"spec": 1}, "specStatus")):
            plain, failed = mcp.call_tool(name, args, self.tmp)
            self.assertFalse(failed, plain)
            contracted, failed = mcp.call_tool(name, {**args, "contract": "management/v1"},
                                               self.tmp)
            self.assertFalse(failed, contracted)
            self.assertNotIn("schema", plain)
            self.assertEqual(kind, contracted["kind"])
            self.assertEqual([], contract.validate(contracted), name)

    def test_another_contract_is_a_bad_argument(self):
        payload, failed = mcp.call_tool("specs_list", {"contract": "management/v9"}, self.tmp)
        self.assertTrue(failed)
        self.assertEqual("mcp-bad-arguments", payload["code"])


class PortalServesTheContract(StoreCase):
    """The project portal reads the store through the verbs it borrows (`store_loan.verb`,
    spec 2695): the list it reads carries the envelope only when asked."""

    def get(self, *argv):
        return store_loan.verb(self.tmp, ["list", *argv])

    def test_the_list_carries_the_envelope_only_when_asked(self):
        code, plain = self.get()
        self.assertEqual(0, code, plain)
        self.assertNotIn("schema", plain)
        code, contracted = self.get("--contract", "management/v1")
        self.assertEqual(0, code, contracted)
        self.assertEqual(("management/v1", "specList"), (contracted["schema"], contracted["kind"]))
        self.assertEqual(plain["specs"], contracted["specs"])
        self.assertEqual([], contract.validate(contracted))

    def test_another_contract_is_refused(self):
        code, body = self.get("--contract", "management/v9")
        self.assertEqual((USAGE, False), (code, body["ok"]))

if __name__ == "__main__":
    unittest.main()
