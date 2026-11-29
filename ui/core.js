/* Cortea working papers — pure logic (no DOM). Loaded by index.html and testable with node. */
(function (root) {
  "use strict";

  var STATUSES = ["draft", "reviewed", "approved", "overridden"];

  function fmtMoney(x) {
    if (x === null || x === undefined || x === "" || isNaN(Number(x))) return "n/a";
    var n = Number(x);
    var s = Math.abs(n).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return (n < 0 ? "-" : "") + s;
  }

  function parseRef(ref) {
    // "ledger:GJ-…" | "records:<path>#<line>" | "pbc:<document_id>" | plain path
    if (!ref || typeof ref !== "string") return { kind: "other", path: "", line: null, raw: String(ref) };
    var m = /^(ledger|records|pbc):(.*)$/.exec(ref);
    var kind = m ? m[1] : "other";
    var rest = m ? m[2] : ref;
    var line = null;
    var hm = /^(.*)#(\d+)(?:-L?(\d+))?$/.exec(rest);
    if (hm) { rest = hm[1]; line = Number(hm[2]); }
    return { kind: kind, path: rest, line: line, raw: ref };
  }

  function emptyState() { return { reviews: {}, drafts: {}, journal: [], auditor: "" }; }

  function currentStatus(finding, state) {
    var r = state && state.reviews && state.reviews[finding.id];
    return (r && r.status) || finding.status || "draft";
  }

  // Returns {ok, error, state}. Never mutates the input state.
  function applyReview(state, finding, action, by, comment, now) {
    state = state || emptyState();
    by = (by || "").trim();
    comment = (comment || "").trim();
    if (!by) return { ok: false, error: "Enter the auditor name before recording a decision." };
    var from = currentStatus(finding, state);
    var to = { review: "reviewed", approve: "approved", override: "overridden", reopen: "draft" }[action];
    if (!to) return { ok: false, error: "Unknown action: " + action };
    if (action === "override" && !comment) return { ok: false, error: "An override needs a comment that states the reason." };
    if (action === "reopen" && !comment) return { ok: false, error: "Reopening needs a comment." };
    if (action === "approve" && from !== "reviewed") return { ok: false, error: "Approve after review: mark the finding reviewed first." };
    if (action === "review" && from !== "draft") return { ok: false, error: "Only a draft can be marked reviewed." };
    var prev = state.reviews[finding.id] || { history: (finding.review && finding.review.history) || [] };
    var warnings = [];
    if (action === "approve") {
      var rb = (prev.history || []).filter(function (h) { return h.action === "review"; }).pop();
      if (rb && rb.by.toLowerCase() === by.toLowerCase()) warnings.push("Same person reviewed and approved (no second reviewer).");
    }
    var entry = { action: action, from: from, to: to, by: by, at: now, comment: comment, warnings: warnings };
    var reviews = {};
    Object.keys(state.reviews).forEach(function (k) { reviews[k] = state.reviews[k]; });
    reviews[finding.id] = { status: to, by: by, at: now, comment: comment, history: (prev.history || []).concat([entry]) };
    var journal = (state.journal || []).concat([{
      at: now, actor: "auditor", action: "finding " + to, target: finding.id,
      detail: by + (comment ? " · " + comment : "") + (warnings.length ? " · ⚑ " + warnings.join(" ") : "")
    }]);
    return { ok: true, warnings: warnings, state: { reviews: reviews, drafts: state.drafts || {}, journal: journal, auditor: by } };
  }

  function counts(eng, state) {
    var c = { draft: 0, reviewed: 0, approved: 0, overridden: 0 };
    (eng.findings || []).forEach(function (f) { var s = currentStatus(f, state); c[s] = (c[s] || 0) + 1; });
    return c;
  }

  // Engagement with the browser review overlay applied: statuses, review blocks, journal, metrics.
  function mergeState(eng, state, exportedAt) {
    state = state || emptyState();
    var out = JSON.parse(JSON.stringify(eng));
    (out.findings || []).forEach(function (f) {
      var r = state.reviews[f.id];
      if (r) {
        f.status = r.status;
        f.review = { by: r.by, at: r.at, comment: r.comment, history: r.history };
      }
    });
    out.journal = (out.journal || []).concat(state.journal || []);
    out.metrics = out.metrics || {};
    var c = counts(eng, state);
    out.metrics.findings = (out.findings || []).length;
    out.metrics.approved = c.approved;
    out.metrics.overridden = c.overridden;
    out.metrics.reviewed = c.reviewed;
    if (exportedAt) out.exported_at = exportedAt;
    return out;
  }

  function csvEscape(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "number") return String(v);
    var s = Array.isArray(v) ? v.join(";") : String(v);
    if (/[",\n\r;]/.test(s) || /^[=+\-@]/.test(s)) {
      if (/^[=+\-@]/.test(s)) s = "'" + s; // spreadsheet formula injection guard
      return '"' + s.replace(/"/g, '""') + '"';
    }
    return s;
  }

  var CSV_COLS = ["id", "scheme_id", "scheme", "title", "status", "amount", "severity", "materiality_pct",
    "beneficiary_pid", "beneficiary_name", "beneficiary_emp", "entries_count", "entries", "next_request",
    "checks_pass", "checks_fail", "checks_na", "money_link", "evidence_refs", "reviewed_by", "reviewed_at", "review_comment"];

  function findingsCSV(merged) {
    var lines = [CSV_COLS.join(",")];
    (merged.findings || []).forEach(function (f) {
      var cc = checkCounts(f);
      var n = function (r) { return cc[r]; };
      var b = f.beneficiary || {};
      var sev = f.severity || {};
      var rv = f.review || {};
      var row = [f.id, f.scheme_id, f.scheme, f.title, f.status, f.amount, sev.level, sev.materiality_pct,
        b.pid, b.name, b.emp, (f.entries || []).length, f.entries || [],
        f.next_request ? f.next_request.tx_id : "", n("pass"), n("fail"), n("na"), moneyLink(f) || "",
        (f.evidence || []).map(function (e) { return e.ref; }), rv.by, rv.at, rv.comment];
      lines.push(row.map(csvEscape).join(","));
    });
    return lines.join("\r\n") + "\r\n";
  }

  // Checks from different producers share one display: result is pass | fail | na.
  // benefit_link (core): "fail" means "no document ties the money to a person yet", which is not exculpatory.
  var CHECK_NAMES = { benefit_link: "Money reaches the person or household", detector_note: "Detector note",
    second_reviewer: "Second reviewer on the submission draft" };
  function normCheck(c) {
    var name = CHECK_NAMES[c.name] || c.name;
    if (c.name === "benefit_link") {
      return c.result === "pass" ? { name: name, result: "pass", sym: "✓", text: "Linked" }
        : { name: name, result: "na", sym: "–", text: "Not shown" };
    }
    if (c.name === "detector_note") return { name: name, result: "na", sym: "·", text: "Information" };
    if (c.name === "second_reviewer") {
      return c.result === "pass" ? { name: name, result: "pass", sym: "✓", text: "No objections" }
        : { name: name, result: c.result === "fail" ? "fail" : "na", sym: c.result === "fail" ? "✗" : "–", text: c.result === "fail" ? "Objections" : "Not run" };
    }
    var t = { pass: ["✓", "Withstands"], fail: ["✗", "Exculpatory"], na: ["–", "Not yet testable"] }[c.result] || ["–", "Not yet testable"];
    return { name: name, result: c.result in { pass: 1, fail: 1 } ? c.result : "na", sym: t[0], text: t[1] };
  }
  function checkCounts(f) {
    var n = { pass: 0, fail: 0, na: 0 };
    (f.checks || []).forEach(function (c) { if (c.name !== "detector_note") n[normCheck(c).result]++; });
    return n;
  }
  // proven | not_shown | null: is there a document that ties the money to the person or household?
  function moneyLink(f) {
    var c = (f.checks || []).filter(function (x) { return x.name === "benefit_link" || x.name === "Received the benefit"; })[0];
    if (!c) return null;
    return c.result === "pass" ? "proven" : "not_shown";
  }
  function normOe(oe) {
    if (oe === null || oe === undefined) return null;
    if (typeof oe === "number") return { ratio: oe };
    return oe;
  }

  function oeLabel(person) {
    var o = person && normOe(person.oe);
    if (!o || o.ratio === null || o.ratio === undefined) return null;
    var r = Number(o.ratio);
    if (person.role_in_case !== "beneficiary" && r >= 0.8 && r <= 1.25) return "explained by work";
    if (r >= 3) return "above work pattern";
    return null;
  }

  // ---------------------------------------------------------------- submission drafts (one per beneficiary)
  function txIds(v) {
    if (Array.isArray(v)) return v.map(String);
    if (typeof v === "string") return v.match(/GJ-\d{4}-\d{7}/g) || [];
    return [];
  }
  function guardOk(draft) { return String(draft._guard || "") === "READY_FOR_REVIEW"; }
  function draftStatus(draft, state) {
    var r = state && state.drafts && state.drafts[draft._pid];
    return (r && r.status) || "pending";
  }
  // action: approve | override | reopen. Returns {ok, error, state}; never mutates.
  function applyDraftDecision(state, draft, action, by, comment, now) {
    state = state || emptyState();
    by = (by || "").trim(); comment = (comment || "").trim();
    if (!by) return { ok: false, error: "Enter the auditor name before recording a decision." };
    var to = { approve: "approved", override: "overridden", reopen: "pending" }[action];
    if (!to) return { ok: false, error: "Unknown action: " + action };
    if (action === "approve" && !guardOk(draft)) return { ok: false, error: "The second reviewer raised objections: " + (draft._guard || "no result") + ". Resolve them before approval." };
    if (action === "approve" && !txIds(draft.transaction_ids).length) return { ok: false, error: "The draft cites no journal entries." };
    if (action === "approve" && !(draft.document_ids || []).length) return { ok: false, error: "The draft cites no PBC document." };
    if ((action === "override" || action === "reopen") && !comment) return { ok: false, error: "State the reason in the comment." };
    var from = draftStatus(draft, state);
    if (from === to) return { ok: false, error: "The draft is already " + to + "." };
    var drafts = {};
    Object.keys(state.drafts || {}).forEach(function (k) { drafts[k] = state.drafts[k]; });
    var prev = drafts[draft._pid] || { history: [] };
    var entry = { action: action, from: from, to: to, by: by, at: now, comment: comment };
    drafts[draft._pid] = { status: to, by: by, at: now, comment: comment, history: (prev.history || []).concat([entry]) };
    var journal = (state.journal || []).concat([{ at: now, actor: "auditor", action: "submission draft " + to,
      target: draft.name + " (" + draft._pid + ")", detail: by + (comment ? " · " + comment : "") }]);
    var next = {};
    Object.keys(state).forEach(function (k) { next[k] = state[k]; });
    next.drafts = drafts; next.journal = journal; next.auditor = by;
    return { ok: true, state: next };
  }
  // What submit.py needs to know: which drafts a named auditor approved. Nothing is sent from the page.
  function draftDecisions(draftList, state, exportedAt) {
    return {
      exported_at: exportedAt,
      note: "Decisions recorded in the working-papers UI. The UI sends nothing; submission is a separate step.",
      decisions: (draftList || []).map(function (d) {
        var r = (state && state.drafts && state.drafts[d._pid]) || {};
        return { pid: d._pid, name: d.name, employee_id: d.employee_id, file: d._file, guard: d._guard || null,
          status: r.status || "pending", by: r.by || null, at: r.at || null, comment: r.comment || "",
          transaction_ids: txIds(d.transaction_ids).length, document_ids: d.document_ids || [] };
      })
    };
  }

  var api = {
    STATUSES: STATUSES, fmtMoney: fmtMoney, parseRef: parseRef, emptyState: emptyState,
    currentStatus: currentStatus, applyReview: applyReview, counts: counts, mergeState: mergeState,
    csvEscape: csvEscape, findingsCSV: findingsCSV, oeLabel: oeLabel, CSV_COLS: CSV_COLS,
    normCheck: normCheck, checkCounts: checkCounts, moneyLink: moneyLink, normOe: normOe,
    txIds: txIds, guardOk: guardOk, draftStatus: draftStatus, applyDraftDecision: applyDraftDecision, draftDecisions: draftDecisions
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.CorteaCore = api;
})(this);
