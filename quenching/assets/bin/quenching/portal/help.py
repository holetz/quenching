"""The help centre: the pages of quenching, in the language of the request, and the ones an extension declares.

`help/pages.json` holds the pages with no words: their group, the related pages, the settings of the subject and the module
that installs the vertical. `help/<language>.json` holds the words, with the same names. A page is data (a title, a summary,
facts and sections of blocks) and the screen draws it as text; `test_portal_help.py` holds the three files equal and every
command, setting and page they name to the ones that exist.

An extension declares a `Help` of the same pieces (contract 1.4). It is asked once for each language when the portal starts,
and a piece that breaks a rule is left out and said on the host's stderr: a text that is wrong costs that text alone."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any

from quenching.common.language import DEFAULT, LANGUAGES
from quenching.portal.words import speaking

if TYPE_CHECKING:
    from quenching.portal.extension import Extension

_HOME = Path(__file__).resolve().parent / "help"
_NAME = re.compile(r"[a-z0-9-]+")
_LINK = re.compile(r"(?:#/|https://)\S+")
#: The page the screen builds from the terms.
GLOSSARY = "glossario"
#: What one block holds: exactly one of these.
BLOCKS = ("p", "note", "code", "ul", "ol", "table", "commands")
#: How many entries of one list of an extension are read.
MAX_ENTRIES = 200


@dataclass(frozen=True)
class HelpSection:
    """A titled part of a page. A block is a mapping with one name: `p`, `note` or `code` with a text, `ul` or `ol` with
    a list of texts, `table` with `head` and `rows`, or `commands` with rows of the command, what it does and how a person
    asks for it. What is between backquotes in a text is shown as code."""

    title: str
    blocks: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class HelpGroup:
    """A group of pages in the menu of the help."""

    id: str
    title: str


@dataclass(frozen=True)
class HelpPage:
    """One page. `group` is the id of a `HelpGroup`, or "" for the group named after the extension; `see` names pages of
    the extension or of quenching; `settings` the `SettingsSection`s of the extension; `words` what the search finds the
    page by and the text does not say; `href` and `go` the screen the page is about and the text of its button."""

    id: str
    title: str
    summary: str = ""
    sections: tuple[HelpSection, ...] = ()
    group: str = ""
    facts: tuple[tuple[str, str], ...] = ()
    see: tuple[str, ...] = ()
    settings: tuple[str, ...] = ()
    words: str = ""
    href: str = ""
    go: str = ""


@dataclass(frozen=True)
class HelpEntry:
    """A term of the glossary, a frequent question or a starting point: a title, its text and the page that says more.
    `href` opens a screen instead of a page."""

    title: str
    text: str
    page: str = ""
    href: str = ""


@dataclass(frozen=True)
class Help:
    """What an extension adds to the help. `notes` puts a note of the project on a page of quenching, by the page's id."""

    pages: tuple[HelpPage, ...] = ()
    groups: tuple[HelpGroup, ...] = ()
    terms: tuple[HelpEntry, ...] = ()
    questions: tuple[HelpEntry, ...] = ()
    starts: tuple[HelpEntry, ...] = ()
    notes: Mapping[str, str] = field(default_factory=dict)


class _Wrong(ValueError):
    """The rule a piece of help breaks, in fixed words."""


@lru_cache(maxsize=None)
def _read(name: str) -> dict:
    return json.loads((_HOME / f"{name}.json").read_text("utf-8"))


def pages() -> dict:
    """`{groups, pages: [{id, group, …}], terms, questions, starts}`, with no words."""
    return _read("pages")


def words(language: str) -> dict:
    """The words of `language`, or of pt-BR for one the help does not speak."""
    return _read(language if language in LANGUAGES else DEFAULT)


def _need(held: bool, rule: str) -> None:
    if not held:
        raise _Wrong(rule)


def _text(value: object, *, blank: bool = False) -> bool:
    return isinstance(value, str) and (blank or bool(value.strip()))


def _rows(value: object, width: int) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(row, list) and len(row) == width and all(_text(cell, blank=True) for cell in row) for row in value)


def judge_block(block: object) -> str:
    """Why `block` cannot be drawn, or ""."""
    if not isinstance(block, dict) or len(block) != 1 or next(iter(block)) not in BLOCKS:
        return f"a block has one name, of: {', '.join(BLOCKS)}"
    (kind, value), = block.items()
    if kind in ("p", "note", "code"):
        return "" if _text(value) else f"`{kind}` holds a text"
    if kind in ("ul", "ol"):
        return "" if isinstance(value, list) and value and all(map(_text, value)) else f"`{kind}` holds a list of texts"
    if kind == "commands":
        return "" if _rows(value, 3) else "`commands` holds rows of three texts"
    head = value.get("head") if isinstance(value, dict) else None
    fits = isinstance(head, list) and head and all(_text(cell, blank=True) for cell in head) and _rows(value.get("rows"), len(head))
    return "" if fits else "`table` holds `head` and `rows` of the same width"


