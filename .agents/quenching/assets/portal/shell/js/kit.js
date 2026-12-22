// O kit comum do portal (porte de bricksmith static/js/kit.js): a base de componentes vendorizada, o cliente da API,
// o hook de carga e a biblioteca de estados. As telas importam só daqui ("/static/js/kit.js"), então toda tela parece
// e falha do mesmo jeito. Dado é escrito como texto (escapado pelo Preact), nunca como markup; um estado sempre leva
// a sua palavra, nunca só a cor.
import {
  html, render, useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo,
} from "/static/vendor/htm-preact-standalone.module.js";

export { html, render, useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo };

export const STATES = ["ok", "unknown", "running", "attention", "critical"];
const SYMBOL = { ok: "✓", unknown: "?", running: "↻", attention: "!", critical: "✕" };
const WORD = { ok: "ok", unknown: "desconhecido", running: "rodando", attention: "atenção", critical: "crítico" };

export class ApiError extends Error {
  constructor(message, status, offline = false, code = "", body = null) {
    super(message);
    this.status = status;
    this.offline = offline;
    this.code = code;
    this.body = body;
  }
}

// O último ETag e o dado de cada GET: um 304 do servidor devolve o dado guardado, e o polling não transfere nada
// quando nada mudou.
const validated = new Map();

// GET (ou POST com corpo JSON) de um caminho da API; uma recusa lança a sua mensagem, um servidor inalcançável lança
// offline.
export async function api(path, { method = "GET", body } = {}) {
  const headers = { accept: "application/json" };
  if (body !== undefined) headers["content-type"] = "application/json";
  const held = method === "GET" ? validated.get(path) : undefined;
  if (held) headers["if-none-match"] = held.etag;
  let reply;
  try {
    reply = await fetch(path, {
      method, credentials: "same-origin", cache: "no-store", headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("O servidor do portal não responde.", 0, true);
  }
  if (reply.status === 304 && held) return held.data;
  const text = await reply.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!reply.ok) {
    const message = reply.status === 401 ? "A sessão terminou: abra o portal de novo pelo link que `cq portal serve` imprimiu."
      : (data && (data.message || data.error)) || `O servidor respondeu ${reply.status}.`;
    throw new ApiError(message, reply.status, false, (data && data.code) || "", data);
  }
  const etag = reply.headers.get("etag");
  if (method === "GET" && etag) validated.set(path, { etag, data });
  return data;
}

// Um recurso: carrega quando `path` muda, recarrega em silêncio quando `tick` anda e mantém o dado na tela enquanto isso.
export function useResource(path, tick) {
  const [state, setState] = useState({ data: null, error: null, loading: Boolean(path) });
  const seq = useRef(0);
  const load = useCallback(async (silent) => {
    if (!path) return;
    const mine = ++seq.current;
    if (!silent) setState({ data: null, error: null, loading: true });
    try {
      const data = await api(path);
      if (mine === seq.current) setState({ data, error: null, loading: false });
    } catch (error) {
      if (mine === seq.current) setState((old) => ({ data: silent ? old.data : null, error, loading: false }));
    }
  }, [path]);
  useEffect(() => { load(false); }, [path]);
  useEffect(() => { if (tick) load(true); }, [tick]);
  return { ...state, reload: () => load(true) };
}

export function StateBadge({ state }) {
  const word = STATES.includes(state) ? state : "unknown";
  return html`<span class=${"state state-" + word} data-state=${word}>
    <span aria-hidden="true">${SYMBOL[word]}</span> ${WORD[word]}</span>`;
}

export function Loading({ text = "Carregando…" }) {
  return html`<div class="state-view loading" role="status" data-test="loading"><span class="spinner" aria-hidden="true"></span>${text}</div>`;
}

export function Empty({ text = "Nada aqui ainda." }) {
  return html`<div class="state-view empty" data-test="empty">${text}</div>`;
}

export function ErrorState({ error, retry }) {
  const text = typeof error === "string" ? error : (error && error.message) || "Algo deu errado.";
  return html`<div class="state-view error" role="alert" data-test="error">
    <strong>Erro</strong> ${text}
    ${retry ? html` <button type="button" class="btn" onClick=${retry}>Tentar de novo</button>` : null}</div>`;
}

export function Offline({ retry }) {
  return html`<div class="state-view offline" role="alert" data-test="offline">
    <strong>Offline</strong> O servidor do portal não responde; o que aparece pode estar desatualizado.
    ${retry ? html` <button type="button" class="btn" onClick=${retry}>Tentar de novo</button>` : null}</div>`;
}

// Escolhe o estado de um recurso: carregando, offline, erro, vazio, ou os filhos (uma função do dado).
export function ResourceView({ resource, isEmpty, empty, children }) {
  if (resource.loading && !resource.data) return html`<${Loading} />`;
  if (resource.error && !resource.data) {
    return resource.error.offline ? html`<${Offline} retry=${resource.reload} />`
      : html`<${ErrorState} error=${resource.error} retry=${resource.reload} />`;
  }
  if (resource.data === null || (isEmpty && isEmpty(resource.data))) return html`<${Empty} text=${empty} />`;
  return typeof children === "function" ? children(resource.data) : children;
}

// De onde vem o dado de uma tela e o comando que responde a mesma pergunta; o shell põe isso em toda tela.
export function ScreenFooter({ panel }) {
  return html`<footer class="screen-footer" data-test="screen-footer">
    <span>Fonte: <strong data-test="source">${panel.source || "não declarada"}</strong></span>
    ${panel.cli ? html`<span>CLI: <code data-test="cli">${panel.cli}</code></span>` : null}
  </footer>`;
}
