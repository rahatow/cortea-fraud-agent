"""Leads for review from received PBC documents of any layout (no document types or field labels needed).

The core (audit.py) reads PBC documents by their exact types and field labels. A client with other document layouts
may use other names. This module does not depend on them: it reads every received document as rows of
"label | value" and looks for signals in the VALUES:

  A. a personal identifier of an employee (account, address, household member from the documents about them) appears
     in a document that is not about them: a possible path of money to the person;
  B. an exception field is filled: a field that is empty in most documents of its kind (or a known exception field of
     the document templates, from the Practice atlas) names an employee;
  C. one employee holds two or more roles in the documents of one entry, and that pair of roles is rare;
  D. an employee is named in the documents of an entry that, by the ledger, they neither prepared nor approved;
  E. a table in a document is empty, while in other documents of the same kind (and category) it is usually filled;
  X. documents of one entry disagree: the quantity of one item code differs between them; a purchase unit price is
     more than 5 % above the item master; the account paid differs from the counterparty's account in the master or
     invoice of the same response (no factoring or bank-change notice); or a supporting document (order, contract,
     receipt, delivery) is dated after the payment.
An employee is recognised by person ID, by full name, or by a title (or title + department) that only one person holds.

The output is leads for review, not findings and not names of wrongdoers. A person can be named only through the
review gate and the approval of an auditor. The module reads only documents already received: it does not decide
what to request, and it does not see a difference between amounts.

Python 3.9, standard library, no network. Off by default: it runs only with the `leads` command.

    python3 -m cortea_fraud_agent leads --records client/records --pbc client/pbc --ledger client/ledger.csv --out out/leads
"""
import argparse
import collections
import csv
import glob
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PRIOR = os.path.join(HERE, "models", "slot_prior_practice.json")
EMPTY = {"", "-", "none recorded", "none", "n/a", "not applicable", "no"}
PID = re.compile(r"\bp-\d{3,}\b")
ACCT = re.compile(r"\bACCT-\d{6,}\b")
ADDR = re.compile(r"\b\d{1,5} [A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+){0,2} (?:Street|Road|Lane|Avenue|Way|Plaza|Drive|Court|"
                  r"Boulevard|Square|Place|Row|Close|Terrace|Park|Quay|Hill)\b(?:; ?[A-Z][A-Za-z]+(?: [A-Z][A-Za-z]+){0,2})?")
HUMAN = re.compile(r"\b[A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+\b")
COMPANY = re.compile(r"\b[A-Z][A-Za-z&]+(?: [A-Z][A-Za-z&]+){0,3} (?:Inc|LLC|Ltd|Co|Corp|Corporation|Company|GmbH|AG|"
                     r"Agency|Group|Partners|Services|Consulting|Associates|Holdings|Architects|Counsel|Brokers)\b")
PARTY_LABEL = re.compile(r"name|payee|holder|beneficiary|supplier|vendor|customer|counterparty", re.I)
ACTION = re.compile(r"\b(by|as|from|override|overridden|waived|exception|manual|manually|approved|released|signed|"
                    r"counted|entered|keyed|changed|created|requested|accepted|onboarded|recorded|authori[sz]ed)\b", re.I)
SIGNAL_TEXT = {"A_identifier": "personal identifier in a document about someone else",
               "B_rare_field": "exception field names the person",
               "C_many_roles": "rare pair of roles held by one person on one entry",
               "D_not_in_ledger": "named in the documents, not preparer or approver in the ledger",
               "E_empty_table": "a table usually filled in documents of this kind is empty here",
               "X_cross_doc": "documents of one entry disagree (item quantity, price above the item master, account paid "
                              "against the master account, supporting document dated after the payment)"}


