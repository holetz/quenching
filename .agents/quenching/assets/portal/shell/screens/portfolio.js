// A tela "Marcos" e o Gantt têm os seus módulos; aqui fica a tela "Portfólio": os números do store e uma só tabela de
// épicos, features e stories em ordem de prioridade, cada filho aninhado sob o pai; e o Gantt do cronograma do store.
// Vistas: "portfolio" (padrão) e "gantt". Datas vêm do cronograma, nunca inventadas. O Gantt fica em
// /static/screens/portfolio/ (a tela é servida em /screens/portfolio.js, então os imports são absolutos).
import {
  detailHref, html, useState, useResource, ResourceView, Page, Kpi, Pill, Tag, TypeTag, Icon, LEVEL_WORD, SegBar, Segmented, SearchField,
  ApplyPick, Select, StepPill, MultiPick, projectLabel, heldThrough, CaptureDialog, shortDate, dayMonth, may, RoleNote, HEALTH, byText, tr, trn,
} from "/static/js/kit.js";
import { GanttView } from "/static/screens/portfolio/gantt.js";
import { MarcosView } from "/static/screens/portfolio/marcos.js";
import { ProjetoView } from "/static/screens/portfolio/projeto.js";
import { BASE, write } from "/static/screens/portfolio/common.js";

const segments = (row) => [...["done", "build", "design", "blocked"].map((name) => [name, row.segments[name]]),
  ["unmerged", row.segments.unmerged || 0], ["unknown", row.segments.unread || 0]];
const unreadText = (row) => (row.segments.unmerged ? " · " + tr("{n} sem merge", { n: row.segments.unmerged }) : "")
  + (row.segments.unread ? " · " + trn("{n} não lida", "{n} não lidas", row.segments.unread) : "");
const atLeast = (n) => (n ? tr("ao menos {n}", { n }) : "?");
// Uma story não lida pode estar concluída: o que se conta como concluído é um piso.
const doneCount = (segments, done) => (segments.unread ? atLeast(done) : done);
const blockedText = (row) => (row.segments.blocked ? " · " + trn("{n} bloqueada", "{n} bloqueadas", row.segments.blocked) : "");
const total = (row) => Object.values(row.segments).reduce((n, x) => n + x, 0);
// Com uma linha de tarefa não lida, do épico ou de uma feature dele, a contagem é um piso: a regra da tela do épico.
const doneText = (row) => (!row.unread_lines && !row.unread_features ? trn("{done} de {total} concluída", "{done} de {total} concluídas", total(row), { done: doneCount(row.segments, row.segments.done), total: total(row) })
  : total(row) ? tr("{done} de ao menos {total} concluídas", { done: atLeast(row.segments.done), total: total(row) }) : "?");
// O trimestre da data da própria spec, lido do texto "AAAA-MM-DD": sem `Date`, sem fuso. A data de um membro não conta.
const quarterOf = (row) => (row.due_is === "epic" && row.due ? `${row.due.slice(0, 4)}-${Math.ceil(Number(row.due.slice(5, 7)) / 3)}` : "");
// Uma story aberta não está concluída; um épico ou uma feature, quando tudo o que conta está.
const isDone = (row) => Boolean(row.segments) && total(row) > 0 && row.segments.done === total(row) && !row.open_releases;
// Com mais raízes que isto, os épicos abrem recolhidos.
const FOLD_OVER = 20;

// Os projetos que o lote oferece: os de `holding` (a leitura `project-holding` das specs escolhidas), sem os herdados.
function bulkProjects(projects, holding, specs) {
  if (!holding) return [];
  const through = heldThrough(specs);
  const out = new Set(holding.projects.filter(through).map((p) => p.id));
  return projects.filter((p) => !out.has(p.id));
}

// As linhas que casam e, acima de cada uma, os pais: `context` são os que só aparecem para situar um filho.
function matched(rows, match) {
  const above = new Map(rows.map((r) => [r.id, r.parent]));
  const hits = new Set(rows.filter((r) => !r.context && match(r)).map((r) => r.id));
  const shown = new Set(hits);
  hits.forEach((id) => { for (let p = above.get(id); p && !shown.has(p); p = above.get(p)) shown.add(p); });
  return { hits, shown };
}

