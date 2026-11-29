#!/usr/bin/env python3
"""Evidence tools for an auditor's AI agent (Model Context Protocol, stdio).

The agent does not compute findings and does not decide. It reads what the rule-based core already wrote
(engagement.json), opens the cited sources word for word, and asks the review gate whether a statement about
a person is supported by documents. Four read-only tools:

    list_findings   cases flagged by the core, best first
    get_finding     one case: entries, people, look-alikes, evidence references, suggested document request
    get_source      the source itself: a ledger entry, a company record, or a received PBC document
    check_claim     review gate: is "this person did it, on these entries, shown by these documents" supported?

Nothing is requested from the client and nothing is submitted: PBC requests and approvals stay with the auditor.

With --protocol-config CONFIG (the config of `protocol`) three more tools let the client's own agent do the protocol's
AI roles: list_tasks, get_task(role, case_id) and submit_role_result(role, case_id, result). submit_role_result is the
only tool that writes: it stores a role result after validation (schema, entries exist, documents were received,
quotes are found word for word) as a draft that the protocol and the auditor then use.
Python 3.9, standard library only. stdout carries JSON-RPC only; everything else goes to stderr.

    python3 -m cortea_fraud_agent mcp --engagement out/engagement.json \
        --ledger client/ledger.csv --records client/records --pbc client/pbc
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import time

NAME = "evidence-gate"
VERSION = "0.1.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_TEXT = 6000

INSTRUCTIONS = (
    "Evidence tools for an audit engagement. Rules for the assistant: "
    "(1) Findings come from list_findings / get_finding; do not invent cases, amounts, entry numbers or document ids. "
    "(2) Before you quote a source, open it with get_source and quote it word for word. "
    "(3) Never state that a named person is responsible unless check_claim returns status "
    "'ready_for_human_review' for that person, those entries and those documents. If it returns 'not_supported', "
    "say what is missing and name nobody. A control breach, a matching address or a matching surname alone is a lead, "
    "not a finding. list_leads gives leads for review without names: they are where to look, never a statement. "
    "(4) 'ready_for_human_review' is not an approval. The auditor decides; this server requests nothing from the "
    "client and submits nothing."
)

TOOLS = [
    {"name": "list_findings",
     "description": "List the cases the rule-based core flagged in this engagement, best first. Each row: id, scheme, "
                    "title, amount, score, whether a document already ties the money to a person, and whether a "
                    "further document request is suggested.",
     "inputSchema": {"type": "object", "properties": {
         "scheme_id": {"type": "integer", "description": "optional: only this fraud-risk scheme (1-12)"},
         "with_beneficiary_only": {"type": "boolean", "description": "optional: only cases where documents tie the money to a person"},
         "limit": {"type": "integer", "description": "rows to return (default 20, max 100)"},
         "offset": {"type": "integer", "description": "skip this many rows (default 0)"}}}},
    {"name": "get_finding",
     "description": "One case in full: ledger entries, amount and severity, people involved with the reason each one "
                    "is or is not the beneficiary (look-alikes such as the clerk who only keyed the entry), evidence "
                    "references to open with get_source, checks, and the one document the core suggests requesting next.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "finding id, e.g. F-001"}},
                     "required": ["id"]}},
    {"name": "get_source",
     "description": "Open a source word for word. ref is a ledger entry number (GJ-2025-0010262), a received PBC "
                    "document (pbc:doc-... or doc-...), or a company record (records:company/staff-directory.csv). "
                    "Use this before quoting anything.",
     "inputSchema": {"type": "object", "properties": {
         "ref": {"type": "string"},
         "max_chars": {"type": "integer", "description": "optional cap on returned text (default 6000)"}},
         "required": ["ref"]}},
    {"name": "check_claim",
     "description": "Review gate. Checks whether the statement 'this person is responsible for these entries, as shown "
                    "by these documents' is supported: the person exists, the entries exist and involve the case, the "
                    "documents were really received, and a document shows both the person's own action and the path of "
                    "the money to the person or household. Returns 'ready_for_human_review' or 'not_supported' with the "
                    "reasons. It does not approve or submit anything.",
     "inputSchema": {"type": "object", "properties": {
         "person": {"type": "string", "description": "person id (p-00105) or full name as in the staff directory"},
         "entry_ids": {"type": "array", "items": {"type": "string"}, "description": "ledger entry numbers the claim is about"},
         "document_ids": {"type": "array", "items": {"type": "string"}, "description": "received PBC documents that support it (doc-...)"},
         "reasoning": {"type": "string", "description": "optional: the statement in plain words"}},
         "required": ["person", "entry_ids", "document_ids"]}},
    {"name": "list_leads",
     "description": "Leads for review from the received PBC documents, read by their values and not by document types "
                    "or field labels, for documents whose layout the core does not know. Each row is an employee id and "
                    "title with the signals: A = a personal identifier (account, home address, household member) in a "
                    "document about someone else; B = an exception field of a document template names them; C = a rare "
                    "pair of roles on one entry; D = named in an entry's documents but not its preparer or approver; E = a table that "
                    "is usually filled in documents of this kind is empty in a document naming them; X = documents of one "
                    "entry disagree (quantity of an item, purchase price above the item master). "
                    "A lead is not a finding and carries no name: open the documents with get_source and test any "
                    "statement with check_claim.",
     "inputSchema": {"type": "object", "properties": {
         "person": {"type": "string", "description": "optional: one employee id (p-00105) for the full list of their signals"},
         "limit": {"type": "integer", "description": "rows to return (default 10, max 50)"}}}},
]


def log(*a):
    print("[%s]" % NAME, *a, file=sys.stderr, flush=True)


def strip_html(t):
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</(p|div|tr|h\d|li)>", "\n", t, flags=re.I)
    t = re.sub(r"</t[dh]>", " | ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"&nbsp;", " ", t)
    t = re.sub(r"&amp;", "&", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


class Engagement(object):
    def __init__(self, a):
        self.a = a
        self.path = os.path.abspath(a.engagement)
        self.ledger = os.path.abspath(a.ledger) if a.ledger else None
        self.records = os.path.abspath(a.records) if a.records else None
        self.pbc = os.path.abspath(a.pbc) if a.pbc else None
        self.dataset = a.dataset or (os.path.basename(self.pbc) if self.pbc else "engagement")
        self._eng = None
        self._eng_mtime = None
        self._offsets = None
        self._header = None
        self._doc_index = None
        self._staff = None
        self._gate_pre = None
        self._leads = None
        self._leads_key = None

    # ---- engagement.json (reloaded when the core rewrites it)
    def eng(self):
        m = os.path.getmtime(self.path)
        if self._eng is None or m != self._eng_mtime:
            with open(self.path, encoding="utf-8") as f:
                self._eng = json.load(f)
            self._eng_mtime = m
        return self._eng

    def findings(self):
        return self.eng().get("findings", [])

    # ---- ledger: byte offsets per entry, built once; a 1M-line ledger stays on disk
    def _index_ledger(self):
        if self._offsets is not None or not self.ledger:
            return
        t0 = time.time()
        off = {}
        with open(self.ledger, "rb") as f:
            self._header = f.readline().decode("utf-8", "replace").rstrip("\r\n")
            pos = f.tell()
            for line in iter(f.readline, b""):
                i = line.find(b",")
                if i > 0:
                    off.setdefault(line[:i].decode("ascii", "replace"), []).append(pos)
                pos += len(line)
        self._offsets = off
        log("ledger indexed: %d entries in %.1fs" % (len(off), time.time() - t0))

    def entry_lines(self, eid):
        self._index_ledger()
        if not self._offsets or eid not in self._offsets:
            return None
        rows = []
        with open(self.ledger, "rb") as f:
            for pos in self._offsets[eid]:
                f.seek(pos)
                rows.append(f.readline().decode("utf-8", "replace").rstrip("\r\n"))
        return rows

    def has_entry(self, eid):
        self._index_ledger()
        return bool(self._offsets) and eid in self._offsets

    # ---- received PBC documents
    def docs(self):
        if self._doc_index is None:
            idx = {}
            if self.pbc:
                for fn in glob.glob(os.path.join(self.pbc, "pbc", "*.json")):
                    try:
                        with open(fn, encoding="utf-8") as f:
                            d = json.load(f)
                    except (ValueError, OSError):
                        continue
                    tx = os.path.basename(fn)[:-5]
                    for doc in d.get("documents", []) or []:
                        did = doc.get("document_id")
                        if did:
                            idx.setdefault(did, {"filename": doc.get("filename", ""), "entries": []})["entries"].append(tx)
            self._doc_index = idx
        return self._doc_index

    def doc_file(self, did):
        """A received document: listed in a PBC response (pbc/<entry>.json) and a regular file inside <pbc>/docs."""
        if not self.pbc or not re.match(r"^doc-[0-9a-f]+$", did) or did not in self.docs():
            return None
        root = os.path.realpath(os.path.join(self.pbc, "docs"))
        for p in glob.glob(os.path.join(root, did + "__*")):
            if not os.path.islink(p) and os.path.isfile(p) and os.path.realpath(p).startswith(root + os.sep):
                return p
        return None

    # ---- staff directory
    def staff(self):
        if self._staff is None:
            rows = []
            p = os.path.join(self.records or "", "company", "staff-directory.csv")
            if os.path.exists(p):
                with open(p, encoding="utf-8", errors="replace") as f:
                    head = None
                    for r in csv.reader(f):
                        if head is None:
                            if "Person ID" in r:
                                head = r
                            continue
                        if r and r[0].startswith("p-"):
                            rows.append(dict(zip(head, r)))
            self._staff = rows
        return self._staff

    def person(self, key):
        key = (key or "").strip()
        for r in self.staff():
            if key == r.get("Person ID") or key.lower() == (r.get("Name") or "").lower() or key == r.get("Employee no"):
                return r
        return None


# ---------------------------------------------------------------- tools
def t_list_findings(E, a):
    rows = E.findings()
    if a.get("scheme_id") is not None:
        rows = [f for f in rows if f.get("scheme_id") == a["scheme_id"]]
    if a.get("with_beneficiary_only"):
        rows = [f for f in rows if f.get("beneficiary")]
    total = len(rows)
    off = max(0, int(a.get("offset") or 0))
    lim = max(1, min(100, int(a.get("limit") or 20)))
    out = []
    for f in rows[off:off + lim]:
        b = f.get("beneficiary") or {}
        out.append({"id": f.get("id"), "scheme_id": f.get("scheme_id"), "scheme": f.get("scheme"),
                    "title": f.get("title"), "amount": f.get("amount"), "score": f.get("score"),
                    "entries": len(f.get("entries") or []),
                    "money_tied_to_person_by_document": bool(b),
                    "person": ("%s (%s)" % (b.get("name"), b.get("pid"))) if b else None,
                    "document_request_suggested": bool(f.get("next_request"))})
    e = E.eng().get("engagement", {})
    return {"engagement": {k: e.get(k) for k in ("id", "company", "period", "dataset") if k in e},
            "total": total, "offset": off, "returned": len(out), "findings": out,
            "note": "Cases are risk indicators for auditor review. Only cases with money_tied_to_person_by_document "
                    "name a person; for the others no person may be named."}


def t_get_finding(E, a):
    fid = str(a.get("id") or "").strip()
    f = next((x for x in E.findings() if x.get("id") == fid), None)
    if not f:
        raise ValueError("no finding %r; use list_findings" % fid)
    ents = f.get("entries") or []
    people = []
    for p in f.get("people") or []:
        people.append({"pid": p.get("pid"), "name": p.get("name"), "title": p.get("title"),
                       "role_in_case": p.get("role_in_case"),
                       "why_not_the_beneficiary": p.get("why_not"), "refs": p.get("refs")})
    nr = f.get("next_request")
    out = {"id": f.get("id"), "scheme_id": f.get("scheme_id"), "scheme": f.get("scheme"), "title": f.get("title"),
           "status": f.get("status"), "amount": f.get("amount"), "severity": f.get("severity"), "score": f.get("score"),
           "detector": f.get("detector"),
           "entries": ents[:40], "entries_total": len(ents),
           "beneficiary": f.get("beneficiary"),
           "people": people,
           "evidence": f.get("evidence") or [],
           "checks": f.get("checks") or [],
           "suggested_document_request": ({"entry": nr.get("tx_id"), "why": nr.get("why"), "expected": nr.get("expected"),
                                           "alternatives": nr.get("alternatives"),
                                           "note": "advice only: the auditor sends PBC requests; each entry requested costs one unit"}
                                          if nr else None),
           "how_to_read": "Open evidence refs and entries with get_source. A person may be named only if check_claim "
                          "returns ready_for_human_review."}
    return out


def t_get_source(E, a):
    ref = str(a.get("ref") or "").strip()
    cap = max(200, min(20000, int(a.get("max_chars") or MAX_TEXT)))
    m = re.match(r"^(?:ledger:)?(GJ-\d{4}-\d+)$", ref)
    if m:
        rows = E.entry_lines(m.group(1))
        if rows is None:
            raise ValueError("entry %s is not in the ledger" % m.group(1))
        docs = [{"document_id": d, "filename": v["filename"]} for d, v in E.docs().items() if m.group(1) in v["entries"]]
        text = "\n".join([E._header] + rows)
        return {"ref": "ledger:" + m.group(1), "kind": "ledger entry", "lines": len(rows), "text": text[:cap],
                "truncated": len(text) > cap, "received_documents": docs[:60]}
    m = re.match(r"^(?:pbc:)?(doc-[0-9a-f]+)$", ref)
    if m:
        did = m.group(1)
        fn = E.doc_file(did)
        meta = E.docs().get(did, {})
        if not fn:
            raise ValueError("document %s has not been received (not in the PBC folder)" % did)
        base = os.path.basename(fn).split("__", 1)[-1]
        if fn.lower().endswith((".html", ".htm", ".csv", ".txt", ".md", ".json")):
            with open(fn, encoding="utf-8", errors="replace") as f:
                raw = f.read()
            text = strip_html(raw) if fn.lower().endswith((".html", ".htm")) else raw
            return {"ref": "pbc:" + did, "kind": "received PBC document", "filename": base,
                    "requested_for_entries": meta.get("entries", []), "text": text[:cap], "truncated": len(text) > cap}
        return {"ref": "pbc:" + did, "kind": "received PBC document", "filename": base,
                "requested_for_entries": meta.get("entries", []), "text": None,
                "note": "scan or PDF: open the file to read it; its content must be read by a person or a vision model, "
                        "do not guess it", "path": fn}
    m = re.match(r"^records:(.+)$", ref)
    if m:
        if not E.records:
            raise ValueError("records folder not configured")
        rel = m.group(1).split("#", 1)[0].strip().lstrip("/")
        full = os.path.realpath(os.path.join(E.records, rel))
        root = os.path.realpath(E.records)
        inside = full[len(root):].lstrip(os.sep)
        if (not (full == root or full.startswith(root + os.sep))
                or any(part.startswith(".") for part in inside.split(os.sep) if part)
                or any(part.startswith(".") for part in rel.split("/") if part not in ("",))):
            raise ValueError("path is outside the records folder")
        if os.path.isdir(full):
            return {"ref": "records:" + rel, "kind": "records folder", "files": sorted(os.listdir(full))[:200]}
        if not os.path.exists(full):
            raise ValueError("no such record: %s" % rel)
        fd = os.open(full, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))  # the checked path, not a link swapped in later
        with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        text = strip_html(raw) if full.lower().endswith((".html", ".htm")) else raw
        return {"ref": "records:" + rel, "kind": "company record", "text": text[:cap], "truncated": len(text) > cap}
    raise ValueError("unknown ref %r: use GJ-..., pbc:doc-... or records:<path>" % ref)


# Errors about submission, not evidence: approval by a named auditor, second reviewer, length of the wording.
# The gate reads the cited documents, not the wording of the claim.
_GATE_ONLY = ("APPROVAL", "SECOND_REVIEWER", "SCHEMA: 'reasoning'")


def t_check_claim(E, a):
    from . import review_gate as G
    if not (E.ledger and E.records and E.pbc):
        raise ValueError("check_claim needs --ledger, --records and --pbc")
    p = E.person(a.get("person"))
    ents = [str(x).strip() for x in (a.get("entry_ids") or []) if str(x).strip()]
    docs = [str(x).strip().replace("pbc:", "") for x in (a.get("document_ids") or []) if str(x).strip()]
    reasons = []
    if not p:
        reasons.append("PERSON_UNKNOWN: %r is not in the staff directory" % a.get("person"))
    missing = [e for e in ents if not E.has_entry(e)]
    if missing:
        reasons.append("ENTRY_UNKNOWN: not in the ledger: %s" % ", ".join(missing[:10]))
    if not ents:
        reasons.append("NO_ENTRIES: a claim needs at least one ledger entry")
    idx = E.docs()
    not_received = [d for d in docs if d not in idx]
    if not_received:
        reasons.append("DOCUMENT_NOT_RECEIVED: %s" % ", ".join(not_received[:10]))
    if not docs:
        reasons.append("NO_DOCUMENTS: without a received document nobody can be named")
    if reasons:
        return {"status": "not_supported", "reasons": reasons, "person": a.get("person"),
                "note": "Name nobody. Fix the references or ask the auditor to request the missing document."}
    pbc_ids = []
    for d in docs:
        for tx in idx[d]["entries"]:
            if tx not in pbc_ids:
                pbc_ids.append(tx)
    payload = {"name": p.get("Name"), "employee_id": p.get("Employee no"), "transaction_ids": ents, "document_ids": docs,
               "reasoning": a.get("reasoning") or "", "_pbc_ids": pbc_ids}
    t0 = time.time()
    if E._gate_pre is None:
        E._gate_pre = G.preload(E.ledger, E.records)  # ledger and records once per server
    res = G.evaluate_finding(payload, E.ledger, E.records, E.pbc, preloaded=E._gate_pre)
    errs = [e for e in res.get("errors", []) if not e.startswith(_GATE_ONLY)]
    ch = res.get("checks", {}) or {}
    link = ch.get("doc_benefit_link") or {}
    ok = not errs
    return {"status": "ready_for_human_review" if ok else "not_supported",
            "person": "%s (%s, %s)" % (p.get("Name"), p.get("Person ID"), p.get("Title")),
            "reasons": errs,
            "warnings": res.get("warnings", []),
            "document_link": {"verified": bool(link.get("verified")), "evidence": (link.get("evidence") or [])[:6]},
            "seconds": round(time.time() - t0, 1),
            "note": ("Supported by documents. This is not an approval: the auditor reviews and decides."
                     if ok else
                     "Not supported. Name nobody; report the case as a lead and say which document is missing.")}


def _pbc_state(pbc):
    docs = os.path.join(pbc, "docs")
    try:
        names = os.listdir(docs)
        return (len(names), os.path.getmtime(docs), os.path.getmtime(os.path.join(pbc, "pbc")))
    except OSError:
        return None


def t_list_leads(E, a):
    if not (E.pbc and E.records):
        raise ValueError("list_leads needs --pbc and --records")
    from . import leads as LD
    key = _pbc_state(E.pbc)
    if E._leads is None or key != E._leads_key:  # computed once, again when new PBC documents arrive
        E._leads = LD.build_leads(E.records, E.pbc, ledger=E.ledger)
        E._leads_key = key
    res = E._leads
    note = ("Leads for review, not findings. A lead names nobody: before any statement about a person, open the cited "
            "documents with get_source and run check_claim; the auditor decides.")
    if a.get("person"):
        pid = str(a["person"]).strip()
        rows = [x for x in res["leads"] if x["pid"] == pid]
        summ = [x for x in res["summary"] if x["pid"] == pid]
        return {"person": pid, "title": summ[0]["title"] if summ else None, "score": summ[0]["score"] if summ else None,
                "signals": [{"signal": x["signal"], "what": x["what"], "document_id": x["doc"] or None,
                             "file": x["file"] or None, "field": x["label"], "value": x["value"], "entries": x["entries"][:20],
                             "score": x["score"]} for x in sorted(rows, key=lambda r: -r["score"])[:50]],
                "note": note}
    lim = max(1, min(50, int(a.get("limit") or 10)))
    out = [{"rank": i, "person": r["pid"], "title": r["title"], "score": r["score"], "money_path": r["money_path"],
            "action": r["action"], "signals": {"A": r["A"], "B": r["B"], "C": r["C"], "E": r["E"], "X": r["X"], "D_entries": r["D_entries"]},
            "entries": r["entries"][:10]} for i, r in enumerate(res["summary"][:lim], 1)]
    return {"documents_read": res["documents"], "document_kinds": len(res["kinds"]),
            "not_read": res["unreadable"], "people_with_leads": len(res["summary"]), "returned": len(out),
            "leads": out, "note": note}


# ---------------------------------------------------------------- protocol role tools (only with --protocol-config)
PROTOCOL_TOOLS = [
    {"name": "list_tasks",
     "description": "Open protocol tasks for this agent: role (judge, reader, defender, writer) and case id. "
                    "Do each task with get_task and answer with submit_role_result.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_task",
     "description": "One protocol task: the role brief, the JSON schema of the answer, and the material (draft finding, "
                    "ledger lines, company records, received documents). Use get_source for more.",
     "inputSchema": {"type": "object", "properties": {"role": {"type": "string", "enum": ["judge", "reader", "defender", "writer"]},
                                                      "case_id": {"type": "string"}}, "required": ["role", "case_id"]}},
    {"name": "submit_role_result",
     "description": "Hand in the JSON result of a task. The protocol accepts it only if it matches the role schema, every "
                    "entry number exists in the ledger, every cited document was received in this engagement and every "
                    "quote is found word for word. An accepted result is a draft: the auditor decides.",
     "inputSchema": {"type": "object", "properties": {"role": {"type": "string"}, "case_id": {"type": "string"},
                                                      "result": {"type": "object"}},
                     "required": ["role", "case_id", "result"]}},
]


def _pcfg(E):
    from . import protocol as P
    return P.load_config(E.a.protocol_config)


def t_list_tasks(E, a):
    from . import protocol as P
    return {"tasks": [t for t in P.open_tasks(_pcfg(E)) if not t["done"]]}


def t_get_task(E, a):
    from . import protocol as P
    cfg = _pcfg(E)
    p = P.task_path(cfg, str(a.get("role", "")), str(a.get("case_id", "")))
    if not os.path.exists(p):
        return {"status": "not_found", "error": "no such task"}
    return P.read_json(p)


def t_submit_role_result(E, a):
    from . import protocol as P
    return P.submit_role_result(_pcfg(E), str(a.get("role", "")), str(a.get("case_id", "")), a.get("result"))


HANDLERS = {"list_findings": t_list_findings, "get_finding": t_get_finding, "get_source": t_get_source,
            "check_claim": t_check_claim, "list_leads": t_list_leads}
PROTOCOL_HANDLERS = {"list_tasks": t_list_tasks, "get_task": t_get_task, "submit_role_result": t_submit_role_result}


# ---------------------------------------------------------------- JSON-RPC over stdio
def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def journal(E, name, args, status, seconds):
    if not E.a.journal:
        return
    try:
        with open(E.a.journal, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "tool": name, "arguments": args,
                                "status": status, "seconds": round(seconds, 2)}, ensure_ascii=False) + "\n")
    except OSError as e:
        log("journal:", e)


def serve(E, stdin=None):
    stdin = stdin or sys.stdin
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply(None, error={"code": -32700, "message": "parse error"})
            continue
        if not isinstance(msg, dict):
            reply(None, error={"code": -32600, "message": "invalid request"})
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if "id" not in msg:
            continue  # notification: no answer
        if method == "initialize":
            want = params.get("protocolVersion")
            reply(mid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[-1],
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": NAME, "version": VERSION}, "instructions": INSTRUCTIONS})
        elif method == "ping":
            reply(mid, {})
        elif method == "tools/list":
            reply(mid, {"tools": TOOLS + (PROTOCOL_TOOLS if getattr(E.a, "protocol_config", None) else [])})
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            if name in PROTOCOL_HANDLERS and getattr(E.a, "protocol_config", None):
                pass
            elif name not in HANDLERS:
                reply(mid, error={"code": -32602, "message": "unknown tool: %s" % name})
                continue
            t0 = time.time()
            try:
                res = (HANDLERS.get(name) or PROTOCOL_HANDLERS[name])(E, args)
                reply(mid, {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}],
                            "isError": False})
                journal(E, name, args, res.get("status", "ok") if isinstance(res, dict) else "ok", time.time() - t0)
            except Exception as e:  # the agent gets the reason, the server keeps running
                reply(mid, {"content": [{"type": "text", "text": "error: %s" % e}], "isError": True})
                journal(E, name, args, "error: %s" % e, time.time() - t0)
        elif method in ("resources/list", "prompts/list"):
            reply(mid, {method.split("/")[0]: []})
        else:
            reply(mid, error={"code": -32601, "message": "method not found: %s" % method})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent mcp",
                                 description="Evidence Gate: evidence tools for an auditor's AI agent (MCP over stdio).")
    ap.add_argument("--engagement", help="engagement.json written by `run` (default with --protocol-config: the last screen)")
    ap.add_argument("--protocol-config", help="optional: engagement config of `protocol`; adds the role tools list_tasks, "
                                              "get_task and submit_role_result (results are validated before the protocol "
                                              "accepts them)")
    ap.add_argument("--ledger", help="general ledger CSV (for get_source and check_claim)")
    ap.add_argument("--records", help="company records folder")
    ap.add_argument("--pbc", help="folder with received PBC documents: pbc/<ENTRY>.json and docs/<doc_id>__<file>")
    ap.add_argument("--dataset", help="engagement name shown to the agent (default: name of the --pbc folder)")
    ap.add_argument("--journal", help="optional: append every tool call to this JSONL file (working-paper trail)")
    a = ap.parse_args(argv)
    if a.protocol_config:
        from . import protocol as P
        cfg = P.load_config(a.protocol_config)
        st = P.load_state(cfg)
        a.engagement = a.engagement or os.path.join(st.get("screen_dir") or cfg["out"], "engagement.json")
        a.ledger, a.records, a.pbc = a.ledger or cfg["ledger"], a.records or cfg["records"], a.pbc or cfg["pbc_cache"]
        a.dataset = a.dataset or cfg["dataset"]
    if not a.engagement:
        ap.error("--engagement is required (or --protocol-config)")
    E = Engagement(a)
    E.eng()
    log("ready: %d findings, dataset %s" % (len(E.findings()), E.dataset))
    serve(E)
    return 0
