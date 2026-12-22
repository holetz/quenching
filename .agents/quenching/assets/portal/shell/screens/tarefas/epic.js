// A vista de um épico: selos, título, os números dele, o objetivo e o critério de pronto nas palavras da própria spec,
// as features que abrem as stories, o detalhe da feature escolhida ao lado e o grafo das dependências por onda.
import {
  html, useState, useResource, ResourceView, Page, Card, Kpi, Pill, Tag, TypeTag, MilestoneChip, Dialog, Progress, SegBar, StepPill, STEP_WORD,
  ago, plural, shortDate, dayMonth, waveName,
} from "/static/js/kit.js";
import { Markdown } from "/static/screens/tarefas/markdown.js";
import { read, viewHref, Malformed, LEVEL_WORD } from "/static/screens/tarefas/detail.js";

const NODE = { w: 210, h: 58, gx: 70, gy: 18, top: 34 };
const clip = (text, n) => (text.length > n ? text.slice(0, n - 1) + "…" : text);
const PART = { triage: "design", design: "design", build: "build", review: "build", done: "done", blocked: "blocked" };
const parts = (members) => ["done", "build", "design", "blocked"].map((name) => [name, members.filter((m) => (PART[m.lane] || "design") === name).length]);
const ORDER = ["blocked", "build", "review", "design", "triage", "done"];
const stepOf = (members) => ORDER.find((step) => members.some((m) => (m.lane || "triage") === step)) || "triage";

// Membros numa grade (coluna = onda, linha = ordem na onda) com cada aresta "after" desenhada como um path.
function EpicGraph({ epic }) {
  const place = {};
  epic.groups.forEach((group, col) => {
    epic.members.filter((m) => (m.group || 0) === group.wave).forEach((m, row) => {
      place[m.label] = { x: col * (NODE.w + NODE.gx) + 8, y: NODE.top + row * (NODE.h + NODE.gy) };
    });
  });
  const spots = Object.values(place);
  const width = Math.max(0, ...spots.map((p) => p.x)) + NODE.w + 8;
  const height = Math.max(NODE.top, ...spots.map((p) => p.y)) + NODE.h + 8;
  const critical = new Set(epic.critical_path);
  return html`<div class="scroll-x"><svg class="epic-graph" data-test="epic-graph" viewBox=${`0 0 ${width} ${height}`} width=${width} height=${height}
      role="img" aria-label=${`Grafo de dependências da spec ${epic.id}`}>
    <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" class="edge-head" /></marker></defs>
    ${epic.groups.map((g, i) => html`<text class="wave-title" x=${i * (NODE.w + NODE.gx) + 8} y="18">${clip(waveName(g), 32)}</text>`)}
    ${epic.edges.filter((e) => place[e.from] && place[e.to]).map((e) => {
      const a = place[e.from], b = place[e.to];
      const x1 = a.x + NODE.w, y1 = a.y + NODE.h / 2, x2 = b.x, y2 = b.y + NODE.h / 2;
      const mid = (x1 + x2) / 2;
      const hot = critical.has(e.from) && critical.has(e.to);
      return html`<path class=${"edge" + (hot ? " critical" : "")} data-edge=${`${e.from}->${e.to}`} marker-end="url(#arrow)"
        d=${`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2 - 2},${y2}`} />`;
    })}
    ${epic.members.filter((m) => place[m.label]).map((m) => {
      const p = place[m.label];
      const state = m.waiting_on.length ? "■ espera " + m.waiting_on.join(", ") : m.done ? "✓ concluída" : STEP_WORD[m.lane] || "Sem spec";
      const box = html`<g class=${"node" + (m.lane === "blocked" ? " blocked" : "") + (m.done ? " done" : "") + (critical.has(m.label) ? " critical" : "")}
          data-member=${m.label}><title>${m.title}</title>
        <rect x=${p.x} y=${p.y} width=${NODE.w} height=${NODE.h} rx="8" />
        <text x=${p.x + 10} y=${p.y + 20} class="node-label">${m.label}${m.spec ? ` · #${m.spec}` : ""}</text>
        <text x=${p.x + 10} y=${p.y + 36} class="node-title">${clip(m.title, 28)}</text>
        <text x=${p.x + 10} y=${p.y + 51} class="node-stage">${clip(state, 30)}</text>
      </g>`;
      return m.spec ? html`<a href=${viewHref("spec:" + m.spec)}>${box}</a>` : box;
    })}
  </svg></div>`;
}

