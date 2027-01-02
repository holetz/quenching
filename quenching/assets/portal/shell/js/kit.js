// O kit comum do portal (porte de bricksmith static/js/kit.js): a base de componentes vendorizada, o cliente da API,
// o hook de carga e a biblioteca de estados. As telas importam só daqui ("/static/js/kit.js"), então toda tela parece
// e falha do mesmo jeito. Dado é escrito como texto (escapado pelo Preact), nunca como markup; um estado sempre leva
// a sua palavra, nunca só a cor.
import {
  html, render, useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo, useErrorBoundary,
} from "/static/vendor/htm-preact-standalone.module.js";
import { LANGUAGE, tr, trn } from "/static/js/words.js";
import { detailHref, consulting } from "/static/js/address.js";

export { html, render, useState, useEffect, useLayoutEffect, useRef, useCallback, useMemo, useErrorBoundary };
export { formatNumber, parseNumber, understood, whyNoBar } from "/static/js/numbers.js";
// `LANGUAGE` e `words` são do contrato: o idioma da página e as palavras da própria extensão. `tr` e `trn` são as frases
// do portal, com entrada no catálogo dele.
export { LANGUAGE, byText, words, tr, trn } from "/static/js/words.js";
// Os diálogos de projeto, usados pelo Board, pela página da spec e pela tela Projeto.
export { SpecProjects, heldThrough, ProjectForm, LinkDialog, RemoveDialog, linkWords, projectLabel, projectHref, NEW_PROJECT, STATE_WORD } from "/static/js/projects.js";
export { CaptureDialog } from "/static/js/capture.js";

export { detailHref, itemHref, carried, passes, setFilters } from "/static/js/address.js";
export { FilterBar, useFilters, applied } from "/static/js/filters.js";
export { Markdown, inline, safeHref } from "/static/js/markdown.js";
// As peças de uma spec e de um épico (painel de detalhe e telas).
export {
  read, write, viewHref, Notice, toNotice, madeNotice, floor, told, Confirm, NoteForm, NoteCard, approveText, Malformed, HEADING, TAB_SECTIONS, OVERVIEW, unreadOf, unreadNotes, Sections, unwrittenLine, taskWord, Tasks, Links, OpenFindings, addedLine, Findings, STEP, Steps, OKR_WORD, OKR_BASIS, OKR_LEFT, Okrs, PART, fixedLine, rangeLine, effortSides, PinDialog, EffortCard, RECORD, History, noteWrite, specWrites, Revoked, Decision, Trail, TabBar, clip, parts, ORDER, unreadCount, storiesTold, releasesTold, doneTold, doneOf, linesTold, stepOf, withSteps, NODE, GAP, LANE, EDGE, clamp, twoLines, rounded, laneOf, lanes, layout, nodeState, reveal, EpicGraph, Ties, BOTH, Member, daysLeft, range, Feature, FeatureDetail, Teams, NewChild, LANE_PART,
} from "/static/js/parts.js";

// A versão do contrato de painel e kit que uma extensão declara, a mesma de `quenching/portal/extension.py`: tirar ou
// mudar o que uma extensão usa daqui move o primeiro número, acrescentar move o segundo.
export const CONTRACT = "1.6";

// O conjunto de ícones, por nome: um traço de 24x24 cada um, escrito para este portal.
export const ICONS = {
  home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z",
  portfolio: "M3 8h18v12H3zM9 8V4h6v4M3 13h18",
  epic: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
  feature: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 16h7",
  story: "M6 3h9l4 4v14H6zM9 12h7M9 16h7",
  release: "M12 3c4 2 6 6 5 11l-3 3h-4l-3-3C6 9 8 5 12 3zM12 9h.01M9 17l-2 4M15 17l2 4",
  gantt: "M4 3v17h17M8 7h7M10 12h9M8 16h5",
  board: "M4 4h4v16H4zM10 4h4v9h-4zM16 4h4v6h-4z",
  marcos: "M12 3l5 6-5 6-5-6zM12 15v6M7 21h10",
  delivery: "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8",
  okr: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 12h.01",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 20a8 8 0 0 1 16 0",
  refresh: "M20 11a8 8 0 1 0-.7 5M20 4v7h-7",
  deploy: "M12 16V4M8 8l4-4 4 4M4 15v5h16v-5",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8v.01",
  book: "M12 6c-2-1.5-5-2-8-2v14c3 0 6 .5 8 2 2-1.5 5-2 8-2V4c-3 0-6 .5-8 2zM12 6v14",
  panel: "M4 5h16v14H4zM4 10h16",
  menu: "M4 6h16M4 12h16M4 18h16",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
  bell: "M6 9a6 6 0 0 1 12 0c0 6 2 8 2 8H4s2-2 2-8M10 21h4",
  sun: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 3v2M12 19v2M3 12h2M19 12h2M6 6l1 1M17 17l1 1M6 18l1-1M17 7l1-1",
  moon: "M20 14A8 8 0 0 1 10 4a8 8 0 1 0 10 10z",
  plus: "M12 5v14M5 12h14",
  chevron: "M6 9l6 6 6-6",
  notes: "M4 5h16v11H9l-5 4zM8 9h8M8 12h5",
  inbox: "M4 13l3-8h10l3 8v6H4zM4 13h5l1 2h4l1-2h5",
};

export function Icon({ name, size = 16, width = 1.8 }) {
  return html`<svg class="icon" width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width=${width} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${ICONS[name] || ICONS.panel} /></svg>`;
}

export const STATES = ["ok", "unknown", "running", "attention", "critical"];
const SYMBOL = { ok: "✓", unknown: "?", running: "↻", attention: "!", critical: "✕" };
const WORD = { ok: "ok", unknown: tr("desconhecido"), running: tr("rodando"), attention: tr("atenção"), critical: tr("crítico") };

export class ApiError extends Error {
  constructor(message, status, offline = false, code = "", body = null) {
    super(message);
    this.status = status;
    this.offline = offline;
    this.code = code;
    this.body = body;
  }
}

