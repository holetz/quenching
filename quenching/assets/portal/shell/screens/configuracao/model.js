// O modelo da tela Configuração, sem desenho: cada chave com o seu lugar no guia, o valor em cada camada, o que está
// alterado e ainda não gravado, qual camada vence e por quê, e a ida e volta entre o JSON do arquivo e as linhas de uma
// tabela. Um campo que o guia não conhece fica no valor como estava: a tela edita uma cópia dele, nunca o refaz.
import { tr, trn, formatNumber } from "/static/js/kit.js";

export const LAYERS = ["user", "project", "branch", "local"];
export const LAYER = {
  default: tr("Padrão@@layer"), user: tr("Usuário@@layer"), project: tr("Projeto@@layer"), branch: tr("Branch@@layer"), local: tr("Local@@layer"),
};
const SOURCE = { repository: "project" };

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const plainText = (text) => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
const isObject = (x) => Boolean(x) && typeof x === "object" && !Array.isArray(x);

// ---- as chaves e o seu lugar ---------------------------------------------------------------------------------

// O editor de uma chave: o que o guia diz, ou o do seu tipo.
function kindOf(row, layout) {
  if (layout.editor) return layout.editor.kind;
  if (row.type === "string") return layout.code ? "command" : "text";
  return { integer: "number", strings: "list", paths: "list" }[row.type] || row.type;
}

// `{items, groups}`: cada chave pronta para a tela, e os grupos com as suas seções e partes, na ordem do guia, os das
// extensões primeiro: são os deste projeto. A branch só entra nas camadas de uma chave quando este repositório guarda a
// configuração do store nela.
export function build(schema, guide) {
  const rows = Object.fromEntries(schema.keys.map((row) => [row.key, row]));
  const { words } = guide;
  const onBranch = Object.entries(schema.declared).some(([key, said]) => key.includes(".") && "branch" in said);
  const items = {};
  const sections = guide.sections.map((section) => {
    const said = words.sections[section.id];
    const parts = section.parts.map((part) => ({
      id: part.id, title: said.parts[part.id].title, text: said.parts[part.id].text || "",
      items: part.keys.filter((key) => rows[key]).map((key) => {
        const row = rows[key], layout = guide.keys[key], own = words.keys[key];
        const declared = schema.declared[key] || {};
        const source = (schema.values[key] || { source: "default" }).source;
        const layers = row.layers.filter((layer) => layer !== "branch" || schema.layerPaths.branch || "branch" in declared);
        const block = key.startsWith("extensions.") ? key : key.split(".").slice(0, 2).join(".");
        items[key] = {
          key, block, row, layout, onBranch, words: own, kind: kindOf(row, layout), section: section.id, declared, layers,
          source: SOURCE[source] || source,
          text: plainText([own.title, own.text, own.details || "", key, said.title, said.parts[part.id].title].join(" ")),
        };
        return items[key];
      }),
    })).filter((part) => part.items.length);
    return { id: section.id, group: section.group, title: said.title, text: said.text, parts };
  }).filter((section) => section.parts.length);
  const blocks = {};
  Object.values(items).forEach((item) => { (blocks[item.block] = blocks[item.block] || []).push(item); });
  // o bloco do projeto vale inteiro mesmo quando o que ele declara não é uma chave desta tela
  const loose = new Set(Object.entries(schema.declared).filter(([key, said]) => !items[key] && "project" in said).map(([key]) => key.split(".").slice(0, 2).join(".")));
  Object.values(items).forEach((item) => { item.beside = blocks[item.block]; item.loose = loose.has(item.block); });
  const groups = guide.groups.map((id) => ({ id, title: words.groups[id], extension: id.startsWith("extension-"), sections: sections.filter((s) => s.group === id) }))
    .filter((group) => group.sections.length).sort((a, b) => b.extension - a.extension);
  return { items, groups, sections: groups.flatMap((group) => group.sections) };
}

// ---- o valor em cada camada ----------------------------------------------------------------------------------

