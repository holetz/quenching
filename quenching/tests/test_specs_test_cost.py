"""`specs.release.testCost` / `testIndex` and `cq specs test-cost` (spec 2697).

The reader refuses every shape the gate cannot run; the verb runs the target's estimator and the
reader of the actual cost by the JSON v1 contract and never lets an unknown answer pass."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import shutil
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import main as specs_main
from quenching.specs.commands.testcost import coverage, run_contract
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


# The fake commands: each reads the JSON v1 request on stdin and answers one way.
ESTIMATOR = """
import json, sys
request = json.load(sys.stdin)
mode = sys.argv[1]
if mode == "fail":
    sys.stderr.write("cluster unreachable")
    sys.exit(1)
if mode == "sleep":
    import time
    time.sleep(5)
if mode == "garbage":
    print("not json")
    sys.exit(0)
tests = request["tests"][1:] if mode in ("omit", "unpriced") else request["tests"]
cost = float(sys.argv[2]) if len(sys.argv) > 2 else 10
rows = [{"test": t, "minutes": 2, "cost": cost, "impact": "high"} for t in tests]
if "run" in request:
    rows = [dict(r, cost=cost + 1) for r in rows]
if mode == "unpriced":
    rows.append({"test": request["tests"][0], "minutes": 2, "cost": None})
