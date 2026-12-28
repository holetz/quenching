// A vista de um épico: selos, título, os números dele, o objetivo e o critério de pronto nas palavras da própria spec,
// as features que abrem as stories, o detalhe da feature escolhida ao lado e o grafo das dependências por onda.
import {
  html, useState, useResource, ResourceView, Stale, NotRead, Page, Card, Kpi, Pill, Tag, LevelTag, Dialog,
  SEGMENT_WORD, STEP_WORD, LEVEL_WORD, shortDate, dayMonth, EffortTotals, may, RoleNote, HEALTH, Markdown,
  inline, tr, trn, read, viewHref, Notice, floor, Malformed, parts, unreadCount, storiesTold, doneOf, linesTold,
  stepOf, withSteps, EpicGraph, Member, daysLeft, range, Feature, FeatureDetail, Teams, NewChild,
} from "/static/js/kit.js";

export function EpicView({ id, tick }) {
  const [closed, setClosed] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [running, setRunning] = useState(false);
  const [ask, setAsk] = useState(null);
  const [notice, setNotice] = useState(null);
  const epic = useResource(read("epic", { id }), tick);
  const e = epic.data && withSteps(epic.data);
  const crumbs = [{ text: tr("Specs") }, { text: tr("Portfólio"), href: "#/portfolio" }, { text: e ? e.title : tr("Épico {id}", { id }) }];
  if (!e) return html`<${Page} crumbs=${crumbs}><${ResourceView} resource=${epic} /><//>`;
  const waves = e.groups.map((g) => {
    const members = e.members.filter((m) => (m.group || 0) === g.wave);
    return { ...g, members, due: members.map((m) => m.due).filter(Boolean).sort().pop() || "" };
  });
  const isDone = (w) => w.members.length > 0 && w.members.every((m) => m.done || m.dropped);
  const [health, tone] = HEALTH[e.health.key];
  const adds = e.writable && may(e, "tarefas/child-new");
  const groups = [...e.features.map((f, n) => ({ id: f.spec, kicker: tr("FEATURE {n}", { n: String(n + 1).padStart(2, "0") }), title: f.title, lane: f.lane, stories: f.stories, unread: f.unread, lines: (f.malformedTasks || []).length, team: f.team, dates: range(f.start, f.end), feature: f })),
    ...(e.loose_stories.length ? [{ id: "none", kicker: tr("SEM FEATURE"), title: tr("Stories soltas do épico"), lane: stepOf(e.loose_stories.filter((s) => !s.dropped)), stories: e.loose_stories, team: "", dates: "" }] : [])];
  const picked = e.features.find((f) => f.spec === chosen) || e.features.find((f) => f.lane !== "done" && !f.dropped) || e.features[0];
  const listed = groups.flatMap((g) => g.stories);
  const steps = Object.fromEntries([...e.features, ...listed, ...e.releases].filter((s) => s.spec).map((s) => [s.spec, s.lane]));
  const stories = listed.filter((s) => s.level !== "release" && !s.dropped);
  const features = e.features.filter((f) => !f.dropped);
  const releases = new Set([...e.releases, ...listed.filter((s) => s.level === "release")].map((s) => s.spec)).size;
  const byDue = [...listed, ...e.releases].filter((s) => !s.done).flatMap((s) => s.milestones).filter((m) => m.due).sort((x, y) => x.due.localeCompare(y.due))[0];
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
    .map(([name, n]) => `${floor(n, true)} ${SEGMENT_WORD[name]}`)].join(", ") + ` · ${outside}` : "";
  return html`<div class="page" data-test="epic-view"><${Page} crumbs=${crumbs} title=${e.title}
      badges=${html`<${Tag} tone="dark" data-test="epic-level">${(LEVEL_WORD[e.level] || tr("Épico")).toUpperCase()}${e.position ? ` · ${String(e.position).padStart(2, "0")}` : ""}<//>
        <${Pill} tone=${tone} class=${`pill tone-${tone} wrap`} data-test="epic-health" data-health=${e.health.key}>${health} · ${e.health.reason}<//>
        ${e.tags.map((t) => html`<${Tag}>${t}<//>`)}${e.team ? html`<${Tag} tone="dark">${tr("{team} lidera", { team: e.team })}<//>` : null}
        ${e.teams.filter((t) => !t.lead).map((t) => html`<${Tag} tone="outline">${t.name}<//>`)}`}
      lead=${[e.assignee ? tr("Responsável {assignee}", { assignee: e.assignee }) : "", trn("{n} feature", "{n} features", features.length), storiesTold(stories.length, partial), releases ? releasesTold(releases, partial) : "", e.created ? tr("criado em {date}", { date: shortDate(e.created) }) : "", tr("aberto a novas features e stories")].filter(Boolean).join(" · ")}
      actions=${html`<a class="btn" href="#/portfolio/gantt">${tr("Abrir no Gantt")}</a>${adds ? html`<button type="button" class="btn" onClick=${() => setAsk({ kind: "feature", parent: e.id })}>${tr("Nova feature")}</button>
          <button type="button" class="btn" onClick=${() => setAsk({ kind: "story", parent: e.id, title: e.title })}>${tr("Nova story")}</button>` : null}
        ${e.command ? html`<button type="button" class="btn primary" onClick=${() => setRunning(true)}>${tr("Executar o que está pronto")}</button>` : null}`}>
    <${Stale} resource=${epic} />
    ${e.writable ? html`<${RoleNote} data=${e} writes=${[["tarefas/child-new", tr("criar feature ou story")]]} />` : null}
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <div class="kpis" data-test="progress">
      <${Kpi} label=${tr("Stories concluídas")} value=${counted} bar=${parts(stories)} barLabel=${barLabel} text=${outside} />
      ${features.length ? html`<${Kpi} label=${tr("Features")} value=${tr("{done} de {total}", { done: floor(doneFeatures, unreadCount(features) > 0), total: features.length })} text=${doneFeatures === features.length ? tr("todas concluídas") : ["build", "review", "design", "triage", "blocked", "unmerged"].map((step) => [step, features.filter((f) => !f.done && f.lane === step).length])
        .filter(([, n]) => n).map(([step, n]) => tr("{n} em {step}", { n, step: STEP_WORD[step].toLowerCase() })).join(" · ")} />` : null}
      ${byDue ? html`<${Kpi} label=${tr("Próximo marco")} value=${dayMonth(byDue.due)} text=${`${byDue.name}${daysLeft(byDue.due)}${partial ? tr(" · entre as stories lidas") : ""}`} href="#/portfolio/marcos" />` : null}
      <div class=${"kpi" + (e.waiting.length ? " kpi-marked" : "")}><span class="kpi-label">${tr("Esperando você")}</span>
        <span class="kpi-value">${unsure && !e.waiting.length ? "?" : trn("{n} decisão", "{n} decisões", e.waiting.length, { n: floor(e.waiting.length, unsure) })}</span>
        <span class="kpi-text">${e.waiting.length ? e.waiting.slice(0, 3).map((w) => `#${w.spec} ${w.label}`).join(", ") : unsure ? tr("não se sabe se algo espera") : tr("nada espera por você")}</span></div>
    </div>
    <${EffortTotals} path=${read("effort-epic", { id: e.id })} tick=${tick} />
    <div class="columns-2">
      <div class="wide stack">
        ${goal || e.objective || unread.Validation || e.done_when ? html`<${Card}><div class="split">
          ${goal || e.objective ? html`<div><h2>${tr("Objetivo")}</h2>${goal ? html`<${NotRead} reason=${goal} retry=${epic.reload} />` : html`<${Markdown} text=${e.objective} />`}</div>` : null}
          ${unread.Validation ? html`<div><h2>${tr("Pronto quando")}</h2><${NotRead} reason=${unread.Validation} retry=${epic.reload} /></div>` : null}
          ${e.done_when ? html`<div><h2>${tr("Pronto quando")}</h2>${e.criteria.length
            ? html`<ul class="ready-when">${e.criteria.map((c) => html`<li><span aria-label=${c.done ? tr("feito") : tr("em aberto")}>${c.done ? "✓" : "○"}</span>${inline(c.text)}</li>`)}</ul>`
            : html`<${Markdown} text=${e.done_when} />`}</div>` : null}</div><//>` : null}
        <${Teams} teams=${e.teams} partial=${partial} />
        <${Malformed} lines=${e.malformedTasks} />
        ${e.features.filter((f) => f.malformedTasks).map((f) => html`<div data-test="feature-lines" key=${f.spec}>
          <p class="note">${tr("Na feature #{id}:", { id: f.spec })}</p><${Malformed} lines=${f.malformedTasks} /></div>`)}
        <section class="card card-flush" aria-label=${tr("Features e stories")} data-test="members">
          <div class="waves-head"><h2>${tr("Features e stories")}</h2><span class="note">${tr("clique numa feature para ver o detalhe ao lado, e na seta de uma spec para ver do que ela depende e o que libera · as etiquetas mostram o marco que cada story atende")}</span>
            <span class="end"><button type="button" class="btn btn-small" onClick=${() => setClosed([])}>${tr("Expandir tudo")}</button>
              <button type="button" class="btn btn-small" onClick=${() => setClosed(groups.map((g) => g.id))}>${tr("Recolher tudo")}</button></span></div>
          <div class="scroll-x"><div class="member-list">${groups.map((g) => html`<${Feature} key=${g.id} ...${g} retry=${epic.reload} steps=${steps} open=${!closed.includes(g.id)} selected=${Boolean(g.feature && picked && picked.spec === g.id)}
            onPick=${() => g.feature && setChosen(g.id)}
            onAdd=${adds ? () => setAsk(g.feature ? { kind: "story", parent: g.id, title: g.title } : { kind: "story", parent: e.id, title: e.title }) : null} onToggle=${() => setClosed(closed.includes(g.id) ? closed.filter((c) => c !== g.id) : [...closed, g.id])} />`)}
            ${e.releases.length ? html`<div class="wave" data-releases><${LevelTag} level="release" /><span class="note">${tr("não contam como story nem feature")}</span></div>
              ${e.releases.map((r) => html`<${Member} m=${r} steps=${steps} key=${r.label} />`)}` : null}</div></div>
        </section>
        ${e.edges.length ? html`<${Card} title=${tr("Dependências")} note=${e.critical_path.length ? tr("caminho crítico {list}", { list: e.critical_path.join(" → ") }) : ""}><${EpicGraph} epic=${{ ...e, groups: waves }} /><//>` : null}
      </div>
      <aside class="narrow stack">${picked ? html`<${FeatureDetail} feature=${picked} retry=${epic.reload} steps=${steps} number=${e.features.indexOf(picked) + 1} />` : null}
        <p class="note"><a href=${viewHref("spec:" + e.id)}>${tr("Abrir a spec do épico")}</a></p>
        <code class="command" data-test="view-cli">${e.cli}</code></aside>
    </div>
    ${ask ? html`<${NewChild} ask=${ask} epic=${e} onClose=${() => setAsk(null)} onDone=${(n) => { setNotice(n); epic.reload(); }} />` : null}
    ${running ? html`<${Dialog} title=${tr("Executar o que está pronto")} onClose=${() => setRunning(false)} test="run">
      <p>${tr("Copie o comando e rode no agente; o portal não inicia processo.")}</p><code class="command">${e.command}</code>
      <div class="dialog-actions"><button type="button" class="btn primary" onClick=${() => setRunning(false)}>${tr("Fechar")}</button></div><//>` : null}<//></div>`;
}
