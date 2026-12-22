"""`specs.release.testCost` / `testIndex` and `cq specs test-cost` (spec 2697).

The reader refuses every shape the gate cannot run; the verb runs the target's estimator and the
reader of the actual cost by the JSON v1 contract and never lets an unknown answer pass."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.selective import (CODE_INVALID, DEFAULT_TIMEOUT_SECONDS,
                                       load_release_test_config, resolve_test_cost,
                                       resolve_test_index)

GOOD = {"threshold": 100, "currency": "BRL", "estimate": "python3 est.py"}


def _repo(case: unittest.TestCase, release) -> str:
    tmp = tempfile.mkdtemp(prefix="test-cost-")
    case.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, ".agents"))
    document = {"backend": "git", "specs": {} if release is None else {"release": release}}
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return tmp


class TheReader(unittest.TestCase):
    def test_a_good_block_resolves_with_the_default_timeout(self):
        resolved, error = resolve_test_cost(dict(GOOD))
        self.assertEqual({}, error)
        self.assertEqual(DEFAULT_TIMEOUT_SECONDS, resolved["timeoutSeconds"])
        self.assertIsNone(resolved["actual"])
        self.assertEqual(600, DEFAULT_TIMEOUT_SECONDS)

    def test_undeclared_is_none_not_a_refusal(self):
        self.assertEqual((None, {}), resolve_test_cost(None))
        self.assertEqual((None, {}), resolve_test_index(None))

    def test_every_bad_shape_refuses(self):
        bad = [
            "not an object",
            {**GOOD, "threshold": -1},
            {**GOOD, "threshold": True},
            {**GOOD, "threshold": "10"},
            {**GOOD, "currency": "brl"},
            {**GOOD, "currency": "REAL"},
            {k: v for k, v in GOOD.items() if k != "estimate"},
            {**GOOD, "estimate": "  "},
            {**GOOD, "actual": ""},
            {**GOOD, "timeoutSeconds": 0},
            {**GOOD, "timeoutSeconds": 1.5},
            {**GOOD, "perTestThreshold": 5},
        ]
        for raw in bad:
            with self.subTest(raw=raw):
                value, error = resolve_test_cost(raw)
                self.assertIsNone(value)
                self.assertEqual(CODE_INVALID, error["code"])
                self.assertEqual(2, error["exit"])

    def test_the_unknown_sub_key_is_named(self):
        _value, error = resolve_test_cost({**GOOD, "perTestThreshold": 5})
        self.assertIn("perTestThreshold", error["message"])

    def test_the_index_must_carry_the_id(self):
        self.assertEqual(("tests/{id}/tests.txt", {}), resolve_test_index("tests/{id}/tests.txt"))
        for raw in ("tests/tests.txt", 3, ""):
            with self.subTest(raw=raw):
                self.assertEqual(CODE_INVALID, resolve_test_index(raw)[1]["code"])

    def test_the_repository_document_is_read(self):
        root = _repo(self, {"testCost": {**GOOD, "actual": "python3 act.py", "timeoutSeconds": 30},
                      "testIndex": "t/{id}.txt", "cadence": "weekly"})
        config, error = load_release_test_config(root)
        self.assertEqual({}, error)
        self.assertEqual(30, config["testCost"]["timeoutSeconds"])
        self.assertEqual("python3 act.py", config["testCost"]["actual"])
        self.assertEqual("t/{id}.txt", config["testIndex"])

    def test_an_absent_block_declares_nothing(self):
        config, error = load_release_test_config(_repo(self, None))
        self.assertEqual({}, error)
        self.assertEqual({"testCost": None, "testIndex": None}, config)

    def test_a_non_object_block_refuses(self):
        _config, error = load_release_test_config(_repo(self, "weekly"))  # type: ignore[arg-type]
        self.assertEqual(CODE_INVALID, error["code"])


if __name__ == "__main__":
    unittest.main()
