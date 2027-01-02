"""`cq specs move-store` — take every spec of a repository from git to Postgres, or back.

A dry run unless `--write`. The order is what makes a stop safe, and each run reads where the last one
stopped from the two stores themselves:

1. the source is read whole, and the version it had is kept;
2. the destination takes all of it in one write, marked `receiving`, which every other verb refuses;
3. it is read back and compared, every byte of every path;
4. the source is marked `moved`, in one attempt that holds only while it is at the version of step 1;
5. the destination opens;
6. the repository's file names it.

There is never a moment with two open stores. Between 4 and 5 there is none, and a new run ends it."""
from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import time

from quenching.common import store_mark
from quenching.common.config import (DEFAULT_PROVIDER, config_name, find_repo_root, governed_checkouts, load_config,
                                     repository_document, store_declaration)
from quenching.common.dates import today
from quenching.common.io import write_text
from quenching.common.output import FINDINGS, OK, shell_line
from quenching.specs import claims
from quenching.specs.activity import is_event_path
from quenching.specs.backends import config_refusal, lost_in_head, lost_store, retired_refusal
from quenching.specs.backends.base import BackendRefusal, require_store_writes
from quenching.specs.backends.git import STORE_BRANCH, discard_lines, open_git_to_move
from quenching.specs.backends.tree import (ARTIFACTS_DIR, CONFIG_PATH, COUNTER_PATH, MOVED_STATE, OPEN_STATE,
                                           RECEIVING_STATE, STORE_KINDS, TreeBackend, Whole, _path_owner, _spec_id,
                                           blob_id, closed_store)
from quenching.specs.commands.migrate import _with_backend
from quenching.specs.commands.output import Emitter

SHOWN = 20
BRANCH = f"the `{STORE_BRANCH}` branch"
NAMES = {"git": BRANCH, "postgres": "the Postgres database"}


def command(to: str, *more: str) -> str:
    return shell_line(["cq", "specs", "move-store", "--to", to, *more])


def refuse(code: str, message: str, **extra) -> BackendRefusal:
    return BackendRefusal({"code": code, "exit": 2, "message": message, **extra})


#: What a refusal says of its one write or read, which is not what a move had done by then.
NOTHING_DONE = re.compile(r"(?:\s*[;,.—])?\s*\b(?:nothing|no spec) was (?:read or written|written|moved|sent)"
                          r"(?:, and nothing is queued)?", re.IGNORECASE)


def without_claim(message: str) -> str:
    return NOTHING_DONE.sub("", message).rstrip(" .;")


def named(paths) -> str:
    """Some of `paths`, each spec by its id."""
    paths = sorted(paths, key=lambda path: (_spec_id(path) is None, _spec_id(path) or 0, path))
    said = [path if (ident := _spec_id(path)) is None else f"spec {ident}" for path in paths]
    return ", ".join(said[:SHOWN]) + (f" and {len(said) - SHOWN} more" if len(said) > SHOWN else "")


# -- what a store holds ---------------------------------------------------------- #
def prints(files: dict[str, bytes]) -> dict[str, str]:
    """`path -> blob id` of everything but the counter, which a store may raise and nobody wrote. It is
    made here, because a repository with another hash names its own blobs otherwise."""
    return {path: blob_id(raw) for path, raw in files.items() if path != COUNTER_PATH}


def differing(left: dict, right: dict) -> list[str]:
    return sorted(path for path in left.keys() | right.keys() if left.get(path) != right.get(path))


def listed(mark: dict) -> dict[str, str] | None:
    """The `path -> blob id` of a mark, or None for one that holds no list."""
    held = mark.get("paths")
    return {path: version for path, version in held.items() if path != COUNTER_PATH} \
        if isinstance(held, dict) else None


def late_writes(held: Whole) -> list[str]:
    """The paths of a closed store that are not as its mark left them: an older `cq` wrote them."""
    left = listed(held.mark)
    return [] if left is None else differing(left, prints(held.files))


def token(mark: dict) -> str | None:
    """The token of the moves between two stores, which both keep, the open one too."""
    held = mark.get("move")
    return held if isinstance(held, str) and held else None


