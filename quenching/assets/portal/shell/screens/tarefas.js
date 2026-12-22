// A tela "Tarefas": o board de specs (colunas por estágio, filtros, rank por arrastar ou teclado, captura), uma spec,
// os épicos, um épico e o que espera uma decisão (porte de bricksmith static/screens/tasks.js). Vistas: "board"
// (padrão), "spec:<id>", "epics", "epic:<id>", "decide". As peças ficam em /static/screens/tarefas/ (a tela é servida
// em /screens/tarefas.js, então os imports são absolutos). Um movimento muda só o rank, depois de confirmar; um board
// que mudou desde a carga responde 409, mostrado e recarregado.
import { html, useState, useResource, ResourceView } from "/static/js/kit.js";
import {
  read, write, viewHref, StageChip, STAGE_WORD, Notice, toNotice, Dialog, Confirm, Command, SpecView, EpicsView,
  EpicView, DecideView,
} from "/static/screens/tarefas/detail.js";

const TABS = [["board", "Board"], ["epics", "Épicos"], ["decide", "Decidir"]];

function Tabs({ current }) {
  return html`<nav class="tabs" aria-label="Vistas de Tarefas">${TABS.map(([view, label]) => html`<a href=${viewHref(view)}
    aria-current=${current === view ? "page" : undefined} data-view=${view}>${label}</a>`)}</nav>`;
}

function Card({ card, index, count, writable, onMove, drag }) {
  return html`<li class=${"task-card" + (card.blocked ? " blocked" : "")} data-test="card" data-id=${card.id}
      draggable=${Boolean(writable)}
      onDragStart=${(e) => { e.dataTransfer.setData("text/plain", card.id); e.dataTransfer.effectAllowed = "move"; drag.start(card); }}
      onDragEnd=${() => drag.end()}
      onDragOver=${(e) => { if (drag.accepts(card)) e.preventDefault(); }}
      onDrop=${(e) => { e.preventDefault(); drag.drop(card); }}>
    <a class="card-title" href=${viewHref("spec:" + card.id)}><span class="muted">#${card.id}</span> ${card.title}</a>
    <div class="card-meta">
      ${card.type ? html`<span class="chip" title="tipo" data-test="type">${card.type}</span>` : null}
      ${card.complexity ? html`<span class="chip" title="complexidade">${card.complexity}</span>` : null}
      ${card.epic ? html`<span class="chip" title="épico">épico #${card.epic}</span>` : null}
      ${card.assignee ? html`<span class="chip" title="responsável">@${card.assignee}</span>` : null}
      ${card.blocked ? html`<span class="chip marker-blocked" data-test="blocked">■ bloqueada${card.waiting_on.length ? ` por ${card.waiting_on.join(", ")}` : ""}</span>` : null}
      ${card.malformed.length ? html`<span class="chip marker-blocked" data-test="malformed"
        title=${card.malformed.map((m) => `linha ${m.line}: ${m.text}`).join("\n")}>■ ${card.malformed.length} linha(s) fora da gramática</span>` : null}
      ${card.claimed ? html`<span class="chip marker-claimed" data-test="claimed">◆ reservada por ${card.claimed}</span>` : null}
      ${card.tags.map((t) => html`<span class="chip tag">${t}</span>`)}
    </div>
    ${writable ? html`<div class="card-moves">
      <button type="button" class="btn btn-small" disabled=${index === 0} aria-label=${`Subir a #${card.id}`}
        data-test="move-up" onClick=${() => onMove(card, -1)}>↑</button>
      <button type="button" class="btn btn-small" disabled=${index === count - 1} aria-label=${`Descer a #${card.id}`}
        data-test="move-down" onClick=${() => onMove(card, 1)}>↓</button></div>` : null}
  </li>`;
}

function Filters({ data, filters, setFilters }) {
  const [text, setText] = useState(filters.q);
  const submit = (e) => { e.preventDefault(); setFilters({ ...filters, q: text.trim() }); };
  return html`<form class="filters" onSubmit=${submit} data-test="filters">
    <label>Épico <select value=${filters.epic} data-test="filter-epic"
        onChange=${(e) => setFilters({ ...filters, epic: e.target.value })}>
      <option value="">Todos</option>
      ${data.epics.map((e) => html`<option value=${e.id}>#${e.id} ${e.title}</option>`)}</select></label>
    ${data.tags.length ? html`<label>Tag <select value=${filters.tag} data-test="filter-tag"
        onChange=${(e) => setFilters({ ...filters, tag: e.target.value })}>
      <option value="">Todas</option>${data.tags.map((t) => html`<option value=${t}>${t}</option>`)}</select></label>` : null}
    ${data.types.length ? html`<label>Tipo <select value=${filters.type} data-test="filter-type"
        onChange=${(e) => setFilters({ ...filters, type: e.target.value })}>
      <option value="">Todos</option>${data.types.map((t) => html`<option value=${t.id}>${t.name}</option>`)}</select></label>` : null}
    <label>Texto <input type="search" value=${text} placeholder="título ou #id" data-test="filter-text"
      onInput=${(e) => setText(e.target.value)} /></label>
    <button type="submit" class="btn">Filtrar</button>
    <span class="muted" data-test="shown">${data.shown} de ${data.total} specs</span>
  </form>`;
}

function CaptureDialog({ subjects, defaultSubject, onClose, onDone }) {
  const [subject, setSubject] = useState(defaultSubject);
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const done = await write("capture", { title, problem, subject });
      onDone({ kind: "ok", text: `Criada a #${done.spec}.`, href: viewHref("spec:" + done.spec) });
      onClose();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };
  return html`<${Dialog} title="Nova spec" onClose=${onClose} test="capture">
    <form onSubmit=${save} class="capture-form">
      <label>Título<input value=${title} maxlength="200" required data-test="capture-title"
        onInput=${(e) => setTitle(e.target.value)} /></label>
      ${subjects.length ? html`<label>Assunto<select value=${subject} required data-test="capture-subject"
        onChange=${(e) => setSubject(e.target.value)}><option value="">Escolha</option>
        ${subjects.map((s) => html`<option value=${s.id}>${s.name}</option>`)}</select></label>` : null}
      <label>Problema<textarea rows="5" value=${problem} required data-test="capture-problem"
        onInput=${(e) => setProblem(e.target.value)}></textarea></label>
      ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
      <div class="dialog-actions">
        <button type="submit" class="btn primary" disabled=${busy || !title.trim() || !problem.trim() || (subjects.length > 0 && !subject)} data-test="capture-save">Criar</button>
        <button type="button" class="btn" onClick=${onClose}>Cancelar</button></div>
    </form><//>`;
}

