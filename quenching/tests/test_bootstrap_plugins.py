"""The bootstrap's `opencode-plugins` item: both plugins installed from the deploy payload into the
person's own folder, one line each, one left out by name, and every entry of the person's kept.
Every run goes through the guarded temporary home of `test_bootstrap_script`."""

import _paths  # noqa: F401
import json
import re
import unittest

from test_bootstrap_script import PLUGIN_ROOT, POSIX, Machine

from quenching.deploy import tree as deploy_tree

NAMES = ("quenching-cache", "quenching-quota")
QUOTA = PLUGIN_ROOT.parent / "integrations" / "opencode-quota"


@unittest.skipUnless(POSIX, "the POSIX stand-ins")
class Case(unittest.TestCase):
    def machine(self, version="12.3.0", **kwargs):
        machine = Machine(["opencode"], version=version, plugins=True, **kwargs)
        self.addCleanup(machine.close)
        cq = machine.repo / ".agents" / "quenching" / "bin" / "cq"
        cq.parent.mkdir(parents=True)
        cq.touch()
        machine.plugins = machine.home / ".local" / "share" / "quenching" / "plugins"
        machine.config = machine.home / ".config" / "opencode" / "opencode.json"
        return machine

    def write(self, machine, document, name="opencode.json"):
        machine.config = machine.config.with_name(name)
        machine.config.parent.mkdir(parents=True, exist_ok=True)
        text = document if isinstance(document, str) else json.dumps(document)
        machine.config.write_text(text, encoding="utf-8")

    def listed(self, machine):
        return json.loads(machine.config.read_text(encoding="utf-8")).get("plugins")

    def copies(self, machine):
        return [str(machine.plugins / name) for name in NAMES]

    def lines(self, done):
        """`{plugin: its line}` of a run's report."""
        found = re.findall(r"^  (\S+ +opencode-plugins: (\S+) — .*)$", done.stdout, re.M)
        self.assertEqual(list(NAMES), [name for _line, name in found], done.stdout + done.stderr)
        return {name: line for line, name in found}

    def backups(self, machine, pattern):
        return sorted((machine.repo / ".quenching" / "bootstrap" / "backups").glob(f"*/{pattern}"))


class Install(Case):
    def test_write_installs_both_and_the_next_run_has_nothing_to_do(self):
        machine = self.machine()
        self.assertEqual(["todo", "todo"],
                         [line.split()[0] for line in self.lines(machine.run("--check")).values()])
        self.assertFalse(machine.plugins.exists())
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(self.copies(machine), self.listed(machine))
        for name, source in zip(NAMES, deploy_tree.BANDS):
            files = deploy_tree.band_plugin_files(PLUGIN_ROOT, source)
            for rel, (data, _mode) in files.items():
                self.assertEqual(data, (machine.plugins / name / rel).read_bytes(), rel)
            marker = json.loads((machine.plugins / name / ".quenching-plugin.json").read_text())
            self.assertEqual(("12.3.0", sorted(files)), (marker["version"], marker["files"]))
        self.assertEqual({name: "added" for name in NAMES},
                         json.loads((machine.plugins / "state.json").read_text()))
        before = {path: path.stat().st_mtime_ns for path in machine.home.rglob("*")}
        self.assertEqual(0, machine.run("--check").returncode)
        again = machine.run("--write")
        self.assertEqual((0, True), (again.returncode, "nothing to write" in again.stdout))
        self.assertEqual(before, {path: path.stat().st_mtime_ns for path in machine.home.rglob("*")})

    def test_the_dry_run_says_what_each_plugin_reads_and_does(self):
        lines = self.lines(self.machine().run())
        for said in ("your Claude subscription token", "sends it only to its own provider, Anthropic",
                     "api.anthropic.com", "5-hour and weekly"):
            self.assertIn(said, lines["quenching-quota"])
        for said in ("the chat's last reply", "prompt cache", "no network of its own"):
            self.assertIn(said, lines["quenching-cache"])
        for line in lines.values():
            self.assertIn("removing its `plugins` entry turns it off", line)

    def test_the_quota_token_reaches_only_its_provider_as_the_dry_run_says(self):
        sources = {path.relative_to(QUOTA).as_posix(): path.read_text(encoding="utf-8")
                   for folder in ("src", "gui") for path in (QUOTA / folder).rglob("*")
                   if path.suffix in (".ts", ".tsx", ".js")}
        whole = "\n".join(sources.values())
        code = re.sub(r"^\s*(//|\*|/\*).*$", "", whole, flags=re.M)
        self.assertEqual({"https://api.anthropic.com/api/oauth/usage"},
                         set(re.findall(r"""\b\w+://[^\s"'`]+""", code)))
        self.assertEqual(["fetcher(USAGE_URL,"], re.findall(r"\bfetch(?:er)?\([^)\s]*", code))
        self.assertIn('redirect: "error"', sources["src/fetch.ts"])
        self.assertIsNone(re.search(
            r"node:(https?|http2|net|tls|dgram|dns)\b|WebSocket|XMLHttpRequest|EventSource|Bun\.", code))
        # The two modules that hold the token write no file; `cq.ts`, the one child process, has none.
        for rel in ("src/token.ts", "src/fetch.ts"):
            self.assertNotRegex(sources[rel], r"writeFile|appendFile|createWriteStream|spawn|console\.")
        self.assertNotIn("token", re.sub(r"^\s*//.*$", "", sources["src/cq.ts"], flags=re.M).lower())

    def test_a_list_the_person_has_is_extended_and_its_file_backed_up_once(self):
        machine = self.machine()
        self.write(machine, {"experimental": {"todo": True}, "plugins": ["mine@1.0.0"]})
        before = machine.config.read_bytes()
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(["mine@1.0.0", *self.copies(machine)], self.listed(machine))
        self.assertIn("done   opencode-depth", done.stdout)
        saved = self.backups(machine, "*opencode.json")
        self.assertEqual([before], [path.read_bytes() for path in saved])
        self.assertRegex(saved[0].parent.name, r"^\d{8}T\d{6}$")

    def test_without_the_opencode_harness_there_is_no_item(self):
        machine = Machine(["claude"])
        self.addCleanup(machine.close)
        self.assertNotIn("opencode-plugins", machine.run("--check").stdout)

    def test_a_payload_without_the_plugins_names_the_deploy(self):
        machine = self.machine()
        (machine.repo / ".agents/quenching/assets/opencode-quota/package.json").unlink()
        done = machine.run("--write")
        self.assertEqual(1, done.returncode)
        self.assertRegex(self.lines(done)["quenching-quota"], "^manual .*run `cq deploy --write` in")
        self.assertEqual(self.copies(machine)[:1], self.listed(machine))


