// A tela "Marcos": uma tabela das datas combinadas, sempre por data, com as sem data no fim e marcadas. As entregues
// começam escondidas. O detalhe de um marco (o que o impede, histórico, stories, esforço, notas) é do painel ao lado,
// que "#/portfolio/marcos/<id>" também abre. As contagens são as do `cq specs milestones`; sem previsão, a tela não
// escreve previsão.
import {
  html, useState, useEffect, useResource, ResourceView, Page, Card, Pill, dayMonth, detailHref, may, RoleNote,
  Checking, CopyCommand, Select, shortDate, tr, trn,
} from "/static/js/kit.js";
import { BASE, MilestoneDialog } from "/static/screens/portfolio/common.js";

function Done({ totals }) {
  if (!totals.total) return html`<span class="muted">${tr("sem specs")}</span>`;
  return html`<span class="marco-done"><span class="progress"><span class="track"><span class="fill seg-done"
    style=${{ width: Math.round((totals.done / totals.total) * 100) + "%" }}></span></span></span>
    <span class="sub">${trn("{done} de {total} concluída", "{done} de {total} concluídas", totals.total, { done: totals.done, total: totals.total })}</span></span>`;
}

const missing = (totals) => (totals.remaining ? trn("{n} story", "{n} stories", totals.remaining)
  : totals.total ? tr("nada") : "—");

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
      <td><${Done} totals=${m.totals} /></td>
      <td class="num">${missing(m.totals)}</td>
      <td class="num">${m.impediments || "—"}</td>
      <td>${m.projects.length ? m.projects.map((p, i) => html`${i ? ", " : ""}<a href=${detailHref("project", p.id)}>${p.name}</a>`) : "—"}</td></tr>`)}
      ${list.length ? null : html`<tr><td colspan="8" class="muted">${tr("Nenhum marco em aberto.")}</td></tr>`}</tbody></table></div>`;
}

const link = (m) => html`<a href=${detailHref("milestone", m.id)}>${m.name}</a>`;
const day = (iso) => (iso ? dayMonth(iso) : "—");

function Moved({ path, tick }) {
  const res = useResource(path, tick);
  return html`<${ResourceView} resource=${res}>${(d) => (d.moved.length
    ? html`<ul class="rows" data-changes="moved">${d.moved.map((c) => html`<li><span class="grow">${link(c)}
        <span class="sub">${[tr("de {from} para {to}", { from: day(c.from), to: day(c.to) }), c.why].filter(Boolean).join(" · ")}</span></span></li>`)}</ul>`
    : html`<p class="muted">${tr("Nenhuma data mudou desde esse dia.")}</p>`)}<//>`;
}

function DateChanges({ today, tick }) {
  const [since, setSince] = useState("");
  return html`<section class="card marco-card" aria-label=${tr("Datas que mudaram desde")} data-test="changes">
    <div class="marco-row"><h2>${tr("Datas que mudaram desde")}</h2>
      <label>${tr("Dia")} <input type="date" value=${since} max=${today} data-test="since" onChange=${(e) => setSince(e.target.value)} /></label></div>
    ${since ? html`<${Moved} path=${`${BASE}/date-changes?since=${encodeURIComponent(since)}`} tick=${tick} />`
      : html`<p class="muted">${tr("Escolha um dia para ver as datas que mudaram desde ele.")}</p>`}</section>`;
}

const chance = (side) => (!side ? "—" : !side.date ? side.off || "—"
  : side.chance === null ? dayMonth(side.date) : tr("{date} ({n}% de chance)", { date: dayMonth(side.date), n: side.chance }));

function Effect({ path, tick }) {
  const res = useResource(path, tick);
  return html`<${ResourceView} resource=${res}>${(d) => !d.ok
    ? html`<p class="muted" data-test="effect-off">${tr("Sem previsão: ainda há pouco histórico.")}</p>`
    : html`<div class="scroll-x" data-test="effect"><table class="table"><thead><tr><th>${tr("Marco")}</th><th>${tr("Data")}</th>
        <th>${tr("Previsão hoje")}</th><th>${tr("Com a mudança")}</th><th>${tr("Efeito")}</th></tr></thead>
      <tbody>${d.rows.map((r) => html`<tr key=${r.id} data-effect=${r.id}>
        <td>${r.name}</td><td class="num">${day(r.due)}</td><td>${chance(r.before)}</td><td>${chance(r.after)}</td>
        <td>${r.loses ? html`<${Pill} tone="critical">${tr("perde a data")}<//>`
          : r.worse ? html`<${Pill} tone="attention">${tr("piora")}<//>` : null}</td></tr>`)}</tbody></table></div>
      <p class="note">${tr("Nada foi gravado. Para pedir a mudança, copie e rode no agente.")}</p>
      <p class="note" data-test="request-about">${tr("O pedido é sobre o marco: {name}", { name: d.name })}</p>
      <${CopyCommand} command=${d.command} />`}<//>`;
}

