"""A merge written back over the user's own text: only what changed is new, the rest stays byte for byte.

Pure, standard library only and with no import from `quenching`: the deploy also embeds this source
in the per-user bootstrap, which runs alone. A merge decides the document; these functions decide
the text. An untouched line keeps its indentation and its own line ending, and a new one takes the
file's predominant ending.

A file with comments (JSONC) is edited by splices: only the members that change are touched, and an
edit that would lose a comment is refused with `ValueError`, never written.
"""
import difflib
import json
import re

_BREAK = re.compile(r"\r?\n")


def eol_of(text: str) -> str:
    """The predominant line ending, LF on a tie or in a file with no line break."""
    crlf = text.count("\r\n")
    return "\r\n" if crlf > text.count("\n") - crlf else "\n"


def keep_lines(original: str, merged: str) -> str:
    """`merged` (LF) with each line `original` already had written exactly as it was there."""
    if not original:
        return merged
    eol = eol_of(original)
    had = original.split("\n")
    old = [line.removesuffix("\r") for line in had[:-1]] + [had[-1]] * bool(had[-1])
    new = merged.removesuffix("\n").split("\n") if merged else []
    out = [line + eol for line in new]
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for start, at, size in matcher.get_matching_blocks():
        for step in range(size):
            unended = start + step == len(had) - 1
            if not unended or at + step == len(new) - 1:
                out[at + step] = had[start + step] + ("" if unended else "\n")
    return "".join(out)


def _canon(value, ordered: str = "") -> str:
    """`value` as text to compare: the order of the keys counts only under a key named `ordered`."""
    def sort(item, kept: bool):
        if isinstance(item, dict):
            keys = item if kept else sorted(item)
            return {key: sort(item[key], kept or key == ordered) for key in keys}
        return [sort(each, kept) for each in item] if isinstance(item, list) else item
    return json.dumps(sort(value, False) if ordered else value, sort_keys=not ordered)


class _Node:
    """One JSON value of the text: its span and, in an object or array, each member as
    `(key or None, start, node)`, with the place of the comma after it in `commas`."""

    def __init__(self, text: str, start: int):
        self.start, self.members, self.commas = start, [], []
        self.opener = text[start] if text[start] in "{[" else ""
        if not self.opener:
            self.value, self.end = json.JSONDecoder().raw_decode(text, start)
            return
        at = _skip(text, start + 1)
        while text[at] not in "}]":
            begin, key = at, None
            if self.opener == "{":
                key, at = json.JSONDecoder().raw_decode(text, at)
                at = _skip(text, _skip(text, at) + 1)
            node = _Node(text, at)
            self.members.append((key, begin, node))
            at = _skip(text, node.end)
            self.commas.append(at if text[at] == "," else None)
            if text[at] == ",":
                at = _skip(text, at + 1)
        self.end = at + 1
        self.value = ({key: node.value for key, _begin, node in self.members}
                      if self.opener == "{" else [node.value for _key, _begin, node in self.members])


def _comment_end(text: str, at: int) -> int:
    """The end of the comment that starts at `at`, its line break left out; `at` when none does."""
    if text.startswith("//", at):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        return end - 1 if text[end - 1] == "\r" else end
    if text.startswith("/*", at):
        end = text.find("*/", at + 2)
        if end < 0:
            raise ValueError("a comment is never closed")
        return end + 2
    return at


def _skip(text: str, at: int, blank: str = " \t\r\n") -> int:
    """Past the white space and the comments that start at `at`."""
    while at < len(text):
        end = at + 1 if text[at] in blank else _comment_end(text, at)
        if end == at:
            break
        at = end
    return at


def _comments(text: str) -> list[str]:
    found, at = [], 0
    while at < len(text):
        if text[at] == '"':
            at = json.decoder.scanstring(text, at + 1)[1]
            continue
        end = _comment_end(text, at)
        if end > at:
            found.append(text[at:end])
        at = max(end, at + 1)
    return sorted(found)


