"""The leak gate: what must never reach a commit, a push or the specs store.

Three pattern sets, one scanner:

* the GENERIC patterns below, safe to publish (Brazilian tax ids, Azure Databricks workspace
  hosts, Databricks personal access tokens, classic cluster ids, private keys, provider tokens with
  a fixed prefix, and hidden Unicode — zero-width, bidi and tag characters);
* the PATH patterns, built at run time from `$HOME` and `%USERPROFILE%` — the home directory
  itself and the slug Claude Code derives from it for project and scratchpad directories. No user
  name is ever written into this file, and a machine with another home finds nothing that only
  exists on this one;
* a private DENYLIST of organization-specific terms, one case-insensitive regex per line, read from
  `$QUENCHING_DENYLIST_FILE`, the file `shared.denylistFile` names in the local or user
  configuration layer, or `~/.config/quenching/denylist.txt`. It lives outside the repository on
  purpose: committing it would leak the very terms it protects.

The hooks fail closed without the denylist (`DenylistMissing`), unless the caller asks for the
generic patterns only (CI, which never sees the denylist). The specs store guard uses the denylist
when it exists and the generic patterns always: it runs in every repository the plugin is installed
in, and requiring a private file there would refuse every write of every other user. A repository
that declares its list requires it everywhere (`denylist_source`).

A path has a known relative form, so the store guard rewrites it before scanning (`normalize_paths`);
a generic or denylist hit has none, so it is refused. A finding is fixed by removing the content,
never by weakening a pattern.
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from collections import Counter, namedtuple
from collections.abc import Iterator
from pathlib import Path

from quenching.common.config import DENYLIST_KEY, config_name, denylist_declaration
from quenching.common.git import without_git_location
from quenching.common.output import shell_line
from quenching.common.paths import claude_dashed, claude_legacy_name
from quenching.common.remote import without_credentials


def _load_patterns():
    """`leak_patterns`, loaded by path and registered under its package name. A plain import would
    add one module to the count every `cq` call pays (`test_cq_import_budget`), already at its
    ceiling; the module stays importable as `quenching.common.leak_patterns` afterwards."""
    name = "quenching.common.leak_patterns"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("leak_patterns.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


GENERIC_PATTERNS = _load_patterns().GENERIC_PATTERNS

DENYLIST_ENV = "QUENCHING_DENYLIST_FILE"
ZERO_SHA = "0" * 40
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
EXCERPT_CHARS = 160
# The footer that closes the key `private-key` knows by its header: what lies between is its body.
_KEY_END = re.compile(r"-----END (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----")
# What would let a printed name make a line of its own, or write over one.
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")

# A Claude Code session scratchpad: `/tmp/claude-<uid>/<project slug>/<session>/scratchpad`.
_SCRATCHPAD = re.compile(
    r"(?:/private)?/tmp/claude-\d+/[^/\s`'\")\]]+(?:/[0-9a-fA-F-]{36})?(?:/scratchpad)?")


# A slug starts a path segment, so it never follows a word character, a dot or a dash: for a root
# home it would otherwise match a `--root` flag or the tail of `temp-root`.
_SLUG_LEFT = r"(?<![\w.-])"


# Secrets a tool may echo back with no URL around them. A message keeps every other word, shas and
# ids included, so these need a provider prefix or a word that names the value.
_BARE_TOKENS = {
    "github": re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}(?:\.[A-Za-z0-9_-]+)*"),
    # Each opens with its literal, which the engine skips to: a leading `\b` costs a scan apiece.
    **{f"live-key-{kind}": re.compile(rf"{kind}k_live_(?<=\b{kind}k_live_)[A-Za-z0-9]{{16,}}")
       for kind in "sr"},
    "google-api-key": re.compile(r"AIza(?<=\bAIza)[A-Za-z0-9_-]{35}"),
    "npm-token": re.compile(r"npm_(?<=\bnpm_)[A-Za-z0-9]{36}"),
    **{label: GENERIC_PATTERNS[label] for label in (
        "aws-access-key-id", "anthropic-api-key", "openai-project-key", "slack-token",
        "gitlab-token")},
    # Masked in a message, not refused by the gate. A `sk-proj-` slug stays unless a run of 16 has a
    # digit or both cases.
    "provider-key": re.compile(
        r"(?<![\w-])sk-(?:(?:proj|svcacct)-(?=(?:[A-Za-z0-9_-]*[_-])?(?=[A-Za-z0-9]*[0-9]|[a-z0-9]*[A-Z][A-Z0-9]*[a-z]|[A-Z0-9]*[a-z][a-z0-9]*[A-Z])[A-Za-z0-9]{16})[A-Za-z0-9_-]{20,}|[A-Za-z0-9]{32,})"),
}
# No two neighbours of a pattern below may take the same blanks: that is quadratic on a run of them.
_NAMED_SECRETS = (
    # `Authorization: <scheme> <value>`: the scheme stays.
    re.compile(r"(?i)(\bauthorization[\"']?\s*:\s*[\"']?(?!see\b)[a-z][\w-]*[ \t]+)[A-Za-z0-9+/_=.~-]{16,}"),
    # With no scheme the value needs a digit, so a long error name after the colon stays.
    re.compile(r"(?i)(\bauthorization[\"']?\s*:\s*[\"']?)(?=[a-z+/_=.~-]*[0-9])[a-z0-9+/_=.~-]{16,}"),
    # `password=<value>` or `password:<value>`; a placeholder (`<...>`, `$VAR`, `{...}`, `***`) stays.
    re.compile(r"(?i)(password[=:][\"']?)(?![<$*{\"'])[^\s\"'&;]+"),
    # An Azure DevOps PAT (52 or 84 letters and digits) after `PAT` or `token`.
    re.compile(r"(?i)(\b(?:[a-z_]*_)?(?:pat|token)\b[\"']?(?:[ \t]+is\b)?(?:[ \t]*[:=])?[ \t]*[\"']?)"
               r"(?:[a-z0-9]{84}|[a-z0-9]{52})\b"),
)
# The whole of a password the patterns above cut at a blank or a quote. Read on the text as it
# came: run after them, or before them, one match would take the word another needs.
_QUOTED_PASSWORDS = (
    # Between quotes, to the closing one or the end of the line. One that opens with a blank and
    # never closes is the closing quote of `'password='`.
    re.compile(r"""(?i)(password[=:][ \t]*")(?![<$*{])(?![ \t][^"\n]*$)(?:\\.|[^"\\\n])+""", re.M),
    re.compile(r"""(?i)(password[=:][ \t]*')(?![<$*{])(?![ \t][^'\n]*$)(?:\\.|[^'\\\n])+""", re.M),
)
# After a blank with no quote, the value needs a digit or a symbol, so prose stays.
_SPACED_PASSWORD = re.compile(
    r"""(?i)(password[=:][ \t]+)(?![<$*{"'])"""
    r"""(?=(?:[^\W\d_]|[.,:!?()\[\]-])*(?![^\W\d_])[^.,:!?()\[\]\s"'&;-])[^\s"'&;]+""")


