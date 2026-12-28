// A tela "Entregas": uma linha por marco ou épico com data, previsão, o que falta e o que o segura, onde quem gere pode
// agir, o que mudou desde um dia e o efeito de mudar a prioridade. Só lê: o que se quer mudar vira um pedido ao fluxo do
// PO, que se copia. Nenhuma linha mostra spec; quem quer ver abre o painel.
import {
  html, useState, useRef, useResource, ResourceView, Page, Card, Pill, Progress, Segmented, Select, CopyCommand, dayMonth,
  shortDate, minutesText, detailHref, Checking, tr,
} from "/static/js/kit.js";

const BASE = "/api/panels/entregas";
const link = (row) => html`<a href=${detailHref(row.kind === "milestone" ? "milestone" : "spec", row.id)}>${row.name}</a>`;
const day = (iso) => (iso ? dayMonth(iso) : "—");
const seal = (s) => (s ? html`<${Pill} tone=${s.tone}>${s.word}<//>` : html`<span class="muted">—</span>`);
const since = (iso) => (iso ? tr("desde {date}", { date: shortDate(iso) }) : tr("sem data de abertura"));

// O pedido leva só o id: o nome é texto livre, e quem recebe a colagem é um agente. A pessoa lê o nome aqui.
function Request({ about, command }) {
  return html`<p class="note" data-test="request-about">${about}</p><${CopyCommand} command=${command} />`;
}

function Forecast({ row }) {
  if (row.forecast?.date) return html`<span class="num">${dayMonth(row.forecast.date)}</span>`;
  return html`<span class="sub" data-test="forecast-off">${row.forecast_off || "—"}</span>
    ${row.command ? html`<${Request} about=${tr("O pedido é sobre o épico: {name}", { name: row.name })} command=${row.command} />` : null}`;
}

function Act({ data }) {
  const { waiting, at_risk: risky } = data;
  return html`<${Card} title=${tr("Onde você pode agir")} data-test="act">
    <h3>${tr("Depende de alguém de fora do time")}</h3>
    ${waiting.length ? html`<ul class="rows">${waiting.map((s) => html`<li key=${s.id} data-waiting=${s.id}>
      <span class="grow"><strong>${s.name}</strong>
        <span class="sub">${tr("depende de {who}", { who: s.depends_on })} · ${since(s.opened)}${s.deliveries.length
          ? html` · ${s.deliveries.map((d, i) => html`${i ? ", " : ""}${link(d)}`)}` : null}</span></span></li>`)}</ul>`
      : html`<p class="muted">${tr("Nada em aberto depende de alguém de fora.")}</p>`}
    <h3>${tr("Datas em risco")}</h3>
    ${risky.length ? html`<ul class="rows">${risky.map((r) => html`<li key=${r.id} data-risk=${r.id}>
      <span class="grow">${link(r)}<span class="sub">${tr("data {date}", { date: day(r.due) })}${r.forecast?.date
        ? " · " + tr("Previsão {date}", { date: dayMonth(r.forecast.date) }) : ""}</span></span>${seal(r.situation)}</li>`)}</ul>`
      : html`<p class="muted">${tr("Nenhuma data em risco.")}</p>`}<//>`;
}

const effortText = (effort) => tr("agente {agent} · pessoas {human}",
  { agent: minutesText(effort.agent), human: minutesText(effort.human) });

function Table({ rows }) {
  return html`<p class="note">${tr("No esforço que falta, o que vem do histórico entra pela média do grupo.")}</p>
    <div class="scroll-x"><table class="table marco-table"><thead><tr><th>${tr("Entrega")}</th><th>${tr("Situação")}</th>
      <th>${tr("Data")}</th><th>${tr("Previsão")}</th><th>${tr("Concluído")}</th><th>${tr("Esforço que falta")}</th>
      <th>${tr("Impedimentos")}</th></tr></thead>
    <tbody>${rows.map((r) => html`<tr key=${r.id} data-delivery=${r.id}>
      <td>${link(r)}</td><td>${seal(r.situation)}</td><td class="num">${day(r.due)}</td><td><${Forecast} row=${r} /></td>
      <td>${r.total ? html`<${Progress} done=${r.done} total=${r.total} tone="done" />` : html`<span class="muted">—</span>`}</td>
      <td>${r.total && !r.delivered ? effortText(r.effort) : "—"}</td>
      <td><span class="num">${r.impediments || "—"}</span>${r.depends_on.length
        ? html`<span class="sub">${tr("depende de {who}", { who: r.depends_on.join(", ") })}</span>` : null}</td></tr>`)}
      ${rows.length ? null : html`<tr><td colspan="7" class="muted">${tr("Nada a mostrar.")}</td></tr>`}</tbody></table></div>`;
}

const CHANGES = [
  ["moved", tr("Datas que mudaram"), (c) => [link({ ...c, kind: "milestone" }),
    tr("de {from} para {to}", { from: day(c.from), to: day(c.to) }), c.why]],
  ["delivered", tr("Entregas feitas"), (c) => [link(c), shortDate(c.day)]],
  ["opened", tr("Impedimentos abertos"), (c) => [c.name, shortDate(c.day),
    c.depends_on ? tr("depende de {who}", { who: c.depends_on }) : null]],
  ["closed", tr("Impedimentos encerrados"), (c) => [c.name, shortDate(c.day),
    c.dropped ? tr("descartado") : null]],
];

