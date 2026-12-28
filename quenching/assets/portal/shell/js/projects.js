// Os diálogos de projeto, que a tela Projeto, o Board e a tela de uma spec dividem. Cada escrita é um `project-set`
// pelo painel; o que já foi digitado fica na tela quando o store recusa. Quem não abre um diálogo não lê nada por ele.
import {
  html, useState, useResource, ResourceView, Dialog, SearchField, api,
} from "/static/js/kit.js";
// direto de words.js: o kit reexporta este módulo, e as palavras do topo são lidas antes do corpo do kit
import { tr, trn } from "/static/js/words.js";

const PORTFOLIO = "/api/panels/portfolio";
const TASKS = "/api/panels/tarefas";
const post = (base, name, body) => api(`${base}/${name}`, { method: "POST", body });
const SHOWN = 30;

export const STATE_WORD = { active: tr("Ativo"), paused: tr("Pausado"), done: tr("Concluído") };
// Um projeto pausado ou concluído só é oferecido dizendo o estado.
export const projectLabel = (p) => (p.state === "active" ? p.name : tr("{name} ({state})", { name: p.name, state: STATE_WORD[p.state] || p.state }));
export const projectHref = (id) => "#/portfolio/projeto/" + encodeURIComponent(id);
export const NEW_PROJECT = "+new";      // um id de projeto começa com letra ou número

const KIND = { epics: tr("Épicos e features"), milestones: tr("Marcos"), specs: tr("Specs") };

// A busca sobre o que existe, com o que foi marcado sempre à vista. `held` é o que o projeto já liga e não é oferecido.
function Picker({ options, chosen, onToggle, held = {} }) {
  const [text, setText] = useState("");
  const q = text.trim().toLowerCase();
  const matches = (row) => !q || row.title.toLowerCase().includes(q) || row.id.toLowerCase().includes(q) || `#${row.id}`.includes(q);
  const count = Object.values(chosen).reduce((n, ids) => n + ids.length, 0);
  return html`<div class="project-picker" data-test="project-picker">
    <${SearchField} label=${tr("Buscar épicos, marcos e specs")} value=${text} onInput=${setText} test="project-search" />
    <span class="note" aria-live="polite">${trn("{n} marcado", "{n} marcados", count)}</span>
    <div class="picker-list">${Object.keys(KIND).map((kind) => {
      const rows = (options[kind] || []).filter((r) => !(held[kind] || []).includes(r.id));
      const found = rows.filter(matches);
      const marked = found.filter((r) => chosen[kind].includes(r.id));
      const shown = [...marked, ...found.filter((r) => !chosen[kind].includes(r.id)).slice(0, Math.max(SHOWN - marked.length, 0))];
      if (!shown.length) return null;
      return html`<fieldset key=${kind}><legend>${KIND[kind]}</legend>
        ${shown.map((r) => html`<label class="pick-row" key=${r.id}><input type="checkbox" checked=${chosen[kind].includes(r.id)}
          onChange=${() => onToggle(kind, r.id)} data-pick=${kind + ":" + r.id} /><code>${kind === "milestones" ? r.id : "#" + r.id}</code><span>${r.title}</span></label>`)}
        ${found.length > shown.length ? html`<span class="note">${tr("Mais {n}: busque para ver.", { n: found.length - shown.length })}</span>` : null}</fieldset>`;
    })}
    ${q && !Object.keys(KIND).some((kind) => (options[kind] || []).some((r) => !(held[kind] || []).includes(r.id) && matches(r)))
      ? html`<p class="note" role="status">${tr("Nada encontrado.")}</p>` : null}</div></div>`;
}

const NONE = { epics: [], milestones: [], specs: [] };
function usePicked() {
  const [chosen, setChosen] = useState(NONE);
  const toggle = (kind, id) => setChosen((old) => ({ ...old, [kind]: old[kind].includes(id) ? old[kind].filter((i) => i !== id) : [...old[kind], id] }));
  return [chosen, toggle];
}

// O envio de um formulário: enquanto vai, o botão espera; a recusa fica no diálogo, com o que foi digitado.
function useSubmit(send) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    if (event) event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await send(event);
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  return { busy, error, submit };
}

const Refusal = ({ error }) => (error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null);
const Actions = ({ onClose, label, disabled, test }) => html`<div class="dialog-actions">
  <button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
  <button type="submit" class="btn primary" disabled=${disabled} data-test=${test}>${label}</button></div>`;

const asSeen = (p) => ({ name: p.name, goal: p.goal || null, owner: p.owner_id || null, state: p.state });