class DenylistRefused(Exception):
    """The private denylist cannot be applied; `err` is the exit-2 refusal, which never carries a
    term of the list."""

    def __init__(self, code: str, message: str, **extra) -> None:
        super().__init__(message)
        self.err = {"code": code, "exit": 2, "message": message, **extra}


class DenylistMissing(DenylistRefused):
    """The denylist the caller requires is not on disk."""

    def __init__(self, path: Path, declared: bool = False) -> None:
        remedy = (f"create it (one regex per line), or fix `{DENYLIST_KEY}` ({DENYLIST_ENV} wins when set)"
                  if declared else
                  f"create it (one regex per line), set {DENYLIST_ENV}, or pass --generic-only")
        super().__init__("leak-denylist-missing", f"denylist not found at {path}; {remedy}",
                         path=str(path))
        self.path = path


def _printable(name: str) -> str:
    """`name` with each control character written as its escape."""
    return _CONTROLS.sub(lambda m: m[0].encode("unicode_escape").decode("ascii"), name)


class Finding(namedtuple("Finding", "where line label excerpt")):
    """One pattern match, located well enough to fix it."""

    __slots__ = ()   # `namedtuple`, not a dataclass: `dataclasses` loads `inspect`, on every git hook

    def render(self) -> str:
        return f"{_printable(self.where)}:{self.line}: [{self.label}] {self.excerpt}"

    def as_dict(self) -> dict:
        return {"where": self.where, "line": self.line, "label": self.label,
                "excerpt": self.excerpt}


def denylist_source(root: str | None = None) -> tuple[Path, bool]:
    """`(path, declared)` of the denylist in force for the repository at `root`: the one resolver
    of the store write, `cq security leak` and the store sync.

    `$QUENCHING_DENYLIST_FILE` wins over the declared file, so a test or a one-off run can swap the
    list; a declaration makes whichever is in force required. The key in the versioned file raises
    even under the variable, without repeating its value."""
    declared = denylist_declaration(root) if root else None
    if declared and declared.get("unknown"):
        raise DenylistRefused(
            "leak-denylist-invalid", f"{declared['path']} may name `{DENYLIST_KEY}` and "
            f"{declared['unknown']}, so the denylist in force is unknown; fix the file",
            key=DENYLIST_KEY)
    if declared and declared["layer"] == "repository":
        raise DenylistRefused(
            "leak-denylist-versioned",
            f"`{DENYLIST_KEY}` is declared in the versioned {config_name(declared['path'])}, which "
            f"would publish where the private list is; run `cq config unset {DENYLIST_KEY} --layer "
            "project`, then declare it with `--layer local`", key=DENYLIST_KEY)
    if raw := os.environ.get(DENYLIST_ENV, ""):
        return Path(raw), declared is not None
    if declared is None:
        return Path.home() / ".config" / "quenching" / "denylist.txt", False
    return _declared_path(root, declared), True


def _declared_path(root: str, declared: dict) -> Path:
    value = declared["value"]
    path = os.path.expanduser(value) if isinstance(value, str) else ""
    if not os.path.isabs(path):
        raise DenylistRefused(
            "leak-denylist-invalid", f"`{DENYLIST_KEY}` in {declared['path']} must be an absolute "
            "path or start with `~`", key=DENYLIST_KEY)
    if _committable(root, path):
        raise DenylistRefused(
            "leak-denylist-inside", f"`{DENYLIST_KEY}` in {declared['path']} names a file inside "
            "the repository that git does not ignore, so a commit could publish the list; keep it "
            "outside the repository", key=DENYLIST_KEY)
    return Path(path)


def _committable(root: str, path: str) -> bool:
    """Whether the file `path` ends at is in a checkout of the repository and git does not ignore it.
    Only a path inside one costs a process."""
    return _unignored(root, os.path.realpath(path))


def _unignored(root: str, real: str) -> bool:
    """`_committable` of a path whose folder is already resolved: a symlink named here is asked
    about as itself."""
    # Deferred: only a declared list needs it.
    from quenching.common.checkouts import _checkout_root, belongs_to, primary_twin
    inner = _checkout_root(os.path.dirname(real))
    linked = inner and os.path.isfile(os.path.join(inner, ".git")) and belongs_to(inner, root)
    # The innermost checkout first: the primary ignores the folder its linked worktrees live in.
    for start in (inner if linked else None, root, primary_twin(root)):
        top = _checkout_root(start) if start else None
        if top and os.path.normcase(real).startswith(os.path.normcase(top) + os.sep):
            # A hook exports the location of its own repository; the question is about `top`.
            return subprocess.run(["git", "check-ignore", "-q", "--", real], cwd=top,
                                  env=without_git_location(), capture_output=True).returncode != 0
    return False


