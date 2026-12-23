// O que a tela Marcos, o Portfólio e o Gantt dividem: a escrita no painel e o formulário curto em diálogo. Cada escrita
// é um verbo do store; a tela recarrega depois.
import { html, useState, api, Dialog } from "/static/js/kit.js";

export const BASE = "/api/panels/portfolio";
export const write = (name, body) => api(`${BASE}/${name}`, { method: "POST", body });
export const specHref = (id) => "#/tarefas/" + encodeURIComponent("spec:" + id);
export const milestoneHref = (id) => "#/portfolio/marcos/" + encodeURIComponent(id);

// `fields`: `[{name, label, type, options?, value?}]`. Uma recusa fica escrita no diálogo.
export function FormDialog({ title, fields, action, onClose, onSubmit, note }) {
  const [values, setValues] = useState(Object.fromEntries(fields.map((f) => [f.name, f.value || ""])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (name) => (event) => setValues({ ...values, [name]: event.target.value });
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      await onSubmit(values);
      onClose();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };
  return html`<${Dialog} title=${title} onClose=${onClose} test="form">
    <form class="form" onSubmit=${save}>
      ${fields.map((f) => html`<label key=${f.name}>${f.label}${f.options
        ? html`<select value=${values[f.name]} onChange=${set(f.name)} required><option value="">Escolha…</option>
            ${f.options.map(([id, text]) => html`<option value=${id}>${text}</option>`)}</select>`
        : f.type === "textarea" ? html`<textarea rows="4" value=${values[f.name]} onInput=${set(f.name)} required></textarea>`
        : html`<input type=${f.type || "text"} value=${values[f.name]} onInput=${set(f.name)} required />`}</label>`)}
      ${note ? html`<p class="note">${note}</p>` : null}
      ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
      <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>Cancelar</button>
        <button type="submit" class="btn primary" disabled=${busy || fields.some((f) => !values[f.name])}>${action}</button></div>
    </form><//>`;
}