function Changes({ changes }) {
  if (!changes) return html`<p class="muted">${tr("Escolha um dia para ver o que mudou desde ele.")}</p>`;
  if (CHANGES.every(([key]) => !changes[key].length)) return html`<p class="muted">${tr("Nada registrado desde esse dia.")}</p>`;
  return CHANGES.filter(([key]) => changes[key].length).map(([key, title, parts]) => html`<div key=${key} data-changes=${key}>
    <h3>${title}</h3><ul class="rows">${changes[key].map((c) => {
      const [name, ...rest] = parts(c);
      return html`<li><span class="grow">${name}<span class="sub">${rest.filter(Boolean).join(" · ")}</span></span></li>`;
    })}</ul></div>`);
}

const chance = (side) => (!side ? "—" : !side.date ? side.off || "—"
  : side.chance === null ? dayMonth(side.date) : tr("{date} ({n}% de chance)", { date: dayMonth(side.date), n: side.chance }));

function Effect({ path, tick }) {
  const res = useResource(path, tick);
  return html`<${ResourceView} resource=${res}>${(d) => !d.ok
    ? html`<p class="muted" data-test="effect-off">${tr("Sem previsão: ainda há pouco histórico.")}</p>`
    : html`<div class="scroll-x" data-test="effect"><table class="table"><thead><tr><th>${tr("Marco")}</th><th>${tr("Data")}</th>
        <th>${tr("Previsão hoje")}</th><th>${tr("Com a mudança")}</th><th></th></tr></thead>
      <tbody>${d.rows.map((r) => html`<tr key=${r.id} data-effect=${r.id}>
        <td>${r.name}</td><td class="num">${day(r.due)}</td><td>${chance(r.before)}</td><td>${chance(r.after)}</td>
        <td>${r.loses ? html`<${Pill} tone="critical">${tr("perde a data")}<//>`
          : r.worse ? html`<${Pill} tone="attention">${tr("piora")}<//>` : null}</td></tr>`)}</tbody></table></div>
      <p class="note">${tr("Nada foi gravado. Para pedir a mudança, copie e rode no agente.")}</p>
      <${Request} about=${tr("O pedido é sobre o marco: {name}", { name: d.name })} command=${d.command} />`}<//>`;
}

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
  return html`<${Card} title=${tr("E se a prioridade mudar")} data-test="what-if">
    <p class="note">${tr("Veja quem perde a data se um marco passar à frente ou ganhar trabalho. Nada é gravado.")}</p>
    <form class="form" onSubmit=${submit}>
      <${Select} label=${tr("Marco")} value=${milestone} all=${tr("Escolha um marco")} test="what-if-milestone"
        onPick=${(v) => { setMilestone(v); setPath(""); }} options=${milestones.map((m) => [m.id, m.name])} />
      <label class="check"><input type="checkbox" checked=${ahead} data-test="what-if-ahead"
        onChange=${(e) => { setAhead(e.target.checked); setPath(""); }} />${tr("Passar à frente dos outros")}</label>
      <label>${tr("Specs a acrescentar")}<input type="number" min="1" max="1000" value=${add} data-test="what-if-add"
        onInput=${(e) => { setAdd(e.target.value); setPath(""); }} /></label>
      <div class="dialog-actions"><button type="submit" class="btn primary" data-test="what-if-see"
        disabled=${!milestone || !(ahead || add)}>${tr("Ver o efeito")}</button></div>
    </form>
    ${path ? html`<div class="after-form"><${Effect} path=${path} tick=${tick} /></div>` : null}<//>`;
}

export default function Entregas({ tick }) {
  const [by, setBy] = useState("milestone");
  const [from, setFrom] = useState("");
  const [hidden, setHidden] = useState(true);
  const query = new URLSearchParams({ by, ...(from ? { since: from } : {}) });
  const res = useResource(`${BASE}/entregas?${query}`, tick);
  // Trocar a vista ou o dia não desmonta a tela: o que se via fica até a resposta, e a simulação não se perde.
  const last = useRef(null);
  if (res.data) last.current = res.data;
  const shown = { ...res, data: res.data || last.current };
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Entregas") }]} title=${tr("Entregas")}
      lead=${tr("Cada entrega com a data combinada, a previsão, o que falta e onde você pode agir.")}>
    <${ResourceView} resource=${shown}>${(d) => html`<${Checking} n=${d.checking} />
      <${Act} data=${d} />
      <section class="card card-flush" aria-label=${tr("Entregas")} data-test="deliveries">
        <div class="marco-bar"><${Segmented} label=${tr("Ver por")} value=${by} onPick=${setBy} test="by"
            options=${[["milestone", tr("Marcos")], ["epic", tr("Épicos")]]} />
          <label class="check"><input type="checkbox" checked=${hidden} data-test="hide-delivered"
            onChange=${(e) => setHidden(e.target.checked)} />${tr("Esconder entregues")}</label></div>
        <${Table} rows=${d.rows.filter((r) => !hidden || !r.delivered)} /></section>
      <p class="note" data-test="assumes">${tr("A previsão supõe que o time puxa as specs na ordem do ranking. O esforço que falta não é data: o trabalho anda em paralelo.")}</p>
      <${Card} title=${tr("O que mudou desde")} data-test="changes">
        <label class="field">${tr("Dia")} <input type="date" value=${from} max=${d.today} data-test="since"
          onChange=${(e) => setFrom(e.target.value)} /></label>
        <${Changes} changes=${d.changes} /><//>
      <${WhatIf} milestones=${d.milestones} tick=${tick} />
      <code class="command" data-test="view-cli">${d.cli}</code>`}<//><//>`;
}
