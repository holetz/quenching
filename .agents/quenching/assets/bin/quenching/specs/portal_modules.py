"""Re-export of `quenching.portal.deploy_data`, which the portal panel now owns (spec 2694).

The old `cq specs serve` and its tests still import this name (`_DEPLOY_LOCK` is the same lock object);
spec 2695 removes it with that portal."""
from quenching.portal.deploy_data import (  # noqa: F401 — the names the old portal and its tests import
    _DEPLOY_LOCK, PLAN_ID_FIELDS, deploy_payload, major_of, modules_payload, plan_id, plan_payload, version_jump,
)

__all__ = ["PLAN_ID_FIELDS", "deploy_payload", "major_of", "modules_payload", "plan_id", "plan_payload",
           "version_jump"]
