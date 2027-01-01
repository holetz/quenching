// A tela "Acompanhamento": os bloqueios de agora e o que foi entregue no período, com os mesmos filtros para os dois. Só
// lê: uma leitura responde a página inteira, e todo número vem das mesmas linhas que a lista mostra. Os filtros moram no
// endereço (`address.js`); o período, o "ver por" e o agrupamento são da visita.
import {
  html, useState, useRef, useResource, ResourceView, Page, Pill, Segmented, Select, Checking, Empty, useFilters,
  setFilters, dayMonth, detailHref, LANGUAGE, byText, tr, trn,
} from "/static/js/kit.js";

const BASE = "/api/panels/entregas";
const PERIODS = [["7", tr("7 dias")], ["14", tr("14 dias")], ["30", tr("30 dias")], ["week", tr("Esta semana")], ["month", tr("Este mês")]];
const FILTERS = [["owner", tr("Responsável")], ["team", tr("Time")], ["milestone", tr("Marco")], ["project", tr("Projeto")],
  ["type", tr("Tipo")], ["epic", tr("Épico")]];
const days = (n) => trn("{n} dia", "{n} dias", n);
const specs = (n) => trn("{n} spec", "{n} specs", n);
const dayNumber = (iso) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) / 86_400_000;
const isoDay = (n) => new Date(n * 86_400_000).toISOString().slice(0, 10);
const specLink = (spec, text) => html`<a href=${detailHref("spec", spec)}>${text}</a>`;
const milestoneLink = (id, text) => html`<a href=${detailHref("milestone", id)}>${text}</a>`;

// Com o que o período é comparado, como se diz depois de "a mais que".
function previousName({ kind, start, previous_start: previous }) {
  if (kind === "week") return tr("a semana anterior");
  if (kind === "month") {
    const before = new Date(previous + "T12:00:00");
    return previous.endsWith("-01") ? tr("os mesmos dias de {month}", { month: before.toLocaleDateString(LANGUAGE, { month: "long" }) })
      : tr("os {n} dias antes deste mês", { n: dayNumber(start) - dayNumber(previous) });
  }
  return tr("os {n} dias anteriores", { n: kind });
}

function comparison(data) {
  const { count, previous } = data.delivered;
  const name = previousName(data.period);
  if (!previous) return tr("sem entregas para comparar com {name}", { name });
  const diff = count - previous;
  return diff === 0 ? tr("mesmo número que {name}", { name })
    : tr(diff > 0 ? "{n} a mais que {name}" : "{n} a menos que {name}", { n: Math.abs(diff), name });
}

// O texto de "Copiar resumo": o período, os números e os bloqueios, em linhas simples.
function summaryText(data) {
  const d = data.delivered, { start, end } = data.period;
  return [
    tr("Acompanhamento de {from} a {to}", { from: dayMonth(start), to: dayMonth(end) }),
    d ? tr("{specs} ({comparison}), {n} de correção", { specs: trn("{n} spec entregue", "{n} specs entregues", d.count), comparison: comparison(data), n: d.corrections })
      : tr("Entregas não lidas: {why}", { why: data.unread }),
    d && d.median !== null ? tr("Tempo até a entrega: metade em até {days}", { days: days(d.median) }) : "",
    data.waiting ? tr("Fora de produção: {n}", { n: data.waiting.count }) : "",
    data.blocks.length ? tr("Bloqueios:") : tr("Nada parado."),
    ...data.blocks.map((b) => "- " + [b.name, b.who ? tr("depende de {who}", { who: b.who }) : "",
      b.days === null ? "" : tr("parado há {days}", { days: days(b.days) })].filter(Boolean).join(", ")),
  ].filter(Boolean).join("\n");
}

function CopySummary({ data }) {
  const [said, setSaid] = useState("");
  const copy = async () => {
    try { await navigator.clipboard.writeText(summaryText(data)); setSaid(tr("Resumo copiado.")); }
    catch { setSaid(tr("Não foi possível copiar o resumo.")); }
  };
  return html`<span class="note" role="status">${said}</span>
    <button type="button" class="btn" data-test="copy-summary" onClick=${copy}>${tr("Copiar resumo")}</button>`;
}