function Member({ m, plain }) {
  return html`<div class="member" data-member=${m.label}>
    <span><span class="marco-id"><code>${m.spec || m.label}</code><${TypeTag} id=${m.type_id} name=${m.type} /></span>${m.spec ? html`<a href=${viewHref("spec:" + m.spec)}>${m.title}</a>` : html`<strong>${m.title}</strong>`}
      ${(m.milestones || []).length ? html`<span class="card-marcos">${m.milestones.map((x) => html`<${MilestoneChip} milestone=${x} />`)}</span>` : null}</span>
    <span data-test="member-state"><${StepPill} step=${m.lane} /></span>
    <span class="note">${m.team ? html`<strong>${m.team}</strong><br />` : null}${m.assignee || (m.done ? "" : "Sem responsável")}</span>
    <span>${m.tasks ? html`<${Progress} ...${m.tasks} tone=${m.lane === "blocked" ? "blocked" : "build"} unit="tasks" />` : m.done ? html`<${SegBar} parts=${[["done", 1]]} thin label="concluída" />` : null}</span>
    <span class="age">${ago(m.age_days)}</span></div>`;
}

// Uma feature (ou o grupo das stories sem feature) que abre as suas stories.
function Feature({ id, kicker, title, lane, stories, team, open, selected, onToggle, onPick }) {
  const done = stories.filter((s) => s.done).length;
  return html`<div class=${"wave" + (selected ? " selected" : "")} data-feature=${id}>
      <button type="button" class="fold" aria-expanded=${open} aria-label=${`${open ? "Recolher" : "Abrir"} ${title}`} onClick=${onToggle}>${open ? "▾" : "▸"}</button>
      <button type="button" class="wave-pick" aria-pressed=${selected} onClick=${onPick}>
        <span><span class="kicker">${kicker}</span><strong>${title}</strong></span>
        <${StepPill} step=${lane} />
        <span><${SegBar} parts=${parts(stories)} thin /><span class="sub">${done} de ${plural(stories.length, "story", "stories")}</span></span>
        <span class="sub">${team || ""}</span></button></div>
    ${open ? stories.map((s) => html`<${Member} m=${s} key=${s.label} />`) : null}`;
}

function FeatureDetail({ feature }) {
  return html`<${Card} data-test="feature-detail"><div class="stack">
    <div><span class="kicker">FEATURE · ${STEP_WORD[feature.lane] || "Sem etapa"}</span><h2>${feature.title}</h2>
      <span class="note">${[feature.team, feature.assignee].filter(Boolean).join(" · ")}</span></div>
    ${feature.milestones.length ? html`<div class="card-marcos">${feature.milestones.map((m) => html`<${MilestoneChip} milestone=${m} />`)}</div>` : null}
    <p class="note"><a href=${viewHref("spec:" + feature.spec)}>Abrir a feature</a> · <a href="#/portfolio/gantt">Ver no Gantt</a></p></div><//>`;
}

const EPIC_HEALTH = (e) => (e.members.some((m) => m.lane === "blocked") ? ["Em risco", "attention"] : null);

