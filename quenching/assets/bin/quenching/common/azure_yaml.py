"""Recognize an Azure pipeline by what the file says, never by where it sits.

Azure DevOps takes the YAML path from each pipeline definition; `azure-pipelines.yml` at the root is
only the default. The file is read by line, with no YAML parser, and two questions are kept apart:
`classify` is the audit's and leans to "pipeline" (a file is discarded only on proof), while
`find_pipelines` is what `proof` and `delivery` read and needs positive evidence, because a file
taken for CI by mistake would hide a missing one.
"""
from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path


PIPELINE = "pipeline"
UNKNOWN = "unknown"

_TRIGGERS = frozenset({"trigger", "pr", "schedules"})
_BODY = frozenset({"trigger", "pr", "stages", "jobs", "steps"})
_TEMPLATE_ONLY = frozenset({"variables", "extends"})   # enough for a file with no body to be executed
# Every key Azure accepts at the top of a pipeline or a template; it refuses a file with any other.
_VOCABULARY = _BODY | _TEMPLATE_ONLY | frozenset({
    "schedules", "parameters", "resources", "pool", "name", "strategy", "container", "services",
    "workspace", "continueonerror", "appendcommitmessagetorunname", "lockbehavior"})

_KEY = re.compile(r"""(?:"(?P<double>[^"\\]*)"|'(?P<single>[^']*)'"""
                  r"""|(?P<plain>[^\s"'&*!?{}\[\]|>%@`,#].*?))\s*:(?:\s|$)""")
_ITEM = re.compile(r"^\s*-\s*(?:script|bash|pwsh|powershell|task|checkout|template|publish|download"
                   r"|downloadBuild|getPackage|reviewApp|job|deployment|stage)\s*:", re.M)
_EXTENDS = re.compile(r"^\s+template\s*:", re.M)
_TEMPLATE = re.compile(r"^\s*(?:-\s+)?template:\s*(.+)$")

_SUFFIXES = (".yml", ".yaml")
_ROOT_NAMES = ("azure-pipelines.yml", "azure-pipelines.yaml")
_NOT_CI = frozenset({"test", "tests", "__tests__", "fixtures", "testdata", "examples", "node_modules",
                     "vendor", "third_party", "site-packages", "venv", ".venv", ".git", ".quenching"})


def is_yaml(path: str) -> bool:
    return path.lower().endswith(_SUFFIXES)


def _top(text: str) -> tuple[set[str], bool, bool]:
    """The top-level keys of every document, lower-cased; whether a top-level line was not
    understood; and whether one is a text-template directive (Helm, Jinja)."""
    keys: set[str] = set()
    unread = templated = False
    root = None   # the indent of the document's own top level
    for line in text.removeprefix("\ufeff").split("\n"):
        body = line.strip()
        if not body or body.startswith("#"):
            continue
        if line.startswith("%"):
            continue
        if re.match(r"(?:---|\.\.\.)(?:\s|$)", line):
            root = None
            rest = line[3:].strip()
            unread = unread or bool(rest and not rest.startswith("#"))
            continue
        indent = len(line) - len(line.lstrip())
        if root is None:
            root = indent
        if indent > root or body == "-" or body.startswith("- ") or body[0] in "]}":
            continue
        if body.startswith(("{{", "{%")):
            templated = True
            continue
        match = _KEY.match(body)
        key = next((v for v in match.groupdict().values() if v is not None), "") if match else ""
        if not key or key.startswith("${{") or key == "<<":
            unread = True
        else:
            keys.add(key.lower())
    return keys, unread, templated


def classify(text: str) -> str | None:
    """`PIPELINE` for a file with a pipeline's body at its top level, `None` for one that cannot be
    an Azure pipeline or template (a top-level key Azure refuses, a top-level list, nothing it could
    run), `UNKNOWN` for the rest: the reader did not understand the top level, or the file may be a
    `variables:` or `extends:` one."""
    keys, unread, templated = _top(text)
    if keys & _BODY:
        return PIPELINE
    if unread:
        return UNKNOWN
    if keys - _VOCABULARY:
        return None
    return UNKNOWN if templated or keys & _TEMPLATE_ONLY else None


def template_refs(path: str, text: str) -> list[str]:
    """The files of this repository `text` includes by `template:`: relative to `path`, `/…` to the
    root, `…@self` this repository; `…@other` is another one."""
    found = []
    for line in text.split("\n"):
        match = None if line.lstrip().startswith("#") else _TEMPLATE.match(line)
        if not match:
            continue
        value = re.sub(r"\s+#.*$", "", match.group(1).strip()).strip().strip("'\"").removesuffix("@self")
        if not value or "@" in value:
            continue
        ref = value.lstrip("/") if value.startswith("/") else posixpath.join(posixpath.dirname(path), value)
        ref = posixpath.normpath(ref) if ref else ""
        if ref and ref != ".." and not ref.startswith("../"):
            found.append(ref)
    return found


def _defines(text: str) -> bool:
    """Positive evidence: only keys Azure accepts, a body, and an item or an `extends` of its own."""
    keys, _unread, _templated = _top(text)
    if not keys or keys - _VOCABULARY:
        return False
    return bool(keys & _BODY and _ITEM.search(text) or "extends" in keys and _EXTENDS.search(text))


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _yaml_files(root: Path) -> list[str]:
    """The YAML files of the checkout that may be CI. The folder is walked, never asked of git: the
    `proof` front starts no process. A folder with its own `.git` is another checkout."""
    listed = []
    for folder, folders, files in os.walk(root):
        here = Path(folder)
        folders[:] = [name for name in folders
                      if name.lower() not in _NOT_CI and not (here / name / ".git").exists()]
        listed += [(here / name).relative_to(root).as_posix() for name in files
                   if is_yaml(name) and (here / name).is_file() and not (here / name).is_symlink()]
    return sorted(listed)


def find_pipelines(root: Path) -> dict[str, list[str]]:
    """`{pipeline: templates it includes, transitively}` of a checkout, as relative paths. A file
    others include is a pipeline too only when it has a trigger. The default name at the root is
    always a pipeline. Test, fixture, example and dependency folders hold no CI."""
    texts = {name: _text(root / name) for name in _yaml_files(root)}
    named = [name for name in _ROOT_NAMES if (root / name).is_file()]
    shaped = [name for name, text in texts.items() if name not in named and _defines(text)]

    def refs(name: str) -> list[str]:
        if name not in texts:
            texts[name] = _text(root / name)
        return [ref for ref in template_refs(name, texts[name]) if ref != name and (root / ref).is_file()]

    included = {ref for name in shaped + named for ref in refs(name)}
    found = {}
    for name in sorted(named + [n for n in shaped if n not in included or _top(texts[n])[0] & _TRIGGERS]):
        templates: set[str] = set()
        queue = refs(name)
        while queue:
            ref = queue.pop()
            if ref != name and ref not in templates:
                templates.add(ref)
                queue += refs(ref)
        found[name] = sorted(templates)
    return found
