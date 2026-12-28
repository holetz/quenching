// A tela "Ajuda": as páginas do quenching e as que as extensões declaram, com menu, busca, perguntas e glossário. O texto vem
// inteiro do servidor no idioma da página (`quenching/portal/help.py`); a busca roda aqui, sobre o que já se leu.
import { html, useState, useEffect, useMemo, useRef, useResource, ResourceView, Page, SearchField, Tag, LANGUAGE, tr, trn } from "/static/js/kit.js";
import { MAX_FOUND, index, menu, pieces, search } from "/static/screens/ajuda/model.js";

const GLOSSARY = "glossario";
const to = (page, section) => "#/ajuda" + (page ? "/" + encodeURIComponent(page) + (section ? "/" + section : "") : "");

const Said = ({ text }) => pieces(text).map(([part, code]) => (code ? html`<code>${part}</code>` : part));

function Table({ head, rows, commands }) {
  return html`<div class="help-scroll" tabindex="0" role="region" aria-label=${head.join(", ")}><table class=${commands ? "help-commands" : ""}>
    <thead><tr>${head.map((cell, i) => html`<th scope="col" key=${i}>${cell}</th>`)}</tr></thead>
    <tbody>${rows.map((row, i) => html`<tr key=${i}>${row.map((cell, k) => html`<td key=${k}>${commands && !k ? html`<code>${cell}</code>` : html`<${Said} text=${cell} />`}</td>`)}</tr>`)}</tbody></table></div>`;
}

function Block({ block }) {
  const [[kind, value]] = Object.entries(block);
  if (kind === "code") return html`<pre>${value}</pre>`;
  if (kind === "note") return html`<p class="help-note"><${Said} text=${value} /></p>`;
  if (kind === "ul" || kind === "ol") return html`<${kind}>${value.map((item, i) => html`<li key=${i}><${Said} text=${item} /></li>`)}<//>`;
  if (kind === "table") return html`<${Table} head=${value.head} rows=${value.rows} />`;
  if (kind === "commands") return html`<${Table} head=${[tr("Comando"), tr("O que faz"), tr("Como pedir")]} rows=${value} commands />`;
  return html`<p><${Said} text=${value} /></p>`;
}

function Menu({ groups, view, onLink }) {
  const item = (id, title, page) => html`<li key=${id}><a href=${to(id)} aria-current=${view === id ? "page" : undefined}><span>${title}</span></a>
    ${page && view === id && page.sections.length > 1 ? html`<ul class="cfg-parts">${page.sections.map((section, i) => html`<li key=${i}><a href=${to(id, i + 1)}>${section.title}</a></li>`)}</ul>` : null}</li>`;
  return html`<nav class="cfg-menu help-menu" aria-label=${tr("Páginas da ajuda")} onClick=${onLink}>
    <ul>${item("", tr("Início da ajuda"))}</ul>
    ${groups.map((group) => html`<div key=${group.id}><p class="cfg-group">${group.title}</p><ul>${group.pages.map((page) => item(page.id, page.title, page))}</ul></div>`)}
    <div><p class="cfg-group">${tr("Consulta")}</p><ul>${item(GLOSSARY, tr("Glossário"))}</ul></div></nav>`;
}

function Results({ entries, query, onClear, onLink }) {
  const found = useMemo(() => search(entries, query), [entries, query]), said = { query: query.trim() };
  return html`<h2 class="help-title"><span role="status">${!found.length ? tr("Nada encontrado para “{query}”", said)
      : found.length > MAX_FOUND ? tr("Os {n} primeiros resultados para “{query}”", { n: MAX_FOUND, ...said })
      : trn("{n} resultado para “{query}”", "{n} resultados para “{query}”", found.length, said)}</span></h2>
    ${found.length ? html`<ul class="card card-flush help-list" data-test="help-results" onClick=${onLink}>${found.slice(0, MAX_FOUND).map((item) => html`<li key=${item.page + item.section + item.title}>
        <a href=${to(item.page, item.section ? item.section + 1 : 0)}><strong>${item.title}</strong> <span class="note">${item.where || tr("Glossário")}</span><span class="help-text">${item.text}</span></a></li>`)}</ul>`
      : html`<div class="card help-section" data-test="help-none"><p>${tr("Tente outra palavra, ou abra uma página pelo menu.")}</p>
        <button type="button" class="btn btn-small" onClick=${onClear}>${tr("Limpar a busca")}</button></div>`}`;
}

