"""What a composite still asks for (spec 2860): its items, and what an abandoned feature below it
still lists. `parse.epics.still_open` reads the result; which story still counts is
`ScopeIndex`'s rule (spec 2844)."""
from __future__ import annotations

from quenching.specs.commands import epic as epic_commands
from quenching.specs.config import load_config
from quenching.specs.members import read_members
from quenching.specs.milestone_scope import ScopeIndex, read_infos
from quenching.specs.parse.epics import _groups, derive_epic, parse_items
from quenching.specs.parse.refs import is_remote
from quenching.specs.schema import is_abandoned


def derive(backend, info: dict, members: dict, unreadable, root: str | None, states: dict) -> dict:
    """`derive_epic` over `states` (the caller's PR lookup of `members`), with `under`: an item row per story an abandoned feature still lists."""
    derived = derive_epic(info, members, states, unreadable)
    under = _under(backend, info, members, root) if _abandons(backend, members, root) else []
    if under:
        derived["under"] = under
        derived["groups"] = _groups(info, derived["items"], under)
    return derived


def _abandons(backend, members: dict, root: str | None) -> bool:
    """Whether an abandoned composite sits anywhere below: only then is the whole store read."""
    seen, level = set(members), members
    while level:
        below = []
        for info in level.values():
            if info is None or not (items := parse_items(info)):
                continue
            if is_abandoned(info.get("phase"), info["frontmatter"].get("outcome")):
                return True
            below += [str(i["spec"]) for i in items if i["spec"] and not is_remote(str(i["spec"]))]
        wanted = [k for k in dict.fromkeys(below) if k not in seen]
        seen.update(wanted)
        level = read_members(backend, wanted, root)[0] if wanted else {}
    return False


def _under(backend, info: dict, members: dict, root: str | None) -> list[dict]:
    """The stories reached only through an abandoned feature, each with the wave of the item of
    `info` it hangs under and the label path to it."""
    eid = str(info["id"])
    index = ScopeIndex({**read_infos(backend), eid: info}, load_config(root))
    specs, passed = index.composition(eid)
    direct = {str(i["spec"]) for i in parse_items(info)}
    wanted = {k for k in specs if index.is_story(k)} - direct
    listed = [str(i["spec"]) for h in passed for i in parse_items(index.infos[h]) if i["spec"]]
    wanted |= {k for k in listed if not is_remote(k) and k not in index.infos
               and not any(index.moved(h, k) for h in passed)}
    far, unreadable = read_members(backend, [k for k in listed if is_remote(k)], root)
    known = {**index.infos, **far}
    states = epic_commands.pr_states({k: known[k] for k in {*wanted, *far} if known.get(k)}, root)
    rows: list[dict] = []
    seen: set[str] = set()

    def walk(holder: str, path: str, group: int, abandoned: bool) -> None:
        derived = derive_epic(index.infos[holder], known, states, unreadable)
        for item in derived["items"]:
            key = str(item["spec"])
            label = f"{path}.{item['label']}" if path else item["label"]
            wave = group if path else item["group"]
            if key in seen or (not is_remote(key) and index.moved(holder, key)):
                continue
            seen.add(key)
            if abandoned and (key in wanted or key in far):
                rows.append({**item, "label": label, "group": wave})
            elif key in index.members:
                walk(key, label, wave, abandoned or key in passed)

    walk(eid, "", 0, False)
    return rows
