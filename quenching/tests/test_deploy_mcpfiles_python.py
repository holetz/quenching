"""`QUENCHING_PYTHON` in the registered `.mcp.json`: the machine names its own interpreter, the
tracked file stays the same everywhere, and without the variable the server runs the prefix it ran
before. OpenCode, Codex and the hook line keep the literal prefix."""

import json
import pathlib
import subprocess
import sys
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.deploy import mcpfiles, settings  # noqa: E402

ARGV = ["python3", ".agents/quenching/assets/bin/cq", "mcp"]


class TheClaudeEntry(unittest.TestCase):
    def entry(self, argv):
        return json.loads(mcpfiles.merged(mcpfiles.CLAUDE, None, argv))["mcpServers"]["quenching"]

    def test_a_one_word_prefix_reads_the_variable_with_the_prefix_as_default(self):
        entry = self.entry(ARGV)
        self.assertEqual("${QUENCHING_PYTHON:-python3}", entry["command"])
        self.assertEqual(ARGV[1:], entry["args"])

    def test_a_prefix_of_several_words_stays_literal(self):
        self.assertEqual("py", self.entry(["py", "-3", *ARGV[1:]])["command"])

    def test_without_the_variable_the_command_is_the_prefix_of_today(self):
        command = self.entry(ARGV)["command"]
        self.assertEqual("python3", mcpfiles.expand_command(command, {}))
        self.assertEqual("python3", mcpfiles.expand_command(command, {"QUENCHING_PYTHON": ""}))
        self.assertEqual("C:/py/python.exe", mcpfiles.expand_command(
            command, {"QUENCHING_PYTHON": "C:/py/python.exe"}))

    def test_the_expanded_command_starts_the_interpreter_on_this_machine(self):
        command = mcpfiles.expand_command(self.entry(ARGV)["command"],
                                          {"QUENCHING_PYTHON": sys.executable})
        done = subprocess.run([command, "-c", "print('ok')"], capture_output=True, text=True)
        self.assertEqual("ok", done.stdout.strip())

    def test_a_rewrite_is_idempotent(self):
        once = mcpfiles.merged(mcpfiles.CLAUDE, None, ARGV)
        self.assertEqual(once, mcpfiles.merged(mcpfiles.CLAUDE, once, ARGV))


class TheOtherHarnessesKeepTheLiteralPrefix(unittest.TestCase):
    """Codex's `config.toml` expands nothing: a variable there would break every machine that does
    not set it. OpenCode takes `{env:QUENCHING_PYTHON}` (epic 2690), without a default."""

    def test_opencode_and_codex(self):
        opencode = json.loads(mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV))
        self.assertEqual(["{env:QUENCHING_PYTHON}", *ARGV[1:]],
                         opencode["mcp"]["quenching"]["command"])
        self.assertEqual("legacy", opencode["mcp"]["quenching"]["protocol"])
        codex = mcpfiles.merged(mcpfiles.CODEX, None, ARGV)
        self.assertIn('command = "python3"', codex)
        self.assertNotIn("QUENCHING_PYTHON", codex)

    def test_the_hook_line_never_carries_a_shell_expansion(self):
        # PowerShell reads `${X:-y}` as a drive-qualified variable and fails: the hook line stays
        # polyglot with the literal prefix.
        command = settings.dispatch_command(["deny-claude-coauthor"], ["python3"], deadline=25)
        self.assertTrue(command.startswith("python3 -I -c "))
        self.assertNotIn("$", command)


class TheWarning(unittest.TestCase):
    def test_a_prefix_that_does_not_run_names_the_variable(self):
        mcpfiles.forget_probes()
        self.addCleanup(mcpfiles.forget_probes)
        warning = mcpfiles.unrunnable_warning(["quenching-no-such-python"])
        self.assertIn("QUENCHING_PYTHON", warning)
        self.assertIn("bootstrap.py --write", warning)


if __name__ == "__main__":
    unittest.main()
