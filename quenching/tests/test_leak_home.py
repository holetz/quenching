"""The home the path patterns are built from, on a system that names it in `USERPROFILE` (spec
3220). The user here is invented, and every path is assembled at run time."""
from __future__ import annotations

import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.common import leak

SEP = chr(92)
PROFILE = SEP.join(("C:", "Users", "zed"))
FORMS = (PROFILE, PROFILE.replace(SEP, "/"), PROFILE.replace(SEP, SEP * 2), "C--Users-zed")


class WindowsHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.denylist = pathlib.Path(tmp.name, "denylist.txt")
        patcher = mock.patch.dict(os.environ, {"USERPROFILE": PROFILE,
                                               leak.DENYLIST_ENV: str(self.denylist)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("HOME", None)

    def labels(self) -> list[list[str]]:
        pats = leak.patterns(generic_only=True)
        return [[f.label for f in leak.scan_text("f", f"see {form} now", pats)] for form in FORMS]

    def test_without_a_home_the_profile_gives_the_path_patterns(self):
        self.assertEqual([["home-path"]] * 3 + [["home-slug"]], self.labels())

    def test_with_both_each_is_judged(self):
        home = "/home/" + "amy"
        with mock.patch.dict(os.environ, {"HOME": home}):
            self.assertEqual([["home-path"]] * 3 + [["home-slug"]], self.labels())
            self.assertEqual(["home-path"], [f.label for f in leak.scan_text(
                "f", home, leak.patterns(generic_only=True))])

    def test_a_bare_drive_or_no_profile_gives_no_pattern(self):
        for value in ("", "C:" + SEP, "/"):
            with mock.patch.dict(os.environ, {"USERPROFILE": value}):
                self.assertEqual({}, leak.path_patterns(), value)

    def test_a_store_write_and_a_message_get_the_path_shortened(self):
        text = f"log at {PROFILE}{SEP}x.log"
        self.assertEqual((f"log at ~{SEP}x.log", []), leak.guard_text(text))
        self.assertEqual(f"log at ~{SEP}x.log", leak.shown_error(text))

    def test_a_listed_term_inside_the_profile_path_still_refuses_the_write(self):
        self.denylist.write_text("zed\n", encoding="utf-8")
        _, findings = leak.guard_text(f"log at {PROFILE}{SEP}x.log")
        self.assertEqual({"home-path", "denylist:1"}, {f.label for f in findings})


if __name__ == "__main__":
    unittest.main()