const PLACE = { before: "antes da", after: "depois da" };

function Board({ tick }) {
  const [filters, setFilters] = useState({ epic: "", tag: "", type: "", q: "" });
  const [notice, setNotice] = useState(null);
  const [asking, setAsking] = useState(null);
  const [capturing, setCapturing] = useState(false);
  const [dragging, setDragging] = useState(null);
  const board = useResource(read("board", filters), tick);
  const data = board.data;

  const ask = (card, target, place) => setAsking({ card, target, place });
  const move = (column, card, delta) => {
    const index = column.cards.findIndex((c) => c.id === card.id);
    const target = column.cards[index + delta];
    if (target) ask(card, target, delta < 0 ? "before" : "after");
  };
  const columnOf = (card) => data.columns.find((c) => c.cards.some((x) => x.id === card.id));
  const drag = {
    start: (card) => setDragging(card),
    end: () => setDragging(null),
    accepts: (card) => Boolean(dragging && dragging.id !== card.id && columnOf(dragging) === columnOf(card)),
    drop: (target) => {
      if (!dragging || dragging.id === target.id || columnOf(dragging) !== columnOf(target)) return;
      const cards = columnOf(target).cards;
      const from = cards.findIndex((c) => c.id === dragging.id);
      const to = cards.findIndex((c) => c.id === target.id);
      ask(dragging, target, from < to ? "after" : "before");
      setDragging(null);
    },
  };
  const confirmMove = async () => {
    const { card, target, place } = asking;
    try {
      await write("rank", { spec: card.id, [place]: target.id, version: data.version });
      setNotice({ kind: "ok", text: `#${card.id} movida para ${PLACE[place]} #${target.id}.` });
    } catch (error) {
      setNotice(toNotice(error));
    }
    board.reload();
  };

  return html`<section class="tasks-board" data-test="board">
    <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
    <${ResourceView} resource=${board}>${(d) => html`
      <div class="board-bar">
        <${Filters} data=${d} filters=${filters} setFilters=${setFilters} />
        ${d.writable ? html`<button type="button" class="btn primary" data-test="capture-open"
          onClick=${() => setCapturing(true)}>Nova spec</button>` : html`<span class="muted" data-test="read-only">Só leitura: ${d.store}</span>`}
      </div>
      <div class="columns">${d.columns.filter((c) => c.cards.length || ["captured", "ready", "approved", "executing"].includes(c.stage))
        .map((column) => html`<section class="column" data-test="column" data-stage=${column.stage}
            aria-label=${`${STAGE_WORD[column.stage] || column.stage}: ${column.cards.length} specs`}>
          <h3><${StageChip} stage=${column.stage} /> <span class="muted">${column.cards.length}</span></h3>
          ${column.cards.length ? html`<ol class="cards">${column.cards.map((card, i) => html`<${Card} card=${card} index=${i}
              count=${column.cards.length} writable=${d.writable} drag=${drag}
              onMove=${(c, delta) => move(column, c, delta)} />`)}</ol>` : html`<p class="muted">Nenhuma.</p>`}
        </section>`)}</div>
      <${Command} cli=${d.cli} />`}<//>
    ${asking ? html`<${Confirm} action="Mover" onClose=${() => setAsking(null)} onConfirm=${confirmMove}
      text=${`Mover a #${asking.card.id} para ${PLACE[asking.place]} #${asking.target.id}? Isso muda só o rank; o estágio segue ${STAGE_WORD[asking.card.stage] || asking.card.stage}.`} />` : null}
    ${capturing && data ? html`<${CaptureDialog} subjects=${data.subjects} defaultSubject=${data.default_subject} onClose=${() => setCapturing(false)} onDone=${(n) => { setNotice(n); board.reload(); }} />` : null}
  </section>`;
}

export default function TarefasScreen({ view, tick }) {
  const [name, arg] = (view || "board").split(/:(.*)/s);
  let body;
  if (name === "spec" && arg) body = html`<${SpecView} id=${arg} tick=${tick} key=${arg} />`;
  else if (name === "epic" && arg) body = html`<${EpicView} id=${arg} tick=${tick} key=${arg} />`;
  else if (name === "epics") body = html`<${EpicsView} tick=${tick} />`;
  else if (name === "decide") body = html`<${DecideView} tick=${tick} />`;
  else body = html`<${Board} tick=${tick} />`;
  const tab = name === "spec" ? "board" : name === "epic" ? "epics" : TABS.some(([v]) => v === name) ? name : "board";
  return html`<div class="tasks" data-test="tarefas" data-view=${name}><${Tabs} current=${tab} />${body}</div>`;
}