def written_late(root: str) -> tuple[list[str], str]:
    """`(paths, the ref that holds them)` of what reached the branch after its specs moved; no paths for a
    branch that is not marked as left, or that nobody can read now."""
    store, refusal = open_git_to_move(root)
    if refusal:
        return [], ""
    try:
        held = store.read_whole(texts=False)
        if held.state != MOVED_STATE or (left := listed(held.mark)) is None:
            return [], ""
        now = {path: version for path, version in held.versions.items() if path != COUNTER_PATH}
        if any(len(version) != 40 for version in now.values()):    # a repository with another hash
            now = prints(store.read_whole().files)
        return differing(left, now), store.tracking_ref
    except BackendRefusal:
        return [], ""


def with_counter(files: dict[str, bytes]) -> dict[str, bytes]:
    """`files` with a counter above every id. The branch works it out from its specs when it has none;
    a database gives the number it holds, which would be the id of a spec that is there."""
    after = max((ident for path in files if (ident := _spec_id(path)) is not None), default=0) + 1
    text = files.get(COUNTER_PATH, b"").strip()
    if after == 1 or text.isdigit() and int(text) >= after:
        return files
    return {**files, COUNTER_PATH: b"%d\n" % after}


# -- the repository's file ---------------------------------------------------------- #
def with_backend(text: str, name: str) -> str:
    """The JSON object `text` naming the store `name`, and not one other character changed: the key
    is put first where there is none."""
    try:
        return _with_backend(text, name)
    except ValueError as refused:
        document = json.loads(text)         # a file nobody can read stays as it is
        if not isinstance(document, dict) or "backend" in document:
            raise refused
    at = text.index("{") + 1
    gap = re.match(r"\s*", text[at:]).group()
    return f'{text[:at]}{gap}"backend": {json.dumps(name)}{"," if document else ""}{gap or " "}{text[at + len(gap):]}'


def planned_file(root: str, to: str) -> tuple[str, str, str]:
    """`(path, text, declared)`: the repository's file as it would be naming `to`, and the store it names now;
    or the refusal of one this command could not write, which is known before the first step."""
    document, info, unread = repository_document(root)
    if unread:
        raise BackendRefusal(unread)
    name = config_name(info["path"])
    if info["name"] != DEFAULT_PROVIDER:
        why = f"the configuration comes from the `{info['name']}` provider, not a file"
    elif not info["present"] or info["unparseable"]:
        why = f"{name} is not there, or cannot be read"
    else:
        path = info["path"]
        try:
            with open(path, encoding="utf-8", newline="") as handle:
                text = handle.read()
            after = with_backend(text, to)
            if not (os.access(path, os.W_OK) and os.access(os.path.dirname(os.path.realpath(path)), os.W_OK)):
                raise OSError("it cannot be written")
            if store_declaration(json.loads(after)) != to:
                raise ValueError("it would still name another store")
            return path, after, store_declaration(document)
        except (OSError, ValueError, RecursionError) as cause:
            why = f"{name}: {getattr(cause, 'strerror', None) or cause}"
    raise refuse("sp-move-config", f"the move ends by naming the `{to}` store in the repository's file, and "
                 f"cannot: {why}; nothing was written", why=why)


# -- the two stores ------------------------------------------------------------------ #
@contextlib.contextmanager
def both_stores(root: str, write: bool):
    """`{kind: store}`, each an instance that reads and writes a closed store too."""
    from quenching.specs.backends.postgres import open_postgres_to_move   # a git repository seldom loads it
    database, refusal = open_postgres_to_move(root, write)
    if refusal:
        if refusal.get("key") == "specs.store.postgres":
            refusal = {**refusal, "message": "a move needs to know the database: declare `specs.store.postgres` "
                       "(host, database, repository) in the repository's file, prepare it with `cq specs "
                       "database prepare --write`, and run this again. No spec was read or written"}
        raise BackendRefusal(refusal)
    try:
        branch, refusal = open_git_to_move(root)
        if refusal:
            raise BackendRefusal(refusal)
        yield {"git": branch, "postgres": database}
    finally:
        database.close()


def unsent(branch: TreeBackend) -> dict | None:
    """What waits in this clone for the branch, by name."""
    pending = branch.pending_state()
    if pending is None:
        return None
    what = [f"spec {ident}" for ident in pending["specs"]] + list(pending["artifacts"])
    return {**pending, "what": what or ["the configuration"]}


