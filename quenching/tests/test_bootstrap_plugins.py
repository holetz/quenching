"""The bootstrap's `opencode-plugins` item: both plugins installed from the deploy payload into the
person's own folder, one line each, one left out by name, and every entry of the person's kept.
Every run goes through the guarded temporary home of `test_bootstrap_script`."""

import _paths  # noqa: F401
import json
import pathlib
import re
import signal
import subprocess
import sys
import unittest

from test_bootstrap_script import GUARD, PLUGIN_ROOT, POSIX, Machine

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


class Entries(Case):
    def package(self, machine, folder, name):
        path = machine.root / folder
        path.mkdir(parents=True)
        (path / "package.json").write_text(json.dumps({"name": name}), encoding="utf-8")
        return str(path)

    def test_an_entry_the_person_already_has_is_kept_whatever_its_shape(self):
        for shape in (lambda path: path, lambda path: [path, {"a": 1}], lambda path: "file://" + path,
                      lambda path: {"package": path, "options": {"a": 1}},
                      lambda path: path + "/package.json", lambda path: "quenching-cache-opencode@0.1.0"):
            for key in ("plugins", "plugin"):
                machine = self.machine()
                mine = shape(self.package(machine, "my work/checkout", "quenching-cache-opencode"))
                self.write(machine, {key: [mine]})
                with self.subTest(entry=mine, key=key):
                    done = machine.run("--write", "--without-plugin", "quenching-quota")
                    self.assertEqual(0, done.returncode, done.stdout + done.stderr)
                    self.assertRegex(self.lines(done)["quenching-cache"], "^ok .*listed in")
                    self.assertEqual({key: [mine]}, json.loads(machine.config.read_text("utf-8")))
                    self.assertFalse((machine.plugins / "quenching-cache").exists())

    def test_a_folder_opencode_finds_by_itself_counts_as_listed(self):
        machine = self.machine()
        self.package(machine, "home/.config/opencode/plugins/bands", "quenching-cache-opencode")
        self.assertRegex(self.lines(machine.run("--check"))["quenching-cache"], "^ok ")

    def test_an_entry_the_person_removed_or_turned_off_stays_that_way(self):
        machine = self.machine()
        machine.run("--write")
        cache, quota = self.copies(machine)
        self.write(machine, {"plugins": [cache]})
        done = machine.run("--write")
        self.assertEqual(0, done.returncode)
        self.assertRegex(self.lines(done)["quenching-quota"], "^n/a .*you removed its entry; .*--with-plugin")
        self.assertEqual([cache], self.listed(machine))
        self.write(machine, {"plugins": [cache, "-quenching-quota"]})
        done = machine.run("--write", "--with-plugin", "quenching-quota")
        self.assertEqual(0, done.returncode)
        self.assertRegex(self.lines(done)["quenching-quota"], "^n/a .*turned off by `-quenching-quota`")
        self.assertEqual([cache, "-quenching-quota"], self.listed(machine))

    def test_a_dead_path_of_a_band_is_pointed_to_the_copy_with_its_options(self):
        machine = self.machine()
        self.write(machine, {"plugins": ["/gone/theirs", ["/gone/integrations/opencode-cache", {"a": 1}],
                                         {"package": "~/gone/quenching-quota/", "options": {"b": 2}}]})
        check = machine.run("--check")
        self.assertEqual(1, check.returncode)
        self.assertIn("`/gone/integrations/opencode-cache` in", self.lines(check)["quenching-cache"])
        self.assertIn("names a folder that does not exist", self.lines(check)["quenching-quota"])
        self.assertNotIn("/gone/theirs", check.stdout)
        self.assertEqual(0, machine.run("--write").returncode)
        cache, quota = self.copies(machine)
        self.assertEqual(["/gone/theirs", [cache, {"a": 1}], {"package": quota, "options": {"b": 2}}],
                         self.listed(machine))

    def test_a_dead_path_beside_a_live_one_is_the_persons_to_remove(self):
        machine = self.machine()
        live = self.package(machine, "checkout", "quenching-cache-opencode")
        self.write(machine, {"plugins": [live, "/gone/opencode-cache"]})
        line = self.lines(machine.run("--check"))["quenching-cache"]
        self.assertRegex(line, "^manual .*`/gone/opencode-cache` in .*remove it from there")

    def test_a_plugin_listed_twice_is_the_persons_to_settle(self):
        machine = self.machine()
        machine.run("--write")
        cache, quota = self.copies(machine)
        mine = self.package(machine, "checkout", "quenching-cache-opencode")
        for document, first, second in (({"plugins": [cache, quota, cache]}, cache, cache),
                                        ({"plugins": [mine, quota, [cache, {"a": 1}]]}, mine, cache),
                                        ({"plugins": [cache, quota], "plugin": [mine]}, cache, mine)):
            self.write(machine, document)
            for mode in ("--check", "--write"):
                with self.subTest(document=document, mode=mode):
                    done = machine.run(mode)
                    self.assertEqual(1, done.returncode, done.stdout + done.stderr)
                    self.assertIn(f"listed 2 times: `{first}` in {machine.config}, `{second}` in "
                                  f"{machine.config}; keep one", self.lines(done)["quenching-cache"])
                    self.assertRegex(self.lines(done)["quenching-cache"], "^manual ")
                    self.assertRegex(self.lines(done)["quenching-quota"], "^ok ")
                    self.assertEqual(document, json.loads(machine.config.read_text(encoding="utf-8")))

    def test_one_file_reached_by_two_paths_is_read_once(self):
        machine = self.machine()
        machine.run("--write")
        link = machine.home / "dotfiles.json"
        link.symlink_to(machine.config)
        machine.env["OPENCODE_CONFIG"] = str(link)
        done = machine.run("--check")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def test_the_guard_is_only_reported_when_dead_or_loaded_twice(self):
        machine = self.machine()
        live = self.package(machine, "checkout/opencode-guard", "quenching-guard")
        for entry, project, said in (("/gone/integrations/opencode-guard", False, "does not exist"),
                                     (live, False, None), (live, True, "a second time")):
            if project:
                self.package(machine, "repo/.opencode/plugins/quenching-guard", "quenching-guard")
            self.write(machine, {"plugins": [entry]})
            with self.subTest(entry=entry, project=project):
                done = machine.run("--write")
                self.assertEqual(1 if said else 0, done.returncode, done.stdout + done.stderr)
                self.assertIn(entry, self.listed(machine))
                found = re.findall(r"^  manual opencode-guard: (.*)$", done.stdout, re.M)
                self.assertEqual(1 if said else 0, len(found))
                if said:
                    self.assertIn(said, found[0])
                    self.assertIn(f"`{entry}` in {machine.config}", found[0])


