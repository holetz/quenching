"""The `pr` and `merge` stamps re-read and reapply the record after a stale-write refusal."""
from __future__ import annotations

import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import pull
from quenching.specs.backends.base import BackendRefusal
from _tools import fake_sleep

STALE = BackendRefusal({"code": "sp-git-stale-write", "message": "the spec changed after it was read"})
OTHER = BackendRefusal({"code": "sp-gh-api", "message": "boom"})


def _run(effects, *, stamp=pull._stamp):
    """Call `stamp` with `cmd_record` playing `effects` in order: an exception is raised, a dict
    is what the record emitted (its `ok` decides the exit code)."""
    calls = []

    def record(ns, root, out):
        effect = effects[len(calls)]
        calls.append(ns)
        if isinstance(effect, Exception):
            raise effect
        out.emit(True, effect, "")
        return 0 if effect.get("ok") else 2

    with mock.patch.object(pull, "cmd_record", side_effect=record), \
            fake_sleep(pull) as sleep:
        result = stamp("1", 7, "https://github.com/o/r/pull/7")
    return result, len(calls), sleep.call_count


class StampRetry(unittest.TestCase):
    OK = {"ok": True, "value": {"number": "7"}}

    def test_a_stale_refusal_is_reapplied_until_it_lands(self):
        result, calls, pauses = _run([STALE, STALE, self.OK])
        self.assertEqual((result["ok"], calls, pauses), (True, 3, 2))

    def test_stale_on_every_try_fails_after_the_limit(self):
        result, calls, _ = _run([STALE] * pull.STALE_TRIES)
        self.assertEqual((result["ok"], calls), (False, pull.STALE_TRIES))
        self.assertIn("changed after it was read", result["message"])

    def test_another_refusal_is_not_repeated(self):
        result, calls, pauses = _run([OTHER])
        self.assertEqual((result["ok"], calls, pauses), (False, 1, 0))

    def test_a_write_once_record_with_this_pr_after_a_stale_refusal_is_accepted(self):
        once = {"ok": False, "code": "sp-record-write-once", "current": {"number": "7"},
                "message": "already set"}
        result, calls, _ = _run([STALE, once])
        self.assertEqual((result["ok"], calls, result["value"]), (True, 2, {"number": "7"}))

    def test_a_merge_record_with_this_pr_after_a_stale_refusal_is_accepted(self):
        once = {"ok": False, "code": "sp-record-write-once", "current": {"pr": "7"},
                "message": "already set"}
        spec = {"frontmatter": {}, "id": 1}
        with mock.patch.object(pull, "open_backend", return_value=(object(), None)), \
                mock.patch.object(pull, "read_one", return_value=(spec, None)):
            result, calls, _ = _run(
                [STALE, once],
                stamp=lambda s, n, u: pull._stamp_merge(s, n, u, subject="Merge pull request 7 from o/x"))
        self.assertEqual((result["ok"], calls, result["value"]), (True, 2, {"pr": "7"}))

    def test_a_merge_record_of_another_pr_is_a_failure(self):
        once = {"ok": False, "code": "sp-record-write-once", "current": {"pr": "9"},
                "message": "already set"}
        spec = {"frontmatter": {}, "id": 1}
        with mock.patch.object(pull, "open_backend", return_value=(object(), None)), \
                mock.patch.object(pull, "read_one", return_value=(spec, None)):
            result, _, _ = _run(
                [STALE, once],
                stamp=lambda s, n, u: pull._stamp_merge(s, n, u, subject="Merge pull request 7 from o/x"))
        self.assertFalse(result["ok"])

    def test_a_write_once_record_of_another_pr_is_a_failure(self):
        once = {"ok": False, "code": "sp-record-write-once", "current": {"number": "9"},
                "message": "already set"}
        result, _, _ = _run([STALE, once])
        self.assertFalse(result["ok"])

    def test_a_write_once_record_on_the_first_try_is_never_accepted(self):
        once = {"ok": False, "code": "sp-record-write-once", "current": {"number": "7"},
                "message": "already set"}
        result, calls, _ = _run([once])
        self.assertEqual((result["ok"], calls), (False, 1))

    def test_the_merge_stamp_retries_too(self):
        spec = {"frontmatter": {}, "id": 1}
        with mock.patch.object(pull, "open_backend", return_value=(object(), None)), \
                mock.patch.object(pull, "read_one", return_value=(spec, None)):
            result, calls, _ = _run(
                [STALE, {"ok": True, "value": {"pr": "7"}}],
                stamp=lambda s, n, u: pull._stamp_merge(s, n, u, subject="Merge pull request 7 from o/x"))
        self.assertEqual((result["ok"], calls), (True, 2))


if __name__ == "__main__":
    unittest.main()
