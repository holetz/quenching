"""The door of a host: a program of the project that mounts the portal with panels of its own.

The host puts `.agents/quenching/assets/bin` of its own repository on `sys.path` and imports from here; nothing else of
the pillar is part of the contract.

* `serve` is the portal of `cq portal serve`, on loopback with its token, plus the extensions.
* `embed` is for a host that serves other people, each request answered for the `Caller` its function names. The host
  owns the socket and calls `Portal.handle` on a worker thread. It proves who is calling and checks the Origin of a
  request that changes something, because the loopback gates are off; a host with writes of the core also declares
  its `origin`, and the portal checks every POST against it.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from importlib.util import find_spec

from quenching.common.config import find_repo_root
from quenching.common.git import unattended
from quenching.common.lent import borrow, lend
from quenching.portal.extension import CONTRACT, Extension, HostRefused, Section
from quenching.portal.help import Help, HelpEntry, HelpGroup, HelpPage, HelpSection
from quenching.portal.panel import (Action, Caller, Card, CardRow, Event, InboxItem, Link, Metric, NotSetUp, Panel,
                                    PortalContext, Refused, Request, Search, SearchItem, Summary)
from quenching.portal.server import STORE, Portal, make_server, respond, url_of
from quenching.portal.settings import Setting, SettingField, SettingsSection, setting_values
from quenching.portal.words import Words

_LENDER = "quenching.specs.store_loan"      # what `cq` lends at dispatch; a host has no dispatch


def _open(root: str):
    """`(root, store, lender)` of the repository at `root`, as `cq portal serve` opens it."""
    if borrow(STORE) is None and find_spec("quenching.specs") is not None:
        lend(STORE, _LENDER)
    lender = borrow(STORE)
    if lender is None:
        raise HostRefused("portal-no-store", "the portal reads the specs store, and the quenching-specs module is not "
                                             "installed here", "`cq deploy --target . --modules quenching-specs --write`")
    root = find_repo_root(root)
    with unattended():
        store, refusal = lender.open_store(root)
    if refusal:
        raise HostRefused(refusal.get("code", "portal-no-store"), refusal.get("message", "the store did not open"),
                          refusal.get("remedy", ""))
    return root, store, lender


def _start(root: str, store, lender) -> None:
    lender.serve_in_background(root, store)
    lender.warm(root, store)


def embed(root: str, caller: Callable[[Request], Caller | None], *, extensions: Iterable[Extension] = (),
          core: Iterable[str] | None = None, read_only: bool = False, language: str | None = None,
          writes: Iterable[str] = (), origin: str = "", name: str = "") -> Portal:
    """The portal of the project at `root` for a host that answers for the person of each request.

    `caller` is asked on every request, assets included, and answers None for one that may not enter; it may also raise
    `Refused`. `core` names the core panels to keep (every one but Configuração and Deploy when omitted). The work
    screens only read; `read_only` stops the extensions' own writes too. `language` (`pt-BR` or `en`) wins over the
    `shared.portal.language` of the project.

    `writes` are the writes of the core the portal takes from its callers, none by default: `rank` is the only one, and
    each also needs `Caller.writes`, `specs.hostWrites` in the repository and a role that admits it. A host with writes
    declares `origin`, the public address its pages are served from (`https://host`), which every POST must carry, and
    `name`, a short name the store records beside the person."""
    root, store, lender = _open(root)
    portal = Portal(root, caller=caller, extensions=extensions, core=core, read_only=read_only, store=store,
                    lender=lender, language=language, writes=writes, origin=origin, name=name)
    _start(root, store, lender)
    return portal


def serve(root: str, *, host: str = "127.0.0.1", port: int = 0, extensions: Iterable[Extension] = (),
          core: Iterable[str] | None = None, read_only: bool = False, language: str | None = None):
    """A bound loopback server over the project at `root`, for the person at this machine: call `serve_forever()` on it
    and open `url_of(server.portal)`, whose link works once. `language` is `embed`'s."""
    root, store, lender = _open(root)
    server = make_server(root, host, port, read_only, store=store, lender=lender, extensions=extensions, core=core,
                         language=language)
    _start(root, store, lender)
    return server


__all__ = ["CONTRACT", "Action", "Caller", "Card", "CardRow", "Event", "Extension", "Help", "HelpEntry", "HelpGroup",
           "HelpPage", "HelpSection", "HostRefused", "InboxItem", "Link",
           "Metric", "NotSetUp", "Panel", "Portal", "PortalContext", "Refused", "Request", "Search", "SearchItem",
           "Section", "Setting", "SettingField", "SettingsSection", "Summary", "Words", "embed", "respond", "serve",
           "setting_values", "url_of"]
