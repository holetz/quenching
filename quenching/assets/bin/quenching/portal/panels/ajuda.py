"""The `ajuda` panel: the help centre, with the pages of quenching and the ones an extension declares (`portal/help.py`)."""
from __future__ import annotations

from typing import Mapping

from quenching.portal import help as helping
from quenching.portal.panel import Panel, PortalContext, Search, SearchItem, Summary
from quenching.portal.words import noted, tr


class Ajuda(Panel):
    id = "ajuda"
    title = noted("Ajuda")
    section = "settings"
    order = 800
    icon = "book"
    screen = True
    source = noted("as páginas de ajuda do quenching e as que as extensões declaram")

    def summary(self, ctx: PortalContext) -> Summary:
        return Summary("ok", text=tr("{n} páginas", n=len(self._pages(ctx))), source=self.source)

    @staticmethod
    def _pages(ctx: PortalContext) -> list[tuple[str, str, str]]:
        said = helping.words(ctx.language)["pages"]
        extensions = (ctx.help or {}).get(ctx.language, ())
        return [*((page["id"], page["title"], page["summary"]) for shelf in extensions for page in shelf["pages"]),
                *((ident, page["title"], page["summary"]) for ident, page in said.items())]

    def search(self, ctx: PortalContext) -> Search:
        return Search(tuple(SearchItem(self.id, ident, title, f"#/ajuda/{ident}", text, tr(self.title))
                            for ident, title, text in self._pages(ctx)))

    def reads(self):
        return {"content": self.content}

    @staticmethod
    def content(ctx: PortalContext, _query: Mapping[str, str]) -> dict:
        return helping.payload(ctx.language, ctx.root, ctx.help)


PANEL = Ajuda()