export const slot = (key, layer) => key + "|" + layer;
// O valor da chave na camada, com o que está alterado e não gravado; `undefined` onde ela não declara.
export function held(item, staged, layer) {
  if (layer === "default") return item.row.default === null ? undefined : item.row.default;
  const edit = staged[slot(item.key, layer)];
  if (edit) return edit.unset ? undefined : edit.value;
  return item.declared[layer];
}
export const isStaged = (item, staged) => LAYERS.some((layer) => staged[slot(item.key, layer)]);

// As camadas que a tela mostra: as que a chave aceita e, antes delas, uma que a declara sem ser das suas (um arquivo antigo).
export const shownLayers = (item) => [...LAYERS.filter((layer) => layer in item.declared && !item.layers.includes(layer)), ...item.layers];

// O bloco do projeto (`shared.autonomy`) substitui o do usuário inteiro, então o valor do usuário não vale quando o projeto
// declara outra chave do mesmo bloco, gravada ou por gravar.
const replaced = (item, staged) => item.loose || item.beside.some((other) => held(other, staged, "project") !== undefined);
// A camada mais forte que declara a chave e vale, sem contar as de `out`.
const strongest = (item, staged, out) => item.layers.filter((layer) => held(item, staged, layer) !== undefined && !out.includes(layer)
  && !(layer === "user" && replaced(item, staged))).pop() || "default";
// As camadas cujo valor gravado o quenching recusa ao ler: declaram a chave, venceriam, e o servidor diz que outra vale.
export function refused(item) {
  const out = [];
  for (let now = strongest(item, {}, out); now !== item.source && now !== "default"; now = strongest(item, {}, out)) out.push(now);
  return out;
}
const unread = (item, staged) => refused(item).filter((layer) => !staged[slot(item.key, layer)]);
// As camadas que declaram a chave e não valem por o bloco do projeto substituir o do usuário.
export const masked = (item, staged) => (held(item, staged, "user") !== undefined && item.layers.includes("user") && replaced(item, staged)
  && (held(item, staged, "project") === undefined || unread(item, staged).includes("project")) ? ["user"] : []);

// A camada em vigor. O servidor diz qual é a do que está gravado; com alterações no bloco, é a mais forte que declara e vale.
export function winner(item, staged) {
  if (!item.beside.some((other) => isStaged(other, staged))) return item.source;
  return strongest(item, staged, unread(item, staged));
}
export const inForce = (item, staged) => held(item, staged, winner(item, staged));

// Onde uma edição vai parar sem a pessoa escolher: a camada já alterada, senão a em vigor, senão a do
// valor recusado, que é o que falta corrigir, senão a mais própria da chave. A branch, que é
// gravada direto no remoto, só quando a configuração deste projeto já está nela.
export function targetOf(item, staged) {
  const now = winner(item, staged), open = item.layers.filter((layer) => canWrite(item, layer));
  const edited = open.filter((layer) => staged[slot(item.key, layer)]).pop();
  if (edited) return edited;
  if (open.includes(now)) return now;
  const wrongly = unread(item, staged).find((layer) => open.includes(layer));
  if (wrongly) return wrongly;
  if (item.onBranch && open.includes("branch")) return "branch";
  return open[0] === "user" && open.at(-1) === "local" ? "local" : open[0] || item.layers[0];
}
// Na branch, os itens de uma lista com arquivo próprio (marcos, objetivos, projetos) têm tela e verbo deles.
export const canWrite = (item, layer) => item.layers.includes(layer) && !(layer === "branch" && item.layout.elements);

export function noteOf(item, staged, layer) {
  const now = winner(item, staged), value = held(item, staged, layer);
  const order = shownLayers(item), stronger = order.indexOf(now) > order.indexOf(layer);
  if (value !== undefined && masked(item, staged).includes(layer)) return tr("Não vale aqui: o projeto declara este bloco, e o bloco dele substitui o seu inteiro.");
  if (value !== undefined && unread(item, staged).includes(layer)) return tr("Não vale: o quenching recusa este valor. Corrija-o, ou remova-o desta camada.");
  if (stronger) {
    return value === undefined ? tr("{winner} já define e vence: gravar em {layer} não muda o que vale aqui.", { winner: LAYER[now], layer: LAYER[layer] })
      : tr("Sobreposta: {winner} vence, e vale {value}.", { winner: LAYER[now], value: short(item, inForce(item, staged)) });
  }
  const lost = order.filter((l) => l !== now && held(item, staged, l) !== undefined && !same(held(item, staged, l), inForce(item, staged)));
  return lost.length && now !== "default" ? tr("{winner} sobrepõe {lost}.", { winner: LAYER[now], lost: lost.map((l) => `${LAYER[l]} (${short(item, held(item, staged, l))})`).join(tr(" e ")) }) : "";
}

