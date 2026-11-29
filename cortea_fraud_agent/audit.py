"""Core engine: ledger + company records (+ optional PBC documents) -> engagement.json.

    python3 -m cortea_fraud_agent run --ledger ledger.csv --records records/ --out out/ [--pbc pbc_documents/]

Output: <out>/engagement.json, the working-papers file the local UI reads.

The core runs without AI and without network access. Python 3.9 standard library only.
Benefit rule: a beneficiary is named ONLY when a PBC document ties the money to an account of that person or of
their household (account holder, personnel file, payslip, bank-detail change history). A control breach without such
a link stays a finding with no beneficiary.
"""
import collections
import csv
import datetime as dt
import glob
import html
import json
import os
import re
import sys
import tempfile
import time

from . import detectors as D
from . import detectors_extra as DX
from .ledger_lib import load_ledger, read_table, Company, backfill_ids

EXTRA = list(DX.ALL_EXTRA)  # schemes 6, 7, 9, 10, 11, 12 and the AP -> wire shift

TOOL_VERSION = "0.1.0"
SCHEMES = {1: "Supplier owned by an employee", 2: "Invoice paid twice / into another account",
           3: "Inflated expense claims", 4: "Supplier nobody can find", 5: "Payroll to someone who isn't there",
           6: "Purchases split under a limit", 7: "Prices drifting up", 8: "Sales booked in the wrong period",
           9: "Stock or assets disappearing", 10: "Stock counted but not there", 11: "Costs recorded as assets",
           12: "Sales that aren't real"}
DETECTOR_SCHEME = {"duplicate_payment": 2, "duplicate_payment_supplier": 2, "offbook_payee": 4, "self_approval": 4,
                   "over_limit": 4, "early_payment": 1, "supplier_interest": 1, "expense_claims": 3,
                   "payroll_ghost": 5, "payroll_spike": 5, "split_purchase": 6, "price_drift": 7,
                   "revenue_cutoff": 8, "inventory_adjust": 10, "capitalisation": 11,
                   "ap_to_wire_shift": 4, "split_purchase_v2": 6, "price_drift_v2": 7, "stock_disappear": 9,
                   "phantom_stock_count": 10, "cost_capitalization_v2": 11, "roundtrip_sales": 12}


# ---------------------------------------------------------------- PBC documents
def _pdf_text(path):
    """Text of a PDF with a text layer, standard library only (parser of the entities module). A scan without a text
    layer gives an empty string: a person reads that document."""
    try:
        from .entities import parse_pdf_file
        lines, _needs_vision = parse_pdf_file(path)
    except Exception:
        return ""
    return "\n".join(re.sub(r"[ \t]+", " ", x).strip() for x in lines if x and x.strip())


def _text(path):
    if path.lower().endswith(".pdf"):
        return _pdf_text(path)
    with open(path, encoding="utf-8", errors="replace") as fh:
        t = fh.read()
    if path.endswith(".html"):
        t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.S)
        t = re.sub(r"<br\s*/?>|</(p|div|tr|h\d|li|td|th)>", "\n", t)
        t = re.sub(r"<[^>]+>", " ", t)
        t = html.unescape(t)
    t = re.sub(r"[ \t]+", " ", t)
    return "\n".join(x.strip() for x in t.splitlines() if x.strip())