# ---------------------------------------------------------------- reading documents
def html_rows(s):
    s = re.sub(r"<(style|script).*?</\1>", "", s, flags=re.S | re.I)
    s = re.sub(r'<div class="lb">(.*?)</div>\s*<div class="vl">', r"\1 | ", s, flags=re.S)
    s = re.sub(r"</t[dh]>", " | ", s, flags=re.I)
    s = re.sub(r"</dt>", " | ", s, flags=re.I)
    s = re.sub(r"<(br|/tr|/p|/div|/h\d|/li|/dd|/dl|/table|/section|/header)[^>]*>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    out = []
    for line in s.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        line = re.sub(r"(\s*\|\s*)+$", "", line).strip()
        if line:
            out.append(line)
    return out


def pdf_rows(path):
    """PDF with a text layer, parser of the entities module. A scan without text gives no rows: a person reads it."""
    try:
        from .entities import parse_pdf_file
        lines, _needs_vision = parse_pdf_file(path)
    except Exception:
        return []
    return [re.sub(r"\s+", " ", x).strip() for x in lines if x and x.strip()]


def read_rows(path):
    low = path.lower()
    try:
        if low.endswith((".html", ".htm")):
            with open(path, encoding="utf-8", errors="replace") as fh:
                return html_rows(fh.read())
        if low.endswith(".csv"):
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                return [" | ".join(c.strip() for c in r) for r in csv.reader(fh) if r]
        if low.endswith((".txt", ".md")):
            with open(path, encoding="utf-8", errors="replace") as fh:
                return [x.strip() for x in fh.read().split("\n") if x.strip()]
        if low.endswith(".pdf"):
            return pdf_rows(path)
    except OSError:
        pass
    return []


def doc_kind(fname):
    m = re.match(r"([a-z_]+)", fname)
    return m.group(1).rstrip("_") if m else "?"


def norm_label(lab):
    lab = re.sub(r"[ .:]+$", "", re.sub(r"\s+", " ", lab)).strip()
    return re.sub(r"^\d+\s+", "", lab)[:60]


def split_row(row):
    """(label, value) of one row: "label | value" cells, or "Label: value"."""
    cells = [c.strip() for c in row.split(" | ")]
    if len(cells) >= 2:
        return cells, norm_label(cells[0]), " | ".join(cells[1:])
    mm = re.match(r"^([A-Za-z][A-Za-z /]{2,40}?)[ .]*: (.+)$", row)
    return cells, (norm_label(mm.group(1)) if mm else ""), (mm.group(2) if mm else row)


def is_empty(val):
    v = val.strip().lower()
    return v in EMPTY or bool(re.match(r"^(none recorded|-)(\s*\|\s*-)*$", v))


def load_staff(records):
    out = {}
    for p in glob.glob(os.path.join(records, "**", "*staff*.csv"), recursive=True):
        head = None
        with open(p, encoding="utf-8-sig", errors="replace") as fh:
            for r in csv.reader(fh):
                if head is None:
                    if any(c.strip().lower() in ("person id", "personid", "employee id") for c in r):
                        head = [c.strip() for c in r]
                    continue
                if r and PID.match(r[0]):
                    d = dict(zip(head, r))
                    name = d.get("Name") or d.get("Employee") or (r[2] if len(r) > 2 else "")
                    out[r[0]] = {"name": name.strip(), "title": d.get("Title", ""), "row": d}
    return out


def load_prior(path):
    prior, prior_lab = {}, {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for x in json.load(fh).get("slots", []):
                prior[(x["kind"], x["label"])] = x
                prior_lab.setdefault(x["label"], x)
    return prior, prior_lab


# ---------------------------------------------------------------- leads
def build_leads(records, pbc, ledger=None, prior_path=DEFAULT_PRIOR, rare=0.15, empty_fill=0.80):
    """Leads for review from all documents in <pbc>/docs. Returns {documents, kinds, unreadable, leads, summary,
    rare_fields}; summary is one row per person, strongest first."""
    staff = load_staff(records)
    name2pid = {v["name"]: k for k, v in staff.items() if v["name"]}
    name_re = re.compile("|".join(re.escape(n) for n in sorted(name2pid, key=len, reverse=True))) if name2pid else None
    # roles held by exactly one person in the whole staff: a title, or a (title, department) pair
    _by_t = collections.defaultdict(list)
    _by_td = collections.defaultdict(list)
    for _pid, _info in staff.items():
        _t = _info["row"].get("Title", "").strip().lower()
        _d = _info["row"].get("Department", "").strip().lower()
        if _t:
            _by_t[_t].append(_pid)
        if _t and _d:
            _by_td[(_t, _d)].append(_pid)
    uniq_title = {k: v[0] for k, v in _by_t.items() if len(v) == 1}
    uniq_title_re = (re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(uniq_title, key=len, reverse=True)) + r")\b",
                                re.I) if uniq_title else None)
    uniq_td_pairs = [(re.compile(r"\b" + re.escape(t) + r"\b", re.I),
                      re.compile(r"\b" + re.escape(d) + r"\b", re.I), v[0])
                     for (t, d), v in sorted(_by_td.items()) if len(v) == 1 and t not in uniq_title]

    doc_entries = collections.defaultdict(set)  # document -> entries whose PBC response holds it
    for fn in glob.glob(os.path.join(pbc, "pbc", "*.json")):
        try:
            with open(fn, encoding="utf-8") as fh:
                d = json.load(fh)
        except (ValueError, OSError):
            continue
        for x in d.get("documents", []) or []:
            if x.get("document_id"):
                doc_entries[x["document_id"]].add(os.path.basename(fn)[:-5])

    led = {}  # entry -> person IDs who prepared or approved it in the ledger
    if ledger and os.path.exists(ledger):
        want = set(e for s in doc_entries.values() for e in s)
        with open(ledger, encoding="utf-8-sig", newline="") as f:
            rd = csv.reader(f)
            head = next(rd)
            ix = {c: i for i, c in enumerate(head)}
            ei, pi, ai = ix.get("Entry number", 0), ix.get("Preparer ID"), ix.get("Approver ID")
            for r in rd:
                if r and r[ei] in want:
                    s = led.setdefault(r[ei], set())
                    for i in (pi, ai):
                        if i is not None and i < len(r) and r[i]:
                            s.add(r[i])

    def people_in(text):
        found = set(m.group(0) for m in PID.finditer(text) if m.group(0) in staff)
        if name_re:
            for m in name_re.finditer(text):
                found.add(name2pid[m.group(0)])
        if not found:
            if uniq_title_re:
                for m in uniq_title_re.finditer(text):
                    found.add(uniq_title[m.group(1).lower()])
            if not found:
                for _tr, _dr, _pid in uniq_td_pairs:
                    if _tr.search(text) and _dr.search(text):
                        found.add(_pid)
        return found

    # --- pass 1: facts
    facts = []  # (doc_id, fname, kind, subject_pid, label, value, row index)
    slot_total = collections.Counter()
    slot_filled = collections.Counter()
    kind_docs = collections.Counter()
    unreadable = collections.Counter()
    doc_meta = {}
    doc_kvs = collections.defaultdict(dict)
    doc_tables = collections.defaultdict(dict)  # did -> {table header: filled}
    for path in sorted(glob.glob(os.path.join(pbc, "docs", "*__*"))):
        base = os.path.basename(path)
        did, fname = base.split("__", 1)
        kind = doc_kind(fname)
        rows = read_rows(path)
        if not rows:
            unreadable[kind] += 1
            continue
        kind_docs[kind] += 1
        m = PID.search(fname)
        subj = m.group(0) if m and m.group(0) in staff else None
        doc_meta[did] = (fname, kind, subj)
        seen_lab = set()
        hdr = None
        hdr_cols = 0
        for ri, row in enumerate(rows):
            cells = [c.strip() for c in row.split(" | ")]
            if len(cells) >= 2 and all(c.lower() in EMPTY for c in cells):
                if hdr and hdr not in doc_tables[did]:
                    doc_tables[did][hdr] = False
                facts.append((did, fname, kind, subj, "", row, ri))
                continue
            # a table row: its label is the first header cell, not the date or number in the first column
            if len(cells) >= 3:
                if hdr is None or (len(cells) != hdr_cols and not any(re.search(r"\d", c) for c in cells)):
                    if not any(re.search(r"\d", c) for c in cells):
                        hdr = norm_label(cells[0])
                        hdr_cols = len(cells)
                        doc_tables[did].setdefault(hdr, False)
                    else:
                        hdr = None
                        hdr_cols = 0
                elif hdr:
                    doc_tables[did][hdr] = True
            else:
                hdr = None
                hdr_cols = 0
            if len(cells) >= 3 and hdr and re.match(r"^(\d{4}-\d\d-\d\d|\d\d/\d\d/\d{4}|GJ-|\d+$)", cells[0]):
                doc_tables[did][hdr] = True
                facts.append((did, fname, kind, subj, "[table] " + hdr, row, ri))
                continue
            if len(cells) >= 2:
                lab, val = norm_label(cells[0]), " | ".join(cells[1:])
            else:
                mm = re.match(r"^([A-Za-z][A-Za-z /]{2,40}?)[ .]*:\s*(?!//)(.+)$", row)
                lab, val = (norm_label(mm.group(1)), mm.group(2)) if mm else ("", row)
            if lab and lab not in doc_kvs[did]:
                doc_kvs[did][lab] = val.strip()
            if lab and (kind, lab) not in seen_lab:
                seen_lab.add((kind, lab))
                slot_total[(kind, lab)] += 1
                if not is_empty(val):
                    slot_filled[(kind, lab)] += 1
            facts.append((did, fname, kind, subj, lab, val, ri))

    # --- personal identifiers: from documents whose file name carries the person's ID
    ident = collections.defaultdict(lambda: collections.defaultdict(set))  # pid -> kind -> values
    for did, fname, kind, subj, lab, val, ri in facts:
        if not subj:
            continue
        for m in ACCT.finditer(val):
            ident[subj]["account"].add(m.group(0))
        for m in ADDR.finditer(val):
            ident[subj]["address"].add(m.group(0))
        own = staff[subj]["name"]
        for m in HUMAN.finditer(val):
            nm = m.group(0)
            if nm != own and nm not in name2pid:
                ident[subj]["household"].add(nm)
    owners = collections.defaultdict(set)  # (kind, value) -> whose
    for pid, d in ident.items():
        for k, vals in d.items():
            for v in vals:
                owners[(k, v)].add(pid)

    # The person's identifier next to their own name (their payslip, statement, account card) is an open record,
    # not a hidden link. "Next to" is within two rows: the person named elsewhere in the document as the one who acted
    # (who keyed the payee account) does not cancel the link.
    doc_people = collections.defaultdict(lambda: collections.defaultdict(list))
    for did, fname, kind, subj, lab, val, ri in facts:
        for pid in people_in(val):
            doc_people[did][pid].append(ri)
    # an identifier shared by many people (the company's own account or address) is not personal
    owners = {k: v for k, v in owners.items() if len(v) <= 3}
    rows_of = collections.defaultdict(dict)
    for did, fname, kind, subj, lab, val, ri in facts:
        rows_of[did][ri] = (lab, val)

    def other_party_near(did, ri, pid):
        own = staff[pid]["name"]
        for r in range(ri - 2, ri + 3):
            lv = rows_of[did].get(r)
            if not lv:
                continue
            lab, val = lv
            if own and own in val:
                return False
            if COMPANY.search(val):
                return True
            if any(m.group(0) != own for m in HUMAN.finditer(val)):
                return True
            if PARTY_LABEL.search(lab) and val.strip().lower() not in EMPTY and not ACCT.fullmatch(val.strip()):
                return True
        return False

    # exception fields of the templates known from Practice (the document type may be named differently, so the label
    # alone is matched too)
    prior, prior_lab = load_prior(prior_path)

    # --- pass 2: signals
    leads = []
    per_entry_roles = collections.defaultdict(lambda: collections.defaultdict(set))  # entry -> pid -> {(kind, label)}
    for did, fname, kind, subj, lab, val, ri in facts:
        ents = sorted(doc_entries.get(did, []))
        # A. a document about someone else holds the person's identifier
        for k, rx in (("account", ACCT), ("address", ADDR), ("household", HUMAN)):
            for m in rx.finditer(val):
                for pid in owners.get((k, m.group(0)), ()):
                    if pid == subj:
                        continue
                    named = doc_people[did].get(pid, ())
                    if named:
                        # the person is named in the document. The link is hidden only if ANOTHER party (payee,
                        # holder) stands next to the identifier and the person is named elsewhere (as the one who acted)
                        if any(abs(r - ri) <= 2 for r in named) or not other_party_near(did, ri, pid):
                            continue
                    share = len(owners[(k, m.group(0))])
                    leads.append({"signal": "A_identifier", "pid": pid, "entries": ents, "doc": did, "file": fname,
                                  "label": lab, "value": m.group(0), "what": k,
                                  "score": round({"account": 1.0, "household": 0.9, "address": 0.6}[k] / share, 2)})
        if subj:
            continue
        ppl = people_in(val)
        if not ppl:
            continue
        tot = slot_total.get((kind, lab), 0)
        fill = slot_filled.get((kind, lab), 0) / tot if tot else 1.0
        for pid in ppl:
            for e in ents:
                per_entry_roles[e][pid].add((kind, lab))
            # B0. a known exception field is filled: with 5-30 documents the sample cannot show rarity
            pr = prior.get((kind, lab)) or prior_lab.get(lab)
            if lab and pr and not (tot >= 10 and fill <= rare):
                leads.append({"signal": "B_rare_field", "pid": pid, "entries": ents, "doc": did, "file": fname, "label": lab,
                              "value": val[:120], "what": "exception field of the template: filled in %d of %d in Practice%s" % (
                                  pr["filled"], pr["docs"], ", never used there" if not pr["filled"] else ""),
                              "score": 0.9 if not pr["filled"] else (0.8 if pr.get("forced") else
                                                                     round(0.85 - 0.5 * pr["filled"] / max(1, pr["docs"]), 2))})
            # B. a rare field in these documents
            if lab and tot >= 10 and fill <= rare:
                leads.append({"signal": "B_rare_field", "pid": pid, "entries": ents, "doc": did, "file": fname, "label": lab,
                              "value": val[:120], "what": "%s: field filled in %d of %d" % (kind, slot_filled[(kind, lab)], tot),
                              "score": round(0.5 + 0.4 * (1 - fill / max(rare, 1e-9)), 2)})
    # C. one person in two roles on one entry, only when that pair of roles is rare: "prepared + keyed the account" is
    # normal for an accountant, "ordered + accepted" by one person is not
    pair_same = collections.Counter()
    pair_any = collections.Counter()
    for e, roles in per_entry_roles.items():
        labs_all = sorted(set(lb for labs in roles.values() for _, lb in labs if lb))
        for i in range(len(labs_all)):
            for j in range(i + 1, len(labs_all)):
                pair_any[(labs_all[i], labs_all[j])] += 1
        for pid, labs in roles.items():
            d = sorted(set(lb for _, lb in labs if lb))
            for i in range(len(d)):
                for j in range(i + 1, len(d)):
                    pair_same[(d[i], d[j])] += 1
    for e, roles in per_entry_roles.items():
        for pid, labs in roles.items():
            distinct = sorted(set(lb for _, lb in labs if lb))
            rare_pairs = []
            for i in range(len(distinct)):
                for j in range(i + 1, len(distinct)):
                    pr = (distinct[i], distinct[j])
                    if pair_any[pr] >= 10 and pair_same[pr] <= rare * pair_any[pr]:
                        rare_pairs.append("%s + %s (%d of %d)" % (pr[0], pr[1], pair_same[pr], pair_any[pr]))
            if rare_pairs:
                leads.append({"signal": "C_many_roles", "pid": pid, "entries": [e], "doc": "", "file": "",
                              "label": "; ".join(rare_pairs)[:200], "value": "", "what": "rare pair of roles held by one person",
                              "score": round(min(0.9, 0.5 + 0.1 * len(rare_pairs)), 2)})
            if led and e in led and pid not in led[e]:
                leads.append({"signal": "D_not_in_ledger", "pid": pid, "entries": [e], "doc": "", "file": "",
                              "label": "; ".join(distinct)[:160], "value": "",
                              "what": "neither prepared nor approved the entry in the ledger", "score": 0.2})

    # E. an empty table in a document, while in other documents of this kind (and category) it is usually filled.
    # No label or kind names needed: a category (goods / services, say) is found by a gap in fill rates (>=70% vs <=10%).
    kh_docs = collections.defaultdict(list)
    for did, (fname, kind, subj) in doc_meta.items():
        if subj:
            continue
        for hdr, is_filled in doc_tables.get(did, {}).items():
            kh_docs[(kind, hdr)].append((did, is_filled))
    for (kind, hdr), items in sorted(kh_docs.items()):
        if not any(not fl for _, fl in items) or not any(fl for _, fl in items):
            continue
        # does a categorical field split the documents into usually filled (>=70%) and usually empty (<=10%)?
        kv_counts = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
        for did, is_filled in items:
            for lab, val in doc_kvs.get(did, {}).items():
                vlow = val.strip().lower()
                if not vlow or len(vlow) > 30 or vlow in EMPTY or re.search(r"\d", vlow) or people_in(val):
                    continue
                kv_counts[lab][vlow][0 if is_filled else 1] += 1
        split_lab, best_gap = None, 0.0
        for lab, vmap in kv_counts.items():
            if not (2 <= len(vmap) <= 8):
                continue
            rates = [fl / (fl + em) for fl, em in vmap.values() if fl + em >= 2]
            if len(rates) >= 2 and max(rates) >= 0.70 and min(rates) <= 0.10:
                gap = max(rates) - min(rates)
                if gap > best_gap:
                    best_gap, split_lab = gap, lab
        groups = collections.defaultdict(list)
        for did, is_filled in items:
            cat = doc_kvs.get(did, {}).get(split_lab, "").strip().lower() if split_lab else ""
            groups[cat].append((did, is_filled))
        for cat, grp in groups.items():
            filled_n = sum(1 for _, fl in grp if fl)
            tot_n = len(grp)
            if filled_n == 0 or filled_n == tot_n or tot_n < 2:
                continue
            loo = filled_n / (tot_n - 1)  # leave-one-out fill rate of the other documents
            if loo < empty_fill:
                continue
            sc = round(0.65 + 0.20 * min(1.0, (loo - 0.70) / 0.30), 2)
            ctx = "%s=%s" % (split_lab, cat) if split_lab and cat else kind
            for did, is_filled in grp:
                if is_filled:
                    continue
                fname, _, _ = doc_meta[did]
                ents = sorted(doc_entries.get(did, []))
                for pid in sorted(doc_people.get(did, ())):
                    leads.append({"signal": "E_empty_table", "pid": pid, "entries": ents, "doc": did, "file": fname,
                                  "label": "[table] " + hdr, "value": "",
                                  "what": "%s: empty table, filled in %d of %d other documents (%.0f%%)" % (
                                      ctx, filled_n, tot_n - 1, 100 * loo),
                                  "score": sc})

    # X. documents of one entry compared with each other (the other signals read one document at a time). On the 923
    # Practice responses: the quantity of one item code differs between documents in 0 responses; a purchase unit price
    # more than 5 % above the item master in 3, two of them fictitious invoices.
    ITEM = re.compile(r"^(?:[A-Z]{1,3}\d{2,6}-\d{2}|[A-Z]-\d{2})$")
    std = {}  # item code -> standard price from the item master in records/
    for pth in glob.glob(os.path.join(records, "**", "*.csv"), recursive=True):
        if "item" not in os.path.basename(os.path.dirname(pth)).lower() + os.path.basename(pth).lower():
            continue
        try:
            with open(pth, encoding="utf-8-sig", errors="replace") as fh:
                for r in csv.reader(fh):
                    if len(r) >= 4 and ITEM.match(r[0].strip()):
                        for c in r[2:]:
                            try:
                                std[r[0].strip()] = float(c.replace(",", ""))
                                break
                            except ValueError:
                                continue
        except OSError:
            pass

    def nums(cells):
        out = []
        for c in cells:
            m = re.match(r"^\$?\s*([\d,]+(?:\.\d+)?)", c.strip())
            if m:
                try:
                    out.append(float(m.group(1).replace(",", "")))
                except ValueError:
                    pass
        return out

    item_qty = collections.defaultdict(lambda: collections.defaultdict(dict))  # entry -> item -> kind -> (qty, did, file)
    for did, fname, kind, subj, lab, val, ri in facts:
        if not ITEM.match(lab):
            continue
        cells = [c.strip() for c in val.split(" | ")]
        n = nums(cells[1:]) if len(cells) > 1 else []
        if not n:
            continue
        ents = sorted(doc_entries.get(did, []))
        for e in ents:
            item_qty[e][lab][kind] = (n[0], did, fname)
        # a "quantity | price | amount" row: amount = quantity x price (otherwise it is not an order or invoice line)
        if (len(n) >= 3 and abs(n[0] * n[1] - n[2]) <= 0.01 * max(1.0, n[2]) and lab in std and std[lab] > 0
                and not re.search(r"sales|customer", kind, re.I)):
            ratio = n[1] / std[lab]
            if 1.05 < ratio < 20:
                for pid in doc_people[did]:
                    leads.append({"signal": "X_cross_doc", "pid": pid, "entries": ents, "doc": did, "file": fname,
                                  "label": lab, "value": "unit price %.2f vs master %.2f" % (n[1], std[lab]),
                                  "what": "purchase price %.0f %% above the item master" % (100 * (ratio - 1)),
                                  "score": round(min(0.85, 0.6 + ratio - 1), 2)})
    for e, items in item_qty.items():
        for item, kd in items.items():
            qs = set(v[0] for v in kd.values())
            if len(qs) > 1:
                ppl = set()
                for (_, did, _) in kd.values():
                    ppl |= set(doc_people[did]) if did in doc_people else set()
                for pid in ppl:
                    leads.append({"signal": "X_cross_doc", "pid": pid, "entries": [e], "doc": "", "file": "", "label": item,
                                  "value": "; ".join("%s: %g" % (k, v[0]) for k, v in sorted(kd.items()))[:160],
                                  "what": "quantity of one item code differs between the documents", "score": 0.85})

    # X_a. the account in a payment document differs from the counterparty's account in the master or invoice of the
    # same response (unless the response holds a factoring / assignment notice or a confirmed bank change)
    PAY_ACCT_KIND = re.compile(r"payment_instruction|wire_instruction|payment_confirmation|wire_transfer|payment_advice|"
                               r"remittance|disbursement", re.I)
    REF_ACCT_KIND = re.compile(r"vendor_master|supplier_master|supplier_invoice|payee_setup|vendor_setup", re.I)
    BANK_NOTICE_RE = re.compile(r"factoring|ucc[\s-]*(?:1|assignment|filing)|notarized\s+assignment|assigned\s+to\s+a\s+factor|"
                                r"treasury\s+verif|bank_change_notice", re.I)
    entry_dids_a = collections.defaultdict(set)
    for did, ents in doc_entries.items():
        if did in doc_meta and not doc_meta[did][2]:
            for e in ents:
                entry_dids_a[e].add(did)
    doc_accts = collections.defaultdict(set)
    doc_has_notice = set()
    for did, fname, kind, subj, lab, val, ri in facts:
        if subj:
            continue
        for m in ACCT.finditer(val):
            doc_accts[did].add(m.group(0))
        if BANK_NOTICE_RE.search(val) or BANK_NOTICE_RE.search(lab):
            doc_has_notice.add(did)
    for e, dids in sorted(entry_dids_a.items()):
        if any(d in doc_has_notice for d in dids):
            continue
        pay_accts = set()
        ref_docs = []
        for did in dids:
            fname, kind, _ = doc_meta[did]
            ac = doc_accts.get(did)
            if not ac:
                continue
            if PAY_ACCT_KIND.search(kind):
                pay_accts |= ac
            elif REF_ACCT_KIND.search(kind):
                ref_docs.append((kind, fname, ac))
        if pay_accts and ref_docs:
            mism = [(k, fn, ac) for k, fn, ac in ref_docs if not (pay_accts & ac)]
            if mism:
                ppl = set()
                for did in dids:
                    ppl |= set(doc_people[did]) if did in doc_people else set()
                k0, _, ac0 = mism[0]
                for pid in sorted(ppl):
                    leads.append({"signal": "X_cross_doc", "pid": pid, "entries": [e], "doc": "", "file": "",
                                  "label": "acct_mismatch",
                                  "value": ("pay %s vs %s %s" % (",".join(sorted(pay_accts)), k0, ",".join(sorted(ac0))))[:160],
                                  "what": "account paid differs from the counterparty's account, no factoring or bank-change notice",
                                  "score": 0.85})

    # X_b. dates in one response out of order: a supporting document (order, contract, receipt, delivery) is dated
    # strictly after the payment
    PAY_DATE_KIND = PAY_ACCT_KIND
    SUPP_DATE_KIND = re.compile(r"purchase_order|contract|msa|goods_receipt|grn|delivery_note|dispatch_record|acceptance", re.I)
    PAY_DATE_RE = re.compile(r"(?:payment\s+date|value\s+date|settlement\s+date|paid\s+on|wire\s+date|transfer\s+date)\b"
                             r"[^0-9]{0,20}(20\d{2}-\d{2}-\d{2})", re.I)
    SUPP_DATE_RE = re.compile(r"(?:order\s+date|po\s+date|contract\s+date|signed\s*(?:on|date)?|effective\s+date|accepted\s+on|"
                              r"receipt\s+date|received\s+on|delivery\s+date|shipped\s+on|dispatch\s+date|issue\s+date)\b"
                              r"[^0-9]{0,25}(20\d{2}-\d{2}-\d{2})", re.I)
    PLAIN_DATE_LAB = re.compile(r"^(?:date|dated)$", re.I)
    ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
    doc_pay_dates = collections.defaultdict(list)
    doc_supp_dates = collections.defaultdict(list)
    for did, fname, kind, subj, lab, val, ri in facts:
        if subj:
            continue
        row_txt = (lab + " | " + val) if lab else val
        if PAY_DATE_KIND.search(kind):
            for m in PAY_DATE_RE.finditer(row_txt):
                doc_pay_dates[did].append((m.group(1), kind, fname))
            if PLAIN_DATE_LAB.match(lab):
                for m in ISO_DATE_RE.finditer(val):
                    doc_pay_dates[did].append((m.group(1), kind, fname))
        if SUPP_DATE_KIND.search(kind):
            for m in SUPP_DATE_RE.finditer(row_txt):
                doc_supp_dates[did].append((m.group(1), kind, fname))
            if PLAIN_DATE_LAB.match(lab):
                for m in ISO_DATE_RE.finditer(val):
                    doc_supp_dates[did].append((m.group(1), kind, fname))
    for e, dids in sorted(entry_dids_a.items()):
        pds = [x for d in dids for x in doc_pay_dates.get(d, ())]
        sds = [x for d in dids for x in doc_supp_dates.get(d, ())]
        if pds and sds:
            min_p = min(pds, key=lambda x: x[0])
            max_s = max(sds, key=lambda x: x[0])
            if max_s[0] > min_p[0]:
                ppl = set()
                for did in dids:
                    ppl |= set(doc_people[did]) if did in doc_people else set()
                for pid in sorted(ppl):
                    leads.append({"signal": "X_cross_doc", "pid": pid, "entries": [e], "doc": "", "file": "",
                                  "label": "date_inversion",
                                  "value": ("%s %s > %s %s" % (max_s[1], max_s[0], min_p[1], min_p[0]))[:160],
                                  "what": "supporting document dated after the payment", "score": 0.85})

    # --- one row per person: strongest when "acted + path of money" meet on the related entries
    by_pid = collections.defaultdict(lambda: collections.defaultdict(list))
    for lead in leads:
        by_pid[lead["pid"]][lead["signal"]].append(lead)
    summary = []
    for pid, sig in by_pid.items():
        a_best = max((x["score"] for x in sig.get("A_identifier", [])), default=0)
        b_best = max((x["score"] for x in sig.get("B_rare_field", [])), default=0)
        c_best = max((x["score"] for x in sig.get("C_many_roles", [])), default=0)
        e_best = max((x["score"] for x in sig.get("E_empty_table", [])), default=0)
        x_best = max((x["score"] for x in sig.get("X_cross_doc", [])), default=0)
        d_n = len(set(e for x in sig.get("D_not_in_ledger", []) for e in x["entries"]))
        act = max(b_best, c_best, e_best, x_best)
        score = round(a_best + act + (0.5 if a_best >= 0.5 and act >= 0.5 else 0) + min(0.2, 0.01 * d_n), 2)
        ents = sorted(set(e for s in ("A_identifier", "B_rare_field", "C_many_roles", "E_empty_table", "X_cross_doc") for x in sig.get(s, [])
                          for e in x["entries"]))
        summary.append({"pid": pid, "name": staff.get(pid, {}).get("name", "?"), "title": staff.get(pid, {}).get("title", ""),
                        "score": score, "money_path": a_best, "action": act,
                        "A": len(sig.get("A_identifier", [])), "B": len(sig.get("B_rare_field", [])),
                        "C": len(sig.get("C_many_roles", [])), "E": len(sig.get("E_empty_table", [])),
                        "X": len(sig.get("X_cross_doc", [])), "D_entries": d_n, "entries": ents[:40]})
    summary.sort(key=lambda r: -r["score"])
    rare_fields = []
    for (kind, lab), tot in sorted(slot_total.items()):
        fl = slot_filled.get((kind, lab), 0)
        if tot >= 10 and 0 < fl <= rare * tot:
            rare_fields.append({"kind": kind, "label": lab, "filled": fl, "docs": tot})
    return {"documents": sum(kind_docs.values()), "kinds": dict(kind_docs), "unreadable": dict(unreadable),
            "people_with_identifiers": len(ident), "rare": rare, "leads": leads, "summary": summary,
            "rare_fields": rare_fields}