// Quem vence quem, em uma frase para os detalhes.
export function orderOf(item) {
  if (item.layers.length === 1) return tr("Só {layer} define.", { layer: LAYER[item.layers[0]] });
  return item.layers.map((layer) => LAYER[layer]).reverse().join(tr(" vence "));
}

// ---- como um valor é lido -------------------------------------------------------------------------------------

const UNIT = { days: tr("dias@@unit") };
export const unitOf = (item) => (item.layout.unit ? UNIT[item.layout.unit] || item.layout.unit : "");
export function short(item, value) {
  if (value === undefined || value === null || value === "") return tr("sem valor");
  if (typeof value === "boolean") return value ? tr("ligado") : tr("desligado");
  if (item.kind === "enum") return ((item.words.options || {})[value] || { title: String(value) }).title;
  if (typeof value === "number") return formatNumber(value) + (unitOf(item) ? " " + unitOf(item) : "");
  if (typeof value === "string") return value.length > 34 ? value.slice(0, 32) + "…" : value;
  const inner = item.layout.editor && item.layout.editor.wrap && isObject(value) ? value[item.layout.editor.wrap] : value;
  const size = Array.isArray(inner) ? inner.length : Object.keys(inner || {}).length;
  if (!size) return tr("vazio");
  return item.kind === "fields" ? tr("definido") : trn("{n} item", "{n} itens", size);
}

// ---- o JSON do arquivo e as linhas da tela -------------------------------------------------------------------

// Um campo com ponto (`handles.github`) é um campo dentro de outro.
export const at = (data, path) => path.split(".").reduce((node, name) => (isObject(node) ? node[name] : undefined), data);
// Uma lista vazia fica: em `specs.rolePolicy` ela quer dizer ninguém, e a ausência, o padrão.
export function put(data, path, value) {
  const [name, ...rest] = path.split(".");
  const next = { ...(isObject(data) ? data : {}) };
  const inner = rest.length ? put(next[name], rest.join("."), value) : value;
  const empty = inner === undefined || inner === "" || (rest.length && isObject(inner) && !Object.keys(inner).length);
  if (empty) delete next[name]; else next[name] = inner;
  return next;
}

// As linhas de um valor: `{name, data}`, onde `name` é a chave de um objeto de itens, ou o grupo em que a linha está.
export function split(editor, value) {
  const inner = editor.wrap ? (value || {})[editor.wrap] : value;
  if (editor.grouped) return Object.entries(inner || {}).flatMap(([name, rows]) => rows.map((data) => ({ name, data })));
  if (editor.keyed) return Object.entries(inner || {}).map(([name, data]) => ({ name, data: editor.bare ? { value: data } : data }));
  return (inner || []).map((data) => ({ name: "", data }));
}
export function join(editor, rows, before) {
  let inner;
  if (editor.grouped) {
    inner = {};
    rows.forEach(({ name, data }) => { inner[name] = [...(inner[name] || []), data]; });
  } else if (editor.keyed) inner = Object.fromEntries(rows.map(({ name, data }) => [name, editor.bare ? data.value || "" : data]));
  else inner = rows.map(({ data }) => data);
  return editor.wrap ? { ...(isObject(before) ? before : {}), [editor.wrap]: inner } : inner;
}
// O campo que dá nome à linha e não está dentro dela.
export const outer = (editor) => (editor.grouped ? editor.grouped : editor.keyed ? "id" : "");

// ---- o que impede de gravar ----------------------------------------------------------------------------------

