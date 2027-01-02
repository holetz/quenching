// O corpo do painel de detalhe, um por nível: story, feature, épico, marco e projeto. Todos têm a mesma moldura (trilha,
// etiquetas, ações, gráfico do que está feito, cartões e abas), e todo item nomeado aqui dentro abre no próprio painel.
import {
  html, useState, useResource, ResourceView, NotRead, Card, Kpi, Tag, Pill, TypeTag, StepPill, SegBar, segmentWord,
  STEP_WORD, LEVEL_WORD, Dialog, FormDialog, NotesCard, EffortTotals, ProjectForm, LinkDialog, ApplyPick, RemoveDialog, STATE_WORD,
  HEALTH, Markdown, inline, detailHref, dayMonth, may, RoleNote, Checking, NoCode,
  read, write, Notice, toNotice, Confirm, NoteForm, NoteCard, approveText, Malformed, TAB_SECTIONS, OVERVIEW,
  unreadOf, unreadNotes, Sections, Tasks, Links, OpenFindings, Findings, Steps, Okrs, SpecProjects, EffortCard,
  History, noteWrite, specWrites, Revoked, Decision, Trail, TabBar, stepOf, parts, Member, Feature, Teams,
  withSteps, EpicGraph, NewChild, api, LevelTag, FeatureDetail, floor, doneOf, linesTold, unreadCount, storiesTold,
  releasesTold, range, daysLeft, shortDate, ago, daysSince, safeHref, longDate, unwrittenLine,
  requesting, askLine, wanted, askList, RequestCard, TriageButtons, TriageDialog,
} from "/static/js/kit.js";
import { tr, trn } from "/static/js/words.js";
import { consulting } from "/static/js/address.js";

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
    <p class="note">${shown.map(([name, n]) => `${n} ${segmentWord(name, n) || (n === 1 ? tr("não lida") : tr("não lidas"))}`).join(" · ") || tr("nada ainda")}</p></section>`;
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

function Frame({ kind, crumbs, tags, title, titleTest = "detail-title", lead, actions, chart, cards, tabs, tab, onTab, children }) {
  return html`<div class="detail-body" data-test="detail" data-level=${kind}>
    <${Crumbs} steps=${crumbs} />
    <div class="badges" data-test="detail-tags">${tags}</div>
    <h2 class="detail-title" data-test=${titleTest}>${title}</h2>
    ${lead || null}
    ${consulting() ? null : html`<div class="page-actions detail-actions">${actions}</div>`}
    <div class="stack" data-test="progress">${chart}
      <div class="detail-cards" data-test="detail-cards">${cards}</div></div>
    <${TabBar} tabs=${tabs} current=${tab} onPick=${onTab} />
    <div class="stack" role="tabpanel" id="tab-panel" aria-labelledby=${"tab-" + tab} data-test="detail-tab">${children}</div></div>`;
}

// O próximo marco em aberto pela data, e o que espera uma pessoa: os dois cartões que todo nível tem.
const nextOf = (milestones) => milestones.filter((m) => m.due).sort((a, b) => a.due.localeCompare(b.due))[0];
const milestoneCard = (m) => html`<${Kpi} label=${tr("Próximo marco")} value=${m ? dayMonth(m.due) : "—"} text=${m ? m.name : tr("nenhum marco")} />`;
const waitingCard = (waits) => (consulting() ? null : html`<${Kpi} label=${tr("Esperando você")} value=${waits.length} waits=${waits.length > 0}
  text=${waits.length ? waits.slice(0, 2).join(", ") : tr("nada espera por você")} />`);

const trailOf = (projects, ...rest) => [...(projects.length ? [{ kind: "project", id: projects[0].id, text: projects[0].name }] : []), ...rest];

// "Trocar" o que já tem valor, "Definir" o que não tem.
const change = (has, name, onClick) => html`<button type="button" class="btn btn-small" data-test=${"change-" + name} onClick=${onClick}>${has ? tr("Trocar") : tr("Definir")}</button>`;

// Sem `direct: false`, a ligação é da própria spec; a herdada vem pelo épico, pela feature ou por uma dependência.
const linkedIds = (rows) => rows.filter((r) => r.direct !== false).map((r) => r.id);

// Os marcos ligados à spec saem um a um; os outros entram pela lista, e os herdados só se mostram. No pedido, cada
// escolha refaz a lista querida, que é a das ligações próprias.
function Milestones({ data, onDone, onClose }) {
  const picking = requesting();
  const [, redraw] = useState(0);
  const ids = linkedIds(data.milestones);
  const held = picking ? wanted(data.id, "milestones", ids) : ids;
  const rows = held.map((id) => data.milestones.find((m) => m.id === id) || data.all_milestones.find((m) => m.id === id) || { id, name: id });
  const inherited = data.milestones.filter((m) => m.direct === false && !held.includes(m.id));
  const free = data.all_milestones.filter((m) => !held.includes(m.id) && !inherited.some((i) => i.id === m.id));
  const can = (name) => picking || may(data, "tarefas/" + name);
  const pick = (next) => { askList(data.id, "milestones", next); redraw((n) => n + 1); };
  const unlink = async (milestone) => {
    if (picking) { pick(held.filter((id) => id !== milestone)); return; }
    try {
      await write("milestone-unlink", { spec: data.id, milestone });
      onDone({ kind: "ok", text: tr("#{id} saiu do marco.", { id: data.id }) });
    } catch (error) { onDone(toNotice(error)); }
  };
  const link = async (milestone) => {
    if (picking) { pick([...held, milestone]); return; }
    try {
      await write("milestone-link", { spec: data.id, milestone });
      onDone({ kind: "ok", text: tr("#{id} ligada ao marco.", { id: data.id }) });
    } catch (error) { onDone(toNotice(error)); }
  };
  return html`<${Dialog} title=${tr("Marcos da #{id}", { id: data.id })} onClose=${onClose} test="change-milestone">
    ${rows.length ? html`<ul class="rows">${rows.map((m) => html`<li key=${m.id}><span class="grow">${m.name}</span>
      ${can("milestone-unlink") ? html`<button type="button" class="btn btn-small" data-unlink=${m.id} onClick=${() => unlink(m.id)}>${tr("Tirar")}</button>` : null}</li>`)}</ul>`
      : inherited.length ? null : html`<p class="muted">${tr("Não atende a nenhum marco.")}</p>`}
    ${inherited.length ? html`<h3 class="sub-head">${tr("Herdados")}</h3>
      <ul class="rows" data-test="inherited-milestones">${inherited.map((m) => html`<li key=${m.id}><span class="grow">${m.name}${m.why ? html`<span class="sub">${m.why}</span>` : null}</span></li>`)}</ul>` : null}
    ${free.length && can("milestone-link") ? html`<${ApplyPick} label=${tr("Ligar a um marco")} options=${free.map((m) => [m.id, m.name])} action=${tr("Ligar")} onApply=${link} test="add-milestone" />` : null}
    <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Fechar")}</button></div><//>`;
}

