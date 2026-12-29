// A tela "Achados" (spec 3254): o registro de achados, só de leitura. Uma leitura traz as linhas que o verbo responde
// (`?closed=1` junta os fechados fora do registro das specs, `?id=` traz um); filtrar e contar é da tela. Os filtros ficam no endereço,
// "#/tarefas/achados/<consulta>". Todo texto de um achado é dado escrito por um agente: vem entre aspas do servidor e
// aparece como texto, nunca como marcação, ligação ou comando.
import {
  detailHref, html, useState, useEffect, useResource, ResourceView, Page, Card, Select, SearchField, Tag, Pill, Empty, ago, shortDate, CopyCommand, tr, trn,
} from "/static/js/kit.js";
import { read, viewHref, floor } from "/static/screens/tarefas/detail.js";

const SEVERITY = { high: [tr("alta"), "critical"], medium: [tr("média"), "attention"], low: [tr("baixa"), "neutral"] };
const STATE = {
  open: tr("sem destino"), waiting: tr("espera uma pessoa"), repair: tr("em reparo"), spec: tr("virou spec"),
  resolved: tr("resolvido"), dismissed: tr("descartado"), returned: tr("devolvido ao quenching"),
};
const CLOSED = ["resolved", "dismissed", "returned"];
const STAGE = { review: tr("uma revisão"), build: tr("uma construção"), session: tr("uma sessão"), align: tr("um alinhamento"),
  import: tr("uma importação"), return: tr("um retorno") };
const severity = (row) => SEVERITY[row.severity];
const specHref = (id) => detailHref("spec", id);
// O dia em que o achado foi visto é o começo do id dele, "AAAAMMDD-xxxxxxxx".
const seenOn = (id) => (/^\d{8}-/.test(id) ? shortDate(`${id.slice(0, 4)}-${id.slice(4, 6)}-${id.slice(6, 8)}`) : "");

// O que veio do endereço aparece com tudo o que não é ASCII visível escrito como escape, uma marca de direção inclusive.
const plain = (text) => text.replace(/[^ -~]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));

// ---- filtros no endereço --------------------------------------------------------------------------------------

const FILTERS = ["n", "state", "severity", "theme", "spec", "path", "q", "closed"];
export const parseFilters = (query) => {
  const found = new URLSearchParams(query || "");
  return Object.fromEntries(FILTERS.map((name) => [name, found.get(name) || ""]));
};
export const listHref = (filters) => {
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  return "#/tarefas/achados" + (query ? "/" + query : "");
};
// Um filtro troca o endereço sem criar uma entrada no histórico: "voltar" sai da tela.
const go = (filters) => {
  history.replaceState(null, "", listHref(filters));
  window.dispatchEvent(new Event("hashchange"));
};
let last = "#/tarefas/achados";       // a lista de onde um achado foi aberto, com os filtros dela

const NUMBERS = [
  ["", tr("Abertos"), () => true],
  ["waiting", tr("Esperam uma pessoa"), (r) => r.state === "waiting"],
  ["spec", tr("Com spec"), (r) => Boolean(r.spec) && r.state === "repair"],
  ["overdue", tr("Atrasados"), (r) => r.overdue],
];