function Home({ help, titles }) {
  return html`
    ${help.starts.length ? html`<section class="card card-flush"><header class="card-head"><h2>${tr("Por onde começar")}</h2></header>
      <ul class="help-rows">${help.starts.map((start, i) => html`<li key=${i}><strong>${start.title}</strong><span class="help-text"><${Said} text=${start.text} /></span>
        ${start.page ? html`<a href=${to(start.page)}>${tr("Ler a ajuda")}</a>` : null}${start.href ? html`<a href=${start.href}>${tr("Abrir a tela")}</a>` : null}</li>`)}</ul></section>` : null}
    <section class="card card-flush"><header class="card-head"><h2>${tr("Verticais do quenching")}</h2><span class="note">${tr("Cada uma cuida de uma área do repositório.")}</span></header>
      <ul class="help-list" data-test="help-verticals">${help.pages.filter((page) => page.vertical).map((page) => html`<li key=${page.id}><a class="help-line" href=${to(page.id)}><strong>${page.title}</strong>
        <span class="help-text"><${Said} text=${page.summary} /></span>${page.installed === false ? html`<${Tag}>${tr("não instalada")}<//>` : null}</a></li>`)}</ul></section>
    <section class="card card-flush"><header class="card-head"><h2>${tr("Perguntas frequentes")}</h2></header>
      <div class="help-asked">${help.questions.map((asked, i) => html`<details key=${i}><summary>${asked.title}</summary><p><${Said} text=${asked.text} /></p>
        ${asked.page ? html`<a href=${to(asked.page)}>${tr("Ler em {page}", { page: titles[asked.page] })}</a>` : null}</details>`)}</div></section>`;
}

function Glossary({ terms, titles }) {
  const sorted = [...terms].sort((a, b) => a.title.localeCompare(b.title, LANGUAGE));
  return html`<div><h2 class="help-title">${tr("Glossário")}</h2><p class="help-lead">${tr("Os termos usados nesta ajuda e nas telas do portal.")}</p></div>
    <ul class="card card-flush help-rows" data-test="help-terms">${sorted.map((term, i) => html`<li key=${i}><strong>${term.title}</strong><span class="help-text"><${Said} text=${term.text} /></span>
      ${term.page && term.page !== GLOSSARY ? html`<a href=${to(term.page)}>${titles[term.page]}</a>` : null}</li>`)}</ul>`;
}

function Topic({ page, titles, panels }) {
  const settings = panels.includes("configuracao") ? page.settings : [];
  const facts = [...page.facts, ...(page.installed ? [[tr("Neste projeto"), tr("Instalada")]] : [])];
  return html`<header class="help-head"><div><h2 class="help-title">${page.title}</h2>${page.summary ? html`<p class="help-lead"><${Said} text=${page.summary} /></p>` : null}</div>
      ${page.href ? html`<a class="btn" href=${page.href}>${page.go || tr("Abrir a tela")}</a>` : null}</header>
    ${facts.length ? html`<dl class="help-facts">${facts.map(([name, value], i) => html`<div key=${i}><dt>${name}</dt><dd><${Said} text=${value} /></dd></div>`)}</dl>` : null}
    ${page.installed === false ? html`<p class="notice" data-test="help-missing"><span>${tr("Esta vertical não está instalada neste projeto.")}</span>
      ${panels.includes("deploy") ? html`<a href="#/deploy">${tr("Ver os módulos em Deploy")}</a>` : null}</p>` : null}
    ${(page.notes || []).map((note) => html`<section class="card help-project" key=${note.from}><h3>${tr("Neste projeto, segundo {name}", { name: note.from })}</h3><p><${Said} text=${note.text} /></p></section>`)}
    ${page.sections.map((section, i) => html`<section class="card help-section" key=${page.id + i} data-section=${i + 1}><h3>${section.title}</h3>
      ${section.blocks.map((block, k) => html`<${Block} key=${k} block=${block} />`)}</section>`)}
    ${page.see.length || settings.length ? html`<section class="card help-more">
      ${page.see.length ? html`<div><h3>${tr("Leia também")}</h3><ul>${page.see.map((id) => html`<li key=${id}><a href=${to(id)}>${titles[id]}</a></li>`)}</ul></div>` : null}
      ${settings.length ? html`<div><h3>${tr("Ajustar em Configuração")}</h3><ul>${settings.map((part) => html`<li key=${part.id}><a href=${"#/configuracao/" + part.id}>${part.title}</a></li>`)}</ul></div>` : null}</section>` : null}`;
}