// Marco, projeto, dono e prazo de uma spec, cada um com o botão que o troca para quem pode. A escrita leva o valor que a
// tela mostrava ao abrir o diálogo, e uma tela velha não grava por cima.
function SpecFacts({ data, open, reload, onNotice, children }) {
  const [asking, setAsking] = useState("");
  const [on, setOn] = useState(null);
  const ask = (what) => { setOn(data); setAsking(what); };
  const close = () => setAsking("");
  // sobre a Triagem a troca é um pedido: não grava, e não depende de quem pode gravar
  const picking = requesting();
  const may_ = (name) => picking || (data.writable && may(data, "tarefas/" + name));
  const can = (name) => open && may_(name);
  const projects = (mode, project) => {
    const held = wanted(data.id, "projects", linkedIds(data.projects)).filter((id) => id !== project);
    askList(data.id, "projects", mode === "add" ? [...held, project] : held);
  };
  const action = picking ? tr("Anotar no pedido") : tr("Trocar");
  const save = (name) => async (values) => {
    if (picking) { askLine(on.id, name, values[name] || "-"); return; }
    try {
      await write(name, { spec: on.id, [name]: values[name], was: (name === "owner" ? on.owner_id : on.due_declared) || "" });
    } finally { reload(); }
  };
  return html`<${Card} data-test="detail-facts"><dl class="facts">
      <${Fact} name="milestone" label=${tr("Marco")} value=${itemList("milestone", data.milestones, tr("nenhum"))}
        action=${can("milestone-link") || can("milestone-unlink") ? change(data.milestones.length, "milestone", () => ask("milestone")) : null} />
      <${Fact} name="project" label=${tr("Projeto")} value=${itemList("project", data.projects, tr("nenhum"))}
        action=${may_("project-link") ? change(data.projects.length, "project", () => ask("project")) : null} />
      <${Fact} name="owner" label=${tr("Dono")} value=${data.owner || tr("ninguém")}
        action=${can("owner") && (data.people.length || data.owner_id) ? change(data.owner_id, "owner", () => ask("owner")) : null} />
      <${Fact} name="due" label=${tr("Prazo")} value=${data.due ? date(data.due) : tr("sem data")}
        action=${can("due") ? change(data.due_declared, "due", () => ask("due")) : null} />
      ${children}</dl>
    ${asking === "milestone" ? html`<${Milestones} data=${data} onClose=${close} onDone=${(n) => { close(); onNotice(n); reload(); }} />` : null}
    ${asking === "project" ? html`<${SpecProjects} specs=${[data.id]} onClose=${close} onDone=${reload} onRequest=${picking ? projects : null} />` : null}
    ${asking === "owner" ? html`<${FormDialog} title=${tr("Dono da #{id}", { id: on.id })} action=${action} onClose=${close} onSubmit=${save("owner")}
      fields=${[{ name: "owner", label: tr("Dono"), value: on.owner_id || "", optional: true, options: on.people.map((p) => [p.id, p.name]) }]} />` : null}
    ${asking === "due" ? html`<${FormDialog} title=${tr("Prazo da #{id}", { id: on.id })} action=${action} onClose=${close} onSubmit=${save("due")}
      fields=${[{ name: "due", label: tr("Prazo"), type: "date", value: on.due_declared || "", optional: true }]}
      note=${tr("Sem data, vale a do marco mais próximo.")} />` : null}<//>`;
}

// Os marcos que a spec atende, com o porquê, a situação e a previsão de cada um.
function Serves({ spec }) {
  return html`<${Card} title=${tr("Marcos e dependências")} data-test="spec-marcos">
    ${spec.milestones.length ? html`<div class="spec-marcos">${spec.milestones.map((m) => html`<div class="spec-marco" key=${m.id}>
      <span class="marco-head"><strong>${item("milestone", m.id, m.name)}</strong><strong class="num">${dayMonth(m.due)}</strong></span>
      <span class="muted">${m.why}</span>
      ${m.situation ? html`<span class=${"tone-text tone-" + m.situation.tone}>${m.situation.word.toLowerCase()}${m.forecast && m.forecast.chance !== null ? tr(" · {chance}% de chance na data", { chance: m.forecast.chance }) : ""}</span>` : null}
      ${m.forecast_off ? html`<span class="muted" data-test="forecast-off">${m.forecast_off}</span>` : null}</div>`)}</div>`
      : html`<p class="note">${tr("Não atende a nenhum marco.")}</p>`}<//>`;
}

