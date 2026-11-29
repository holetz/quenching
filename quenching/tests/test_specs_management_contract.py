"""The `management/v1` contract: the published schema, the envelope and the stdlib validator."""
from __future__ import annotations

import json
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import contract

ENTITIES = ("specList", "specRow", "specStatus", "epic", "person", "team", "area", "iteration",
            "milestone", "event")


class PublishedSchema(unittest.TestCase):
    def test_the_schema_is_json_and_declares_every_entity(self):
        with open(contract.schema_path(), encoding="utf-8") as fh:
            schema = json.load(fh)
        self.assertEqual("management/v1", schema["$id"])
        self.assertRegex(schema["x-version"], r"^1\.\d+\.\d+$")
        for name in ENTITIES:
            self.assertIn(name, schema["$defs"])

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
        del payload["specs"][0]["path"]
        self.assertTrue(any("`path`" in e for e in contract.validate(payload)))

    def test_an_enum_outside_the_list_is_reported(self):
        self.assertTrue(contract.validate(self._list(classOfService="urgent")))

    def test_a_bool_is_not_an_integer(self):
        self.assertTrue(contract.validate(self._list(id=True)))

    def test_a_wrong_envelope_is_reported(self):
        payload = self._list()
        payload["schema"] = "management/v2"
        self.assertTrue(contract.validate(payload))

    def test_an_entity_is_validated_by_name(self):
        self.assertEqual([], contract.validate(
            {"id": "ana", "name": "Ana", "handles": {"github": "ana"}, "roles": ["po"]}, "person"))
        self.assertTrue(contract.validate({"id": "ana"}, "person"))
        self.assertTrue(contract.validate({}, "nothing"))


if __name__ == "__main__":
    unittest.main()
