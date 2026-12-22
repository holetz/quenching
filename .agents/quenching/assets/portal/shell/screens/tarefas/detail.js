// As vistas de detalhe da tela Tarefas (uma spec, os épicos, um épico, Decidir) e as peças que o board divide com elas:
// os links das vistas, o diálogo de confirmação, a linha de aviso, o chip de estágio e o auxiliar de escrita
// (porte de bricksmith static/screens/tasks/detail.js).
import { html, useState, useEffect, useRef, api, useResource, ResourceView } from "/static/js/kit.js";
import { Markdown, safeHref } from "/static/screens/tarefas/markdown.js";

const BASE = "/api/panels/tarefas";
export const read = (name, params = {}) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();
  return `${BASE}/${name}${query ? "?" + query : ""}`;
};
export const write = (name, body) => api(`${BASE}/${name}`, { method: "POST", body });
export const viewHref = (view) => "#/tarefas" + (view ? "/" + encodeURIComponent(view) : "");

const STAGE_SYMBOL = {
  captured: "○", proposed: "◔", designed: "◑", ready: "◕", approved: "●", executing: "↻", blocked: "■",
};
export const LEVEL_WORD = { story: "Story", feature: "Feature", epic: "Épico" };
export const STAGE_WORD = {
  captured: "capturada", proposed: "proposta", designed: "desenhada", ready: "pronta", approved: "aprovada",
  executing: "em execução", blocked: "bloqueada", unknown: "desconhecido",
};
export function StageChip({ stage }) {
  const word = stage || "unknown";
  return html`<span class=${"chip stage-" + word} data-stage=${word}><span aria-hidden="true">${STAGE_SYMBOL[word] || "◇"}</span> ${STAGE_WORD[word] || word}</span>`;
}

// Uma linha dizendo o que aconteceu: "ok" ou "error" (um conflito é um erro com a própria mensagem), sempre em palavras.
export function Notice({ notice, onClose }) {
  if (!notice) return null;
  return html`<div class=${"notice notice-" + notice.kind} role=${notice.kind === "error" ? "alert" : "status"}
      data-test=${notice.test || "notice"}>
    <strong>${notice.kind === "error" ? "Não feito" : "Feito"}</strong> ${notice.text}
    ${notice.href ? html` <a href=${notice.href}>Abrir</a>` : null}
    <button type="button" class="btn btn-small" onClick=${onClose} aria-label="Fechar aviso">×</button></div>`;
}

export function toNotice(error) {
  const conflict = error && error.status === 409;
  return { kind: "error", text: (error && error.message) || "A escrita falhou.", test: conflict ? "conflict" : "notice" };
}

// Um modal que pergunta antes de uma escrita; Escape ou Cancelar fecha sem escrever.
export function Dialog({ title, children, onClose, test = "dialog" }) {
  const box = useRef(null);
  useEffect(() => {
    const first = box.current && box.current.querySelector("input, textarea, button.primary");
    if (first) first.focus();
    const keys = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, []);
  return html`<div class="dialog-backdrop" onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="dialog" role="dialog" aria-modal="true" aria-label=${title} data-test=${test} ref=${box}>
      <h2>${title}</h2>${children}</div></div>`;
}

export function Confirm({ text, action, onConfirm, onClose }) {
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await onConfirm(); } finally { setBusy(false); onClose(); } };
  return html`<${Dialog} title="Confirmar" onClose=${onClose} test="confirm">
    <p>${text}</p>
    <div class="dialog-actions">
      <button type="button" class="btn primary" onClick=${go} disabled=${busy} data-test="confirm-yes">${action}</button>
      <button type="button" class="btn" onClick=${onClose} data-test="confirm-no">Cancelar</button>
    </div><//>`;
}

export function Command({ cli }) {
  return cli ? html`<p class="view-cli muted">A mesma resposta na CLI: <code data-test="view-cli">${cli}</code></p>` : null;
}

function NoteForm({ spec, onDone }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      await write("note", { spec, text });
      setText("");
      onDone({ kind: "ok", text: `Nota adicionada à #${spec}.` });
    } catch (error) {
      onDone(toNotice(error));
    } finally {
      setBusy(false);
    }
  };
  return html`<form class="note-form" onSubmit=${save} data-test="note-form">
    <label>Nota para a #${spec}<textarea rows="2" value=${text} onInput=${(e) => setText(e.target.value)}
      data-test="note-text" required></textarea></label>
    <button type="submit" class="btn" disabled=${busy || !text.trim()} data-test="note-save">Adicionar nota</button></form>`;
}

