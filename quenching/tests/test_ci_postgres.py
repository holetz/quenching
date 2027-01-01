"""Each CI job that runs the suite has a Postgres, and one that is missing fails the tests instead of skipping them."""
from __future__ import annotations

import os
import pathlib
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
import _postgres

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
RUNS_THE_SUITE = ("scripts/verify_repo.sh", "scripts.toolchain.shard split")


def jobs(name: str) -> dict[str, str]:
    text = (WORKFLOWS / name).read_text(encoding="utf-8").split("\njobs:\n")[1]
    return {m.group(1): m.group(2) for m in re.finditer(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  \S|\Z)", text)}


class Workflows(unittest.TestCase):
    def test_each_job_that_runs_the_suite_has_the_database_and_no_other_does(self):
        for name, suites in (("ci-develop.yml", {"suite"}), ("ci.yml", {"suite", "suite-floor"})):
            held = jobs(name)
            runs = {job for job, text in held.items() if any(f"{said}" in line for said in RUNS_THE_SUITE
                                                              for line in text.splitlines()
                                                              if not line.lstrip().startswith(("#", "run: echo")))}
            self.assertEqual(suites, runs, name)
            self.assertEqual(suites, {job for job, text in held.items() if "\n    services:\n" in text}, name)
            for job in suites:
                with self.subTest(workflow=name, job=job):
                    self.assertIn("    runs-on: ubuntu-latest\n", held[job])
                    self.assertIn("      QUENCHING_TEST_PG_REQUIRED: '1'\n", held[job])
                    address = re.search(r"QUENCHING_TEST_PG: postgresql://postgres:(\w+)@127.0.0.1:(\d+)/", held[job])
                    self.assertIn(f"POSTGRES_PASSWORD: {address.group(1)}\n", held[job])
                    self.assertIn(f"- 127.0.0.1:{address.group(2)}:5432\n", held[job])

    def test_the_image_is_one_and_pinned_by_digest(self):
        images = [image for name in ("ci-develop.yml", "ci.yml")
                  for image in re.findall(r"(?m)^ +image: (.+)$", (WORKFLOWS / name).read_text(encoding="utf-8"))]
        self.assertEqual(3, len(images))
        self.assertEqual(1, len(set(images)))
        self.assertRegex(images[0], r"^postgres:\d+\.\d+-alpine@sha256:[0-9a-f]{64}$")

    def test_the_database_brings_no_secret_and_no_permission(self):
        for name in ("ci-develop.yml", "ci.yml"):
            for job in ("suite", "suite-floor"):
                text = jobs(name).get(job, "")
                self.assertNotIn("secrets.", text)
                self.assertNotIn("permissions:", text)


class Required(unittest.TestCase):
    def test_with_no_server_the_tests_skip_or_fail(self):
        for required, ends in (("", unittest.SkipTest), ("1", AssertionError)):
            with self.subTest(required), mock.patch.dict(os.environ, {"QUENCHING_TEST_PG_REQUIRED": required}), \
                    mock.patch.object(_postgres, "_held", {}), mock.patch.object(_postgres, "_declared", return_value=None), \
                    self.assertRaises(ends):
                _postgres.server()


if __name__ == "__main__":
    unittest.main()
