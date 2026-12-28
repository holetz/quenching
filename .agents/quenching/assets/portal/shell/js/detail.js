// O corpo do painel de detalhe, um por nível: story, feature, épico, marco e projeto. Todos têm a mesma moldura (trilha,
// etiquetas, ações, gráfico do que está feito, cartões e abas), e todo item nomeado aqui dentro abre no próprio painel.
import {
  html, useState, useResource, ResourceView, NotRead, Card, Kpi, Tag, Pill, TypeTag, StepPill, SegBar, SEGMENT_WORD,
  STEP_WORD, LEVEL_WORD, Dialog, FormDialog, NotesCard, EffortTotals, ProjectForm, LinkDialog, RemoveDialog, STATE_WORD,
  HEALTH, Markdown, inline, detailHref, dayMonth, longDate, may, RoleNote, Checking,
  read, write, Notice, toNotice, Confirm, NoteForm, NoteCard, approveText, Malformed, TAB_SECTIONS, OVERVIEW,
  unreadOf, unreadNotes, Sections, Tasks, Links, OpenFindings, Findings, Steps, Okrs, SpecProjects, EffortCard,
  History, noteWrite, specWrites, Revoked, Decision, Trail, TabBar, stepOf, parts, Member, Feature, Teams,
  withSteps, EpicGraph, NewChild, api,
} from "/static/js/kit.js";
import { tr, trn } from "/static/js/words.js";

