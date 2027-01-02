"""`os.environ` for a test that serves: nothing writes it while a thread the test started may start a program.
git started with no `env` reads the C environment while it starts, and a write meanwhile fails the start with
EFAULT (spec 3406)."""
import contextlib
import os
import threading
import time
import unittest
from unittest import mock

from quenching.specs import store_loan
from quenching.specs.commands import epic


def _sends():
    """The portal's sends that are waiting or running."""
    return [thread for thread in threading.enumerate() if isinstance(thread, threading.Timer)
            and isinstance(getattr(thread.function, "__self__", None), store_loan._Sender)]


def working() -> bool:
    """Whether a send, a store refresh or a PR lookup is scheduled or running."""
    lookups = epic.deferred_lookups()
    return bool(_sends() or any(thread.is_alive() for thread in list(store_loan._REFRESHES.values()))
                or lookups and lookups._asking)


def settle(limit: float = 30):
    """Wait until every send, store refresh and PR lookup ended."""
    end = time.monotonic() + limit
    while working():
        if time.monotonic() >= end:
            raise AssertionError("a thread that may start a program never ended")
        time.sleep(0.02)


def end_senders():
    """Call off the sends still waiting and wait for the ones running: the test that wanted them is over."""
    for timer in _sends():
        timer.cancel()
        timer.join(30)
    settle()


def hold_environment(test, values: dict):
    """`values` in `os.environ` for the rest of `test`, put back after its senders ended."""
    settle()
    env = mock.patch.dict(os.environ, values)
    env.start()
    test.addCleanup(env.stop)
    test.addCleanup(end_senders)        # cleanups run last first: before the environment goes back


@contextlib.contextmanager
def environment(values: dict):
    """`values` in `os.environ` for the block. Where they hold already nothing is written; else the change,
    both ways, waits for the threads that may start a program."""
    if all(os.environ.get(name) == value for name, value in values.items()):
        yield
        return
    settle()
    with mock.patch.dict(os.environ, values):
        try:
            yield
        finally:
            settle()


def watch():
    """Fail the test that writes `os.environ` while `working()`, or that leaves a send alive, once for the
    process. `conftest.py` installs it."""
    if getattr(unittest.TestCase, "_environment_watched", False):
        return
    unittest.TestCase._environment_watched = True
    written = {}        # the names in the order first written: a restore rewrites every one

    def watched(real):
        def write(name, *value):
            if working():
                written[os.fsdecode(name)] = None
            real(name, *value)
        return write

    def judge():
        names, sends = list(written)[:5], _sends()
        written.clear()
        if sends:
            end_senders()       # so the next test does not answer for it
        said = [f"wrote {', '.join(names)} while a thread that may start a program was up"] if names else []
        said += ["left a send alive"] if sends else []
        if said:
            raise AssertionError(f"this test {' and '.join(said)}: use `_environment.environment` or "
                                 "`hold_environment`")

    set_up = unittest.TestCase._callSetUp

    def call_set_up(test):
        written.clear()
        test.addCleanup(judge)      # the first added runs last, after the test's own cleanups
        set_up(test)

    os.putenv, os.unsetenv = watched(os.putenv), watched(os.unsetenv)
    unittest.TestCase._callSetUp = call_set_up