def _after(text, label):
    """Value after a label line (HTML: label and value on adjacent lines or on one line)."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln == label and i + 1 < len(lines):
            return lines[i + 1]
        if ln.startswith(label + " "):
            # dot-leader layout ("Account holder .... : Leslie P. Langley"): without this the holder was read as
            # ".... : name" and the household link was lost
            return re.sub(r"^\.{2,}\s*:\s*", "", ln[len(label) + 1:].strip())
    return None


class Docs(object):
    """Facts from the PBC documents folder: account holders, personnel files, account changes, bank notices."""

    def __init__(self, cache_dir):
        self.cache = cache_dir
        self.by_tx = {}           # tx -> [(document_id, filename)]
        self.doc_tx = {}          # document_id -> tx
        self.tx_accts = collections.defaultdict(set)  # tx -> {ACCT-...} from the entry's PBC documents and statements
        self.holder = {}          # account -> (holder, address, document_id)
        self.signatory = {}       # account -> (signatory, document_id)
        self.payee_setup = {}     # account -> dict(name, first_payment, keyed_by, document_id)
        self.person = {}          # pid -> dict(name, home, accounts{acct: document_id}, household[(name, rel, addr)], document_id)
        self.bank_notice = []     # dict(supplier, account, by_name, by_pid, at, document_id)
        self.unavailable = {}
        self.payslips = []        # dict(pid, account, document_id)
        self.created = {}         # pid -> (by_name, by_pid, at, document_id): who created the employee record
        self.bank_hist = collections.defaultdict(set)  # pid -> accounts from the bank-detail change history
        self.bank_hist_old = collections.defaultdict(set)  # pid -> accounts the employee moved away from (old ones)
        self.registry = {}        # entity -> {"owners": [(name, pct)], "document_id": did}
        self.acted = collections.defaultdict(set)  # supplier id or name -> pids who onboarded, ordered or received
        self.signed_no_stores = collections.defaultdict(set)  # supplier id or name -> pids who signed for goods stores never logged
        self.vendor_changed_to = set()  # accounts a supplier's bank details were changed to (vendor_change_history)
        self.self_receipts = []  # receipts "accepted by the person, stores never logged": {pid, supplier, sid, n, document_id}
        self.claims = {}          # claim key -> dict(pid, name, claim, account, adjust, lines[(n, merchant, claimed)], document_id)
        self.receipts = {}        # (claim key from the file name, n) -> (total, receipt_no, document_id)
        if not cache_dir or not os.path.isdir(os.path.join(cache_dir, "pbc")):
            return
        for f in glob.glob(os.path.join(cache_dir, "pbc", "*.json")):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    d = json.load(fh)
                tx = ((d.get("resolved_scope") or {}).get("transaction_ids") or [os.path.basename(f)[:-5]])[0]
                dl = [x for x in d.get("documents", []) if isinstance(x, dict) and x.get("document_id") and x.get("filename")]
            except (OSError, ValueError, AttributeError, TypeError, IndexError) as ex:
                sys.stderr.write("skipped unreadable PBC response %s: %r\n" % (os.path.basename(f), ex))
                continue
            self.by_tx[tx] = [(x["document_id"], x["filename"]) for x in dl]
            self.unavailable[tx] = d.get("unavailable", [])
            for x in dl:
                self.doc_tx.setdefault(x["document_id"], tx)
                fn = x.get("filename") or ""
                if fn.startswith(("payee_setup-", "account_holder-")):
                    m = re.search(r"(ACCT-\d+)", fn)
                    if m:
                        self.tx_accts[tx].add(m.group(1))
        for path in sorted(glob.glob(os.path.join(cache_dir, "docs", "*"))):
            base = os.path.basename(path)
            if "__" not in base or base.lower().endswith((".jpg", ".png", ".jpeg")):
                continue
            did, fname = base.split("__", 1)
            try:
                t = _text(path)
            except OSError:
                continue
            if not t:
                continue  # a scan without text
            if fname.startswith("account_holder-"):
                acct = fname[len("account_holder-"):].rsplit(".", 1)[0]
                self.holder[acct] = (_after(t, "Account holder"), _after(t, "Holder address"), did)
                sig = _after(t, "Authorized signatory") or _after(t, "Authorised signatory") or _after(t, "Signatory")
                if sig and "none recorded" not in sig.lower():
                    self.signatory[acct] = (sig, did)
            elif fname.startswith("payee_setup-"):
                acct = fname[len("payee_setup-"):].rsplit(".", 1)[0]
                fp = _after(t, "First payment")
                self.payee_setup[acct] = {"name": _after(t, "Payee name as keyed"),
                                          "address": _after(t, "Address as keyed"),
                                          "setup_from": _after(t, "Set up from"),
                                          "first_payment": fp,
                                          "keyed_by": _after(t, "Account entered on that payment by"),
                                          "document_id": did}
                if fp and fp.startswith("GJ-"):
                    self.tx_accts[fp].add(acct)
            elif fname.startswith("claim_form-"):
                ls = t.splitlines()
                pidv = re.match(r"(p-\d+)", _after(t, "Person ID") or "")
                rows = []
                if "Note" in ls and "Line" in ls:
                    j = ls.index("Note") + 1
                    while j + 5 < len(ls) and ls[j].isdigit():
                        try:
                            rows.append((int(ls[j]), ls[j + 2], float(ls[j + 4].replace(",", ""))))
                        except ValueError:
                            break
                        j += 6
                key = fname[len("claim_form-"):].rsplit(".", 1)[0]
                self.claims[key] = {"pid": pidv.group(1) if pidv else None, "name": _after(t, "Claimant"),
                                    "claim": _after(t, "Claim"), "account": _after(t, "Reimbursed to account"),
                                    "adjust": _after(t, "Later adjustments"), "lines": rows, "document_id": did}
            elif fname.startswith("expense_receipt-"):
                m = re.match(r"expense_receipt-(\d+)\.(\d+)\.", fname)
                # receipt total: "Total" and the amount on adjacent lines (HTML) or on one line (PDF: "Total USD 785.71")
                tot = re.search(r"(?:^|\n)Total(?:\n| )(?:USD )?([\d,]+\.\d\d)", t)
                if m and tot:
                    self.receipts[(m.group(1), int(m.group(2)))] = (float(tot.group(1).replace(",", "")),
                                                                    _after(t, "Receipt No."), did)
            elif fname.startswith("personnel_file-"):
                pid = fname[len("personnel_file-"):].rsplit(".", 1)[0]
                p = self.person.setdefault(pid, {"accounts": {}, "household": []})
                nm = None
                for ln in t.splitlines():
                    if ln.startswith("Employee ") and not ln.startswith("Employee number"):
                        nm = ln[len("Employee "):].strip()
                        break
                    if ln == "Employee":
                        nm = "?"
                if nm == "?" or not nm:
                    nm = _after(t, "Employee")
                p.update({"name": nm, "home": _after(t, "Home address"), "document_id": did})
                for lab in ("Payroll account", "Expense reimbursement account"):
                    v = _after(t, lab)
                    if v and v.startswith("ACCT-"):
                        p["accounts"][v] = did
                m = re.search(r"Emergency contacts and household\n(.*?)\nHR actions", t, re.S)
                if m:
                    ls = [x for x in m.group(1).splitlines() if x not in ("Contact Relationship Address", "Contact", "Relationship", "Address")]
                    rels = ("partner", "spouse", "sibling", "friend", "parent", "child", "relative")
                    for j, ln in enumerate(ls):
                        mm = re.match(r"(.+?) (%s) (.+)$" % "|".join(rels), ln)
                        if mm:
                            p["household"].append((mm.group(1), mm.group(2), mm.group(3)))
                        elif ln in rels and 0 < j < len(ls) - 1:
                            p["household"].append((ls[j - 1], ln, ls[j + 1]))
            elif fname.startswith("registry_extract-"):
                ent = None
                for ln in t.splitlines():
                    if ln.startswith("Entity "):
                        ent = ln[len("Entity "):].strip()
                        break
                if not ent:
                    # second Cortea registry layout: numbered fields ("01 Entity", "06 Registered address");
                    # in PDFs the labels can be upper case ("ENTITY")
                    ent = _after(t, "Entity") or _after(t, "01 Entity") or _after(t, "ENTITY")
                flat = t.replace("\n", " ")
                owners = re.findall(r"([A-Z][A-Za-z&.,'\- ]{2,80}?)\s+(\d{1,3}) percent", flat)
                clean = []
                for nm, pct in owners:
                    nm = re.sub(r"^(Name Holding Since|Shareholders|Members|Partners|Holding Since|Name)\s+", "", nm.strip(), flags=re.I)
                    nm = re.sub(r"^.*\b(\d{4}|Since)\s+", "", nm, flags=re.I).strip()
                    if nm and nm != ent:
                        clean.append((nm, int(pct)))
                if ent:
                    self.registry[ent] = {"owners": clean, "document_id": did}
            elif fname.startswith("payslip-"):
                pidv = _after(t, "Person ID") or ""
                m = re.match(r"(p-\d+)", pidv)
                a = _after(t, "Paid to account")
                if m and a:
                    self.person.setdefault(m.group(1), {"accounts": {}, "household": []})["accounts"].setdefault(a, did)
                    self.payslips.append({"pid": m.group(1), "account": a, "document_id": did})
            elif fname.startswith("bank_change_history-"):
                pid = fname[len("bank_change_history-"):].rsplit(".", 1)[0]
                for row in csv.reader(t.splitlines()):
                    if len(row) >= 3 and row[1].startswith("ACCT-"):
                        self.person.setdefault(pid, {"accounts": {}, "household": []})["accounts"].setdefault(row[1], did)
                        self.bank_hist[pid].update(x for x in row[1:3] if x.startswith("ACCT-"))
                        if row[1].startswith("ACCT-"):
                            self.bank_hist_old[pid].add(row[1])
            elif fname.startswith("vendor_change_history-"):
                for row in csv.reader(t.splitlines()):
                    if len(row) >= 2 and row[1].startswith("ACCT-"):
                        self.vendor_changed_to.add(row[1])
            elif fname.startswith("purchase_order-") or fname.startswith("goods_receipt-"):
                sid = re.search(r"(supplier-\d+)", t)
                for lab in ("Requested by", "Accepted by"):
                    mm = re.search(lab + r"[ .:|]*\n?[ .:|]*([A-Z][^\n(]+?) \((p-\d+)\)", t)
                    if mm:
                        if sid:
                            self.acted[sid.group(1)].add(mm.group(2))
                        sn = re.search(r"Supplier[ .:|]*\n?[ .:|]*([A-Z][^\n]+)", t)
                        if sn:
                            self.acted[sn.group(1).strip()].add(mm.group(2))
                        # goods accepted by this person while stores never logged the delivery
                        if (lab == "Accepted by" and fname.startswith("goods_receipt-") and re.search(r"Category[ .:|]*\n?[ .:|]*goods", t)
                                and re.search(r"Stores log entry[^\n]*\n(?:[^\n]*\n){0,6}?None recorded", t)):
                            for key in ([sid.group(1)] if sid else []) + ([sn.group(1).strip()] if sn else []):
                                self.signed_no_stores[key].add(mm.group(2))
                            num = re.search(r"goods_receipt-(\d+)\.", fname)
                            self.self_receipts.append({"pid": mm.group(2), "supplier": sn.group(1).strip() if sn else "",
                                                       "sid": sid.group(1) if sid else "", "n": int(num.group(1)) if num else None,
                                                       "document_id": did})
            elif fname.startswith("entry_change_history-"):
                mo = re.search(r"Supplier onboarded by,[^\n(]+\((p-\d+)\)", t)
                so = re.search(r"(supplier-\d+)", t)
                if mo and so:
                    self.acted[so.group(1)].add(mo.group(1))
                for row in csv.reader(t.splitlines()):
                    if len(row) >= 7 and row[3] == "people" and row[4] == "record" and row[6] == "created":
                        m = re.match(r"(.+?) \((p-\d+)\)", row[1])
                        self.created[row[2]] = (m.group(1) if m else row[1], m.group(2) if m else None, row[0], did)
                    if len(row) >= 7 and row[4] == "bank_notice" and row[6].startswith("ACCT-"):
                        m = re.match(r"(.+?) \((p-\d+)\)", row[1])
                        self.bank_notice.append({"supplier": row[2], "account": row[6], "at": row[0],
                                                 "by_name": m.group(1) if m else row[1], "by_pid": m.group(2) if m else None,
                                                 "document_id": did})
            elif fname.startswith("bank_statement-"):
                for row in csv.reader(t.splitlines()):
                    if len(row) >= 8 and row[1].startswith("GJ-") and row[7].startswith("ACCT-"):
                        self.tx_accts[row[1]].add(row[7])

    def links(self):
        """Links "payee account -> employee" (benefit rule). [(account, pid, kind, why, [document_id])]"""
        out = []
        for pid, p in self.person.items():
            for acct, did in p["accounts"].items():
                out.append((acct, pid, "own_account", "%s is an account of %s (%s)" % (acct, p.get("name") or pid, pid), [did]))
            for (hname, rel, haddr) in p["household"]:
                for acct, (holder, haddr2, hdid) in self.holder.items():
                    if holder and holder == hname:
                        why = "%s holds %s; %s is %s's %s" % (hname, acct, hname, p.get("name") or pid, rel)
                        if p.get("home") and haddr2 and p["home"] == haddr2:
                            why += ", same address (%s)" % haddr2
                        out.append((acct, pid, "household_account", why, [hdid, p.get("document_id")]))
            # a payee set up at the employee's home address AND by hand (payee setup form), with the account keyed by that
            # employee. Practice evaluation service: confirmed for such a case; rejected when only the address matched
            # (payee from the supplier master, account keyed by nobody): an address match alone is not a link.
            for acct, ps in self.payee_setup.items():
                keyed = ps.get("keyed_by") or ""
                if (p.get("home") and ps.get("address") == p["home"] and ps.get("name") and ps["name"] != p.get("name")
                        and ps["name"] not in [h[0] for h in p["household"]]
                        and "supplier master" not in (ps.get("setup_from") or "") and ("(%s)" % pid) in keyed):
                    why = "payee '%s' (%s) was set up at %s, the home address of %s (%s)" % (
                        ps["name"], acct, p["home"], p.get("name") or pid, pid)
                    if ps.get("keyed_by") and "None recorded" not in ps["keyed_by"]:
                        why += "; account entered by %s" % ps["keyed_by"]
                    hdid = (self.holder.get(acct) or (None, None, None))[2]
                    out.append((acct, pid, "payee_at_home_address", why,
                                [ps["document_id"], p.get("document_id")] + ([hdid] if hdid else [])))
        return out


# ---------------------------------------------------------------- core
def oe_by_role(E, flagged, role):
    """Mantel-Haenszel-style observed/expected ratio within strata Source x amount tier (simplified)."""
    def tier(a):
        return "<10k" if a < 10000 else "<50k" if a < 50000 else ">=50k"
    flagged = set(flagged)
    strata = collections.defaultdict(lambda: [0, 0, collections.Counter(), collections.Counter()])
    for e in E.values():
        key = (e.source, tier(e.amount))
        who = e.pid if role == "preparer" else e.aid
        s = strata[key]
        s[0] += 1
        s[2][who] += 1
        if e.id in flagged:
            s[1] += 1
            s[3][who] += 1
    res = {}
    for key, (n, k, allc, flagc) in strata.items():
        if not k:
            continue
        for who, o in flagc.items():
            if not who:
                continue
            exp = k * allc[who] / float(n)
            O, X = res.get(who, (0.0, 0.0))
            res[who] = (O + o, X + exp)
    return {w: (round(o / x, 2) if x else None) for w, (o, x) in res.items()}


def severity(amount, pm):
    if pm and amount >= pm:
        return "high"
    if pm and amount >= 0.05 * pm:
        return "medium"
    return "low"


def next_request(f, E, docs, C):
    """Next PBC request: the entry whose documents most likely name the beneficiary."""
    sid = f["scheme_id"]
    def has_file(pid):
        return bool((docs.person.get(pid) or {}).get("home"))

    def payslip_of(pid, why):
        emp = C.by_pid.get(pid, {}).get("Employee no")
        own = sorted(e.id for e in E.values() if e.source == "Payroll" and emp and ("employee %s" % emp) in e.memo and e.id not in docs.by_tx)
        if own:
            return {"tx_id": own[-1], "why": "payslip of %s brings the personnel file: %s" % (C.name(pid), why),
                    "expected": "money or ownership link", "p_success": 0.5, "alternatives": own[-3:-1]}
        return None

    if f.get("_next_pid"):
        r = payslip_of(f["_next_pid"], "home address and household against the supplier's account holder and owners")
        if r:
            return r
    # After the first document of a case: if it named the person who acted and their personnel file is not in yet,
    # the next request is their payslip (personnel file: address, household, accounts), not a second payment of the case.
    if not f.get("_link") and any(e in docs.by_tx for e in f["entries"]):
        sid0 = f["scheme_id"]
        if sid0 == 5:
            for pid, reason in f.get("suspects", {}).items():
                if "created" in reason and not has_file(pid):
                    r = payslip_of(pid, "is the account holder this person or in the household?")
                    if r:
                        return r
            # the payslip already showed the salary goes to the employee's own account: a look-alike, spend no more
            dids = {did for e in f["entries"] for did, _ in docs.by_tx.get(e, [])}
            for ps in docs.payslips:
                if ps["document_id"] in dids:
                    holder = docs.holder.get(ps["account"])
                    if holder and holder[0] and holder[0] == C.by_pid.get(ps["pid"], {}).get("Name") and not f.get("suspects"):
                        return None
        elif sid0 == 2:
            sup = (C.supplier_by_name.get(f["case"].split(" | ")[0].split(" remittance account")[0]) or {}).get("Supplier ID")
            for bn in docs.bank_notice:
                if bn.get("by_pid") and bn.get("supplier") == sup and not has_file(bn["by_pid"]):
                    r = payslip_of(bn["by_pid"], "is the new account holder in the household of the person who entered the bank notice?")
                    if r:
                        return r
        elif sid0 == 4:
            accts = []
            for e in f["entries"]:
                for did, fname in docs.by_tx.get(e, []):
                    m = re.search(r"(ACCT-\d+)", fname)
                    if m and m.group(1) not in accts:
                        accts.append(m.group(1))
            for acct in accts:
                ps = docs.payee_setup.get(acct) or {}
                if "payee setup form" not in (ps.get("setup_from") or ""):
                    continue
                m = re.search(r"\((p-\d+)\)", ps.get("keyed_by") or "")
                cand = m.group(1) if m else None
                if not cand:
                    prep = collections.Counter(E[e].pid for e in f["entries"] if e in E and E[e].pid in C.by_pid)
                    cand = prep.most_common(1)[0][0] if prep else None
                if cand and not has_file(cand):
                    r = payslip_of(cand, "own accounts, home address and household against the payee account %s" % acct)
                    if r:
                        return r
    cands = [e for e in f["entries"] if e in E and e not in docs.by_tx]
    if not cands:
        return None
    pick, why = cands[0], "first entry of the case"
    if sid == 2:
        pays = [e for e in cands if E[e].source == "Cash Disbursements"]
        if pays:
            pick, why = pays[-1], "second payment shows the beneficiary account and any bank-detail change"
    elif sid == 4:
        big = sorted(cands, key=lambda e: -E[e].amount)
        pick, why = big[0], "largest payment: wire instruction, payee setup and account holder"
    elif sid == 1:
        inv = [e for e in cands if E[e].source == "Accounts Payable"]
        if inv:
            pick, why = inv[0], "supplier invoice brings PO requester, goods receipt and the supplier registry"
    elif sid == 5:
        # the latest payment by date (not the final pay): it is surely after the event; early salaries are legitimate.
        # Severance after the final pay stays a candidate: it is a payment after leaving.
        late = sorted([e for e in cands if not re.search(r"final pay|leaver|terminat", E[e].memo, re.I)],
                      key=lambda e: (E[e].date, e))
        pick = late[-1] if late else cands[0]
        why = "latest payment after the event brings HR actions, timesheet and the payee account"
        for pid, reason in f.get("suspects", {}).items():
            if "surname" in reason:
                emp = C.by_pid.get(pid, {}).get("Employee no")
                own = [e.id for e in E.values() if e.source == "Payroll" and emp and ("employee %s" % emp) in e.memo and e.id not in docs.by_tx]
                if own:
                    return {"tx_id": sorted(own)[0], "why": "payslip of %s brings the personnel file: is the account holder in the household?" % C.name(pid),
                            "expected": "household link to the account holder", "p_success": 0.6, "alternatives": sorted(own)[1:3]}
    elif sid == 3:
        pick, why = cands[0], "claim brings receipts to compare with the claimed amount"
    res = {"tx_id": pick, "why": why, "expected": "name or account of the beneficiary", "p_success": 0.5,
           "alternatives": [e for e in cands if e != pick][:3]}
    return _rank_with_model(f, E, cands, res)


def _rank_with_model(f, E, cands, res):
    """A trained ranking model, if a model file exists, picks the candidate and gives p and an explanation.
    No model: the rule above, unchanged."""
    from . import rank_features as RF
    model = RF.load_model()
    if not model or len(cands) < 1:
        return res
    ranked = RF.rank(f, E, cands, model)
    pick, p, top = ranked[0]
    expl = ", ".join("%s %+.2f" % (k, v) for k, v in top)
    if pick != res["tx_id"]:
        res["why"] = "ranking model: highest chance this document names the beneficiary (%s)" % expl
    else:
        res["why"] = "%s; ranking model agrees (%s)" % (res["why"], expl)
    res.update({"tx_id": pick, "p_success": round(p, 3), "model": model.get("version", "rank"),
                "alternatives": [c for c, _, _ in ranked[1:4]]})
    return res


def opening_payables(records):
    p = os.path.join(records, "opening_items", "all.csv")
    if not os.path.exists(p):
        return None
    return {r["Party"].split(" (")[0] for r in read_table(p) if r.get("Type") == "payable"}


def load_materiality(records, path=None):
    """ISA 320 thresholds: from a given materiality JSON, else computed from the trial balance in records/."""
    if path:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("isa_320_materiality", {})
    from . import materiality as M
    import pathlib
    records = os.path.abspath(records)
    try:
        if os.path.basename(records) == "records":
            return M.run_analysis(data_dir=pathlib.Path(os.path.dirname(records))).get("isa_320_materiality", {})
        with tempfile.TemporaryDirectory() as tmp:
            os.symlink(records, os.path.join(tmp, "records"))
            return M.run_analysis(data_dir=pathlib.Path(tmp)).get("isa_320_materiality", {})
    except Exception as ex:  # no trial balance: severity falls back to "low"/"medium" without materiality
        sys.stderr.write("materiality not computed: %r\n" % (ex,))
        return {}


def draft_submissions(findings, E, C, docs, a):
    """Submission drafts: one per beneficiary, only with a document "money -> person or household".

    Writes <out>/submissions/<pid>.json (fields of `review`, approval fields empty) and runs the review gate on it.
    _guard is READY_FOR_REVIEW when the only open checks are the auditor's approval and the second reviewer.
    """
    from . import review_gate as G
    by = collections.OrderedDict()
    for f in findings:
        b = f.get("beneficiary")
        if not b:
            continue
        g = by.setdefault(b["pid"], {"b": b, "findings": [], "entries": [], "docs": [], "why": []})
        g["findings"].append(f)
        g["entries"] += [e for e in f["entries"] if e not in g["entries"]]
        for ev in f["evidence"]:
            if ev["kind"] == "pbc" and ev["quote"] in f["beneficiary"]["why"] and ev["ref"][4:] not in g["docs"]:
                g["docs"].append(ev["ref"][4:])
        g["why"] += [w for w in b["why"] if w not in g["why"]]
    if not by:
        return []
    outdir = os.path.join(a.out, "submissions")
    os.makedirs(outdir, exist_ok=True)
    pre = G.preload(a.ledger, a.records)
    drafts = []
    for pid, g in by.items():
        # order matters: a submission takes at most 100 entries. 1) entries with received PBC documents that belong
        # to the case; 2) entries found by the detector; 3) the rest.
        flagged = []
        for f in g["findings"]:
            flagged += [e for e in f.get("related_entries", []) if e in E]
        in_case = set(g["entries"]) | set(flagged)
        pbc_tx = [t for t in sorted(set(docs.by_tx)) if t in in_case]
        ent = []
        for e in pbc_tx + flagged + g["entries"]:
            if e not in ent:
                ent.append(e)
        ent = ent[:100]
        def outflow(e):
            x = E[e]
            if x.source == "Payroll":
                return x.dr("WAGES")
            return x.cr("CASH")  # a supplier invoice (AP) moves no money: not summed
        pays = [e for e in ent if e in E and outflow(e) > 0]
        amt = round(sum(outflow(e) for e in pays), 2)
        schemes = sorted({f["scheme_id"] for f in g["findings"]})
        execs = sorted({p["name"] for f in g["findings"] for p in f["people"] if p["role_in_case"] == "executor" and p["name"]})
        b = g["b"]
        text = ("%s (%s, %s) benefited from %s. %s. Of the %d cited ledger entries, %d are payments out of the company, %s in total; "
                "the cited documents tie the money to this person or their household. %s"
                % (b["name"], pid, b.get("title") or "employee", "; ".join(SCHEMES[x].lower() for x in schemes),
                   ". ".join(g["why"]), len(ent), len(pays), "{:,.2f}".format(amt),
                   ("Staff who only processed the entries as part of their job (%s) are not named." % ", ".join(execs[:4])) if execs else ""))
        sub = {"name": b["name"], "employee_id": b.get("emp") or pid, "transaction_ids": ent,
               "document_ids": g["docs"][:20], "reasoning": text[:4000],
               "_scheme_id": schemes[0], "_case_id": g["findings"][0]["id"],
               "_pbc_ids": sorted(({docs.doc_tx.get(d, "") for d in g["docs"]} | set(pbc_tx)) - {""}),
               "_traps_checked": sorted({p["pid"] for f in g["findings"] for p in f["people"] if p["role_in_case"] == "executor"}),
               "_approved_by": "", "_second_reviewer": "", "_benefit_link": "; ".join(g["why"])}
        try:
            res = G.evaluate_finding(sub, a.ledger, a.records, a.pbc, preloaded=pre)
            codes = sorted({e.split(":")[0] for e in res["errors"]})
            if not codes or set(codes) <= {"APPROVAL"}:
                verdict = "READY_FOR_REVIEW"  # clean on substance; waits for the second reviewer and the auditor
            else:
                verdict = "FAIL: " + ",".join(codes)
        except Exception as ex:
            verdict = "error: %r" % (ex,)
        sub["_guard"] = verdict
        if not re.match(r"^[A-Za-z0-9_.-]+$", str(pid)) or str(pid).startswith("."):
            continue  # a person ID from client records is a file name here, never a path
        with open(os.path.join(outdir, "%s.json" % pid), "w", encoding="utf-8") as fh:
            json.dump(sub, fh, ensure_ascii=False, indent=1)
        for f in g["findings"]:
            f["checks"].append({"name": "second_reviewer", "result": "pass" if verdict == "READY_FOR_REVIEW" else "fail",
                                "detail": "submission draft %s.json: %s" % (pid, verdict), "ref": None})
        drafts.append(sub)
    return drafts


def read_jsonl(path):
    """Rows of a JSON-lines log; unreadable lines are skipped with a warning."""
    rows = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, ln in enumerate(fh, 1):
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                sys.stderr.write("skipped unreadable line %d in %s\n" % (n, os.path.basename(path)))
                continue
            if isinstance(r, dict):
                rows.append(r)
    return rows


def run(a):
    t0 = time.time()
    E = load_ledger(a.ledger)
    C = Company(a.records)
    nb = backfill_ids(E, C)
    if nb:
        sys.stderr.write("backfilled %d empty preparer/approver IDs by name\n" % nb)
    docs = Docs(a.pbc)
    for pid, p in docs.person.items():  # the staff directory name is more reliable than parsed HTML
        if C.by_pid.get(pid):
            p["name"] = C.by_pid[pid].get("Name") or p.get("name")
    raw = []
    for fn in list(D.ALL) + EXTRA:
        try:
            if fn is D.d_supplier_interests:
                raw += fn(E, C, opening_payables(a.records))
            else:
                raw += fn(E, C)
        except Exception as ex:  # one failing detector does not stop the run
            sys.stderr.write("detector %s failed: %r\n" % (fn.__name__, ex))
    mat = load_materiality(a.records, a.materiality)
    pm = mat.get("performance_materiality") or mat.get("PM") or mat.get("pm")

    links = docs.links()
    link_by_acct = collections.defaultdict(list)
    for l in links:
        link_by_acct[l[0]].append(l)
    # an account held, or signed for, by the employee in person (the payee may carry another name)
    staff_by_name = {st["Name"]: st["Person ID"] for st in C.staff}
    disclosed_names = set()
    for d in C.disclosures:
        for v in d.values():
            if isinstance(v, str):
                disclosed_names.add(v.split(" (")[0].strip())
    for acct, (sig, sdid) in docs.signatory.items():
        for nm, pid in staff_by_name.items():
            if nm in sig and nm not in disclosed_names:
                if not any(l[1] == pid for l in link_by_acct.get(acct, [])):
                    link_by_acct[acct].append((
                        acct, pid, "signatory_employee",
                        "%s names %s (%s) as authorized signatory" % (acct, nm, pid),
                        [sdid],
                    ))
    for acct, (holder, _haddr, hdid) in docs.holder.items():
        pid = staff_by_name.get(holder) if holder else None
        if pid and holder not in disclosed_names:
            if not any(l[1] == pid for l in link_by_acct.get(acct, [])):
                link_by_acct[acct].append((
                    acct, pid, "holder_employee",
                    "%s names %s (%s) as account holder" % (acct, holder, pid),
                    [hdid],
                ))

    findings = []
    seen = set()
    per_scheme = collections.Counter()
    for r in sorted(raw, key=lambda x: (-x["score"], -x["amount"])):
        sid = DETECTOR_SCHEME.get(r["detector"])
        if not sid or r.get("honest"):
            continue
        # per-scheme threshold: the top-K cases of every scheme pass even if the detector scores lower
        if r["score"] < a.min_score and (per_scheme[sid] >= a.per_scheme or r["score"] < a.floor):
            continue
        if per_scheme[sid] >= a.max_per_scheme:
            continue
        key = (sid, r["case"])
        if key in seen:
            continue
        seen.add(key)
        per_scheme[sid] += 1
        findings.append({"scheme_id": sid, "case": r["case"], "detector": r["detector"], "score": r["score"],
                         "amount": round(r["amount"], 2), "entries": list(r["entries"]), "suspects": r.get("suspects", {}),
                         "traps": r.get("traps", {}), "note": r.get("note", "")})

    def _scope_by_acct(pays, payee, acct, sup_id=None):
        """When the PBC documents show different accounts for one supplier or payee (two people behind one supplier,
        or a clean and a substituted account), keep only the entries confirmed for `acct`. With one account (a payee
        set up once) all entries are kept."""
        if not pays or not acct:
            return pays, False
        known = {a for tx in pays for a in docs.tx_accts.get(tx, ())}
        setup = {a for a, ps in docs.payee_setup.items() if payee and ps.get("name") == payee}
        bn_accts = {b["account"] for b in docs.bank_notice if sup_id and b.get("supplier") == sup_id}
        if len(known | setup | bn_accts) <= 1:
            return pays, False
        own = [tx for tx in pays if acct in docs.tx_accts.get(tx, ())]
        if own:
            return own, True
        return [tx for tx in pays if not (docs.tx_accts.get(tx) and acct not in docs.tx_accts[tx])], True

    def _allow_related(target, tx):
        """Entries of another account are not added to related_entries when findings on one supplier are merged."""
        lk = target.get("_link")
        if not lk or not str(lk[0]).startswith("ACCT-"):
            return True
        acct = lk[0]
        accts = docs.tx_accts.get(tx)
        if accts and acct not in accts:
            return False
        if target.get("_scoped_acct") and not accts:
            return False
        return True

    # Findings only visible in documents: a supplier's remittance account changed to an employee household account.
    for bn in docs.bank_notice:
        for (acct, pid, kind, why, dids) in link_by_acct.get(bn["account"], []):
            sup = C.by_name_supplier(bn["supplier"]) if hasattr(C, "by_name_supplier") else None
            supname = None
            for s in C.suppliers:
                if s.get("Supplier ID") == bn["supplier"]:
                    supname = s.get("Name")
            pays = [e.id for e in E.values() if e.source == "Cash Disbursements" and supname and supname in e.memo
                    and e.date >= dt.datetime.strptime(bn["at"][:10], "%Y-%m-%d").date()]
            pays, scoped = _scope_by_acct(pays, supname, acct, sup_id=bn["supplier"])
            extra_dids = [bn["document_id"]]
            hdid = (docs.holder.get(acct) or (None, None, None))[2]
            if hdid and hdid not in dids and hdid not in extra_dids:
                extra_dids.append(hdid)
            psdid = (docs.payee_setup.get(acct) or {}).get("document_id")
            if psdid and psdid not in dids and psdid not in extra_dids:
                extra_dids.append(psdid)
            f_bn = {"scheme_id": 2, "case": "%s remittance account changed to %s" % (supname or bn["supplier"], acct),
                    "detector": "bank_notice_to_household", "score": 1.0,
                    "amount": round(sum(E[x].amount for x in pays), 2), "entries": pays,
                    "suspects": {bn["by_pid"]: "filed the bank notice"} if bn["by_pid"] else {}, "traps": {},
                    "note": why, "_link": (acct, pid, kind, why, dids + extra_dids)}
            if scoped:
                f_bn["_scoped_acct"] = acct
            findings.insert(0, f_bn)

    # Salary of an employee paid to another person's account (scheme 5): visible only in documents
    surname = collections.defaultdict(list)
    for st in C.staff:
        surname[st["Name"].split()[-1]].append(st["Person ID"])
    for ps in docs.payslips:
        holder = docs.holder.get(ps["account"])
        emp = C.by_pid.get(ps["pid"], {})
        if not holder or not holder[0] or not emp or holder[0] == emp.get("Name"):
            continue
        hh = [h[0] for h in (docs.person.get(ps["pid"]) or {}).get("household", [])]
        if holder[0] in hh:
            continue  # a spouse's account is not necessarily a scheme
        home = (docs.person.get(ps["pid"]) or {}).get("home")
        if home and holder[1] and home == holder[1] and ps["account"] not in docs.bank_hist.get(ps["pid"], set()):
            # the holder lives at the employee's home address and the account was never changed: a shared family
            # account, not a scheme (Practice evaluation service: answered "not established" for such a case)
            continue
        if ps["account"] in docs.bank_hist_old.get(ps["pid"], set()):
            continue  # the employee's own old account (they moved away from it): their own
        empno = emp.get("Employee no")
        pays = [e.id for e in E.values() if e.source == "Payroll" and ("employee %s" % empno) in e.memo]
        susp, link = {}, None
        cr = docs.created.get(ps["pid"])
        if cr and cr[1]:
            susp[cr[1]] = "created the employee record on %s" % cr[2][:10]
        for (acct, pid, kind, why, dids) in link_by_acct.get(ps["account"], []):
            if pid != ps["pid"]:
                link = (acct, pid, kind, why, dids + [ps["document_id"], holder[2]])
        same = [p for p in surname.get(holder[0].split()[-1], []) if p != ps["pid"]]
        for p in same:
            susp.setdefault(p, "same surname as account holder %s (%s)" % (holder[0], C.title(p)))
        # title: the holder name from the document; if it is not a name (a bank placeholder), the owner per other documents
        named = not holder[0][:1].islower()
        if link and named:
            to = "account held by %s (household of %s)" % (holder[0], C.name(link[1]))
        elif link:
            to = "an account of %s" % C.name(link[1])
        elif named:
            to = "account held by %s" % holder[0]
        else:
            to = "account %s, not held by the employee" % ps["account"]
        f = {"scheme_id": 5, "case": "Salary of %s paid to %s" % (emp.get("Name"), to),
             "detector": "payroll_to_other_holder", "score": 0.95,
             # amount = gross wages charged (as in the submission draft), without employer taxes
             "amount": round(sum(E[x].dr("WAGES") for x in pays), 2), "entries": pays, "suspects": susp, "traps": {},
             "note": "payslip %s pays %s (holder %s); employee household: %s" % (ps["document_id"], ps["account"], holder[0], ", ".join(hh) or "none")}
        if link:
            f["_link"] = link
        findings.insert(0, f)

    # Scheme 3: a claim line above its receipt (claim_form against expense_receipt), reimbursed to the claimant.
    # Daily allowances without a receipt are not covered.
    over_by_pid = collections.OrderedDict()
    for key, cl in sorted(docs.claims.items()):
        if not cl.get("pid") or (cl.get("adjust") and "None recorded" not in cl["adjust"]):
            continue
        for (n, merchant, claimed) in cl["lines"]:
            rc = docs.receipts.get((key, n))
            if rc and claimed - rc[0] >= 1.0:
                over_by_pid.setdefault(cl["pid"], []).append((cl, n, merchant, claimed, rc))
    for pid, hits in over_by_pid.items():
        emp = C.by_pid.get(pid, {})
        empno = emp.get("Employee no")
        own = sorted((e.id for e in E.values() if e.source == "Expense Claims" and empno and ("employee %s" % empno) in e.memo),
                     key=lambda x: (E[x].date, x), reverse=True)
        first = [docs.doc_tx.get(h[0]["document_id"]) for h in hits]
        first = [x for x in first if x in E]
        parts = ["%s line %d %s: claimed %.2f, receipt %s shows %.2f" % (h[0]["claim"], h[1], h[2], h[3], h[4][1], h[4][0]) for h in hits]
        why = "%s was reimbursed more than the receipts show (%s); reimbursed to %s" % (
            emp.get("Name") or hits[0][0]["name"], "; ".join(parts[:4]), hits[0][0]["account"])
        dids = []
        for h in hits[:3]:
            dids += [h[0]["document_id"], h[4][2]]
        findings.insert(0, {"scheme_id": 3, "case": "Expense claims of %s: claimed above the receipt" % (emp.get("Name") or pid),
                            "detector": "claim_over_receipt", "score": 1.0,
                            "amount": round(sum(h[3] - h[4][0] for h in hits), 2),
                            "entries": first + [x for x in own if x not in first], "suspects": {pid: "claimant"}, "traps": {},
                            "note": why, "_link": (hits[0][0]["account"], pid, "claim_over_receipt", why, dids)})

    # Scheme 3 (a variant from the challenge description): the same receipt number claimed in two different claims
    # that were not later adjusted.
    dup_rec = collections.OrderedDict()
    for key, cl in sorted(docs.claims.items()):
        if not cl.get("pid") or (cl.get("adjust") and "None recorded" not in cl["adjust"]):
            continue
        for (n, merchant, claimed) in cl["lines"]:
            rc = docs.receipts.get((key, n))
            rno = (rc[1] or "").strip() if rc else ""
            if rc and rno and rno.lower() not in ("-", "none", "none recorded", "n/a"):
                dup_rec.setdefault((cl["pid"], rno), []).append((key, cl, n, merchant, claimed, rc))
    dup_by_pid = collections.OrderedDict()
    for (pid, rno), rows in dup_rec.items():
        by_claim = collections.OrderedDict()
        for row in rows:
            by_claim.setdefault(row[1].get("claim") or row[0], row)
        if len(by_claim) >= 2:
            dup_by_pid.setdefault(pid, []).append((rno, list(by_claim.values())))
    for pid, groups in dup_by_pid.items():
        emp = C.by_pid.get(pid, {})
        empno = emp.get("Employee no")
        own = sorted((e.id for e in E.values() if e.source == "Expense Claims" and empno and ("employee %s" % empno) in e.memo),
                     key=lambda x: (E[x].date, x), reverse=True)
        first, dids, parts = [], [], []
        dup_amt = 0.0
        for rno, rows in groups:
            claims_str = ", ".join(r[1].get("claim") or r[0] for r in rows[:4])
            parts.append("receipt %s claimed %d times (%s, %.2f each)" % (rno, len(rows), claims_str, rows[0][4]))
            dup_amt += sum(r[4] for r in rows[1:])
            for r in rows[:3]:
                tx = docs.doc_tx.get(r[1]["document_id"])
                if tx in E and tx not in first:
                    first.append(tx)
                for d in (r[1]["document_id"], r[5][2]):
                    if d and d not in dids:
                        dids.append(d)
        why = "%s claimed the same receipt more than once (%s); reimbursed to %s" % (
            emp.get("Name") or groups[0][1][0][1]["name"], "; ".join(parts[:4]), groups[0][1][0][1]["account"])
        findings.insert(0, {"scheme_id": 3, "case": "Expense claims of %s: duplicate receipt claimed twice" % (emp.get("Name") or pid),
                            "detector": "claim_duplicate_receipt", "score": 1.0,
                            "amount": round(dup_amt, 2),
                            "entries": first + [x for x in own if x not in first], "suspects": {pid: "claimant"}, "traps": {},
                            "note": why, "_link": (groups[0][1][0][1]["account"], pid, "claim_duplicate_receipt", why, dids)})

    # Scheme 4: a payee set up at the employee's home address
    for (acct, pid, kind, why, dids) in links:
        if kind != "payee_at_home_address":
            continue
        payee = (docs.payee_setup.get(acct) or {}).get("name") or ""
        pays = sorted((e.id for e in E.values() if payee and payee in e.memo and e.cr("CASH") > 0
                       and e.source not in ("Payroll", "Expense Claims")), key=lambda x: (E[x].date, x), reverse=True)
        sup_id = (C.supplier_by_name.get(payee) or {}).get("Supplier ID")
        pays, scoped = _scope_by_acct(pays, payee, acct, sup_id=sup_id)
        if not pays:
            continue
        f_pah = {"scheme_id": 4, "case": "%s: payee set up at the home address of %s" % (payee, C.name(pid)),
                 "detector": "payee_at_home_address", "score": 1.0,
                 "amount": round(sum(E[x].cr("CASH") for x in pays), 2), "entries": pays,
                 "suspects": {pid: "payee address is the employee's home address"}, "traps": {},
                 "note": why, "_link": (acct, pid, kind, why, dids)}
        if scoped:
            f_pah["_scoped_acct"] = acct
        findings.insert(0, f_pah)

    # Scheme 1: supplier owner per registry extract is an employee or their household, also through an intermediary company
    household_of = {}
    for pid, p in docs.person.items():
        for (hname, rel, haddr) in p.get("household", []):
            household_of.setdefault(hname, []).append((pid, rel))
    staff_by_name = {st["Name"]: st["Person ID"] for st in C.staff}

    def ultimate_owners(ent, depth=0, seen=None):
        seen = seen or set()
        if ent in seen or depth > 3 or ent not in docs.registry:
            return []
        seen.add(ent)
        out = []
        for nm, pct in docs.registry[ent]["owners"]:
            if nm in docs.registry:  # the owner is a company: follow it
                out += [(n, pc, chain + [ent]) for n, pc, chain in ultimate_owners(nm, depth + 1, seen)]
            else:
                out.append((nm, pct, [ent]))
        return out

    disclosed_names = set()
    for d in C.disclosures:
        for v in d.values():
            if isinstance(v, str):
                disclosed_names.add(v.split(" (")[0].strip())
    for ent, info in docs.registry.items():
        for nm, pct, chain in ultimate_owners(ent):
            hits = []
            if nm in staff_by_name:
                hits.append((staff_by_name[nm], "owner %s holds %d%% of %s" % (nm, pct, " via ".join(reversed(chain)))))
            for (pid, rel) in household_of.get(nm, []):
                hits.append((pid, "%s (%s of %s) holds %d%% of %s" % (nm, rel, C.name(pid), pct, " via ".join(reversed(chain)))))
            for pid, why in hits:
                if C.name(pid) in disclosed_names:
                    continue  # interest disclosed: an innocent look-alike
                sup_entries = [e.id for e in E.values() if e.source in ("Accounts Payable", "Cash Disbursements") and ent in e.memo]
                if not sup_entries:
                    continue
                pf = (docs.person.get(pid) or {}).get("document_id")
                dids = [info["document_id"]] + ([pf] if pf else [])
                # a name match alone is not enough, and neither is a related owner at the employee's home address with the
                # employee onboarding the supplier (the Practice evaluation service rejected such cases: deliveries were
                # real). The employee is named only if they signed for goods that stores never logged.
                sid = (C.supplier_by_name.get(ent) or {}).get("Supplier ID")
                acted = pid in docs.signed_no_stores.get(sid, set()) or pid in docs.signed_no_stores.get(ent, set())
                f = {"scheme_id": 1, "case": "%s owned by %s's household or the employee" % (ent, C.name(pid)),
                     "detector": "supplier_owned_by_household", "score": 0.97 if acted else 0.45,
                     "amount": round(sum(E[x].cr("CASH") for x in sup_entries), 2), "entries": sup_entries,
                     "suspects": {}, "traps": {},
                     "note": why + ("; the employee signed for goods that stores never logged" if acted else
                                    "; related-party lead only - deliveries are not shown to be missing, not enough to name the employee")}
                if acted:
                    f["_link"] = ("registry:" + ent, pid, "ownership", why, dids)
                    findings.insert(0, f)
                else:
                    findings.append(f)  # a lead without a name: end of the list

    # Scheme 1, variant "supplier account at the employee's home address": the employee accepted the goods, stores never
    # logged the delivery, and the bank names the employee's home address as the address of the supplier's account holder.
    # An address alone is not enough, and neither is a self-signed receipt alone (both rejected by the evaluation service).
    by_num = {}
    for e in E.values():
        m = re.search(r"-(\d+)$", e.id)
        if m:
            by_num.setdefault(int(m.group(1)), e.id)
    grouped = collections.defaultdict(list)
    for r in docs.self_receipts:
        grouped[(r["pid"], r["supplier"])].append(r)
    for (pid, sup), recs in grouped.items():
        p = docs.person.get(pid) or {}
        if not sup:
            continue
        if any(C.name(pid) == dn for dn in disclosed_names):
            continue
        invs = [by_num[r["n"]] for r in recs if r["n"] in by_num and E[by_num[r["n"]]].source == "Accounts Payable"]
        if not invs:
            continue
        pays = []
        for i in invs:
            ref = re.search(r"INV-\d+", E[i].memo)
            if ref:
                pays += [e.id for e in E.values() if e.source == "Cash Disbursements" and ref.group(0) in e.memo and sup in e.memo]
        hit = [(acct, did) for acct, (holder, haddr, did) in docs.holder.items()
               if holder == sup and haddr and p.get("home") and haddr == p["home"]]
        if not hit:
            # a lead without a name: the person accepted goods past stores, but no money link in the documents yet.
            # No personnel file: the next request brings it (home address and household against the account holder).
            # A personnel file and still no link: a look-alike (the evaluation service rejected such a case).
            if any(f.get("_link") and f["_link"][1] == pid and sup in (f.get("case") or "") for f in findings):
                continue
            lead = {"scheme_id": 1, "case": "%s: deliveries signed for by the requester, stores log empty" % sup,
                    "detector": "self_receipt_no_stores", "score": 0.3 if p.get("home") else 0.9,
                    "amount": round(sum(E[x].cr("AP") for x in invs), 2), "entries": invs + [x for x in pays if x not in invs],
                    "suspects": {pid: "accepted the goods; stores log has no entry"}, "traps": {},
                    "note": ("%s accepted %d delivery(ies) of %s that stores never logged; " % (C.name(pid), len(invs), sup))
                    + ("no money or ownership link in the documents - not enough to name the employee" if p.get("home") else
                       "the personnel file is needed to compare home address and household with the supplier's account holder and owners")}
            if not p.get("home"):
                lead["_next_pid"] = pid
                findings.insert(0, lead)  # ahead of the ledger detector: it stays the main one when identical cases merge
            else:
                findings.append(lead)
            continue
        acct, hdid = hit[0]
        why = ("%s accepted %d delivery(ies) of %s that stores never logged; the supplier's bank account %s is held at %s, "
               "the home address of %s (%s)" % (C.name(pid), len(invs), sup, acct, p["home"], C.name(pid), pid))
        dids = [recs[0]["document_id"], hdid] + ([p["document_id"]] if p.get("document_id") else [])
        ents = list(invs)
        ents += [x for x in pays if x not in ents]
        findings.insert(0, {"scheme_id": 1, "case": "%s: deliveries signed for by %s, supplier account at the employee's home address" % (sup, C.name(pid)),
                            "detector": "self_receipt_account_at_home", "score": 1.0,
                            "amount": round(sum(E[x].cr("AP") for x in invs), 2), "entries": ents,
                            "suspects": {pid: "accepted the goods; stores log has no entry"}, "traps": {},
                            "note": why, "_link": (acct, pid, "supplier_account_at_home", why, dids)})

    bn_findings = [f for f in findings if f["detector"] == "bank_notice_to_household"]
    merged = []
    for f in findings:
        targets = [g for g in bn_findings
                   if f["detector"] != "bank_notice_to_household"
                   and f["case"].startswith(g["case"].split(" remittance account")[0])
                   and not (f.get("_link") and g.get("_link") and f["_link"][1] != g["_link"][1])]
        if targets:
            for g in targets:
                g["note"] = (g["note"] + "; ledger detector: %s (%s)" % (f["detector"], f["case"]))[:500]
                g.setdefault("related_entries", []).extend(e for e in f["entries"] if _allow_related(g, e))
            continue
        merged.append(f)
    findings = merged
    # the same case from different detectors (e.g. "off-list payee" and "self-approval" on the same payments)
    uniq = []
    for f in findings:
        se = set(f["entries"])
        twin = None
        for g in uniq:
            sg = set(g["entries"])
            if se and sg and len(se & sg) >= 0.6 * min(len(se), len(sg)):
                # two different beneficiaries on the same entries (two people behind one supplier) are two cases, not
                # one: otherwise the first disappears and their entries go into the second person's draft
                if f.get("_link") and g.get("_link") and f["_link"][1] != g["_link"][1]:
                    continue
                twin = g
                break
        if twin is None:
            uniq.append(f)
        else:
            twin["note"] = (twin["note"] + "; also flagged by %s (%s)" % (f["detector"], f["case"]))[:600]
            twin.setdefault("related_entries", []).extend(
                e for e in f["entries"] if e not in twin["entries"] and _allow_related(twin, e))
            for k in ("suspects", "traps"):
                for pid, why in f[k].items():
                    twin[k].setdefault(pid, why)
            # the money link and the next-request hint must not be lost when identical cases merge
            for k in ("_link", "_next_pid"):
                if f.get(k) and not twin.get(k):
                    twin[k] = f[k]
    findings = uniq

    def own_account_is_hidden(acct, pid, owner, keyed, entry, f):
        """An employee's account appears as the payee account of someone else's payment. That is a money-to-person
        link only when the payment is disguised. Not a link: (c) the payment is openly in the employee's own name
        (memo or case); (a) the payee comes from the supplier master and (b) the bank details were never changed to
        this account. Example of (a)+(b): an old payroll account of the employee that is also the main account of a
        real supplier on the supplier list. A payee keyed by hand that is not on the supplier list keeps the link."""
        if owner and (owner in (entry.memo or "") or owner in (f.get("case") or "")):
            return False
        changed = acct in docs.vendor_changed_to or any(bn.get("account") == acct for bn in docs.bank_notice)
        if changed:
            return True
        holder = (docs.holder.get(acct) or (None,))[0]
        if holder and holder in C.supplier_by_name:
            return False
        if keyed and keyed in C.supplier_by_name:
            return False
        if "supplier master" in ((docs.payee_setup.get(acct) or {}).get("setup_from") or ""):
            return False
        return True

    out_f = []
    for i, f in enumerate(findings[: a.max_findings], 1):
        ent = [e for e in f["entries"] if e in E]
        people, beneficiary, evidence, checks = [], None, [], []
        # benefit: payee account from this case's documents -> employee
        link = f.get("_link")
        if not link:
            for e in ent:
                if E[e].source in ("Payroll", "Expense Claims"):
                    continue  # salary or reimbursement to one's own account is normal, not a benefit
                for did, fname in docs.by_tx.get(e, []):
                    m = re.search(r"(ACCT-\d+)", fname)
                    if not m:
                        continue
                    acct = m.group(1)
                    keyed = (docs.payee_setup.get(acct) or {}).get("name")
                    for cand in link_by_acct.get(acct, []):
                        owner = (docs.person.get(cand[1]) or {}).get("name") or C.name(cand[1])
                        own_kind = cand[2] in ("own_account", "holder_employee", "signatory_employee")
                        if own_kind and keyed and owner and keyed == owner:
                            continue  # an account under the person's own name is not concealment
                        if own_kind and not own_account_is_hidden(acct, cand[1], owner, keyed, E[e], f):
                            continue
                        dids_out = list(cand[4]) + ([did] if did not in cand[4] else [])
                        link = (cand[0], cand[1], cand[2], cand[3] + ("; paid as '%s'" % keyed if keyed else ""), dids_out)
                        break
                    if link:
                        break
                if link:
                    break
        if not f.get("_link") and link and str(link[0]).startswith("ACCT-"):
            ent_accts = {a for tx in ent for a in docs.tx_accts.get(tx, ())}
            if len(ent_accts) > 1:
                own = [tx for tx in ent if link[0] in docs.tx_accts.get(tx, ())]
                if own:
                    ent = own
        if link:
            pid = link[1]
            st = C.by_pid.get(pid, {})
            beneficiary = {"pid": pid, "name": st.get("Name") or docs.person.get(pid, {}).get("name"),
                           "emp": st.get("Employee no"), "title": st.get("Title"), "why": [link[3]]}
            for did in link[4]:
                if did:
                    evidence.append({"ref": "pbc:" + did, "kind": "pbc", "quote": link[3],
                                     "loc": docs.doc_tx.get(did, "")})
            checks.append({"name": "benefit_link", "result": "pass", "detail": link[3], "ref": "pbc:" + link[4][0]})
        else:
            checks.append({"name": "benefit_link", "result": "fail",
                           "detail": "no document ties the money to an employee or household account yet",
                           "ref": None})
        # people and "why not the neighbours"
        oe_p = oe_by_role(E, ent, "preparer") if ent else {}
        oe_a = oe_by_role(E, ent, "approver") if ent else {}
        for pid, why in f["suspects"].items():
            if beneficiary and pid == beneficiary["pid"]:
                continue
            people.append({"pid": pid, "name": C.name(pid), "title": C.title(pid), "role_in_case": "suspect",
                           "oe": oe_p.get(pid) or oe_a.get(pid), "why_not": None if not link else
                           "acted in the case, but the money is tied to %s" % beneficiary["name"], "refs": []})
        for pid, why in f["traps"].items():
            people.append({"pid": pid, "name": C.name(pid), "title": C.title(pid),
                           "role_in_case": "executor", "oe": oe_p.get(pid) or oe_a.get(pid),
                           "why_not": why, "refs": ["records:access_rights/all.csv"]})
        if beneficiary:
            people.insert(0, {"pid": beneficiary["pid"], "name": beneficiary["name"], "title": beneficiary["title"],
                              "role_in_case": "beneficiary", "oe": None, "why_not": None, "refs": []})
        for e in ent[:5]:
            evidence.append({"ref": "ledger:" + e, "kind": "ledger", "quote": E[e].memo, "loc": str(E[e].date)})
            for did, fname in docs.by_tx.get(e, [])[:6]:
                evidence.append({"ref": "pbc:" + did, "kind": "pbc", "quote": fname, "loc": e})
        if f["note"]:
            checks.append({"name": "detector_note", "result": "na", "detail": f["note"], "ref": None})
        out_f.append({
            "id": "F-%03d" % i, "scheme_id": f["scheme_id"], "scheme": SCHEMES[f["scheme_id"]],
            "title": f["case"], "status": "draft", "amount": f["amount"],
            "severity": {"level": severity(f["amount"], pm), "materiality_pct": round(100.0 * f["amount"] / pm, 1) if pm else None,
                         "profit_impact": None},
            "entries": ent, "beneficiary": beneficiary, "people": people,
            "next_request": None if beneficiary else next_request(f, E, docs, C),
            "evidence": evidence, "checks": checks,
            "review": {"by": None, "at": None, "comment": None},
            "detector": f["detector"], "score": f["score"], "related_entries": f.get("related_entries", [])})

    # PBC requests and journal from the PBC documents folder
    requests, journal, metrics = [], [], {"units_spent": 0, "findings": len(out_f),
                                           "approved": 0, "synthetic": {}, "practice": {}}
    rq = os.path.join(a.pbc or "", "requests.jsonl")
    if os.path.exists(rq):
        for r in read_jsonl(rq):
            if not r.get("txid"):
                continue
            requests.append({"tx_id": r["txid"], "reason": r.get("reason"), "units": r.get("units") or 0,
                             "status": "received" if r.get("http") == 200 else "missing",
                             "documents": [d for d, _ in docs.by_tx.get(r["txid"], [])], "at": r.get("ts")})
            journal.append({"at": r.get("ts"), "actor": "system", "action": "pbc_request", "target": r["txid"],
                            "detail": r.get("reason")})
            metrics["units_spent"] += r.get("units") or 0
    ac = os.path.join(a.pbc or "", "submissions.jsonl")
    if not os.path.exists(ac):  # name used by the evaluation service client
        ac = os.path.join(a.pbc or "", "accusations.jsonl")
    if os.path.exists(ac):
        right = wrong = 0
        for r in read_jsonl(ac):
            resp = r.get("response") or {}
            ok = resp.get("correct")
            right += 1 if ok else 0
            wrong += 1 if ok is False else 0
            journal.append({"at": r.get("ts"), "actor": "auditor", "action": "finding_submitted",
                            "target": r.get("name"), "detail": resp.get("message")})
        metrics["practice"] = {"correct": right, "wrong": wrong, "units": metrics["units_spent"]}
    acc_p = getattr(a, "accuracy_report", None)
    if acc_p and os.path.exists(acc_p):
        try:
            with open(acc_p, encoding="utf-8") as fh:
                metrics["synthetic"] = json.load(fh).get("synthetic", {})
            metrics["synthetic"]["source"] = os.path.basename(acc_p)
        except (OSError, ValueError):
            pass
    for d in draft_submissions(out_f, E, C, docs, a):
        journal.append({"at": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S"), "actor": "system",
                        "action": "submission_draft", "target": d["name"], "detail": "review gate: %s" % d.get("_guard")})
    eng = {"engagement": {"id": a.engagement_id, "company": a.company, "period_from": str(min(e.date for e in E.values())),
                          "period_to": str(max(e.date for e in E.values())), "ledger_rows": sum(len(e.lines) for e in E.values()),
                          "entries": len(E), "generated_at": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "tool_version": TOOL_VERSION,
                          # ISA 320 thresholds; severity.materiality_pct of a finding is % of performance materiality
                          "materiality": ({"overall": mat.get("overall_materiality"), "performance": pm,
                                           "trivial": mat.get("clearly_trivial_threshold"),
                                           "benchmark": (mat.get("benchmarks", {}).get(mat.get("selected_benchmark"), {}) or {}).get("label")
                                                        or mat.get("selected_benchmark"),
                                           "basis": "severity.materiality_pct = finding amount as % of performance materiality"}
                                          if pm else None)},
           "findings": out_f, "requests": requests, "journal": sorted(journal, key=lambda j: j["at"] or ""),
           "metrics": metrics}
    os.makedirs(a.out, exist_ok=True)
    # optional English reasons for logged PBC requests: <pbc>/request_reasons.json {tx_id: reason}
    rmap_p = getattr(a, "request_reasons", None) or os.path.join(a.pbc or "", "request_reasons.json")
    rmap = {}
    if a.pbc or getattr(a, "request_reasons", None):
        try:
            with open(rmap_p, encoding="utf-8") as fh:
                rmap = json.load(fh)
        except (OSError, ValueError):
            rmap = {}
    for r in eng["requests"]:
        r["reason"] = rmap.get(r["tx_id"], r["reason"])
    for j in eng["journal"]:
        if j["action"] == "pbc_request":
            j["detail"] = rmap.get(j["target"], j["detail"])
    path = os.path.join(a.out, "engagement.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(eng, fh, ensure_ascii=False, indent=1, default=str)
    nb = sum(1 for f in out_f if f["beneficiary"])
    if getattr(a, "store", None):  # optional, off by default: the only network use of `run`
        from . import store_clickhouse as SC
        counts = SC.store(eng, E, SC.parse_store(a.store))
        print("clickhouse: %s" % ", ".join("%s %d" % kv for kv in counts.items()))
    print("engagement.json: %d findings, %d with beneficiary, %d requests, %.1fs -> %s"
          % (len(out_f), nb, len(requests), time.time() - t0, path))
    return eng
