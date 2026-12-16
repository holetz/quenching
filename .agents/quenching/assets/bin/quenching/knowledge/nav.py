"""Generate the site `nav` from the bundle's publication allow-list.

The nav is read from the bundle's allowlisted homes and written into `zensical.toml`. It lives here
rather than in `projection.py` because that module derives the glossary snippet from the glossary,
and nothing about ordering pages is that.

Three properties the generator has to hold, and each one is a bug the naive version has:

* **Semantic order, never alphabetical.** Zensical falls back to the folder tree when `nav` is
  absent, which sorts alphabetically. The reading order of a Diátaxis site is not its sort order,
  and raw `catalog/`/`external/` homes are not site inputs, so `HOME_ORDER` below is the contract.
* **A title a human wrote survives.** The derived title is a default, not an assertion. Whoever
  fixes `Ci Cd` to `CI/CD` must not have to fix it again after the next run — which is why this
  generator reads the existing nav before writing one, and why it can never be "delete and
  rewrite". What has no place in the generated list (an external link, a comment) is refused with
  its line, never dropped.
* **Idempotent to the byte.** Running twice changes nothing, so the check mode is just a string
  comparison and a stale nav is a diff rather than an opinion.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import tomllib

from quenching.knowledge.corpus import is_private_name
from quenching.knowledge.schema import ASSET_DIRS, EXEMPT
from quenching.knowledge.site_source import PUBLISHED_HOMES

# The site's reading order. The nav is deliberately generated from the same publication allow-list
# as the staged source tree: Zensical has no supported exclusion setting, so catalogues and external
# research must be absent from both the menu and `docs_dir`, not merely omitted from this list.
HOME_ORDER = ("tutorials", "how-to", "documentation", "project",
              "standards", "concepts", "vision", "decisions")

_ATTR_SUFFIX = re.compile(r"\s*\{[^}]*\}\s*$")
_H1 = re.compile(r"^#\s+(.*?)\s*$", re.MULTILINE)
_FM_TITLE = re.compile(r"^title:\s*(.+?)\s*$", re.MULTILINE)


def derive_title(text: str, fallback: str) -> str:
    """A section or page title from its own file, in the three forms this bundle actually uses.

    `# Getting started` -> `Getting started`; ``# `standards/quality/` `` -> `Quality`;
    ``# `standards/` — current/active reference`` -> `Standards`; and an `{ .attr }` suffix is
    stripped before any of that. A path-shaped H1 yields its LAST segment, because the heading
    names the folder and the nav is already nested under its parent.
    """
    frontmatter_title = _FM_TITLE.search(_frontmatter(text))
    raw = frontmatter_title.group(1) if frontmatter_title else ""
    if not raw:
        heading = _H1.search(_body(text))
        raw = heading.group(1) if heading else ""
    raw = _ATTR_SUFFIX.sub("", raw).strip()
    if len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "\"'":
        raw = raw[1:-1]
    raw = raw.split(" — ")[0].strip()
    if raw.startswith("`") and raw.endswith("`"):
        inner = raw.strip("`").strip()
        if "/" in inner:
            segment = [p for p in inner.split("/") if p]
            raw = segment[-1].replace("-", " ").title() if segment else inner
        else:
            raw = inner
    return raw or fallback


def _frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:] if end == -1 else text[3:end]


def _body(text: str) -> str:
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    return text if end == -1 else text[end + 4:]


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return ""


def _entries(bundle_root: str, rel_dir: str) -> list:
    """One directory's nav entries: its own `index.md` first, then subsections, then pages.

    `assets/` and the harness pointers are excluded: the first holds no pages the reader wants a
    sidebar row for, the second is agent-facing. A private (`.`/`_`) name is skipped too, as the
    staged source skips it, so no row points at a page the site never carries. The staged-source builder decides which non-page
    assets are copied; these paths simply carry no nav line.
    """
    abs_dir = os.path.join(bundle_root, rel_dir) if rel_dir else bundle_root
    try:
        names = sorted(os.listdir(abs_dir))
    except OSError:
        return []
    out: list = []
    index_rel = f"{rel_dir}/index.md" if rel_dir else "index.md"
    if os.path.isfile(os.path.join(bundle_root, index_rel)):
        out.append(index_rel)
    for name in names:
        if is_private_name(name) or name in ASSET_DIRS or name in EXEMPT:
            continue
        child_rel = f"{rel_dir}/{name}" if rel_dir else name
        if os.path.isdir(os.path.join(abs_dir, name)):
            nested = _entries(bundle_root, child_rel)
            if nested:
                out.append({"__section__": child_rel, "entries": nested})
        elif name.endswith(".md") and name != "index.md":
            out.append(child_rel)
    return out


def build_nav(bundle_root: str) -> list:
    """The nav for the bounded site source, in `HOME_ORDER`.

    Unknown homes are intentionally not appended: a new high-volume or internal home must earn a
    publication decision before it can reach Zensical.
    """
    nav: list = ["index.md"]
    ordered = [h for h in HOME_ORDER if h in PUBLISHED_HOMES
               and os.path.isdir(os.path.join(bundle_root, h))]
    for home in ordered:
        entries = _entries(bundle_root, home)
        if entries:
            nav.append({"__section__": home, "entries": entries})
    if os.path.isfile(os.path.join(bundle_root, "glossary.md")):
        nav.append("glossary.md")
    return nav


def _fallback_title(section_rel: str) -> str:
    return section_rel.split("/")[-1].replace("-", " ").title()


def _title_for(bundle_root: str, section_rel: str, kept: dict[str, str]) -> str:
    if section_rel in kept:
        return kept[section_rel]
    return derive_title(_read(os.path.join(bundle_root, section_rel, "index.md")),
                        _fallback_title(section_rel))


def _toml_str(value: str) -> str:
    """A TOML basic string; every escape JSON writes is a TOML one, except the bare DEL."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def render_nav(bundle_root: str, nav: list, kept: dict[str, str], indent: str = "  ",
               page_titles: dict[str, str] | None = None) -> str:
    """The `nav = [ ... ]` block, formatted so a human diff shows one page per line."""
    page_titles = page_titles or {}
    lines = [f"{indent}nav = ["]

    def emit(items: list, depth: int) -> None:
        pad = indent + "  " * depth
        for item in items:
            if isinstance(item, str):
                title = page_titles.get(item)
                lines.append(f"{pad}  {_toml_str(item)}," if title is None else
                             f"{pad}  {{ {_toml_str(title)} = {_toml_str(item)} }},")
            else:
                title = _title_for(bundle_root, item["__section__"], kept)
                lines.append(f"{pad}  {{ {_toml_str(title)} = [")
                emit(item["entries"], depth + 1)
                lines.append(f"{pad}  ] }},")

    emit(nav, 0)
    lines.append(f"{indent}]")
    return "\n".join(lines)


