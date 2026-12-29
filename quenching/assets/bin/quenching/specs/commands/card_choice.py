"""`card-choice` — whether a person still has to say if the specs of this repository keep their cards.

Exit 1 while the choice is owed, 0 when it is proven for every clone that it is not
(`quenching.specs.proven_no`), 2 when the store is refused or cannot be read, or nothing proves it."""
from __future__ import annotations

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.cards import card_choice, carded, declared_card
from quenching.specs.commands.output import Emitter
from quenching.specs.config import repository_values
from quenching.specs.proven_no import prove_no, refuse_unreadable

SAID = {
    "undeclared": "{count} spec(s) have a tracker card and `specs.card.provider` is not declared: "
                  "declare `github` to keep the cards, or `none` to stop them",
    "declared": "`specs.card.provider` is declared as {provider}",
    "no-github": "`origin` is not a GitHub repository",
    "no-card": "no spec has a tracker card",
}
NO_STORE = {"owed": False, "provider": None, "reason": "no-card", "count": 0}


def _answer(root: str) -> dict:
    refuse_unreadable(root)
    try:
        answer = card_choice(root)
    except BackendRefusal as refused:
        if refused.err.get("code") != "sp-git-no-remote":
            raise
        answer = NO_STORE
    if not answer["owed"]:
        prove_no(root, declares=lambda document: bool(declared_card(repository_values(document))),
                 owes_nothing=lambda store: bool(declared_card(store.read_config())) or not carded(store))
    return answer


def cmd_card_choice(args, root: str, out: Emitter) -> int:
    try:
        answer = _answer(root)
    except BackendRefusal as refused:
        return out.emit_err(args.json, {**refused.err, "exit": 2})
    out.emit(args.json, {"ok": True, **answer},
             f"card choice owed: {'yes' if answer['owed'] else 'no'} — "
             + SAID[answer["reason"]].format(**answer))
    return 1 if answer["owed"] else 0
