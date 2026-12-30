// A tela "Triagem": o que o tech lead ou o PO precisa resolver para o trabalho andar, em três abas. Ela grava a triagem de
// um pedido e a resposta de uma nota; o resto se completa no painel de detalhe, como um pedido ao fluxo do PO.
import {
  html, useState, useEffect, useResource, ResourceView, Page, Segmented, Select, Pill, TypeTag, StepPill, STEP_WORD, Notice,
  Dialog, FormDialog, CopyCommand, RequestCard, RoleNote, TabBar, TriageButtons, TriageDialog, AGENT_WARNING, writeNote,
  useSendKey, changed, may, detailHref, dayMonth, byText, tr, trn,
} from "/static/js/kit.js";

const BASE = "/api/panels/revisao";
const TABS = [
  ["requests", tr("Solicitações"), tr("Até ser aceita, uma solicitação fica fora do Board, da fila, do Gantt e das previsões."),
    (n) => trn("{n} solicitação", "{n} solicitações", n)],
  ["questions", tr("Perguntas e decisões"), tr("Notas de pergunta e itens de “Decisões em aberto” das specs. Cada um sai da lista quando uma pessoa responde."),
    (n) => trn("{n} item", "{n} itens", n)],
  ["missing", tr("Dados faltantes"), tr("Specs abertas sem o necessário para aparecer certas no Gantt e nas previsões."),
    (n) => trn("{n} spec", "{n} specs", n)],
];
// cada agrupamento: o nome, os grupos de uma linha e o grupo de quem não tem nenhum
const GROUPS = [
  ["owner", tr("Responsável"), (r) => [r.person], tr("Sem responsável")],
  ["team", tr("Time"), (r) => [r.team], tr("Sem time")],
  ["type", tr("Tipo"), (r) => [r.type], tr("Sem tipo")],
  ["milestone", tr("Marco"), (r) => r.milestones, tr("Sem marco")],
  ["project", tr("Projeto"), (r) => r.projects, tr("Sem projeto")],
];
const MISSING = { dates: tr("início e fim"), place: tr("marco ou prazo"), effort: tr("esforço estimado"), owner: tr("responsável") };
const SITUATION = { requested: [tr("Solicitada"), "accent"], "waiting-information": [tr("Aguardando informação"), "attention"] };
const SUBJECT = { question: [tr("Pergunta"), "attention"], decision: [tr("Decisão"), "accent"], "open-decision": [tr("Decisão em aberto"), "accent"] };

// `#/revisao/lugar` é o endereço antigo do que falta; o das perguntas abre a sua aba
const VIEWS = { lugar: "missing", perguntas: "questions" };

const said = (parts) => parts.filter(Boolean).join(" · ");
const stepped = (row) => (row.step ? tr("etapa {step}", { step: STEP_WORD[row.step] }) : "");
const answerable = (row) => (row.person ? tr("responsável {who}", { who: row.person }) : tr("responsável a definir"));

// Uma linha com vários marcos ou projetos repete em cada grupo; o total a conta uma vez.
function grouped(rows, by) {
  const [, , of, none] = GROUPS.find(([id]) => id === by);
  const groups = new Map();
  for (const row of rows) {
    const named = of(row).filter(Boolean);
    for (const name of named.length ? named : [none]) groups.set(name, [...(groups.get(name) || []), row]);
  }
  return [...groups].sort(([a], [b]) => (a === none) - (b === none) || byText(a, b));
}

function Card({ row, id, pill, meta, text, children }) {
  const kind = row.kind || "spec";
  return html`<article class=${"triage-card" + (location.hash.endsWith(`d=${kind}:${row.id}`) ? " selected" : "")} data-item=${id}>
    <a class="triage-open" href=${detailHref(kind, row.id)} aria-label=${tr("Abrir o detalhe de {id}, {title}", { id: row.id, title: row.title })}>
      <span class="triage-top"><code>${row.id}</code>${pill}<${TypeTag} id=${row.type_id} name=${row.type} /></span>
      <strong class="triage-title">${row.title}</strong><span class="triage-meta">${meta}</span></a>
    <div class="triage-body">${text ? html`<p class="triage-text">${text}</p>` : null}${children}</div></article>`;
}