// O pedido leva só o id: o nome é texto livre, e quem recebe a colagem é um agente. A pessoa lê o nome na tela.
function WhatIf({ milestones, tick }) {
  const [milestone, setMilestone] = useState("");
  const [ahead, setAhead] = useState(true);
  const [add, setAdd] = useState("");
  const [path, setPath] = useState("");
  const submit = (event) => {
    event.preventDefault();
    const query = new URLSearchParams({ milestone });
    if (ahead) query.set("ahead", "1");
    if (add) query.set("add", add);
    setPath(`${BASE}/simulate?${query}`);
  };
  return html`<section class="card marco-card" aria-label=${tr("E se a prioridade mudar")} data-test="what-if">
    <h2>${tr("E se a prioridade mudar")}</h2>
    <p class="note">${tr("Veja quem perde a data se um marco passar à frente ou ganhar trabalho. Nada é gravado.")}</p>
    <form class="form marco-row" onSubmit=${submit}>
      <${Select} label=${tr("Marco")} value=${milestone} all=${tr("Escolha um marco")} test="what-if-milestone"
        onPick=${(v) => { setMilestone(v); setPath(""); }} options=${milestones.map((m) => [m.id, m.name])} />
      <label class="check"><input type="checkbox" checked=${ahead} data-test="what-if-ahead"
        onChange=${(e) => { setAhead(e.target.checked); setPath(""); }} />${tr("Passar à frente dos outros")}</label>
      <label>${tr("Specs a acrescentar")}<input type="number" min="1" max="1000" value=${add} data-test="what-if-add"
        onInput=${(e) => { setAdd(e.target.value); setPath(""); }} /></label>
      <button type="submit" class="btn primary" data-test="what-if-see" disabled=${!milestone || !(ahead || add)}>${tr("Ver o efeito")}</button>
    </form>
    ${path ? html`<${Effect} path=${path} tick=${tick} />` : null}</section>`;
}

const shownOf = (list, hidden) => list.filter((m) => !hidden || !m.situation || m.situation.key !== "delivered");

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
          onChange=${(e) => setHidden(e.target.checked)} />${tr("Esconder entregues")}</label>
          <span class="note marco-count" role="status">${trn("{n} de {total} marco", "{n} de {total} marcos", d.milestones.length, { n: shownOf(d.milestones, hidden).length, total: d.milestones.length })}</span></div>
        <${Table} list=${shownOf(d.milestones, hidden)} /></section>
      ${d.milestones.some((m) => m.forecast) ? html`<p class="note" data-test="assumes">${tr("As previsões supõem que o time puxa as specs na ordem do ranking.")}</p>` : null}
      <p class="note" data-test="who-orders">${tr("Os marcos aparecem por data; a ordem das specs é o ranking que o autopilot escreve.")}</p>
      <${DateChanges} today=${d.today} tick=${tick} />
      <${WhatIf} milestones=${d.milestones.filter((m) => m.open)} tick=${tick} />`
      : html`<${Card} data-test="no-milestone"><h2>${tr("Nenhum marco declarado")}</h2>
          <p>${tr("Um marco é uma data de entrega combinada, com o que precisa estar pronto até ela. Ligue specs, features ou épicos a ele: as dependências entram sozinhas.")}</p>
          ${d.writable && may(d, "portfolio/milestone-new") ? html`<p class="sub-head"><button type="button" class="btn primary" onClick=${() => setAsking(true)}>${tr("Criar o primeiro marco")}</button></p>` : null}<//>`}`}<//>
    ${asking ? html`<${MilestoneDialog} onClose=${() => setAsking(false)}
      onDone=${(done) => { if (done) location.hash = detailHref("milestone", done.milestone); res.reload(); }} />` : null}<//>`;
}
