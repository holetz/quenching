"""The settings an extension declares: a screen of quenching's own edits them, with the layers it uses for its keys.

A value lives in `extensions.<name>.<key>` of the same files (the user's, the repository's and this checkout's), in the
layers the declaration names, and never on the store branch, which holds the specs namespace alone. `cq config` knows the
block and not what is in it, because it imports no code of a project; the portal is what validates and writes it, and
`setting_values` is how the extension reads it, in a panel or in a program of its own.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from quenching.config.layers import Key
    from quenching.portal.extension import Extension

#: `type` of a setting -> the type of the registry it is judged as and what its editor adds.
TYPES = {"boolean": ("boolean", {}), "integer": ("integer", {}), "number": ("number", {}), "string": ("string", {}),
         "prose": ("prose", {}), "list": ("strings", {}), "enum": ("enum", {}), "command": ("string", {"code": True}),
         "color": ("string", {"editor": {"kind": "color"}}), "choices": ("object", {"editor": {"kind": "choices"}}),
         "table": ("object", {"editor": {"kind": "rows"}})}
SCOPES = ("user", "project", "local")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_NAME = re.compile(r"[a-z0-9-]+")


@dataclass(frozen=True)
class SettingField:
    """One column of a `table`. `kind` is `text`, `number`, `boolean`, `choice`, `choices`, `list`, `date` or
    `command`; `options` are the values a choice takes, each with its title."""

    id: str
    title: str
    kind: str = "text"
    options: Mapping[str, str] = field(default_factory=dict)
    required: bool = False


@dataclass(frozen=True)
class SettingsSection:
    """An entry of the menu of the configuration screen, under the extension's name; `order` places it there."""

    id: str
    title: str
    text: str = ""
    order: int = 100


@dataclass(frozen=True)
class Setting:
    """One setting. `type` is a name of `TYPES`; `scopes` are the layers that take it, the weakest first, of `user`,
    `project` and `local`: the last one that declares it is in force, and `default` when none does. `section` is the id
    of a `SettingsSection`, and `part` the title of the block it is in, inside the section. `choices` are the values of
    an `enum` or of `choices` with their titles, and `fields` the columns of a `table`, a list of objects."""

    key: str
    type: str
    title: str
    text: str = ""
    section: str = ""
    part: str = ""
    scopes: tuple[str, ...] = ("project",)
    default: Any = None
    choices: Mapping[str, str] = field(default_factory=dict)
    fields: tuple[SettingField, ...] = ()
    details: str = ""
    warning: str = ""
    unit: str = ""
    hint: str = ""
    minimum: float | None = None
    maximum: float | None = None


class _Wrong(ValueError):
    """The rule a declaration breaks, naming the setting."""


@dataclass(frozen=True)
class Declared:
    """The settings of every extension as the configuration screen reads them: entries like the registry's, their guide
    and what a write checks of each key."""

    entries: tuple[dict[str, Any], ...] = ()
    groups: tuple[str, ...] = ()
    sections: tuple[dict[str, Any], ...] = ()
    layout: Mapping[str, dict[str, Any]] = field(default_factory=dict)
    words: Mapping[str, dict[str, Any]] = field(
        default_factory=lambda: {"groups": {}, "sections": {}, "keys": {}})
    keys: Mapping[str, Key] = field(default_factory=dict)


def _need(held: bool, name: str, rule: str) -> None:
    if not held:
        raise _Wrong(f"the setting {name!r} {rule}")


def _words(value: object, *names: str) -> bool:
    return all(isinstance(getattr(value, name), str) for name in names)


def _options(said: object) -> bool:
    return isinstance(said, Mapping) and bool(said) \
        and all(isinstance(text, str) and text for pair in said.items() for text in pair)