// Criar (sem `project`) ou editar um projeto. `state` é o estado que o botão da tela já escolheu. Depois de uma
// recusa por valor que mudou, os campos que ninguém tocou passam a mostrar o valor atual.
export function ProjectForm({ project, state, onClose, onDone }) {
  const options = useResource(`${PORTFOLIO}/project-form`);
  const [base, setBase] = useState(project ? asSeen(project) : { name: "", goal: null, owner: null, state: "active" });
  const [typed, setTyped] = useState(state ? { state } : {});
  const [why, setWhy] = useState("");
  const [formKey] = useState(() => crypto.randomUUID());   // reenviar este formulário não cria outro
  const [chosen, toggle] = usePicked();
  const value = (name) => (name in typed ? typed[name] : base[name] || "");
  const set = (name) => (event) => setTyped({ ...typed, [name]: event.target.value });
  const form = useSubmit(async () => {
    const fields = { name: value("name"), goal: value("goal"), owner: value("owner") };
    try {
      const done = project
        ? await post(PORTFOLIO, "project-edit", { project: project.id, ...fields, state: value("state"), why, was: base })
        : await post(PORTFOLIO, "project-new", { ...fields, ...chosen, form_key: formKey });
      onDone(done);
    } catch (error) {
      const current = error.body && error.body.current;
      if (current) { setBase(current); onDone(null); }
      throw error;
    }
  });
  const people = options.data ? options.data.people : [];
  return html`<${Dialog} title=${project ? tr("Editar o projeto") : tr("Novo projeto")} onClose=${onClose} test="project-form">
    <form class="form" onSubmit=${form.submit}>
      <label>${tr("Nome")}<input name="name" value=${value("name")} maxlength="200" required onInput=${set("name")} /></label>
      <label>${tr("Objetivo (opcional)")}<textarea name="goal" rows="3" value=${value("goal")} onInput=${set("goal")}></textarea></label>
      <label>${tr("Dono (opcional)")}<select name="owner" value=${value("owner")} onChange=${set("owner")}>
        <option value="">—</option>
        ${value("owner") && !people.some((p) => p.id === value("owner")) ? html`<option value=${value("owner")} selected>${value("owner")}</option>` : null}
        ${people.map((p) => html`<option value=${p.id} selected=${value("owner") === p.id}>${p.name}</option>`)}</select></label>
      ${project ? html`<label>${tr("Estado")}<select name="state" value=${value("state")} onChange=${set("state")}>
          ${Object.entries(STATE_WORD).map(([id, word]) => html`<option value=${id} selected=${value("state") === id}>${word}</option>`)}</select></label>
        <label>${tr("Motivo da mudança (opcional)")}<input name="why" value=${why} onInput=${(e) => setWhy(e.target.value)} /></label>`
        : html`<${ResourceView} resource=${options}>${(d) => html`<${Picker} options=${d} chosen=${chosen} onToggle=${toggle} />`}<//>`}
      <${Refusal} error=${form.error} />
      <${Actions} onClose=${onClose} label=${project ? tr("Salvar") : tr("Criar")} disabled=${form.busy || !value("name").trim()} test="project-save" />
    </form><//>`;
}

const titled = (options, kind, id) => ((options && options[kind]) || []).find((r) => r.id === id) || { id, title: "" };
const named = (id) => (/^\d/.test(id) ? "#" + id : id);

// Por que uma spec já está no projeto sem ligação própria.
const reason = (row) => (row.via === "epic" ? tr("{spec} pelo épico #{because}", { spec: named(row.spec), because: row.because })
  : row.via === "feature" ? tr("{spec} pela feature #{because}", { spec: named(row.spec), because: row.because })
  : row.via === "milestone" ? tr("{spec} pelo marco {because}", { spec: named(row.spec), because: row.because })
  : row.via === "dependency" ? tr("{spec} como dependência da #{because}", { spec: named(row.spec), because: row.because })
  : row.via === "direct" ? tr("{spec} por ligação própria", { spec: named(row.spec) }) : tr("{spec} não está nele", { spec: named(row.spec) }));

// O que um `project-link` fez, em frases: o que entrou, o que saiu e o que ficou como estava, e por quê.
export function linkWords(done) {
  const list = (ids) => ids.map(named).join(", ");
  return [
    done.added.length ? tr("Entraram no projeto: {list}.", { list: list(done.added) }) : "",
    done.removed.length ? tr("Saíram do projeto: {list}.", { list: list(done.removed) }) : "",
    done.already.length ? tr("Já estavam no projeto e não foram ligadas de novo: {list}.", { list: done.already.map(reason).join("; ") }) : "",
    done.kept.length ? tr("Sem ligação própria para desligar: {list}.", { list: done.kept.map(reason).join("; ") }) : "",
  ].filter(Boolean).join(" ");
}

// Ligar ao projeto o que existe e ele ainda não liga.
export function LinkDialog({ project, onClose, onDone }) {
  const options = useResource(`${PORTFOLIO}/project-form`);
  const [chosen, toggle] = usePicked();
  const form = useSubmit(async () => {
    onDone(await post(PORTFOLIO, "project-link", { project: project.id, add: [...chosen.epics, ...chosen.specs], add_milestones: chosen.milestones }));
    onClose();
  });
  const held = Object.fromEntries(Object.entries(project.linked).map(([kind, rows]) => [kind, rows.map((r) => r.id)]));
  return html`<${Dialog} title=${tr("Ligar a {name}", { name: projectLabel(project) })} onClose=${onClose} test="project-link">
    <form class="form" onSubmit=${form.submit}>
      <${ResourceView} resource=${options}>${(d) => html`<${Picker} options=${d} chosen=${chosen} onToggle=${toggle} held=${held} />`}<//>
      <${Refusal} error=${form.error} />
      <${Actions} onClose=${onClose} label=${tr("Ligar")} disabled=${form.busy || !Object.values(chosen).some((ids) => ids.length)} test="project-link-save" />
    </form><//>`;
}

