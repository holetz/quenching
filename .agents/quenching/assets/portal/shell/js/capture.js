// O diálogo de "Nova story", que o Board e o Portfólio abrem. A escrita é a captura do painel Tarefas, e quem abre o
// diálogo diz o que mostra depois: `onDone(resposta, nomeDoProjeto)`, ou `onDone(null)` quando a spec nasceu fora do
// projeto pedido.
import { html, useState, Dialog, projectLabel, api } from "/static/js/kit.js";
// direto de words.js: o kit reexporta este módulo
import { tr } from "/static/js/words.js";

const write = (name, body) => api(`/api/panels/tarefas/${name}`, { method: "POST", body });

export function CaptureDialog({ subjects, defaultSubject, project, onClose, onDone }) {
  // Com o board filtrado por um projeto, começar nele é uma escolha à vista: marcada só quando está ativo.
  const [inProject, setInProject] = useState(Boolean(project && project.state === "active"));
  const [made, setMade] = useState(false);   // criada, mas fora do projeto: o formulário não é enviado de novo
  const [subject, setSubject] = useState(defaultSubject);
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [formKey] = useState(() => crypto.randomUUID());   // reenviar este formulário não cria outra spec
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const done = await write("capture", { title, problem, subject, form_key: formKey,
        ...(project && inProject ? { project: project.id } : {}) });
      onDone(done, project && project.name);
      onClose();
    } catch (e) {
      setError(e.message);
      if (e.body && e.body.created) { setMade(true); onDone(null); }
      setBusy(false);
    }
  };
  return html`<${Dialog} title=${tr("Nova story")} onClose=${onClose} test="capture">
    <form onSubmit=${save} class="form">
      <label>${tr("Título")}<input value=${title} maxlength="200" required data-test="capture-title"
        onInput=${(e) => setTitle(e.target.value)} /></label>
      ${subjects.length ? html`<label>${tr("Assunto")}<select value=${subject} required data-test="capture-subject"
        onChange=${(e) => setSubject(e.target.value)}><option value="">${tr("Escolha")}</option>
        ${subjects.map((s) => html`<option value=${s.id}>${s.name}</option>`)}</select></label>` : null}
      <label>${tr("Problema")}<textarea rows="5" value=${problem} required data-test="capture-problem"
        onInput=${(e) => setProblem(e.target.value)}></textarea></label>
      ${project ? html`<label class="check"><input type="checkbox" checked=${inProject} data-test="capture-project"
        onChange=${(e) => setInProject(e.target.checked)} />${tr("Começar no projeto {name}", { name: projectLabel(project) })}</label>` : null}
      ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
      <div class="dialog-actions">
        <button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
        <button type="submit" class="btn primary" disabled=${busy || made || !title.trim() || !problem.trim() || (subjects.length > 0 && !subject)} data-test="capture-save">${tr("Criar")}</button></div>
    </form><//>`;
}