def live_claims(root: str, kind: str, store: TreeBackend, files: dict[str, bytes]) -> list[dict]:
    """The builds under way on the store that is left, each of which would stamp it."""
    if kind == "postgres":
        from quenching.specs.backends.postgres import PostgresClaims
        door = PostgresClaims(store)
    else:
        door = claims.Store(root)
    closed = {str(ident) for path in files if "/archive/" in path and (ident := _spec_id(path)) is not None}
    try:
        held, at = door.read_all(), door.now()
    except claims.ClaimError as refused:
        raise refuse(refused.code or "sp-claim-unread", f"whether a build is under way could not be read: "
                     f"{refused}; nothing was moved") from None
    views = [{**claims.view(lease, "", at, claims.canonical(name) in closed), "spec": claims.canonical(name)}
             for name, (_, lease) in held.items()]
    return [view for view in views if view["live"]]


class Move:
    def __init__(self, root: str, to: str, stores: dict[str, TreeBackend]) -> None:
        self.root, self.to = root, to
        self.left = next(kind for kind in STORE_KINDS if kind != to)
        self.stores = stores
        self.source, self.destination = stores[self.left], stores[to]
        self.token = ""         # of this move: the one the source keeps, else a new one

    def _after_the_copy(self, refused: BackendRefusal, left: bool, opening: bool) -> BackendRefusal:
        """A refusal met once the copy is there: it says where things stand by the step the move reached."""
        source = f" and {NAMES[self.left]} is marked as moved" if left else ""
        if opening and refused.err.get("code") in ("sp-pg-unanswered", "sp-git-push-unanswered"):
            heard = without_claim(refused.err["message"].split("; whether ", 1)[0])
            return BackendRefusal({**refused.err, "message": (
                f"{heard}; {NAMES[self.to]} holds a copy of the specs{source}, and whether it opened is not "
                f"known: run `{command(self.to, '--write')}` again, which ends the move")})
        return BackendRefusal({**refused.err, "message": (
            f"{without_claim(refused.err['message'])}; {NAMES[self.to]} holds a copy of the specs and stays closed{source}; "
            f"after that repair, `{command(self.to, '--write')}` ends the move")})

    # -- what stops it ------------------------------------------------------------ #
    def guard(self, held: Whole) -> None:
        """Refuse while something of this clone or of a build would be left behind."""
        if waits := unsent(self.stores["git"]):
            remedy = shell_line(["cq", "specs", "push"]) if self.left == "git" and held.state == OPEN_STATE else \
                shell_line(["cq", "specs", "move-store", "--carry", "--write"])
            first = ""
            if self.left == "git" and store_declaration(repository_document(self.root)[0]) == "postgres":
                first = 'set `"backend": "git"` in the repository\'s file while you '     # a push asks the file
            raise refuse("sp-move-unsent", f"this clone holds writes it has not sent: {', '.join(waits['what'][:SHOWN])}"
                         f"; nothing was moved — {first}send them with `{remedy}`, or drop them, and run this again",
                         specs=waits["specs"], artifacts=waits["artifacts"], remedy=remedy)
        if live := live_claims(self.root, self.left, self.source, held.files):
            said = "; ".join(f"spec {c['spec']} by {c['label'] or c['holder']} until {c['expires']}" for c in live)
            raise refuse("sp-move-claimed", f"a build is under way and would stamp the store that is left: {said}; "
                         "nothing was moved — wait for it to end, or release its claim", claims=live)

    def _not_left_here(self) -> BackendRefusal:
        """A destination that does not keep the token of the source was not left by it."""
        name = self.stores["postgres"].repository
        return refuse("sp-move-destination-used", f"{NAMES[self.to]} was not left by the specs of "
                      f"{NAMES[self.left]}: the two keep no common token of a move, so one of them may hold "
                      f"the specs of another repository than `{name}`; nothing was written — check the "
                      "repository and the address in the repository's file")

    def _judge_destination(self, held: Whole, there: Whole) -> None:
        """Only an empty store, a stopped run, or the store the specs came from as it was left."""
        place, mark = NAMES[self.to], there.mark
        if there.state in (OPEN_STATE, None):
            if there.files:
                raise refuse("sp-move-destination-used", f"{place} already holds {len(there.files)} file(s) of this "
                             f"repository ({named(there.files)}) and nothing says they came from {NAMES[self.left]}; "
                             "nothing was written", paths=sorted(there.files)[:SHOWN])
            return
        other = mark.get("to" if there.state == MOVED_STATE else "from")
        if there.state not in (MOVED_STATE, RECEIVING_STATE) or other != self.left:
            raise closed_store(there.state, self.destination.where, mark)
        # A first move that stopped before the cut left no token on the source: its copy is taken by its kind.
        kept = token(held.mark)
        if (there.state == MOVED_STATE or kept) and (not kept or token(mark) != kept):
            raise self._not_left_here()
        if late := late_writes(there):
            out = f"delete {BRANCH} on the remote" if self.to == "git" else "empty it"
            raise refuse("sp-move-late-writes", f"{place} was written after it was left, by a `cq` that does not know "
                         f"the mark: {named(late)}; nothing was written — take what is worth keeping to "
                         f"{NAMES[self.left]}, {out}, and run this again", paths=late)

    # -- the steps ---------------------------------------------------------------- #
    def look(self) -> dict:
        """What a move would do from where the two stores are now, and the refusal of one that could not."""
        held = self.source.read_whole()
        there = self.destination.read_whole()
        report = {"held": held, "there": there, "stage": "copy"}
        self.token = token(held.mark) or secrets.token_hex(8)
        if held.state == MOVED_STATE and held.mark.get("to") == self.to:
            if there.state == OPEN_STATE:
                self._judge_arrived(held, there)
                return {**report, "stage": "name"}
            report["stage"] = "open"
            if there.state != RECEIVING_STATE or there.mark.get("from") != self.left:
                raise refuse("sp-move-destination-lost", f"{NAMES[self.left]} says its specs moved to "
                             f"{NAMES[self.to]}, which does not hold them; nothing was written — restore it, or look "
                             f"at the store it was moved to on {held.mark.get('at')}")
            if not token(held.mark) or token(there.mark) != token(held.mark):
                raise self._not_left_here()
            report["ready"] = self._is_copy(held, there)
            if not report["ready"] and (late := late_writes(held)):
                raise refuse("sp-move-late-writes", f"{NAMES[self.left]} was written after it was left: "
                             f"{named(late)}, and {NAMES[self.to]} does not hold what it held then; nothing was "
                             "written", paths=late)
            return report
        if held.state is None or held.state == OPEN_STATE and not held.files:
            raise refuse("sp-move-empty", f"{NAMES[self.left]} holds nothing of this repository, so there is nothing "
                         "to move; nothing was written")
        if held.state != OPEN_STATE:
            raise closed_store(held.state, self.source.where, held.mark)
        self._judge_destination(held, there)
        self.guard(held)
        self.destination.judge(there, with_counter(held.files))
        return report

    def _is_copy(self, held: Whole, there: Whole) -> bool:
        """Whether the closed destination may open as it is, once the source was left. What an older `cq` wrote
        on the branch since then was written on the store that comes into force, and goes with it."""
        left = listed(held.mark)
        return left is not None and (prints(there.files) == left or self.to == "git" and listed(there.mark) == left)

    def _judge_arrived(self, held: Whole, there: Whole) -> None:
        """An open destination is the one the specs went to when it keeps their token and lost no spec."""
        ids = {_spec_id(path) for path in there.files}
        gone = [path for path in listed(held.mark) or held.files if _spec_id(path) not in ids]
        if gone:
            raise refuse("sp-move-destination-lost", f"{NAMES[self.left]} says its specs moved to {NAMES[self.to]}, "
                         f"and the one the file names lacks {named(gone)}; nothing was written — check the address")
        if not token(held.mark) or token(there.mark) != token(held.mark):
            raise self._not_left_here()

    def _marked(self, state: str, files: dict[str, bytes]) -> dict:
        return {"state": state, "to" if state == MOVED_STATE else "from":
                self.to if state == MOVED_STATE else self.left, "at": today(), "move": self.token,
                "paths": prints(files)}

    def copy(self, held: Whole, there: Whole) -> Whole | None:
        """Steps 2 and 3: the destination as read back, equal to `held` in every byte; None when somebody
        else is filling it."""
        wanted = with_counter(held.files)
        if not self.destination.put_once(there, self._marked(RECEIVING_STATE, wanted), wanted):
            return None
        back = self.destination.read_whole()
        if back.state != RECEIVING_STATE:
            return None
        if wrong := differing(back.files, wanted):
            raise refuse("sp-move-differs", f"{NAMES[self.to]} does not give back what it was given: {named(wrong)}; "
                         f"it stays closed and {NAMES[self.left]} stays in force", paths=wrong)
        return back

    def cut(self, held: Whole) -> bool:
        """Step 4, in one attempt and never again over a newer state."""
        self.guard(held)
        return self.source.put_once(held, self._marked(MOVED_STATE, held.files))

    def open(self, back: Whole) -> bool:
        move = token(back.mark)
        return self.destination.put_once(back, {"state": OPEN_STATE, "move": move} if move else None)

    def run(self) -> dict:
        """From wherever the stores are to an open destination. What changed under it is tried once more."""
        changed: list[str] = []
        for _ in range(2):
            seen = self.look()
            held, there = seen["held"], seen["there"]
            if seen["stage"] == "name":
                return seen
            if seen.get("ready"):
                back = there
            elif (back := self.copy(held, there)) is None:
                continue
            left = seen["stage"] != "copy"          # whether the source is marked by now
            opening = False
            try:
                if not left and not self.cut(held):
                    changed = differing(held.versions, self.source.read_whole(texts=False).versions)
                    changed = [path for path in changed if not is_event_path(path)] or changed
                    continue
                left = opening = True
                if self.open(back):
                    return seen
            except BackendRefusal as refused:
                raise self._after_the_copy(refused, left, opening) from None
        what = f": {named(changed)}" if changed else ""
        raise refuse("sp-move-busy", f"somebody else went on writing while the specs were copied{what}; "
                     f"{NAMES[self.to]} stays closed, and the next run replaces what it has — run it again when "
                     "nobody writes", paths=changed)


