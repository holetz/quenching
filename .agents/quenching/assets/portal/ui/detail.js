/* Ações do detalhe de uma spec na interface nova (membro M7 do épico 732): escrever uma seção,
   registrar uma descoberta e aprovar. Cada ação chama o verbo do CLI que o portal já expõe —
   POST /api/section, /api/discovery e /api/approve — com o cookie do portal e sem guardar token.
   Script próprio, carregado antes do ui.js: registra window.QUIViews.detailActions(spec, {h, api,
   base, sections}), que o ui.js chama ao fim do detalhe e que devolve o painel (ou null). A aprovação é só
   do servidor: ele checa o gate `ready` e carimba `by=human`; a recusa lista o que falta. Ela vai com a
   versão de cada seção mostrada: se o texto mudou, nada é carimbado, e o atual aparece com um botão próprio.
   O campo abre com o texto atual da seção e troca com ela; o que foi digitado e não gravado fica
   guardado por seção. A seção vai com a versão que a tela leu: se ela mudou, o servidor recusa, o texto digitado fica e
   o atual aparece com um botão próprio para gravar no lugar dele. */
(function () {
  "use strict";
  const APPROVABLE = ["captured", "ready"];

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
    const missing = (r.missing || []).length ? " (faltam: " + r.missing.join(", ") + ")" : "";
    return "Recusado: " + (r.message || r.code) + missing + (r.remedy ? " — " + r.remedy : "");
  }

  /* Without the outer blank lines, as the store compares it; the first line keeps its indentation. */
  function trimmed(text) { return (text || "").replace(/^(?:[ \t]*\r?\n)+/, "").trimEnd(); }

  async function actions(spec, ctx) {
    const { h, base } = ctx;
    const cfg = await request(base(), "config");
    if (!cfg.ok) return null;
    const off = cfg.writable === false;
    const id = String(spec.id);
    const notice = h("p", { class: "wr-notice", role: "status" });
    const say = (text) => { notice.textContent = text; };
    /* ui.js: no automatic redraw while the answer of an approval is awaited or its refusal is open. */
    const keep = (on) => notice.toggleAttribute("data-keep", on);

    const heading = h("select", { id: "act-heading", disabled: off },
      (cfg.headings || []).map((name) => h("option", { value: name }, name)));
    /* What this page read of each section, moved by the answers of its own writes. */
    const versions = {}, texts = {}; /* the text each version stands for */
    /* What the person was shown, which is what they approve. Apart from `versions`: reading the
       current text of a section does not let a draft of it be written over that text. */
    const seen = {};
    let title = spec.title;
    for (const s of ctx.sections || []) {
      versions[s.heading] = s.version;
      if (s.state === "filled") seen[s.heading] = s.version;
      texts[s.heading] = trimmed(s.body);
    }
    const current = h("div", { class: "wr-current" });

    /* A textarea gives every line break back as LF: compare with what it shows, not with what was read. */
    const shownAs = (name) => (texts[name] || "").replace(/\r\n?/g, "\n");
    const body = h("textarea", { id: "act-body", rows: 6, disabled: off }, shownAs(heading.value));
    const drafts = {}; /* unsaved text of the sections that are not in the field */
    let shown = heading.value;
    body.dataset.saved = shownAs(shown);
    function show(name) {
      if (body.value !== shownAs(shown)) drafts[shown] = body.value;
      shown = name;
      body.value = name in drafts ? drafts[name] : shownAs(name);
      body.dataset.saved = shownAs(name);
      delete drafts[name];
      /* `data-unsaved` keeps ui.js from redrawing over a draft that is out of sight. */
      body.toggleAttribute("data-unsaved", Object.keys(drafts).length > 0);
      for (const o of heading.options) o.textContent = o.value + (o.value in drafts ? " (não gravado)" : "");
    }
    heading.addEventListener("change", () => { current.replaceChildren(); keep(false); show(heading.value); });

    const saveSection = h("button", { type: "button", class: "primary", disabled: off }, "Gravar seção");
    async function save() {
      saveSection.disabled = heading.disabled = true; say("Gravando a seção…"); keep(false);
      current.replaceChildren();
      const name = heading.value, typed = body.value;
      const sent = { spec: id, heading: name, body: typed === shownAs(name) ? texts[name] || "" : typed, version: versions[name] };
      const r = await request(base(), "section", sent);
      saveSection.disabled = heading.disabled = off;
      if (r.ok) { heading.dataset.saved = sent.heading; body.dataset.saved = typed; } /* ui.js may redraw again */
      else delete body.dataset.saved; /* a refused text is unsaved, even one an earlier write saved */
      if (r.ok) { versions[name] = seen[name] = r.version; texts[name] = sent.body; shown = name; }
      if (r.code === "sp-section-changed") { showCurrent(r); return; }
      if (r.action === "unchanged") say("Nada mudou nesta seção, e nada foi gravado.");
      else say(r.ok ? "Seção gravada. Use Enviar para publicar." : refusal(r));
    }
    saveSection.addEventListener("click", save);

    /* Writing over it is a button of its own: a repeated click on "Gravar seção" is refused again. */
    function showCurrent(r) {
      const over = h("button", { type: "button", class: "ghost" }, "Gravar no lugar do atual");
      over.addEventListener("click", () => { versions[r.section] = r.version; return save(); });
      current.replaceChildren(h("h4", {}, "Texto atual de " + r.section),
        h("pre", {}, r.current || "(a seção está vazia ou não existe mais)"), over);
      say("Recusado: a seção " + r.section + " mudou depois que esta tela a leu, e nada foi gravado. O seu texto continua no campo. " +
        "Junte a ele o que precisar do texto atual, abaixo, e use “Gravar no lugar do atual”.");
    }

    /* A discovery is added at the end of its section: the text takes it with the version, or the next
       "Gravar seção" would erase it. A section that was rewritten instead keeps the version it was read at. */
    function follow(r) {
      const name = r.section, before = trimmed(texts[name]), now = trimmed(r.body);
      if (!now.startsWith(before)) return;
      const added = now.slice(before.length).replace(/^\s+/, "");
      const extend = (text) => (text.trim() && added ? text.trimEnd() + "\n" + added : text || added);
      const clean = body.value === shownAs(name);
      texts[name] = now;
      versions[name] = r.version;
      if (name in drafts) drafts[name] = extend(drafts[name]);
      if (name !== shown) return;
      body.value = clean ? shownAs(name) : extend(body.value);
      body.dataset.saved = shownAs(name);
    }

    const note = h("input", { type: "text", id: "act-note", maxlength: 500, disabled: off });
    const saveNote = h("button", { type: "button", class: "primary", disabled: off }, "Registrar descoberta");
    saveNote.addEventListener("click", async () => {
      saveNote.disabled = true; say("Gravando a descoberta…");
      const sent = note.value;
      const r = await request(base(), "discovery", { spec: id, text: sent });
      saveNote.disabled = off;
      /* Only from the version this page holds: one's own discovery never hides another person's. */
      const known = r.ok && (seen[r.section] || versions[r.section]) === r.previous;
      if (r.ok && versions[r.section] === r.previous) follow(r);
      if (known) seen[r.section] = r.version;
      if (r.ok && note.value === sent) note.value = ""; /* typed while the request ran: a new draft */
      say(r.ok ? "Descoberta registrada." : refusal(r));
    });

    const stage = spec.stage || "captured";
    const approve = APPROVABLE.includes(stage)
      ? h("button", { type: "button", class: "primary", disabled: off }, "Aprovar") : null;
    async function stamp() {
      approve.disabled = true; say("Aprovando…"); keep(true);
      current.replaceChildren();
      const r = await request(base(), "approve", { spec: id, title, versions: seen });
      approve.disabled = off;
      if (r.code === "sp-approve-changed") { showChanged(r); return; }
      keep(false);
      say(r.ok ? "Aprovada por você." : refusal(r));
    }
    if (approve) approve.addEventListener("click", stamp);

    /* Approving it is a button of its own, below the text: a repeated click on "Aprovar" is refused again. */
    function showChanged(r) {
      const agree = h("button", { type: "button", class: "ghost" }, "Aprovar o texto atual");
      agree.addEventListener("click", () => {
        for (const c of r.changed) seen[c.section] = c.version;
        title = r.title;
        return stamp();
      });
      const renamed = r.title !== title;
      current.replaceChildren(...(renamed ? [h("h4", {}, "Título atual"), h("pre", {}, r.title || "(sem título)")] : []),
        ...r.changed.flatMap((c) => [h("h4", {}, "Texto atual de " + c.section),
          h("pre", {}, c.current || "(a seção está vazia ou não existe mais)")]), agree);
      say("Recusado: a spec mudou depois que esta tela a leu (" +
        [...(renamed ? ["título"] : []), ...r.changed.map((c) => c.section)].join(", ") + "), e nada foi aprovado. O que você digitou e não gravou continua no campo. " +
        "Leia o texto atual, abaixo, e use “Aprovar o texto atual” se concordar com ele.");
    }

    return h("section", { class: "wr-act", "aria-label": "Ações da spec" },
      h("h3", {}, "Ações"),
      off ? h("p", { class: "wr-off", role: "alert" }, "Somente leitura: " + (cfg.readOnlyReason || "escrita desligada neste servidor")) : null,
      h("label", { for: "act-heading" }, "Seção"), heading,
      h("label", { for: "act-body" }, "Texto da seção"), body,
      h("div", { class: "wr-actions" }, saveSection),
      h("label", { for: "act-note" }, "Descoberta"), note,
      h("div", { class: "wr-actions" }, saveNote, approve),
      notice, current);
  }

  window.QUIViews = window.QUIViews || {};
  window.QUIViews.detailActions = actions;
})();
