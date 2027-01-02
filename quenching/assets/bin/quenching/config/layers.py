"""The layers a writer may change: each one read as a document with a version, changed in memory and saved whole.

`user` is the person's file, `project` the repository's, `local` this checkout's and `branch` the specs namespace of the
store branch's `quenching.json`. A plan applies every change to its layers, answers the diff and the version of each, and
`save` writes only over the version it was given: a file that changed since is refused before the first write. The branch
goes first, because it is the one write a remote can refuse.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from quenching.common.config import (DEFAULT_PROVIDER, PROVIDER_ENV, active_provider, config_name_for, config_path,
                                     find_repo_root, keeps_own_store, local_config_path, posix_path, repository_document,
                                     user_config_path)
from quenching.common.io import duplicate_keys_message, keep_eol, loads_noting_duplicates, write_text
from quenching.config.schema import LAYERS_OF, REGISTRY, layers_of, validate
from quenching.config.seed import blocked_node, declares, set_leaf, unset_leaf

LAYERS = ("user", "project", "branch", "local")
STORE_PATH = "quenching:quenching.json"
#: Kept as elements of the store branch, each with its verb: a list written there would lose their history.
ELEMENTS = {"specs.milestones": "milestone-set", "specs.okrs": "okr-set", "specs.projects": "project-set"}
#: Who holds which role and what each role may do: no agent's run writes them.
ROLE_KEYS = ("specs.people", "specs.rolePolicy")
PRIVATE = "(private)"


class Refused(Exception):
    """A write that does not happen: the refusal as a verb prints it."""

    def __init__(self, err: dict) -> None:
        super().__init__(err["message"])
        self.err = err


@dataclass(frozen=True)
class Key:
    """What a write checks of one key, of the registry or of an extension."""

    layers: tuple[str, ...]
    fits: Callable[[object], tuple[object, str | None]]
    scope: str = ""


@dataclass
class Layer:
    """One layer as it is now. `document` is changed in place; `text` and `version` stay what was read."""

    name: str
    path: str
    text: str
    document: dict
    version: str
    before: dict = field(default_factory=dict)

    def rendered(self) -> str:
        return keep_eol(self.path, json.dumps(self.document, indent=2, ensure_ascii=False) + "\n") \
            if self.name != "branch" else json.dumps(self.document, indent=2, ensure_ascii=False) + "\n"


def _version(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def key_of(key: str, extra: Mapping[str, Key] | None = None) -> Key | None:
    if extra and key in extra:
        return extra[key]
    if key not in REGISTRY:
        return None
    return Key(layers_of(key), lambda value: validate(key, value), REGISTRY[key]["scope"])


def _store(root: str):
    """`(backend, specs namespace)` of the store branch, or a refusal: a namespace that could not be read is never taken
    for an empty one."""
    from quenching.specs.backends import declared_store, held_config   # deferred: the specs pillar is heavy
    document, _, _ = repository_document(root)
    backend, err = declared_store(root) if keeps_own_store(document) else (None, {})
    if err and err.get("code", "").startswith(("sp-pg-", "sp-store-", "sp-credential-")):
        raise Refused({key: value for key, value in err.items() if key != "exit"})
    if backend is None or not hasattr(backend, "update_config"):
        raise Refused({"code": "cq-config-no-branch", "message": "this repository keeps no configuration on a store branch",
                       "remedy": "write it with --layer project"})
    held, unread = held_config(root)
    if unread:
        raise Refused({"code": "cq-config-branch-unread", "message": unread["message"], "remedy": "run it again"})
    return backend, held


def provider_refusal(root: str, what: str) -> dict | None:
    """Why the repository's file is not the one to read and write now: another provider answers for it, and would not get
    the write."""
    provider, refusal = active_provider()
    if provider is None or provider.name == DEFAULT_PROVIDER:
        return refusal if provider is None else None
    return {"code": "cq-config-provider-not-file", "provider": provider.name,
            "message": f"{what} works on {config_name_for(root)}, and {PROVIDER_ENV}={provider.name} is active",
            "remedy": f"unset {PROVIDER_ENV} to use the file, or change the configuration through {provider.name}"}


def open_layer(root: str, name: str) -> Layer:
    """The layer as it is, or a refusal over a file that cannot be rewritten without losing something."""
    if name == "branch":
        held = {"specs": _store(root)[1]}
        text = json.dumps(held, indent=2, ensure_ascii=False) + "\n" if held["specs"] else ""
        return Layer(name, STORE_PATH, text, json.loads(json.dumps(held)), _version(text), held)
    if name == "project" and (why := provider_refusal(root, "the project layer")) is not None:
        raise Refused(why)
    repo = find_repo_root(root)
    path = {"user": user_config_path, "project": lambda: config_path(repo),
            "local": lambda: local_config_path(repo)}[name]()
    if not os.path.isfile(path):
        return Layer(name, path, "", {}, _version(""))
    broken, duplicates, document, text = "", [], None, ""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        document, duplicates = loads_noting_duplicates(text)
    except UnicodeDecodeError:
        broken = "not UTF-8"
    except (OSError, json.JSONDecodeError) as exc:
        broken = str(exc)
    if not isinstance(document, dict):
        raise Refused({"code": "cq-config-unparseable", "config": path,
                       "message": f"{path} is not a JSON object: {broken or 'not a JSON object'}",
                       "remedy": "fix the file by hand; set never rewrites a file it cannot read"})
    if duplicates:
        raise Refused({"code": "cq-config-duplicate-key", "config": path, "keys": duplicates,
                       "message": duplicate_keys_message(path, duplicates)
                       + "; rewriting the file would delete the earlier one",
                       "remedy": "join the declarations of each key into one, then run it again"})
    return Layer(name, path, text, document, _version(text), json.loads(json.dumps(document)))


#: Where the credential of each tool comes from and which hosts it may go to: a person's to write, in the user layer.
CREDENTIAL = "specs.credential"


def _credential(document: dict):
    specs = document.get("specs")
    return specs.get("credential") if isinstance(specs, dict) else None


def _agents_credential(key: str) -> dict | None:
    """The refusal of a write of the credential in an agent's run, or None for a person."""
    from quenching.specs.roles import is_agent_run   # deferred: the specs pillar is heavy
    if not is_agent_run():
        return None
    return {"code": "cq-config-role-agent", "key": key,
            "message": f"{key} says where your credential comes from and where it may be sent, and an agent's run "
                       "does not change it",
            "remedy": f"a person runs `cq config set` or `cq config unset` of {key} with `--layer user`, in a "
                      "terminal of theirs, with no agent"}


