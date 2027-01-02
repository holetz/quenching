"""`psql` gets the password or the token, so a clone never supplies it (finding 20270102-a4aa3801)."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address, Psql, run_script


class PsqlOnPath(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.clone, self.started = pathlib.Path(top.name, "clone"), pathlib.Path(top.name, "started")
        self.plant(self.clone)
        self.plant(self.clone / "rel")
        before = os.getcwd()
        os.chdir(self.clone)
        self.addCleanup(os.chdir, before)
        env = mock.patch.dict(os.environ, {"PATH": os.pathsep.join((".", "", "rel"))})
        env.start()
        self.addCleanup(env.stop)
        self.address = Address("127.0.0.1", "d", "u", password="never-handed-over")

    def plant(self, folder: pathlib.Path) -> None:
        """A `psql` that says it ran."""
        folder.mkdir(parents=True, exist_ok=True)
        program = folder / ("psql.exe" if os.name == "nt" else "psql")
        program.write_text(f'#!/bin/sh\necho "$0" >> "{self.started}"\nexit 1\n', encoding="utf-8")
        program.chmod(0o755)

    def refused(self, call) -> str:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        self.assertEqual("sp-pg-client", caught.exception.err["code"])
        return caught.exception.err["message"]

    def test_a_psql_of_the_clone_is_never_started_and_the_refusal_names_what_is_missing(self):
        client = Psql(self.address)
        self.addCleanup(client.close)
        for call in (lambda: client.ask("select 1"), lambda: run_script(self.address, "select 1")):
            self.assertIn("no `psql` in an absolute folder of PATH", self.refused(call))
        self.assertFalse(self.started.exists())

    def test_a_psql_inside_the_repository_is_passed_over_by_an_absolute_entry_too(self):
        (self.clone / ".git").mkdir()
        os.environ["PATH"] = os.pathsep.join((str(self.clone), str(self.clone / "rel")))
        elsewhere = self.clone.parent / "elsewhere"
        (elsewhere / ".git").mkdir(parents=True)
        for stands_in, within in ((self.clone, None), (elsewhere, str(self.clone))):
            with self.subTest(within=within):
                os.chdir(stands_in)
                address = Address("127.0.0.1", "d", "u", password="never-handed-over",
                                  **({"within": within} if within else {}))
                self.assertIn("no `psql`", self.refused(lambda: run_script(address, "select 1")))
        os.chdir(self.clone)                        # `TemporaryDirectory` is removed from outside it
        self.assertFalse(self.started.exists())

    @unittest.skipIf(os.name == "nt", "a link needs a privilege there")
    def test_a_link_from_outside_to_a_psql_of_the_repository_is_not_started(self):
        (self.clone / ".git").mkdir()
        outside = self.clone.parent / "outside"
        outside.mkdir()
        (outside / "psql").symlink_to(self.clone / "psql")
        os.environ["PATH"] = str(outside)
        self.refused(lambda: run_script(self.address, "select 1"))
        self.assertFalse(self.started.exists())

    @unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
    def test_the_psql_of_an_absolute_entry_is_the_one_started(self):
        trusted = self.clone.parent / "trusted"
        self.plant(trusted)
        os.environ["PATH"] += os.pathsep + str(trusted)
        with self.assertRaises(BackendRefusal):
            run_script(self.address, "select 1")
        self.assertEqual([str(trusted / "psql")], self.started.read_text(encoding="utf-8").split())


if __name__ == "__main__":
    unittest.main()
