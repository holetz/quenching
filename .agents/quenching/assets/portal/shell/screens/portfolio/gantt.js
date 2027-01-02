// O Gantt: linhas por marco, épico, time ou carga, em semanas ou meses, com a coluna de nomes fixa à esquerda, a marca
// de hoje e um losango na data de cada marco. Os escopos e as contagens dos marcos vêm do painel (o mesmo verbo da tela
// Marcos); as barras vão das datas da própria spec, nunca derivadas aqui: o plano (`start`/`end`) e, sem ele, o que o
// store registrou (`recorded`). Arrastar barra não existe: datas não mudam por esta tela. A situação e o tipo de data
// vão também no texto da linha, então a cor nunca os carrega sozinha.
import {
  detailHref, html, useState, useRef, useLayoutEffect, useResource, ResourceView, Page, Card, Kpi, Segmented, TypeTag, shortDate, dayMonth,
  LANGUAGE, Checking, tr, trn, FilterBar, useFilters, applied, passes, carried,
} from "/static/js/kit.js";
import { BASE, specHref } from "/static/screens/portfolio/common.js";

const DAY = 86_400_000;
const PER_DAY = { week: 46 / 7, month: 22 / 7 };
// A largura da coluna de nomes antes de medida: o `portal.css` a encolhe num quadro estreito.
const LEFT = 320;
const SOON = 28;
// Até onde, antes de hoje, o que foi registrado estica a escala; o plano, os marcos e as etapas a esticam como sempre.
const BACK = 84;
const MONTH = [tr("jan"), tr("fev"), tr("mar"), tr("abr"), tr("mai"), tr("jun"), tr("jul"), tr("ago"), tr("set"), tr("out"), tr("nov"), tr("dez")];
// Em inglês o ano vai inteiro: "Dec 26" seria um dia.
const monthYear = (d) => `${MONTH[d.getUTCMonth()]} ${String(d.getUTCFullYear()).slice(LANGUAGE === "en" ? 0 : 2)}`;
const weekStart = (d) => (LANGUAGE === "en" ? `${MONTH[d.getUTCMonth()]} ${d.getUTCDate()}` : `${iso(d).slice(8)}.${iso(d).slice(5, 7)}`);
export const STATE = { done: tr("Concluída"), build: tr("Execução e revisão"), design: tr("Capturada e desenho"), blocked: tr("Bloqueada"), unmerged: tr("Sem merge"), unread: tr("Não lida"), dropped: tr("Abandonada") };
const FILL = { done: "ok", build: "running", design: "", blocked: "critical", unmerged: "attention", unread: "", dropped: "" };
const MODES = [["marcos", tr("Marcos")], ["epicos", tr("Épicos")], ["times", tr("Times")], ["carga", tr("Carga")]];
// Os filtros de cada modo. A saúde fica fora: esta leitura não a tem.
const ACCEPTS = ["q", "project", "team", "owner", "type", "epic", "milestone", "tag"];
const acceptedIn = (mode) => (mode === "carga" ? ACCEPTS : [...ACCEPTS, "done"]);
// O filtro que diz o que os grupos do modo são escolhe o grupo; os outros escolhem linhas.
const GROUP_BY = { marcos: "milestone", epicos: "epic", times: "team" };
// Uma escolha que não é só do projeto (da leitura) nem das concluídas.
const choosing = ({ project, done, ...own }) => Object.keys(own).length > 0;
const parse = (iso) => Date.parse(iso + "T00:00:00Z");
const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
const monday = (ms) => ms - ((new Date(ms).getUTCDay() + 6) % 7) * DAY;

// A escala: do início da semana da primeira data a pelo menos oito semanas depois de hoje.
export function scale(dates, today, zoom, recorded = []) {
  const floor = parse(today) - BACK * DAY;
  const times = [...dates.map(parse), ...recorded.map((d) => Math.max(parse(d), floor))];
  const from = monday(Math.min(...times, parse(today)) - 7 * DAY);
  const to = Math.max(...times.map((t) => t + 14 * DAY), parse(today) + 56 * DAY);
  const perDay = PER_DAY[zoom] || PER_DAY.week;
  const months = [], weeks = [];
  for (let t = from; t <= to; t += DAY) {
    const day = new Date(t);
    if (t === from || day.getUTCDate() === 1) months.push(t);
    if (day.getUTCDay() === 1) weeks.push(t);
  }
  if (months.length > 1 && ((months[1] - months[0]) / DAY) * perDay < 60) months.shift(); // o nome não cabe
  return { x: (ms) => ((ms - from) / DAY) * perDay, width: ((to - from) / DAY) * perDay, months, weeks };
}

const percent = (tasks) => (tasks && tasks.total ? Math.round((tasks.done / tasks.total) * 100) : null);
const KINDS = ["planned", "recorded", "waiting"];
const DATING = { planned: tr("Planejado"), recorded: tr("Registrado"), waiting: tr("Esperando") };
// O período que a linha desenha: o plano, senão o registro. `span` é o de uma linha que junta outras.
export const shown = (i) => (i.span !== undefined ? i.span
  : i.start ? { start: i.start, end: i.end, kinds: ["planned"] }
    : i.recorded ? { ...i.recorded, kinds: [i.recorded.kind] } : null);
