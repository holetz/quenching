// A tela "Início": um cartão por painel (estado, quantos esperam, fonte) e a "Minha fila", a fila única mesclada da caixa
// de entrada de cada painel montado, com filtro por painel e a ação primária de cada item (porte de bricksmith
// static/screens/home.js). A ação é a escrita do painel dono, que continua passando pela política de papéis. O dado é
// o que o shell já serve em "/api/shell" (resumos e `inbox`); o texto nunca é markup.
import { html, useResource, ResourceView, useState, StateBadge, Empty, api } from "/static/js/kit.js";

const when = (iso) => (iso ? iso.replace("T", " ").replace("+00:00", " UTC") : "");

function Cards({ panels }) {
  return html`<ul class="home-cards" data-test="cards">${panels.map((p) => html`<li class="home-card" data-card=${p.id}>
    <a class="title" href=${"#/" + encodeURIComponent(p.id)}>${p.title}</a>
    <span><${StateBadge} state=${p.summary.state} />
      ${p.summary.waiting ? html` <span class="count" data-test="waiting" title="esperando uma pessoa">${p.summary.waiting}</span>` : null}</span>
    <span class="line">${p.summary.reason ? "Indisponível: " + p.summary.reason : p.summary.text}</span>
    <span class="source">Fonte: ${p.summary.source || p.source || "não declarada"}</span>
  </li>`)}</ul>`;
}

function Item({ item, titles, readOnly, done }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const action = item.action && item.action.write ? item.action : null;
  const run = async () => {
    setBusy(true);
    setError("");
    try {
      await api(`/api/panels/${encodeURIComponent(item.panel)}/${encodeURIComponent(action.write)}`, { method: "POST", body: action.body || {} });
      done();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return html`<li data-item=${item.id} data-panel-of=${item.panel}>
    <${StateBadge} state=${item.state} />
    <a class="title" href=${item.href || "#/" + item.panel}>${item.title}</a>
    <span class="panel-tag">${titles[item.panel] || item.panel}</span>
    <span class="note">${when(item.since)}</span>
    ${action ? html`<button type="button" class="btn btn-small" data-test="item-action" disabled=${busy || readOnly}
      title=${readOnly ? "O portal está em modo só leitura." : ""} onClick=${run}>${action.label || action.write}</button>` : null}
    ${error ? html`<span class="action-error" role="alert" data-test="action-error">${error}</span>` : null}
  </li>`;
}

function Queue({ panels, items, readOnly, done }) {
  const [panel, setPanel] = useState("");
  const titles = Object.fromEntries(panels.map((p) => [p.id, p.title]));
  const shown = items.filter((i) => !panel || i.panel === panel);
  const named = [...new Set(items.map((i) => i.panel))];
  return html`<section class="card" data-test="queue" aria-labelledby="queue-title">
    <h2 id="queue-title">Minha fila</h2>
    <div class="filters">
      <label>Painel <select data-test="filter-panel" value=${panel} onChange=${(e) => setPanel(e.target.value)}>
        <option value="">Todos os painéis</option>
        ${named.map((id) => html`<option value=${id}>${titles[id] || id}</option>`)}</select></label>
      <span class="note" data-test="queue-count">${shown.length} de ${items.length} esperando</span>
    </div>
    ${!items.length ? html`<${Empty} text="Nada espera por você." />`
      : shown.length ? html`<ul class="queue">${shown.map((i) => html`<${Item} key=${i.panel + "/" + i.id} item=${i} titles=${titles}
          readOnly=${readOnly} done=${done} />`)}</ul>`
      : html`<${Empty} text="Nenhum item corresponde ao filtro." />`}
  </section>`;
}

export default function Inicio({ panel, tick }) {
  const shell = useResource("/api/shell", tick);
  return html`<div class="home" data-test="home">
    <${ResourceView} resource=${shell}>${(data) => {
      const others = data.panels.filter((p) => p.id !== panel.id);
      return html`<section class="card" aria-labelledby="cards-title"><h2 id="cards-title">Painéis</h2>
          <${Cards} panels=${others} /></section>
        <${Queue} panels=${others} items=${data.inbox || []} readOnly=${data.read_only} done=${shell.reload} />`;
    }}<//>
  </div>`;
}