print(json.dumps({"version": 1, "tests": rows}))
"""


class TheVerb(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="test-cost-verb-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.script = os.path.join(self.root, "fake_estimator.py")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(ESTIMATOR)
        os.makedirs(os.path.join(self.root, "idx"))
        self._index("7", ["tests/a.py", "tests/b.py", "# a comment", ""])
        os.makedirs(os.path.join(self.root, "tests"))
        open(os.path.join(self.root, "tests", "a.py"), "w").close()

    def _index(self, spec: str, lines: list[str]) -> None:
        with open(os.path.join(self.root, "idx", f"{spec}.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def _command(self, *argv: str) -> str:
        return " ".join(shlex.quote(a) for a in (sys.executable, self.script, *argv))

    def _config(self, test_cost: dict | None, index: str | None = "idx/{id}.txt") -> None:
        release = {}
        if test_cost is not None:
            release["testCost"] = test_cost
        if index is not None:
            release["testIndex"] = index
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git", "specs": {"release": release}}, fh)

    def _gate(self, estimate_mode: str = "ok", threshold: float = 100, **extra) -> None:
        self._config({"threshold": threshold, "currency": "BRL",
                      "estimate": self._command(estimate_mode), **extra})

    def _run(self, *argv: str) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = specs_main(["--root", self.root, "test-cost", *argv, "--json"])
        return code, json.loads(buf.getvalue())

    def test_below_the_threshold_passes(self):
        self._gate(threshold=20)
        code, payload = self._run("7", "--estimate")
        self.assertEqual(0, code, payload)
        self.assertEqual("pass", payload["verdict"])
        self.assertEqual(20, payload["total"])
        self.assertEqual((None, None, []), (payload["partialTotal"], payload["partialMinutes"],
                                            payload["missing"]))
        self.assertEqual(4, payload["totalMinutes"])
        self.assertEqual(["tests/a.py", "tests/b.py"], [r["test"] for r in payload["tests"]])
        self.assertEqual("high", payload["tests"][0]["impact"])
        self.assertEqual("index", payload["source"])
        self.assertEqual(["tests/b.py"], payload["notInCheckout"])

    def test_above_the_threshold_stops(self):
        self._gate(threshold=19.5)
        code, payload = self._run("7", "--estimate")
        self.assertEqual(1, code)
        self.assertEqual("stop", payload["verdict"])

    def test_the_tests_file_wins_over_the_index(self):
        self._gate(threshold=10)
        listed = os.path.join(self.root, "consolidated.txt")
        with open(listed, "w") as fh:
            fh.write("tests/a.py\n")
        code, payload = self._run("7", "--estimate", "--tests", listed)
        self.assertEqual(0, code, payload)
        self.assertEqual("tests", payload["source"])
        self.assertEqual(10, payload["total"])

    def test_every_failed_answer_is_unknown_and_never_passes(self):
        for mode in ("fail", "garbage", "omit", "sleep"):
            with self.subTest(mode=mode):
                self._gate(mode, threshold=1000, timeoutSeconds=1)
                code, payload = self._run("7", "--estimate")
                self.assertEqual(1, code, payload)
                self.assertEqual("unknown", payload["verdict"])
                self.assertIsNone(payload["total"])
                self.assertTrue(payload["reason"])
                expected = ["tests/a.py"] if mode == "omit" else ["tests/a.py", "tests/b.py"]
                self.assertEqual(expected, payload["missing"])
        self._gate("fail", threshold=1000)
        _code, payload = self._run("7", "--estimate")
        self.assertIn("cluster unreachable", payload["reason"])

    def test_one_test_without_estimate_keeps_the_answered_rows(self):
        flags = {"--estimate": [], "--actual": ["--run", "r1"]}
        for mode in ("omit", "unpriced"):
            for flag, extra in flags.items():
                # the partial fits one threshold and passes the other: unknown either way
                for threshold in (1000, 1):
                    with self.subTest(mode=mode, flag=flag, threshold=threshold):
                        self._gate(mode, threshold=threshold, actual=self._command(mode))
                        code, payload = self._run("7", flag, *extra)
                        subtotal = 11 if flag == "--actual" else 10
                        self.assertEqual((1, "unknown", None, None), (
                            code, payload["verdict"], payload["total"],
                            payload["totalMinutes"]))
                        self.assertEqual(["tests/b.py"], [r["test"] for r in payload["tests"]])
                        self.assertEqual((subtotal, 2), (payload["partialTotal"],
                                                         payload["partialMinutes"]))
                        self.assertEqual(["tests/a.py"], payload["missing"])

    def test_the_human_output_lists_every_missing_test_and_labels_the_partial(self):
        tests = [f"tests/t{n}.py" for n in range(8)]
        listed = os.path.join(self.root, "eight.txt")
        with open(listed, "w", encoding="utf-8") as fh:
            fh.write("\n".join(tests) + "\n")
        answer = {"version": 1, "tests": [{"test": tests[0], "minutes": 1, "cost": 3}]}
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(f"print({json.dumps(answer)!r})")
        self._gate(threshold=1000)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = specs_main(["--root", self.root, "test-cost", "7", "--estimate",
                               "--tests", listed])
        text = buf.getvalue()
        self.assertEqual(1, code, text)
        self.assertIn("partial subtotal (NOT the total): 3 BRL", text)
        self.assertNotIn("  total:", text)
        for test in tests[1:]:
            self.assertIn(f"no estimate: {test}", text)

    def test_a_number_that_is_not_finite_and_non_negative_is_unknown(self):
        row = '{"version": 1, "tests": [{"test": "tests/a.py", "minutes": %s, "cost": %s}]}'
        for bad in ("-500", "-0.5", "Infinity", "-Infinity", "NaN", "1" + "0" * 400):
            for field in ("minutes", "cost"):
                with self.subTest(field=field, bad=bad[:12]):
                    with open(self.script, "w", encoding="utf-8") as fh:
                        fh.write(f"print({row % ((bad, 1) if field == 'minutes' else (1, bad))!r})")
                    rows, why, missing = run_contract(self._command(), {"tests": ["tests/a.py"]},
                                             self.root, 60)
                    self.assertEqual(([], ["tests/a.py"]), (rows, missing))
                    self.assertIn("tests/a.py", why)
                    self.assertIn(f"`{field}`", why)

    def test_a_total_that_overflows_is_unknown(self):
        answer = {"version": 1, "tests": [{"test": t, "minutes": 1, "cost": 1e308}
                                          for t in ("tests/a.py", "tests/b.py")]}
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(f"print({json.dumps(answer)!r})")
        self._gate(threshold=1000)
        code, payload = self._run("7", "--estimate")
        self.assertEqual((1, "unknown", None), (code, payload["verdict"], payload["total"]))
        self.assertIn("`cost`", payload["reason"])

    def test_a_sum_that_cannot_be_converted_is_unknown(self):
        tests = ["tests/a.py", "tests/b.py", "tests/c.py"]
        listed = os.path.join(self.root, "three.txt")
        with open(listed, "w", encoding="utf-8") as fh:
            fh.write("\n".join(tests) + "\n")
        for field in ("minutes", "cost"):
            with self.subTest(field=field):
                answer = {"version": 1, "tests": [
                    {"test": t, "minutes": 1, "cost": 1, field: value}
                    for t, value in zip(tests, (10**308, 10**308, 1.5))]}
                with open(self.script, "w", encoding="utf-8") as fh:
                    fh.write(f"print({json.dumps(answer)!r})")
                rows, why, missing = run_contract(self._command(), {"tests": tests}, self.root, 60)
                self.assertEqual(([], tests), (rows, missing))
                self.assertIn(f"`{field}`", why)
                self._gate(threshold=1000)
                code, payload = self._run("7", "--estimate", "--tests", listed)
                self.assertEqual((1, "unknown", None, None), (
                    code, payload["verdict"], payload["total"], payload["totalMinutes"]))
                self.assertIn(f"`{field}`", payload["reason"])

    def test_an_impact_that_is_not_finite_is_dropped(self):
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write("print('{\"version\": 1, \"tests\": [{\"test\": \"tests/a.py\", "
                     "\"minutes\": 1, \"cost\": 1, \"impact\": NaN}]}')")
        rows, why, missing = run_contract(self._command(), {"tests": ["tests/a.py"]}, self.root, 60)
        self.assertEqual("", why)
        self.assertIsNone(rows[0]["impact"])

    def test_an_integer_too_long_to_parse_is_unknown(self):
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write("print('1' * 5000)")
        rows, why, missing = run_contract(self._command(), {"tests": []}, self.root, 60)
        self.assertEqual([], rows)
        self.assertIn("not JSON", why)

    def test_the_timeout_ends_the_children_of_the_command_too(self):
        # The child holds a socket to this test: it reads EOF when the child dies, with no PID or
        # sleep-and-look. Closing our end releases a survivor, so nothing outlives the test.
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        server.settimeout(30)
        child = ("import socket, sys\n"
                 "s = socket.create_connection(('127.0.0.1', int(sys.argv[1])))\n"
                 "s.settimeout(120)\n"
                 "s.recv(1)\n")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write("import subprocess, sys, time\n"
                     f"subprocess.Popen([sys.executable, '-c', {child!r}, sys.argv[1]])\n"
                     "time.sleep(120)\n")
        rows, why, missing = run_contract(self._command(str(server.getsockname()[1])), {"tests": []},
                                 self.root, 5)
        self.assertEqual([], rows)
        self.assertIn("timed out", why)
        connection, _address = server.accept()
        self.addCleanup(connection.close)
        connection.settimeout(30)
        try:
            self.assertEqual(b"", connection.recv(1))
        except ConnectionError:
            pass  # a killed peer may reset instead of closing
        except socket.timeout:
            self.fail("the child of the command survived the timeout")

    def test_an_undeclared_gate_refuses(self):
        self._config(None)
        code, payload = self._run("7", "--estimate")
        self.assertEqual(2, code)
        self.assertEqual("sp-test-cost-undeclared", payload["code"])

    def test_actual_without_its_reader_refuses(self):
        self._gate()
        code, payload = self._run("7", "--actual", "--run", "r1")
        self.assertEqual(2, code)
        self.assertEqual("sp-test-cost-actual-undeclared", payload["code"])

    def test_actual_reads_the_run(self):
        self._gate(actual=self._command("ok"))
        code, payload = self._run("7", "--actual", "--run", "r1")
        self.assertEqual(0, code, payload)
        self.assertEqual("r1", payload["run"])
        self.assertEqual(22, payload["total"])

    def test_a_missing_index_refuses(self):
        self._gate()
        code, payload = self._run("8", "--estimate")
        self.assertEqual(2, code)
        self.assertEqual("sp-test-index-missing", payload["code"])
        self._config({"threshold": 1, "currency": "BRL", "estimate": "x"}, index=None)
        code, payload = self._run("7", "--estimate")
        self.assertEqual("sp-test-index-missing", payload["code"])

    def _backend(self) -> tuple[MemoryBackend, str]:
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Conductor\ndate: 2026-12-21\n---\n\n"
                                     "## Problem\n\n- none — fixture\n")
        spec = str(max(backend.docs))
        self._index(spec, ["tests/a.py", "tests/b.py"])
        return backend, spec

    def test_check_names_the_uncovered_and_the_cut(self):
        self._config(None)
        self._index("8", ["tests/c.py", "tests/d.py"])
        backend, spec = self._backend()
        backend.write_artifact(spec, "test-cost.json", json.dumps({
            "version": 1, "currency": "BRL", "threshold": 100, "tests": [
                {"test": "tests/merged.py", "minutes": 3, "estimated": 5, "actual": None,
                 "cut": False, "covers": ["tests/a.py", "tests/c.py"]},
                {"test": "tests/d.py", "minutes": 1, "estimated": 9, "actual": None,
                 "cut": True, "covers": []}]}))
        with patch("quenching.specs.backends.open_backend", return_value=(backend, {})):
            code, payload = self._run(spec, "--check", "--specs", f"{spec},8")
        self.assertEqual(1, code, payload)
        self.assertEqual([{"spec": spec, "test": "tests/b.py"}], payload["uncovered"])
        self.assertEqual([{"spec": "8", "test": "tests/d.py"}], payload["cut"])
        self.assertEqual(2, len(payload["covered"]))
        self.assertEqual(4, payload["originals"])

    def test_check_without_the_artifact_refuses(self):
        self._config(None)
        backend, spec = self._backend()
        with patch("quenching.specs.backends.open_backend", return_value=(backend, {})):
            code, payload = self._run(spec, "--check", "--specs", spec)
        self.assertEqual(2, code)
        self.assertEqual("sp-test-cost-artifact-missing", payload["code"])

    def test_a_kept_row_wins_over_a_cut_one(self):
        result = coverage([{"test": "x", "cut": True, "covers": ["o"]},
                           {"test": "y", "cut": False, "covers": ["o"]}], {"1": ["o"]})
        self.assertEqual([{"spec": "1", "test": "o"}], result["covered"])


if __name__ == "__main__":
    unittest.main()
