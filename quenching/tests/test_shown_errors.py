"""What an error message may show: no whole home path, also when `$HOME` is a symlink."""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import random
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _timing import assert_linear
from quenching.common import leak
from quenching.common import remote as remotes
from quenching.common.leak import normalize_paths, shown_error
from quenching.components import bench_cycle
from quenching.git import commit, preflight, promotion, pull
from quenching.specs.backends import azure, github


class LinkedHome(unittest.TestCase):
    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-home-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.real = os.path.join(tmp, "real", "ana")
        self.link = os.path.join(tmp, "ana")
        os.makedirs(self.real)
        try:
            os.symlink(self.real, self.link)
        except OSError:
            self.skipTest("no symlinks here")
        patcher = mock.patch.dict(os.environ, {"HOME": self.link, "USERPROFILE": self.link})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_both_spellings_of_the_home_are_rewritten(self):
        self.assertEqual("'~/r.git' and ~/w", normalize_paths(f"'{self.real}/r.git' and {self.link}/w"))

    def test_a_longer_name_is_another_directory(self):
        for text in (self.real + "2/x", self.link + "2/x"):
            self.assertEqual(text, normalize_paths(text))


class ThirdPartyErrors(unittest.TestCase):
    HOME = "/home/quenching-fixture"
    SAID = "cannot read /home/quenching-fixture/.config/x for https://ana:tok3n@host.invalid/r"

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"HOME": self.HOME, "USERPROFILE": self.HOME})
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_clean(self, text):
        self.assertNotIn(self.HOME, text)
        self.assertNotIn("tok3n", text)
        self.assertIn("~/.config/x", text)          # what the person needs to fix it stays
        self.assertIn("host.invalid/r", text)

    def test_the_first_line_of_a_gh_and_an_az_error(self):
        self.assert_clean(github.gh_refusal("reading", 1, "", self.SAID)["message"])
        self.assert_clean(azure.az_refusal("reading", 1, "", "ERROR: " + self.SAID)["message"])

    def test_a_timeout_that_names_its_arguments(self):
        boom = subprocess.TimeoutExpired(["gh", "pr", "create", "--body-file", self.HOME + "/.config/x",
                                          "https://ana:tok3n@host.invalid/r"], 1)
        with mock.patch("subprocess.run", side_effect=boom):
            code, _, err = pull._tool("gh", "pr", "create")
            self.assertEqual(127, code)
            self.assert_clean(err)
        with mock.patch("subprocess.run", side_effect=OSError(self.SAID)):
            self.assert_clean(pull._tool("gh", "x")[2])
            self.assert_clean(preflight._tool(".", "gh", "x")[2])

    def test_the_answer_of_a_successful_call_is_left_as_the_host_wrote_it(self):
        done = subprocess.CompletedProcess([], 0, self.HOME + "/x", "")
        with mock.patch("subprocess.run", return_value=done):
            self.assertEqual(self.HOME + "/x", pull._tool("gh", "api")[1])


