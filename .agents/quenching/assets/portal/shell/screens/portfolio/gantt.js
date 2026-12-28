// O Gantt: linhas por marco, épico, time ou carga, em semanas ou meses, com a coluna de nomes fixa à esquerda, a marca
// de hoje e um losango na data de cada marco. Os escopos e as contagens dos marcos vêm do painel (o mesmo verbo da tela
// Marcos); as barras vão das datas da própria spec, nunca derivadas aqui: o plano (`start`/`end`) e, sem ele, o que o
// store registrou (`recorded`). Arrastar barra não existe: datas não mudam por esta tela. A situação e o tipo de data
// vão também no texto da linha, então a cor nunca os carrega sozinha.
import {
  detailHref, html, useState, useRef, useLayoutEffect, useResource, ResourceView, Page, Card, Kpi, Segmented, Select, TypeTag, shortDate, dayMonth,
  LANGUAGE, Checking, tr, trn,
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
export const STATE = { done: tr("Concluída"), build: tr("Execução e revisão"), design: tr("Desenho e triagem"), blocked: tr("Bloqueada"), unmerged: tr("Sem merge"), unread: tr("Não lida"), dropped: tr("Abandonada") };
const FILL = { done: "ok", build: "running", design: "", blocked: "critical", unmerged: "attention", unread: "", dropped: "" };
const MODES = [["marcos", tr("Marcos")], ["epicos", tr("Épicos")], ["times", tr("Times")], ["carga", tr("Carga")]];
const NO_TEAM = tr("Sem time");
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

// ---- linhas por modo --------------------------------------------------------------------------------------------

// Cada grupo: {key, date, title, sub, bar: {start, end, share}, due, tone, rows}
export function groupsOf(data, mode, filters) {
  const items = data.items;
  const keep = (i) => (!filters.kind || i.type_id === filters.kind) && (!filters.team || i.team_id === filters.team);
  if (mode === "marcos") {
    return data.milestones.map((m) => {
      const rows = m.stories.map((id) => items[id]).filter((i) => i && keep(i) && unhidden(i))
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
        rows: rows.map((i) => ({ item: i, sub: [i.type, i.person, m.stories.length && alsoText(data, i.id, m.id)].filter(Boolean).join(" · ") })),
      };
    });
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
  const rowsOf = (members) => members.filter((i) => i && i.level !== "epic" && keep(i))
    .filter((i) => i.level === "feature" || !i.features.some((f) => members.some((m) => m && m.id === f && m.state !== "dropped")))
    .sort((a, b) => (b.level === "feature") - (a.level === "feature"))
    .map((i) => (i.level === "feature" ? featureRow(i.id) : storyRow(i)));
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
  if (mode === "epicos") {
    const byEpic = data.epics.map((e, n) => {
      const listed = Object.values(items).filter((i) => i.epics.includes(e.id));
      // Uma feature abandonada sai das contas; as stories dela entram no épico como linhas próprias.
      const gone = listed.filter((i) => i.level === "feature" && i.state === "dropped").map((i) => i.id);
      const members = [...listed, ...Object.values(items).filter((i) => !listed.includes(i) && i.features.some((f) => gone.includes(f)))];
      const rows = rowsOf(members);
      const kept = rows.filter((r) => r.item.state !== "dropped");
      const features = kept.filter((r) => r.item.level === "feature").length;
      const releases = kept.filter((r) => r.item.level === "release").length, stories = kept.length - features - releases;
      const counts = [features ? trn("{n} feature", "{n} features", features) : "", stories ? trn("{n} story", "{n} stories", stories) : "", releases ? trn("{n} release", "{n} releases", releases) : ""].filter(Boolean).join(" + ");
      const bar = groupBar(rows);
      const own = items[e.id], teams = [...new Set(rows.map((r) => r.item.team).filter(Boolean))].filter((x) => x !== (own && own.team));
      const lead = own && own.team ? own.team + (teams.length ? ` + ${teams.length}` : "") : "";
      // Como no Portfólio: só o que falta segura a data do épico.
      const next = data.milestones.find((m) => !m.done && m.due && m.stories.some((id) => items[id] && !["done", "dropped"].includes(items[id].state)
        && members.some((x) => x.id === id || items[id].features.includes(x.id))));
      return { key: e.id, date: String(n + 1).padStart(2, "0"), title: e.title, sub: [lead, counts, bar ? `${Math.round(bar.share * 100)}%` : ""].filter(Boolean).join(" · "),
        bar, rows: visible(rows), listed: rows.length, due: next && next.due, href: detailHref("spec", e.id) };
    }).filter((g) => g.listed);
    const loose = Object.values(items).filter((i) => i.level !== "epic" && seen(i) && !i.epics.length
      && !i.features.some((f) => items[f] && items[f].epics.length));
    const rows = visible(rowsOf(loose));
    return rows.length ? [...byEpic, { key: "none", title: tr("Fora de épico"), sub: trn("{n} linha", "{n} linhas", rows.length), bar: groupBar(rows), rows }] : byEpic;
  }
  const byTeam = new Map();
  Object.values(items).filter((i) => i.level !== "epic" && seen(i)).forEach((i) => {
    const key = i.team || NO_TEAM;
    byTeam.set(key, [...(byTeam.get(key) || []), i]);
  });
  return [...byTeam].sort(([a], [b]) => (a === NO_TEAM) - (b === NO_TEAM) || a.localeCompare(b, LANGUAGE)).map(([name, members]) => {
    const rows = visible(rowsOf(members));
    return { key: name, title: name, sub: trn("{n} linha", "{n} linhas", rows.length), bar: groupBar(rows), rows };
  }).filter((g) => g.rows.length);
}

function alsoText(data, id, here) {
  const others = data.milestones.filter((m) => m.id !== here && !m.done && m.stories.includes(id));
  if (!others.length) return "";
  return others.length === 1 ? tr("também em {name}", { name: others[0].name }) : trn("+{n} marcos@@one", "+{n} marcos", others.length);
}

// ---- carga ------------------------------------------------------------------------------------------------------

function loadRows(data, count, filters) {
  // Só o trabalho começado conta: o que espera não está na mão de ninguém.
  const items = Object.values(data.items).filter((i) => shown(i) && !shown(i).kinds.includes("waiting")
    && !isConcluded(i) && i.person
    && (!filters.kind || i.type_id === filters.kind) && (!filters.team || i.team_id === filters.team));
  const byTeam = new Map();
  items.forEach((i) => {
    const team = i.person_team || i.team || tr("Sem time");
    const people = byTeam.get(team) || new Map();
    const unit = count === "epicos" ? i.epics[0] || (i.features[0] && (data.items[i.features[0]] || {}).epics || [])[0] : i.features[0];
    people.set(i.person, [...(people.get(i.person) || []), { ...i, unit: unit || i.id }]);
    byTeam.set(team, people);
  });
  return [...byTeam].sort(([a], [b]) => a.localeCompare(b, LANGUAGE)).map(([team, people]) => ({
    team, people: [...people].sort(([a], [b]) => a.localeCompare(b, LANGUAGE)).map(([name, own]) => ({ name, own })),
  }));
}

const inWeek = (i, week) => parse(shown(i).start) < week + 7 * DAY && parse(shown(i).end) >= week;
const loadTone = (n, limit) => (n > limit ? "over" : n === limit ? "at" : n > limit / 2 ? "near" : "low");

function Load({ data, axis, count, limit, filters, shut, toggle }) {
  const teams = loadRows(data, count, filters);
  const units = (n) => (count === "epicos" ? trn("{n} épico", "{n} épicos", n) : trn("{n} feature", "{n} features", n));
  const atOnce = count === "epicos" ? trn("{n} épico simultâneo", "{n} épicos simultâneos", limit) : trn("{n} feature simultâneo", "{n} features simultâneos", limit);
  const counted = (own, week) => new Set(own.filter((i) => inWeek(i, week)).map((i) => i.unit)).size;
  const peak = (own) => Math.max(0, ...axis.weeks.map((w) => counted(own, w)));
  const people = teams.flatMap((t) => t.people.map((p) => ({ ...p, team: t.team, weeks: axis.weeks.filter((w) => w + 7 * DAY > parse(data.today)).map((w) => [w, counted(p.own, w)]) })));
  const over = people.map((p) => ({ ...p, above: p.weeks.filter(([, n]) => n > limit) })).filter((p) => p.above.length);
  const cells = (own, cap) => axis.weeks.map((w) => {
    const n = counted(own, w);
    return n ? html`<span class=${"load load-" + loadTone(n, cap)} style=${{ left: axis.x(w) + 1 + "px", width: axis.x(w + 7 * DAY) - axis.x(w) - 2 + "px" }}>${n}</span>` : null;
  });
  return html`${over.length ? html`<${Card} data-test="over-limit"><header class="card-head start"><h2>${tr("Acima do limite daqui em diante")}</h2>
      <span class="note">${trn("{n} pessoa passa do limite de {limit} por pessoa.", "{n} pessoas passam do limite de {limit} por pessoa.", over.length, { limit: atOnce })}</span></header>
      <div class="over">${over.map((p) => html`<div><strong>${p.name} · ${p.team}</strong><span>${trn("{n} semana acima, a partir de {date} · pico {peak} de {limit}", "{n} semanas acima, a partir de {date} · pico {peak} de {limit}", p.above.length,
        { date: dayMonth(iso(p.above[0][0])), peak: Math.max(...p.above.map(([, n]) => n)), limit: units(limit) })}</span></div>`)}</div><//>` : null}
    <section class="card card-flush" aria-label=${tr("Carga")}><${Frame} data=${data} axis=${axis} head=${tr("Time e pessoa")} sub=${`${trn("{n} time", "{n} times", teams.length)} · ${trn("{n} pessoa", "{n} pessoas", people.length)}`}>
      ${teams.map((t) => {
        const own = t.people.flatMap((p) => p.own), open = !shut.includes(t.team);
        return html`<div class="gantt-row of-epic"><div class="gantt-left"><button type="button" class="fold" aria-expanded=${open} aria-label=${open ? tr("Recolher {title}", { title: t.team }) : tr("Abrir {title}", { title: t.team })} onClick=${() => toggle(t.team)}>${open ? "▾" : "▸"}</button>
            <div class="gantt-name"><strong>${t.team}</strong><span class="sub">${tr("limite {limit} · pico {peak}", { limit: units(limit * t.people.length), peak: peak(own) })}</span></div></div>
            <div class="gantt-lane">${cells(own, limit * t.people.length)}</div></div>
          ${open ? t.people.map((p) => html`<div class="gantt-row"><div class="gantt-left"><span class=${"dot" + (peak(p.own) > limit ? " dot-critical" : "")} aria-hidden="true"></span>
              <div class="gantt-name"><span>${p.name}</span><span class="sub">${tr("limite {limit} · pico {peak}", { limit: units(limit), peak: peak(p.own) })}</span></div></div>
            <div class="gantt-lane">${cells(p.own, limit)}</div></div>`) : null}`;
      })}<//>
      ${teams.length ? null : html`<p class="lane-empty">${tr("Nenhuma spec datada com responsável.")}</p>`}
      <div class="legend"><${Keys} group=${tr("Épico")} /><span>${tr("Carga:")}</span><span><span class="swatch load-low"></span>${tr("até metade do limite")}</span><span><span class="swatch load-near"></span>${tr("perto do limite")}</span>
        <span><span class="swatch load-at"></span>${tr("no limite")}</span><span><span class="swatch load-over"></span>${tr("acima do limite")}</span>
        <span>${tr("Conta o planejado e o registrado; o que espera não conta.")}</span></div></section>`;
}

export const Keys = ({ group }) => html`<span><span class="swatch-epic"></span>${tr("{group} (cor de destaque = concluído)", { group })}</span><span><span class="swatch seg-done"></span>${tr("Concluída")}</span>
  <span><span class="swatch seg-build"></span>${tr("Execução e revisão")}</span><span><span class="swatch seg-design"></span>${tr("Desenho e triagem")}</span>
  <span><span class="swatch seg-blocked"></span>${tr("Bloqueada")}</span><span><span class="swatch seg-unmerged"></span>${tr("Sem merge")}</span><span><span class="swatch seg-unknown"></span>${tr("Não lida")}</span><span><span class="swatch-goal"></span>${tr("Marco")}</span><span><span class="step-mark"></span>${tr("Etapa humana")}</span>`;

export const DatingKeys = () => html`<span data-test="dating-keys"><span class="swatch-planned"></span>${tr("Planejado")}</span>
  <span><span class="swatch-rec"></span>${tr("Registrado")}</span><span><span class="swatch-wait"></span>${tr("Esperando")}</span>
  <span>${tr("◂ começa antes do período mostrado")}</span>`;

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
    const place = () => { el.scrollLeft = Math.max(0, axis.x(parse(data.today)) - (el.clientWidth - named(el)) * 0.75); };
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
  s.critical ? tr("no caminho crítico") : "", s.result || ""].filter(Boolean).join(" · ");

export function StepRow({ step: s, axis }) {
  return html`<div class="gantt-row" data-step=${s.id}>
    <div class="gantt-left"><span class="step-mark" aria-hidden="true"></span>
      <div class="gantt-name"><span title=${s.name}>${s.name}</span><span class="sub" title=${stepText(s)}>${stepText(s)}</span></div></div>
    <div class="gantt-lane">${s.day ? html`<span class=${"gantt-step" + (["done", "dropped"].includes(s.state) ? " closed" : "")}
      title=${tr("Etapa humana: {name} · {what}", { name: s.name, what: stepText(s) })} style=${{ left: axis.x(parse(s.day)) - 7 + "px" }}></span>` : null}</div></div>`;
}

const byDay = (a, b) => (a.day || "9999").localeCompare(b.day || "9999");

export function StepGroup({ steps, axis, open, onToggle, missing }) {
  const held = steps.filter((s) => ["proposed", "open"].includes(s.state));
  const shown = [...(missing ? held : steps)].sort(byDay);
  if (!shown.length) return null;
  const left = held.length;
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
  const [kind, setKind] = useState("");
  const [team, setTeam] = useState("");
  const [project, setProject] = useState("");
  const [done, setDone] = useState(null);      // null: como a configuração manda
  const [count, setCount] = useState("epicos");
  const [limit, setLimit] = useState(2);
  const [closed, setClosed] = useState(null);
  const res = useResource(`${BASE}/gantt?zoom=${zoom}${project ? "&project=" + encodeURIComponent(project) : ""}${done === null ? "" : "&done=" + Number(done)}`, tick);
  const [held, setHeld] = useState(null);
  const data = res.data || (res.loading ? held : null);
  if (res.data && res.data !== held) setHeld(res.data);
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Gantt") }]} title=${tr("Gantt")}
      lead=${tr("Specs no tempo. Em Marcos, cada data de entrega mostra as stories que faltam para ela, venham do épico que vierem. Épicos e Times mostram as features. Carga compara o trabalho simultâneo de cada pessoa com o limite.")}>
    <${ResourceView} resource=${{ ...res, data }}>${(d) => {
      const active = mode || (d.milestones.length ? "marcos" : "epicos");
      const filters = { kind: active === "marcos" ? kind : "", team };
      const showDone = done === null ? Boolean(d.done && d.done.shown) : done;
      const groups = active === "carga" ? [] : groupsOf(d, active, filters);
      const shut = closed || (active === "marcos" ? d.milestones.filter((m) => m.done).map((m) => m.id) : []);
      const toggle = (id) => setClosed(shut.includes(id) ? shut.filter((c) => c !== id) : [...shut, id]);
      const all = Object.values(d.items).filter(unhidden);
      const dates = [...all.flatMap((i) => (i.start ? [i.start, i.end] : [])), ...d.milestones.map((m) => m.due).filter(Boolean), ...d.steps.map((s) => s.day).filter(Boolean)];
      const axis = scale(dates, d.today, zoom, all.flatMap((i) => (!i.start && i.recorded ? [i.recorded.start, i.recorded.end] : [])));
      const lines = active === "carga" ? loadRows(d, count, filters).flatMap((t) => t.people.flatMap((p) => p.own)) : groups.flatMap((g) => g.rows.map((r) => r.item));
      const heads = active === "marcos" ? trn("{n} marco", "{n} marcos", groups.length) : active === "epicos" ? trn("{n} épico", "{n} épicos", groups.filter((g) => g.key !== "none").length) : trn("{n} time", "{n} times", groups.length);
      const listed = active === "marcos" ? trn("{n} story aberta na lista", "{n} stories abertas na lista", new Set(groups.flatMap((g) => g.rows.filter((r) => !isConcluded(r.item)).map((r) => r.item.id))).size)
        : trn("{n} feature aberta", "{n} features abertas", groups.reduce((n, g) => n + g.rows.filter((r) => r.item.level === "feature" && !isConcluded(r.item)).length, 0));
      return html`
      <${Checking} n=${d.checking} />
      <div class="toolbar">
        <span class="field">${tr("Linhas")} <${Segmented} label=${tr("Linhas")} options=${MODES} value=${active} onPick=${(m) => { setMode(m); setClosed(null); }} test="gantt-mode" /></span>
        ${active === "carga" ? html`<span class="field">${tr("Contar")} <${Segmented} label=${tr("Contar")} options=${[["epicos", tr("Épicos")], ["features", tr("Features")]]} value=${count} onPick=${setCount} /></span>
          <span class="field">${tr("Limite por pessoa")} <${Segmented} label=${tr("Limite por pessoa")} options=${[[1, "1"], [2, "2"], [3, "3"]]} value=${limit} onPick=${setLimit} /></span>` : null}
        <${Segmented} label=${tr("Escala")} options=${[["week", tr("Semanas")], ["month", tr("Meses")]]} value=${zoom} onPick=${setZoom} test="gantt-zoom" />
        ${active === "marcos" && d.types.length ? html`<${Select} label=${tr("Tipo")} value=${kind} all=${tr("Todos")} options=${d.types.map((t) => [t.id, t.name])} onPick=${setKind} test="gantt-type" />` : null}
        ${active !== "carga" ? html`<label class="field"><input type="checkbox" data-test="gantt-done" checked=${showDone} onChange=${(e) => setDone(e.target.checked)} /> ${tr("Mostrar concluídas")}</label>` : null}
        ${d.projects.length ? html`<${Select} label=${tr("Projeto")} value=${project} all=${tr("Todos")} options=${d.projects.map((p) => [p.id, p.name])} onPick=${setProject} test="gantt-project" />` : null}
        ${d.teams.length ? html`<${Select} label=${tr("Time")} value=${team} all=${tr("Todos")} options=${d.teams.map((t) => [t.id, t.name])} onPick=${setTeam} />` : null}
        <button type="button" class="btn" onClick=${() => setClosed([])}>${tr("Expandir tudo")}</button>
        <button type="button" class="btn" onClick=${() => setClosed(active === "carga" ? loadRows(d, count, filters).map((t) => t.team) : ["steps", ...groups.map((g) => g.key)])}>${tr("Recolher tudo")}</button>
        <a class="btn primary" href="#/portfolio">${tr("Priorizar no Portfólio")}</a></div>
      ${active === "carga" ? html`<${Load} data=${d} axis=${axis} count=${count} limit=${limit} filters=${filters} shut=${shut} toggle=${toggle} />` : groups.length || d.steps.length ? html`
        <section class="card card-flush" aria-label=${tr("Linha do tempo")}><${Frame} data=${d} axis=${axis} head=${HEAD[active]}
            sub=${`${heads} · ${listed}`}>
          <${StepGroup} steps=${d.steps} missing=${active === "marcos" && !showDone} axis=${axis} open=${!shut.includes("steps")} onToggle=${() => toggle("steps")} />
          ${groups.map((g) => html`<${GroupRow} key=${"g" + g.key} group=${g} axis=${axis} open=${!shut.includes(g.key)} onToggle=${() => toggle(g.key)} />
            ${shut.includes(g.key) ? null : g.rows.map((r) => html`<${SpecRow} key=${g.key + "/" + r.item.id} row=${r} axis=${axis} zoom=${zoom} />`)}`)}<//>
          <div class="legend"><${Keys} group=${active === "marcos" ? tr("Marco") : active === "epicos" ? tr("Épico") : tr("Time")} /><${DatingKeys} /></div></section>`
        : html`<${Card}><p data-test="gantt-empty">${d.reason ? tr("Nada para desenhar com estes filtros: {reason}.", { reason: d.reason }) : tr("Nada para desenhar com estes filtros.")}</p><//>`}
      <${Summary} data=${d} />
      <${BarTable} bars=${d.bars.filter((b) => !d.items[b.id] || unhidden(d.items[b.id]))} lines=${lines} steps=${d.steps} />`;
    }}<//><//>`;
}
