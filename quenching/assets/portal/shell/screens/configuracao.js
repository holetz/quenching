// A tela "Configuração": as chaves do `cq config` e as que as extensões declaram, por seção, com o valor em cada camada e
// qual delas vale. Uma edição fica na tela até a revisão, que mostra as linhas de cada arquivo e só então grava. O modelo,
// os editores e a revisão estão em /static/screens/configuracao/.
import {
  html, useState, useEffect, useRef, useResource, ResourceView, Page, SearchField, Select, Tag, tr, trn,
} from "/static/js/kit.js";
import {
  FILTERS, LAYER, build, canWrite, held, inForce, isStaged, noteOf, orderOf, passes, same, short, shownLayers, slot, targetOf,
  winner, wrong,
} from "/static/screens/configuracao/model.js";
import { Editor, WIDE } from "/static/screens/configuracao/editors.js";
import { Review } from "/static/screens/configuracao/review.js";

const LOGO = "shared.portal.brand.logo";
// As camadas como abas, e o que cada uma quer dizer.
const TABS = [
  ["force", tr("Em vigor"), tr("o que vale agora"), tr("O valor que vale neste repositório e a camada de onde ele vem. Ao editar, você escolhe onde gravar.")],
  ["user", LAYER.user, tr("você, em todo projeto"), tr("As suas preferências em todos os repositórios desta máquina, fora do git.")],
  ["project", LAYER.project, tr("o time, por PR"), tr("O combinado do time para este repositório. A mudança entra por commit e PR.")],
  ["branch", LAYER.branch, tr("o time, nas specs"), tr("A configuração das specs, na branch do store. A gravação vai direto para o remoto.")],
  ["local", LAYER.local, tr("você, neste checkout"), tr("O que só vale nesta cópia do repositório, fora do git.")],
];
const EFFECT = {
  deploy: tr("No próximo deploy do quenching"), commit: tr("No próximo commit"), push: tr("No próximo push"), capture: tr("Nas specs criadas depois"),
  "default-branch": tr("Quando a mudança chega à branch padrão"),
};
// O que está alterado e não gravado sobrevive a sair da tela e voltar; recarregar a página pergunta antes.
let kept = {};

// A logo em vigor sobre o grafite do topo, onde ela precisa ser legível; sem uma que o portal possa servir, diz isso.
function LogoPreview({ stamp }) {
  const [broken, setBroken] = useState(null);
  return html`<div class="logo-preview" data-test="logo-preview">${broken === stamp
    ? html`<span>${tr("Nenhuma logo em vigor: o portal mostra o nome. Se há uma declarada, o cq doctor diz por que foi recusada.")}</span>`
    : html`<img src=${"/brand/logo?v=" + encodeURIComponent(stamp)} loading="lazy" alt=${tr("A logo em vigor sobre o fundo do topo")} onError=${() => setBroken(stamp)} />`}</div>`;
}

// O valor em cada camada, da mais fraca para a que vence.
function Strip({ item, staged, layer, onLayer }) {
  const now = winner(item, staged);
  return html`<div class="cfg-strip" role="group" aria-label=${tr("Valor em cada camada")}>${["default", ...shownLayers(item)].map((name, i) => {
    const value = held(item, staged, name), has = value !== undefined;
    const kind = name === now ? "wins" : has ? (name === "default" ? "" : "lost") : "unset";
    const said = [LAYER[name] + ": " + short(item, value), name === now ? tr("em vigor") : has && name !== "default" ? tr("sobreposto") : ""].filter(Boolean).join(", ");
    const body = html`<span>${LAYER[name]}</span> <span class="cfg-value">${short(item, value)}</span>`;
    return html`${i ? html`<span aria-hidden="true" class="crumb-sep">›</span>` : null}${name === "default"
      ? html`<span class=${"cfg-layer " + kind} aria-label=${said} role="img">${body}</span>`
      : html`<button type="button" class=${"cfg-layer " + kind} data-layer=${name} aria-label=${said} aria-pressed=${layer === name ? "true" : "false"} onClick=${() => onLayer(name)}>${body}</button>`}`;
  })}</div>`;
}

