"""Today, as the ISO date every stamp is written in.

Moved verbatim out of the pre-refactor specs script."""
from __future__ import annotations

import datetime


def today() -> str:
    return datetime.date.today().isoformat()


def local_day(stamp: str) -> str:
    """The local day of an hour-stamped UTC moment, to set it against `today()`. A value with no
    hour and offset is already a day and keeps its first ten characters."""
    try:
        moment = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp[:10]
    return (moment.astimezone().date().isoformat() if moment.tzinfo else stamp[:10])
