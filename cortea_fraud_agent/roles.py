"""The four AI roles of the protocol (judge, reader, defender, writer) and the gate every role result must pass.

A role result is always a draft. Whatever backend produced it (the client's own model over an API, or the client's
own agent over MCP), the protocol accepts it only after `validate()`:
  - the JSON has the fields of the role schema, with the right types and allowed values;
  - every entry number exists in the ledger;
  - every document id was really received in this engagement's PBC folder;
  - every quoted document text is found word for word in that document.
What each role may change is fixed in code (protocol.py): the judge can only take entries OUT of a proposed PBC
request; the reader gives leads only; the defender can only block or flag a finding; the writer can only replace the
reasoning text and narrow the cited documents. No role can name a new person, add an entry or pass the review gate.
Python 3.9, standard library only.
"""
import json
import os
import re

ROLES = ("judge", "reader", "defender", "writer")

_COMMON = (
    "You support an external auditor on a statutory audit engagement. The data contains planted innocent look-alikes, "
    "honest mistakes, unusual-but-legitimate transactions and missing paperwork. A finding that names a person the "
    "documents do not support is a serious error; every PBC request costs a unit. Use ONLY the material given here. "
    "Quote documents word for word. Never state what you did not see in the material. Answer with ONE JSON object "
    "that matches the schema below, nothing else."
)

BRIEFS = {
    "judge": _COMMON + """

ROLE: independent reviewer of a proposed PBC request batch, before units are spent. You are NOT given the team's
reasons. For each proposed entry decide from the ledger lines and free company records:
a. what it is (source, date, memo, amounts, preparer, approver) and which person or counterparty it concerns;
b. what the request will most likely return; c. what is unusual (repeats, reversal later, self-approval, amount
against the authority limit, delegation valid on the date, disclosure and its date, payee in the supplier list);
d. the simplest innocent explanation and whether the FREE data already confirms it.
Verdict per entry: "buy" or "hold" (do not buy now). Be willing to say "hold". You cannot add entries.""",

    "reader": _COMMON + """

ROLE: independent reader of received PBC documents. For each person in the packets decide from documents and free
records alone: 1) who personally acted (quote field and value, with the document id; an exception field such as
override, "keyed manually by", "approval recorded by", "record created by" is different from staff who only
processed the entry); 2) is there a record that makes the action legitimate (delegation valid on that date, authority
limit, disclosure filed BEFORE the first transaction, bank-change notice, contract, HR action, stores log, reversal,
policy); 3) does money or another benefit reach the person or household (account holder, home address, spouse,
ownership of the payee); 4) the simplest innocent explanation. One coincidence (surname, town) is not a link; a
near-identical name with another middle initial is a look-alike. Verdict per person: "responsible" (documents show
both the action and the money path), "lead" (something is missing), "innocent_or_processor", "lookalike".
Your output is a LEAD for the auditor, never a finding.""",

    "defender": _COMMON + """

ROLE: defence reviewer. A draft finding names an employee. Your task is to find, in the documents, the reason the
finding is wrong. Check: 1) right person (name and employee id match the staff directory; no namesake with the same
account, address or title); 2) did this person act (their name in an action field, not only as the clerk who keyed
or the treasurer who paid); 3) a legitimate explanation (delegation on the date, authority limit, bank-change or
factoring notice, contract term, disclosed interest, HR action, stores record, reversal). A delegation or a limit
justifies only the right to approve; it does not justify money reaching the approver; 4) did the money reach them
(not a shared family account, not an open payment in their own name, not the supplier's real master account);
5) does every cited entry belong to their action. If you honestly find nothing, say "no_objection".
Every objection needs one source and a word-for-word quote: "document_id" (a received document), "entry_id" (a
ledger entry number) or "record" (a file path under the company records, e.g. "delegations/all.csv").""",

    "writer": _COMMON + """

ROLE: writer of the finding text that the auditor will read and approve. Rewrite the reasoning in plain, factual
English (50 to 4000 characters): what the person did, which documents show it (by document id), how the money reached
the person or household, and why staff who only processed the entries are not named. Use ONLY amounts that appear in
the draft or the ledger lines given. You may keep all cited documents or a subset (at least one); you cannot add
documents, entries or people. The severity sentence is added by the software, not by you.""",
}

_STR = {"type": "string"}
_IDS = {"type": "array", "items": {"type": "string"}}

