"""Free text the store keeps refuses an e-mail through one check, and a git remote is none
(spec 2845)."""
from __future__ import annotations

import json
import os
import pathlib
import random
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _timing import assert_linear
from quenching.mcp import cli as mcp_cli
from quenching.specs import okrs, roles
from quenching.specs.commands import task as task_mod
from quenching.specs.parse.fields import has_email, redact_email
from _bare_store import BareStore

ADDRESS = "ana.souza@example.test"
REMOTE = "git@github.com:acme/site.git"
SPEC = ("---\ntitle: One\ndate: 2026-12-01\n---\n\n## Problem\n\nx\n\n## Tasks\n\n### 1. A\n\n"
        "- [ ] 1.1 Do it\n      files: a.py\n- [x] 1.2 Done\n      files: b.py\n")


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


class TheExemption(unittest.TestCase):
    def test_only_the_user_git_at_the_start_of_a_term_is_set_aside(self):
        for text in ("ana%git@example.com:x", "ana=git@example.com:x", "ana!git@example.com:x",
                     "ana'git@example.com:x", "ana/git@example.com:x", "ana@git@example.com:x",
                     'ana"git@example.com:x', "ssh://git@example.com:22/x",
                     "url=git@example.com:x"):
            with self.subTest(text=text):
                self.assertTrue(has_email(text))

    def test_a_remote_needs_a_path_after_the_colon(self):
        for tail in (",", ".", ")", '"', "`", "..", "/", ",x"):
            with self.subTest(tail=tail):
                self.assertTrue(has_email(f"git@example.com:{tail}"))

    def test_the_forms_a_remote_is_written_in_pass(self):
        for text in (REMOTE, f"'{REMOTE}'", f'"{REMOTE}"', f"[{REMOTE}]", f"<{REMOTE}>",
                     f"(`{REMOTE}`)", f'url="{REMOTE}"', f"de\n{REMOTE}",
                     "git@example.com:/srv/repo", "git@example.com:~ana/repo",
                     "git@example.com:./repo"):
            with self.subTest(text=text):
                self.assertFalse(has_email(text))


class TheScpRemoteOfAnotherUser(unittest.TestCase):
    """A plain user and a path with a `/` or a `.git` end make an address of git, not an e-mail
    (spec 3405)."""

    def test_the_address_passes(self):
        for text in ("deploy@host.example.test:repo/site.git", "ssh_ci@host.example.test:/srv/repo",
                     "clone deploy@host.example.test:site.git now", "`ci-1@10.example.test:~ana/repo`"):
            with self.subTest(text=text):
                self.assertFalse(has_email(text))

    def test_what_is_in_doubt_stays_an_e_mail(self):
        for text in (f"mailto:{ADDRESS}", "mailto:deploy@host.example.test:a/b",
                     f"{ADDRESS}:repo/site.git", "ana+x@example.test:a/b", "Ana@example.test:a/b",
                     "ana@example.test: a/b", "ana@example.test:today", "ana@example.test:22/repo",
                     "ana@example.test:22", "ssh://ana@example.test:22/repo",
                     "ana@example.test:x.github.io"):
            with self.subTest(text=text):
                self.assertTrue(has_email(text))


