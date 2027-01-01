"""A plain push to a throwaway bare repository on this disk passes guard-shell; every doubt keeps the
answer of before. Real repositories, because the decision is what git itself resolves."""

import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  (temp root and git isolation)

HOOK = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks" / "guard-shell.py"
spec = importlib.util.spec_from_file_location("local_push_guard_shell", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

# What a session may export and the guard accepts; the suite's own `GIT_CONFIG_*` would ask.
KEPT = ("GIT_EDITOR", "GIT_PAGER", "GIT_TERMINAL_PROMPT")


def git(where, *args):
    subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


@unittest.skipIf(os.name != "posix", "the guard asks for every push outside posix")
class LocalPush(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith("GIT_") or name in KEPT}
        environment.update(HOME=str(self.tmp), XDG_CONFIG_HOME=str(self.tmp / "xdg"),
                           CLAUDE_CODE_ENTRYPOINT="cli")
        environment.pop("CLAUDE_PROJECT_DIR", None)
        patch = mock.patch.dict(os.environ, environment, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.bare = self.tmp / "bare.git"
        self.work = self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", str(self.bare))
        git(self.tmp, "init", "-q", "-b", "main", str(self.work))
        git(self.work, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.work, "remote", "add", "origin", str(self.bare))

    def decision(self, command, cwd=None, tool="Bash", mode="default"):
        out = guard.decide(json.dumps({"tool_name": tool, "permission_mode": mode,
                                       "cwd": str(cwd or self.work), "tool_input": {"command": command}}))
        return (out.get("hookSpecificOutput") or {}).get("permissionDecision", "allow")

    def passes(self, command, **kwargs):
        self.assertEqual(self.decision(command, **kwargs), "allow", command)

    def held(self, command, answer="ask", **kwargs):
        self.assertEqual(self.decision(command, **kwargs), answer, command)

    def config(self, *args, where=None):
        git(where or self.work, "config", *args)

    def protected(self):
        """The session's project: a repository with a linked worktree, and its `.git`."""
        project = self.tmp / "project"
        git(self.tmp, "init", "-q", "-b", "main", str(project))
        git(project, "commit", "-q", "--allow-empty", "-m", "init")
        git(project, "worktree", "add", "-q", "-b", "side", str(self.tmp / "side"))
        os.environ["CLAUDE_PROJECT_DIR"] = str(project)
        return project

    def bare_in(self, folder):
        nested = folder / "nested.git"
        git(self.tmp, "init", "-q", "--bare", str(nested))
        return nested

    def submodule(self):
        """A superproject holding a submodule, both with a commit."""
        top = self.tmp / "top"
        git(self.tmp, "init", "-q", "-b", "main", str(top))
        git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.work), "sub")
        git(top, "commit", "-q", "-m", "init")
        return top, top / "sub"

    def test_the_checkout_of_a_submodule_and_of_its_superproject(self):
        top, sub = self.submodule()
        self.config("remote.origin.url", str(self.bare), where=sub)
        self.passes("git push origin main", cwd=sub)
        for folder in (sub, top):
            self.config("remote.origin.url", str(self.bare_in(folder)), where=sub)
            self.held("git push origin main", cwd=sub)

    def test_a_linked_worktree_of_a_submodule(self):
        top, sub = self.submodule()
        side = self.tmp / "subside"
        git(sub, "worktree", "add", "-q", "-b", "side", str(side))
        for folder in (sub, top):
            self.config("remote.origin.url", str(self.bare_in(folder)), where=sub)
            self.held("git push origin main", cwd=side)

    def test_a_separate_git_dir(self):
        checkout = self.tmp / "checkout"
        git(self.tmp, "init", "-q", "-b", "main", "--separate-git-dir", str(self.tmp / "store"), str(checkout))
        git(checkout, "commit", "-q", "--allow-empty", "-m", "init")
        git(checkout, "remote", "add", "origin", str(self.bare))
        self.passes("git push origin main", cwd=checkout)
        side = self.tmp / "sepside"
        git(checkout, "worktree", "add", "-q", "-b", "side", str(side))
        # from a linked worktree git records nowhere where the main checkout is
        self.held("git push origin main", cwd=side)
        self.config("remote.origin.url", str(self.bare_in(checkout)), where=checkout)
        self.held("git push origin main", cwd=checkout)
        self.held("git push origin main", cwd=side)

    def test_core_worktree(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        self.config("core.worktree", str(elsewhere))
        self.passes("git push origin main")
        self.config("remote.origin.url", str(self.bare_in(elsewhere)))
        self.held("git push origin main")

    def test_an_address_holding_a_control_character(self):
        # `get-url` prints it as two lines that both look harmless; git pushes to the joined path
        for separator in ("\n", "\r", "\t"):
            self.config("remote.origin.url", f"{self.bare}{separator}{self.bare}")
            self.held("git push origin main")
        self.config("remote.origin.url", str(self.bare))
        self.config("--add", "remote.origin.pushurl", f"{self.bare}\n{self.bare}")
        self.config("--add", "remote.origin.pushurl", str(self.bare))
        self.held("git push origin main")

    def test_plain_forms_pass(self):
        for command in ("git push origin main", "git push -u origin HEAD:main", "git push -q origin main 2>&1 | tail -3",
                        "git push origin main 2>/dev/null; git push origin main", "git push origin"):
            self.passes(command)
        self.passes(f"cd {self.work} && git push origin main", cwd=self.tmp)
        self.passes(f"git -C {self.work} push origin main", cwd=self.tmp)
        self.passes("git -C work push origin main", cwd=self.tmp)

    def test_passes_where_no_one_can_answer(self):
        self.passes("git push origin main", mode="bypassPermissions")

    def test_file_url(self):
        self.config("remote.origin.url", f"file://{self.bare}")
        self.passes("git push origin main")

    def test_addresses_that_are_not_a_plain_local_path(self):
        for url in (f"file://localhost{self.bare}", f"file://host{self.bare}", f"//server{self.bare}",
                    "\\\\server\\share\\bare.git", f"host:{self.bare}", f"user@host:{self.bare}",
                    f"ssh://host{self.bare}", "https://example.com/x.git", "../bare.git",
                    f"ext::git-receive-pack {self.bare}", f"file://{self.tmp}/work/../bare.git",
                    f"file://{self.tmp}/bare%2egit", str(self.tmp / "missing.git")):
            self.config("remote.origin.url", url)
            self.held("git push origin main")

    def test_every_push_address_is_judged(self):
        other = self.tmp / "other.git"
        git(self.tmp, "init", "-q", "--bare", str(other))
        self.config("--add", "remote.origin.pushurl", str(self.bare))
        self.config("--add", "remote.origin.pushurl", str(other))
        self.passes("git push origin main")
        self.config("--add", "remote.origin.pushurl", "https://example.com/x.git")
        self.held("git push origin main")

    def test_rewrites_are_applied(self):
        for key in ("insteadOf", "pushInsteadOf"):
            self.config(f"url.https://example.com/.{key}", f"{self.tmp}/")
            self.held("git push origin main")
            self.config("--unset", f"url.https://example.com/.{key}")
        self.config(f"url.{self.bare}.insteadOf", "throwaway:")
        self.config("remote.origin.url", "throwaway:")
        self.passes("git push origin main")

    def test_rewrite_from_the_global_file(self):
        (self.tmp / ".gitconfig").write_text(f'[url "https://example.com/"]\n\tpushInsteadOf = {self.tmp}/\n')
        self.held("git push origin main")

    def test_destinations_inside_a_protected_repository(self):
        project = self.protected()
        nested = project / "nested.git"
        git(self.tmp, "init", "-q", "--bare", str(nested))
        inside_side = self.tmp / "side" / "nested.git"
        git(self.tmp, "init", "-q", "--bare", str(inside_side))
        link = self.tmp / "link.git"
        link.symlink_to(nested)
        gitlink = self.tmp / "gitlink.git"
        gitlink.symlink_to(project / ".git")
        for url in (project, project / ".git", self.tmp / "side", nested, inside_side, link, gitlink,
                    f"file://{link}"):
            self.config("remote.origin.url", str(url))
            self.held("git push origin main")

    def test_a_bare_repository_inside_the_repository_pushed_from(self):
        nested = self.work / "nested.git"
        git(self.tmp, "init", "-q", "--bare", str(nested))
        self.config("remote.origin.url", str(nested))
        self.held("git push origin main")

    def test_a_non_bare_destination_without_a_known_project(self):
        other = self.tmp / "clone"
        git(self.tmp, "init", "-q", str(other))
        for url in (other, other / ".git"):
            self.config("remote.origin.url", str(url))
            self.held("git push origin main")

    def test_destination_that_runs_or_redirects(self):
        hook = self.bare / "hooks" / "post-receive"
        hook.write_text("#!/bin/sh\n")
        self.held("git push origin main")
        hook.unlink()
        self.passes("git push origin main")
        hooks = self.tmp / "hooks"
        hooks.mkdir()
        (hooks / "update").write_text("#!/bin/sh\n")
        self.config("core.hooksPath", str(hooks), where=self.bare)
        self.held("git push origin main")
        self.config("core.hooksPath", "relative", where=self.bare)
        self.held("git push origin main")
        self.config("--unset", "core.hooksPath", where=self.bare)
        shutil.rmtree(self.bare / "refs")
        (self.bare / "refs").symlink_to(self.work / ".git" / "refs")
        self.held("git push origin main")

    def test_hooks_of_the_repository_pushed_from(self):
        for name in ("pre-push", "reference-transaction"):
            hook = self.work / ".git" / "hooks" / name
            hook.write_text("#!/bin/sh\n")
            self.held("git push origin main")
            hook.unlink()
        self.config("core.hooksPath", "relative")
        self.held("git push origin main")
        self.config("--unset", "core.hooksPath")
        for where in (self.work, self.bare):
            self.config("hook.mirror.command", "sh mirror.sh", where=where)
            self.held("git push origin main")
            self.config("--unset", "hook.mirror.command", where=where)

    def test_a_symlinked_working_directory(self):
        project = self.protected()
        del os.environ["CLAUDE_PROJECT_DIR"]
        nested = project / "nested.git"
        git(self.tmp, "init", "-q", "--bare", str(nested))
        (project / "sub").mkdir()
        link = self.tmp / "sublink"
        link.symlink_to(project / "sub")
        self.config("remote.origin.url", str(nested))
        self.held(f"git -C {self.work} push origin main", cwd=link)

    def test_a_folder_git_does_not_read_as_a_repository(self):
        fake = self.tmp / "fake"
        (fake / "objects").mkdir(parents=True)
        (fake / "refs").mkdir()
        (fake / "HEAD").write_text("nothing\n")
        (fake / "config").write_text("[core]\n\tbare = true\n")
        self.config("remote.origin.url", str(fake))
        self.held("git push origin main")

    def test_configuration_that_sends_elsewhere_or_forces(self):
        for key, value in (("remote.origin.receivepack", "sh x"), ("remote.origin.vcs", "hg"),
                           ("remote.origin.push", "+refs/heads/*:refs/heads/*"), ("remote.origin.mirror", "false"),
                           ("push.recurseSubmodules", "on-demand"), ("submodule.recurse", "true")):
            self.config(key, value)
            self.held("git push origin main")
            self.config("--unset", key)
        self.passes("git push origin main")

    def test_commands_that_change_what_is_read(self):
        away = self.tmp / "away"
        git(self.tmp, "init", "-q", "-b", "main", str(away))
        git(away, "remote", "add", "origin", "https://example.com/x.git")
        for command in (f"cd {away} && git push origin main", f"git -C {away} push origin main",
                        "git -c remote.origin.pushurl=https://example.com/x.git push origin main",
                        f"git --git-dir={away}/.git push origin main", f"git --git-dir {away}/.git push origin main",
                        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.pushurl GIT_CONFIG_VALUE_0=x:y git push origin main",
                        f"GIT_DIR={away}/.git git push origin main", f"HOME={away} git push origin main",
                        "export GIT_DIR=x; git push origin main",
                        "git remote set-url origin https://example.com/x.git && git push origin main",
                        "git config remote.origin.pushurl x:y; git push origin main",
                        "echo x > .git/config; git push origin main", "git push origin main > .git/config",
                        "git push origin main & git remote set-url origin x:y",
                        "git push origin main | tee .git/config", "cd nowhere && git push origin main",
                        "cd /nowhere; git push origin main", "cd .. && git push origin main"):
            self.held(command)

    def test_wrappers_and_expansions(self):
        for command in ("sh -c 'git push origin main'", "bash -c \"git push origin main\"", "env git push origin main",
                        "sudo git push origin main", "xargs git push origin main", "timeout 5 git push origin main",
                        "eval git push origin main", "command git push origin main", "/usr/bin/git push origin main",
                        "(git push origin main)", "git push $REMOTE main", "git push \"origin\" main",
                        "git push origin main $(true)", "git push orig\\\nin main", "git push origin main # x",
                        "if true; then git push origin main; fi", "bash <<EOF\ngit push origin main\nEOF"):
            self.held(command)

    def test_other_push_forms_keep_their_answer(self):
        self.held(f"git push {self.bare} main")
        self.held("git push")
        self.held("git push --all origin")
        self.held("git push --receive-pack=x origin main")
        self.held("git push --no-verify origin main")
        self.held("git push --tags origin")
        self.held("git push origin v1.2.3")
        self.held("git push --force-with-lease origin main")
        self.held("git push -d origin main")
        self.held("git push origin :main")
        self.held("git send-pack origin main")
        for command in ("git push --force origin main", "git push -f origin main", "git push origin +main",
                        "git push --mirror origin", "git push origin main && git push -f origin main"):
            self.held(command, "deny")

    def test_inherited_environment(self):
        for name in ("GIT_DIR", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_COUNT", "GIT_EXEC_PATH"):
            with mock.patch.dict(os.environ, {name: "x"}):
                self.held("git push origin main")

    def test_powershell_and_a_slow_git(self):
        self.held("git push origin main", tool="PowerShell")
        with mock.patch.object(guard, "LOCAL_BUDGET", 0.0):
            self.held("git push origin main")


if __name__ == "__main__":
    unittest.main()