def _judge_page(page: dict, groups: set[str]) -> None:
    _need(_text(page["id"]) and bool(_NAME.fullmatch(page["id"])), "its id must be lower-case letters, digits and dashes")
    _need(_text(page["title"]), "it has no title")
    _need(all(_text(page[name], blank=True) for name in ("summary", "group", "words", "href", "go")), "one of its texts is not text")
    _need(not page["group"] or page["group"] in groups, "its group is not one the extension declares")
    _need(not page["href"] or bool(_LINK.fullmatch(page["href"])), "its `href` must start with `#/` or `https://`")
    _need(page["facts"] == [] or _rows(page["facts"], 2), "a fact is a pair of texts")
    _need(all(isinstance(page[name], list) and all(map(_text, page[name])) for name in ("see", "settings")),
          "`see` and `settings` are lists of ids")
    _need(isinstance(page["sections"], list) and bool(page["sections"]), "it has no section")
    for section in page["sections"]:
        _need(isinstance(section, dict) and _text(section.get("title")) and isinstance(section.get("blocks"), list),
              "a section needs a title and its blocks")
        for block in section["blocks"]:
            _need(not (why := judge_block(block)), why)


def _plain(item: object, kind: type) -> dict:
    _need(isinstance(item, kind), f"it is not a {kind.__name__}")
    return json.loads(json.dumps(asdict(item), allow_nan=False))


class _Shelf:
    """The help of one extension in one language, judged piece by piece."""

    def __init__(self, extension: Extension, said: Help, tell: Callable[[str], None]) -> None:
        from quenching.portal.extension import FAILURES

        self.name, self.tell, self.failures = extension.name, tell, FAILURES
        self.lost = 0
        self.out: dict[str, Any] = {"groups": [], "pages": [], "terms": [], "questions": [], "starts": [], "notes": {}}
        self.core = {page["id"] for page in pages()["pages"]}
        self.sections = {section.id: section.title for section in extension.setting_sections}
        self.groups: dict[str, str] = {}
        for at, item in self._each(said.groups, "groups"):
            with self._kept(f"group {at}"):
                group = _plain(item, HelpGroup)
                _need(_text(group["id"]) and bool(_NAME.fullmatch(group["id"])) and _text(group["title"]) and group["id"] not in self.groups,
                      "it needs an id of its own and a title")
                self.groups[group["id"]] = group["title"]
        self.own: dict[str, dict] = {}
        for at, item in self._each(said.pages, "pages"):
            with self._kept(f"page {at}"):
                page = _plain(item, HelpPage)
                _judge_page(page, set(self.groups))
                _need(page["id"] not in self.own, "its id is already used")
                self.own[page["id"]] = page
        for page in self.own.values():
            self.out["pages"].append(self._placed(page))
        used = {page["group"] for page in self.own.values()}
        self.out["groups"] = [{"id": self._group(ident), "title": title, "extension": self.name}
                              for ident, title in {"": self.name, **self.groups}.items() if ident in used]
        for name in ("terms", "questions", "starts"):
            for at, item in self._each(getattr(said, name), name):
                with self._kept(f"entry {at} of the {name}"):
                    entry = _plain(item, HelpEntry)
                    _need(_text(entry["title"]) and _text(entry["text"]) and all(_text(entry[k], blank=True) for k in ("page", "href")),
                          "it needs a title and a text")
                    _need(not entry["href"] or bool(_LINK.fullmatch(entry["href"])), "its `href` must start with `#/` or `https://`")
                    self.out[name].append({**entry, "page": self._page(entry["page"])})
        with self._kept("the notes"):
            for at, (page, text) in enumerate(islice(dict(said.notes).items(), MAX_ENTRIES), 1):
                with self._kept(f"note {at}"):
                    _need(page in self.core and _text(text), "it needs a page of quenching and a text")
                    self.out["notes"][page] = text
        self.out["lost"] = self.lost

    def _kept(self, what: str):
        return _Kept(self, what)

    def _each(self, found: object, what: str) -> Iterable[tuple[int, Any]]:
        """The entries of a list with their place, which is how stderr names one: never by what it declares."""
        given: list = []
        with self._kept(f"the {what}"):
            given = list(islice(iter(found), MAX_ENTRIES + 1))      # type: ignore[call-overload]
            _need(len(given) <= MAX_ENTRIES, f"it lists more than {MAX_ENTRIES}")
        return enumerate(given[:MAX_ENTRIES], 1)

    def _served(self, ident: str) -> str:
        """An id of this extension as the portal serves it: the dot is in no id, so it can be nobody else's."""
        return f"{self.name}.{ident}"

    def _group(self, ident: str) -> str:
        return "extension-" + (self._served(ident) if ident else self.name)

    def _left_out(self, what: str) -> None:
        self.lost += 1
        self.tell(f"help of {self.name}: {what} that does not exist is named, and that link was left out")

    def _page(self, ident: str) -> str:
        """The page `ident` as it is served, "" for one nobody has: the extension's own first."""
        if ident in self.own:
            return self._served(ident)
        if ident and ident != GLOSSARY and ident not in self.core:
            self._left_out("a page")
            return ""
        return ident

    def _placed(self, page: dict) -> dict:
        for ident in page["settings"]:
            if ident not in self.sections:
                self._left_out("a section of settings")
        settings = [{"id": f"extension-{self.name}" + (f"-{ident}" if ident else ""), "title": self.sections[ident]}
                    for ident in page["settings"] if ident in self.sections]
        return {**page, "id": self._served(page["id"]), "group": self._group(page["group"]), "settings": settings,
                "see": [to for ident in page["see"] if (to := self._page(ident))]}


