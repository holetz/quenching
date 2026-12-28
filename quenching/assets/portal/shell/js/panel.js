// O painel de detalhe, hospedado pelo shell ao lado da tela montada: a tela não é desmontada, e os seus filtros e a
// rolagem ficam. O item aberto é o `?d=<tipo>:<id>` do endereço; o shell o lê e diz como fechar.
import { html, useEffect, useLayoutEffect, useRef, tr } from "/static/js/kit.js";
import { Detail } from "/static/js/detail.js";

const isText = (node) => node && typeof node.value === "string" && node.value !== "";

export function Panel({ target, close, tick, wrote }) {
  const box = useRef(null);
  // O foco volta para o que abriu o painel; o que saiu da tela deixa o foco no conteúdo.
  useLayoutEffect(() => {
    const before = document.activeElement;
    return () => {
      const back = before && before.isConnected && before !== document.body ? before : document.getElementById("main-content");
      if (back && typeof back.focus === "function") back.focus({ preventScroll: true });
    };
  }, []);
  useLayoutEffect(() => { box.current.focus({ preventScroll: true }); }, [target.kind, target.id]);
  useEffect(() => {
    // um Esc que é de um diálogo, de um menu do topo ou de um campo com texto não fecha o painel
    const keys = (event) => {
      if (event.key !== "Escape" || event.defaultPrevented || isText(event.target) || document.querySelector("[aria-modal=true], .top-menu")) return;
      close();
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [close]);
  return html`<aside class="detail" data-test="detail-panel" data-kind=${target.kind} data-item=${target.id}
    aria-label=${tr("Detalhe")} tabindex="-1" ref=${box}>
    <div class="detail-scroll">
      <button type="button" class="btn btn-small detail-close" data-test="detail-close" onClick=${close}
        aria-label=${tr("Fechar o detalhe")} title=${tr("Fechar o detalhe")}>×</button>
      <${Detail} target=${target} tick=${tick} wrote=${wrote} />
    </div></aside>`;
}
