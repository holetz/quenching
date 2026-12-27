"""What a pattern found in conversations may carry before it can become a public finding (spec 3126).

The explorer read what a person wrote, so its answer is data and may hold their words. `judge` takes
the closed fields alone and refuses, never cleans: a refusal names the rule and the pattern's number,
not the text. It cannot see a paraphrase, a customer's name nobody registered, a quote under six words
or a secret made of letters, so the person reads each text before it is registered."""
from __future__ import annotations

import getpass
import hashlib
import ipaddress
import os
import re
import socket
import unicodedata
from pathlib import Path
from typing import NamedTuple

from quenching.common.git import _git
from quenching.common.leak_patterns import scan_generic

KINDS = ("correction", "reopened", "pending", "improvised")
SEVERITIES = ("medium", "low")
FIELDS = frozenset(("kind", "turns", "title", "effect", "recommendation", "severity", "theme"))
LIMITS = {"title": 120, "effect": 400, "recommendation": 400}
# The rules a refusal names, in the order they are tried.
RULES = ("limit", "fields", "kind", "turns", "severity", "blank", "line", "same-text", "theme", "leak",
         "e-mail", "address", "path", "digits", "quotation", "batch-secret", "batch-words", "name",
         "same-key")
MAX_PATTERNS = 10
RUN_WORDS = 6
SECRET_CHARS = 8

# Never names, or an author would refuse every text that holds one: the particles, the products an
# agent signs with, and the local part of an address nobody answers.
_PARTICLES = frozenset("da das de do dos del della den der van von las los".split())
_PRODUCTS = frozenset("claude anthropic codex openai copilot opencode github quenching".split())
_NO_REPLY = frozenset(("noreply", "reply"))
# An account or a host with an ordinary word for a name.
_ORDINARY = frozenset("dev user root admin test build node runner ubuntu localhost desktop laptop".split())

_THEME = re.compile(r"[^\W_][\w-]{0,39}")
_QUOTED = re.compile(r"[\"“”„«»‹›「」][^\"“”„«»‹›「」]*\w[^\"“”„«»‹›「」]*[\"“”„«»‹›「」]"
                     r"|(?<!\w)['‘’‚][^'‘’]*\w.*?['’](?!\w)")
_COMMAND = re.compile(r"(?<![\w/])/quenching-[a-z]+(?![\w/-])")
_PATH = re.compile(r"(?<!\w)/[\w.~/-]|~[\w.-]*[/\\]|(?<![^\W_])[A-Za-z]:[\\/]|\\\\[^\s\\]"
                   r"|\$\{?\w+\}?[/\\]|%\w+%")
_IP = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)")
_COLONS = re.compile(r"(?<![\w:])[0-9A-Fa-f]*:[0-9A-Fa-f:]*:[0-9A-Fa-f.]*(?![\w:])")
_HOST = re.compile(r"://(?:[^\s/@]*@)?([^\s/:?#\\\[\]\"'`<>(){},;]+)")
_DIGITS = re.compile(r"\d(?:[\s.\-/()+_\u2010-\u2015\u2212]*\d){5,}")


class Judged(NamedTuple):
    accepted: list[dict]
    refused: list[dict]


def fold(text: str) -> str:
    """Without case and accents, as names and quotes are compared."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def visible(text: str) -> str:
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", fold(text))


# --- the names the machine knows ----------------------------------------------------------------- #

def _parts(name: str, never: frozenset = frozenset()) -> set[str]:
    return {part for part in words(name) if len(part) >= 3 and not part.isdigit()} \
        - _PARTICLES - _PRODUCTS - never


def known_names(cwd: Path) -> frozenset:
    """Each part of the git authors, the declared people, the account and the host. An address counts
    by what comes before its `@`: a person's private GitHub address is a `noreply` one too."""
    from quenching.specs.config import load_config
    root = os.fspath(cwd)
    people = [tuple(line.split("\0")) for line in set(
        _git(root, "log", "--all", "--format=%an%x00%ae").splitlines()) if "\0" in line]
    people.append((_git(root, "config", "user.name").strip(), _git(root, "config", "user.email").strip()))
    for person in load_config(root)["people"]:
        people += [(said, "") for said in (person["id"], person.get("name") or "",
                                           *person["handles"].values())]
    names: set[str] = set()
    for name, address in people:
        if not name.strip().endswith("[bot]"):
            names |= _parts(name) | _parts(address.partition("@")[0], _NO_REPLY | _ORDINARY)
    try:
        account = getpass.getuser()
    except (KeyError, OSError, ImportError):      # a user id with no entry
        account = ""
    return frozenset(names | _parts(account, _ORDINARY) | _parts(socket.gethostname(), _ORDINARY))


# --- what the batch holds ------------------------------------------------------------------------ #

class Said(NamedTuple):
    """What of the conversations a pattern is compared with."""
    runs: frozenset
    secrets: frozenset
    hosts: frozenset


