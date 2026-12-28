// A revisão antes de gravar: as linhas que mudam em cada arquivo, o que cada camada quer dizer e o que não foi aceito. A
// gravação leva a versão de cada arquivo que esta revisão mostrou; se um deles mudou, nada é gravado e ela é refeita. Desfazer
// uma alteração aqui também a refaz, e até lá não há o que confirmar.
import { html, api, useState, useEffect, useRef, Dialog, Loading, tr } from "/static/js/kit.js";
import { LAYER, changesOf, slot } from "/static/screens/configuracao/model.js";

const MEANS = {
  user: tr("Vale em todos os seus repositórios desta máquina, fora do git."),
  project: tr("Entra no git: faça commit e abra um PR para o time receber."),
  branch: tr("Vai direto para a branch do store no remoto, e vale para o time."),
  local: tr("Fica só neste checkout, fora do git."),
};

export function Review({ path, items, staged, onDrop, onClose, onWritten }) {
  const [read, setRead] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const changes = changesOf(staged), key = JSON.stringify(changes);
  const seen = read && read.key === key ? read : null;
  const look = async (live = () => true) => {
    try {
      const said = await api(path, { method: "POST", body: { changes }, quiet: true });
      if (live()) setRead({ ...said, key });
    } catch (e) { if (live()) { setRead(null); setError(e.message); } }
  };
  useEffect(() => {
    let live = true;
    if (changes.length) look(() => live); else onClose();
    return () => { live = false; };
  }, [key]);
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const said = await api(path, { method: "POST", body: { changes, confirm: true, versions: Object.fromEntries(seen.files.map((f) => [f.layer, f.version])) } });
      onWritten(said.written);
    } catch (e) {
      const done = (e.body && e.body.changed) || [];
      setError((e.body && e.body.message) || e.message);
      setBusy(false);
      if (done.length) onWritten(done, true); else look();
    }
  };
  // fechada no meio de uma gravação, a revisão deixaria editar o que já foi enviado
  sending.current = busy;
  const close = () => { if (!sending.current) onClose(); };
  const errors = seen ? seen.errors : [];
  return html`<${Dialog} title=${tr("Revisar alterações")} onClose=${close} test="cfg-review">
    <p class="note">${tr("Nada foi gravado ainda.")}</p>
    ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
    ${errors.length ? html`<ul class="cfg-errors" data-test="cfg-errors">${errors.map((e) => html`<li key=${slot(e.key, e.layer)}><strong>${items[e.key] ? items[e.key].words.title : e.key}</strong> · ${LAYER[e.layer]}: ${e.message}
      ${e.detail ? html` <code>${e.detail}</code>` : null} <button type="button" class="cfg-link" disabled=${busy} onClick=${() => onDrop(slot(e.key, e.layer))}>${tr("Desfazer")}</button></li>`)}</ul>` : null}
    ${!seen && !error ? html`<${Loading} text=${tr("Lendo os arquivos…")} />` : null}
    ${seen ? seen.files.map((file) => html`<section class="cfg-file" key=${file.layer} data-test="cfg-file" data-layer=${file.layer}>
      <h3>${LAYER[file.layer]}</h3><p class="note"><code>${file.path}</code> ${file.new ? tr("O arquivo será criado.") + " " : ""}${MEANS[file.layer]}</p>
      <pre class="cfg-diff" tabindex="0" aria-label=${tr("Linhas que mudam em {path}", { path: file.path })}>${file.lines.map((line, i) => html`<span key=${i} class=${line.op === "+" ? "add" : line.op === "-" ? "del" : line.op === "@" ? "gap" : ""}>${line.op === "@" ? "⋯" : line.op + " " + line.text}${"\n"}</span>`)}</pre>
      <ul class="cfg-undo">${changes.filter((c) => c.layer === file.layer && !errors.some((e) => e.key === c.key && e.layer === c.layer)).map((c) => html`<li key=${c.key}><span>${items[c.key] ? items[c.key].words.title : c.key}</span>
        <button type="button" class="cfg-link" disabled=${busy} onClick=${() => onDrop(slot(c.key, c.layer))}>${tr("Desfazer")}</button></li>`)}</ul></section>`) : null}
    ${seen && !seen.files.length && !errors.length ? html`<p>${tr("Os arquivos já têm estes valores: não há o que gravar.")}</p>` : null}
    <div class="dialog-actions"><button type="button" class="btn" disabled=${busy} onClick=${close}>${tr("Voltar")}</button>
      <button type="button" class="btn primary" disabled=${busy || !seen || errors.length > 0 || !seen.files.length} onClick=${save}>${busy ? tr("Gravando…") : tr("Gravar")}</button></div><//>`;
}