export function EpicView({ id, tick }) {
  const [closed, setClosed] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [running, setRunning] = useState(false);
  const epic = useResource(read("epic", { id }), tick);
  const e = epic.data;
  const crumbs = [{ text: "Specs" }, { text: "Portfólio", href: "#/portfolio" }, { text: e ? e.title : `Épico ${id}` }];
  if (!e) return html`<${Page} crumbs=${crumbs}><${ResourceView} resource=${epic} /><//>`;
  const waves = e.groups.map((g) => {
    const members = e.members.filter((m) => (m.group || 0) === g.wave);
    return { ...g, members, due: members.map((m) => m.due).filter(Boolean).sort().pop() || "" };
  });
  const isDone = (w) => w.members.length > 0 && w.members.every((m) => m.done);
  const health = EPIC_HEALTH(e);
  const groups = [...e.features.map((f, n) => ({ id: f.spec, kicker: `FEATURE ${String(n + 1).padStart(2, "0")}`, title: f.title, lane: f.lane, stories: f.stories, team: f.team, feature: f })),
    ...(e.loose_stories.length ? [{ id: "none", kicker: "SEM FEATURE", title: "Stories soltas do épico", lane: stepOf(e.loose_stories), stories: e.loose_stories, team: "" }] : [])];
  const picked = e.features.find((f) => f.spec === chosen) || e.features.find((f) => f.lane !== "done") || e.features[0];
  const stories = groups.flatMap((g) => g.stories);
  const byDue = stories.filter((s) => !s.done).flatMap((s) => s.milestones).filter((m) => m.due).sort((x, y) => x.due.localeCompare(y.due))[0];
  const doneFeatures = e.features.filter((f) => f.done).length;
  return html`<div class="page" data-test="epic-view"><${Page} crumbs=${crumbs} title=${e.title}
      badges=${html`<${Tag} tone="dark" data-test="epic-level">${(LEVEL_WORD[e.level] || "Épico").toUpperCase()}${e.position ? ` · ${String(e.position).padStart(2, "0")}` : ""}<//>
        ${health ? html`<${Pill} tone=${health[1]}>${health[0]}<//>` : null}
        ${e.tags.map((t) => html`<${Tag}>${t}<//>`)}${e.team ? html`<${Tag} tone="outline">${e.team}<//>` : null}`}
      lead=${[e.assignee ? `Responsável ${e.assignee}` : "", plural(e.features.length, "feature", "features"), plural(stories.length, "story", "stories"), e.created ? `criado em ${shortDate(e.created)}` : "", "aberto a novas features e stories"].filter(Boolean).join(" · ")}
      actions=${html`<a class="btn" href="#/portfolio/gantt">Abrir no Gantt</a><a class="btn" href="#/tarefas/new">Nova story</a><a class="btn" href=${viewHref("spec:" + e.id)}>Abrir a spec do épico</a>
        ${e.command ? html`<button type="button" class="btn primary" onClick=${() => setRunning(true)}>Executar o que está pronto</button>` : null}`}>
    <div class="kpis" data-test="progress">
      <${Kpi} label="Stories concluídas" value=${`${stories.filter((s) => s.done).length} de ${stories.length}`} bar=${parts(stories)} />
      ${e.features.length ? html`<${Kpi} label="Features" value=${`${doneFeatures} de ${e.features.length}`} text=${doneFeatures === e.features.length ? "todas concluídas" : `${e.features.length - doneFeatures} em aberto`} />` : null}
      ${byDue ? html`<${Kpi} label="Próximo marco" value=${dayMonth(byDue.due)} text=${byDue.name} href="#/portfolio/marcos" />` : null}
      <div class=${"kpi" + (e.waiting.length ? " kpi-marked" : "")}><span class="kpi-label">Esperando você</span>
        <span class="kpi-value">${plural(e.waiting.length, "decisão", "decisões")}</span>
        <span class="kpi-text">${e.waiting.length ? e.waiting.slice(0, 3).map((w) => "#" + w.spec).join(", ") : "nada espera por você"}</span></div>
    </div>
    <div class="columns-2">
      <div class="wide stack">
        ${e.objective || e.done_when ? html`<${Card}><div class="split">
          ${e.objective ? html`<div><h2>Objetivo</h2><${Markdown} text=${e.objective} /></div>` : null}
          ${e.done_when ? html`<div><h2>Pronto quando</h2><${Markdown} text=${e.done_when} /></div>` : null}</div><//>` : null}
        <${Malformed} lines=${e.malformedTasks} />
        <section class="card card-flush" aria-label="Features e stories" data-test="members">
          <div class="waves-head"><h2>Features e stories</h2><span class="note">clique numa feature para ver o detalhe ao lado · as etiquetas mostram o marco que cada story atende</span>
            <span class="end"><button type="button" class="btn btn-small" onClick=${() => setClosed([])}>Expandir tudo</button>
              <button type="button" class="btn btn-small" onClick=${() => setClosed(groups.map((g) => g.id))}>Recolher tudo</button></span></div>
          <div class="scroll-x"><div class="member-list">${groups.map((g) => html`<${Feature} key=${g.id} ...${g} open=${!closed.includes(g.id)} selected=${Boolean(g.feature && picked && picked.spec === g.id)}
            onPick=${() => g.feature && setChosen(g.id)} onToggle=${() => setClosed(closed.includes(g.id) ? closed.filter((c) => c !== g.id) : [...closed, g.id])} />`)}</div></div>
        </section>
        ${e.edges.length ? html`<${Card} title="Dependências" note=${e.critical_path.length ? `caminho crítico ${e.critical_path.join(" → ")}` : ""}><${EpicGraph} epic=${{ ...e, groups: waves }} /><//>` : null}
      </div>
      <aside class="narrow stack">${picked ? html`<${FeatureDetail} feature=${picked} />` : null}
        <code class="command" data-test="view-cli">${e.cli}</code></aside>
    </div>
    ${running ? html`<${Dialog} title="Executar o que está pronto" onClose=${() => setRunning(false)} test="run">
      <p>Copie o comando e rode no agente; o portal não inicia processo.</p><code class="command">${e.command}</code>
      <div class="dialog-actions"><button type="button" class="btn primary" onClick=${() => setRunning(false)}>Fechar</button></div><//>` : null}<//></div>`;
}
