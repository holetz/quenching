// A barra de filtros do Board, do Portfólio e do Gantt. A tabela guarda o rótulo, a ordem e o texto de "todos" de cada
// filtro uma vez; a tela diz quais aceita e passa as opções (`offers`) que a leitura trouxe. O que está ligado mora no
// endereço (`address.js`).
import { html, useState, useEffect, useRef, Select, SearchField, HEALTH } from "/static/js/kit.js";
import { filtersOf, setFilters } from "/static/js/address.js";
// direto de words.js e projects.js: o kit reexporta este módulo, e as palavras do topo são lidas antes do corpo do kit
import { tr, trn } from "/static/js/words.js";
import { projectLabel } from "/static/js/projects.js";

const FILTERS = [
  ["q", tr("Filtrar por título ou #id")],
  ["project", tr("Projeto"), tr("Todos")],
  ["team", tr("Time"), tr("Todos")],
  ["owner", tr("Responsável"), tr("Todos")],
  ["type", tr("Tipo"), tr("Todos")],
  ["epic", tr("Épico"), tr("Todos")],
  ["milestone", tr("Marco"), tr("Todos")],
  ["tag", tr("Tag"), tr("Todas")],
  ["health", tr("Saúde"), tr("Todas")],
  ["done", tr("Mostrar concluídas")],
];
const DONE = [{ id: "1", name: tr("sim") }, { id: "0", name: tr("não") }];
const offered = (name, offers) => offers[name]
  || (name === "health" ? Object.entries(HEALTH).map(([id, [word]]) => ({ id, name: word })) : name === "done" ? DONE : []);
// Uma lista que veio da leitura, quando algo do que ela lê não foi lido (`offers.unread`): o valor que falta nela não é
// dado por desconhecido. As de saúde e de concluídas são do próprio código.
const unread = (name, offers) => Boolean(offers.unread && offers[name]);
const nameOf = (name, option) => (name === "project" ? projectLabel(option) : option.name);

// Os filtros do endereço, lidos de novo a cada troca.
export function useFilters() {
  const [, draw] = useState(0);
  useEffect(() => {
    const moved = () => draw((n) => n + 1);
    window.addEventListener("hashchange", moved);
    return () => window.removeEventListener("hashchange", moved);
  }, []);
  return filtersOf();
}

// Os que valem nesta tela: ela os aceita e a leitura conhece o valor, ou não foi lida inteira. Os outros ficam no
// endereço, e a barra os diz.
export const applied = (filters, accepts, offers) => Object.fromEntries(Object.entries(filters).filter(([name, value]) =>
  accepts.includes(name) && value && (name === "q" ? value.trim() : unread(name, offers) || offered(name, offers).some((o) => o.id === value))));

// `done` é se as concluídas aparecem agora: sem escolha da pessoa, o que a tela manda.
export function FilterBar({ filters, accepts, offers, done }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const valid = applied(filters, accepts, offers);
  // Sobre o endereço de agora, não o do último desenho: duas trocas seguidas não se perdem.
  const set = (name, value) => setFilters({ ...filtersOf(), [name]: value });
  // O botão usado some com o filtro: o foco fica na barra.
  const drop = (next) => { setFilters(next); box.current.focus(); };
  const on = FILTERS.filter(([name]) => (name === "q" ? (filters.q || "").trim() : filters[name]));
  const field = ([name, label, all]) => {
    if (name === "q") return html`<${SearchField} label=${label} value=${filters.q || ""} onInput=${(text) => set("q", text)} test="filter-text" />`;
    if (name === "done") return html`<label class="field"><input type="checkbox" data-test="filter-done" checked=${done}
      onChange=${(e) => set("done", e.target.checked ? "1" : "0")} /> ${label}</label>`;
    const options = offered(name, offers);
    // O de responsável fica mesmo sem ninguém para escolher, e a lista diz por quê; uma que não foi lida inteira não
    // prova que não há ninguém.
    const empty = name === "owner" && !options.length;
    const none = empty && !offers.unread ? [["none", tr("nenhum responsável declarado"), true]] : [];
    return options.length || empty ? html`<${Select} label=${label} value=${valid[name] || ""} all=${all} test=${"filter-" + name} onPick=${(value) => set(name, value)}
      options=${[...options.map((o) => [o.id, o.count === undefined ? nameOf(name, o) : `${nameOf(name, o)} (${o.count})`]), ...none]} />` : null;
  };
  const chip = ([name, label]) => {
    const option = offered(name, offers).find((o) => o.id === filters[name]);
    const why = !accepts.includes(name) ? tr("não se aplica aqui") : name === "q" || option ? "" : unread(name, offers) ? tr("não lido aqui") : tr("não encontrado aqui");
    const title = name === "q" ? tr("Texto") : label;
    return html`<span class=${"filter-on" + (why ? " filter-off" : "")} data-filter=${name} key=${name}>${title}: <bdi>${option ? nameOf(name, option) : filters[name]}</bdi>${why ? html` <em>${why}</em>` : null}
      <button type="button" aria-label=${tr("Tirar o filtro {name}", { name: title })} onClick=${() => drop({ ...filtersOf(), [name]: "" })}>×</button></span>`;
  };
  return html`<div class="filters" role="group" aria-label=${tr("Filtros")} tabindex="-1" ref=${box} data-test="filters">
    <button type="button" class="btn btn-small filters-fold" data-test="filters-fold" aria-expanded=${open}
      onClick=${() => setOpen(!open)}>${on.length ? trn("Filtros · {n} ligado", "Filtros · {n} ligados", on.length) : tr("Filtros")}</button>
    <div class=${"toolbar filters-fields" + (open ? " open" : "")}>${FILTERS.filter(([name]) => accepts.includes(name)).map(field)}</div>
    ${on.length ? html`<div class="filters-on" data-test="filters-on">${on.map(chip)}
      <button type="button" class="btn btn-small" data-test="filters-clear" onClick=${() => drop({})}>${tr("Limpar")}</button></div>` : null}</div>`;
}