# ---------------------------------------------------------------- atlas of template fields
def build_atlas(records, pbc, max_fill=0.3):
    """All fields of all document templates in <pbc>/docs with their fill rate. Fields filled in at most `max_fill`
    of their documents are candidate exception fields; a reviewer selects the prior from them (the shipped prior
    was selected this way from Practice)."""
    staff = load_staff(records)
    name2pid = {v["name"]: k for k, v in staff.items() if v["name"]}
    name_re = re.compile("|".join(re.escape(n) for n in sorted(name2pid, key=len, reverse=True))) if name2pid else None

    def people(text):
        s = set(m.group(0) for m in PID.finditer(text) if m.group(0) in staff)
        if name_re:
            s |= set(name2pid[m.group(0)] for m in name_re.finditer(text))
        return s

    slot = collections.defaultdict(lambda: {"docs": 0, "filled": 0, "people": collections.Counter()})
    kinds = collections.Counter()
    for path in sorted(glob.glob(os.path.join(pbc, "docs", "*__*"))):
        fname = os.path.basename(path).split("__", 1)[1]
        kind = doc_kind(fname)
        rows = read_rows(path)
        if not rows:
            continue
        kinds[kind] += 1
        msub = PID.search(fname)
        subj = msub.group(0) if msub else None
        seen = set()
        prev_first, prev_cells_n = None, 0
        for row in rows:
            cells, lab, val = split_row(row)
            # a table: "None recorded | - | -" under a header row is an empty table, a row of the same width a filled one
            if cells[0].lower() == "none recorded" and prev_first:
                key = (kind, "[table] " + prev_first)
                if key not in seen:
                    seen.add(key)
                    slot[key]["docs"] += 1
            elif prev_first and len(cells) >= 2 and (kind, "[table] " + prev_first) not in seen \
                    and prev_cells_n == len(cells) and not lab.lower().startswith("none"):
                key = (kind, "[table] " + prev_first)
                seen.add(key)
                slot[key]["docs"] += 1
                slot[key]["filled"] += 1
                for p in people(row):
                    if p != subj:
                        slot[key]["people"][p] += 1
            prev_first, prev_cells_n = (norm_label(cells[0]) if len(cells) >= 2 else None), len(cells)
            if not lab or (kind, lab) in seen or re.match(r"^\d{4}-\d\d-\d\d|^\d+$|^GJ-|^[A-Z]{1,3}\d", lab):
                continue
            seen.add((kind, lab))
            s = slot[(kind, lab)]
            s["docs"] += 1
            if is_empty(val):
                continue
            s["filled"] += 1
            for p in people(val):
                if p != subj:
                    s["people"][p] += 1
    out = []
    for (kind, lab), s in sorted(slot.items()):
        if s["docs"] < 3 or s["filled"] / s["docs"] > max_fill:
            continue
        out.append({"kind": kind, "label": lab, "docs": s["docs"], "filled": s["filled"],
                    "fill": round(s["filled"] / s["docs"], 3), "people_named": sum(s["people"].values()),
                    "action_like": bool(ACTION.search(lab))})
    return {"kinds": dict(kinds), "slots": out}


