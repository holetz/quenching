// As vistas de uma spec e de Esperando.
import {
  itemHref, told, floor, madeNotice, html, useState, useResource, ResourceView, NotRead, Page, Card, Pill, Tag, TypeTag, StepPill, Dialog,
  LEVEL_WORD, ago, dayMonth, longDate, daysSince, NotesCard, minutesText, may, RoleNote, Checking, SpecProjects,
  Markdown, inline, safeHref, tr, trn, read, write, viewHref, Notice, toNotice, Confirm, NoteForm, NoteCard,
  approveText, TAB_SECTIONS, OVERVIEW, FIRST_TASKS, FIRST_FINDINGS, unreadOf, unreadNotes, Sections,
  unwrittenLine, Tasks, Links, OpenFindings, Findings, Steps, LinkForm, Okrs, EffortCard, History, noteWrite,
  specWrites, Revoked, Decision, Trail, TabBar, Feature,
} from "/static/js/kit.js";

export { read, write, viewHref, Notice, toNotice, madeNotice, floor, told, Confirm, Dialog, LEVEL_WORD };

// Os marcos que a spec atende (por que, e a situação de cada um), de quem depende e quem espera por ela.
function Marcos({ spec, onLink, onProjects, retry }) {
  const free = spec.all_milestones.filter((m) => !spec.milestones.some((s) => s.id === m.id));
  return html`<${Card} class="card" data-test="spec-marcos">
    <header class="card-head"><h2>${tr("Marcos e dependências")}</h2>
      <span class="page-actions">
        ${spec.writable && may(spec, "tarefas/milestone-link") && spec.phase === "plans" && free.length ? html`<button type="button" class="btn btn-small" onClick=${onLink}>${tr("Ligar a um marco")}</button>` : null}
        ${spec.writable && may(spec, "tarefas/project-link") ? html`<button type="button" class="btn btn-small" data-test="spec-projects-open" onClick=${onProjects}>${tr("Projetos")}</button>` : null}</span></header>
    ${spec.milestones.length ? html`<div class="spec-marcos">${spec.milestones.map((m) => html`<div class="spec-marco" key=${m.id}>
      <span class="marco-head"><strong>${m.name}</strong><strong class="num">${dayMonth(m.due)}</strong></span>
      <span class="muted">${m.why}</span>
      ${m.situation ? html`<span class=${"tone-text tone-" + m.situation.tone}>${m.situation.word.toLowerCase()}${m.forecast && m.forecast.chance !== null ? tr(" · {chance}% de chance na data", { chance: m.forecast.chance }) : ""}</span>` : null}
      ${m.forecast_off ? html`<span class="muted" data-test="forecast-off">${m.forecast_off}</span>` : null}</div>`)}</div>`
      : html`<p class="note">${tr("Não atende a nenhum marco.")}</p>`}
    <${Steps} items=${spec.steps} />
    ${spec.schedule_unread ? html`<${NotRead} reason=${spec.schedule_unread} retry=${retry} />` : null}
    <div class="split">${[[tr("Depende de"), spec.depends_on, tr("Não depende de outra spec.")],
      [tr("Quem espera por esta"), spec.dependents, tr("Nenhuma spec espera por esta.")]].map(([title, items, none]) =>
      (items.length || !spec.schedule_unread ? html`<${Links} title=${title} items=${items} none=${none} />` : null))}</div><//>`;
}

