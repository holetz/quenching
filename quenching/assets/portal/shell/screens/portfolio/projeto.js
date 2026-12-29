// A tela "Projeto": os épicos, marcos e specs de um projeto numa linha do tempo construída sobre os marcos. Cada marco é
// um losango na sua data, com as specs que faltam abaixo; só uma spec com data ganha barra; as sem marco ficam num grupo
// à parte. O endereço é "#/portfolio/projeto/<id>". As contagens são as do `cq specs projects` e `milestones`.
import {
  detailHref, html, useState, useEffect, useRef, useResource, ResourceView, Page, Card, Kpi, Select, Pill, Progress, dayMonth, EffortTotals,
  NotesCard, may, RoleNote, Checking, Loading, tr, trn,
  ProjectForm, LinkDialog, RemoveDialog, linkWords, projectLabel, projectHref, STATE_WORD, NEW_PROJECT, CaptureDialog,
} from "/static/js/kit.js";
import { BASE, write, specHref, MilestoneDialog } from "/static/screens/portfolio/common.js";
import { scale, Frame, GroupRow, SpecRow, StepGroup, Legend, drawnIn, STATE } from "/static/screens/portfolio/gantt.js";

const span = (items) => {
  const dated = items.filter((i) => i.start);
  return dated.length ? { start: dated.map((i) => i.start).sort()[0], end: dated.map((i) => i.end).sort().pop() } : null;
};
const barOf = (items, share) => {
  const range = span(items);
  return range && { ...range, share };
};
const rowOf = (item) => ({ item, say: true, sub: [item.type, STATE[item.state], item.person].filter(Boolean).join(" · ") });

// Os grupos da linha do tempo: um por marco, as specs sem marco e os épicos com as features.
function groupsOf(p) {
  const groups = p.milestones.map((m) => ({
    key: "m-" + m.id, date: dayMonth(m.due) || tr("sem data"), title: m.name, due: m.due, href: detailHref("milestone", m.id),
    tone: m.situation && m.situation.tone, shut: Boolean(m.delivered),
    sub: [m.totals.remaining ? trn("faltam {left} de {n} story", "faltam {left} de {n} stories", m.totals.total, { left: m.totals.remaining }) : trn("entregue · {n} story", "entregue · {n} stories", m.totals.total),
      m.situation && m.totals.remaining ? m.situation.word.toLowerCase() : "", m.outside ? tr("{outside} fora deste projeto", { outside: m.outside }) : ""].filter(Boolean).join(" · "),
    bar: barOf(m.specs, m.totals.total ? m.totals.done / m.totals.total : 0),
    rows: m.specs.map(rowOf),
  }));
  if (p.loose.length) {
    groups.push({ key: "loose", title: tr("Sem marco"), sub: trn("{n} story em aberto", "{n} stories em aberto", p.loose.length),
      bar: barOf(p.loose, 0), rows: p.loose.map(rowOf) });
  }
  if (p.composites.length) {
    groups.push({ key: "composites", title: tr("Épicos e features"), sub: trn("{n} item", "{n} itens", p.composites.length), bar: barOf(p.composites, 0),
      rows: p.composites.map((c) => ({ item: { ...c, tasks: c.progress }, say: true,
        sub: [c.level === "epic" ? tr("Épico") : tr("Feature"), trn("{done} de {total} concluída", "{done} de {total} concluídas", c.progress.total, { done: c.progress.done, total: c.progress.total })].join(" · ") })) });
  }
  return groups;
}

