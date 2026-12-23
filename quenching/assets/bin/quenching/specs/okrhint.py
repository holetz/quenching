"""The line a write of `## Outcome` answers to an agent whose spec still owes its contribution to the
active objectives (`specs-conclude/contribution.md`). It refuses nothing, and carries no text of
the store: counts, the spec id and fixed words."""
from __future__ import annotations

import json

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.roles import is_agent_run
from quenching.specs.schema import is_abandoned

RULE = ".agents/skills/quenching-specs/references/specs-conclude/contribution.md"


def _planned(backend, spec: str) -> int | None:
    """How many contributions of `spec` are still `planned`, 0 with none recorded at all, or
    None when every one is settled or the artifact cannot be read."""
    from quenching.specs.okrs import ARTIFACT, contributions
    try:
        text = backend.read_artifact(spec, ARTIFACT)
    except BackendRefusal as refused:
        if refused.err.get("code") != "sp-artifact-unknown":
            return None
        text = None
    held = contributions(text)
    if held is None:
        return None
    rows = held["contributions"]
    planned = sum(r.get("status") == "planned" for r in rows)
    return planned if planned or not rows else None


def _root_of_call(args) -> str | None:
    """The `root` the call itself gave: the MCP's, else the CLI's `--root`."""
    try:
        from quenching.mcp.server import CALLER_ROOT   # a module a deploy may leave out
    except ImportError:
        return args.root
    return CALLER_ROOT.get(args.root)


def okr_hint(args, backend, cfg: dict, info: dict) -> dict:
    """`{"okrHint": …}` for the answer of a write of `## Outcome`, or `{}`. The write already
    landed, so nothing here may fail it."""
    # Only the git store holds contributions.
    if backend.name != "git" or not is_agent_run():
        return {}
    spec = str(info["id"])
    try:
        from quenching.specs.okrs import with_elements   # only an agent's close pays for it
        held, _ = backend.read_elements("okr")
        active = sum(o["state"] == "active" for o in with_elements(cfg["okrs"], held))
        if not active:
            return {}
        planned = _planned(backend, spec)
        outcome = (info.get("frontmatter") or {}).get("outcome")
        if planned is None or (not planned and is_abandoned(info.get("phase"), outcome)):
            return {}
        root = _root_of_call(args)
    except Exception:  # noqa: BLE001
        return {}
    where = f", root={json.dumps(root)}" if root else ""
    left = f" ({planned} `planned`, still unsettled)" if planned else ""
    return {"okrHint": f"{active} active objective{'s' if active > 1 else ''} and spec {spec} has "
                       f'no settled contribution{left}: read specs_read(verb="okrs"{where}) and '
                       f'follow {RULE}. "none" is a valid answer; report it either way.'}


def okr_line(hint: dict) -> str:
    """The human rendering of `okr_hint`'s answer."""
    return f"\n{hint['okrHint']}" if hint else ""