def _entry(extension: str, setting: object) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """`(entry, layout, words)` of one setting, or `_Wrong`."""
    from quenching.config.guide import KINDS     # deferred: only an extension with settings needs the config pillar
    from quenching.config.schema import fits

    name = getattr(setting, "key", None)
    if not isinstance(setting, Setting) or not isinstance(name, str) or not _KEY.fullmatch(name):
        raise _Wrong(f"a setting needs a key of letters, digits, `_` and `-`, not {name!r}")
    _need(setting.type in TYPES, name, f"has no type of: {', '.join(TYPES)}")
    _need(_words(setting, "title", "text", "section", "part", "details", "warning", "unit", "hint") and bool(setting.title),
          name, "needs a title, and texts that are text")
    _need(isinstance(setting.scopes, tuple) and bool(setting.scopes) and set(setting.scopes) <= set(SCOPES)
          and len(set(setting.scopes)) == len(setting.scopes), name, f"names its scopes once each, of: {', '.join(SCOPES)}")
    _need((setting.type in ("enum", "choices")) == bool(setting.choices), name,
          "has `choices` when it is an enum or choices, and only then")
    _need((setting.type == "table") == bool(setting.fields), name, "has `fields` when it is a table, and only then")
    kind, more = TYPES[setting.type]
    key = f"extensions.{extension}.{name}"
    entry: dict[str, Any] = {"key": key, "type": kind, "default": setting.default, "scope": "extension",
                             "reader": extension, "layers": list(setting.scopes)}
    layout: dict[str, Any] = {k: dict(v) if isinstance(v, dict) else v for k, v in more.items()}
    words: dict[str, Any] = {k: v for k, v in (("title", setting.title), ("text", setting.text),
                                               ("details", setting.details), ("warning", setting.warning)) if v}
    words.setdefault("text", "")
    for limit in ("minimum", "maximum"):
        if (value := getattr(setting, limit)) is not None:
            _need(kind in ("integer", "number") and isinstance(value, (int, float)), name, f"has a `{limit}` that is a number")
            entry[limit] = value
    layout.update({k: v for k, v in (("unit", setting.unit), ("hint", setting.hint)) if v})
    if setting.choices:
        _need(_options(setting.choices), name, "gives each choice a title")
        words["options"] = {value: {"title": title} for value, title in setting.choices.items()}
        if kind == "enum":
            entry["choices"] = list(setting.choices)
        else:
            layout["editor"]["options"] = list(setting.choices)
    if setting.type == "color":
        entry |= {"pattern": "#[0-9a-fA-F]{6}", "example": "#1a7f5a"}
    if setting.type == "table":
        columns = []
        for column in setting.fields:
            _need(isinstance(column, SettingField) and _words(column, "id", "title", "kind")
                  and bool(_KEY.fullmatch(column.id)) and bool(column.title), name, "has a column with no id or no title")
            _need(column.kind in KINDS and column.kind not in ("shown", "any"), name, f"has no column kind {column.kind!r}")
            chosen = column.kind in ("choice", "choices")
            _need(_options(column.options) if chosen else not column.options, name,
                  "gives `options` with titles to the columns that choose, and only to them")
            columns.append({"id": column.id, "kind": column.kind, **({"options": list(column.options)} if chosen else {}),
                            **({"required": True} if column.required else {})})
            words.setdefault("fields", {})[column.id] = column.title
            if chosen:
                words.setdefault("fieldOptions", {})[column.id] = dict(column.options)
        _need(len({c["id"] for c in columns}) == len(columns), name, "repeats a column")
        layout["editor"]["fields"] = columns
    if setting.default is not None:
        why = fits(entry, name, setting.default, layout.get("editor"))[1]
        _need(not why, name, f"has a default it would refuse: {why}")
    return entry, layout, words