function Timeline({ project, today }) {
  const [toggled, setToggled] = useState([]);
  const groups = groupsOf(project);
  const specs = groups.flatMap((g) => g.rows.map((r) => r.item));
  const dates = [...specs.flatMap((i) => (i.start ? [i.start, i.end] : [])), ...project.milestones.map((m) => m.due).filter(Boolean),
    ...project.steps.map((s) => s.day).filter(Boolean)];
  const axis = scale(dates, today, "week");
  if (!groups.length && !project.steps.length) return html`<${Card}><p data-test="project-empty">${tr("Este projeto não tem marco, etapa nem spec em aberto.")}</p><//>`;
  const open = (g) => Boolean(g.shut) === toggled.includes(g.key);
  const flip = (key) => setToggled(toggled.includes(key) ? toggled.filter((k) => k !== key) : [...toggled, key]);
  return html`<section class="card card-flush gantt-project" aria-label=${tr("Linha do tempo do projeto")}>
    <${Frame} data=${{ today, zoom: "week" }} axis=${axis} head=${tr("Marco e specs")} sub=${trn("{n} marco", "{n} marcos", project.milestones.length)}>
      <${StepGroup} steps=${project.steps} axis=${axis} open=${open({ key: "steps" })} onToggle=${() => flip("steps")} />
      ${groups.map((g) => {
        const shown = open(g);
        return html`<${GroupRow} key=${g.key} group=${g} axis=${axis} open=${shown}
            onToggle=${() => flip(g.key)} />
          ${shown ? g.rows.map((r) => html`<${SpecRow} key=${g.key + "/" + r.item.id} row=${r} axis=${axis} zoom="week" />`) : null}`;
      })}<//>
    <${Legend} group=${tr("Marco")} marks=${drawnIn(groups, axis, { open, steps: project.steps })} /></section>`;
}

const TONE = { active: "accent", paused: "attention", done: "ok" };

const STATE_BUTTONS = ["pause", "conclude", "reactivate"].map((name) => `[data-test="project-${name}"]`).join(", ");

// A mudança de estado troca os botões do cartão, e o que tinha o foco sai da tela: o foco vai para o botão de estado
// que ficou. Um foco que já está em outro lugar não é tomado.
function refocusState(page = globalThis.document) {
  const held = page.activeElement;
  if (held && held !== page.body && held.isConnected !== false) return;
  const next = page.querySelector(STATE_BUTTONS);
  if (next) next.focus();
}

// Todos os projetos, os ativos primeiro, com o avanço e o que falta. É lido à parte, depois que a tela desenhou.
function Projects({ current, tick }) {
  const res = useResource(`${BASE}/projects`, tick);
  return html`<section class="card card-flush" aria-label=${tr("Todos os projetos")} data-test="project-list">
    <header class="card-head start"><h2>${tr("Todos os projetos")}</h2></header>
    <${ResourceView} resource=${res}>${(d) => html`<div class="scroll-x"><table class="table project-table"><thead><tr><th>${tr("Projeto")}</th>
        <th>${tr("Estado")}</th><th>${tr("Dono")}</th><th>${tr("Progresso")}</th><th>${tr("Falta")}</th></tr></thead>
      <tbody>${d.projects.map((p) => html`<tr key=${p.id} data-project=${p.id} aria-current=${p.id === current ? "true" : undefined}>
        <td><a href=${projectHref(p.id) + "?d=project:" + encodeURIComponent(p.id)}>${p.name}</a></td>
        <td><${Pill} tone=${TONE[p.state] || "neutral"}>${STATE_WORD[p.state] || p.state}<//></td><td>${p.owner || "—"}</td>
        <td class="project-progress">${p.totals.total ? html`<${Progress} done=${p.totals.done} total=${p.totals.total} tone="done" />` : html`<span class="muted">${tr("sem specs")}</span>`}</td>
        <td>${p.totals.remaining ? trn("{n} story", "{n} stories", p.totals.remaining) : "—"}${p.totals.blocked ? html`<span class="sub">${trn("{n} bloqueada", "{n} bloqueadas", p.totals.blocked)}</span>` : null}</td></tr>`)}</tbody></table></div>`}<//></section>`;
}