function Details({ item }) {
  const { row, words, layout } = item, fallback = row.default;
  const facts = [
    [tr("Chave@@setting"), html`<code>${item.key}</code>`], [tr("Quem vence"), orderOf(item)],
    [tr("Padrão@@layer"), Array.isArray(fallback) && fallback.length ? fallback.join(", ") : short(item, fallback)],
    [tr("Quem usa"), html`<code>${row.reader}</code>`], [tr("Passa a valer"), EFFECT[layout.effect] || tr("Na próxima leitura, sem reiniciar nada")],
    row.minimum !== undefined || row.maximum !== undefined ? [tr("Limites"), row.maximum === undefined ? tr("a partir de {n}", { n: row.minimum })
      : tr("de {min} a {max}", { min: row.minimum ?? "—", max: row.maximum })] : null,
  ].filter(Boolean);
  const options = Object.entries(words.options || {});
  return html`<div class="cfg-details cfg-wide">
    ${words.details ? html`<p>${words.details}</p>` : null}
    ${words.warning ? html`<p class="cfg-warning"><strong>${tr("Atenção:")}</strong> ${words.warning}</p>` : null}
    <dl>${facts.map(([name, value]) => html`<div key=${name}><dt>${name}</dt><dd>${value}</dd></div>`)}</dl>
    ${options.length ? html`<ul>${options.map(([id, said]) => html`<li key=${id}><strong>${said.title}</strong> <code>${id}</code> ${said.text || ""}</li>`)}</ul>` : null}</div>`;
}

