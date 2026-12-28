"""`shared.portal.board` and `shared.portal.gantt`: how long a concluded spec stays on each screen of the portal.

Two rules add up: the days since it was concluded (`doneDays`, 0 turns it off) and not having shipped in a release
(`keepUnreleased`). The Gantt also says whether it draws concluded specs at all (`showDone`). A value of the wrong
type or below zero reads as the default."""
from __future__ import annotations

from dataclasses import dataclass

from quenching.common.config import load_config, namespace

DEFAULTS = {"board": {"doneDays": 7, "keepUnreleased": True},
            "gantt": {"showDone": False, "doneDays": 7, "keepUnreleased": True}}
#: A century: more would leave the calendar.
MOST_DAYS = 36_500


@dataclass(frozen=True)
class Rule:
    days: int
    unreleased: bool
    #: The board has no such key: its step is what it shows.
    show: bool = True


def read(root: str, screen: str) -> Rule:
    """The rule the repository at `root` declares for `screen`, `board` or `gantt`."""
    portal = namespace(load_config(root, detect_provider_info=False), "shared").get("portal")
    block = portal.get(screen) if isinstance(portal, dict) else None
    block = block if isinstance(block, dict) else {}
    defaults = DEFAULTS[screen]

    def flag(key: str) -> bool:
        value = block.get(key)
        return value if isinstance(value, bool) else defaults[key]

    days = block.get("doneDays")
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        days = defaults["doneDays"]
    return Rule(min(days, MOST_DAYS), flag("keepUnreleased"), flag("showDone") if "showDone" in defaults else True)
