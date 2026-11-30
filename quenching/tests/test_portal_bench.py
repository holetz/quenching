"""`cq portal bench` — the project switch's measure, offline, over the memory fake."""

import contextlib
import io
import itertools
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import lent as lent_mod
from quenching.portal import bench as bench_mod
from quenching.portal import main as portal_main
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.memory import MemoryBackend

DOC = "---\ntitle: {title}\ndate: 2026-01-01\n---\n\n## Problem\n\nSomething is wrong.\n"


class Bench(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="quenching-bench-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.projects = []
        for name, count in (("small", 2), ("big", 40)):
            root = self.tmp / name
            root.mkdir()
            backend = MemoryBackend()
            for n in range(count):
                backend.create_spec("plans", DOC.format(title=f"{name} {n}"))
            backends_mod._BACKEND_CACHE[str(root)] = backend
            self.projects.append({"name": name, "path": str(root)})
        lent = mock.patch.dict(lent_mod._LENT, clear=True)
        lent.start()
        self.addCleanup(lent.stop)
        lent_mod.lend(bench_mod.SPECS, "quenching.specs.portal")

    def run_bench(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(
                bench_mod.registry, "list_projects", return_value=self.projects):
            code = portal_main(["bench", *argv, "--json"])
        return code, json.loads(out.getvalue())

    def test_each_project_reports_the_cold_read_the_switch_and_the_memory(self):
        code, body = self.run_bench()
        self.assertEqual(code, 0, body)
        rows = {r["name"]: r for r in body["projects"]}
        self.assertEqual((rows["small"]["specs"], rows["big"]["specs"]), (2, 40))
        for row in rows.values():
            self.assertTrue(row["ok"])
            self.assertGreaterEqual(row["coldMs"], 0)
            self.assertGreaterEqual(row["switchMs"], 0)
        self.assertGreater(rows["big"]["retainedKiB"], rows["small"]["retainedKiB"])
        self.assertEqual(body["switchBudgetMs"], 500)
        self.assertIs(body["switchOk"], True)
        self.assertEqual(body["suggestedWarm"],
                         bench_mod.suggested_warm([r["retainedKiB"] for r in rows.values()]))

    def test_one_project_by_name_and_an_unknown_one_is_refused(self):
        code, body = self.run_bench("--project", "small")
        self.assertEqual((code, [r["name"] for r in body["projects"]]), (0, ["small"]))
        code, body = self.run_bench("--project", "nobody")
        self.assertEqual((code, body["code"]), (2, "portal-no-projects"))

    def test_a_switch_over_the_budget_is_reported_not_hidden(self):
        ticks = itertools.count()  # every clock read is 1 s after the last: 1000 ms per phase
        row = bench_mod.measure(portal_mod, self.projects[0], clock=lambda: next(ticks))
        self.assertEqual((row["coldMs"], row["switchMs"]), (1000.0, 1000.0))

    def test_the_suggested_n_is_how_many_of_the_largest_fit_within_one_to_eight(self):
        budget = bench_mod.WARM_BUDGET_KIB
        self.assertEqual(bench_mod.suggested_warm([]), bench_mod.WARM_MAX)
        self.assertEqual(bench_mod.suggested_warm([1024]), bench_mod.WARM_MAX)
        self.assertEqual(bench_mod.suggested_warm([budget // 3, 10]), 3)
        self.assertEqual(bench_mod.suggested_warm([budget * 2]), bench_mod.WARM_MIN)

    def test_nothing_lent_is_refused(self):
        lent_mod._LENT.clear()
        code, body = self.run_bench()
        self.assertEqual((code, body["code"]), (2, "portal-serve-unavailable"))


if __name__ == "__main__":
    unittest.main()
