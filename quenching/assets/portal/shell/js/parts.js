// As peças de uma spec e de um épico que o painel de detalhe e as telas dividem: o diálogo de confirmação, a linha de aviso,
// o auxiliar de escrita, as listas de tasks, decisões e registros, o esforço, o grafo das ondas e a criação de uma story.
import {
  detailHref, html, useState, useRef, useLayoutEffect, useKeptFocus, api, useResource, ResourceView, NotRead, Card, Tag,
  TypeTag, LevelTag, MilestoneChip, StepPill, Dialog, Progress, SegBar, STEP_WORD, ago, shortDate, dayMonth,
  waveName, Effort, minutesText, FormDialog, writeNote, useSendKey, UNSURE, may, formatNumber, requesting, askLine,
} from "/static/js/kit.js";
import { LANGUAGE, tr, trn } from "/static/js/words.js";
import { consulting } from "/static/js/address.js";
import {
  Markdown, inline,
} from "/static/js/markdown.js";

const BASE = "/api/panels/tarefas";

export const read = (name, params = {}) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)).toString();
  return `${BASE}/${name}${query ? "?" + query : ""}`;
};

export const write = (name, body) => api(`${BASE}/${name}`, { method: "POST", body });

export const viewHref = (view) => "#/tarefas" + (view ? "/" + encodeURIComponent(view) : "");

// Uma linha dizendo o que aconteceu: "ok" ou "error" (um conflito é um erro com a própria mensagem), sempre em palavras.
export function Notice({ notice, onClose }) {
  if (!notice) return null;
  return html`<div class=${"notice notice-" + notice.kind} role=${notice.kind === "error" ? "alert" : "status"}
      data-test=${notice.test || "notice"}>
    <strong>${notice.kind === "error" ? tr("Não feito") : tr("Feito")}</strong> <span>${notice.text}</span>
    ${notice.href ? html`<a href=${notice.href}>${tr("Abrir")}</a>` : null}
    <button type="button" class="btn btn-small" onClick=${onClose} aria-label=${tr("Fechar aviso")}>×</button></div>`;
}

export function toNotice(error) {
  const conflict = error && error.status === 409;
  return { kind: "error", text: (error && error.message) || tr("A escrita falhou."), test: conflict ? "conflict" : "notice" };
}

// O aviso de uma spec criada. Um formulário reenviado pode responder sem o id, só com a frase do servidor (spec 3128).
export const madeNotice = (made) => (made.spec ? { kind: "ok", text: tr("Criada a #{spec}.", { spec: made.spec }), href: detailHref("spec", made.spec) }
  : { kind: "ok", text: made.message || tr("Criada.") });

// Uma contagem sobre um épico que não foi lido inteiro é um piso; um piso de zero não diz nada, então não se sabe.
export const floor = (n, partial) => (!partial ? n : n ? tr("ao menos {n}", { n }) : "?");

export const told = (one, many, unknown) => (n, partial) => (partial && !n ? tr(unknown) : trn(one, many, n, { n: floor(n, partial) }));

export function Confirm({ text, action, onConfirm, onClose }) {
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await onConfirm(); } finally { setBusy(false); onClose(); } };
  return html`<${Dialog} title=${tr("Confirmar")} onClose=${onClose} test="confirm">
    <p>${text}</p>
    <div class="dialog-actions">
      <button type="button" class="btn" onClick=${onClose} data-test="confirm-no">${tr("Cancelar")}</button>
      <button type="button" class="btn primary" onClick=${go} disabled=${busy} data-test="confirm-yes">${action}</button>
    </div><//>`;
}

// `wait` com uma nota é uma pergunta: o texto responde essa nota em vez de virar outra. A recusa fica no formulário,
// com o texto: `onDone` é só do sucesso, e `onStale` relê a tela quando o store mudou (409) sem fechar nada.
export function NoteForm({ spec, wait, label, prefix = "", action, onDone, onStale, onDraft }) {
  const note = wait && wait.note;
  const toSpec = prefix === "decision: ";
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(null);
  const field = useRef(null);
  const once = useSendKey();
  useKeptFocus(field);
  const type = (value) => { setText(value); if (onDraft) onDraft(Boolean(value)); };
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      let said = "";
      if (note) {
        const kind = ["spec", "milestone", "project"].find((k) => wait[k]);
        const sent = await once((body) => writeNote("message", body), { kind, id: wait[kind], subject: wait.subject, text, reply: note });
        said = sent.agent ? tr("Resposta gravada como nota de agente: nada foi encerrado.") : tr("Resposta gravada.");
      } else {
        // uma `decision: ` vai para a spec; o resto vira nota do PO, sobre uma decisão quando pede mudança
        said = (prefix + text).trimStart().startsWith("decision:") ? tr("Decisão registrada na #{spec}.", { spec }) : tr("Nota registrada na #{spec}.", { spec });
        await once((body) => write("note", body), { spec, text: prefix + text, ...(prefix && !toSpec ? { subject: "decision" } : {}) });
      }
      type("");
      onDone({ kind: "ok", text: said });
    } catch (error) {
      setRefused({ ...toNotice(error), ...(error && error.offline ? { text: UNSURE } : {}) });
      if (error && error.status === 409 && onStale) onStale();
    } finally {
      setBusy(false);
    }
  };
  return html`<form class="form" onSubmit=${save} data-test="note-form">
    <label>${label || (note ? tr("Resposta") : tr("Nota sobre a #{spec}", { spec }))}<textarea rows="3" value=${text} ref=${field} onInput=${(e) => type(e.target.value)}
      data-test="note-text" maxlength=${note ? 600 : toSpec ? undefined : 600 - prefix.length} required></textarea></label>
    ${note || prefix ? null : html`<p class="note">${tr("Um texto que começa com `decision:` é registrado como decisão.")}</p>`}
    ${refused ? html`<p class="notice notice-error" role="alert" data-test=${refused.test}>${refused.text}</p>` : null}
    <div class="dialog-actions"><button type="submit" class="btn" disabled=${busy || !text.trim()} data-test="note-save">${action || (note ? tr("Responder") : tr("Registrar nota"))}</button></div></form>`;
}

// A nota na tela de uma spec aberta. Se ela é concluída com um texto pela metade, o texto fica até a pessoa resolver.
export function NoteCard({ spec, onDone, onStale }) {
  const [draft, setDraft] = useState(false);
  const closed = spec.phase !== "plans";
  if (closed && !draft) return null;
  return html`<${Card}>${closed ? html`<p class="note" data-test="note-closed">${tr("Esta spec foi concluída enquanto você escrevia, e o texto pode não ser aceito aqui.")}</p>` : null}
    <${NoteForm} spec=${spec.id} onDone=${onDone} onStale=${onStale} onDraft=${setDraft} /><//>`;
}

export const approveText = (spec, title) => tr("Aprovar a #{spec} \"{title}\"? O store registra a sua aprovação.", { spec, title });

// Uma linha de `## Tasks` que a gramática não lê (spec 2563) não conta como tarefa: a tela a mostra, nunca a esconde.
export function Malformed({ lines }) {
  if (!lines || !lines.length) return null;
  return html`<div class="notice notice-error" data-test="malformed"><p>${tr("Linhas que não são lidas como task:")}</p>
    <ul>${lines.map((m) => html`<li><code>${tr("linha {line}: {text}", { line: m.line, text: m.text })}</code></li>`)}</ul></div>`;
}

