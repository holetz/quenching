"""A pending element edit survives `cq specs push` run by the released `cq` 9.0.0 in the same
clone, which knows nothing of elements. The old code is the tag's, extracted into a temporary
directory; the remote and the clones are temporary too."""

import io
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.specs import elements
from quenching.specs.backends.git import GitBackend

TAG = "9.0.0"
REPO = pathlib.Path(__file__).resolve().parents[2]


def _has_tag() -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{TAG}"],
                          cwd=REPO, capture_output=True).returncode == 0


def _edit(backend, ident: str, sync: bool, **fields) -> None:
    def change(current, specs):
        item, _ = elements.revise(current or {"id": ident}, fields, at="2027-01-01T00:00:00Z",
                                  actor="ana", agent=False)
        return item, None
    backend.update_element("milestone", ident, change, sync=sync)


@unittest.skipUnless(_has_tag(), f"the `{TAG}` tag is not in this checkout (shallow clone)")
class PendingElementUnderTheOldCq(store.GitStoreFixture):
    def test_the_old_push_sends_the_pending_element(self):
        old = os.path.join(self.tmp, "old")
        os.makedirs(old)
        archive = subprocess.run(["git", "archive", TAG, "quenching"], cwd=REPO,
                                 capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(old, filter="data")
        a = self.clone("a")
        os.makedirs(os.path.join(a, ".agents"))
        with open(os.path.join(a, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        new = GitBackend(a)
        _edit(new, "r1", True, due="2027-01-01")
        _edit(new, "r1", False, motive="pending edit")
        _edit(new, "r2", False, name="pending creation")
        _edit(GitBackend(self.clone("b")), "r3", True, name="sent by another clone")
        self.assertIsNotNone(new.pending_state())

        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}   # only the old code
        run = subprocess.run([sys.executable, os.path.join(old, "quenching", "assets", "bin", "cq"),
                              "specs", "push", "--json"], cwd=a, env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)

        def remote(ident):
            return json.loads(self.remote_file(elements.element_path("milestone", ident)))
        self.assertEqual(("2027-01-01", "pending edit"), (remote("r1")["due"], remote("r1")["motive"]))
        self.assertEqual("pending creation", remote("r2")["name"])
        self.assertEqual("sent by another clone", remote("r3")["name"])
        self.assertIsNone(GitBackend(a).pending_state())


if __name__ == "__main__":
    unittest.main()