def denylist_path(root: str | None = None) -> Path:
    return denylist_source(root)[0]


def load_denylist(path: Path, declared_in: str | None = None) -> dict[str, re.Pattern[str]]:
    """One regex per line; blank lines and `#` comments are ignored. A file that cannot be read or
    compiled raises `DenylistRefused`, naming the line by its number alone. With `declared_in`,
    the file that declares the list, one that would judge nothing in silence raises too: a NUL
    byte (UTF-16 with no mark reads as terms that never match) or no term at all."""
    patterns: dict[str, re.Pattern[str]] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")     # a BOM would hide the first term
    except (OSError, UnicodeDecodeError) as exc:
        raise DenylistRefused(
            "leak-denylist-unreadable", f"the denylist at {path} cannot be read "
            f"({type(exc).__name__}); fix the file or its permissions", path=str(path)) from None
    if declared_in and "\0" in text:
        raise DenylistRefused(
            "leak-denylist-unreadable", f"the denylist at {path} holds a NUL byte, so it is not "
            "UTF-8 text and its terms would match nothing; save it as UTF-8", path=str(path))
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line and not line.startswith("#"):
            try:
                patterns[f"denylist:{number}"] = re.compile(line, re.IGNORECASE)
            except re.error:
                raise DenylistRefused(
                    "leak-denylist-unreadable", f"line {number} of the denylist at {path} is not a "
                    "valid regular expression; fix it", path=str(path)) from None
    if declared_in and not patterns:
        raise DenylistRefused(
            "leak-denylist-unreadable", f"the denylist at {path} has no term, so it would protect "
            f"nothing; add one (one regex per line), or remove `{DENYLIST_KEY}` from {declared_in}",
            path=str(path))
    return patterns


def denylist_patterns(root: str | None = None, *, required: bool = False) -> dict[str, re.Pattern[str]]:
    """The private list in force; {} when it is absent and nobody requires it. `DenylistMissing`
    when the caller or the repository's own declaration does."""
    path, declared = denylist_source(root)
    if path.is_file():
        return load_denylist(path, denylist_declaration(root)["path"] if declared else None)
    if required or declared:
        raise DenylistMissing(path, declared)
    return {}


def _home() -> str:
    home = os.environ.get("HOME", "").rstrip("/\\")
    return home if len(home) > 1 else ""


def _profile_homes() -> list[str]:
    """`%USERPROFILE%`, the home a Windows shell names even with no `HOME`, as given and with either
    separator, doubled as JSON writes it included. A bare drive is no home."""
    profile = os.environ.get("USERPROFILE", "").rstrip("/\\")
    if len(profile) < 2 or profile.endswith(":"):
        return []
    return list(dict.fromkeys((profile, profile.replace("\\", "/"),
                               profile.replace("/", "\\"),
                               profile.replace("/", "\\").replace("\\", "\\\\"))))


def _homes(*, profile: bool = True) -> list[str]:
    """`$HOME` as given and as the filesystem resolves it, and with `profile` the Windows home,
    longest first: git and the tools name the real path when the home is reached through a
    symlink."""
    home = _home()
    homes = {home, os.path.realpath(home).rstrip("/\\")} if home else set()
    if profile:
        homes.update(_profile_homes())
    return sorted((h for h in homes if len(h) > 1), key=len, reverse=True)


def _home_slug(home: str) -> str:
    """A regex for the prefix Claude Code gives a project directory under `home`, in the current
    spelling or the older one (`common.paths`): `/a/b_c` → `-a-b-c` or `-a-b_c`. Never cut at the
    client's length limit: the home is only the start of the name."""
    return "(?:" + "|".join(re.escape(name) for name in
                            dict.fromkeys((claude_dashed(home), claude_legacy_name(home)))) + ")"


def path_patterns() -> dict[str, re.Pattern[str]]:
    """The home directories and their slugs, as this process sees them; empty without a `$HOME`
    or a `%USERPROFILE%`."""
    homes = list(dict.fromkeys(h for h in (_home(), *_profile_homes()) if h))
    if not homes:
        return {}
    paths = "|".join(map(re.escape, homes))
    slugs = "|".join(dict.fromkeys(map(_home_slug, homes)))
    return {
        "home-path": re.compile(rf"(?:{paths})(?![\w.-])"),
        "home-slug": re.compile(_SLUG_LEFT + rf"(?:{slugs})(?![\w.])"),
    }


def patterns(root: str | None = None, *, generic_only: bool = False,
             require_denylist: bool = True) -> dict[str, re.Pattern[str]]:
    """The patterns a scan of the repository at `root` applies. Raises `DenylistRefused` when the
    denylist is required and cannot be applied; `generic_only` skips it entirely."""
    found = dict(GENERIC_PATTERNS) | path_patterns()
    return found if generic_only else found | denylist_patterns(root, required=require_denylist)


def scan_text(where: str, text: str, pats: dict[str, re.Pattern[str]],
              restarts: frozenset[int] = frozenset()) -> list[Finding]:
    """Every pattern match in `text`, one finding per line and label. A line inside a private key, after
    its header and down to its footer, shows none of itself; no key is open at a line of `restarts`,
    where another file of a diff begins."""
    # A generic pattern that is nowhere in the text is in none of its lines. The other sets are
    # tried line by line: a term of the private list may be anchored to one.
    pats = {label: pattern for label, pattern in pats.items()
            if GENERIC_PATTERNS.get(label) is not pattern or pattern.search(text)}
    findings: list[Finding] = []
    key = pats.get("private-key")
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        inside = inside and number not in restarts
        matched = [label for label, pattern in pats.items() if pattern.search(line)]
        if matched:
            excerpt = "***" if inside else _masked(line, pats).strip()[:EXCERPT_CHARS]
            findings.extend(Finding(where, number, label, excerpt) for label in matched)
        if key is not None:
            inside = _key_open(line, key, inside)
    return findings


