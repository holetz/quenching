// A tela "Solicitações": um formulário, onde quem precisa de algo pede, e a tabela de todos os pedidos, não só os de quem
// olha. O pedido é uma escrita com chave de envio: mandar de novo o mesmo texto depois de uma resposta perdida não cria
// outro. Uma linha abre o painel de detalhe, que nesta tela só lê.
import {
  html, useState, useRef, useResource, ResourceView, Page, Card, Pill, Segmented, Select, SearchField, Notice, Checking,
  api, detailHref, dayMonth, useSendKey, allowed, UNSURE, STEP_WORD, tr,
} from "/static/js/kit.js";

const BASE = "/api/panels/solicitacoes";
const WORD = {
  requested: [tr("Solicitada"), "accent"], "waiting-information": [tr("Aguardando informação"), "attention"],
  accepted: [tr("Aceita"), "ok"], abandoned: [tr("Abandonada@@request"), "neutral"],
};
const FILTERS = [["", tr("Todas")], ["requested", tr("Solicitadas")], ["waiting-information", tr("Aguardando informação")],
  ["accepted", tr("Aceitas")], ["abandoned", tr("Abandonadas")]];
const NO_TEAM = "-";

const under = (r) => (r.situation === "accepted" ? tr("Etapa: {step}", { step: STEP_WORD[r.step] || "—" })
  : r.situation === "abandoned" ? tr("Veja o motivo no detalhe")
    : r.situation === "waiting-information" ? tr("Espera resposta de {who}", { who: r.by }) : tr("Espera análise"));

