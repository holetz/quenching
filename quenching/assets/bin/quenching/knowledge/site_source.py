"""Materialize the bounded source tree that Zensical is allowed to read.

The OKF bundle is a knowledge store, not automatically a public documentation site. Zensical
0.0.57 builds every Markdown file below ``docs_dir`` even when it is absent from ``nav`` and does
not support ``exclude_docs``. The site therefore reads this generated sibling tree instead of the
bundle itself. The tree contains hard links when the filesystem permits them, so staging does not
duplicate large source files.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from quenching.common.output import shell_line
from quenching.knowledge.schema import EXEMPT

# Reader-facing and durable project knowledge homes that may enter the site source. Raw data
# catalogues and external research are intentionally not in this allow-list. New homes stay out
# until the publication contract and this allow-list are updated deliberately.
PUBLISHED_HOMES = (
    "tutorials",
    "how-to",
    "documentation",
    "project",
    "standards",
    "concepts",
    "vision",
    "decisions",
)
EXCLUDED_HOMES = ("catalog", "external")
ROOT_FILES = ("index.md", "glossary.md")
ROOT_ASSETS = "assets"
MANIFEST_NAME = ".quenching-site-source.json"
# Raised whenever the staged text of an unchanged bundle changes, so `--check` sees a copy an earlier
# quenching staged: the manifest compares the files' metadata, which a new rule does not move.
STAGE_VERSION = 3
# A whole destination with its title, else everything up to the first parenthesis.
_MARKDOWN_LINK = re.compile(
    r"""(?P<image>!?)[\[](?P<label>[^\]\n]*)\]\((?P<target>"""
    r"""[ \t]*(?:<[^<>\n]+>|(?:[^\s()<>]|\([^\s()]*\))+)"""
    r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?[ \t]*(?=\))|[^)\n]+)\)""")
# A run of backticks closes only on a run of the same length; an escaped one opens nothing.
_CODE_SPAN = re.compile(r"(?<![\\`])(?:\\\\)*(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
# A line that starts a block of its own, so a stray backtick above it cannot reach its links.
_BLOCK_START = re.compile(r"\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|\|)")
# A line whose indented continuation is its own prose: list item, admonition, tab, note, definition.
_CONTAINER = re.compile(r"\s*(?:[-*+]\s|\d+[.)]\s|(?:!!!|\?\?\?\+?|===[!+]?)\s+\S|\[\^[^\]]+\]:|:\s)")
# A heading or a rule: an indented line right below it is already code.
_CLOSES_BLOCK = re.compile(r" {0,3}(?:#{1,6}.*|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})\s*$")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+)\s*$")
_QUOTE = re.compile(r"(?: {0,3}> ?)*")
_QUOTED_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})[^`]*$")
_LISTED_FENCE = re.compile(r"(\s*)(?:(?:[-*+]|\d+[.)])\s+)+(`{3,})[^`]*$")
_PRE = re.compile(r" {0,3}(?:<(?:div|section|article|aside|main|header|footer|nav|figure|details|"
                  r"blockquote|center)\b[^<>]*>\s*)*<pre\b", re.IGNORECASE)
_PRE_END = re.compile(r"</pre\s*>", re.IGNORECASE)
_ESCAPED = re.compile(r"\\[\\\[\]]")
_DESTINATION = r"(?:<(?P<angled>/docs[^<>\n]*)>|(?P<bare>/docs(?:[^\s()<>]|\([^\s()]*\))*))"
_INLINE_DESTINATION = re.compile(r"\]\(\s*" + _DESTINATION)
_DEFINITION = re.compile(r"^[ \t>]*\[(?!\^)[^\]\n]+\]:\s*" + _DESTINATION, re.MULTILINE)
_HTML_TAG = re.compile(r"""<[A-Za-z](?:"[^"]*"|'[^']*'|[^'"<>])*>""")
_HTML_DESTINATION = re.compile(
    r"""(?<=\s)(?:href|src)\s*=\s*(?:"(?P<double>/docs[^"]*)"|'(?P<single>/docs[^']*)'"""
    r"""|(?P<plain>/docs[^\s"'<>]*))""", re.IGNORECASE)


def _link_target(target: str, source_file: Path, source_root: Path,
                 selected: set[str]) -> str | None:
    """Return a staged target as the author spelled it, or ``None`` for external/fragment links."""
    target = target.strip()
    angled = re.match(r"<([^<>]*)>", target)
    destination = angled.group(1) if angled else target.split(None, 1)[0].strip("<>")
    if not destination or "://" in destination or destination.startswith(("#", "mailto:", "//")):
        return None
    destination = destination.split("#", 1)[0].split("?", 1)[0]
    if not destination:
        return None
    if destination.startswith("/"):
        parts = list(PurePosixPath(posixpath.normpath(destination)).parts)
        if parts and parts[0] == "/":
            parts.pop(0)
        if parts[:1] == ["docs"]:
            parts = parts[1:]
        else:
            return ""
        relative = PurePosixPath(*parts).as_posix()
    else:
        candidate = Path(os.path.normpath(str(source_file.parent / destination)))
        try:
            relative = candidate.relative_to(source_root).as_posix()
        except ValueError:
            return ""
    if relative == ".":
        relative = "index.md"
    for name in (relative, unquote(relative)):
        for suffix in ("", ".md", "/index.md"):
            if name + suffix in selected:
                return relative + suffix
    return ""


def _opens_label(text: str, close: int) -> bool:
    """Whether the bracket at ``close`` has an opening one, so that ``](`` really ends a label."""
    depth = 0
    for char in reversed(text[:close]):
        if char == "]":
            depth += 1
        elif char == "[":
            if not depth:
                return True
            depth -= 1
    return False


def _relink_block(block: str, source_file: Path, source_root: Path, selected: set[str]) -> str:
    """One prose block with each published ``/docs/…`` destination relative to ``source_file``.

    The bundle links across homes from the repository root, a path the site does not have. Only
    the destination changes: label, title, query, anchor and percent-encoding stay as written.
    """
    if "/docs" not in block:
        return block
    masked = _CODE_SPAN.sub(lambda span: "\0" * len(span.group()), block)
    masked = _ESCAPED.sub("\0\0", masked)
    found = [match for match in _INLINE_DESTINATION.finditer(masked)
             if _opens_label(masked, match.start())]
    found += _DEFINITION.finditer(masked)
    for tag in _HTML_TAG.finditer(masked):
        found += _HTML_DESTINATION.finditer(masked, tag.start(), tag.end())
    folder = source_file.parent.relative_to(source_root).as_posix()
    for match in sorted(found, key=lambda item: item.start(), reverse=True):
        start, end = match.span(match.lastgroup)
        destination = block[start:end]
        staged = _link_target(f"<{destination}>", source_file, source_root, selected)
        if staged:
            tail = destination[re.match(r"[^?#]*", destination).end():]
            block = block[:start] + posixpath.relpath(staged, folder) + tail + block[end:]
    return block


def _unlink_block(block: str, source_file: Path, source_root: Path, selected: set[str]) -> str:
    """One prose block with each absent link reduced to its label; code spans are never links."""
    masked = _CODE_SPAN.sub(lambda span: re.sub(r"[^\n]", "\0", span.group()), block)
    output, at = [], 0
    for match in _MARKDOWN_LINK.finditer(masked):
        target = block[match.start("target"):match.end("target")]
        if _link_target(target, source_file, source_root, selected) == "":
            output += [block[at:match.start()], block[match.start("label"):match.end("label")]]
            at = match.end()
    return "".join(output) + block[at:]


def _nested_fence_end(lines: list[str], start: int) -> int:
    """The closing line of a fence opened inside a quote or on a list marker, or -1.

    Without a closing line it is no fence, so it can never hide the links of the rest of the page.
    """
    depth, indent = _QUOTE.match(lines[start]).group().count(">"), -1
    rest = lines[start][_QUOTE.match(lines[start]).end():]
    opening = _LISTED_FENCE.match(rest)
    if opening:
        indent = len(opening.group(1))
    elif not depth or not (opening := _QUOTED_FENCE.match(rest)):
        return -1
    run = opening.group(opening.lastindex)
    for at in range(start + 1, len(lines)):
        quote = _QUOTE.match(lines[at])
        rest = lines[at][quote.end():]
        if quote.group().count(">") < depth:
            return -1
        if rest.strip() and len(rest) - len(rest.lstrip()) <= indent:
            return -1
        if len(rest.strip()) >= len(run) and not rest.strip().strip(run[0]):
            return at
    return -1


def _unlink_markdown(text: str, source_file: Path, source_root: Path,
                     selected: set[str]) -> str:
    """Remove links whose local destinations are absent from the published tree."""
    output: list[str] = []
    block: list[str] = []
    fenced: str | None = None

    def flush() -> None:
        output.append(_unlink_block("".join(block), source_file, source_root, selected))
        block.clear()

    for line in text.splitlines(keepends=True):
        fence = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence:
            flush()
            marker = fence.group(1)[0]
            if fenced is None:
                fenced = marker
            elif fenced == marker:
                fenced = None
            output.append(line)
        elif fenced is not None:
            output.append(line)
        else:
            if not line.strip() or _BLOCK_START.match(line):
                flush()
            block.append(line)
    flush()
    return "".join(output)


def _relink_markdown(text: str, source_file: Path, source_root: Path,
                     selected: set[str]) -> str:
    """Make every ``/docs/…`` link to a published file relative, outside code.

    Code keeps its ``/docs/…`` links as written. Indented code starts after a blank line, a
    heading or a rule, four columns past the content of the containers still open above it; a
    quote counts its columns, and its containers, from its own marker.
    """
    output: list[str] = []
    block: list[str] = []
    fenced: str | None = None
    containers: list[list[int]] = [[]]
    after_break, indented, code = True, False, False
    title = False  # the line above began its paragraph, so an underline makes it a heading
    nested_end = -1

    def flush() -> None:
        prose = "".join(block)
        output.append(prose if code else _relink_block(prose, source_file, source_root, selected))
        block.clear()

    def leave(line: str) -> None:
        """Close the containers that a quote, a fence or a ``<pre>`` starting here is outside of."""
        margin = len(line) - len(line.lstrip())
        containers[0] = [column for column in containers[0] if column < margin]

    lines = text.splitlines(keepends=True)
    at = -1
    while (at := at + 1) < len(lines):
        line = lines[at]
        if fenced is None and at > nested_end:
            pre = _PRE.match(line)
            if pre:
                last, end = at, _PRE_END.search(line, pre.end())
                while not end and (last := last + 1) < len(lines):
                    end = _PRE_END.search(lines[last])
                flush()
                leave(line)
                del containers[1:]
                after_break = indented = code = False
                output += lines[at:last]
                at = last - 1
                if end:
                    # What follows the closing tag on its line is prose again.
                    output.append(lines[last][:end.end()])
                    lines[last] = lines[last][end.end():]
                continue
            nested_end = max(nested_end, _nested_fence_end(lines, at))
        fence = at > nested_end and re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence:
            flush()
            leave(line)
            del containers[1:]
            marker = fence.group(1)[0]
            if fenced is None:
                fenced = marker
            elif fenced == marker:
                fenced = None
            output.append(line)
            after_break = indented = code = False
            continue
        if fenced is not None:
            output.append(line)
            continue
        quote = _QUOTE.match(line)
        rest = line[quote.end():]
        blank = not rest.strip()
        if quote.group().strip():
            leave(line)
        if not line.strip() or _BLOCK_START.match(line):
            flush()
        if not blank:
            closes = _CLOSES_BLOCK.match(rest) or title and _UNDERLINE.match(rest)
            container = not closes and _CONTAINER.match(rest)
            depth = quote.group().count(">")
            after_break = after_break or depth >= len(containers)
            if not (after_break or indented or container or closes):
                depth = len(containers) - 1  # the paragraph goes on, with or without its ``>``
            containers = containers[:depth + 1] + [[] for _ in range(depth + 1 - len(containers))]
            columns = rest.expandtabs(4)
            indent = len(columns) - len(columns.lstrip())
            title = after_break
            if after_break or indented or container or closes:
                outer = [column for column in containers[depth] if column < indent]
                indented = (after_break or indented) and indent >= 4 * (len(outer) + 1)
                if not indented:
                    containers[depth] = outer + [indent] if container else outer
            if code != (indented or at <= nested_end):
                flush()
                code = not code
            opens = container and rest.lstrip().startswith(("!!!", "???", "==="))
            after_break = bool(closes or opens) and not indented
        else:
            after_break = True
        if at == nested_end:
            after_break = indented = False
        block.append(line)
    flush()
    return "".join(output)


def _sanitize_markdown(text: str, source_file: Path, source_root: Path,
                       selected: set[str]) -> str:
    """Remove links absent from the published tree and make its ``/docs/…`` links relative."""
    text = _unlink_markdown(text, source_file, source_root, selected)
    if "/docs" not in text:
        return text
    return _relink_markdown(text, source_file, source_root, selected)


def _copy_file(source: Path, destination: Path, source_root: Path,
               selected: set[str]) -> None:
    """Copy one regular file without duplicating bytes when hard links are available."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == ".md":
        try:
            text = source.read_text(encoding="utf-8")
            sanitized = _sanitize_markdown(text, source, source_root, selected)
        except (OSError, UnicodeDecodeError):
            sanitized = None
        if sanitized is not None and sanitized != text:
            destination.write_text(sanitized, encoding="utf-8")
            stat = source.stat()
            os.utime(destination, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            return
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def _copy_tree(source: Path, destination: Path, source_root: Path,
               selected: set[str]) -> None:
    """Copy a selected subtree while pruning private/dot sidecars and symlinks."""
    for dirpath, dirnames, filenames in os.walk(source, followlinks=False):
        current = Path(dirpath)
        relative = current.relative_to(source)
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        dirnames[:] = [
            name for name in dirnames
            if not name.startswith((".", "_"))
            and not (current / name).is_symlink()
        ]
        for name in filenames:
            source_file = current / name
            if name in EXEMPT or name.startswith((".", "_")) or source_file.is_symlink():
                continue
            _copy_file(source_file, target_dir / name, source_root, selected)


def _selected_files(source: Path) -> list[Path]:
    """List the files represented by the staged tree, without reading their bodies."""
    selected: list[Path] = []
    for relative in ROOT_FILES:
        path = source / relative
        if path.is_file() and not path.is_symlink():
            selected.append(path)
    assets = source / ROOT_ASSETS
    if assets.is_dir() and not assets.is_symlink():
        selected.extend(
            path for path in assets.rglob("*")
            if path.is_file() and not path.is_symlink()
            and path.name not in EXEMPT
            and not any(part.startswith((".", "_")) for part in path.relative_to(source).parts)
        )
    for home in PUBLISHED_HOMES:
        path = source / home
        if path.is_dir() and not path.is_symlink():
            selected.extend(
                candidate for candidate in path.rglob("*")
                if candidate.is_file() and not candidate.is_symlink()
                and candidate.name not in EXEMPT
                and not any(part.startswith((".", "_"))
                            for part in candidate.relative_to(source).parts)
            )
    return sorted(selected)


def _manifest(source: Path) -> dict:
    """Return a cheap metadata manifest; no selected file body is loaded."""
    files = []
    for path in _selected_files(source):
        stat = path.stat()
        files.append({
            "path": path.relative_to(source).as_posix(),
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        })
    return {"version": 1, "files": files}


def _destination_manifest(destination: Path) -> tuple[dict, list[str]]:
    """Describe what Zensical can actually read, including unexpected symlinks."""
    files = []
    symlinks = []
    for dirpath, dirnames, filenames in os.walk(destination, followlinks=False):
        current = Path(dirpath)
        kept_dirs = []
        for name in dirnames:
            path = current / name
            if path.is_symlink():
                symlinks.append(path.relative_to(destination).as_posix())
            else:
                kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for name in filenames:
            path = current / name
            relative = path.relative_to(destination).as_posix()
            if relative == MANIFEST_NAME:
                continue
            if path.is_symlink():
                symlinks.append(relative)
                continue
            if path.is_file():
                stat = path.stat()
                files.append({
                    "path": relative,
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                })
    return {"version": 1, "files": sorted(files, key=lambda item: item["path"])}, sorted(symlinks)


def _owned(destination: Path) -> bool:
    """Only replace a directory that this command created."""
    return (destination / MANIFEST_NAME).is_file()


def stage_site_source(source: str | Path, destination: str | Path) -> dict:
    """Atomically stage the allowed subset of ``source`` into ``destination``."""
    raw_destination = Path(destination)
    if raw_destination.is_symlink():
        raise ValueError(f"refusing symlink site source: {destination}")
    source_path = Path(source).resolve()
    destination_path = Path(destination).resolve()
    if not source_path.is_dir():
        raise ValueError(f"site source is not a directory: {source}")
    if destination_path == source_path or destination_path.is_relative_to(source_path):
        raise ValueError("site source destination must be outside the bundle")
    if destination_path.exists() and not _owned(destination_path):
        raise ValueError(
            f"refusing to replace unowned site source: {destination}; "
            f"remove it or add {MANIFEST_NAME} only after review"
        )

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{destination_path.name}-", dir=destination_path.parent))
    try:
        selected = {path.relative_to(source_path).as_posix() for path in _selected_files(source_path)}
        for relative in ROOT_FILES:
            path = source_path / relative
            if path.is_file() and not path.is_symlink():
                _copy_file(path, temporary / relative, source_path, selected)
        assets = source_path / ROOT_ASSETS
        if assets.is_dir() and not assets.is_symlink():
            _copy_tree(assets, temporary / ROOT_ASSETS, source_path, selected)
        for home in PUBLISHED_HOMES:
            path = source_path / home
            if path.is_dir() and not path.is_symlink():
                _copy_tree(path, temporary / home, source_path, selected)

        source_manifest = _manifest(source_path)
        staged_manifest, _ = _destination_manifest(temporary)
        manifest = {
            "version": STAGE_VERSION,
            "source_files": source_manifest["files"],
            "files": staged_manifest["files"],
        }
        (temporary / MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        if destination_path.exists():
            shutil.rmtree(destination_path)
        os.replace(temporary, destination_path)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    return {
        "source": str(source_path),
        "destination": str(destination_path),
        "files": len(manifest["files"]),
        "bytes": sum(item["size"] for item in manifest["files"]),
        "excluded_homes": list(EXCLUDED_HOMES),
        "changed": True,
    }


def site_source_findings(source: str | Path, destination: str | Path) -> tuple[dict, list[dict]]:
    """Check the staged tree's cheap metadata contract without rebuilding it."""
    source_path = Path(source).resolve()
    destination_path = Path(destination).resolve()
    payload = {"source": str(source_path), "destination": str(destination_path)}
    if not destination_path.is_dir():
        return payload, [{
            "path": str(destination),
            "code": "site-source-missing",
            "message": "generated site source is missing — stage it before building",
        }]
    marker = destination_path / MANIFEST_NAME
    if not marker.is_file():
        return payload, [{
            "path": str(destination),
            "code": "site-source-unowned",
            "message": f"site source has no {MANIFEST_NAME} marker",
        }]
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return payload, [{
            "path": str(marker),
            "code": "site-source-manifest-unreadable",
            "message": str(exc),
        }]
    desired = _manifest(source_path)
    actual, symlinks = _destination_manifest(destination_path)
    payload.update({
        "files": len(recorded.get("files", [])),
        "bytes": sum(item.get("size", 0) for item in recorded.get("files", [])),
        "excluded_homes": list(EXCLUDED_HOMES),
    })
    if recorded.get("version") != STAGE_VERSION:
        command = shell_line(["cq", "knowledge", "site-source", source, destination, "--write"])
        return payload, [{
            "path": str(destination),
            "code": "site-source-stale",
            "message": "generated site source was staged by another quenching version; stage it "
                       f"again with `{command}` (it replaces the copy, nothing to delete by hand)",
        }]
    if (recorded.get("source_files") != desired.get("files")
            or recorded.get("files") != actual.get("files")
            or symlinks):
        return payload, [{
            "path": str(destination),
            "code": "site-source-stale",
            "message": "generated site source differs from the allowed bundle files",
        }]
    return payload, []
