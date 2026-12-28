// O painel de detalhe, hospedado pelo shell ao lado da tela montada: a tela não é desmontada, e os seus filtros e a
// rolagem ficam. O item aberto é o `?d=<tipo>:<id>` do endereço; o shell o lê e diz como fechar.
import { html, useState, useEffect, useLayoutEffect, useRef, tr } from "/static/js/kit.js";
import { Detail } from "/static/js/detail.js";

// A largura, em pixels, fica num cookie do caminho do portal: só ela, e a página é quem a lê.
const COOKIE = "portal-detail-width";
const MIN = 360, DEFAULT = 480, STEP = 24;
const widest = () => Math.max(MIN, Math.min(960, (globalThis.innerWidth || 1440) - 600));    // o que sobra para a tela
const within = (width) => Math.round(Math.max(MIN, Math.min(widest(), width)));
const kept = () => {
  const found = new RegExp(`(?:^|; )${COOKIE}=(\\d+)`).exec(document.cookie || "");
  return found ? within(Number(found[1])) : DEFAULT;
};
const keep = (width) => {
  const path = (globalThis.location?.pathname || "/").replace(/[^/]*$/, "") || "/";
  document.cookie = `${COOKIE}=${width}; Path=${path}; Max-Age=31536000; SameSite=Strict`;
};

// A borda que se arrasta, com o mouse, o dedo ou as setas; a esquerda alarga o painel.
function Divider({ width, onChange }) {
  const from = useRef(null);
  const set = (next) => { const value = within(next); onChange(value); return value; };
  const keys = (event) => {
    const to = { ArrowLeft: width + STEP, ArrowRight: width - STEP, Home: MIN, End: widest() }[event.key];
    if (to === undefined || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    keep(set(to));
  };
  const down = (event) => {
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    from.current = { x: event.clientX, width, last: width };
  };
  const move = (event) => { if (from.current) from.current.last = set(from.current.width + from.current.x - event.clientX); };
  const up = () => {
    if (from.current) keep(from.current.last);
    from.current = null;
  };
  return html`<div class="detail-divider" data-test="detail-divider" role="separator" aria-orientation="vertical" tabindex="0"
    aria-label=${tr("Largura do detalhe")} aria-valuenow=${width} aria-valuemin=${MIN} aria-valuemax=${widest()}
    onKeyDown=${keys} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}></div>`;
}

const isText = (node) => node && typeof node.value === "string" && node.value !== "";

export function Panel({ target, close, tick, wrote }) {
  const box = useRef(null);
  const [width, setWidth] = useState(kept);
  // A tela ao lado do painel fica mais estreita e mais alta. Sem isto o navegador desloca a rolagem dela ao abrir e ao
  // fechar; ao fechar, só volta a ancorar depois que a tela se redesenhou.
  useLayoutEffect(() => {
    const root = document.documentElement?.style;
    if (!root) return undefined;
    root.overflowAnchor = "none";
    return () => {
      const free = () => { if (!document.querySelector(".detail")) root.overflowAnchor = ""; };
      (globalThis.requestAnimationFrame || ((run) => run()))(() => (globalThis.requestAnimationFrame || ((run) => run()))(free));
    };
  }, []);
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
    aria-label=${tr("Detalhe")} tabindex="-1" ref=${box} style=${{ "--detail-width": width + "px" }}>
    <${Divider} width=${width} onChange=${setWidth} />
    <div class="detail-scroll">
      <button type="button" class="btn btn-small detail-close" data-test="detail-close" onClick=${close}
        aria-label=${tr("Fechar o detalhe")} title=${tr("Fechar o detalhe")}>×</button>
      <${Detail} target=${target} tick=${tick} wrote=${wrote} />
    </div></aside>`;
}
