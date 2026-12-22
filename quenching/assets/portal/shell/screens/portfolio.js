// A tela "Portfólio": cada épico como uma linha, com o progresso por onda, a mistura de estágios e os membros em risco,
// e o Gantt do cronograma do store (porte de bricksmith static/screens/portfolio.js). Vistas: "portfolio" (padrão) e
// "gantt". As duas só leem. Datas vêm do cronograma, nunca inventadas: uma spec sem data é listada à parte. O Gantt fica
// em /static/screens/portfolio/ (a tela é servida em /screens/portfolio.js, então os imports são absolutos).
import { html, useState, useResource, ResourceView } from "/static/js/kit.js";
import { Gantt, GanttTable } from "/static/screens/portfolio/gantt.js";

const BASE = "/api/panels/portfolio";
const TABS = [["portfolio", "Portfólio"], ["gantt", "Gantt"]];
const href = (view) => "#/portfolio" + (view === "portfolio" ? "" : "/" + view);
const query = (name, params) => {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  return `${BASE}/${name}${q ? "?" + q : ""}`;
};

function Command({ cli }) {
  return cli ? html`<p class="view-cli muted">A mesma resposta pela CLI: <code data-test="view-cli">${cli}</code></p>` : null;
}

function Tabs({ current }) {
  return html`<nav class="tabs" aria-label="Vistas do portfólio">${TABS.map(([view, label]) => html`<a href=${href(view)}
    aria-current=${current === view ? "page" : undefined} data-view=${view}>${label}</a>`)}</nav>`;
}

function Source() {
  return html`<p class="muted" data-test="pf-source">Fonte: o store de specs (cronograma e épicos, só leitura).</p>`;
}

function WaveBar({ wave }) {
  const pct = wave.total ? Math.round((wave.done / wave.total) * 100) : 0;
  const blocked = wave.total ? Math.round((wave.blocked / wave.total) * 100) : 0;
  return html`<li class="pf-wave" data-wave=${wave.wave}>
    <span class="pf-wave-title">${wave.wave}. ${wave.title}</span>
    <span class="pf-bar" role="progressbar" aria-valuemin="0" aria-valuemax=${wave.total} aria-valuenow=${wave.done}
        aria-label=${`${wave.title}: ${wave.done} de ${wave.total} prontas`}>
      <span class="pf-done" style=${{ width: pct + "%" }}></span><span class="pf-blocked" style=${{ width: blocked + "%" }}></span></span>
    <span data-test="wave-numbers">${wave.done}/${wave.total} prontas${wave.blocked ? ` · ■ ${wave.blocked} bloqueadas` : ""}</span></li>`;
}

function EpicRow({ row }) {
  if (row.error) {
    return html`<li class="pf-row" data-epic=${row.id}><h3>#${row.id} ${row.title}</h3>
      <p class="notice notice-error" role="alert">Este épico não pôde ser lido: ${row.error}</p></li>`;
  }
  const mix = Object.entries(row.mix);
  return html`<li class="pf-row" data-epic=${row.id}>
    <h3><a href=${`#/tarefas/${encodeURIComponent("epic:" + row.id)}`}>#${row.id} ${row.title}</a>
      ${row.progress ? html`<span class="muted" data-test="epic-progress"> ${row.progress.done}/${row.progress.total} prontas</span>` : null}</h3>
    <p class="muted" data-test="epic-dates">${row.dates ? `${row.dates.start} a ${row.dates.end}` : "Sem datas nas specs"}</p>
    <ul class="pf-waves">${row.waves.map((w) => html`<${WaveBar} wave=${w} />`)}</ul>
    <p data-test="stage-mix">${mix.length ? mix.map(([stage, n]) => html`<span class="chip">${stage} ${n}</span> `) : "Sem membros."}</p>
    ${row.at_risk.length ? html`<div data-test="at-risk"><strong>■ Em risco (${row.at_risk.length})</strong>
      <ul>${row.at_risk.map((m) => html`<li data-risk=${m.label}>${m.label} ${m.title}: ${m.reason}</li>`)}</ul></div>`
      : html`<p class="muted" data-test="at-risk-none">Nenhum membro em risco.</p>`}
  </li>`;
}

function PortfolioView({ tick }) {
  const res = useResource(query("portfolio", {}), tick);
  return html`<section data-test="portfolio-view"><${Source} />
    <${ResourceView} resource=${res} isEmpty=${(d) => !d.rows.length} empty="Nenhum épico corresponde.">${(d) => html`
      ${d.checking ? html`<p class="notice" role="status" data-test="checking">Consultando ${d.checking} PRs no provedor: os membros sem resposta aparecem como não verificados e o número em risco ainda pode cair.</p>` : null}
      <ul class="pf-rows">${d.rows.map((row) => html`<${EpicRow} row=${row} />`)}</ul>
      <${Command} cli=${d.cli} />`}<//></section>`;
}

function GanttView({ tick }) {
  const [filters, setFilters] = useState({ epic: "", zoom: "week" });
  const res = useResource(query("gantt", filters), tick);
  return html`<section data-test="gantt-view"><${Source} />
    <${ResourceView} resource=${res}>${(d) => html`
      <div class="board-bar"><form class="filters" onSubmit=${(e) => e.preventDefault()}>
        <label>Épico <select value=${filters.epic} data-test="gantt-epic"
          onChange=${(e) => setFilters({ ...filters, epic: e.target.value })}><option value="">Todos</option>
          ${d.epics.map((e) => html`<option value=${e.id}>#${e.id} ${e.title}</option>`)}</select></label>
        <span role="group" aria-label="Zoom">${[["week", "semana"], ["month", "mês"]].map(([z, label]) => html`<button type="button"
          class="btn btn-small" data-zoom=${z} aria-pressed=${filters.zoom === z}
          onClick=${() => setFilters({ ...filters, zoom: z })}>${label}</button> `)}</span>
      </form></div>
      ${d.bars.length ? html`<${Gantt} data=${d} />
        <p data-test="critical-path">${d.critical_path.length ? `◆ Caminho crítico: ${d.critical_path.map((i) => "#" + i).join(" → ")}` : "Sem caminho crítico."}</p>
        <${GanttTable} bars=${d.bars} />`
        : html`<p class="empty" data-test="gantt-empty">${d.reason}</p>`}
      <details data-test="undated"><summary>Sem datas (${d.undated.length})</summary>
        ${d.undated.length ? html`<ul>${d.undated.map((u) => html`<li data-undated=${u.id}>#${u.id} ${u.title}</li>`)}</ul>`
          : html`<p class="muted">Toda spec desta vista tem data.</p>`}</details>
      <${Command} cli=${d.cli} />`}<//></section>`;
}

export default function PortfolioScreen({ view, tick }) {
  const name = view === "gantt" ? "gantt" : "portfolio";
  return html`<div class="portfolio" data-test="portfolio" data-view=${name}><${Tabs} current=${name} />
    ${name === "gantt" ? html`<${GanttView} tick=${tick} />` : html`<${PortfolioView} tick=${tick} />`}</div>`;
}