function Row({ item, staged, bad, view, canEdit, resets, onEdit, onDrop, onWrong, onLayer, stamp }) {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState("");
  const { words, row, layout } = item;
  const layer = view === "force" ? chosen || targetOf(item, staged) : view;
  const own = held(item, staged, layer), edit = staged[slot(item.key, layer)];
  const now = winner(item, staged), value = own === undefined ? inForce(item, staged) : own;
  const error = bad[slot(item.key, layer)] || (edit && !edit.unset ? wrong(item, edit.value, edit.rows) : "");
  const note = noteOf(item, staged, layer), write = canEdit && canWrite(item, layer);
  const elements = layer === "branch" && layout.elements;
  const outside = !item.layers.includes(layer);
  const editor = html`<${Editor} key=${layer + resets} item=${item} value=${value} rows=${edit && edit.rows} disabled=${!write}
    onChange=${(next, rows) => onEdit(item, layer, next, rows)} onWrong=${(why) => onWrong(item, layer, why)} />`;
  const open_ = item.layers.filter((name) => canWrite(item, name));
  return html`<li class=${"cfg-row" + (isStaged(item, staged) ? " cfg-staged" : "")} data-key=${item.key}>
    <div class="cfg-text">
      <div class="cfg-head"><h4>${words.title}</h4>${layout.legacy ? html`<${Tag}>${tr("em desuso")}<//>` : null}
        ${isStaged(item, staged) ? html`<span class="cfg-dot">${tr("não gravada")}</span>` : null}</div>
      <p>${words.text}</p>
      <${Strip} item=${item} staged=${staged} layer=${view} onLayer=${onLayer} />
      ${note ? html`<p class="cfg-note" data-test="cfg-note">${note}</p>` : null}
      ${elements ? html`<p class="cfg-note">${tr("Na branch, cada item tem arquivo e histórico próprios. Edite na tela dele, ou com `cq specs {verb}`.", { verb: layout.elements })}</p>` : null}
      ${outside ? html`<p class="cfg-note">${tr("Esta configuração não é desta camada. O valor está no arquivo e pode ser removido.")}</p>` : null}
      <button type="button" class="cfg-link" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>${open ? tr("Fechar detalhes") : tr("Detalhes")}</button>
    </div>
    <div class="cfg-control">
      ${WIDE.includes(item.kind) ? null : editor}
      ${error ? html`<p class="cfg-error" role="alert">${error}</p>` : null}
      ${canEdit && view === "force" && open_.length > 1 ? html`<label class="cfg-target">${tr("Gravar em")} <select value=${layer} aria-label=${tr("Gravar {title} em", { title: words.title })}
          onChange=${(e) => setChosen(e.target.value)}>${open_.map((name) => html`<option value=${name} selected=${name === layer}>${LAYER[name]}</option>`)}</select></label>`
        : view === "force" ? (canEdit && write ? html`<span class="note">${tr("Grava em {layer}", { layer: LAYER[layer] })}</span>` : null)
        : own === undefined ? html`<span class="note">${now === "default" && row.default === null ? tr("Ninguém definiu ainda.")
          : tr("Herdado de {from}. Editar cria um valor em {layer}.", { from: LAYER[now], layer: LAYER[layer] })}</span>` : null}
      ${edit ? html`<button type="button" class="cfg-link" onClick=${() => onDrop(slot(item.key, layer))}>${tr("Desfazer a alteração")}</button>`
        : canEdit && own !== undefined && !elements ? html`<button type="button" class="cfg-link" onClick=${() => onEdit(item, layer, null)}>${tr("Remover de {layer}", { layer: LAYER[layer] })}</button>` : null}
    </div>
    ${WIDE.includes(item.kind) ? html`<div class="cfg-wide">${editor}</div>` : null}
    ${item.key === LOGO ? html`<div class="cfg-wide"><${LogoPreview} stamp=${stamp} /></div>` : null}
    ${open ? html`<${Details} item=${item} />` : null}</li>`;
}

function Menu({ groups, current, counts, staged, onPart }) {
  return html`<nav class="cfg-menu" aria-label=${tr("Seções")}>${groups.map((group) => html`<div key=${group.id}>
    <p class="cfg-group">${group.extension ? tr("Extensão {name}", { name: group.title }) : group.title}</p>
    <ul>${group.sections.map((section) => {
      const on = section.id === current;
      return html`<li key=${section.id}><a href=${"#/configuracao/" + section.id} aria-current=${on ? "page" : undefined} class=${counts[section.id] ? "" : "cfg-empty"}>
          <span>${section.title}</span>${section.parts.some((part) => part.items.some((item) => isStaged(item, staged)))
            ? html`<span class="cfg-mark" role="img" aria-label=${tr("Tem alteração não gravada")}></span>` : null}<span class="num">${counts[section.id]}</span></a>
        ${on && section.parts.length > 1 ? html`<ul class="cfg-parts">${section.parts.map((part) => html`<li key=${part.id}><button type="button" onClick=${() => onPart(part.id)}>${part.title}</button></li>`)}</ul>` : null}</li>`;
    })}</ul></div>`)}</nav>`;
}

function Settings({ panel, view, schema, guide, reload, canEdit }) {
  const [staged, setStaged] = useState(kept);
  const [bad, setBad] = useState({});
  const [layer, setLayer] = useState("force");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [reviewing, setReviewing] = useState(false);
  const [notice, setNotice] = useState("");
  const [resets, setResets] = useState(0);
  const body = useRef(null);
  const { items, groups, sections } = build(schema, guide);
  const count = Object.keys(staged).length;
  kept = staged;
  useEffect(() => {
    if (!count) return undefined;
    const ask = (event) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [count > 0]);
  // ir a outra seção pelo menu, ou pelo endereço, larga a busca que escondia a seção
  useEffect(() => { setQuery(""); setFilter("all"); }, [view]);

  const forget = (where, setter) => setter((old) => { const next = { ...old }; delete next[where]; return next; });
  const drop = (where) => { forget(where, setStaged); forget(where, setBad); setResets((n) => n + 1); };
  const edit = (item, at, value, rows) => {
    const where = slot(item.key, at), before = item.declared[at];
    setNotice("");
    if (value === null ? before === undefined : same(value, before) && (!rows || !wrong(item, value, rows))) forget(where, setStaged);
    else setStaged((old) => ({ ...old, [where]: value === null ? { unset: true } : { value, rows } }));
  };
  const flag = (item, at, why) => (why ? setBad((old) => ({ ...old, [slot(item.key, at)]: why })) : forget(slot(item.key, at), setBad));
  const written = (layers, partly) => {
    setStaged((old) => Object.fromEntries(Object.entries(old).filter(([where]) => !layers.includes(where.slice(where.lastIndexOf("|") + 1)))));
    setBad({});
    setResets((n) => n + 1);
    reload();
    if (partly) return;
    setReviewing(false);
    const effects = new Set(Object.keys(staged).map((where) => items[where.slice(0, where.lastIndexOf("|"))]).filter(Boolean).map((item) => item.layout.effect));
    setNotice([trn("{n} alteração gravada.", "{n} alterações gravadas.", count), layers.includes("project") ? tr("O arquivo do projeto mudou: faça commit para o time receber.") : "",
      effects.has("deploy") ? tr("Parte delas só vale depois de um deploy do quenching neste repositório.") : ""].filter(Boolean).join(" "));
  };

  const shows = (item) => passes(item, staged, { layer, query, filter });
  const wide = Boolean(query.trim()) || filter !== "all";
  const current = (sections.find((section) => section.id === view) || sections[0]).id;
  const counts = Object.fromEntries(sections.map((section) => [section.id, section.parts.reduce((n, part) => n + part.items.filter(shows).length, 0)]));
  const shown = wide ? sections.filter((section) => counts[section.id]) : sections.filter((section) => section.id === current);
  const errors = Object.keys(bad).length + Object.entries(staged).filter(([where, edited]) => {
    const item = items[where.slice(0, where.lastIndexOf("|"))];
    return item && !edited.unset && wrong(item, edited.value, edited.rows);
  }).length;
  const toPart = (id) => { const part = body.current && body.current.querySelector(`[data-part="${id}"]`); if (part) part.scrollIntoView({ block: "start" }); };
  const [, , , means] = TABS.find(([id]) => id === layer);
  const file = schema.layerPaths[layer];
  return html`
    <div class="cfg-top"><${SearchField} label=${tr("Buscar por nome, descrição ou chave")} value=${query} onInput=${setQuery} test="cfg-search" />
      <${Select} label=${tr("Mostrar")} value=${filter} options=${FILTERS} onPick=${setFilter} test="cfg-filter" /></div>
    <section class="card card-flush cfg-layers" aria-label=${tr("Camada")}>
      <div class="cfg-tabs" role="group" aria-label=${tr("Camada da configuração")}>${TABS.map(([id, name, about]) => html`<button type="button" key=${id} data-tab=${id} aria-pressed=${layer === id ? "true" : "false"}
        onClick=${() => setLayer(id)}><strong>${name}</strong><span>${about}</span></button>`)}</div>
      <p>${means} ${file ? html`<code>${file}</code>` : layer === "branch" ? tr("Este repositório não guarda configuração na branch.") : null}</p></section>
    ${canEdit ? null : html`<p class="notice" role="status">${tr("Somente leitura: o portal foi aberto sem escritas.")}</p>`}
    ${schema.warnings.length ? html`<ul class="notice notice-stale cfg-warnings">${schema.warnings.map((text) => html`<li key=${text}>${text}</li>`)}</ul>` : null}
    <p class=${notice ? "notice notice-ok" : "sr-only"} role="status" data-test="notice">${notice}</p>
    <div class="cfg-body" ref=${body}>
      <${Menu} groups=${groups} current=${wide ? "" : current} counts=${counts} staged=${staged} onPart=${toPart} />
      <label class="cfg-pick">${tr("Seção")}<select value=${current} onChange=${(e) => { location.hash = "#/configuracao/" + e.target.value; }}>${groups.map((group) => html`<optgroup key=${group.id} label=${group.title}>
        ${group.sections.map((section) => html`<option value=${section.id} selected=${section.id === current}>${section.title}</option>`)}</optgroup>`)}</select></label>
      <div class="cfg-main">
        ${shown.length ? null : html`<div class="card" data-test="cfg-none"><p>${tr("Nenhuma configuração com esta busca e este filtro.")}</p>
          <button type="button" class="btn btn-small" onClick=${() => { setQuery(""); setFilter("all"); }}>${tr("Limpar busca e filtro")}</button></div>`}
        ${shown.map((section) => {
          const all = section.parts.reduce((n, part) => n + part.items.length, 0), left = wide ? 0 : all - counts[section.id];
          return html`<div class="cfg-section" key=${section.id} data-section=${section.id}><header><h2>${section.title}</h2><p>${section.text}</p></header>
            ${left ? html`<p class="note">${left === all ? tr("Nada nesta seção é gravado nesta camada.") : trn("{n} configuração desta seção não é gravada nesta camada e não aparece aqui.", "{n} configurações desta seção não são gravadas nesta camada e não aparecem aqui.", left)}
              ${" "}<button type="button" class="cfg-link" onClick=${() => setLayer("force")}>${tr("Ver em Em vigor")}</button></p>` : null}
            ${section.parts.map((part) => {
              const rows = part.items.filter(shows);
              return rows.length ? html`<section class="card card-flush cfg-part" key=${part.id} data-part=${part.id}><header><h3>${part.title}</h3>${part.text ? html`<p>${part.text}</p>` : null}</header>
                <ul>${rows.map((item) => html`<${Row} key=${item.key} item=${item} staged=${staged} bad=${bad} view=${layer} canEdit=${canEdit} resets=${resets} onEdit=${edit} onDrop=${drop}
                  onWrong=${flag} onLayer=${setLayer} stamp=${JSON.stringify(item.declared)} />`)}</ul></section>` : null;
            })}</div>`;
        })}</div></div>
    ${count || errors ? html`<div class="cfg-bar" role="region" aria-label=${tr("Alterações não gravadas")} data-test="cfg-bar"><p><strong>${trn("{n} alteração não gravada", "{n} alterações não gravadas", count)}</strong>
        ${errors ? html` <span class="cfg-error">${trn("{n} precisa de correção", "{n} precisam de correção", errors)}</span>` : null}</p>
      <button type="button" class="btn" onClick=${() => { setStaged({}); setBad({}); setResets((n) => n + 1); }}>${tr("Descartar")}</button>
      <button type="button" class="btn primary" disabled=${errors > 0} onClick=${() => setReviewing(true)}>${tr("Revisar e gravar")}</button></div>` : null}
    ${reviewing ? html`<${Review} path=${`/api/panels/${encodeURIComponent(panel.id)}/apply`} items=${items} staged=${staged} onDrop=${drop} onClose=${() => setReviewing(false)} onWritten=${written} />` : null}`;
}

export default function Configuracao({ panel, view, tick }) {
  const base = `/api/panels/${encodeURIComponent(panel.id)}/`;
  const schema = useResource(base + "schema", tick);
  const guide = useResource(base + "guide");
  const shell = useResource("/api/shell", tick);
  return html`<${Page} crumbs=${[{ text: tr("Suporte") }, { text: tr("Configuração") }]} title=${tr("Configuração")}
      lead=${tr("Cada configuração do quenching e das extensões, o que ela muda e de qual camada vem o valor. Nada é gravado antes da revisão.")}>
    <section class="cfg" data-test="configuracao">
      <${ResourceView} resource=${guide}>${(words) => html`<${ResourceView} resource=${schema}>${(data) => html`<${Settings} panel=${panel} view=${view}
        schema=${data} guide=${words} reload=${schema.reload} canEdit=${!(shell.data && shell.data.read_only)} />`}<//>`}<//>
    </section><//>`;
}
