// A tela "Revisão": o que o PO ainda não atendeu e o que falta às specs abertas, um cartão por spec, agrupados por marco
// ou projeto. Ela só lê; o que é não lido e o que está aberto vêm dos verbos, e quem marca é o fluxo do PO.
import {
  html, useState, useEffect, useResource, ResourceView, Page, Card, Segmented, Select, Empty, Tag,
  NoteItem, NoteReply, AGENT_WARNING, may, RoleNote, CopyCommand, detailHref, RequestCard, tr, trn,
} from "/static/js/kit.js";

const BASE = "/api/panels/revisao";
const PAGE = 20;
const NEWS = "/quenching-specs po news";
const GROUPS = [["milestone", tr("Marco"), "milestones", tr("Sem marco")], ["project", tr("Projeto"), "projects", tr("Sem projeto")]];
const change = (n) => n.subject !== "question" && n.subject !== "decision";
const SHOWS = [
  ["all", tr("Tudo")],
  ["question", tr("Perguntas"), (n) => n.subject === "question"],
  ["decision", tr("Decisões"), (n) => n.subject === "decision"],
  ["change", tr("Mudanças"), change],
  ["missing", tr("Falta para o Gantt")],
];
const MISSING = { dates: tr("início e fim"), place: tr("marco ou prazo"), effort: tr("esforço estimado") };
// sem escolher o quê, falta é o que põe a spec na lista: o esforço sozinho não põe
const lacks = (card, what) => (what ? card.missing.includes(what) : card.missing.includes("dates") || card.missing.includes("place"));

const reading = (reader) => (reader.single
  ? tr("Não há pessoas cadastradas: a leitura é compartilhada por todos.")
  : reader.known ? tr("Lendo como {name}.", { name: reader.name })
    : tr("Sua identidade do git não está em specs.people: o que você ainda não leu não pode ser separado."));

// O cartão de cada spec e o que encabeça cada grupo, só com as notas que o filtro deixa.
function narrowed(data, show, what) {
  const keep = SHOWS.find(([id]) => id === show)[2];
  if (show === "missing") return { cards: data.cards.filter((c) => lacks(c, what)), heads: [] };
  if (!keep) return { cards: data.cards, heads: data.heads };
  const only = (list) => list.map((c) => ({ ...c, notes: c.notes.filter(keep) })).filter((c) => c.notes.length);
  return { cards: only(data.cards), heads: only(data.heads) };
}

// Uma spec com vários marcos ou projetos repete em cada grupo; uma nota de marco ou projeto encabeça o grupo dele.
function grouped(data, by, { cards, heads }) {
  const [, word, field, none] = GROUPS.find(([id]) => id === by);
  const names = data[field];
  const groups = names.map(([id, name]) => ({
    key: by + ":" + id, title: name, head: heads.find((h) => h.kind === by && h.id === id),
    cards: cards.filter((c) => c[field].includes(id)),
  }));
  const own = new Set(groups.map((g) => g.head).filter(Boolean));
  for (const head of heads.filter((h) => !own.has(h))) {
    groups.push({ key: head.kind + ":" + head.id, title: `${GROUPS.find(([id]) => id === head.kind)[1]}: ${head.label}`, head, cards: [] });
  }
  groups.push({ key: "none", title: none, cards: cards.filter((c) => !names.some(([id]) => c[field].includes(id))) });
  return groups.filter((g) => g.head || g.cards.length);
}

function Notes({ notes, data, tick, onReply }) {
  return html`<ul class="note-list">${notes.map((n) => html`<${NoteItem} key=${n.id} note=${n} showTarget=${false} tick=${tick}
    replies=${may(data, "revisao/message")} writable=${data.writable} onReply=${onReply} />`)}</ul>`;
}

function SpecCard({ card, data, tick, onReply }) {
  return html`<article class="review-card" data-spec=${card.id}>
    <header class="review-head"><h3><a href=${detailHref("spec", card.id)}>#${card.id} · ${card.title}</a></h3>
      ${card.missing.length ? html`<span class="review-missing"><span class="note">${tr("Falta:")}</span>
        ${card.missing.map((m) => html`<${Tag} tone="outline" key=${m}>${MISSING[m]}<//>`)}</span>` : null}</header>
    ${card.notes.length ? html`<${Notes} notes=${card.notes} data=${data} tick=${tick} onReply=${onReply} />` : null}
  </article>`;
}

