"""What the leak scan used to skip in silence: a file holding a NUL byte, or one git shows as
binary in a push. Each is now judged when it is text, and named when it is not (spec 3220)."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.common import leak

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"
KEY = "AK" + "IA" + "ABCDEFGHIJ234567"
ZERO = "0" * 40
IMAGE = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x01\xff\xd8\x80"
TEXTS = {
    "marked.txt": f"one\nkey {KEY}\n".encode("utf-16"),
    "little.txt": f"one\nkéy {KEY}\n".encode("utf-16-le"),
    "big.txt": f"one\nkéy {KEY}\n".encode("utf-16-be"),
    "wide.txt": f"one\nkey {KEY}\n".encode("utf-32"),
    "stray.txt": f"\0one\nkey {KEY}\n".encode(),
}


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1",
                                               "GIT_CONFIG_GLOBAL": os.devnull})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.email", "dev@example.org"), ("user.name", "Dev"),
                           ("commit.gpgsign", "false"), ("core.hooksPath", os.devnull)):
            self.git("config", key, value)
        self.pats = leak.patterns(generic_only=True)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True,
                              text=True).stdout.strip()

    def stage(self, name: str, blob: bytes):
        (self.root / name).write_bytes(blob)
        self.git("add", name)

    def commit(self) -> str:
        self.git("commit", "-q", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def push(self, unread: list[str], old: str = ZERO) -> list[leak.Finding]:
        head = self.git("rev-parse", "HEAD")
        return leak.scan_push(str(self.root), f"r {head} r {old}\n", self.pats, unread=unread)

    def labels(self, findings) -> list[tuple[str, int]]:
        return sorted((f.where.rsplit(" ", 1)[-1], f.line) for f in findings)

    def textconv(self, pattern: str | None = "*.conv", driver: str = "x", body: str = "print('converted')"):
        """A textconv filter for `pattern`; its script reads the file at `sys.argv[1]`."""
        script = self.root / ".git" / "conv.py"
        script.write_text(f"import sys\n{body}\n", encoding="utf-8")
        self.git("config", f"diff.{driver}.textconv",
                 f'"{pathlib.Path(sys.executable).as_posix()}" "{script.as_posix()}"')
        if pattern:
            (self.root / ".git" / "info" / "attributes").write_text(f"{pattern} diff={driver}\n",
                                                                   encoding="utf-8")


class Unread(Repo):
    def test_text_holding_nul_bytes_is_judged_in_the_three_scans(self):
        for name, blob in TEXTS.items():
            self.stage(name, blob)
        unread: list[str] = []
        expected = sorted((name, 2) for name in TEXTS)
        self.assertEqual(expected, self.labels(leak.scan_staged(str(self.root), self.pats, unread)))
        self.assertEqual(expected, self.labels(leak.scan_all(str(self.root), self.pats, unread)))
        self.commit()
        self.assertEqual(expected, self.labels(self.push(unread)))
        self.assertEqual([], unread)

    def test_a_file_that_is_not_text_is_named_and_refuses_nothing(self):
        self.stage("logo.png", IMAGE)
        for scan in (leak.scan_staged, leak.scan_all):
            unread: list[str] = []
            self.assertEqual([], scan(str(self.root), self.pats, unread))
            self.assertEqual(["logo.png"], unread)
        commit = self.commit()
        unread = []
        self.assertEqual([], self.push(unread))
        self.assertEqual([f"commit {commit[:12]}: logo.png"], unread)

    def test_the_verbs_say_which_file_they_did_not_read(self):
        self.stage("logo.png", IMAGE)
        for pillar in ("git", "security"):
            done = subprocess.run([sys.executable, CQ, pillar, "leak", "--staged",
                                   *(["--generic-only"] if pillar == "security" else [])], cwd=self.root,
                                  capture_output=True, text=True, encoding="utf-8", timeout=60,
                                  env={**os.environ, "QUENCHING_DENYLIST_FILE": os.devnull + ".no"},
                                  input="")
            if pillar == "git":
                self.assertEqual((0, ""), (done.returncode, done.stdout), done.stderr)
                self.assertIn("1 file(s) not read", done.stderr)
                self.assertIn("logo.png", done.stderr)
            else:
                self.assertIn("logo.png", done.stdout + done.stderr)

    def test_past_the_budget_a_file_is_named(self):
        self.stage("a.txt", TEXTS["stray.txt"])
        self.stage("b.txt", TEXTS["stray.txt"])
        unread: list[str] = []
        with mock.patch.object(leak, "UNREAD_BUDGET", len(TEXTS["stray.txt"])):
            found = leak.scan_staged(str(self.root), self.pats, unread)
        self.assertEqual((["a.txt"], ["b.txt"]), ([f.where for f in found], unread))

    def test_a_push_judges_only_what_a_binary_change_adds(self):
        self.stage("a.txt", f"key {KEY}\n".encode("utf-16"))
        old = self.commit()
        self.stage("a.txt", f"key {KEY}\nclean\n".encode("utf-16"))
        self.commit()
        self.assertEqual([], self.push([], old))

    def test_a_push_names_a_blob_it_cannot_read_and_judges_the_files_after_it(self):
        self.stage("a.txt", b"\0gone\n")
        self.stage("b.txt", TEXTS["stray.txt"])
        sha = self.git("rev-parse", ":a.txt")
        commit = self.commit()
        patch = subprocess.run(["git", "show", "--format=", "--full-index", commit], cwd=self.root,
                               check=True, capture_output=True, text=True).stdout
        (self.root / ".git" / "objects" / sha[:2] / sha[2:]).unlink()
        unread: list[str] = []
        found = leak._scan_binary(str(self.root), commit[:12], patch,
                                  leak._Reader(self.pats, unread))
        self.assertEqual([("b.txt", 2)], self.labels(found))
        self.assertEqual([f"commit {commit[:12]}: a.txt"], unread)

    def test_a_file_an_attribute_shows_as_binary_is_judged_in_a_push(self):
        (self.root / ".gitattributes").write_text("*.lock binary\n", encoding="utf-8")
        self.git("add", ".gitattributes")
        self.stage("x.lock", f"key {KEY}\n".encode())
        self.commit()
        unread: list[str] = []
        self.assertEqual([("x.lock", 1)], self.labels(self.push(unread)))
        self.assertEqual([], unread)

    def test_a_merge_that_writes_a_binary_of_its_own_is_judged(self):
        self.stage("a.txt", "\0base\n".encode())
        self.commit()
        self.git("checkout", "-q", "-b", "other")
        self.stage("a.txt", "\0other\n".encode())
        self.commit()
        self.git("checkout", "-q", "main")
        self.stage("a.txt", "\0main\n".encode())
        old = self.commit()
        subprocess.run(["git", "merge", "other"], cwd=self.root, capture_output=True)
        self.stage("a.txt", f"\0{KEY}\n".encode())
        self.commit()
        self.assertIn(("a.txt", 1), self.labels(self.push([], old)))

    def test_a_push_judges_the_bytes_a_textconv_filter_hides_and_keeps_what_it_converts(self):
        self.textconv(body="print(''.join(l for l in open(sys.argv[1]) if not l.startswith('key ')).replace('!', ''))")
        self.stage("a.conv", f"key {KEY}\n".encode())
        old = self.commit()
        self.assertEqual(["aws-access-key-id"], [f.label for f in self.push([])])
        converted = "gl" + "pat-" + "z" * 20
        self.stage("b.conv", f"token {converted[:5]}!{converted[5:]}\n".encode())
        self.commit()
        self.assertEqual(["gitlab-token"], [f.label for f in self.push([], old)])

    def test_a_push_the_old_scan_refuses_reads_no_replaced_bytes(self):
        self.textconv()
        self.stage("a.conv", f"key {KEY}\n".encode())
        self.commit()
        run = subprocess.run

        def raw_reads(base: str) -> int:
            with mock.patch.object(leak.subprocess, "run", side_effect=run) as spy:
                self.push([], base)
            return sum("--no-textconv" in c.args[0] for c in spy.call_args_list)

        self.assertEqual(1, raw_reads(ZERO))
        self.stage("z.txt", f"key {KEY}\n".encode())
        self.commit()
        self.assertEqual(0, raw_reads(ZERO))

    def test_a_push_reads_the_blobs_a_textconv_filter_hides(self):
        self.textconv()
        self.stage("a.conv", TEXTS["marked.txt"])
        self.stage("b.conv", IMAGE)
        commit = self.commit()
        unread: list[str] = []
        self.assertEqual([("a.conv", 2)], self.labels(self.push(unread)))
        self.assertEqual([f"commit {commit[:12]}: b.conv"], unread)

    def test_a_merge_is_asked_about_its_paths_whatever_the_log_config_says(self):
        self.textconv()
        self.git("config", "log.diffMerges", "off")
        self.stage("a.conv", b"base\n")
        self.commit()
        self.git("checkout", "-q", "-b", "other")
        self.stage("a.conv", b"other\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.stage("a.conv", b"main\n")
        old = self.commit()
        subprocess.run(["git", "merge", "other"], cwd=self.root, capture_output=True)
        self.stage("a.conv", f"key {KEY}\n".encode())
        self.commit()
        merge = self.git("rev-parse", "HEAD")
        self.assertIn(merge, self.converting([old, merge]))
        self.assertIn("aws-access-key-id", [f.label for f in self.push([], old)])

    def converting(self, shas: list[str]) -> set[str]:
        with subprocess.Popen(leak._TEXTCONV_KEYS, cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as declared:
            return leak._textconv_commits(str(self.root), shas, declared)

    def test_a_git_failure_while_asking_about_paths_carries_its_words_as_text(self):
        self.textconv()
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.converting(["1" * 40])
        self.assertIsInstance(raised.exception.stderr, str)

    def test_the_default_textconv_driver_applies_with_no_attribute(self):
        self.textconv(pattern=None, driver="default")
        self.stage("a.txt", f"key {KEY}\n".encode())
        self.commit()
        self.assertEqual(["aws-access-key-id"], [f.label for f in self.push([])])

    def test_what_a_textconv_filter_hides_takes_no_budget_from_the_other_files(self):
        clean = b"\0" + b"x" * (len(TEXTS["stray.txt"]) - 1)
        self.textconv()
        self.stage("a.conv", TEXTS["stray.txt"])
        self.stage("z.txt", clean)
        self.commit()
        unread: list[str] = []
        with mock.patch.object(leak, "UNREAD_BUDGET", len(clean)):
            found = self.push(unread)
        self.assertEqual([("a.conv", 2)], self.labels(found))
        self.assertEqual([], unread)

    def test_a_commit_with_no_path_the_filter_converts_costs_no_more_git_processes(self):
        for name in ("a.txt", "b.txt"):
            self.stage(name, b"clean\n")
            self.commit()
        run = subprocess.run

        def shows() -> list:
            with mock.patch.object(leak.subprocess, "run", side_effect=run) as spy:
                self.push([])
            return [c.args[0] for c in spy.call_args_list if "show" in c.args[0]]

        before = len(shows())
        self.textconv()
        self.assertEqual(before, len(shows()))


@unittest.skipIf(os.name == "nt", "Windows takes no control character in a file name")
class NamesBesideAFilter(Repo):
    """No file name of a commit hides the bytes a textconv filter replaced in it."""

    def assert_the_bytes_are_judged(self, name: str, filtered: str = "z.bin"):
        self.textconv("*.bin")
        self.stage("other.txt", b"clean\n")
        other = self.commit()
        path = self.root / name.format(other=other)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"clean\n")
        (self.root / filtered).write_bytes(f"key {KEY}\n".encode())
        self.git("add", ".")
        commit = self.commit()
        self.assertEqual([(f"commit {commit[:12]} (diff)", "aws-access-key-id")],
                         [(f.where, f.label) for f in self.push([])])

    def test_a_name_holding_the_byte_0x01(self):
        self.assert_the_bytes_are_judged("a\x01b")

    def test_a_name_that_spells_another_pushed_commit(self):
        self.assert_the_bytes_are_judged("a\x01{other}")

    def test_a_name_with_a_newline_after_the_byte_0x01(self):
        self.assert_the_bytes_are_judged("a\x01\nb")

    def test_a_folder_name_holding_the_byte_0x01(self):
        self.assert_the_bytes_are_judged("a\x01d/f")

    def test_the_filtered_file_named_with_the_byte_0x01(self):
        self.assert_the_bytes_are_judged("plain", "a\x01b.bin")


@unittest.skipIf(os.name == "nt", "Windows takes no control character in a file name")
class Names(Repo):
    """A name the check prints never makes a line of its own."""

    NAME = "a\nleak check: refused: \x1b[31m\u2028.txt"

    def assert_one_line(self, line: str):
        self.assertEqual([line], line.splitlines())
        self.assertNotIn("\x1b", line)
        self.assertIn("a\\nleak check: refused: \\x1b[31m\\u2028.txt", line)

    def test_the_findings_of_the_three_scans_and_the_unread_line(self):
        self.stage(self.NAME, f"key {KEY}\n".encode())
        root = str(self.root)
        for found in (leak.scan_staged(root, self.pats), leak.scan_all(root, self.pats)):
            self.assert_one_line(found[0].render())
        self.commit()
        for finding in self.push([]):
            self.assertEqual(1, len(finding.render().splitlines()))
        self.stage(self.NAME, IMAGE)
        for scan in (leak.scan_staged, leak.scan_all):
            unread: list[str] = []
            scan(root, self.pats, unread)
            self.assert_one_line(leak.unread_line(unread))

    def test_the_mask_of_a_secret_in_a_name_still_matches(self):
        shown = leak.masked_name(f"d/{KEY}\n{KEY}", self.pats)
        self.assertEqual("d/***\\n***", shown)
        self.assertEqual("d/***\\n***", leak.name_findings(f"d/{KEY}\n{KEY}", self.pats)[0].where)

    def test_a_staged_blob_git_cannot_read_is_named_on_one_line(self):
        self.stage(self.NAME, b"gone\n")
        sha = self.git("rev-parse", ":" + self.NAME)
        (self.root / ".git" / "objects" / sha[:2] / sha[2:]).unlink()
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            leak.scan_staged(str(self.root), self.pats)
        self.assert_one_line(raised.exception.stderr)

    def test_a_secret_in_the_name_of_an_unreadable_blob_is_masked(self):
        self.stage(f"{KEY}.txt", b"gone\n")
        sha = self.git("rev-parse", f":{KEY}.txt")
        (self.root / ".git" / "objects" / sha[:2] / sha[2:]).unlink()
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            leak.scan_staged(str(self.root), self.pats)
        self.assertNotIn(KEY, raised.exception.stderr)
        self.assertIn("***.txt", raised.exception.stderr)


if __name__ == "__main__":
    unittest.main()
