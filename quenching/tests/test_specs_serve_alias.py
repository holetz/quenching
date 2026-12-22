"""`cq specs serve` is an alias of `cq portal serve` (spec 2695): the same server, the same options,
and the store lent to the `specs` pillar too."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import find_repo_root
from quenching.common.output import USAGE
from quenching.portal import server as srv
from quenching.specs.commands.cli import main

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "assets", "bin")
CQ = os.path.join(BIN, "cq")


def _router():
    loader = importlib.machinery.SourceFileLoader("cq_router_under_test", CQ)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TheAlias(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        subprocess.run(["git", "init", "-q", tmp.name], check=True)
        self.root = find_repo_root(os.path.realpath(tmp.name))

    def test_the_verb_reaches_the_portal_server_with_its_options_and_root(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        seen = []
        with mock.patch.object(srv, "cmd_serve", side_effect=lambda a: seen.append(os.getcwd()) or 0) as served:
            code = main(["--root", self.root, "serve", "--json", "--port", "8123",
                         "--host", "::1", "--read-only", "--open"])
        self.assertEqual(code, 0)
        (args,), _ = served.call_args
        self.assertEqual((args.port, args.host, args.read_only, args.open, args.json),
                         (8123, "::1", True, True, True))
        self.assertEqual(seen, [self.root])

    def test_the_options_of_the_old_portal_are_a_usage_error(self):
        for flag in (["--sessions"], ["--chat"], ["--chat-budget-usd", "1"]):
            with self.subTest(flag=flag):
                run = subprocess.run([sys.executable, CQ, "specs", "--root", self.root, "serve", *flag],
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(run.returncode, USAGE, run.stderr)
                self.assertIn("unrecognized arguments", run.stderr)

    def test_the_router_lends_the_store_to_the_specs_pillar_as_to_the_portal(self):
        loans = _router().LOANS
        self.assertEqual(loans["specs"], loans["portal"])
        self.assertEqual(loans["portal"], (("portal.store", "specs", "quenching.specs.store_loan"),))


if __name__ == "__main__":
    unittest.main()
