// A vista "Esperando", e as peças que as telas de Tarefas tiram do kit.
import {
  Card, NoteForm, Notice, Page, ResourceView, RoleNote, Tag, ago, daysSince, html, inline, itemHref, may,
  minutesText, noteWrite, read, tr, trn, useResource, useState, viewHref, write, toNotice, madeNotice, floor,
  told, Confirm, Dialog, LEVEL_WORD,
} from "/static/js/kit.js";

export { read, write, viewHref, Notice, toNotice, madeNotice, floor, told, Confirm, Dialog, LEVEL_WORD };

// A atenção de um grupo: os minutos registrados das specs listadas, cada spec uma vez; sem nenhum, "sem base".
const askedText = (g) => [trn("{n} spec", "{n} specs", g.specs), tr("atenção registrada: {time}", { time: minutesText(g.minutes) }),
  g.noBasis ? tr("sem base em {n}", { n: g.noBasis }) : ""].filter(Boolean).join(" · ");

// Os grupos da fila com a linha que tem uma nota aberta: ela fica onde estava quando o item sai da fila (resolvido em outro
// lugar) ou passa a outra pessoa, para a releitura não levar o texto.
function withNoted(groups, noting) {
  if (!noting) return groups;
  const { person, name, id, at } = noting;
  const own = groups.find((g) => (g.person || "-") === person);
  if (!own) return [...groups, { person: person === "-" ? "" : person, name, ids: [id], kept: true }];
  return own.ids.includes(id) ? groups : groups.map((g) => (g === own ? { ...g, ids: [...g.ids.slice(0, at), id, ...g.ids.slice(at)] } : g));
}

export function DecideView({ tick }) {
  const [notice, setNotice] = useState(null);
  const [noting, setNoting] = useState(null);   // a nota aberta: o item, e a pessoa e o lugar da linha dele
  const decide = useResource(read("decide"), tick);
  const done = (n) => { setNotice(n); setNoting(null); decide.reload(); };
  // Um item que espera duas pessoas aparece nas duas: a nota aberta é a daquele grupo.
  const row = (d, item, group) => {
    const open = Boolean(noting && noting.id === item.id && noting.person === (group.person || "-"));
    const notable = d.writable && item.actions.includes("note") && may(d, noteWrite(item));
    const readable = item.kind === "approval" && !item.gone;   // só a tela da spec, que mostra o texto, aprova
    return html`<li data-spec=${item.spec} data-kind=${item.kind} key=${item.id}>
      <${Tag} tone=${item.kind === "approval" ? "accent" : item.kind === "step" ? "neutral" : "critical"}>${item.kind === "approval" ? tr("Aprovar") : item.kind === "step" ? tr("Etapa humana") : tr("Decidir")}<//>
      <div class="queue-text"><a href=${itemHref(item.href)}>${item.title}</a><span class="note" data-test=${item.gone ? "decide-gone" : undefined}>${item.where} · ${item.gone ? tr("saiu da fila enquanto você escrevia") : item.reason}</span></div>
      ${item.spec ? html`<span class="note" data-test="minutes">${tr("atenção: {minutes}", { minutes: minutesText(item.minutes) })}</span>` : null}
      <span class="note">${ago(daysSince(item.since))}</span>
      ${notable || readable ? html`<span class="page-actions">
        ${notable ? html`<button type="button" class="btn btn-small" data-test="decide-note" aria-expanded=${open} onClick=${() => setNoting(open ? null : { id: item.id, item, at: group.ids.indexOf(item.id), person: group.person || "-", name: group.name })}>${item.note ? tr("Nota") : tr("Anotar")}</button>` : null}
        ${readable ? html`<a class="btn btn-small btn-accent" data-test="decide-read" href=${itemHref(item.href)}>${tr("Ler e aprovar")}</a>` : null}</span>` : null}
      ${open ? html`<div class="queue-note"><${NoteForm} spec=${item.spec} wait=${item} onDone=${done} onStale=${decide.reload} /></div>` : null}
    </li>`;
  };
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Board"), href: viewHref("board") }, { text: tr("Esperando") }]} title=${tr("Esperando")}
      lead=${tr("O que espera por uma pessoa: specs prontas sem aprovação, bloqueadas, perguntas sem resposta e etapas humanas em aberto, com os minutos de atenção registrados.")}>
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${ResourceView} resource=${decide} isEmpty=${(d) => !d.items.length && !noting} empty=${tr("Nada espera uma decisão.")}>${(d) => {
      const byId = Object.fromEntries(d.items.map((item) => [item.id, item]));
      const item = (id) => byId[id] || { ...noting.item, gone: true };
      const all = { ...d.groups[0], person: "", name: tr("Tudo o que espera"), ids: d.items.map((i) => i.id), kept: !d.groups.length };
      const groups = withNoted(d.people ? d.groups : [all], noting);
      const asks = [...(d.items.some((i) => i.kind === "approval") ? [["tarefas/approve", tr("aprovar")]] : []),
        ...d.items.filter((i) => i.actions.includes("note")).map((i) => [noteWrite(i), i.note ? tr("responder notas") : tr("registrar nota")])];
      return html`${d.writable ? html`<${RoleNote} data=${d} writes=${asks} />` : null}${d.approve_how && may(d, "tarefas/approve") && d.items.some((i) => i.kind === "approval") ? html`<div class="notice" data-test="approve-how"><p>${inline(d.approve_how)}</p></div>` : null}${groups.map((g) => html`<${Card} flush title=${g.name} note=${g.kept ? "" : askedText(g)} key=${g.person || "-"} data-test="decide-view" data-person=${d.people ? g.person || "" : undefined}>
          <ul class="queue">${g.ids.map((id) => row(d, item(id), g))}</ul><//>`)}`;
    }}<//><//>`;
}
