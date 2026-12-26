"""An old spec store and the real `cq` over it: a throwaway repository whose `origin` is a code host.

`gh` and `az` are the stateful fakes of `_fake_gh` and `_fake_az`, first on PATH, and a fake ssh
serves `origin` from a bare folder, so no real tracker, login or network is ever reached. The old
items are built in the form an older version stored them: the marker, the title held by the tracker,
the tags and the assignee in its own fields, a long body cut into continuation comments.

Not named `test*.py`, therefore never collected as a test.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import _fake_az
import _fake_gh
from quenching.common import remote as remotes
from quenching.specs.backends.hybrid import (GH_PART_MAX, hybrid_project, hybrid_split, hybrid_wrap,
                                             hybrid_wrap_part)
from quenching.specs.parse import FIELD_KEYS, strip_frontmatter_keys

CQ = str(pathlib.Path(remotes.__file__).resolve().parents[2] / "cq")
TESTS = str(pathlib.Path(__file__).resolve().parent)
#: `LEGACY_STOP=before-push|after-push` kills the whole run at that moment of its first push.
FAKE_SSH = """import os, signal, subprocess, sys
service = "receive-pack" if "receive-pack" in sys.argv[-1] else "upload-pack"
stop = os.environ.get("LEGACY_STOP") if service == "receive-pack" else None
if stop == "before-push":
    os.killpg(os.getpgid(0), signal.SIGKILL)
code = subprocess.call(["git", service, {bare!r}])
if stop == "after-push":
    os.killpg(os.getpgid(0), signal.SIGKILL)
