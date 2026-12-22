// A tela "Marcos": as datas combinadas em cartões, o marco escolhido ("pronto quando", o que ele compartilha) e a tabela
// do que falta, cada story com o motivo de estar ali. As contagens são as do `cq specs milestones`; sem previsão, a
// tela não escreve previsão. "Executar o que está pronto" mostra o comando para copiar: o portal não inicia processo.
import {
  html, useState, useResource, ResourceView, Page, Card, Segmented, Select, Pill, TypeTag, Dialog, MilestoneChip,
  STEP_WORD, plural, dayMonth,
} from "/static/js/kit.js";
import { BASE, write, specHref, FormDialog } from "/static/screens/portfolio/common.js";

const STEP_TONE = { blocked: "critical", done: "ok", build: "accent", review: "accent" };
const PREVIEW = 100;

const countText = (m) => (!m.totals.total ? "sem specs" : m.totals.remaining
  ? `faltam ${m.totals.remaining} de ${plural(m.totals.total, "story", "stories")}`
  : plural(m.totals.total, "story entregue", "stories entregues"));
const share = (m) => (m.totals.total ? Math.round((m.totals.done / m.totals.total) * 100) : 0);

function Cards({ list, current, onPick }) {
  return html`<div class="marco-cards" role="group" aria-label="Marcos em ordem de data">${list.map((m) => html`<button type="button"
      key=${m.id} class="marco-card" data-marco=${m.id} aria-pressed=${m.id === current} onClick=${() => onPick(m.id)}>
    <span class="marco-top"><span class="marco-day num">${dayMonth(m.due) || "sem data"}</span>
      ${m.situation ? html`<${Pill} tone=${m.situation.tone}>${m.situation.word}<//>` : null}</span>
    <span class="marco-name">${m.name}</span>
    <span class="marco-track"><span style=${{ width: share(m) + "%" }}></span></span>
    <span class="marco-count">${countText(m)}</span></button>`)}</div>`;
}

function Selected({ m, writable, today, onDate, onLink, onRun }) {
  const forecast = m.forecast;
  const chance = forecast && forecast.chance !== null && m.due ? ` Chance de cumprir ${dayMonth(m.due)}: ${forecast.chance}%.` : "";
  return html`<${Card} class="card marco-sel" aria-label="Marco selecionado"><div class="marco-head">
      <div class="marco-title"><h2>${m.due ? `${m.name} · ${dayMonth(m.due)}` : m.name}</h2>
        ${forecast ? html`<p data-test="forecast">Previsão: ${dayMonth(forecast.date)}, com 85% de confiança.${chance}</p>` : null}
        <span class="note">${[m.owner ? `Dono ${m.owner}` : "", m.epics ? plural(m.epics, "épico", "épicos") : ""].filter(Boolean).join(" · ")}</span></div>
      <div class="page-actions">
        ${writable ? html`<button type="button" class="btn" onClick=${onDate}>Mudar data</button>
          <button type="button" class="btn" onClick=${onLink}>Ligar spec</button>` : null}
        ${m.command ? html`<button type="button" class="btn run" onClick=${onRun}>Executar o que está pronto</button>` : null}</div></div>
    <div class="marco-blocks">
      ${m.done_when.length ? html`<div class="marco-when"><h3>Pronto quando</h3><ul>${m.done_when.map((r) => html`<li>
        <span aria-label=${r.done ? "feito" : "em aberto"}>${r.done ? "✓" : "○"}</span>${r.text}</li>`)}</ul></div>` : null}
      <div class="marco-shared"><h3>Compartilhado com outros marcos</h3>
        ${m.shared.length ? html`<ul>${m.shared.map((s) => html`<li><a href=${specHref(s.spec)}>${s.title}</a>
          <span class="muted"> · também serve a ${s.others.map((o) => `${o.name}${o.due ? ` (${dayMonth(o.due)})` : ""}`).join(", ")}. ${s.holds}</span></li>`)}</ul>`
          : html`<p class="muted">Nada em aberto aqui serve a outro marco.</p>`}</div></div><//>`;
}