SCHEMAS = {
    "judge": {"type": "object", "required": ["items"], "properties": {
        "items": {"type": "array", "items": {"type": "object", "required": ["entry_id", "verdict", "reason"],
                                             "properties": {"entry_id": _STR, "verdict": {"type": "string", "enum": ["buy", "hold"]},
                                                            "reason": _STR}}}}},
    "reader": {"type": "object", "required": ["people"], "properties": {
        "people": {"type": "array", "items": {"type": "object",
                                              "required": ["person_id", "verdict", "entry_ids", "document_ids", "quote"],
                                              "properties": {"person_id": _STR,
                                                             "verdict": {"type": "string", "enum": ["responsible", "lead", "innocent_or_processor", "lookalike"]},
                                                             "entry_ids": _IDS, "document_ids": _IDS, "quote": _STR,
                                                             "innocent_explanation": _STR}}},
        "next_requests": _IDS}},
    "defender": {"type": "object", "required": ["verdict", "objections"], "properties": {
        "verdict": {"type": "string", "enum": ["no_objection", "objection", "doubt"]},
        "objections": {"type": "array", "items": {"type": "object", "required": ["text", "quote"],
                                                  "properties": {"text": _STR, "document_id": _STR, "record": _STR,
                                                                 "entry_id": _STR, "quote": _STR}}},
        "extra_entries": _IDS,
        "innocent_explanation": _STR}},
    "writer": {"type": "object", "required": ["reasoning", "document_ids"], "properties": {
        "reasoning": _STR, "document_ids": _IDS}},
}

_TYPES = {"string": str, "array": list, "object": dict, "boolean": bool}


def _check(schema, value, path, errors):
    t = schema.get("type")
    if t and not isinstance(value, _TYPES[t]):
        errors.append("SCHEMA: %s must be %s" % (path or "result", t))
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append("SCHEMA: %s must be one of %s (got %r)" % (path, schema["enum"], value))
    if t == "object":
        for k in schema.get("required", []):
            if k not in value:
                errors.append("SCHEMA: %s.%s is required" % (path or "result", k))
        for k, sub in schema.get("properties", {}).items():
            if k in value and value[k] is not None:
                _check(sub, value[k], "%s.%s" % (path, k) if path else k, errors)
    elif t == "array":
        for i, item in enumerate(value):
            _check(schema.get("items", {}), item, "%s[%d]" % (path, i), errors)


def _norm(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    t = t.replace("&amp;", "&").replace("&nbsp;", " ").replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r"\s+", " ", t.replace('"', "").replace(",", " ")).strip().lower()


class Context(object):
    """What a role result is checked against: ledger entry numbers, received documents, staff ids."""

    def __init__(self, ledger, records, pbc):
        self.ledger, self.records, self.pbc = ledger, records, pbc
        self._entries = None
        self._docs = None
        self._staff = None

    def entries(self):
        if self._entries is None:
            import csv
            s = set()
            with open(self.ledger, newline="", encoding="utf-8-sig") as f:
                rd = csv.reader(f)
                hdr = next(rd)
                i = hdr.index("Entry number")
                for row in rd:
                    if len(row) > i:
                        s.add(row[i])
            self._entries = s
        return self._entries

    def docs(self):
        """document_id -> file path, for documents really received (pbc/docs/<id>__<file>)."""
        if self._docs is None:
            d = {}
            ddir = os.path.join(self.pbc, "docs")
            if os.path.isdir(ddir):
                for fn in os.listdir(ddir):
                    if "__" in fn:
                        d[fn.split("__", 1)[0]] = os.path.join(ddir, fn)
            self._docs = d
        return self._docs

    def doc_text(self, did, limit=None):
        p = self.docs().get(did)
        if not p:
            return ""
        try:
            with open(p, "rb") as f:
                raw = f.read()
        except OSError:
            return ""
        if raw[:4] == b"%PDF" or p.lower().endswith((".jpg", ".jpeg", ".png")):
            return "[binary document %s: not readable as text]" % os.path.basename(p)
        txt = raw.decode("utf-8", "replace")
        return txt[:limit] if limit else txt

    def doc_plain(self, did, limit=None):
        """Document text for a model: HTML without style, script and tags, whitespace collapsed."""
        t = self.doc_text(did)
        if "<" in t and ">" in t:
            t = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", " ", t)
            t = re.sub(r"(?i)<br\s*/?>|</(p|tr|div|li|h\d)>", "\n", t)
            t = re.sub(r"<[^>]+>", " ", t)
            t = t.replace("&amp;", "&").replace("&nbsp;", " ").replace("&#39;", "'").replace("&quot;", '"')
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\s*\n\s*", "\n", t).strip()
        return t[:limit] if limit else t

    def staff(self):
        if self._staff is None:
            import csv
            path = os.path.join(self.records, "company", "staff-directory.csv")
            ids = set()
            if os.path.exists(path):
                with open(path, newline="", encoding="utf-8-sig") as f:
                    rows = list(csv.reader(f))
                for i, r in enumerate(rows):
                    if "Person ID" in r:
                        j = r.index("Person ID")
                        ids = {x[j] for x in rows[i + 1:] if len(x) > j}
                        break
            self._staff = ids
        return self._staff