// As recusas dos verbos em português, pelo `code`; um código fora da lista mostra o texto que veio.
export const REFUSALS = {
  "sp-email-in-text": tr("O texto tem um e-mail. O store pode ser público: escreva sem e-mail."),
  "sp-directory-email": tr("O cadastro de pessoas não aceita e-mail aqui."),
  "sp-leak": tr("O texto parece ter um segredo, um dado pessoal ou um caractere invisível, e nada foi gravado."),
  "sp-write-unclosed-fence": tr("O texto abre um bloco de código e não fecha: feche o bloco."),
  "sp-write-mojibake": tr("O texto tem `?` no meio de palavras, sinal de acento perdido ao colar: confira."),
  "sp-bad-title": tr("O título tem um caractere de controle: digite-o de novo."),
  "sp-store-secret": tr("O texto parece ter um segredo (senha, chave ou token), e nada foi gravado."),
  "sp-sync-secret": tr("O texto parece ter um segredo (senha, chave ou token), e nada foi enviado."),
  "sp-identity-not-allowed": tr("O e-mail do seu git não está entre os permitidos para este store."),
  "sp-identity-allowlist-invalid": tr("A lista de e-mails permitidos deste projeto está inválida."),
  "sp-role-forbidden": tr("O seu papel não permite esta ação."),
  "sp-role-policy-malformed": tr("A política de papéis deste projeto está inválida."),
  "sp-unknown-milestone": tr("Este marco não existe no store."),
  "sp-unknown-project": tr("Este projeto não existe no store."),
  "sp-milestone-gone": tr("Uma spec pendente cita um marco que já não existe: tire a citação antes de enviar."),
  "sp-unknown-id": tr("Esta spec não existe no store."),
  "sp-note-no-reader": tr("A sua identidade do git não está em specs.people: nada pode ser marcado como lido."),
  "sp-note-unknown": tr("Esta nota não existe no store."),
  "sp-write-nested-heading": tr("O texto tem uma linha que abriria outra seção: use `###` ou tire os `#`."),
  "sp-read-only": tr("As escritas estão desligadas neste portal."),
  "sp-git-read-only": tr("O store é só leitura aqui."),
  "sp-git-stale-write": tr("O store mudou depois da leitura: recarregue e tente de novo."),
  "sp-git-cas-exhausted": tr("O store mudou várias vezes durante a escrita: tente de novo."),
  "sp-git-pending-unclosed": tr("O remoto recebeu o envio, mas o git não fechou o registro local das escritas pendentes. Rode `cq specs push` no terminal: ele diz o motivo; um `.lock` antigo se apaga quando nenhum git está rodando."),
  "sp-git-fetch-failed": tr("O remoto não respondeu."),
  "sp-git-push-failed": tr("O remoto recusou o envio ou não respondeu; veja o motivo com `cq specs push` no terminal."),
  "sp-git-push-transport-retried": tr("A conexão com o remoto caiu durante o envio."),
  "sp-portal-auth": tr("O remoto pede uma credencial, e o envio em segundo plano não pergunta: guarde-a num credential helper ou no agente ssh, ou envie com `cq specs push`."),
  "sp-portal-refused": tr("Um hook do remoto recusou o envio."),
  "sp-portal-no-caller": tr("A sua sessão terminou: abra o portal de novo pelo endereço de onde ele é servido."),
  "sp-portal-not-opened": tr("Quem serve este portal não abriu esta escrita para ninguém."),
  "sp-portal-not-allowed": tr("Quem serve este portal não autorizou você a fazer isto."),
};
// A de papel vem do servidor quando ele a escreveu: é a frase que diz quem pode.
export const refusalText = (code, message) => (code === "sp-role-forbidden" && message ? message
  : Object.hasOwn(REFUSALS, code || "") ? REFUSALS[code] : message || "");

// O último ETag e o dado de cada GET: uma tela já vista aparece na hora com ele, e um 304 do servidor o confirma sem
// transferir nada.
const validated = new Map();
// Os GET em curso: duas partes da página que pedem o mesmo caminho dividem um pedido.
const asked = new Map();

// GET (ou POST com corpo JSON) de um caminho da API; uma recusa lança a sua mensagem, um servidor inalcançável lança
// offline. `quiet` é um POST que não grava nada no store.
export function api(path, { method = "GET", body, quiet = false } = {}) {
  if (method !== "GET") return request(path, method, body, quiet);
  if (!asked.has(path)) {
    const mine = request(path, method).finally(() => { if (asked.get(path) === mine) asked.delete(path); });
    asked.set(path, mine);
  }
  return asked.get(path);
}

// Uma leitura que a rede cortou, no pedido ou no meio do corpo, é pedida mais uma vez depois desta pausa. Uma escrita
// nunca: a primeira pode ter chegado ao servidor.
const RETRY_MS = 200;
const unreachable = () => new ApiError(tr("O servidor do portal não responde."), 0, true);

async function answered(path, init) {
  const once = async () => {
    const reply = await fetch(path, init);
    return { reply, text: init.method === "GET" && reply.status !== 304 ? await reply.text() : "" };
  };
  try {
    return await once();
  } catch (error) {
    if (init.method !== "GET") throw error;
    await new Promise((done) => { setTimeout(done, RETRY_MS); });
    return once();
  }
}

async function request(path, method, body, quiet) {
  const headers = { accept: "application/json", "x-quenching-language": LANGUAGE };
  if (body !== undefined) headers["content-type"] = "application/json";
  const held = method === "GET" ? validated.get(path) : undefined;
  if (held) headers["if-none-match"] = held.etag;
  let reply, text;
  try {
    ({ reply, text } = await answered(path, {
      method, credentials: "same-origin", cache: "no-store", headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    }));
  } catch {
    throw unreachable();
  }
  if (reply.status === 304 && held) return held.data;
  if (method !== "GET") {
    asked.clear();            // uma leitura pedida antes da escrita não responde por quem pede depois dela
    if (!quiet) changed();    // uma escrita muda o que o shell conta e o que falta enviar
    try { text = await reply.text(); } catch { throw unreachable(); }
  }
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!reply.ok) {
    const message = reply.status === 401 && !(data && data.code === "sp-portal-no-caller") ? tr("A sessão terminou: abra o portal de novo pelo link que `cq portal serve` imprimiu.")
      : (data && (data.created || data.partial) ? data.message : refusalText(data && data.code, data && (data.message || data.error)))
        || tr("O servidor respondeu {status}.", { status: reply.status });
    throw new ApiError(message, reply.status, false, (data && data.code) || "", data);
  }
  const etag = reply.headers.get("etag");
  if (method === "GET" && etag) validated.set(path, { etag, data });
  return data;
}

// Um recurso: carrega quando `path` muda, recarrega em silêncio quando `tick` anda e mantém o dado na tela enquanto isso.
// Um caminho já lido começa pelo dado guardado, sem esqueleto, e uma resposta igual não redesenha a tela. `readAt` é a
// hora (ms) da última leitura boa: uma releitura que falhou mantém o dado, e `Stale` diz de quando ele é.
const opened = (path) => {
  const held = validated.get(path);
  return { data: held ? held.data : null, error: null, loading: Boolean(path) && !held };
};
// As leituras desta página que estão em falha: um "Tentar de novo" pede todas de uma vez, não só a da parte em que está.
const failed = new Set();
export const retryFailed = () => {
  changed();      // a moldura é relida junto: o resumo de um painel falha dentro de uma resposta boa
  return Promise.all([...failed].map((again) => again()));
};
// `resource` pode não ser de `useResource`, então também é pedido pelo próprio `reload`; o pedido em curso é um só.
const retryAll = (resource) => Promise.all([resource.reload(), retryFailed()]);

export function useResource(path, tick) {
  const [state, setState] = useState(() => opened(path));
  const seq = useRef(0);
  const good = useRef(null);
  const shown = useRef(path);
  shown.current = path;
  const load = useCallback(async (silent) => {
    // Um `reload` guardado de um endereço que já saiu da tela não passa à frente da leitura do atual.
    if (!path || path !== shown.current) return;
    const mine = ++seq.current;
    const settle = (next) => { if (mine === seq.current) setState(next); };
    try {
      const data = await api(path);
      if (mine === seq.current) good.current = Date.now();
      settle((old) => (old.data === data && !old.error && !old.loading ? old : { data, error: null, loading: false }));
    } catch (error) {
      settle((old) => ({ data: silent ? old.data : null, error, loading: false }));   // ao abrir, o guardado não esconde a recusa
    }
  }, [path]);
  useEffect(() => {
    setState((old) => { const next = opened(path); return next.data === old.data && next.loading === old.loading ? old : next; });
    load(false);
  }, [path]);
  const seen = useRef(tick);      // o `tick` de quando a tela abriu já foi atendido pela abertura
  useEffect(() => { if (tick !== seen.current) { seen.current = tick; load(true); } }, [tick]);
  useEffect(() => {
    if (!state.error) return undefined;
    const again = () => load(true);
    failed.add(again);
    return () => failed.delete(again);
  }, [state.error, load]);
  return { ...state, readAt: good.current, reload: () => load(true) };
}

// ---- datas e idades -------------------------------------------------------------------------------------------

