"""How a test holds the speed of a rule on a loaded machine: CPU time, never the wall clock, and a
ratio between two sizes, never a fixed limit (spec 2863)."""
from __future__ import annotations

import contextlib
import os
import subprocess
import time
from unittest import mock

GROWTH = 8          # the large input is this many times the small one
CEILING = 24        # a linear rule costs ~8 times as much on it, a quadratic one ~64
FLOOR = 0.1         # seconds under which the clock's own step decides, never the rule


def children_cpu() -> float:
    """CPU seconds of the finished subprocesses, for a rule run as one. Windows counts none, so
    there it is the wall clock."""
    if os.name == "nt":
        return time.perf_counter()
    spent = os.times()
    return spent.children_user + spent.children_system


def best_cpu(call, runs: int = 3, clock=time.process_time) -> float:
    """The CPU seconds of the cheapest of `runs` calls; a slow one is noise, never signal."""
    best = float("inf")
    for _ in range(runs):
        started = clock()
        call()
        best = min(best, clock() - started)
    return best


SIGNAL_WAIT_S = 60     # a safety bound on a wait for a signal, never what a test asserts


@contextlib.contextmanager
def limit_counts_from(ready, matches):
    """A matching subprocess's `communicate(timeout=…)` starts counting once `ready(process)` is
    true, not at the spawn: a slow machine cannot cut it before it did what the test reads."""
    real = subprocess.Popen.communicate

    def communicate(process, input=None, timeout=None):
        if timeout is not None and matches(process.args):
            bound = time.monotonic() + SIGNAL_WAIT_S
            while not ready(process):
                if time.monotonic() > bound:
                    process.kill()
                    raise AssertionError(f"no ready signal from {process.args}")
                time.sleep(0.01)
        return real(process, input, timeout)

    with mock.patch.object(subprocess.Popen, "communicate", communicate):
        yield


def assert_linear(case, rule, make, small: int) -> None:
    """Fail `case` when `rule` costs much more than `GROWTH` times as much on `make(GROWTH *
    small)` as on `make(small)`. The inputs are built outside the clock."""
    short, long = (best_cpu(lambda: rule(text)) for text in (make(small), make(GROWTH * small)))
    case.assertLess(long, max(CEILING * short, FLOOR),
                    f"{long:.3f} s of CPU for {GROWTH} times the text that took {short:.3f} s")
