"""What a spec document is as rows, and back.

The parts are the truth of the Postgres store: the head (everything before the first section) and the
sections in order, each with its heading line. Joined they are the document, byte for byte."""
from __future__ import annotations

from typing import NamedTuple

from quenching.specs.parse import derive_info
from quenching.specs.parse.epics import presentation_level
from quenching.specs.parse.records import spec_records
from quenching.specs.parse.sections import section_spans
from quenching.specs.parse.tasks import spec_progress
from quenching.specs.parse.text import body_after_frontmatter, split_lines

_STATES = {" ": "open", "x": "done", "!": "blocked"}


class Section(NamedTuple):
    """One section. `repeat` counts the earlier ones with the same heading, so the two name it."""
    heading: str
    repeat: int
    text: str

    @property
    def key(self) -> tuple[str, int]:
        return self.heading, self.repeat


def split_document(text: str) -> tuple[str, list[Section]]:
    """`(head, sections)` of a document, cut where `parse_sections` cuts it."""
    body = body_after_frontmatter(text)
    lines = split_lines(body, keepends=True)
    spans = section_spans(body)
    first = spans[0][1] if spans else len(lines)
    seen: dict[str, int] = {}
    sections = []
    for heading, start, end in spans:
        repeat = seen.get(heading, 0)
        seen[heading] = repeat + 1
        sections.append(Section(heading, repeat, "".join(lines[start:end])))
    return text[:len(text) - len(body)] + "".join(lines[:first]), sections


def derived_columns(spec_id: int, phase: str, text: str) -> tuple[dict, list[dict], dict]:
    """`(columns, rows of tasks, info)` of a document: what it declares, and nothing that the configuration or
    another spec decides. They are for a query to filter by; the document stays the truth."""
    info = derive_info({"id": spec_id, "phase": phase, "folder": phase, "legacy": False, "path": ""}, text)
    fm = info["frontmatter"]
    done, _blocked, total = spec_progress(info)
    columns = {name: _word(fm.get(key)) for name, key in (
        ("title", "title"), ("type", "workItemType"), ("team", "team"), ("area", "area"), ("owner", "owner"))}
    columns.update(stage=info["stage"], level=presentation_level(info), captured=_word(info["date"]),
                   records={name: held for name, held in spec_records(fm).items() if held},
                   tasks_done=done, tasks_total=total)
    tasks = [{"label": item["label"] or item["id"], "wave": item["section"], "state": _STATES[item["state"]],
              "text": item["text"], "files": item["files"], "after": item["after"], "member": _word(item["spec"])}
             for item in sorted([*info["tasks"], *info["links"]], key=lambda item: item["index"])]
    return columns, tasks, info


def _word(value: object) -> str | None:
    return None if value is None or value == "" else str(value)


#: What a writer changed beside the sections, as a refusal names it.
FRONTMATTER, ORDER = "the frontmatter", "the order of the sections"


def merge_documents(read: str, mine: str, current: str) -> tuple[str | None, list[str]]:
    """`(the changes that `mine` made to `read`, over `current`; [])`, or `(None, what cannot be joined)`.

    Two writers join when they changed different sections. What comes before the sections holds the records,
    which judge the whole document, so a change of it on either side joins with nothing."""
    (head_read, was), (head_mine, my), (head_now, now) = (split_document(t) for t in (read, mine, current))
    if not head_read == head_mine == head_now:
        return None, [FRONTMATTER]
    before, wanted, held = ({s.key: s for s in sections} for sections in (was, my, now))
    changed = [key for key in {**before, **wanted} if before.get(key) != wanted.get(key)]
    clash = [f"## {heading}" for heading, repeat in changed
             if before.get((heading, repeat)) != held.get((heading, repeat))]
    if clash:
        return None, clash
    if [key for key in before if key in wanted] != [key for key in wanted if key in before]:
        return None, [ORDER]
    order = [key for key in held if key in wanted or key not in before]
    last = None
    for key in wanted:
        if key not in before:           # it goes after the section its writer put it after
            order.insert(order.index(last) + 1 if last in order else 0, key)
        last = key
    sections = [wanted[key] if key in changed else held[key] for key in order]
    text = join_document(head_now, sections)
    # A section may end with no line end, or leave a fence open: then the joined text reads as others.
    return (text, []) if split_document(text) == (head_now, sections) else (None, [ORDER])


def join_document(head: str, sections: list[Section]) -> str:
    return head + "".join(section.text for section in sections)
