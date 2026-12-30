// A tela "Entregas": uma linha por marco ou épico com data, previsão, o que falta e o que o segura, onde quem gere pode
// agir e o que foi entregue e travado desde um dia. Só lê: o que se quer mudar vira um pedido ao fluxo do PO, que se
// copia. Nenhuma linha mostra spec; quem quer ver abre o painel. As datas que mudaram e a simulação ficam em Marcos.
import {
  html, useState, useRef, useResource, ResourceView, Page, Card, Pill, Progress, Segmented, CopyCommand, dayMonth,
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

export default function Entregas({ tick }) {
  const [by, setBy] = useState("milestone");
  const [from, setFrom] = useState("");
  const [hidden, setHidden] = useState(true);
  const query = new URLSearchParams({ by, ...(from ? { since: from } : {}) });
  const res = useResource(`${BASE}/entregas?${query}`, tick);
  // Trocar a vista ou o dia não desmonta a tela: o que se via fica até a resposta.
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
      <code class="command" data-test="view-cli">${d.cli}</code>`}<//><//>`;
}