export const HEADING = {
  Problem: tr("Problema"), Proposal: tr("Proposta"), "Out of Scope": tr("Fora do escopo"), Impact: tr("Impacto"), Validation: tr("Critérios de aceite"),
  Design: tr("Desenho"), "Alternatives Considered": tr("Alternativas consideradas"), "Open Decisions": tr("Decisões em aberto"), Risks: tr("Riscos"),
  Handoff: tr("Passagem"), Execution: tr("Execução@@section"), Outcome: tr("Resultado"),
};

// As seções de cada aba; uma seção que nenhuma aba nomeia cai em "Desenho".
export const TAB_SECTIONS = { impact: ["Impact"], proof: ["Validation", "Outcome", "Handoff", "Execution"] };

export const OVERVIEW = ["Problem", "Proposal", "Tasks"];

// O motivo de uma parte da spec não ter sido lida, ou nada.
export const unreadOf = (spec, heading) => (spec.unread || {})[heading];

// As decisões vêm de duas seções: com uma delas sem ler, a lista não está inteira.
export const unreadNotes = (spec) => unreadOf(spec, "Discoveries") || unreadOf(spec, "Design");

export function Sections({ spec, sections, empty, retry }) {
  const filled = sections.filter((s) => s.body || unreadOf(spec, s.heading));
  if (!filled.length) return html`<${Card}><p class="muted">${empty}</p><//>`;
  return filled.map((s) => html`<${Card} title=${HEADING[s.heading] || s.heading} key=${s.heading} data-heading=${s.heading}>${unreadOf(spec, s.heading)
    ? html`<${NotRead} reason=${unreadOf(spec, s.heading)} retry=${retry} />` : html`<${Markdown} text=${s.body} level=${3} />`}<//>`);
}

// O que falta escrever: primeiro o que falta para a spec ficar pronta, depois o resto. Numa concluída nada mais se escreve.
export function unwrittenLine(s) {
  // Num reparo, `Tasks` falta também quando um achado não tem a sua: a contagem ao lado não o diz.
  const owed = (s.untasked || []).length
    ? ". " + tr("Tasks precisa de uma task para cada achado do reparo, com o id no título; nenhuma cita {ids}", { ids: s.untasked.join(", ") }) : "";
  const names = (list) => list.map((m) => HEADING[m] || m).join(", ");
  const rest = s.phase === "plans" ? s.sections.filter((x) => (x.state === "absent" || x.state === "empty") && !s.missing.includes(x.heading))
    .map((x) => x.heading) : [];
  if (!s.missing.length) return rest.length ? tr("Por escrever: {rest}", { rest: names(rest) }) : "";
  return (rest.length ? tr("Faltam {missing}. Também por escrever: {rest}", { missing: names(s.missing), rest: names(rest) })
    : tr("Faltam {missing}", { missing: names(s.missing) })) + owed;
}

export const taskWord = (task, running) => (task.checked ? [tr("Feito"), "ok"] : task.blocked ? [tr("Bloqueada"), "critical"] : running ? [tr("Em curso"), "accent"] : [tr("A fazer"), "neutral"]);

// O sha curto do commit de uma task, com o link para a página dele quando o servidor deu o endereço.
function commitMark(base, sha) {
  const code = html`<code data-test="task-commit" title=${tr("Commit desta task")}>${sha.slice(0, 7)}</code>`;
  return base && /^[0-9a-f]{7,64}$/.test(sha)
    ? html`<a href=${base + sha} target="_blank" rel="noopener noreferrer" data-test="task-commit-link">${code}</a>` : code;
}

export function Tasks({ spec: s, limit, more, retry }) {
  if (unreadOf(s, "Tasks")) return html`<${Card} title=${tr("Tasks")} data-test="tasks-list"><${NotRead} reason=${unreadOf(s, "Tasks")} retry=${retry} /><//>`;
  const done = s.tasks.filter((t) => t.checked).length;
  const next = s.lane === "build" ? s.tasks.findIndex((t) => !t.checked && !t.blocked) : -1;
  // O resumo mostra uma janela em volta da próxima aberta, com duas antes dela quando há.
  const open = s.tasks.findIndex((t) => !t.checked && !t.blocked);
  const at = open >= 0 ? open : s.tasks.findIndex((t) => !t.checked);
  const from = limit ? Math.max(0, Math.min((at >= 0 ? at : s.tasks.length) - 2, s.tasks.length - limit)) : 0;
  const shown = limit ? s.tasks.slice(from, from + limit) : s.tasks;
  const after = s.tasks.length - from - shown.length;
  const left = [from ? trn("{n} task antes", "{n} tasks antes", from) : "", after ? trn("{n} task depois", "{n} tasks depois", after) : ""].filter(Boolean).join(" · ");
  return html`<${Card} title=${s.tasks.length ? tr("Tasks · {done} de {n}", { done, n: s.tasks.length }) : tr("Tasks")} data-test="tasks-list">
    ${s.tasks.length ? html`<ul class="rows">${shown.map((t, i) => {
      const [word, tone] = taskWord(t, from + i === next);
      return html`<li><${Tag} tone=${tone}>${word}<//><span class="grow">${inline(t.text)}</span>${
        t.checked && t.commit ? commitMark(s.commit_base, t.commit) : null}</li>`;
    })}</ul>` : html`<p class="muted">${tr("Nenhuma task ainda.")}</p>`}
    ${shown.length < s.tasks.length ? html`<p class="sub-head"><span class="note" data-test="tasks-left">${left} · </span><button type="button" class="link-btn" onClick=${more}>${tr("Ver as {n} tasks", { n: s.tasks.length })}</button></p>` : null}
    <${Malformed} lines=${s.malformedTasks} /><//>`;
}

export function Links({ title, items, none }) {
  return html`<div><h3>${title}</h3>${items.length ? html`<ul class="rows">${items.map((d) => html`<li><code>${d.id}</code>
    <a href=${detailHref("spec", d.id)}>${d.title || tr("Sem título")}</a>${d.lane ? html`<${StepPill} step=${d.lane} />` : null}</li>`)}</ul>`
    : html`<p class="note">${none}</p>`}</div>`;
}

// Os achados do registro nesta spec: quantos abertos foram vistos nela, com o comando que os lista, e os que viraram esta spec,
// que não estão em nenhuma lista. Um store sem registro não diz nada.
export function OpenFindings({ findings, spec }) {
  if (!findings) return null;
  return html`<p class="note" data-test="open-findings">${findings.open === undefined ? tr("Achados em aberto: não lidos")
    : tr("Achados em aberto: {n}", { n: floor(findings.open, Boolean(findings.unreadable)) })} · <code>${findings.list}</code>${findings.open === 0 && !findings.unreadable ? null
      : html` · <a href=${"#/tarefas/achados/spec=" + encodeURIComponent(spec)} data-test="findings-link">${tr("Ver os achados desta spec")}</a>`}</p>
    ${(findings.taken || []).length ? html`<h3>${tr("Achados que viraram esta spec")}</h3><ul class="rows" data-test="taken-findings">${findings.taken.map((f) => html`<li key=${f.id}>
      <${Tag} tone=${f.state === "resolved" ? "ok" : "neutral"}>${f.state === "resolved" ? tr("resolvido") : f.state === "dismissed" ? tr("descartado") : tr("nesta spec")}<//>
      <span class="grow"><a href=${viewHref("finding:" + f.id)}>${f.title}</a></span></li>`)}</ul>${findings.takenMore
      ? html`<p class="note" data-test="taken-more">${tr("e mais {more}", { more: findings.takenMore })} · <code>${findings.list}</code></p>` : null}` : null}`;
}

