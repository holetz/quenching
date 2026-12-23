"""A verb that serves is read while it runs: `--json` output is held only until the verb flushes
(`quenching.specs.commands.output.said_store_read`). Each case starts the real command, reads its
payload while the process is alive, and stops it."""

import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
AZURE = {"backend": "azure-boards", "specs": {
    "azureStates": {"plans": "Active", "archive": "Closed"},
    "azurePlacement": {"areaPath": "p\\t", "iterationPath": "p\\s"},
    "store": {"azure": {"organization": "o", "project": "p"}}}}


class Serving(store.GitStoreFixture):
    def _repo(self, config: dict) -> str:
        path = self.clone("a")
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        return path

    def _first_payload(self, path: str, *argv: str, **env) -> dict:
        proc = subprocess.Popen([sys.executable, str(CQ), *argv, "--port", "0", "--json"],
                                cwd=path, env={**os.environ, **env}, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        found: queue.Queue = queue.Queue()

        def read():
            text = ""
            for line in proc.stdout:
                text += line
                if line.rstrip() == "}":
                    break
            found.put(text)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            text = found.get(timeout=30)
        except queue.Empty:
            proc.kill()             # ends the read, so the pipe closes cleanly
            reader.join()
            self.fail(f"`cq {' '.join(argv)}` printed nothing while running")
        self.assertIsNone(proc.poll(), text)
        return json.loads(text)

    def test_specs_serve_prints_its_url_while_it_serves(self):
        said = self._first_payload(self._repo({"backend": "git"}), "specs", "serve")
        self.assertIn("url", said)

    @unittest.skipIf(os.name == "nt", "the `az` stand-in is a shell script")
    def test_sync_serve_prints_its_address_while_it_serves(self):
        path = self._repo(AZURE)
        store._sh(path, "remote", "set-url", "origin", "https://dev.azure.com/o/p/_git/r")
        fake = os.path.join(self.tmp, "fake")
        os.makedirs(fake)
        with open(os.path.join(fake, "az"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho '{}'\n")
        os.chmod(os.path.join(fake, "az"), 0o755)
        said = self._first_payload(path, "specs", "sync", "serve",
                                   PATH=fake + os.pathsep + os.environ["PATH"],
                                   QUENCHING_SYNC_HOOK_SECRET="x")
        self.assertEqual("azure-boards", said.get("backend"), said)


if __name__ == "__main__":
    unittest.main()