# -- what waited in another clone ------------------------------------------------------- #
def carry(root: str, write: bool) -> dict:
    """Apply to the database what this clone had not sent to the branch. Each write lands over the document
    it was made from, and one over a document that changed stays here, beside the other text."""
    _judge_repository(root, "postgres")
    with both_stores(root, write) as stores:
        branch, database = stores["git"], stores["postgres"]
        left, there = branch.read_whole(texts=False), database.read_whole(texts=False)
        if left.state != MOVED_STATE or left.mark.get("to") != "postgres" or there.state != OPEN_STATE:
            raise refuse("sp-move-carry-nowhere", f"{BRANCH} is not one that was left for an open Postgres "
                         "database, so nothing is carried: what waits for a branch in force goes with "
                         "`cq specs push`")
        if not token(left.mark) or token(there.mark) != token(left.mark):
            raise Move(root, "postgres", stores)._not_left_here()
        for _ in range(3):
            waits = unsent(branch)
            waiting = database.over_one_revision(
                lambda: branch.waiting_over(database.standing())) if waits else None
            report = {"ok": True, "dryRun": not write, "waiting": waits["what"] if waits else [], "carried": [],
                      "conflicts": waiting["conflicts"] if waiting else [], "remedy": None}
            if waiting is None:
                return report
            kept = {f"spec {conflict['id']}" for conflict in report["conflicts"]}
            landed = _named_by(path for path, raw in waiting["changes"].items() if raw != b"")
            report["carried"] = [what for what in waits["what"] if what in landed - kept]
            if kept:
                report.update(ok=False, code="sp-move-carry-conflict")
            if not write:
                return report
            if not database.land_waiting(waiting["changes"], waiting["seen"]):
                continue
            if not branch.settle(waiting):
                raise refuse("sp-move-busy", "what waited is in the database, and this clone wrote something more "
                             "meanwhile: run it again")
            if kept:
                report["remedy"] = shell_line(["git", "update-ref", "-d", branch.pending_ref])
            return report
    raise refuse("sp-move-busy", "the specs went on changing while the writes were carried; nothing was lost, and "
                 "they still wait in this clone: run it again")