// Uma decisão que entrou depois da aprovação, e quem a escreveu quando se sabe: a de um agente ninguém confirmou.
export function addedLine({ agent, person }) {
  if (agent) return person ? tr("adicionada depois da aprovação, escrita por um agente ({who}) e não confirmada por uma pessoa", { who: person })
    : tr("adicionada depois da aprovação, escrita por um agente e não confirmada por uma pessoa");
  return person ? tr("adicionada depois da aprovação, por {who}", { who: person }) : tr("adicionada depois da aprovação");
}

export function Findings({ spec, limit, retry }) {
  if (unreadNotes(spec)) return html`<${NotRead} reason=${unreadNotes(spec)} retry=${retry} />`;
  const all = [...spec.decisions.map((text) => ["decision", text]), ...spec.discoveries.map((text) => ["discovery", text])];
  if (!all.length) return html`<p class="muted">${tr("Nenhuma registrada.")}</p>`;
  const added = ([kind, text]) => (kind === "decision" && Object.hasOwn(spec.after_approval, text) ? spec.after_approval[text] : null);
  // Num cartão cortado, as que entraram depois da aprovação vêm primeiro: nenhuma fica escondida atrás das aprovadas.
  if (limit) all.sort((a, b) => Boolean(added(b)) - Boolean(added(a)));
  return all.slice(0, limit || all.length).map((row) => html`<div class="finding" data-test=${row[0]}><strong>${row[0] === "decision" ? tr("Decisão") : tr("Descoberta")}</strong> · ${inline(row[1])}${
    added(row) ? html`<div data-test="after-approval"><${Tag} tone="accent">${addedLine(added(row))}<//></div>` : null}</div>`);
}

// As etapas humanas da spec: o que ela espera de uma pessoa e, das concluídas, quem concluiu e o que saiu dali.
export const STEP = { proposed: [tr("Proposta@@step"), "neutral"], open: [tr("Em aberto"), "accent"], done: [tr("Concluída"), "ok"], dropped: [tr("Dispensada"), "neutral"] };

export function Steps({ items }) {
  if (!items.length) return null;
  return html`<div data-test="spec-steps"><h3>${tr("Etapas humanas")}</h3><ul class="rows">${items.map((s) => html`<li key=${s.id}><${Tag} tone=${STEP[s.state][1]}>${STEP[s.state][0]}<//>
    <span class="grow">${s.name}<span class="note"> · ${s.result ? `${s.by || tr("sem autor")}, ${shortDate(s.day)}: ${s.result}`
      : `${s.owner || tr("sem responsável")}, ${s.due ? shortDate(s.due) : tr("sem data")}`}${s.dependsOn ? ` · ${tr("depende de {who}", { who: s.dependsOn })}` : ""}${(s.gone || []).map((id) => ` · ${tr("o projeto {id} não existe mais", { id })}`)}</span></span></li>`)}</ul></div>`;
}

export const OKR_WORD = { planned: tr("prevista"), linked: tr("participa"), pending: tr("medição pendente"), valued: tr("com valor") };

export const OKR_BASIS = { measured: tr("medido"), estimated: tr("estimado") };

export const OKR_LEFT = { abandoned: tr("spec abandonada"), noEvidence: tr("sem evidência"), outOfRange: tr("fora do limite ou sem número"), otherUnit: tr("outra unidade"), unmerged: tr("pull request sem merge"), unread: tr("pull request não lido") };

export function Okrs({ spec }) {
  if (!spec.okrs.length) return null;
  return html`<${Card} title=${tr("Contribui para os OKRs")} data-test="spec-okrs"><ul class="okr-list">${spec.okrs.map((r) => html`<li key=${r.objective + "/" + r.kr}>
    <a href=${"#/okrs/" + encodeURIComponent(r.objective)}>${r.objectiveName}: ${r.resultName}</a>
    <span class="sub">${"value" in r ? `${formatNumber(r.value)} ${r.unit || ""} ${OKR_BASIS[r.basis] || ""}` : OKR_WORD[r.status] || r.status}${r.left ? tr(" · não contado: {reason}", { reason: OKR_LEFT[r.left] }) : ""}</span></li>`)}</ul><//>`;
}

// ---- esforço ---------------------------------------------------------------------------------------------------

export const PART = { decide: tr("decidir"), review: tr("revisar"), act: tr("agir fora") };

export function fixedLine(side, names) {
  const who = side.by === "human-in-context" ? tr("uma pessoa, na conversa") : names[side.by] || side.by || tr("autor não registrado");
  const by = side.origin !== "agent" ? tr("fixado por {who}", { who: side.by === "human" ? tr("uma pessoa") : who })
    : side.by && side.by !== "agent" ? tr("fixado por um agente ({who})", { who }) : tr("fixado por um agente");
  return `${side.date ? tr("{by} em {date}", { by, date: shortDate(side.date) }) : by}${side.why ? `: ${side.why}` : ""}`;
}

export const rangeLine = (label, r) => trn("{label}: p50 {p50} · p85 {p85} min de tempo ativo, {n} spec medida ({method})", "{label}: p50 {p50} · p85 {p85} min de tempo ativo, {n} specs medidas ({method})", r.samples,
  { label, p50: r.p50, p85: r.p85, method: [tr("método {name}", { name: r.method }), r.group && r.group.complexity ? tr("complexidade {level}", { level: r.group.complexity }) : "",
    r.group && r.group.tasks ? tr("{n} tasks", { n: r.group.tasks }) : ""].filter(Boolean).join(", ") });

// Os dois lados do cartão. Numa spec concluída o agente é o tempo medido contra a faixa de antes; a faixa de hoje, que
// já conhece o resultado, não aparece. Numa abandonada só vale o que alguém fixou.
export function effortSides(data, dropped) {
  const { agent, human } = data.effort;
  const names = data.names || {};
  const pinned = agent.origin === "human" || agent.origin === "agent";
  const unbased = agent.basis === "none" ? tr("fixado sem base de comparação no histórico") : "";
  let left;
  if (data.concluded) {
    const { measured, before, times, background, backgroundOpen, recorded, ratio } = data.concluded;
    left = {
      minutes: measured, kind: tr("medido"),
      lines: [
        measured === null ? tr("esta spec não guarda o tempo medido") : "",
        background ? tr("fora do tempo ativo, {time} em jobs de segundo plano", { time: minutesText(background) }) : "",
        backgroundOpen ? trn("{n} job de segundo plano sem resultado", "{n} jobs de segundo plano sem resultado", backgroundOpen) : "",
        before && before.p50 !== null ? rangeLine(tr("estimado antes, com o que estava concluído até {date}", { date: shortDate(before.asOf) }), before)
          : before ? tr("sem comparação: em {date}, quando a spec foi escrita, o store não tinha base", { date: shortDate(before.asOf) })
            : tr("sem comparação: o store não diz quando a spec foi escrita"),
        times !== null ? tr("levou {times}x o p50 previsto", { times: formatNumber(times) }) : "",
        recorded ? tr("estimativa registrada: {time}", { time: minutesText(recorded.minutes) }) : "",
        recorded && pinned ? fixedLine(agent, names) : "",
        recorded && recorded.notCounted === "after-start" ? tr("alterada depois do início da construção: não conta como previsão") : "",
        recorded && recorded.notCounted === "start-unknown" ? tr("o store não diz quando a construção começou: não conta como previsão") : "",
        ratio === null || ratio === undefined ? "" : tr("levou {ratio}x a estimativa registrada", { ratio: formatNumber(ratio) }),
      ],
      warnings: before && before.warnings,
    };
  } else {
    const history = !dropped && agent.p50 !== null && agent.p50 !== undefined;
    const minutes = dropped && !pinned ? null : agent.minutes;
    left = {
      minutes, kind: pinned ? tr("fixado") : tr("estimado"),
      lines: [
        pinned ? fixedLine(agent, names) : "",
        history ? rangeLine(pinned ? tr("o histórico estima") : tr("estimado pelo histórico"), agent) : "",
        !pinned && !history && !dropped ? (agent.samples ? trn("nada fixado, e o histórico não tem base ({n} spec medida)", "nada fixado, e o histórico não tem base ({n} specs medidas)", agent.samples)
          : tr("nada fixado, e o histórico não tem base")) : "",
        unbased,
      ],
      warnings: history ? agent.warnings : [],
    };
  }
  const automatic = human.origin === "default";
  const shown = automatic && dropped && !data.concluded ? null : human.total;
  const parts = Object.entries(PART).map(([key, word]) => `${word} ${human[key] === null ? "?" : human[key]}`).join(" · ");
  return {
    agent: left,
    human: {
      minutes: shown, kind: automatic ? tr("teto automático") : tr("registrado"),
      lines: human.origin === null || shown === null ? [tr("nenhuma atenção registrada")]
        : [tr("{parts} (minutos, teto de cada faixa)", { parts }),
          automatic ? tr("padrão pelo número de tasks: ninguém informou, e não se soma numa fila") : fixedLine(human, names),
          data.concluded ? tr("a atenção não é medida: não há real para comparar") : ""],
    },
  };
}

export function PinDialog({ spec, version, bands, onClose, onDone, onStale, agentRun, picking }) {
  const options = bands.map((b) => [String(b), tr("{n} min", { n: b })]);
  const fields = [
    { name: "agent", label: tr("Agente, em minutos"), type: "number", optional: true },
    { name: "decide", label: tr("Você: decidir"), options, optional: true },
    { name: "review", label: tr("Você: revisar"), options, optional: true },
    { name: "act", label: tr("Você: agir fora do sistema"), options, optional: true },
    { name: "why", label: tr("Motivo") },
  ];
  return html`<${FormDialog} title=${tr("Fixar o esforço da #{spec}", { spec })} action=${picking ? tr("Anotar no pedido") : tr("Fixar")} fields=${fields} onClose=${onClose}
    note=${tr("Preencha o que quer fixar. A primeira atenção sua pede as três partes (0 é um valor). O motivo fica gravado na spec, sem e-mail.") + (agentRun ? tr(" Este portal roda dentro de um agente: o valor é gravado como do agente e não substitui o que uma pessoa fixou.") : "")}
    onSubmit=${async (values) => {
      if (picking) {
        askLine(spec, "effort", fields.filter((f) => values[f.name]).map((f) => `${f.name} ${values[f.name]}`).join(", "));
        return;
      }
      try { await write("effort", { spec, version, ...values }); } catch (e) { if (e.status === 409) onStale(); throw e; }
      onDone();
    }} />`;
}

export function EffortCard({ spec, tick }) {
  const [pinning, setPinning] = useState(null);   // a versão que o cartão mostrava ao abrir o diálogo
  const res = useResource(read("effort", { id: spec.id }), tick);
  const done = () => res.reload();
  return html`<${Card} class="card" data-test="spec-effort">
    <header class="card-head"><h2>${tr("Esforço")}</h2>
      ${res.data && (requesting() || (res.data.writable && may(res.data, "tarefas/effort"))) && spec.phase === "plans" ? html`<button type="button" class="btn btn-small" data-test="effort-pin" onClick=${() => setPinning(res.data.version)}>${["human", "agent"].includes(res.data.effort.agent.origin) ? tr("Trocar") : tr("Definir")}</button>` : null}</header>
    <${ResourceView} resource=${res}>${(d) => html`
      <${Effort} ...${effortSides(d, spec.lane === "dropped")} />
      <p class="note sub-head">${tr("Os dois não se somam.")}</p>
      ${pinning ? html`<${PinDialog} spec=${spec.id} version=${pinning} bands=${d.bands} agentRun=${d.agent_run} onClose=${() => setPinning(null)}
        onDone=${done} onStale=${done} picking=${requesting()} />` : null}`}<//><//>`;
}

export const RECORD = {
  priority: tr("Prioridade"), refined: tr("Refinada"), approved: tr("Aprovada"), revoked: tr("Aprovação revogada"), branch: tr("Branch"), pr: tr("Pull request"), reviewed: tr("Revisada"), merge: tr("Merge"),
  run: tr("Rodada"), swept: tr("Varredura"), released: tr("Publicada"), outcome: tr("Resultado"), buildCost: tr("Custo da construção"),
};

export function History({ records }) {
  const rows = Object.entries(records).map(([name, value]) => {
    const fields = value && typeof value === "object" ? Object.entries(value).filter(([k, v]) => k !== "date" && v !== null && v !== "") : [["", value]];
    return { name, date: (value && value.date) || "", text: fields.map(([k, v]) => `${k ? k + ": " : ""}${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ") };
  }).sort((a, b) => (a.date || "9999").localeCompare(b.date || "9999"));
  return html`<${Card} title=${tr("Histórico")} note=${tr("os registros que o store guarda desta spec")} flush>
    ${rows.length ? html`<div class="scroll-x"><table class="table" data-test="records"><thead><tr><th>${tr("Data")}</th><th>${tr("Registro")}</th><th>${tr("Conteúdo")}</th></tr></thead>
      <tbody>${rows.map((r) => html`<tr><td class="num">${shortDate(r.date) || "—"}</td><td><strong>${RECORD[r.name] || r.name}</strong></td><td>${r.text || "—"}</td></tr>`)}</tbody></table></div>`
      : html`<p class="lane-empty">${tr("Nenhum registro ainda.")}</p>`}<//>`;
}

// A escrita que o `NoteForm` faz: a resposta quando o que espera é uma nota, senão a nota ou a linha de decisão.
export const noteWrite = (wait) => (wait && wait.note ? "revisao/message" : "tarefas/note");

// Os botões que a tela de uma spec teria, para dizer quais o papel não permite.
export function specWrites(s) {
  const open = s.phase === "plans";
  return [
    ...(s.waiting && s.waiting.kind === "approval" ? [["tarefas/approve", tr("aprovar")]] : []),
    ...(s.waiting ? [[noteWrite(s.waiting), s.waiting.kind === "approval" ? tr("pedir mudança") : tr("registrar a decisão")]] : []),
    ...(open ? [["tarefas/note", tr("registrar nota")], ["tarefas/effort", tr("fixar o esforço")], ["tarefas/owner", tr("trocar o dono")],
      ["tarefas/due", tr("trocar o prazo")], ["tarefas/milestone-unlink", tr("tirar de um marco")]] : []),
    ...(open && s.all_milestones.some((m) => !s.milestones.some((x) => x.id === m.id)) ? [["tarefas/milestone-link", tr("ligar a um marco")]] : []),
    ["tarefas/project-link", tr("pôr em projeto")],
  ];
}

// A aprovação retirada antes da construção: quando, por quem e por quê. Aprovar de novo é de uma pessoa.
export function Revoked({ spec }) {
  const r = spec.revoked;
  if (!r) return null;
  const values = { date: shortDate(r.date) || r.date, who: r.who, reason: r.reason };
  return html`<div class="notice" data-test="revoked"><p>${r.who
    ? tr("Aprovação revogada em {date} por {who}: {reason}", values) : tr("Aprovação revogada em {date}: {reason}", values)}</p></div>`;
}

export function Decision({ spec, onApprove, onNote }) {
  if (!spec.waiting) return null;
  const approval = spec.waiting.kind === "approval";
  return html`<section class="decision" data-test="decision"><div class="decision-text"><div class="kicker">${tr("Espera a sua decisão")}</div>
      <strong>${approval ? tr("Aprovar o desenho e liberar a execução?") : tr("O que destrava esta spec?")}</strong>
      <p>${approval ? (unreadOf(spec, "Tasks") ? tr("O desenho está completo. A aprovação fica registrada no store.")
        : trn("O desenho está completo, com {n} task. A aprovação fica registrada no store.", "O desenho está completo, com {n} tasks. A aprovação fica registrada no store.", spec.tasks.length)) : spec.waiting.note ? tr("Há uma {reason}", { reason: spec.waiting.reason }) : tr("A spec está {reason}.", { reason: spec.waiting.reason })}</p>
      ${approval && spec.approve_how && may(spec, "tarefas/approve") ? html`<p data-test="approve-how">${inline(spec.approve_how)}</p>` : null}</div>
    ${spec.writable ? html`<div class="page-actions">
      ${approval && spec.can_approve && may(spec, "tarefas/approve") ? html`<button type="button" class="btn primary" data-test="approve" onClick=${onApprove}>${tr("Aprovar")}</button>` : null}
      ${may(spec, noteWrite(spec.waiting)) ? html`<button type="button" class=${"btn" + (approval ? "" : " primary")} data-test="ask-change" onClick=${onNote}>${approval ? tr("Pedir mudança") : tr("Registrar a decisão")}</button>` : null}</div>` : null}
  </section>`;
}

export function Trail({ steps }) {
  const word = { done: tr("feita"), current: tr("atual"), todo: tr("por vir") };
  return html`<ol class="trail" data-test="trail" aria-label=${tr("Etapas")}>${steps.map((s) => html`<li class=${"step-" + s.state} data-step=${s.step}
    aria-current=${s.state === "current" ? "step" : undefined}><strong>${s.title}<span class="sr-only"> (${word[s.state]})</span></strong>
    <span>${/^\d{4}-/.test(s.note) ? shortDate(s.note) : s.note || "—"}</span></li>`)}</ol>`;
}

// ---- uma spec --------------------------------------------------------------------------------------------------

// As abas pelo padrão do WAI-ARIA: setas, Home e End escolhem e levam o foco; só a escolhida fica na ordem do Tab.
export function TabBar({ tabs, current, onPick, label = tr("Seções da spec"), name = "tab", panel = "tab-panel" }) {
  const keys = (event) => {
    const buttons = event.currentTarget.children;
    const at = Array.prototype.indexOf.call(buttons, event.target);
    const to = { ArrowRight: (at + 1) % tabs.length, ArrowLeft: (at - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
    if (to === undefined || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    onPick(tabs[to][0]);
    buttons[to].focus();
  };
  return html`<div class="tabs" role="tablist" aria-label=${label} onKeyDown=${keys}>${tabs.map(([key, label]) => html`<button type="button" role="tab" id=${name + "-" + key}
    aria-selected=${current === key} aria-controls=${panel} data-tab=${key} tabindex=${current === key ? 0 : -1} onClick=${() => onPick(key)}>${label}</button>`)}</div>`;
}

export const clip = (text, n) => (text.length > n ? text.slice(0, n - 1) + "…" : text);

export const LANE_PART = { triage: "design", design: "design", build: "build", review: "build", done: "done", blocked: "blocked", unmerged: "unmerged", unread: "unknown" };

export const parts = (members) => ["done", "build", "design", "blocked", "unmerged", "unknown"].map((name) => [name, members.filter((m) => (LANE_PART[m.lane] || "design") === name).length]);

export const ORDER = ["blocked", "unmerged", "build", "review", "unread", "design", "triage", "done"];

export const unreadCount = (members) => members.filter((m) => m.lane === "unread").length;

export const storiesTold = told("{n} story", "{n} stories", "stories: não se sabe"), releasesTold = told("{n} release", "{n} releases", "releases: não se sabe"), doneTold = told("{n} concluída", "{n} concluídas", "concluídas: não se sabe");

// Uma feature que não foi lida deixa as stories dela fora da conta: o que se soma no épico é um piso.
export const doneOf = (done, total, partial, unread) => (!partial ? tr("{done} de {total}", { done: floor(done, unread), total }) : total ? tr("{done} de ao menos {total}", { done: floor(done, true), total }) : "?");

export const linesTold = (n) => trn("{n} linha não lida", "{n} linhas não lidas", n);

export const stepOf = (members) => ORDER.find((step) => members.some((m) => (m.lane || "triage") === step)) || "triage";

// A etapa de uma feature é a das stories dela, como no Gantt; sem story viva, é a dela mesma.
export function withSteps(e) {
  const features = e.features.map((f) => {
    const live = f.stories.filter((s) => !s.dropped);
    return f.dropped || !live.length ? f : { ...f, lane: stepOf(live) };
  });
  const steps = new Map(features.map((f) => [f.spec, f.lane]));
  return { ...e, features, members: e.members.map((m) => (steps.has(m.spec) ? { ...m, lane: steps.get(m.spec) } : m)) };
}

// ---- o grafo -------------------------------------------------------------------------------------------------

export const NODE = { min: 150, max: 210, h: 74, gy: 24, top: 34 };

export const GAP = { min: 44, max: 70 };

export const LANE = { x: 5, y: 6 };                     // entre dois trechos lado a lado: verticais, e horizontais ou pontas

export const EDGE = { out: 16, into: 16, clear: 8 };    // do nó à primeira faixa, e depois da última faixa de uma margem

export const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

// Um título em até duas linhas de `size` letras; a segunda diz quando foi cortada.
export function twoLines(text, size) {
  if (text.length <= size) return [text];
  const space = text.lastIndexOf(" ", size);
  const cut = space > size / 2 ? space : size;
  return [text.slice(0, cut), clip(text.slice(cut).trim(), size)];
}

// Um caminho de ângulos retos com os cantos arredondados.
export function rounded(points, radius = 6) {
  const toward = ([x, y], [tx, ty]) => {
    const length = Math.hypot(tx - x, ty - y);
    const step = Math.min(radius, length / 2) / (length || 1);
    return [x + (tx - x) * step, y + (ty - y) * step];
  };
  const turns = points.slice(1, -1).map((p, i) => `L${toward(p, points[i])} Q${p} ${toward(p, points[i + 2])}`);
  return `M${points[0]} ${turns.join(" ")} L${points[points.length - 1]}`;
}

// A posição de `key` na lista `name`, que ela entra se for nova: cada chave tem a sua faixa.
export function laneOf(lists, name, key) {
  const list = (lists[name] ||= []);
  if (!list.includes(key)) list.push(key);
  return list.indexOf(key);
}

export const lanes = (lists, name) => (lists[name] || []).length;

// Colunas são as ondas e linhas a ordem na onda; a largura do nó segue `room` até o mínimo legível. Uma aresta nunca
// cruza um terceiro nó: os trechos verticais ficam nos vãos entre colunas e os longos entre duas linhas, e specs
// diferentes nunca dividem um trecho, então os vãos crescem com as faixas.
export function layout(edges, waves, room) {
  const cell = {};
  waves.forEach((wave, col) => wave.members.forEach((m, row) => { cell[m.label] = { col, row }; }));
  const n = waves.length;
  const leaving = {}, arriving = {}, between = {}, slots = {};   // à direita e à esquerda da coluna, acima da linha, na chegada
  const routes = edges.filter((e) => cell[e.from] && cell[e.to]).map(({ from, to }) => {
    const a = cell[from], b = cell[to];
    const inside = a.col === b.col, next = b.col === a.col + 1, far = !inside && !next;
    const straight = next && a.row === b.row;
    let offset = 0;   // onde a seta chega, fora do meio do nó: só a aresta reta chega no meio
    if (inside) {
      const side = a.row < b.row ? -1 : 1;
      offset = side * (2 * LANE.y + LANE.y * laneOf(slots, `${to} ${side}`, from));
    } else if (!straight) {
      const i = laneOf(slots, to, from);
      offset = (i % 2 ? 1 : -1) * LANE.y * (Math.floor(i / 2) + 1);
    }
    const route = { from, to, a, b, inside, far, offset };
    if (inside || far) route.out = laneOf(leaving, a.col, from);
    if (!inside && !straight) route.into = laneOf(arriving, b.col, from);
    if (far) {
      route.under = b.row > a.row ? b.row : b.row === a.row ? a.row + 1 : b.row + 1;   // a linha acima da qual ela passa
      route.run = laneOf(between, route.under, from);
    }
    return route;
  });

  const h = Math.max(NODE.h, ...routes.map((r) => 2 * Math.abs(r.offset) + 2 * LANE.y));
  const rows = Math.max(1, ...waves.map((wave) => wave.members.length));
  const above = (row) => Math.max(NODE.gy, LANE.y * (lanes(between, row) + 1));
  const tops = [NODE.top];
  for (let row = 1; row <= rows; row += 1) tops.push(tops[row - 1] + h + above(row));

  const left = lanes(arriving, 0) ? EDGE.into + LANE.x * lanes(arriving, 0) : 8;
  const right = lanes(leaving, n - 1) ? EDGE.out + LANE.x * (lanes(leaving, n - 1) - 1) + EDGE.clear : 8;
  const free = (room || Infinity) - left - right;
  const gap = n > 1 ? clamp(Math.floor((free - n * NODE.max) / (n - 1)), GAP.min, GAP.max) : GAP.max;
  const gaps = waves.slice(1).map((_, i) =>
    Math.max(gap, EDGE.out + EDGE.into + LANE.x * (lanes(leaving, i) + lanes(arriving, i + 1))));
  const w = clamp(Math.floor((free - gaps.reduce((sum, g) => sum + g, 0)) / n), NODE.min, NODE.max);
  const x = (col) => gaps.slice(0, col).reduce((sum, g) => sum + w + g, left);

  function path({ a, b, inside, far, offset, out, into, under, run }) {
    const x1 = x(a.col) + w, y1 = tops[a.row] + h / 2, x2 = x(b.col), y2 = tops[b.row] + h / 2 + offset;
    const beside = x1 + EDGE.out + LANE.x * out, before = x2 - EDGE.into - LANE.x * into;
    if (inside) return rounded([[x1, y1], [beside, y1], [beside, y2], [x1 + 2, y2]]);
    if (far) {
      const across = tops[under] - above(under) / 2 + LANE.y * (run - (lanes(between, under) - 1) / 2);
      return rounded([[x1, y1], [beside, y1], [beside, across], [before, across], [before, y2], [x2 - 2, y2]]);
    }
    return rounded(into === undefined ? [[x1, y1], [x2 - 2, y2]] : [[x1, y1], [before, y1], [before, y2], [x2 - 2, y2]]);
  }

  return { w, h, x, width: x(n - 1) + w + right, height: tops[rows],
    at: (label) => ({ x: x(cell[label].col), y: tops[cell[label].row] }),
    edges: routes.map((r) => ({ from: r.from, to: r.to, d: path(r) })) };
}

export const nodeState = (m) => (m.dropped ? tr("abandonada") : m.waiting_on.length ? tr("■ espera {list}", { list: m.waiting_on.join(", ") }) : m.done ? tr("✓ concluída") : STEP_WORD[m.lane] || tr("Sem spec"));

// O nó que o teclado alcança entra inteiro na parte visível; com o mouse nada se mexe, para o clique não errar o alvo.
export const reveal = ({ currentTarget: node }) => { if (node.matches(":focus-visible")) node.scrollIntoView({ block: "nearest", inline: "nearest" }); };

// As ondas como colunas, com cada aresta "after" de uma spec até a que espera por ela.
export function EpicGraph({ epic }) {
  const box = useRef(null);
  const [room, setRoom] = useState(0);
  useLayoutEffect(() => {
    const measure = () => setRoom(box.current.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  const g = layout(epic.edges, epic.groups, room);
  const scrolls = room > 0 && g.width > room;
  const chars = Math.floor((g.w - 20) / 6.8);
  const path = epic.critical_path;
  const hot = (e) => path.includes(e.from) && path[path.indexOf(e.from) + 1] === e.to;
  return html`${scrolls ? html`<p class="note graph-cue" data-test="graph-cue">${epic.groups.length > 1 ? tr("Role para o lado para ver as {n} ondas →", { n: epic.groups.length }) : tr("Role para o lado para ver o grafo inteiro →")}</p>` : null}
    <div class="scroll-x" data-test="graph-scroll" ref=${box} ...${scrolls ? { tabindex: 0, role: "region", "aria-label": tr("Grafo de dependências, rola para o lado") } : {}}>
    <svg class="epic-graph" data-test="epic-graph" viewBox=${`0 0 ${g.width} ${g.height}`} width=${g.width} height=${g.height}
      role="group" aria-label=${tr("Grafo de dependências da spec {id}", { id: epic.id })}>
    <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" class="edge-head" /></marker></defs>
    ${epic.groups.map((wave, i) => html`<text class="wave-title" x=${g.x(i)} y="18"><title>${waveName(wave)}</title>${clip(waveName(wave), Math.floor(g.w / 7.5))}</text>`)}
    ${[...g.edges].sort((a, b) => hot(a) - hot(b)).map((e) => html`<path class=${"edge" + (hot(e) ? " critical" : "")} key=${`${e.from}->${e.to}`} data-edge=${`${e.from}->${e.to}`}
      marker-end="url(#arrow)" d=${e.d} />`)}
    ${epic.groups.flatMap((wave) => wave.members).map((m) => {
      const p = g.at(m.label);
      const node = html`<g class=${"node" + (m.lane === "blocked" ? " blocked" : "") + (m.done ? " done" : "") + (path.includes(m.label) ? " critical" : "")}
          data-member=${m.label}><title>${m.title}</title>
        <rect x=${p.x} y=${p.y} width=${g.w} height=${g.h} rx="8" />
        <text x=${p.x + 10} y=${p.y + 18} class="node-label">${m.label}${m.spec ? ` · #${m.spec}` : ""}</text>
        ${twoLines(m.title, chars).map((line, i) => html`<text x=${p.x + 10} y=${p.y + 35 + i * 15} class="node-title">${line}</text>`)}
        <text x=${p.x + 10} y=${p.y + 66} class="node-stage">${clip(nodeState(m), chars)}</text>
      </g>`;
      const name = `${m.label}${m.spec ? ` · #${m.spec}` : ""} ${m.title}, ${nodeState(m).replace("■ ", "").replace("✓ ", "")}${path.includes(m.label) ? tr(", no caminho crítico") : ""}`;
      return m.spec ? html`<a href=${detailHref("spec", m.spec)} aria-label=${name} onFocus=${reveal}>${node}</a>` : html`<g role="img" aria-label=${name}>${node}</g>`;
    })}
  </svg></div>`;
}

// "Depende de" ou "Libera": cada spec com a etapa em que está, quando ela é deste épico.
export function Ties({ title, list, steps, empty }) {
  return html`<div data-test="ties"><h3>${title}</h3>${list.length ? html`<ul class="ties">${list.map((t) => html`<li>${t.id ? html`<a href=${detailHref("spec", t.id)}>${t.title}</a>` : html`<span>${t.title}</span>`}
    ${steps[t.id] ? html`<${StepPill} step=${steps[t.id]} />` : null}</li>`)}</ul>` : html`<p class="note">${empty}</p>`}</div>`;
}

export const BOTH = (m, steps) => html`<${Ties} title=${tr("Depende de")} list=${m.depends_on} steps=${steps} empty=${m.unread ? tr("Não se sabe do que as stories dela dependem.") : tr("Não depende de nada.")} />
  <${Ties} title=${tr("Libera")} list=${m.frees} steps=${steps} empty=${m.unread ? tr("Não se sabe o que espera pelas stories dela.") : tr("Nada espera por ela.")} />`;

export function Member({ m, steps }) {
  const [open, setOpen] = useState(false);
  return html`<div class=${"member" + (open ? " selected" : "")} data-member=${m.label}>
    <button type="button" class="fold" aria-expanded=${Boolean(open)} aria-label=${tr("Dependências de {title}", { title: m.title })} title=${tr("Do que depende e o que libera")} onClick=${() => setOpen(!open)}>${open ? "▾" : "▸"}</button>
    <span><span class="marco-id"><code>${m.spec || m.label}</code>${m.level === "release" ? html`<${LevelTag} level="release" />` : null}<${TypeTag} id=${m.type_id} name=${m.type} /></span>${m.spec ? html`<a href=${detailHref("spec", m.spec)}>${m.title}</a>` : html`<strong>${m.title}</strong>`}
      ${(m.milestones || []).length ? html`<span class="card-marcos">${m.milestones.map((x) => html`<${MilestoneChip} milestone=${x} />`)}</span>` : null}</span>
    <span data-test="member-state">${m.dropped ? html`<${Tag} tone="outline">${tr("Abandonada")}<//>` : html`<${StepPill} step=${m.lane} />`}</span>
    <span class="note">${m.team ? html`<strong>${m.team}</strong><br />` : null}${m.assignee || (m.done || m.dropped || m.lane === "unread" ? "" : tr("Sem responsável"))}</span>
    <span>${m.tasks ? html`<${Progress} ...${m.tasks} tone=${m.lane === "blocked" ? "blocked" : m.lane === "unmerged" ? "attention" : m.done ? "done" : "build"} unit=${tr("tasks")} />` : m.done ? html`<${SegBar} parts=${[["done", 1]]} thin label=${tr("concluída")} />` : null}</span>
    <span class="age">${ago(m.age_days)}</span></div>
    ${open ? html`<div class="member-ties" data-ties=${m.label}>${BOTH(m, steps)}</div>` : null}`;
}

export const daysLeft = (iso) => {
  const now = new Date();   // o dia de quem olha, não o de UTC
  const n = Math.round((Date.parse(iso) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86_400_000);
  return n > 0 ? trn(" · faltam {n} dia", " · faltam {n} dias", n) : "";
};

export const range = (a, b) => (a ? (a === b ? dayMonth(a) : tr("{start} a {end}", { start: dayMonth(a), end: dayMonth(b) })) : "");

// Uma feature (ou o grupo das stories sem feature) que abre as suas stories.
export function Feature({ id, kicker, title, lane, stories, unread, lines, retry, steps, team, dates, open, selected, onToggle, onPick, onAdd }) {
  const work = stories.filter((s) => s.level !== "release" && !s.dropped);
  const done = work.filter((s) => s.done).length;
  const share = work.length ? Math.round((done / work.length) * 100) : 0;
  const summed = lines ? [tr("{counted} concluídas", { counted: doneOf(done, work.length, true) }), linesTold(lines)].join(" · ")
    : trn("{done} de {n} story · {share}%", "{done} de {n} stories · {share}%", work.length, { done: floor(done, unreadCount(work) > 0), share });
  return html`<div class=${"wave" + (selected ? " selected" : "")} data-feature=${id}>
      <button type="button" class="fold" aria-expanded=${open} aria-label=${open ? tr("Recolher {title}", { title }) : tr("Abrir {title}", { title })} onClick=${onToggle}>${open ? "▾" : "▸"}</button>
      <button type="button" class="wave-pick" aria-pressed=${selected} onClick=${onPick}>
        <span><span class="kicker">${kicker}</span><strong>${title}</strong></span>
        ${lane === "dropped" ? html`<${Tag} tone="outline">${tr("Abandonada")}<//>` : html`<${StepPill} step=${lane} />`}
        <span>${unread ? html`<span class="sub" data-test="stories-unread">${tr("stories não lidas")}</span>` : html`<${SegBar} parts=${parts(work)} thin /><span class="sub">${summed}${unreadCount(work) ? " · " + trn("{n} não lida", "{n} não lidas", unreadCount(work)) : ""}</span>`}</span>
        <span class="sub">${team ? html`<strong>${team}</strong><br />` : null}${dates}</span></button>
      ${onAdd ? html`<button type="button" class="btn btn-small" onClick=${onAdd}>${tr("+ story")}</button>` : null}</div>
    ${open && unread ? html`<${NotRead} reason=${unread} retry=${retry} />` : null}
    ${open ? stories.map((s) => html`<${Member} m=${s} steps=${steps} key=${s.label} />`) : null}`;
}

export function FeatureDetail({ feature, number, steps, retry }) {
  const lost = feature.unread_sections || {};
  const about = lost.Proposal || (!feature.about && lost.Problem);
  return html`<${Card} data-test="feature-detail"><div class="stack">
    <div><span class="kicker">${tr("FEATURE {n}", { n: String(number).padStart(2, "0") })} · ${feature.dropped ? tr("Abandonada") : STEP_WORD[feature.lane] || tr("Sem etapa")}</span><h2>${feature.title}</h2>
      <span class="note">${[feature.team, feature.assignee, range(feature.start, feature.end)].filter(Boolean).join(" · ")}</span></div>
    ${feature.unread ? html`<${NotRead} reason=${feature.unread} retry=${retry} />` : null}
    ${about ? html`<${NotRead} reason=${about} retry=${retry} />` : feature.about ? html`<${Markdown} text=${feature.about} />` : null}
    ${lost.Validation ? html`<div><h3>${tr("Critérios de aceite")}</h3><${NotRead} reason=${lost.Validation} retry=${retry} /></div>` : null}
    ${feature.criteria.length || feature.criteria_text ? html`<div><h3>${tr("Critérios de aceite")}</h3>${feature.criteria.length
      ? html`<ul class="criteria">${feature.criteria.map((c) => html`<li><input type="checkbox" checked=${c.done} disabled aria-label=${c.done ? tr("feito") : tr("em aberto")} />${inline(c.text)}</li>`)}</ul>`
      : html`<${Markdown} text=${feature.criteria_text} />`}</div>` : null}
    ${BOTH(feature, steps)}
    ${(consulting() ? [] : feature.waiting).map((w) => html`<div class="decision"><div class="decision-text"><strong>${w.kind === "question" ? tr("Responder: {title}", { title: w.title }) : tr("Decidir: {title}", { title: w.title })}</strong><p>#${w.spec} · ${w.reason}</p></div>
      <a class="btn btn-small btn-accent" href=${detailHref("spec", w.spec)}>${tr("Abrir a story")}</a></div>`)}
    <p class="note"><a href=${detailHref("spec", feature.spec)}>${tr("Abrir a feature")}</a> · <a href=${viewHref("board")}>${tr("Ver stories no board")}</a> · <a href="#/portfolio/gantt">${tr("Ver no Gantt")}</a></p></div><//>`;
}

// Stories por time e quem está nelas; quem passa da própria carga semanal nesta semana é nomeado.
const hoursSaid = (minutes) => (minutes / 60).toLocaleString(LANGUAGE, { maximumFractionDigits: 1 });
export function Teams({ teams, partial }) {
  if (!teams.length) return null;
  return html`<${Card} data-test="epic-teams"><header class="card-head start"><h2>${tr("Times no épico")}</h2>
      <span class="note">${tr("stories por time e quem está tocando · a carga de cada pessoa fica no Gantt, visão Carga")}</span></header>
    <div class="epic-teams">${teams.map((t) => html`<div class=${"epic-team" + (t.busy.length ? " busy" : "")} key=${t.name}>
      <strong>${t.name}${t.lead ? tr(" · lidera") : ""}</strong>
      <span>${storiesTold(t.total, partial)} · ${doneTold(t.done, partial)}${t.releases ? ` · ${releasesTold(t.releases, partial)}` : ""}</span>
      <span class="team-track"><span style=${{ width: (t.total ? Math.round((t.done / t.total) * 100) : 0) + "%" }}></span></span>
      <span class="note">${t.people.join(", ")}</span>
      ${t.busy.map((p) => html`<a href="#/portfolio/gantt">${[tr("{name} tem {hours} h nesta semana (carga {limit} h)", { name: p.name, hours: hoursSaid(p.minutes), limit: hoursSaid(p.limit * 60) }),
        p.estimated ? trn("estimado: {n} spec", "estimado: {n} specs", p.estimated) : "", tr("ver carga")].filter(Boolean).join(" · ")}</a>`)}</div>`)}</div><//>`;
}

// Nova story (solta no épico ou numa feature) e nova feature, que nasce com a primeira story.
export function NewChild({ ask, epic, onClose, onDone }) {
  const feature = ask.kind === "feature";
  const [values, setValues] = useState({ title: "", story: "", problem: "", subject: epic.default_subject });
  const [formKey] = useState(() => crypto.randomUUID());   // reenviar este formulário não cria outra spec
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [written, setWritten] = useState(false);   // parte já gravada: reenviar criaria outra
  const set = (name) => (event) => setValues({ ...values, [name]: event.target.value });
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const made = await write("child-new", { parent: ask.parent, kind: ask.kind, ...values, form_key: formKey });
      onDone(madeNotice(made));
      onClose();
    } catch (e) {
      setError(e.message);
      setWritten(Boolean(e.body && e.body.created));
      setBusy(false);
    }
  };
  const ready = values.title.trim() && values.problem.trim() && (!feature || values.story.trim())
    && (!epic.subjects.length || values.subject || epic.default_subject);
  return html`<${Dialog} title=${feature ? tr("Nova feature") : tr("Nova story")} onClose=${onClose} test="child-new"><form class="form" onSubmit=${save}>
    <p class="note">${feature ? tr("No épico {title}. Uma feature é a spec que lista stories, então ela nasce com a primeira.", { title: epic.title }) : tr("Em {title}.", { title: ask.title })}</p>
    <label>${tr("Título")}<input type="text" value=${values.title} onInput=${set("title")} required /></label>
    ${feature ? html`<label>${tr("Primeira story")}<input type="text" value=${values.story} onInput=${set("story")} required /></label>` : null}
    <label>${tr("Problema")}<textarea rows="4" value=${values.problem} onInput=${set("problem")} required></textarea></label>
    ${epic.subjects.length ? html`<label>${tr("Assunto")}<select value=${values.subject} onChange=${set("subject")} required=${!epic.default_subject}>
      <option value="">${epic.default_subject ? tr("Padrão do store") : tr("Escolha")}</option>
      ${epic.subjects.map((s) => html`<option value=${s.id}>${s.name}</option>`)}</select></label>` : null}
    ${error ? html`<p class="notice notice-error" role="alert">${error}</p>` : null}
    <div class="dialog-actions"><button type="button" class="btn" onClick=${onClose}>${tr("Cancelar")}</button>
      <button type="submit" class="btn primary" disabled=${busy || written || !ready}>${tr("Criar")}</button></div></form><//>`;
}