const approveText = (spec, title) => `Aprovar a #${spec} "${title}"? O store registra a sua aprovação.`;

// Uma linha de `## Tasks` que a gramática não lê (spec 2563) não conta como tarefa: a tela a mostra, nunca a esconde.
export function Malformed({ lines }) {
  if (!lines || !lines.length) return null;
  return html`<div class="notice notice-error" data-test="malformed"><p>Linhas que não são lidas como tarefa:</p>
    <ul>${lines.map((m) => html`<li><code>linha ${m.line}: ${m.text}</code></li>`)}</ul></div>`;
}

// ---- uma spec --------------------------------------------------------------------------------------------------

export function SpecView({ id, tick }) {
  const [notice, setNotice] = useState(null);
  const [asking, setAsking] = useState(false);
  const spec = useResource(read("spec", { id }), tick);
  const done = (n) => { setNotice(n); spec.reload(); };
  return html`<section class="tasks-spec" data-test="spec-view">
    <p><a href=${viewHref("board")}>← Board</a></p>
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${ResourceView} resource=${spec}>${(s) => html`
      <header class="spec-head">
        <h2 data-test="spec-title">#${s.id} ${s.title}</h2>
        <${StageChip} stage=${s.stage} />
        ${s.approved ? html`<span class="chip">✓ aprovada</span>` : null}
      </header>
      <dl class="facts">
        <dt>Nível</dt><dd data-test="spec-level">${[LEVEL_WORD[s.level] || s.level, ...(s.features || []).map((id) => `feature #${id}`),
          ...(s.epics || []).map((id) => `épico #${id}`), s.loose].filter(Boolean).join(" · ")}</dd>
        <dt>Complexidade</dt><dd>${s.complexity || "não definida"}</dd>
        <dt>Responsável</dt><dd>${s.assignee || "ninguém"}</dd>
        ${s.claimed ? html`<dt>Reservada</dt><dd data-test="claimed">◆ reservada por ${s.claimed}</dd>` : null}
        ${s.tags.length ? html`<dt>Tags</dt><dd>${s.tags.join(", ")}</dd>` : null}
        <dt>Pronta</dt><dd>${s.ready ? "sim" : "não, faltam: " + (s.missing.join(", ") || "?")}</dd>
        ${s.links.branch ? html`<dt>Branch</dt><dd><code data-test="branch">${s.links.branch}</code>${s.links.base ? ` a partir de ${s.links.base}` : ""}</dd>` : null}
        ${s.links.pr ? html`<dt>Pull request</dt><dd><a href=${safeHref(s.links.pr)} target="_blank" rel="noopener noreferrer"
          data-test="pr-link">#${s.links.pr_number || "PR"}</a></dd>` : null}
      </dl>
      ${s.writable ? html`<div class="spec-actions">
        ${s.can_approve && s.ready && !s.approved ? html`<button type="button" class="btn primary" data-test="approve"
          onClick=${() => setAsking(true)}>Aprovar</button>` : null}
        <${NoteForm} spec=${s.id} onDone=${done} /></div>` : null}
      ${asking ? html`<${Confirm} text=${approveText(s.id, s.title)} action="Aprovar" onClose=${() => setAsking(false)}
        onConfirm=${async () => { try { await write("approve", { spec: s.id }); done({ kind: "ok", text: `#${s.id} aprovada.` }); } catch (e) { done(toNotice(e)); } }} />` : null}
      ${s.sections.map((sec) => html`<section class="spec-section" data-heading=${sec.heading}>
        <h3>${sec.heading}</h3>
        ${sec.body ? html`<${Markdown} text=${sec.body} level=${4} />`
          : html`<p class="muted">${sec.state === "absent" ? "Ainda não escrita." : "Vazia."}</p>`}
      </section>`)}
      <section class="spec-section" data-test="tasks-list"><h3>Tarefas (${s.tasks.filter((t) => t.checked).length}/${s.tasks.length})</h3>
        ${s.tasks.length ? html`<ul class="checks">${s.tasks.map((t) => html`<li>
          <input type="checkbox" checked=${t.checked} disabled aria-label=${t.checked ? "feita" : "aberta"} /> ${t.text}</li>`)}</ul>`
          : html`<p class="muted">Nenhuma tarefa ainda.</p>`}
        <${Malformed} lines=${s.malformedTasks} /></section>
      <section class="spec-section" data-test="discoveries"><h3>Descobertas</h3>
        ${s.discoveries.length ? html`<ul>${s.discoveries.map((d) => html`<li>${d}</li>`)}</ul>` : html`<p class="muted">Nenhuma.</p>`}</section>
      <section class="spec-section" data-test="decisions"><h3>Decisões</h3>
        ${s.decisions.length ? html`<ul>${s.decisions.map((d) => html`<li>${d}</li>`)}</ul>` : html`<p class="muted">Nenhuma registrada.</p>`}</section>
      <details class="spec-section"><summary>Records</summary>
        <pre class="md-code" data-test="records">${JSON.stringify(s.records, null, 2)}</pre></details>
      <${Command} cli=${s.cli} />`}<//>
  </section>`;
}

// ---- épicos ----------------------------------------------------------------------------------------------------

export function EpicsView({ tick }) {
  const epics = useResource(read("epics"), tick);
  return html`<section data-test="epics-view">
    <${ResourceView} resource=${epics} isEmpty=${(d) => !d.epics.length} empty="Nenhum épico neste store.">${(d) => html`
      <ul class="epic-list">${d.epics.map((e) => html`<li><a href=${viewHref("epic:" + e.id)} data-epic=${e.id}>#${e.id} ${e.title}</a>
        <${StageChip} stage=${e.stage} /></li>`)}</ul>
      <${Command} cli=${d.cli} />`}<//></section>`;
}

const NODE = { w: 210, h: 58, gx: 70, gy: 18, top: 34 };

// Membros numa grade (coluna = onda, linha = ordem na onda) com cada aresta "after" desenhada como um path.
function EpicGraph({ epic }) {
  const columns = new Map();
  for (const m of epic.members) {
    const col = Math.max(0, (m.group || 1) - 1);
    if (!columns.has(col)) columns.set(col, []);
    columns.get(col).push(m);
  }
  const place = {};
  for (const [col, list] of columns) {
    list.forEach((m, row) => { place[m.label] = { x: col * (NODE.w + NODE.gx) + 8, y: NODE.top + row * (NODE.h + NODE.gy) }; });
  }
  const width = (Math.max(0, ...columns.keys()) + 1) * (NODE.w + NODE.gx) + 8;
  const height = NODE.top + Math.max(1, ...[...columns.values()].map((l) => l.length)) * (NODE.h + NODE.gy);
  const waves = Math.max(epic.waves.length, columns.size);
  const critical = new Set(epic.critical_path);
  return html`<svg class="epic-graph" data-test="epic-graph" viewBox=${`0 0 ${width} ${height}`} width=${width} height=${height}
      role="img" aria-label=${`Grafo de dependências da spec ${epic.id}`}>
    <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" class="edge-head" /></marker></defs>
    ${Array.from({ length: waves }, (_, i) => html`<text class="wave-title" x=${i * (NODE.w + NODE.gx) + 8} y="18">
      ${epic.waves[i] || `Onda ${i + 1}`}</text>`)}
    ${epic.edges.filter((e) => place[e.from] && place[e.to]).map((e) => {
      const a = place[e.from], b = place[e.to];
      const x1 = a.x + NODE.w, y1 = a.y + NODE.h / 2, x2 = b.x, y2 = b.y + NODE.h / 2;
      const mid = (x1 + x2) / 2;
      const hot = critical.has(e.from) && critical.has(e.to);
      return html`<path class=${"edge" + (hot ? " critical" : "")} data-edge=${`${e.from}->${e.to}`} marker-end="url(#arrow)"
        d=${`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2 - 2},${y2}`} />`;
    })}
    ${epic.members.map((m) => {
      const p = place[m.label];
      const state = m.blocked ? "■ bloqueado" : m.done ? "✓ feito" : STAGE_WORD[m.stage] || m.stage || m.status || "";
      const box = html`<g class=${"node" + (m.blocked ? " blocked" : "") + (m.done ? " done" : "") + (critical.has(m.label) ? " critical" : "")}
          data-member=${m.label}>
        <rect x=${p.x} y=${p.y} width=${NODE.w} height=${NODE.h} rx="8" />
        <text x=${p.x + 10} y=${p.y + 20} class="node-label">${m.label}${m.spec ? ` · #${m.spec}` : ""}</text>
        <text x=${p.x + 10} y=${p.y + 38} class="node-title">${m.title.length > 28 ? m.title.slice(0, 27) + "…" : m.title}</text>
        <text x=${p.x + 10} y=${p.y + 52} class="node-stage">${state}</text>
      </g>`;
      return m.spec ? html`<a href=${viewHref("spec:" + m.spec)}>${box}</a>` : box;
    })}
  </svg>`;
}

export function EpicView({ id, tick }) {
  const epic = useResource(read("epic", { id }), tick);
  return html`<section class="tasks-epic" data-test="epic-view">
    <p><a href=${viewHref("epics")}>← Épicos</a></p>
    <${ResourceView} resource=${epic}>${(e) => html`
      <header class="spec-head"><h2 data-test="epic-title">#${e.id} ${e.title}</h2>
        ${e.level ? html`<span class="chip" data-test="epic-level">${LEVEL_WORD[e.level] || e.level}</span>` : null}<${StageChip} stage=${e.stage} /></header>
      <p data-test="progress">${e.progress.done}/${e.progress.total} feitos · ${e.progress.blocked} bloqueados · ${e.progress.ready} prontos
        ${e.critical_path.length ? html` · caminho crítico ${e.critical_path.join(" → ")}` : null}</p>
      <div class="graph-scroll"><${EpicGraph} epic=${e} /></div>
      <${Malformed} lines=${e.malformedTasks} />
      <table class="members" data-test="members"><thead><tr><th>Membro</th><th>Spec</th><th>Onda</th><th>Estágio</th><th>Depois de</th><th>Estado</th></tr></thead>
        <tbody>${e.members.map((m) => html`<tr data-member=${m.label} class=${m.blocked ? "blocked" : ""}>
          <td>${m.label} ${m.title}</td>
          <td>${m.spec ? html`<a href=${viewHref("spec:" + m.spec)}>#${m.spec}</a>` : "nenhuma"}</td>
          <td>${m.group || ""}</td><td>${STAGE_WORD[m.stage] || m.stage || m.status || ""}</td><td>${m.after.join(", ") || "nada"}</td>
          <td data-test="member-state">${m.blocked ? `■ bloqueado (espera ${m.waiting_on.join(", ") || "uma decisão"})` : m.done ? "✓ feito" : "aberto"}</td>
        </tr>`)}</tbody></table>
      <${Command} cli=${e.cli} />`}<//></section>`;
}

// ---- Decidir ---------------------------------------------------------------------------------------------------

export function DecideView({ tick }) {
  const [notice, setNotice] = useState(null);
  const [asking, setAsking] = useState(null);
  const [noting, setNoting] = useState("");
  const decide = useResource(read("decide"), tick);
  const done = (n) => { setNotice(n); setNoting(""); decide.reload(); };
  return html`<section data-test="decide-view">
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${ResourceView} resource=${decide} isEmpty=${(d) => !d.items.length} empty="Nada espera uma decisão.">${(d) => html`
      <ul class="decide-list">${d.items.map((item) => html`<li class="decide-item" data-spec=${item.spec} data-kind=${item.kind}>
        <div><a href=${viewHref("spec:" + item.spec)}>#${item.spec} ${item.title}</a>
          <span class="chip">${item.kind === "approval" ? "◕ aprovação" : "■ decisão"}</span>
          <span class="muted">${item.reason}</span></div>
        ${d.writable ? html`<div class="decide-actions">
          ${d.can_approve && item.actions.includes("approve") ? html`<button type="button" class="btn primary" data-test="decide-approve"
            onClick=${() => setAsking(item)}>Aprovar</button>` : null}
          <button type="button" class="btn" data-test="decide-note" onClick=${() => setNoting(noting === item.spec ? "" : item.spec)}>Nota</button>
        </div>` : null}
        ${noting === item.spec ? html`<${NoteForm} spec=${item.spec} onDone=${done} />` : null}
      </li>`)}</ul>
      ${asking ? html`<${Confirm} text=${approveText(asking.spec, asking.title)} action="Aprovar" onClose=${() => setAsking(null)}
        onConfirm=${async () => { try { await write("approve", { spec: asking.spec }); done({ kind: "ok", text: `#${asking.spec} aprovada.` }); } catch (e) { done(toNotice(e)); } }} />` : null}
      <${Command} cli=${d.cli} />`}<//></section>`;
}