class BareTokens(unittest.TestCase):
    # Built here, so no tracked line has the shape of a token.
    BODY = "a1B2" * 10
    PAT = "abcd" * 13

    def test_a_token_with_no_url_is_masked_and_the_rest_stays(self):
        for prefix in ("ghp_", "gho_", "ghs_", "github_pat_"):
            self.assertEqual("bad token *** here", shown_error(f"bad token {prefix}{self.BODY} here"))
        for scheme in ("token", "Bearer", "Basic"):
            self.assertEqual(f"Authorization: {scheme} ***",
                             shown_error(f"Authorization: {scheme} {self.BODY}"))
        for named in ("AZURE_DEVOPS_EXT_PAT=", "the PAT ", "token: ", "personal access token is "):
            self.assertEqual(named + "***", shown_error(named + self.PAT))
            self.assertEqual(named + "***", shown_error(named + self.PAT + "ab" * 16))

    def test_ordinary_text_is_left_as_it_came(self):
        for text in ("commit " + "0f" * 20 + " not found", "token " + "0f" * 20 + " is a sha",
                     "tree " + "ab" * 32, "run 12345678-90ab-cdef-1234-567890abcdef failed",
                     "file " + self.PAT + " is missing",
                     "cannot read cXVlbmNoaW5nLWEtbG9uZy1maWxlLW5hbWUtaW4tYmFzZTY0.json",
                     "Authorization: token expired", "set GH_TOKEN or run `gh auth login`"):
            self.assertEqual(text, shown_error(text))

    def test_a_password_and_an_authorization_with_no_scheme(self):
        value = "a1B2" * 6
        self.assertEqual("password=*** rest", shown_error(f"password={value} rest"))
        self.assertEqual("https://h/?PGPASSWORD='***'", shown_error("https://h/?PGPASSWORD='hunter2'"))
        self.assertEqual("Authorization: ***", shown_error(f"Authorization: {value}"))
        self.assertEqual("password:***", shown_error(f"password:{value}"))

    def test_ordinary_words_about_passwords_and_authorization_stay(self):
        for text in ("set password=<value> and retry", "password=$DB_PASSWORD", "the password = prompt",
                     "Authorization: AuthorizationFailedForThisUser", "Authorization: required",
                     "Authorization: see " + "docs" + "/authentication-setup", "invalid password: account locked"):
            self.assertEqual(text, shown_error(text))

    def test_a_url_login_that_holds_password_is_read_before_the_mask(self):
        value, long = "Zq7" * 4, "k9" * 2500
        for head in (value, long):
            for separator in (":password:", ":password="):
                said = shown_error(f"fatal: https://{head}{separator}x@h.test/r")
                self.assertNotIn(head, said, separator)
                self.assertNotIn("h.test", said)        # the mask took the `@host` before, and still does
        self.assertNotIn(value, shown_error(f"{value}:password:x@h.test: denied"))
        # A login that takes the word the mask needs shows nothing the mask hid.
        self.assertNotIn(value, shown_error(f"https://password=@{value}"))

    def test_a_password_after_a_blank_or_between_quotes_is_hidden_whole(self):
        value = "Zq7" * 4
        for head in ("password: ", "password= ", "PGPASSWORD:\t"):
            self.assertEqual(f"{head}*** rest", shown_error(f"{head}{value} rest"))
        self.assertEqual("password: *** rest", shown_error("password: kx#vw rest"))
        for quote in "\"'":
            said = shown_error(f"password={quote}um {value} &; dois{quote} rest")
            self.assertEqual(f"password={quote}***{quote} rest", said)
            self.assertEqual(f"password: {quote}***{quote}", shown_error(f"password: {quote}um dois{quote}"))
            self.assertEqual(f"password={quote}***", shown_error(f"password={quote}um {value}"))
        self.assertNotIn(value, shown_error(f'password="a \\" {value}" rest'))
        # A quoted value that holds `password=` does not hide the one that follows it.
        self.assertNotIn(value, shown_error(f'password="abc password="{value}"'))
        for text in ("password: não informado", "password: (empty)", "password: <value>",
                     'password: "$VAR"', "'password=' is not set", "password: ***"):
            self.assertEqual(text, shown_error(text))

    def test_a_token_glued_to_another_is_hidden_with_it(self):
        self.assertEqual("***", shown_error("glpat-" + "A" * 8 + "-ghp_" + "B" * 36))

    def test_tokens_glued_together_show_nothing_the_patterns_hid_one_by_one(self):
        def as_before(text):                # every token read on the text as it came, then the names
            text = leak._masked(text, leak._BARE_TOKENS)
            for pattern in leak._NAMED_SECRETS:
                text = pattern.sub(r"\1***", text)
            hidden = bytearray(len(text))
            remotes._logins(text, hidden)
            return "".join(c for c, gone in zip(text, hidden) if not gone)

        def inside(shown, before):
            left = iter(before.replace("*", ""))
            return all(char in left for char in shown.replace("*", ""))

        heads = ("ghp_", "github_pat_", "AKIA", "sk-ant-", "sk-proj-", "xoxb-", "glpat-")
        pieces = heads + ("A" * 8, "B" * 16, "c1" * 18, "-", "_", ".", " ", "password=", "token ",
                          "Authorization: ", "https://", "@", ":", "/", "'", '"')
        rng = random.Random(2847)
        for _ in range(3000):
            text = "".join(rng.choices(pieces, k=rng.randint(2, 9)))
            self.assertTrue(inside(shown_error(text), as_before(text)), repr(text))

    def test_the_quote_that_closes_a_cited_name_opens_no_value(self):
        for text in ("error: pathspec 'password=' did not match any file(s) known to 'git'",
                     'missing value for "password=" (see "gh help")',
                     "can't read '--password:' from 'config'", 'say "enter password: " then "ok"'):
            self.assertEqual(text, shown_error(text))
        for head in ("", "can't log in: ", "'a' ", "'password=' "):
            self.assertEqual(f"{head}password='***' rest", shown_error(f"{head}password='two words' rest"))
        self.assertEqual('password: "***"', shown_error('password: "two words"'))

    def test_the_time_of_the_mask_grows_with_the_length_not_its_square(self):
        for head, unit in (("the pat", " "), ("token", " "), ("token", "\t"), ("authorization", " "),
                           ("authorization:", " "), ("password=", " "), ("", "a"), ("", "1"), ("", ":"),
                           ("", "a_"), ("", "ghp_-"), ("", "password="), ("https://", "a"),
                           ("https://a:password:", "a"),
                           ("password:", " "), ("password: ", "a"), ("", "password: a "), ("", "password=\""),
                           ("", "password: 'x "), ("password=\"", "\\"), ("", "password=\" "), ("", "authorization:"),
                           ("@ ", "'a:"), ("@ ", '"a:'), ("@ ", "(a:"), ("@ ", "a://:"), ("@ ", "a://a:/"),
                           ("", "\x1b"), ("", "\x1b["), ("", "\x1b]"), ("\x1b", " "), ("\x1b[", "1;"),
                           ("", "\x9d"), ("", "\x90a"), ("\x1b[0mghp_ ", "a\x00"),
                           ("-----BEGIN " + "PRIVATE KEY-----\n", " "), ("-----BEGIN " + "PRIVATE KEY-----", " a"),
                           ("-----BEGIN " + "PRIVATE KEY-----\n", "a" * 20 + " "),
                           ("-----BEGIN " + "PRIVATE KEY-----", "\n"), ("-----BEGIN " + "PRIVATE KEY-----", "\n \t"),
                           ("-----BEGIN " + "PRIVATE KEY-----", "\nAbc: "), ("", "-----BEGIN " + "PRIVATE KEY-----\n")):
            with self.subTest(head=head, unit=unit):
                assert_linear(self, shown_error,
                              lambda size: head + unit * (size // len(unit)), 4000)

    def test_the_local_origin_of_a_failed_repo_view_is_shortened(self):
        home = "/home/quenching-fixture"
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), \
                mock.patch.object(github, "_gh_result", return_value=(1, "", "no repository", 1)), \
                mock.patch.object(github, "_gh_run"), \
                mock.patch.object(github, "_git", return_value=home + "/work/origin.git\n"):
            got = github.resolve_github_repo(".")[2]
        self.assertEqual(("sp-gh-repo-unresolved", "~/work/origin.git"), (got["code"], got["remote"]))
        self.assertNotIn(home, got["message"])


# Assembled at run time, each with the part that must not show: a literal would be a finding.
_BODY = "a1B2c3D4e5F6g7H8i9J0" * 2
KINDS = {kind: (lead + _BODY, _BODY) for kind, lead in (
    ("classic", "ghp_"), ("oauth", "gho_"), ("fine", "github_" + "pat_"), ("anthropic", "sk-" + "ant-"),
    ("openai", "sk-" + "proj-"), ("slack", "xox" + "b-"), ("gitlab", "gl" + "pat-"),
    ("bearer", "Authorization: Bearer "), ("password", "pass" + "word="))}
KINDS["aws"] = ("AKIA" + "ABCDEFGH23456789", "ABCDEFGH2345")
KINDS["azure"] = ("token " + "a1b2" * 13, "a1b2a1b2")
KINDS["url"] = ("https://ana:" + _BODY + "@host.invalid/r", _BODY)

_C1 = [chr(code) for code in range(0x80, 0xA0)]
_C0 = [chr(code) for code in (*range(9), *range(11, 32), 127)]
# Complete sequences, 7 and 8 bit, and what a control alone or a broken sequence looks like.
SEQUENCES = ["\x1b[31m", "\x1b[0m", "\x1b[1;38;5;196m", "\x1b[K", "\x9b31m", "\x1b(B", "\x1bc",
             "\x1b]0;title\x07", "\x1b]8;;x\x1b\\", "\x9d0;title\x9c", "\x1bPq\x1b\\",
             "\x1bXs\x1b\\", "\x1b^s\x1b\\", "\x1b_s\x1b\\", "\x90q\x9c", "\x98s\x9c", "\x9es\x9c",
             "\x9fs\x9c"]
BROKEN = ["\x1b", "\x1b ", "\x1b[", "\x1b]", "\x1bP", "\x1b\\"]


class ControlSequences(unittest.TestCase):
    def test_no_token_shows_with_a_control_before_inside_or_after_it(self):
        for kind, (text, secret) in KINDS.items():
            at = text.index(secret) + len(secret) // 2
            for control in (*SEQUENCES, *_C0, *_C1, *BROKEN):
                for where, made in (("before", f"x{control}{text}"), ("alone", control + text),
                                    ("inside", text[:at] + control + text[at:]),
                                    ("after", f"{text}{control}x")):
                    # A broken sequence leaves its own letters, which no reading takes out.
                    if control in BROKEN and len(control) > 1 and where != "after":
                        continue
                    shown = shown_error(made)
                    left = shown.replace("***", " ")
                    if secret[:8] in left or secret[-8:] in left:
                        self.fail(f"{kind} {where} {control!r}: {shown!r}")

    def test_what_the_text_hid_with_no_control_read_stays_hidden(self):
        # `develop` masked the text as it came: a boundary a control gave must still be one.
        for text, secret in KINDS.values():
            for before in (*_C0, *_C1, *SEQUENCES, *BROKEN, "x\x1b ", "x\x1b[31", "x\x1bP"):
                made = before + text
                if not any(pattern.search(made) for pattern in leak._BARE_TOKENS.values()):
                    continue
                self.assertNotIn(secret[-8:], shown_error(made), ascii(made))

    def test_a_control_is_a_space_and_lines_tabs_and_accents_are_kept(self):
        self.assertEqual("a\tb \nerro: não é possível\n",
                         remotes.without_credentials("a\tb\r\nerro: não é possível\n"))
        self.assertEqual("a b c ", remotes.without_credentials("a\x1b[31mb\x00c\x1b]0;t\x07"))
        self.assertEqual(" hp ", remotes.without_credentials("\x1bhp\x1b"))
        self.assertEqual(" ]0;title\nfatal: x", remotes.without_credentials("\x1b]0;title\nfatal: x"))


class PrivateKeys(unittest.TestCase):
    BEGIN = "-----BEGIN " + "RSA PRIVATE KEY-----"
    END = "-----END " + "RSA PRIVATE KEY-----"
    ONE, TWO = "MIIEowIBAAKCAQEA0x1y2z3+4/5", "Q29udGVudCBvZiBhIGtleQ=="

    def test_a_private_key_block_whole_or_cut_is_masked(self):
        lines = (self.BEGIN, self.ONE, self.TWO, self.END)
        for text in ("\n".join(lines), "\n".join(lines[:3]), "  \n".join(lines), "  \r\n".join(lines),
                     "  \n".join(lines[:3]), " ".join(lines), "".join(lines), " ".join(lines[:3]),
                     self.BEGIN + self.ONE, '"' + "\\n".join(lines) + '"'):
            with self.subTest(text=text):
                shown = shown_error(f"a\n{text}")
                self.assertNotIn("MIIE", shown)
                self.assertNotIn("Q29u", shown)
        self.assertTrue(shown_error("\n".join((*lines, "fatal: x"))).endswith("\nfatal: x"))

    def test_ordinary_text_about_keys_is_left_as_it_came(self):
        for text in (f"{self.BEGIN} not found in the file", "MONKEY=1 CACHE_KEY=linux-x86",
                     "PRIMARY_KEY=id on branch feature/KEY=abc", '{"body": "API_KEY=abc", "n": 1}'):
            with self.subTest(text=text):
                self.assertEqual(text, shown_error(text))


class OtherQuotedOutput(unittest.TestCase):
    TOKEN = "ghp_" + "a1B2" * 9

    def failed(self):
        return subprocess.CompletedProcess([], 1, "", f"hook said {self.TOKEN}")

    def test_the_promotion_refusal_quotes_no_token(self):
        with mock.patch.object(promotion, "_run", return_value=self.failed()), \
                self.assertRaises(Exception) as stop:
            promotion._commit(".", [], "abc", "1")
        said = repr(vars(stop.exception))
        self.assertIn("hook said ***", said)
        self.assertNotIn(self.TOKEN, said)

    def test_a_failed_git_add_quotes_no_token(self):
        with mock.patch.object(commit, "_git", return_value=self.failed()), \
                mock.patch.object(commit, "_listed", side_effect=[[], ["x"]]), \
                mock.patch.object(commit, "_refused", side_effect=lambda _, message, code: message):
            self.assertEqual("git add failed: hook said ***", commit._stage(".", ["x"], True))

    def test_the_bench_fixture_quotes_no_token(self):
        cycle = mock.Mock(repo=".", env=None)
        with mock.patch("subprocess.run", return_value=self.failed()), \
                self.assertRaisesRegex(RuntimeError, r"hook said \*\*\*"):
            bench_cycle.Cycle.git(cycle, "status")


if __name__ == "__main__":
    unittest.main()