// O que identifica a story antes das abas: quem, onde o código está e as datas.
function StoryFacts({ spec: s }) {
  const unwritten = unwrittenLine(s);
  return html`<div class="spec-facts">
    ${s.rank ? html`<span>${tr("Prioridade {rank} de {open}", { rank: s.rank, open: s.open })}</span>` : null}
    ${s.team ? html`<span>${tr("Time {name}", { name: html`<strong>${s.team}</strong>` })}</span>` : null}
    <span>${tr("Responsável {name}", { name: html`<strong>${s.assignee || tr("ninguém")}</strong>` })}</span>
    ${s.links.branch ? html`<span>${tr("Ramo {name}", { name: html`<code data-test="branch">${s.links.branch}</code>` })}</span>` : null}
    ${s.links.pr ? html`<span>${"PR "}<a href=${safeHref(s.links.pr)} target="_blank" rel="noopener noreferrer" data-test="pr-link">#${s.links.pr_number || tr("aberto")}</a></span>` : null}
    <span>${tr("Criada {age}", { age: ago(s.age_days) })}</span>
    ${s.planned || s.schedule_unread ? html`<span data-test="planned">${tr("Previsão {date}", { date: html`<strong>${s.planned ? date(s.planned) : "—"}</strong>` })}</span>` : null}
    ${s.due ? html`<span data-test="due">${tr("Prazo que vale {date}", { date: html`<strong>${date(s.due)}</strong>` })}${s.due_via === "milestone" ? tr(", do marco mais próximo") : ""}</span>` : null}
    ${unwritten ? html`<span data-test="unwritten">${unwritten}</span>` : null}</div>
    <${NoCode} text=${s.no_code} />`;
}

// ---- o que a página de uma spec mostra, para qualquer nível --------------------------------------------------------

// A decisão que a spec espera e os diálogos dela. A versão aprovada é a que a pessoa tinha na tela ao clicar, e a nota
// responde o que se esperava ao abrir: uma releitura não muda nenhuma das duas. `approvable` é o "Ler e aprovar" do
// topo: só para quem pode aprovar aqui.
function useDecision(s, reload, onDone) {
  const [asking, setAsking] = useState("");
  const [shown, setShown] = useState(null);
  const [wait, setWait] = useState(null);
  const done = (n) => { setAsking(""); onDone(n); };
  if (!s) return { approval: false, approvable: false, card: null, dialogs: null };
  const approval = Boolean(s.waiting && s.waiting.kind === "approval");
  const approve = async () => {
    try { await write("approve", { spec: s.id, version: shown }); done({ kind: "ok", text: tr("#{id} aprovada.", { id: s.id }) }); } catch (e) { done(toNotice(e)); }
  };
  const card = html`<${Decision} spec=${s} onApprove=${() => { setShown(s.version); setAsking("approve"); }} onNote=${() => { setWait(s.waiting); setAsking("note"); }} />`;
  const dialogs = html`${asking === "approve" ? html`<${Confirm} text=${approveText(s.id, s.title)} action=${tr("Aprovar")} onClose=${() => setAsking("")} onConfirm=${approve} />` : null}
    ${asking === "note" && wait ? html`<${Dialog} title=${wait.kind === "approval" ? tr("Pedir mudança") : tr("Registrar a decisão")} onClose=${() => setAsking("")} test="ask-note">
      ${s.waiting && s.waiting.kind === wait.kind && s.waiting.note === wait.note ? null
        : html`<p class="note" data-test="note-moved">${tr("O que esta spec espera mudou enquanto você escrevia: confira antes de registrar.")}</p>`}
      <${NoteForm} spec=${s.id} wait=${wait} action=${tr("Registrar")} onDone=${done} onStale=${reload} label=${wait.kind === "approval" ? tr("O que precisa mudar antes de aprovar") : tr("O que foi decidido")}
        prefix=${wait.kind === "approval" ? tr("mudança pedida: ") : "decision: "} /><//>` : null}`;
  return { approval, approvable: approval && s.writable && may(s, "tarefas/approve"),
    card: consulting() ? null : card, dialogs };
}

const readAndApprove = (onClick) => html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${onClick}>${tr("Ler e aprovar")}</button>`;
const registerNote = (s, onClick) => (s && s.writable && may(s, "tarefas/note") && s.phase === "plans"
  ? html`<button type="button" class="btn btn-small" onClick=${onClick}>${tr("Registrar nota")}</button>` : null);

function ProblemCard({ s, retry }) {
  const body = (heading) => (s.sections.find((x) => x.heading === heading) || {}).body;
  const text = (heading) => (unreadOf(s, heading) ? html`<${NotRead} reason=${unreadOf(s, heading)} retry=${retry} />`
    : body(heading) ? html`<${Markdown} text=${body(heading)} level=${4} />` : null);
  return html`<${Card} title=${tr("Problema e resultado esperado")} data-test="spec-problem">
    ${text("Problem") || html`<p class="muted">${tr("O problema ainda não foi escrito.")}</p>`}
    ${text("Proposal") ? html`<h3 class="sub-head">${tr("Resultado esperado")}</h3>${text("Proposal")}` : null}
    ${text("Validation") ? html`<h3 class="sub-head">${tr("Critérios de aceite")}</h3>${text("Validation")}` : null}<//>`;
}

const Claim = ({ s }) => (s.claimed ? html`<${Card} title=${tr("Sessão do agente")}><p data-test="claimed">${tr("Reservada por {who}.", { who: html`<strong>${s.claimed}</strong>` })}</p><//>` : null);

const Numbers = ({ s }) => html`<${Card}><div class="numbers">
  <div><span>${tr("Tasks")}</span><strong>${unreadOf(s, "Tasks") ? "—" : `${s.tasks.filter((t) => t.checked).length}/${s.tasks.length}`}</strong></div>
  <div><span>${tr("Decisões")}</span><strong>${unreadNotes(s) ? "—" : s.decisions.length}</strong></div>
  ${s.commits ? html`<div><span>${tr("Commits")}</span><strong>${s.commits}</strong></div>` : null}
  <div><span>${tr("Complexidade")}</span><strong>${s.complexity || "—"}</strong></div></div><//>`;

// Do que a spec depende e quem espera por ela, pelo cronograma; `steps` são os passos humanos, onde ainda não estão.
function ScheduleTies({ s, steps, retry }) {
  return html`<${Card} data-test="detail-ties">${s.schedule_unread ? html`<${NotRead} reason=${s.schedule_unread} retry=${retry} />` : null}
    <div class="split">${[[tr("Depende de"), s.depends_on, tr("Não depende de outra spec.")], [tr("Quem espera por esta"), s.dependents, tr("Nenhuma spec espera por esta.")]]
      .map(([title, rows, none]) => (rows.length || !s.schedule_unread ? html`<${Links} title=${title} items=${rows} none=${none} />` : null))}</div>
    ${steps ? html`<${Steps} items=${s.steps} />` : null}<//>`;
}

function NotesTab({ s, tick, onDone, retry }) {
  return html`<${NotesCard} kind="spec" id=${s.id} tick=${tick} />
    ${s.writable && may(s, "tarefas/note") ? html`<${NoteCard} spec=${s} onDone=${onDone} onStale=${retry} />` : null}`;
}

const ImpactTab = ({ s, retry }) => html`<${Sections} spec=${s} retry=${retry} sections=${s.sections.filter((x) => TAB_SECTIONS.impact.includes(x.heading))} empty=${tr("O impacto ainda não foi escrito.")} />`;

// O documento: o desenho, as decisões e descobertas, as evidências e o histórico, com como revogar a aprovação.
function DocumentTab({ s, retry }) {
  const named = [...OVERVIEW, ...TAB_SECTIONS.impact, ...TAB_SECTIONS.proof];
  return html`<${Trail} steps=${s.trail} />
    <${Sections} spec=${s} retry=${retry} sections=${s.sections.filter((x) => !named.includes(x.heading))} empty=${tr("O desenho ainda não foi escrito.")} />
    <${Card} title=${tr("Decisões e descobertas")} data-test="findings"><${Findings} spec=${s} retry=${retry} /><${OpenFindings} findings=${s.findings} spec=${s.id} /><//>
    <${Sections} spec=${s} retry=${retry} sections=${s.sections.filter((x) => TAB_SECTIONS.proof.includes(x.heading))} empty=${tr("Nenhuma evidência registrada ainda.")} />
    <${History} records=${s.records} />
    ${s.revoke_command ? html`<div data-test="revoke-how"><p class="muted">${tr("Para revogar a aprovação antes da construção:")}</p><code class="command">${s.revoke_command}</code></div>` : null}`;
}

// ---- um pedido -------------------------------------------------------------------------------------------------

const SITUATION = {
  requested: [tr("Solicitada"), "accent"], "waiting-information": [tr("Aguardando informação"), "attention"],
  accepted: [tr("Aceita"), "ok"], abandoned: [tr("Abandonada@@request"), "neutral"],
};
const ACTION = { asked: tr("Informação pedida"), accepted: tr("Aceita@@log"), abandoned: tr("Abandonada@@request") };

// O que aconteceu com o pedido, do mais novo para o mais velho; a abertura é sempre a última linha.
function RequestProgress({ request }) {
  const rows = [...request.log.map((e) => [ACTION[e.action] || e.action, e.date, e.by]).reverse(),
    [tr("Solicitação aberta"), request.date, request.by]];
  return html`<${Card} title=${tr("Andamento do pedido")} data-test="request-progress"><ul class="rows">${rows.map(([what, day, by]) => html`<li>
    <span class="grow">${what}<span class="sub">${date(day)}${by ? tr(" · por {who}", { who: by }) : ""}</span></span></li>`)}</ul><//>`;
}

// O pedido que ninguém aceitou: o que a pessoa escreveu, como anda e, abandonado, o motivo. Não há o que gravar.
function Requested({ spec: s, reload }) {
  const r = s.request;
  const [deciding, setDeciding] = useState("");
  const [notice, setNotice] = useState(null);
  // só o painel aberto da Triagem decide, e só o pedido que ainda espera
  const request = { id: s.id, title: s.title, type_id: s.type_id, team: s.team };
  const waits = requesting() && (r.situation === "requested" || r.situation === "waiting-information");
  const [word, tone] = SITUATION[r.situation] || SITUATION.requested;
  const texts = [[tr("Motivo do abandono"), r.reason], [tr("Pergunta em aberto"), r.situation === "waiting-information" ? r.question : ""],
    [tr("O que acontece hoje"), r.today], [tr("O que a pessoa precisa"), r.need]].filter(([, text]) => text);
  return html`<div class="detail-body" data-test="detail" data-level="request">
    <div class="badges" data-test="detail-tags"><${Tag} tone="dark" data-test="detail-level">${tr("SOLICITAÇÃO")} · ${s.id}<//>
      <${Pill} tone=${tone}>${word}<//><${TypeTag} id=${s.type_id} name=${s.type} />${s.team ? html`<${Tag} tone="dark">${s.team}<//>` : null}</div>
    <h2 class="detail-title" data-test="spec-title">${s.title}</h2>
    <p class="note">${tr("Pedida por {who} em {date}", { who: r.by, date: date(r.date) })}</p>
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    ${waits && s.writable ? html`<${RoleNote} data=${s} writes=${[["revisao/triage", tr("triar pedidos")]]} />` : null}
    ${waits && s.writable && may(s, "revisao/triage") ? html`<${TriageButtons} request=${request} onPick=${setDeciding} />` : null}
    ${deciding ? html`<${TriageDialog} action=${deciding} request=${request} onClose=${() => setDeciding("")}
      onDone=${(text) => { setDeciding(""); setNotice({ kind: "ok", text }); reload(); }} />` : null}
    <div class="detail-cards" data-test="detail-cards">
      <${Kpi} label=${tr("Pedida em")} value=${dayMonth(r.date)} text=${ago(daysSince(r.date))} />
      <${Kpi} label=${tr("Prazo desejado")} value=${r.desired ? dayMonth(r.desired) : tr("Sem prazo")} text=${r.desired ? "" : tr("quem pediu não informou")} /></div>
    ${texts.map(([title, text]) => html`<${Card} title=${title}><p class="request-text">${text}</p><//>`)}
    <${Card} data-test="detail-facts"><dl class="facts">
      <${Fact} name="requester" label=${tr("Solicitante")} value=${r.by} />
      <${Fact} name="subject" label=${tr("Assunto")} value=${s.subject || tr("Não sei")} />
      <${Fact} name="team" label=${tr("Time")} value=${s.team ? (r.situation === "abandoned" ? s.team : tr("{name} (sugerido)", { name: s.team })) : tr("A definir")} /></dl><//>
    <${RequestProgress} request=${r} /></div>`;
}

// ---- uma story -------------------------------------------------------------------------------------------------

function Story({ spec: s, resource, tick, wrote }) {
  const [tab, setTab] = useState("overview");
  const [notice, setNotice] = useState(null);
  const done = (n) => { setNotice(n); resource.reload(); wrote(); };
  const decision = useDecision(s, resource.reload, done);
  const tasks = unreadOf(s, "Tasks") ? [] : s.tasks;
  const chartCounts = [["done", tasks.filter((t) => t.checked).length], ["blocked", tasks.filter((t) => !t.checked && t.blocked).length],
    ["todo", tasks.filter((t) => !t.checked && !t.blocked).length]];
  const feature = (s.feature_titles || [])[0];
  const crumbs = trailOf(s.projects, ...(s.epic ? [{ kind: "spec", id: s.epic.id, text: s.epic.title }] : []),
    ...(feature ? [{ kind: "spec", id: feature.id, text: feature.title }] : []), { text: `${LEVEL_WORD[s.level] || tr("Spec")} ${s.id}` });
  const open = s.phase === "plans";
  const tabs = [["overview", tr("Visão geral")], ["tasks", tr("Tasks ({n})", { n: unreadOf(s, "Tasks") ? "?" : s.tasks.length })], ["team", tr("Times e esforço")],
    ["notes", tr("Notas")], ["impact", tr("Impacto")], ["document", tr("Documento")]];
  return html`<${Frame} kind="story" crumbs=${crumbs} title=${s.title} titleTest="spec-title" lead=${html`<${StoryFacts} spec=${s} />`} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${(LEVEL_WORD[s.level] || tr("Spec")).toUpperCase()} #${s.id}<//><${TypeTag} id=${s.type_id} name=${s.type} />
      <${StepPill} step=${s.waiting && s.waiting.kind === "decision" && !s.waiting.note ? "blocked" : s.lane} prefix=${tr("Etapa · ")} />
      ${s.subject ? html`<${Tag} tone="outline">${s.subject}<//>` : null}${s.team ? html`<${Tag} tone="dark">${s.team}<//>` : null}
      ${s.loose ? html`<${Pill} data-test="loose">${s.loose}<//>` : null}${s.tags.map((t) => html`<${Tag} tone="outline">${t}<//>`)}`}
    actions=${html`${decision.approvable ? readAndApprove(() => setTab("document")) : null}
      ${gantt()}
      <${Menu}>${[registerNote(s, () => setTab("notes"))]}<//>`}
    chart=${html`<${Chart} title=${tr("Tasks concluídas")} counts=${chartCounts} />`}
    cards=${html`<${Kpi} label=${tr("Idade")} value=${s.age_days === null ? "—" : tr("{n} d", { n: s.age_days })} text=${s.created || ""} />
      ${milestoneCard(nextOf(s.milestones))}
      ${waitingCard(s.waiting ? [s.waiting.reason] : [])}`}>
    <${Checking} n=${s.checking} />
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${Revoked} spec=${s} />
    ${s.writable ? html`<${RoleNote} data=${s} writes=${specWrites(s)} />` : null}
    ${decision.approval ? null : decision.card}
    ${tab === "overview" ? html`
      ${s.request ? html`<${RequestProgress} request=${s.request} />` : null}
      <${SpecFacts} data=${s} open=${open} reload=${() => { resource.reload(); wrote(); }} onNotice=${setNotice}>
        <${Fact} name="assignee" label=${tr("Responsável")} value=${s.assignee || tr("ninguém")} /><//>
      <${EffortCard} spec=${s} tick=${tick} />
      <${ProblemCard} s=${s} retry=${resource.reload} />
      <${Serves} spec=${s} />
      <${Claim} s=${s} />
      <${Numbers} s=${s} />
      <${ScheduleTies} s=${s} steps=${true} retry=${resource.reload} />
      <${Okrs} spec=${s} />
      <code class="command" data-test="view-cli">${s.cli}</code>` : null}
    ${tab === "tasks" ? html`<${Tasks} spec=${s} retry=${resource.reload} />` : null}
    ${tab === "team" ? html`<${Card}><dl class="facts"><${Fact} name="team" label=${tr("Time")} value=${s.team || tr("nenhum")} />
        <${Fact} name="claimed" label=${tr("Reservada por")} value=${s.claimed || tr("ninguém")} /></dl><//>
      <${EffortCard} spec=${s} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesTab} s=${s} tick=${tick} onDone=${done} retry=${resource.reload} />` : null}
    ${tab === "impact" ? html`<${ImpactTab} s=${s} retry=${resource.reload} />` : null}
    ${tab === "document" ? html`${decision.approval ? decision.card : null}<${DocumentTab} s=${s} retry=${resource.reload} />` : null}
    ${decision.dialogs}<//>`;
}

// ---- uma feature ou um épico -----------------------------------------------------------------------------------

// Um épico ou uma feature são duas leituras: a dos membros (`data`) e a da própria spec (`own`), com o documento, a
// decisão que ela espera e tudo o mais que uma spec tem.
function Composite({ data, resource, own, tick, wrote }) {
  const [tab, setTab] = useState("overview");
  const [closed, setClosed] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [ask, setAsk] = useState(null);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState(null);
  const e = withSteps(data);
  const epic = e.level !== "feature";
  const waves = e.groups.map((g) => ({ ...g, members: e.members.filter((m) => (m.group || 0) === g.wave) }));
  const groups = [...e.features.map((f, n) => ({ id: f.spec, kicker: tr("FEATURE {n}", { n: String(n + 1).padStart(2, "0") }), title: f.title, lane: f.lane, stories: f.stories,
    unread: f.unread, lines: (f.malformedTasks || []).length, team: f.team, dates: range(f.start, f.end), feature: f })),
    ...(e.loose_stories.length ? [{ id: "none", kicker: epic ? tr("SEM FEATURE") : tr("STORIES"), title: epic ? tr("Stories soltas do épico") : tr("Stories da feature"),
      lane: stepOf(e.loose_stories.filter((s) => !s.dropped)), stories: e.loose_stories, team: "", dates: "" }] : [])];
  const picked = e.features.find((f) => f.spec === chosen) || e.features.find((f) => f.lane !== "done" && !f.dropped) || e.features[0];
  const listed = groups.flatMap((g) => g.stories);
  const steps = Object.fromEntries([...e.features, ...listed, ...e.releases].filter((s) => s.spec).map((s) => [s.spec, s.lane]));
  const stories = listed.filter((s) => s.level !== "release" && !s.dropped);
  const features = e.features.filter((f) => !f.dropped);
  const releases = new Set([...e.releases, ...listed.filter((s) => s.level === "release")].map((s) => s.spec)).size;
  const byDue = [...listed, ...e.releases].filter((s) => !s.done).flatMap((s) => s.milestones).concat(e.milestones || []).filter((m) => m.due).sort((x, y) => x.due.localeCompare(y.due))[0];
  const doneFeatures = features.filter((f) => f.done).length;
  const lost = e.features.filter((f) => f.unread).length;
  // Uma linha que não se lê pode ser uma story: com ela, o que se conta também é um piso.
  const lines = e.malformedTasks.length + e.features.reduce((n, f) => n + (f.malformedTasks || []).length, 0);
  const partial = lost > 0 || lines > 0;
  const unread = e.unread || {};
  const goal = unread.Proposal || (!e.objective && unread.Problem);
  const outside = [unreadCount(stories) ? trn("{n} não lida", "{n} não lidas", unreadCount(stories)) : "",
    lost ? trn("fora as de {n} feature não lida", "fora as de {n} features não lidas", lost) : "", lines ? linesTold(lines) : ""].filter(Boolean).join(" · ");
  const unsure = partial || unreadCount([...stories, ...e.releases]) > 0;   // algo que pode esperar não foi lido
  const counted = doneOf(stories.filter((s) => s.done).length, stories.length, partial, unreadCount(stories) > 0);
  const barLabel = partial ? [tr("{counted} concluídas", { counted }), ...parts(stories).filter(([name, n]) => n && !["done", "unknown"].includes(name))
    .map(([name, n]) => `${floor(n, true)} ${segmentWord(name, n)}`)].join(", ") + ` · ${outside}` : "";
  const adds = e.writable && may(e, "tarefas/child-new");
  const [health, tone] = HEALTH[e.health.key];
  const level = LEVEL_WORD[e.level] || tr("Épico");
  const crumbs = trailOf(e.projects, ...(e.parent ? [{ kind: "spec", id: e.parent.id, text: e.parent.title }] : []), { text: `${level} ${e.id}` });
  const s = own.data;
  const done = () => { resource.reload(); own.reload(); wrote(); };
  const told = (n) => { setNotice(n); done(); };
  const decision = useDecision(s, own.reload, told);
  const spec = (draw) => html`<${ResourceView} resource=${own}>${draw}<//>`;
  const tabs = [["overview", tr("Visão geral")], ["stories", tr("Features e stories")], ["tasks", tr("Tasks ({n})", { n: !s || unreadOf(s, "Tasks") ? "?" : s.tasks.length })],
    ["team", tr("Times e esforço")], ["notes", tr("Notas")], ["impact", tr("Impacto")], ["document", tr("Documento")]];
  return html`<${Frame} kind=${epic ? "epic" : "feature"} crumbs=${crumbs} title=${e.title} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${level.toUpperCase()} #${e.id}${e.position ? ` · ${String(e.position).padStart(2, "0")}` : ""}<//>
      <${Pill} tone=${tone} class=${`pill tone-${tone} wrap`} data-test="epic-health" data-health=${e.health.key}>${health} · ${e.health.reason}<//>
      ${e.due ? html`<${Tag}>${tr("Prazo {date}", { date: date(e.due) })}<//>` : null}
      ${e.subject ? html`<${Tag} tone="outline">${e.subject}<//>` : null}${e.team ? html`<${Tag} tone="dark">${tr("{team} lidera", { team: e.team })}<//>` : null}
      ${e.teams.filter((x) => !x.lead).map((x) => html`<${Tag} tone="outline">${x.name}<//>`)}${e.tags.map((x) => html`<${Tag}>${x}<//>`)}
      ${s ? html`<${TypeTag} id=${s.type_id} name=${s.type} /><${StepPill} step=${s.waiting && s.waiting.kind === "decision" && !s.waiting.note ? "blocked" : s.lane} prefix=${tr("Etapa · ")} />${s.loose ? html`<${Pill} data-test="loose">${s.loose}<//>` : null}` : null}`}
    lead=${html`<p class="note">${[e.assignee ? tr("Responsável {assignee}", { assignee: e.assignee }) : "", epic ? trn("{n} feature", "{n} features", features.length) : "",
      storiesTold(stories.length, partial), releases ? releasesTold(releases, partial) : "", e.created ? tr("criado em {date}", { date: shortDate(e.created) }) : ""].filter(Boolean).join(" · ")}</p>
      ${s ? html`<${StoryFacts} spec=${s} />` : null}`}
    actions=${html`${decision.approvable ? readAndApprove(() => setTab("document")) : null}
      ${e.writable && e.command ? html`<button type="button" class=${"btn btn-small" + (decision.approvable ? "" : " primary")} data-test=${decision.approvable ? "detail-run" : "detail-main"} onClick=${() => setRunning(true)}>${tr("Executar o que está pronto")}</button>` : null}
      ${gantt()}
      <${Menu}>${[
        adds && epic ? html`<button type="button" class="btn btn-small" onClick=${() => setAsk({ kind: "feature", parent: e.id })}>${tr("Nova feature")}</button>` : null,
        adds ? html`<button type="button" class="btn btn-small" data-test="detail-new-story" onClick=${() => setAsk({ kind: "story", parent: e.id, title: e.title })}>${tr("Nova story")}</button>` : null,
        registerNote(s, () => setTab("notes"))]}<//>`}
    chart=${html`<section data-test="detail-chart"><${Kpi} label=${tr("Stories concluídas")} value=${counted} bar=${parts(stories)} barLabel=${barLabel} text=${outside} /></section>`}
    cards=${html`<${Kpi} label=${epic ? tr("Features") : tr("Stories")} value=${epic ? tr("{done} de {total}", { done: floor(doneFeatures, unreadCount(features) > 0), total: features.length }) : stories.length}
        text=${!epic ? "" : doneFeatures === features.length ? tr("todas concluídas") : ["build", "review", "design", "triage", "blocked", "unmerged"].map((step) => [step, features.filter((f) => !f.done && f.lane === step).length])
          .filter(([, n]) => n).map(([step, n]) => tr("{n} em {step}", { n, step: STEP_WORD[step].toLowerCase() })).join(" · ")} />
      <${Kpi} label=${tr("Próximo marco")} value=${byDue ? dayMonth(byDue.due) : "—"} text=${byDue ? `${byDue.name}${daysLeft(byDue.due)}${partial ? tr(" · entre as stories lidas") : ""}` : tr("nenhum marco")} />
      ${consulting() ? null : html`<${Kpi} label=${tr("Esperando você")} value=${unsure && !e.waiting.length ? "?" : trn("{n} decisão", "{n} decisões", e.waiting.length, { n: floor(e.waiting.length, unsure) })}
        waits=${e.waiting.length > 0} text=${e.waiting.length ? e.waiting.slice(0, 3).map((w) => `#${w.spec} ${w.label}`).join(", ") : unsure ? tr("não se sabe se algo espera") : tr("nada espera por você")} />`}`}>
    ${s ? html`<${Checking} n=${s.checking} />` : null}
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    ${s ? html`<${Revoked} spec=${s} />` : null}
    ${e.writable ? html`<${RoleNote} data=${e} writes=${[["tarefas/child-new", tr("criar feature ou story")], ...(s ? specWrites(s) : [])]} />` : null}
    ${decision.approval ? null : decision.card}
    ${tab === "overview" ? html`
      ${s && s.request ? html`<${RequestProgress} request=${s.request} />` : null}
      <${SpecFacts} data=${e} open=${Boolean(s) && s.phase === "plans"} reload=${done} onNotice=${setNotice}>
        <${Fact} name="assignee" label=${tr("Responsável")} value=${e.assignee || tr("ninguém")} /><//>
      ${goal || e.objective || unread.Validation || e.done_when ? html`<${Card}><div class="split">
        ${goal || e.objective ? html`<div><h3>${tr("Objetivo")}</h3>${goal ? html`<${NotRead} reason=${goal} retry=${resource.reload} />` : html`<${Markdown} text=${e.objective} level=${4} />`}</div>` : null}
        ${unread.Validation ? html`<div><h3>${tr("Pronto quando")}</h3><${NotRead} reason=${unread.Validation} retry=${resource.reload} /></div>` : null}
        ${e.done_when ? html`<div><h3>${tr("Pronto quando")}</h3>${e.criteria.length
          ? html`<ul class="ready-when">${e.criteria.map((c) => html`<li><span aria-label=${c.done ? tr("feito") : tr("em aberto")}>${c.done ? "✓" : "○"}</span>${inline(c.text)}</li>`)}</ul>`
          : html`<${Markdown} text=${e.done_when} level=${4} />`}</div>` : null}</div><//>` : null}
      ${e.waiting.length && !consulting() ? html`<${Card} title=${tr("Esperando você")}><ul class="rows">${e.waiting.map((w) => html`<li>${item("spec", w.spec, `#${w.spec} ${w.title}`)}<span class="note">${w.reason}</span></li>`)}</ul><//>` : null}
      ${e.steps.length ? html`<${Card}><${Steps} items=${e.steps} /><//>` : null}
      <${Malformed} lines=${e.malformedTasks} />
      ${e.features.filter((f) => f.malformedTasks).map((f) => html`<div data-test="feature-lines" key=${f.spec}><p class="note">${tr("Na feature #{id}:", { id: f.spec })}</p><${Malformed} lines=${f.malformedTasks} /></div>`)}
      ${spec((s) => html`<${EffortCard} spec=${s} tick=${tick} />
        <${Serves} spec=${s} />
        <${Claim} s=${s} />
        <${Numbers} s=${s} />
        <${ScheduleTies} s=${s} steps=${false} retry=${own.reload} />
        <${Okrs} spec=${s} />
        <code class="command" data-test="spec-cli">${s.cli}</code>`)}
      <code class="command" data-test="view-cli">${e.cli}</code>` : null}
    ${tab === "tasks" ? spec((s) => html`<${Tasks} spec=${s} retry=${own.reload} />`) : null}
    ${tab === "stories" ? html`<section class="card card-flush" aria-label=${tr("Features e stories")} data-test="members">
        <div class="waves-head"><span class="end"><button type="button" class="btn btn-small" onClick=${() => setClosed([])}>${tr("Expandir tudo")}</button>
          <button type="button" class="btn btn-small" onClick=${() => setClosed(groups.map((g) => g.id))}>${tr("Recolher tudo")}</button></span></div>
        ${groups.length || e.releases.length ? html`<div class="scroll-x"><div class="member-list">${groups.map((g) => html`<${Feature} key=${g.id} ...${g} retry=${resource.reload} steps=${steps}
          open=${!closed.includes(g.id)} selected=${Boolean(g.feature && picked && picked.spec === g.id)} onPick=${() => g.feature && setChosen(g.id)}
          onAdd=${adds ? () => setAsk(g.feature ? { kind: "story", parent: g.id, title: g.title } : { kind: "story", parent: e.id, title: e.title }) : null}
          onToggle=${() => setClosed(closed.includes(g.id) ? closed.filter((c) => c !== g.id) : [...closed, g.id])} />`)}
          ${e.releases.length ? html`<div class="wave" data-releases><${LevelTag} level="release" /><span class="note">${tr("não contam como story nem feature")}</span></div>
            ${e.releases.map((r) => html`<${Member} m=${r} steps=${steps} key=${r.label} />`)}` : null}</div></div>`
          : html`<p class="lane-empty">${tr("Nenhuma spec listada ainda.")}</p>`}</section>
      ${picked ? html`<${FeatureDetail} feature=${picked} retry=${resource.reload} steps=${steps} number=${e.features.indexOf(picked) + 1} />` : null}
      ${e.edges.length ? html`<${Card} title=${tr("Dependências")} note=${e.critical_path.length ? tr("caminho crítico {list}", { list: e.critical_path.join(" → ") }) : ""}>
        <${EpicGraph} epic=${{ ...e, groups: waves }} /><//>` : null}` : null}
    ${tab === "team" ? html`<${Teams} teams=${e.teams} partial=${partial} />
      <${EffortTotals} path=${read("effort-epic", { id: e.id })} tick=${tick} />` : null}
    ${tab === "notes" ? spec((s) => html`<${NotesTab} s=${s} tick=${tick} onDone=${told} retry=${own.reload} />`) : null}
    ${tab === "impact" ? spec((s) => html`<${ImpactTab} s=${s} retry=${own.reload} />`) : null}
    ${tab === "document" ? spec((s) => html`${decision.approval ? decision.card : null}
      <${ProblemCard} s=${s} retry=${own.reload} />
      <${DocumentTab} s=${s} retry=${own.reload} />`) : null}
    ${decision.dialogs}
    ${ask ? html`<${NewChild} ask=${ask} epic=${e} onClose=${() => setAsk(null)} onDone=${(n) => { setNotice(n); done(); }} />` : null}
    ${running ? html`<${Run} command=${e.command} onClose=${() => setRunning(false)} />` : null}<//>`;
}

export function CompositeDetail({ id, tick, wrote = () => {} }) {
  const res = useResource(read("epic", { id }), tick);
  const own = useResource(read("spec", { id }), tick);
  return html`<${ResourceView} resource=${res}>${(d) => html`<${Composite} data=${d} resource=${res} own=${own} tick=${tick} wrote=${wrote} />`}<//>`;
}

export function SpecDetail({ id, tick, wrote = () => {} }) {
  const res = useResource(read("spec", { id }), tick);
  return html`<${ResourceView} resource=${res}>${(s) => (s.request && s.request.situation !== "accepted"
    ? html`<${Requested} spec=${s} reload=${() => { res.reload(); wrote(); }} />`
    : s.level === "epic" || s.level === "feature" ? html`<${CompositeDetail} id=${id} tick=${tick} wrote=${wrote} />`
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

function ImpedingSpecs({ list }) {
  if (!list.length) return null;
  return html`<ul class="rows">${list.map((i) => html`<li key=${i.spec}><span class="grow">${item("spec", i.spec, i.title || "#" + i.spec)}
    <span class="sub">${i.why === "blocked" ? tr("bloqueada") : tr("outra spec espera por ela")}${i.waiting.length ? tr(", esperada por {list}", { list: i.waiting.map((w) => "#" + w).join(", ") }) : ""}</span></span></li>`)}</ul>`;
}

// O que está parado (stories bloqueadas e etapas humanas em aberto) e, à parte, a ordem entre specs.
function Impediments({ list, steps = [] }) {
  const blocked = list.filter((i) => i.why === "blocked");
  const order = list.filter((i) => i.why !== "blocked");
  const open = steps.filter((s) => s.state === "open" || s.state === "proposed");
  const closed = steps.filter((s) => !open.includes(s));
  return html`<${Card} title=${tr("Bloqueado")} data-test="impediments">
      <${ImpedingSpecs} list=${blocked} /><${Steps} items=${open} />
      ${blocked.length || open.length ? null : html`<p class="muted">${tr("Nada bloqueado neste marco.")}</p>`}<//>
    <${Card} title=${tr("Ordem entre specs")} data-test="order">
      <${ImpedingSpecs} list=${order} />
      ${order.length ? null : html`<p class="muted">${tr("Nenhuma story espera por outra neste marco.")}</p>`}<//>
    ${closed.length ? html`<${Card} data-test="closed-steps"><${Steps} items=${closed} /><//>` : null}`;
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
      <span class="sub">${[dayMonth(r.day), r.who ? (r.agent ? tr("por {who} (agente)", { who: r.who }) : tr("por {who}", { who: r.who })) : ""].filter(Boolean).join(" · ")}</span>
      ${r.why ? html`<span class="sub">${r.why}</span>` : null}</span></li>`)}</ul>` : html`<p class="muted">${tr("Nenhuma mudança registrada.")}</p>`}<//>`;
}

function Milestone({ data, resource, tick, wrote }) {
  const m = data.selected;
  const [tab, setTab] = useState("overview");
  const [asking, setAsking] = useState("");
  const [on, setOn] = useState(null);     // o marco que o diálogo mostrava ao abrir
  const rows = m.rows.map((r) => ({ ...r, sub: [r.who, r.why].filter(Boolean).join(" · ") }));
  const waits = rows.filter((r) => r.waits).map((r) => `#${r.id}`);
  const rights = (name) => !requesting() && data.writable && may(data, "portfolio/" + name);
  const save = (name) => async (values) => {
    try { await postPortfolio(name, values); } finally { resource.reload(); wrote(); }
  };
  const tabs = [["overview", tr("Visão geral")], ["stories", tr("Stories")], ["team", tr("Times e esforço")], ["notes", tr("Notas")]];
  return html`<${Frame} kind="milestone" crumbs=${trailOf(m.projects, { text: tr("Marco {name}", { name: m.name }) })} title=${m.name} tabs=${tabs} tab=${tab} onTab=${setTab}
    tags=${html`<${Tag} tone="dark" data-test="detail-level">${tr("MARCO")} ${m.id}<//>
      ${m.situation ? html`<${Pill} tone=${m.situation.tone}>${m.situation.word}<//>` : null}
      <${Tag}>${tr("Data {date}", { date: date(m.due) })}<//>`}
    actions=${html`${data.writable && m.command ? html`<button type="button" class="btn btn-small primary" data-test="detail-main" onClick=${() => setAsking("run")}>${tr("Executar o que está pronto")}</button>` : null}
      ${gantt()}
      <${Menu}>${[rights("milestone-link") ? html`<button type="button" class="btn btn-small" onClick=${() => { setOn(m); setAsking("link"); }}>${tr("Ligar uma spec")}</button>` : null]}<//>`}
    chart=${html`<${Chart} title=${tr("Stories concluídas")} counts=${counted(rows.map((r) => r.step))} />`}
    cards=${html`<${Kpi} label=${tr("Data")} value=${m.due ? dayMonth(m.due) : "—"} text=${m.due && daysTo(m.due) > 0 ? trn("falta {n} dia", "faltam {n} dias", daysTo(m.due)) : ""} />
      <${Kpi} label=${tr("Falta")} value=${m.totals.remaining} text=${trn("de {n} story", "de {n} stories", m.totals.total)} />
      ${waitingCard(waits)}`}>
    <${Checking} n=${data.checking} />
    ${data.writable ? html`<${RoleNote} data=${data} writes=${[["portfolio/milestone-date", tr("mudar a data")], ["portfolio/milestone-owner", tr("trocar o dono")], ["portfolio/milestone-link", tr("ligar spec")]]} />` : null}
    ${tab === "overview" ? html`
      <${Card} data-test="detail-facts"><dl class="facts">
        <${Fact} name="due" label=${tr("Data")} value=${m.due ? date(m.due) : tr("sem data")}
          action=${rights("milestone-date") ? html`<button type="button" class="btn btn-small" data-test="change-due" onClick=${() => { setOn(m); setAsking("date"); }}>${m.due ? tr("Trocar") : tr("Definir")}</button>` : null} />
        <${Fact} name="project" label=${tr("Projeto")} value=${itemList("project", m.projects, tr("nenhum"))} />
        <${Fact} name="owner" label=${tr("Dono")} value=${m.owner || tr("ninguém")}
          action=${rights("milestone-owner") && (data.people?.length || m.owner_id) ? change(m.owner_id, "owner", () => { setOn(m); setAsking("owner"); }) : null} /></dl>
        ${m.motive ? html`<p>${inline(m.motive)}</p>` : null}${m.forecast?.date ? html`<p class="note" data-test="forecast">${tr("Previsão: {date}, com 85% de confiança.", { date: date(m.forecast.date) })}${m.forecast.chance !== null && m.due ? tr(" Chance de cumprir {date}: {n}%.", { date: dayMonth(m.due), n: m.forecast.chance }) : ""}${tr(" Supõe que o time puxa as specs na ordem do ranking.")}</p>` : null}${m.forecast_off ? html`<p class="note">${m.forecast_off}</p>` : null}<//>
      ${m.text ? html`<${Card}><${Markdown} text=${m.text} level=${4} /><//>` : null}
      <${Card} title=${tr("Pronto quando")}>${m.done_when.length ? html`<ul class="rows">${m.done_when.map((r) => html`<li>
          <span aria-label=${r.done ? tr("feito") : tr("em aberto")}>${r.done ? "✓" : "○"}</span><span class="grow">${inline(r.text)}</span></li>`)}</ul>`
        : html`<p class="muted">${tr("Ainda não foi escrito.")}</p>`}<//>
      <${Impediments} list=${m.impediments} steps=${m.steps} />
      <${Shared} list=${m.shared} />
      <${MilestoneHistory} rows=${m.history} />
      <code class="command" data-test="view-cli">${data.cli}</code>` : null}
    ${tab === "stories" ? html`<${Card}><${StoryRows} rows=${rows} label=${tr("Stories do marco")} /><//>` : null}
    ${tab === "team" ? html`<${EffortTotals} path=${`${PORTFOLIO}/effort-milestone?id=${encodeURIComponent(m.id)}`} tick=${tick} />` : null}
    ${tab === "notes" ? html`<${NotesCard} kind="milestone" id=${m.id} tick=${tick} />` : null}
    ${asking === "date" ? html`<${FormDialog} title=${tr("Mudar a data de {name}", { name: on.name })} action=${tr("Mudar data")} onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-date")({ milestone: on.id, was: on.due || "", ...v })} fields=${[{ name: "due", label: tr("Nova data"), type: "date", value: on.due || "" },
        { name: "why", label: tr("Motivo da mudança") }]} note=${tr("As stories compartilhadas passam a valer pelo marco mais próximo.")} />` : null}
    ${asking === "owner" ? html`<${FormDialog} title=${tr("Dono de {name}", { name: on.name })} action=${tr("Trocar")} onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-owner")({ milestone: on.id, owner: v.owner || "", was: on.owner_id || "" })}
      fields=${[{ name: "owner", label: tr("Dono"), value: on.owner_id || "", optional: true, options: (data.people || []).map((p) => [p.id, p.name]) }]} />` : null}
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
  const can = (name) => !requesting() && data.writable && may(data, "portfolio/" + name);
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
  return html`${requesting() ? html`<${RequestCard} />` : null}<${Level} id=${target.id} tick=${tick} wrote=${wrote} key=${target.kind + ":" + target.id} />`;
}
