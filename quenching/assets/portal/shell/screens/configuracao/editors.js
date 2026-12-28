// Os editores da tela Configuração: um por tipo de valor. Cada um recebe o valor da camada em edição e chama `onChange`
// com o novo; `null` é "sem valor", e um campo de texto esvaziado continua sendo o valor vazio, que a linha recusa: voltar ao
// herdado enquanto a pessoa digita trocaria o texto debaixo dela. Nada aqui grava.
import { html, useState, tr, formatNumber, parseNumber } from "/static/js/kit.js";
import { at, join, outer, put, shaped, split, unitOf } from "/static/screens/configuracao/model.js";

function Toggle({ on, label, onChange, disabled }) {
  return html`<button type="button" class="cfg-toggle" role="switch" aria-checked=${on ? "true" : "false"} aria-label=${label} disabled=${disabled}
    onClick=${() => onChange(!on)}><span></span></button>`;
}

// Um campo cujo texto não é o valor (um número, uma lista com um item por linha): o texto fica como a pessoa o digita, e só
// muda por fora quando o valor deixa de ser o que ele diz.
function Typed({ value, read, write, onChange, lines, ...rest }) {
  const [text, setText] = useState(write(value));
  const shown = JSON.stringify(read(text)) === JSON.stringify(value) ? text : write(value);
  const type = (e) => { setText(e.target.value); onChange(read(e.target.value)); };
  return lines ? html`<textarea ...${rest} rows=${Math.min(6, shown.split("\n").length)} value=${shown} onInput=${type}></textarea>`
    : html`<input type="text" ...${rest} value=${shown} onInput=${type} />`;
}
const readNumber = (text) => (text.trim() ? parseNumber(text) ?? text : undefined);
const blank = (value) => (value === "" ? undefined : value);
// Uma lista em um campo é um item por linha: um item pode ter vírgula, como `Bash(git add *, git commit *)`.
const readList = (text) => { const found = text.split("\n").map((part) => part.trim()).filter(Boolean); return found.length ? found : undefined; };

const NumberInput = (props) => html`<${Typed} ...${props} inputmode="decimal" read=${readNumber} write=${(v) => formatNumber(v)} />`;

function Choices({ options, titles, value, label, onChange, disabled }) {
  const picked = Array.isArray(value) ? value : [];
  return html`<div class="cfg-choices" role="group" aria-label=${label}>${options.map((id) => html`<button type="button" key=${id} disabled=${disabled}
    aria-pressed=${picked.includes(id) ? "true" : "false"} onClick=${() => onChange(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id])}>${(titles || {})[id] || id}</button>`)}</div>`;
}

// Um campo de um item, pelo seu tipo.
function Cell({ field, titles, value, label, onChange, disabled }) {
  const common = { "aria-label": label, disabled };
  if (field.kind === "boolean") return html`<${Toggle} on=${Boolean(value)} label=${label} disabled=${disabled} onChange=${onChange} />`;
  if (field.kind === "choice") {
    return html`<select ...${common} value=${value || ""} onChange=${(e) => onChange(e.target.value)}><option value="">—</option>
      ${field.options.map((id) => html`<option value=${id} selected=${value === id}>${(titles || {})[id] || id}</option>`)}</select>`;
  }
  if (field.kind === "choices") return html`<${Choices} options=${field.options} titles=${titles} value=${value} label=${label} disabled=${disabled} onChange=${onChange} />`;
  if (field.kind === "number" && !(value && typeof value === "object")) return html`<${NumberInput} ...${common} value=${value} onChange=${onChange} />`;
  // o que não é um texto nem uma lista de textos aparece como está, e o JSON é onde ele muda
  const odd = field.kind === "list" ? value !== undefined && !(Array.isArray(value) && value.every((entry) => typeof entry === "string")) : Boolean(value) && typeof value === "object";
  if (field.kind === "list" && !odd) {
    return html`<${Typed} lines ...${common} class="cfg-mono" placeholder=${tr("um item por linha")} value=${value} read=${readList} write=${(v) => (v || []).join("\n")} onChange=${onChange} />`;
  }
  if (field.kind === "shown" || odd) {
    return html`<span class="cfg-shown">${value === undefined ? "—" : Array.isArray(value) ? value.length : typeof value === "object" ? Object.values(value).join(" – ") : String(value)}</span>`;
  }
  if (field.kind === "any") return html`<${Typed} ...${common} value=${value} read=${readNumber} write=${(v) => (typeof v === "number" ? formatNumber(v) : v || "")} onChange=${onChange} />`;
  return html`<input type=${field.kind === "date" ? "date" : "text"} class=${field.kind === "command" ? "cfg-mono" : ""} ...${common} value=${value || ""} onInput=${(e) => onChange(e.target.value)} />`;
}