// Os dias que o texto diz: os registrados, quando o desenho os segurou em hoje.
const days = (s) => s.said || s;
// Vários períodos num só, com cada tipo que ele cobre.
const union = (spans) => {
  const held = spans.filter(Boolean);
  if (held.length < 2) return held[0] || null;
  const said = held.some((s) => s.said) && { start: held.map((s) => days(s).start).sort()[0],
    end: held.flatMap((s) => [days(s).start, days(s).end]).sort().pop() };
  return { start: held.map((s) => s.start).sort()[0], end: held.map((s) => s.end).sort().pop(),
    kinds: KINDS.filter((k) => held.some((s) => s.kinds.includes(k))), ...(said && { said }) };
};
export function datingText(s) {
  if (!s) return tr("sem data");
  const on = days(s), start = shortDate(on.start), end = shortDate(on.end);
  if (s.kinds.join() === "waiting") return tr("Esperando desde {start}", { start });
  if (s.unended) return tr("Registrado: início {start}, fim sem registro", { start });
  if (s.open && s.kinds.join() === "recorded") return tr("Registrado: desde {start}", { start });
  const dating = s.kinds.map((k) => DATING[k]).join(" + ");
  return on.start === on.end ? `${dating}: ${end}` : `${dating}: ${tr("{start} a {end}", { start, end })}`;
}
// Onde o período cai na escala; o que começa antes dela é cortado na borda, com uma marca.
function place(axis, s) {
  const from = axis.x(parse(s.start)), to = axis.x(parse(s.end) + DAY), left = Math.max(0, from);
  return { left, width: Math.max(from < 0 ? 14 : 8, to - left), cut: from < 0 };
}
const look = (s, cut) => (s.kinds.includes("planned") ? "" : s.kinds.includes("recorded") ? " rec" : " wait")
  + (cut ? " cut" : "") + (s.unended ? " unended" : "");
const stateOf = (items) => ["blocked", "unmerged", "build", "unread", "design", "done"].find((s) => items.some((i) => i.state === s)) || "design";
// `concluded` é a spec arquivada sem prova de que ficou sem merge, diga o que disser o estado (uma não lida também);
// `hidden`, a concluída que o painel manda não desenhar: sai das linhas e da tabela, nunca das contas. Uma feature com
// story ainda aberta não está concluída, e fica.
const isConcluded = (i) => Boolean(i.concluded) || ["done", "dropped"].includes(i.state);
const unhidden = (i) => !i.hidden;
const visible = (rows) => rows.filter((r) => unhidden(r.item));
// A contagem de linhas de um grupo e, quando há, a das concluídas que ele não desenha.
const linesText = (rows, hidden) => [trn("{n} linha", "{n} linhas", rows.length),
  hidden ? trn("{n} concluída oculta", "{n} concluídas ocultas", hidden) : ""].filter(Boolean).join(" · ");

// ---- linhas por modo --------------------------------------------------------------------------------------------

