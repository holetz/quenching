"""Structure assertions over the instruction surface.

A surface test pins what breaks — a citation, a step, a heading, a Done-when marker, a named tool
call, a format another reader parses — never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. Every helper
here fails when its structure disappears: remove the link, the step, the marker, the call or the
argument and the assertion goes red.

Not named `test*.py`, therefore never collected as a test.
"""
from __future__ import annotations

import re
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.components import mcp_citations

FENCE_RE = re.compile(r"^\s*(```|~~~)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
STEP_RE = re.compile(r"^###\s+(\d+)\.\s+(.+?)\s*$")
DONE_WHEN_RE = re.compile(r"\*\*Done when:\*\*")
FLOW_LINK_RE = re.compile(r"Run it from \[step (\d+)\]\(([^)]+)\), read whole\.")
INLINE_PREFIX_RE = re.compile(r"^\.(?:agents|claude)/skills/[^/]+/references/")


def _unfenced(lines):
    """The lines outside a ```` ``` ```` or `~~~` block, in order."""
    fence = None
    for line in lines:
        match = FENCE_RE.match(line)
        if match:
            token = match.group(1)
            if fence is None:
                fence = token
            elif token == fence:
                fence = None
            continue
        if fence is None:
            yield line


def headings(text: str) -> list[tuple[int, str]]:
    """`(level, title)` of every heading outside a fenced block, in file order."""
    out = []
    for line in _unfenced(text.splitlines()):
        match = HEADING_RE.match(line)
        if match:
            out.append((len(match.group(1)), match.group(2).strip()))
    return out


def heading_titles(text: str) -> list[str]:
    """The heading titles of a file, without their `#` markers, in file order."""
    return [title for _, title in headings(text)]


def assert_heading_order(case, text: str, *titles: str) -> None:
    """Assert every title exists and they appear in `text` in the order given."""
    present = heading_titles(text)
    positions = []
    for title in titles:
        case.assertIn(title, present, f"missing heading: {title!r}")
        positions.append(present.index(title))
    case.assertEqual(sorted(positions), positions, f"headings out of order: {titles!r}")


def _resolve_link(index_path: Path, target: str) -> Path | None:
    base = index_path.parent
    candidates = [base / target]
    if INLINE_PREFIX_RE.match(target):
        candidates.append(base / INLINE_PREFIX_RE.sub("", target))
    return next((path for path in candidates if path.is_file()), None)


def _inline(index_path: Path, raw_body: str) -> tuple[str, list[dict]]:
    body, links = raw_body, []
    for number, target in FLOW_LINK_RE.findall(raw_body):
        resolved = _resolve_link(index_path, target)
        links.append({"step": int(number), "target": target, "path": resolved})
        if resolved is not None:
            linked = resolved.read_text(encoding="utf-8")
            if linked.startswith("# "):
                linked = linked.split("\n", 2)[2]
            body = body.replace(
                f"Run it from [step {number}]({target}), read whole.", linked
            )
    return body, links


def workflow_steps(path: Path) -> dict[int, dict]:
    """The `### N. Title` steps under `## Workflow`, keyed by number in file order.

    Each value carries its `title`, its `body` with a split step's linked file inlined where the
    `Run it from [step N](...)` line stood, its `links` (target and resolved path), and whether
    its raw body carries the `**Done when:**` marker. Headings inside fenced blocks are content.
    """
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    steps: dict[int, dict] = {}
    in_workflow = False
    current = None
    body_lines: list[str] = []
    fence = None

    def flush() -> None:
        nonlocal current, body_lines
        if current is not None:
            raw_body = "\n".join(body_lines).strip("\n")
            body, links = _inline(path, raw_body)
            current.update(
                body=body,
                links=links,
                done_when=bool(DONE_WHEN_RE.search(raw_body)),
            )
            steps[current["number"]] = current
        current, body_lines = None, []

    for line in lines:
        match = FENCE_RE.match(line)
        if match:
            token = match.group(1)
            if fence is None:
                fence = token
            elif token == fence:
                fence = None
            if in_workflow and current is not None:
                body_lines.append(line)
            continue
        if fence is None:
            heading = HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                if level == 2:
                    flush()
                    in_workflow = heading.group(2).strip() == "Workflow"
                    continue
                if in_workflow and level == 3:
                    flush()
                    step = STEP_RE.match(line)
                    if step:
                        current = {
                            "number": int(step.group(1)),
                            "title": step.group(2).strip(),
                        }
                    continue
                if in_workflow and level < 3:
                    flush()
                    in_workflow = False
                    continue
        if in_workflow and current is not None:
            body_lines.append(line)
    flush()
    return steps


def assert_step_order(case, path: Path, *numbers: int) -> None:
    """Assert every numbered step exists and they appear in file order as given."""
    steps = workflow_steps(path)
    missing = [number for number in numbers if number not in steps]
    case.assertEqual([], missing, f"missing workflow step(s): {missing!r}")
    order = list(steps)
    positions = [order.index(number) for number in numbers]
    case.assertEqual(positions, sorted(positions),
                     f"workflow steps out of order: {numbers!r}")


def assert_step_title(case, path: Path, number: int, *terms: str) -> None:
    """Assert the numbered step exists and every term is in its heading title."""
    steps = workflow_steps(path)
    case.assertIn(number, steps, f"missing workflow step {number}")
    title = steps[number]["title"]
    missing = [term for term in terms if term not in title]
    case.assertEqual([], missing, f"step {number} title {title!r} lacks {missing!r}")


def assert_done_when(case, path: Path, *numbers: int) -> None:
    """Assert every named step (or every step when none is named) keeps its Done-when marker."""
    steps = workflow_steps(path)
    targets = numbers or tuple(steps)
    case.assertTrue(targets, f"no workflow steps in {Path(path).name}")
    missing = [number for number in targets
               if number not in steps or not steps[number]["done_when"]]
    case.assertEqual([], missing, f"workflow step(s) without a Done-when marker: {missing!r}")


def assert_step_links_resolve(case, path: Path) -> None:
    """Assert every workflow step has a `Run it from [step N]` link to an existing file."""
    steps = workflow_steps(path)
    case.assertTrue(steps, f"no workflow steps in {Path(path).name}")
    problems = []
    for number, step in steps.items():
        if not step["links"]:
            problems.append(f"step {number}: no step link")
        for link in step["links"]:
            if link["step"] != number:
                problems.append(f"step {number}: link names step {link['step']}")
            if link["path"] is None:
                problems.append(f"step {number}: unresolved {link['target']}")
    case.assertEqual([], problems, f"unresolved step link(s) in {Path(path).name}: {problems!r}")


def fenced_code(text: str) -> str:
    """The contents of the fenced code blocks in `text`, joined by newlines."""
    blocks: list[str] = []
    current: list[str] | None = None
    fence = None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if match:
            token = match.group(1)
            if fence is None:
                fence, current = token, []
            elif token == fence:
                blocks.append("\n".join(current or []))
                fence, current = None, None
            continue
        if current is not None:
            current.append(line)
    return "\n".join(blocks)


def tool_calls(text: str, tool: str) -> list[str]:
    """Every call of `tool` in `text`, from `<tool>(` to its matching `)`."""
    calls: list[str] = []
    pattern = re.compile(rf"(?<![\w.]){re.escape(tool)}\(")
    start = 0
    while True:
        match = pattern.search(text, start)
        if match is None:
            return calls
        depth, quote, index = 0, "", match.end() - 1
        while index < len(text):
            char = text[index]
            if quote:
                if char == "\\":
                    index += 1
                elif char == quote:
                    quote = ""
            elif char in "\"'":
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    calls.append(text[match.start():index + 1])
                    start = index + 1
                    break
            index += 1
        else:
            return calls


def assert_tool_call(case, text: str, tool: str, verb: str | None = None,
                     contains: tuple[str, ...] = (), *,
                     path: str = "references/surface.md") -> str:
    """Assert a published `tool` call (optionally with `verb` and arguments) exists and is valid."""
    calls = tool_calls(text, tool)
    if verb is not None:
        verb_re = re.compile(rf'verb\s*=\s*"{re.escape(verb)}"')
        calls = [call for call in calls if verb_re.search(call)]
    matching = [call for call in calls if all(part in call for part in contains)]
    case.assertTrue(
        matching,
        f"no call {tool}(verb={verb!r}) containing {contains!r}",
    )
    for call in matching:
        call_text = " ".join(call.split())
        findings = mcp_citations.findings(call_text, {"command": "-", "path": path},
                                          source=True)
        case.assertEqual([], findings, findings)
    return matching[0]


def assert_contract(case, text: str, literal: str, *, reader: str) -> None:
    """Pin a literal only when `reader` (a program or another agent) reads it as a contract."""
    if not reader or not reader.strip():
        raise AssertionError("a contract literal must name the reader that parses it")
    case.assertIn(literal, text, f"contract literal read by {reader!r}: {literal!r}")
