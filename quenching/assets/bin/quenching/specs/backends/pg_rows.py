"""What a spec document is as rows, and back.

The parts are the truth of the Postgres store: the head (everything before the first section) and the
sections in order, each with its heading line. Joined they are the document, byte for byte."""
from __future__ import annotations

from typing import NamedTuple

from quenching.specs.parse.sections import section_spans
from quenching.specs.parse.text import body_after_frontmatter, split_lines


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


def join_document(head: str, sections: list[Section]) -> str:
    return head + "".join(section.text for section in sections)
