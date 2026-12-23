"""Free text the store keeps refuses an e-mail through one check, and a git remote is none
(spec 2845)."""
from __future__ import annotations

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import okrs, roles

ADDRESS = "ana.souza@example.test"
REMOTE = "git@github.com:acme/site.git"

class TheSharedCheck(unittest.TestCase):
    def test_a_git_remote_is_no_e_mail(self):
        for text in (REMOTE, f"cloned from {REMOTE}", f"({REMOTE})", f"`{REMOTE}`",
                     "git@ssh.dev.azure.com:v3/org/project/repo"):
            with self.subTest(text=text):
                self.assertFalse(okrs.has_email(text))
                self.assertIsNone(roles.check_override(
                    "po", text, "plan", {"actions": {"plan": ["po"]}}))

    def test_an_address_is_still_one(self):
        for text in (ADDRESS, f"ask {ADDRESS}: today", f"{ADDRESS}:x", "git@example.test",
                     "git@example.test: hello", f"{REMOTE} by {ADDRESS}", f"{REMOTE}/{ADDRESS}",
                     "x.git@example.test:path"):
            with self.subTest(text=text):
                self.assertTrue(okrs.has_email(text))


if __name__ == "__main__":
    unittest.main()
