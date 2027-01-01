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


def merge_documents(read: str, mine: str, current: str, stated: tuple = ()) -> tuple[str | None, list[str]]:
    """`(the changes that `mine` made to `read`, over `current`; [])`, or `(None, what cannot be joined)`.

    Two writers join when they changed different sections, by their words: the blank lines at a section's end are
    the layout between sections, and nobody's. A section in `stated` counts as changed by `mine`. What comes before the sections holds the records,
    which judge the whole document, so a change of it on either side joins with nothing."""
    (head_read, was), (head_mine, my), (head_now, now) = (split_document(t) for t in (read, mine, current))
    if not head_read == head_mine == head_now:
        return None, [FRONTMATTER]
    before, wanted, held = ({s.key: s for s in sections} for sections in (was, my, now))
    changed = [key for key in {**before, **wanted}
               if key[0] in stated or _words(before.get(key)) != _words(wanted.get(key))]
    clash = [f"## {heading}" for heading, repeat in changed
             if _words(before.get((heading, repeat))) != _words(held.get((heading, repeat)))]
    if clash:
        return None, clash
    if [key for key in before if key in wanted] != [key for key in wanted if key in before]:
        return None, [ORDER]
    order = [key for key in held if key in wanted or key not in before]
    last = None
    for key in wanted:
        if key not in before:           # after the nearest section before it, in its writer's order, that stands
            if last is None and _others_first(order, wanted, key):
                return None, [ORDER]
            order.insert(0 if last is None else order.index(last) + 1, key)
        if key in order:
            last = key
    sections = _laid_out([wanted[key] if key in changed else held[key] for key in order], my, now)
    text = join_document(head_now, sections)
    # A section may end with no line end, or leave a fence open: then the joined text reads as others.
    return (text, []) if split_document(text) == (head_now, sections) else (None, [ORDER])


def _words(section: Section | None) -> str | None:
    """What a section says: its text without the blank lines at its end."""
    if section is None:
        return None
    lines = split_lines(section.text, keepends=True)
    while lines and not lines[-1].strip():
        lines.pop()
    return "".join(lines).rstrip("\r\n")


def _others_first(order: list, wanted: dict, new: tuple) -> bool:
    """Whether, before the first section after `new` that stands, there are sections already: with none before
    `new` standing, where it goes among them is not known."""
    later = list(wanted)[list(wanted).index(new) + 1:]
    return bool(order[:next((order.index(key) for key in later if key in order), len(order))])


def _laid_out(sections: list[Section], mine: list[Section], current: list[Section]) -> list[Section]:
    """`sections`, each ending as it did for the writer, or else in the store, that had the same one after it;
    otherwise by one blank line, or by the line end alone for the last."""
    ends = {}
    for written in (current, mine):
        for section, after in zip(written, [*(s.key for s in written[1:]), None]):
            ends[section.key, after] = section.text[len(_words(section)):]
    return [Section(s.heading, s.repeat, _words(s) + ends.get((s.key, after), "\n\n" if after else "\n"))
            for s, after in zip(sections, [*(s.key for s in sections[1:]), None])]


def join_document(head: str, sections: list[Section]) -> str:
    return head + "".join(section.text for section in sections)