class _Writer:
    def __init__(self, text: str, root: _Node, ordered: str):
        self.text, self.eol, self.ordered = text, eol_of(text), ordered
        first = text[root.start + 1:root.members[0][1]] if root.members else ""
        self.unit = (first.rpartition("\n")[2] if "\n" in first else "") or "  "

    def fresh(self, value, base: str, inline: bool) -> str:
        if inline:
            return json.dumps(value, ensure_ascii=False)
        return json.dumps(value, indent=self.unit, ensure_ascii=False).replace("\n", self.eol + base)

    def value(self, node: _Node, new, base: str, inline: bool, kept: bool = False) -> str:
        """`node` as written when it already holds `new`, else the smallest rewrite of it."""
        same = (json.dumps(node.value) == json.dumps(new) if kept
                else _canon(node.value, self.ordered) == _canon(new, self.ordered))
        if same:
            return self.text[node.start:node.end]
        if not node.members or type(node.value) is not type(new):
            return self.fresh(new, base, inline)
        return self.container(node, new, base, kept)

    def container(self, node: _Node, new, base: str, kept: bool) -> str:
        text, members = self.text, node.members
        # What stands before each member, its comma included; a container written on one line gets
        # its new members on that line.
        gaps, previous = [], node.start + 1
        for _key, begin, child in members:
            gaps.append(text[previous:begin])
            previous = child.end
        tail = text[members[-1][2].end:node.end - 1]
        broken = [gap for gap in gaps if "\n" in gap]
        inline = not broken
        inner = base if inline else broken[-1].rpartition("\n")[2].partition(",")[0]
        usual = ", " if inline else "," + self.eol + inner
        plan = self.object_plan(node, new, kept) if isinstance(new, dict) else self.array_plan(node, new)
        # A line break belongs to the member whose line it ends: it stays with that member when
        # what follows it changes, so in a mixed file no line of the user's takes another's ending.
        after = [*gaps[1:], tail]
        parts, ending = [], self.eol
        for index, key, wanted in plan:
            if index is None:
                body = self.fresh(wanted, inner, inline)
                body = body if key is None else f"{json.dumps(key, ensure_ascii=False)}: {body}"
            else:
                _key, begin, child = members[index]
                body = text[begin:child.start] + self.value(
                    child, wanted, inner, inline, kept or key == self.ordered)
            parts.append((_BREAK.sub(ending, gaps[index] if index else usual, count=1) if parts
                          else gaps[0]) + body)
            found = _BREAK.search(after[index]) if index is not None else None
            ending = found.group() if found else self.eol
        return (node.opener + ("".join(parts) + _BREAK.sub(ending, tail, count=1) if parts else "")
                + text[node.end - 1])

    @staticmethod
    def object_plan(node: _Node, new: dict, ordered: bool) -> list[tuple]:
        """The members to write, in the file's order, then the added ones: `(index, key, value)`.
        A repeated key keeps its earlier spellings, which the reader ignores. `ordered` follows the
        order of `new` instead."""
        last = {key: index for index, (key, _begin, _child) in enumerate(node.members)}
        if ordered:
            return [(last.get(key), key, value) for key, value in new.items()]
        kept = [(index, key, new[key] if last[key] == index else child.value)
                for index, (key, _begin, child) in enumerate(node.members) if key in new]
        return kept + [(None, key, value) for key, value in new.items() if key not in last]

    @staticmethod
    def array_plan(node: _Node, new: list) -> list[tuple]:
        old = [_canon(child.value) for _key, _begin, child in node.members]
        wanted = [_canon(value) for value in new]
        plan: list[tuple] = []
        matcher = difflib.SequenceMatcher(None, old, wanted, autojunk=False)
        for _tag, start, stop, at, until in matcher.get_opcodes():
            plan += [(start + step if start + step < stop else None, None, new[at + step])
                     for step in range(until - at)]
        return plan


