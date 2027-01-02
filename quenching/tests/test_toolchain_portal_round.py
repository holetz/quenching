"""`scripts/portal_round.py`: the throwaway store is served without a browser, and `round` without
playwright says what is missing."""
from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import http.client
import io
import json
import os
import pathlib
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from _portal_serve import light_seed  # noqa: E402
from quenching.specs import roles  # noqa: E402
from scripts import portal_round  # noqa: E402


def _get(url: str, path: str, cookie: str = "") -> tuple[int, str, bytes]:
    at = urlsplit(url)
    connection = http.client.HTTPConnection(at.hostname, at.port, timeout=30)
    try:
        connection.request("GET", path, headers={"Cookie": cookie} if cookie else {})
        reply = connection.getresponse()
        return reply.status, (reply.getheader("Set-Cookie") or "").split(";")[0], reply.read()
    finally:
        connection.close()


def _bytes(path: pathlib.Path) -> bytes:
    with contextlib.suppress(OSError):
        return path.read_bytes()
    return b""


# `serve` over the light store, in a process that cannot remove what it leaves behind.
SERVE = [sys.executable, str(pathlib.Path(__file__).with_name("_portal_serve.py")), "serve"]


class PortalRound(unittest.TestCase):
    def test_serve_seeds_a_store_the_portal_reads_and_removes_it_after(self):
        with portal_round.served() as (project, payload):
            url = payload["url"]
            start = "/?" + urlsplit(url).query
            status, cookie, _ = _get(url, start)
            self.assertLess(status, 400)
            self.assertEqual(401, _get(url, start)[0], "the nonce works once")
            status, _, body = _get(url, "/api/panels/tarefas/board", cookie)
            self.assertEqual(200, status)
            self.assertIn(portal_round.SPECS[0].encode(), body)
            self.assertIn(b'"unsent": null', _get(url, "/api/send", cookie)[2])
            portal_round._configure(project, "en")
            self.assertIn(b'<html lang="en">', _get(url, "/", cookie)[2])
        self.assertFalse(project.exists())

    def test_a_hosted_store_is_served_over_postgres_with_the_writes_it_opens(self):
        if not (os.environ.get("QUENCHING_TEST_PG_BIN") or shutil.which("initdb")):
            self.skipTest("no Postgres: set QUENCHING_TEST_PG_BIN")
        for writes, opens in (("", False), ("capture", True)):
            with self.subTest(writes=writes), portal_round.served(writes) as (project, payload):
                self.assertFalse((project / ".git").exists())
                self.assertEqual("postgres", json.loads((project / ".agents/quenching.json").read_text())["backend"])
                status, _, body = _get(payload["url"], "/api/panels/tarefas/board")
                self.assertEqual(200, status, body)
                self.assertIn(portal_round.SPECS[0].encode(), body)
                frame = json.loads(_get(payload["url"], "/api/frame")[2])
                self.assertEqual(opens, not frame["read_only"])
                self.assertEqual(opens, "tarefas/approve" in frame.get("denied", {}))
                portal_round._configure(project, "en")
                self.assertIn(b'<html lang="en">', _get(payload["url"], "/")[2])
                data = str(project.parent / "data")
            self.assertFalse(project.exists())
            if os.path.isdir("/proc"):
                left = [e.name for e in pathlib.Path("/proc").glob("[0-9]*/cmdline") if data.encode() in _bytes(e)]
                self.assertEqual([], left, "the database ends with the run")

    def test_a_hosted_round_says_what_it_needs(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(2, portal_round.main(["serve", "--writes", "capture"]))
            with mock.patch.dict(os.environ, {"QUENCHING_TEST_PG_BIN": ""}), \
                    mock.patch.object(portal_round.shutil, "which", return_value=None):
                self.assertEqual(2, portal_round.main(["serve", "--hosted"]))
        self.assertIn("add `--hosted`", said.getvalue())
        self.assertIn("QUENCHING_TEST_PG_BIN", said.getvalue())
        self.assertEqual(",".join(roles.ACTIONS), portal_round.ACTIONS)

    def signalled(self, signum: int, ignored: bool = False, group: bool = False,
                  again: int | None = None) -> tuple[int | None, bool]:
        """`(exit code or None while it runs, the store is still there)` after `signum` reaches `serve`,
        alone or with its `group`; with `again`, that signal follows every 5 ms until it exits."""
        before = (lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN)) if ignored else None
        served = subprocess.Popen(SERVE, stdout=subprocess.PIPE,
                                  text=True, encoding="utf-8", start_new_session=True, preexec_fn=before)
        try:
            project = None
            for line in served.stdout:
                if line.startswith("project: "):
                    project = pathlib.Path(line.split(": ", 1)[1].strip())
                if line.startswith("Ctrl-C"):
                    break
            self.assertIsNotNone(project)
            if group:
                os.killpg(served.pid, signum)
            else:
                served.send_signal(signum)
            deadline = time.monotonic() + 30
            while again is not None and served.poll() is None and time.monotonic() < deadline:
                served.send_signal(again)
                time.sleep(0.005)
            try:
                code = served.wait(timeout=3 if ignored else 30)
            except subprocess.TimeoutExpired:
                code = None
            there = project.exists()
            if code is None:
                served.terminate()
                served.wait(timeout=30)
            return code, there
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(served.pid, signal.SIGKILL)   # what is left of this test's own group
            served.wait()
            served.stdout.close()

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_stops_the_server_and_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGHUP))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_closed_terminal_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGHUP, group=True))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_kill_still_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGTERM))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_somebody_chose_to_ignore_keeps_serving(self):
        self.assertEqual((None, True), self.signalled(signal.SIGHUP, ignored=True))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_repeated_until_it_exits_does_not_interrupt_the_cleanup(self):
        for _ in range(3):
            self.assertEqual((0, False), self.signalled(signal.SIGHUP, again=signal.SIGHUP))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_another_stop_signal_does_not_interrupt_the_cleanup(self):
        for first, then in ((signal.SIGHUP, signal.SIGTERM), (signal.SIGTERM, signal.SIGINT)):
            with self.subTest(first=first, then=then):
                self.assertEqual((0, False), self.signalled(first, again=then))

    @unittest.skipUnless(os.name == "posix", "signals a process of its own")
    def test_a_signal_during_the_cleanup_of_a_run_that_ended_by_itself_waits(self):
        real = tempfile.TemporaryDirectory.cleanup
        before = signal.signal(signal.SIGTERM, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGTERM, before)

        def signalled_cleanup(folder):
            os.kill(os.getpid(), signal.SIGTERM)
            real(folder)

        with mock.patch.object(portal_round, "seed", light_seed), \
                mock.patch.object(tempfile.TemporaryDirectory, "cleanup", signalled_cleanup):
            try:
                with portal_round.served() as (project, _):
                    pass
            except KeyboardInterrupt:  # caught here: it would end the whole test session
                self.fail("the cleanup was interrupted")
        self.assertFalse(project.exists())
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.default_int_handler, "the handler is given back")

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_while_the_store_is_seeded_drops_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            served = subprocess.Popen([sys.executable, portal_round.__file__, "serve"], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, env={**os.environ, "TMPDIR": tmp},
                                      start_new_session=True)
            try:
                deadline = time.monotonic() + 30
                while not list(pathlib.Path(tmp).glob("portal-round-*")) and time.monotonic() < deadline:
                    time.sleep(0.005)
                served.send_signal(signal.SIGHUP)
                served.wait(timeout=30)
                self.assertEqual([], list(pathlib.Path(tmp).glob("portal-round-*")))
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(served.pid, signal.SIGKILL)
                served.wait()

    @unittest.skipUnless(os.path.isdir("/proc") and shutil.which("bash"), "needs bash and /proc")
    def test_a_closed_pseudo_terminal_leaves_no_folder_and_no_process(self):
        import pty

        def inside(folder: str) -> list[int]:
            """The processes working under `folder`."""
            found = []
            for entry in pathlib.Path("/proc").iterdir():
                with contextlib.suppress(OSError, ValueError):
                    if os.readlink(entry / "cwd").startswith(folder):
                        found.append(int(entry.name))
            return found

        with tempfile.TemporaryDirectory() as made:
            tmp = os.path.realpath(made)
            env = {**os.environ, "TMPDIR": tmp, "HOME": tmp}
            shell, terminal = pty.fork()
            if shell == 0:
                os.execvpe("bash", ["bash", "--norc", "-i"], env)
            try:
                os.write(terminal, (" ".join(f"'{part}'" for part in SERVE) + "\n").encode())
                said, deadline = b"", time.monotonic() + 60
                while b"Ctrl-C to stop" not in said and time.monotonic() < deadline:
                    if select.select([terminal], [], [], 1)[0]:
                        said += os.read(terminal, 4096)
                self.assertIn(b"Ctrl-C to stop", said)
                os.close(terminal)
                deadline = time.monotonic() + 30
                while (list(pathlib.Path(tmp).glob("portal-round-*")) or inside(tmp)) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(([], []), (list(pathlib.Path(tmp).glob("portal-round-*")), inside(tmp)))
            finally:
                for pid in (shell, *inside(tmp)):
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
                os.waitpid(shell, 0)

    def test_a_command_of_the_seed_never_reads_the_callers_stdin(self):
        script = ("import os, pathlib, sys; sys.path.insert(0, sys.argv[1]); from scripts import portal_round; "
                  "print(portal_round._run(pathlib.Path.cwd(), dict(os.environ), sys.executable, '-c', "
                  "'import sys; print(len(sys.stdin.read()))'))")
        root = pathlib.Path(portal_round.__file__).parents[1]
        caller = subprocess.Popen([sys.executable, "-c", script, str(root)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            self.assertEqual(0, caller.wait(timeout=30), "the child waits on the caller's open stdin")
            self.assertEqual("0", caller.stdout.read().strip())
        finally:
            caller.kill()
            caller.wait()
            caller.stdin.close()
            caller.stdout.close()

    def test_a_step_is_a_click_or_a_fill_of_a_data_test(self):
        self.assertEqual(("click", "see", ""), portal_round._step("click:see"))
        self.assertEqual(("fill", "since", "a=b:c"), portal_round._step("fill:since=a=b:c"))
        for given in ("see", "click:", "click:see=1", "fill:since", "fill:=1", "hover:see"):
            with self.subTest(given=given), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as refused:
                portal_round.main(["round", "--step", given, "#/"])
            self.assertEqual(2, refused.exception.code)

    def test_the_steps_act_in_order_and_settle_before_the_shot(self):
        page = mock.MagicMock()
        page.locator.return_value.first.evaluate.return_value = "INPUT"
        self.assertEqual([], portal_round._act(page, [("fill", "since", "2026-01-02"), ("click", "see", "")]))
        target = 'locator().first'
        self.assertEqual(['locator', f'{target}.evaluate', f'{target}.fill', 'locator', f'{target}.click',
                          'wait_for_timeout', 'evaluate'], [name for name, _, _ in page.mock_calls])
        self.assertEqual([mock.call('[data-test="since"]'), mock.call('[data-test="see"]')],
                         page.locator.call_args_list)

    def test_a_fill_of_a_select_picks_the_option(self):
        page = mock.MagicMock()
        target = page.locator.return_value.first
        target.evaluate.return_value = "SELECT"
        self.assertEqual([], portal_round._act(page, [("fill", "milestone", "first")]))
        target.select_option.assert_called_once_with("first", timeout=portal_round.STEP_MS)
        target.fill.assert_not_called()

    def test_a_step_that_cannot_run_is_a_finding_and_ends_the_steps(self):
        page = mock.MagicMock()
        page.locator.return_value.first.click.side_effect = RuntimeError("Timeout 5000ms exceeded.\nCall log: x")
        self.assertEqual(["step click:gone: Timeout 5000ms exceeded."],
                         portal_round._act(page, [("click", "gone", ""), ("fill", "since", "1")]))
        page.locator.return_value.first.fill.assert_not_called()

    def test_round_without_playwright_refuses_and_names_it(self):
        said = io.StringIO()
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}), \
                mock.patch.object(portal_round, "served") as served, contextlib.redirect_stderr(said):
            self.assertEqual(2, portal_round.main(["round", "#/"]))
        self.assertIn("uv run --no-project --with playwright", said.getvalue())
        served.assert_not_called()


if __name__ == "__main__":
    unittest.main()
