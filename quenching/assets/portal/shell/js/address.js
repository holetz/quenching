// O endereço de uma tela, "#/<painel>/<vista>?<filtros>&d=<tipo>:<id>": os filtros e o item aberto ao lado dela. Só aqui a
// consulta é lida e escrita, então abrir, trocar e fechar um item mantém os filtros. Os achados têm endereço próprio, no
// caminho. Este módulo não importa nada: o kit, o shell e a barra de filtros é que partem dele.
export const FILTER_NAMES = ["q", "project", "team", "owner", "type", "epic", "milestone", "tag", "health", "done"];

const current = () => globalThis.location?.hash || "";
export const pathOf = (hash = current()) => hash.split("?")[0] || "#/";
const queryOf = (hash) => new URLSearchParams(hash.split("?").slice(1).join("?"));

// Só os filtros escolhidos, `{nome: valor}`.
export function filtersOf(hash = current()) {
  const query = queryOf(hash);
  return Object.fromEntries(FILTER_NAMES.map((name) => [name, query.get(name) || ""]).filter(([, value]) => value));
}
export function openOf(hash = current()) {
  const [, kind, id] = /^(spec|milestone|project):(.+)$/.exec(queryOf(hash).get("d") || "") || [];
  return kind ? { kind, id } : null;
}
export function address(path, filters = {}, open = null) {
  const query = new URLSearchParams(FILTER_NAMES.filter((name) => filters[name]).map((name) => [name, filters[name]])).toString();
  const all = [query, open ? `d=${open.kind}:${encodeURIComponent(open.id)}` : ""].filter(Boolean).join("&");
  return path + (all ? "?" + all : "");
}

// O endereço de um item no painel: a tela de agora, com os filtros dela e o item (`spec`, `milestone` ou `project`) ao lado.
export const detailHref = (kind, id) => address(pathOf(), filtersOf(), { kind, id });
// Um endereço que o servidor deu para um item abre na tela de agora; o resto segue como veio.
export const itemHref = (href) => {
  const open = openOf(href);
  return open ? detailHref(open.kind, open.id) : href;
};
// Outra tela com os filtros desta.
export const carried = (path) => address(path, filtersOf());

// Sobre as Solicitações o painel só lê: nenhum botão que grave, nem no item que se abre a partir dele.
export const consulting = () => /^#\/solicitacoes(\/|\?|$)/.test(current());

// ---- o histórico ------------------------------------------------------------------------------------------------

// O endereço em vigor. Um filtro trocado com o painel aberto só está na entrada do painel: entre duas entradas da mesma
// tela, com o item aberto numa delas, valem os filtros em vigor, e voltar fecha o painel sem desfazer a escolha.
let held = null;
const hold = (hash) => { held = { path: pathOf(hash), filters: filtersOf(hash), open: Boolean(openOf(hash)) }; };
const replace = (hash) => history.replaceState(history.state, "", hash);

// Um filtro troca o endereço sem criar uma entrada no histórico: "voltar" sai da tela.
export function setFilters(filters) {
  replace(address(pathOf(), filters, openOf()));
  hold(current());
  window.dispatchEvent(new Event("hashchange"));
}
// O shell chama a cada mudança do endereço. `seen` diz que a entrada já foi vista: uma nova vale como veio.
export function settle(seen) {
  const hash = current(), path = pathOf(hash), open = openOf(hash);
  if (seen && held && held.path === path && (held.open || open)) {
    const kept = address(path, held.filters, open);
    if (kept !== address(path, filtersOf(hash), open)) replace(kept);
  }
  hold(current());
}

// ---- uma linha contra os filtros ---------------------------------------------------------------------------------

// A mesma prova nas três telas. A linha traz os ids do store: `team_id`, `person_id`, `type_id`, `in_epics`, `milestones`
// e `tags`; "-" é quem não tem responsável. O projeto e as concluídas são de cada leitura.
export function passes(row, filters) {
  const { q, team, owner, type, epic, milestone, tag, health } = filters;
  const text = (q || "").trim().toLowerCase();
  return (!text || row.title.toLowerCase().includes(text) || `#${row.id}`.includes(text))
    && (!team || row.team_id === team) && (!owner || (row.person_id || "-") === owner) && (!type || row.type_id === type)
    && (!epic || row.id === epic || row.in_epics.includes(epic)) && (!milestone || row.milestones.includes(milestone))
    && (!tag || row.tags.includes(tag)) && (!health || row.health === health);
}