def barred(key: str, layer: str, unset: bool, known: Key | None) -> dict | None:
    """The refusal of a layer the key is not written in. `unset` stays open where a declaration may already be."""
    if key in ROLE_KEYS:
        from quenching.specs.roles import is_agent_run   # deferred: the specs pillar is heavy
        if is_agent_run():
            return {"code": "cq-config-role-agent", "key": key,
                    "message": f"{key} says who may write what, and an agent's run does not change it",
                    "remedy": "a person runs it in a terminal of theirs, with no agent"}
    if layer == "user" and (key == "specs" or key == CREDENTIAL or key.startswith(CREDENTIAL + ".")) \
            and (why := _agents_credential(key)):
        return why
    if layer == "branch" and key in ELEMENTS:
        return {"code": "cq-config-elements", "key": key,
                "message": f"on the store branch each entry of {key} has a file and a history of its own",
                "remedy": f"cq specs {ELEMENTS[key]}"}
    if known is None or layer in known.layers or (unset and layer in ("user", "local")):
        return None
    if known.scope == "private" and layer == "project":
        return None if unset else {
            "code": "cq-config-scope-private", "key": key,
            "message": f"{key} is a private key: the versioned file would publish where the file it names is",
            "remedy": "write it with --layer local"}
    if known.scope == "project" and layer == "local":
        return {"code": "cq-config-scope-project", "key": key,
                "message": f"{key} is a project key: the team's contract, which the local layer cannot set",
                "remedy": "write it with --layer project"}
    return {"code": "cq-config-scope", "key": key,
            "message": f"{key} is not written in the {layer} layer",
            "remedy": f"write it in one of: {', '.join(known.layers)}"}


def change(layer: Layer, key: str, value=None, unset: bool = False) -> tuple[bool, object]:
    """Set or remove `key` in the document of `layer`: `(changed, previous)`."""
    # names the node and never its value, which may be private
    if (node := blocked_node(layer.document, key)) is not None:
        raise Refused({"code": "cq-config-path-not-object", "config": layer.path, "node": node,
                       "message": f"{node} in {layer.path} is not an object, so {key} cannot be "
                                  f"{'unset' if unset else 'set'} under it; nothing was written",
                       "remedy": f"fix {node} by hand, then run it again"})
    if unset:
        return unset_leaf(layer.document, key)
    was = declares(layer.document, key)
    previous = set_leaf(layer.document, key, value)
    return not was or previous != value, previous