def _named_by(paths) -> set[str]:
    """What `unsent` calls the things these paths belong to."""
    found = set()
    for path in paths:
        if (ident := _path_owner(path)) is not None:
            found.add(f"spec {ident}")
        if path.startswith(ARTIFACTS_DIR + "/"):
            found.add(path[len(ARTIFACTS_DIR) + 1:])
        if path == CONFIG_PATH:
            found.add("the configuration")
    return found


def _carry_lines(said: dict) -> str:
    if not said["waiting"]:
        return "nothing waits in this clone"
    lines = [("would carry" if said["dryRun"] else "carried") + " to the Postgres database: "
             + (", ".join(said["carried"]) or "nothing")]
    for conflict in said["conflicts"]:
        lines.append(f"spec {conflict['id']} changed there too, so its write stays in this clone:"
                     + discard_lines((conflict["id"], entry) for entry in conflict["discards"]))
    if said["remedy"]:
        lines.append("read both texts, apply what is missing by the ordinary verbs, and then drop what stayed "
                     f"with `{said['remedy']}`")
    if said["dryRun"]:
        lines.append("nothing was written — pass --write to carry them")
    return "\n".join(lines)


# -- the command ----------------------------------------------------------------------- #
OLD_CLONES = ("a clone whose `cq` is 14.4.0 or older does not know the mark and can still write to the branch: "
              f"upgrade those clones, or protect `{STORE_BRANCH}` on the host against every push. `cq specs doctor` "
              "names what is written there after the move")