_TOKEN = re.compile(
    r'''(?P<comment>\#[^\n]*)|(?P<string>"""(?:[^\\]|\\.)*?"""|\'\'\'.*?\'\'\'|"(?:[^"\\\n]|\\.)*"|'[^'\n]*')'''
    r"|(?P<punct>[\[\]{}=,])|(?P<space>\s+)|(?P<bare>[^\s\[\]{}=,\"'#]+|.)", re.DOTALL)
_EXTERNAL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:|//")


def _string_value(literal: str) -> str:
    try:
        return tomllib.loads(f"v = {literal}")["v"]
    except tomllib.TOMLDecodeError:
        return literal[1:-1]


class _ExistingNav:
    """What the nav on disk says: titles by page and by section folder, and what fits nowhere.

    Read token by token rather than with `tomllib`, because a refusal has to name lines and
    because a nav with a missing comma has always been regenerated, not refused.
    """

    def __init__(self, text: str, first_line: int = 1) -> None:
        self.pages: dict[str, tuple[str, int]] = {}
        self.sections: dict[str, tuple[str, int]] = {}
        self.lost: set[int] = set()
        self._tokens: list[tuple[str, str, int]] = []
        line = first_line
        for match in _TOKEN.finditer(text):
            kind, raw = match.lastgroup or "", match.group()
            if kind == "comment":
                if raw.strip("# \t\r"):
                    self.lost.add(line)
            elif kind != "space":
                self._tokens.append((kind, _string_value(raw) if kind == "string" else raw, line))
            line += raw.count("\n")
        self._at = next((i + 1 for i, token in enumerate(self._tokens)
                         if token[:2] == ("punct", "[")), len(self._tokens))
        self._items()
        self.lost |= {token[2] for token in self._tokens[self._at:]}

    def _take(self) -> tuple[str, str, int]:
        self._at += 1
        return self._tokens[self._at - 1] if self._at <= len(self._tokens) else ("end", "", 0)

    def _keep(self, into: dict[str, tuple[str, int]], key: str, title: str, line: int) -> None:
        if into.setdefault(key, (title, line))[0] != title:
            self.lost.add(line)

    def _items(self) -> tuple[str, bool]:
        """Read up to the closing `]`; return the folder the entries share ("" when none) and
        whether an `index.md` opens the list and so names it."""
        folders: list[str] = []
        opens_with_index = False
        while True:
            kind, value, line = self._take()
            if kind == "end" or (kind, value) == ("punct", "]"):
                break
            if kind == "string":
                if _EXTERNAL.match(value) or not value.endswith(".md"):
                    self.lost.add(line)
                found = [posixpath.normpath(value)]
            elif (kind, value) == ("punct", "{"):
                found = self._table()
            elif (kind, value) == ("punct", ","):
                continue
            else:
                self.lost.add(line)
                continue
            if not folders and found:
                opens_with_index = posixpath.basename(found[0]) == "index.md"
            folders += [posixpath.dirname(path) for path in found]
        if opens_with_index:
            return folders[0], True
        return (folders[0] if len(set(folders)) == 1 else ""), False

    def _table(self) -> list[str]:
        """Read up to the closing `}`; return the paths its entries stand for."""
        found: list[str] = []
        title, title_line = "", 0
        while True:
            kind, value, line = self._take()
            if kind == "end" or (kind, value) == ("punct", "}"):
                return found
            if (kind, value) in (("punct", "="), ("punct", ",")):
                continue
            if (kind, value) == ("punct", "["):
                folder, named = self._items()
                if not folder:
                    self.lost.add(title_line)
                elif named or title != _fallback_title(folder):
                    self._keep(self.sections, folder, title, title_line)
                found.append(folder)
            elif kind == "string" and self._tokens[self._at - 2][:2] == ("punct", "="):
                path = posixpath.normpath(value)
                self._keep(self.pages, path, title, title_line)
                found.append(path)
            elif kind in ("string", "bare"):
                title, title_line = value, line
                if self._tokens[self._at:self._at + 1] and self._tokens[self._at][1] != "=":
                    self.lost.add(line)
            else:
                self.lost.add(line)


