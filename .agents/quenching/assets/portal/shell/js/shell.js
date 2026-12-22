// O shell do portal (porte de bricksmith static/js/shell.js): navegação lateral por seção, a top bar com o estado da
// atualização, a paleta Ctrl+K, rotas por hash "#/<painel>/<vista>", temas claro e escuro, e a tela de cada painel
// carregada de "/screens/<id>.js". A atualização ao vivo é polling de "/api/shell" com ETag.
import {
  html, render, useState, useEffect, useLayoutEffect, useRef, useMemo,
  useResource, StateBadge, Loading, Empty, ErrorState, Offline, ScreenFooter,
} from "./kit.js";

const SECTION_TITLES = { overview: "Início", work: "Trabalho", settings: "Configuração" };

function parse() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  return { panel: parts[0] || "", view: parts[1] || "" };
}
const link = (panel, view) => "#/" + [panel, view].filter(Boolean).map(encodeURIComponent).join("/");

function useRoute() {
  const [route, setRoute] = useState(parse());
  useEffect(() => {
    const change = () => setRoute((old) => {
      const now = parse();
      return now.panel === old.panel && now.view === old.view ? old : now;
    });
    window.addEventListener("hashchange", change);
    change(); // um hash que mudou entre o primeiro render e este efeito não disparou evento que ouvimos
    return () => window.removeEventListener("hashchange", change);
  }, []);
  return route;
}

function useTheme() {
  const stored = (() => { try { return localStorage.getItem("portal-theme"); } catch { return null; } })();
  const [theme, setTheme] = useState(stored || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); }, [theme]);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("portal-theme", next); } catch { /* uma janela privada guarda só para a página */ }
    setTheme(next);
  };
  return [theme, toggle];
}

// A atualização periódica, a cada `seconds`, pausada com a aba escondida.
function useTick(seconds) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const bump = () => { if (!document.hidden) setTick((n) => n + 1); };
    const timer = setInterval(bump, seconds * 1000);
    document.addEventListener("visibilitychange", bump);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", bump); };
  }, [seconds]);
  return [tick, () => setTick((n) => n + 1)];
}

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  return online;
}

function Nav({ panels, sections, current }) {
  const groups = sections.map((s) => [s, panels.filter((p) => p.section === s)]).filter(([, list]) => list.length);
  return html`<nav class="side" aria-label="Painéis">
    ${groups.map(([section, list]) => html`<div class="nav-group" data-section=${section}>
      <h2>${SECTION_TITLES[section] || section}</h2>
      <ul>${list.map((p) => html`<li>
        <a href=${link(p.id)} aria-current=${p.id === current ? "page" : undefined} data-panel=${p.id}>
          <span class="nav-title">${p.title}</span>
          <${StateBadge} state=${p.summary.state} />
          ${p.summary.waiting ? html`<span class="count" role="img" aria-label=${p.summary.waiting + " esperando uma pessoa"}
            title="esperando uma pessoa">${p.summary.waiting}</span>` : null}
        </a></li>`)}</ul></div>`)}
  </nav>`;
}

function Palette({ panels, close }) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const input = useRef(null);
  // antes do paint: nenhuma tecla se perde; ao fechar, o foco volta para onde estava
  useLayoutEffect(() => {
    const before = document.activeElement;
    if (input.current) input.current.focus();
    return () => { if (before && before.isConnected && typeof before.focus === "function") before.focus(); };
  }, []);
  const found = useMemo(() => {
    const q = query.trim().toLowerCase();
    return panels.filter((p) => !q || p.title.toLowerCase().includes(q) || p.id.includes(q)
      || (SECTION_TITLES[p.section] || p.section).toLowerCase().includes(q));
  }, [query, panels]);
  const go = (p) => { if (p) { location.hash = link(p.id); close(); } };
  const keys = (event) => {
    if (event.key === "Escape") { event.preventDefault(); close(); }
    else if (event.key === "ArrowDown") { event.preventDefault(); setIndex((i) => Math.min(i + 1, found.length - 1)); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setIndex((i) => Math.max(i - 1, 0)); }
    else if (event.key === "Enter") { event.preventDefault(); go(found[index]); }
    else if (event.key === "Tab") { event.preventDefault(); } // o input é a única parada: o diálogo prende o foco
  };
  return html`<div class="palette-backdrop" onClick=${(e) => { if (e.target === e.currentTarget) close(); }}>
    <div class="palette" role="dialog" aria-modal="true" aria-label="Ir para um painel" data-test="palette">
      <input ref=${input} type="search" placeholder="Ir para um painel…" aria-label="Ir para um painel" value=${query}
        role="combobox" aria-expanded="true" aria-controls="palette-list" aria-autocomplete="list"
        aria-activedescendant=${found[index] ? "palette-" + found[index].id : undefined}
        onInput=${(e) => { setQuery(e.target.value); setIndex(0); }} onKeyDown=${keys} />
      <ul role="listbox" id="palette-list" aria-label="Painéis">
        ${found.length ? found.map((p, i) => html`<li role="option" id=${"palette-" + p.id} aria-selected=${i === index} data-panel=${p.id}
            class=${i === index ? "active" : ""} onClick=${() => go(p)} onMouseEnter=${() => setIndex(i)}>
            <span>${p.title}</span><span class="muted">${SECTION_TITLES[p.section] || p.section}</span>
            <${StateBadge} state=${p.summary.state} /></li>`)
          : html`<li class="muted" role="option" aria-disabled="true">Nenhum painel corresponde.</li>`}
      </ul>
    </div></div>`;
}

const modules = new Map();

