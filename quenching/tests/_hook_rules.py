"""Writes the `rules.json` a deploy leaves in a repository, for the tests that run a hook body."""
import json
import pathlib
import sys

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.deploy import rules  # noqa: E402


def install(root, git=None, generated=None, constants=None, tests=None) -> pathlib.Path:
    """`rules.json` of `root`: the deploy's constants, the given `shared.git` keys and surface."""
    path = pathlib.Path(root) / rules.PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"version": rules.VERSION, "constants": constants or rules.CONSTANTS, "edits": rules.EDITS,
                "git": git or {}, "generated": generated or {"prefixes": [], "files": []},
                "tests": tests or {"scopes": {}}}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path
