"""A configuration `HEAD` tracks and the tree lost (spec 3416): `config init` refuses as the deploy
does, and both see it through a linked `.agents` and in a folder with a space at an end."""
from __future__ import annotations

import os
import unittest

import _paths  # noqa: F401
from test_lost_config_controls import NAME, Repository

DECLARED = {"shared": {"git": {"protectBranches": True}}}


class Layouts(Repository):
    def refused(self, done, code):
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn(code, done.stdout)
        self.assertIn("git restore", done.stdout)

    def deploy(self, target):
        return self.cq("deploy", "--target", target, "--harness", "none", "--write", "--json")

    def test_config_init_does_not_write_over_the_lost_file(self):
        self.committed(DECLARED)
        self.lose()
        self.refused(self.cq("config", "init", "--write", "--json"), "cq-config-lost")
        self.assertFalse(os.path.lexists(os.path.join(self.root, NAME)))
        self.assertEqual(0, self.cq("config", "init", "--json").returncode)    # the preview stays
        self.git("rm", "--quiet", NAME)
        self.git("commit", "--quiet", "--no-verify", "-m", "drop")
        self.assertEqual(0, self.cq("config", "init", "--write", "--json").returncode)

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_linked_agents_folder_is_followed(self):
        self.write("real/quenching.json", '{"shared": {}}')
        os.symlink("real", os.path.join(self.root, ".agents"))
        self.git("add", ".agents", "real")
        self.git("commit", "--quiet", "--no-verify", "-m", "a linked folder")
        self.lose("real/quenching.json")
        self.refused(self.deploy(self.root), "ct-deploy-config-lost")
        self.refused(self.cq("config", "init", "--write", "--json"), "cq-config-lost")
        self.assertEqual([], os.listdir(os.path.join(self.root, "real")))

    @unittest.skipIf(os.name == "nt", "Windows drops a space at the end of a name")
    def test_a_folder_with_a_space_at_an_end_is_the_one_asked_about(self):
        for folder in (" sub", "tail "):
            with self.subTest(folder=folder):
                self.committed(DECLARED, f"{folder}/{NAME}")
                self.lose(f"{folder}/{NAME}")
                self.refused(self.deploy(os.path.join(self.root, folder)), "ct-deploy-config-lost")


if __name__ == "__main__":
    unittest.main()