function Fields({ item, value, onChange, disabled }) {
  const { fields } = item.layout.editor, { words } = item;
  return html`<div class="cfg-fields">${fields.map((field) => html`<div key=${field.id} class=${field.kind === "command" ? "cfg-field wide" : "cfg-field"}>
    <span>${words.fields[field.id]}</span>
    <${Cell} field=${field} titles=${(words.fieldOptions || {})[field.id]} value=${at(value, field.id)} label=${item.words.title + ": " + words.fields[field.id]} disabled=${disabled}
      onChange=${(next) => onChange(put(value, field.id, next))} />
    ${field.kind !== "choices" ? null : at(value, field.id) === undefined ? html`<span class="note">${tr("Sem valor: vale o padrão do quenching.")}</span>`
      : html`<span class="note">${at(value, field.id).length ? "" : tr("Lista vazia: nenhum deles.") + " "}${disabled ? null
        : html`<button type="button" class="cfg-link" onClick=${() => onChange(put(value, field.id, undefined))}>${tr("Usar o padrão")}</button>`}</span>`}</div>`)}</div>`;
}

function Rows({ item, value, rows, onChange, disabled }) {
  const { editor } = item.layout, { words } = item, named = outer(editor);
  const lines = rows || split(editor, value);
  const save = (next) => onChange(join(editor, next, value), next);
  const edit = (i, field, next) => save(lines.map((line, n) => (n !== i ? line : field.id === named ? { ...line, name: next } : { ...line, data: put(line.data, field.id, next) })));
  const move = (i, by) => { const next = [...lines]; [next[i], next[i + by]] = [next[i + by], next[i]]; save(next); };
  return html`<div class="cfg-rows">
    ${lines.length ? html`<div class="cfg-scroll"><table><thead><tr>${editor.fields.map((field) => html`<th key=${field.id} scope="col">${words.fields[field.id]}</th>`)}<th><span class="sr-only">${tr("Ações@@row")}</span></th></tr></thead>
      <tbody>${lines.map((line, i) => html`<tr key=${i}>${editor.fields.map((field) => html`<td key=${field.id} class=${"cfg-td-" + field.kind + (field.width >= 300 ? " cfg-td-wide" : "")}>
          <${Cell} field=${field} titles=${(words.fieldOptions || {})[field.id]} value=${field.id === named ? line.name : at(line.data, field.id)} disabled=${disabled}
            label=${tr("{field}, item {n}", { field: words.fields[field.id], n: i + 1 })} onChange=${(next) => edit(i, field, next)} /></td>`)}
        <td class="cfg-td-acts">${disabled ? null : html`
          <button type="button" class="cfg-icon" disabled=${i === 0} aria-label=${tr("Subir o item {n}", { n: i + 1 })} onClick=${() => move(i, -1)}>↑</button>
          <button type="button" class="cfg-icon" disabled=${i === lines.length - 1} aria-label=${tr("Descer o item {n}", { n: i + 1 })} onClick=${() => move(i, 1)}>↓</button>
          <button type="button" class="cfg-icon" aria-label=${tr("Remover o item {n}", { n: i + 1 })} onClick=${() => save(lines.filter((_, n) => n !== i))}>×</button>`}</td></tr>`)}</tbody></table></div>`
      : html`<p class="note">${tr("Nenhum item definido.")}</p>`}
    ${disabled ? null : html`<button type="button" class="btn btn-small" onClick=${() => save([...lines, { name: "", data: Object.fromEntries(editor.fields.filter((field) => field.required && field.kind === "boolean").map((field) => [field.id, false])) }])}>${tr("Adicionar item")}</button>`}</div>`;
}

function List({ item, value, onChange, disabled }) {
  const [text, setText] = useState("");
  const items = value || [];
  const add = () => { const next = text.trim(); if (next && !items.includes(next)) onChange([...items, next]); setText(""); };
  return html`<div class="cfg-list">
    ${items.map((entry, i) => html`<span class="cfg-chip" key=${i + entry}><code>${entry}</code>${disabled ? null : html`<button type="button" class="cfg-icon" aria-label=${tr("Remover {item}", { item: entry })}
      onClick=${() => onChange(items.filter((_, n) => n !== i))}>×</button>`}</span>`)}
    ${disabled ? null : html`<span class="cfg-add"><input type="text" class="cfg-mono" aria-label=${tr("Novo item em {title}", { title: item.words.title })} placeholder=${item.layout.hint || tr("novo item")} value=${text}
      onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
      <button type="button" class="btn btn-small" disabled=${!text.trim()} onClick=${add}>${tr("Adicionar")}</button></span>`}</div>`;
}