function RequestItem({ row, data, onDecide }) {
  const [word, tone] = SITUATION[row.situation];
  const who = row.by_team ? tr("Pedida por {who} ({team}) em {date}", { who: row.by, team: row.by_team, date: dayMonth(row.date) })
    : tr("Pedida por {who} em {date}", { who: row.by, date: dayMonth(row.date) });
  return html`<${Card} row=${row} id=${row.id} pill=${html`<${Pill} tone=${tone}>${word}<//>`} text=${row.need}
    meta=${said([who, row.team ? tr("time sugerido: {team}", { team: row.team }) : "", row.desired ? tr("prazo desejado {date}", { date: dayMonth(row.desired) }) : ""])}>
    ${data.writable && may(data, "revisao/triage") ? html`<${TriageButtons} request=${row} onPick=${(action) => onDecide({ action, request: row })} />` : null}<//>`;
}

function QuestionItem({ row, data, onAnswer }) {
  const [word, tone] = SUBJECT[row.subject];
  const author = row.author ? (row.agent ? tr("{who} (agente)", { who: row.author }) : row.author) : tr("um agente");
  const from = row.note ? tr("Feita por {who}, {date}", { who: author, date: dayMonth(row.at.slice(0, 10)) }) : tr("Registrada no documento da spec");
  const can = !row.note || (data.writable && may(data, "revisao/message"));
  return html`<${Card} row=${row} id=${row.key} pill=${html`<${Pill} tone=${tone}>${word}<//>`} text=${row.text}
    meta=${said([from, stepped(row), row.kind === "spec" ? answerable(row) : ""])}>
    ${can ? html`<div class="triage-actions"><button type="button" class="btn primary" data-test="triage-answer"
      aria-label=${tr("{action}: {title}", { action: tr("Responder"), title: row.title })} onClick=${() => onAnswer(row)}>${tr("Responder")}</button></div>` : null}<//>`;
}

function MissingItem({ row }) {
  return html`<${Card} row=${row} id=${row.id} pill=${row.step ? html`<${StepPill} step=${row.step} />` : null}
    meta=${said([row.person ? tr("Responsável {who}", { who: row.person }) : tr("Responsável a definir"), row.projects.join(", ") || tr("sem projeto")])}>
    <div class="triage-gaps">${row.missing.map((m) => html`<span class="tag tone-attention" key=${m}>${tr("Falta: {what}", { what: MISSING[m] })}</span>`)}</div>
    <div class="triage-actions"><button type="button" class="btn" data-test="triage-complete"
      aria-label=${tr("{action}: {title}", { action: tr("Completar"), title: row.title })}
      onClick=${() => { location.hash = detailHref("spec", row.id); }}>${tr("Completar")}</button></div><//>`;
}

// Uma nota é respondida aqui; um item de "Decisões em aberto" muda o desenho da spec, e isso é do develop.
function Answer({ row, agent, onClose, onDone }) {
  const once = useSendKey();
  if (!row.note) {
    return html`<${Dialog} title=${tr("Responder")} onClose=${onClose} test="answer">
      <p class="note"><strong>${row.title}</strong><br />${row.text}</p>
      <p>${tr("A resposta muda o desenho da spec: copie o comando e rode no agente.")}</p>
      <${CopyCommand} command=${`/quenching-specs develop ${row.id}`} />
      <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Fechar")}</button></div><//>`;
  }
  return html`<${FormDialog} title=${tr("Responder")} action=${tr("Registrar resposta")} onClose=${onClose}
    note=${said([row.title, row.text]) + (agent ? " — " + AGENT_WARNING : "")}
    fields=${[{ name: "text", label: tr("Sua resposta"), type: "textarea" }]}
    onSubmit=${async ({ text }) => {
      if (!text.trim()) throw new Error(tr("Escreva a resposta."));
      const sent = await once((body) => writeNote("message", body), { kind: row.kind, id: row.id, subject: row.subject, text, reply: row.note });
      changed();
      onDone(sent.agent ? tr("Gravado como nota de agente: a pergunta segue aberta.") : tr("Resposta registrada na spec."));
    }} />`;
}

function Group({ name, rows, word, open, onToggle, children }) {
  return html`<section class="triage-group" aria-label=${name} data-test="group" data-group=${name}>
    <button type="button" class="triage-head" aria-expanded=${open} onClick=${onToggle}>
      <span aria-hidden="true" class="triage-caret">${open ? "▾" : "▸"}</span><strong>${name}</strong><span class="note">${word(rows.length)}</span></button>
    ${open ? children : null}</section>`;
}