const two = (n) => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// O dia no idioma da página: "18.12" e "18.12.2025", ou "Dec 18" e "Dec 18, 2025". Mês e dia vêm com dois dígitos.
const written = (year, month, day) => (LANGUAGE === "en" ? `${MONTHS[month - 1]} ${Number(day)}${year ? ", " + year : ""}`
  : `${day}.${month}${year ? "." + year : ""}`);
// "18.12" (o ano só quando não é o corrente) de uma data ISO; o texto original quando não é uma data.
export function shortDate(iso) {
  const found = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!found) return iso || "";
  return written(Number(found[1]) === new Date().getFullYear() ? "" : found[1], found[2], found[3]);
}
// "18.12" de uma data a menos de um ano de hoje (a data de um marco), com o ano quando está mais longe.
export function dayMonth(iso) {
  const found = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!found) return iso || "";
  const far = Math.abs(new Date(+found[1], found[2] - 1, +found[3]) - Date.now()) > 300 * 86_400_000;
  return written(far ? found[1] : "", found[2], found[3]);
}
export function longDate(when) { return written(when.getFullYear(), two(when.getMonth() + 1), two(when.getDate())); }
export function clock(iso) {
  const when = new Date(iso);
  return Number.isNaN(when.getTime()) ? "" : `${two(when.getHours())}:${two(when.getMinutes())}`;
}
export function ago(days) {
  if (days === null || days === undefined) return "";
  if (days < 1) return tr("hoje");
  if (days < 14) return tr("há {days} d", { days });
  if (days < 61) return tr("há {n} sem", { n: Math.floor(days / 7) });
  return trn("há {n} meses@@one", "há {n} meses", Math.floor(days / 30));
}
export const daysSince = (iso) => {
  const found = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  return found ? Math.max(0, Math.floor((Date.now() - new Date(+found[1], found[2] - 1, +found[3])) / 86_400_000)) : null;
};
// "Onda 2 · Telas"; só "Onda 2" quando a onda não tem outro nome.
const NUMBERED = LANGUAGE === "en" ? /^(?:Onda|Wave) \d+$/ : /^Onda \d+$/;
export const waveName = (wave) => (wave.wave && !NUMBERED.test(wave.title) ? tr("Onda {wave} · {title}", { wave: wave.wave, title: wave.title }) : wave.title);
export const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// ---- componentes ---------------------------------------------------------------------------------------------

// A página de uma tela: a trilha, o título com o texto ao lado ou embaixo, as ações à direita e os blocos.
export function Page({ crumbs = [], title, aside, lead, actions, badges, children }) {
  return html`<div class="page">
    <nav class="crumbs" aria-label=${tr("Trilha")}>${crumbs.map((c, i) => {
      const last = i === crumbs.length - 1;
      return html`${i ? html`<span class="crumb-sep" aria-hidden="true">›</span>` : null}
        ${last ? html`<strong aria-current="page">${c.text}</strong>` : c.href ? html`<a href=${c.href}>${c.text}</a>` : html`<span>${c.text}</span>`}`;
    })}</nav>
    <div class="page-body">
      ${title ? html`<header class="page-head">
        <div class="page-title">${badges ? html`<div class="badges">${badges}</div>` : null}
          <h1>${title}</h1>${aside ? html`<span class="page-aside">${aside}</span>` : null}
          ${lead ? html`<p>${lead}</p>` : null}</div>
        ${actions ? html`<div class="page-actions">${actions}</div>` : null}</header>` : null}
      ${children}
    </div></div>`;
}

// Um cartão com título e, à direita, uma linha de apoio; `flush` tira o respiro para uma tabela ou lista encostar.
export function Card({ title, note, flush, tone, children, ...rest }) {
  return html`<section class=${"card" + (flush ? " card-flush" : "") + (tone ? " card-" + tone : "")} ...${rest}>
    ${title ? html`<header class="card-head"><h2>${title}</h2>${note ? html`<span class="note">${note}</span>` : null}</header>` : null}
    ${children}</section>`;
}

// Um número com o seu rótulo e a linha que o explica. `barLabel` é o que a barra diz quando as partes são só o que foi
// lido; sem ele, ela diz as quantidades como exatas.
// O número de um cartão: o "ao menos" de um piso vai pequeno ao lado, ou acima quando não cabe, e o número não quebra.
function Figure({ value }) {
  const floor = tr("ao menos {n}", { n: "" });
  return typeof value === "string" && value.startsWith(floor)
    ? html`<span class="kpi-floor">${floor.trim()}</span> <span class="num">${value.slice(floor.length)}</span>` : value;
}

// A série de um indicador numa linha pequena; os valores, semana a semana, vão no texto da imagem.
export function Spark({ series }) {
  const known = series.map((p, i) => [i, p.value, p.week]).filter(([, v]) => v !== null);
  const top = Math.max(1, ...known.map(([, v]) => v));
  const points = known.map(([i, v]) => `${((i / Math.max(series.length - 1, 1)) * 116 + 2).toFixed(1)},${(26 - (v / top) * 22).toFixed(1)}`);
  const said = tr("Por semana: {list}", { list: known.map(([, v, week]) => `${dayMonth(week)}: ${v}`).join(", ") });
  return html`<svg class="spark" data-test="spark" viewBox="0 0 120 28" role="img" aria-label=${said}><title>${said}</title>
    <polyline points=${points.join(" ")} fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
    ${points.length ? html`<circle cx=${points.at(-1).split(",")[0]} cy=${points.at(-1).split(",")[1]} r="2.5" fill="currentColor" />` : null}</svg>`;
}

// A ajuda de um cartão: um botão no canto, fora da ligação do cartão. O leitor de tela recebe o texto pela descrição do
// botão; quem enxerga o abre por ele, e Escape o fecha.
function KpiHelp({ label, text }) {
  const [open, setOpen] = useState(false);
  const [id] = useState(() => "kpi-help-" + Math.random().toString(36).slice(2));
  return html`<span class="kpi-help" onKeyDown=${(e) => { if (e.key === "Escape") setOpen(false); }}>
    <button type="button" aria-expanded=${open} aria-describedby=${id} aria-label=${tr("Sobre {label}", { label })} title=${tr("Sobre {label}", { label })}
      onClick=${() => setOpen(!open)}><${Icon} name="help" size=${15} /></button>
    <span id=${id} class=${open ? "kpi-help-text" : "sr-only"} role="note">${text}</span></span>`;
}

export function Kpi({ help, ...card }) {
  return help ? html`<div class="kpi-wrap"><${KpiCard} ...${card} /><${KpiHelp} label=${card.label} text=${help} /></div>` : html`<${KpiCard} ...${card} />`;
}

function KpiCard({ label, value, unit, text, bar, barLabel, waits, href, unread, retry, series, no_history: noHistory }) {
  // Um número não lido fica no lugar, sem ligação: um botão não vai dentro dela.
  if (unread) {
    return html`<div class="kpi" data-test="kpi"><span class="kpi-label">${label}</span>
      <span class="kpi-line"><span class="kpi-value"><${Figure} value=${value} /></span></span><${NotRead} reason=${unread} retry=${retry} /></div>`;
  }
  const body = html`<span class="kpi-label">${label}</span>
    <span class="kpi-line"><span class="kpi-value"><${Figure} value=${value} /></span>${unit ? html`<span class="kpi-unit">${unit}</span>` : null}</span>
    ${bar && bar.some(([, n]) => n > 0) ? html`<${SegBar} parts=${bar} label=${barLabel} thin />` : null}
    ${text ? html`<span class="kpi-text">${text}</span>` : null}
    ${series ? html`<${Spark} series=${series} />` : noHistory ? html`<span class="kpi-text" data-test="no-history">${tr("sem histórico")}</span>` : null}`;
  const name = "kpi" + (waits ? " kpi-waits" : "");
  return href ? html`<a class=${name} href=${href} data-test="kpi">${body}</a>` : html`<div class=${name} data-test="kpi">${body}</div>`;
}

