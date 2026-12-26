"""Ask each ecosystem's own source which versions exist and which are vulnerable.

A request carries package names and versions, nothing else of the repository: npm runs over a
throwaway lock rebuilt from them, and OSV gets them one by one. Nothing in the target is written.
What a source could not answer comes back as a reason, never as an empty answer.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

from quenching.common.ecosystems import action_uses, is_sha, read_json, read_toml
from quenching.common.git import run_network
from quenching.common.remote import without_credentials
from quenching.specs.selective import SEVERITIES

OSV = "https://api.osv.dev/v1"
PYPI = "https://pypi.org/"
TIMEOUT_S = 120
OSV_BATCH = 1000
PARALLEL = 8
UNKNOWN = "unknown"

_PYPI_NAME = re.compile(r"[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?", re.ASCII)
_NPM_NAME = re.compile(r"(?:@[a-z0-9~][\w.~-]*/)?[a-z0-9~_][\w.~-]*", re.ASCII | re.IGNORECASE)


class Unanswered(Exception):
    """A source that gave no answer; the text is the reason shown to the person."""


@dataclass
class Answer:
    updates: list[dict[str, Any]] = field(default_factory=list)
    vulnerabilities: list[dict[str, Any]] = field(default_factory=list)
    not_compared: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def add(self, other: "Answer") -> None:
        for name in vars(self):
            getattr(self, name).extend(getattr(other, name))


# --- versions -----------------------------------------------------------------------------------

_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)([^!]*)", re.ASCII)
_PRERELEASE = re.compile(r"-|[._]?(?:a|b|c|rc|alpha|beta|pre|preview|dev)[.\d]*(?![a-z])", re.IGNORECASE)
_VERSION_TAG = re.compile(r"v?\d+(?:\.\d+)*", re.ASCII)
Key = tuple[tuple[int, ...], bool, int]


def version_key(text: str) -> Key | None:
    """`(numbers, is stable, post release)`, ordered as versions are; None when it is not one."""
    match = _VERSION.fullmatch(text.strip())
    if not match:
        return None
    numbers = [int(part) for part in match.group(1).split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    post = re.match(r"\.?post(\d+)", match.group(2))
    return tuple(numbers), not _PRERELEASE.match(match.group(2)), int(post.group(1)) if post else 0


def level(current: Key, target: Key) -> str:
    """How far apart two versions are; a part one of them omits is a zero."""
    parts = [(*key[0], 0, 0)[:2] for key in (current, target)]
    return ("major" if parts[0][0] != parts[1][0] else
            "minor" if parts[0][1] != parts[1][1] else "patch")


def proposals(current: str, published: Iterable[str]) -> list[dict[str, str]]:
    """The newest stable version within the current major, and the newest beyond it."""
    now = version_key(current)
    if now is None:
        raise Unanswered(f"version `{current}` cannot be compared")
    newer = sorted((key, text) for text in set(published)
                   if (key := version_key(text)) and key[1] and key > now)
    rows = []
    for beyond in (False, True):
        found = [(key, text) for key, text in newer if (level(now, key) == "major") is beyond]
        if found:
            key, text = found[-1]
            rows.append({"current": current, "target": text, "level": level(now, key)})
    return rows


# --- processes and requests ---------------------------------------------------------------------

def run(argv: list[str], cwd: str, *, stdin: str = "",
        env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Exit, stdout and stderr of one tool; `Unanswered` when it is missing or never returns."""
    program = shutil.which(argv[0])
    if program is None:
        raise Unanswered(f"`{argv[0]}` is not installed")
    try:
        done = run_network([program, *argv[1:]], timeout=TIMEOUT_S, input=stdin.encode("utf-8"),
                           cwd=cwd, env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise Unanswered(f"`{' '.join(argv[:2])}` gave no answer in {TIMEOUT_S} s") from None
    except OSError as failed:
        raise Unanswered(f"`{argv[0]}` could not run: {failed}") from None
    return (done.returncode, done.stdout.decode("utf-8", "replace"),
            done.stderr.decode("utf-8", "replace"))


def _said(text: str) -> str:
    """A tool's own words on one line, without credentials."""
    return " ".join(without_credentials(text).split())[:240] or "no message"


def _json(text: str, source: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        raise Unanswered(f"{source} answered something that is not JSON") from None


def request(path: str, body: dict | None = None) -> Any:
    """One OSV call."""
    asked = urllib.request.Request(
        OSV + path, data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(asked, timeout=TIMEOUT_S) as answer:
            text = answer.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as failed:
        raise Unanswered(f"OSV did not answer: {failed}") from None
    return _json(text, "OSV")


def _each(items: Iterable[Any], ask: Callable[[Any], Any], reasons: list[str]) -> list[Any]:
    """`ask` over every item, a few at a time; one that is unanswered leaves its reason."""
    def guarded(item):
        try:
            return ask(item), None
        except Unanswered as failed:
            return None, str(failed)
    with ThreadPoolExecutor(PARALLEL) as pool:
        answers = list(pool.map(guarded, items))
    reasons += [reason for _value, reason in answers if reason is not None]
    return [value for value, reason in answers if reason is None]


# --- OSV ----------------------------------------------------------------------------------------

def _package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _reach(record: dict, ecosystem: str, name: str, version: str) -> tuple[bool, str | None]:
    """Whether the record's own ranges hold `version`, and the version that fixes it."""
    now, hit = version_key(version), False
    for item in record.get("affected") or []:
        package = item.get("package") or {}
        if (package.get("ecosystem") != ecosystem
                or _package_name(str(package.get("name"))) != _package_name(name)):
            continue
        hit = hit or bool({version, version.removeprefix("v")} & set(item.get("versions") or []))
        for span in item.get("ranges") or []:
            if span.get("type") == "GIT":
                continue
            since = None
            for event in span.get("events") or []:
                (kind, text), = list(event.items())[:1]
                bound = version_key(str(text))
                if kind == "introduced":
                    since = bound
                elif since is not None and now is not None and bound is not None and since <= now:
                    if kind == "fixed" and now < bound:
                        return True, str(text)
                    if kind == "last_affected" and now <= bound:
                        hit = True
                    since = None
            hit = hit or (since is not None and now is not None and since <= now)
    return hit, None


def _severity(said: object) -> str:
    text = str(said or UNKNOWN).lower()
    text = {"medium": "moderate"}.get(text, text)
    return text if text in SEVERITIES else UNKNOWN


def _osv_severity(record: dict) -> str:
    return _severity((record.get("database_specific") or {}).get("severity"))


def _osv_rows(name: str, version: str, records: list[dict], ecosystem: str) -> list[dict]:
    """One row per vulnerability: the databases OSV gathers name the same one by alias."""
    rows: list[dict] = []
    for record in sorted(records, key=lambda item: (not item["id"].startswith("GHSA-"), item["id"])):
        fixed = _reach(record, ecosystem, name, version)[1]
        names = {record["id"], *(record.get("aliases") or [])}
        same = next((row for row in rows if names & {row["id"], *row["aliases"]}), None)
        if same is None:
            rows.append({"id": record["id"], "name": name, "current": version,
                         "severity": _osv_severity(record), "fixedIn": fixed,
                         "aliases": sorted(names - {record["id"]}),
                         "url": f"https://osv.dev/vulnerability/{record['id']}"})
            continue
        same["aliases"] = sorted({*same["aliases"], *names} - {same["id"]})
        same["fixedIn"] = same["fixedIn"] or fixed
        if same["severity"] == UNKNOWN:
            same["severity"] = _osv_severity(record)
    return rows


def osv_records(queries: list[dict]) -> list[list[dict]]:
    """The full records of each query, in order. Any call that fails leaves them all unanswered."""
    found: list[list[str]] = [[] for _ in queries]
    pending = [(position, query) for position, query in enumerate(queries)]
    while pending:
        batch, pending = pending[:OSV_BATCH], pending[OSV_BATCH:]
        results = request("/querybatch", {"queries": [query for _, query in batch]}).get("results")
        if not isinstance(results, list) or len(results) != len(batch):
            raise Unanswered("OSV answered fewer packages than it was asked about")
        for (position, query), result in zip(batch, results):
            found[position] += [item["id"] for item in (result or {}).get("vulns") or []]
            if (result or {}).get("next_page_token"):
                pending.append((position, {**query, "page_token": result["next_page_token"]}))
    reasons: list[str] = []
    wanted = sorted({name for names in found for name in names})
    records = {item["id"]: item for item in
               _each(wanted, lambda name: request(f"/vulns/{quote(name, safe='')}"), reasons)}
    if reasons:
        raise Unanswered(reasons[0])
    return [[records[name] for name in names
             if name in records and not records[name].get("withdrawn")] for names in found]


# --- uv -----------------------------------------------------------------------------------------

_PIN = re.compile(r"^([\w.-]+)==([^\s;]+)", re.MULTILINE | re.ASCII)


def _uv_newest(folder: str, python: str | None, cutoff: str, wanted: list[str]) -> dict[str, str]:
    """The newest version uv resolves for each requirement, by name, published before `cutoff`.

    `--no-build` keeps a read from running a package's build; `--no-deps` keeps the packages from
    constraining each other."""
    code, out, err = run(
        ["uv", "pip", "compile", "-", "--no-deps", "--no-build", "--universal", "--no-header",
         "--no-annotate", "--color", "never", "--exclude-newer", cutoff,
         *(["--python-version", python] if python else [])],
        folder, stdin="\n".join(wanted) + "\n", env={"UV_PYTHON_DOWNLOADS": "never"})
    if code != 0:
        raise Unanswered(f"uv: {_said(err)}")
    if "upload date" in err:
        raise Unanswered("the Python registry gives no publish dates, so the wait cannot be kept")
    newest: dict[str, str] = {}
    for name, version in _PIN.findall(out):
        held = newest.get(name)
        if held is None or (version_key(version) or ()) > (version_key(held) or ()):
            newest[name] = version
    return newest


def _uv_versions(folder: str, python: str | None, cutoff: str, wanted: dict[str, str],
                 reasons: list[str]) -> dict[str, str]:
    """`_uv_newest` in one call, or package by package when one of them spoils it."""
    if not wanted:
        return {}
    try:
        newest = _uv_newest(folder, python, cutoff, list(wanted.values()))
    except Unanswered:
        newest = {}
        for part in _each(wanted.values(),
                          lambda line: _uv_newest(folder, python, cutoff, [line]), reasons):
            newest.update(part)
        return newest
    reasons += [f"uv named no version of {name}" for name in wanted if name not in newest]
    return newest


def uv_answer(root: Path, lock: str, cutoff: str) -> Answer:
    answer = Answer()
    data = read_toml(root / lock)
    packages = [item for item in data.get("package") or [] if isinstance(item, dict)]
    if not packages:
        answer.reasons.append(f"{lock} could not be read")
        return answer
    versions: dict[str, list[str]] = {}
    direct: set[str] = set()
    public: list[tuple[str, str]] = []
    elsewhere: set[str] = set()
    for item in packages:
        name, version, source = item.get("name", ""), item.get("version"), item.get("source") or {}
        if "virtual" in source or "editable" in source:
            groups = [item.get("dependencies") or []]
            for key in ("optional-dependencies", "dev-dependencies"):
                groups += (item.get(key) or {}).values()
            direct |= {dep["name"] for group in groups for dep in group}
        elif "registry" not in source or not version or not _PYPI_NAME.fullmatch(name):
            answer.not_compared.append(f"{lock}: {name} (no registry version)")
        else:
            versions.setdefault(name, []).append(version)
            if str(source["registry"]).startswith(PYPI):
                public.append((name, version))
            else:
                elsewhere.add(name)
    if elsewhere:
        answer.reasons.append(f"{len(elsewhere)} package(s) of a registry other than PyPI were not "
                              f"sent to OSV: {', '.join(sorted(elsewhere)[:5])}")

    current = {name: max(versions[name], key=lambda text: version_key(text) or ((), False, 0))
               for name in sorted(direct & set(versions))}
    python = re.search(r"\d+\.\d+", str(data.get("requires-python") or ""))
    ask = (str((root / lock).parent), python.group() if python else None, cutoff)
    newest = _uv_versions(*ask, {name: name for name in current}, answer.reasons)
    beyond = {}
    for name, version in newest.items():
        now, target = version_key(current.get(name, "")), version_key(version)
        if now and target and target > now and level(now, target) == "major":
            beyond[name] = f"{name}<{(now[0] or (0,))[0] + 1}"
    within = _uv_versions(*ask, beyond, answer.reasons)
    for name, version in current.items():
        try:
            rows = proposals(version, [found[name] for found in (newest, within) if name in found])
        except Unanswered as failed:
            answer.reasons.append(f"{name}: {failed}")
            continue
        answer.updates += [{"name": name, **row, "path": lock} for row in rows]

    try:
        records = osv_records([{"package": {"name": name, "ecosystem": "PyPI"}, "version": version}
                               for name, version in public])
    except Unanswered as failed:
        answer.reasons.append(str(failed))
    else:
        for (name, version), found in zip(public, records):
            answer.vulnerabilities += [{**row, "path": lock}
                                       for row in _osv_rows(name, version, found, "PyPI")]
    return answer


# --- npm ----------------------------------------------------------------------------------------

_COMPARATOR = re.compile(r"(>=|<=|>|<|=)?\s*(v?\d[\w.+-]*)", re.ASCII)
_NPM_ENV = {"npm_config_update_notifier": "false", "npm_config_fund": "false"}


def npm_range(version: str, spec: str) -> tuple[bool, str | None]:
    """Whether an advisory's range holds `version`, and the version that ends it. A range this
    does not read holds every version: a warning too many, never one too few."""
    now = version_key(version)
    for part in spec.split("||"):
        rules = _COMPARATOR.findall(part)
        if now is None or not rules or _COMPARATOR.sub("", part).strip(" ,"):
            return True, None
        fixed, holds = None, True
        for operator, text in rules:
            bound = version_key(text)
            if bound is None:
                return True, None
            holds = holds and {">=": now >= bound, "<=": now <= bound, ">": now > bound,
                               "<": now < bound}.get(operator, now == bound)
            if operator == "<":
                fixed = text
        if holds:
            return True, fixed
    return False, None


def _audit_lock(locked: dict[str, set[str]]) -> dict:
    """A lock with these names and versions and nothing else; a second version of a name nests."""
    places: dict[str, dict] = {"": {}}
    for name, versions in locked.items():
        for depth, version in enumerate(sorted(versions)):
            holder = f"node_modules/cq-nested-{depth}/" if depth else ""
            if depth:
                places.setdefault(holder.rstrip("/"), {})
            places[f"{holder}node_modules/{name}"] = {"version": version}
    return {"lockfileVersion": 3, "requires": True, "packages": places}


def _npm_audit(folder: str, locked: dict[str, set[str]]) -> list[dict]:
    _code, out, err = run(["npm", "audit", "--package-lock-only", "--json"], folder, env=_NPM_ENV)
    report = _json(out, "npm audit") if out.strip() else {}
    if not isinstance(report, dict) or not isinstance(report.get("vulnerabilities"), dict):
        said = report.get("message") if isinstance(report, dict) else None
        raise Unanswered(f"npm audit: {_said(str(said or err))}")
    rows: dict[tuple[str, str, str], dict] = {}
    for name, item in report["vulnerabilities"].items():
        for advisory in item.get("via") or []:
            if not isinstance(advisory, dict):   # reached through another package's own row
                continue
            url = str(advisory.get("url") or "")
            code = url.rpartition("/")[2] or str(advisory.get("source"))
            for version in sorted(locked.get(name, ())):
                holds, fixed = npm_range(version, str(advisory.get("range") or ""))
                if holds:
                    rows.setdefault((name, version, code), {
                        "id": code, "name": name, "current": version, "fixedIn": fixed,
                        "severity": _severity(advisory.get("severity")), "aliases": [],
                        "url": url})
    return list(rows.values())


def _npm_updates(folder: str, name: str, versions: set[str], cutoff: str) -> list[dict]:
    code, out, err = run(["npm", "view", name, "versions", "time", "dist-tags", "--json"], folder,
                         env=_NPM_ENV)
    if code != 0:
        raise Unanswered(f"npm view {name}: {_said(err)}")
    said = _json(out, "npm view")
    if not isinstance(said, dict) or not isinstance(said.get("time"), dict):
        raise Unanswered(f"the npm registry gives no publish dates for {name}")
    known = said.get("versions") or []
    latest = version_key(str((said.get("dist-tags") or {}).get("latest") or ""))
    # Past `latest` the maintainers publish what they do not recommend yet.
    offered = [text for text in ([known] if isinstance(known, str) else known)
               if (key := version_key(text)) and (latest is None or key <= latest)]
    aged = [text for text in offered if str(said["time"].get(text, "~")) <= cutoff]
    return [{"name": name, **row} for version in sorted(versions)
            for row in proposals(version, aged)]


def npm_answer(root: Path, lock: str, cutoff: str) -> Answer:
    answer = Answer()
    packages = read_json(root / lock).get("packages")
    if not isinstance(packages, dict) or not packages:
        answer.reasons.append(f"{lock} has no `packages`: npm 7 or later writes them")
        return answer
    locked: dict[str, set[str]] = {}
    at: dict[str, tuple[str, str]] = {}
    for place, item in packages.items():
        if "node_modules/" not in place or item.get("link"):
            continue
        name = str(item.get("name") or place.rpartition("node_modules/")[2])
        version, resolved = item.get("version"), str(item.get("resolved") or "https://")
        if not version or not resolved.startswith("http") or not _NPM_NAME.fullmatch(name):
            answer.not_compared.append(f"{lock}: {name} (no registry version)")
            continue
        at[place] = (name, str(version))
        locked.setdefault(name, set()).add(str(version))
    direct: dict[str, set[str]] = {}
    for place, item in packages.items():
        if "node_modules/" in place:
            continue
        for group in ("dependencies", "devDependencies", "optionalDependencies"):
            for name in item.get(group) or {}:
                found = (at.get(f"{place}/node_modules/{name}" if place else "")
                         or at.get(f"node_modules/{name}"))
                if found:
                    direct.setdefault(found[0], set()).add(found[1])
    if not locked:
        return answer

    with tempfile.TemporaryDirectory(prefix="cq-outdated-") as folder:
        Path(folder, "package.json").write_text("{}\n", encoding="utf-8")
        Path(folder, "package-lock.json").write_text(json.dumps(_audit_lock(locked)),
                                                     encoding="utf-8")
        settings = (root / lock).parent / ".npmrc"   # the target's registry
        if settings.is_file():
            shutil.copyfile(settings, Path(folder, ".npmrc"))
        try:
            answer.vulnerabilities += _npm_audit(folder, locked)
        except Unanswered as failed:
            answer.reasons.append(str(failed))
        for rows in _each(sorted(direct), lambda name: _npm_updates(folder, name, direct[name], cutoff),
                          answer.reasons):
            answer.updates += rows
    for row in (*answer.updates, *answer.vulnerabilities):
        row["path"] = lock
    return answer


# --- GitHub Actions -----------------------------------------------------------------------------

def _action_tags(slug: str, cwd: str) -> dict[str, str]:
    """Each version tag and the commit it names."""
    code, out, err = run(["git", "ls-remote", "--tags", f"https://github.com/{slug}"], cwd,
                         env={"GIT_TERMINAL_PROMPT": "0"})
    if code != 0:
        raise Unanswered(f"{slug}: {_said(err)}")
    tags: dict[str, str] = {}
    for line in out.splitlines():
        sha, _, ref = line.partition("\t")
        name = ref.removeprefix("refs/tags/")
        peeled = name.endswith("^{}")   # an annotated tag's commit, listed after the tag itself
        name = name.removesuffix("^{}")
        if _VERSION_TAG.fullmatch(name) and (peeled or name not in tags):
            tags[name] = sha
    return tags


def _pinned_version(slug: str, sha: str, tags: dict[str, str]) -> str:
    """The most specific version tag on the commit: `v4.2.1` rather than the moving `v4`."""
    named = [name for name, commit in tags.items() if commit == sha]
    if not named:
        raise Unanswered(f"{slug}@{sha[:12]} carries no version tag")
    return max(named, key=lambda name: (name.count("."), version_key(name)))


def _action_releases(slug: str, cwd: str) -> list[dict]:
    code, out, err = run(["gh", "api", "--hostname", "github.com",
                          f"repos/{slug}/releases?per_page=100"], cwd)
    if code != 0:
        raise Unanswered(f"{slug} releases: {_said(err)}")
    said = _json(out, "GitHub")
    return [item for item in said if isinstance(item, dict)] if isinstance(said, list) else []


def _action(slug: str, shas: set[str], cwd: str, cutoff: str) -> tuple[str, list[str], Answer]:
    """The action's own spelling of its name, the pinned versions and the updates."""
    answer = Answer()
    tags = _action_tags(slug, cwd)
    pinned = {}
    for sha in sorted(shas):
        try:
            pinned[sha] = _pinned_version(slug, sha, tags)
        except Unanswered as failed:
            answer.reasons.append(str(failed))
    try:
        releases = _action_releases(slug, cwd)
    except Unanswered as failed:
        answer.reasons.append(str(failed))
        return slug, list(pinned.values()), answer
    named = re.match(r"https://github\.com/([^/]+/[^/]+)/",
                     str(releases[0].get("html_url")) if releases else "")
    published = {item.get("tag_name") for item in releases}
    aged = [item["tag_name"] for item in releases
            if item.get("tag_name") in tags and not item.get("draft") and not item.get("prerelease")
            and str(item.get("published_at") or "~") <= cutoff]
    for sha, version in pinned.items():
        now = version_key(version)
        newer = [name for name in tags if "." in name and version_key(name) > now]
        if newer and not published & set(newer):
            answer.reasons.append(f"{slug} has tags after {version} and no dated release for them")
        answer.updates += [{"name": slug, **row, "currentSha": sha, "targetSha": tags[row["target"]]}
                           for row in proposals(version, aged)]
    return named.group(1) if named else slug, list(pinned.values()), answer


def actions_answer(root: Path, workflows: list[str], cutoff: str) -> Answer:
    answer = Answer()
    pins: dict[str, set[str]] = {}
    for path in workflows:
        for slug, ref in action_uses(root, path):
            if is_sha(ref):
                pins.setdefault(slug, set()).add(ref)
    found = _each(sorted(pins), lambda slug: _action(slug, pins[slug], str(root), cutoff),
                  answer.reasons)
    for _name, _versions, part in found:
        answer.add(part)
    try:
        # Asked by name alone: OSV matches no version of an action, so the ranges are read here.
        records = osv_records([{"package": {"name": name, "ecosystem": "GitHub Actions"}}
                               for name, _versions, _part in found])
    except Unanswered as failed:
        answer.reasons.append(str(failed))
        return answer
    for (name, versions, _part), known in zip(found, records):
        for version in versions:
            reached = [item for item in known if _reach(item, "GitHub Actions", name, version)[0]]
            answer.vulnerabilities += _osv_rows(name, version, reached, "GitHub Actions")
    return answer
