// A tela "Marcos": uma tabela das datas combinadas, sempre por data, com as sem data no fim e marcadas. As entregues
// começam escondidas. O detalhe de um marco (o que o impede, histórico, stories, esforço, notas) é do painel ao lado,
// que "#/portfolio/marcos/<id>" também abre. As contagens são as do `cq specs milestones`; sem previsão, a tela não
// escreve previsão.
import {
  html, useState, useEffect, useResource, ResourceView, Page, Card, Pill, Progress, dayMonth, detailHref, may, RoleNote,
  Checking, tr, trn,
} from "/static/js/kit.js";
import { BASE, MilestoneDialog } from "/static/screens/portfolio/common.js";

function Table({ list }) {
  return html`<div class="scroll-x"><table class="table marco-table"><thead><tr><th>${tr("Data")}</th><th>${tr("Marco")}</th>
      <th>${tr("Situação")}</th><th>${tr("Dono")}</th><th>${tr("Progresso")}</th><th>${tr("Falta")}</th><th>${tr("Impedimentos")}</th>
      <th>${tr("Projetos")}</th></tr></thead>
    <tbody>${list.map((m) => html`<tr key=${m.id} data-marco=${m.id}>
      <td class="num">${m.due ? dayMonth(m.due) : html`<${Pill} tone="attention">${tr("sem data")}<//>`}</td>
      <td><a href=${detailHref("milestone", m.id)}>${m.name}</a></td>
      <td>${m.situation ? html`<${Pill} tone=${m.situation.tone}>${m.situation.word}<//>` : null}
        ${m.forecast?.date ? html`<span class="sub" data-test="forecast">${tr("Previsão {date}", { date: dayMonth(m.forecast.date) })}</span>` : null}
        ${m.forecast_off ? html`<span class="sub" data-test="forecast-off">${m.forecast_off}</span>` : null}</td>
      <td>${m.owner || "—"}</td>
      <td>${m.totals.total ? html`<${Progress} done=${m.totals.done} total=${m.totals.total} tone="done" />` : html`<span class="muted">${tr("sem specs")}</span>`}</td>
      <td class="num">${m.totals.remaining ? trn("{n} story", "{n} stories", m.totals.remaining) : "—"}</td>
      <td class="num">${m.impediments || "—"}</td>
      <td>${m.projects.length ? m.projects.map((p, i) => html`${i ? ", " : ""}<a href=${detailHref("project", p.id)}>${p.name}</a>`) : "—"}</td></tr>`)}
      ${list.length ? null : html`<tr><td colspan="8" class="muted">${tr("Nenhum marco em aberto.")}</td></tr>`}</tbody></table></div>`;
}

export function MarcosView({ tick, item: id }) {
  const [asking, setAsking] = useState(false);
  const [hidden, setHidden] = useState(true);
  const res = useResource(`${BASE}/marcos`, tick);
  const data = res.data;
  // O shell abre o painel do endereço com que a página chegou; este é o de um link de dentro do portal.
  useEffect(() => {
    if (!id || location.hash.includes("?")) return;
    history.replaceState({ detail: 0 }, "", location.hash + "?d=milestone:" + encodeURIComponent(id));
    window.dispatchEvent(new Event("hashchange"));
  }, [id]);
  const actions = html`<a class="btn" href="#/portfolio/gantt">${tr("Ver no Gantt")}</a>
    ${data && data.writable && may(data, "portfolio/milestone-new") ? html`<button type="button" class="btn primary" data-test="milestone-new" onClick=${() => setAsking(true)}>${tr("Novo marco")}</button>` : null}`;
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Marcos") }]} title=${tr("Marcos")} actions=${actions}
      lead=${tr("Datas de entrega combinadas e o que falta para cada uma. Uma story pode servir a vários marcos, de épicos diferentes. As dependências entram sozinhas.")}>
    <${ResourceView} resource=${res}>${(d) => html`${d.writable ? html`<${RoleNote} data=${d} writes=${[["portfolio/milestone-new", tr("criar marco")]]} />` : null}${d.milestones.length ? html`
      <${Checking} n=${d.checking} />
      <section class="card card-flush" aria-label=${tr("Marcos por data")} data-test="milestones">
        <div class="marco-bar"><label class="check"><input type="checkbox" checked=${hidden} data-test="hide-delivered"
          onChange=${(e) => setHidden(e.target.checked)} />${tr("Esconder entregues")}</label></div>
        <${Table} list=${d.milestones.filter((m) => !hidden || !m.situation || m.situation.key !== "delivered")} /></section>
      ${d.milestones.some((m) => m.forecast) ? html`<p class="note" data-test="assumes">${tr("As previsões supõem que o time puxa as specs na ordem do ranking.")}</p>` : null}
      <p class="note" data-test="who-orders">${tr("Os marcos aparecem por data; a ordem das specs é o ranking que o autopilot escreve.")}</p>`
      : html`<${Card} data-test="no-milestone"><h2>${tr("Nenhum marco declarado")}</h2>
          <p>${tr("Um marco é uma data de entrega combinada, com o que precisa estar pronto até ela. Ligue specs, features ou épicos a ele: as dependências entram sozinhas.")}</p>
          ${d.writable && may(d, "portfolio/milestone-new") ? html`<p class="sub-head"><button type="button" class="btn primary" onClick=${() => setAsking(true)}>${tr("Criar o primeiro marco")}</button></p>` : null}<//>`}`}<//>
    ${asking ? html`<${MilestoneDialog} onClose=${() => setAsking(false)}
      onDone=${(done) => { if (done) location.hash = detailHref("milestone", done.milestone); res.reload(); }} />` : null}<//>`;
}
