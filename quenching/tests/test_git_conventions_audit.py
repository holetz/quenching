"""`cq git conventions --audit` counts subject-pattern adherence per author."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")


class ConventionsAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)

    def declare(self, patterns):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as f:
            json.dump({"shared": {"git": {"subjectPatterns": patterns}}}, f)

    def commit(self, author: str, subject: str, date: str = "2026-01-01T12:00:00"):
        env = {**os.environ, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "a@x.test",
               "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": "a@x.test",
               "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty",
                        "--no-verify", "-m", subject], cwd=self.root, check=True, env=env)

    def audit(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, CQ, "git", "conventions", "--audit", "--json",
                               *extra], cwd=self.root, capture_output=True, text=True,
                              encoding="utf-8")

    def test_counts_per_author_with_examples(self):
        self.declare([r"^(feat|fix): "])
        self.commit("Ana", "feat: a")
        self.commit("Ana", "fix: b")
        self.commit("Bia", "feat: c")
        for i in range(5):
            self.commit("Bia", f"wip {i}")
        done = self.audit()
        self.assertEqual(0, done.returncode, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual((8, 3), (data["total"], data["adherent"]))
        by = {a["author"]: a for a in data["authors"]}
        self.assertEqual((2, 2, 100.0, []), (by["Ana"]["total"], by["Ana"]["adherent"],
                                             by["Ana"]["percent"], by["Ana"]["examples"]))
        self.assertEqual((6, 1, 16.7), (by["Bia"]["total"], by["Bia"]["adherent"],
                                        by["Bia"]["percent"]))
        self.assertEqual(3, len(by["Bia"]["examples"]))
        self.assertEqual("Bia", data["authors"][0]["author"])

    def test_bots_leave_the_average_and_show_on_their_own_line(self):
        self.declare([r"^(feat|fix): "])
        self.commit("Ana", "feat: a")
        self.commit("Ana", "wip")
        for i in range(3):
            self.commit("dependabot[bot]", f"build(deps): bump {i}")
        self.commit("github-actions[bot]", "fix: x")
        done = subprocess.run([sys.executable, CQ, "git", "conventions", "--audit"],
                              cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("conventions audit: 1/2 (50.0%)", done.stdout)
        self.assertIn("bots (outside the average above): 1/4 (25.0%)", done.stdout)
        self.assertIn("dependabot[bot]: 0/3 (0.0%)", done.stdout)
        data = json.loads(self.audit().stdout)
        self.assertEqual((2, 1, 50.0), (data["total"], data["adherent"], data["percent"]))
        self.assertEqual(["Ana"], [a["author"] for a in data["authors"]])
        bots = data["bots"]
        self.assertEqual((4, 1, 25.0), (bots["total"], bots["adherent"], bots["percent"]))
        self.assertEqual(["dependabot[bot]", "github-actions[bot]"],
                         [a["author"] for a in bots["authors"]])

    def test_without_bots_the_bots_block_is_empty_and_no_line_is_printed(self):
        self.declare([r"^feat: "])
        self.commit("Ana", "feat: a")
        done = subprocess.run([sys.executable, CQ, "git", "conventions", "--audit"],
                              cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("bots", done.stdout)
        bots = json.loads(self.audit().stdout)["bots"]
        self.assertEqual((0, 0, None, []), (bots["total"], bots["adherent"], bots["percent"],
                                            bots["authors"]))

    def test_merges_are_left_out(self):
        self.declare([r"^feat: "])
        self.commit("Ana", "feat: a")
        subprocess.run(["git", "checkout", "-q", "-b", "side"], cwd=self.root, check=True)
        self.commit("Ana", "feat: b")
        subprocess.run(["git", "checkout", "-q", "main"], cwd=self.root, check=True)
        self.commit("Ana", "feat: c")
        env = {**os.environ, "GIT_AUTHOR_NAME": "Ana", "GIT_AUTHOR_EMAIL": "a@x.test",
               "GIT_COMMITTER_NAME": "Ana", "GIT_COMMITTER_EMAIL": "a@x.test"}
        subprocess.run(["git", "-c", "commit.gpgsign=false", "merge", "-q", "--no-ff", "-m",
                        "Merge branch side", "side"], cwd=self.root, check=True, env=env)
        self.assertEqual(3, json.loads(self.audit().stdout)["total"])

    def test_since_filters(self):
        self.declare([r"^feat: "])
        self.commit("Ana", "old", "2020-01-01T12:00:00")
        self.commit("Ana", "feat: new", "2026-06-01T12:00:00")
        data = json.loads(self.audit("--since", "2025-01-01").stdout)
        self.assertEqual((1, 1), (data["total"], data["adherent"]))

    def test_no_patterns_refuses_with_remediation(self):
        self.commit("Ana", "x")
        done = self.audit()
        self.assertEqual(2, done.returncode)
        data = json.loads(done.stdout)
        self.assertEqual("git-conventions-audit-no-patterns", data["code"])
        self.assertIn("subjectPatterns", data["message"])

    def test_bad_ref_and_dash_since_refuse(self):
        self.declare([r"x"])
        self.commit("Ana", "x")
        self.assertEqual(2, self.audit("--ref", "nope").returncode)
        self.assertEqual(2, self.audit("--since=-1").returncode)

    def test_without_audit_conventions_is_unchanged(self):
        done = subprocess.run([sys.executable, CQ, "git", "conventions", "--json"], cwd=self.root,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode)
        self.assertNotIn("authors", json.loads(done.stdout))


class ConventionsAuditHelp(unittest.TestCase):
    def test_cli_help_explains_the_flags_and_the_mcp_schema_stays_bare(self):
        out = subprocess.run([sys.executable, CQ, "git", "conventions", "--help"],
                             capture_output=True, text=True, encoding="utf-8").stdout
        flat = " ".join(out.split())
        for needle in ("subjectPatterns", "from this date on", "the audit reads"):
            self.assertIn(needle, flat)
        from quenching.mcp import catalog
        tools = {t["name"]: t for t in catalog.surface(present=lambda n: True).list_tools()}
        props = tools["git_conventions"]["inputSchema"]["properties"]
        for flag in ("audit", "since", "ref"):
            self.assertNotIn("description", props.get(flag, {}), flag)


if __name__ == "__main__":
    unittest.main()