function Filters({ data }) {
  const filters = useFilters();
  const set = (name, value) => setFilters({ ...filters, [name]: value });
  const on = Object.keys(data.filters).length;
  return html`<section class="card ac-filters" aria-label=${tr("Filtros")} data-test="filters">
    ${FILTERS.map(([name, label]) => html`<${Select} key=${name} label=${label}
      value=${data.filters[name] || ""} all=${tr("Todos")} options=${data.offers[name].map((o) => [o.id, o.name])}
      onPick=${(value) => set(name, value)} test=${"filter-" + name} />`)}
    ${on ? html`<button type="button" class="more" data-test="filters-clear" onClick=${() => setFilters({})}>${tr("Limpar")}</button>` : null}
  </section>`;
}

function Blocks({ blocks }) {
  return html`<section class="card card-flush" aria-label=${tr("Bloqueios")} data-test="blocks">
    <header class="card-head start"><h2>${tr("Bloqueios")}</h2><span class="note" role="status">${blocks.length
      ? trn("{n} item parado, do mais antigo ao mais novo", "{n} itens parados, do mais antigo ao mais novo", blocks.length)
      : tr("Nada parado com estes filtros.")}</span></header>
    ${blocks.length ? html`<div class="scroll-x"><table class="table ac-blocks">
      <thead><tr><th scope="col">${tr("O que falta")}</th><th scope="col">${tr("Quem destrava")}</th><th scope="col">${tr("Parado há")}</th>
        <th scope="col">${tr("O que segura")}</th><th scope="col">${tr("Marco afetado")}</th></tr></thead>
      <tbody>${blocks.map((b) => html`<tr key=${b.id} data-block=${b.id}>
        <th scope="row">${b.name}</th>
        <td>${b.who || tr("não informado")}</td>
        <td><strong class="num">${b.days === null ? "—" : days(b.days)}</strong>
          <span class="sub">${b.since ? tr("desde {date}", { date: dayMonth(b.since) }) : tr("sem data")}</span></td>
        <td>${b.spec ? specLink(b.spec, b.title) : html`<span class="muted">—</span>`}${b.more
          ? html` <span class="note">${tr("+{n}", { n: b.more })}</span>` : null}
          <span class="sub">${[b.team_name, b.owner_name].filter(Boolean).join(" · ")}</span></td>
        <td>${b.milestone ? milestoneLink(b.milestone.id, b.milestone.name) : html`<span class="muted">${tr("Nenhum")}</span>`}
          ${b.milestone?.due ? html`<span class="sub">${dayMonth(b.milestone.due)} · ${b.milestone.days < 0
            ? tr("venceu há {days}", { days: days(-b.milestone.days) }) : tr("faltam {days}", { days: days(b.milestone.days) })}</span>` : null}</td>
      </tr>`)}</tbody></table></div>` : null}
  </section>`;
}

// Barras deitadas com o rótulo e o número escritos. `items` é `[rótulo, n, correção?]`.
function Bars({ items }) {
  const top = Math.max(1, ...items.map(([, n]) => n));
  return html`<ul class="ac-bars">${items.map(([label, n, correction]) => html`<li key=${label}><span>${label}</span>
    <svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true"><rect class="ac-track" width="100" height="10" />
      <rect class=${correction ? "ac-fix" : "ac-plan"} width=${(100 * n) / top} height="10" /></svg>
    <strong class="num">${n}</strong></li>`)}</ul>`;
}

// Quantos por chave, do maior para o menor, ou na ordem do alfabeto quando são pessoas.
function counted(rows, key, alphabetical) {
  const found = new Map();
  for (const row of rows) found.set(key(row), (found.get(key(row)) || 0) + 1);
  return [...found].sort(([a, n], [b, m]) => (alphabetical ? 0 : m - n) || byText(a, b));
}

const Figure = ({ n, children }) => html`<p class="ac-figure"><strong class="num">${n}</strong> <span>${children}</span></p>`;
const Metric = ({ title, note, wide, test, children }) => html`<section class=${"card ac-card" + (wide ? " ac-2" : "")}
  aria-label=${title} data-test=${test}><header class="card-head"><h3>${title}</h3>${note}</header>${children}</section>`;

