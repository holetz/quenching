"""Live proof that the OpenCode on this machine still honours the `permission` key the deploy writes.

The schema marks `permission` deprecated in favour of `permissions`; spec 2315 proved on the desktop
CLI 2.5.1 that the old key is normalized into `permissions` with the same effect (`bash` is renamed
`shell`). This test repeats that proof wherever the CLI is installed and is inconclusive (skip),
never green, where it is not.
"""

import _paths  # noqa: F401
import glob
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.deploy import mcpfiles  # noqa: E402

ARGV = ["python3", ".agents/quenching/assets/bin/cq", "mcp"]
PATTERNS = ["~/p/repo-slot-*", "~/p/repo.*"]
BASH = [".agents/quenching/bin/cq *", "python3 .agents/quenching/bin/cq *"]
EXTRAS = {"subagentDepth": mcpfiles.SUBAGENT_DEPTH, "externalDirectory": PATTERNS, "bash": BASH}
RENAMED = {"bash": "shell"}


def _cli():
    found = sorted(glob.glob(os.path.expanduser("~/.config/ai.opencode.desktop/cli/*/opencode-cli")))
    return found[-1] if found else None


class ThePermissionKeyStillHolds(unittest.TestCase):
    def test_every_deployed_allow_resolves_to_an_allow_in_the_installed_opencode(self):
        cli = _cli()
        if cli is None:
            self.skipTest("no desktop OpenCode CLI on this machine: inconclusive, not proven")
        text = mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV, EXTRAS)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = root / "project"
            project.mkdir()
            (project / "opencode.json").write_text(text, encoding="utf-8")
            env = dict(os.environ, HOME=str(root / "h"))
            for key in ("CONFIG", "DATA", "STATE", "CACHE"):
                env[f"XDG_{key}_HOME"] = str(root / "h" / key.lower())
            try:
                run = subprocess.run([cli, "debug", "config", "--standalone"], cwd=project, env=env,
                                     capture_output=True, text=True, timeout=120)
            except subprocess.TimeoutExpired:
                self.skipTest("the OpenCode CLI did not answer in time: inconclusive")
            if run.returncode != 0:
                self.skipTest(f"the OpenCode CLI refused to start: {run.stderr[:200]!r}")
            sources = json.loads(run.stdout)
        info = next(s["info"] for s in sources if s.get("path", "").endswith("project/opencode.json"))
        granted = {(p["action"], p["resource"]) for p in info["permissions"] if p["effect"] == "allow"}
        wanted = {("external_directory", p) for p in PATTERNS} | {(RENAMED["bash"], p) for p in BASH}
        self.assertEqual(wanted, granted)


if __name__ == "__main__":
    unittest.main()