def _runs(text: str) -> set[tuple]:
    said = words(text)
    return {tuple(said[i:i + RUN_WORDS]) for i in range(len(said) - RUN_WORDS + 1)}


def _tokens(text: str) -> set[str]:
    """The words of eight characters or more that mix letters and digits, whole and by part."""
    found = {chunk.strip(".,;:!?()[]{}<>\"'`*_") for chunk in text.casefold().split()}
    return {word for word in found | set(re.findall(r"\w+", text.casefold()))
            if len(word) >= SECRET_CHARS and re.search(r"\d", word) and re.search(r"[^\W\d_]", word)}


def said_in(texts: list[str]) -> Said:
    return Said(frozenset(run for text in texts for run in _runs(text)),
                frozenset(token for text in texts for token in _tokens(text)),
                frozenset(host.casefold().strip(".") for text in texts for host in _HOST.findall(text)))


# --- the rules ------------------------------------------------------------------------------------ #

def _is_address(text: str, hosts: frozenset) -> bool:
    if "://" in text or _IP.search(text):
        return True
    for found in _COLONS.findall(text):
        try:
            ipaddress.IPv6Address(found.rstrip("."))
            return len(found) > 2      # `::` alone is punctuation
        except ValueError:
            continue
    low = text.casefold()
    return any(re.search(rf"(?<![\w-]){re.escape(host)}(?![\w-])", low) for host in hosts if host)


def _text_rule(text: str, said: Said, names: frozenset) -> str | None:
    """The first rule this text breaks, or None."""
    from quenching.specs.parse.fields import has_email
    shown = visible(text)
    if scan_generic(text) or scan_generic(shown):
        return "leak"
    if has_email(text) or has_email(shown):
        return "e-mail"
    if _is_address(shown, said.hosts):
        return "address"
    if _PATH.search(_COMMAND.sub("", shown)):
        return "path"
    if _DIGITS.search(shown):
        return "digits"
    if _QUOTED.search(shown):
        return "quotation"
    if _tokens(shown) & said.secrets:
        return "batch-secret"
    if _runs(shown) & said.runs:
        return "batch-words"
    if names & set(words(shown)):
        return "name"
    return None


def _shape_rule(pattern, turns: dict) -> str | None:
    from quenching.specs.findings import blank, norm
    if not isinstance(pattern, dict) or set(pattern) != FIELDS:
        return "fields"
    if pattern["kind"] not in KINDS:
        return "kind"
    cited = pattern["turns"]
    if not isinstance(cited, list) or not all(isinstance(t, str) and t in turns for t in cited) \
            or len(set(cited)) < 2:
        return "turns"
    if pattern["severity"] not in SEVERITIES:
        return "severity"
    texts = [pattern[name] for name in LIMITS]
    for text, limit in zip(texts, LIMITS.values()):
        if not isinstance(text, str) or blank(visible(text)):
            return "blank"
        if len(text) > limit or any(unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") for c in text):
            return "line"
    if len({norm(visible(text)) for text in texts}) < len(texts):
        return "same-text"
    if not isinstance(pattern["theme"], str) or not _THEME.fullmatch(visible(pattern["theme"])):
        return "theme"
    return None


def key_of(kind: str, theme: str, cited: list[dict]) -> str:
    """`session:` and 16 hex of the kind, the theme and the cited turns, as session and time."""
    whole = "\n".join([kind, fold(theme), *sorted(f"{turn['sessions'][0]} {turn['at']}" for turn in cited)])
    return "session:" + hashlib.sha256(whole.encode("utf-8")).hexdigest()[:16]


def judge(patterns: list, turns: dict, said: Said, names: frozenset) -> Judged:
    """Each pattern accepted with its key, or refused by the first rule it breaks. `turns` maps the
    ids of the batch to `{sessions, at}`."""
    accepted, refused, keys = [], [], set()
    for number, pattern in enumerate(patterns, 1):
        rule = "limit" if number > MAX_PATTERNS else _shape_rule(pattern, turns)
        key = None
        if rule is None:
            rule = next(filter(None, (_text_rule(pattern[name], said, names)
                                      for name in (*LIMITS, "theme"))), None)
        if rule is None:
            key = key_of(pattern["kind"], visible(pattern["theme"]), [turns[t] for t in set(pattern["turns"])])
            rule = "same-key" if key in keys else None
        if rule is None:
            keys.add(key)
            accepted.append({"number": number, "key": key, "kind": pattern["kind"],
                             "severity": pattern["severity"], "turns": sorted(set(pattern["turns"])),
                             "theme": visible(pattern["theme"]),
                             "reported": {name: visible(pattern[name]).strip() for name in LIMITS}})
            continue
        held = pattern if isinstance(pattern, dict) else {}
        cited = held.get("turns") if isinstance(held.get("turns"), list) else []
        refused.append({"number": number, "rule": rule,
                        "kind": held.get("kind") if held.get("kind") in KINDS else None,
                        "turns": sorted({t for t in cited if isinstance(t, str) and t in turns})})
    return Judged(accepted, refused)
