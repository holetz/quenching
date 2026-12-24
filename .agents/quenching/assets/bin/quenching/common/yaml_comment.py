"""Cut the comment off one line of a YAML file, without parsing the YAML."""
from __future__ import annotations


def strip_yaml_comment(line: str) -> str:
    """The line without its comment; anything ambiguous is kept, so a real trigger or gate still matches.

    A quote also opens after ``=``, where a shell line in ``run: |`` assigns a value.
    """
    quote = None
    previous = " "
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif quote == '"' and char == "\\":
            escaped = True
        elif quote:
            if char == quote and quote == "'" and line[index + 1:index + 2] == "'":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"" and (previous.isspace() or previous in ":[{,-="):
            quote = char
        elif char == "#" and previous.isspace():
            return line[:index]
        previous = char
    return line
