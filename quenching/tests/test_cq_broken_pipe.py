"""A reader that closes the pipe ends `cq` in silence with exit 141."""
import _paths  # noqa: F401
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"


@unittest.skipIf(os.name == "nt", "Windows reports a closed pipe as OSError, not SIGPIPE")
class BrokenPipe(unittest.TestCase):
    def closed_after(self, read: int, *argv: str) -> tuple[int, bytes]:
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen([sys.executable, str(CQ), *argv], stdout=subprocess.PIPE,
                                    stderr=err)
            proc.stdout.read(read)
            proc.stdout.close()
            code = proc.wait(timeout=60)
            err.seek(0)
            return code, err.read()

    def test_a_long_answer_cut_midway(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = pathlib.Path(tmp, "big.md")
            doc.write_text("## Big\n\n" + "a line of prose\n" * 20000, encoding="utf-8")
            self.assertEqual(self.closed_after(60, "components", "read", str(doc),
                                               "--sections", "Big", "--json"), (141, b""))

    def test_a_short_answer_that_only_fails_on_flush(self):
        self.assertEqual(self.closed_after(0, "modules"), (141, b""))

    def test_an_exit_from_argparse(self):
        self.assertEqual(self.closed_after(0, "--help"), (141, b""))


if __name__ == "__main__":
    unittest.main()
