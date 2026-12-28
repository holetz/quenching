"""The guide of the keys: what an editor needs and the registry does not say.

`guide/layout.json` puts each key in one part of one section and says how it is edited: the unit, when a change takes
effect and, for a structured key, the shape of its value. `guide/<language>.json` holds the words, in the same order and
with the same names. `test_config_guide.py` holds the three equal to each other and to the registry.

A shape names the fields an editor offers, never all a reader takes: a field it does not know is kept and accepted.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("pt-BR", "en")
KINDS = ("text", "command", "number", "boolean", "choice", "choices", "list", "date", "shown", "any")
_HOME = Path(__file__).resolve().parent / "guide"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@lru_cache(maxsize=None)
def _read(name: str) -> dict:
    return json.loads((_HOME / f"{name}.json").read_text("utf-8"))


def layout() -> dict:
    """`{groups, sections: [{id, group, parts: [{id, keys}]}], keys: {key: {...}}}`."""
    return _read("layout")


def words(language: str) -> dict:
    """The words of `language`, or of pt-BR for one the guide does not speak."""
    return _read(language if language in LANGUAGES else LANGUAGES[0])


def _misfit(field: dict, value) -> str:
    """Why `value` is not what `field` holds, or ""."""
    kind = field["kind"]
    if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        return "takes a number"
    if kind == "boolean" and not isinstance(value, bool):
        return "takes true or false"
    if kind in ("text", "command", "choice", "date") and not isinstance(value, str):
        return "takes text"
    if kind == "choice" and value not in field["options"]:
        return f"is one of: {', '.join(field['options'])}"
    if kind == "date" and not _DATE.fullmatch(value):
        return "takes a date like 2026-12-31"
    if field.get("whole") and value != int(value):
        return "takes a whole number"
    if field.get("mixed") and isinstance(value, list):       # an item may carry more than its text
        value = [item for item in value if not isinstance(item, dict)]
    if kind in ("list", "choices") and not (isinstance(value, list) and all(isinstance(i, str) and i for i in value)):
        return "takes a list of non-empty strings"
    if kind == "choices" and (other := [i for i in value if i not in field["options"]]):
        return f"has no {', '.join(other)}: the options are {', '.join(field['options'])}"
    if field.get("required") and isinstance(value, (str, list)) and not (value.strip() if isinstance(value, str) else value):
        return "cannot be empty"
    return ""


def _at(value: dict, path: str) -> tuple[bool, object]:
    """`(declared, value)` of a dotted field: `handles.github` is a field inside `handles`."""
    node: object = value
    for part in path.split("."):
        if not isinstance(node, dict):
            return True, None               # fits no kind, so `_misfit` says what it should have been
        if part not in node:
            return False, None
        node = node[part]
    return True, node


def _fields(fields: list[dict], value: dict, where: str, skip: tuple[str, ...] = ()) -> str:
    for field in fields:
        if field["id"] in skip:
            continue
        declared, held = _at(value, field["id"])
        if not declared:
            if field.get("required"):
                return f"{where} needs `{field['id']}`"
        elif why := _misfit(field, held):
            return f"{where}: `{field['id']}` {why}"
    return ""


def _rows(editor: dict, value, key: str) -> str:
    fields = editor["fields"]
    if editor.get("grouped"):               # {event: [row, …]}
        if not isinstance(value, dict) or not all(isinstance(rows, list) for rows in value.values()):
            return f"{key} takes an object with a list under each {editor['grouped']}"
        named = [(f"{key}.{name}[{n}]", row) for name, rows in value.items() for n, row in enumerate(rows)]
    elif editor.get("keyed"):               # {id: row, …}
        if not isinstance(value, dict):
            return f"{key} takes an object with one entry for each name"
        if not all(name.strip() for name in value):
            return f"{key} has an entry with no name"
        named = [(f"{key}.{name}", row) for name, row in value.items()]
        if editor.get("bare"):              # {id: "text", …}
            held = next(field for field in fields if field["id"] == "value")
            return next((f"{where} {why}" for where, row in named if (why := _misfit(held, row))), "")
    else:
        if not isinstance(value, list):
            return f"{key} takes a list"
        named = [(f"{key}[{n}]", row) for n, row in enumerate(value)]
    skip = (editor["grouped"],) if editor.get("grouped") else ("id",) if editor.get("keyed") else ()
    for where, row in named:
        if not isinstance(row, dict):
            return f"{where} takes an object"
        if why := _fields(fields, row, where, skip):
            return why
    if not editor.get("keyed") and any(field["id"] == "id" for field in fields):
        ids = [row.get("id") for _, row in named]
        if repeated := next((i for i in ids if ids.count(i) > 1), None):
            return f"{key} repeats the id {repeated}"
    return ""


def misfit(editor: dict, value, key: str) -> str:
    """Why `value` does not have the shape of `editor`, naming the field, or ""."""
    if wrap := editor.get("wrap"):
        if not isinstance(value, dict) or wrap not in value:
            return f"{key} takes an object with `{wrap}`"
        value, key = value[wrap], f"{key}.{wrap}"
    if editor["kind"] == "rows":
        return _rows(editor, value, key)
    if editor["kind"] == "choices":
        why = _misfit(editor, value)
        return f"{key} {why}" if why else ""
    if not isinstance(value, dict):
        return f"{key} takes an object"
    return _fields(editor["fields"], value, key)
