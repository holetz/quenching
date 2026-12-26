"""`tracker-store` — whether this repository still keeps its specs in a tracker.

Exit 1 while it does, 0 when it does not, 2 when nobody can say, an error nobody foresaw included:
Python ends one of those with 1, which here is an answer. It opens no spec store, so it also answers
where every other verb refuses one."""
from __future__ import annotations

from quenching.common.leak import shown_error
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter
from quenching.specs.legacy.probe import tracker_store

SAID = {
    "declared": "the configuration names {provider} as the store of the specs",
    "found": "{provider} holds {count} spec(s) the `quenching` branch does not",
    "git": "the configuration names the git store",
    "migrated": "the `quenching` branch records that the specs were moved to it",
    "none": "no spec was found in a tracker",
}


def cmd_tracker_store(args, root: str, out: Emitter) -> int:
    try:
        answer = tracker_store(root)
    except BackendRefusal as refused:
        return out.emit_err(args.json, {**refused.err, "exit": 2})
    except Exception as exc:
        return out.emit_err(args.json, {
            "code": "sp-tracker-store-failed", "exit": 2,
            "message": "the question could not be answered, so nobody can say whether specs are "
                       f"still in a tracker: {type(exc).__name__}: {shown_error(str(exc))}"})
    said = SAID[answer["reason"]].format(**answer)
    if answer["inUse"]:
        said += "\nmove them with: cq specs migrate --to git --write"
    out.emit(args.json, answer, f"tracker store in use: {'yes' if answer['inUse'] else 'no'} — "
                                + said)
    return 1 if answer["inUse"] else 0
