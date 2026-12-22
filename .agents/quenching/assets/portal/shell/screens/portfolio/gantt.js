// O Gantt da tela Portfólio (porte de bricksmith static/screens/portfolio/gantt.js): um SVG desenhado só da leitura
// "gantt". Uma barra vai do início ao fim da própria spec (uma spec só com meta é um losango); datas nunca são
// derivadas aqui. O caminho crítico leva contorno e "◆ crítico" no rótulo, então a cor nunca o carrega sozinha.
import { html } from "/static/js/kit.js";

const DAY = 86_400_000;
const WIDTH_PER_DAY = { week: 14, month: 4 };
const LAYOUT = { label: 250, rowH: 30, top: 38, pad: 16 };
const parse = (iso) => Date.parse(iso + "T00:00:00Z");
const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
const clip = (text, n) => (text.length > n ? text.slice(0, n - 1) + "…" : text);

// Marcas: toda segunda no zoom de semana, todo dia 1º no zoom de mês.
function ticks(from, to, zoom) {
  const out = [];
  for (let t = from; t <= to; t += DAY) {
    const d = new Date(t);
    if (zoom === "week" ? d.getUTCDay() === 1 : d.getUTCDate() === 1) out.push(t);
  }
  return out;
}

export function Gantt({ data }) {
  const { bars, edges, today, zoom } = data;
  const perDay = WIDTH_PER_DAY[zoom] || WIDTH_PER_DAY.week;
  const times = bars.flatMap((b) => [parse(b.start), parse(b.end)]);
  const t0 = parse(today);
  const from = Math.min(...times, t0) - 3 * DAY;
  const to = Math.max(...times, t0) + 3 * DAY;
  const x = (ms) => LAYOUT.label + ((ms - from) / DAY) * perDay;
  const ordered = [...bars].sort((a, b) => a.start.localeCompare(b.start) || a.id.localeCompare(b.id, undefined, { numeric: true }));
  const row = Object.fromEntries(ordered.map((b, i) => [b.id, i]));
  const y = (id) => LAYOUT.top + row[id] * LAYOUT.rowH;
  const width = x(to) + LAYOUT.pad;
  const height = LAYOUT.top + ordered.length * LAYOUT.rowH + LAYOUT.pad;
  const byId = Object.fromEntries(bars.map((b) => [b.id, b]));
  return html`<div class="graph-scroll"><svg class="gantt" data-test="gantt" data-zoom=${zoom} viewBox=${`0 0 ${width} ${height}`}
      width=${width} height=${height} role="img" aria-label="Gantt das specs com data">
    <defs><marker id="gantt-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
      <path d="M0,0 L10,5 L0,10 z" class="edge-head" /></marker></defs>
    ${ticks(from, to, zoom).map((t) => html`<g class="tick" data-tick=${iso(t)}>
      <line x1=${x(t)} x2=${x(t)} y1=${LAYOUT.top - 6} y2=${height - LAYOUT.pad} />
      <text x=${x(t) + 3} y="14">${iso(t).slice(zoom === "week" ? 5 : 0, zoom === "week" ? 10 : 7)}</text></g>`)}
    ${ordered.map((b) => {
      const top = y(b.id);
      const label = `#${b.id} ${clip(b.title, 26)}${b.critical ? " ◆ crítico" : ""}`;
      const x1 = x(parse(b.start)), x2 = x(parse(b.end) + DAY);
      const mid = top + LAYOUT.rowH / 2;
      const shape = b.milestone
        ? html`<path d=${`M${x1},${mid} l9,-9 l9,9 l-9,9 z`} class="bar-milestone" />`
        : html`<rect x=${x1} y=${top + 6} width=${Math.max(6, x2 - x1)} height=${LAYOUT.rowH - 12} rx="4" class="bar-fill" />`;
      return html`<g class=${"bar" + (b.critical ? " critical" : "")} data-bar=${b.id} data-critical=${b.critical ? "yes" : "no"}
          data-milestone=${b.milestone ? "yes" : "no"}>
        <title>${`#${b.id} ${b.title}: ${b.start} a ${b.end}${b.slip_days ? `, atrasada ${b.slip_days} dias` : ""}`}</title>
        <text x="8" y=${mid + 4} class="bar-label">${label}</text>${shape}
        ${b.slip_days ? html`<text x=${x2 + 6} y=${mid + 4} class="bar-slip">+${b.slip_days}d</text>` : null}</g>`;
    })}
    ${edges.filter((e) => row[e.from] !== undefined && row[e.to] !== undefined).map((e) => {
      const a = byId[e.from], b = byId[e.to];
      const x1 = x(parse(a.end) + DAY), y1 = y(e.from) + LAYOUT.rowH / 2;
      const x2 = x(parse(b.start)), y2 = y(e.to) + LAYOUT.rowH / 2;
      const mid = Math.max(x1 + 8, (x1 + x2) / 2);
      return html`<path class="edge" data-edge=${`${e.from}->${e.to}`} marker-end="url(#gantt-arrow)"
        d=${`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${Math.max(x1, x2 - 2)},${y2}`} />`;
    })}
    <g class="today" data-test="today-line" data-today=${today}>
      <line x1=${x(t0)} x2=${x(t0)} y1=${LAYOUT.top - 10} y2=${height - LAYOUT.pad} />
      <text x=${x(t0) + 4} y=${height - 4}>hoje ${today}</text></g>
  </svg></div>`;
}

export function GanttTable({ bars }) {
  return html`<table class="members" data-test="gantt-table"><caption class="muted">As mesmas barras em tabela</caption>
    <thead><tr><th>Spec</th><th>Início</th><th>Fim</th><th>Tipo</th><th>Caminho</th><th>Atraso</th></tr></thead>
    <tbody>${bars.map((b) => html`<tr data-bar-row=${b.id}><td>#${b.id} ${b.title}</td><td>${b.start}</td><td>${b.end}</td>
      <td>${b.milestone ? "◇ marco (só meta)" : "barra"}</td><td>${b.critical ? "◆ crítico" : "fora do caminho crítico"}</td>
      <td>${b.slip_days ? `${b.slip_days} dias` : "nenhum"}</td></tr>`)}</tbody></table>`;
}
