/* Páginas de escrita da interface nova: Capturar (#/capture), Reordenar (#/reorder) e Enviar (#/push),
   membro M7 do épico 732. Cada uma chama o verbo do CLI que o portal já expõe — POST /api/capture,
   /api/reorder e /api/push — com o cookie do portal (credentials same-origin) e sem guardar token.
   Script próprio, carregado antes do ui.js, que registra window.QUIViews.{capture,reorder,push}.
   Monta o DOM só por h(). Uma recusa do servidor (ok:false) é mostrada com code, message e remedy:
   o push nunca manda `drop`, então uma gravação velha aparece como conflito em vez de ser descartada. */
(function () {
  "use strict";

  async function request(base, route, data) {
    let res, body;
    const opts = data === undefined ? { credentials: "same-origin" } : { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
    try {
      res = await fetch(base + "/api/" + route, opts);
      body = await res.json();
    } catch (e) {
      return { ok: false, code: "network", message: "o servidor do portal não respondeu" };
    }
    if (!res.ok && body.ok !== false) body.ok = false;
    return body;
  }

  function refusal(r) {
    return "Recusado: " + (r.message || r.code) + (r.remedy ? " — " + r.remedy : "");
  }

  /* A store that writes spec by spec can stop in the middle: the levels before it are stored. */
  function partial(r) {
    const total = r.written + r.pending;
    return "A gravação parou no meio: " + r.written + " de " + total + " níveis gravados, " +
      (r.pending === 1 ? "falta 1" : "faltam " + r.pending) +
      ". A ordem que você montou continua na lista acima; salve de novo para gravar o resto. ";
  }

  /* The cards an accepted write left behind (`cardFailures`), per project and page. Kept outside the page,
     which the write's own change event redraws: the warning leaves when the person closes it or writes again. */
  const behind = {}, boxes = {};
  function cardWarning(h, key) {
    boxes[key] = h("div", { class: "wr-cards", role: "alert" });
    function paint() {
      const told = behind[key];
      const close = told && h("button", { type: "button", class: "ghost", on: { click: () => tell() } }, "Fechar");
      boxes[key].replaceChildren(...(told ? [h("p", {}, told.lead),
        h("ul", {}, told.failures.map((f) => h("li", {}, f.message || f.code || "o card recusou"))), close] : []));
    }
    function tell(lead, failures) {
      if (failures && failures.length) behind[key] = { lead, failures }; else delete behind[key];
      paint();
    }
    paint();
    return { box: boxes[key], tell };
  }

  /* The write pages say why they are off, instead of failing on the first click. */
  function readOnlyNotice(h, cfg) {
    return cfg && cfg.writable === false
      ? h("p", { class: "wr-off", role: "alert" }, "Somente leitura: " + (cfg.readOnlyReason || "escrita desligada neste servidor"))
      : null;
  }

  async function capture(route, ctx) {
    const { h, base } = ctx;
    const cfg = await request(base(), "config");
    const off = cfg.writable === false;
    const notice = h("p", { class: "wr-notice", role: "status" });
    const cards = cardWarning(h, base() + "#capture");
    const title = h("input", { type: "text", id: "cap-title", required: true, maxlength: 200, disabled: off });
    const problem = h("textarea", { id: "cap-problem", required: true, rows: 6, disabled: off });
    const size = h("select", { id: "cap-size", disabled: off },
      [["", "tamanho a definir"], ["low", "low"], ["medium", "medium"], ["high", "high"], ["xhigh", "xhigh"]]
        .map(([v, t]) => h("option", { value: v }, t)));
    const send = h("button", { type: "submit", class: "primary", disabled: off }, "Capturar");
    const form = h("form", { class: "wr-form", on: { submit: async (ev) => {
      ev.preventDefault();
      send.disabled = true;
      notice.textContent = "Gravando…";
      cards.tell();
      const body = { title: title.value, problem: problem.value };
      if (size.value) body.complexity = size.value;
      const r = await request(base(), "capture", body);
      send.disabled = off;
      if (r.ok) {
        notice.textContent = "Spec capturada" + (r.id ? " (#" + r.id + ")" : "") + ". Use Enviar para publicar.";
        cards.tell("A spec foi capturada, mas há spec já enviada cujo card não foi atualizado:", r.cardFailures);
        /* What was typed while the request ran is a new draft, not the text just saved. */
        for (const [el, sent] of [[title, body.title], [problem, body.problem], [size, body.complexity || ""]]) {
          if (el.value === sent) el.value = "";
        }
        return;
      }
      notice.textContent = refusal(r);
    } } },
      h("label", { for: "cap-title" }, "Título"), title,
      h("label", { for: "cap-problem" }, "Problema"), problem,
      h("label", { for: "cap-size" }, "Tamanho"), size,
      h("div", { class: "wr-actions" }, send), notice, cards.box);
    return h("section", { class: "view wr", "aria-label": "Capturar" },
      h("h2", { class: "view-title" }, "Capturar"),
      readOnlyNotice(h, cfg),
      h("p", { class: "meta" }, "Registra uma spec só com o ", h("code", {}, "## Problem"), ", como ", h("code", {}, "cq specs new"), "."),
      form);
  }

  /* What ranks a spec: its level, else its criticality (`_rank_value` in specs/portal.py). */
  function rankValue(priority) {
    return String(priority.level || priority.criticality || "");
  }

  async function reorder(route, ctx) {
    const { h, api, base } = ctx;
    const [cfg, data] = await Promise.all([request(base(), "config"), api("specs")]);
    const off = cfg.writable === false;
    const open = data.specs.filter((s) => s.rank != null).sort((a, b) => a.rank - b.rank);
    let rows = open.map((s) => ({ id: String(s.id), title: s.title }));
    /* The priority each spec was read with: the server refuses the order when one is another now. */
    let levels = Object.fromEntries(open.map((s) => [String(s.id), rankValue(s.priority || {})]));
    const orderOf = () => rows.map((r) => r.id).join(",");
    let saved = orderOf();
    const list = h("ol", { class: "wr-rank" });
    const notice = h("p", { class: "wr-notice", role: "status" });
    const current = h("div", { class: "wr-current" });
    const save = h("button", { type: "button", class: "primary", disabled: true }, "Salvar ordem");

    /* `data-unsaved` keeps ui.js from redrawing over the moved rows. */
    function mark() {
      const changed = orderOf() !== saved;
      save.disabled = off || !changed;
      list.toggleAttribute("data-unsaved", changed);
    }
    function move(i, d) {
      const j = i + d;
      if (j < 0 || j >= rows.length) return;
      [rows[i], rows[j]] = [rows[j], rows[i]];
      paint(j);
    }
    function paint(focus) {
      list.replaceChildren(...rows.map((r, i) => h("li", { class: "wr-row" },
        h("span", { class: "wr-title" }, "#" + r.id + " " + r.title),
        h("button", { type: "button", class: "ghost", disabled: off || i === 0, "aria-label": "Subir #" + r.id, on: { click: () => move(i, -1) } }, "↑"),
        h("button", { type: "button", class: "ghost", disabled: off || i === rows.length - 1, "aria-label": "Descer #" + r.id, on: { click: () => move(i, 1) } }, "↓"))));
      mark();
      if (focus != null) {
        const target = list.children[focus] && list.children[focus].querySelector("button:not(:disabled)");
        if (target) target.focus();
      }
    }
    async function store() {
      save.disabled = true;
      notice.textContent = "Gravando a ordem…";
      current.replaceChildren();
      const sent = rows.map((x) => x.id);
      const r = await request(base(), "reorder", { order: sent, levels });
      if (r.levels) levels = { ...levels, ...r.levels };
      if (r.ok) saved = sent.join(",");
      mark();
      if (r.ok) {
        notice.textContent = r.written ? r.written + " spec(s) com nível novo. Use Enviar para publicar." : "A ordem já estava gravada.";
        return;
      }
      if (r.code === "sp-reorder-changed") { showCurrent(r); return; }
      notice.textContent = (r.pending ? partial(r) : "") + refusal(r);
    }
    save.addEventListener("click", store);

    /* Writing over it is a button of its own: a repeated click on "Salvar ordem" is refused again. */
    function showCurrent(r) {
      const stored = new Set(r.current.map((s) => s.id));
      const mine = new Set(rows.map((x) => x.id));
      const added = r.current.filter((s) => !mine.has(s.id));
      const shown = (value) => value || "sem prioridade";
      const take = () => {
        levels = Object.fromEntries(r.current.map((s) => [s.id, s.level]));
        current.replaceChildren();
      };
      const over = h("button", { type: "button", class: "ghost", on: { click: () => {
        take();
        rows = rows.filter((x) => stored.has(x.id));
        paint();
        return store();
      } } }, "Gravar a minha ordem no lugar da atual");
      const drop = h("button", { type: "button", class: "ghost", on: { click: () => {
        take();
        rows = r.current.map((s) => ({ id: s.id, title: s.title }));
        saved = orderOf();
        paint();
        notice.textContent = "A lista agora mostra a ordem gravada. Nada foi gravado por você.";
      } } }, "Descartar a minha e usar a gravada");
      current.replaceChildren(h("h3", {}, "O que mudou"),
        h("ul", {}, r.changed.map((c) => h("li", {}, "#" + c.id + ": " +
          (c.archived ? "foi arquivada e sai da sua ordem" : "era " + shown(c.read) + ", agora é " + shown(c.current)))),
        added.map((s) => h("li", {}, "#" + s.id + ": entrou depois e não está na sua ordem"))),
        h("h3", {}, "Ordem gravada agora"),
        h("ol", {}, r.current.map((s) => h("li", {}, "#" + s.id + " " + s.title))),
        h("div", { class: "wr-actions" }, over, drop));
      notice.textContent = "Recusado: a prioridade de " + r.changed.map((c) => "#" + c.id).join(", ") +
        " mudou depois que esta tela leu a ordem, e nada foi gravado. A ordem que você montou continua na lista acima. " +
        "Compare com a ordem gravada, abaixo, e escolha qual fica.";
    }
    paint();
    return h("section", { class: "view wr", "aria-label": "Reordenar" },
      h("h2", { class: "view-title" }, "Reordenar", h("span", { class: "meta" }, rows.length + " specs abertas")),
      readOnlyNotice(h, cfg),
      rows.length ? list : h("p", { class: "empty" }, "Nenhuma spec aberta no ranking."),
      h("div", { class: "wr-actions" }, save), notice, current);
  }

  async function push(route, ctx) {
    const { h, api, base } = ctx;
    const [cfg, data] = await Promise.all([request(base(), "config"), api("specs")]);
    const off = cfg.writable === false;
    const pending = data.pending || { count: 0, specs: [] };
    const notice = h("p", { class: "wr-notice", role: "status" });
    const cards = cardWarning(h, base() + "#push");
    const send = h("button", { type: "button", class: "primary", disabled: off || !pending.count }, "Enviar");
    send.addEventListener("click", async () => {
      send.disabled = true;
      notice.textContent = "Enviando…";
      cards.tell();
      send.setAttribute("data-keep", ""); /* ui.js: a redraw would offer the same push again */
      const r = await request(base(), "push", {});
      send.removeAttribute("data-keep");
      if (r.ok) {
        const failed = r.cardFailures || [];
        notice.textContent = failed.length ? "" : "Enviado.";
        cards.tell(failed.length === 1 ? "A spec foi enviada, mas o card dela não foi atualizado:"
          : "As specs foram enviadas, mas " + failed.length + " cards não foram atualizados:", failed);
        return;
      }
      notice.textContent = refusal(r);
      send.disabled = off;
    });
    return h("section", { class: "view wr", "aria-label": "Enviar" },
      h("h2", { class: "view-title" }, "Enviar", h("span", { class: "meta" }, pending.count + " gravação(ões) pendente(s)")),
      readOnlyNotice(h, cfg),
      pending.error ? h("p", { class: "wr-off", role: "alert" }, pending.error) : null,
      pending.count
        ? h("ul", { class: "wr-pending" }, (pending.specs || []).map((s) => h("li", {}, h("code", {}, String(s)))))
        : h("p", { class: "empty" }, "Nada pendente: o que foi gravado já foi publicado."),
      h("p", { class: "meta" }, "Publica as gravações locais do store de specs, como ", h("code", {}, "cq specs push"),
        ". Se o remoto mudou, o servidor recusa e mostra o conflito; descartar fica no terminal."),
      h("div", { class: "wr-actions" }, send), notice, cards.box);
  }

  window.QUIViews = window.QUIViews || {};
  window.QUIViews.capture = capture;
  window.QUIViews.reorder = reorder;
  window.QUIViews.push = push;
})();