// O que o projeto liga por si: cada item sai pelo seu botão. O que vem por composição não tem ligação para desligar.
function Links({ p, writable, onUnlink }) {
  const groups = [["epics", tr("Épicos e features"), specHref, "remove"], ["milestones", tr("Marcos"), (id) => detailHref("milestone", id), "remove_milestones"],
    ["specs", tr("Specs"), specHref, "remove"]].filter(([kind]) => p.linked[kind].length);
  return html`<${Card} title=${tr("Ligações")} data-test="project-links">
    ${groups.length ? groups.map(([kind, title, href, field]) => html`<div class="project-links" key=${kind}><h3>${title}</h3><ul>
      ${p.linked[kind].map((r) => html`<li key=${r.id} data-linked=${kind + ":" + r.id}><a href=${href(r.id)}><code>${kind === "milestones" ? r.id : "#" + r.id}</code> ${r.title}</a>
        ${writable ? html`<button type="button" class="btn btn-small" aria-label=${tr("Desligar {name}", { name: r.title || r.id })}
          onClick=${() => onUnlink({ [field]: [r.id] })}>${tr("Desligar")}</button>` : null}</li>`)}</ul></div>`)
      : html`<p class="muted">${tr("Nada ligado a este projeto.")}</p>`}<//>`;
}

function Project({ p, today, tick, rights, onAsk, onUnlink }) {
  return html`<${Card} data-test="project-head"><h2><a href=${detailHref("project", p.id)}>${p.name}</a></h2>
      ${p.goal ? html`<p class="project-goal">${p.goal}</p>` : null}
      <span class="note">${[p.owner ? tr("Dono {owner}", { owner: p.owner }) : "", STATE_WORD[p.state] || p.state].filter(Boolean).join(" · ")}</span>
      ${p.state !== "active" && (rights.story || rights.milestone) ? html`<p class="note" data-test="project-closed">${p.state === "paused"
        ? tr("Projeto pausado: reative-o para criar stories e marcos nele.") : tr("Projeto concluído: reative-o para criar stories e marcos nele.")}</p>` : null}
      <div class="page-actions project-actions">
        ${p.state === "active" && rights.story ? html`<button type="button" class="btn primary" data-test="project-story" onClick=${() => onAsk("story")}>${tr("Nova story")}</button>` : null}
        ${p.state === "active" && rights.milestone ? html`<button type="button" class="btn" data-test="project-milestone" onClick=${() => onAsk("milestone")}>${tr("Novo marco")}</button>` : null}
        ${rights.edit ? html`<button type="button" class="btn" data-test="project-edit" onClick=${() => onAsk("edit")}>${tr("Editar")}</button>
          ${p.state === "active" ? html`<button type="button" class="btn" data-test="project-pause" onClick=${() => onAsk("paused")}>${tr("Pausar")}</button>` : null}
          ${p.state !== "done" ? html`<button type="button" class="btn" data-test="project-conclude" onClick=${() => onAsk("done")}>${tr("Concluir")}</button>` : null}
          ${p.state !== "active" ? html`<button type="button" class="btn" data-test="project-reactivate" onClick=${() => onAsk("active")}>${tr("Reativar")}</button>` : null}` : null}
        ${rights.link ? html`<button type="button" class="btn" data-test="project-link-open" onClick=${() => onAsk("link")}>${tr("Ligar")}</button>` : null}
        ${rights.remove ? html`<button type="button" class="btn" data-test="project-remove-open" onClick=${() => onAsk("remove")}>${tr("Remover")}</button>` : null}</div><//>
    <div class="kpis" data-test="project-progress">
      <${Kpi} label=${tr("Stories")} value=${p.totals.total} text=${trn("{n} concluída", "{n} concluídas", p.totals.done)} bar=${[["done", p.totals.done], ["blocked", p.totals.blocked], ["design", p.totals.remaining - p.totals.blocked]]} />
      <${Kpi} label=${tr("Falta")} value=${p.totals.remaining} text=${trn("{n} bloqueada", "{n} bloqueadas", p.totals.blocked)} />
      <${Kpi} label=${tr("Avanço")} value=${p.totals.total ? `${Math.round((p.totals.done / p.totals.total) * 100)}%` : "—"} /></div>
    <${Links} p=${p} writable=${rights.link} onUnlink=${onUnlink} />
    <${EffortTotals} path=${`${BASE}/effort-project?id=${encodeURIComponent(p.id)}`} tick=${tick} key=${"effort-" + p.id} />
    <${Timeline} project=${p} today=${today} key=${p.id} />
    <${NotesCard} kind="project" id=${p.id} tick=${tick} key=${"notes-" + p.id} />
    ${p.unresolved.length ? html`<p class="notice" role="status">${tr("Não estão no store: {list}", { list: p.unresolved.join(", ") })}</p>` : null}
    ${p.foreign.length ? html`<p class="notice" role="status">${tr("De outro repositório, fora das contagens: {list}", { list: p.foreign.join(", ") })}</p>` : null}`;
}

