"""Re-export of `quenching.portal.settings_data`, which the portal panel now owns (spec 2694).

The old `cq specs serve` still imports this name; spec 2695 removes it with that portal."""
from quenching.portal.settings_data import ACTIONS, BAD_REQUEST, LAYERS, settings_payload, write_payload

__all__ = ["ACTIONS", "BAD_REQUEST", "LAYERS", "settings_payload", "write_payload"]
