"""`warn-git-add-all.py` — the PreToolUse guard that flags blanket staging without ever blocking."""

import json
import pathlib
import subprocess
import sys
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "warn-git-add-all.py"


def run(command):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    done = subprocess.run([sys.executable, str(HANDLER)], input=payload, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class TheStagingWarning(unittest.TestCase):
    def test_it_warns_on_blanket_staging(self):
        for command in ("git add -A", "git add --all", "git add .", "cd x && git add . && git status",
                        "git -C repo add -A", "git --git-dir=.git add -A", "git --no-pager -C r add --all",
                        "git --git-dir .git --work-tree . add .", "GIT_DIR=x git add --all", "true;git add .",
                        "make && git -c core.x=1 add . | cat", "ls\ngit add .",
                        "git commit -m 'a\nb' && git add -A"):
            with self.subTest(command=command):
                out = run(command)
                self.assertIn("/quenching-git commit", out["systemMessage"])
                self.assertEqual("PreToolUse", out["hookSpecificOutput"]["hookEventName"])
                self.assertNotIn("permissionDecision", out["hookSpecificOutput"])

    def test_it_stays_silent_on_everything_else(self):
        for command in ("git add file.py", "git add ./docs/a.md", "git add src/", "git status", "ls"):
            with self.subTest(command=command):
                self.assertEqual({}, run(command))

    def test_it_warns_when_a_command_skips_the_git_hooks(self):
        for command in ("git commit --no-verify -m wip", "git push --no-verify origin main",
                        "git commit -n -m wip", "git commit -n",
                        "git -c core.hooksPath=/dev/null commit -m wip",
                        'git commit -nm "x"', "git commit -anm x", "git commit -a -n",
                        "git --no-pager commit -n -m x", "git -ccore.hooksPath=/dev/null commit -m x",
                        "git --git-dir=.git -c core.hooksPath=/dev/null commit -m x",
                        "git --config-env=core.hooksPath=HOOKS commit -m x",
                        "git commit -u -n -m x", "git commit -S -n -m x", "git commit -uno -n -m x"):
            with self.subTest(command=command):
                out = run(command)
                self.assertIn("skips the repository's git hooks", out["systemMessage"])
                self.assertIn("leak and identity gates", out["hookSpecificOutput"]["additionalContext"])
                self.assertNotIn("permissionDecision", out["hookSpecificOutput"])

    def test_both_rules_report_in_one_answer(self):
        out = run("git add . && git commit --no-verify -m wip")
        self.assertIn("/quenching-git commit", out["systemMessage"])
        self.assertIn("skips the repository's git hooks", out["systemMessage"])

    def test_lookalikes_of_the_bypass_stay_silent(self):
        for command in ("git push -n origin main", "git add -n .x", "git log --no-walk",
                        "git config core.hooksPath .agents/quenching/assets/githooks",
                        "echo no-verify", "git commit -mn", "git commit -m n", "git commit -m x -F note.txt",
                        "git --no-pager log -n 3", "git --git-dir=.git commit -m x",
                        "git commit -uno -m x", "git commit -Sn -m x"):
            with self.subTest(command=command):
                self.assertNotIn("skips", run(command).get("systemMessage", ""))

    def test_a_message_that_only_mentions_the_bypass_stays_silent(self):
        for command in ("git commit -m 'never use --no-verify'", 'echo "git commit -n"',
                        "git commit -m 'skip -n and core.hooksPath=x'"):
            with self.subTest(command=command):
                self.assertEqual({}, run(command))

    def test_it_stays_silent_on_text_that_only_mentions_it(self):
        for command in ('echo "git add ."', "printf 'never git add -A'",
                        "git commit -m 'stop using git add --all'",
                        "cat <<'EOF' > notes.md\nnever git add .\nEOF", "grep -r 'git add .' docs"):
            with self.subTest(command=command):
                self.assertEqual({}, run(command))

    def test_an_unparseable_command_keeps_the_regex_verdict(self):
        out = run("git add . 'unterminated")
        self.assertIn("/quenching-git commit", out["systemMessage"])

    def test_it_exits_zero_on_garbage(self):
        done = subprocess.run([sys.executable, str(HANDLER)], input="{garbage", capture_output=True, text=True)
        self.assertEqual(0, done.returncode)
        self.assertEqual({}, json.loads(done.stdout))


class TheFastPathCost(unittest.TestCase):
    """The fast path answers what its two regexes answered, in one pass over the raw event (2473)."""

    BLANKET = r"git[^|;&\n]* add +(-A|--all|\.)([^A-Za-z0-9_./-]|$)"
    BYPASS = r"git[^\n]*(--no-verify|\s-[A-Za-z]*n|core\.hookspath=)"
    ATOMS = ("git", "GIT", "G\u0130t", "g\u0131t", " add ", " add  ", "-A", "--all", ".", "./x", " -n", " -an",
             "\t-mn", "--no-verify", "core.hooksPath=", "CORE.HOOKSPATH=", "|", ";", "&", "\n", "\\n", " ",
             "x", "-", "a", "\r", "commit", "/")

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("warn_git_add_all_cost", HANDLER)
        self.body = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.body)

    def test_the_fast_path_answers_what_the_regexes_answered(self):
        import random
        import re
        blanket, bypass = re.compile(self.BLANKET), re.compile(self.BYPASS, re.I)
        body = self.body
        rng = random.Random(2473)
        for _ in range(20000):
            text = "".join(rng.choice(self.ATOMS) for _ in range(rng.randint(0, 14)))
            self.assertEqual(bool(blanket.search(text)),
                             body._fast(text, body.BLANKET_STRETCH, body.BLANKET_REST, body.GIT), repr(text))
            self.assertEqual(bool(bypass.search(text)),
                             body._fast(text, body.BYPASS_STRETCH, body.BYPASS_REST, body.GIT_ANY_CASE),
                             repr(text))

    def test_ten_thousand_git_lines_take_one_pass(self):
        import time
        command = "git push --force origin HEAD\n" + "git rebase origin/develop\n" * 10000
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        start = time.monotonic()
        self.assertEqual({}, self.body.decide(raw))
        # the regexes took ~45 s here: quadratic in the number of `git`
        self.assertLess(time.monotonic() - start, 5)
        flagged = self.body.decide(json.dumps({"tool_input": {"command": command + "git add -A\n"}}))
        self.assertIn("/quenching-git commit", flagged["systemMessage"])


if __name__ == "__main__":
    unittest.main()