class Comments(Case):
    TEXT = ('{\n  // mine\n  "experimental": { "todo": true }, // keep\n  "plugins": [\n'
            '    "mine@1.0.0", // the first\n    /* a dead one */\n    "/gone/opencode-quota"\n  ],\n}\n')

    def test_a_commented_config_takes_every_item_and_keeps_every_comment(self):
        machine = self.machine()
        self.write(machine, self.TEXT, "opencode.jsonc")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        cache, quota = self.copies(machine)
        self.assertEqual(self.TEXT.replace("true }", 'true, "subagent_depth": 4 }')
                         .replace('"/gone/opencode-quota"\n', f'"{quota}",\n    "{cache}"\n'),
                         machine.config.read_text(encoding="utf-8"))
        self.assertEqual([self.TEXT], [path.read_text(encoding="utf-8")
                                       for path in self.backups(machine, "*opencode.jsonc")])
        self.assertIn("nothing to write", machine.run("--write").stdout)
        self.assertEqual(1, len(self.backups(machine, "")))

    def test_a_text_that_looks_like_a_trailing_comma_is_kept(self):
        machine = self.machine()
        text = '{\n  // mine\n  "command": "[a, ] {b,}",\n  "plugins": ["mine", /* x */ ],\n}\n'
        self.write(machine, text, "opencode.jsonc")
        done = machine.run("--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn('"command": "[a, ] {b,}",', machine.config.read_text(encoding="utf-8"))

    def test_two_values_with_no_comma_between_them_are_not_joined(self):
        for body in ("1 2", "1/* x */2", "1,, "):
            machine = self.machine()
            text = f'{{\n  // mine\n  "a": [{body}]\n}}\n'
            self.write(machine, text, "opencode.jsonc")
            with self.subTest(body=body):
                self.assertEqual(1, machine.run("--write").returncode)
                self.assertEqual(text, machine.config.read_text(encoding="utf-8"))

    def test_each_change_has_its_own_backup_whatever_the_clock_says(self):
        machine = self.machine()
        self.write(machine, self.TEXT, "opencode.jsonc")
        script = machine.script.read_text(encoding="utf-8")
        frozen = script.replace('time.strftime("%Y%m%dT%H%M%S")', '"20990101T000000"')
        self.assertNotEqual(script, frozen)
        machine.script.write_text(frozen, encoding="utf-8")
        machine.run("--write", "--without-plugin", "quenching-cache")
        between = machine.config.read_text(encoding="utf-8")
        machine.run("--write", "--with-plugin", "quenching-cache")
        after = machine.config.read_text(encoding="utf-8")
        machine.config.write_text(after.replace('"subagent_depth": 4', '"subagent_depth": 1'), encoding="utf-8")
        lowered = machine.config.read_text(encoding="utf-8")
        machine.run("--write")
        self.assertEqual([self.TEXT, between, lowered],
                         [path.read_text(encoding="utf-8") for path in self.backups(machine, "*opencode.jsonc")])

    def test_a_file_that_does_not_parse_is_left_alone_and_the_snippet_printed(self):
        machine = self.machine()
        text = '{\n  // mine\n  "plugins": ["mine"\n'
        self.write(machine, text, "opencode.jsonc")
        for _run in range(2):
            done = machine.run("--write")
            self.assertEqual(1, done.returncode, done.stdout + done.stderr)
            self.assertEqual(text, machine.config.read_text(encoding="utf-8"))
            self.assertEqual([], self.backups(machine, "*opencode.jsonc"))
            self.assertEqual(1, done.stdout.count(f"all that is pending in {machine.config}:"))
            for copy in self.copies(machine):
                self.assertIn(f'paste: add to its "plugins" list:  "{copy}"', done.stdout)
                self.assertTrue((pathlib.Path(copy) / "package.json").is_file())
        self.assertIn("nothing to write", done.stdout)

    def test_an_edit_that_would_lose_a_comment_is_one_snippet_for_the_whole_file(self):
        machine = self.machine()
        text = '{\n  "experimental": {"todo": true},\n  "plugins": ["mine"]\n}\n// end\n'
        self.write(machine, text, "opencode.jsonc")
        script = machine.script.read_text(encoding="utf-8")
        machine.script.write_text(script.replace("    result = splicer.result()\n",
                                                 "    result = splicer.result().replace('// end', '')\n"),
                                  encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("would not keep every comment", done.stdout)
        block = done.stdout.partition(f"all that is pending in {machine.config}:")[2]
        self.assertEqual(3, block.partition("about to write")[0].count("paste: "))
        self.assertEqual(text, machine.config.read_text(encoding="utf-8"))


class Together(Case):
    """`--write` runs that overlap: one plans and applies at a time, for the whole person."""

    ANNOUNCE = '    print("\\nabout to write outside the repository:")\n'

    def patch(self, machine, old, new):
        script = machine.script.read_text(encoding="utf-8")
        self.assertEqual(1, script.count(old), old)
        machine.script.write_text(script.replace(old, new), encoding="utf-8")

    def start(self, machine, *args):
        return subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", GUARD, str(machine.root), str(machine.script), *args],
            env=machine.environment(), cwd=machine.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8")

    def lock(self, machine):
        return machine.home / ".local" / "share" / "quenching" / "bootstrap.lock"

    def test_four_writes_from_two_repositories_leave_one_entry_each_and_the_original_saved(self):
        first = self.machine()
        second = self.machine(beside=first)
        self.write(first, Comments.TEXT, "opencode.jsonc")
        for machine in (first, second):  # each one stops between its plan and its writes
            self.patch(machine, self.ANNOUNCE, "    time.sleep(0.7)\n" + self.ANNOUNCE)
        runs = [self.start(machine, "--write") for machine in (first, second, first, second)]
        for run in runs:
            out, err = run.communicate(timeout=60)
            self.assertEqual(0, run.returncode, out + err)
        cache, quota = self.copies(first)
        self.assertEqual(["mine@1.0.0", quota, cache], [
            entry for entry in re.findall(r'^    "(.*?)"', first.config.read_text(encoding="utf-8"), re.M)])
        self.assertEqual([Comments.TEXT], [path.read_text(encoding="utf-8") for machine in (first, second)
                                           for path in self.backups(machine, "*opencode.jsonc")])
        self.assertEqual(0, first.run("--check").returncode)

    def test_a_write_that_waits_too_long_says_so_and_writes_nothing(self):
        import fcntl
        machine = self.machine()
        self.lock(machine).parent.mkdir(parents=True)
        self.patch(machine, "LOCK_WAIT = 60", "LOCK_WAIT = 0.3")
        with open(self.lock(machine), "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            before = machine.tree()
            done = machine.run("--write")
            self.assertEqual(2, done.returncode, done.stdout + done.stderr)
            self.assertIn("another bootstrap run is writing; waiting up to 0.3 s", done.stderr)
            self.assertIn(f"still holds {self.lock(machine)}", done.stderr)
            self.assertIn("nothing was written", done.stderr)
            for argv in ((), ("--check",)):
                self.assertEqual((1, ""), (machine.run(*argv).returncode, machine.run(*argv).stderr))
            self.assertEqual(before, machine.tree())
        self.assertEqual(0, machine.run("--write").returncode)

    def test_a_dry_run_takes_no_lock(self):
        machine = self.machine()
        machine.run()
        machine.run("--check")
        self.assertEqual([], machine.tree())

    def test_a_killed_run_releases_the_lock(self):
        machine = self.machine()
        whole = machine.script.read_text(encoding="utf-8")
        self.patch(machine, self.ANNOUNCE, "    os.kill(os.getpid(), 9)\n" + self.ANNOUNCE)
        self.assertEqual(-signal.SIGKILL, machine.run("--write").returncode)
        self.assertTrue(self.lock(machine).is_file())
        machine.script.write_text(whole, encoding="utf-8")
        done = machine.run("--write")
        self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_a_file_that_stops_parsing_after_the_plan_is_a_failed_item(self):
        machine = self.machine()
        self.write(machine, {"plugins": ["mine"]})
        self.patch(machine, self.ANNOUNCE, f"    Path({str(machine.config)!r}).write_text('')\n" + self.ANNOUNCE)
        done = machine.run("--write")
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertRegex(done.stderr, "failed opencode-plugins: .*could not be read")
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual("", machine.config.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