def _key_open(line: str, header: re.Pattern[str], inside: bool) -> bool:
    """Whether a private key is still open after `line`: its last header comes after its last footer."""
    opened = max((m.end() for m in header.finditer(line)), default=None)
    closed = max((m.end() for m in _KEY_END.finditer(line)), default=None)
    if opened is None:
        return inside and closed is None
    return closed is None or opened > closed


def _masked(line: str, pats: dict[str, re.Pattern[str]]) -> str:
    """`line` with every non-empty span any pattern matches replaced by a mask; from a private key
    header on, the whole rest of the line, which may be the body of the key."""
    spans = sorted((m.start(), len(line) if label == "private-key" else m.end())
                   for label, pattern in pats.items()
                   for m in pattern.finditer(line) if m.end() > m.start())
    out, cursor = [], 0
    for start, end in spans:
        if end <= cursor:
            continue
        out.append(line[cursor:max(start, cursor)])
        out.append("***")
        cursor = end
    out.append(line[cursor:])
    return "".join(out)


def unread_line(unread: list[str], shown: int = 20) -> str:
    """The files a scan did not read, as one line of a report."""
    more = f" … and {len(unread) - shown} more" if len(unread) > shown else ""
    return (f"{len(unread)} file(s) not read, so not judged (not text, or past the size limit): "
            f"{', '.join(unread[:shown])}{more}")


def masked_name(text: str, pats: dict[str, re.Pattern[str]]) -> str:
    """`text`, a store path or a commit subject, with every match masked, each name in it judged
    on its own too: a pattern anchored to a whole name does not match inside a path. Control
    characters are escaped, after the masks."""
    return _printable("".join(_masked(part, pats)
                              for part in re.split(r"([ /])", _masked(text, pats))))


def normalize_paths(text: str, root: str | None = None) -> str:
    """Rewrite the absolute paths that have a known relative form: the scratchpad to
    `<scratchpad>`, the repository root to a relative path, the home directory to `~`, and the
    home slug of a Claude Code project directory to `<project>`."""
    return _normalized(text, root)[0]


def _normalized(text: str, root: str | None, *, profile: bool = True) -> tuple[str, int]:
    """`normalize_paths` and how many excerpts it replaced."""
    count = 0

    def rewrite(pattern: str | re.Pattern[str], new: str) -> None:
        nonlocal text, count
        text, found = re.subn(pattern, new, text)
        count += found

    rewrite(_SCRATCHPAD, "<scratchpad>")
    if root:
        # The root as given and as `abspath` spells it (`/r` is `C:\r` on Windows), each with
        # either separator: a Windows path reaches a text as `C:\r\x` or as `C:/r/x`.
        tops = set()
        for top in (root, os.path.abspath(root)):
            top = top.rstrip("/\\")
            if len(top) > 1:
                tops |= {top, top.replace("\\", "/"), top.replace("/", "\\")}
        for top in sorted(tops, key=len, reverse=True):
            rewrite(re.escape(top) + r"[/\\]", "")
            rewrite(re.escape(top) + r"(?![\w./\\-])", ".")
    for home in _homes(profile=profile):
        rewrite(re.escape(home) + r"(?![\w.-])", "~")
        rewrite(_SLUG_LEFT + _home_slug(home) + r"(?:-[^/\s`'\")\]]*)?(?![\w.])", "<project>")
    return text, count


# Local paths the store guard replaced, since the last `take_masked`, in the documents as they were
# stored (text already there and its copies in the history included): excerpts per original line.
_MASKED: Counter[str] = Counter()


def take_masked() -> int:
    """How many excerpts the store guard replaced in what it stored since the last call, forgetting
    them."""
    count = sum(_MASKED.values())
    _MASKED.clear()
    return count


def secret_mask(text: str) -> tuple[str, bytearray]:
    """The secrets of `text` that stand outside a URL: `text` with each one filled with `*`, its
    length kept so a position in it is a position in `text`, and a 1 at each position to hide."""
    hidden = bytearray(len(text))

    def fill(match: re.Match[str]) -> str:
        start = match.end(1) if match.re.groups else match.start()
        hidden[start:match.end()] = b"\1" * (match.end() - start)
        return match.string[match.start():start] + "*" * (match.end() - start)

    # Every token is read on the text as it came: filling one first takes the start of the next
    # when the two are glued.
    chars = list(text)
    for pattern in _BARE_TOKENS.values():
        for match in pattern.finditer(text):
            start, end = match.span()
            hidden[start:end] = b"\1" * (end - start)
            chars[start:end] = "*" * (end - start)
    filled = "".join(chars)
    for pattern in _NAMED_SECRETS:
        filled = pattern.sub(fill, filled)
    for pattern in _QUOTED_PASSWORDS:
        _quoted(pattern, text, hidden)
    for match in _SPACED_PASSWORD.finditer(text):
        fill(match)     # only `hidden` is wanted
    return filled, hidden