# ---------------------------------------------------------------- output
def _md(text):
    """A value from client documents as plain text in a Markdown table: no HTML, no column breaks."""
    return html.escape(str(text or ""), quote=False).replace("|", "\\|").replace("\n", " ")


def write_outputs(out, res, top=40):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "leads.json"), "w", encoding="utf-8") as fh:
        json.dump({"kind": "leads for review", "note": "Leads, not findings. A person is named only through the "
                   "review gate and the approval of an auditor.", **res}, fh, ensure_ascii=False)
    with open(os.path.join(out, "leads.md"), "w", encoding="utf-8") as f:
        f.write("# Leads for review (not findings)\n\n")
        f.write("Leads from the received PBC documents, read by their values. A lead is not a finding: a person is named "
                "only through the review gate and the approval of an auditor.\n\n")
        f.write("Documents read: %d, kinds: %d; not read (scans, empty): %s\n\n" % (
            res["documents"], len(res["kinds"]), res["unreadable"] or "none"))
        f.write("| # | Employee | Title | Score | Money path (A) | Action (B, C, E, X) | A | B | C | E | X | D | Entries |\n"
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
        for i, r in enumerate(res["summary"][:top], 1):
            f.write("| %d | %s (%s) | %s | %.2f | %.2f | %.2f | %d | %d | %d | %d | %d | %d | %s |\n" % (
                i, _md(r["name"]), _md(r["pid"]), _md(r["title"]), r["score"], r["money_path"], r["action"], r["A"], r["B"],
                r["C"], r["E"], r["X"], r["D_entries"], _md(", ".join(r["entries"][:4]))))
        f.write("\nSignals: " + "; ".join("%s = %s" % (k[0], v) for k, v in SIGNAL_TEXT.items()) + ".\n")
        f.write("\n## Rare fields (filled in at most %.0f %% of their documents)\n\n" % (100 * res["rare"]))
        for x in res["rare_fields"]:
            f.write("- %s · \"%s\": %d of %d\n" % (_md(x["kind"]), _md(x["label"]), x["filled"], x["docs"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent leads",
                                 description="Leads for review from received PBC documents of any layout (not findings).")
    ap.add_argument("--records", required=True)
    ap.add_argument("--pbc", required=True, help="folder with pbc/<entry>.json and docs/<document_id>__<file>")
    ap.add_argument("--ledger", default=None, help="ledger CSV, for signal D (named in documents, not in the ledger)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rare", type=float, default=0.15, help="a field is rare when filled in at most this share")
    ap.add_argument("--empty-fill", type=float, default=0.80,
                    help="signal E: how often the other documents of the kind must have the table filled")
    ap.add_argument("--prior", default=DEFAULT_PRIOR,
                    help="atlas of known exception fields (default: Practice); 'none' to switch it off")
    ap.add_argument("--atlas-out", default=None,
                    help="also write candidate exception fields of these documents (JSON) for a reviewer to select")
    a = ap.parse_args(argv)
    prior = None if (a.prior or "").lower() == "none" else a.prior
    res = build_leads(a.records, a.pbc, ledger=a.ledger, prior_path=prior, rare=a.rare, empty_fill=a.empty_fill)
    write_outputs(a.out, res)
    if a.atlas_out:
        with open(a.atlas_out, "w", encoding="utf-8") as fh:
            json.dump(build_atlas(a.records, a.pbc), fh, ensure_ascii=False, indent=1)
    sys.stdout.write("leads for review: documents %d, kinds %d, leads %d, people with leads %d -> %s\n" % (
        res["documents"], len(res["kinds"]), len(res["leads"]), len(res["summary"]), os.path.join(a.out, "leads.md")))
    for i, r in enumerate(res["summary"][:15], 1):
        sys.stdout.write("%2d %-24s %-28s score %.2f  money %.2f  action %.2f  A%d B%d C%d E%d X%d D%d\n" % (
            i, r["name"], r["title"][:28], r["score"], r["money_path"], r["action"], r["A"], r["B"], r["C"], r["E"],
            r["X"], r["D_entries"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