class _Splicer:
    """The edits that turn a JSONC text into one holding another document, each `(start, end, new
    text)`. What stands between two members (comments, blank lines) is never part of an edit."""

    def __init__(self, text: str, root: _Node, ordered: str):
        self.text, self.ordered, self.edits = text, ordered, []
        self.eol, self.unit = eol_of(text), _Writer(text, root, ordered).unit
        self.unit = self.unit if not self.unit.strip() else "  "

    def result(self) -> str:
        text = self.text
        # Two edits at one place keep the order they were made in.
        for start, end, new in reversed(sorted(self.edits, key=lambda edit: edit[:2])):
            text = text[:start] + new + text[end:]
        return text

    def margin(self, at: int) -> str:
        """The indentation of the line that holds `at`."""
        line = self.text[self.text.rfind("\n", 0, at) + 1:at]
        return line[:len(line) - len(line.lstrip(" \t"))]

    def fresh(self, value, margin: str) -> str:
        if "\n" not in self.text:
            return json.dumps(value, ensure_ascii=False)
        text = json.dumps(value, indent=self.unit, ensure_ascii=False)
        return text.replace("\n", self.eol + margin)

    def value(self, node: _Node, new, kept: bool = False) -> None:
        if (json.dumps(node.value) == json.dumps(new) if kept
                else _canon(node.value, self.ordered) == _canon(new, self.ordered)):
            return
        bare = not node.members and not _comments(self.text[node.start:node.end])
        if not node.opener or type(node.value) is not type(new) or bare:
            self.edits.append((node.start, node.end, self.fresh(new, self.margin(node.start))))
            return
        self.container(node, new, kept)

    def container(self, node: _Node, new, kept: bool) -> None:
        plan = (_Writer.object_plan(node, new, kept) if isinstance(new, dict)
                else _Writer.array_plan(node, new))
        lines = [self.margin(begin) for _key, begin, _child in node.members
                 if not self.text[self.text.rfind("\n", 0, begin) + 1:begin].strip()]
        inner = lines[0] if lines else self.margin(node.start) + self.unit
        trailing = bool(node.commas) and node.commas[-1] is not None
        after, used, added = -1, set(), {}
        for at, (index, key, wanted) in enumerate(plan):
            comma = at < len(plan) - 1 or trailing
            if index is None or index <= after:  # new, or moved up: written again where it goes
                body = self.fresh(wanted, inner)
                body = body if key is None else f"{json.dumps(key, ensure_ascii=False)}: {body}"
                added.setdefault(after, []).append(body + "," * comma)
                continue
            child, had = node.members[index][2], node.commas[index]
            self.value(child, wanted, kept or (key is not None and key == self.ordered))
            if comma and had is None:
                self.edits.append((child.end, child.end, ","))
            elif not comma and had is not None:
                self.edits.append((had, had + 1, ""))
            used.add(index)
            after = index
        for index in set(range(len(node.members))) - used:
            self.drop(node, index)
        for index, bodies in added.items():
            self.insert(node, index, bodies, inner)

    def insert(self, node: _Node, index: int, bodies: list[str], inner: str) -> None:
        """`bodies` after the member `index` (-1: first), below its line and that line's comment."""
        start = node.members[index][2].end if index >= 0 else node.start + 1
        comma = node.commas[index] if index >= 0 else None
        at = _skip(self.text, start, " \t")
        if at == comma:
            at = _skip(self.text, comma + 1, " \t")
        if self.text[at] in "\r\n":
            self.edits.append((at, at, "".join(self.eol + inner + body for body in bodies)))
        elif index >= 0:
            at = start if comma is None else comma + 1
            self.edits.append((at, at, "".join(" " + body for body in bodies)))
        else:
            at = node.members[0][1] if node.members else start
            self.edits.append((at, at, "".join(body + " " for body in bodies)))

    def drop(self, node: _Node, index: int) -> None:
        """The member `index` and its comma, with its line when nothing else is on it."""
        text, begin, end = self.text, node.members[index][1], node.members[index][2].end
        comma = node.commas[index]
        if comma is not None and not text[end:comma].strip():
            end = comma + 1
        elif comma is not None:
            self.edits.append((comma, comma + 1, ""))
        above, below = text.rfind("\n", node.start, begin), _skip_blank(text, end)
        if above >= 0 and not text[above + 1:begin].strip() and text[below] in "\r\n":
            begin, end = above - (text[above - 1] == "\r"), below
        elif index:
            begin = len(text[:begin].rstrip(" \t"))
        else:
            end = below
        self.edits.append((begin, end, ""))


def _skip_blank(text: str, at: int) -> int:
    while text[at] in " \t":
        at += 1
    return at


def _jsonc(text: str) -> _Node:
    try:
        root = _Node(text, _skip(text, 0))
        if _skip(text, root.end) == len(text):
            return root
    except IndexError:
        pass
    raise ValueError("not JSON with comments")


def _keep_commented(original: str, wanted, ordered: str) -> str:
    root = _jsonc(original)
    splicer = _Splicer(original, root, ordered)
    splicer.value(root, wanted)
    result = splicer.result()
    if (_canon(_jsonc(result).value, ordered) != _canon(wanted, ordered)
            or _comments(result) != _comments(original)):
        raise ValueError("the edit would not keep every comment of the file")
    return result


def keep_json(original: str, merged: str, ordered: str = "") -> str:
    """`original` edited to hold the document `merged` holds. The order of the keys is no change,
    so an entry already in the file stays where the user has it, except under a key named
    `ordered`, where the reader gives the order a meaning. `ValueError` when a file with comments
    cannot take the edit and keep them all."""
    if not original.strip():
        return merged.replace("\n", eol_of(original))
    wanted = json.loads(merged)
    try:
        json.loads(original)
    except ValueError:
        return _keep_commented(original, wanted, ordered)
    root = _Node(original, _skip(original, 0))
    result = (original[:root.start] + _Writer(original, root, ordered).value(root, wanted, "", False)
              + original[root.end:])
    # The edit is read back: a text that does not hold the merge is never written.
    if _canon(json.loads(result), ordered) != _canon(wanted, ordered):
        return merged.replace("\n", eol_of(original))
    return result
