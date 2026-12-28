// O que a tela Marcos, o Portfólio e o Gantt dividem: a escrita no painel e o formulário curto em diálogo (do kit). Cada
// escrita é um verbo do store; a tela recarrega depois.
import { html, useState, Dialog, api, FormDialog, detailHref, tr } from "/static/js/kit.js";

export { FormDialog };
export const BASE = "/api/panels/portfolio";
export const write = (name, body) => api(`${BASE}/${name}`, { method: "POST", body });
export const specHref = (id) => detailHref("spec", id);
// Escolhe o marco na tela "Marcos" e abre o painel dele.
export const milestoneHref = (id) => `#/portfolio/marcos/${encodeURIComponent(id)}?d=milestone:${encodeURIComponent(id)}`;

// "Novo marco", nas telas Marcos e Projeto. Com `project`, o marco nasce ligado a ele; a ligação recusada deixa o marco
// criado, que o diálogo nomeia e liga de novo.
export function MilestoneDialog({ project, onClose, onDone }) {
  const [name, setName] = useState("");
  const [due, setDue] = useState("");
  const [formKey] = useState(() => crypto.randomUUID());   // reenviar este formulário não cria outro marco
  const [made, setMade] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (write_) => {
    setBusy(true);
    try {
      onDone(await write_());
      onClose();
    } catch (e) {
      setError(e.message);
      if (e.body && e.body.created) { setMade(e.body.created[0]); onDone(null); }
      setBusy(false);
    }
  };
  const save = (event) => {
    event.preventDefault();
    send(() => write("milestone-new", { name, due, form_key: formKey, ...(project ? { project: project.id } : {}) }));
  };
  const relink = () => send(async () => {
    await write("project-link", { project: project.id, add_milestones: [made] });
    return { milestone: made, project: project.id };
  });
  return html`<${Dialog} title=${tr("Novo marco")} onClose=${onClose} test="form">
    <form class="form" onSubmit=${save}>
      <label>${tr("Nome")}<input name="name" value=${name} maxlength="200" required onInput=${(e) => setName(e.target.value)} /></label>
      <label>${tr("Data")}<input type="date" name="due" value=${due} required onInput=${(e) => setDue(e.target.value)} /></label>
      ${project ? html`<p class="note">${tr("Começa no projeto {name}.", { name: project.name })}</p>` : null}
      ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
      <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
        ${made ? html`<button type="button" class="btn" disabled=${busy} data-test="milestone-relink" onClick=${relink}>${tr("Ligar ao projeto de novo")}</button>` : null}
        <button type="submit" class="btn primary" disabled=${busy || Boolean(made) || !name.trim() || !due}>${tr("Criar")}</button></div>
    </form><//>`;
}