function Overview({ spec, onDone, onStale, open, onLink, onProjects, tick }) {
  const body = (heading) => (spec.sections.find((s) => s.heading === heading) || {}).body;
  const text = (heading) => (unreadOf(spec, heading) ? html`<${NotRead} reason=${unreadOf(spec, heading)} retry=${onStale} />`
    : body(heading) ? html`<${Markdown} text=${body(heading)} level=${3} />` : null);
  const claim = spec.claimed;
  return html`<div class="columns-2">
    <div class="wide stack">
      <${Card} title=${tr("Problema e resultado esperado")}>
        ${text("Problem") || html`<p class="muted">${tr("O problema ainda não foi escrito.")}</p>`}
        ${text("Proposal") ? html`<h3 class="sub-head">${tr("Resultado esperado")}</h3>${text("Proposal")}` : null}
        ${text("Validation") ? html`<h3 class="sub-head">${tr("Critérios de aceite")}</h3>${text("Validation")}` : null}<//>
      <${Marcos} spec=${spec} onLink=${onLink} onProjects=${onProjects} retry=${onStale} />
      <${Okrs} spec=${spec} />
      <${Tasks} spec=${spec} limit=${FIRST_TASKS} more=${() => open("tasks")} retry=${onStale} />
      <${NotesCard} kind="spec" id=${spec.id} tick=${tick} />
    </div>
    <aside class="narrow stack">
      <${EffortCard} spec=${spec} tick=${tick} />
      ${claim ? html`<${Card} title=${tr("Sessão do agente")} note=${html`<${Pill} tone="accent">${tr("Ativa")}<//>`}><p data-test="claimed">${tr("Reservada por {who}.", { who: html`<strong>${claim}</strong>` })}</p><//>` : null}
      <${Card} title=${tr("Decisões e descobertas")} data-test="findings"><${Findings} spec=${spec} limit=${FIRST_FINDINGS} retry=${onStale} />
        <${OpenFindings} findings=${spec.findings} spec=${spec.id} />
        ${spec.decisions.length + spec.discoveries.length > FIRST_FINDINGS ? html`<p class="sub-head"><button type="button" class="link-btn" onClick=${() => open("decisions")}>${tr("Ver todas")}</button></p>` : null}<//>
      <${Card}><div class="numbers">
        <div><span>${tr("Idade")}</span><strong>${spec.age_days === null ? "—" : tr("{n} d", { n: spec.age_days })}</strong></div>
        <div><span>${tr("Tasks")}</span><strong>${unreadOf(spec, "Tasks") ? "—" : `${spec.tasks.filter((t) => t.checked).length}/${spec.tasks.length}`}</strong></div>
        <div><span>${tr("Decisões")}</span><strong>${unreadNotes(spec) ? "—" : spec.decisions.length}</strong></div>
        ${spec.commits ? html`<div><span>${tr("Commits")}</span><strong>${spec.commits}</strong></div>` : null}
        <div><span>${tr("Complexidade")}</span><strong>${spec.complexity || "—"}</strong></div></div><//>
      ${spec.writable && may(spec, "tarefas/note") ? html`<${NoteCard} spec=${spec} onDone=${onDone} onStale=${onStale} />` : null}
      ${spec.revoke_command ? html`<div data-test="revoke-how"><p class="muted">${tr("Para revogar a aprovação antes da construção:")}</p><code class="command">${spec.revoke_command}</code></div>` : null}
      <code class="command" data-test="view-cli">${spec.cli}</code>
    </aside></div>`;
}

export function SpecView({ id, tick }) {
  const [notice, setNotice] = useState(null);
  const [asking, setAsking] = useState("");
  const [shown, setShown] = useState(null);   // a versão do que a pessoa tinha na tela ao clicar em "Aprovar"
  const [wait, setWait] = useState(null);     // o que a spec esperava ao abrir a nota: uma releitura não muda a que ela responde
  const [tab, setTab] = useState("overview");
  const spec = useResource(read("spec", { id }), tick);
  const done = (n) => { setNotice(n); setAsking(""); spec.reload(); };
  const s = spec.data;
  const crumbs = [{ text: tr("Specs") }, s && s.epic ? { text: tr("Portfólio"), href: "#/portfolio" } : { text: tr("Board"), href: viewHref("board") },
    ...(s && s.epic ? [{ text: s.epic.title, href: viewHref("epic:" + s.epic.id) }] : []),
    ...((s && s.feature_titles) || []).slice(0, 1).map((f) => ({ text: f.title, href: viewHref("spec:" + f.id) })),
    { text: `${(s && LEVEL_WORD[s.level]) || tr("Spec")} ${id}` }];
  const approve = async () => {
    try { await write("approve", { spec: id, version: shown }); done({ kind: "ok", text: tr("#{id} aprovada.", { id }) }); } catch (e) { done(toNotice(e)); }
  };
  return html`<div class="page" data-test="spec-view"><${Page} crumbs=${crumbs}>
    <${ResourceView} resource=${spec}>${() => {
      const named = [...OVERVIEW, ...Object.values(TAB_SECTIONS).flat()];
      const of = (key) => s.sections.filter((x) => (key === "design" ? !named.includes(x.heading) : TAB_SECTIONS[key].includes(x.heading)));
      const tabs = [["overview", tr("Visão geral")], ["tasks", tr("Tasks ({n})", { n: unreadOf(s, "Tasks") ? "?" : s.tasks.length })], ["impact", tr("Impacto")], ["design", tr("Desenho")],
        ["decisions", tr("Decisões ({n})", { n: unreadNotes(s) ? "?" : s.decisions.length + s.discoveries.length })], ["proof", tr("Evidências")], ["history", tr("Histórico")]];
      return html`
      <${Card} class="card spec-head">
        <div class="badges"><${Tag} tone="dark" data-test="spec-level">${(LEVEL_WORD[s.level] || tr("Spec")).toUpperCase()}<//><${TypeTag} id=${s.type_id} name=${s.type} />${s.tags.map((t) => html`<${Tag} tone="outline">${t}<//>`)}<code class="muted">${s.id}</code>
          <${StepPill} step=${s.waiting && s.waiting.kind === "decision" && !s.waiting.note ? "blocked" : s.lane} prefix=${tr("Etapa · ")} />
          ${s.epic ? html`<${Pill} class="pill tone-neutral wrap">${tr("Épico · {title}", { title: s.epic.title })}<//>` : null}
          ${(s.feature_titles || []).map((f) => html`<${Pill} class="pill tone-neutral wrap">${tr("Feature · {title}", { title: f.title })}<//>`)}
          ${s.loose ? html`<${Pill} data-test="loose">${s.loose}<//>` : null}
          ${s.rank ? html`<${Pill}>${tr("Prioridade {rank} de {open}", { rank: s.rank, open: s.open })}<//>` : null}</div>
        <h1 data-test="spec-title">${s.title}</h1>
        <div class="spec-facts">
          ${s.team ? html`<span>${tr("Time {name}", { name: html`<strong>${s.team}</strong>` })}</span>` : null}
          <span>${tr("Responsável {name}", { name: html`<strong>${s.assignee || tr("ninguém")}</strong>` })}</span>
          ${s.links.branch ? html`<span>${tr("Ramo {name}", { name: html`<code data-test="branch">${s.links.branch}</code>` })}</span>` : null}
          ${s.links.pr ? html`<span>${"PR "}<a href=${safeHref(s.links.pr)} target="_blank" rel="noopener noreferrer" data-test="pr-link">#${s.links.pr_number || tr("aberto")}</a></span>` : null}
          <span>${tr("Criada {age}", { age: ago(s.age_days) })}</span>
          ${s.planned || s.schedule_unread ? html`<span data-test="planned">${tr("Previsão {date}", { date: html`<strong>${s.planned ? longDate(new Date(s.planned + "T12:00:00")) : "—"}</strong>` })}</span>` : null}
          ${s.due ? html`<span data-test="due">${tr("Prazo que vale {date}", { date: html`<strong>${longDate(new Date(s.due + "T12:00:00"))}</strong>` })}${s.due_via === "milestone" ? tr(", do marco mais próximo") : ""}</span>` : null}
          ${unwrittenLine(s) ? html`<span data-test="unwritten">${unwrittenLine(s)}</span>` : null}
        </div>
        <${Trail} steps=${s.trail} /><//>
      <${Checking} n=${s.checking} />
      <${Revoked} spec=${s} />
      <${Decision} spec=${s} onApprove=${() => { setShown(s.version); setAsking("approve"); }} onNote=${() => { setWait(s.waiting); setAsking("note"); }} />
      ${s.writable ? html`<${RoleNote} data=${s} writes=${specWrites(s)} />` : null}
      <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
      <${TabBar} tabs=${tabs} current=${tab} onPick=${setTab} />
      <div class="stack" role="tabpanel" id="tab-panel" aria-labelledby=${"tab-" + tab}>
        ${tab === "overview" ? html`<${Overview} spec=${s} onDone=${done} onStale=${spec.reload} open=${setTab} onLink=${() => setAsking("link")} onProjects=${() => setAsking("projects")} tick=${tick} />` : null}
        ${tab === "tasks" ? html`<${Tasks} spec=${s} retry=${spec.reload} />` : null}
        ${tab === "impact" ? html`<${Sections} spec=${s} retry=${spec.reload} sections=${of("impact")} empty=${tr("O impacto ainda não foi escrito.")} />` : null}
        ${tab === "design" ? html`<${Sections} spec=${s} retry=${spec.reload} sections=${of("design")} empty=${tr("O desenho ainda não foi escrito.")} />` : null}
        ${tab === "decisions" ? html`<${Card} title=${tr("Decisões e descobertas")}><${Findings} spec=${s} retry=${spec.reload} /><${OpenFindings} findings=${s.findings} spec=${s.id} /><//>` : null}
        ${tab === "proof" ? html`<${Sections} spec=${s} retry=${spec.reload} sections=${of("proof")} empty=${tr("Nenhuma evidência registrada ainda.")} />` : null}
        ${tab === "history" ? html`<${History} records=${s.records} />` : null}
      </div>
      ${asking === "link" ? html`<${LinkForm} spec=${s} onDone=${done} onClose=${() => setAsking("")} />` : null}
      ${asking === "projects" ? html`<${SpecProjects} specs=${[s.id]} onClose=${() => setAsking("")} onDone=${spec.reload} />` : null}
      ${asking === "approve" ? html`<${Confirm} text=${approveText(s.id, s.title)} action=${tr("Aprovar")} onClose=${() => setAsking("")} onConfirm=${approve} />` : null}
      ${asking === "note" ? html`<${Dialog} title=${wait.kind === "approval" ? tr("Pedir mudança") : tr("Registrar a decisão")} onClose=${() => setAsking("")} test="ask-note">
        ${s.waiting && s.waiting.kind === wait.kind && s.waiting.note === wait.note ? null
          : html`<p class="note" data-test="note-moved">${tr("O que esta spec espera mudou enquanto você escrevia: confira antes de registrar.")}</p>`}
        <${NoteForm} spec=${s.id} wait=${wait} action=${tr("Registrar")} onDone=${done} onStale=${spec.reload} label=${wait.kind === "approval" ? tr("O que precisa mudar antes de aprovar") : tr("O que foi decidido")}
          prefix=${wait.kind === "approval" ? tr("mudança pedida: ") : "decision: "} /><//>` : null}`;
    }}<//><//></div>`;
}

// ---- Esperando -------------------------------------------------------------------------------------------------

// A atenção de um grupo: os minutos registrados das specs listadas, cada spec uma vez; sem nenhum, "sem base".
const askedText = (g) => [trn("{n} spec", "{n} specs", g.specs), tr("atenção registrada: {time}", { time: minutesText(g.minutes) }),
  g.noBasis ? tr("sem base em {n}", { n: g.noBasis }) : ""].filter(Boolean).join(" · ");

// Os grupos da fila com a linha que tem uma nota aberta: ela fica onde estava quando o item sai da fila (resolvido em outro
// lugar) ou passa a outra pessoa, para a releitura não levar o texto.
function withNoted(groups, noting) {
  if (!noting) return groups;
  const { person, name, id, at } = noting;
  const own = groups.find((g) => (g.person || "-") === person);
  if (!own) return [...groups, { person: person === "-" ? "" : person, name, ids: [id], kept: true }];
  return own.ids.includes(id) ? groups : groups.map((g) => (g === own ? { ...g, ids: [...g.ids.slice(0, at), id, ...g.ids.slice(at)] } : g));
}

export function DecideView({ tick }) {
  const [notice, setNotice] = useState(null);
  const [noting, setNoting] = useState(null);   // a nota aberta: o item, e a pessoa e o lugar da linha dele
  const decide = useResource(read("decide"), tick);
  const done = (n) => { setNotice(n); setNoting(null); decide.reload(); };
  // Um item que espera duas pessoas aparece nas duas: a nota aberta é a daquele grupo.
  const row = (d, item, group) => {
    const open = Boolean(noting && noting.id === item.id && noting.person === (group.person || "-"));
    const notable = d.writable && item.actions.includes("note") && may(d, noteWrite(item));
    const readable = item.kind === "approval" && !item.gone;   // só a tela da spec, que mostra o texto, aprova
    return html`<li data-spec=${item.spec} data-kind=${item.kind} key=${item.id}>
      <${Tag} tone=${item.kind === "approval" ? "accent" : item.kind === "step" ? "neutral" : "critical"}>${item.kind === "approval" ? tr("Aprovar") : item.kind === "step" ? tr("Etapa humana") : tr("Decidir")}<//>
      <div class="queue-text"><a href=${itemHref(item.href)}>${item.title}</a><span class="note" data-test=${item.gone ? "decide-gone" : undefined}>${item.where} · ${item.gone ? tr("saiu da fila enquanto você escrevia") : item.reason}</span></div>
      ${item.spec ? html`<span class="note" data-test="minutes">${tr("atenção: {minutes}", { minutes: minutesText(item.minutes) })}</span>` : null}
      <span class="note">${ago(daysSince(item.since))}</span>
      ${notable || readable ? html`<span class="page-actions">
        ${notable ? html`<button type="button" class="btn btn-small" data-test="decide-note" aria-expanded=${open} onClick=${() => setNoting(open ? null : { id: item.id, item, at: group.ids.indexOf(item.id), person: group.person || "-", name: group.name })}>${item.note ? tr("Nota") : tr("Anotar")}</button>` : null}
        ${readable ? html`<a class="btn btn-small btn-accent" data-test="decide-read" href=${itemHref(item.href)}>${tr("Ler e aprovar")}</a>` : null}</span>` : null}
      ${open ? html`<div class="queue-note"><${NoteForm} spec=${item.spec} wait=${item} onDone=${done} onStale=${decide.reload} /></div>` : null}
    </li>`;
  };
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Board"), href: viewHref("board") }, { text: tr("Esperando") }]} title=${tr("Esperando")}
      lead=${tr("O que espera por uma pessoa: specs prontas sem aprovação, bloqueadas, perguntas sem resposta e etapas humanas em aberto, com os minutos de atenção registrados.")}>
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${ResourceView} resource=${decide} isEmpty=${(d) => !d.items.length && !noting} empty=${tr("Nada espera uma decisão.")}>${(d) => {
      const byId = Object.fromEntries(d.items.map((item) => [item.id, item]));
      const item = (id) => byId[id] || { ...noting.item, gone: true };
      const all = { ...d.groups[0], person: "", name: tr("Tudo o que espera"), ids: d.items.map((i) => i.id), kept: !d.groups.length };
      const groups = withNoted(d.people ? d.groups : [all], noting);
      const asks = [...(d.items.some((i) => i.kind === "approval") ? [["tarefas/approve", tr("aprovar")]] : []),
        ...d.items.filter((i) => i.actions.includes("note")).map((i) => [noteWrite(i), i.note ? tr("responder notas") : tr("registrar nota")])];
      return html`${d.writable ? html`<${RoleNote} data=${d} writes=${asks} />` : null}${d.approve_how && may(d, "tarefas/approve") && d.items.some((i) => i.kind === "approval") ? html`<div class="notice" data-test="approve-how"><p>${inline(d.approve_how)}</p></div>` : null}${groups.map((g) => html`<${Card} flush title=${g.name} note=${g.kept ? "" : askedText(g)} key=${g.person || "-"} data-test="decide-view" data-person=${d.people ? g.person || "" : undefined}>
          <ul class="queue">${g.ids.map((id) => row(d, item(id), g))}</ul><//>`)}`;
    }}<//><//>`;
}
