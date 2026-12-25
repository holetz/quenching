"""No test patches `time.sleep` itself: `subprocess` and other tests' threads pace on it."""
import _paths  # noqa: F401
import pathlib
import re
import unittest

GLOBAL_SLEEP = re.compile(r"""patch(?:\.object)?\(\s*(?:[\w.]*\btime,\s*["']sleep["']|["'][\w.]*\btime\.sleep["'])""")


class NoGlobalSleepPatch(unittest.TestCase):
    def test_every_fake_sleep_is_the_modules_own(self):
        here = pathlib.Path(__file__)
        found = [path.name for path in sorted(here.parent.glob("*.py"))
                 if path != here and GLOBAL_SLEEP.search(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