class TheLinearTime(unittest.TestCase):
    """CPU time and a ratio between two sizes, so a loaded runner changes nothing (spec 2863)."""

    SMALL = 50_000

    @staticmethod
    def rule(text):
        has_email(text)
        redact_email(text)

    def test_the_time_grows_with_the_length_not_its_square(self):
        for name, make in (("no-at", lambda n: "a" * n), ("domain", lambda n: "a@" + "a" * n),
                           ("local", lambda n: "a" * n + "@a"),
                           ("labels", lambda n: "a@" + "a." * (n // 2)),
                           ("all-ats", lambda n: "@" * n), ("ats", lambda n: "a@" * (n // 2)),
                           ("remotes", lambda n: " git@a:" * (n // 8)),
                           ("dots", lambda n: "git@a:" + "." * n),
                           ("invisible", lambda n: "a@" + "a\u200b" * (n // 2)),
                           ("x-labels", lambda n: "a@1" + ".x" * (n // 2) + "y"),
                           ("numbers", lambda n: "a@" + "1." * (n // 2) + "b")):
            with self.subTest(name=name):
                assert_linear(self, self.rule, make, self.SMALL)

    def test_the_measure_refuses_a_quadratic_rule(self):
        def quadratic(text):
            for start in range(0, len(text), 20):
                text[start:].count("@")

        with self.assertRaises(AssertionError):
            assert_linear(self, quadratic, lambda n: "@" * n, self.SMALL)


class TheGluedAndTheInvisible(unittest.TestCase):
    """Spec 2854."""

    def test_an_address_glued_to_a_number_is_one(self):
        for tail in ("-2026", "2", ".2026", "_2026", "-v2", ".com2"):
            with self.subTest(tail=tail):
                self.assertTrue(has_email(f"ana@example.com{tail}"))
                self.assertEqual("<e-mail>", redact_email(f"ana@example.com{tail}"))

    def test_the_named_version_forms_are_no_address(self):
        for text in ("react@18.x", "react@v4.x.x", "pkg@1.0.0-alpha.beta", "pkg@1.0.0.tar.gz",
                     "bump react@18.x.", "react@18.x\u200b"):
            with self.subTest(text=text):
                self.assertFalse(has_email(text))
                self.assertEqual(text, redact_email(text))

    def test_what_was_refused_still_is(self):
        for text in ("ana@example.c", "ana@1.2.example.com", "ana@1.0.0-x.example.com",
                     "ana@18.x.example.com", "ana@example.c\u200b1", "ana@163.com"):
            with self.subTest(text=text):
                self.assertTrue(has_email(text))

    def test_an_invisible_character_in_the_domain_hides_nothing(self):
        for mark in ("\u00ad", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"):
            for text in (f"ana@{mark}example.com", f"ana@exam{mark}ple{mark}",
                         f"ana@example{mark}.com", f"ana@example.{mark}com"):
                with self.subTest(text=ascii(text)):
                    self.assertTrue(has_email(text if text.count(".") else text + ".com"))


class TheGluedAddresses(unittest.TestCase):
    """Spec 2854: whatever glues two addresses, no part of either stays."""

    LOCALS = ("ana", "bob", "carla.souza", "dora+x")
    DOMAINS = ("example.com", "example.org", "exemplo.com.br")
    JOINTS = ("", "-", ".", "_", "1", "2", "-2026", "+", ",", ";", ":", "/", "|", "=", "'", "(",
              " ", "@", ".@", "\u200b", "\u00ad", "\ufeff", "\u200b@", "\u200b-\u2060")

    def assert_nothing_stays(self, text):
        out = redact_email(text)
        self.assertFalse(has_email(out), ascii(out))
        self.assertNotRegex(out.replace("<e-mail>", ""), "[a-z]", ascii(text))

    def test_the_cases_the_review_found(self):
        for joint in ("\u200b", "-", "2"):
            with self.subTest(joint=ascii(joint)):
                self.assert_nothing_stays(f"ana@example.com{joint}bob@example.org")

    def test_generated_chains(self):
        rng = random.Random(2854)
        for _ in range(5000):
            parts = []
            for _ in range(rng.randint(2, 5)):
                address = f"{rng.choice(self.LOCALS)}@{rng.choice(self.DOMAINS)}"
                if rng.random() < 0.3:
                    cut = rng.choice([i for i in range(1, len(address))])
                    if address[cut - 1] != "@" or rng.random() < 0.5:
                        address = address[:cut] + rng.choice("\u200b\u00ad") + address[cut:]
                parts += [address, rng.choice(self.JOINTS)]
            text = "".join(parts)
            with self.subTest(text=ascii(text)):
                self.assert_nothing_stays(text)

    def test_a_domain_shaped_like_a_pre_release_is_one(self):
        for text in ("ana@1.0.0-beta.example.com", "ana@1.0.0-alpha.example.com.br",
                     "ana@1.0.0-rc.1.example.com"):
            with self.subTest(text=text):
                self.assertTrue(has_email(text))
        for text in ("pkg@1.0.0-alpha.beta", "pkg@1.0.0-rc.1", "pkg@1.0.0-beta-dev.2"):
            with self.subTest(text=text):
                self.assertFalse(has_email(text))


class TheDomain(unittest.TestCase):
    def test_a_version_or_a_number_is_no_address(self):
        for text in ("react@18.2.0", "@types/node@18.0.1", "actions/checkout@v4.1.1",
                     "deploy@10.0.0.1", "pkg@1.0.0-beta", "bump react@18.2.0."):
            with self.subTest(text=text):
                self.assertFalse(has_email(text))
                self.assertEqual(text, redact_email(text))
                self.assertIsNone(roles.check_override(
                    "po", text, "plan", {"actions": {"plan": ["po"]}}))

    def test_a_domain_ending_in_letters_is_one(self):
        for text in ("ssh ana@example.com", "u:p@db.example.com", "_ana@example.com_",
                     "\u201cana@example.com\u201d", "ana@example.com\u2014hoje",
                     "ana@b_c.example.com", "ana@exemplo.com.br.", "ana@example.xn--p1ai",
                     "react@18.2.0 ana@example.com"):
            with self.subTest(text=text):
                self.assertTrue(has_email(text))


class TheVerbs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, ".agents"))
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"specs": {}}, fh)
        self.backend = BareStore()
        self.backend.create_spec("plans", SPEC)
        patcher = mock.patch.object(task_mod, "open_backend", return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, verb: str, **args):
        return mcp_cli.surface().call_tool(
            "specs_write", {"verb": verb, "spec": "1", **args}, self.root, None)

    def text(self) -> str:
        return self.backend.read_specs(["1"])["1"]["text"]

    def assert_refused(self, payload, failed):
        self.assertEqual((True, "sp-email-in-text"), (failed, payload["code"]))
        self.assertNotIn("ana", json.dumps(payload))
        self.assertEqual(SPEC, self.text())

    def test_task_reason_with_an_e_mail_writes_nothing_and_is_not_repeated(self):
        for action, task in (("block", "1.1"), ("descope", "1.1"), ("uncheck", "1.2"),
                             ("check", "1.1")):
            with self.subTest(action=action):
                self.assert_refused(*self.call("task", action=action, task=task,
                                               reason=f"ask {ADDRESS}"))

    def test_discover_with_an_e_mail_writes_nothing_and_is_not_repeated(self):
        for text in (f"ask {ADDRESS}", f"## owner {ADDRESS}"):
            with self.subTest(text=text):
                self.assert_refused(*self.call("discover", text=text))

    def test_a_git_remote_goes_through_both(self):
        payload, failed = self.call("discover", text=f"mirror at {REMOTE}")
        self.assertFalse(failed, payload)
        payload, failed = self.call("task", action="block", task="1.1",
                                    reason=f"no access to {REMOTE}")
        self.assertFalse(failed, payload)
        self.assertEqual(2, self.text().count(REMOTE))


if __name__ == "__main__":
    unittest.main()