NO_VIEWS = ("the views of `quenching_v1` are empty of this repository from then on: they show the open "
            "repositories alone, and `quenching_v1.repository` gives the state of each")


def _judge_repository(root: str, to: str) -> None:
    """What every verb asks of the file before it opens a store. Only the way to git asks whether this clone
    used Postgres: the way to Postgres is how a file that lost the name gets it back."""
    envelope = load_config(root)
    document, info, _ = repository_document(root)
    if refusal := config_refusal(root, envelope):
        raise BackendRefusal(refusal)
    if store_declaration(document) == "tracker":
        raise BackendRefusal(retired_refusal(document["backend"].strip(), config_name(info["path"])))
    if refusal := (lost_store if to == "git" else lost_in_head)(root, info["present"]):
        raise BackendRefusal(refusal)


def database_named(address, repository: str) -> tuple:
    """Which database, and which repository of it: what a file has to go on naming for the move to write it."""
    return address.host, address.port, address.database, repository


def _changed_meanwhile(root: str, path: str, declared: str, to: str, used: tuple) -> str | None:
    """Why the file is no longer the one the move read, or no longer names the store it used: it is asked
    as a command would ask it now."""
    document, info, unread = repository_document(root)
    if unread:
        return unread["message"]
    name = config_name(path)
    if info["path"] != path:
        return (f"{config_name(info['path'])} is read in the place of the {name} the move read, which was not "
                "written")
    if not info["present"] or info["unparseable"]:
        return f"{name} is not there, or cannot be read"
    same = {"undeclared": "git"}
    now = store_declaration(document)
    if same.get(now, now) not in (same.get(declared, declared), to):
        return f"{name} names another store by now"
    from quenching.specs.store import postgres_address
    address, repository, refusal = postgres_address(root)
    if refusal and not str(refusal.get("key")).startswith("specs.store.postgres"):
        return without_claim(refusal["message"])        # not the file's: the login, as it was refused
    if refusal:
        return f"{name} no longer says which database the move used, `{used[-1]}`: put `specs.store.postgres` back"
    if database_named(address, repository) != used:
        return (f"{name} names another database or repository by now than the one the move used, "
                f"`{used[-1]}`: put `specs.store.postgres` back")
    return None


