import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

import _paths  # noqa: F401
from quenching.components.commands.registry import (LEGACY_REGISTRY_RELPATH, REGISTRY_RELPATH,
                                                    cmd_registry)

ZONE = "# Automation\n\n<!-- GENERATED:BEGIN -->\nold\n<!-- GENERATED:END -->\n"
PRODUCT = pathlib.Path(__file__).resolve().parents[1]
CQ = PRODUCT / "assets" / "bin" / "cq"
MOLD = PRODUCT / "assets" / "templates" / "automation" / "registry.md"
# every shipped text that tells a person or an agent where the registry lives
TEXTS = ("skills/quenching-components/references/command-new.md",
         "references/components-align/align.md",
         "references/components-command-new/taxonomy.md",
         "assets/templates/README.md",
         "assets/templates/automation/registry.md",
         "assets/templates/automation/skills-standard.md")


def registry_path(base: pathlib.Path) -> pathlib.Path:
    return base.joinpath(*REGISTRY_RELPATH)


def legacy_path(base: pathlib.Path) -> pathlib.Path:
    return base.joinpath(*LEGACY_REGISTRY_RELPATH)


def put(path: pathlib.Path, text: str = ZONE) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def target_in(parent: pathlib.Path) -> pathlib.Path:
    target = parent / "target"
    (target / "commands" / "x").mkdir(parents=True)
    (target / "commands" / "x" / "y.md").write_text(
        '---\ndescription: do it. Use for "run y".\n---\n\nBody.\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    return target


def reindex(target: pathlib.Path, registry: str | None = None):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = cmd_registry(SimpleNamespace(registry=registry, json=True), str(target))
    return status, json.loads(output.getvalue())


class TheMoldStampsTheTypeTheTaxonomyNames(unittest.TestCase):
    def test_the_registry_page_is_a_project_page(self):
        self.assertIn("\ntype: project\n", MOLD.read_text(encoding="utf-8"))


class RegistryStaysInsideTheTargetRepo(unittest.TestCase):
    def test_an_ancestor_registry_outside_the_repo_is_never_rewritten(self):
        for place in (registry_path, legacy_path):
            with self.subTest(place=place.__name__):
                parent = pathlib.Path(tempfile.mkdtemp())
                target = target_in(parent)
                ancestor = put(place(parent))
                status, payload = reindex(target)
                self.assertEqual(status, 1)
                self.assertEqual(payload["findings"][0]["code"], "sk-no-registry")
                self.assertEqual(ancestor.read_text(encoding="utf-8"), ZONE)

    def test_a_registry_inside_the_repo_is_rewritten(self):
        parent = pathlib.Path(tempfile.mkdtemp())
        target = target_in(parent)
        own = put(registry_path(target))
        status, payload = reindex(target)
        self.assertEqual(status, 0)
        self.assertTrue(payload["changed"])
        self.assertIn("/x:y", own.read_text(encoding="utf-8"))

    def test_an_explicit_registry_outside_the_repo_still_holds(self):
        parent = pathlib.Path(tempfile.mkdtemp())
        target = target_in(parent)
        outside = put(registry_path(parent))
        status, payload = reindex(target, registry=str(outside))
        self.assertEqual(status, 0)
        self.assertIn("/x:y", outside.read_text(encoding="utf-8"))


def filled_zone(header: str, *rows: str) -> str:
    rule = "| --- " * (header.count("|") - 1) + "|"
    table = "\n".join([header, rule, *rows])
    return f"# Automation\n\n<!-- GENERATED:BEGIN -->\n{table}\n<!-- GENERATED:END -->\n"


class AFilledTriggerIsNeverEmptied(unittest.TestCase):
    HEADER = "| Command | Serves | Typical trigger |"

    def setUp(self):
        self.target = target_in(pathlib.Path(tempfile.mkdtemp()))
        for name in ("mute", "quiet|pipe"):
            (self.target / "commands" / "x" / f"{name.replace('|', '-')}.md").write_text(
                "---\ndescription: no quoted phrase here.\n---\n\nBody.\n", encoding="utf-8")

    def test_the_write_is_refused_naming_each_row_and_no_file_changes(self):
        zone = filled_zone(self.HEADER, '| /x:mute | x/ | "hush" |', '| `/x:quiet-pipe` | x/ | a \\| b |')
        own = put(registry_path(self.target), zone)
        before = own.read_bytes()
        status, payload = reindex(self.target)
        self.assertEqual(status, 1)
        self.assertEqual([(f["code"], f["command"]) for f in payload["findings"]],
                         [("sk-trigger-emptied", "/x:mute"), ("sk-trigger-emptied", "/x:quiet-pipe")])
        self.assertIn("hush", payload["findings"][0]["message"])
        self.assertIn("a | b", payload["findings"][1]["message"])
        self.assertEqual(own.read_bytes(), before)

    def test_the_columns_are_read_by_their_header(self):
        own = put(registry_path(self.target), filled_zone(
            "| Command | Skill | Serves | Typical trigger |", '| /x:mute | mute | x/ | "hush" |'))
        status, payload = reindex(self.target)
        self.assertEqual((status, payload["findings"][0]["command"]), (1, "/x:mute"))
        self.assertIn("hush", own.read_text(encoding="utf-8"))

    def test_an_empty_cell_a_gone_command_and_a_replaced_trigger_are_written(self):
        own = put(registry_path(self.target), filled_zone(
            self.HEADER, "| /x:mute | x/ | — |", '| /x:gone | x/ | "bye" |', '| /x:y | x/ | "old" |'))
        status, _ = reindex(self.target)
        self.assertEqual(status, 0)
        self.assertIn('"run y"', own.read_text(encoding="utf-8"))


class WhereTheRegistryLives(unittest.TestCase):
    def test_the_older_path_is_used_where_it_is_when_it_is_the_only_one(self):
        target = target_in(pathlib.Path(tempfile.mkdtemp()))
        legacy = put(legacy_path(target))
        status, payload = reindex(target)
        self.assertEqual((status, payload["changed"]), (0, True))
        self.assertIn("/x:y", legacy.read_text(encoding="utf-8"))
        self.assertFalse(registry_path(target).exists())

    def test_with_both_the_declared_path_wins_and_the_older_one_is_untouched(self):
        target = target_in(pathlib.Path(tempfile.mkdtemp()))
        own, legacy = put(registry_path(target)), put(legacy_path(target))
        status, _ = reindex(target)
        self.assertEqual(status, 0)
        self.assertIn("/x:y", own.read_text(encoding="utf-8"))
        self.assertEqual(legacy.read_text(encoding="utf-8"), ZONE)

    def test_every_text_names_the_path_the_tool_reads(self):
        for text in TEXTS:
            with self.subTest(text=text):
                # the templates table writes its paths relative to `docs/`
                relpath = REGISTRY_RELPATH[1:] if text.endswith("README.md") else REGISTRY_RELPATH
                self.assertIn("/".join(relpath), (PRODUCT / text).read_text(encoding="utf-8"))

    def test_the_mold_installed_where_the_remedy_says_closes_the_reindex(self):
        target = target_in(pathlib.Path(tempfile.mkdtemp()))

        def cq():
            done = subprocess.run([sys.executable, str(CQ), "components", "registry", "reindex", "--json"],
                                  cwd=target, capture_output=True, text=True, encoding="utf-8")
            return done.returncode, json.loads(done.stdout)

        status, payload = cq()
        self.assertEqual(status, 1)
        remedy = payload["findings"][0]["remedy"]
        self.assertIn("/".join(REGISTRY_RELPATH), remedy)
        put(registry_path(target), MOLD.read_text(encoding="utf-8"))
        self.assertEqual([(s, p["changed"]) for s, p in (cq(), cq())], [(0, True), (0, False)])


if __name__ == "__main__":
    unittest.main()