def _each_text(value, change: Callable[[str], str]):
    """`value` with `change` applied to every string in it, the names of its objects too."""
    if isinstance(value, dict):
        return {change(name): _each_text(held, change) for name, held in value.items()}
    if isinstance(value, list):
        return [_each_text(held, change) for held in value]
    return change(value) if isinstance(value, str) else value


def save(root: str, layer: Layer) -> None:
    """Write `layer`, refusing over anything but the version it was read at."""
    changed = Refused({"code": "cq-config-changed", "config": layer.path,
                       "message": f"{layer.path} changed after it was read; nothing was written there",
                       "remedy": "review it again"})
    if layer.name == "branch":
        from quenching.common.leak import guard_store_write
        from quenching.specs.backends.base import BackendRefusal

        def apply(specs: dict) -> dict:
            if specs != (layer.before.get("specs") or {}):
                raise changed
            # the branch is published: each new text, a name of an entry included, passes the leak gate of the store,
            # and one it held already stays
            held: set[str] = set()
            _each_text(specs, lambda said: held.add(said) or said)
            return _each_text(layer.document.get("specs") or {}, lambda said: said if said in held else
                              guard_store_write(said, find_repo_root(root), None, BackendRefusal))
        try:
            _store(root)[0].update_config(apply)
        except BackendRefusal as refused:
            raise Refused(refused.err) from None
        return
    # every door that writes the user layer passes here, one that did not ask `barred` included
    if layer.name == "user" and _credential(layer.document) != _credential(layer.before) \
            and (why := _agents_credential(CREDENTIAL)):
        raise Refused(why)
    now = open_layer(root, layer.name)
    if now.version != layer.version:
        raise changed
    os.makedirs(os.path.dirname(layer.path), exist_ok=True)
    write_text(layer.path, layer.rendered())


def _shown(layer: Layer) -> tuple[str, str]:
    """The text before and after for a person to read; a private value a versioned file declares is not repeated."""
    before, after = layer.text, layer.rendered() if layer.document else ""
    if layer.name == "project" and any(_private(layer.before)):
        before, after = (json.dumps(_masked(document), indent=2, ensure_ascii=False) + "\n" if document else ""
                         for document in (layer.before, layer.document))
    return before, after


def _private(document: dict) -> list[str]:
    return [key for key, spec in REGISTRY.items() if spec["scope"] == "private" and declares(document, key)]


def _masked(document: dict) -> dict:
    hidden = json.loads(json.dumps(document))
    for key in _private(document):
        set_leaf(hidden, key, PRIVATE)
    return hidden


def diff(layer: Layer) -> list[dict]:
    """The lines of the change with three of context: `{op: " " | "+" | "-" | "@", text}`, `@` being lines left out."""
    before, after = _shown(layer)
    rows = list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=3))[2:]
    if rows and rows[0].startswith(("@@ -1", "@@ -0")) and not rows[0][5:6].isdigit():
        rows = rows[1:]
    return [{"op": row[0], "text": "" if row[0] == "@" else row[1:]} for row in rows]


def plan(root: str, changes: list[dict], extra: Mapping[str, Key] | None = None) -> tuple[list[Layer], list[dict]]:
    """`(layers changed, errors)` of `changes`, each `{key, layer, action, value}`, all judged and none written. A layer
    nothing changes in is left out."""
    layers: dict[str, Layer] = {}
    errors: list[dict] = []
    moved: set[str] = set()
    for item in changes:
        key, name, unset = item["key"], item["layer"], item["action"] == "unset"
        try:
            known = key_of(key, extra)
            if known is None:
                raise Refused({"code": "cq-config-key-unknown", "key": key,
                               "message": f"{key} is not a configuration key",
                               "remedy": "`cq config schema` lists every key"})
            if why := barred(key, name, unset, known):
                raise Refused(why)
            value = None
            if not unset:
                value, reason = known.fits(item.get("value"))
                if reason:
                    raise Refused({"code": "cq-config-value-invalid", "key": key, "message": reason})
            if name not in layers:
                layers[name] = open_layer(root, name)
            if change(layers[name], key, value, unset)[0]:
                moved.add(name)
        except Refused as refused:
            errors.append({**refused.err, "key": key, "layer": name})
    return [layers[name] for name in ("branch", "user", "project", "local") if name in moved], errors


def shown_path(layer: Layer) -> str:
    return posix_path(layer.path)


__all__ = ["ELEMENTS", "LAYERS", "LAYERS_OF", "Key", "Layer", "Refused", "barred", "change", "diff", "key_of", "open_layer",
           "plan", "provider_refusal", "save", "shown_path"]