// As barras de um dia: os dias úteis do período, e o fim de semana em que algo foi entregue.
function Daily({ data }) {
  const { period, delivered } = data;
  const all = [];
  for (let n = dayNumber(period.start); n <= dayNumber(period.end); n += 1) {
    const day = isoDay(n), weekend = [0, 6].includes(new Date(n * 86_400_000).getUTCDay());
    if (!weekend || delivered.per_day[day]) all.push([day, delivered.per_day[day] || { planned: 0, correction: 0 }]);
  }
  const top = Math.max(1, ...all.map(([, c]) => c.planned + c.correction));
  const step = all.length > 12 ? Math.ceil(all.length / 7) : 1;
  const said = (day, c) => tr("{day}: {planned} de trabalho planejado, {correction} de correção",
    { day: dayMonth(day), planned: c.planned, correction: c.correction });
  return html`<div class="ac-days" role="img" aria-label=${tr("{specs} de {from} a {to}, {n} de correção",
      { specs: specs(delivered.count), from: dayMonth(period.start), to: dayMonth(period.end), n: delivered.corrections })}>
      ${all.map(([day, c]) => html`<span key=${day} title=${said(day, c)}><svg viewBox="0 0 10 100" preserveAspectRatio="none" aria-hidden="true">
        <rect class="ac-plan" y=${100 - (100 * c.planned) / top} width="10" height=${(100 * c.planned) / top} />
        <rect class="ac-fix" y=${100 - (100 * (c.planned + c.correction)) / top} width="10" height=${(100 * c.correction) / top} /></svg></span>`)}</div>
    <div class="ac-labels" aria-hidden="true">${all.map(([day], i) => html`<span key=${day}>${i % step === 0 ? dayMonth(day) : ""}</span>`)}</div>
    <ul class="sr-only">${all.filter(([, c]) => c.planned + c.correction).map(([day, c]) => html`<li key=${day}>${said(day, c)}</li>`)}</ul>`;
}

const legend = html`<span class="ac-legend"><span><i class="ac-plan" />${tr("Planejado")}</span><span><i class="ac-fix" />${tr("Correção")}</span></span>`;

function Milestones({ milestones }) {
  return html`<${Metric} title=${tr("Avanço dos marcos")} test="milestones">
    ${milestones === null ? html`<p class="muted">${tr("Nenhum marco declarado.")}</p>`
      : milestones.length ? html`<ul class="ac-marks">${milestones.map((m) => {
        const total = Math.max(1, m.total), before = (100 * (m.done - m.in_period)) / total;
        const said = tr("{done} de {total} concluídas, {n} no período", { done: m.done, total: m.total, n: m.in_period });
        return html`<li key=${m.id}><span class="ac-mark-head">${milestoneLink(m.id, m.name)}<span class="note">${m.due ? dayMonth(m.due) : tr("sem data")}</span></span>
          <svg viewBox="0 0 100 8" preserveAspectRatio="none" role="img" aria-label=${said}><rect class="ac-track" width="100" height="8" />
            <rect class="ac-before" width=${before} height="8" /><rect class="ac-plan" x=${before} width=${(100 * m.in_period) / total} height="8" /></svg>
          <span class="note">${tr("{done} de {total} concluídas", { done: m.done, total: m.total })}${m.in_period
            ? " · " + tr("{n} no período", { n: m.in_period }) : ""}</span></li>`;
      })}</ul>` : html`<p class="muted">${tr("Nenhum marco em andamento com estes filtros.")}</p>`}<//>`;
}

function Requests({ requests }) {
  const response = requests.response === null ? "" : tr("Resposta em {days} dias, em média.",
    { days: requests.response.toLocaleString(LANGUAGE, { minimumFractionDigits: 1 }) }) + " ";
  return html`<${Metric} title=${tr("Solicitações")} test="requests" note=${html`<a class="note" href="#/revisao">${tr("Abrir a Triagem")}</a>`}>
    <${Figure} n=${requests.received}>${requests.received === 1 ? tr("recebida no período") : tr("recebidas no período")}<//>
    <${Bars} items=${[[tr("Aceitas"), requests.accepted], [tr("Abandonadas"), requests.abandoned], [tr("Em aberto hoje"), requests.open]]} />
    <p class="note">${response}${tr("Segue só os filtros de time e tipo.")}</p><//>`;
}