def kept_titles(config_text: str) -> dict[str, str]:
    """Section titles already in the config, keyed by the section's own directory.

    A section is identified by its folder, never by its position: reordering the nav must not
    make the generator forget what a section was called.
    """
    span = _nav_span(config_text)
    if span is None:
        return {}
    existing = _ExistingNav("".join(config_text.splitlines(keepends=True)[span[0]:span[1]]))
    return {folder: title for folder, (title, _) in existing.sections.items()}


def _bracket_delta(line: str) -> int:
    """`[` minus `]` on one line, outside TOML basic/literal strings and comments.

    A section title such as `Intervalos [0, 1)` is a string, and counting its bracket would leave
    the nav array open forever. Single-line strings never cross a line, so no state carries over.
    """
    delta, quote, i = 0, "", 0
    while i < len(line):
        char = line[i]
        if quote:
            if char == "\\" and quote == '"':
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            break
        elif char == "[":
            delta += 1
        elif char == "]":
            delta -= 1
        i += 1
    return delta


class NavUnclosedError(ValueError):
    """The config opens `nav = [` and the file ends before the array closes."""


class NavAbsentError(ValueError):
    """The config declares no `nav` and there is no safe place to insert one."""


class NavLossError(ValueError):
    """Regenerating would erase text a person wrote; `lines` is `[(number, text)]`."""

    def __init__(self, lines: list[tuple[int, str]]) -> None:
        self.lines = lines
        super().__init__("regenerating the nav would erase text written by hand; move or remove "
                         "it first: " + "; ".join(f"line {n}: {text}" for n, text in lines))


_NAV_OPEN = re.compile(r"\s*nav\s*=\s*\[")
_PROJECT_HEADER = re.compile(r"\s*\[\s*project\s*\]\s*(#.*)?$")


def _parsed(text: str) -> dict | None:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _site_nav(config: dict | None) -> object:
    project = (config or {}).get("project", config or {})
    return project.get("nav") if isinstance(project, dict) else None