export function RemoveDialog({ project, onClose, onDone, onStale }) {
  const [seen, setSeen] = useState(() => asSeen(project));   // o que o diálogo mostra é o que o próximo envio leva
  const form = useSubmit(async () => {
    try {
      onDone(await post(PORTFOLIO, "project-remove", { project: project.id, was: seen }));
    } catch (error) {
      if (error.body && error.body.current) setSeen(error.body.current);
      onStale();
      throw error;
    }
  });
  return html`<${Dialog} title=${tr("Remover o projeto")} onClose=${onClose} test="project-remove">
    <form class="form" onSubmit=${form.submit}>
      <p>${tr("Remover {name}? Só um projeto sem nada ligado sai; o que aconteceu com ele fica no histórico do store.", { name: seen.name })}</p>
      <${Refusal} error=${form.error} />
      <${Actions} onClose=${onClose} label=${tr("Remover")} disabled=${form.busy} test="project-remove-save" />
    </form><//>`;
}

// O projeto que todas as specs escolhidas têm só por herança (`holds` de `project-holding`): não se oferece para ligar.
export const heldThrough = (specs) => (p) => specs.every((spec) => p.holds[spec] && !p.holds[spec].direct);

// Pôr num projeto, ou tirar dele, as specs escolhidas no Board ou na tela de uma spec.
// Com `onRequest` a escolha não é gravada: vai para o pedido ao fluxo do PO.
export function SpecProjects({ specs, onClose, onDone, onRequest }) {
  const res = useResource(`${TASKS}/project-holding?specs=${encodeURIComponent(specs.join(","))}`);
  const [picked, setPicked] = useState("");
  const [said, setSaid] = useState("");
  const form = useSubmit(async (event) => {
    const mode = (event.submitter && event.submitter.value) || "add";
    setSaid("");
    if (onRequest) { onRequest(mode, picked); setSaid(tr("Anotado no pedido.")); return; }
    const done = await post(TASKS, "project-link", { project: picked, [mode]: specs });
    setSaid(linkWords(done));
    res.reload();
    onDone();
  });
  const title = specs.length === 1 ? tr("Projetos da #{id}", { id: specs[0] }) : trn("Projetos de {n} spec", "Projetos de {n} specs", specs.length);
  return html`<${Dialog} title=${title} onClose=${onClose} test="spec-projects">
    <${ResourceView} resource=${res}>${(d) => {
      const holding = d.projects.filter((p) => Object.keys(p.holds).length);
      // O herdado por todas se mostra à parte e não é oferecido.
      const through = heldThrough(specs);
      const inherited = holding.filter(through);
      const offered = d.projects.filter((p) => !through(p));
      const chosen = offered.some((p) => p.id === picked) ? picked : "";      // tirado, pode ter passado a herdado
      const listed = (rows, test) => html`<ul class="project-holds" data-test=${test}>${rows.map((p) => html`<li key=${p.id}><a href=${projectHref(p.id)}>${projectLabel(p)}</a>
          <span class="note">${Object.entries(p.holds).map(([spec, row]) => reason({ spec, via: row.direct ? "direct" : row.via, because: row.because })).join("; ")}</span></li>`)}</ul>`;
      return d.projects.length ? html`<form class="form" onSubmit=${form.submit}>
        ${holding.length > inherited.length ? listed(holding.filter((p) => !through(p)), "linked-projects")
          : inherited.length ? null : html`<p class="note">${tr("Em nenhum projeto.")}</p>`}
        ${inherited.length ? html`<h3 class="sub-head">${tr("Herdados")}</h3>${listed(inherited, "inherited-projects")}` : null}
        <label>${tr("Projeto")}<select name="project" value=${chosen} required onChange=${(e) => { setPicked(e.target.value); setSaid(""); }}>
          <option value="">${tr("Escolha…")}</option>${offered.map((p) => html`<option value=${p.id} selected=${chosen === p.id}>${projectLabel(p)}</option>`)}</select></label>
        ${said ? html`<p class="notice notice-ok" role="status" data-test="link-said">${said}</p>` : null}
        <${Refusal} error=${form.error} />
        <div class="dialog-actions">
          <button type="button" class="btn" onClick=${onClose}>${tr("Fechar")}</button>
          <button type="submit" class="btn" value="remove" disabled=${form.busy || !chosen} data-test="project-take">${tr("Tirar do projeto")}</button>
          <button type="submit" class="btn primary" value="add" disabled=${form.busy || !chosen} data-test="project-put">${tr("Pôr no projeto")}</button></div></form>`
        : html`<p>${tr("Nenhum projeto declarado.")} <a href=${projectHref(NEW_PROJECT)}>${tr("Novo projeto")}</a></p>
          <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Fechar")}</button></div>`;
    }}<//><//>`;
}