function Screen({ panel, view, tick }) {
  const [loaded, setLoaded] = useState({ id: "", component: null, error: null });
  useEffect(() => {
    if (!panel.screen) return;
    let live = true;
    const load = modules.get(panel.id) || import(panel.screen);
    modules.set(panel.id, load);
    load.then((m) => { if (live) setLoaded({ id: panel.id, component: m.default, error: null }); })
      .catch((error) => { modules.delete(panel.id); if (live) setLoaded({ id: panel.id, component: null, error }); });
    return () => { live = false; };
  }, [panel.id]);
  const summary = panel.summary;
  let body;
  if (summary.state === "unknown" && summary.reason) {
    body = html`<div class="state-view unavailable" role="status" data-test="unavailable">
      <${StateBadge} state="unknown" /> Indisponível: ${summary.reason}</div>`;
  } else if (!panel.screen) {
    body = html`<${Empty} text="Este painel não tem tela." />`;
  } else if (loaded.id !== panel.id) {
    body = html`<${Loading} />`;
  } else if (loaded.error || typeof loaded.component !== "function") {
    body = html`<${ErrorState} error=${"A tela não carregou: " + (loaded.error ? loaded.error.message : "sem export default")} />`;
  } else {
    const Component = loaded.component;
    body = html`<${Component} panel=${panel} view=${view} tick=${tick} />`;
  }
  return html`<article class="screen" data-test="screen" data-panel=${panel.id}>
    <header class="screen-head"><h1>${panel.title}</h1><${StateBadge} state=${summary.state} />
      ${summary.text ? html`<span class="muted" data-test="summary-text">${summary.text}</span>` : null}</header>
    ${body}
    <${ScreenFooter} panel=${panel} />
  </article>`;
}

// Numa troca de rota (não no primeiro render) o foco vai para o landmark principal e a tela nova é anunciada.
function useRouteFocus(route, title, main) {
  const [message, setMessage] = useState("");
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (main.current) main.current.focus({ preventScroll: false });
    setMessage(title ? `Aberto: ${title}` : "");
  }, [route.panel, route.view]);
  return message;
}

function isTyping(target) {
  return target instanceof Element && (target.closest("input, textarea, select, [contenteditable=\"true\"]") !== null);
}

function App() {
  const route = useRoute();
  const mainRef = useRef(null);
  const [theme, toggle] = useTheme();
  const online = useOnline();
  const [seconds, setSeconds] = useState(30);
  const [tick, refresh] = useTick(seconds);
  const [palette, setPalette] = useState(false);
  const [updated, setUpdated] = useState("");
  const shell = useResource("/api/shell", tick);
  const data = shell.data;
  useEffect(() => {
    if (!data) return;
    setUpdated(new Date().toLocaleTimeString("pt-BR"));
    if (data.refresh_seconds && data.refresh_seconds !== seconds) setSeconds(data.refresh_seconds);
    document.title = `${data.project} · Portal do projeto`;
  }, [data]);
  useEffect(() => {
    const keys = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setPalette((open) => !open); return; }
      if (event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target) || document.querySelector("[data-test=palette]")) return;
      if (event.key === "/") { event.preventDefault(); setPalette(true); }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, []);
  const list = data ? data.panels : [];
  const current = list.find((p) => p.id === route.panel) || list[0];
  const announced = useRouteFocus(route, current ? current.title : "", mainRef);
  const offline = !online || (shell.error && shell.error.offline);

  let main;
  if (!data) {
    main = shell.loading ? html`<${Loading} text="Carregando o portal…" />`
      : offline ? html`<${Offline} retry=${shell.reload} />`
      : html`<${ErrorState} error=${shell.error} retry=${shell.reload} />`;
  } else if (!current) {
    main = html`<${Empty} text="Nenhum painel está ligado neste projeto." />`;
  } else if (route.panel && route.panel !== current.id) {
    main = html`<${ErrorState} error=${`Não há painel chamado "${route.panel}".`} />`;
  } else {
    main = html`<${Screen} panel=${current} view=${route.view} tick=${tick} key=${current.id} />`;
  }

  return html`
    <a class="skip-link" href="#main-content" data-test="skip-link"
      onClick=${(event) => { event.preventDefault(); if (mainRef.current) mainRef.current.focus(); }}>Pular para o conteúdo</a>
    <div class="sr-only" role="status" aria-live="polite" data-test="announce">${announced}</div>
    <header class="top">
      <a class="brand" href="#/">${data ? data.project : "Portal do projeto"}</a>
      ${data && data.read_only ? html`<span class="muted" data-test="read-only">só leitura</span>` : null}
      <span class="spacer"></span>
      <span class="fresh" data-test="freshness" role="status">
        ${offline ? "Offline" : updated ? `Atualizado às ${updated}` : "Carregando…"} · atualiza a cada ${seconds} s</span>
      <button type="button" class="btn" onClick=${refresh} data-test="refresh">Atualizar</button>
      <button type="button" class="btn" onClick=${() => setPalette(true)} data-test="open-palette"
        aria-keyshortcuts="Control+K Slash">Ir para… <kbd>Ctrl K</kbd></button>
      <button type="button" class="btn" onClick=${toggle} aria-pressed=${theme === "dark"} data-test="theme">
        ${theme === "dark" ? "Tema claro" : "Tema escuro"}</button>
    </header>
    <div class="layout">
      ${data ? html`<${Nav} panels=${list} sections=${data.sections} current=${current && current.id} />` : null}
      <main class="content" id="main-content" tabindex="-1" ref=${mainRef}>
        ${data && offline ? html`<${Offline} retry=${shell.reload} />` : null}
        ${main}
      </main>
    </div>
    ${palette && data ? html`<${Palette} panels=${list} close=${() => setPalette(false)} />` : null}`;
}

const root = document.getElementById("root");
root.textContent = "";
render(html`<${App} />`, root);