def declared(extensions: tuple[Extension, ...]) -> Declared:
    """The settings of `extensions`, judged; `ValueError` with the rule one breaks. With none it is empty and the config
    pillar is not imported."""
    given = [extension for extension in extensions if extension.settings or extension.setting_sections]
    if not given:
        return Declared()
    from quenching.config.layers import Key
    from quenching.config.schema import fits

    entries, groups, sections, layout, keys = [], [], [], {}, {}
    words: dict[str, dict[str, Any]] = {"groups": {}, "sections": {}, "keys": {}}
    for extension in given:
        name, group = extension.name, f"extension-{extension.name}"
        groups.append(group)
        words["groups"][group] = name
        listed: list[SettingsSection] = []
        for section in extension.setting_sections:
            if not isinstance(section, SettingsSection) or not _words(section, "id", "title", "text") \
                    or not _NAME.fullmatch(section.id) or not section.title or not isinstance(section.order, int) \
                    or section.id in (s.id for s in listed):
                raise _Wrong(f"a settings section needs an id of its own, a title and a whole-number order, not {section!r}")
            listed.append(section)
        if any(isinstance(s, Setting) and s.section == "" for s in extension.settings):
            listed.insert(0, SettingsSection("", name, order=-1))
        parts: dict[str, dict[str, list[str]]] = {section.id: {} for section in listed}
        for setting in extension.settings:
            entry, shape, said = _entry(name, setting)
            _need(setting.section in parts, setting.key, f"is in a section nobody declared: {setting.section!r}")
            _need(entry["key"] not in keys, setting.key, "is declared twice")
            entries.append(entry)
            layout[entry["key"]], words["keys"][entry["key"]] = shape, said
            keys[entry["key"]] = Key(setting.scopes, lambda value, entry=entry, shape=shape: fits(
                entry, entry["key"], value, shape.get("editor")), "extension")
            parts[setting.section].setdefault(setting.part, []).append(entry["key"])
        for section in sorted(listed, key=lambda s: (s.order, s.id)):
            ident = f"{group}-{section.id}" if section.id else group
            held = parts[section.id]
            _need(bool(held), section.id, "is a section with no setting in it")
            sections.append({"id": ident, "group": group, "parts": [
                {"id": f"part-{n}", "keys": found} for n, found in enumerate(held.values(), 1)]})
            words["sections"][ident] = {"title": section.title, "text": section.text, "parts": {
                f"part-{n}": {"title": title or section.title} for n, title in enumerate(held, 1)}}
    return Declared(tuple(entries), tuple(groups), tuple(sections), layout, words, keys)


def read(root: str, settings: Declared) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """`(values, said)`: of each key, the value in force with the layer it came from, and what each layer declares. A
    value that does not fit the setting is shown where it is and never in force; a file that cannot be read declares
    nothing, and the configuration's own warnings name it."""
    from quenching.common.config import posix_path
    from quenching.config import layers
    from quenching.config.seed import declares

    held = {}
    for layer in SCOPES if settings.keys else ():
        try:
            held[layer] = layers.open_layer(root, layer)
        except layers.Refused:
            continue
    values, said = {}, {}
    for entry in settings.entries:
        key, found = entry["key"], {"value": entry["default"], "source": "default", "path": None}
        for layer in entry["layers"]:
            if layer not in held or not declares(held[layer].document, key):
                continue
            value = held[layer].document
            for name in key.split("."):
                value = value[name]
            said.setdefault(key, {})[layer] = value
            if not settings.keys[key].fits(value)[1]:
                found = {"value": value, "source": "repository" if layer == "project" else layer,
                         "path": posix_path(held[layer].path)}
        values[key] = found
    return values, said


def setting_values(root: str, extension: Extension) -> dict[str, Any]:
    """`{key: value in force}` of the settings of `extension` in the repository at `root`, its default where no layer
    declares one that fits."""
    from quenching.common.config import find_repo_root

    values, _ = read(find_repo_root(root), declared((extension,)))
    start = len(f"extensions.{extension.name}.")
    return {key[start:]: found["value"] for key, found in values.items()}


__all__ = ["Declared", "Setting", "SettingField", "SettingsSection", "declared", "read", "setting_values"]