function Group({ group, data, tick, onReply }) {
  const [limit, setLimit] = useState(PAGE);
  return html`<${Card} flush title=${group.title} data-test="group" data-group=${group.key}
    note=${trn("{n} spec", "{n} specs", group.cards.length)}>
    ${group.head ? html`<div class="review-about" data-test="about"><${Notes} notes=${group.head.notes} data=${data} tick=${tick} onReply=${onReply} /></div>` : null}
    ${group.cards.slice(0, limit).map((c) => html`<${SpecCard} key=${c.id} card=${c} data=${data} tick=${tick} onReply=${onReply} />`)}
    ${limit < group.cards.length ? html`<button type="button" class="more" onClick=${() => setLimit(limit + PAGE)}>${tr("Mostrar mais ({n})", { n: group.cards.length - limit })}</button>` : null}<//>`;
}

export default function Revisao({ view, tick }) {
  // O dado anterior fica na tela enquanto é relido, e os filtros não perdem o foco.
  const res = useResource(`${BASE}/cards`, tick);
  const [held, setHeld] = useState(null);
  if (res.data && res.data !== held) setHeld(res.data);
  const [by, setBy] = useState("milestone");
  const [show, setShow] = useState(view === "lugar" ? "missing" : "all");
  useEffect(() => { if (view === "lugar") setShow("missing"); }, [view]);
  const [what, setWhat] = useState("");
  const [sent, setSent] = useState("");
  const [replying, setReplying] = useState(null);
  const told = (message) => { setSent(message || ""); res.reload(); };
  return html`<div data-test="revisao"><${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Revisão") }]} title=${tr("Revisão")}
      actions=${html`<a class="btn" href="#/ajuda/po" data-test="po-help">${tr("Ajuda do PO")}</a>`}
      lead=${tr("O que o PO ainda não atendeu e o que falta às specs abertas. Esta tela só lê.")}>
    <${ResourceView} resource=${{ ...res, data: res.data || (res.loading ? held : null) }}>${(d) => {
      const found = narrowed(d, show, what);
      const groups = grouped(d, by, found);
      const listed = [...d.cards, ...d.heads].flatMap((c) => c.notes);
      return html`
        ${d.kept ? html`<p class="note" data-test="reader">${reading(d.reader)}</p>
          <div data-test="who-marks"><p class="note">${tr("A lista só encolhe quando o fluxo do PO roda:")}</p><${CopyCommand} command=${NEWS} /></div>`
          : html`<p class="notice" role="status" data-test="no-notes">${tr("Este store não guarda notas: a tela mostra só o que falta às specs.")}</p>`}
        ${d.writable && d.kept ? html`<${RoleNote} data=${d} writes=${[["revisao/message", tr("responder notas")]]} />` : null}
        ${d.agent ? html`<p class="notice notice-error" role="status" data-test="agent">${AGENT_WARNING}</p>` : null}
        ${d.skipped ? html`<p class="notice" role="status">${trn("{n} linha do store não pôde ser lida e ficou de fora.", "{n} linhas do store não puderam ser lidas e ficaram de fora.", d.skipped)}</p>` : null}
        <div class="note-filters">
          <${Segmented} label=${tr("Agrupar por")} test="group-by" value=${by} onPick=${setBy} options=${GROUPS.map(([id, text]) => [id, text])} />
          <${Segmented} label=${tr("Mostrar")} test="show" value=${show} onPick=${setShow}
            options=${SHOWS.map(([id, text]) => [id, text, narrowed(d, id, "").cards.length])} />
          ${show === "missing" ? html`<${Select} label=${tr("O que falta")} value=${what} all=${tr("Todos")} options=${Object.entries(MISSING)} onPick=${setWhat} test="f-missing" />` : null}
        </div>
        ${location.hash.includes("?d=") ? null : html`<${RequestCard} />`}
        ${sent ? html`<p class="notice notice-ok" role="status" data-test="sent">${sent}</p>` : null}
        <p class="note" role="status" data-test="total">${trn("{n} spec", "{n} specs", found.cards.length)}</p>
        ${groups.map((g) => html`<${Group} key=${g.key} group=${g} data=${d} tick=${tick} onReply=${setReplying} />`)}
        ${groups.length ? null : html`<${Empty} text=${d.cards.length || d.heads.length ? tr("Nada com esse filtro.") : tr("Nada a revisar.")} />`}
        <${NoteReply} note=${replying} agent=${d.agent} listed=${Boolean(replying && listed.some((n) => n.id === replying.id))}
          onClose=${() => setReplying(null)} onDone=${told} />`;
    }}<//>
  <//></div>`;
}
