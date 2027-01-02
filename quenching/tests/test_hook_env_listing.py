"""The key listing the `.env` refusal recommends prints names alone, over a value of several lines too,
and the guard lets that whole command pass (spec 3405)."""
import pathlib
import shlex
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  (temp root and git isolation)
from test_hook_guard_shell import run

BEGIN = "-----BEGIN PRIVATE" + " KEY-----"
END = "-----END PRIVATE" + " KEY-----"
BODY = ("c2VjcmV0c2VjcmV0", "QUJDREVG==", "TAIL=")
ENV = "\n".join((
    "A=1", "# B=2", "export C = 'one line'", f'KEY="{BEGIN}', *BODY, END + '"', "AFTER=x",
    f"PEM={BEGIN}", *BODY, END, "ESC=\"a\\\"", *BODY, '"', "BACK=`a", *BODY, "`", 'Q="a\\\\"',
    "DIR='C:\\dir\\'", f"ONE='{BEGIN}", *BODY, END + "'", "LAST=")) + "\n"
NAMES = ["A", "C", "KEY", "AFTER", "PEM", "ESC", "BACK", "Q", "DIR", "ONE", "LAST"]


class TheRecommendedListing(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = pathlib.Path(holder.name)
        (self.root / ".env").write_text(ENV, encoding="utf-8")

    def recommended(self) -> str:
        reason = run("cat .env", self.root)["hookSpecificOutput"]["permissionDecisionReason"]
        return reason.split("list the keys only with `", 1)[1].split("`, test one with", 1)[0]

    def test_the_guard_lets_the_listing_it_recommends_pass(self):
        self.assertEqual({}, run(self.recommended(), self.root))

    def test_it_prints_the_names_and_no_piece_of_a_value(self):
        command = shlex.split(self.recommended())
        found = [name for name in ("awk", "mawk", "gawk") if shutil.which(name)]
        if not found:
            self.skipTest("no awk on this machine")
        for name in found:
            with self.subTest(awk=name):
                done = subprocess.run([name, *command[1:]], cwd=self.root, capture_output=True, text=True,
                                      check=True)
                self.assertEqual(NAMES, done.stdout.split())


if __name__ == "__main__":
    unittest.main()