function Stories({ m }) {
  const [view, setView] = useState("missing");
  const [kind, setKind] = useState("");
  const [all, setAll] = useState(false);
  const types = [...new Map(m.rows.filter((r) => r.type).map((r) => [r.type_id, r.type]))];
  const rows = m.rows.filter((r) => (view === "all" || !r.done) && (!kind || r.type_id === kind));
  const shown = all ? rows : rows.slice(0, PREVIEW);
  const blocked = m.rows.filter((r) => r.step === "blocked").length;
  const summary = [`${m.totals.remaining} de ${plural(m.totals.total, "story", "stories")} em aberto`,
    blocked ? plural(blocked, "bloqueada", "bloqueadas") : "", m.waiting ? (m.waiting === 1 ? "1 espera você" : `${m.waiting} esperam você`) : ""].filter(Boolean).join(" · ");
  return html`<section class="card card-flush" aria-label="Stories do marco" data-test="marco-stories">
    <div class="marco-bar"><h2>${view === "all" ? "Tudo" : "O que falta"}</h2><span class="note">${summary}</span><span class="spacer"></span>
      ${types.length ? html`<${Select} label="Tipo" value=${kind} all="Todos" options=${types} onPick=${setKind} />` : null}
      <${Segmented} label="Mostrar" options=${[["missing", "O que falta"], ["all", "Tudo"]]} value=${view} onPick=${setView} /></div>
    <div class="scroll-x"><table class="table marco-table"><thead><tr><th>Story</th><th>Etapa</th><th>Quem</th><th>Por que está aqui</th><th>Também serve a</th></tr></thead>
      <tbody>${shown.map((r) => html`<tr key=${r.id} data-story=${r.id}>
        <td><span class="marco-id"><code>${r.id}</code><${TypeTag} id=${r.type_id} name=${r.type} /></span>
          <a href=${specHref(r.id)}>${r.title}</a><span class="sub">${r.place}</span></td>
        <td><${Pill} tone=${r.waits ? "strong" : STEP_TONE[r.step] || "neutral"}>${r.waits ? "Espera você" : STEP_WORD[r.step] || "Sem etapa"}<//>
          ${r.tasks.total ? html`<span class="sub">${r.tasks.done} de ${r.tasks.total} tasks</span>` : null}</td>
        <td>${r.who || ""}</td><td>${r.why}</td>
        <td><span class="marco-also">${r.also.map((a) => html`<${MilestoneChip} milestone=${a} />`)}</span></td></tr>`)}
        ${rows.length ? null : html`<tr><td colspan="5" class="muted">${m.rows.length ? "Nada em aberto neste marco." : "Nenhuma spec cita este marco."}</td></tr>`}</tbody></table></div>
    ${shown.length < rows.length ? html`<button type="button" class="more" onClick=${() => setAll(true)}>Mostrar as ${rows.length}</button>` : null}</section>`;
}

export function MarcosView({ tick }) {
  const [id, setId] = useState("");
  const [asking, setAsking] = useState("");
  const res = useResource(`${BASE}/marcos${id ? "?id=" + encodeURIComponent(id) : ""}`, tick);
  const [held, setHeld] = useState(null);
  const data = res.data || (res.loading ? held : null);
  if (res.data && res.data !== held) setHeld(res.data);
  const m = data && data.selected;
  const save = (name) => async (values) => {
    const done = await write(name, values);
    if (done.milestone && name === "milestone-new") setId(done.milestone);
    res.reload();
  };
  const actions = html`<a class="btn" href="#/portfolio/gantt">Ver no Gantt</a>
    ${data && data.writable ? html`<button type="button" class="btn primary" onClick=${() => setAsking("new")}>Novo marco</button>` : null}`;
  return html`<${Page} crumbs=${[{ text: "Specs" }, { text: "Marcos" }]} title="Marcos" actions=${actions}
      lead="Datas de entrega combinadas e o que falta para cada uma. Uma story pode servir a vários marcos, de épicos diferentes. As dependências entram sozinhas.">
    <${ResourceView} resource=${{ ...res, data }}>${(d) => (d.milestones.length ? html`
      <${Cards} list=${d.milestones} current=${m && m.id} onPick=${setId} />
      ${m ? html`<${Selected} m=${m} writable=${d.writable} today=${d.today} onDate=${() => setAsking("date")} onLink=${() => setAsking("link")} onRun=${() => setAsking("run")} />
        <${Stories} m=${m} key=${m.id} />` : null}`
      : html`<${Card} data-test="no-milestone"><h2>Nenhum marco declarado</h2>
          <p>Um marco é uma data de entrega combinada, com o que precisa estar pronto até ela. Ligue specs, features ou épicos a ele: as dependências entram sozinhas.</p>
          ${d.writable ? html`<p class="sub-head"><button type="button" class="btn primary" onClick=${() => setAsking("new")}>Criar o primeiro marco</button></p>` : null}<//>`)}<//>
    ${asking === "new" ? html`<${FormDialog} title="Novo marco" action="Criar" onClose=${() => setAsking("")} onSubmit=${save("milestone-new")}
      fields=${[{ name: "name", label: "Nome" }, { name: "due", label: "Data", type: "date" }]} />` : null}
    ${asking === "date" && m ? html`<${FormDialog} title=${`Mudar a data de ${m.name}`} action="Mudar data" onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-date")({ milestone: m.id, ...v })} fields=${[{ name: "due", label: "Nova data", type: "date", value: m.due || "" }]}
      note="As stories compartilhadas passam a valer pelo marco mais próximo." />` : null}
    ${asking === "link" && m ? html`<${FormDialog} title=${`Ligar uma spec a ${m.name}`} action="Ligar" onClose=${() => setAsking("")}
      onSubmit=${(v) => save("milestone-link")({ milestone: m.id, ...v })} fields=${[{ name: "spec", label: "Spec",
        options: data.specs.map((s) => [s.id, `#${s.id} ${s.title}`]) }]} />` : null}
    ${asking === "run" && m ? html`<${Dialog} title="Executar o que está pronto" onClose=${() => setAsking("")} test="run">
      <p>Copie o comando e rode no agente; o portal não inicia processo.</p><code class="command">${m.command}</code>
      <div class="dialog-actions"><button type="button" class="btn primary" onClick=${() => setAsking("")}>Fechar</button></div><//>` : null}<//>`;
}
