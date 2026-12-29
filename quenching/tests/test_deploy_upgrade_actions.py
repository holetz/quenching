"""`--actions` and `--settle-actions`: the recorded list asked again, nothing run but checks."""
from __future__ import annotations

import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import upgrade
from quenching.common.deploy import MANIFEST
from quenching.deploy import cli as deploy_cli
from quenching.deploy import upgrade as deploy_upgrade

import test_deploy_upgrade as base


class Actions(base.Base):
    def recorded(self) -> None:
        self.ship("1-run", base.action("command"))
        self.ship("2-read", base.action("agent"))
        self.installed()
        self.assertEqual(self.deploy("--write")[0], 0)

    def test_listing_prints_the_command_line_runs_it_not_and_writes_nothing(self):
        self.recorded()
        before = base.snapshot(self.target)
        code, payload = self.deploy("--actions")
        self.assertEqual(code, 1)
        self.assertEqual(base.snapshot(self.target), before)
        command = payload["upgrade"]["actions"][0]["command"]
        self.assertEqual(command, f"{deploy_upgrade.LAUNCHER} config init --write")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            deploy_cli.main(["--target", str(self.target), "--actions"])
        self.assertIn(f"run: {command}", out.getvalue())
        self.assertIn("--settle-actions", out.getvalue())

    def test_only_checks_start_a_process(self):
        self.recorded()
        real = deploy_upgrade.subprocess.run
        started = []

        def spy(argv, *args, **kwargs):
            started.append(argv)
            return real(argv, *args, **kwargs)

        with mock.patch.object(deploy_upgrade.subprocess, "run", spy):
            self.deploy("--actions")
            self.deploy("--settle-actions")
        checks = [argv for argv in started if argv[0] == sys.executable]
        self.assertTrue(checks)
        self.assertEqual({tuple(argv[2:]) for argv in checks}, {("config", "check", "--json")})

    def test_settling_in_the_main_checkout_names_what_is_done_and_the_next_write_drops_it(self):
        self.recorded()
        self.state("1-run", "2-read", "9-gone")
        self.ship("1-run", base.action("command", **base.ALREADY_DONE))
        before = base.snapshot(self.target)
        code, payload = self.deploy("--settle-actions")
        self.assertEqual((code, payload["settled"], payload["written"]), (1, ["1-run"], False))
        self.assertEqual(base.snapshot(self.target), before, "the main checkout stays clean")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            deploy_cli.main(["--target", str(self.target), "--settle-actions"])
        self.assertIn("1-run (the next `cq deploy --write`", out.getvalue())
        self.assertEqual(self.deploy("--write")[0], 0)
        self.assertEqual(self.listed(), ["2-read", "9-gone"])

    def test_an_action_that_applies_again_is_asked_again(self):
        self.recorded()
        self.ship("1-run", base.action("command", **base.ALREADY_DONE))
        self.assertEqual(self.deploy("--settle-actions")[1]["settled"], ["1-run"])
        self.ship("1-run", base.action("command"))
        for argv in (("--actions",), ("--check",), (), ("--write",)):
            found = self.deploy(*argv)[1]["upgrade"]["actions"]
            self.assertEqual([item["id"] for item in found], ["1-run", "2-read"], argv)

    def test_an_old_list_is_left_to_the_next_write(self):
        self.recorded()
        self.state()
        old = self.old_list("1-run", "2-read")
        before = old.read_text()
        self.ship("1-run", base.action("command", **base.ALREADY_DONE))
        self.assertEqual(self.deploy("--settle-actions")[1]["settled"], ["1-run"])
        self.assertEqual(old.read_text(), before)
        self.assertEqual(self.deploy("--write")[0], 0)
        self.assertEqual((old.exists(), self.listed()), (False, ["2-read"]))

    def test_a_manifest_with_no_list_is_asked_what_its_version_reached(self):
        self.ship("1-old", base.action(version="0.9.0"))
        self.ship("2-now", base.action(version="1.0.0", **base.ALREADY_DONE))
        self.ship("3-later", base.action(version="2.0.0"))
        self.ship("4-next", base.action())
        self.installed()
        self.unmark()
        code, payload = self.deploy("--actions")
        self.assertEqual((code, [i["id"] for i in payload["upgrade"]["actions"]]), (1, ["1-old"]))
        self.assertEqual(self.deploy("--settle-actions")[1]["settled"], [], "2-now was no record")
        self.assertEqual(self.deploy("--write")[0], 0)
        self.assertEqual(self.listed(), ["1-old", "3-later", "4-next"])

    def test_an_unknown_check_withholds_steps_and_line(self):
        self.recorded()
        (self.target / ".agents/quenching.json").unlink()
        found = self.deploy("--actions")[1]["upgrade"]["actions"]
        self.assertEqual({(item["status"], item["exit"]) for item in found}, {("unknown", 2)})
        self.assertFalse(any("command" in item or "do" in item for item in found))

    def test_nothing_recorded_and_an_unreadable_list(self):
        self.ship("1-run", base.action("command"))
        self.installed()
        self.assertEqual(self.deploy("--actions")[0], 0)
        self.assertEqual(self.deploy("--settle-actions")[0], 0)
        self.assertIsNone(self.listed())
        (self.target / upgrade.PENDING_LIST).write_text("not json")
        for flag in ("--actions", "--settle-actions"):
            code, payload = self.deploy(flag)
            self.assertEqual((code, payload["code"]), (2, "ct-upgrade-state"))
        (self.target / upgrade.PENDING_LIST).unlink()
        (self.target / MANIFEST).write_text("<<<<<<< HEAD")
        for flag in ("--actions", "--settle-actions"):
            code, payload = self.deploy(flag)
            self.assertEqual((code, payload["code"]), (2, "ct-upgrade-state"))
            self.assertIn(MANIFEST, payload["message"])

    def test_there_is_no_flag_that_runs_an_action(self):
        options = deploy_cli._parser()._option_string_actions
        self.assertNotIn("--run-action", options)


if __name__ == "__main__":
    unittest.main()