// O valor como está no arquivo. Um texto que não é o JSON desta chave fica no campo, e a última versão boa continua valendo.
function Json({ item, value, onChange, onWrong, disabled }) {
  const [draft, setDraft] = useState(null);
  const type = (e) => {
    const text = e.target.value;
    setDraft(text);
    let next;
    try { next = JSON.parse(text); } catch { onWrong(tr("O JSON está incompleto ou inválido.")); return; }
    if (!shaped(item, next)) { onWrong(tr("O JSON não tem o formato desta configuração.")); return; }
    onWrong("");
    onChange(next);
  };
  return html`<textarea class="cfg-mono cfg-json" spellcheck=${false} disabled=${disabled} aria-label=${tr("{title}, em JSON", { title: item.words.title })}
    value=${draft ?? JSON.stringify(value ?? (item.layout.editor && (item.layout.editor.keyed || item.layout.editor.grouped || item.layout.editor.wrap || item.kind === "fields") ? {} : []), null, 2)} onInput=${type}></textarea>`;
}

// Os que ocupam a linha inteira, embaixo do texto.
export const WIDE = ["command", "prose", "list", "choices", "fields", "rows"];
const HAS_JSON = ["list", "fields", "rows"];

export function Editor({ item, value, rows, onChange, onWrong, disabled }) {
  const [json, setJson] = useState(false);
  const { kind, words, row, layout } = item, title = words.title;
  const common = { "aria-label": title, disabled };
  if (kind === "boolean") {
    return html`<div class="cfg-line"><${Toggle} on=${Boolean(value)} label=${title} disabled=${disabled} onChange=${onChange} />
      <span>${value === undefined ? tr("Sem valor") : value ? tr("Ligado") : tr("Desligado")}</span></div>`;
  }
  if (kind === "number") {
    return html`<div class="cfg-line"><${NumberInput} ...${common} value=${blank(value)} placeholder=${tr("Sem valor")} onChange=${(next) => onChange(next ?? "")} />
      ${unitOf(item) ? html`<span class="note">${unitOf(item)}</span>` : null}</div>`;
  }
  if (kind === "enum") {
    const said = (words.options || {})[value];
    return html`<div><select ...${common} value=${value ?? ""} onChange=${(e) => onChange(e.target.value || null)}>
      ${value === undefined ? html`<option value="">${tr("Sem valor")}</option>` : null}
      ${row.choices.map((id) => html`<option value=${id} selected=${value === id}>${((words.options || {})[id] || { title: id }).title}</option>`)}</select>
      ${said && said.text ? html`<p class="note">${said.text}</p>` : null}</div>`;
  }
  if (kind === "color") {
    const shown = /^#[0-9a-fA-F]{6}$/.test(value || "") ? value : "#2456d6";
    return html`<div class="cfg-line"><input type="color" aria-label=${tr("Escolher a cor")} disabled=${disabled} value=${shown} onInput=${(e) => onChange(e.target.value)} />
      <input type="text" class="cfg-mono" ...${common} value=${value || ""} placeholder=${row.example} onInput=${(e) => onChange(e.target.value)} /></div>`;
  }
  if (kind === "prose") return html`<textarea ...${common} rows="3" value=${value || ""} placeholder=${tr("Escreva a instrução para o agente")} onInput=${(e) => onChange(e.target.value)}></textarea>`;
  if (kind === "text" || kind === "command") {
    return html`<input type="text" class=${kind === "command" ? "cfg-mono" : ""} ...${common} value=${value || ""} placeholder=${layout.hint || tr("Sem valor")} onInput=${(e) => onChange(e.target.value)} />`;
  }
  const wrap = (layout.editor || {}).wrap, inner = wrap ? (value || {})[wrap] : value;
  const titles = words.options ? Object.fromEntries(Object.entries(words.options).map(([id, said]) => [id, said.title])) : {};
  const form = () => (kind === "choices" ? html`<${Choices} options=${layout.editor.options} titles=${titles} value=${inner} label=${title} disabled=${disabled}
      onChange=${(next) => onChange(wrap ? { ...value, [wrap]: next } : next)} />`
    : kind === "fields" ? html`<${Fields} item=${item} value=${value} disabled=${disabled} onChange=${onChange} />`
    : kind === "rows" ? html`<${Rows} item=${item} value=${value} rows=${rows} disabled=${disabled} onChange=${onChange} />`
    : html`<${List} item=${item} value=${value} disabled=${disabled} onChange=${onChange} />`);
  // um valor que não tem a forma desta chave não cabe no formulário: fica no JSON, onde nada dele se perde
  const forced = value !== undefined && !shaped(item, value);
  if (!forced && !json && !HAS_JSON.includes(kind)) return form();
  return html`${forced ? html`<p class="cfg-error">${tr("O valor desta camada não tem o formato desta configuração. Corrija-o no JSON.")}</p>` : null}
    ${json || forced ? html`<${Json} item=${item} value=${value} disabled=${disabled} onChange=${(next) => { setJson(true); onChange(next); }} onWrong=${onWrong} />` : form()}
    ${forced ? null : html`
    <button type="button" class="cfg-link" onClick=${() => { onWrong(""); setJson(!json); }}>${json ? tr("Voltar ao formulário") : disabled ? tr("Ver como JSON") : tr("Editar como JSON")}</button>`}`;
}