export const SEGMENT_WORD = {
  done: tr("concluídas"), build: tr("em execução e revisão"), design: tr("capturadas e em desenho"), blocked: tr("bloqueadas"),
  unmerged: tr("sem merge"), todo: tr("por concluir"),
};
const SEGMENT_ONE = { done: tr("concluída"), blocked: tr("bloqueada") };
// A palavra de uma parte, no singular quando há uma só.
export const segmentWord = (name, n) => (n === 1 && SEGMENT_ONE[name]) || SEGMENT_WORD[name];

// Os painéis cujo resumo falhou ou veio parcial: o que eles contariam não é "nada". Um que ninguém configurou não falhou.
export const unreadPanels = (panels) => panels
  .filter(({ summary: s }) => !s.unset && (s.partial || (s.state === "unknown" && Boolean(s.reason)))).map((p) => p.title);

// Uma barra de partes proporcionais: `[[estado, quantidade]]`. As quantidades vão no rótulo, nunca só na cor.
export function SegBar({ parts, thin, label }) {
  const shown = parts.filter(([, n]) => n > 0);
  const text = label || shown.map(([name, n]) => `${n} ${segmentWord(name, n) || WORD[name] || name}`).join(", ") || tr("nada ainda");
  return html`<span class=${"segbar" + (thin ? " segbar-thin" : "")} role="img" aria-label=${text} title=${text}>
    ${shown.map(([name, n]) => html`<span class=${"seg seg-" + name} style=${{ flexGrow: n }}></span>`)}</span>`;
}

// O avanço de uma spec: a barra fina e "3/7".
export function Progress({ done, total, tone = "build", unit = "" }) {
  return html`<span class="progress"><span class="track"><span class=${"fill seg-" + tone}
    style=${{ width: (total ? Math.round((done / total) * 100) : 0) + "%" }}></span></span>
    <span class="num">${done}/${total}${unit ? " " + unit : ""}</span></span>`;
}

export function Pill({ tone = "neutral", children, ...rest }) {
  return html`<span class=${"pill tone-" + tone} ...${rest}>${children}</span>`;
}
export function Tag({ tone = "neutral", children, ...rest }) {
  return html`<span class=${"tag tone-" + tone} ...${rest}>${children}</span>`;
}

// O selo do tipo: hotfix cheio, defeito contornado em vermelho, os outros neutros. O nome é sempre escrito.
export function TypeTag({ id, name }) {
  if (!name) return null;
  const tone = id === "hotfix" ? "hotfix" : id === "defect" || id === "bug" ? "bug" : "outline";
  return html`<span class=${"tag type-" + tone} data-test="type" title=${tr("tipo")}>${name}</span>`;
}

export const LEVEL_WORD = { story: tr("Story"), feature: tr("Feature"), release: tr("Release"), epic: tr("Épico") };
export function LevelTag({ level }) {
  if (!LEVEL_WORD[level]) return null;
  return html`<span class=${"tag level-" + level} data-test="level">${LEVEL_WORD[level]}</span>`;
}

export const milestoneText = (m) => (m.due ? `${m.name} · ${dayMonth(m.due)}` : m.name);
export function MilestoneChip({ milestone }) {
  return html`<a class="chip-marco" data-test="milestone" href=${detailHref("milestone", milestone.id)}>${milestoneText(milestone)}</a>`;
}

// Um modal; Escape ou clique fora fecha sem escrever e o foco fica preso nele.
export function Dialog({ title, children, onClose, test = "dialog" }) {
  const box = useRef(null);
  useEffect(() => {
    const before = document.activeElement;
    const first = box.current && box.current.querySelector("input, textarea, select, button.primary");
    if (first) first.focus();
    const keys = (event) => {
      if (event.key === "Escape") { onClose(); return; }
      if (event.key !== "Tab" || !box.current) return;
      const stops = [...box.current.querySelectorAll("input, textarea, select, button")].filter((el) => !el.disabled);
      const edge = event.shiftKey ? stops[0] : stops[stops.length - 1];
      if (document.activeElement === edge) { event.preventDefault(); stops[event.shiftKey ? stops.length - 1 : 0].focus(); }
    };
    window.addEventListener("keydown", keys);
    return () => {
      window.removeEventListener("keydown", keys);
      if (before && before.isConnected && typeof before.focus === "function") before.focus();
    };
  }, []);
  return html`<div class="dialog-backdrop" onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="dialog" role="dialog" aria-modal="true" aria-label=${title} data-test=${test} ref=${box}>
      <h2>${title}</h2>${children}</div></div>`;
}

// Uma releitura pode mudar de lugar a linha em que está um campo, e mover o nó tira o foco dele: volta, com o cursor.
export function useKeptFocus(field) {
  const node = field.current;
  const at = node && document.activeElement === node ? [node.selectionStart, node.selectionEnd] : null;
  useLayoutEffect(() => {
    if (!at || document.activeElement === node || !node.isConnected) return;
    node.focus({ preventScroll: true });
    node.setSelectionRange(...at);
  });
}

// Um formulário curto em diálogo. `fields`: `[{name, label, type?, options?, value?, optional?, hint?}]`, onde `options`
// é `[[valor, texto]]`, `type` é o do `<input>` ou `textarea` e `hint(valor)` devolve `{text, invalid}` (ou null), escrito
// junto ao campo; um `invalid` segura o botão. `onSubmit(valores)` grava: se lançar, a mensagem fica no
// diálogo; senão ele chama `onClose`. O botão espera todo campo que não é `optional`.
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
      ${fields.map((f) => {
        const hint = f.hint ? f.hint(values[f.name]) : null;
        const about = f.hint ? "hint-" + f.name : undefined;
        const label = html`<label key=${f.name}>${f.label}${f.optional ? tr(" (opcional)") : ""}${f.options
          ? html`<select value=${values[f.name]} name=${f.name} onChange=${set(f.name)} required=${!f.optional}>
              <option value="">${f.optional ? "—" : tr("Escolha…")}</option>
              ${f.options.map(([id, text]) => html`<option value=${id} selected=${values[f.name] === id}>${text}</option>`)}</select>`
          : f.type === "textarea" ? html`<textarea rows="3" name=${f.name} value=${values[f.name]} onInput=${set(f.name)} required=${!f.optional}></textarea>`
          : html`<input type=${f.type || "text"} name=${f.name} value=${values[f.name]} onInput=${set(f.name)} required=${!f.optional}
              aria-describedby=${about} aria-invalid=${hint && hint.invalid ? "true" : undefined} />`}</label>`;
        return f.hint ? html`<div class="field-hinted" key=${f.name}>${label}
          <span class=${"note" + (hint && hint.invalid ? " field-invalid" : "")} id=${about} aria-live="polite">${hint ? hint.text : ""}</span></div>` : label;
      })}
      ${note ? html`<p class="note">${note}</p>` : null}
      ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
      <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
        <button type="submit" class="btn primary" disabled=${busy || fields.some((f) => (!f.optional && !values[f.name]) || (f.hint && (f.hint(values[f.name]) || {}).invalid))}>${action}</button></div>
    </form><//>`;
}

// Alternar entre poucas opções: `[[valor, texto, contagem?]]`.
export function Segmented({ label, options, value, onPick, test }) {
  return html`<span class="segmented" role="group" aria-label=${label} data-test=${test}>${options.map(([id, text, n]) => html`<button
    type="button" aria-pressed=${value === id} data-value=${id} onClick=${() => onPick(id)}>${text}${n === undefined ? null
      : html` <span class="count-soft">${n}</span>`}</button>`)}</span>`;
}