def _array_end(lines: list[str], start: int) -> int:
    depth = 0
    for end in range(start, len(lines)):
        depth += _bracket_delta(lines[end])
        if depth == 0:
            return end + 1
    raise NavUnclosedError(f"`nav = [` opened on line {start + 1} never closes")


def _nav_span(config_text: str) -> tuple[int, int] | None:
    """The lines `[start, end)` of the site's own `nav` array, or `None`.

    In a config that parses, each `nav = [` is tried with a probe, so the `nav` of another table
    is never taken for the site's. One that does not parse takes the first, as it always did.
    """
    lines = config_text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if _NAV_OPEN.match(line)]
    if _parsed(config_text) is None:
        return (starts[0], _array_end(lines, starts[0])) if starts else None
    for start in starts:
        try:
            end = _array_end(lines, start)
        except NavUnclosedError:
            continue
        probe = "".join(lines[:start]) + 'nav = ["\\u0001"]\n' + "".join(lines[end:])
        if _site_nav(_parsed(probe)) == ["\x01"]:
            return start, end
    return None


def has_nav(config_text: str) -> bool:
    return _nav_span(config_text) is not None


def replace_nav(config_text: str, block: str) -> str:
    """Swap the `nav = [...]` array in place, touching nothing else in the file.

    Bracket-counted rather than rewritten from a parse: this file is a human's, and a TOML
    round-trip would reformat every key it did not come for. An array that never closes raises
    `NavUnclosedError`: returning the text intact would read as `current`.
    """
    span = _nav_span(config_text)
    if span is None:
        return config_text
    lines = config_text.splitlines(keepends=True)
    return "".join(lines[:span[0]]) + block + "\n" + "".join(lines[span[1]:])


def _insert_nav(config_text: str, bundle_root: str, nav: list) -> str:
    """Add the nav right below `[project]`, or raise `NavAbsentError`."""
    lines = config_text.splitlines(keepends=True)
    header = next((i for i, line in enumerate(lines) if _PROJECT_HEADER.match(line)), None)
    if header is not None and _site_nav(_parsed(config_text)) is None:
        below = next((line for line in lines[header + 1:] if line.strip()), "")
        indent = below[:len(below) - len(below.lstrip())]
        head = "".join(lines[:header + 1])
        desired = (head + ("" if head.endswith("\n") else "\n")
                   + render_nav(bundle_root, nav, {}, indent) + "\n" + "".join(lines[header + 1:]))
        if _site_nav(_parsed(desired)) is not None:
            return desired
    raise NavAbsentError("no `nav = [` array to regenerate and no `[project]` table where one can "
                         "be inserted safely; add `nav = []` under `[project]` and run again")


def generate(bundle_root: str, config_path: str, dropped: list[str] | None = None) -> tuple[str, str]:
    """Return `(current_text, desired_text)` for the config. Writing is the caller's.

    `dropped` collects the titles of sections whose folder left the published bundle. They go with
    the folder instead of refusing: the generator writes section titles too, so one is no proof of
    a person's text. It never writes a page title, so an orphan one refuses.
    """
    current = _read(config_path)
    if not current:
        return current, current
    nav = build_nav(bundle_root)
    span = _nav_span(current)
    if span is None:
        return current, _insert_nav(current, bundle_root, nav)
    lines = current.splitlines(keepends=True)
    existing = _ExistingNav("".join(lines[span[0]:span[1]]), span[0] + 1)
    pages, sections = _published(nav)
    lost = existing.lost | {line for page, (_, line) in existing.pages.items() if page not in pages}
    if lost:
        raise NavLossError([(n, lines[n - 1].strip()) for n in sorted(lost)])
    if dropped is not None:
        dropped += [title for folder, (title, _) in existing.sections.items() if folder not in sections]
    indent = lines[span[0]][:len(lines[span[0]]) - len(lines[span[0]].lstrip())]
    block = render_nav(bundle_root, nav, {k: v[0] for k, v in existing.sections.items()}, indent,
                       {k: v[0] for k, v in existing.pages.items()})
    return current, "".join(lines[:span[0]]) + block + "\n" + "".join(lines[span[1]:])


def _published(nav: list) -> tuple[set[str], set[str]]:
    pages: set[str] = set()
    sections: set[str] = set()
    for item in nav:
        if isinstance(item, str):
            pages.add(item)
        else:
            sections.add(item["__section__"])
            nested = _published(item["entries"])
            pages |= nested[0]
            sections |= nested[1]
    return pages, sections
