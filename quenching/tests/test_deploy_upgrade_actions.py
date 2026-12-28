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

    def test_settle_drops_what_is_done_and_keeps_the_unknown_id(self):
        self.recorded()
        self.state("1-run", "2-read", "9-gone")
        self.ship("1-run", base.action("command", **base.ALREADY_DONE))
        code, payload = self.deploy("--settle-actions")
        self.assertEqual((code, payload["settled"], self.listed()),
                         (1, ["1-run"], ["2-read", "9-gone"]))
        self.ship("2-read", base.action(**base.ALREADY_DONE))
        self.state("2-read")
        self.assertEqual((self.deploy("--actions")[0], self.listed()), (0, ["2-read"]))
        self.assertEqual((self.deploy("--settle-actions")[0], self.listed()), (0, None))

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

    def test_there_is_no_flag_that_runs_an_action(self):
        options = deploy_cli._parser()._option_string_actions
        self.assertNotIn("--run-action", options)


if __name__ == "__main__":
    unittest.main()