export function ProjetoView({ tick, item }) {
  const creating = item === NEW_PROJECT;
  const res = useResource(`${BASE}/projeto${item && !creating ? "?id=" + encodeURIComponent(item) : ""}`, tick);
  const [held, setHeld] = useState(null);
  const data = res.data || (res.loading ? held : null);
  if (res.data && res.data !== held) setHeld(res.data);
  const pick = (id) => { setNotice(null); location.hash = projectHref(id); };
  // A última leitura fica na tela enquanto outra chega, mas só o projeto que o endereço nomeia é desenhado com botões.
  const asked = creating ? "" : item || "";
  const fits = Boolean(data) && data.asked === asked;
  // O diálogo aberto e o projeto que a tela mostrava ao abrir: uma releitura não troca o que foi digitado sobre ele.
  const [asking, setAsking] = useState(null);
  const [notice, setNotice] = useState(null);
  const [changes, setChanges] = useState(0);
  const selected = fits ? data.selected : null;
  // O estado que o cartão mostrava ao salvar Pausar, Concluir ou Reativar: a releitura que o troca devolve o foco.
  const left = useRef("");
  const state = selected ? selected.state : "";
  useEffect(() => {
    if (!left.current || !state || state === left.current) return;
    left.current = "";
    refocusState();
  }, [state]);
  const can = (name) => Boolean(data && data.writable && may(data, "portfolio/" + name));
  // Criar dentro do projeto é criar e ligar: os dois papéis, ou nenhum botão.
  const rights = { new: can("project-new"), edit: !creating && can("project-edit"), link: !creating && can("project-link"),
    remove: !creating && can("project-remove"), milestone: !creating && can("project-link") && can("milestone-new"),
    story: !creating && can("project-link") && Boolean(data && data.writable && may(data, "tarefas/capture")) };
  const dialog = asking && (asking.kind === "new" || (selected && asking.project.id === selected.id)) ? asking : null;
  useEffect(() => { setAsking(null); left.current = ""; }, [item]);
  useEffect(() => { if (creating && rights.new) setAsking({ kind: "new" }); }, [creating, rights.new]);
  const reload = () => { res.reload(); setChanges((n) => n + 1); };
  const close = () => {
    setAsking(null);
    if (creating) location.hash = "#/portfolio/projeto";
  };
  const ask = (kind) => { setNotice(null); setAsking({ kind, project: selected }); };
  const tell = (kind, text, at = asked) => setNotice({ kind, text, at });
  const said = (text) => { tell("ok", text); reload(); };
  const saved = (done) => {
    if (!done) { reload(); return; }        // recusado por um valor que mudou: o diálogo fica
    setAsking(null);
    if (asking.kind === "new") { pick(done.project); reload(); return; }
    if (!done.unchanged && ["active", "paused", "done"].includes(asking.kind)) left.current = state;
    said(done.unchanged ? tr("Nada mudou.") : tr("Projeto salvo."));
  };
  const unlink = async (body) => {
    setNotice(null);
    try {
      const done = await write("project-link", { project: selected.id, ...body });
      // o marco não está nas listas de specs que o `project-link` devolve
      said(body.remove_milestones ? tr("Marco desligado do projeto.") : linkWords(done));
    } catch (error) {
      tell("error", error.message);
      reload();
    }
  };
  const actions = html`${data && data.projects.length > 1 && data.selected
      ? html`<${Select} label=${tr("Projeto")} value=${asked || data.selected.id} options=${data.projects.map((p) => [p.id, projectLabel(p)])} onPick=${pick} test="project-pick" />` : null}
    ${rights.new ? html`<button type="button" class="btn primary" data-test="project-new" onClick=${() => ask("new")}>${tr("Novo projeto")}</button>` : null}`;
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Projeto") }]} title=${tr("Projeto")}
      lead=${tr("Os épicos, marcos e specs de um projeto numa linha do tempo, com o que já foi feito e o que falta.")} actions=${actions}>
    ${notice && notice.at === asked ? html`<p class=${"notice notice-" + notice.kind} role=${notice.kind === "error" ? "alert" : "status"} data-test="project-notice">${notice.text}</p>` : null}
    <${ResourceView} resource=${{ ...res, data }}>${(d) => html`${d.writable ? html`<${RoleNote} data=${d} writes=${[["portfolio/project-new", tr("criar projeto")],
        ["portfolio/project-edit", tr("editar projeto")], ["tarefas/capture", tr("criar story")], ["portfolio/milestone-new", tr("criar marco")], ["portfolio/project-link", tr("ligar ao projeto")], ["portfolio/project-remove", tr("remover projeto")]]} />` : null}
      ${d.selected || !fits ? html`<${Checking} n=${d.checking} />
          <${Projects} current=${fits ? d.selected.id : asked} tick=${tick + ":" + changes} />
          ${fits ? html`<${Project} p=${d.selected} today=${d.today} tick=${tick} rights=${rights} onAsk=${ask} onUnlink=${unlink} />` : html`<${Loading} />`}`
        : html`<${Card} data-test="no-project"><h2>${tr("Nenhum projeto declarado")}</h2>
          <p>${tr("Um projeto liga épicos, features, marcos e specs.")}</p>
          ${rights.new ? html`<p><button type="button" class="btn primary" onClick=${() => ask("new")}>${tr("Novo projeto")}</button></p>` : null}<//>`}`}<//>
    ${dialog && dialog.kind === "new" ? html`<${ProjectForm} onClose=${close} onDone=${saved} />` : null}
    ${dialog && dialog.kind === "story" ? html`<${CaptureDialog} subjects=${data.subjects} defaultSubject=${data.default_subject}
      project=${dialog.project} fixed onClose=${close} onDone=${(done) => (done ? said(tr("Story #{id} criada no projeto.", { id: done.spec })) : reload())} />` : null}
    ${dialog && dialog.kind === "milestone" ? html`<${MilestoneDialog} project=${dialog.project} onClose=${close}
      onDone=${(done) => (done ? said(tr("Marco {id} criado no projeto.", { id: done.milestone })) : reload())} />` : null}
    ${dialog && ["edit", "active", "paused", "done"].includes(dialog.kind) ? html`<${ProjectForm} project=${dialog.project}
      state=${dialog.kind === "edit" ? "" : dialog.kind} onClose=${close} onDone=${saved} />` : null}
    ${dialog && dialog.kind === "link" ? html`<${LinkDialog} project=${dialog.project} onClose=${close} onDone=${(done) => said(linkWords(done) || tr("Ligado."))} />` : null}
    ${dialog && dialog.kind === "remove" ? html`<${RemoveDialog} project=${dialog.project} onClose=${close} onStale=${reload}
      onDone=${(done) => { setAsking(null); location.hash = "#/portfolio/projeto"; reload();
        tell("ok", done.openQuestions ? trn("Projeto removido. {n} pergunta aberta ainda aponta para ele.", "Projeto removido. {n} perguntas abertas ainda apontam para ele.", done.openQuestions) : tr("Projeto removido."), ""); }} />` : null}<//>`;
}