export function Select({ label, value, onPick, all, options, test }) {
  return html`<label class="field">${label} <select value=${value} data-test=${test} onChange=${(e) => onPick(e.target.value)}>
    ${all === undefined ? null : html`<option value="">${all}</option>`}
    ${options.map(([id, text, off]) => html`<option value=${id} disabled=${Boolean(off)}>${text}</option>`)}</select></label>`;
}

// Uma lista cuja escolha grava: nada acontece até o botão (ou Enter nele). Uma lista fechada muda com a seta ou com uma
// letra digitada, e gravar nisso gravaria o que a pessoa só estava percorrendo.
export function ApplyPick({ label, options, action, onApply, test }) {
  const [picked, setPicked] = useState("");
  const held = options.some(([id]) => id === picked) ? picked : "";
  const apply = (event) => {
    event.preventDefault();
    if (!held) return;
    setPicked("");
    onApply(held);
  };
  return html`<form class="apply-pick" onSubmit=${apply}><label class="field">${label} <select value=${held} data-test=${test} onChange=${(e) => setPicked(e.target.value)}>
    <option value="">${tr("Escolha…")}</option>${options.map(([id, text]) => html`<option value=${id}>${text}</option>`)}</select></label>
    <button type="submit" class="btn btn-small" disabled=${!held} aria-label=${`${action}: ${label}`} data-test=${test + "-apply"}>${action}</button></form>`;
}

// Uma lista suspensa de várias escolhas, `[[valor, texto]]`: um `details`, que o teclado abre e percorre sem script; Escape
// fecha e devolve o foco ao rótulo.
export function MultiPick({ label, options, chosen, onChange, test }) {
  const shut = (e) => {
    if (e.key !== "Escape" || !e.currentTarget.open) return;
    e.stopPropagation();
    e.currentTarget.open = false;
    e.currentTarget.querySelector("summary").focus();
  };
  return html`<details class="multi" data-test=${test} onKeyDown=${shut}><summary class="btn btn-small">${label}${chosen.length ? ` (${chosen.length})` : ""}</summary>
    <fieldset><legend class="sr-only">${label}</legend>${options.map(([id, text]) => html`<label key=${id}><input type="checkbox" checked=${chosen.includes(id)}
      onChange=${() => onChange(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id])} /> ${text}</label>`)}</fieldset></details>`;
}

export function SearchField({ label, value, onInput, test }) {
  return html`<label class="search"><${Icon} name="search" size=${15} width=${2} /><input type="search" aria-label=${label}
    placeholder=${label} value=${value} data-test=${test} onInput=${(e) => onInput(e.target.value)} /></label>`;
}

export const STEP_WORD = {
  triage: tr("Capturada"), design: tr("Desenho"), build: tr("Execução"), review: tr("Revisão"), done: tr("Concluída"), blocked: tr("Bloqueada"), unread: tr("Não lida"), unmerged: tr("Sem merge"),
  dropped: tr("Abandonada"),
};
const STEP_TONE = { build: "accent", review: "accent", done: "ok", blocked: "critical", unread: "attention", unmerged: "attention" };
export function StepPill({ step, prefix = "" }) {
  return html`<${Pill} tone=${STEP_TONE[step] || "neutral"} data-step=${step}>${prefix}${STEP_WORD[step] || tr("Sem spec")}<//>`;
}

// A saúde de um épico, a mesma palavra em toda tela; o motivo vem do painel.
export const HEALTH = { late: [tr("Atrasado"), "critical"], risk: [tr("Em risco"), "attention"], unread: [tr("Não julgada"), "neutral"],
  "on-time": [tr("No prazo"), "ok"], undated: [tr("Sem meta"), "neutral"] };

export function StateBadge({ state }) {
  const word = STATES.includes(state) ? state : "unknown";
  return html`<span class=${"state state-" + word} data-state=${word}>
    <span aria-hidden="true">${SYMBOL[word]}</span> ${WORD[word]}</span>`;
}

// ---- o que o papel permite -----------------------------------------------------------------------------------

// Cada leitura traz em `denied` as escritas que o papel da pessoa não permite, `{"painel/escrita": "quem pode"}`, pelo
// mesmo guarda da escrita: `may` diz se o botão aparece, e `RoleNote` diz quem pode. Quem recusa é sempre o servidor.
// `allowed` é só o papel; `may` junta a ele a tela que só lê.
export const allowed = (data, write) => !((data && data.denied) || {})[write];
export const may = (data, write) => !consulting() && allowed(data, write);

// `writes` são `[escrita, o que ela faz]` dos botões que esta tela teria; só as recusadas são ditas.
export function RoleNote({ data, writes }) {
  if (consulting()) return null;      // nesta tela ninguém grava, e não é o papel que o impede
  const held = (data && data.denied) || {};
  const who = new Map();
  const host = tr("quem o anfitrião do portal autorizar");      // as palavras do servidor: não é o papel que o impede
  const shut = [...new Set(writes.filter(([write]) => held[write] === host).map(([, word]) => word))].join(", ");
  writes.forEach(([write, word]) => { if (held[write] && held[write] !== host) who.set(held[write], [...new Set([...(who.get(held[write]) || []), word])]); });
  if (!who.size && !shut) return null;
  const what = [...who].map(([roles, said]) => tr("{what} (quem pode: {who})", { what: said.join(", "), who: roles })).join("; ");
  return html`<p class="note role-note" data-test="role-note">${[
    who.size ? tr("O seu papel não permite {what}.", { what }) : "",
    shut ? tr("Quem serve este portal não abriu para você: {what}.", { what: shut }) : ""].filter(Boolean).join(" ")}</p>`;
}

// ---- estados -------------------------------------------------------------------------------------------------

export function Loading({ text = tr("Carregando…") }) {
  return html`<div class="skeleton" role="status" data-test="loading"><span class="sr-only">${text}</span>
    <span class="bone bone-title"></span><span class="bone-row"><span class="bone"></span><span class="bone"></span><span class="bone"></span></span>
    <span class="bone bone-block"></span></div>`;
}

export function Empty({ text = tr("Nada aqui ainda.") }) {
  return html`<div class="state-view empty" data-test="empty">${text}</div>`;
}

// O que fazer diante de cada recusa que a pessoa pode resolver.
const REMEDY = {
  401: [tr("Sessão encerrada"), ""],
  403: [tr("Sem permissão"), tr("Peça a alguém com o papel certo, ou abra o portal sem `--read-only`.")],
  404: [tr("Não encontrado"), tr("Confira o endereço ou volte ao Board.")],
  409: [tr("O store mudou"), tr("Recarregue para ver a versão atual e tente de novo.")],
};

export function ErrorState({ error, retry }) {
  const text = typeof error === "string" ? error : (error && error.message) || tr("Algo deu errado.");
  const [title, remedy] = REMEDY[error && error.status] || [tr("Erro"), retry ? tr("Tente de novo; se continuar, veja o terminal do `cq portal serve`.") : ""];
  return html`<div class="state-view error" role="alert" data-test="error"><span class="state-text"><strong>${title}</strong>
    <span>${text}</span>${remedy ? html`<span class="note">${remedy}</span>` : null}</span>
    ${retry ? html`<button type="button" class="btn" onClick=${retry}>${tr("Tentar de novo")}</button>` : null}</div>`;
}

export function Offline({ retry }) {
  return html`<div class="state-view offline" role="alert" data-test="offline"><span class="state-text"><strong>${tr("Sem conexão")}</strong>
    <span>${tr("O servidor do portal não responde; o que aparece pode estar desatualizado.")}</span>
    <span class="note">${tr("Confira se o `cq portal serve` ainda roda no terminal.")}</span></span>
    ${retry ? html`<button type="button" class="btn" onClick=${retry}>${tr("Tentar de novo")}</button>` : null}</div>`;
}