sys.exit(code)
"""
FAKE_TOOL = """#!{python}
import sys
sys.path.insert(0, {tests!r})
import {module} as fake
argv = sys.argv[1:]
code, out, err = fake.run({state!r}, argv, *([sys.stdin.read()] if "--input" in argv else []))
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(code)
"""


def spec_doc(title, *extra, body="", tasks="- [ ] 1.1 Do it\n"):
    """A canonical document; `extra` are whole frontmatter lines, in the order they are held."""
    head = "\n".join([f"title: {title}", "date: 2026-01-02", *extra])
    return (f"---\n{head}\n---\n\n# {title}\n\n## Problem\n\nWhy — {title}, com acentuação.\n{body}\n"
            f"## Tasks\n\n### 1. Work\n\n{tasks}")


#: `(phase, document)` by id: what the old store holds, and what the branch must hold after the move.
#: The keys a tracker keeps in fields of its own come last, in the order the move puts them back.
LONG = "\n" + "".join(f"Linha {n}: {'x' * 90}\n" for n in range(2000))
DOCS = {
    11: ("plans", spec_doc("One", "priority: {level: high, complexity: low, date: 2026-01-02}",
                           "approved: {date: 2026-01-03, by: human-in-context}",
                           'tags: ["alpha", "front:specs"]', "assignee: ana")),
    12: ("plans", spec_doc("Two", 'dependsOn: ["11", "14"]', "workItemType: spec")),
    13: ("plans", spec_doc("Long one", body=LONG)),
    14: ("archive", spec_doc("Closed", "branch: {base: main, work: plan/14-closed}",
                             "outcome: done", 'tags: ["alpha"]', "assignee: bruno",
                             tasks="- [x] 1.1 Done\n      commit: abc1234\n")),
}


def held_fields(text):
    """What of the document the tracker holds in fields of its own: `(tags, assignee)`."""
    from quenching.common.frontmatter import parse_frontmatter
    fields = parse_frontmatter(text)
    return list(fields.get("tags") or []), fields.get("assignee")


@unittest.skipIf(os.name == "nt", "the fakes are POSIX scripts found on PATH")
class LegacyStore(unittest.TestCase):
    """The repository, its bare `origin` and the fake of `TOOL`."""

    ORIGIN = "git@github.com:org/repo.git"
    TOOL = "gh"
    FAKE = _fake_gh
    BACKEND = "github"
    SPECS: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="quenching-legacy-")
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name)
        self.repo, self.bare = self.base / "repo", self.base / "store.git"
        self.tools, home = self.base / "tools", self.base / "home"
        for folder in (self.repo, self.tools, home):
            folder.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("QUENCHING_")}
        self.env.update(HOME=str(home), XDG_CACHE_HOME=str(self.base / "cache"),
                        XDG_CONFIG_HOME=str(home / "config"), GIT_TERMINAL_PROMPT="0",
                        GIT_ALLOW_PROTOCOL="file:ssh", QUENCHING_USER_CONFIG=str(home / "none.json"),
                        PATH=f"{self.tools}{os.pathsep}{os.environ['PATH']}")
        self.state = str(self.base / "tracker.json")
        self.FAKE.dump(self.state, self.FAKE.new_state())
        for tool, module in (("gh", "_fake_gh"), ("az", "_fake_az")):
            self.script(tool, FAKE_TOOL.format(python=sys.executable, tests=TESTS, module=module,
                                               state=self.state))
        ssh = self.base / "ssh.py"
        ssh.write_text(FAKE_SSH.format(bare=str(self.bare)), encoding="utf-8")
        self.git("init", "-q", "--bare", "-b", "main", str(self.bare), cwd=self.base)
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.test"),
                           ("remote.origin.url", self.ORIGIN), ("ssh.variant", "simple"),
                           ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
                           ("core.sshCommand", f'"{sys.executable}" "{ssh}"')):
            self.git("config", key, value)
        self.git("commit", "-q", "--allow-empty", "-m", "Start")
        self.configure({"backend": self.BACKEND, "specs": self.SPECS})

    # -- the repository ------------------------------------------------------------ #
    def script(self, name, text):
        path = self.tools / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def git(self, *argv, cwd=None):
        done = subprocess.run(["git", *argv], cwd=cwd or self.repo, env=self.env, check=True,
                              capture_output=True)
        return done.stdout

    @property
    def config(self):
        return self.repo / ".agents" / "quenching.json"

    def configure(self, document):
        self.config.parent.mkdir(exist_ok=True)
        self.config.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def cq(self, *argv, **env):
        """`(exit code, the JSON answer)` of one run of the real command; the answer is None for a
        run that was killed."""
        done = subprocess.run([sys.executable, CQ, *argv, "--json"], cwd=self.repo,
                              env={**self.env, **env}, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL, start_new_session=True)
        if done.returncode == -signal.SIGKILL:
            return done.returncode, None
        self.assertTrue(done.stdout, done.stderr)
        return done.returncode, json.loads(done.stdout)

    def migrate(self, *flags, **env):
        return self.cq("specs", "migrate", "--to", "git", *flags, **env)

    # -- the branch ---------------------------------------------------------------- #
    def commits(self):
        """The commits ever pushed to the store branch and still on it, newest first."""
        refs = self.git("for-each-ref", "--format=%(refname:short)", cwd=self.bare).decode()
        if "quenching" not in refs.split():
            return []
        return self.git("log", "--format=%H", "quenching", cwd=self.bare).decode().split()

    def stored(self, path):
        """The bytes of one file of the branch."""
        return self.git("cat-file", "blob", f"quenching:{path}", cwd=self.bare)

    def branch_docs(self):
        """`{id: (phase, document)}` of every spec the branch holds."""
        found = {}
        for path in self.git("ls-tree", "-r", "--name-only", "quenching", cwd=self.bare).decode().split():
            name = pathlib.PurePosixPath(path)
            if name.suffix == ".md" and name.stem.isdigit():
                phase = "archive" if name.parent.name == "archive" else "plans"
                found[int(name.stem)] = (phase, self.stored(path).decode("utf-8"))
        return found

    # -- the old store --------------------------------------------------------------- #
    def tracker(self):
        """What the tracker holds, without the log of calls."""
        return {k: v for k, v in self.FAKE.load(self.state).items() if k not in ("log", "faults", "spoil")}

    def calls(self):
        return self.FAKE.load(self.state)["log"]

    def writes(self):
        return [kind for kind in self.calls() if kind in self.FAKE.WRITES]

    def change(self, edit):
        """Apply `edit(state)` to the tracker, as a person would in its web page."""
        state = self.FAKE.load(self.state)
        edit(state)
        self.FAKE.dump(self.state, state)

    def hold(self, docs):
        """Store each `{id: (phase, document)}` the way an older version did."""
        self.change(lambda state: [self.put(state, *item) for item in docs.items()])

    def put(self, state, number, held):
        raise NotImplementedError


class GitHubStore(LegacyStore):
    """Specs as issues, beside two ordinary issues, one with no text, a card and a pull request."""

    def put(self, state, number, held):
        phase, text = held
        tags, assignee = held_fields(text)
        body, title = hybrid_project(strip_frontmatter_keys(text, ("tags", "assignee")))
        parts = hybrid_split(body, GH_PART_MAX)
        rest = [hybrid_wrap_part(at, len(parts), chunk, eol)
                for at, (chunk, eol) in enumerate(parts[1:], start=2)]
        _fake_gh.add_issue(state, number, title, hybrid_wrap(parts[0][0], len(parts)),
                           closed=phase == "archive", assignee=assignee,
                           labels=[*tags, "spec:approved"],
                           comments=["A person's own remark.", *rest] if rest else ())

    def others(self, state):
        _fake_gh.add_issue(state, 1, "A bug", "It breaks.")
        _fake_gh.add_issue(state, 4, "No text", None, closed=True, labels=["bug"])
        _fake_gh.add_issue(state, 2, "A card", "<!-- quenching-card -->\nSpec: x, a quenching-spec")
        _fake_gh.add_issue(state, 3, "A pull request", hybrid_wrap("---\ntitle: No\n---\n"),
                           pull_request=True)


class AzureStore(LegacyStore):
    """Specs as work items, beside ordinary ones: with a text, with none, and tagged by hand."""

    ORIGIN = "git@ssh.dev.azure.com:v3/example/Proj/repo"
    TOOL, FAKE, BACKEND = "az", _fake_az, "azure-boards"
    SPECS = {"azureStates": {"plans": "New", "archive": "Closed"},
             "azurePlacement": {"areaPath": "Proj"}}

    def put(self, state, number, held):
        phase, text = held
        tags, assignee = held_fields(text)
        body, title = hybrid_project(strip_frontmatter_keys(text, FIELD_KEYS))
        person = {"System.AssignedTo": {"displayName": "Somebody", "uniqueName": assignee}} \
            if assignee else {}
        _fake_az.add_item(state, number, title, hybrid_wrap(body, fmt="div"), **person,
                          **{"System.State": "Closed" if phase == "archive" else "New",
                             "System.Tags": "; ".join(sorted([*tags, "spec:approved", "quenching-spec"]))})

    def others(self, state):
        _fake_az.add_item(state, 1, "A story", "<div>As a person</div>")
        _fake_az.add_item(state, 3, "No text", "")
        del state["items"]["3"]["fields"]["System.Description"]     # Azure leaves an empty one out
        _fake_az.add_item(state, 2, "Tagged by hand", "<div>No spec</div>", **{"System.Tags": "quenching-spec"})
