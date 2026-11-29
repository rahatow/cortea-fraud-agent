/* Working papers UI. Reads one engagement file; review decisions stay in this browser until exported. */
(function () {
  "use strict";
  var C = window.CorteaCore;
  var ENG = null;
  var STATE = C.emptyState();
  var SRC = "";
  var main = document.getElementById("main");
  var NOTICE = null;
  var DRAFTS = null;   // {dataset, drafts: [...], documents: {id: {filename, tx_id, available}}} from serve.py
  var DS = null;       // data set name when the engagement comes from serve.py
  var ASSIST = null;   // {enabled, model} of the optional assistant, from serve.py; hidden when not enabled
  var ASSIST_RESULTS = {};  // in memory only: "<finding>|<kind>" -> answer
  var ASK_HISTORY = [];
  var NOTICE_CLOSED = false;

  var ROLE = {
    beneficiary: "Proposed beneficiary",
    executor: "Executor by role",
    approver: "Approver by role",
    lookalike: "Look-alike, cleared",
    subject: "Named on entries",
    unresolved: "Not resolved",
    suspect: "Candidate, not proven"
  };
  var STATUS_LABEL = { draft: "Draft", reviewed: "In review", approved: "Approved", overridden: "Overridden" };
  var ASSESS_LABEL = { explained: "Explained by records", supported: "Supported by documents", open: "Open" };
  var RESULT = { pass: ["✓", "Withstands"], fail: ["✗", "Exculpatory"], na: ["–", "Not yet testable"] };
  // The 12 schemes of the Cortea Docs page; used when the file carries no coverage table.
  var DOCS_SCHEMES = ["Supplier that belongs to an employee", "Invoice paid twice or into another account", "Expense claims above amount spent",
    "Supplier nobody can find", "Payroll for someone who is not there", "Purchases split to stay under a limit",
    "Prices that drift up for one supplier", "Sales booked in the wrong period", "Stock or assets that disappear",
    "Stock counted but not there", "Costs recorded as assets", "Sales that are not real sales"];
  function schemes() {
    if (ENG.schemes && ENG.schemes.length) return ENG.schemes;
    return DOCS_SCHEMES.map(function (n, i) {
      var ids = (ENG.findings || []).filter(function (f) { return Number(f.scheme_id) === i + 1; }).map(function (f) { return f.id; });
      return { id: i + 1, name: n, findings: ids, note: ids.length ? "" : "No finding in this file." };
    });
  }
  var KIND = { ledger: "Ledger", records: "Records", pbc: "PBC document" };

  // ------------------------------------------------------------ DOM helper (text nodes only)
  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }
  var money = C.fmtMoney;
  function dash(v) { return v === null || v === undefined || v === "" ? h("span", { class: "t3" }, "—") : v; }
  function fmtDate(t) {
    if (!t) return "—";
    var d = new Date(t);
    if (isNaN(d)) return t;
    var s = d.toISOString();
    return s.slice(0, 10) + " " + s.slice(11, 16) + " UTC";
  }
  function nowIso() { return new Date().toISOString().replace(/\.\d+Z$/, "Z"); }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }
  function statusTag(s) { return h("span", { class: "tag " + s }, STATUS_LABEL[s] || s); }
  function sev(level) { return level ? h("span", { class: "sev " + level }, cap(level)) : dash(null); }
  function result(c) {
    var n = typeof c === "string" ? C.normCheck({ name: "", result: c }) : C.normCheck(c);
    return h("span", { class: "res " + n.result }, h("span", { class: "sym", "aria-hidden": "true" }, n.sym), n.text);
  }
  function checkName(c) { return C.normCheck(c).name; }
  function moneyCell(f) {
    var m = C.moneyLink(f);
    if (m === "proven") return h("span", { class: "res pass" }, h("span", { class: "sym", "aria-hidden": "true" }, "✓"), "Linked by document");
    if (m === "not_shown") return h("span", { class: "t2" }, "Not shown");
    return dash(null);
  }
  function fLink(id) { return h("a", { href: "#/finding/" + encodeURIComponent(id), class: "mono nowrap" }, id); }
  function auditorName() { return document.getElementById("auditor").value.trim(); }

  // ------------------------------------------------------------ storage (per viewer, optional)
  function key() { return "cortea-ui:" + ((ENG && ENG.engagement && ENG.engagement.id) || "unknown"); }
  function loadState() {
    try {
      var raw = window.localStorage.getItem(key());
      var s = raw ? JSON.parse(raw) : null;
      STATE = s && s.reviews ? s : C.emptyState();
    } catch (e) { STATE = C.emptyState(); }
    try { var a = window.localStorage.getItem("cortea-ui:auditor"); if (a && !STATE.auditor) STATE.auditor = a; } catch (e) { /* storage blocked */ }
  }
  function saveState() {
    try {
      window.localStorage.setItem(key(), JSON.stringify(STATE));
      if (STATE.auditor) window.localStorage.setItem("cortea-ui:auditor", STATE.auditor);
      return true;
    } catch (e) {
      notice("Decisions cannot be stored in this browser.", "They will be lost when the page reloads. Export the package to keep them.", true);
      return false;
    }
  }

  // ------------------------------------------------------------ loading
  function notice(title, text, isError) { NOTICE = title ? { title: title, text: text, error: !!isError } : null; NOTICE_CLOSED = false; }
  function noticeEl() {
    if (!NOTICE || NOTICE_CLOSED) return null;
    return h("div", { class: "notice" + (NOTICE.error ? " error" : ""), role: NOTICE.error ? "alert" : "status" },
      h("b", null, NOTICE.title), h("span", null, NOTICE.text),
      NOTICE.error ? null : h("button", { class: "close", type: "button", "aria-label": "Dismiss", onclick: function () { NOTICE_CLOSED = true; route(); } }, "✕"));
  }
  function setEngagement(eng, src) {
    if (!eng || !Array.isArray(eng.findings)) {
      notice("This file cannot be opened.", "It has no findings list, so it is not an engagement file.", true); renderEmpty(); return;
    }
    ENG = eng; SRC = src;
    loadState();
    if (!STATE.drafts) STATE.drafts = {};
    var dm = /^engagement\/([a-z0-9_-]+)\.json$/.exec(src);
    DS = dm ? dm[1] : null;
    DRAFTS = null;
    var e = ENG.engagement || {};
    document.getElementById("eng-title").textContent = (e.company || "Unknown company") + "  ·  " + (e.period_from || "?") + " to " + (e.period_to || "?");
    document.getElementById("auditor").value = STATE.auditor || "";
    sourceSwitch();
    if (ENG.sample) notice("Sample engagement.", "Built from the Practice data set. Fields marked as sample restate the team's analysis notes; they are not output of the detection core.");
    else notice(null);
    ASSIST = null;
    if (DS) {
      fetch("assist/status", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) { ASSIST = j && j.enabled ? j : null; route(); }).catch(function () { ASSIST = null; });
      fetch("drafts/" + DS + ".json", { cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          DRAFTS = j && Array.isArray(j.drafts) ? j : null;
          if (DRAFTS && DRAFTS.drafts.length && !window.location.hash) window.location.hash = "#/approval";
          else route();
        }).catch(function () { route(); });
    } else route();
  }
  function renderEmpty() {
    clear(main);
    main.appendChild(h("div", { class: "page" }, noticeEl(), h("div", { class: "empty" }, h("b", null, "No engagement open"),
      "Choose an engagement file with Open file in the header. The file stays on this computer.")));
  }
  // Default: the core's engagement file (served by serve.py); the sample is the fallback.
  var CORE_SRC = "engagement/practice.json", SAMPLE_SRC = "sample/engagement.practice.json";
  function load() {
    var p = new URLSearchParams(window.location.search);
    var list = p.get("src") ? [p.get("src")] : [CORE_SRC, SAMPLE_SRC];
    var errors = [];
    (function next(i) {
      if (i >= list.length) {
        notice("The engagement file did not load.", errors.join("; ") + ". Use Open file in the header.", true);
        renderEmpty();
        return;
      }
      fetch(list[i], { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      }).then(function (j) { setEngagement(j, list[i]); }).catch(function (err) { errors.push(list[i] + ": " + err.message); next(i + 1); });
    })(0);
  }
  function sourceSwitch() {
    var other = SRC === SAMPLE_SRC ? [CORE_SRC, "Open core output"] : [SAMPLE_SRC, "Open sample engagement"];
    var foot = document.getElementById("src");
    clear(foot);
    foot.appendChild(document.createTextNode(SRC));
    if (SRC === CORE_SRC || SRC === SAMPLE_SRC) foot.appendChild(h("div", null, h("a", { href: "?src=" + encodeURIComponent(other[0]) }, other[1])));
  }
  document.getElementById("file").addEventListener("change", function (ev) {
    var f = ev.target.files && ev.target.files[0];
    if (!f) return;
    var rd = new FileReader();
    rd.onload = function () {
      try { setEngagement(JSON.parse(rd.result), f.name); }
      catch (e) { notice("This file cannot be opened.", f.name + ": " + e.message, true); renderEmpty(); }
    };
    rd.readAsText(f);
  });
  // Update in place: a re-render here would swallow a click on a decision button that caused the blur.
  function syncAuditor() {
    var who = auditorName();
    Array.prototype.forEach.call(document.querySelectorAll("[data-who]"), function (el) {
      el.textContent = who ? "Signed as " + who : "Enter your name in the header to record a decision.";
    });
  }
  document.getElementById("auditor").addEventListener("input", syncAuditor);
  document.getElementById("auditor").addEventListener("change", function (ev) {
    STATE.auditor = ev.target.value.trim(); saveState(); syncAuditor();
  });

  // ------------------------------------------------------------ router
  function route() {
    if (!ENG) return;
    var parts = (window.location.hash || "#/overview").replace(/^#\//, "").split("/");
    var tab = parts[0] || "overview";
    var navTab = tab === "finding" ? "findings" : tab === "print" ? "export" : tab;
    Array.prototype.forEach.call(document.querySelectorAll("#nav a"), function (a) {
      var on = a.getAttribute("data-tab") === navTab;
      a.className = on ? "on" : "";
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    var navAsk = document.getElementById("nav-ask");
    if (navAsk) navAsk.hidden = !(ASSIST && ASSIST.enabled);
    var counts = { approval: DRAFTS ? DRAFTS.drafts.length : "", findings: (ENG.findings || []).length, requests: (ENG.requests || []).length, screened: (ENG.leads || []).length };
    Array.prototype.forEach.call(document.querySelectorAll("[data-count]"), function (s) { s.textContent = counts[s.getAttribute("data-count")] || ""; });
    clear(main);
    var view = { ask: vAsk, about: vAbout, approval: vApproval, overview: vOverview, findings: vFindings, finding: vFinding, requests: vRequests, screened: vScreened,
      journal: vJournal, accuracy: vAccuracy, export: vExport, print: vPrint }[tab] || vOverview;
    main.appendChild(h("div", { class: "page" }, tab === "print" ? null : noticeEl(), view(decodeURIComponent(parts[1] || ""))));
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  function findById(id) { return (ENG.findings || []).filter(function (f) { return f.id === id; })[0]; }
  function linkedLine() {
    var fs = ENG.findings || [];
    var linked = fs.filter(function (f) { return C.moneyLink(f) === "proven"; }).length;
    var tested = fs.filter(function (f) { return C.moneyLink(f) !== null; }).length;
    if (!tested) return "";
    return plural(linked, "finding") + " " + (linked === 1 ? "has" : "have") + " a document that ties the money to a person or household; " +
      (tested - linked) + " " + (tested - linked === 1 ? "does" : "do") + " not, so no beneficiary is named there.";
  }
  // Requests of a finding: by the finding field, else by entry or by the entry a PBC extract came from.
  function requestsFor(f) {
    var txs = {};
    (f.entries || []).forEach(function (e) { txs[e] = 1; });
    (f.evidence || []).forEach(function (e) { if (e.kind === "pbc") { if (e.tx_id) txs[e.tx_id] = 1; if (/^GJ-/.test(e.loc || "")) txs[e.loc] = 1; } });
    return (ENG.requests || []).filter(function (r) { return r.finding ? r.finding === f.id : !!txs[r.tx_id]; });
  }
  // Which threshold severity.materiality_pct is measured against: performance when the file provides it.
  function matBase() {
    var mt = (ENG.engagement || {}).materiality;
    return mt && mt.performance !== undefined && mt.performance !== null ? "performance" : "overall";
  }
  function go(id) { window.location.hash = "#/finding/" + encodeURIComponent(id); }
  function table(caption, head, rows, opts) {
    opts = opts || {};
    return h("div", { class: "table-wrap" }, h("table", null,
      h("caption", { class: "sr" }, caption),
      h("thead", null, h("tr", null, head.map(function (c) {
        return h("th", { scope: "col", class: c.num ? "num" : null }, c.t !== undefined ? c.t : c);
      }))),
      h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: head.length, class: "t2" }, opts.empty || "No rows.")))));
  }
  function pageHead(crumbs, title, sub) {
    return [crumbs ? h("div", { class: "crumbs" }, crumbs) : null,
      h("div", { class: "page-head" }, h("div", null, h("h1", null, title), sub ? h("div", { class: "sub" }, sub) : null))];
  }
  function sectionHead(title, aside) { return h("div", { class: "section-head" }, h("h2", null, title), aside ? h("span", { class: "aside" }, aside) : null); }
  function dl(pairs) {
    return h("dl", { class: "facts" }, pairs.filter(Boolean).map(function (p) { return [h("dt", null, p[0]), h("dd", null, p[1])]; }));
  }
  function statusSummary() {
    var c = C.counts(ENG, STATE);
    var parts = [];
    ["draft", "reviewed", "approved", "overridden"].forEach(function (s) { if (c[s]) parts.push(c[s] + " " + STATUS_LABEL[s].toLowerCase()); });
    return parts.join(", ");
  }
  function sel(store, name, label, opts) {
    var s = h("select", { onchange: function (ev) { store[name] = ev.target.value; route(); } });
    opts.forEach(function (o) { var op = h("option", { value: o[0] }, o[1]); if (store[name] === String(o[0])) op.selected = true; s.appendChild(op); });
    return h("label", null, label, s);
  }

  // ------------------------------------------------------------ Ready for approval (submission drafts)
  var DRAFT_STATUS = { pending: "Awaiting decision", approved: "Approved", overridden: "Overridden" };
  function vApproval() {
    var head = pageHead(null, "Ready for approval",
      "One item per person, prepared only when a PBC document ties the money to that person or the household. This page sends nothing.");
    if (!DRAFTS) {
      return h("div", null, head, h("div", { class: "empty" }, h("b", null, "No submission drafts loaded"),
        DS ? "The server returned no drafts for this data set." : "Drafts are read from the core's output. Start the page with `python3 -m cortea_fraud_agent serve` and open the core's engagement file."));
    }
    var list = DRAFTS.drafts.filter(function (d) { return !d._error; });
    var broken = DRAFTS.drafts.filter(function (d) { return d._error; });
    var n = { pending: 0, approved: 0, overridden: 0 };
    list.forEach(function (d) { n[C.draftStatus(d, STATE)]++; });
    var wrap = h("div", null, head,
      h("p", { class: "summary-line" }, plural(list.length, "item") + ": " + n.pending + " awaiting a decision, " + n.approved + " approved, " + n.overridden + " overridden."),
      broken.length ? h("div", { class: "notice error", role: "alert" }, h("b", null, "Unreadable draft files."), h("span", null, broken.map(function (d) { return d._file + ": " + d._error; }).join("; "))) : null,
      list.length ? null : h("div", { class: "empty" }, h("b", null, "No item is ready"), "No PBC document ties money to a person yet. See the next requests on the findings."));
    list.forEach(function (d) { wrap.appendChild(draftBlock(d)); });
    return wrap;
  }
  function draftBlock(d) {
    var st = C.draftStatus(d, STATE);
    var rec = (STATE.drafts || {})[d._pid];
    var txs = C.txIds(d.transaction_ids);
    var fs = (ENG.findings || []).filter(function (f) { return f.beneficiary && f.beneficiary.pid === d._pid; });
    var amount = fs.reduce(function (a, f) { return a + (Number(f.amount) || 0); }, 0);
    var ok = C.guardOk(d);
    var tagCls = st === "approved" ? "approved" : st === "overridden" ? "overridden" : "reviewed";
    var msg = h("div");
    var comment = h("textarea", { "aria-label": "Comment for " + d.name, placeholder: "Comment. Required to override or reopen." });
    function act(action) {
      clear(msg);
      if (action === "approve" && !window.confirm("Approve the submission draft for " + d.name + "?\n\n" +
        txs.length + " entries, " + (d.document_ids || []).length + " documents. The page sends nothing; submission is a separate step.")) return;
      var res = C.applyDraftDecision(STATE, d, action, auditorName(), comment.value, nowIso());
      if (!res.ok) { msg.appendChild(h("div", { class: "err", role: "alert" }, res.error)); return; }
      STATE = res.state; saveState(); route();
    }
    var reasoning = String(d.reasoning || "");
    var docs = (d.document_ids || []).map(function (id) {
      var m = (DRAFTS.documents || {})[id] || {};
      return h("tr", null, h("td", null, dash(m.filename), h("span", { class: "sub mono" }, id)), h("td", { class: "mono nowrap" }, dash(m.tx_id)),
        h("td", { class: "num" }, m.available && DS ? h("a", { href: "documents/" + DS + "/" + encodeURIComponent(id), target: "_blank", rel: "noopener noreferrer" }, "Open") : h("span", { class: "t3" }, "Not in cache")));
    });
    return h("section", { class: "draft-item", id: "draft-" + d._pid },
      h("div", { class: "section-head" }, h("h2", null, d.name, " ", h("span", { class: "mono t2 small-inline" }, "emp " + (d.employee_id || "?"))),
        h("span", { class: "tag " + tagCls }, DRAFT_STATUS[st])),
      h("div", { class: "cols wide-side" },
        h("div", null,
          h("p", { class: "lead" }, d._benefit_link || "No money link recorded in the draft."),
          h("div", { class: "keyline" },
            d._scheme_id ? h("span", null, "Scheme " + d._scheme_id + ": " + (DOCS_SCHEMES[d._scheme_id - 1] || "")) : null,
            fs.length ? h("b", { class: "num" }, money(amount)) : null,
            h("span", null, plural(txs.length, "entry", "entries")),
            ok ? result({ name: "second_reviewer", result: "pass" }) : h("span", { class: "res fail" }, h("span", { class: "sym" }, "✗"), "Objections: " + (d._guard || "no result"))),
          h("h3", null, "Documents"),
          table("Documents cited for " + d.name, ["File", "Requested on", { t: "", num: true }], docs, { empty: "No document is cited." }),
          h("h3", null, "Reasoning as it will be submitted"),
          h("div", { class: "reasoning" }, reasoning),
          h("details", { class: "entries-details" }, h("summary", null, "Details: entries, findings, draft file"),
            dl([["Findings", fs.length ? fs.map(function (f, i) { return [i ? ", " : "", fLink(f.id)]; }) : dash(null)],
              ["Person", h("span", { class: "mono" }, d._pid)],
              ["Reasoning length", reasoning.length + " characters" + (reasoning.length < 50 || reasoning.length > 4000 ? ", outside the allowed 50 to 4,000" : "")],
              ["Draft file", h("span", { class: "mono" }, d._file || "")]]),
            h("div", { class: "entries" }, txs.map(function (t) { return h("span", { class: "ref static" }, t); })))),
        h("aside", null, h("div", { class: "panel decision" }, h("h3", null, "Decision"),
          h("div", null, h("div", { class: "status-row" }, h("span", { class: "tag " + tagCls }, DRAFT_STATUS[st])),
            h("div", { class: "who" }, rec ? "Last change by " + rec.by + ", " + fmtDate(rec.at) : "No decision recorded.")),
          h("div", { class: "no-print" }, comment,
            h("div", { class: "who", "data-who": "" }, auditorName() ? "Signed as " + auditorName() : "Enter your name in the header to record a decision."),
            h("div", { class: "btn-col" },
              st !== "approved" ? h("button", { class: "btn primary", type: "button", onclick: function () { act("approve"); } }, "Approve") : null,
              st !== "overridden" ? h("button", { class: "btn tertiary", type: "button", onclick: function () { act("override"); } }, "Override") : null,
              st !== "pending" ? h("button", { class: "btn ghost", type: "button", onclick: function () { act("reopen"); } }, "Reopen") : null),
            msg),
          rec && rec.history && rec.history.length ? h("ol", { class: "history" }, rec.history.slice().reverse().map(function (x) {
            return h("li", null, h("div", { class: "h-top" }, DRAFT_STATUS[x.from] + " → " + DRAFT_STATUS[x.to] + ", " + x.by), h("div", { class: "t3" }, fmtDate(x.at)), x.comment ? h("div", null, x.comment) : null);
          })) : null))));
  }

  // ------------------------------------------------------------ Optional assistant. Hidden unless the server reports it enabled.
  var ASSIST_LABEL = { pbc_letter: "Draft PBC letter", memo: "Draft memo", ask: "Answer" };
  function callAssist(payload) {
    return fetch("assist/" + DS, { method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Requested-With": "cortea-ui" }, body: JSON.stringify(payload) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ("HTTP " + r.status)); return j; }); });
  }
  function logAssist(kind, target, ans) {
    STATE.journal = (STATE.journal || []).concat([{ at: nowIso(), actor: "auditor", action: "assistant " + kind.replace("_", " "), target: target,
      detail: (ans.verified ? "facts verified" : "rejected: " + (ans.rejected || []).join("; ")) + " · " + (ans.model || "model not stated") }]);
    saveState();
  }
  function citeRef(ref) {
    var m = /^pbc:(doc-[0-9a-f]+)$/.exec(ref || "");
    if (m && DS) return h("a", { href: "documents/" + DS + "/" + m[1], target: "_blank", rel: "noopener noreferrer", class: "mono" }, ref);
    return h("span", { class: "mono" }, ref);
  }
  function answerBlock(a, title) {
    var ok = !!a.verified;
    var textEl = h("div", { class: "reasoning" }, a.text || "");
    var copyMsg = h("span", { class: "label" });
    return h("section", { class: "assist-answer" },
      sectionHead(title, a.model ? "Drafted by " + a.model : null),
      h("div", { class: "status-row" }, ok ? h("span", { class: "tag approved" }, "Facts verified")
        : h("span", { class: "tag eval-no" }, "Rejected")),
      ok ? null : h("ul", { class: "why rejected" }, (a.rejected && a.rejected.length ? a.rejected : ["No citation supports the answer."]).map(function (x) { return h("li", null, x); })),
      textEl,
      h("div", { class: "btn-row no-print" }, h("button", { class: "btn ghost sm", type: "button", onclick: function () {
        try { navigator.clipboard.writeText(a.text || "").then(function () { copyMsg.textContent = "Copied."; }); }
        catch (e) { copyMsg.textContent = "Copy is not available; select the text."; }
      } }, "Copy text"), copyMsg),
      h("h3", null, "Citations (" + (a.citations || []).length + ")"),
      table("Citations", ["Source", "Quote"], (a.citations || []).map(function (c) {
        return h("tr", null, h("td", { class: "nowrap" }, citeRef(c.ref)), h("td", null, h("pre", { class: "extract" }, c.quote || "")));
      }), { empty: "No citations." }),
      h("p", { class: "label" }, "Each citation was checked against the ledger, the records and the PBC cache. Drafts are suggestions; the auditor decides."));
  }
  function assistPanel(f, area) {
    var msg = h("div");
    function run(kind) {
      clear(msg); msg.appendChild(h("div", { class: "who" }, "Working…"));
      callAssist({ kind: kind, finding_id: f.id }).then(function (a) {
        ASSIST_RESULTS[f.id + "|" + kind] = a; logAssist(kind, f.id, a); route();
      }).catch(function (e) { clear(msg); msg.appendChild(h("div", { class: "err", role: "alert" }, e.message)); });
    }
    return h("div", { class: "panel" }, h("h3", null, "Assistant"),
      h("p", { class: "who" }, "Optional module" + (ASSIST.model ? " (" + ASSIST.model + ")" : "") + ". Drafts are checked against the sources."),
      h("div", { class: "btn-col" },
        h("button", { class: "btn tertiary", type: "button", onclick: function () { run("pbc_letter"); } }, "Draft PBC letter"),
        h("button", { class: "btn tertiary", type: "button", onclick: function () { run("memo"); } }, "Draft memo")),
      msg);
  }
  function vAsk() {
    var head = pageHead(null, "Ask the engagement", "Answers cite the ledger, the records or a PBC document. An answer without a verified source is shown as rejected.");
    if (!(ASSIST && ASSIST.enabled)) return h("div", null, head, h("div", { class: "empty" }, h("b", null, "The assistant is off"), "It is an optional module. The rest of the tool works without it."));
    var input = h("input", { type: "text", class: "ask-input", "aria-label": "Question", placeholder: "Ask about this engagement", maxlength: "500" });
    var msg = h("div");
    function ask(q) {
      q = (q || "").trim();
      if (!q) return;
      clear(msg); msg.appendChild(h("div", { class: "who" }, "Working…"));
      callAssist({ kind: "ask", question: q }).then(function (a) {
        ASK_HISTORY.unshift({ q: q, a: a }); logAssist("ask", q.slice(0, 80), a); route();
      }).catch(function (e) { clear(msg); msg.appendChild(h("div", { class: "err", role: "alert" }, e.message)); });
    }
    input.addEventListener("keydown", function (ev) { if (ev.key === "Enter") ask(input.value); });
    var names = (ENG.findings || []).filter(function (f) { return f.beneficiary; }).map(function (f) { return f.beneficiary.name; })
      .filter(function (n, i, arr) { return arr.indexOf(n) === i; }).slice(0, 3);
    return h("div", null, head,
      h("div", { class: "ask-row no-print" }, input, h("button", { class: "btn primary", type: "button", onclick: function () { ask(input.value); } }, "Ask")),
      names.length ? h("div", { class: "suggest no-print" }, h("span", { class: "label" }, "Examples: "),
        names.map(function (n) { var q = "Why is " + n + " named?"; return h("button", { class: "btn ghost sm", type: "button", onclick: function () { ask(q); } }, q); })) : null,
      msg,
      ASK_HISTORY.map(function (x) { return h("div", { class: "ask-item" }, h("p", { class: "lead" }, x.q), answerBlock(x.a, "Answer")); }));
  }

  // ------------------------------------------------------------ About
  function vAbout() {
    var rows = [
      ["Cortea", "PBC requests (File requests) for the documents behind a journal entry, and the findings API that receives approved findings.",
        "Used. Only the requested entry IDs and approved findings leave this computer."],
      ["Google Gemini", "Optional document reader for scans and photos. Uses the client's own API key.",
        "Off by default. When switched on, only the documents it reads are sent, under the client's key."],
      ["ClickHouse", "Optional engagement store for ledgers with millions of lines.",
        "Off by default. Runs in the client's own infrastructure."],
      ["Aikido", "Runtime protection of the review server and security scan of the repository.",
        "No ledger data. Security events only."]
    ];
    return h("div", null,
      pageHead(null, "About", "Journal-entry fraud-risk review for audit engagements."),
      h("p", { class: "lead" }, "The core runs offline, on this computer, without AI. AI and external services are optional modules that the client switches on."),
      h("section", null, sectionHead("Principles"),
        h("ul", { class: "why" },
          h("li", null, "AI supports. Auditors decide: nothing is submitted before an auditor approves it."),
          h("li", null, "A person is named only when a document ties the money to that person or the household."),
          h("li", null, "Every statement links to a ledger entry, a records file or a PBC document."))),
      h("section", null, sectionHead("Partner technologies"),
        table("Partner technologies", ["Technology", "Role in the product", "Data and default"], rows.map(function (r) {
          return h("tr", null, h("td", { class: "nowrap" }, h("b", null, r[0])), h("td", null, r[1]), h("td", { class: "t2" }, r[2]));
        }))),
      h("section", null, sectionHead("This copy"),
        dl([["Engagement file", h("span", { class: "mono" }, SRC)],
          ["Tool version", dash((ENG.engagement || {}).tool_version)],
          ["Generated", fmtDate((ENG.engagement || {}).generated_at)]])));
  }

  // ------------------------------------------------------------ Overview
  function vOverview() {
    var e = ENG.engagement || {}, m = ENG.metrics || {}, mat = e.materiality;
    var sent = (ENG.requests || []).filter(function (r) { return r.status !== "planned"; });
    var needs = (ENG.findings || []).filter(function (f) { var s = C.currentStatus(f, STATE); return s === "draft" || s === "reviewed"; })
      .sort(function (a, b) { return (Number(b.amount) || 0) - (Number(a.amount) || 0); });
    var left = h("div", null,
      DRAFTS && DRAFTS.drafts.length ? h("p", { class: "summary-line" }, h("a", { href: "#/approval" }, plural(DRAFTS.drafts.length, "item") + " ready for approval"),
        ": " + DRAFTS.drafts.filter(function (d) { return C.draftStatus(d, STATE) === "pending"; }).length + " awaiting a decision.") : null,
      h("p", { class: "summary-line" }, plural((ENG.findings || []).length, "finding"), ": ", statusSummary(), ". ",
        plural(sent.length, "PBC request"), " sent",
        m.units_spent !== undefined ? ", " + m.units_spent + (m.units_limit ? " of " + m.units_limit : "") + " units used" : "", ". ",
        (ENG.leads || []).length ? plural((ENG.leads || []).length, "further detector hit") + " screened and not escalated. " : "",
        linkedLine()),
      h("section", null, sectionHead("Awaiting a decision", plural(needs.length, "finding")),
        table("Findings awaiting a decision", ["ID", "Finding", { t: "Amount", num: true }, "Severity", "Status"], needs.map(function (f) {
          return h("tr", { class: "click", onclick: function () { go(f.id); } },
            h("td", null, fLink(f.id)), h("td", null, f.title, h("span", { class: "sub" }, "Scheme " + f.scheme_id + ": " + f.scheme)),
            h("td", { class: "num" }, money(f.amount)), h("td", null, sev(f.severity && f.severity.level)), h("td", null, statusTag(C.currentStatus(f, STATE))));
        }), { empty: "Every finding has a final decision." })),
      h("section", null, sectionHead("Coverage of the 12 schemes"),
        table("Coverage of the 12 schemes", [{ t: "No.", num: true }, "Scheme", "Findings", { t: "Amount", num: true }, "Result of testing"],
          schemes().map(function (s) {
            var fs = (s.findings || []).map(findById).filter(Boolean);
            var amt = fs.reduce(function (a, f) { return a + (Number(f.amount) || 0); }, 0);
            return h("tr", null, h("td", { class: "num" }, s.id), h("td", { class: "name-col" }, s.name),
              h("td", { class: "nowrap" }, fs.length ? fs.map(function (f, i) { return [i ? ", " : "", fLink(f.id)]; }) : dash(null)),
              h("td", { class: "num" }, fs.length ? money(amt) : ""),
              h("td", { class: "t2" }, fs.length ? plural(fs.length, "finding") + " raised" : (s.note || "No finding")));
          }), { empty: "This file has no scheme coverage." })));
    var side = h("aside", { class: "side" },
      h("div", { class: "panel" }, h("h3", null, "Engagement"), dl([
        ["Client", dash(e.company)],
        ["Engagement", h("span", { class: "mono" }, e.id || "—")],
        ["Period", (e.period_from || "?") + " to " + (e.period_to || "?")],
        ["Ledger lines", e.ledger_rows ? Number(e.ledger_rows).toLocaleString("en-GB") : dash(null)],
        ["Journal entries", e.entries ? Number(e.entries).toLocaleString("en-GB") : dash(null)],
        ["Generated", fmtDate(e.generated_at)],
        ["Tool version", dash(e.tool_version)]])),
      h("div", { class: "panel" }, h("h3", null, "Materiality (ISA 320)"), mat ? [dl([
        ["Overall", money(mat.overall)],
        mat.performance !== undefined && mat.performance !== null ? ["Performance", money(mat.performance)] : null,
        mat.trivial !== undefined && mat.trivial !== null ? ["Clearly trivial", money(mat.trivial)] : null,
        ["Benchmark", dash(mat.benchmark || (mat.pbt !== undefined ? mat.basis : null))],
        mat.pbt !== undefined ? ["Profit before tax", money(mat.pbt)] : null,
        mat.revenue !== undefined ? ["Revenue", money(mat.revenue)] : null]),
        h("p", { class: "label" }, "Severity percentages are shown against " + matBase() + " materiality."),
        mat.ref ? h("div", { class: "refs" }, refStatic(mat.ref)) : null] : h("p", { class: "t2" }, "Not provided in this file.")));
    return h("div", null, pageHead(null, e.company || "Engagement", "Journal-entry fraud-risk review"), h("div", { class: "cols" }, left, side));
  }

  // ------------------------------------------------------------ Findings
  var FILTER = { scheme: "", status: "", sev: "" };
  function vFindings() {
    var schemes = {};
    (ENG.findings || []).forEach(function (f) { schemes[f.scheme_id] = f.scheme; });
    var list = (ENG.findings || []).filter(function (f) {
      return (!FILTER.scheme || String(f.scheme_id) === FILTER.scheme) &&
        (!FILTER.status || C.currentStatus(f, STATE) === FILTER.status) &&
        (!FILTER.sev || (f.severity && f.severity.level) === FILTER.sev);
    });
    var hasAssess = (ENG.findings || []).some(function (f) { return f.assessment; });
    var rows = list.map(function (f) {
      var cc = C.checkCounts(f);
      var cnt = function (r) { return cc[r]; };
      var sv = f.severity || {};
      var b = f.beneficiary;
      var none = f.status === "overridden" || (f.assessment && f.assessment.state === "explained");
      return h("tr", { class: "click", onclick: function () { go(f.id); } },
        h("td", null, fLink(f.id)),
        h("td", null, f.title, h("span", { class: "sub" }, "Scheme " + f.scheme_id + ": " + f.scheme + " · " + plural((f.entries || []).length, "entry", "entries"))),
        h("td", { class: "num" }, money(f.amount), sv.materiality_pct !== null && sv.materiality_pct !== undefined ? h("span", { class: "sub" }, sv.materiality_pct + "% of " + matBase() + " materiality") : null),
        h("td", null, sev(sv.level)),
        h("td", null, b ? [b.name, b.emp ? h("span", { class: "sub mono" }, "emp " + b.emp) : null] : h("span", { class: "t2" }, none ? "None" : "Unknown")),
        h("td", null, moneyCell(f)),
        h("td", { class: "counts", title: cnt("pass") + " withstand, " + cnt("fail") + " exculpatory, " + cnt("na") + " not yet testable" },
          h("b", { class: "p" }, "✓ " + cnt("pass")), "   ", h("b", { class: "f" }, "✗ " + cnt("fail")), "   – " + cnt("na")),
        hasAssess ? h("td", null, f.assessment ? h("span", { class: "tag a-" + f.assessment.state }, ASSESS_LABEL[f.assessment.state] || f.assessment.state) : h("span", { class: "t3" }, "None requested")) : null,
        h("td", null, statusTag(C.currentStatus(f, STATE)),
          f.evaluation ? h("span", { class: "sub" }, "Evaluation: " + f.evaluation.result) : null));
    });
    return h("div", null,
      pageHead(null, "Findings", "A beneficiary is named only when a document ties the money to the person or their household. Every statement links to its source."),
      h("div", { class: "toolbar no-print" },
        sel(FILTER, "scheme", "Scheme", [["", "All schemes"]].concat(Object.keys(schemes).map(function (k) { return [k, k + ". " + schemes[k]]; }))),
        sel(FILTER, "status", "Status", [["", "All statuses"]].concat(C.STATUSES.map(function (s) { return [s, STATUS_LABEL[s]]; }))),
        sel(FILTER, "sev", "Severity", [["", "All severities"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]]),
        h("span", { class: "result" }, "Showing " + list.length + " of " + (ENG.findings || []).length)),
      table("Findings", ["ID", "Finding", { t: "Amount", num: true }, "Severity", "Beneficiary", "Money link", "Checks"].concat(hasAssess ? ["After documents"] : [], ["Status"]), rows,
        { empty: "No finding matches these filters. Clear a filter to see more." }),
      h("div", { class: "table-foot" }, "Checks: ✓ withstands the challenge, ✗ an exculpatory record was found, – needs a PBC document before it can be tested."));
  }

  // ------------------------------------------------------------ Finding
  function vFinding(id) {
    var f = findById(id);
    if (!f) return h("div", { class: "empty" }, h("b", null, "Finding " + id + " does not exist in this file."), h("a", { href: "#/findings" }, "Go to findings"));
    var evIndex = {};
    (f.evidence || []).forEach(function (e) { evIndex[e.ref] = true; });
    var sv = f.severity || {};
    var st = C.currentStatus(f, STATE);
    var mainCol = h("div", null);

    var asArea = h("div");
    if (ASSIST && ASSIST.enabled) {
      ["pbc_letter", "memo"].forEach(function (k) { var a = ASSIST_RESULTS[f.id + "|" + k]; if (a) asArea.appendChild(answerBlock(a, ASSIST_LABEL[k])); });
      mainCol.appendChild(asArea);
    }
    if (f.evaluation) {
      var ok = f.evaluation.result === "correct";
      mainCol.appendChild(h("div", { class: "assess" },
        h("div", null, h("span", { class: "tag " + (ok ? "approved" : "eval-no") }, ok ? "Evaluation: correct" : "Evaluation: incorrect"),
          " ", h("span", { class: "label" }, (f.evaluation.person || "") + ", " + fmtDate(f.evaluation.at) + ". Source: " + (f.evaluation.ref || "evaluation service") + ".")),
        h("p", null, f.evaluation.detail)));
    }
    if (f.assessment) {
      mainCol.appendChild(h("div", { class: "assess" },
        h("div", null, h("span", { class: "tag a-" + f.assessment.state }, ASSESS_LABEL[f.assessment.state] || f.assessment.state),
          " ", h("span", { class: "label" }, "Team assessment after " + (f.assessment.after || "documents") + ". Not a decision.")),
        h("p", null, f.assessment.text)));
    }

    // Who benefits
    var b = f.beneficiary;
    var benPeople = (f.people || []).filter(function (p) { return p.role_in_case === "beneficiary"; });
    var others = (f.people || []).filter(function (p) { return p.role_in_case !== "beneficiary"; });
    mainCol.appendChild(h("section", null, sectionHead("Who benefits"),
      b ? h("div", { class: "assess" },
        h("div", null, h("span", { class: "person-name" }, b.name), "  ", h("span", { class: "mono t2" }, b.pid + " · emp " + b.emp), h("span", { class: "t2" }, ", " + b.title)),
        h("div", { class: "label" }, b.proposed === false ? "Beneficiary" : "Proposed beneficiary. The auditor decides."),
        h("ul", { class: "why" }, (b.why || []).map(function (w) { return h("li", null, w); })),
        h("div", { class: "refs" }, (b.refs || []).map(function (r) { return refBtn(r, evIndex); })))
        : h("div", { class: "assess" }, h("p", null, h("b", null, st === "overridden" ? "None. " : "Unknown. "), f.beneficiary_note || "The ledger does not show who received the benefit.")),
      benPeople.length ? peopleTable(benPeople, evIndex, "Beneficiary involvement") : null));

    mainCol.appendChild(h("section", null, sectionHead("Why not the people next to it", plural(others.length, "person", "people")),
      others.length ? peopleTable(others, evIndex, "People next to the finding") : h("div", { class: "empty" }, "No other people are named on these entries."),
      h("div", { class: "table-foot" }, "O/E: observed ÷ expected appearances on the flagged entries, counted inside the person's work stratum (assigned supplier, approval tier, claimant). A value near 1.00 means the role explains the involvement.")));

    // PBC requests and next request
    var done = requestsFor(f).filter(function (r) { return r.status !== "planned"; });
    var nr = f.next_request;
    var nrSent = nr && done.some(function (r) { return r.tx_id === nr.tx_id; });
    mainCol.appendChild(h("section", null, sectionHead("PBC requests", done.length ? plural(done.length, "request") + ", " + plural(done.length, "unit") : "None sent"),
      done.length ? table("PBC requests for this finding", ["Entry", { t: "Wave", num: true }, "Reason", "What came back", { t: "Documents", num: true }], done.map(function (r) {
        return h("tr", null, h("td", { class: "mono nowrap" }, r.tx_id), h("td", { class: "num" }, dash(waveOf(r))), h("td", null, r.reason), h("td", null, dash(r.outcome)), h("td", { class: "num" }, (r.documents || []).length));
      })) : null,
      h("h3", null, "Next request"),
      nr && !nrSent ? h("div", null,
        h("p", null, h("span", { class: "mono" }, nr.tx_id), ". ", nr.why),
        dl([["Expected", dash(nr.expected)],
          ["Probability", nr.p_success === null || nr.p_success === undefined ? h("span", { class: "t2" }, nr.p_note || "Not calibrated") : Math.round(nr.p_success * 100) + "%"],
          nr.alternatives && nr.alternatives.length ? ["Alternatives", h("span", { class: "mono" }, nr.alternatives.join(", "))] : null,
          nr.random_sampling_ids ? ["Random sampling", "About " + Number(nr.random_sampling_ids).toLocaleString("en-GB") + " entries per hit on this case (ISA 530). This request: 1 entry."] : null]))
        : h("p", { class: "t2" }, st === "overridden" ? "None. The finding is closed." : nrSent ? "The proposed request was sent. No further request is proposed." : "None proposed.")));

    // Evidence
    var evs = f.evidence || [];
    var KPL = { pbc: ["PBC document", "PBC documents"], records: ["records extract", "records extracts"], ledger: ["ledger entry", "ledger entries"] };
    var kinds = ["pbc", "records", "ledger"].map(function (k) { var n = evs.filter(function (e) { return e.kind === k; }).length; return n ? plural(n, KPL[k][0], KPL[k][1]) : null; }).filter(Boolean).join(", ");
    mainCol.appendChild(h("section", { id: "evidence" }, sectionHead("Evidence", kinds),
      table("Evidence", ["Source and purpose", "Extract"], evs.map(function (e) {
        return h("tr", { "data-ref": e.ref, class: "ev-row" },
          h("td", { class: "src-col" }, h("b", null, KIND[e.kind] || e.kind), h("span", { class: "sub mono brk" }, e.ref.replace(/^(pbc|ledger|records):/, "")),
            e.document ? h("span", { class: "sub brk" }, e.document) : null,
            docHref(e.ref) ? h("a", { class: "sub", href: docHref(e.ref), target: "_blank", rel: "noopener noreferrer" }, "Open document") : null,
            h("span", { class: "sub purpose" }, e.why || ""), e.tx_id ? h("span", { class: "sub" }, "Requested on " + e.tx_id) : null),
          h("td", { class: "wide" }, h("pre", { class: "extract" + (e.negative ? " absence" : "") }, e.quote || ""), h("div", { class: "loc" }, e.loc || ""),
            e.read === "manual" ? h("div", { class: "manual-note" }, "Quoted from the rendered PDF page. The file has no extractable text layer.") : null));
      }), { empty: "No evidence is attached." })));

    // Checks
    mainCol.appendChild(h("section", null, sectionHead("Second reviewer", "Each check tries to explain the finding away"),
      table("Second reviewer checks", ["Challenge", "Result", "Detail and source"], (f.checks || []).map(function (c) {
        return h("tr", null, h("td", { class: "name-col" }, checkName(c)), h("td", null, result(c)),
          h("td", { class: "wide" }, c.detail, c.ref ? h("div", { class: "refs" }, refBtn(c.ref, evIndex)) : null));
      }), { empty: "No checks have run." })));

    // Entries
    var entries = f.entries || [];
    mainCol.appendChild(h("section", null, sectionHead("Journal entries", plural(entries.length, "entry", "entries")),
      f.breakdown ? table("Breakdown", ["Part", { t: "Entries", num: true }, { t: "Amount", num: true }], f.breakdown.map(function (x) {
        return h("tr", null, h("td", null, x.label), h("td", { class: "num" }, x.entries), h("td", { class: "num" }, money(x.amount)));
      })) : null,
      h("h3", null, "Entry numbers"),
      h("div", { class: "entries" }, entries.map(function (e) { return evIndex["ledger:" + e] ? refBtn("ledger:" + e, evIndex, e) : h("span", { class: "ref static" }, e); })),
      h("div", { class: "table-foot" }, "Linked numbers are quoted under Evidence.")));

    var side = h("aside", { class: "side" },
      decisionPanel(f, st),
      ASSIST && ASSIST.enabled ? assistPanel(f, asArea) : null,
      h("div", { class: "panel" }, h("h3", null, "Facts"), dl([
        ["Amount", h("span", { class: "num" }, money(f.amount))],
        ["Severity", sev(sv.level)],
        sv.materiality_pct !== null && sv.materiality_pct !== undefined ? ["Materiality", sv.materiality_pct + "% of " + matBase()] : null,
        sv.profit_impact !== null && sv.profit_impact !== undefined ? ["Profit impact", h("span", { class: "num" }, money(sv.profit_impact))] : null,
        ["Entries", String(entries.length)],
        ["Scheme", f.scheme_id + ". " + f.scheme],
        f.evaluation ? ["Evaluation", cap(f.evaluation.result)] : null,
        f.related && f.related.length ? ["Related", f.related.map(function (r, i) { return [i ? ", " : "", fLink(r)]; })] : null,
        f.sample ? ["Data", "Sample"] : null])));

    return h("div", null,
      pageHead(h("span", null, h("a", { href: "#/findings" }, "Findings"), " / ", f.id), f.title,
        h("div", { class: "keyline" }, h("span", { class: "mono" }, f.id), h("span", null, "Scheme " + f.scheme_id + ": " + f.scheme),
          h("b", { class: "num" }, money(f.amount)), sev(sv.level), statusTag(st))),
      h("div", { class: "cols wide-side" }, mainCol, side));
  }

  function peopleTable(list, evIndex, caption) {
    return table(caption, ["Person", "Role in the case", { t: "O/E", num: true }, "Reason and sources"], list.map(function (p) {
      var o = C.normOe(p.oe), lab = C.oeLabel(p);
      return h("tr", null,
        h("td", null, h("span", { class: "person-name" }, p.name), h("span", { class: "sub mono" }, p.pid + (p.emp ? " · emp " + p.emp : "")), h("span", { class: "sub" }, p.title)),
        h("td", null, ROLE[p.role_in_case] || p.role_in_case),
        h("td", { class: "num" }, o && o.ratio !== null && o.ratio !== undefined ? Number(o.ratio).toFixed(2) : dash(null),
          o ? h("span", { class: "sub" }, (o.o !== null && o.o !== undefined ? "O " + o.o + (o.e !== null && o.e !== undefined ? ", E " + o.e : "") + ", " : "") + (o.stratum || "")) : null,
          lab === "explained by work" ? h("span", { class: "ok-role" }, "Explained by role") : lab ? h("span", { class: "flag-role" }, "Above role pattern") : null),
        h("td", { class: "wide" }, p.why_not || "", p.note ? h("span", { class: "sub" }, p.note) : null,
          h("div", { class: "refs" }, (p.refs || []).map(function (r) { return refBtn(r, evIndex); }), o && o.source ? refStatic(o.source) : null)));
    }));
  }

  function refStatic(ref) { return ref ? h("span", { class: "ref static", title: "Source: " + ref }, ref) : null; }
  function docHref(ref) {
    var m = /^pbc:(doc-[0-9a-f]{8,40})$/.exec(ref || "");
    return m && DS ? "documents/" + DS + "/" + m[1] : null;
  }
  function refBtn(ref, evIndex, label) {
    if (!ref) return null;
    var href = docHref(ref);
    if (href) return h("a", { class: "ref", href: href, target: "_blank", rel: "noopener noreferrer", title: "Open the PBC document",
      onclick: function () { if (evIndex[ref]) jumpToEvidence(ref); } }, label || ref);
    if (!evIndex[ref]) return refStatic(ref);
    return h("button", { class: "ref", type: "button", title: "Show the extract", onclick: function () { jumpToEvidence(ref); } }, label || ref);
  }
  function jumpToEvidence(ref) {
    var rows = document.querySelectorAll("tr.ev-row");
    Array.prototype.forEach.call(rows, function (x) { x.classList.remove("hl"); });
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].getAttribute("data-ref") === ref) {
        rows[i].classList.add("hl");
        rows[i].scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
    }
  }

  // ------------------------------------------------------------ Decision panel
  function decisionPanel(f, st) {
    var rv = STATE.reviews[f.id] || (f.review && f.review.by ? f.review : null);
    var hist = (rv && rv.history) || [];
    var msg = h("div");
    var comment = h("textarea", { "aria-label": "Comment", placeholder: "Comment. Required to override or reopen." });
    function act(action) {
      clear(msg);
      if (action === "approve") {
        var weak = (f.checks || []).filter(function (c) { return c.result !== "pass"; });
        if (weak.length && !window.confirm("Approve " + f.id + " with these checks open or exculpatory?\n\n" +
          weak.map(function (c) { return "• " + c.name + ": " + c.detail; }).join("\n"))) return;
      }
      var res = C.applyReview(STATE, f, action, auditorName(), comment.value, nowIso());
      if (!res.ok) { msg.appendChild(h("div", { class: "err", role: "alert" }, res.error)); return; }
      STATE = res.state; saveState(); route();
    }
    var primary = st === "draft" ? ["review", "Mark as reviewed"] : st === "reviewed" ? ["approve", "Approve"] : null;
    var who = auditorName();
    return h("div", { class: "panel decision" }, h("h3", null, "Decision"),
      h("div", null, h("div", { class: "status-row" }, statusTag(st)), h("div", { class: "who" }, rv ? "Last change by " + rv.by + ", " + fmtDate(rv.at) : "No decision recorded.")),
      h("div", { class: "no-print" },
        comment,
        h("div", { class: "who", "data-who": "" }, who ? "Signed as " + who : "Enter your name in the header to record a decision."),
        h("div", { class: "btn-col" },
          primary ? h("button", { class: "btn primary", type: "button", onclick: function () { act(primary[0]); } }, primary[1]) : null,
          st !== "overridden" ? h("button", { class: "btn tertiary", type: "button", onclick: function () { act("override"); } }, "Override") : null,
          st !== "draft" ? h("button", { class: "btn ghost", type: "button", onclick: function () { act("reopen"); } }, "Reopen as draft") : null),
        msg),
      hist.length ? h("ol", { class: "history", "aria-label": "Decision history" }, hist.slice().reverse().map(function (x) {
        return h("li", null, h("div", { class: "h-top" }, (STATUS_LABEL[x.from] || x.from) + " → " + (STATUS_LABEL[x.to] || x.to) + ", " + x.by),
          h("div", { class: "t3" }, fmtDate(x.at)), x.comment ? h("div", null, x.comment) : null,
          (x.warnings || []).map(function (w) { return h("div", { class: "warn" }, "⚑ " + w); }));
      })) : null);
  }

  // ------------------------------------------------------------ PBC requests
  function waveOf(r) {
    if (r.wave !== undefined && r.wave !== null) return r.wave;
    var m = /^Wave (\d+)/i.exec(r.reason || "");
    return m ? Number(m[1]) : null;
  }
  function vRequests() {
    var rq = ENG.requests || [];
    var m = ENG.metrics || {};
    var sent = rq.filter(function (r) { return r.status !== "planned"; });
    var planned = rq.filter(function (r) { return r.status === "planned"; });
    var docs = sent.reduce(function (a, r) { return a + (r.documents || []).length; }, 0);
    function rows(list) {
      return list.map(function (r) {
        return h("tr", null, h("td", { class: "mono nowrap" }, r.tx_id), h("td", null, r.finding ? fLink(r.finding) : dash(null)), h("td", { class: "num" }, dash(waveOf(r))),
          h("td", null, r.reason, r.expected ? h("span", { class: "sub" }, "Expected: " + r.expected) : null),
          h("td", null, dash(r.outcome)),
          h("td", null, (r.documents || []).length ? h("details", null, h("summary", null, plural(r.documents.length, "document")),
            h("ul", { class: "doclist" }, r.documents.map(function (d, i) { var n = (r.document_names || [])[i]; return h("li", null, n || d, n ? h("span", { class: "mono t3" }, "  " + d) : null); })))
            : dash(null)),
          h("td", { class: "num" }, r.units_spent !== undefined ? String(r.units_spent) : dash(r.units)),
          h("td", null, h("span", { class: "tag " + r.status }, cap(String(r.status).replace("_", " "))), r.at ? h("span", { class: "sub" }, fmtDate(r.at)) : null));
      });
    }
    var head = ["Entry", "Finding", { t: "Wave", num: true }, "Reason", "What came back", "Documents", { t: "Units", num: true }, "Status"];
    return h("div", null,
      pageHead(null, "PBC requests", "Documents requested from the client by journal entry. Each requested entry costs 1 unit, including repeats."),
      h("p", { class: "summary-line" }, plural(sent.length, "request"), " sent, ", plural(docs, "document"), " received, ",
        (m.units_spent !== undefined ? m.units_spent : "?") + (m.units_limit ? " of " + m.units_limit : "") + " units used. ", plural(planned.length, "request"), " proposed."),
      h("section", null, sectionHead("Sent"), table("Sent requests", head, rows(sent), { empty: "No request has been sent." })),
      h("section", null, sectionHead("Proposed"), table("Proposed requests", head, rows(planned), { empty: "No request is proposed." })));
  }

  // ------------------------------------------------------------ Screened items
  var SFILTER = { disp: "" };
  function vScreened() {
    var all = ENG.leads || [];
    var leads = all.filter(function (l) { return !SFILTER.disp || l.disposition === SFILTER.disp; });
    return h("div", null,
      pageHead(null, "Screened items", "Detector hits that did not become findings, each with the reason."),
      h("div", { class: "toolbar no-print" }, sel(SFILTER, "disp", "Disposition", [["", "All"], ["explained", "Explained"], ["not escalated", "Not escalated"]]),
        h("span", { class: "result" }, "Showing " + leads.length + " of " + all.length)),
      table("Screened items", ["Hit", "Detector", "Case", { t: "Amount", num: true }, "What the detector saw", "Disposition", "Source"], leads.map(function (l) {
        return h("tr", null, h("td", { class: "mono" }, l.id), h("td", null, cap(l.detector.replace(/_/g, " "))), h("td", null, l.case),
          h("td", { class: "num" }, money(l.amount)), h("td", null, l.text),
          h("td", null, l.disposition === "explained" ? "Explained" : "Not escalated", h("span", { class: "sub" }, l.why)),
          h("td", null, refStatic(l.ref)));
      }), { empty: "No screened items in this file." }));
  }

  // ------------------------------------------------------------ Journal
  var JFILTER = { actor: "" };
  function vJournal() {
    var all = (ENG.journal || []).map(function (j) { return { j: j, local: false }; })
      .concat((STATE.journal || []).map(function (j) { return { j: j, local: true }; }));
    all.sort(function (a, b) { return (Date.parse(a.j.at) || 0) - (Date.parse(b.j.at) || 0); });
    var list = all.filter(function (x) { return !JFILTER.actor || x.j.actor === JFILTER.actor; });
    return h("div", null,
      pageHead(null, "Journal", "System steps and auditor decisions in time order."),
      h("div", { class: "toolbar no-print" }, sel(JFILTER, "actor", "Actor", [["", "All"], ["system", "System"], ["auditor", "Auditor"]]),
        h("span", { class: "result" }, "Showing " + list.length + " of " + all.length)),
      table("Journal", ["Time", "Actor", "Action", "Target", "Detail"], list.map(function (x) {
        var j = x.j;
        return h("tr", null, h("td", { class: "nowrap" }, fmtDate(j.at)), h("td", null, j.actor === "auditor" ? "Auditor" : "System"),
          h("td", null, cap(j.action)),
          h("td", null, /^F-/.test(j.target || "") ? fLink(j.target) : h("span", { class: "mono" }, j.target || "")),
          h("td", null, j.detail || "", x.local ? h("span", { class: "sub" }, "Recorded in this browser") : null));
      }), { empty: "The journal is empty." }));
  }

  // ------------------------------------------------------------ Accuracy
  function vAccuracy() {
    var m = ENG.metrics || {};
    var sent = (ENG.requests || []).filter(function (r) { return r.status !== "planned"; });
    var fs = ENG.findings || [];
    var byState = function (s) { return fs.filter(function (f) { return f.assessment && f.assessment.state === s; }).length; };
    function isEmpty(d) { return !d || (typeof d === "object" && !Array.isArray(d) && !Object.keys(d).length) || (Array.isArray(d) && !d.length); }
    function block(title, data, why, next) {
      return h("section", null, sectionHead(title), !isEmpty(data) ? metricsBlock(title, data)
        : h("div", { class: "empty" }, h("b", null, "No results yet"), why + " " + next));
    }
    return h("div", null,
      pageHead(null, "Accuracy", "How well the method performs, reported as counted."),
      block("Synthetic regression suite", m.synthetic, "Generated companies with a known answer measure recall by scheme and false findings on traps, look-alikes and corrected errors.", "Results appear when the regression run is complete."),
      block("External evaluation: Practice", m.practice, "The evaluation service reports whether each submitted finding names the right person and how many entries match.", "Results appear after the first approved findings are submitted."),
      h("section", null, sectionHead("Use of PBC requests in this engagement"),
        table("Use of PBC requests", ["Measure", { t: "Value", num: true }], [
          ["Requests sent", sent.length],
          ["Units used", m.units_spent !== undefined ? m.units_spent + (m.units_limit ? " of " + m.units_limit : "") : "—"],
          ["Documents received", sent.reduce(function (a, r) { return a + (r.documents || []).length; }, 0)],
          ["Findings with a document that ties the money to a person", fs.filter(function (f) { return C.moneyLink(f) === "proven"; }).length],
          ["Findings without such a document", fs.filter(function (f) { return C.moneyLink(f) === "not_shown"; }).length]
        ].concat(fs.some(function (f) { return f.assessment; }) ? [
          ["Findings supported by documents", byState("supported")],
          ["Findings explained by records", byState("explained")],
          ["Findings still open after documents", byState("open")]] : []).map(function (r) { return h("tr", null, h("td", null, r[0]), h("td", { class: "num" }, String(r[1]))); }))));
  }
  function metricsBlock(caption, data) {
    if (!data || typeof data !== "object" || Array.isArray(data) || !data.by_scheme) return genericTable(caption, data);
    var top = {};
    Object.keys(data).forEach(function (k) {
      var v = data[k];
      if (v && typeof v === "object") return;   // nested parts get their own compact tables below
      top[k] = k === "recall" && typeof v === "number" ? (100 * v).toFixed(2) + "%" : v;
    });
    var bs = data.by_scheme, ids = Object.keys(bs).sort(function (a, b) { return Number(a) - Number(b); });
    function pct(a, b) { return b ? (100 * a / b).toFixed(1) + "%" : "—"; }
    var splits = data.splits && typeof data.splits === "object" ? data.splits : null;
    var SPLIT_COLS = [["companies", "Companies"], ["culprits", "Culprits"], ["found", "Found"], ["recall", "Recall"], ["drafts", "Drafts"],
      ["drafts_correct", "Correct drafts"], ["false_drafts", "False drafts"], ["guard_passed", "Passed review"], ["traps_leaked", "Traps leaked"]];
    var SPLIT_NAME = { practice_200: "Practice size", final_scale_5: "Final size (about 1 million lines)" };
    return h("div", null, genericTable(caption, top),
      splits ? h("h3", null, "By company size") : null,
      splits ? table(caption + " by company size", [{ t: "Set" }].concat(SPLIT_COLS.map(function (c) { return { t: c[1], num: true }; })),
        Object.keys(splits).map(function (k) {
          var r = splits[k] || {};
          return h("tr", null, h("td", null, SPLIT_NAME[k] || humanKey(k)), SPLIT_COLS.map(function (c) {
            var v = r[c[0]];
            return h("td", { class: "num" }, v === undefined ? "—" : c[0] === "recall" ? (100 * v).toFixed(1) + "%" : String(v));
          }));
        })) : null,
      h("h3", null, "By scheme"),
      table(caption + " by scheme", [{ t: "No.", num: true }, "Scheme", { t: "Culprits", num: true }, { t: "Found", num: true }, { t: "Recall", num: true },
        { t: "Drafts", num: true }, { t: "Correct drafts", num: true }, { t: "False drafts", num: true }, { t: "Traps leaked", num: true }],
        ids.map(function (id) {
          var r = bs[id] || {};
          var n = function (k) { return h("td", { class: "num" }, r[k] === undefined ? "—" : String(r[k])); };
          return h("tr", null, h("td", { class: "num" }, id), h("td", null, r.name || DOCS_SCHEMES[Number(id) - 1] || ""), n("culprits"), n("found"),
            h("td", { class: "num" }, pct(r.found || 0, r.culprits || 0)), n("drafts"), n("drafts_correct"), n("false_drafts"), n("traps_leaked"));
        })),
      h("p", { class: "label" }, "Drafts: submission drafts prepared because a document tied the money to a person. A scheme can be found without a draft."));
  }
  function genericTable(caption, data) {
    if (Array.isArray(data)) {
      if (!data.length) return h("div", { class: "empty" }, "Empty.");
      var cols = Object.keys(data[0]);
      return table(caption, cols, data.map(function (r) { return h("tr", null, cols.map(function (c) { return h("td", null, fmtCell(r[c])); })); }));
    }
    if (data && typeof data === "object") {
      return table(caption, ["Measure", "Value"], Object.keys(data).map(function (k) {
        var v = data[k];
        return h("tr", null, h("td", null, humanKey(k)), h("td", { class: typeof v === "number" || /^-?[\d.,]+%?$/.test(String(v)) ? "num" : null }, v && typeof v === "object" ? genericTable(k, v) : fmtCell(v)));
      }));
    }
    return h("div", null, String(data));
  }
  var KEY_LABEL = { correct: "Correct", wrong: "Incorrect", culprits: "Culprits in the data set", units: "Units used",
    companies: "Companies", practice_companies: "Companies at Practice size", final_scale_companies: "Companies at Final size",
    found: "Culprits found", recall: "Recall", drafts: "Submission drafts", drafts_correct: "Correct drafts", false_drafts: "False drafts",
    guard_passed: "Passed the second reviewer", guard_false_passed: "False drafts passed by the second reviewer", traps_leaked: "Traps named as beneficiary" };
  function humanKey(k) { return KEY_LABEL[k] || cap(String(k).replace(/_/g, " ")); }
  function fmtCell(v) { return v === null || v === undefined ? dash(null) : typeof v === "object" ? JSON.stringify(v) : String(v); }

  // ------------------------------------------------------------ Export
  function download(name, text, type) {
    var blob = new Blob([text], { type: type });
    var url = URL.createObjectURL(blob);
    var a = h("a", { href: url, download: name });
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function baseName() { return ((ENG.engagement && ENG.engagement.id) || "engagement") + "-" + new Date().toISOString().slice(0, 10); }
  function vExport() {
    function row(title, text, btn) { return h("tr", null, h("td", null, h("b", null, title), h("span", { class: "sub" }, text)), h("td", { class: "num" }, btn)); }
    return h("div", null,
      pageHead(null, "Export", "Working-paper package with findings, evidence references, checks and the decisions recorded in this browser."),
      h("p", { class: "summary-line" }, "Current status: ", statusSummary(), ". Only approved findings may be submitted outside this tool."),
      table("Export files", ["File", { t: "Action", num: true }], [
        row("Engagement package (JSON)", "Complete engagement with decisions and journal. Opens again in this tool.",
          h("button", { class: "btn primary sm", type: "button", onclick: function () { var pkg = C.mergeState(ENG, STATE, nowIso()); if (DRAFTS) pkg.submission_decisions = C.draftDecisions(DRAFTS.drafts, STATE, pkg.exported_at).decisions; download(baseName() + ".engagement.json", JSON.stringify(pkg, null, 1), "application/json"); } }, "Download JSON")),
        row("Findings (CSV)", "One row per finding for spreadsheets. UTF-8 with byte order mark.",
          h("button", { class: "btn tertiary sm", type: "button", onclick: function () { download(baseName() + ".findings.csv", "﻿" + C.findingsCSV(C.mergeState(ENG, STATE)), "text/csv;charset=utf-8"); } }, "Download CSV")),
        row("Working papers (print or PDF)", "Sign-off block, each finding on its own page, journal at the end.",
          h("a", { class: "btn tertiary sm", href: "#/print" }, "Open print view")),
        DRAFTS ? row("Submission decisions (JSON)", "Which submission drafts an auditor approved or overrode, with name and time. Input for the separate submission step.",
          h("button", { class: "btn tertiary sm", type: "button", onclick: function () { download(baseName() + ".submission-decisions.json", JSON.stringify(C.draftDecisions(DRAFTS.drafts, STATE, nowIso()), null, 1), "application/json"); } }, "Download")) : null,
        row("Decisions only (JSON)", "The decisions recorded in this browser, without the engagement data.",
          h("button", { class: "btn ghost sm", type: "button", onclick: function () { download(baseName() + ".decisions.json", JSON.stringify(STATE, null, 1), "application/json"); } }, "Download"))
      ]),
      h("section", null, sectionHead("Local decisions"),
        h("p", { class: "t2" }, "Removes the decisions stored in this browser for this engagement. Decisions in the file itself stay. Export first to keep them."),
        h("button", { class: "btn danger-ghost", type: "button", onclick: function () {
          if (!window.confirm("Remove the decisions stored in this browser for this engagement?")) return;
          STATE = C.emptyState(); STATE.auditor = auditorName(); saveState(); route();
        } }, "Remove local decisions")));
  }

  // ------------------------------------------------------------ Print view
  function vPrint() {
    var M = C.mergeState(ENG, STATE, nowIso());
    var e = M.engagement || {};
    var who = auditorName();
    function sign() {
      return h("table", { class: "wp-sign" }, h("tbody", null,
        h("tr", null, h("th", { scope: "row" }, "Client"), h("td", null, e.company || ""), h("th", { scope: "row" }, "Period"), h("td", null, (e.period_from || "?") + " to " + (e.period_to || "?"))),
        h("tr", null, h("th", { scope: "row" }, "Engagement"), h("td", { class: "mono" }, e.id || ""), h("th", { scope: "row" }, "Overall materiality"), h("td", null, e.materiality ? money(e.materiality.overall) : "")),
        h("tr", null, h("th", { scope: "row" }, "Prepared by"), h("td", null, who), h("th", { scope: "row" }, "Date"), h("td", null, fmtDate(M.exported_at))),
        h("tr", null, h("th", { scope: "row" }, "Reviewed by"), h("td", null, ""), h("th", { scope: "row" }, "Date"), h("td", null, ""))));
    }
    var wrap = h("div", null,
      h("div", { class: "btn-row no-print" }, h("a", { class: "btn ghost", href: "#/export" }, "Back to export"),
        h("button", { class: "btn primary", type: "button", onclick: function () { window.print(); } }, "Print or save as PDF")),
      h("h1", null, "Journal-entry fraud-risk review: working papers"), sign(),
      M.sample ? h("p", { class: "t2" }, "Sample engagement built from the Practice data set.") : null,
      sectionHead("Findings"),
      table("Findings", ["ID", "Finding", { t: "Amount", num: true }, "Beneficiary", "Status", "Decision by"], M.findings.map(function (f) {
        return h("tr", null, h("td", { class: "mono" }, f.id), h("td", null, f.title, h("span", { class: "sub" }, "Scheme " + f.scheme_id + ": " + f.scheme)),
          h("td", { class: "num" }, money(f.amount)), h("td", null, f.beneficiary ? f.beneficiary.name + " (emp " + f.beneficiary.emp + ")" : (f.status === "overridden" ? "None" : "Unknown")),
          h("td", null, STATUS_LABEL[f.status] || f.status), h("td", null, f.review ? f.review.by : "—"));
      })));
    M.findings.forEach(function (f) {
      wrap.appendChild(h("div", { class: "wp-finding" },
        h("h2", null, f.id + ". " + f.title), sign(),
        dl([["Scheme", f.scheme_id + ". " + f.scheme], ["Amount", money(f.amount)], ["Severity", cap((f.severity && f.severity.level) || "—")],
          ["Status", STATUS_LABEL[f.status] || f.status],
          ["Beneficiary", f.beneficiary ? f.beneficiary.name + ", " + f.beneficiary.pid + ", emp " + f.beneficiary.emp : (f.beneficiary_note || "Unknown")],
          f.assessment ? ["Assessment", (ASSESS_LABEL[f.assessment.state] || f.assessment.state) + ". " + f.assessment.text] : null,
          ["Entries", h("span", { class: "mono" }, (f.entries || []).join(", "))]]),
        f.beneficiary ? h("ul", { class: "why" }, (f.beneficiary.why || []).map(function (w) { return h("li", null, w); })) : null,
        h("h3", null, "People next to the finding"),
        table("People", ["Person", "Role", { t: "O/E", num: true }, "Reason"], (f.people || []).map(function (p) {
          return h("tr", null, h("td", null, p.name + " (" + p.pid + ")"), h("td", null, ROLE[p.role_in_case] || p.role_in_case),
            h("td", { class: "num" }, C.normOe(p.oe) && C.normOe(p.oe).ratio !== null && C.normOe(p.oe).ratio !== undefined ? Number(C.normOe(p.oe).ratio).toFixed(2) : "—"), h("td", null, p.why_not || ""));
        })),
        h("h3", null, "Evidence"),
        table("Evidence", ["Reference", "Extract", "Location"], (f.evidence || []).map(function (x) {
          return h("tr", null, h("td", { class: "mono" }, x.ref), h("td", null, x.quote || ""), h("td", { class: "mono" }, x.loc || ""));
        })),
        h("h3", null, "Second reviewer"),
        table("Checks", ["Challenge", "Result", "Detail"], (f.checks || []).map(function (c) {
          return h("tr", null, h("td", null, checkName(c)), h("td", null, result(c)), h("td", null, c.detail));
        })),
        h("h3", null, "Decisions"),
        f.review && f.review.history ? table("Decisions", ["Date", "By", "Change", "Comment"], f.review.history.map(function (x) {
          return h("tr", null, h("td", null, fmtDate(x.at)), h("td", null, x.by), h("td", null, (STATUS_LABEL[x.from] || x.from) + " → " + (STATUS_LABEL[x.to] || x.to)), h("td", null, x.comment || ""));
        })) : h("p", null, "No decision recorded.")));
    });
    wrap.appendChild(h("div", { class: "wp-finding" }, h("h2", null, "Journal"),
      table("Journal", ["Time", "Actor", "Action", "Target", "Detail"], (M.journal || []).slice().sort(function (a, b) { return (Date.parse(a.at) || 0) - (Date.parse(b.at) || 0); }).map(function (j) {
        return h("tr", null, h("td", { class: "nowrap" }, fmtDate(j.at)), h("td", null, cap(j.actor)), h("td", null, cap(j.action)), h("td", { class: "mono" }, j.target || ""), h("td", null, j.detail || ""));
      }))));
    return wrap;
  }

  load();
})();