// O dado que ficou na tela depois de uma releitura que falhou: diz isso, de quando ele é, por quê, e tenta de novo.
export function Stale({ resource }) {
  const [busy, setBusy] = useState(false);
  if (!resource.data || !resource.error) return null;
  const retry = async () => { if (!busy) { setBusy(true); await retryAll(resource); setBusy(false); } };
  return html`<div class="notice notice-stale" role="status" data-test="stale"><p><strong>${tr("Pode estar desatualizado.")}</strong>
    ${resource.readAt ? tr(" A última leitura boa foi às {time}.", { time: clock(resource.readAt) }) : ""} ${tr("Motivo: {reason}", { reason: resource.error.message })}</p>
    <button type="button" class="btn btn-small" aria-disabled=${busy} onClick=${retry}>${busy ? tr("Lendo…") : tr("Tentar de novo")}</button></div>`;
}

// O que fica no lugar de uma parte que não se leu: nunca "vazio" nem zero, e um jeito de pedir de novo.
export function NotRead({ reason, retry }) {
  return html`<div class="notice notice-stale" role="status" data-test="not-read"><p><strong>${tr("Não foi lido.")}</strong> ${tr("Motivo: {reason}", { reason })}</p>
    <button type="button" class="btn btn-small" onClick=${retry}>${tr("Ler de novo")}</button></div>`;
}

// O que esta tela não mostra porque o portal não tem o código do projeto, dito uma vez; "" não diz nada.
export function NoCode({ text }) {
  return text ? html`<p class="note" data-test="no-code">${text}</p>` : null;
}

// PRs que o provedor ainda não respondeu: enquanto isso as specs deles aparecem como não lidas.
// Avisa o shell de que a tela mostra PRs sem resposta: ele espera as respostas e relê.
export function useAwaited(n) {
  useEffect(() => { if (n) window.dispatchEvent(new Event("portal:checking")); }, [n]);
}
export function Checking({ n }) {
  useAwaited(n);
  return n ? html`<p class="notice" role="status" data-test="checking">${trn("Consultando {n} PR no provedor: as specs sem resposta aparecem como não lidas. A tela relê quando as respostas chegarem.",
    "Consultando {n} PRs no provedor: as specs sem resposta aparecem como não lidas. A tela relê quando as respostas chegarem.", n)}</p>` : null;
}

// ---- esforço (spec 2803) -------------------------------------------------------------------------------------

export const NO_BASIS = tr("sem base");
// Minutos como o verbo os responde; sem base é uma palavra, nunca zero.
export const minutesText = (n) => (n === null || n === undefined ? NO_BASIS : tr("{n} min", { n: n.toLocaleString(LANGUAGE) }));

// Agente e você lado a lado, nunca somados. Cada lado: `{minutes, kind?, lines, warnings?}`; `kind` diz o que o número
// é ("medido", "registrado"…) quando há um.
export function Effort({ agent, human }) {
  return html`<div class="effort" data-test="effort">${[["agent", tr("Agente"), agent], ["human", tr("Você"), human]].map(([key, name, side]) => html`
    <div class="effort-side" data-side=${key} key=${key}>
      <span class="kicker">${name}</span>
      <span class="effort-value"><strong class="num">${minutesText(side.minutes)}</strong>${side.kind && side.minutes !== null ? html` <span class="note">${side.kind}</span>` : null}</span>
      ${side.lines.filter(Boolean).map((line) => html`<span class="note">${line}</span>`)}
      ${(side.warnings || []).map((w) => html`<span class="effort-warning" data-test="effort-warning"><strong>${tr("Aviso:")}</strong>${" "}${w}</span>`)}
    </div>`)}</div>`;
}

// `done` e `ahead` são a frase inteira de cada linha, com o tempo no lugar.
const scopeLines = (side, total, done, ahead) => [
  side.minutes === null ? "" : side.done === null ? tr("concluídas: {time}", { time: NO_BASIS }) : done(minutesText(side.done)),
  side.minutes === null ? "" : side.ahead === null ? tr("a fazer: {time}", { time: NO_BASIS }) : ahead(minutesText(side.ahead)),
  trn("sem base em {without} de {n} story", "sem base em {without} de {n} stories", total, { without: side.noBasis }),
];

// Os totais de um épico, marco ou projeto, lidos depois da tela: `path` responde `{effort}`, como o verbo do escopo.
export function EffortTotals({ path, tick }) {
  const res = useResource(path, tick);
  return html`<${Card} title=${tr("Esforço")} data-test="effort-totals">
    <${ResourceView} resource=${res} isEmpty=${(d) => !d.effort || !d.effort.specs} empty=${tr("Nenhuma story neste escopo: não há esforço para somar.")}>${(d) => {
      const { specs, agent, human } = d.effort;
      const wide = agent.largestRange;
      return html`<${Effort}
          agent=${{ minutes: agent.minutes, lines: [...scopeLines(agent, specs, (time) => tr("concluídas: {time} medidos", { time }),
              (time) => tr("a fazer: {time} previstos (fixados, ou a média do grupo no histórico)", { time })),
            wide ? tr("maior faixa: p50 {p50} · p85 {p85} min (#{id}), método {method}; os p85 não se somam", { p50: wide.p50, p85: wide.p85, id: wide.id, method: agent.method }) : ""],
            warnings: agent.warnings }}
          human=${{ minutes: human.minutes, lines: scopeLines(human, specs, (time) => tr("concluídas: {time} registrados", { time }),
            (time) => tr("a fazer: {time} registrados", { time })) }} />
        <p class="note sub-head">${tr("Agente e atenção humana são recursos diferentes e não se somam.")}</p>`;
    }}<//><//>`;
}

// Escolhe o estado de um recurso: carregando, offline, erro, vazio, ou os filhos (uma função do dado), com o aviso de
// `Stale` acima quando o que se vê é de antes de uma falha.
export function ResourceView({ resource, isEmpty, empty, children }) {
  if (resource.loading && !resource.data) return html`<${Loading} />`;
  if (resource.error && !resource.data) {
    const retry = () => retryAll(resource);
    return resource.error.offline ? html`<${Offline} retry=${retry} />` : html`<${ErrorState} error=${resource.error} retry=${retry} />`;
  }
  const body = resource.data === null || (isEmpty && isEmpty(resource.data)) ? html`<${Empty} text=${empty} />`
    : typeof children === "function" ? children(resource.data) : children;
  return html`<${Stale} resource=${resource} />${body}`;
}

// ---- seleção múltipla -----------------------------------------------------------------------------------------

// Uma seleção que sobrevive a recargas: `picked` é `{id: rótulo}`, até `limit` itens.
export function useSelection(limit) {
  const [picked, setPicked] = useState({});
  const count = Object.keys(picked).length;
  return {
    picked, count, ids: Object.keys(picked), full: count >= limit,
    has: (id) => Object.hasOwn(picked, id),
    toggle: (id, label) => setPicked((old) => {
      const next = { ...old };
      if (Object.hasOwn(next, id)) delete next[id];
      else if (Object.keys(next).length < limit) next[id] = label;
      return next;
    }),
    all: (items) => setPicked(Object.fromEntries(items.slice(0, limit))),
    clear: () => setPicked({}),
  };
}

// Um comando para rodar no agente, com o botão que o copia. Onde o navegador não deixa, a frase manda selecionar.
export function CopyCommand({ command }) {
  const [said, setSaid] = useState("");
  const copy = async () => {
    try { await navigator.clipboard.writeText(command); setSaid(tr("Comando copiado.")); }
    catch { setSaid(tr("Não foi possível copiar: selecione o comando.")); }
  };
  return html`<code class="command" data-test="next">${command}</code>
    <p class="finding-copy"><button type="button" class="btn btn-small" data-test="copy" onClick=${copy}>${tr("Copiar comando")}</button>
      <span class="note" role="status">${said}</span></p>`;
}