def _quoted(pattern: re.Pattern[str], text: str, hidden: bytearray) -> None:
    """Hide the value of each match of `pattern` whose quote, the last of its first group, opens
    one. A quote that closes a name quoted before it, as in `'password=' is not set`, opens none."""
    position, read, inside = 0, 0, False
    while match := pattern.search(text, position):
        at = match.end(1) - 1
        quote = text[at]
        # Whether a `quote` is open on this line before `at`; an apostrophe after a letter opens none.
        for index in range(read, at):
            if text[index] == "\n":
                inside = False
            elif text[index] == quote:
                inside = not inside and (index == 0 or not text[index - 1].isalnum())
        read = at
        after = text[at + 1:at + 2]      # a closing quote is followed by a blank or punctuation
        if inside and (not after or after.isspace() or after in ".,;:!?)]}"):
            position = match.start() + 1    # what follows may hold a real one
        else:
            hidden[match.end(1):match.end()] = b"\1" * (match.end() - match.end(1))
            # Under a loose quote the next match is still looked for inside this one, as before.
            position = match.start() + 1 if inside else match.end()


def shown_error(text: str) -> str:
    """A tool's own words as a message may carry them: no credential and no whole home path."""
    return normalize_paths(without_credentials(text))


def guard_text(text: str, root: str | None = None,
               previous: str | None = None) -> tuple[str, list[Finding]]:
    """The specs store guard: normalize the paths, then scan what is left with the generic
    patterns, the path patterns and — when it exists or the repository declares it — the
    denylist.

    With the `previous` document, only the lines it does not already hold are judged, the
    model `pre-push` follows: a legacy spec that predates the gate stays writable, and what a
    write adds is still refused."""
    pats = patterns(root, require_denylist=False)

    def judged(profile: bool) -> tuple[str, list[Finding]]:
        clean = _normalized(text, root, profile=profile)[0]
        findings = scan_text("spec", clean, pats)
        if previous is not None and findings:
            held = set(_normalized(previous, root, profile=profile)[0].splitlines())
            lines = clean.splitlines()
            findings = [f for f in findings if lines[f.line - 1] not in held]
        return clean, findings

    # The Windows home is rewritten only where the rest passes without it: a term of the list
    # inside that path refuses, and rewriting first would take it out of sight.
    clean, findings = judged(False)
    if _profile_homes() and all(f.label in ("home-path", "home-slug") for f in findings):
        return judged(True)
    return clean, findings


def store_refusal(findings: list[Finding]) -> dict:
    """The ready-to-emit refusal a store write gets when `guard_text` found anything."""
    first = findings[0]
    return {
        "code": "sp-leak", "exit": 2,
        "findings": [f.as_dict() for f in findings],
        "message": f"the text matches the leak gate ([{first.label}] at line {first.line}"
                   f"{f' and {len(findings) - 1} more' if len(findings) > 1 else ''}); "
                   "remove the content and write again — nothing was written",
    }


def unwritten(refused: DenylistRefused) -> dict:
    """The refusal of a store write whose denylist cannot be applied."""
    return {**refused.err, "message": f"{refused.err['message']} — nothing was written"}


def declared_denylist(root: str) -> dict[str, re.Pattern[str]]:
    """The list the repository at `root` declares; {} for one that declares none, whose sync judges
    nothing again."""
    return denylist_patterns(root) if denylist_declaration(root) else {}


def pending_findings(path: str, text: str, held: set[str],
                     pats: dict[str, re.Pattern[str]]) -> list[Finding]:
    """The hits of `text`, waiting to be sent to `path`, on lines the remote does not hold yet."""
    lines = text.splitlines()
    return [f for f in scan_text(masked_name(path, pats), text, pats)
            if lines[f.line - 1] not in held]


def name_findings(path: str, pats: dict[str, re.Pattern[str]]) -> list[Finding]:
    """The hits of the last segment of `path`, the name a person chose, at line 0."""
    shown = masked_name(path, pats)
    name = path.rsplit("/", 1)[-1]
    return [Finding(shown, 0, label, _printable(_masked(name, pats))[:EXCERPT_CHARS])
            for label, pattern in pats.items() if pattern.search(name)]


def guard_store_name(path: str, root: str | None, refusal: type[Exception]) -> None:
    """Refuse a store path whose name matches the gate, by the patterns a text is judged with.
    The answer carries the name masked."""
    try:
        findings = name_findings(path, patterns(root, require_denylist=False))
    except DenylistRefused as refused:
        raise refusal(unwritten(refused)) from None
    if findings:
        raise refusal({
            "code": "sp-leak", "exit": 2, "findings": [f.as_dict() for f in findings],
            "message": f"the name `{findings[0].excerpt}` matches the leak gate "
                       f"([{findings[0].label}]); choose another name — nothing was written"})


def pending_refusal(findings: list[Finding], specs: list[int], *, loose_artifact: bool = False,
                    loose_note: bool = False, targets: list[str] = (), ref: str = "",
                    listed: str = "") -> dict:
    """The refusal of a store sync whose pending writes match the declared denylist, with what
    takes each kind out: a spec's writes, an artifact of no spec, the notes on a milestone or
    project (`targets`). `listed` is
    what the drop would delete, one line each."""
    first = findings[0]
    spot = f"at line {first.line} of {first.where}" if first.line else \
        f"in the name of {first.where}"
    ways = []
    if specs or targets:
        # One command: a drop of some of them alone is refused again for the rest.
        drop = shell_line(["cq", "specs", "push",
                           *(w for s in (*specs, *targets) for w in ("--drop", str(s)))])
        what = ["every unsent write of the spec, its notes included"] if specs else []
        what += ["every unsent note on the milestone or project"] if targets else []
        ways.append(f"`{drop}` discards {' and '.join(what)}")
    if loose_artifact:
        names = shell_line(["cq", "specs", "artifact", "list"])
        remove = shell_line(["cq", "specs", "artifact", "rm"])
        ways.append(f"`{remove} --name <name>` removes an artifact of no spec (`{names}` names "
                    "it)")
    if loose_note:
        ways.append("no command discards a line of no spec, milestone or project: "
                    "whoever keeps the list narrows the term, or deletes the local ref "
                    f"`{ref}`, which loses EVERY unsent write of this clone")
    return {
        "code": "sp-leak", "exit": 2, "specs": specs,
        "findings": [f.as_dict() for f in findings],
        "message": f"a pending write matches the denylist ([{first.label}] {spot}"
                   f"{f' and {len(findings) - 1} more' if len(findings) > 1 else ''}); "
                   "nothing was sent and every write stays pending — "
                   + "; ".join(["take the term out and write again", *ways])
                   + (f". Save each text before a drop, which deletes:{listed}" if listed else ""),
    }