// Cada grupo: {key, date, title, sub, bar: {start, end, share}, due, tone, rows}. A barra, as contagens e as datas são do
// grupo inteiro; um filtro escolhe as linhas dele, e o grupo fica enquanto tem uma escolhida, mesmo que escondida.
export function groupsOf(data, mode, filters) {
  const items = data.items;
  const { [GROUP_BY[mode]]: group, ...others } = filters;
  const narrow = choosing(others);
  // A linha passa por todos, o que escolhe o grupo também: uma story de outro time não segura a feature no grupo.
  const keep = (i) => passes(i, filters);
  const picked = (groups) => (group ? groups.filter((g) => g.key === group) : groups);
  if (mode === "marcos") {
    return picked(data.milestones.map((m) => {
      const chosen = m.stories.map((id) => items[id]).filter((i) => i && keep(i));
      const rows = chosen.filter(unhidden)
        .sort((a, b) => (shown(a)?.start || "9999").localeCompare(shown(b)?.start || "9999"));
      const all = union(m.stories.map((id) => items[id]).filter(Boolean).map(shown));
      // A barra cobre as linhas e chega à data do marco, que é um plano.
      const late = all && m.due && m.due > all.end;
      const t = m.totals;
      return {
        key: m.id, date: dayMonth(m.due), title: m.name, due: m.due, href: detailHref("milestone", m.id), tone: m.situation && m.situation.tone,
        sub: !t.total ? tr("sem specs") : t.remaining ? [trn("faltam {left} de {n} story", "faltam {left} de {n} stories", t.total, { left: t.remaining }), m.situation ? m.situation.word.toLowerCase() : ""].filter(Boolean).join(" · ")
          : trn("entregue · {n} story", "entregue · {n} stories", t.total),
        bar: all && { ...(late ? union([all, { start: m.due, end: m.due, kinds: ["planned"] }]) : all), share: t.total ? t.done / t.total : 0 },
        chosen: chosen.length,
        rows: rows.map((i) => ({ item: i, sub: [i.type, i.person, m.stories.length && alsoText(data, i.id, m.id)].filter(Boolean).join(" · ") })),
      };
    }).filter((g) => !narrow || g.chosen));
  }
  // Épicos e times mostram features; uma story fora de feature entra como ela mesma.
  const features = new Map();
  Object.values(items).forEach((i) => { if (i.level === "feature") features.set(i.id, []); });
  Object.values(items).forEach((i) => i.features.forEach((f) => features.has(f) && features.get(f).push(i)));
  const featureRow = (id) => {
    const f = items[id], own = f.state === "dropped" ? [] : features.get(id) || [];
    const lines = own.map(shown).filter(Boolean), self = shown(f);
    // A espera da própria feature não entra quando uma story já diz o período dela.
    const range = union(self && !(lines.length && self.kinds.includes("waiting")) ? [...lines, self] : lines);
    const kept = own.filter((s) => s.state !== "dropped");
    // As stories sem linha no cronograma não têm barra, mas contam no estado e nas contas da feature.
    const all = [...kept, ...(f.unlisted || []).map((state) => ({ state }))];
    const work = all.filter((s) => s.level !== "release");
    const done = work.filter((s) => s.state === "done").length;
    const state = f.state === "dropped" ? f.state : all.length ? stateOf(all) : f.state;
    const open = f.state !== "dropped" && !all.every(isConcluded);
    return { item: { ...f, span: range, state, hidden: f.hidden && !open, concluded: isConcluded(f) && !open,
      tasks: work.length ? { done, total: work.length } : f.tasks }, units: work.length ? work : null, sub: [tr("Feature"), STATE[state], f.team, f.person].filter(Boolean).join(" · "), say: true };
  };
  const storyRow = (i) => ({ item: i, sub: [i.level === "release" ? tr("Release") : tr("Story"), i.type, STATE[i.state], i.team, i.person].filter(Boolean).join(" · "), say: true });
  const rowsOf = (members) => members.filter((i) => i && i.level !== "epic")
    .filter((i) => i.level === "feature" || !i.features.some((f) => members.some((m) => m && m.id === f && m.state !== "dropped")))
    .sort((a, b) => (b.level === "feature") - (a.level === "feature"))
    .map((i) => (i.level === "feature" ? featureRow(i.id) : storyRow(i)));
  // Uma feature fica por ela ou por uma story dela.
  const kept = (rows, by = keep) => rows.filter(({ item: i }) => by(i) || (i.level === "feature" && i.state !== "dropped" && features.get(i.id).some(by)));
  const groupBar = (rows) => {
    const range = union(rows.map((r) => shown(r.item)));
    // A contagem do Portfólio: cada story uma vez, uma feature valendo pelas dela.
    const found = new Map();
    rows.forEach((r) => (r.units || (r.item.level !== "release" && r.item.state !== "dropped" ? [r.item] : []))
      .forEach((s) => found.set(s.id || s, s.state)));
    const done = [...found.values()].filter((s) => s === "done").length;
    return range && { ...range, share: found.size ? done / found.size : 0 };
  };
  // Fora do agrupamento por épico, uma feature com story aberta continua membro, e as stories ficam sob ela.
  const seen = (i) => unhidden(i.level === "feature" ? featureRow(i.id).item : i);
  // As linhas concluídas que o painel manda não desenhar: contadas no grupo inteiro, como as outras. Uma abandonada
  // oculta não é concluída: não entra na conta nem segura o grupo.
  const counted = (members) => rowsOf(members).filter((r) => unhidden(r.item) || r.item.state !== "dropped");
  const concealed = (rows) => rows.length - visible(rows).length;
  if (mode === "epicos") {
    // Fora de épico: a spec sem épico e a que só tem épicos já concluídos, que nenhum grupo desenha.
    const drawn = new Set(data.epics.map((e) => e.id));
    const through = (i, name) => [i, ...i.features.map((f) => items[f])].flatMap((x) => (x && x[name]) || []);
    const loose = Object.values(items).filter((i) => i.level !== "epic" && !through(i, "epics").some((id) => drawn.has(id)));
    // Dessas, a linha cujo épico concluído está sob um aberto (`under`) é desenhada no aberto, e não entra nas contas dele.
    const looseRows = visible(rowsOf(loose.filter(seen)));
    const above = (r) => through(r.item, "under").filter((id) => drawn.has(id));
    const moved = new Set(looseRows.filter((r) => above(r).length).map((r) => r.item.id));
    const byEpic = data.epics.map((e, n) => {
      const listed = Object.values(items).filter((i) => i.epics.includes(e.id));
      // Uma feature abandonada sai das contas; as stories dela entram no épico como linhas próprias.
      const gone = listed.filter((i) => i.level === "feature" && i.state === "dropped").map((i) => i.id);
      const members = [...listed, ...Object.values(items).filter((i) => !listed.includes(i) && i.features.some((f) => gone.includes(f)))];
      const rows = rowsOf(members);
      const counted = rows.filter((r) => r.item.state !== "dropped"), of = (level) => counted.filter((r) => r.item.level === level).length;
      const features = of("feature"), releases = of("release"), stories = counted.length - features - releases;
      const counts = [features ? trn("{n} feature", "{n} features", features) : "", stories ? trn("{n} story", "{n} stories", stories) : "", releases ? trn("{n} release", "{n} releases", releases) : ""].filter(Boolean).join(" + ");
      const bar = groupBar(rows);
      const own = items[e.id], teams = [...new Set(rows.map((r) => r.item.team).filter(Boolean))].filter((x) => x !== (own && own.team));
      const lead = own && own.team ? own.team + (teams.length ? ` + ${teams.length}` : "") : "";
      // Como no Portfólio: só o que falta segura a data do épico.
      const next = data.milestones.find((m) => !m.done && m.due && m.stories.some((id) => items[id] && !["done", "dropped"].includes(items[id].state)
        && members.some((x) => x.id === id || items[id].features.includes(x.id))));
      // O filtro de épico já escolheu o grupo: estas linhas passam pelos outros.
      const brought = kept(looseRows.filter((r) => above(r).includes(e.id)), (i) => passes(i, others));
      return { key: e.id, date: String(n + 1).padStart(2, "0"), title: e.title, sub: [lead, counts, bar ? `${Math.round(bar.share * 100)}%` : ""].filter(Boolean).join(" · "),
        bar, rows: [...visible(kept(rows)), ...brought], chosen: kept(rows).length + brought.length, due: next && next.due, href: detailHref("spec", e.id) };
    }).filter((g) => g.chosen);
    const rows = looseRows.filter((r) => !moved.has(r.item.id));
    const all = counted(loose).filter((r) => !moved.has(r.item.id));
    const outside = { key: "none", title: tr("Fora de épico"), sub: linesText(rows, concealed(all)), bar: groupBar(rows), rows: kept(rows) };
    return picked(kept(all).length ? [...byEpic, outside] : byEpic);
  }
  const byTeam = new Map();
  Object.values(items).filter((i) => i.level !== "epic").forEach((i) => {
    const key = i.team_id || "-";
    byTeam.set(key, [...(byTeam.get(key) || []), i]);
  });
  return picked([...byTeam].map(([key, members]) => {
    const rows = visible(rowsOf(members.filter(seen)));
    const all = counted(members);
    return { key, title: members[0].team || tr("Sem time"), sub: linesText(rows, concealed(all)), bar: groupBar(rows), rows: kept(rows), chosen: kept(all).length };
  })).filter((g) => g.chosen).sort((a, b) => (a.key === "-") - (b.key === "-") || a.title.localeCompare(b.title, LANGUAGE));
}