// ---- o pedido ao fluxo do PO ----
// Sobre a Triagem nada se grava: cada troca escolhida no painel vira uma linha, "#<id> <campo>: <valor>", de um pedido
// que se copia. Uma linha por campo de cada spec; o pedido dura o quanto a página durar.
export const requesting = () => /^#\/revisao(\/|\?|$)/.test(location.hash);
let lines = {};
const listening = new Set();
const keep = (next) => { lines = next; listening.forEach((set) => set(lines)); };
export const askLine = (id, field, value) => keep({ ...lines, [`${id} ${field}`]: value });
// Uma lista pedida é a lista inteira que se quer; sem linha ainda, a que a spec tem hoje.
export const wanted = (id, field, held) => {
  const line = lines[`${id} ${field}`];
  return line === undefined ? held : line === "-" ? [] : line.split(", ");
};
export const askList = (id, field, ids) => askLine(id, field, ids.join(", ") || "-");

export function RequestCard() {
  const [now, setNow] = useState(lines);
  useEffect(() => { listening.add(setNow); setNow(lines); return () => listening.delete(setNow); }, []);
  const rows = Object.entries(now);
  if (!rows.length) return null;
  const text = ["/quenching-specs po", ...rows.map(([key, value]) => `#${key}: ${value}`)].join("\n");
  return html`<${Card} title=${tr("Pedido ao fluxo do PO")} data-test="request">
    <p class="note">${tr("Nada foi gravado: a mudança só foi anotada neste pedido. Copie e rode no agente; até lá a tela mostra o valor atual.")}</p>
    <${CopyCommand} command=${text} />
    <button type="button" class="btn btn-small" data-test="request-clear" onClick=${() => keep({})}>${tr("Descartar o pedido")}</button><//>`;
}

// ---- a triagem de um pedido ----------------------------------------------------------------------------------
// As três decisões, na tela Triagem e no painel aberto dela. A recusa do verbo fica no diálogo, com o que se digitou.
const TRIAGE = "/api/panels/revisao";
const DECIDE = {
  accept: [tr("Aceitar solicitação"), tr("Ela entra no Board como Capturada. O desenho e a aprovação para executar vêm depois."), tr("Aceitar")],
  ask: [tr("Pedir informação"), tr("Quem pediu recebe a pergunta, e a solicitação fica aguardando a resposta."), tr("Enviar pergunta"),
    "question", tr("O que você precisa saber"), tr("Escreva a pergunta.")],
  abandon: [tr("Abandonar solicitação"), tr("Quem pediu e os demais veem o motivo em Solicitações."), tr("Abandonar"),
    "why", tr("Motivo"), tr("Escreva o motivo para abandonar.")],
};

export function TriageButtons({ request, onPick }) {
  const about = (word) => tr("{action}: {title}", { action: word, title: request.title });
  return html`<div class="triage-actions" data-test="triage-actions">
    <button type="button" class="btn primary" data-triage="accept" aria-label=${about(tr("Aceitar"))} onClick=${() => onPick("accept")}>${tr("Aceitar")}</button>
    <button type="button" class="btn" data-triage="ask" aria-label=${about(tr("Pedir informação"))} onClick=${() => onPick("ask")}>${tr("Pedir informação")}</button>
    <button type="button" class="btn" data-triage="abandon" aria-label=${about(tr("Abandonar"))} onClick=${() => onPick("abandon")}>${tr("Abandonar")}</button></div>`;
}

// `request` é `{id, title, type_id, team}`, com o time sugerido pelo nome.
export function TriageDialog({ action, request, onClose, onDone }) {
  const [heading, lead, send, field, label, missing] = DECIDE[action];
  const options = useResource(action === "accept" ? `${TRIAGE}/options` : "", 0);
  const [values, setValues] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const once = useSendKey();
  const set = (name) => (event) => { setValues((old) => ({ ...old, [name]: event.target.value })); setError(""); };
  const given = options.data;
  const held = given ? {
    type: values.type ?? (request.type_id || given.types[0]?.[0] || ""),
    team: values.team ?? (given.teams.find(([, name]) => name === request.team)?.[0] || ""),
    owner: values.owner ?? "", milestone: values.milestone ?? "",
  } : {};
  const pick = (name, text, list, none) => html`<label>${text}<select value=${held[name]} data-test=${"triage-" + name} onChange=${set(name)}>
    ${none === undefined ? null : html`<option value="">${none}</option>`}${list.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select></label>`;
  const submit = async (event) => {
    event.preventDefault();
    const text = (values.text || "").trim();
    if (field && !text) { setError(missing); return; }
    if (action === "accept" && given.teams.length && !held.team) { setError(tr("Escolha o time.")); return; }
    setBusy(true);
    setError("");
    const body = { spec: request.id, decision: action, ...(field ? { [field]: text } : held) };
    try {
      await once((sent) => api(`${TRIAGE}/triage`, { method: "POST", body: sent }), body);
    } catch (e) { setError(e.offline ? UNSURE : e.message); setBusy(false); return; }
    const team = given && given.teams.find(([id]) => id === held.team)?.[1];
    changed();
    onDone(action === "ask" ? tr("Pergunta enviada a quem pediu.")
      : action === "abandon" ? tr("Solicitação {id} abandonada. O motivo ficou registrado.", { id: request.id })
        : team ? tr("Solicitação {id} aceita para {team}.", { id: request.id, team }) : tr("Solicitação {id} aceita.", { id: request.id }));
  };
  return html`<${Dialog} title=${heading} onClose=${onClose} test="triage">
    <p class="note"><strong>${request.title}</strong><br />${lead}</p>
    <form class="form" onSubmit=${submit} novalidate>
      ${action === "accept" ? html`<${ResourceView} resource=${options}>${(o) => html`<div class="triage-fields">
        ${pick("type", tr("Tipo"), o.types)}${o.teams.length ? pick("team", tr("Time"), o.teams, tr("Escolha o time")) : null}
        ${pick("owner", tr("Responsável"), o.people, tr("A definir"))}${pick("milestone", tr("Marco (opcional)"), o.milestones, tr("Sem marco"))}</div>`}<//>`
    : html`<label>${label}<textarea rows="4" value=${values.text || ""} data-test="triage-text" onInput=${set("text")}></textarea></label>`}
      ${error ? html`<p class="notice notice-error" role="alert" data-test="triage-error">${error}</p>` : null}
      <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
        <button type="submit" class="btn primary" disabled=${busy || (action === "accept" && !given)} data-test="triage-send">${send}</button></div>
    </form><//>`;
}

// ---- notas ----------------------------------------------------------------------------------------------------

// Avisa o shell que uma escrita mudou o que ele conta: o menu, o sino e o Início são lidos de novo na hora.
export const changed = () => window.dispatchEvent(new Event("portal:changed"));

const NOTES = "/api/panels/revisao";
export const writeNote = (name, body) => api(`${NOTES}/${name}`, { method: "POST", body });
export const AGENT_WARNING = tr("O portal roda dentro de um agente: o que você escrever aqui conta como nota de agente e não encerra pergunta nem decisão.");

const dayTime = (iso) => `${shortDate(iso)} ${clock(iso)}`;

