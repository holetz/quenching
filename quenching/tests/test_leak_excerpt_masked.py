"""The leak gate's excerpt names where and what, never the matched text itself.

Samples are assembled at run time so this file does not trip the gate it tests."""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import leak

CPF = "123.456" + ".789-09"
PAT = "dapi" + "0123456789abcdef" * 2


class ExcerptMasked(unittest.TestCase):
    def test_matched_text_is_masked_and_context_kept(self) -> None:
        text = f"first\nowner cpf {CPF} registered\n"
        found = leak.scan_text("a.md", text, dict(leak.GENERIC_PATTERNS))
        self.assertEqual(1, len(found))
        finding = found[0]
        self.assertNotIn(CPF, finding.excerpt)
        self.assertEqual("brazilian-cpf", finding.label)
        self.assertEqual(2, finding.line)
        self.assertIn("owner cpf", finding.excerpt)
        self.assertIn("registered", finding.excerpt)
        self.assertNotIn(CPF, finding.render())

    def test_second_secret_on_the_line_is_masked_too(self) -> None:
        text = f"cpf {CPF} token {PAT} end"
        found = leak.scan_text("a.md", text, dict(leak.GENERIC_PATTERNS))
        self.assertEqual({"brazilian-cpf", "databricks-pat"}, {f.label for f in found})
        for finding in found:
            self.assertNotIn(CPF, finding.excerpt)
            self.assertNotIn(PAT, finding.excerpt)
            self.assertIn("end", finding.excerpt)

    def test_zero_width_match_does_not_break_the_excerpt(self) -> None:
        text = "plain text 7"
        found = leak.scan_text("a.md", text, {"empty": re.compile(r"(?=7)"), "digit": re.compile("7")})
        self.assertEqual(2, len(found))
        self.assertTrue(all("plain text" in f.excerpt for f in found))


class PathMasked(unittest.TestCase):
    """A content finding shows the path masked, as the finding about a name does (spec 3338)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.git("init", "-q")
        self.git("config", "user.email", "dev@example.org")
        self.git("config", "user.name", "Dev")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True,
                              text=True).stdout

    def check(self, found: list, secrets: list, count: int) -> None:
        self.assertEqual(count, len(found), [f.where for f in found])
        for secret in secrets:
            for finding in found:
                self.assertNotIn(secret, finding.render())
                self.assertNotIn(secret, str(finding.as_dict()))

    def test_staged_all_and_push_show_no_secret_of_a_file_or_folder_name(self) -> None:
        # Two names that read alike once masked are still two findings.
        secrets = ["dapi" + digit * 32 for digit in "01"]
        root = pathlib.Path(self.root)
        for secret in secrets:
            (root / secret).mkdir()
            (root / secret / "plain.txt").write_text(f"t = {PAT}\n", encoding="utf-8")
            (root / f"{secret}.bin").write_bytes(f"\0\0 t = {PAT}\n".encode())
        self.git("add", "-A")
        pats = dict(leak.GENERIC_PATTERNS)
        self.check(leak.scan_staged(self.root, pats), secrets, 4)
        self.check(leak.scan_all(self.root, pats), secrets, 4)
        self.git("commit", "-q", "--no-verify", "-m", "c")
        sha = self.git("rev-parse", "HEAD").strip()
        pushed = leak.scan_push(self.root, f"refs/heads/m {sha} refs/heads/m {leak.ZERO_SHA}\n", pats)
        # The text files share the patch's one finding per added line; each binary is its own.
        self.check(pushed, secrets, 4)


class LooseApostrophe(unittest.TestCase):
    def test_a_loose_apostrophe_before_a_quoted_password_hides_nothing_from_the_mask(self) -> None:
        from quenching.common import leak
        for head in ("the ' mark ", "rock 'n roll ", "' "):
            for quote in "'\"":
                said = leak.shown_error(f"{head.replace(chr(39), quote)}password={quote}um segredo longo{quote} rest")
                self.assertNotIn("segredo", said, said)
                self.assertNotIn("longo", said, said)
        self.assertEqual("error: 'password=' did not match", leak.shown_error("error: 'password=' did not match"))


if __name__ == "__main__":
    unittest.main()