def parse_result(text_or_obj):
    """Accept a dict or a JSON string (code fences allowed). Raise ValueError when it is not one JSON object."""
    if isinstance(text_or_obj, dict):
        return text_or_obj
    t = (text_or_obj or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.I)
        t = re.sub(r"\s*```$", "", t)
    obj = json.loads(t)
    if not isinstance(obj, dict):
        raise ValueError("the result must be one JSON object")
    return obj


def validate(role, result, ctx, task=None):
    """Return a list of errors (empty = accepted). task: the task dict the result answers (allowed ids)."""
    if role not in ROLES:
        return ["ROLE: unknown role %r (one of %s)" % (role, ", ".join(ROLES))]
    errors = []
    if not isinstance(result, dict):
        return ["SCHEMA: result must be a JSON object"]
    _check(SCHEMAS[role], result, "", errors)
    if errors:
        return errors
    task = task or {}
    entries = ctx.entries()
    docs = ctx.docs()

    def need_entries(ids, where):
        for x in ids or []:
            if x not in entries:
                errors.append("ENTRY: %s cites %s, which is not in the ledger" % (where, x))

    def need_docs(ids, where):
        for x in ids or []:
            if x not in docs:
                errors.append("DOCUMENT: %s cites %s, which was not received in this engagement" % (where, x))

    def need_quote(did, quote, where):
        if did and quote and did in docs and _norm(quote) not in _norm(ctx.doc_text(did)):
            errors.append("QUOTE: %s quote is not found word for word in %s" % (where, did))

    if role == "judge":
        allowed = set(task.get("entry_ids") or [])
        for i, it in enumerate(result["items"]):
            if allowed and it["entry_id"] not in allowed:
                errors.append("SCOPE: items[%d] %s was not proposed; the judge can only keep or hold proposed entries"
                              % (i, it["entry_id"]))
        need_entries([it["entry_id"] for it in result["items"]], "items")
    elif role == "reader":
        staff = ctx.staff()
        for i, p in enumerate(result["people"]):
            if staff and p["person_id"] not in staff:
                errors.append("PERSON: people[%d] %s is not in the staff directory" % (i, p["person_id"]))
            need_entries(p["entry_ids"], "people[%d].entry_ids" % i)
            need_docs(p["document_ids"], "people[%d].document_ids" % i)
            if p["document_ids"]:
                if not any(_norm(p["quote"]) in _norm(ctx.doc_text(d)) for d in p["document_ids"] if d in docs):
                    errors.append("QUOTE: people[%d] quote is not found word for word in its documents" % i)
        need_entries(result.get("next_requests"), "next_requests")
    elif role == "defender":
        for i, o in enumerate(result["objections"]):
            did = o.get("document_id")
            if did:
                need_docs([did], "objections[%d]" % i)
                need_quote(did, o.get("quote"), "objections[%d]" % i)
            elif o.get("entry_id"):
                need_entries([o["entry_id"]], "objections[%d].entry_id" % i)
            elif o.get("record"):
                rp = os.path.normpath(os.path.join(ctx.records, o["record"]))
                if not rp.startswith(os.path.normpath(ctx.records)) or not os.path.exists(rp):
                    errors.append("RECORD: objections[%d] cites %r, not a file in the company records" % (i, o["record"]))
            else:
                errors.append("SOURCE: objections[%d] has no document_id, entry_id or record" % i)
        need_entries(result.get("extra_entries"), "extra_entries")
        if result["verdict"] != "no_objection" and not result["objections"]:
            errors.append("SCHEMA: verdict %s needs at least one objection with a source" % result["verdict"])
    elif role == "writer":
        allowed = set(task.get("document_ids") or [])
        need_docs(result["document_ids"], "document_ids")
        if not result["document_ids"]:
            errors.append("SCOPE: the writer must keep at least one cited document")
        extra = [d for d in result["document_ids"] if allowed and d not in allowed]
        if extra:
            errors.append("SCOPE: the writer cannot add documents (%s)" % ", ".join(extra))
        n = len(result["reasoning"])
        if not 50 <= n <= 3600:
            errors.append("SCHEMA: reasoning must be 50 to 3600 characters (got %d)" % n)
        ok_amounts = set(task.get("amounts") or [])
        for m in re.findall(r"\d[\d,]*\.\d{2}\b", result["reasoning"]):
            if ok_amounts and m.replace(",", "") not in ok_amounts:
                errors.append("AMOUNT: %s is not an amount of the cited entries or the draft" % m)
        for w in ("thief", "culprit", "accus", "fraudster"):
            if w in result["reasoning"].lower():
                errors.append("WORDING: use finding / evidence language, not %r" % w)
    return errors