function Form({ data, onSent }) {
  const [values, setValues] = useState(() => ({ title: "", type: data.types[0]?.id || "",
    subject: data.default_subject || data.subjects[0]?.id || "", desired: "", today: "", need: "" }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const once = useSendKey();
  const set = (name) => (event) => setValues((old) => ({ ...old, [name]: event.target.value }));
  const send = async (event) => {
    event.preventDefault();
    const missing = [["title", tr("o título")], ["today", tr("o que acontece hoje")], ["need", tr("o que você precisa")]]
      .filter(([name]) => !values[name].trim()).map(([, word]) => word);
    if (missing.length) {
      const last = missing.pop();
      setError(tr("Preencha {list}.", { list: missing.length ? missing.join(", ") + tr(" e ") + last : last }));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const done = await once((body) => api(`${BASE}/send`, { method: "POST", body }), values);
      setValues((old) => ({ ...old, title: "", desired: "", today: "", need: "" }));
      onSent(done.spec);
    } catch (e) { setError(e.offline ? UNSURE : e.message); }
    setBusy(false);
  };
  return html`<${Card} data-test="request-new" aria-label=${tr("Nova solicitação")}>
    <form class="form request-form" onSubmit=${send} novalidate>
      <h2>${tr("Nova solicitação")}</h2>
      <div class="request-fields">
        <label class="wide">${tr("Título")}<input type="text" value=${values.title} maxlength="120" data-test="request-title"
          placeholder=${tr("Resuma o pedido em uma frase")} onInput=${set("title")} /></label>
        ${data.types.length ? html`<label>${tr("Tipo")}<select value=${values.type} data-test="request-type" onChange=${set("type")}>
          ${data.types.map((t) => html`<option value=${t.id}>${t.name}</option>`)}</select></label>` : null}
        <label>${tr("Assunto")}<select value=${values.subject} data-test="request-subject" onChange=${set("subject")}>
          ${data.subjects.map((s) => html`<option value=${s.id}>${s.name}</option>`)}<option value="">${tr("Não sei")}</option></select></label>
        <label>${tr("Prazo desejado (opcional)")}<input type="date" value=${values.desired} min=${data.today} data-test="request-desired"
          onInput=${set("desired")} /></label>
      </div>
      <div class="request-texts">
        <label>${tr("O que acontece hoje")}<textarea rows="3" value=${values.today} data-test="request-today"
          placeholder=${tr("Conte o problema e quem ele afeta")} onInput=${set("today")}></textarea></label>
        <label>${tr("O que você precisa")}<textarea rows="3" value=${values.need} data-test="request-need"
          placeholder=${tr("Conte o resultado que resolveria")} onInput=${set("need")}></textarea></label>
      </div>
      ${error ? html`<p class="notice notice-error" role="alert" data-test="request-error">${error}</p>` : null}
      <div class="request-send">
        <button type="submit" class="btn primary" disabled=${busy || !data.writable} data-test="request-send">${tr("Enviar solicitação")}</button>
        <span class="note" data-test="request-who">${data.writable ? (data.me ? tr("Enviada como {name}. ", { name: data.me }) : "")
          + tr("Todos com acesso ao portal podem ver o pedido.") : tr("as escritas estão desligadas neste portal")}</span></div>
    </form><//>`;
}

function Table({ data, filters, onFilter }) {
  const { q, team, situation } = filters;
  const text = q.trim().toLowerCase();
  const base = data.rows.filter((r) => (!text || `${r.id} #${r.id} ${r.title} ${r.by}`.toLowerCase().includes(text))
    && (!team || (r.team || NO_TEAM) === team));
  const shown = base.filter((r) => !situation || r.situation === situation);
  const open = new URLSearchParams(location.hash.split("?")[1]).get("d");
  return html`<section class="card card-flush" aria-label=${tr("Todas as solicitações")} data-test="requests">
    <div class="marco-bar request-bar">
      <h2>${tr("Todas as solicitações")}</h2>
      <${SearchField} label=${tr("Buscar por título, número ou pessoa")} value=${q} onInput=${(v) => onFilter({ q: v })} test="request-search" />
      <${Select} label=${tr("Time")} value=${team} onPick=${(v) => onFilter({ team: v })} all=${tr("Todos")}
        options=${[...data.teams.map((t) => [t, t]), [NO_TEAM, tr("A definir")]]} test="request-team" />
      <span class="request-situations"><${Segmented} label=${tr("Situação")} value=${situation} onPick=${(v) => onFilter({ situation: v })}
          test="request-situation" options=${FILTERS.map(([id, word]) => [id, word, base.filter((r) => !id || r.situation === id).length])} />
        <span class="note" role="status" data-test="request-count">${tr("{shown} de {total} solicitações", { shown: shown.length, total: data.rows.length })}</span></span></div>
    <div class="scroll-x"><table class="table request-table"><thead><tr><th>${tr("Solicitação")}</th><th>${tr("Tipo")}</th><th>${tr("Solicitante")}</th>
      <th>${tr("Pedida em")}</th><th>${tr("Situação")}</th><th>${tr("Time e responsável")}</th></tr></thead>
    <tbody>${shown.map((r) => html`<tr key=${r.id} data-request=${r.id} class=${open === `spec:${r.id}` ? "selected" : ""}
        onClick=${(e) => { if (!e.target.closest?.("a")) location.hash = detailHref("spec", r.id); }}>
      <th scope="row"><a href=${detailHref("spec", r.id)}>${r.title}</a><code>${r.id}</code></th>
      <td>${r.type || "—"}</td>
      <td>${r.by}${r.by_team ? html`<span class="sub">${r.by_team}</span>` : null}</td>
      <td class="num">${r.date ? dayMonth(r.date) : "—"}</td>
      <td><${Pill} tone=${WORD[r.situation][1]}>${WORD[r.situation][0]}<//><span class="sub">${under(r)}</span></td>
      <td>${r.team || tr("A definir")}<span class="sub">${r.person || (r.team_suggested ? tr("time sugerido") : "")}</span></td></tr>`)}</tbody></table></div>
    ${shown.length ? null : html`<p class="lane-empty" data-test="request-empty">${tr("Nenhuma solicitação com estes filtros.")}</p>`}</section>`;
}

const ALL = { q: "", team: "", situation: "" };

export default function Solicitacoes({ tick }) {
  const [filters, setFilters] = useState(ALL);
  const [notice, setNotice] = useState(null);
  const res = useResource(`${BASE}/solicitacoes`, tick);
  // Reler não desmonta o formulário: o que se digitou fica.
  const last = useRef(null);
  if (res.data) last.current = res.data;
  const sent = (id) => {
    setFilters(ALL);
    setNotice({ kind: "ok", text: tr("Solicitação {id} enviada. Ela já está na lista.", { id }) });
    location.hash = detailHref("spec", id);
    res.reload();
  };
  return html`<${Page} crumbs=${[{ text: tr("Specs") }, { text: tr("Solicitações") }]} title=${tr("Solicitações")}
      lead=${tr("Peça uma melhoria, uma correção ou um dado novo. O PO ou um desenvolvedor analisa cada pedido e responde aqui.")}>
    <${ResourceView} resource=${{ ...res, data: res.data || last.current }}>${(d) => html`<${Checking} n=${d.checking} />
      <${Notice} notice=${notice} onClose=${() => setNotice(null)} />
      ${allowed(d, "solicitacoes/send") ? html`<${Form} data=${d} onSent=${sent} />`
        : html`<p class="note" data-test="request-closed">${tr("Este portal não recebe solicitações: peça a quem o serve.")}</p>`}
      <${Table} data=${d} filters=${filters} onFilter=${(change) => setFilters((old) => ({ ...old, ...change }))} />
      <code class="command" data-test="view-cli">${d.cli}</code>`}<//><//>`;
}
