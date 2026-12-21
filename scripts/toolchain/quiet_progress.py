"""Silence the per-test progress characters of a passing run, and only of a passing run.

`pytest -q` over ~7,900 subtests prints ~16 KB of `.` and `u`: every agent that reads the gate's log
pays ~4k tokens for them. Native switches (`-qq`, `-p no:terminalprogress`, `console_output_style`)
leave the dots in place. This plugin blanks the progress letter of every outcome that is not a
failure or an error; the category is untouched, so the final summary counts, `F`/`E` letters, the
failure reports and `--durations` print exactly as before.

Load it with `-p scripts.toolchain.quiet_progress`; the gate does.
"""

from __future__ import annotations

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_report_teststatus(report, config):
    outcome = yield
    result = outcome.get_result()
    if not result:
        return
    category, letter, word = result
    if letter and "fail" not in str(category) and "error" not in str(category):
        outcome.force_result((category, "", word))
