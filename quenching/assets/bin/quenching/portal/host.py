"""The door of a host: a program of the project that mounts the portal with panels of its own.

The host puts `.agents/quenching/assets/bin` of its own repository on `sys.path` and imports from here; nothing else of
the pillar is part of the contract.

* `serve` is the portal of `cq portal serve`, on loopback with its token, plus the extensions.
* `embed` is for a host that serves other people, each request answered for the `Caller` its function names. The host
  owns the socket and calls `Portal.handle` on a worker thread. It proves who is calling and checks the Origin of a
  request that changes something, because the loopback gates are off; a host that declares its `origin` has every
  POST checked against it.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from importlib.util import find_spec

from quenching.common.config import find_repo_root
from quenching.common.git import unattended
from quenching.common.lent import borrow, lend
from quenching.portal.extension import CONTRACT, Extension, HostRefused, Section
from quenching.portal.help import Help, HelpEntry, HelpGroup, HelpPage, HelpSection
from quenching.portal.panel import (Action, Caller, Card, CardRow, Event, InboxItem, Link, Metric, NotSetUp, Panel,
                                    PortalContext, Refused, Request, Search, SearchItem, Summary)
from quenching.portal.server import STORE, Portal, StrictHeaders, make_server, respond, url_of
from quenching.portal.settings import Setting, SettingField, SettingsSection, setting_values
from quenching.portal.words import Words

_LENDER = "quenching.specs.store_loan"      # what `cq` lends at dispatch; a host has no dispatch


def _open(root: str, database: Callable[[], Mapping] | None = None):
    """`(root, store, lender)` of the repository at `root`, as `cq portal serve` opens it."""
    if database is not None and not callable(database):
        raise HostRefused("portal-bad-database", "`database` must be a function that answers the login of the store, and "
                                                 "not the login itself")
    if borrow(STORE) is None and find_spec("quenching.specs") is not None:
        lend(STORE, _LENDER)
    lender = borrow(STORE)
    if lender is None:
        raise HostRefused("portal-no-store", "the portal reads the specs store, and the quenching-specs module is not "
                                             "installed here", "`cq deploy --target . --modules quenching-specs --write`")
    root = find_repo_root(root)
    with unattended():
        store, refusal = lender.open_store(root, **({} if database is None else {"database": database}))
    if refusal:
        raise HostRefused(refusal.get("code", "portal-no-store"), refusal.get("message", "the store did not open"),
                          refusal.get("remedy", ""))
    return root, store, lender


def _start(root: str, store, lender) -> None:
    lender.serve_in_background(root, store)
    lender.warm(root, store)


def embed(root: str, caller: Callable[[Request], Caller | None], *, extensions: Iterable[Extension] = (),
          core: Iterable[str] | None = None, read_only: bool = False, language: str | None = None,
          writes: Iterable[str] = (), origin: str = "", name: str = "",
          database: Callable[[], Mapping] | None = None) -> Portal:
    """The portal of the project at `root` for a host that answers for the person of each request.

    `caller` is asked on every request, assets included, and answers None for one that may not enter; it may also raise
    `Refused`. `core` names the core panels to keep (every one but Configuração and Deploy when omitted). `read_only`
    stops every write, the extensions' own too. `language` (`pt-BR` or `en`) wins over the
    `shared.portal.language` of the project.

    `database` is how the host logs in to the Postgres store that the project declares, in place of the credential of
    the user layer. It is called at each new login, never with a request in hand, and answers `{"user": …, "password":
    …, "host": …}`: `host` names the server, or servers, the password may be sent to, and is left out only for one on
    this machine; `rootCert` is the path of a certificate authority of your own. What it answers is kept nowhere, so a
    token that expires is the host's to renew. With a Postgres store, `root` may be a folder with `.agents/` and no
    `.git`.

    The work screens only read unless the host names in `writes` what it opens, over a Postgres store: `capture`,
    `prioritize`, `approve`, `plan`, `scope`, `assign`, `triage`, `request`. Nothing opens all of them, and `approve`
    lets agents build. A write then takes four answers: the store, the host (here), the caller (`Caller.writes`) and the
    role of `Caller.person` in the project's own policy; `request`, asking for work, takes any role there. `origin`, the public address of the page, is needed as soon as one is
    open, and every POST has to come from it. `rank` and `name` are accepted with no effect.

    With a write open, every write, an extension's too, is refused (`sp-portal-unchecked-headers`) unless the request
    was answered by `respond` in a handler with `StrictHeaders` before `BaseHTTPRequestHandler` in its bases."""
    root, store, lender = _open(root, database)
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
           "Section", "Setting", "SettingField", "SettingsSection", "StrictHeaders", "Summary", "Words", "embed", "respond",
           "serve", "setting_values", "url_of"]