def guard_store_write(text: str, root: str | None, previous: str | None,
                      refusal: type[Exception]) -> str:
    """The text a store write may land, or `refusal(store_refusal(...))` raised before anything
    is written — `refusal` is the caller's own exception type, so this module needs no backend."""
    try:
        clean, findings = guard_text(text, root, previous)
    except DenylistRefused as refused:
        raise refusal(unwritten(refused)) from None
    if findings:
        raise refusal(store_refusal(findings))
    if clean != text:
        found = Counter()
        for line in text.split("\n"):
            found[line] += _normalized(line, root)[1]
        # The larger count of a line, never the sum: a write retried on a lost swap counts once.
        for line, count in found.items():
            _MASKED[line] = max(_MASKED[line], count)
    return clean


def _patch(root: str, *args: str) -> str:
    """As `_git`, with the line breaks as git wrote them: a carriage return inside a line of content
    is no new row of the patch."""
    done = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if done.returncode:     # text, as every other git failure a caller words
        raise subprocess.CalledProcessError(done.returncode, done.args, stderr=done.stderr.decode(errors="replace"))
    return done.stdout.decode("utf-8", errors="replace")


def _git(root: str, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


# What one scan reads of the files it did not use to read. The hooks' check is abandoned, and judges
# nothing, after a time limit (`git.identity.LEAK_SECONDS`): no file may take it there.
UNREAD_BUDGET = 2 * 1024 * 1024
_WIDE_MARKS = ((b"\xff\xfe\0\0", "utf-32"), (b"\0\0\xfe\xff", "utf-32"),
               (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))


def _is_binary(blob: bytes) -> bool:
    return b"\0" in blob[:8192]


def _wide(blob: bytes) -> str:
    """The codec `blob` opens with the mark of, or ""."""
    return next((codec for mark, codec in _WIDE_MARKS if blob.startswith(mark)), "")


def _unmarked_utf16(blob: bytes) -> str | None:
    """`blob` read as UTF-16 with no mark, when what comes out reads as text."""
    head = blob[:8192]
    codec = "utf-16-le" if head[1::2].count(0) >= head[0::2].count(0) else "utf-16-be"
    start = head.decode(codec, errors="replace")     # most binaries end here, whatever their size
    printable = sum(char != "\ufffd" and (char.isprintable() or char in "\r\n\t")
                    for char in start)
    if printable < len(start) * 0.95:
        return None
    try:
        return blob.decode(codec)
    except UnicodeDecodeError:
        return None


def _texts(blob: bytes) -> list[str]:
    """The readings of a blob that holds a NUL byte or a wide mark; [] for one that is not text.
    With stray NULs, each stands once for a blank and once for nothing, which also reads ASCII
    written as UTF-16 with no mark."""
    if codec := _wide(blob):
        return [blob.decode(codec, errors="replace")]
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        wide = _unmarked_utf16(blob)
        return [] if wide is None else [wide]
    return [text.replace("\0", " "), text.replace("\0", "")]


class _Reader:
    """Judges the content of the files of one scan. A file it does not read is named in `unread`."""

    def __init__(self, pats: dict[str, re.Pattern[str]], unread: list[str] | None):
        self.pats, self.unread, self.left = pats, [] if unread is None else unread, UNREAD_BUDGET

    def skip(self, where: str) -> None:
        self.unread.append(masked_name(where, self.pats))

    def texts(self, where: str, blob: bytes) -> list[str]:
        """The readings of `blob` within the budget; [] and `where` named when there is none."""
        texts = _texts(blob) if len(blob) <= self.left else []
        if texts:
            self.left -= len(blob)
        else:
            self.skip(where)
        return texts

    def shown(self, findings: list[Finding], path: str, prefix: str = "") -> list[Finding]:
        """`findings` of the file `path` located by its masked name: a name can hold a secret."""
        if not findings:
            return []
        where = prefix + masked_name(path, self.pats)
        return [f._replace(where=where) for f in findings]

    def scan(self, path: str, blob: bytes) -> list[Finding]:
        findings: list[Finding] = []
        if not _is_binary(blob):
            findings = scan_text(path, blob.decode("utf-8", errors="replace"), self.pats)
            if not _wide(blob):
                return self.shown(findings, path)
        for text in self.texts(path, blob):
            findings.extend(scan_text(path, text, self.pats))
        return self.shown(list(dict.fromkeys(findings)), path)


def scan_staged(root: str, pats: dict[str, re.Pattern[str]],
                unread: list[str] | None = None) -> list[Finding]:
    """The index version of every staged file and the email that will sign the commit. The files
    not read are added to `unread`."""
    email = subprocess.run(["git", "config", "user.email"], cwd=root, capture_output=True,
                           text=True, encoding="utf-8", errors="replace").stdout
    findings = scan_text("git config user.email", email, pats)
    staged = _git(root, "diff", "--cached", "--raw", "--no-abbrev", "--no-renames",
                  "--diff-filter=ACMRT", "-z").split("\0")
    # A gitlink names a commit: no content to read.
    blobs = [(meta.split()[3], path) for meta, path in zip(staged[::2], staged[1::2])
             if meta.split()[1] != "160000"]
    reader = _Reader(pats, unread)
    for path, blob in _blobs(root, blobs, pats):
        findings.extend(reader.scan(path, blob))
    return findings


def _blobs(root: str, wanted: list[tuple[str, str]],
           pats: dict[str, re.Pattern[str]]) -> Iterator[tuple[str, bytes]]:
    """`(path, content)` of each `(sha, path)`, one at a time from a single git process."""
    if not wanted:
        return
    argv = ["git", "cat-file", "--batch"]
    with subprocess.Popen(argv, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as reader:
        for sha, path in wanted:
            reader.stdin.write(f"{sha}\n".encode())
            reader.stdin.flush()
            header = reader.stdout.readline().split()
            if len(header) != 3:        # `<sha> missing`, or git ended
                raise subprocess.CalledProcessError(
                    128, argv, stderr=f"fatal: cannot read the staged content of {masked_name(path, pats)}")
            yield path, reader.stdout.read(int(header[2]))
            reader.stdout.read(1)       # the newline that ends each object


def _known_commit(root: str, sha: str) -> bool:
    """Whether `sha` is a full object name this clone resolves to a commit."""
    if not _SHA.fullmatch(sha):
        return False
    return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=root,
                          capture_output=True).returncode == 0


class PushInputInvalid(subprocess.CalledProcessError):
    """A `pre-push` stdin field that is not a full object name. A `CalledProcessError`, so every
    verb that already refuses a failed git call refuses it too (exit 2), and the push is blocked
    rather than scanned over a set the field rewrote."""

    def __init__(self, field: str, value: str):
        super().__init__(2, ["pre-push"], stderr=f"pre-push stdin carries a {field} that is not "
                                                 f"a full object name: {value!r}")


def _is_zero(sha: str) -> bool:
    """git's null object name in either object format: 40 zeros (sha1) or 64 (sha256)."""
    return bool(_SHA.fullmatch(sha)) and not sha.strip("0")


def _commits_to_push(root: str, local_sha: str, remote_sha: str,
                     remote: str | None = None) -> list[str]:
    """The commits a push publishes: what the destination's remote-tracking refs and the ref's old
    tip do not have yet, so a merge of an already published base is not judged again. Without the
    destination's name only the old tip is excluded, and a new ref is judged whole: a commit
    already on another remote may still be new to this one. An old tip this clone does not have
    (the remote moved and nothing was fetched) is judged as a new ref, so the cut is never
    narrower than with no old tip at all. A local sha that is not a full object name refuses
    (`PushInputInvalid`): it never reaches `git rev-list` as an option or a revision."""
    if _is_zero(local_sha):
        return []
    if not _SHA.fullmatch(local_sha):
        raise PushInputInvalid("local sha", local_sha)
    if not _is_zero(remote_sha) and _known_commit(root, remote_sha):
        revs = [local_sha, "--not", remote_sha]
        if remote:
            revs.append(f"--remotes={remote}")
    elif remote:
        revs = [local_sha, "--not", f"--remotes={remote}"]
    else:
        revs = [local_sha]
    return _git(root, "rev-list", *revs).split()


def _added_lines(patch: str) -> tuple[str, frozenset[int]]:
    """The `+` rows of a patch, without its `+++ <path>` headers: a header follows `--- `, so an
    added line that itself starts with `++` is still judged. And the numbers of the lines of that
    text where another file begins: a `diff --` row after a line feed, which no content row of a
    patch starts with, whatever other line break it holds."""
    added, starts, previous = [], set(), ""
    for line in patch.split("\n"):
        if line.startswith("diff --"):
            starts.add(len(added) + 1)
        for row in line.splitlines():
            if row.startswith("+") and not (row.startswith("+++ ") and previous.startswith("--- ")):
                added.append(row[1:])
            previous = row
    return "\n".join(added), frozenset(starts)


def _binary_changes(patch: str) -> Iterator[tuple[str, list[str], str]]:
    """`(path, parent blobs, new blob)` of each file a patch shows as binary and does not delete."""
    path, parents, new = "", [], ""
    for row in patch.splitlines():
        if row.startswith("diff --"):
            _, kind, names = row.split(" ", 2)
            path = names if kind != "--git" else names.rpartition(" b/")[2] or names
            path, parents, new = path.strip('"'), [], ""
        elif row.startswith("index "):
            old, _, new = row.split()[1].partition("..")
            parents = old.split(",")
        elif row.startswith("Binary files ") and new and not _is_zero(new):
            yield path, parents, new


def _read_past(wanted: list[tuple[str, str]], new: str, path: str) -> int:
    """Where the blobs after those of the file `path`, whose new blob is `new`, start."""
    position = wanted.index((new, path)) + 1
    while position < len(wanted) and wanted[position][1] == path:
        position += 1
    return position


def _scan_binary(root: str, commit: str, patch: str, reader: _Reader,
                 judged: tuple = ()) -> list[Finding]:
    """The lines a commit adds in the files its patch shows as binary, the changes of `judged`
    aside: those no parent holds."""
    findings: list[Finding] = []
    changes = [change for change in _binary_changes(patch) if change not in judged]
    wanted = [(sha, path) for path, parents, new in changes
              for sha in (new, *parents) if not _is_zero(sha)]
    read = _blobs(root, wanted, reader.pats)     # one git process for the commit, however many files
    for path, parents, new in changes:
        where = f"commit {commit}: {path}"
        try:
            blobs = [next(read)[1] for sha in (new, *parents) if not _is_zero(sha)]
        except (subprocess.CalledProcessError, StopIteration):  # a gitlink, or an object not here
            reader.skip(where)
            read.close()
            wanted = wanted[_read_past(wanted, new, path):]
            read = _blobs(root, wanted, reader.pats)
            continue
        texts = (reader.texts(where, blobs[0]) if _is_binary(blobs[0]) or _wide(blobs[0])
                 else [blobs[0].decode("utf-8", errors="replace")])
        if not texts:
            continue
        held: set[str] = set()
        for old in blobs[1:]:
            if len(old) > UNREAD_BUDGET:      # not decoded: each line of the new one is judged
                continue
            for text in _texts(old) if _is_binary(old) or _wide(old) else [
                    old.decode("utf-8", errors="replace")]:
                held.update(text.splitlines())
        found: list[Finding] = []
        for text in texts:
            added = "\n".join(line for line in text.splitlines() if line not in held)
            found.extend(scan_text(path, added, reader.pats))
        # One per file before the mask: two names can read alike under it.
        findings.extend(reader.shown(list(dict.fromkeys(found)), path, f"commit {commit}: "))
    read.close()
    return findings


# Which textconv filters are declared; git exits 1 for none.
_TEXTCONV_KEYS = ["git", "config", "-z", "--name-only", "--get-regexp", r"^diff\..*\.textconv$"]


def _textconv_commits(root: str, shas: list[str], declared: subprocess.Popen) -> set[str]:
    """The commits of `shas` that change a path a textconv filter converts, by the answer of
    `declared`, a `_TEXTCONV_KEYS` process. In bytes: a path is asked about as git wrote it,
    whatever its encoding."""
    def ask(*args: str, fed: bytes = b"") -> bytes:
        done = subprocess.run(["git", *args], cwd=root, input=fed, capture_output=True)
        if done.returncode:     # text, as every other git failure a caller words
            raise subprocess.CalledProcessError(done.returncode, done.args,
                                                stderr=done.stderr.decode(errors="replace"))
        return done.stdout

    keys, error = declared.communicate()
    if declared.returncode not in (0, 1):
        raise subprocess.CalledProcessError(declared.returncode, _TEXTCONV_KEYS,
                                            stderr=error.decode(errors="replace"))
    if not keys or not shas:
        return set()
    drivers = {key[len(b"diff."):-len(b".textconv")] for key in keys.split(b"\0") if key}
    if b"default" in drivers:           # it converts a path with no `diff` attribute
        drivers.add(b"unspecified")
    log = ask("-c", "log.diffMerges=separate", "log", "--no-walk", "--stdin", "-m", "--root",
              "--no-renames", "--name-only", "-z", "--format=%x00%x00%H", fed="\n".join(shas).encode())
    changed: dict[str, set[bytes]] = {}
    # A name is never empty and holds no NUL, so two NULs in a row are only the start of a header.
    for part in log.split(b"\0\0")[1:]:
        sha, _, names = part.lstrip(b"\0").partition(b"\0")
        changed.setdefault(sha.decode(), set()).update(
            name for name in names.removeprefix(b"\n").split(b"\0") if name)
    paths = set().union(*changed.values())
    if not paths:
        return set()
    told = ask("check-attr", "-z", "--stdin", "diff", fed=b"\0".join(paths) + b"\0").split(b"\0")
    converted = {path for path, value in zip(told[::3], told[2::3]) if value in drivers}
    return {sha for sha, names in changed.items() if names & converted}


def scan_push(root: str, hook_input: str, pats: dict[str, re.Pattern[str]],
              remote: str | None = None, unread: list[str] | None = None) -> list[Finding]:
    """Emails, messages and added lines of every commit named by `pre-push`'s stdin lines
    (`<local ref> <local sha> <remote ref> <remote sha>`); `remote` is the destination's name,
    the hook's first argument."""
    findings: list[Finding] = []
    reader = _Reader(pats, unread)
    show = ("-c", "core.quotePath=false", "show", "--format=", "--unified=0", "--no-color",
            "--full-index", "--src-prefix=a/", "--dst-prefix=b/")
    binaries: dict[str, tuple] = {}
    # Asked while the commits are listed, so a push waits for no process of its own.
    with subprocess.Popen(_TEXTCONV_KEYS, cwd=root, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as declared:
        shas = list(dict.fromkeys(
            sha for fields in map(str.split, hook_input.splitlines()) if len(fields) == 4
            for sha in _commits_to_push(root, fields[1], fields[3], remote)))
        for sha in shas:
            header = _git(root, "show", "-s", "--format=%ae%n%ce%n%B", sha)
            findings.extend(scan_text(f"commit {sha[:12]} (header)", header, pats))
            patch = _patch(root, *show, sha)
            added, starts = _added_lines(patch)
            findings.extend(scan_text(f"commit {sha[:12]} (diff)", added, pats, starts))
            findings.extend(_scan_binary(root, sha[:12], patch, reader))
            if "\nBinary files " in patch:
                binaries[sha] = tuple(_binary_changes(patch))
        # The bytes a filter replaced are read only for a push nothing above refuses: reading them
        # can take long enough to leave a push unjudged, or fail.
        if findings:
            return findings
        converting = _textconv_commits(root, shas, declared)
    # A budget of their own: they take none from what is judged without them.
    replaced = _Reader(pats, reader.unread)
    for sha in shas:
        if sha in converting:
            raw = _patch(root, *show, "--no-textconv", sha)
            added, starts = _added_lines(raw)
            findings.extend(scan_text(f"commit {sha[:12]} (diff)", added, pats, starts))
            findings.extend(_scan_binary(root, sha[:12], raw, replaced, binaries.get(sha, ())))
    return findings


def scan_all(root: str, pats: dict[str, re.Pattern[str]],
             unread: list[str] | None = None) -> list[Finding]:
    """Every tracked file as it is in the working tree."""
    findings: list[Finding] = []
    reader = _Reader(pats, unread)
    for path in _git(root, "ls-files", "-z").split("\0"):
        file = Path(root, path)
        if not path or not file.is_file():
            if path and file.is_symlink():      # to a directory, or to nothing
                reader.skip(path)
            continue
        findings.extend(reader.scan(path, file.read_bytes()))
    return findings