function alsoText(data, id, here) {
  const others = data.milestones.filter((m) => m.id !== here && !m.done && m.stories.includes(id));
  if (!others.length) return "";
  return others.length === 1 ? tr("também em {name}", { name: others[0].name }) : trn("+{n} marcos@@one", "+{n} marcos", others.length);
}

// ---- carga ------------------------------------------------------------------------------------------------------

const WEEK = 7 * DAY;
// As semanas que o período de uma spec cobre: cada uma leva a mesma parte dos minutos dela.
const weeksOf = (s) => {
  const found = [];
  for (let w = monday(parse(s.start)); w <= monday(parse(s.end)); w += WEEK) found.push(w);
  return found;
};

// Uma linha por pessoa, com todo o esforço dela. Um filtro escolhe as linhas, nunca corta a carga de uma delas: fica quem
// tem uma spec escolhida. O time é o da pessoa; um que o diretório não declara é o da própria spec escolhida.
function loadRows(data, { team, ...own }) {
  const { people, teams, specs } = data.load;
  const declared = teams.some((t) => t.id === team);
  const inTeam = (p, s) => !team || (declared ? p.teams.includes(team) : s.team_id === team);
  const chosen = (s) => s.chosen && (!choosing(own) || Boolean(data.items[s.id]) && passes(data.items[s.id], own));
  const picked = people.filter((p) => specs.some((s) => s.person === p.id && chosen(s) && inTeam(p, s)));
  const rows = picked.map((p) => {
    const own = specs.filter((s) => s.person === p.id && !s.waiting), weeks = new Map();
    own.forEach((s) => {
      const covered = weeksOf(s);
      covered.forEach((w) => weeks.set(w, (weeks.get(w) || 0) + s.minutes / covered.length));
    });
    return { id: p.id, name: p.name, hours: p.weekly_hours, own, weeks, estimated: own.filter((s) => s.origin === "default").length };
  }).filter((r) => r.own.length).sort((a, b) => a.name.localeCompare(b.name, LANGUAGE));
  const ids = new Set(picked.map((p) => p.id));
  return { rows, waiting: specs.filter((s) => s.waiting && ids.has(s.person)),
    nobody: specs.filter((s) => !s.person && chosen(s) && (!team || s.team_id === team)) };
}

const hoursText = (minutes) => (minutes > 0 && minutes < 6 ? "<" + (0.1).toLocaleString(LANGUAGE)
  : (minutes / 60).toLocaleString(LANGUAGE, { maximumFractionDigits: 1 }));
// A carga de uma semana contra a da pessoa, as duas em minutos; a folga cobre a sobra das divisões.
const loadTone = (minutes, hours) => {
  const limit = hours * 60;
  return minutes > limit + 1e-6 ? "over" : minutes > limit - 1e-6 ? "at" : minutes > limit / 2 ? "near" : "low";
};
const peakOf = (row) => Math.max(0, ...row.weeks.values());

function LeftOut({ specs, title, test }) {
  return specs.length ? html`<details data-test=${test}><summary>${title}</summary>
    <ul>${specs.map((s) => html`<li key=${s.id}><a href=${specHref(s.id)}>#${s.id} ${s.title}</a></li>`)}</ul></details>` : null;
}