function Waiting({ waiting }) {
  return html`<${Metric} title=${tr("Prontas, ainda fora de produção")} wide test="waiting">
    <${Figure} n=${waiting.count}>${waiting.count ? tr("a mais antiga espera há {days}", { days: days(waiting.oldest) })
      : tr("tudo o que foi entregue no período está em produção")}<//>
    <ul class="ac-waiting">${waiting.specs.map((s) => html`<li key=${s.spec}>${specLink(s.spec, s.name)}
      <span class="note num">${tr("entregue em {date}", { date: dayMonth(s.day) })}</span></li>`)}</ul><//>`;
}

function Cards({ data, who, setWho }) {
  const d = data.delivered;
  const planned = d.count ? Math.round((100 * (d.count - d.corrections)) / d.count) + "%" : "—";
  const types = counted(data.list, (r) => r.type_name || tr("Sem tipo"));
  const corrections = new Set(data.list.filter((r) => r.correction).map((r) => r.type_name));
  const by = who === "team" ? counted(data.list, (r) => r.team_name || tr("Sem time"))
    : counted(data.list, (r) => r.owner_name || tr("Sem responsável"), true);
  const bounds = d.bounds;
  return html`<div class="ac-grid-box"><div class="ac-grid">
    <${Metric} title=${tr("Specs entregues")} wide note=${legend} test="delivered">
      <${Figure} n=${d.count}>${comparison(data)}<//><${Daily} data=${data} /><//>
    <${Metric} title=${tr("Tempo até a entrega")} test="time">
      <${Figure} n=${d.median === null ? "—" : days(d.median)}>${d.median === null ? tr("sem entregas")
        : tr("metade sai em até {median}; 85%, em até {p85}", { median: days(d.median), p85: days(d.p85) })
          + (d.previous_median === null ? "" : ". " + tr("Antes, {days}", { days: days(d.previous_median) }))}<//>
      <${Bars} items=${[[tr("Até {n} dias", { n: bounds[0] }), d.bars[0]], [tr("{from} a {to} dias", { from: bounds[0] + 1, to: bounds[1] }), d.bars[1]],
        [tr("{from} a {to} dias", { from: bounds[1] + 1, to: bounds[2] }), d.bars[2]], [tr("Mais de {n}", { n: bounds[2] }), d.bars[3]]]} /><//>
    <${Metric} title=${tr("Quem entregou")} test="who" note=${html`<${Segmented} label=${tr("Ver por")} value=${who} onPick=${setWho}
        test="who-by" options=${[["team", tr("Time")], ["owner", tr("Responsável")]]} />`}>
      ${by.length ? html`<${Bars} items=${by} />` : html`<p class="muted">${tr("sem entregas")}</p>`}<//>
    <${Metric} title=${tr("Tipo de trabalho")} test="type">
      <${Figure} n=${planned}>${tr("de trabalho planejado; o resto é correção")}<//>
      <${Bars} items=${types.map(([name, n]) => [name, n, corrections.has(name)])} /><//>
    <${Milestones} milestones=${data.milestones} />
    <${Requests} requests=${data.requests} />
    ${data.waiting ? html`<${Waiting} waiting=${data.waiting} />` : null}
  </div></div>`;
}

const GROUPS = [["milestones", tr("Marco"), tr("Sem marco")], ["projects", tr("Projeto"), tr("Sem projeto")],
  ["epics", tr("Épico"), tr("Sem épico")]];