function fieldWrong(field, value, label) {
  if (field.required && (value === undefined || value === "" || (Array.isArray(value) && !value.length))) return tr("Preencha {field}.", { field: label });
  if (field.kind === "number" && value !== undefined && typeof value !== "number") return tr("{field} precisa de um número.", { field: label });
  return "";
}

// Por que o valor não pode ser gravado, ou "". O servidor confere de novo: isto só diz antes, na própria linha.
export function wrong(item, value, rows) {
  const { row, layout, words } = item, editor = layout.editor || {};
  if (item.kind === "number") {
    if (typeof value !== "number") return tr("Digite um número, ou remova o valor desta camada.");
    if (row.type === "integer" && !Number.isInteger(value)) return tr("Use um número inteiro.");
    if (row.minimum !== undefined && value < row.minimum) return tr("O mínimo é {n}.", { n: formatNumber(row.minimum) });
    if (row.maximum !== undefined && value > row.maximum) return tr("O máximo é {n}.", { n: formatNumber(row.maximum) });
  }
  if (typeof value === "string" && !value.trim()) return tr("Escreva um valor, ou remova o desta camada.");
  if (row.pattern && !new RegExp(`^(?:${row.pattern})$`).test(value)) return tr("Formato esperado: {example}", { example: row.example });
  const label = (field) => (words.fields || {})[field.id] || field.id;
  if (item.kind === "fields") {
    return editor.fields.map((field) => fieldWrong(field, at(value, field.id), label(field))).find(Boolean) || "";
  }
  if (item.kind !== "rows") return "";
  const named = outer(editor), lines = rows || split(editor, value);
  for (const [i, { name, data }] of lines.entries()) {
    for (const field of editor.fields) {
      const why = fieldWrong(field, field.id === named ? name.trim() : at(data, field.id), label(field));
      if (why) return tr("Item {n}: {why}", { n: i + 1, why });
    }
  }
  const ids = editor.keyed ? lines.map((line) => line.name) : editor.fields.some((f) => f.id === "id") ? lines.map((line) => line.data.id) : [];
  const twice = ids.find((id, i) => ids.indexOf(id) !== i);
  return twice === undefined ? "" : tr("Há dois itens com o nome {name}.", { name: twice });
}

// O JSON escrito à mão tem a forma que o editor desta chave lê?
export function shaped(item, value) {
  const editor = item.layout.editor;
  if (!editor) return Array.isArray(value);
  if (editor.wrap && !isObject(value)) return false;
  const inner = editor.wrap ? value[editor.wrap] : value;
  if (item.kind === "choices") return Array.isArray(inner);
  if (item.kind === "fields") return isObject(inner);
  if (editor.grouped) return isObject(inner) && Object.values(inner).every((rows) => Array.isArray(rows) && rows.every(isObject));
  if (editor.keyed) return isObject(inner) && (editor.bare || Object.values(inner).every(isObject));
  return Array.isArray(inner) && inner.every(isObject);
}

// ---- o que está na tela --------------------------------------------------------------------------------------

export const FILTERS = [["all", tr("Todas")], ["set", tr("Com valor definido")], ["over", tr("Sobrepostas")], ["changed", tr("Alteradas, não gravadas")]];
export function passes(item, staged, { layer, query, filter }) {
  const here = layer === "force" ? null : layer;
  if (here && !shownLayers(item).includes(here)) return false;
  if (!plainText(query).split(/\s+/).every((word) => item.text.includes(word))) return false;
  const said = shownLayers(item).filter((l) => held(item, staged, l) !== undefined);
  if (filter === "set") return here ? said.includes(here) : said.length > 0;
  if (filter === "over") return said.length > 1 && (!here || said.includes(here));
  if (filter === "changed") return here ? Boolean(staged[slot(item.key, here)]) : isStaged(item, staged);
  return true;
}

// As alterações como o servidor as recebe.
export const changesOf = (staged) => Object.entries(staged).map(([where, edit]) => {
  const cut = where.lastIndexOf("|"), base = { key: where.slice(0, cut), layer: where.slice(cut + 1) };
  return edit.unset ? { ...base, action: "unset" } : { ...base, action: "set", value: edit.value };
});