function Load({ data, axis, load, narrow }) {
  const { rows, waiting, nobody } = load;
  const estimated = rows.reduce((n, r) => n + r.estimated, 0);
  const over = rows.map((r) => ({ ...r, above: axis.weeks.filter((w) => w + WEEK > parse(data.today) && loadTone(r.weeks.get(w) || 0, r.hours) === "over") }))
    .filter((r) => r.above.length);
  const cells = (r) => axis.weeks.map((w) => {
    const n = r.weeks.get(w);
    return n ? html`<span class=${"load load-" + loadTone(n, r.hours)} title=${tr("Semana de {date}: {hours} h de {limit} h", { date: dayMonth(iso(w)), hours: hoursText(n), limit: hoursText(r.hours * 60) })}
      style=${{ left: axis.x(w) + 1 + "px", width: axis.x(w + WEEK) - axis.x(w) - 2 + "px" }}>${hoursText(n)}</span>` : null;
  });
  const tones = new Set(rows.flatMap((r) => axis.weeks.filter((w) => r.weeks.get(w)).map((w) => loadTone(r.weeks.get(w), r.hours))));
  const named = [["low", tr("até metade do limite")], ["near", tr("perto do limite")], ["at", tr("no limite")], ["over", tr("acima do limite")]].filter(([t]) => tones.has(t));
  const sub = (r) => [tr("limite {limit} h por semana · pico {peak} h", { limit: hoursText(r.hours * 60), peak: hoursText(peakOf(r)) }),
    r.estimated ? trn("estimado: {n} spec", "estimado: {n} specs", r.estimated) : ""].filter(Boolean).join(" · ");
  return html`${over.length ? html`<${Card} data-test="over-limit"><header class="card-head start"><h2>${tr("Acima do limite daqui em diante")}</h2>
      <span class="note">${trn("{n} pessoa passa da própria carga semanal.", "{n} pessoas passam da própria carga semanal.", over.length)}</span></header>
      <div class="over">${over.map((r) => html`<div key=${r.id}><strong>${r.name}</strong><span>${trn("{n} semana acima, a partir de {date} · pico {peak} h de {limit} h", "{n} semanas acima, a partir de {date} · pico {peak} h de {limit} h", r.above.length,
        { date: dayMonth(iso(r.above[0])), peak: hoursText(peakOf(r)), limit: hoursText(r.hours * 60) })}</span></div>`)}</div><//>` : null}
    <section class="card card-flush" aria-label=${tr("Carga")}><${Frame} data=${data} axis=${axis} head=${tr("Pessoa")} sub=${trn("{n} pessoa", "{n} pessoas", rows.length)}>
      ${rows.map((r) => html`<div class="gantt-row" data-load=${r.id} key=${r.id}><div class="gantt-left"><span class=${"dot" + (loadTone(peakOf(r), r.hours) === "over" ? " dot-critical" : "")} aria-hidden="true"></span>
          <div class="gantt-name"><span title=${r.name}>${r.name}</span><span class="sub" title=${sub(r)}>${sub(r)}</span></div></div>
        <div class="gantt-lane">${cells(r)}</div></div>`)}<//>
      ${rows.length ? null : html`<p class="lane-empty">${narrow ? tr("Nada para desenhar com estes filtros.") : tr("Nenhuma spec datada com responsável.")}</p>`}
      ${named.length ? html`<div class="legend" data-test="load-legend"><span>${tr("Carga:")}</span>${named.map(([t, text]) => html`<span><span class=${"swatch load-" + t}></span>${text}</span>`)}</div>` : null}
      <div class="load-notes" data-test="load-notes"><p>${tr("Horas de execução humana de cada story (decidir, revisar e agir), divididas pelas semanas da barra dela, contra a carga semanal de cada pessoa. Um filtro escolhe as linhas e não corta a carga de nenhuma.")}</p>
        ${estimated ? html`<p data-test="load-estimated">${trn("Estimado: {n} spec sem esforço registrado entra com o valor automático.", "Estimado: {n} specs sem esforço registrado entram com o valor automático.", estimated)}</p>` : null}
        <${LeftOut} specs=${waiting} test="load-waiting" title=${trn("{n} spec esperando ou sem data fica fora da carga", "{n} specs esperando ou sem data ficam fora da carga", waiting.length)} />
        <${LeftOut} specs=${nobody} test="load-nobody" title=${trn("{n} spec sem pessoa: ver a lista", "{n} specs sem pessoa: ver a lista", nobody.length)} /></div></section>`;
}

// A legenda nasce do que as linhas desenhadas têm: os tipos de barra, as marcas e os tons delas. Uma linha recolhida
// não está desenhada, e o que não está na tela não é nomeado.
export function drawnIn(groups, axis, { open, steps = [], missing = false }) {
  const marks = new Set();
  const bar = (s) => {
    marks.add(s.kinds.includes("planned") ? "planned" : s.kinds.includes("recorded") ? "recorded" : "waiting");
    if (place(axis, s).cut) marks.add("cut");
  };
  groups.forEach((g) => {
    if (g.bar) { marks.add("group"); bar({ kinds: ["planned"], ...g.bar }); }
    if (g.due) marks.add("goal");
    if (open(g)) g.rows.forEach((r) => { const s = shown(r.item); if (s) { marks.add(r.item.state); bar(s); } });
  });
  if (open({ key: "steps" }) && stepsShown(steps, missing).length) marks.add("step");
  return marks;
}

const STATE_KEYS = [["done", "seg-done"], ["build", "seg-build"], ["design", "seg-design"], ["blocked", "seg-blocked"], ["unmerged", "seg-unmerged"], ["unread", "seg-unknown"]];
const DATE_KEYS = [["planned", "swatch-planned"], ["recorded", "swatch-rec"], ["waiting", "swatch-wait"]];

export function Legend({ group, marks }) {
  if (!marks.size) return null;
  const item = (swatch, text) => html`<span><span class=${swatch}></span>${text}</span>`;
  return html`<div class="legend" data-test="gantt-legend">${marks.has("group") ? item("swatch-epic", tr("{group} (cor de destaque = concluído)", { group })) : null}
    ${STATE_KEYS.filter(([k]) => marks.has(k)).map(([k, tone]) => item("swatch " + tone, STATE[k]))}
    ${marks.has("goal") ? item("swatch-goal", tr("Marco")) : null}${marks.has("step") ? item("step-mark", tr("Etapa humana")) : null}
    ${DATE_KEYS.filter(([k]) => marks.has(k)).map(([k, swatch]) => item(swatch, DATING[k]))}
    ${marks.has("cut") ? html`<span>${tr("◂ começa antes do período mostrado")}</span>` : null}</div>`;
}

// As barras em tabela: o que a linha do tempo diz por posição e cor, por escrito, com dependências, caminho crítico e atraso.
function BarTable({ bars, lines, steps }) {
  const planned = new Set(bars.map((b) => b.id));
  const rest = [...new Map(lines.map((i) => [i.id, i])).values()].filter((i) => !planned.has(i.id));
  if (!bars.length && !rest.length && !steps.length) return null;
  const named = Object.fromEntries(steps.map((s) => ["step:" + s.id, s.name]));
  const row = (i) => {
    const s = shown(i);
    return html`<tr data-bar-row=${i.id}><td>#${i.id} ${i.title}</td><td>${s ? s.kinds.map((k) => DATING[k]).join(" + ") : tr("sem data")}</td>
      <td class="num">${s ? shortDate(days(s).start) : "—"}</td><td class="num">${!s ? "—" : s.unended ? tr("sem registro") : s.open ? tr("em aberto") : shortDate(days(s).end)}</td>
      <td>${STATE[i.state]}</td><td></td><td>—</td><td>—</td></tr>`;
  };
  return html`<details class="card" data-test="gantt-table"><summary>${tr("As mesmas barras em tabela")}</summary><div class="scroll-x"><table class="table">
    <thead><tr><th>${tr("Spec")}</th><th>${tr("Datas")}</th><th>${tr("Início@@start")}</th><th>${tr("Fim")}</th><th>${tr("Situação")}</th><th>${tr("Depois de")}</th><th>${tr("Caminho")}</th><th>${tr("Atraso")}</th></tr></thead>
    <tbody>${bars.map((b) => html`<tr data-bar-row=${b.id}><td>#${b.id} ${b.title}</td><td>${DATING.planned}</td><td class="num">${b.milestone ? tr("só a meta") : shortDate(b.start)}</td><td class="num">${shortDate(b.end)}</td>
      <td>${STATE[b.state]}</td><td>${[...b.depends_on.map((d) => "#" + d), ...b.waits_for.map((d) => named[d] || d)].join(", ")}</td><td>${b.critical ? tr("crítico") : tr("fora do crítico")}</td><td>${b.slip_days ? trn("{n} dia", "{n} dias", b.slip_days) : tr("nenhum")}</td></tr>`)}
      ${rest.map(row)}
      ${steps.map((s) => html`<tr data-step-row=${s.id}><td>${tr("Etapa humana: {name}", { name: s.name })}</td><td></td><td class="num">—</td><td class="num">${s.day ? shortDate(s.day) : tr("sem data")}</td>
        <td>${STEP[s.state]}</td><td></td><td>${s.critical ? tr("crítico") : tr("fora do crítico")}</td><td>—</td></tr>`)}</tbody></table></div></details>`;
}

// ---- quadro -----------------------------------------------------------------------------------------------------

// A rolagem que põe hoje a três quartos da linha do tempo visível (`room`), ou antes, o bastante para o rótulo caber.
const todayScroll = (x, room, label) => Math.max(0, x - Math.max(0, Math.min(room * 0.75, room - label)));

export function Frame({ data, axis, head, sub, children }) {
  const box = useRef(null);
  const [left, setLeft] = useState(LEFT);
  const named = (el) => el?.querySelector?.(".gantt-left")?.offsetWidth || LEFT;
  // O painel de detalhe estreita o quadro sem a janela mudar: a coluna é medida a cada vez que o quadro muda.
  useLayoutEffect(() => {
    if (!box.current || !globalThis.ResizeObserver) return undefined;
    const measure = () => setLeft(named(box.current));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  // Onde hoje não cabe (tela estreita), a linha do tempo abre rolada até ele; depois a rolagem é de quem lê.
  const toToday = (el) => {
    if (!el?.dataset || el.dataset.placed === data.zoom) return;   // sem `dataset`, não há rolagem
    el.dataset.placed = data.zoom;
    // Depois do quadro pintado: na primeira chamada a largura do conteúdo ainda pode não existir.
    const label = () => (el.querySelector?.(".gantt-today span")?.offsetWidth || 0) + 8;
    const place = () => { el.scrollLeft = todayScroll(axis.x(parse(data.today)), el.clientWidth - named(el), label()); };
    (globalThis.requestAnimationFrame || ((run) => run()))(place);
  };
  return html`<div class="gantt" ref=${(el) => { box.current = el; toToday(el); }} data-test="gantt" tabindex="0" role="region" aria-label=${tr("Linha do tempo das specs")}>
    <div class="gantt-inner" style=${{ minWidth: left + axis.width + "px" }}>
      <div class="gantt-today" data-test="today-line" data-today=${data.today} style=${{ left: left + axis.x(parse(data.today)) + "px" }}><span>${tr("hoje · {date}", { date: shortDate(data.today) })}</span></div>
      <div class="gantt-head"><div class="gantt-left">${head}<span class="sub">${sub}</span></div>
        <div class="gantt-lane">${axis.months.map((t) => html`<span class="gantt-month" style=${{ left: axis.x(t) + "px" }}>${monthYear(new Date(t))}</span>`)}
          ${axis.weeks.map((t) => html`<span class="gantt-week" data-tick=${iso(t)} style=${{ left: axis.x(t) + "px" }}>${data.zoom === "week" ? weekStart(new Date(t)) : ""}</span>`)}</div></div>
      ${children}
    </div></div>`;
}

export function SpecRow({ row, axis, zoom }) {
  const i = row.item;
  const share = percent(i.tasks) || 0;
  const s = shown(i), at = s && place(axis, s), dating = datingText(s);
  const waiting = s && s.kinds.join() === "waiting";
  const sub = [dating, row.sub].filter(Boolean).join(" · ");
  return html`<div class="gantt-row" data-bar=${i.id}>
    <div class="gantt-left"><span class=${"dot " + (FILL[i.state] ? "dot-" + FILL[i.state] : "")} aria-hidden="true"></span>
      <div class="gantt-name"><a href=${specHref(i.id)} title=${i.title}>${i.title}</a><span class="sub" title=${sub}>${sub}${row.say ? null : html`<span class="sr-only"> ${STATE[i.state]}</span>`}</span></div></div>
    <div class="gantt-lane">${s ? html`<span class=${"gantt-bar bar-" + i.state + look(s, at.cut)} title=${`#${i.id} ${i.title}: ${dating} · ${STATE[i.state]}`}
      style=${{ left: at.left + "px", width: at.width + "px" }}>${i.state === "design" && !waiting ? html`<i style=${{ width: share + "%" }}></i>` : null}<span>${at.width > 40 && zoom === "week" && !waiting ? share + "%" : ""}</span></span>` : null}</div></div>`;
}

// Uma etapa humana: trabalho que nenhum agente faz e que segura uma spec, um marco ou o projeto. Losango vazado, nunca
// uma barra, para não se confundir com uma spec nem com um marco.
export const STEP = { proposed: tr("Proposta por agente"), open: tr("Em aberto"), done: tr("Concluída"), dropped: tr("Dispensada") };
const stepText = (s) => [s.day ? dayMonth(s.day) : tr("sem data"), STEP[s.state], s.owner || tr("sem responsável"),
  ...(s.gone || []).map((id) => tr("o projeto {id} não existe mais", { id })),
  s.critical ? tr("no caminho crítico") : "", s.result || ""].filter(Boolean).join(" · ");

export function StepRow({ step: s, axis }) {
  return html`<div class="gantt-row" data-step=${s.id}>
    <div class="gantt-left"><span class="step-mark" aria-hidden="true"></span>
      <div class="gantt-name"><span title=${s.name}>${s.name}</span><span class="sub" title=${stepText(s)}>${stepText(s)}</span></div></div>
    <div class="gantt-lane">${s.day ? html`<span class=${"gantt-step" + (["done", "dropped"].includes(s.state) ? " closed" : "")}
      title=${tr("Etapa humana: {name} · {what}", { name: s.name, what: stepText(s) })} style=${{ left: axis.x(parse(s.day)) - 7 + "px" }}></span>` : null}</div></div>`;
}

const byDay = (a, b) => (a.day || "9999").localeCompare(b.day || "9999");
const heldSteps = (steps) => steps.filter((s) => ["proposed", "open"].includes(s.state));
export const stepsShown = (steps, missing) => [...(missing ? heldSteps(steps) : steps)].sort(byDay);

export function StepGroup({ steps, axis, open, onToggle, missing }) {
  const shown = stepsShown(steps, missing);
  if (!shown.length) return null;
  const left = heldSteps(steps).length;
  return html`<${GroupRow} group=${{ key: "steps", title: tr("Etapas humanas"), 
      sub: [tr("{n} em aberto de {total}", { n: left, total: steps.length }), tr("sem barra: uma etapa marca um dia, não um período")].join(" · ") }}
      axis=${axis} open=${open} onToggle=${onToggle} />
    ${open ? shown.map((s) => html`<${StepRow} key=${"step/" + s.id} step=${s} axis=${axis} />`) : null}`;
}

export function GroupRow({ group, axis, open, onToggle }) {
  const bar = group.bar, at = bar && place(axis, bar);
  // A barra da tela Projeto não traz o tipo: é sempre a do cronograma, o plano.
  const s = bar && { kinds: ["planned"], ...bar };
  const kinds = bar && bar.kinds && bar.kinds.map((k) => DATING[k]).join(" + ");
  return html`<div class=${"gantt-row of-epic" + (group.tone ? " edge-" + group.tone : "")} data-group=${group.key}>
    <div class="gantt-left"><button type="button" class="fold" aria-expanded=${open} aria-label=${open ? tr("Recolher {title}", { title: group.title }) : tr("Abrir {title}", { title: group.title })} onClick=${onToggle}>${open ? "▾" : "▸"}</button>
      ${group.date ? html`<span class="note num">${group.date}</span>` : null}
      <div class="gantt-name">${group.href ? html`<a href=${group.href} title=${group.title}>${group.title}</a>` : html`<strong>${group.title}</strong>`}<span class="sub" title=${group.sub}>${[kinds, group.sub].filter(Boolean).join(" · ")}${kinds ? html`<span class="sr-only"> ${datingText(s)}</span>` : null}</span></div></div>
    <div class="gantt-lane">${bar ? html`<span class=${"gantt-epic" + look(s, at.cut)} title=${datingText(s)} style=${{ left: at.left + "px", width: at.width + "px" }}><span style=${{ width: Math.round(bar.share * 100) + "%" }}></span></span>` : null}
      ${group.due ? html`<span class="gantt-goal" title=${tr("Marco {date}", { date: dayMonth(group.due) })} style=${{ left: axis.x(parse(group.due)) - 7 + "px" }}></span>` : null}</div></div>`;
}

const HEAD = { marcos: tr("Marco e stories"), epicos: tr("Épico e features"), times: tr("Time e features") };

function Summary({ data }) {
  const soon = iso(parse(data.today) + SOON * DAY);
  const risk = data.milestones.filter((m) => m.situation && ["risk", "late"].includes(m.situation.key) && m.due && m.due <= soon);
  const blocked = Object.values(data.items).filter((i) => i.state === "blocked" && i.level !== "epic");
  const names = (list) => list.slice(0, 3).map((x) => x.name || x.title).join(" · ");
  return html`<div class="kpis">
    ${data.milestones.length ? html`<${Kpi} label=${tr("Marcos em risco nas próximas 4 semanas")} value=${risk.length} text=${names(risk) || tr("nenhum")} />` : null}
    <${Kpi} label=${tr("Itens bloqueados")} value=${blocked.length} text=${names(blocked) || tr("nenhum")} /></div>`;
}

export function GanttView({ tick }) {
  const [mode, setMode] = useState("");
  const [zoom, setZoom] = useState("week");
  const filters = useFilters();
  const [closed, setClosed] = useState(null);
  const res = useResource(`${BASE}/gantt?zoom=${zoom}${["project", "done"].filter((name) => filters[name]).map((name) => `&${name}=${encodeURIComponent(filters[name])}`).join("")}`, tick);
  const [held, setHeld] = useState(null);
  const data = res.data || (res.loading ? held : null);
  if (res.data && res.data !== held) setHeld(res.data);
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Gantt") }]} title=${tr("Gantt")}
      lead=${tr("Specs no tempo. Em Marcos, cada data de entrega mostra as stories que faltam para ela, venham do épico que vierem. Épicos e Times mostram as features. Carga compara as horas humanas de cada pessoa, semana a semana, com a carga semanal dela.")}>
    <${ResourceView} resource=${{ ...res, data }}>${(d) => {
      const active = mode || (d.milestones.length ? "marcos" : "epicos");
      const on = applied(filters, acceptedIn(active), d.offers);
      const narrow = choosing(on), chosen = (id) => !narrow || Boolean(d.items[id]) && passes(d.items[id], on);
      // Sem escolha da pessoa, como a configuração manda.
      const showDone = on.done ? on.done === "1" : Boolean(d.done && d.done.shown);
      const groups = active === "carga" ? [] : groupsOf(d, active, on);
      const steps = narrow ? d.steps.filter((s) => s.specs.some(chosen)) : d.steps;
      const shut = closed || (active === "marcos" ? d.milestones.filter((m) => m.done).map((m) => m.id) : []);
      const toggle = (id) => setClosed(shut.includes(id) ? shut.filter((c) => c !== id) : [...shut, id]);
      const all = Object.values(d.items).filter(unhidden);
      const dates = [...all.flatMap((i) => (i.start ? [i.start, i.end] : [])), ...d.milestones.map((m) => m.due).filter(Boolean), ...d.steps.map((s) => s.day).filter(Boolean)];
      const load = active === "carga" ? loadRows(d, on) : null;
      const recorded = all.flatMap((i) => (!i.start && i.recorded ? [i.recorded.start, i.recorded.end] : []));
      const axis = scale(dates, d.today, zoom, load ? [...recorded, ...load.rows.flatMap((r) => r.own.flatMap((x) => [x.start, x.end]))] : recorded);
      const lines = load ? load.rows.flatMap((r) => r.own.map((x) => d.items[x.id]).filter(Boolean)) : groups.flatMap((g) => g.rows.map((r) => r.item));
      const drawn = new Set(lines.map((i) => i.id));
      const bars = d.bars.filter((b) => (!d.items[b.id] || unhidden(d.items[b.id])) && (!narrow || drawn.has(b.id) || (!load && chosen(b.id))));
      const heads = active === "marcos" ? trn("{n} marco", "{n} marcos", groups.length) : active === "epicos" ? trn("{n} épico", "{n} épicos", groups.filter((g) => g.key !== "none").length) : trn("{n} time", "{n} times", groups.length);
      const listed = active === "marcos" ? trn("{n} story aberta na lista", "{n} stories abertas na lista", new Set(groups.flatMap((g) => g.rows.filter((r) => !isConcluded(r.item)).map((r) => r.item.id))).size)
        : trn("{n} feature aberta", "{n} features abertas", groups.reduce((n, g) => n + g.rows.filter((r) => r.item.level === "feature" && !isConcluded(r.item)).length, 0));
      return html`
      <${Checking} n=${d.checking} />
      <div class="toolbar">
        <span class="field">${tr("Linhas")} <${Segmented} label=${tr("Linhas")} options=${MODES} value=${active} onPick=${(m) => { setMode(m); setClosed(null); }} test="gantt-mode" /></span>
        <${Segmented} label=${tr("Escala")} options=${[["week", tr("Semanas")], ["month", tr("Meses")]]} value=${zoom} onPick=${setZoom} test="gantt-zoom" />
        ${load ? null : html`<button type="button" class="btn" onClick=${() => setClosed([])}>${tr("Expandir tudo")}</button>
        <button type="button" class="btn" onClick=${() => setClosed(["steps", ...groups.map((g) => g.key)])}>${tr("Recolher tudo")}</button>`}
        <a class="btn" data-test="gantt-portfolio" href=${carried("#/portfolio")}>${tr("Ver no Portfólio")}</a></div>
      <${FilterBar} filters=${filters} accepts=${acceptedIn(active)} offers=${d.offers} done=${showDone} />
      ${load ? html`<${Load} data=${d} axis=${axis} load=${load} narrow=${narrow} />` : groups.length || steps.length ? html`
        <section class="card card-flush" aria-label=${tr("Linha do tempo")}><${Frame} data=${d} axis=${axis} head=${HEAD[active]}
            sub=${`${heads} · ${listed}`}>
          <${StepGroup} steps=${steps} missing=${active === "marcos" && !showDone} axis=${axis} open=${!shut.includes("steps")} onToggle=${() => toggle("steps")} />
          ${groups.map((g) => html`<${GroupRow} key=${"g" + g.key} group=${g} axis=${axis} open=${!shut.includes(g.key)} onToggle=${() => toggle(g.key)} />
            ${shut.includes(g.key) ? null : g.rows.map((r) => html`<${SpecRow} key=${g.key + "/" + r.item.id} row=${r} axis=${axis} zoom=${zoom} />`)}`)}<//>
          <${Legend} group=${active === "marcos" ? tr("Marco") : active === "epicos" ? tr("Épico") : tr("Time")}
            marks=${drawnIn(groups, axis, { open: (g) => !shut.includes(g.key), steps, missing: active === "marcos" && !showDone })} /></section>`
        : html`<${Card}><p data-test="gantt-empty">${d.reason ? tr("Nada para desenhar com estes filtros: {reason}.", { reason: d.reason }) : tr("Nada para desenhar com estes filtros.")}</p><//>`}
      <${Summary} data=${d} />
      <${BarTable} bars=${bars} lines=${lines} steps=${steps} />`;
    }}<//><//>`;
}
