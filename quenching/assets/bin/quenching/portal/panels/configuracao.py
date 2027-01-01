"""The `configuracao` panel: every key of `cq config` and every setting of an extension, with its value in each layer.

The read is the carrier `cq config schema --values` prints, and `guide` is how the screen draws it. `apply` reviews and
writes everything staged on the screen, in any layer (spec 3250); `set` changes one key through `cq config set|unset`.
Both answer a preview without `confirm: true` and write nothing. The payloads are `portal/settings_data.py`."""
from __future__ import annotations

import json
from typing import Mapping

from quenching.portal.panel import Action, Panel, PortalContext, Summary, kept_reason, shown_reason
from quenching.portal.panels import refused
from quenching.portal.settings_data import (STDIO_LOCK, apply_payload, guide_payload, settings_payload,
                                            write_payload)
from quenching.portal.words import noted, tr

#: What the screen says beside a change that is not accepted, by its code. `detail` has quenching's own words, which
#: name the field.
WRONG = {
    "cq-config-value-invalid": noted("Este valor não cabe nesta configuração."),
    "cq-config-key-unknown": noted("Esta configuração não existe nesta versão do quenching."),
    "cq-config-scope": noted("Esta configuração não é gravada nesta camada."),
    "cq-config-scope-project": noted("Esta configuração é do time: grave no projeto."),
    "cq-config-scope-private": noted("Esta configuração é privada: o arquivo do projeto a publicaria."),
    "cq-config-elements": noted("Na branch, cada item desta lista tem arquivo e histórico próprios: edite pela tela ou pelo verbo dele."),
    "cq-config-role-agent": noted("Quem pode o quê, e a credencial, só mudam pela mão de uma pessoa, e este portal foi aberto por um agente: abra-o de um terminal seu."),
    "cq-config-no-branch": noted("Este repositório não guarda configuração na branch do store."),
    "cq-config-branch-unread": noted("A branch do store não pôde ser lida: atualize e tente de novo."),
    "cq-config-unparseable": noted("O arquivo desta camada não é um JSON que se possa regravar: corrija-o à mão."),
    "cq-config-duplicate-key": noted("O arquivo desta camada declara uma chave duas vezes: junte as duas à mão."),
    "cq-config-path-not-object": noted("O arquivo desta camada tem outro tipo de valor no caminho desta chave: corrija-o à mão."),
}
LAYER_WORD = {"user": noted("usuário"), "project": noted("projeto"), "branch": noted("branch"), "local": noted("local")}


class Configuracao(Panel):
    id = "configuracao"
    title = noted("Configuração")
    section = "settings"
    order = 10
    icon = "settings"
    screen = True
    source = noted("as camadas do `cq config` (projeto, local, usuário e padrão)")
    cli = "cq config schema --values"

    def summary(self, ctx: PortalContext) -> Summary:
        status, body = settings_payload(ctx.root, {}, ctx.settings)
        if status != 200:
            return Summary("unknown", source=self.source, reason=shown_reason(body.get("message", tr("o esquema não abriu")), str(body.get("code"))))
        return Summary("ok", text=tr("{n} chaves", n=len(body["keys"])), source=self.source)

    def reads(self):
        return {"schema": self.schema, "guide": self.guide}

    def writes(self) -> Mapping[str, Action]:
        # The role policy does not cover configuration (the old portal did not either): token, Origin and --read-only guard it.
        return {"set": Action(self.set, action=""), "apply": Action(self.apply, action="")}

    @staticmethod
    def schema(ctx: PortalContext, query: Mapping[str, str]) -> dict:
        status, body = settings_payload(ctx.root, {k: [v] for k, v in query.items()}, ctx.settings)
        if status != 200:
            raise refused(status, body)
        return body

    @staticmethod
    def guide(ctx: PortalContext, query: Mapping[str, str]) -> dict:
        return guide_payload(ctx.language, ctx.settings)

    @staticmethod
    def apply(ctx: PortalContext, data: Mapping) -> dict:
        status, body = apply_payload(ctx.root, data, ctx.settings)
        for error in body.get("errors", ()):
            code, said = error["code"], error.pop("message")
            error["message"] = tr(WRONG[code]) if code in WRONG else shown_reason(said, code)
            if code == "cq-config-value-invalid":
                error["detail"] = said
        if status == 200:
            return body
        if done := body.get("written"):
            body["changed"] = done      # the one that says part of it is on disk
            body["message"] = tr("Gravado em {done}; a camada {layer} não foi gravada: {reason}",
                                 done=", ".join(tr(LAYER_WORD[name]) for name in done), layer=tr(LAYER_WORD[body["layer"]]),
                                 reason=kept_reason(body["message"], body["code"]))
        elif body["code"] == "cq-config-changed":
            body["message"] = tr("A camada {layer} mudou depois da revisão, e nada foi gravado. Revise de novo.",
                                 layer=tr(LAYER_WORD[body["layer"]]))
        elif body["code"] in WRONG:
            body["message"] = tr(WRONG[body["code"]])
        raise refused(status, body)

    @staticmethod
    def set(ctx: PortalContext, data: Mapping) -> dict:
        status, body = write_payload(ctx.root, dict(data), STDIO_LOCK)
        if body.get("code") == "sp-settings-version-missing":
            body["message"] = tr("esta tela não informa o valor que mostrou, e nada foi gravado: recarregue a página")
        if body.get("code") == "cq-config-changed":
            now = json.dumps(body.get("previous"), ensure_ascii=False)
            body["message"] = tr("o valor mudou depois da prévia (agora: {now}), e nada foi gravado. Veja a prévia de novo.",
                                 now=now)
            body.pop("remedy", None)
        if status != 200:
            raise refused(status, body)
        return body


PANEL = Configuracao()