class _Kept:
    """One piece judged alone: what it raises is said by its rule, or its type, and only it is lost."""

    def __init__(self, shelf: _Shelf, what: str) -> None:
        self.shelf, self.what = shelf, what

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind, exc, _trace) -> bool:
        if exc is None or not isinstance(exc, self.shelf.failures):
            return False
        self.shelf.lost += 1
        self.shelf.tell(f"help of {self.shelf.name}: {self.what} was left out: "
                        f"{exc if isinstance(exc, _Wrong) else type(exc).__name__}")
        return True


def declared(extensions: tuple[Extension, ...], tell: Callable[[str], None]) -> dict[str, tuple[dict, ...]]:
    """`{language: the help of each extension}`, each asked once in each language. `tell` says one line on stderr."""
    given = [extension for extension in extensions if extension.help is not None]
    found: dict[str, tuple[dict, ...]] = {}
    for language in LANGUAGES if given else ():
        shelves = []
        for extension in given:
            shelf = _Shelf(extension, Help(), tell)
            with speaking(language), shelf._kept("the declaration"):
                said = extension.help if isinstance(extension.help, Help) else extension.help()
                _need(isinstance(said, Help), "it is not a Help")
                shelf = _Shelf(extension, said, tell)
            shelves.append({**shelf.out, "lost": shelf.lost, "name": extension.name})
        found[language] = tuple(shelves)
    return found


def modules(root: str) -> list[str] | None:
    """The modules the deploy installed in the project, None where it left no manifest that can be read."""
    try:
        found = json.loads(Path(root, ".agents", ".quenching-deploy.json").read_text("utf-8"))["modules"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if isinstance(found, list) else None


def payload(language: str, root: str, extensions: Mapping[str, tuple[dict, ...]] | None = None) -> dict:
    """The whole help in `language`: the extensions' own first in each list, then quenching's."""
    from quenching.config import guide      # lazy: only the open help reads it

    layout, said, titles = pages(), words(language), guide.words(language)["sections"]
    shelves, installed = (extensions or {}).get(language, ()), modules(root)
    core = []
    for page in layout["pages"]:
        notes = [{"from": shelf["name"], "text": shelf["notes"][page["id"]]} for shelf in shelves if page["id"] in shelf["notes"]]
        core.append({**page, **said["pages"][page["id"]], "notes": notes,
                     "installed": None if installed is None or "module" not in page else page["module"] in installed,
                     "settings": [{"id": ident, "title": titles[ident]["title"]} for ident in page.get("settings", ())]})
    out: dict[str, Any] = {
        "groups": [group for shelf in shelves for group in shelf["groups"]] + [{"id": ident, "title": said["groups"][ident]} for ident in layout["groups"]],
        "pages": [page for shelf in shelves for page in shelf["pages"]] + core,
        "lost": [shelf["name"] for shelf in shelves if shelf["lost"]]}
    for name in ("terms", "questions", "starts"):
        out[name] = [entry for shelf in shelves for entry in shelf[name]] + [
            {**said[name][ident], "page": page} for ident, page in layout[name].items()]
    return out


__all__ = ["BLOCKS", "GLOSSARY", "Help", "HelpEntry", "HelpGroup", "HelpPage", "HelpSection", "declared", "judge_block", "modules",
           "pages", "payload", "words"]