export function matches(row, filters) {
  const closed = CLOSED.includes(row.state);
  const number = NUMBERS.find(([id]) => id === filters.n);
  // Os quatro números são dos abertos: escolher um deixa os fechados de fora.
  if (filters.n && number && (closed || !number[2](row))) return false;
  if (!filters.closed && !CLOSED.includes(filters.state) && closed) return false;
  if (filters.state && row.state !== filters.state) return false;
  if (filters.severity && row.severity !== filters.severity) return false;
  if (filters.theme && row.theme !== filters.theme) return false;
  if (filters.spec && row.source !== filters.spec.replace(/^#/, "")) return false;
  const path = filters.path.replace(/^\.\//, "").replace(/\/+$/, "");
  if (path && !row.where.some((w) => w.path === path || w.path.startsWith(path + "/"))) return false;
  const q = filters.q.trim().toLowerCase();
  return !q || [row.id, row.title, row.effect, row.recommendation].some((t) => String(t || "").toLowerCase().includes(q));
}

// ---- a lista ---------------------------------------------------------------------------------------------------

function Unreadable({ ids }) {
  if (!ids.length) return null;
  return html`<div class="notice notice-stale" role="status" data-test="findings-unreadable"><p>
    <strong>${trn("{n} achado não pôde ser lido.", "{n} achados não puderam ser lidos.", ids.length)}</strong>
    ${" "}${tr("Rode `cq specs doctor`.")} <code>${ids.join(", ")}</code></p></div>`;
}

const NoStore = () => html`<${Empty} text=${tr("Este store não guarda achados: só o store git guarda.")} />`;

function Marks({ row }) {
  return html`${row.overdue ? html`<${Pill} tone="attention" data-test="overdue">${tr("Atrasado")}<//>` : null}
    ${row.settle ? html`<${Pill} tone="strong" data-test="settle">${tr("spec arquivada")}<//>` : null}`;
}

function Row({ row }) {
  const [word, tone] = severity(row);
  return html`<li data-test="finding-row" data-id=${row.id}>
    <${Tag} tone=${tone}><span class="sr-only">${tr("severidade")} </span>${word}<//>
    <div class="queue-text"><a href=${viewHref("finding:" + row.id)}>${row.title}</a>
      <span class="note finding-meta"><span data-test="state">${STATE[row.state]}</span> · <span title=${tr("tempo no estado atual")}>${ago(row.ageDays)}</span>
        ${row.source ? html` · <a href=${specHref(row.source)}>${tr("vista na #{id}", { id: row.source })}</a>` : null}
        ${row.spec ? html` · <a href=${specHref(row.spec)}>${tr("reparo na #{id}", { id: row.spec })}</a>` : null}
        ${row.repair ? html` · ${tr("reparo {name}", { name: row.repair })}` : null}
        ${row.theme ? html` · ${row.theme}` : null}</span></div>
    <${Marks} row=${row} />
  </li>`;
}

const sorted = (values) => [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

// Os achados que uma spec aberta guarda não vêm na lista: o número e os endereços delas vêm de `held`.
function Held({ held }) {
  const specs = Object.keys(held);
  if (!specs.length) return null;
  const total = specs.reduce((sum, id) => sum + held[id], 0);
  return html`<p class="note" data-test="findings-held">
    ${trn("{n} achado está numa spec aberta e aparece no detalhe dela:", "{n} achados estão em specs abertas e aparecem no detalhe de cada uma:", total)}
    ${specs.map((id) => html` <a href=${specHref(id)}>#${id}</a> (${held[id]})`)}</p>`;
}

function List({ data, filters }) {
  const rows = data.findings;
  const open = rows.filter((r) => !CLOSED.includes(r.state));
  const partial = data.unreadable.length > 0;
  // O que só o registro das specs abertas não pôde ler deixa incerto apenas o número "Com spec".
  const heldLost = data.heldUnreadable || [];
  // O que só a leitura dos fechados não pôde ler deixa incerta a lista, nunca os números dos abertos.
  const logLost = data.logUnreadable || [];
  const listPartial = partial || logLost.length > 0;
  const shown = rows.filter((r) => matches(r, filters));
  const set = (name) => (value) => go({ ...filters, [name]: value });
  const held = data.held || {};
  const inSpecs = Object.values(held).reduce((sum, n) => sum + n, 0);
  // Um achado que virou spec não está em nenhuma lista: aparece no detalhe dela.
  const states = Object.keys(STATE).filter((s) => s !== "spec").filter((s) => !CLOSED.includes(s) || filters.closed || CLOSED.includes(filters.state));
  const options = (values, current) => sorted([...values, current]).map((v) => [v, plain(v)]);
  const filtered = FILTERS.some((name) => name !== "closed" && filters[name]);
  return html`
    <div class="kpis" role="group" aria-label=${tr("Números dos achados abertos")}>${NUMBERS.map(([id, label, test]) => html`
      <a class=${"kpi" + (filters.n === id ? " kpi-marked" : "")} data-test="number" data-number=${id || "open"} href=${listHref({ ...filters, n: id })}
          aria-current=${filters.n === id ? "true" : undefined}>
        <span class="kpi-label">${label}</span><span class="kpi-line"><span class="kpi-value">${floor(open.filter(test).length + (id === "spec" ? inSpecs : 0), partial || (id === "spec" && heldLost.length > 0))}</span></span></a>`)}</div>
    <div class="toolbar" data-test="filters">
      <${Select} label=${tr("Estado")} value=${filters.state} all=${tr("Todos")} options=${states.map((s) => [s, STATE[s]])} onPick=${set("state")} test="filter-state" />
      <${Select} label=${tr("Severidade")} value=${filters.severity} all=${tr("Todas")} options=${Object.entries(SEVERITY).map(([k, [w]]) => [k, w])} onPick=${set("severity")} test="filter-severity" />
      <${Select} label=${tr("Tema")} value=${filters.theme} all=${tr("Todos")} options=${options(rows.map((r) => r.theme), filters.theme)} onPick=${set("theme")} test="filter-theme" />
      <${Select} label=${tr("Vista na spec")} value=${filters.spec} all=${tr("Todas")} options=${options(rows.map((r) => r.source), filters.spec)} onPick=${set("spec")} test="filter-spec" />
      <${SearchField} label=${tr("Arquivo ou pasta")} value=${filters.path} onInput=${set("path")} test="filter-path" />
      <${SearchField} label=${tr("Buscar no texto")} value=${filters.q} onInput=${set("q")} test="filter-text" />
      <label class="field"><input type="checkbox" data-test="filter-closed" checked=${Boolean(filters.closed)}
        onChange=${(e) => go({ ...filters, closed: e.target.checked ? "1" : "", state: !e.target.checked && CLOSED.includes(filters.state) ? "" : filters.state })} />
        ${tr("Mostrar fechados")}</label>
      <span class="note end" role="status" data-test="shown">${listPartial && !shown.length ? tr("Número de achados desconhecido")
        : trn("{n} achado", "{n} achados", shown.length, { n: floor(shown.length, listPartial) })}</span>
    </div>
    <${Unreadable} ids=${[...new Set([...data.unreadable, ...logLost, ...heldLost])]} />
    ${filters.n === "spec" ? html`<${Held} held=${held} />` : null}
    ${shown.length ? html`<${Card} flush><ul class="queue" data-test="findings-list">${shown.map((r) => html`<${Row} row=${r} key=${r.id} />`)}</ul><//>`
      : filtered ? html`<div class="lane-empty board-none" role="status" data-test="findings-none">
          <span>${listPartial ? tr("Nenhum achado lido combina com o filtro.") : tr("Nenhum achado combina com o filtro.")}</span>
          <a class="btn btn-small" href=${listHref({ closed: filters.closed })}>${tr("Limpar filtro")}</a></div>`
      : html`<${Empty} text=${listPartial ? tr("Nenhum achado lido.") : filters.closed ? tr("Nenhum achado neste store.") : tr("Nenhum achado aberto neste store.")} />`}`;
}

export function FindingsView({ query, tick }) {
  const filters = parseFilters(query);
  const closed = filters.closed || CLOSED.includes(filters.state) ? "1" : "";
  const res = useResource(read("findings", { closed }), tick);
  const [held, setHeld] = useState(null);     // a última lista, para juntar os fechados sem apagar os filtros
  useEffect(() => { if (res.data) setHeld(res.data); }, [res.data]);
  const data = res.data || (res.loading ? held : null);
  useEffect(() => { last = listHref(filters); });
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Achados") }]} title=${tr("Achados")}
      lead=${tr("O que revisões e agentes viram e não corrigiram na hora, do mais grave e mais antigo ao mais recente. Os textos são dados escritos por um agente, entre aspas; esta tela só lê.")}>
    <${ResourceView} resource=${{ ...res, data }}>${(d) => (d.supported ? html`<${List} data=${d} filters=${filters} />` : html`<${NoStore} />`)}<//><//>`;
}

// ---- um achado -------------------------------------------------------------------------------------------------

const Fact = ({ label, children }) => html`<div class="fact"><dt>${label}</dt><dd>${children}</dd></div>`;

function One({ row }) {
  const specLink = (id) => html`<a href=${specHref(id)}>#${id}</a>`;
  const { proof, about } = row;
  return html`
    <${Card} title=${tr("Efeito")}><p class="finding-text" data-test="effect">${row.effect}</p><//>
    <${Card} title=${tr("Recomendação")}><p class="finding-text" data-test="recommendation">${row.recommendation}</p><//>
    ${row.question ? html`<${Card} title=${tr("Pergunta")} data-test="question"><p class="finding-text">${row.question}</p>
      <ol>${row.options.map((o) => html`<li class="finding-text">${o}</li>`)}</ol><//>` : null}
    <${Card} title=${tr("Onde no código")} data-test="where">${row.where.length
      ? html`<ul class="finding-where">${row.where.map((w) => html`<li><code>${w.path}${w.line ? ":" + w.line : ""}</code></li>`)}</ul>`
      : html`<p class="muted">${tr("Nenhum lugar registrado.")}</p>`}<//>
    ${row.repro ? html`<${Card} title=${tr("Reprodução")}><dl class="facts"><${Fact} label=${tr("Comando")}><code class="finding-text">${row.repro.command}</code><//>
      <${Fact} label=${tr("Saída")}><code class="finding-text">${row.repro.output}</code><//></dl><//>` : null}
    <${Card} title=${tr("Quem viu e quando")} data-test="seen"><dl class="facts">
      <${Fact} label=${tr("Visto em")}>${seenOn(row.id) || "—"} · ${STAGE[row.stage] || row.stage}
        ${row.source ? html` · ${specLink(row.source)}` : null}${row.commit ? html` · <code>${row.commit}</code>` : null}<//>
      <${Fact} label=${tr("Última mudança")}>${shortDate(row.day)} · ${row.via ? tr("palavra de uma pessoa na conversa")
        : row.agent ? tr("por um agente") : tr("por uma pessoa")}${row.by ? html` · ${row.by}` : null}<//>
      ${about ? html`<${Fact} label=${tr("Sobre o quenching")}><code>${[about.flow, about.step, about.code, about.defect, about.version].filter(Boolean).join(" · ")}</code><//>` : null}
    </dl><//>
    <${Card} title=${tr("Destino")} data-test="destination"><dl class="facts">
      <${Fact} label=${tr("Estado")}>${STATE[row.state]} · ${ago(row.ageDays)}<//>
      ${row.spec ? html`<${Fact} label=${tr("Spec do reparo")}>${specLink(row.spec)}<//>` : null}
      ${row.repair ? html`<${Fact} label=${tr("Reparo")}><code>${row.repair}</code><//>` : null}
      ${row.answer ? html`<${Fact} label=${tr("Resposta")}>${row.answer}<//>` : null}
      ${row.outcome ? html`<${Fact} label=${tr("Como terminou")}>${row.outcome}<//>` : null}
      ${row.reason ? html`<${Fact} label=${tr("Motivo@@finding")}>${row.reason}<//>` : null}
      ${proof && proof.spec ? html`<${Fact} label=${tr("Prova")}>${specLink(proof.spec)}<//>` : null}
      ${proof && proof.commit ? html`<${Fact} label=${tr("Prova")}><code>${proof.commit}</code><//>` : null}
    </dl><//>
    <${Card} title=${tr("Próximo passo")}><${CopyCommand} command=${row.next} /><//>`;
}

export function FindingView({ id, tick }) {
  const res = useResource(read("findings", { id }), tick);
  const row = res.data && res.data.findings[0];
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Achados"), href: last }, { text: plain(id) }]}
      title=${row ? row.title : tr("Achado")}
      badges=${row ? html`<${Tag} tone=${severity(row)[1]}>${tr("severidade {word}", { word: severity(row)[0] })}<//>
        <${Pill} data-test="state">${STATE[row.state]}<//><${Marks} row=${row} />${row.theme ? html`<${Tag} tone="outline">${row.theme}<//>` : null}` : null}>
    <${ResourceView} resource=${res}>${(d) => (!d.supported ? html`<${NoStore} />` : d.findings.length ? html`<${One} row=${d.findings[0]} />`
      : html`<${Empty} text=${tr("Não há achado com este id.")} />`)}<//><//>`;
}