def _name_store(root: str, path: str, declared: str, to: str, used: tuple) -> dict:
    """Name `to` in the file as it is NOW, which the move took a while to reach: only `backend` changes. It
    is written only while it is the file read before the copy and names the database the move used."""
    try:
        why = _changed_meanwhile(root, path, declared, to, used)
        if why is None and declared != to:
            write_text(os.path.realpath(path), planned_file(root, to)[1])      # a link stays one
    except BackendRefusal as refused:
        why = refused.err.get("why") or refused.err["message"]
    except OSError as cause:
        why = f"{config_name(path)} could not be written ({cause.strerror or cause})"
    if why is None:
        return {}
    return {"ok": False, "code": "sp-move-config-not-set", "message": (
        f'the specs are in {NAMES[to]}, and {why}; set `"backend": "{to}"` in the file, or run this again')}


def move_store(root: str, to: str, write: bool) -> dict:
    began = time.monotonic()
    _judge_repository(root, to)
    path, _, declared = planned_file(root, to)
    changes = declared != to
    # Asked before the move: a file that is gone by its end no longer says which folders it governs.
    governed = governed_checkouts(find_repo_root(root)) if write else ()
    with both_stores(root, write) as stores:
        move = Move(root, to, stores)
        used = database_named(stores["postgres"].psql.address, stores["postgres"].repository)
        if write:
            require_store_writes()
        seen = move.run() if write else move.look()
        stay = stores["git"].outside_the_store(seen["held"].at) if move.left == "git" else []
    files = (seen["there"] if seen["stage"] == "name" else seen["held"]).files
    specs = [p for p in files if _spec_id(p) is not None]
    archived = sum("/archive/" in p for p in specs)
    report = {"ok": True, "from": move.left, "to": to, "dryRun": not write, "stage": seen["stage"],
              "specs": len(specs), "open": len(specs) - archived, "archived": archived, "paths": len(files),
              "bytes": sum(map(len, files.values())),
              "config": {"file": config_name(path), "set": {"backend": to}, "changes": changes, "applied": False}}
    if stay:
        report["stay"] = stay
    if write:
        failed = _name_store(root, path, declared, to, used)
        report.update(failed)
        report["config"]["applied"] = changes and not failed
    if write:       # the specs are there by now, whether or not the file could be written
        (store_mark.note if to == "postgres" else store_mark.forget)(*governed)
    if move.left == "git":
        report["olderClones"] = OLD_CLONES
    else:
        report["views"] = NO_VIEWS
    return {**report, "seconds": round(time.monotonic() - began, 1)}


def _lines(said: dict) -> str:
    here, there = NAMES[said["from"]], NAMES[said["to"]]
    size = f"{said['specs']} specs ({said['open']} open, {said['archived']} archived), {said['paths']} files, " \
           f"{said['bytes'] / 1e6:.1f} MB"
    config, key = said["config"], json.dumps(said["config"]["set"])
    if said["stage"] == "name":
        first = f"the specs are already in {there}: {size}"
    elif said["dryRun"]:
        first = f"dry run — would move {size}, from {here} to {there}"
        if said["stage"] == "open":
            first += "; a move that stopped halfway would be finished"
    else:
        first = f"moved {size}, from {here} to {there}, in {said['seconds']} s; every byte was read back and is equal"
    lines = [first]
    if config["applied"]:
        lines.append(f"set in {config['file']}: {key} — commit and merge it: until it reaches another branch or "
                     "clone, `cq` there refuses and says so")
    elif config["changes"]:
        lines.append(f"{'apply' if not said['dryRun'] else 'would set'} in {config['file']}: {key}")
    if said.get("message"):
        lines.append(f"{said['code']}: {said['message']}")
    if said.get("stay"):
        lines.append(f"left on {BRANCH}, not part of the store and not moved: {', '.join(said['stay'][:SHOWN])}"
                     + (f" and {len(said['stay']) - SHOWN} more" if len(said["stay"]) > SHOWN else ""))
    for note in ("olderClones", "views"):
        if said.get(note):
            lines.append(said[note])
    if said["dryRun"]:
        lines.append("nothing was written — pass --write to move them")
    return "\n".join(lines)


def cmd_move_store(args, root: str, out: Emitter) -> int:
    try:
        said = carry(root, args.write) if args.carry else move_store(root, args.to, args.write)
    except BackendRefusal as refused:
        return out.emit_err(args.json, refused.err)
    out.emit(args.json, said, (_carry_lines if args.carry else _lines)(said))
    return OK if said["ok"] else FINDINGS