const PORTFOLIO = "/api/panels/portfolio";
const GANTT = "#/portfolio/gantt";
const date = (iso) => (iso ? longDate(new Date(iso + "T12:00:00")) : "—");
const item = (kind, id, text) => html`<a href=${detailHref(kind, id)}>${text}</a>`;
const itemList = (kind, rows, none) => (rows.length ? rows.map((r, i) => html`${i ? ", " : ""}${item(kind, r.id, r.name || r.title || `#${r.id}`)}`)
  : html`<span class="muted">${none}</span>`);

// ---- a moldura -------------------------------------------------------------------------------------------------

function Crumbs({ steps }) {
  return html`<nav class="crumbs detail-crumbs" aria-label=${tr("Trilha")}>${steps.map((c, i) => html`${i ? html`<span class="crumb-sep" aria-hidden="true">›</span>` : null}
    ${c.kind ? item(c.kind, c.id, c.text) : html`<strong aria-current="page">${c.text}</strong>`}`)}</nav>`;
}

const DONE_ORDER = ["done", "build", "unmerged", "design", "blocked", "unknown", "todo"];
const PART_OF = { triage: "design", design: "design", build: "build", review: "build", done: "done", blocked: "blocked", unmerged: "unmerged", unread: "unknown" };
const counted = (steps) => DONE_ORDER.map((name) => [name, steps.filter((s) => (PART_OF[s] || "design") === name).length]);

// O gráfico do que está feito, com cada parte dita por extenso: a cor nunca é o único sinal.
function Chart({ counts, title }) {
  const shown = counts.filter(([, n]) => n > 0);
  const total = shown.reduce((sum, [, n]) => sum + n, 0);
  const done = (shown.find(([name]) => name === "done") || [0, 0])[1];
  return html`<section class="detail-chart" data-test="detail-chart" aria-label=${title}>
    <p><strong>${title}</strong> <span class="num">${total ? tr("{done} de {total}", { done, total }) : "—"}</span></p>
    <${SegBar} parts=${counts} />
    <p class="note">${shown.map(([name, n]) => `${n} ${SEGMENT_WORD[name] || tr("não lidas")}`).join(" · ") || tr("nada ainda")}</p></section>`;
}

// Um fato com o seu valor e, ao lado, o botão que o troca.
export function Fact({ name, label, value, action }) {
  return html`<div class="fact" data-fact=${name}><dt>${label}</dt><dd><span>${value}</span>${action || null}</dd></div>`;
}

function Menu({ children }) {
  const shown = [children].flat().filter(Boolean);
  if (!shown.length) return null;
  return html`<details class="detail-menu" data-test="detail-menu"><summary class="btn btn-small">${tr("Mais ações")}</summary>
    <div class="detail-menu-list">${shown}</div></details>`;
}

const gantt = () => html`<a class="btn btn-small" data-test="detail-gantt" href=${GANTT}>${tr("Abrir no Gantt")}</a>`;

function Run({ command, onClose }) {
  return html`<${Dialog} title=${tr("Executar o que está pronto")} onClose=${onClose} test="run">
    <p>${tr("Copie o comando e rode no agente; o portal não inicia processo.")}</p><code class="command">${command}</code>
    <div class="dialog-actions"><button type="button" class="btn primary" onClick=${onClose}>${tr("Fechar")}</button></div><//>`;
}

function Frame({ kind, crumbs, tags, title, actions, chart, cards, tabs, tab, onTab, children }) {
  return html`<div class="detail-body" data-test="detail" data-level=${kind}>
    <${Crumbs} steps=${crumbs} />
    <div class="badges" data-test="detail-tags">${tags}</div>
    <h2 class="detail-title" data-test="detail-title">${title}</h2>
    <div class="page-actions detail-actions">${actions}</div>
    ${chart}
    <div class="detail-cards" data-test="detail-cards">${cards}</div>
    <${TabBar} tabs=${tabs} current=${tab} onPick=${onTab} />
    <div class="stack" role="tabpanel" id="tab-panel" aria-labelledby=${"tab-" + tab} data-test="detail-tab">${children}</div></div>`;
}

// O próximo marco em aberto pela data, e o que espera uma pessoa: os dois cartões que todo nível tem.
const nextOf = (milestones) => milestones.filter((m) => m.due).sort((a, b) => a.due.localeCompare(b.due))[0];
const milestoneCard = (m) => html`<${Kpi} label=${tr("Próximo marco")} value=${m ? dayMonth(m.due) : "—"} text=${m ? m.name : tr("nenhum marco")} />`;
const waitingCard = (waits) => html`<${Kpi} label=${tr("Esperando você")} value=${waits.length} waits=${waits.length > 0}
  text=${waits.length ? waits.slice(0, 2).join(", ") : tr("nada espera por você")} />`;

const trailOf = (projects, ...rest) => [...(projects.length ? [{ kind: "project", id: projects[0].id, text: projects[0].name }] : []), ...rest];

// "Trocar" o que já tem valor, "Definir" o que não tem.
const change = (has, name, onClick) => html`<button type="button" class="btn btn-small" data-test=${"change-" + name} onClick=${onClick}>${has ? tr("Trocar") : tr("Definir")}</button>`;

// Os marcos que a spec já atende saem um a um; os outros entram pela lista.
function Milestones({ data, onDone, onClose }) {
  const free = data.all_milestones.filter((m) => !data.milestones.some((s) => s.id === m.id));
  const unlink = async (milestone) => {
    try {
      await write("milestone-unlink", { spec: data.id, milestone });
      onDone({ kind: "ok", text: tr("#{id} saiu do marco.", { id: data.id }) });
    } catch (error) { onDone(toNotice(error)); }
  };
  const link = async (event) => {
    const milestone = event.target.value;
    if (!milestone) return;
    try {
      await write("milestone-link", { spec: data.id, milestone });
      onDone({ kind: "ok", text: tr("#{id} ligada ao marco.", { id: data.id }) });
    } catch (error) { onDone(toNotice(error)); }
  };
  return html`<${Dialog} title=${tr("Marcos da #{id}", { id: data.id })} onClose=${onClose} test="change-milestone">
    ${data.milestones.length ? html`<ul class="rows">${data.milestones.map((m) => html`<li key=${m.id}><span class="grow">${m.name}</span>
      ${may(data, "tarefas/milestone-unlink") ? html`<button type="button" class="btn btn-small" data-unlink=${m.id} onClick=${() => unlink(m.id)}>${tr("Tirar")}</button>` : null}</li>`)}</ul>`
      : html`<p class="muted">${tr("Não atende a nenhum marco.")}</p>`}
    ${free.length && may(data, "tarefas/milestone-link") ? html`<label>${tr("Ligar a um marco")}<select data-test="add-milestone" onChange=${link}><option value="">${tr("Escolha…")}</option>
      ${free.map((m) => html`<option value=${m.id}>${m.name}</option>`)}</select></label>` : null}
    <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Fechar")}</button></div><//>`;
}

// Marco, projeto, dono e prazo de uma spec, cada um com o botão que o troca para quem pode. A escrita leva o valor que a
// tela mostrava ao abrir o diálogo, e uma tela velha não grava por cima.
function SpecFacts({ data, open, reload, onNotice, children }) {
  const [asking, setAsking] = useState("");
  const [on, setOn] = useState(null);
  const ask = (what) => { setOn(data); setAsking(what); };
  const close = () => setAsking("");
  const can = (name) => open && data.writable && may(data, "tarefas/" + name);
  const save = (name) => async (values) => {
    try {
      await write(name, { spec: on.id, [name]: values[name], was: (name === "owner" ? on.owner_id : on.due_declared) || "" });
    } finally { reload(); }
  };
  return html`<${Card} data-test="detail-facts"><dl class="facts">
      <${Fact} name="milestone" label=${tr("Marco")} value=${itemList("milestone", data.milestones, tr("nenhum"))}
        action=${can("milestone-link") || can("milestone-unlink") ? change(data.milestones.length, "milestone", () => ask("milestone")) : null} />
      <${Fact} name="project" label=${tr("Projeto")} value=${itemList("project", data.projects, tr("nenhum"))}
        action=${data.writable && may(data, "tarefas/project-link") ? change(data.projects.length, "project", () => ask("project")) : null} />
      <${Fact} name="owner" label=${tr("Dono")} value=${data.owner || tr("ninguém")}
        action=${can("owner") && (data.people.length || data.owner_id) ? change(data.owner_id, "owner", () => ask("owner")) : null} />
      <${Fact} name="due" label=${tr("Prazo")} value=${data.due ? date(data.due) : tr("sem data")}
        action=${can("due") ? change(data.due_declared, "due", () => ask("due")) : null} />
      ${children}</dl>
    ${asking === "milestone" ? html`<${Milestones} data=${data} onClose=${close} onDone=${(n) => { close(); onNotice(n); reload(); }} />` : null}
    ${asking === "project" ? html`<${SpecProjects} specs=${[data.id]} onClose=${close} onDone=${reload} />` : null}
    ${asking === "owner" ? html`<${FormDialog} title=${tr("Dono da #{id}", { id: on.id })} action=${tr("Trocar")} onClose=${close} onSubmit=${save("owner")}
      fields=${[{ name: "owner", label: tr("Dono"), value: on.owner_id || "", optional: true, options: on.people.map((p) => [p.id, p.name]) }]} />` : null}
    ${asking === "due" ? html`<${FormDialog} title=${tr("Prazo da #{id}", { id: on.id })} action=${tr("Trocar")} onClose=${close} onSubmit=${save("due")}
      fields=${[{ name: "due", label: tr("Prazo"), type: "date", value: on.due_declared || "", optional: true }]}
      note=${tr("Sem data, vale a do marco mais próximo.")} />` : null}<//>`;
}

// ---- uma story -------------------------------------------------------------------------------------------------

function Story({ spec: s, resource, tick, wrote }) {
  const [tab, setTab] = useState("overview");
  const [notice, setNotice] = useState(null);
  const [asking, setAsking] = useState("");
  const [shown, setShown] = useState(null);   // a versão do que a pessoa tinha na tela ao clicar em "Aprovar"
  const [wait, setWait] = useState(null);
  const done = (n) => { setNotice(n); setAsking(""); resource.reload(); wrote(); };
  const milestones = s.milestones;
  const tasks = unreadOf(s, "Tasks") ? [] : s.tasks;
  const chartCounts = [["done", tasks.filter((t) => t.checked).length], ["blocked", tasks.filter((t) => !t.checked && t.blocked).length],
    ["todo", tasks.filter((t) => !t.checked && !t.blocked).length]];
  const approval = Boolean(s.waiting && s.waiting.kind === "approval");
  const feature = (s.feature_titles || [])[0];
  const crumbs = trailOf(s.projects, ...(s.epic ? [{ kind: "spec", id: s.epic.id, text: s.epic.title }] : []),
    ...(feature ? [{ kind: "spec", id: feature.id, text: feature.title }] : []), { text: `${LEVEL_WORD[s.level] || tr("Spec")} ${s.id}` });
  const approve = async () => {
    try { await write("approve", { spec: s.id, version: shown }); done({ kind: "ok", text: tr("#{id} aprovada.", { id: s.id }) }); } catch (e) { done(toNotice(e)); }
  };
  const body = (heading) => (s.sections.find((x) => x.heading === heading) || {}).body;
  const text = (heading) => (unreadOf(s, heading) ? html`<${NotRead} reason=${unreadOf(s, heading)} retry=${resource.reload} />`
    : body(heading) ? html`<${Markdown} text=${body(heading)} level=${4} />` : null);
  const named = [...OVERVIEW, ...TAB_SECTIONS.impact, ...TAB_SECTIONS.proof];
  const design = s.sections.filter((x) => !named.includes(x.heading));
  const proof = s.sections.filter((x) => TAB_SECTIONS.proof.includes(x.heading));
  const impact = s.sections.filter((x) => TAB_SECTIONS.impact.includes(x.heading));
  const open = s.phase === "plans";
  const tabs = [["overview", tr("Visão geral")], ["tasks", tr("Tasks ({n})", { n: unreadOf(s, "Tasks") ? "?" : s.tasks.length })], ["team", tr("Times e esforço")],
    ["notes", tr("Notas")], ["impact", tr("Impacto")], ["document", tr("Documento")]];
  return html`<${Frame} kind="story" crumbs=${crumbs} title=${s.title} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${(LEVEL_WORD[s.level] || tr("Spec")).toUpperCase()} #${s.id}<//><${TypeTag} id=${s.type_id} name=${s.type} />
      <${StepPill} step=${s.waiting && s.waiting.kind === "decision" && !s.waiting.note ? "blocked" : s.lane} prefix=${tr("Etapa · ")} />
      ${s.planned ? html`<${Tag}>${tr("Previsão {date}", { date: date(s.planned) })}<//>` : null}
      ${s.due ? html`<${Tag}>${tr("Prazo {date}", { date: date(s.due) })}<//>` : null}
      ${s.subject ? html`<${Tag} tone="outline">${s.subject}<//>` : null}${s.team ? html`<${Tag} tone="dark">${s.team}<//>` : null}
      ${s.loose ? html`<${Pill} data-test="loose">${s.loose}<//>` : null}${s.tags.map((t) => html`<${Tag} tone="outline">${t}<//>`)}`}
    actions=${html`${approval ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => setTab("document")}>${tr("Ler e aprovar")}</button>`
        : s.waiting && s.writable && may(s, noteWrite(s.waiting)) ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => { setWait(s.waiting); setAsking("note"); }}>${tr("Registrar a decisão")}</button>` : null}
      ${gantt()}
      <${Menu}>${[
        s.writable && may(s, "tarefas/note") && open ? html`<button type="button" class="btn btn-small" onClick=${() => setTab("notes")}>${tr("Registrar nota")}</button>` : null]}<//>`}
    chart=${html`<${Chart} title=${tr("Tasks concluídas")} counts=${chartCounts} />`}
    cards=${html`<${Kpi} label=${tr("Idade")} value=${s.age_days === null ? "—" : tr("{n} d", { n: s.age_days })} text=${s.created || ""} />
      ${milestoneCard(nextOf(milestones))}
      ${waitingCard(s.waiting ? [s.waiting.reason] : [])}`}>
    <${Checking} n=${s.checking} />
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${Revoked} spec=${s} />
    ${s.writable ? html`<${RoleNote} data=${s} writes=${specWrites(s)} />` : null}
    ${tab === "overview" ? html`
      <${SpecFacts} data=${s} open=${open} reload=${() => { resource.reload(); wrote(); }} onNotice=${setNotice}>
        <${Fact} name="assignee" label=${tr("Responsável")} value=${s.assignee || tr("ninguém")} /><//>
      <${EffortCard} spec=${s} tick=${tick} />
      <${Card} title=${tr("Problema e resultado esperado")}>
        ${text("Problem") || html`<p class="muted">${tr("O problema ainda não foi escrito.")}</p>`}
        ${text("Proposal") ? html`<h3 class="sub-head">${tr("Resultado esperado")}</h3>${text("Proposal")}` : null}
        ${text("Validation") ? html`<h3 class="sub-head">${tr("Critérios de aceite")}</h3>${text("Validation")}` : null}<//>
      <${Card} data-test="detail-ties">${s.schedule_unread ? html`<${NotRead} reason=${s.schedule_unread} retry=${resource.reload} />` : null}
        <div class="split">${[[tr("Depende de"), s.depends_on, tr("Não depende de outra spec.")], [tr("Quem espera por esta"), s.dependents, tr("Nenhuma spec espera por esta.")]]
          .map(([title, rows, none]) => (rows.length || !s.schedule_unread ? html`<${Links} title=${title} items=${rows} none=${none} />` : null))}</div>
        <${Steps} items=${s.steps} /><//>
      <${Okrs} spec=${s} />
      <code class="command" data-test="view-cli">${s.cli}</code>` : null}
    ${tab === "tasks" ? html`<${Tasks} spec=${s} retry=${resource.reload} />` : null}
    ${tab === "team" ? html`<${Card}><dl class="facts"><${Fact} name="team" label=${tr("Time")} value=${s.team || tr("nenhum")} />
        <${Fact} name="claimed" label=${tr("Reservada por")} value=${s.claimed || tr("ninguém")} /></dl><//>
      <${EffortCard} spec=${s} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesCard} kind="spec" id=${s.id} tick=${tick} />
      ${s.writable && may(s, "tarefas/note") ? html`<${NoteCard} spec=${s} onDone=${done} onStale=${resource.reload} />` : null}` : null}
    ${tab === "impact" ? html`<${Sections} spec=${s} retry=${resource.reload} sections=${impact} empty=${tr("O impacto ainda não foi escrito.")} />` : null}
    ${tab === "document" ? html`<${Decision} spec=${s} onApprove=${() => { setShown(s.version); setAsking("approve"); }} onNote=${() => { setWait(s.waiting); setAsking("note"); }} />
      <${Trail} steps=${s.trail} />
      <${Sections} spec=${s} retry=${resource.reload} sections=${design} empty=${tr("O desenho ainda não foi escrito.")} />
      <${Card} title=${tr("Decisões e descobertas")} data-test="findings"><${Findings} spec=${s} retry=${resource.reload} /><${OpenFindings} findings=${s.findings} spec=${s.id} /><//>
      <${Sections} spec=${s} retry=${resource.reload} sections=${proof} empty=${tr("Nenhuma evidência registrada ainda.")} />
      <${History} records=${s.records} />
      ${s.revoke_command ? html`<div data-test="revoke-how"><p class="muted">${tr("Para revogar a aprovação antes da construção:")}</p><code class="command">${s.revoke_command}</code></div>` : null}` : null}
    ${asking === "approve" ? html`<${Confirm} text=${approveText(s.id, s.title)} action=${tr("Aprovar")} onClose=${() => setAsking("")} onConfirm=${approve} />` : null}
    ${asking === "note" && wait ? html`<${Dialog} title=${wait.kind === "approval" ? tr("Pedir mudança") : tr("Registrar a decisão")} onClose=${() => setAsking("")} test="ask-note">
      ${s.waiting && s.waiting.kind === wait.kind && s.waiting.note === wait.note ? null
        : html`<p class="note" data-test="note-moved">${tr("O que esta spec espera mudou enquanto você escrevia: confira antes de registrar.")}</p>`}
      <${NoteForm} spec=${s.id} wait=${wait} action=${tr("Registrar")} onDone=${done} onStale=${resource.reload} label=${wait.kind === "approval" ? tr("O que precisa mudar antes de aprovar") : tr("O que foi decidido")}
        prefix=${wait.kind === "approval" ? tr("mudança pedida: ") : "decision: "} /><//>` : null}<//>`;
}

