"""Who may name the git store: the rest of the code asks a store what it answers (spec 3374)."""
import ast
import pathlib
import unittest

import _paths  # noqa: F401

import quenching

# Another test may have put the repository on the path, whose `quenching/` is then a part of this namespace too.
CODE = next(path for path in map(pathlib.Path, quenching.__path__) if (path / "specs" / "backends").is_dir())
#: What is the git transport's own, whichever module hands it over.
GIT_NAMES = {"GitBackend", "open_git_backend", "opened_store", "STORE_BRANCH", "DEFAULT_REMOTE"}
STORES = {"git", "memory"}

#: Every file that imports from the git transport, and why it has to.
IMPORTS = {
    "git/preflight.py": "a git verb keeps the code branches apart from the branch of the store",
    "git/push.py": "a git verb keeps the code branches apart from the branch of the store",
    "specs/commands/cli.py": "`new` runs under the time its fetch and its push may take",
    "specs/commands/finding_return.py": "the finding sent to another repository goes to its git store",
    "specs/finding_return.py": "the finding sent to another repository goes to its git store",
    "specs/commands/migrate.py": "`migrate --to git` writes to the store it is named after",
    "specs/commands/move_store.py": "`move-store` reads and writes the branch it is named after",
    "specs/commands/push.py": "`cq specs push` sends what waits in this clone, which only git has",
    "specs/legacy/probe.py": "the reader of the old stores tells a tracker from a store branch",
    "specs/members.py": "the read-only mirror of a sibling repository is a git one",
    "specs/proven_no.py": "the proof that `origin` owes nothing is read from git's refs",
    "specs/store_loan.py": "the portal sends what waits in the clone, which only git has",
}
#: Files that compare with a word that only reads like the name of a store.
OTHER_WORDS = {
    "common/remote.py": "the user of an ssh address, `git@`",
    "components/commands/lint.py": "the program a command line starts with",
    "git/push.py": "the `shared.git` block of a configuration file",
    "mcp/catalog.py": "the pillar of a verb",
}
#: Every file that compares a value with the name of a store, and why: each reads what a repository's
#: FILE declares, to tell this store from a tracker, and none asks an open store for its name.
COMPARES = {
    "common/config.py": "`store_declaration` is where the word of the file is read",
    "config/__init__.py": "a key that repeats the default store is offered for removal",
    "git/preflight.py": "the backend of the loaded configuration: the store's own, or a tracker",
    "specs/commands/doctor.py": "the file that declares the store it would have anyway",
    "specs/commands/migrate.py": "a repository that already declares the destination of the move",
    "specs/commands/move_store.py": "which of its two stores is the branch: what waits there, and its claims",
    "specs/config.py": "the backend of the loaded configuration: the store's own, or a tracker",
    "specs/legacy/probe.py": "the reader of the old stores tells a tracker from a store branch",
    "specs/proven_no.py": "the tracked file that names the store is a proof",
}


def _strings(node: ast.expr) -> set:
    parts = node.elts if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [node]
    return {part.value for part in parts if isinstance(part, ast.Constant)}


def names_git(tree: ast.Module) -> bool:
    """Whether a module imports the git transport, or one of its names from anywhere."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
                a.name == "quenching.specs.backends.git" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("quenching.specs.backends"):
            names = {a.name for a in node.names}
            if node.module.endswith(".git") or "git" in names or names & GIT_NAMES:
                return True
    return False


def compares_a_store(tree: ast.Module, only_names: bool = False) -> bool:
    """Whether a module compares something with the name of a store; `only_names`: some `.name`."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        if any(STORES & _strings(side) for side in sides) and (
                not only_names or any(isinstance(s, ast.Attribute) and s.attr == "name" for s in sides)):
            return True
    return False


def _modules() -> dict[str, ast.Module]:
    return {path.relative_to(CODE).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
            for path in sorted(CODE.rglob("*.py"))
            if path.relative_to(CODE).parts[:2] != ("specs", "backends")}


class Seam(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = _modules()

    def test_only_the_listed_files_import_the_git_store(self):
        self.assertEqual(sorted(IMPORTS), [n for n, tree in self.modules.items() if names_git(tree)])

    def test_only_the_listed_files_compare_with_the_name_of_a_store(self):
        found = [n for n, tree in self.modules.items() if compares_a_store(tree)]
        self.assertEqual(sorted({**COMPARES, **OTHER_WORDS}), found)

    def test_nobody_asks_an_open_store_for_its_name(self):
        self.assertEqual([], [n for n, tree in self.modules.items() if compares_a_store(tree, True)])

    def test_the_rules_import_no_transport(self):
        """The shared rules run with no git: they import neither store."""
        tree = ast.parse((CODE / "specs/backends/tree.py").read_text(encoding="utf-8"))
        self.assertFalse(names_git(tree))
        self.assertFalse(names_git(ast.parse(
            (CODE / "specs/backends/memory.py").read_text(encoding="utf-8"))))

    def test_each_way_to_name_it_is_seen(self):
        for line in ("from quenching.specs.backends.git import origin_url",
                     "from quenching.specs.backends import git as g",
                     "import quenching.specs.backends.git",
                     "def f():\n    from quenching.specs.backends import open_git_backend"):
            self.assertTrue(names_git(ast.parse(line)), line)
        self.assertFalse(names_git(ast.parse("from quenching.specs.backends import open_backend")))
        for line in ("b.name == 'git'", "'git' != b.name", "b.name in ('git', 'x')"):
            self.assertTrue(compares_a_store(ast.parse(line), True), line)
        self.assertFalse(compares_a_store(ast.parse("x == 'git'"), True))


if __name__ == "__main__":
    unittest.main()