function Progressing({ row }) {
  if (row.segments) {
    return html`<span class="pf-progress"><${SegBar} parts=${segments(row)} /><span data-test=${row.level === "epic" ? "epic-progress" : "progress"}>${doneText(row)}${blockedText(row)}${unreadText(row)}</span></span>`;
  }
  const { done, total: all } = row.tasks;
  return html`<span class="pf-progress">${all ? html`<${SegBar} parts=${[["done", done], ["todo", all - done]]} />` : null}
    <span data-test="progress">${all ? trn("{done} de {total} tasks@@one", "{done} de {total} tasks", all, { done, total: all }) : tr("sem tasks ainda")}</span></span>`;
}

function State({ row }) {
  if (row.error) return html`<${Pill} tone="attention" class="pill tone-attention wrap">${tr("Sem leitura: {error}", { error: row.error })}<//>`;
  if (!row.health) return html`<${StepPill} step=${row.lane} />`;
  const [word, tone] = HEALTH[row.health];
  return html`<${Pill} tone=${tone} data-health=${row.health}>${word}<//><span class="sub" data-test="health-reason">${row.health_reason}</span>`;
}

function Row({ row, depth, folds, open, onToggle, context, team, person, pick }) {
  const word = LEVEL_WORD[row.level] || row.level;
  return html`<tr class=${"pf-row" + (context ? " pf-context" : "")} data-row=${row.id} data-epic=${row.level === "epic" ? row.id : undefined} data-level=${row.level} data-depth=${depth}>
    ${pick ? html`<td><input type="checkbox" checked=${pick.on} aria-label=${tr("Selecionar {title}", { title: row.title })} onChange=${pick.toggle} /></td>` : null}
    <td><span class="pf-title" style=${{ paddingLeft: depth * 24 + "px" }}>
      ${folds ? html`<button type="button" class="fold" aria-expanded=${open} aria-label=${open ? tr("Recolher {title}", { title: row.title }) : tr("Abrir {title}", { title: row.title })} onClick=${onToggle}>${open ? "▾" : "▸"}</button>` : html`<span class="pf-nofold"></span>`}
      ${depth ? html`<span class="pf-nest" aria-hidden="true">└</span>` : null}
      <span class="pf-icon" title=${word}><${Icon} name=${row.level} size=${15} /><span class="sr-only">${word}</span></span>
      <span class="pf-name"><a href=${detailHref("spec", row.id)}>${row.title}</a>
        <span class="pf-size"><span>#${row.id}</span><${TypeTag} id=${row.type_id} name=${row.type} />${row.tags.map((t) => html`<${Tag}>${t}<//>`)}
          ${row.also && row.also.length ? html`<span data-test="also">${tr("também em {list}", { list: row.also.map((a) => `#${a.id} ${a.title}`).join(", ") })}</span>` : null}
          ${context ? html`<span class="sr-only">${tr("aparece por causa de um filho")}</span>` : null}</span></span></span></td>
    ${team ? html`<td><strong>${row.team || "—"}</strong></td>` : null}
    ${person ? html`<td>${row.person || "—"}</td>` : null}
    <td><${Progressing} row=${row} /></td>
    <td><${State} row=${row} /></td>
    <td>${row.next_milestone ? html`<strong>${row.next_milestone.name}</strong><span class="sub num">${[dayMonth(row.next_milestone.due), row.next_milestone.more ? tr("e mais {more}", { more: row.next_milestone.more }) : ""].filter(Boolean).join(" · ")}</span>`
      : html`<span class="muted">${tr("Sem marco")}</span>`}</td>
    <td class="num">${row.due ? shortDate(row.due) : "—"}</td></tr>`;
}

function Table({ rows, milestones, projects, allPeople, allTeams, can, onDone }) {
  const [picked, setPicked] = useState([]);
  const [wanted, setWanted] = useState({ milestones: [], projects: [] });   // o que a barra vai adicionar
  const [shutGroups, setShut] = useState([]);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [health, setHealth] = useState("");
  const [team, setTeam] = useState("");
  const [kind, setKind] = useState("");
  const [choice, setChoice] = useState("");
  const [group, setGroup] = useState("none");
  const [hideDone, setHideDone] = useState(true);
  const [toggled, setToggled] = useState([]);   // o que a pessoa abriu ou recolheu, por linha
  const q = text.trim().toLowerCase();
  // O valor de uma pessoa leva prefixo: um nome nunca se confunde com "Todos" nem com "Sem responsável" ("-").
  const named = [...new Set(rows.map((r) => r.person).filter(Boolean))].sort(byText);
  const answering = [...named.map((p) => ["p:" + p, p]), ...(rows.some((r) => !r.person) ? [["-", tr("Sem responsável")]] : [])];
  const who = named.length > 1 && answering.some(([id]) => id === choice) ? choice : "";   // uma opção que sumiu não filtra
  const teams = [...new Set(rows.map((r) => r.team).filter(Boolean))].sort(byText);
  const types = [...new Map(rows.filter((r) => r.type_id).map((r) => [r.type_id, r.type]))];
  const inTeam = teams.includes(team) ? team : "";                      // como em `who`: o que sumiu não filtra
  const ofKind = types.some(([id]) => id === kind) ? kind : "";
  const passes = (r) => (!hideDone || !isDone(r)) && (!inTeam || r.team === inTeam) && (!ofKind || r.type_id === ofKind)
    && (!who || (who === "-" ? !r.person : "p:" + r.person === who)) && (!q || r.title.toLowerCase().includes(q) || `#${r.id}`.includes(q));
  const { hits, shown } = matched(rows, (r) => passes(r) && (!health || r.health === health));
  const unfiltered = matched(rows, passes).hits;
  const filtering = Boolean(q || health || inTeam || ofKind || who);
  const chips = [["", tr("Todos"), unfiltered.size], ...Object.entries(HEALTH).map(([id, [word]]) => [id, word, rows.filter((r) => unfiltered.has(r.id) && r.health === id).length])];
  const roots = rows.filter((r) => !r.parent);
  const below = new Map();
  rows.forEach((r) => { if (r.parent) below.set(r.parent, [...(below.get(r.parent) || []), r]); });
  const people = rows.some((r) => r.person);
  const quarters = [...new Set(roots.map(quarterOf).filter(Boolean))].sort();
  const modes = [["none", tr("Prioridade")], ...(teams.length ? [["team", tr("Time")]] : []), ...(milestones.length ? [["milestone", tr("Marco")]] : []),
    ...(quarters.length ? [["quarter", tr("Trimestre")]] : [])];
  const mode = modes.some(([id]) => id === group) ? group : "none";   // um agrupamento que sumiu volta à prioridade
  const held = roots.filter((r) => shown.has(r.id));
  const sections = mode === "team" ? [...teams, ""].map((t) => ({ key: t || "-", title: t || tr("Sem time"), list: held.filter((r) => (r.team || "") === t) }))
    : mode === "quarter" ? [...quarters.map((k) => ({ key: "q:" + k, title: tr("{quarter}º trimestre de {year}", { quarter: k.slice(5), year: k.slice(0, 4) }), list: held.filter((r) => quarterOf(r) === k) })),
      { key: "q:-", title: tr("Sem data própria"), list: held.filter((r) => !r.error && !quarterOf(r)) },
      { key: "q:unread", title: tr("Não lidos"), list: held.filter((r) => r.error) }]
    : mode === "milestone" ? [...milestones.map((m) => ({ key: m.id, title: m.name, note: dayMonth(m.due), list: held.filter((r) => (r.milestones || []).includes(m.id)) })),
      { key: "-", title: tr("Sem marco"), list: held.filter((r) => !(r.milestones || []).length) }]
    : [{ key: "all", title: "", list: held }];
  const run = async (name, body) => {
    setError("");
    try {
      await write(name, body);
      setPicked([]);
      setWanted({ milestones: [], projects: [] });
    } catch (e) {
      setError(e.message);
    }
    onDone();
  };
  const chosen = picked.filter((id) => rows.some((r) => r.id === id));
  // O lote não oferece o projeto que as escolhidas já herdam, como o diálogo do Board. Sem a leitura, não oferece nenhum.
  const holding = useResource(can.place && projects.length && chosen.length ? `/api/panels/tarefas/project-holding?specs=${encodeURIComponent(chosen.join(","))}` : "");
  const offered = bulkProjects(projects, holding.data, chosen);
  const adding = wanted.projects.filter((id) => offered.some((p) => p.id === id));
  // Com projeto escolhido e sem a leitura (a caminho ou em falha), "Adicionar" espera: senão a escolha se perderia calada.
  const waiting = !holding.data && wanted.projects.length > 0;
  const selectable = Boolean(can.team || can.owner || can.place);
  // O que a tela mostrava em cada uma vai junto: o painel só grava por cima disso.
  const set = (name, field, key, value) => run(name, { specs: chosen, [field]: value,
    shown: Object.fromEntries(chosen.map((id) => [id, (rows.find((r) => r.id === id) || {})[key] || ""])) });
  const pickable = (id) => (selectable ? { on: chosen.includes(id), toggle: () => setPicked(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]) } : null);
  const columns = 5 + (teams.length ? 1 : 0) + (people ? 1 : 0) + (selectable ? 1 : 0);
  // Um filtro que casa um filho abre o pai, sem mudar o que a pessoa escolheu.
  const isOpen = (r) => (filtering && (below.get(r.id) || []).some((c) => shown.has(c.id)))
    || (toggled.includes(r.id) !== !(r.level === "epic" && roots.length > FOLD_OVER));
  const lines = (r, depth) => {
    const inside = (below.get(r.id) || []).filter((c) => shown.has(c.id));
    const open = inside.length > 0 && isOpen(r);
    return [html`<${Row} key=${r.id} row=${r} depth=${depth} folds=${inside.length > 0} open=${open} context=${!hits.has(r.id)} team=${teams.length > 0} person=${people} pick=${pickable(r.id)}
      onToggle=${() => setToggled(toggled.includes(r.id) ? toggled.filter((x) => x !== r.id) : [...toggled, r.id])} />`, ...(open ? inside.flatMap((c) => lines(c, depth + 1)) : [])];
  };
  return html`<section class="card card-flush" aria-label=${tr("Specs")} data-test="rows">
    <div class="toolbar table-bar">
      <${SearchField} label=${tr("Filtrar por nome")} value=${text} onInput=${setText} test="pf-text" />
      ${modes.length > 1 ? html`<span class="field">${tr("Agrupar")} <${Segmented} label=${tr("Agrupar")} options=${modes} value=${mode} onPick=${setGroup} test="pf-group" /></span>` : null}
      <${Segmented} label=${tr("Saúde")} options=${chips} value=${health} onPick=${setHealth} test="pf-health" />
      ${teams.length ? html`<${Select} label=${tr("Time")} value=${inTeam} all=${tr("Todos")} options=${teams.map((t) => [t, t])} onPick=${setTeam} />` : null}
      ${named.length > 1 ? html`<${Select} label=${tr("Responsável")} value=${who} all=${tr("Todos")} options=${answering} onPick=${setChoice} />` : null}
      ${types.length ? html`<${Select} label=${tr("Tipo")} value=${ofKind} all=${tr("Todos")} options=${types} onPick=${setKind} />` : null}
      <label class="field"><input type="checkbox" checked=${hideDone} onChange=${(e) => setHideDone(e.target.checked)} /> ${tr("Ocultar concluídos")}</label>
      <span class="note end" data-test="pf-shown">${trn("{shown} de {n} spec", "{shown} de {n} specs", rows.length, { shown: hits.size })}</span></div>
    ${chosen.length ? html`<div class="filter-note" role="status"><span>${trn("{n} spec selecionada", "{n} specs selecionadas", chosen.length)}</span>
      ${can.owner ? html`<${ApplyPick} label=${tr("Responsável")} options=${[["-", tr("Sem responsável")], ...allPeople.map((p) => [p.id, p.name])]} action=${tr("Aplicar")}
        onApply=${(id) => set("owner", "owner", "owner", id === "-" ? "" : id)} test="bulk-owner" />` : null}
      ${can.team && allTeams.length ? html`<${ApplyPick} label=${tr("Time")} options=${allTeams.map((t) => [t.id, t.name])} action=${tr("Aplicar")}
        onApply=${(id) => set("epic-team", "team", "team_id", id)} test="bulk-team" />` : null}
      ${can.place && milestones.length ? html`<${MultiPick} label=${tr("Marcos")} options=${milestones.map((m) => [m.id, m.name])} chosen=${wanted.milestones} onChange=${(ids) => setWanted({ ...wanted, milestones: ids })} test="bulk-milestones" />` : null}
      ${can.place && offered.length ? html`<${MultiPick} label=${tr("Projetos")} options=${offered.map((p) => [p.id, projectLabel(p)])} chosen=${adding} onChange=${(ids) => setWanted({ ...wanted, projects: ids })} test="bulk-projects" />` : null}
      ${can.place && (wanted.milestones.length || adding.length || waiting) ? html`<button type="button" class="btn btn-small primary" data-test="bulk-place" disabled=${waiting} onClick=${() => run("place", { specs: chosen, ...wanted, projects: adding })}>${tr("Adicionar")}</button>` : null}
      <button type="button" class="btn btn-small" onClick=${() => setPicked([])}>${tr("Limpar seleção")}</button></div>` : null}
    ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
    ${holding.error ? html`<p class="notice notice-error" role="alert">${holding.error.message}</p>` : null}
    <div class="scroll-x"><table class="table pf-table"><thead><tr>${selectable ? html`<th><span class="sr-only">${tr("Selecionar")}</span></th>` : null}<th>${tr("Spec")}</th>${teams.length ? html`<th>${tr("Time")}</th>` : null}${people ? html`<th>${tr("Responsável")}</th>` : null}
        <th>${tr("Progresso")}</th><th>${tr("Estado")}</th><th>${tr("Próximo marco")}</th><th>${tr("Prazo")}</th></tr></thead>
      <tbody>${sections.filter((s) => s.list.length).map((s) => {
        const shut = shutGroups.includes(s.key);
        return html`${s.title ? html`<tr class="pf-group" key=${"g" + s.key}><td colspan=${columns}><button type="button" class="fold" aria-expanded=${!shut} aria-label=${shut ? tr("Abrir {title}", { title: s.title }) : tr("Recolher {title}", { title: s.title })}
            onClick=${() => setShut(shut ? shutGroups.filter((k) => k !== s.key) : [...shutGroups, s.key])}>${shut ? "▸" : "▾"}</button>
          <span class="mark mark-review" aria-hidden="true"></span><strong>${s.title}</strong> <span class="muted">${s.note || ""}</span></td></tr>` : null}${shut ? null : s.list.flatMap((r) => lines(r, 0))}`;
      })}
        ${hits.size ? null : html`<tr><td colspan=${columns} class="muted">${rows.length ? tr("Nenhuma spec com os filtros atuais.") : tr("Nenhuma spec aberta neste store.")}</td></tr>`}</tbody></table></div>
    <div class="legend"><span><span class="swatch seg-done"></span>${tr("Stories concluídas")}</span><span><span class="swatch seg-build"></span>${tr("Execução e revisão")}</span>
      <span><span class="swatch seg-design"></span>${tr("Desenho e triagem")}</span><span><span class="swatch seg-blocked"></span>${tr("Bloqueada")}</span>
      <span><span class="swatch seg-unmerged"></span>${tr("Sem merge")}</span><span><span class="swatch seg-unknown"></span>${tr("Não lida")}</span>
      <span class="end">${tr("A ordem é o ranking que o autopilot escreve a cada sessão; o portal só a mostra.")}</span></div></section>`;
}