// ---- uma feature ou um épico -----------------------------------------------------------------------------------

function Composite({ data, resource, tick, wrote }) {
  const [tab, setTab] = useState("overview");
  const [closed, setClosed] = useState([]);
  const [ask, setAsk] = useState(null);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState(null);
  const e = withSteps(data);
  const epic = e.level !== "feature";
  const listed = [...e.features.flatMap((f) => f.stories), ...e.loose_stories];
  const stories = listed.filter((s) => s.level !== "release" && !s.dropped);
  const steps = Object.fromEntries([...e.features, ...listed, ...e.releases].filter((s) => s.spec).map((s) => [s.spec, s.lane]));
  const groups = [...e.features.map((f, n) => ({ id: f.spec, kicker: tr("FEATURE {n}", { n: String(n + 1).padStart(2, "0") }), title: f.title, lane: f.lane, stories: f.stories,
    unread: f.unread, lines: (f.malformedTasks || []).length, team: f.team })),
    ...(e.loose_stories.length ? [{ id: "none", kicker: epic ? tr("SEM FEATURE") : tr("STORIES"), title: epic ? tr("Stories soltas do épico") : tr("Stories da feature"),
      lane: stepOf(e.loose_stories.filter((s) => !s.dropped)), stories: e.loose_stories, team: "" }] : [])];
  const adds = e.writable && may(e, "tarefas/child-new");
  const [health, tone] = HEALTH[e.health.key];
  const unread = e.unread || {};
  const level = LEVEL_WORD[e.level] || tr("Épico");
  const waits = e.waiting.map((w) => `#${w.spec} ${w.label}`);
  const crumbs = trailOf(e.projects, ...(e.parent ? [{ kind: "spec", id: e.parent.id, text: e.parent.title }] : []), { text: `${level} ${e.id}` });
  const done = () => { resource.reload(); wrote(); };
  const tabs = [["overview", tr("Visão geral")], ["stories", tr("Features e stories")], ["team", tr("Times e esforço")], ["notes", tr("Notas")]];
  const words = (heading, body, empty) => (unread[heading] ? html`<${NotRead} reason=${unread[heading]} retry=${resource.reload} />`
    : body ? html`<${Markdown} text=${body} level=${4} />` : html`<p class="muted">${empty}</p>`);
  return html`<${Frame} kind=${epic ? "epic" : "feature"} crumbs=${crumbs} title=${e.title} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${level.toUpperCase()} #${e.id}<//>
      <${Pill} tone=${tone} data-test="epic-health" data-health=${e.health.key}>${health} · ${e.health.reason}<//>
      ${e.due ? html`<${Tag}>${tr("Prazo {date}", { date: date(e.due) })}<//>` : null}
      ${e.subject ? html`<${Tag} tone="outline">${e.subject}<//>` : null}${e.team ? html`<${Tag} tone="dark">${tr("{team} lidera", { team: e.team })}<//>` : null}
      ${e.tags.map((t) => html`<${Tag} tone="outline">${t}<//>`)}`}
    actions=${html`${e.command ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => setRunning(true)}>${tr("Executar o que está pronto")}</button>` : null}
      ${gantt()}
      <${Menu}>${[
        adds && epic ? html`<button type="button" class="btn btn-small" onClick=${() => setAsk({ kind: "feature", parent: e.id })}>${tr("Nova feature")}</button>` : null,
        adds ? html`<button type="button" class="btn btn-small" data-test="detail-new-story" onClick=${() => setAsk({ kind: "story", parent: e.id, title: e.title })}>${tr("Nova story")}</button>` : null]}<//>`}
    chart=${html`<${Chart} title=${tr("Stories concluídas")} counts=${parts(stories)} />`}
    cards=${html`<${Kpi} label=${epic ? tr("Features") : tr("Stories")} value=${epic ? e.features.filter((f) => !f.dropped).length : stories.length}
        text=${epic ? trn("{n} story", "{n} stories", stories.length) : ""} />
      ${milestoneCard(nextOf([...e.milestones, ...listed.filter((s) => !s.done).flatMap((s) => s.milestones)]))}
      ${waitingCard(waits)}`}>
    ${e.writable ? html`<${RoleNote} data=${e} writes=${[["tarefas/child-new", tr("criar feature ou story")]]} />` : null}
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    ${tab === "overview" ? html`
      <${SpecFacts} data=${e} open=${true} reload=${done} onNotice=${setNotice}>
        <${Fact} name="assignee" label=${tr("Responsável")} value=${e.assignee || tr("ninguém")} /><//>
      <${Card} title=${tr("Objetivo")}>${words("Proposal", e.objective, tr("Ainda não foi escrito."))}
        <h3 class="sub-head">${tr("Pronto quando")}</h3>${e.criteria.length && !unread.Validation
          ? html`<ul class="ready-when">${e.criteria.map((c) => html`<li><span aria-label=${c.done ? tr("feito") : tr("em aberto")}>${c.done ? "✓" : "○"}</span>${inline(c.text)}</li>`)}</ul>`
          : words("Validation", e.done_when, tr("Ainda não foi escrito."))}<//>
      ${e.waiting.length ? html`<${Card} title=${tr("Esperando você")}><ul class="rows">${e.waiting.map((w) => html`<li>${item("spec", w.spec, `#${w.spec} ${w.title}`)}<span class="note">${w.reason}</span></li>`)}</ul><//>` : null}
      ${e.steps.length ? html`<${Card}><${Steps} items=${e.steps} /><//>` : null}
      <${Malformed} lines=${e.malformedTasks} />
      ${e.features.filter((f) => f.malformedTasks).map((f) => html`<div data-test="feature-lines" key=${f.spec}><p class="note">${tr("Na feature #{id}:", { id: f.spec })}</p><${Malformed} lines=${f.malformedTasks} /></div>`)}
      <code class="command" data-test="view-cli">${e.cli}</code>` : null}
    ${tab === "stories" ? html`<section class="card card-flush" aria-label=${tr("Features e stories")} data-test="members">
        ${groups.length || e.releases.length ? html`<div class="scroll-x"><div class="member-list">${groups.map((g) => html`<${Feature} key=${g.id} ...${g} dates="" retry=${resource.reload} steps=${steps}
          open=${!closed.includes(g.id)} selected=${false} onPick=${() => { if (g.id !== "none") location.hash = detailHref("spec", g.id); }}
          onAdd=${adds && g.id !== "none" ? () => setAsk({ kind: "story", parent: g.id, title: g.title }) : null}
          onToggle=${() => setClosed(closed.includes(g.id) ? closed.filter((c) => c !== g.id) : [...closed, g.id])} />`)}
          ${e.releases.map((r) => html`<${Member} m=${r} steps=${steps} key=${r.label} />`)}</div></div>`
          : html`<p class="lane-empty">${tr("Nenhuma spec listada ainda.")}</p>`}</section>
      ${e.edges.length ? html`<${Card} title=${tr("Dependências")} note=${e.critical_path.length ? tr("caminho crítico {list}", { list: e.critical_path.join(" → ") }) : ""}>
        <${EpicGraph} epic=${{ ...e, groups: e.groups.map((g) => ({ ...g, members: e.members.filter((m) => (m.group || 0) === g.wave) })) }} /><//>` : null}` : null}
    ${tab === "team" ? html`<${Teams} teams=${e.teams} partial=${e.features.some((f) => f.unread)} />
      <${EffortTotals} path=${read("effort-epic", { id: e.id })} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesCard} kind="spec" id=${e.id} tick=${tick} />` : null}
    ${ask ? html`<${NewChild} ask=${ask} epic=${e} onClose=${() => setAsk(null)} onDone=${(n) => { setNotice(n); done(); }} />` : null}
    ${running ? html`<${Run} command=${e.command} onClose=${() => setRunning(false)} />` : null}<//>`;
}

function CompositeDetail({ id, tick, wrote }) {
  const res = useResource(read("epic", { id }), tick);
  return html`<${ResourceView} resource=${res}>${(d) => html`<${Composite} data=${d} resource=${res} tick=${tick} wrote=${wrote} />`}<//>`;
}

function SpecDetail({ id, tick, wrote }) {
  const res = useResource(read("spec", { id }), tick);
  return html`<${ResourceView} resource=${res}>${(s) => (s.level === "epic" || s.level === "feature"
    ? html`<${CompositeDetail} id=${id} tick=${tick} wrote=${wrote} />`
    : html`<${Story} spec=${s} resource=${res} tick=${tick} wrote=${wrote} />`)}<//>`;
}

// ---- um marco --------------------------------------------------------------------------------------------------

const daysTo = (iso) => Math.round((Date.parse(iso) - Date.parse(new Date().toISOString().slice(0, 10))) / 86_400_000);
const postPortfolio = (name, body) => api(`${PORTFOLIO}/${name}`, { method: "POST", body });

function StoryRows({ rows, label }) {
  if (!rows.length) return html`<p class="lane-empty">${tr("Nenhuma story aqui.")}</p>`;
  return html`<ul class="rows" data-test="detail-stories" aria-label=${label}>${rows.map((r) => html`<li key=${r.id}>
    <span class="grow">${item("spec", r.id, `#${r.id} ${r.title}`)}${r.sub ? html`<span class="sub">${r.sub}</span>` : null}</span>
    <${StepPill} step=${r.step} /></li>`)}</ul>`;
}

const changed = (value) => (/^\d{4}-\d{2}-\d{2}$/.test(value) ? dayMonth(value) : value);

function Impediments({ list }) {
  return html`<${Card} title=${tr("O que impede")} data-test="impediments">
    ${list.length ? html`<ul class="rows">${list.map((i) => html`<li key=${i.spec}><span class="grow">${item("spec", i.spec, i.title || "#" + i.spec)}
      <span class="sub">${i.why === "blocked" ? tr("bloqueada") : tr("outra spec espera por ela")}${i.waiting.length ? tr(", esperada por {list}", { list: i.waiting.map((w) => "#" + w).join(", ") }) : ""}</span></span></li>`)}</ul>`
      : html`<p class="muted">${tr("Nada bloqueado nem esperado neste marco.")}</p>`}<//>`;
}

function Shared({ list }) {
  return html`<${Card} title=${tr("Compartilhado com outros marcos")} data-test="shared">
    ${list.length ? html`<ul class="rows">${list.map((s) => html`<li key=${s.spec}><span class="grow">${item("spec", s.spec, s.title)}
      <span class="sub">${tr("também serve a {list}.", { list: s.others.map((o) => `${o.name}${o.due ? ` (${dayMonth(o.due)})` : ""}`).join(", ") })} ${s.holds}</span></span></li>`)}</ul>`
      : html`<p class="muted">${tr("Nada em aberto aqui serve a outro marco.")}</p>`}<//>`;
}

function MilestoneHistory({ rows }) {
  return html`<${Card} title=${tr("Histórico")} data-test="history">
    ${rows.length ? html`<ul class="rows">${rows.map((r, n) => html`<li key=${n}><span class="grow"><strong>${r.label}: ${changed(r.from)} → ${changed(r.to)}</strong>
      <span class="sub">${[dayMonth(r.at.slice(0, 10)), r.who ? (r.agent ? tr("por {who} (agente)", { who: r.who }) : tr("por {who}", { who: r.who })) : ""].filter(Boolean).join(" · ")}</span>
      ${r.why ? html`<span class="sub">${r.why}</span>` : null}</span></li>`)}</ul>` : html`<p class="muted">${tr("Nenhuma mudança registrada.")}</p>`}<//>`;
}

function Milestone({ data, resource, tick, wrote }) {
  const m = data.selected;
  const [tab, setTab] = useState("overview");
  const [asking, setAsking] = useState("");
  const [on, setOn] = useState(null);     // o marco que o diálogo mostrava ao abrir
  const rows = m.rows.map((r) => ({ ...r, sub: [r.who, r.why].filter(Boolean).join(" · ") }));
  const waits = rows.filter((r) => r.waits).map((r) => `#${r.id}`);
  const rights = (name) => data.writable && may(data, "portfolio/" + name);
  const save = (name) => async (values) => {
    try { await postPortfolio(name, values); } finally { resource.reload(); wrote(); }
  };
  const tabs = [["overview", tr("Visão geral")], ["stories", tr("Stories")], ["team", tr("Times e esforço")], ["notes", tr("Notas")]];
  return html`<${Frame} kind="milestone" crumbs=${trailOf(m.projects, { text: tr("Marco {name}", { name: m.name }) })} title=${m.name} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${tr("MARCO")} ${m.id}<//>
      ${m.situation ? html`<${Pill} tone=${m.situation.tone}>${m.situation.word}<//>` : null}
      <${Tag}>${tr("Data {date}", { date: date(m.due) })}<//>`}
    actions=${html`${m.command ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => setAsking("run")}>${tr("Executar o que está pronto")}</button>` : null}
      ${gantt()}
      <${Menu}>${[rights("milestone-link") ? html`<button type="button" class="btn btn-small" onClick=${() => { setOn(m); setAsking("link"); }}>${tr("Ligar uma spec")}</button>` : null]}<//>`}
    chart=${html`<${Chart} title=${tr("Stories concluídas")} counts=${counted(rows.map((r) => r.step))} />`}
    cards=${html`<${Kpi} label=${tr("Data")} value=${m.due ? dayMonth(m.due) : "—"} text=${m.due && daysTo(m.due) > 0 ? trn("falta {n} dia", "faltam {n} dias", daysTo(m.due)) : ""} />
      <${Kpi} label=${tr("Falta")} value=${m.totals.remaining} text=${trn("de {n} story", "de {n} stories", m.totals.total)} />
      ${waitingCard(waits)}`}>
    <${Checking} n=${data.checking} />
    ${data.writable ? html`<${RoleNote} data=${data} writes=${[["portfolio/milestone-date", tr("mudar a data")], ["portfolio/milestone-link", tr("ligar spec")]]} />` : null}
    ${tab === "overview" ? html`
      <${Card} data-test="detail-facts"><dl class="facts">
        <${Fact} name="due" label=${tr("Data")} value=${m.due ? date(m.due) : tr("sem data")}
          action=${rights("milestone-date") ? html`<button type="button" class="btn btn-small" data-test="change-due" onClick=${() => { setOn(m); setAsking("date"); }}>${m.due ? tr("Trocar") : tr("Definir")}</button>` : null} />
        <${Fact} name="project" label=${tr("Projeto")} value=${itemList("project", m.projects, tr("nenhum"))} />
        <${Fact} name="owner" label=${tr("Dono")} value=${m.owner || tr("ninguém")} /></dl>
        ${m.motive ? html`<p>${inline(m.motive)}</p>` : null}${m.forecast ? html`<p class="note" data-test="forecast">${tr("Previsão: {date}, com 85% de confiança.", { date: date(m.forecast.date) })}${m.forecast.chance !== null && m.due ? tr(" Chance de cumprir {date}: {n}%.", { date: dayMonth(m.due), n: m.forecast.chance }) : ""}</p>` : null}${m.forecast_off ? html`<p class="note">${m.forecast_off}</p>` : null}<//>
      ${m.text ? html`<${Card}><${Markdown} text=${m.text} level=${4} /><//>` : null}
      <${Card} title=${tr("Pronto quando")}>${m.done_when.length ? html`<ul class="rows">${m.done_when.map((r) => html`<li>
          <span aria-label=${r.done ? tr("feito") : tr("em aberto")}>${r.done ? "✓" : "○"}</span><span class="grow">${inline(r.text)}</span></li>`)}</ul>`
        : html`<p class="muted">${tr("Ainda não foi escrito.")}</p>`}<//>
      <${Impediments} list=${m.impediments} />
      <${Shared} list=${m.shared} />
      <${MilestoneHistory} rows=${m.history} />
      <code class="command" data-test="view-cli">${data.cli}</code>` : null}
    ${tab === "stories" ? html`<${Card}><${StoryRows} rows=${rows} label=${tr("Stories do marco")} /><//>` : null}
    ${tab === "team" ? html`<${EffortTotals} path=${`${PORTFOLIO}/effort-milestone?id=${encodeURIComponent(m.id)}`} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesCard} kind="milestone" id=${m.id} tick=${tick} />` : null}
    ${asking === "date" ? html`<${FormDialog} title=${tr("Mudar a data de {name}", { name: on.name })} action=${tr("Mudar data")} onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-date")({ milestone: on.id, was: on.due || "", ...v })} fields=${[{ name: "due", label: tr("Nova data"), type: "date", value: on.due || "" },
        { name: "why", label: tr("Motivo da mudança") }]} note=${tr("As stories compartilhadas passam a valer pelo marco mais próximo.")} />` : null}
    ${asking === "link" ? html`<${FormDialog} title=${tr("Ligar uma spec a {name}", { name: on.name })} action=${tr("Ligar")} onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-link")({ milestone: on.id, ...v })} fields=${[{ name: "spec", label: tr("Spec"), options: data.specs.map((s) => [s.id, `#${s.id} ${s.title}`]) }]} />` : null}
    ${asking === "run" ? html`<${Run} command=${m.command} onClose=${() => setAsking("")} />` : null}<//>`;
}

function MilestoneDetail({ id, tick, wrote }) {
  const res = useResource(`${PORTFOLIO}/marcos?id=${encodeURIComponent(id)}`, tick);
  return html`<${ResourceView} resource=${res} isEmpty=${(d) => !d.selected} empty=${tr("Este marco não existe no store.")}>${(d) => html`<${Milestone} data=${d} resource=${res} tick=${tick} wrote=${wrote} />`}<//>`;
}

// ---- um projeto ------------------------------------------------------------------------------------------------

function Project({ data, resource, tick, wrote }) {
  const p = data.selected;
  const [tab, setTab] = useState("overview");
  const [asking, setAsking] = useState("");
  const can = (name) => data.writable && may(data, "portfolio/" + name);
  const specs = new Map([...p.milestones.flatMap((m) => m.specs), ...p.loose, ...p.done].map((s) => [s.id, s]));
  const rows = [...specs.values()].map((s) => ({ id: s.id, title: s.title, step: s.state === "dropped" ? "dropped" : s.state, sub: [s.type, s.person].filter(Boolean).join(" · ") }));
  const counts = [["done", p.totals.done], ...counted(rows.filter((r) => r.step !== "done" && r.step !== "dropped").map((r) => r.step)).filter(([name]) => name !== "done")];
  const reload = () => { resource.reload(); wrote(); };
  const close = () => setAsking("");
  const saved = () => { close(); reload(); };
  const tabs = [["overview", tr("Visão geral")], ["stories", tr("Stories")], ["team", tr("Times e esforço")], ["notes", tr("Notas")]];
  return html`<${Frame} kind="project" crumbs=${[{ text: tr("Projeto {name}", { name: p.name }) }]} title=${p.name} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${tr("PROJETO")} ${p.id}<//><${Pill}>${STATE_WORD[p.state] || p.state}<//>`}
    actions=${html`${can("project-edit") ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => setAsking("edit")}>${tr("Editar")}</button>` : null}
      ${gantt()}
      <${Menu}>${[
        can("project-link") ? html`<button type="button" class="btn btn-small" onClick=${() => setAsking("link")}>${tr("Ligar")}</button>` : null,
        can("project-edit") && p.state === "active" ? html`<button type="button" class="btn btn-small" onClick=${() => setAsking("paused")}>${tr("Pausar")}</button>` : null,
        can("project-edit") && p.state !== "done" ? html`<button type="button" class="btn btn-small" onClick=${() => setAsking("done")}>${tr("Concluir")}</button>` : null,
        can("project-edit") && p.state !== "active" ? html`<button type="button" class="btn btn-small" onClick=${() => setAsking("active")}>${tr("Reativar")}</button>` : null,
        can("project-remove") ? html`<button type="button" class="btn btn-small" onClick=${() => setAsking("remove")}>${tr("Remover")}</button>` : null]}<//>`}
    chart=${html`<${Chart} title=${tr("Stories concluídas")} counts=${counts} />`}
    cards=${html`<${Kpi} label=${epicsLabel()} value=${p.composites.length} />
      ${milestoneCard(nextOf(p.milestones.filter((m) => !m.delivered)))}
      <${Kpi} label=${tr("Falta")} value=${p.totals.remaining} text=${trn("{n} bloqueada", "{n} bloqueadas", p.totals.blocked)} />`}>
    <${Checking} n=${data.checking} />
    ${data.writable ? html`<${RoleNote} data=${data} writes=${[["portfolio/project-edit", tr("editar projeto")], ["portfolio/project-link", tr("ligar ao projeto")], ["portfolio/project-remove", tr("remover projeto")]]} />` : null}
    ${tab === "overview" ? html`
      <${Card} data-test="detail-facts">${p.goal ? html`<p>${p.goal}</p>` : null}<dl class="facts">
        <${Fact} name="owner" label=${tr("Dono")} value=${p.owner || tr("ninguém")}
          action=${can("project-edit") ? html`<button type="button" class="btn btn-small" data-test="change-owner" onClick=${() => setAsking("edit")}>${p.owner ? tr("Trocar") : tr("Definir")}</button>` : null} />
        <${Fact} name="milestone" label=${tr("Marco")} value=${itemList("milestone", p.milestones, tr("nenhum"))}
          action=${can("project-link") ? change(p.milestones.length, "milestone", () => setAsking("link")) : null} />
        <${Fact} name="composites" label=${epicsLabel()} value=${itemList("spec", p.composites, tr("nenhum"))} /></dl><//>
      ${p.steps.length ? html`<${Card}><${Steps} items=${p.steps} /><//>` : null}
      ${p.unresolved.length ? html`<p class="notice" role="status">${tr("Não estão no store: {list}", { list: p.unresolved.join(", ") })}</p>` : null}
      ${p.foreign.length ? html`<p class="notice" role="status">${tr("De outro repositório, fora das contagens: {list}", { list: p.foreign.join(", ") })}</p>` : null}
      <code class="command" data-test="view-cli">${p.cli}</code>` : null}
    ${tab === "stories" ? html`<${Card}><${StoryRows} rows=${rows} label=${tr("Stories do projeto")} /><//>` : null}
    ${tab === "team" ? html`<${EffortTotals} path=${`${PORTFOLIO}/effort-project?id=${encodeURIComponent(p.id)}`} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesCard} kind="project" id=${p.id} tick=${tick} />` : null}
    ${["edit", "active", "paused", "done"].includes(asking) ? html`<${ProjectForm} project=${p} state=${asking === "edit" ? "" : asking} onClose=${close} onDone=${(r) => (r ? saved() : reload())} />` : null}
    ${asking === "link" ? html`<${LinkDialog} project=${p} onClose=${close} onDone=${reload} />` : null}
    ${asking === "remove" ? html`<${RemoveDialog} project=${p} onClose=${close} onStale=${resource.reload} onDone=${saved} />` : null}<//>`;
}
const epicsLabel = () => tr("Épicos e features");

function ProjectDetail({ id, tick, wrote }) {
  const res = useResource(`${PORTFOLIO}/projeto?id=${encodeURIComponent(id)}`, tick);
  return html`<${ResourceView} resource=${res} isEmpty=${(d) => !d.selected} empty=${tr("Este projeto não existe no store.")}>${(d) => html`<${Project} data=${d} resource=${res} tick=${tick} wrote=${wrote} />`}<//>`;
}

const LEVELS = { spec: SpecDetail, milestone: MilestoneDetail, project: ProjectDetail };
export function Detail({ target, tick, wrote }) {
  const Level = LEVELS[target.kind];
  return html`<${Level} id=${target.id} tick=${tick} wrote=${wrote} key=${target.kind + ":" + target.id} />`;
}
