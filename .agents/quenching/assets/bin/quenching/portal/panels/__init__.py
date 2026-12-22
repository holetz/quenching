"""The panels the portal mounts, in navigation order. A child spec adds its panel here."""
from __future__ import annotations

from quenching.portal.panel import Panel


def all_panels() -> list[Panel]:
    from quenching.portal.panels import sobre, tarefas
    return [tarefas.PANEL, sobre.PANEL]