class LeftOut(Case):
    def test_a_plugin_left_out_by_name_is_remembered(self):
        machine = self.machine()
        preview = self.lines(machine.run("--check", "--without-plugin", "quenching-quota"))
        self.assertIn("leave it out from now on", preview["quenching-quota"])
        self.assertFalse(machine.plugins.exists())
        done = machine.run("--write", "--without-plugin", "quenching-quota")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        for _run in range(2):
            self.assertEqual(self.copies(machine)[:1], self.listed(machine))
            self.assertFalse((machine.plugins / "quenching-quota").exists())
            done = machine.run("--write")
            self.assertEqual(0, done.returncode)
            self.assertRegex(self.lines(done)["quenching-quota"],
                             "^n/a .*left out; `bootstrap.sh --write --with-plugin quenching-quota`")
        self.assertEqual("removed", json.loads((machine.plugins / "state.json").read_text())["quenching-quota"])

    def test_it_comes_back_only_when_asked(self):
        machine = self.machine()
        machine.run("--write", "--without-plugin", "quenching-quota")
        done = machine.run("--write", "--with-plugin", "quenching-quota")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual(self.copies(machine), self.listed(machine))
        self.assertEqual(0, machine.run("--check").returncode)

    def test_a_listed_one_is_the_persons_to_remove(self):
        machine = self.machine()
        machine.run("--write")
        before = machine.config.read_bytes()
        done = machine.run("--write", "--without-plugin", "quenching-cache")
        self.assertEqual(1, done.returncode)
        self.assertIn(f"remove `{self.copies(machine)[0]}` from {machine.config}",
                      self.lines(done)["quenching-cache"])
        self.assertEqual(before, machine.config.read_bytes())

    def test_an_unknown_name_and_a_contradiction_are_refused(self):
        machine = self.machine()
        for argv in (("--without-plugin", "quenching-hud"),
                     ("--without-plugin", "quenching-cache", "--with-plugin", "quenching-cache")):
            self.assertEqual(2, machine.run("--write", *argv).returncode)
        self.assertEqual([], machine.tree())


class Versions(Case):
    def test_two_repositories_keep_the_newest_copy(self):
        old = self.machine("12.3.0")
        new = self.machine("12.10.0", beside=old)
        source = new.repo / ".agents/quenching/assets/opencode-cache/src"
        (source / "index.ts").write_text("// newer\n", encoding="utf-8")
        (source / "autocompact.ts").unlink()
        old.run("--write")
        copy = old.plugins / "quenching-cache" / "src"
        before = (copy / "index.ts").read_bytes()
        done = new.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("update its copy", done.stdout)
        self.assertEqual("// newer\n", (copy / "index.ts").read_text(encoding="utf-8"))
        self.assertFalse((copy / "autocompact.ts").exists())
        saved, = self.backups(new, "*quenching-cache")
        self.assertEqual(before, (saved / "src" / "index.ts").read_bytes())
        for machine in (old, new):
            done = machine.run("--write")
            self.assertEqual((0, True), (done.returncode, "nothing to write" in done.stdout))
        self.assertEqual("// newer\n", (copy / "index.ts").read_text(encoding="utf-8"))
        self.assertEqual(self.copies(old), self.listed(old))

    def test_a_copy_with_a_file_gone_is_repaired(self):
        machine = self.machine()
        machine.run("--write")
        gone = machine.plugins / "quenching-quota" / "package.json"
        gone.unlink()
        self.assertIn("repair its copy", self.lines(machine.run("--check"))["quenching-quota"])
        self.assertEqual(0, machine.run("--write").returncode)
        self.assertTrue(gone.is_file())
        self.assertEqual(self.copies(machine), self.listed(machine))

    def test_a_folder_of_the_persons_is_never_replaced(self):
        machine = self.machine()
        mine = machine.plugins / "quenching-cache" / "mine.txt"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine", encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(1, done.returncode)
        self.assertRegex(self.lines(done)["quenching-cache"], "^manual .*was not written by this script")
        self.assertEqual([mine], list(mine.parent.iterdir()))
        self.assertEqual(self.copies(machine)[1:], self.listed(machine))


if __name__ == "__main__":
    unittest.main()
