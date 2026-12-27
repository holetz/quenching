"""How a POSIX shell reads the words after its own name."""
from __future__ import annotations

import re

# The long names bash also accepts behind one dash, before any letter group; read letter by letter,
# `-login` would take a value.
_SHELL_LONG = frozenset({
    "debug", "debugger", "dump-po-strings", "dump-strings", "help", "init-file", "login", "noediting",
    "noprofile", "norc", "posix", "pretty-print", "protected", "rcfile", "restricted", "verbose", "version",
})


def script_position(words: list[str]) -> int | None:
    """Where the script a shell takes by option is among `words`, or None when it takes none.

    As in bash, ``c`` only announces the command: it is the first word after every option and its
    value (``-euo pipefail -c``, ``-euoc pipefail``, ``-c -e``, ``-c --``).
    """
    rest = list(words)
    command = letters = False
    while rest and rest[0].startswith(("-", "+")):
        word = rest.pop(0)
        if word in ("-", "--"):
            break
        name = word.lstrip("-")
        if word.startswith("--") or (name in _SHELL_LONG and not letters):
            # bash takes the file only before any letter group; BusyBox `sh` ignores the long name, so
            # the `-c` right after it still counts. Only `-` and `--` are dash words bash takes there.
            if (name in ("rcfile", "init-file") and not letters
                    and rest and (rest[0] in ("-", "--") or not rest[0].startswith(("-", "+")))):
                rest.pop(0)
            continue
        letters = True
        command = command or "c" in word
        # An option name has no dash or space, and the last word after `c` stays the command: a line
        # the shell would reject keeps its finding.
        for _ in range(word.count("o") + word.count("O")):
            if len(rest) > command and re.fullmatch(r"[^\s+-]\S*", rest[0]):
                rest.pop(0)
    return len(words) - len(rest) if command and rest else None
