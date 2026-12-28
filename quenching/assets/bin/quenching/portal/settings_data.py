"""The data behind the portal's Configuração panel.

Moved from `specs/portal_settings.py` (spec 2694), which spec 2695 removed with the old portal.

The read shows the SAME carrier `cq config schema --values` prints (`config.schema_payload`), so
the terminal, the OpenCode page and the portal never drift; it writes nothing.

`guide_payload` is what the screen draws the keys with: the groups, sections and parts, the editor of each and its words
in the language of the request. The settings the extensions declare (`settings.py`) join both, in the same shape.

`apply_payload` (spec 3250) takes every change staged on the screen at once, in any of the four layers. It answers the
lines that change in each file, the version each was read at and what is wrong with each change; with `confirm: true` and
those versions it writes, the branch first, and refuses before the first write when a file is another one by then.

`write_payload` (decision D4 of epic 732) changes one key and runs `cq config set|unset` in process, so the registry's
validation, the scope rule and the layer files are the CLI's own. Only the `project` and `local`
layers are open. Without `confirm: true` it answers the preview (`dryRun`: the previous value, the
new one and the file) and writes nothing; with it and `expected` (that previous value) the key is written, unless
the layer holds something else by then.
"""
from __future__ import annotations

import contextlib
import io
import json
import threading
from argparse import Namespace
from collections.abc import Mapping
from typing import Any

# `redirect_stdout` is global to the process: every in-process verb the portal runs holds this lock.
STDIO_LOCK = threading.Lock()
LAYERS = ("project", "local")
ACTIONS = ("set", "unset")
#: How many changes one review takes: more than every key in every layer.
MAX_CHANGES = 1000
# A refusal the human can fix by changing the request is a 400; the rest is a state conflict.
BAD_REQUEST = ("cq-config-key-unknown", "cq-config-value-invalid", "cq-config-scope-project",
               "cq-config-scope-private")


def settings_payload(root: str, query: dict, settings: Any = None) -> tuple[int, dict]:
    """`(status, body)` for `GET /api/settings[?category=<id>&key=<prefix>]`; without a filter, the `settings` of the
    extensions come after the keys of the registry."""
    from quenching.config import schema_payload  # lazy: only this route needs the config pillar

    category = (query.get("category") or [""])[0] or None
    prefix = (query.get("key") or [""])[0] or None
    payload, refusal = schema_payload(root, category, prefix, values=True)
    if refusal:
        return 404, {"ok": False, **refusal}
    if settings is not None and settings.entries and not (category or prefix):
        from quenching.portal.settings import read

        values, said = read(root, settings)
        payload["keys"] += [dict(entry) for entry in settings.entries]
        payload["values"] |= values
        payload["declared"] |= said
    return 200, payload


def guide_payload(language: str, settings: Any = None) -> dict:
    """`{groups, sections, keys, words}`: the guide of the registry's keys, then that of the extensions' settings."""
    from quenching.config import guide  # lazy, like the read

    layout, words = guide.layout(), guide.words(language)
    if settings is None or not settings.entries:
        return {**layout, "words": words}
    return {"groups": [*layout["groups"], *settings.groups], "sections": [*layout["sections"], *settings.sections],
            "keys": {**layout["keys"], **settings.layout},
            "words": {name: {**words[name], **settings.words[name]} for name in ("groups", "sections", "keys")}}


def _staged(data: Mapping) -> str:
    """Why `data` is not a list of changes, or ""."""
    changes = data.get("changes")
    if not isinstance(changes, list) or not 0 < len(changes) <= MAX_CHANGES:
        return f"`changes` is a list of 1 to {MAX_CHANGES} changes"
    for item in changes:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str) or item.get("action") not in ACTIONS \
                or not isinstance(item.get("layer"), str):
            return "a change is {key, layer, action, value}"
        if item["action"] == "set" and "value" not in item:
            return "`value` is required to set a key"
    pairs = [(item["key"], item["layer"]) for item in changes]
    return "a key is changed twice in one layer" if len(set(pairs)) != len(pairs) else ""


