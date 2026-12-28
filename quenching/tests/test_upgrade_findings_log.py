"""The 3289 action on a throwaway store: every finding a spec took before the log existed gets there,
none is lost, and a second run writes nothing. Every finding and spec here is invented."""

import json
import pathlib
import unittest

import _paths  # noqa: F401
import test_specs_findings_log as log_test
from test_specs_git_backend import _sh
from quenching.common import upgrade
from quenching.deploy import upgrade as deploy_upgrade
from quenching.specs import elements, findings as model
from quenching.specs.backends.git import GitBackend

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
ID = "3289-findings-log"
AT = "2026-12-20T10:00:00Z"
STATES = {"spec": {"ref": 1}, "done": {"state": "spec", "ref": 2}, "gone": {"state": "spec", "ref": 3},
          "open": {}, "repair": {"ref": 1}, "dismissed": {"reason": "by design"}}


class Upgrade(log_test.LogVerbs):
    def setUp(self):
        super().setUp()
        self.spec("three")
        self.ok("push")

    def hold(self, counts):
        """The store an older `cq` left: `counts` findings of each state, the taken ones among the
        open."""
        files, self.held = {}, {}
        for name, count in counts.items():
            for n in range(count):
                ident = f"20261220-{len(self.held):08x}"
                found = {"id": ident, **model.new(
                    {"title": f"defect {ident}", "severity": "high" if n % 5 == 0 else "low",
                     "effect": f"what {ident} breaks", "recommendation": "repair it",
                     "stage": "review", "spec": "1", "commit": log_test.findings_test.SEEN},
                    at=AT, by=None, agent=True)}
                found["status"] = {**found["status"], "state": name, **STATES[name]}
                self.held[ident] = found
                files[elements.finding_paths(ident)[name == "dismissed"]] = elements.render(found)
        GitBackend(self.path)._store(lambda _: (files, None), "an older cq")

    def answer(self):
        return deploy_upgrade.answer(deploy_upgrade.load(PLUGIN_ROOT)[ID], pathlib.Path(self.path))[0]

    def test_it_moves_them_all_loses_none_and_repeats_as_nothing(self):
        self.archive("2")
        self.archive("3", "abandoned")
        self.hold({"spec": 290, "done": 40, "gone": 10, "open": 20, "repair": 5, "dismissed": 15})
        self.assertEqual(upgrade.YES, self.answer())
        code, said = self.fresh("findings-log")
        self.assertEqual((1, 340, {"spec": 290, "resolved": 40, "open": 10}),
                         (code, said["findings"], said["to"]))
        run = json.loads((PLUGIN_ROOT / upgrade.ACTIONS_DIR / f"{ID}.json").read_text())["run"]
        self.assertEqual("specs", run[0])
        self.assertEqual(340, self.ok(*run[1:])["findings"])
        after = GitBackend(self.path).list_findings(closed=True)
        self.assertEqual((sorted(self.held), []), (after["ids"], after["unreadable"] + after["both"]))
        for row in after["open"] + after["closed"]:
            before = self.held[row["id"]]
            for field in ("title", "effect", "severity", "source"):
                self.assertEqual(before[field], row[field])
        self.assertEqual(35, self.ok("findings", "--count")["open"])
        self.assertEqual(40, self.ok("findings", "--spec", "2")["count"])
        view = GitBackend(self.path)._view()
        self.assertEqual({"_findings": 35, "_findings-log": 330, "_findings-closed": 15}, {
            folder: sum(p.startswith(f"{elements.ELEMENTS_ROOT}/{folder}/") for p in view)
            for folder in ("_findings", "_findings-log", "_findings-closed")})
        tip = self.remote_tip()
        self.assertEqual({"ok": True, "findings": 0, "to": {}}, self.ok(*run[1:]))
        self.assertEqual((tip, upgrade.DONE), (self.remote_tip(), self.answer()))

    def test_the_reads_answer_the_same_before_after_and_twice(self):
        self.hold({"spec": 6, "open": 4, "repair": 2, "dismissed": 3})
        one = next(i for i, f in self.held.items() if f["status"]["state"] == "spec")
        reads = (("findings",), ("findings", "--count"), ("findings", "--closed"), ("findings", one),
                 ("findings", "--spec", "1"), ("findings", "--state", "spec"), ("show", "1"))
        before = [self.ok(*argv) for argv in reads]
        self.assertEqual(6, before[0]["count"])
        self.assertEqual(6, self.ok("findings-settle")["findings"])
        for time in ("first", "second"):
            for argv, said in zip(reads, before):
                with self.subTest(time=time, argv=argv):
                    self.assertEqual(said, self.ok(*argv))

    def test_a_repository_with_no_store_owes_nothing(self):
        bare = pathlib.Path(self.tmp) / "bare"
        _sh(self.tmp, "init", "--quiet", str(bare))
        code, said = self.fresh("findings-log", root=str(bare))
        self.assertEqual((0, 0), (code, said["findings"]))

    def test_the_check_writes_nothing(self):
        self.hold({"spec": 3})
        tip = self.remote_tip()
        self.assertEqual(1, self.fresh("findings-log")[0])
        self.assertEqual(tip, self.remote_tip())


if __name__ == "__main__":
    unittest.main()
