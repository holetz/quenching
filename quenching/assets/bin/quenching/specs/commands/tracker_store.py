"""`tracker-store` — whether this repository still keeps its specs in a tracker.

Exit 1 while it does, 0 when it is proven for every clone that it does not (`quenching.specs.proven_no`),
2 when nobody can say. An error nobody foresaw is 2 as well, by the guard `_no_answer` of `assets/bin/cq`, which covers the whole command. It opens no spec store, so it also answers
where every other verb refuses one."""
from __future__ import annotations

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter
from quenching.specs.legacy.probe import tracker_store
from quenching.specs.proven_no import names_own_store, on_known_forge, prove_no, refuse_unreadable

SAID = {
    "declared": "the configuration names {provider} as the store of the specs",
    "found": "{provider} holds {count} spec(s) the `quenching` branch does not",
    "git": "the configuration names the git store",
    "migrated": "the `quenching` branch records that the specs were moved to it",
    "none": "no spec was found in a tracker",
    "postgres": "the configuration names the Postgres store",
}


def cmd_tracker_store(args, root: str, out: Emitter) -> int:
    try:
        refuse_unreadable(root)
        answer = tracker_store(root)
        if not answer["inUse"]:
            nothing_left = answer["reason"] == "none"       # the tracker of a known forge was asked
            prove_no(root, declares=names_own_store, tracker_empty=lambda: nothing_left,
                     owes_nothing=lambda store: store.migration_record() is not None
                     or nothing_left and on_known_forge(root))
    except BackendRefusal as refused:
        return out.emit_err(args.json, {**refused.err, "exit": 2})
    said = SAID[answer["reason"]].format(**answer)
    if answer["inUse"]:
        said += "\nmove them with: cq specs migrate --to git --write"
    out.emit(args.json, answer, f"tracker store in use: {'yes' if answer['inUse'] else 'no'} — "
                                + said)
    return 1 if answer["inUse"] else 0
