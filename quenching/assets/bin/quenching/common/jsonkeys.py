"""Parse JSON keeping what `json.loads` drops without a word: a key declared twice in one object.

The last declaration still wins, so a reader behaves as before; the full path of every repeated key
comes back beside the document, for the reader to refuse or warn about.
"""
from __future__ import annotations

import json

from quenching.common.output import printable


class _Pairs(list):
    """One object as read, so a list of the document is never mistaken for an object."""


def loads_noting_duplicates(text: str) -> tuple[object, list[str]]:
    """`(document, duplicates)`: what `json.loads(text)` returns, and each repeated key as a full
    path (`shared.dispatch`, `shared.dispatch.bodies[1].path`), its control characters escaped.
    Raises as `json.loads` does, a document nested too deeply for it included."""
    try:
        raw = json.loads(text, object_pairs_hook=_Pairs)
    except RecursionError as exc:
        raise json.JSONDecodeError("nested too deeply to be read", text, 0) from exc
    found: dict[str, None] = {}
    holder: list = [None]
    # a stack, not recursion: the parser reads deeper than Python's recursion limit
    pending = [(raw, None, holder, 0, False)]   # (node, link, container, slot, repeated)
    while pending:
        node, link, into, slot, repeated = pending.pop()
        if repeated:
            found[_path(link)] = None
        children = []
        if isinstance(node, _Pairs):
            built = dict.fromkeys(key for key, _ in node)
            seen = set()
            for key, value in node:
                children.append((value, (link, key), built, key, key in seen))
                seen.add(key)
        elif isinstance(node, list):
            built = [None] * len(node)
            children = [(value, (link, index), built, index, False)
                        for index, value in enumerate(node)]
        else:
            built = node
        into[slot] = built
        pending.extend(reversed(children))
    return holder[0], list(found)


def _path(link) -> str:
    """The `(parent, step)` chain of one node as text: a key after a dot, an index in brackets."""
    steps = []
    while link:
        link, step = link
        steps.append(f"[{step}]" if isinstance(step, int) else f".{printable(step)}")
    return "".join(reversed(steps)).removeprefix(".")


def duplicate_keys_message(name: str, keys: list[str]) -> str:
    return (f"{name} declares a key more than once, and only the last declaration is read: "
            f"{', '.join(keys)}")
