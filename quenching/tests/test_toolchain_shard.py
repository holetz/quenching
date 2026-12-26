"""The parts of the light gate are disjoint and add up to the selection."""

from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
import unittest.mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import shard  # noqa: E402


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = shard.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TheSplitOfTheSuite(unittest.TestCase):
    def setUp(self):
        self.files = shard.expand(["quenching/tests"], REPO_ROOT)

    def test_the_parts_are_disjoint_and_add_up_to_the_selection(self):
        for parts in (2, 3):
            shares = shard.split(self.files, parts, REPO_ROOT)
            ran = [name for share in shares for name in share]
            self.assertEqual(self.files, sorted(ran))
            self.assertEqual(len(ran), len(set(ran)))
            self.assertTrue(all(shares))

    def test_the_split_does_not_depend_on_the_order_of_the_selection(self):
        self.assertEqual(shard.split(self.files, 2, REPO_ROOT),
                         shard.split(list(reversed(self.files)), 2, REPO_ROOT))

    def test_the_weights_are_balanced_with_the_other_steps_on_part_one(self):
        table = shard.stored()
        loads = [sum(shard.weight(name, REPO_ROOT, table) for name in share)
                 for share in shard.split(self.files, 2, REPO_ROOT)]
        loads[0] += table["part_one"]
        self.assertLess(abs(loads[0] - loads[1]), 0.02 * sum(loads))

    def test_a_stored_duration_replaces_the_count_of_a_slow_file(self):
        table = {"files": {"a": 90.0}, "per_test": 2.0, "part_one": 0}
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "b.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
            self.assertEqual(90.0, shard.weight("a.py", root, table))
            self.assertEqual(2.0, shard.weight("b.py", root, table))
            self.assertEqual(0, shard.weight("gone.py", root, table))

    def test_a_directory_target_stands_for_every_test_file_under_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "t" / "deeper").mkdir(parents=True)
            for name in ("t/test_a.py", "t/deeper/b_test.py", "t/helper.py"):
                (root / name).write_text("", encoding="utf-8")
            self.assertEqual(["t/deeper/b_test.py", "t/test_a.py"], shard.expand(["t"], root))


class TheDurationsInTheLog(unittest.TestCase):
    def lines(self, stats: dict, actions: str) -> list[str]:
        spec = importlib.util.spec_from_file_location(
            "root_conftest", pathlib.Path(__file__).with_name("conftest.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        written: list[str] = []
        reporter = types.SimpleNamespace(stats=stats, write_line=written.append)
        with unittest.mock.patch.dict(os.environ, {"GITHUB_ACTIONS": actions}):
            module.pytest_terminal_summary(reporter)
        return written

    def test_each_file_sums_its_tests_and_leaves_the_subtests_out(self):
        def report(kind: str, nodeid: str, duration: float):
            return type(kind, (), {"nodeid": nodeid, "duration": duration})()

        stats = {"": [report("TestReport", "t/test_a.py::A::test_x", 0.5),
                      report("CollectReport", "t/test_c.py", 9.0)],
                 "passed": [report("TestReport", "t/test_a.py::A::test_x", 2.0),
                            report("SubtestReport", "t/test_a.py::A::test_x", 2.0),
                            report("TestReport", "t/test_b.py::test_y", 1.0)]}
        self.assertEqual(['file durations: {"test_a":2.5,"test_b":1.0}'], self.lines(stats, "true"))
        self.assertEqual([], self.lines(stats, ""))


class TheCheckOfTheParts(unittest.TestCase):
    def manifests(self, *targets: str, whole: bool = False) -> list[dict]:
        docs = []
        with tempfile.TemporaryDirectory() as tmp:
            for part in (1, 2):
                path = pathlib.Path(tmp, f"{part}.json")
                argv = ["--root", str(REPO_ROOT), "split", "--part", f"{part}/2", "--manifest",
                        str(path), "--seed", "7", *(["--whole"] if whole else []), *targets]
                code, out, _ = _run(*argv)
                self.assertEqual(0, code)
                docs.append(json.loads(path.read_text(encoding="utf-8")))
                self.assertEqual(docs[-1]["files"], out.split())
        return docs

    def check(self, docs: list[dict]) -> int:
        return _run("check", *[json.dumps(doc) for doc in docs])[0]

    def test_the_two_parts_of_a_real_run_pass(self):
        self.assertEqual(0, self.check(self.manifests("quenching/tests")))

    def test_an_empty_selection_passes_and_so_does_a_part_with_no_file(self):
        self.assertEqual(0, self.check(self.manifests()))
        docs = self.manifests("quenching/tests/test_toolchain_shard.py")
        self.assertEqual([0, 1], sorted(len(doc["files"]) for doc in docs))
        self.assertEqual(0, self.check(docs))

    def test_a_whole_run_gives_part_one_everything(self):
        docs = self.manifests("quenching/tests", whole=True)
        self.assertEqual(docs[0]["selection"], docs[0]["files"])
        self.assertEqual([], docs[1]["files"])
        self.assertEqual(0, self.check(docs))

    def test_a_mismatch_fails(self):
        first, second = self.manifests("quenching/tests")
        dropped = {**second, "files": second["files"][1:]}
        repeated = {**second, "files": [*second["files"], first["files"][0]]}
        for label, docs in (
            ("a file in no part", [first, dropped]),
            ("a file in two parts", [first, repeated]),
            ("another selection", [first, {**second, "selection": second["selection"][1:]}]),
            ("another commit", [first, {**second, "head": "0" * 40}]),
            ("another seed", [first, {**second, "seed": "8"}]),
            ("a missing part", [first]),
            ("a part twice", [first, first]),
        ):
            with self.subTest(label):
                self.assertEqual(1, self.check(docs))

    def test_no_manifest_or_an_unreadable_one_fails(self):
        self.assertEqual(1, _run("check")[0])
        self.assertEqual(1, _run("check", "", "")[0])
        self.assertEqual(1, _run("check", "{}")[0])

    def test_a_bad_part_is_refused(self):
        for text in ("0/2", "3/2", "1", "a/b", ""):
            with self.subTest(text):
                self.assertEqual(2, _run("split", "--part", text)[0])


if __name__ == "__main__":
    unittest.main()
