// O modelo da ajuda, sem DOM: o índice da busca e o que ela acha. Uma página é um dado (`quenching/portal/help.py`), e nada
// dela é markup: o que fica entre crases aparece como código.

// Palavras que não dizem o que a pessoa procura, nos dois idiomas do portal.
const COMMON = /^(aos?|os?|as?|e|uma?|d?[aeo]s?|n[ao]s?|em|para|por|com|que|como|quais|qual|quem|eu|se|esta|ser|the|an|of|to|in|on|for|with|how|what|which|who|is|are|do|does|i|my|it|and|or)$/;
export const MAX_FOUND = 20;
const EXCERPT = 190;

// Um texto como a busca o compara: sem maiúsculas, acentos nem crases.
export const plain = (text) => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f`]/g, "");

// Os pedaços de um texto: `[texto, é código]`.
export const pieces = (text) => text.split("`").map((part, i) => [part, i % 2 === 1]).filter(([part]) => part);

const ended = (line) => (/[.!?:]$/.test(line) ? line : line + ".");
// O texto de um bloco, como ele aparece no trecho do resultado e como a busca o lê.
export function blockText(block) {
  const [[kind, value]] = Object.entries(block);
  if (kind === "ul" || kind === "ol") return value.join(" ");
  if (kind === "table") return value.rows.map((row) => ended(row.join(": ").replace(/\.$/, ""))).join(" ");
  if (kind === "commands") return value.map((row) => ended(row.join(": ").replace(/\.$/, ""))).join(" ");
  return value;
}

// Uma entrada por seção de cada página e uma por termo do glossário. O resumo da página entra na primeira seção.
export function index(help) {
  const sections = help.pages.flatMap((page) => page.sections.map((section, i) => {
    const text = section.blocks.map(blockText).join(" ");
    const about = i ? "" : [page.summary, ...page.facts.map((fact) => fact.join(": ")), ...(page.notes || []).map((note) => note.text)].join(" ");
    return { page: page.id, section: i, title: page.title, where: section.title, text: i ? text : page.summary + " " + text,
      strong: plain(section.title), named: plain(page.title + " " + page.words), body: plain(about + " " + text) };
  }));
  return [...sections, ...help.terms.map((term) => ({ page: "glossario", section: 0, title: term.title, where: "", text: term.text,
    strong: plain(term.title), named: "", body: plain(term.text) }))];
}

// Uma palavra curta casa inteira, ou no plural; as outras, pelo começo: "commit" acha "commits" e "PR" não acha "projeto".
const matcher = (word) => new RegExp("(^|[^a-z0-9])" + word.replace(/[^a-z0-9]/g, "\\$&") + (word.length < 4 ? "s?([^a-z0-9]|$)" : ""));

function excerpt(text, first) {
  const raw = text.replace(/`/g, ""), at = Math.max(0, plain(raw).search(first) - 60), start = at ? raw.indexOf(" ", at) + 1 : 0;
  return (start ? "…" : "") + raw.slice(start, start + EXCERPT).trimEnd() + (raw.length > start + EXCERPT ? "…" : "");
}

// Todas as palavras têm de aparecer. Vale mais no título da seção ou do termo, depois no da página, depois no texto; uma seção
// que não é a primeira só entra pelo que ela mesma diz, ou o título da página traria todas.
export function search(entries, query) {
  const typed = plain(query).split(/\s+/).filter(Boolean), told = typed.filter((word) => !COMMON.test(word));
  const words = (told.length ? told : typed).map(matcher);
  if (!words.length) return [];
  return entries.flatMap((entry) => {
    if (entry.section && !words.some((word) => word.test(entry.strong) || word.test(entry.body))) return [];
    const scores = words.map((word) => (word.test(entry.strong) ? 6 : word.test(entry.named) ? (entry.section ? 2 : 4) : word.test(entry.body) ? 1 : 0));
    return scores.includes(0) ? [] : [{ entry, score: scores.reduce((sum, n) => sum + n, 0) }];
  }).sort((a, b) => b.score - a.score).map(({ entry }) => ({ page: entry.page, section: entry.section, title: entry.title, where: entry.where,
    text: excerpt(entry.text, words[0]) }));
}

// Os grupos do menu com as suas páginas, na ordem em que o servidor os dá.
export const menu = (help) => help.groups.map((group) => ({ ...group, pages: help.pages.filter((page) => page.group === group.id) }));