function PortfolioView({ tick }) {
  const [project, setProject] = useState("");
  const res = useResource(`${BASE}/portfolio${project ? "?project=" + encodeURIComponent(project) : ""}`, tick);
  const [held, setHeld] = useState(null);   // a última leitura, para trocar de projeto sem apagar a tabela
  const data = res.data || (res.loading ? held : null);
  if (res.data && res.data !== held) setHeld(res.data);
  const [capturing, setCapturing] = useState(false);
  const [made, setMade] = useState(null);
  const chosen = data && data.writable && may(data, "tarefas/project-link") ? data.projects.find((p) => p.id === project) : null;
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Portfólio") }]} title=${tr("Portfólio")}
      lead=${tr("Épicos, features e stories numa só tabela, em ordem de prioridade, com o que está dentro de cada um aninhado embaixo. Agrupe por time, marco ou trimestre.")}
      actions=${html`<a class="btn" href="#/portfolio/gantt">${tr("Ver no Gantt")}</a>
        ${data && data.writable && may(data, "tarefas/capture") ? html`<button type="button" class="btn primary" data-test="capture-open" onClick=${() => setCapturing(true)}>${tr("Nova story")}</button>` : null}`}>
    ${capturing && data ? html`<${CaptureDialog} subjects=${data.subjects} defaultSubject=${data.default_subject} project=${chosen} onClose=${() => setCapturing(false)}
      onDone=${(done) => { if (done) setMade(done); res.reload(); }} />` : null}
    ${made ? html`<p class="notice" role="status" data-test="made">${made.spec ? tr("Criada a #{spec}.", { spec: made.spec }) : made.message || tr("Criada.")} ${made.spec
      ? html`<a href=${detailHref("spec", made.spec)}>${tr("Abrir")}</a>` : null}</p>` : null}
    <${ResourceView} resource=${{ ...res, data }}>${(d) => html`
      ${d.projects.length ? html`<div class="toolbar"><${Select} label=${tr("Projeto")} value=${project} all=${tr("Todos")} options=${d.projects.map((p) => [p.id, p.name])} onPick=${setProject} test="pf-project" /></div>` : null}
      <div class="kpis" data-test="indicators">${d.indicators.map((i) => html`<${Kpi} key=${i.label} ...${i} retry=${res.reload} />`)}</div>
      ${d.checking ? html`<p class="notice" role="status" data-test="checking">${trn("Consultando {n} PR no provedor: as specs sem resposta aparecem como não verificadas e o número em risco ainda pode cair.",
        "Consultando {n} PRs no provedor: as specs sem resposta aparecem como não verificadas e o número em risco ainda pode cair.", d.checking)}</p>` : null}
      ${d.writable ? html`<${RoleNote} data=${d} writes=${[["tarefas/capture", tr("criar story")], ["portfolio/epic-team", tr("trocar o time")], ["portfolio/owner", tr("trocar o responsável")], ["portfolio/place", tr("ligar a marcos e projetos")]]} />` : null}
      <${Table} rows=${d.rows} milestones=${d.milestones} projects=${d.projects} allPeople=${d.people} allTeams=${d.teams} onDone=${res.reload}
        can=${{ team: d.writable && may(d, "portfolio/epic-team"), owner: d.writable && may(d, "portfolio/owner"), place: d.writable && may(d, "portfolio/place") }} />`}<//><//>`;
}

export default function PortfolioScreen({ view, item, tick }) {
  const name = ["gantt", "marcos", "projeto"].includes(view) ? view : "portfolio";
  return html`<div class="page" data-test="portfolio" data-view=${name}>
    ${name === "gantt" ? html`<${GanttView} tick=${tick} />` : name === "marcos" ? html`<${MarcosView} tick=${tick} item=${item} />`
      : name === "projeto" ? html`<${ProjetoView} tick=${tick} item=${item} />`
      : html`<${PortfolioView} tick=${tick} />`}</div>`;
}