function Centre({ help, view, item, panels }) {
  const [query, setQuery] = useState("");
  const body = useRef(null);
  const entries = useMemo(() => index(help), [help]);
  const titles = useMemo(() => ({ [GLOSSARY]: tr("Glossário"), ...Object.fromEntries(help.pages.map((page) => [page.id, page.title])) }), [help]);
  const groups = useMemo(() => menu(help), [help]);
  const typed = Boolean(query.trim()), page = help.pages.find((one) => one.id === view), known = Boolean(page) || view === GLOSSARY;
  useEffect(() => { setQuery(""); }, [view, item]);
  // Depois de a página ir para o topo na troca de rota: a seção pedida entra em vista, e o item aberto também, no menu, que
  // tem rolagem própria.
  const show = (top) => setTimeout(() => {
    const section = item && body.current && body.current.querySelector(`[data-section="${Number(item)}"]`);
    if (section) section.scrollIntoView({ block: "start" });
    else if (top) window.scrollTo(0, 0);
    const nav = body.current && body.current.querySelector(".help-menu"), open = nav && nav.querySelector('[aria-current="page"]');
    if (!open) return;
    const frame = nav.getBoundingClientRect(), box = open.getBoundingClientRect();
    if (box.top < frame.top || box.bottom > Math.min(frame.bottom, innerHeight)) nav.scrollTop = open.offsetTop - 80;
  }, 0);
  useEffect(() => { const later = show(false); return () => clearTimeout(later); }, [view, item]);
  // Um link para a rota que já está aberta não troca o endereço: a busca sai e a página é mostrada aqui mesmo.
  const follow = (hash) => { setQuery(""); if (hash === location.hash) show(true); };
  const onLink = (e) => { const link = e.target.closest("a"); if (link) follow(link.hash); };
  return html`<${Page} crumbs=${[{ text: tr("Suporte") }, ...(known ? [{ text: tr("Ajuda"), href: to("") }, { text: titles[view] }] : [{ text: tr("Ajuda") }])]} title=${tr("Ajuda")}
      actions=${html`<${SearchField} label=${tr("Buscar em toda a ajuda")} value=${query} onInput=${setQuery} test="help-search" />`}>
    ${help.lost.length ? html`<p class="notice notice-stale" role="status">${tr("Parte da ajuda de {names} não pôde ser mostrada. O terminal do portal diz o que ficou de fora e por quê.", { names: help.lost.join(", ") })}</p>` : null}
    <div class="cfg-body" data-test="ajuda" ref=${body}>
      <${Menu} groups=${groups} view=${typed ? null : view} onLink=${onLink} />
      <label class="cfg-pick">${tr("Página")}<select value=${known ? view : ""} onChange=${(e) => { const hash = to(e.target.value); follow(hash); location.hash = hash; }}>
        <option value="" selected=${!known}>${tr("Início da ajuda")}</option>
        ${groups.map((group) => html`<optgroup key=${group.id} label=${group.title}>${group.pages.map((one) => html`<option value=${one.id} selected=${one.id === view}>${one.title}</option>`)}</optgroup>`)}
        <option value=${GLOSSARY} selected=${view === GLOSSARY}>${tr("Glossário")}</option></select></label>
      <div class="cfg-main help">
        ${typed ? html`<${Results} entries=${entries} query=${query} onClear=${() => setQuery("")} onLink=${onLink} />`
          : page ? html`<${Topic} page=${page} titles=${titles} panels=${panels} />`
          : view === GLOSSARY ? html`<${Glossary} terms=${help.terms} titles=${titles} />`
          : html`${view ? html`<p class="notice" role="status">${tr("Esta página da ajuda não existe.")}</p>` : null}<${Home} help=${help} titles=${titles} />`}</div></div><//>`;
}

export default function Ajuda({ panel, view, item }) {
  const content = useResource(`/api/panels/${encodeURIComponent(panel.id)}/content`);
  const shell = useResource("/api/shell");
  const panels = shell.data ? shell.data.panels.map((one) => one.id) : [];
  return html`<${ResourceView} resource=${content}>${(help) => html`<${Centre} help=${help} view=${view} item=${item} panels=${panels} />`}<//>`;
}