def apply_payload(root: str, data: Mapping, settings: Any = None) -> tuple[int, dict]:
    """`(status, body)` for `POST /api/panels/configuracao/apply` `{changes, confirm, versions}`."""
    from quenching.config import layers, write_layer  # lazy, like the read

    if why := _staged(data):
        return 400, {"ok": False, "code": "sp-settings-bad-input", "message": why}
    changes = data["changes"]
    if unknown := {item["layer"] for item in changes}.difference(layers.LAYERS):
        return 400, {"ok": False, "code": "sp-settings-bad-layer",
                     "message": f"`layer` must be one of: {', '.join(layers.LAYERS)}, not {', '.join(sorted(unknown))}"}
    found, errors = layers.plan(root, changes, settings.keys if settings is not None else None)
    if data.get("confirm") is not True:
        return 200, {"ok": True, "dryRun": True, "errors": errors, "files": [
            {"layer": layer.name, "path": layers.shown_path(layer), "version": layer.version, "new": not layer.text,
             "lines": layers.diff(layer)} for layer in found]}
    if errors:
        return 400, {"ok": False, **errors[0]}
    versions = data.get("versions")
    if not isinstance(versions, dict) or any(layer.name not in versions for layer in found):
        return 409, {"ok": False, "code": "sp-settings-version-missing",
                     "message": "`versions` is required: the ones the preview answered"}
    if moved := [layer.name for layer in found if versions[layer.name] != layer.version]:
        return 409, {"ok": False, "code": "cq-config-changed", "layer": moved[0],
                     "message": f"the {moved[0]} layer changed after the preview; nothing was written"}
    written = []
    for layer in found:
        try:
            write_layer(root, layer)
        except layers.Refused as refused:
            return 409, {"ok": False, **refused.err, "layer": layer.name, "written": written}
        except OSError as exc:
            return 409, {"ok": False, "code": "sp-settings-unwritable", "layer": layer.name, "written": written,
                         "message": f"{layer.path} could not be written: {exc}"}
        written.append(layer.name)
    return 200, {"ok": True, "written": written}


def write_payload(root: str, data: dict, stdio_lock) -> tuple[int, dict]:
    """`(status, body)` for `POST /api/settings` `{key, layer, action, value, confirm, expected}`."""
    from quenching.config import cmd_set  # lazy, like the read

    key, layer = data.get("key"), data.get("layer")
    action = data.get("action", "set")
    if not isinstance(key, str) or not key:
        return 400, {"ok": False, "code": "sp-settings-bad-input", "message": "`key` is required"}
    if layer not in LAYERS:
        return 400, {"ok": False, "code": "sp-settings-bad-layer",
                     "message": f"`layer` must be one of: {', '.join(LAYERS)}"}
    if action not in ACTIONS:
        return 400, {"ok": False, "code": "sp-settings-bad-input",
                     "message": f"`action` must be one of: {', '.join(ACTIONS)}"}
    if action == "set" and "value" not in data:
        return 400, {"ok": False, "code": "sp-settings-bad-input",
                     "message": "`value` is required to set a key"}
    confirm = data.get("confirm") is True
    if confirm and "expected" not in data:
        return 409, {"ok": False, "code": "sp-settings-version-missing",
                     "message": "`expected` is required: the `previous` the preview answered"}
    args = Namespace(cmd=action, key=key, layer=layer, root=root, json=True,
                     value=json.dumps(data.get("value"), ensure_ascii=False), dry_run=not confirm,
                     **({"expect": data["expected"]} if confirm else {}))
    out, errs = io.StringIO(), io.StringIO()
    with stdio_lock:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errs):
            rc = cmd_set(args)
    try:
        result = json.loads(out.getvalue())
    except ValueError:
        result = {"ok": False, "code": "sp-settings-output",
                  "message": (errs.getvalue() or out.getvalue()).strip()
                  or "the write produced no result"}
    if rc != 0 or not result.get("ok"):
        result["ok"] = False
        result.setdefault("code", "sp-settings-refused")
        return (400 if result["code"] in BAD_REQUEST else 409), result
    return 200, result