function Delivered({ data }) {
  const [group, setGroup] = useState("milestones");
  const [folded, setFolded] = useState({});
  const none = GROUPS.find(([key]) => key === group)[2];
  const found = new Map();
  for (const row of data.list) {
    for (const name of row[group].length ? row[group] : [none]) found.set(name, [...(found.get(name) || []), row]);
  }
  const groups = [...found].sort(([a, x], [b, y]) => (a === none) - (b === none) || y.length - x.length || byText(a, b));
  const released = data.waiting !== null;
  return html`<section class="card card-flush" aria-label=${tr("O que foi entregue")} data-test="list">
    <header class="card-head"><h2>${tr("O que foi entregue")}</h2><span class="ac-group">${tr("Agrupar por")}
      <${Segmented} label=${tr("Agrupar por")} value=${group} onPick=${setGroup} test="group"
        options=${GROUPS.map(([key, label]) => [key, label])} /></span></header>
    ${groups.map(([name, rows], i) => {
      const key = group + "/" + name, open = folded[key] === undefined ? i < 2 : folded[key];
      return html`<div key=${key} data-group=${name}>
        <button type="button" class="ac-fold" aria-expanded=${open} onClick=${() => setFolded({ ...folded, [key]: !open })}>
          <span aria-hidden="true">${open ? "▾" : "▸"}</span><strong>${name}</strong><span class="note">${specs(rows.length)}</span></button>
        ${open ? html`<div class="scroll-x"><table class="table ac-list" aria-label=${name}>
          <thead><tr><th scope="col">${tr("Spec")}</th><th scope="col">${tr("Tipo")}</th><th scope="col">${tr("Time e responsável")}</th>
            <th scope="col">${tr("Entrega")}</th>${released ? html`<th scope="col">${tr("Produção")}</th>` : null}</tr></thead>
          <tbody>${rows.map((r) => html`<tr key=${r.spec} data-spec=${r.spec}>
            <th scope="row">${specLink(r.spec, r.name)} <code>${r.spec}</code></th><td>${r.type_name || "—"}</td>
            <td>${r.team_name || "—"}<span class="sub">${r.owner_name || tr("Sem responsável")}</span></td>
            <td class="num">${dayMonth(r.day)}</td>
            ${released ? html`<td><${Pill} tone=${r.released ? "ok" : "attention"}>${r.released ? tr("Em produção") : tr("Falta publicar")}<//></td>` : null}
          </tr>`)}</tbody></table></div>` : null}</div>`;
    })}
    ${data.list.length ? null : html`<${Empty} text=${tr("Nada entregue neste período com estes filtros.")} />`}
  </section>`;
}

export default function Acompanhamento({ tick }) {
  const [period, setPeriod] = useState("14");
  const [who, setWho] = useState("team");
  const filters = useFilters();
  const query = new URLSearchParams({ period, ...Object.fromEntries(FILTERS.map(([n]) => [n, filters[n] || ""]).filter(([, v]) => v)) });
  const res = useResource(`${BASE}/entregas?${query}`, tick);
  // Trocar o período ou um filtro não desmonta a tela: o que se via fica até a resposta.
  const last = useRef(null);
  if (res.data) last.current = res.data;
  const shown = { ...res, data: res.data || last.current };
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Acompanhamento") }]} title=${tr("Acompanhamento")}
      lead=${tr("O que está parado agora e o que o time entregou no período.")}
      actions=${shown.data ? html`<${CopySummary} data=${shown.data} />` : null}>
    <${ResourceView} resource=${shown}>${(d) => html`<${Checking} n=${d.checking} />
      <${Filters} data=${d} />
      <${Blocks} blocks=${d.blocks} />
      <div class="ac-period"><h2>${tr("Entregue no período")}</h2>
        <${Segmented} label=${tr("Período")} value=${period} onPick=${setPeriod} test="period" options=${PERIODS} />
        <span class="note">${tr("de {from} a {to}", { from: dayMonth(d.period.start), to: dayMonth(d.period.end) })}</span></div>
      ${d.unread ? html`<p class="notice notice-error" data-test="unread">${tr("Não foi possível ler os dias de entrega: {why}", { why: d.unread })}</p>` : html`
        ${d.undated ? html`<p class="note" data-test="undated">${trn("{n} spec concluída não tem dia de entrega e não entra na conta.",
          "{n} specs concluídas não têm dia de entrega e não entram na conta.", d.undated)}</p>` : null}
        <${Cards} data=${d} who=${who} setWho=${setWho} />
        <${Delivered} data=${d} />`}`}<//><//>`;
}