export default function Triagem({ view, tick }) {
  // O dado anterior fica na tela enquanto é relido, e os filtros não perdem o foco.
  const res = useResource(`${BASE}/items`, tick);
  const [held, setHeld] = useState(null);
  if (res.data && res.data !== held) setHeld(res.data);
  const [tab, setTab] = useState(VIEWS[view] || "requests");
  useEffect(() => { if (VIEWS[view]) setTab(VIEWS[view]); }, [view]);
  const [by, setBy] = useState("team");
  const [what, setWhat] = useState("");
  const [closed, setClosed] = useState([]);
  const [deciding, setDeciding] = useState(null);
  const [answering, setAnswering] = useState(null);
  const [notice, setNotice] = useState(null);
  const pickTab = (next) => { setTab(next); setClosed([]); };
  const done = (text) => { setDeciding(null); setAnswering(null); setNotice({ kind: "ok", text }); res.reload(); };
  const [, , lead, word] = TABS.find(([id]) => id === tab);
  return html`<div data-test="revisao"><${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Triagem") }]} title=${tr("Triagem")}
      actions=${html`<a class="btn" href="#/solicitacoes" data-test="all-requests">${tr("Ver todas as solicitações")}</a>`}
      lead=${tr("O que o tech lead ou o PO precisa resolver para o trabalho andar: pedidos para aceitar, perguntas para responder e dados que faltam.")}>
    <${ResourceView} resource=${{ ...res, data: res.data || (res.loading ? held : null) }}>${(d) => {
      const rows = tab === "missing" && what ? d.missing.filter((r) => r.missing.includes(what)) : d[tab];
      return html`
        <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
        ${d.writable ? html`<${RoleNote} data=${d} writes=${[["revisao/triage", tr("triar pedidos")], ["revisao/message", tr("responder notas")]]} />` : null}
        ${d.kept ? null : html`<p class="notice" role="status" data-test="no-notes">${tr("Este store não guarda notas: a tela mostra o que está nos documentos das specs.")}</p>`}
        ${d.skipped ? html`<p class="notice" role="status">${trn("{n} linha do store não pôde ser lida e ficou de fora.", "{n} linhas do store não puderam ser lidas e ficaram de fora.", d.skipped)}</p>` : null}
        <${TabBar} label=${tr("O que triar")} name="triage" panel="triage-panel" current=${tab} onPick=${pickTab}
          tabs=${TABS.map(([id, text]) => [id, html`${text} <span class="count-soft">${d[id].length}</span>`])} />
        <div class="note-filters">
          <span class="triage-by">${tr("Agrupar por")} <${Segmented} label=${tr("Agrupar por")} test="group-by" value=${by}
            onPick=${(next) => { setBy(next); setClosed([]); }} options=${GROUPS.map(([id, text]) => [id, text])} /></span>
          ${tab === "missing" ? html`<${Select} label=${tr("O que falta")} value=${what} all=${tr("Tudo")} options=${Object.entries(MISSING)} onPick=${setWhat} test="f-missing" />` : null}
        </div>
        ${location.hash.includes("?d=") ? null : html`<${RequestCard} />`}
        <p class="note" role="status" data-test="total">${lead}</p>
        <div class="triage-list" role="tabpanel" id="triage-panel" aria-labelledby=${"triage-" + tab}>
          ${grouped(rows, by).map(([name, inside]) => html`<${Group} key=${tab + by + name} name=${name} rows=${inside} word=${word}
            open=${!closed.includes(name)} onToggle=${() => setClosed(closed.includes(name) ? closed.filter((n) => n !== name) : [...closed, name])}>
            ${inside.map((row) => (tab === "requests" ? html`<${RequestItem} key=${row.id} row=${row} data=${d} onDecide=${setDeciding} />`
              : tab === "questions" ? html`<${QuestionItem} key=${row.key} row=${row} data=${d} onAnswer=${setAnswering} />`
                : html`<${MissingItem} key=${row.id} row=${row} />`))}<//>`)}
          ${rows.length ? null : html`<p class="card triage-empty" data-test="triage-empty">${tr("Nada para resolver aqui.")}</p>`}</div>`;
    }}<//>
    ${deciding ? html`<${TriageDialog} action=${deciding.action} request=${deciding.request} onClose=${() => setDeciding(null)} onDone=${done} />` : null}
    ${answering ? html`<${Answer} row=${answering} agent=${Boolean(held && held.agent)} onClose=${() => setAnswering(null)} onDone=${done} />` : null}
  <//></div>`;
}
