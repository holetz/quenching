"""The parts of a gate are disjoint and add up to the selection."""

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


class TheFiguresFromTheLogs(unittest.TestCase):
    LOG = "\n".join(
        f"Light suite (part {part} of 2)\tgate\t2026-12-26T08:00:00.0000000Z {said}"
        for part, said in (
            (1, 'file durations: {"test_slow":40.0,"test_a":3.0}'),
            (1, "2 passed, 1 skipped in 10.00s"),
            (1, "slowest steps (total 16s):"),
            (2, 'file durations: {"test_b":1.0}'),
            (2, "1 passed in 1.00s (0:00:01)"),
            (2, "slowest steps (total 3s):"),
        ))

    def test_a_log_gives_the_files_the_pytest_wall_and_the_steps_of_each_part(self):
        run = shard.read_log(self.LOG)
        self.assertEqual({"files": {"test_b": 1.0}, "pytest": 1.0, "total": 3}, run[2])
        # 4 s of part 1 outside pytest beyond part 2, at 44 test seconds over 11 of wall.
        self.assertEqual(16.0, shard.other_steps(run))

    def test_only_slow_files_are_stored_and_the_others_set_the_cost_of_a_test(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for name, count in (("test_slow", 1), ("test_a", 2), ("test_b", 2), ("test_new", 1)):
                (root / f"{name}.py").write_text("def test_x():\n    pass\n" * count,
                                                 encoding="utf-8")
            files = ["test_a.py", "test_b.py", "test_new.py", "test_slow.py"]
            figures = shard.weigh([shard.read_log(self.LOG)], files, root)
        self.assertEqual({"per_test": 1.0, "part_one": 16, "files": {"test_slow": 40}}, figures)

    def test_a_log_of_any_number_of_parts_is_read_and_split_in_that_many(self):
        log = "\n".join(
            f"Light suite (part {part} of 3)\tgate\t2026-12-26T08:00:00.0000000Z {said}"
            for part, total in ((1, 16), (2, 3), (3, 5))
            for said in (f'file durations: {{"test_{part}":{part * 10}.0}}',
                         "1 passed in 1.00s", f"slowest steps (total {total}s):"))
        run = shard.read_log(log)
        self.assertEqual([1, 2, 3], sorted(run))
        # 15 s of part 1 outside pytest beyond the mean 3 s of the others, at 60 over 3 of wall.
        self.assertEqual(240.0, shard.other_steps(run))
        self.assertEqual({"test_1": 10.0, "test_2": 20.0, "test_3": 30.0},
                         shard.seconds_by_file(run))
        out = io.StringIO()
        with unittest.mock.patch.object(shard, "log_of", return_value=log), \
                contextlib.redirect_stdout(out):
            self.assertEqual(0, shard.report_weights(["7"], REPO_ROOT, False))
        self.assertIn("(steps 16 / 3 / 5 s)", out.getvalue())
        self.assertEqual(2, out.getvalue().splitlines()[0].split("new figures")[1].count("/"))
        with self.assertRaises(ValueError):
            shard.read_log("\n".join(line for line in log.splitlines() if "part 2 of" not in line))

    def test_a_log_without_the_durations_of_a_part_is_refused(self):
        with self.assertRaises(ValueError):
            shard.read_log(self.LOG.replace("file durations", "durations", 1))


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

    def test_an_empty_argument_is_skipped_and_never_stands_for_a_part(self):
        first, second = (json.dumps(doc) for doc in self.manifests("quenching/tests"))
        self.assertEqual(0, _run("check", first, second, "", "")[0])
        self.assertEqual(1, _run("check", first, "", "")[0])

    def test_no_manifest_or_an_unreadable_one_fails(self):
        self.assertEqual(1, _run("check")[0])
        self.assertEqual(1, _run("check", "", "")[0])
        self.assertEqual(1, _run("check", "{}")[0])

    def test_a_bad_part_is_refused(self):
        for text in ("0/2", "3/2", "1", "a/b", ""):
            with self.subTest(text):
                self.assertEqual(2, _run("split", "--part", text)[0])


class TheFullGateCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)
        self.parts = self.tmp / "parts"
        self.parts.mkdir()

    def docs(self, *targets: str, whole: bool = False) -> list[dict]:
        """The sealed manifests of two parts, their coverage files left in `self.parts`."""
        docs = []
        for part in (1, 2):
            path = self.tmp / f"{part}.json"
            data = self.tmp / ".coverage"
            data.write_bytes(f"data of {part}".encode())
            code, _, err = _run("--root", str(REPO_ROOT), "split", "--part", f"{part}/2",
                                "--manifest", str(path), "--seed", "7",
                                *(["--whole"] if whole else []), *(targets or ["quenching/tests"]))
            self.assertEqual(0, code, err)
            code, _, err = _run("seal", "--manifest", str(path), "--data", str(data),
                                "--coverage", str(self.parts / f"coverage.part-{part}"))
            self.assertEqual(0, code, err)
            docs.append(json.loads(path.read_text(encoding="utf-8")))
        return docs

    def check(self, docs: list[dict], *flags: str) -> tuple[int, str]:
        code, _, err = _run("--root", str(REPO_ROOT), "check", "--full", *flags,
                            *[json.dumps(doc) for doc in docs])
        return code, err

    def assertRefused(self, reason: str, docs: list[dict], *flags: str) -> None:
        code, err = self.check(docs, *flags)
        self.assertEqual(1, code)
        self.assertIn(reason, err)

    def test_the_sealed_parts_of_the_whole_suite_pass(self):
        docs = self.docs()
        self.assertEqual((0, ""), self.check(docs))
        self.assertEqual((0, ""), self.check(docs, "--coverage", str(self.parts)))

    def test_an_empty_part_a_smaller_selection_and_another_commit_are_refused(self):
        self.assertRefused("part 2 holds no test file", self.docs(whole=True))
        self.assertRefused("not every test file",
                           self.docs("quenching/tests/test_toolchain_shard.py",
                                     "quenching/tests/test_verify_repo_part.py"))
        for head in ("0" * 40, ""):
            self.assertRefused("another commit", [{**doc, "head": head} for doc in self.docs()])

    def test_a_missing_part_and_no_part_at_all_are_refused(self):
        self.assertRefused("expected parts 1..2", self.docs()[:1])
        self.assertRefused("no manifest", [])

    def test_a_coverage_file_that_is_missing_empty_different_or_unknown_is_refused(self):
        flags = ("--coverage", str(self.parts))
        second = self.parts / "coverage.part-2"
        docs = self.docs()
        second.unlink()
        self.assertRefused("no coverage file coverage.part-2", docs, *flags)
        second.write_bytes(b"")
        self.assertRefused("coverage.part-2 is empty", docs, *flags)
        second.write_bytes(b"data of an earlier attempt")
        self.assertRefused("is not the file the part sealed", docs, *flags)
        docs = self.docs()
        (self.parts / "coverage.part-3").write_bytes(b"x")
        self.assertRefused("of no part: coverage.part-3", docs, *flags)
        self.assertRefused("no coverage file", docs, "--coverage", str(self.tmp / "absent"))

    def test_a_part_that_sealed_nothing_or_the_name_of_another_is_refused(self):
        first, second = self.docs()
        flags = ("--coverage", str(self.parts))
        unsealed = {key: value for key, value in second.items() if key != "coverage"}
        self.assertRefused("part 2 sealed no coverage file", [first, unsealed], *flags)
        self.assertRefused("the same name", [first, {**second, "coverage": first["coverage"]}],
                           *flags)

    def test_no_data_or_empty_data_is_not_sealed(self):
        manifest = self.tmp / "m.json"
        manifest.write_text("{}", encoding="utf-8")
        out, data = self.tmp / "out", self.tmp / "data"
        for content in (None, b""):
            if content is not None:
                data.write_bytes(content)
            code = _run("seal", "--manifest", str(manifest), "--data", str(data),
                        "--coverage", str(out))[0]
            self.assertEqual((1, False), (code, out.exists()))


if __name__ == "__main__":
    unittest.main()