// O item que uma nota cita, lido quando é aberto ao lado dela.
function Cited({ item, tick }) {
  const query = new URLSearchParams({ kind: item.kind, id: item.id }).toString();
  const res = useResource(item.missing || !item.kind ? "" : `${NOTES}/cited?${query}`, tick);
  if (item.missing || !item.kind) {
    return html`<p class="note">${item.missing ? tr("{item}: não está mais no store.", { item: item.label }) : tr("{item}: item sem página no portal.", { item: item.label })}</p>`;
  }
  return html`<${ResourceView} resource=${res}>${(d) => html`<div class="cited-body">
    <strong>${d.word} · ${d.title}</strong>
    <span class="note">${d.facts.join(" · ")}</span>
    ${d.text ? html`<p>${d.text.length > 600 ? d.text.slice(0, 600) + "…" : d.text}</p>` : null}
    <a href=${itemHref(d.href)}>${tr("Abrir a tela do item")}</a></div>`}<//>`;
}

// Uma nota com o que ela cita. Abrir um item não marca nada como lido. `onDone` recarrega quem a mostra. `replies`
// falso: o papel da pessoa não responde notas. Nada aqui marca como lida: quem marca é o fluxo do PO.
// Uma escrita que soma texto e cuja resposta se perdeu (`error.offline`): o portal não sabe se ela foi feita.
export const UNSURE = tr("Não se sabe se foi gravado. Com o portal ainda no ar, enviar de novo o mesmo texto nesta aba não grava outra vez.");

// A chave de um envio sem resposta dura mais que o formulário: fica na aba, sob o SHA-256 do corpo, sem o texto. Sem
// `sessionStorage` (janela privada), fica na página.
const unanswered = new Map();
const keyOf = (name) => { try { return unanswered.get(name) || sessionStorage.getItem(name); } catch { return unanswered.get(name); } };
const keepKey = (name, key) => { unanswered.set(name, key); try { sessionStorage.setItem(name, key); } catch { /* só na página */ } };
const dropKey = (name) => { unanswered.delete(name); try { sessionStorage.removeItem(name); } catch { /* só na página */ } };

// `once(send, body)` manda o corpo com um `form_key`: o mesmo corpo leva a mesma chave, e o servidor responde o que o
// primeiro envio gravou. Um sucesso ou uma recusa do texto a esquecem, e o mesmo texto escrito de novo de propósito é
// gravado; a sessão que terminou (401, 403) não julga o texto, então a chave fica.
export function useSendKey() {
  return async (send, body) => {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(body)));
    const name = "quenching:send:" + Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    const key = keyOf(name) || crypto.randomUUID();
    keepKey(name, key);
    try {
      const answer = await send({ ...body, form_key: key });
      dropKey(name);
      return answer;
    } catch (error) {
      // sem resposta, 5xx ou sessão encerrada: o primeiro envio pode ter gravado
      if (error.status >= 400 && error.status < 500 && error.status !== 401 && error.status !== 403) dropKey(name);
      throw error;
    }
  };
}

// A resposta a uma nota, desenhada por quem mostra a lista e fora dela: uma releitura que tira a nota da lista (respondida
// ou lida em outro lugar) não leva o que se escreve.
export function NoteReply({ note, agent, listed, onClose, onDone }) {
  const once = useSendKey();
  if (!note) return null;
  return html`<${FormDialog} title=${tr("Responder")} action=${tr("Enviar")} onClose=${onClose}
    note=${(listed ? "" : tr("Esta nota saiu da lista enquanto você escrevia. ")) + (agent ? AGENT_WARNING : tr("Até 600 caracteres, sem e-mail. A resposta é pública onde o store é."))}
    fields=${[{ name: "text", label: tr("Resposta"), type: "textarea" }]}
    onSubmit=${async (v) => {
      const sent = await once((body) => writeNote("message", body), { kind: note.target.kind, id: note.target.id, subject: note.subject, text: v.text, reply: note.id })
        .catch((error) => { throw error.offline ? new Error(UNSURE) : error; });
      onDone(sent.agent ? tr("Resposta gravada como nota de agente: nada foi encerrado.") : tr("Resposta gravada."));
    }} />`;
}

export function NoteItem({ note, writable, onReply, tick, showTarget = true, replies = true }) {
  const [open, setOpen] = useState(null);
  const items = [...(showTarget ? [note.target] : []), ...note.refs];
  const who = note.author ? note.author + (note.agent ? tr(" (agente)") : "") : note.agent ? tr("Agente") : tr("Sem autor");
  return html`<li class=${"note-item" + (note.unread ? " note-unread" : "") + (open ? " note-split" : "")} data-note=${note.id}>
    <div class="note-main">
      <div class="note-tags">
        ${note.unread ? html`<${Tag} tone="accent">${tr("Não lida@@note")}<//>` : null}
        <${Tag} tone="outline">${note.subject_word}<//>
        ${note.open ? html`<${Pill} tone="attention">${tr("Aberta")}<//>` : null}
        <span class="note">${who} · <time datetime=${note.at}>${dayTime(note.at)}</time>${note.spoken ? tr(" · resposta dada no chat") : ""}</span>
      </div>
      ${note.parent ? html`<p class="note note-quote">${tr("Em resposta a: {parent}", { parent: note.parent })}</p>` : null}
      <p class="note-text">${note.text}</p>
      ${items.length ? html`<div class="note-cites">${items.map((i) => {
        const key = i.kind + ":" + i.id;
        const shown = open && open.key === key;
        return html`<button type="button" class="chip-cite" key=${key} aria-expanded=${Boolean(shown)}
          onClick=${() => setOpen(shown ? null : { key, item: i })}>${i.word}: ${i.label}${i.missing ? tr(" (removido)") : ""}</button>`;
      })}</div>` : null}
      ${writable && replies ? html`<div class="note-actions">
        <button type="button" class="btn btn-small" data-test="note-reply" onClick=${() => onReply(note)}>${tr("Responder")}</button></div>` : null}
    </div>
    ${open ? html`<aside class="cited" aria-label=${tr("Item citado")} data-test="cited"><${Cited} item=${open.item} tick=${tick} key=${open.key} /></aside>` : null}
  </li>`;
}

// As notas de uma spec, de um marco ou de um projeto, dentro da tela dele. Sem notas, ou sem o painel Triagem neste
// store (404), não há cartão; notas que não se leem têm o cartão com o erro.
export function NotesCard({ kind, id, tick }) {
  const res = useResource(`${NOTES}/notes?${new URLSearchParams({ [kind]: id })}`, tick);
  const [all, setAll] = useState(false);
  const [replying, setReplying] = useState(null);
  const data = res.data;
  const notes = data ? data.notes : [];
  const reply = html`<${NoteReply} note=${replying} agent=${data && data.agent} listed=${Boolean(replying && notes.some((n) => n.id === replying.id))}
    onClose=${() => setReplying(null)} onDone=${res.reload} key="reply" />`;
  if (!notes.length) {
    return html`${!res.error || res.error.status === 404 ? null
      : html`<${Card} title=${tr("Notas")} data-test="notes-card" key="card"><${ResourceView} resource=${{ ...res, data: null }} /><//>`}${reply}`;
  }
  const shown = all ? notes : notes.slice(0, 10);
  return html`<${Card} title=${tr("Notas")} flush data-test="notes-card" key="card">
    <${Stale} resource=${res} />
    <${RoleNote} data=${data} writes=${[["revisao/message", tr("responder notas")]]} />
    <ul class="note-list">${shown.map((n) => html`<${NoteItem} key=${n.id} note=${n} showTarget=${false} tick=${tick}
      replies=${may(data, "revisao/message")} writable=${data.writable} onReply=${setReplying} />`)}</ul>
    ${shown.length < notes.length ? html`<button type="button" class="more" onClick=${() => setAll(true)}>${tr("Mostrar as {n}", { n: notes.length })}</button>` : null}<//>${reply}`;
}
