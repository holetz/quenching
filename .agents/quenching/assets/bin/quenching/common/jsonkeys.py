"""Parse JSON keeping what `json.loads` drops without a word: a key declared twice in one object.

The last declaration still wins, so a reader behaves as before; the full path of every repeated key
comes back beside the document, for the reader to refuse or warn about.
"""
from __future__ import annotations

import json


class _Pairs(list):
    """One object as read, so a list of the document is never mistaken for an object."""


def loads_noting_duplicates(text: str) -> tuple[object, list[str]]:
    """`(document, duplicates)`: what `json.loads(text)` returns, and each repeated key as a full
    path (`shared.dispatch`, `shared.dispatch.bodies[1].path`). Raises as `json.loads` does."""
    found: dict[str, None] = {}

    def resolve(node, path: str):
        if isinstance(node, _Pairs):
            out: dict = {}
            for key, value in node:
                here = f"{path}.{key}" if path else key
                if key in out:
                    found[here] = None
                out[key] = resolve(value, here)
            return out
        if isinstance(node, list):
            return [resolve(value, f"{path}[{index}]") for index, value in enumerate(node)]
        return node

    return resolve(json.loads(text, object_pairs_hook=_Pairs), ""), list(found)


def duplicate_keys_message(name: str, keys: list[str]) -> str:
    return (f"{name} declares a key more than once, and only the last declaration is read: "
            f"{', '.join(keys)}")
