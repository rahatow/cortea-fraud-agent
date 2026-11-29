#!/usr/bin/env python3
"""Pre-submission review gate (engagement quality review of one finding).

Deterministic, no AI, no network. Before a finding that names a person leaves the engagement, the gate checks:
  SCHEMA      submission fields and limits;
  IDENTITY    the person by Person ID / Employee no, homonym warning (Q5);
  GROUNDING   every cited entry and records/ path exists;
  Q1          cited entries are posted and not only voids, reversals or refunds;
  Q6          every cited document_id is in a received PBC response;
  Q2          no disclosed interest in the cited supplier (decoy);
  Q3          involvement is not explained by job volume (Mantel-Haenszel O/E, executor trap);
  Q7          a PBC document ties the money to the person's own account, household, address or ownership;
  APPROVAL    a named auditor approved the finding; the second reviewer, if named, is a different person.
Q4 (authority limit and delegations) is reported, not blocking.

Submission JSON: the fields sent to the evaluation service (name, employee_id, transaction_ids, document_ids,
reasoning) plus review metadata that is never sent: _pbc_ids, _traps_checked, _approved_by, _second_reviewer,
_benefit_link, _override_decoy_reason, _override_mh_reason.
"""
import collections
import csv
import datetime
import json
import math
import os
import pathlib
import re


def read_records_table(path):
    """Read Cortea records CSV (skips 3-7 line metadata header before blank line)."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    header_keys = ("Role", "Person ID", "From", "Filed on", "Supplier ID", "Customer ID")
    for idx, row in enumerate(rows):
        if len(row) >= 3 and row[0] in header_keys:
            hdr = row
            return [dict(zip(hdr, r)) for r in rows[idx + 1:] if len(r) >= len(hdr) and r[0]]
    return []


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    if "/" in s:
        m, d, y = s.split("/")
        return datetime.date(int(y), int(m), int(d))
    if "-" in s:
        y, m, d = s.split("-")
        return datetime.date(int(y), int(m), int(d))
    return None


def entry_amount(lines):
    """Largest debit or credit block (avoids double-counting compound Sales CN entries)."""
    debits = [float(r.get("Debit") or 0.0) for r in lines]
    return round(max(debits) if debits else 0.0, 2)


def load_ledger(ledger_path):
    entries = collections.OrderedDict()
    with open(ledger_path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            entries.setdefault(row["Entry number"], []).append(row)
    return entries


def load_staff(records_dir):
    rows = read_records_table(records_dir / "company" / "staff-directory.csv")
    by_pid = {}
    by_emp = {}
    surnames = collections.Counter()
    for r in rows:
        pid = r["Person ID"].strip()
        emp = r["Employee no"].strip()
        name = r["Name"].strip()
        by_pid[pid] = r
        by_emp[emp] = r
        parts = name.split()
        if parts:
            surnames[parts[-1].lower()] += 1
    return by_pid, by_emp, surnames


def load_disclosures(records_dir):
    p = records_dir / "disclosures" / "all.csv"
    if not p.exists():
        return []
    return read_records_table(p)


def load_delegations(records_dir):
    p = records_dir / "delegations" / "all.csv"
    if not p.exists():
        return []
    return read_records_table(p)


def load_authority_matrix(records_dir):
    p = records_dir / "authority_matrix" / "all.csv"
    if not p.exists():
        p = records_dir / "company" / "authority-matrix.csv"
    if not p.exists():
        return {}
    out = {}
    for r in read_records_table(p):
        title = r.get("Title", "").strip().lower()
        lim_raw = r.get("Approval limit", "").strip()
        lim = float("inf") if lim_raw.lower() == "unlimited" else (float(lim_raw) if lim_raw else None)
        out[title] = {"role": r.get("Role", "").strip(), "limit": lim, "scope": r.get("Scope", "").strip()}
    return out


def extract_counterparty(lines):
    memo = lines[0].get("Memo", "")
    m = re.match(r"Wire payment - (.+?)(?:\s+(?:per agreement|service fee|settlement of account|relocation allowance|retainer|consulting)\b|$)",
                 memo)
    if m:
        return m.group(1).strip()
    m = re.match(r"AP pymt - (.+?) inv \S+", memo)
    if m:
        return m.group(1).strip()
    m = re.match(r"(.+?) inv \S+$", memo)
    if m:
        return m.group(1).strip()
    return ""


def mantel_haenszel_oe(entries, flagged_ids, target_pid):
    """Compute pre-specified work-stratum O/E for target_pid on flagged_ids .

    Pre-specified strata by Source:
    - Expense Claims (if target is Approver, not Preparer): stratum = Preparer ID (claimant)
    - Accounts Payable / Cash Disbursements: stratum = counterparty (supplier)
    - General: stratum = amount band (<10k vs >=10k)
    Returns dict with O, E, oe, z, role_in_flagged, stratum_name, or None if not applicable.
    """
    flagged = [e for e in flagged_ids if e in entries]
    if not flagged:
        return None
    sources = collections.Counter(entries[e][0]["Source"] for e in flagged)
    main_src = sources.most_common(1)[0][0]
    flagged_src = set(e for e in flagged if entries[e][0]["Source"] == main_src)

    # Determine whether target acts as Preparer, Approver, or Self-Approver on flagged entries
    prep_cnt = sum(1 for e in flagged_src if entries[e][0].get("Preparer ID") == target_pid)
    appr_cnt = sum(1 for e in flagged_src if entries[e][0].get("Approver ID") == target_pid)
    self_cnt = sum(
        1 for e in flagged_src
        if entries[e][0].get("Preparer ID") == target_pid and entries[e][0].get("Approver ID") == target_pid
    )
    if self_cnt > 0:
        return {
            "source": main_src,
            "role_in_flagged": "self_approver",
            "O": self_cnt,
            "E": 0.0,
            "oe": float("inf"),
            "z": float("inf"),
            "explained_by_job": False,
        }
    if prep_cnt == 0 and appr_cnt == 0:
        return {
            "source": main_src,
            "role_in_flagged": "not_in_ledger_actor",
            "O": 0,
            "E": 0.0,
            "oe": None,
            "z": None,
            "explained_by_job": False,
        }

    # Pre-specified role and stratum
    if main_src == "Expense Claims":
        if prep_cnt >= appr_cnt:
            # Target is the claimant (preparer) -> stratum is 'all'
            who_fn = lambda k: entries[k][0].get("Preparer ID", "")
            stratum_fn = lambda k: "all"
            role_label = "claimant"
            stratum_name = "all"
        else:
            # Target is the approver -> stratum is claimant (job-conditioned)
            who_fn = lambda k: entries[k][0].get("Approver ID", "")
            stratum_fn = lambda k: entries[k][0].get("Preparer ID", "")
            role_label = "approver"
            stratum_name = "claimant"
    elif main_src in ("Accounts Payable", "Cash Disbursements"):
        if prep_cnt >= appr_cnt:
            who_fn = lambda k: entries[k][0].get("Preparer ID", "")
            stratum_fn = lambda k: extract_counterparty(entries[k])
            role_label = "preparer"
            stratum_name = "supplier"
        else:
            who_fn = lambda k: entries[k][0].get("Approver ID", "")
            stratum_fn = lambda k: (
                extract_counterparty(entries[k]),
                "hi" if entry_amount(entries[k]) >= 10000 else "lo",
            )
            role_label = "approver"
            stratum_name = "supplier_x_tier"
    else:
        who_fn = (
            (lambda k: entries[k][0].get("Preparer ID", ""))
            if prep_cnt >= appr_cnt
            else (lambda k: entries[k][0].get("Approver ID", ""))
        )
        stratum_fn = lambda k: "hi" if entry_amount(entries[k]) >= 10000 else "lo"
        role_label = "preparer" if prep_cnt >= appr_cnt else "approver"
        stratum_name = "amount_band"

    universe = [k for k, v in entries.items() if v[0]["Source"] == main_src]
    strata = collections.defaultdict(list)
    for k in universe:
        strata[stratum_fn(k)].append(k)

    O = 0
    Ex = 0.0
    Var = 0.0
    for ks in strata.values():
        nf = sum(1 for k in ks if k in flagged_src)
        if nf == 0:
            continue
        n = len(ks)
        cnt_target = sum(1 for k in ks if who_fn(k) == target_pid)
        q = cnt_target / float(n)
        Ex += nf * q
        Var += nf * q * (1.0 - q)
        for k in ks:
            if k in flagged_src and who_fn(k) == target_pid:
                O += 1

    oe = (O / Ex) if Ex > 0 else float("inf")
    z = ((O - Ex) / math.sqrt(Var)) if Var > 0 else (0.0 if abs(O - Ex) < 1e-9 else float("inf"))
    # Explained by job if target is an executor/approver (not claimant), O >= 3, and O/E <= 1.25
    explained = (role_label != "claimant") and (O >= 3) and (oe <= 1.25)
    return {
        "source": main_src,
        "role_in_flagged": role_label,
        "stratum": stratum_name,
        "O": O,
        "E": round(Ex, 2),
        "oe": round(oe, 3) if math.isfinite(oe) else "inf",
        "z": round(z, 2) if math.isfinite(z) else "inf",
        "explained_by_job": explained,
    }


def _strip_html(raw):
    txt = re.sub(r"<style[^>]*>.*?</style>", " ", raw, flags=re.S | re.I)
    txt = re.sub(r"<script[^>]*>.*?</script>", " ", txt, flags=re.S | re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s*\.{2,}\s*:\s*", " ", txt)  # dot-leader labels: "Account holder .... : name" -> "Account holder name"
    return re.sub(r"\s+", " ", txt).strip()


def _parse_personnel_file_doc(txt):
    """Extract payroll/reimbursement accounts, home address, and household names from personnel_file HTML."""
    accts = set()
    for lbl in ("Payroll account", "Expense reimbursement account"):
        m = re.search(lbl + r"\s+(ACCT-\d+)", txt)
        if m:
            accts.add(m.group(1))
    addr = None
    m_addr = re.search(r"Home address\s+([0-9][^;]+;\s*[A-Za-z ]+?)(?:\s+Payroll account|\s+Expense|\s+Monthly)", txt)
    if m_addr:
        addr = re.sub(r"\s+", " ", m_addr.group(1)).strip().lower()
    household = set()
    m_hh = re.search(r"Emergency contacts and household\s+Contact\s+Relationship\s+Address\s+(.*?)(?:HR actions|$)", txt)
    if m_hh:
        block = m_hh.group(1)
        for m_name in re.finditer(r"([A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+)\s+(?:spouse|partner|sibling|parent|child|adult child|relative|friend|other)", block, flags=re.I):
            household.add(m_name.group(1).strip())
    return accts, addr, household


def _load_receipt_checker():
    """Deterministic claim and receipt parsers (receipts.py)."""
    from . import receipts as cr
    return cr


def _claim_form_belongs_to_accused(html_text, pid, person_name):
    """Return True iff the claim_form HTML names pid or person_name as Claimant (not Approver)."""
    txt = _strip_html(html_text)
    m_pid = re.search(r"Person ID\s+(p-\d+)", txt)
    if m_pid:
        if m_pid.group(1).strip() == pid:
            return True
    m_claimant = re.search(
        r"Claimant\s+(.*?)(?:\s+Employee number|\s+Person ID|\s+Department|\s+Approved by|$)",
        txt,
    )
    if m_claimant and person_name and person_name.lower() in m_claimant.group(1).lower():
        return True
    return False


def _verify_expense_inflation_link(pbc_dir, pid, person_name, cited_files, pbc_ids):
    """Benefit-Link Rule (b): deterministic EXPENSE_INFLATION_MATCH check.

    Triggers only when cited document_ids include a claim_form (or expense_receipt) for the person,
    and either:
      1. A parsed receipt (HTML/PDF) on the person's claim_form has `claimed - receipt_total >= 1.00`
         (excluding no-receipt daily allowances where no receipt exists); OR
      2. Two distinct claims belonging to the person cite the exact same non-empty `receipt_no`.
    """
    docs_dir = pathlib.Path(pbc_dir) / "docs"
    pbc_dir = pathlib.Path(pbc_dir) / "pbc"

    cited_claim_files = []
    cited_receipt_files = []
    for did, fpath in cited_files:
        fl = fpath.name.lower()
        if "claim_form-" in fl and fpath.suffix.lower() in (".html", ".htm"):
            cited_claim_files.append((did, fpath))
        elif "expense_receipt-" in fl:
            cited_receipt_files.append((did, fpath))

    if not cited_claim_files and not cited_receipt_files:
        return []

    try:
        cr = _load_receipt_checker()
    except Exception:
        return []

    # Map each cached PBC TX in pbc_ids to its claim_form and expense_receipt files
    tx_packets = collections.OrderedDict()
    for txid in (pbc_ids or []):
        pf = pbc_dir / ("%s.json" % txid)
        if not pf.is_file():
            continue
        try:
            data = json.loads(pf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        c_list = []
        r_list = []
        for doc in data.get("documents", []):
            if not isinstance(doc, dict):
                continue
            did = doc.get("document_id") or doc.get("id") or ""
            if not did:
                continue
            matches = sorted(docs_dir.glob(did + "__*"))
            if not matches:
                continue
            fp = matches[0]
            fl = fp.name.lower()
            if "claim_form-" in fl and fp.suffix.lower() in (".html", ".htm"):
                c_list.append((did, fp))
            elif "expense_receipt-" in fl:
                r_list.append((did, fp))
        if c_list or r_list:
            tx_packets[txid] = {"claims": c_list, "receipts": r_list}

    # Determine which TX packets are referenced by cited claim_form / expense_receipt docs
    cited_dids = set(did for did, _fp in cited_claim_files) | set(did for did, _fp in cited_receipt_files)
    cited_txs = set()
    for txid, pkt in tx_packets.items():
        pkt_dids = set(d for d, _ in pkt["claims"]) | set(d for d, _ in pkt["receipts"])
        if pkt_dids & cited_dids:
            cited_txs.add(txid)

    # Also support claim_form / expense_receipt pairs cited directly even if pbc_ids didn't list them
    if not cited_txs and cited_claim_files:
        tx_packets["_cited_direct"] = {"claims": cited_claim_files, "receipts": cited_receipt_files}
        cited_txs.add("_cited_direct")

    evidence = []
    # Track receipt_no -> list of (claim_key, claim_id, did, filename) across the person's distinct claims
    receipt_no_refs = collections.defaultdict(list)

    for txid, pkt in tx_packets.items():
        if not pkt["claims"]:
            continue
        c_did, c_path = pkt["claims"][0]
        raw_html = c_path.read_text(encoding="utf-8", errors="replace")
        if not _claim_form_belongs_to_accused(raw_html, pid, person_name):
            continue

        claim_info = cr.parse_claim_form(str(c_path), fallback_claim=c_path.name.split("__", 1)[-1])
        claim_id = claim_info.get("claim_id") or txid
        claim_lines = claim_info.get("lines") or []
        is_cited_tx = txid in cited_txs

        # Collect receipts for this claim (deduped by doc_id)
        seen_r = set()
        pkt_receipts = []
        for r_did, r_path in pkt["receipts"]:
            if r_did not in seen_r:
                seen_r.add(r_did)
                pkt_receipts.append((r_did, r_path))

        for r_did, r_path in pkt_receipts:
            r_fn = r_path.name.split("__", 1)[-1]
            r_info = cr.parse_receipt(str(r_path))
            if r_info.get("needs_vision"):
                continue

            r_no = (r_info.get("receipt_no") or "").strip()
            if r_no:
                receipt_no_refs[r_no].append((txid, claim_id, r_did, r_fn, is_cited_tx))

            # Only check claimed > receipt inflation on TXs actually cited in document_ids
            if not is_cited_tx:
                continue
            rt = r_info.get("receipt_total")
            if rt is None:
                continue
            cl = cr._match_receipt_to_line(r_fn, r_info, claim_lines)
            if cl is not None:
                claimed_val = cl.get("claimed")
                line_label = "line %s" % cl.get("line_no")
            elif len(pkt_receipts) == 1 and claim_info.get("total_claimed") is not None:
                claimed_val = claim_info.get("total_claimed")
                line_label = "total"
            else:
                claimed_val = None
                line_label = ""
            if claimed_val is not None and (claimed_val - rt) >= 1.00 - 1e-9:
                diff = claimed_val - rt
                r_no_tag = (", receipt %s" % r_no) if r_no else ""
                evidence.append(
                    "EXPENSE_INFLATION_MATCH: %s (%s) on %s %s: claimed %.2f > receipt %.2f (+%.2f%s)"
                    % (r_did, r_fn, claim_id, line_label, claimed_val, rt, diff, r_no_tag)
                )

    # Check duplicate receipt_no across two distinct claims belonging to the person (at least one cited)
    for r_no, refs in sorted(receipt_no_refs.items()):
        distinct_claims = collections.OrderedDict()
        for txid, claim_id, r_did, r_fn, is_cited_tx in refs:
            if txid not in distinct_claims:
                distinct_claims[txid] = (claim_id, r_did, r_fn, is_cited_tx)
        if len(distinct_claims) >= 2 and any(v[3] for v in distinct_claims.values()):
            desc = ", ".join("%s (%s)" % (v[0], v[2]) for v in distinct_claims.values())
            evidence.append(
                "EXPENSE_INFLATION_MATCH: duplicate receipt_no '%s' across distinct claims: %s"
                % (r_no, desc)
            )

    return evidence


def _parse_registry_extract_doc(txt):
    """Parse entity name, registration number, registered address, and owners from stripped registry_extract HTML.

    Supports both Cortea templates:
      - Unnumbered fields ('Entity ...', 'Registered address ...')
      - Numbered fields ('01 Entity ...', '06 Registered address ...')
    """
    m_ent = re.search(
        r"(?:\b01\s+)?Entity\s+(.*?)(?:\s+(?:\b02\s+)?Legal form|\s+(?:\b03\s+)?Jurisdiction|$)",
        txt,
    )
    entity = m_ent.group(1).strip() if m_ent else ""
    m_reg = re.search(r"Registration number\s+(REG[A-Z]*-\d+)", txt)
    reg_no = m_reg.group(1).strip() if m_reg else ""
    m_addr = re.search(
        r"(?:\b06\s+)?Registered address\s+(.*?)(?:\s+(?:Shareholders|Members|Partners|Directors|Managers|Officers)\b|$)",
        txt,
    )
    reg_addr = re.sub(r"\s+", " ", m_addr.group(1)).strip().lower() if m_addr else ""
    owners = []
    for nm, pct in re.findall(r"([A-Z][A-Za-z&.,'\- ]{2,80}?)\s+(\d{1,3}) percent", txt):
        nm = re.sub(
            r"^(?:Shareholders|Members|Partners|Name Holding Since|Holding Since|Name)\s+",
            "",
            nm.strip(),
        )
        nm = re.sub(r"^.*\b(?:\d{4}|Since)\s+", "", nm).strip()
        if nm and nm != entity:
            owners.append((nm, int(pct)))
    return {
        "entity": entity,
        "reg_no": reg_no,
        "reg_addr": reg_addr,
        "owners": owners,
    }


def _accused_signed_goods_without_stores_log(
    docs_dir, pbc_dir, pbc_ids, valid_tx, entries, pid, person_name, reg_entity="", reg_no=""
):
    """Return (confirmed, detail) verifying that the person personally signed a goods_receipt
    with Category=goods and Stores log entry=None recorded (the scheme example, step 7).

    Household ownership, a home address match and self-onboarding are not enough when the goods were
    independently received by stores or the department.
    """
    def _mentions_accused(val):
        s = (val or "").strip()
        if not s or "none recorded" in s.lower():
            return False
        sl = s.lower()
        return (bool(pid) and pid.lower() in sl) or (bool(person_name) and person_name.lower() in sl)

    supplier_ids = set()
    if docs_dir.is_dir() and (reg_no or reg_entity):
        ent_lc = reg_entity.lower()
        for vm in sorted(docs_dir.glob("*__vendor_master-*.csv")):
            raw = vm.read_text(encoding="utf-8", errors="replace")
            if (reg_no and reg_no in raw) or (ent_lc and ent_lc in raw.lower()):
                m_sid = re.search(r"\b(supplier-\d+)\b", raw)
                if m_sid:
                    supplier_ids.add(m_sid.group(1))

    candidate_files = collections.OrderedDict()
    valid_tx_set = set(valid_tx or [])
    if pbc_dir.is_dir():
        for txid in (pbc_ids or []):
            if txid in entries and txid not in valid_tx_set:
                if entries[txid][0].get("Source") in ("Payroll", "Expense Claims"):
                    continue
            pf = pbc_dir / ("%s.json" % txid)
            if not pf.is_file():
                continue
            try:
                data = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for doc in data.get("documents", []):
                if not isinstance(doc, dict):
                    continue
                did = doc.get("document_id") or doc.get("id") or ""
                if not did:
                    continue
                for fp in sorted(docs_dir.glob(did + "__*")):
                    short_lc = fp.name.split("__", 1)[-1].lower()
                    if short_lc.startswith("goods_receipt-"):
                        candidate_files[str(fp)] = fp

    if docs_dir.is_dir() and (supplier_ids or reg_entity):
        ent_lc = reg_entity.lower()
        for fp in sorted(docs_dir.glob("*__goods_receipt-*")):
            if str(fp) in candidate_files:
                continue
            if fp.suffix.lower() not in (".html", ".htm", ".csv"):
                continue
            raw = fp.read_text(encoding="utf-8", errors="replace")
            if any(sid in raw for sid in supplier_ids) or (ent_lc and ent_lc in raw.lower()):
                candidate_files[str(fp)] = fp

    for fp in candidate_files.values():
        short_name = fp.name.split("__", 1)[-1]
        if fp.suffix.lower() not in (".html", ".htm", ".csv"):
            continue
        raw = fp.read_text(encoding="utf-8", errors="replace")
        txt = _strip_html(raw) if fp.suffix.lower() in (".html", ".htm") else raw
        has_goods_cat = bool(re.search(r"Category[ .:|]*goods\b", txt, flags=re.I))
        has_no_stores = bool(re.search(r"Stores log entry\b.{0,80}?None recorded", txt, flags=re.I))
        if not (has_goods_cat and has_no_stores):
            continue
        for m in re.finditer(
            r"Accepted by[ .:|]*([^:\n]{2,120}?)(?:\s+(?:Stores log|Logged by|Bay|Carrier|Site|$))",
            txt,
            flags=re.I,
        ):
            if _mentions_accused(m.group(1)):
                return True, "Accepted by the person with Category=goods and Stores log=None recorded in %s" % short_name

    return False, ""


def _accused_personally_acted_on_supplier(
    docs_dir, pbc_dir, pbc_ids, valid_tx, entries, pid, person_name, reg_entity="", reg_no=""
):
    """Return (acted, detail) verifying that the person personally acted on the supplier/transactions.

    A bare registry_extract owner-name match is NOT sufficient: the evaluation service rejected such cases.
    Requires a second factor: the person appears as Preparer ID / Approver ID on any cited
    ledger entry, OR appears in cached vendor_master / entry_change_history / purchase_order /
    goods_receipt / payee_setup / approval_record / journal_voucher / entry_correspondence
    for that supplier/transactions as onboarder/requester/receiver/approver/account-enterer.
    """
    def _mentions_accused(val):
        s = (val or "").strip()
        if not s or "none recorded" in s.lower():
            return False
        sl = s.lower()
        return (bool(pid) and pid.lower() in sl) or (bool(person_name) and person_name.lower() in sl)

    # 1. Ledger personal action on any cited transaction
    for t in (valid_tx or []):
        r0 = entries[t][0]
        if pid and r0.get("Preparer ID") == pid:
            return True, "ledger Preparer on %s" % t
        if pid and r0.get("Approver ID") == pid:
            return True, "ledger Approver on %s" % t

    # 2. Identify supplier_id(s) matching reg_no or reg_entity from cached vendor_master files
    supplier_ids = set()
    if docs_dir.is_dir() and (reg_no or reg_entity):
        ent_lc = reg_entity.lower()
        for vm in sorted(docs_dir.glob("*__vendor_master-*.csv")):
            raw = vm.read_text(encoding="utf-8", errors="replace")
            if (reg_no and reg_no in raw) or (ent_lc and ent_lc in raw.lower()):
                m_sid = re.search(r"\b(supplier-\d+)\b", raw)
                if m_sid:
                    supplier_ids.add(m_sid.group(1))

    action_prefixes = (
        "vendor_master-",
        "entry_change_history-",
        "purchase_order-",
        "goods_receipt-",
        "payee_setup-",
        "approval_record-",
        "journal_voucher-",
        "entry_correspondence-",
    )

    # 3. Collect scoped action documents (non-self pbc_ids packets + supplier-linked cached docs)
    candidate_files = collections.OrderedDict()
    valid_tx_set = set(valid_tx or [])
    if pbc_dir.is_dir():
        for txid in (pbc_ids or []):
            if txid in entries and txid not in valid_tx_set:
                if entries[txid][0].get("Source") in ("Payroll", "Expense Claims"):
                    continue
            pf = pbc_dir / ("%s.json" % txid)
            if not pf.is_file():
                continue
            try:
                data = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for doc in data.get("documents", []):
                if not isinstance(doc, dict):
                    continue
                did = doc.get("document_id") or doc.get("id") or ""
                if not did:
                    continue
                for fp in sorted(docs_dir.glob(did + "__*")):
                    short_lc = fp.name.split("__", 1)[-1].lower()
                    if any(short_lc.startswith(pfx) for pfx in action_prefixes):
                        candidate_files[str(fp)] = fp

    if docs_dir.is_dir() and (supplier_ids or reg_entity):
        ent_lc = reg_entity.lower()
        for pfx in action_prefixes:
            for fp in sorted(docs_dir.glob("*__%s*" % pfx)):
                if str(fp) in candidate_files:
                    continue
                if fp.suffix.lower() not in (".html", ".htm", ".csv"):
                    continue
                raw = fp.read_text(encoding="utf-8", errors="replace")
                if any(sid in raw for sid in supplier_ids) or (ent_lc and ent_lc in raw.lower()):
                    candidate_files[str(fp)] = fp

    # 4. Inspect each scoped action document for personal action by the person
    for fp in candidate_files.values():
        short_name = fp.name.split("__", 1)[-1]
        short_lc = short_name.lower()
        if fp.suffix.lower() not in (".html", ".htm", ".csv"):
            continue
        raw = fp.read_text(encoding="utf-8", errors="replace")
        txt = _strip_html(raw) if fp.suffix.lower() in (".html", ".htm") else raw

        if short_lc.startswith("entry_change_history-"):
            m_onb = re.search(r"Supplier onboarded by,([^\n]+)", raw, flags=re.I)
            if m_onb and _mentions_accused(m_onb.group(1)):
                return True, "Supplier onboarded by in %s" % short_name
            in_changes = False
            for row in csv.reader(raw.splitlines()):
                if len(row) >= 2 and row[0].strip().lower() == "changed at":
                    in_changes = True
                    continue
                if in_changes and len(row) >= 2 and _mentions_accused(row[1]):
                    return True, "Changed by in %s" % short_name

        elif short_lc.startswith("vendor_master-"):
            for row in csv.reader(raw.splitlines()):
                if len(row) >= 2 and any(k in row[0].lower() for k in ("onboarded by", "created by", "changed by", "approved by")):
                    if _mentions_accused(row[1]):
                        return True, "%s in %s" % (row[0].strip(), short_name)

        elif short_lc.startswith("purchase_order-"):
            for m in re.finditer(
                r"(Requested by|Approved by|Prepared by|Ordered by)[ .:|]*([^:\n]{2,120}?)(?:\s+(?:Payment terms|Delivery terms|Supplier|Category|Order date|Item|$))",
                txt,
                flags=re.I,
            ):
                if _mentions_accused(m.group(2)):
                    return True, "%s in %s" % (m.group(1), short_name)

        elif short_lc.startswith("goods_receipt-"):
            for m in re.finditer(
                r"(Accepted by|Received by|Logged by)[ .:|]*([^:\n]{2,120}?)(?:\s+(?:Stores log|Logged by|Bay|Carrier|Site|$))",
                txt,
                flags=re.I,
            ):
                if _mentions_accused(m.group(2)):
                    return True, "%s in %s" % (m.group(1), short_name)

        elif short_lc.startswith("payee_setup-"):
            _pn, _sf, entered_by = _parse_payee_setup_doc(txt)
            if _mentions_accused(entered_by):
                return True, "Account entered by in %s" % short_name

        elif short_lc.startswith("approval_record-"):
            for m in re.finditer(
                r"(Approved by|preparer)\s+([^:\n]{2,120}?)(?:\s+(?:Approved by|Decided on|Item|$))",
                txt,
                flags=re.I,
            ):
                if _mentions_accused(m.group(2)):
                    return True, "%s in %s" % (m.group(1), short_name)

        elif short_lc.startswith("journal_voucher-"):
            for row in csv.reader(raw.splitlines()):
                if len(row) >= 2 and row[0].strip().lower() in ("prepared by", "approved by", "approval recorded by"):
                    if _mentions_accused(row[1]):
                        return True, "%s in %s" % (row[0].strip(), short_name)

        elif short_lc.startswith("entry_correspondence-"):
            for m in re.finditer(r"([A-Z][^\n(]{1,80}?)\s*\((p-\d+)\)\s+\d{4}-\d{2}-\d{2}", txt):
                if _mentions_accused("%s (%s)" % (m.group(1), m.group(2))):
                    return True, "correspondence sender in %s" % short_name

    return False, ""


def _parse_payee_setup_doc(txt):
    """Extract payee name, setup source, and entering user from stripped payee_setup HTML."""
    m_name = re.search(
        r"Payee name as keyed\s+(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Address as keyed|\s+Set up from|$)",
        txt,
        flags=re.I,
    )
    payee_name = m_name.group(1).strip() if m_name else ""
    m_setup = re.search(
        r"Set up from\s+(.*?)(?:\s+First paid on|\s+First payment|\s+Account entered on that payment by|$)",
        txt,
        flags=re.I,
    )
    setup_from = m_setup.group(1).strip() if m_setup else ""
    m_entered = re.search(
        r"Account entered on that payment by\s+(.*?)$",
        txt,
        flags=re.I,
    )
    entered_by = m_entered.group(1).strip() if m_entered else ""
    return payee_name, setup_from, entered_by


def _payee_setup_confirms_accused_entry(docs_dir, acct_ids, pid, person_name, current_txt=None, is_payee_setup=False):
    """Return (confirmed, setup_from, entered_by) for bare ADDRESS_MATCH guard.

    Accepts a bare ADDRESS_MATCH (holder != the person/household) ONLY when the corresponding
    payee_setup record is NOT from 'supplier master' AND 'Account entered on that payment by'
    names the person (person_name or pid).
    """
    candidates = []
    if is_payee_setup and current_txt is not None:
        candidates.append(current_txt)
    else:
        for acct in sorted(acct_ids or ()):
            for pf in sorted(docs_dir.glob("*__payee_setup-%s.html" % acct)):
                candidates.append(_strip_html(pf.read_text(encoding="utf-8", errors="replace")))

    for ctxt in candidates:
        _payee_name, setup_from, entered_by = _parse_payee_setup_doc(ctxt)
        setup_lc = setup_from.lower()
        entered_lc = entered_by.lower()
        not_supplier_master = bool(setup_lc) and ("supplier master" not in setup_lc)
        entered_by_accused = (
            bool(entered_lc)
            and ("none recorded" not in entered_lc)
            and (
                (bool(pid) and pid.lower() in entered_lc)
                or (bool(person_name) and person_name.lower() in entered_lc)
            )
        )
        if not_supplier_master and entered_by_accused:
            return True, setup_from, entered_by
    return False, "", ""


def _payee_employee_shared_home_no_change(docs_dir, valid_tx, entries, pid, own_addr, by_emp, by_pid):
    """Return set of ACCT-* that belong to a cohabiting employee with NO bank-detail change.

    Applies when cited transactions are payroll or employee-named wires (e.g. relocation allowance)
    paid to another real employee who shares the person's home address and has no bank_change_history
    recording a change to that account.
    """
    if not own_addr or not valid_tx:
        return set()
    name_to_pid = {
        r["Name"].strip(): p for p, r in (by_pid or {}).items() if r.get("Name")
    }
    tx_other_pids = set()
    for t in valid_tx:
        r0 = entries[t][0]
        src = r0.get("Source", "")
        memo = r0.get("Memo", "")
        other_pid = None
        if src == "Payroll":
            m_emp = re.search(r"\bemployee\s+(\d+)\b", memo, flags=re.I)
            if m_emp and by_emp and m_emp.group(1) in by_emp:
                other_pid = by_emp[m_emp.group(1)]["Person ID"].strip()
        elif src == "General" and memo.startswith("Wire payment - "):
            cp = extract_counterparty(entries[t])
            if cp in name_to_pid:
                other_pid = name_to_pid[cp]
        if other_pid and other_pid != pid:
            tx_other_pids.add(other_pid)
        else:
            # If any cited tx is not paid to another real employee, don't suppress
            return set()

    exempt_accts = set()
    for opid in tx_other_pids:
        other_addr = None
        other_accts = set()
        for f in docs_dir.glob("*__personnel_file-%s.*" % opid):
            txt = _strip_html(f.read_text(encoding="utf-8", errors="replace"))
            accts, addr, _hh = _parse_personnel_file_doc(txt)
            other_accts |= accts
            if addr:
                other_addr = addr
        if not other_addr or other_addr != own_addr:
            continue
        changed_accts = set()
        for f in docs_dir.glob("*__bank_change_history-%s.csv" % opid):
            raw = f.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"ACCT-\d+", raw):
                changed_accts.add(m.group(0))
        exempt_accts |= (other_accts - changed_accts)
    return exempt_accts


def _payee_employee_old_payroll_accounts(docs_dir, valid_tx, entries, pid, by_emp):
    """Return set of ACCT-* that were the paid employee `opid`'s OWN prior payroll account.

    Prevents a false link when the person `pid` is checked on the real employee `opid`'s legitimate
    earlier payroll entry, paid to an account that `opid` later gave up and that was reused for `pid`.
    Keeps the forward ghost-payroll proof (the person checked on a ghost's payroll paid to the
    person's own old payroll account).
    """
    if not valid_tx or not docs_dir.is_dir():
        return set()
    other_pids = set()
    for t in valid_tx:
        r0 = entries[t][0]
        if r0.get("Source") != "Payroll":
            continue
        m_emp = re.search(r"\bemployee\s+(\d+)\b", r0.get("Memo", ""), flags=re.I)
        if m_emp and by_emp and m_emp.group(1) in by_emp:
            opid = by_emp[m_emp.group(1)]["Person ID"].strip()
            if opid and opid != pid:
                other_pids.add(opid)
    if not other_pids:
        return set()

    exempt = set()
    for opid in other_pids:
        old_a = set()
        new_a = set()
        for f in docs_dir.glob("*__bank_change_history-%s.csv" % opid):
            raw = f.read_text(encoding="utf-8-sig", errors="replace")
            for row in csv.reader(raw.splitlines()):
                if len(row) >= 3:
                    old_v = row[1].strip()
                    new_v = row[2].strip()
                    if re.fullmatch(r"ACCT-\d+", old_v):
                        old_a.add(old_v)
                    if re.fullmatch(r"ACCT-\d+", new_v):
                        new_a.add(new_v)
        exempt |= (old_a - new_a)
    return exempt


def _extract_signatory_fields(txt):
    """Extract Authorized signatory / Signatory field values from a payment/account doc."""
    sigs = []
    for m in re.finditer(
        r"\b(?:Authori[sz]ed\s+)?Signator(?:y|ies)\s*[:\-]?\s*"
        r"(.*?)(?:\s+(?:Holder\s+address|Address\s+as\s+keyed|Address|Bank|Beneficiary|Account\s+holder|"
        r"Account\s+entered|Account|Payee|Set\s+up\s+from|First\s+paid|First\s+payment|Purpose|"
        r"Value\s+date|Amount|Reference|Prepared\s+by|Approved\s+by|Routing|SWIFT|IBAN|Status|Notes|Date)|$)",
        txt,
        flags=re.I,
    ):
        val = m.group(1).strip(" .,:;")
        if val and "none recorded" not in val.lower():
            sigs.append(val)
    return sigs


def _extract_payee_holder_fields(fname, txt):
    """Extract account holder / authorized signatory / payee / beneficiary / employee name fields.

    Used to scope HOUSEHOLD_MATCH, HOLDER_MATCH, SIGNATORY_MATCH, and supplier checks to
    payee/holder/signatory fields rather than matching incidental mentions in preparer/approver
    or correspondence fields.
    """
    fields = []
    if "payee_setup-" in fname:
        ps_name, _sf, _eb = _parse_payee_setup_doc(txt)
        if ps_name:
            fields.append(ps_name)
    elif "account_holder-" in fname:
        m = re.search(
            r"Account holder\s+(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Holder address|\s+Bank|$)",
            txt,
            flags=re.I,
        )
        if m and m.group(1).strip():
            fields.append(m.group(1).strip())
    elif "payslip-" in fname:
        m = re.search(
            r"Employee\s+(.*?)(?:\s+Employee number|\s+Person ID|\s+Title|\s+Department|$)",
            txt,
            flags=re.I,
        )
        if m and m.group(1).strip():
            fields.append(m.group(1).strip())
    else:
        m_ben = re.search(
            r"Beneficiary name\s+(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Beneficiary account|\s+Beneficiary bank|\s+Account|\s+Bank|\s+Purpose|$)",
            txt,
            flags=re.I,
        )
        if m_ben and m_ben.group(1).strip():
            fields.append(m_ben.group(1).strip())
        else:
            m_b2 = re.search(
                r"Beneficiary\s+(?!account\b|bank\b)(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Beneficiary account|\s+Account|\s+Bank|\s+Purpose|$)",
                txt,
                flags=re.I,
            )
            if m_b2 and m_b2.group(1).strip():
                fields.append(m_b2.group(1).strip())
        m_sup = re.search(
            r"Supplier\s+(.*?)(?:\s*\(supplier-\d+\)|\s+Supplier invoice|\s+Purchase order|\s+Beneficiary|$)",
            txt,
            flags=re.I,
        )
        if m_sup and m_sup.group(1).strip():
            fields.append(m_sup.group(1).strip())
        m_pay = re.search(
            r"Payee(?:\s+name(?:\s+as\s+keyed)?)?\s+(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Payee account|\s+Address|\s+Account|\s+Bank|\s+Set up from|$)",
            txt,
            flags=re.I,
        )
        if m_pay and m_pay.group(1).strip():
            fields.append(m_pay.group(1).strip())
    if "payslip-" not in fname:
        for sig in _extract_signatory_fields(txt):
            if sig not in fields:
                fields.append(sig)
    return fields


def _collect_vendor_changed_accounts(docs_dir):
    """Collect ACCT-* accounts to which a supplier's bank details were changed (vendor_change_history / bank_notice)."""
    changed = set()
    if not docs_dir.is_dir():
        return changed
    for fp in sorted(docs_dir.glob("*__vendor_change_history-*.csv")):
        raw = fp.read_text(encoding="utf-8-sig", errors="replace")
        for row in csv.reader(raw.splitlines()):
            if len(row) >= 2 and row[1].strip().startswith("ACCT-"):
                changed.add(row[1].strip())
    for fp in sorted(docs_dir.glob("*__entry_change_history-*.csv")):
        raw = fp.read_text(encoding="utf-8-sig", errors="replace")
        for row in csv.reader(raw.splitlines()):
            if len(row) >= 7:
                fld = row[4].strip().lower()
                new_val = row[6].strip()
                if ("bank" in fld or "remittance" in fld) and new_val.startswith("ACCT-"):
                    changed.add(new_val)
    for fp in sorted(docs_dir.glob("*__bank_notice*")):
        if fp.suffix.lower() not in (".html", ".htm", ".csv"):
            continue
        raw = fp.read_text(encoding="utf-8-sig", errors="replace")
        for m in re.finditer(r"ACCT-\d+", raw):
            changed.add(m.group(0))
    return changed


def _own_account_is_hidden(
    acct, docs_dir, supplier_names, vendor_changed_accts,
    current_fname, current_txt, current_payee_fields,
):
    """Return True iff the person's own/historical ACCT-* on a non-self payment is a genuine hidden diversion.

    Same rule as audit.py own_account_is_hidden:
      - If bank details were changed to `acct` (vendor_change_history / bank_notice) -> True.
      - Otherwise, if the payee/account holder is a supplier in supplier-list.csv (or vendor_master)
        OR payee_setup says 'from supplier master' -> False (an old account of the person that is also a real
        supplier's account).
      - Manual off-list payees (keyed from a payee setup form, not on the supplier list) remain True.
    """
    if acct in vendor_changed_accts:
        return True

    # Check payee_setup-<acct>.html (or current doc if it is payee_setup)
    ps_txts = [current_txt] if "payee_setup-" in current_fname else []
    if docs_dir.is_dir():
        for pf in sorted(docs_dir.glob("*__payee_setup-%s.html" % acct)):
            ps_txts.append(_strip_html(pf.read_text(encoding="utf-8", errors="replace")))
    for ptxt in ps_txts:
        ps_name, setup_from, _eb = _parse_payee_setup_doc(ptxt)
        if "supplier master" in (setup_from or "").lower():
            return False
        if ps_name and ps_name.lower() in supplier_names:
            return False

    # Check account_holder-<acct>.html (or current doc if it is account_holder)
    ah_txts = [current_txt] if "account_holder-" in current_fname else []
    if docs_dir.is_dir():
        for af in sorted(docs_dir.glob("*__account_holder-%s.html" % acct)):
            ah_txts.append(_strip_html(af.read_text(encoding="utf-8", errors="replace")))
    for atxt in ah_txts:
        m_h = re.search(r"Account holder\s+(.*?)(?:\s+Holder address|\s+Bank|$)", atxt, flags=re.I)
        if m_h and m_h.group(1).strip().lower() in supplier_names:
            return False

    # Check payee/supplier fields on the current payment document
    for fld in current_payee_fields:
        if fld.strip().lower() in supplier_names:
            return False

    return True


def verify_document_benefit_link(
    pbc_dir, pid, person_name, tx_ids, doc_ids, pbc_ids, entries,
    allow_mock_cache=False, emp_no=None, by_emp=None, by_pid=None, supplier_names=None,
):
    """Deterministic Q7 check (benefit rule; see METHODOLOGY.md section 4).

    PASSES only when cached PBC files in `document_ids` prove a direct money/ownership link
    between the cited scheme transactions and the person (or their household from personnel_file):
      Rule (a) — Bank/Ownership/Household link:
        1. Account match: payee/account_holder ACCT-* in document_ids matches the person's payroll/historical ACCT-*
           on a NON-self-reimbursement transaction (e.g. supplier/wire/other-employee payroll); OR
        2. Household/Owner match: account_holder / payee / registry shareholder/partner in document_ids
           matches the person's household contact (from personnel_file) or the person themselves (on supplier/ghost); OR
        3. Address match: account_holder / payee_setup / registry address matches the person's home address from
           personnel_file. If bare (holder is neither the person nor household), accepted ONLY when the corresponding
           payee_setup is NOT 'from supplier master' AND 'Account entered on that payment by' names the person.
      Rule (b) — Deterministic EXPENSE_INFLATION_MATCH:
        4. Expense inflation: cited claim_form belonging to the person + parsed receipt(s) where
           `claimed - receipt_total >= $1.00` (excluding no-receipt daily allowances), OR
           two distinct claims of the person citing the exact same `receipt_no`.
    Self-reimbursement on the person's own Expense Claims without Rule (b) or own Payroll does NOT qualify.
    Cohabiting-employee payroll/allowance to a shared home-address account with no bank change does NOT qualify.
    """
    docs_dir = pathlib.Path(pbc_dir) / "docs"
    if not docs_dir.is_dir():
        return {"mode": "no_docs_dir", "verified": None, "evidence": []}

    # Find actual cached files for cited document_ids
    cited_files = []
    for did in doc_ids:
        matches = list(docs_dir.glob(did + "__*"))
        if matches:
            cited_files.append((did, matches[0]))
    if not cited_files:
        return {"mode": "documents_not_found", "verified": None, "evidence": []}

    # Determine if all cited tx_ids are the person's own Expense Claims or own Payroll (self-reimbursement!)
    valid_tx = [t for t in tx_ids if t in entries]
    all_own_claims = bool(valid_tx) and all(
        entries[t][0]["Source"] == "Expense Claims" and entries[t][0].get("Preparer ID") == pid
        for t in valid_tx
    )
    all_own_payroll = bool(valid_tx) and all(
        entries[t][0]["Source"] == "Payroll"
        and (
            (emp_no and ("employee %s" % emp_no) in entries[t][0].get("Memo", ""))
            or (pid and pid in entries[t][0].get("Memo", ""))
        )
        for t in valid_tx
    )
    all_self_tx = all_own_claims or all_own_payroll

    # 1. Gather the person's personnel profile from cached personnel_file-<pid> & bank_change_history-<pid>
    own_accts = set()
    current_pfile_accts = set()
    own_addr = None
    household = set()
    pfile_found = None
    for f in docs_dir.glob("*__personnel_file-%s.*" % pid):
        pfile_found = f.name
        txt = _strip_html(f.read_text(encoding="utf-8", errors="replace"))
        accts, addr, hh = _parse_personnel_file_doc(txt)
        own_accts |= accts
        current_pfile_accts |= accts
        if addr:
            own_addr = addr
        household |= hh
    for f in docs_dir.glob("*__bank_change_history-%s.csv" % pid):
        raw = f.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"ACCT-\d+", raw):
            own_accts.add(m.group(0))
    # Also harvest the person's own payroll account from their own payslip if cited
    for _did, fpath in cited_files:
        if "payslip-" in fpath.name.lower() and fpath.suffix.lower() == ".html":
            ptxt = _strip_html(fpath.read_text(encoding="utf-8", errors="replace"))
            if pid in ptxt or person_name in ptxt:
                for m in re.finditer(r"ACCT-\d+", ptxt):
                    own_accts.add(m.group(0))

    cohab_exempt_accts = _payee_employee_shared_home_no_change(
        docs_dir, valid_tx, entries, pid, own_addr, by_emp, by_pid
    )
    old_payroll_exempt_accts = _payee_employee_old_payroll_accounts(
        docs_dir, valid_tx, entries, pid, by_emp
    )
    openly_paid_to_accused = bool(person_name) and any(
        (person_name.lower() in (entries[t][0].get("Memo") or "").lower())
        or (extract_counterparty(entries[t]).lower() == person_name.lower())
        for t in valid_tx
    )
    vendor_changed_accts = (
        _collect_vendor_changed_accounts(docs_dir)
        if (own_accts and not all_self_tx and not openly_paid_to_accused)
        else set()
    )
    sup_names_set = set(supplier_names or ())

    # 2. Scan cited document_ids for money/ownership destination documents
    evidence = []
    for did, fpath in cited_files:
        fname = fpath.name.lower()
        # Skip the person's own personnel_file, claim_form, expense_claims_list, correspondence, goods_receipt
        if ("personnel_file-%s" % pid) in fname:
            continue
        if not any(k in fname for k in ("account_holder-", "payee_setup-", "registry_extract-", "payslip-", "wire_instruction-", "payment_instruction-", "payment_confirmation-")):
            continue
        if fpath.suffix.lower() not in (".html", ".csv"):
            continue
        txt = _strip_html(fpath.read_text(encoding="utf-8", errors="replace")) if fpath.suffix.lower() == ".html" else fpath.read_text(encoding="utf-8", errors="replace")

        if "registry_extract-" in fname:
            reg_info = _parse_registry_extract_doc(txt)
            owner_names = [nm for nm, _pct in reg_info["owners"]]
            is_owner = (
                any(person_name.lower() == nm.lower() for nm in owner_names)
                if owner_names
                else (person_name in txt)
            )
            matched_hh = [
                hh_name for hh_name in sorted(household)
                if (any(hh_name.lower() == nm.lower() for nm in owner_names) if owner_names else (hh_name in txt))
            ]
            addr_linked = bool(own_addr and own_addr in txt.lower())
            if is_owner or matched_hh or addr_linked:
                no_stores, no_stores_detail = _accused_signed_goods_without_stores_log(
                    docs_dir,
                    pathlib.Path(pbc_dir) / "pbc",
                    pbc_ids,
                    valid_tx,
                    entries,
                    pid,
                    person_name,
                    reg_entity=reg_info["entity"],
                    reg_no=reg_info["reg_no"],
                )
                if no_stores:
                    ent_tag = (" of '%s'" % reg_info["entity"]) if reg_info["entity"] else ""
                    who_tag = (
                        "the person '%s'" % person_name
                        if is_owner
                        else ("household '%s'" % ", ".join(matched_hh) if matched_hh else "home address '%s'" % own_addr)
                    )
                    evidence.append(
                        "OWNER_MATCH: %s (%s) links %s%s (%s)"
                        % (did, fpath.name.split("__", 1)[-1], who_tag, ent_tag, no_stores_detail)
                    )
            continue

        # Self-reimbursement (own Expense Claims or own Payroll, including to a joint/household account)
        # and wires openly paid in the person's own name (e.g. HR relocation allowance) cannot prove
        # fraud via ACCOUNT/HOUSEHOLD/ADDRESS links — only Rule (b) EXPENSE_INFLATION_MATCH applies.
        if all_self_tx or openly_paid_to_accused:
            continue

        payee_holder_fields = _extract_payee_holder_fields(fname, txt)

        doc_accts = set(re.findall(r"ACCT-\d+", txt))
        shared_accts = (doc_accts & own_accts) - cohab_exempt_accts - old_payroll_exempt_accts
        if shared_accts:
            # Verify it's not the person's own regular payslip
            if not (("payslip-" in fname) and (pid in txt)):
                hidden_accts = [
                    acct for acct in sorted(shared_accts)
                    if _own_account_is_hidden(
                        acct,
                        docs_dir,
                        sup_names_set,
                        vendor_changed_accts,
                        fname,
                        txt,
                        payee_holder_fields,
                    )
                ]
                if hidden_accts:
                    evidence.append(
                        "ACCOUNT_MATCH: %s (%s) pays to the person's own account %s"
                        % (did, fpath.name.split("__", 1)[-1], hidden_accts)
                    )

        for hh_name in sorted(household):
            if any(hh_name.lower() in fld.lower() for fld in payee_holder_fields):
                evidence.append(
                    "HOUSEHOLD_MATCH: %s (%s) names the person's household member '%s' (from %s)"
                    % (did, fpath.name.split("__", 1)[-1], hh_name, pfile_found)
                )

        # Account holder / Authorized signatory directly naming the person on a
        # non-self, non-openly-paid transaction (e.g. brand-new ACCT-* on shell vendor / LLC /
        # credit-note diversion where the payee/memo is named differently from the employee).
        if (
            person_name
            and "payslip-" not in fname
            and not (doc_accts and (doc_accts <= cohab_exempt_accts or doc_accts <= old_payroll_exempt_accts))
        ):
            sig_fields = _extract_signatory_fields(txt)
            pn_lc = person_name.lower()
            sig_matched = any(pn_lc in sf.lower() for sf in sig_fields)
            holder_matched = any(
                pn_lc in fld.lower()
                for fld in payee_holder_fields
                if fld not in sig_fields
            )
            if sig_matched:
                evidence.append(
                    "SIGNATORY_MATCH: %s (%s) names the person '%s' as authorized signatory"
                    % (did, fpath.name.split("__", 1)[-1], person_name)
                )
            elif holder_matched:
                evidence.append(
                    "HOLDER_MATCH: %s (%s) names the person '%s' as account holder/payee"
                    % (did, fpath.name.split("__", 1)[-1], person_name)
                )

        if own_addr and own_addr in txt.lower() and not all_self_tx and not (doc_accts and doc_accts <= cohab_exempt_accts):
            is_payee_setup = "payee_setup-" in fname
            holder_is_hh = any(hh.lower() in fld.lower() for hh in household for fld in payee_holder_fields)
            if is_payee_setup:
                ps_name, _sf, _eb = _parse_payee_setup_doc(txt)
                holder_is_accused = bool(person_name) and (person_name.lower() in ps_name.lower())
            else:
                m_holder = re.search(
                    r"Account holder\s+(.*?)(?:\s+Authori[sz]ed\s+signator|\s+Signator|\s+Holder address|\s+Bank|$)",
                    txt,
                    flags=re.I,
                )
                holder_val = m_holder.group(1).strip() if m_holder else ""
                holder_is_accused = bool(person_name) and (
                    (person_name.lower() in holder_val.lower())
                    if holder_val
                    else (person_name in txt)
                )

            if holder_is_hh or holder_is_accused:
                evidence.append(
                    "ADDRESS_MATCH: %s (%s) shares the person's home address '%s'"
                    % (did, fpath.name.split("__", 1)[-1], own_addr)
                )
            else:
                confirmed, setup_from, entered_by = _payee_setup_confirms_accused_entry(
                    docs_dir,
                    doc_accts,
                    pid,
                    person_name,
                    current_txt=txt if is_payee_setup else None,
                    is_payee_setup=is_payee_setup,
                )
                if confirmed:
                    evidence.append(
                        "ADDRESS_MATCH: %s (%s) shares the person's home address '%s' (set up from '%s', entered by '%s')"
                        % (did, fpath.name.split("__", 1)[-1], own_addr, setup_from, entered_by)
                    )
                else:
                    # Supplier bank account held at the person's home address (set up from payee setup form,
                    # NOT supplier master) AND the person signed goods_receipt with Category=goods & Stores log=None recorded

                    non_master_setup = ""
                    ps_candidates = [txt] if is_payee_setup else [
                        _strip_html(pf.read_text(encoding="utf-8", errors="replace"))
                        for acct in sorted(doc_accts or ())
                        for pf in sorted(docs_dir.glob("*__payee_setup-%s.html" % acct))
                    ]
                    for ctxt in ps_candidates:
                        _pn, sf, _eb = _parse_payee_setup_doc(ctxt)
                        if sf and ("supplier master" not in sf.lower()):
                            non_master_setup = sf
                            break
                    if non_master_setup:
                        no_stores, no_stores_detail = _accused_signed_goods_without_stores_log(
                            docs_dir,
                            pathlib.Path(pbc_dir) / "pbc",
                            pbc_ids,
                            valid_tx,
                            entries,
                            pid,
                            person_name,
                            reg_entity=ps_name if is_payee_setup else holder_val,
                        )
                        if no_stores:
                            evidence.append(
                                "ADDRESS_MATCH: %s (%s) shares the person's home address '%s' (set up from '%s', %s)"
                                % (did, fpath.name.split("__", 1)[-1], own_addr, non_master_setup, no_stores_detail)
                            )

    # 3. Rule (b): Deterministic EXPENSE_INFLATION_MATCH (claim_form > receipt by >= $1.00 or dup receipt_no)
    evidence.extend(
        _verify_expense_inflation_link(pbc_dir, pid, person_name, cited_files, pbc_ids)
    )

    return {
        "mode": "document_verified",
        "verified": bool(evidence),
        "personnel_file": pfile_found,
        "own_accounts": sorted(own_accts),
        "household": sorted(household),
        "evidence": evidence,
    }


SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


def approval_digest(payload):
    """SHA-256 of what the auditor approves: every field that is sent, the cited PBC responses and the names of the
    approver and second reviewer. `approve` stores it; the gate recomputes it, so a change after approval is caught."""
    import hashlib
    body = {k: v for k, v in payload.items() if not k.startswith("_")}
    for k in ("_pbc_ids", "_approved_by", "_second_reviewer"):
        body[k] = payload.get(k)
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def load_received_doc_ids(pbc_dir, pbc_ids):
    """Return (valid_doc_ids_set, missing_pbc_ids_list, doc_meta_map) from <pbc_dir>/pbc/<tx>.json."""
    valid_ids = set()
    missing_pbc = []
    doc_meta = {}
    resp_dir = pathlib.Path(pbc_dir) / "pbc"
    for txid in pbc_ids:
        f = resp_dir / ("%s.json" % txid)
        if not SAFE_ID.match(str(txid)) or not f.exists():
            missing_pbc.append(txid)
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            missing_pbc.append(txid)
            continue
        if not isinstance(data, dict):
            missing_pbc.append(txid)
            continue
        for doc in data.get("documents", []) if isinstance(data.get("documents"), list) else []:
            if not isinstance(doc, dict):
                continue
            did = doc.get("document_id") or doc.get("id")
            if did:
                valid_ids.add(did)
                doc_meta[did] = {"tx_id": txid, "doc": doc}
    return valid_ids, missing_pbc, doc_meta


def strip_review_fields(payload):
    """Return the submission without underscore review metadata."""
    return {k: v for k, v in payload.items() if not k.startswith("_")}


def load_suppliers(records_dir):
    """Supplier names on the supplier list (lower case): records/company/supplier-list.csv or records/suppliers/."""
    records_dir = pathlib.Path(records_dir)
    for rel in (("company", "supplier-list.csv"), ("suppliers", "supplier-list.csv")):
        p = records_dir.joinpath(*rel)
        if p.exists():
            out = set()
            for r in read_records_table(p):
                nm = (r.get("Name") or "").strip()
                if nm:
                    out.add(nm.lower())
            return out
    return set()


def preload(ledger_path, records_dir):
    """Load ledger.csv and records/ tables once for several submissions."""
    records_dir = pathlib.Path(records_dir)
    return {
        "staff": load_staff(records_dir),
        "entries": load_ledger(ledger_path),
        "disclosures": load_disclosures(records_dir),
        "authority_matrix": load_authority_matrix(records_dir),
        "delegations": load_delegations(records_dir),
        "suppliers": load_suppliers(records_dir),
    }


def evaluate_finding(payload, ledger_path, records_dir, pbc_dir, preloaded=None):
    """Run all checks on one submission dict. Returns {verdict, errors, warnings, checks, api_payload}."""
    errors = []
    warnings = []
    checks = {}
    records_dir = pathlib.Path(records_dir)
    data_path = records_dir.parent
    pre = preloaded or preload(ledger_path, records_dir)

    # --- 1. Submission schema ---
    name = str(payload.get("name") or "").strip()
    emp_id = str(payload.get("employee_id") or "").strip()
    tx_ids = payload.get("transaction_ids") or []
    doc_ids = payload.get("document_ids") or []
    reasoning = payload.get("reasoning") or ""
    pbc_ids = payload.get("_pbc_ids") or []
    traps_checked = set(payload.get("_traps_checked") or [])
    approved_by = str(payload.get("_approved_by") or "").strip()
    second = str(payload.get("_second_reviewer") or "").strip()

    if not name or not emp_id:
        errors.append("SCHEMA: 'name' and 'employee_id' are required.")
    if not (1 <= len(tx_ids) <= 100):
        errors.append("SCHEMA: 'transaction_ids' must contain 1 to 100 entries (got %d)." % len(tx_ids))
    if len(set(tx_ids)) != len(tx_ids):
        errors.append("SCHEMA: 'transaction_ids' contains duplicates.")
    if not (1 <= len(doc_ids) <= 20):
        errors.append("SCHEMA: 'document_ids' must contain 1 to 20 items (got %d)." % len(doc_ids))
    if len(set(doc_ids)) != len(doc_ids):
        errors.append("SCHEMA: 'document_ids' contains duplicates.")
    if len(doc_ids) > 3:
        warnings.append("MINIMAL_DOCS: %d document_ids cited; 1-3 strongest documents are recommended." % len(doc_ids))
    if not (50 <= len(reasoning) <= 4000):
        errors.append("SCHEMA: 'reasoning' must be 50 to 4000 chars (got %d)." % len(reasoning))
    if not approved_by:
        errors.append("APPROVAL: '_approved_by' is empty. AI supports, auditors decide: a named auditor must approve.")
    elif not payload.get("_approval_digest"):
        errors.append("APPROVAL: the approval was not recorded with `approve` (no _approval_digest).")
    elif payload.get("_approval_digest") != approval_digest(payload):
        errors.append("APPROVAL: the finding changed after approval; approve it again after reading the new version.")
    bad_ids = [x for x in pbc_ids if not SAFE_ID.match(str(x))]
    if bad_ids:
        errors.append("SCHEMA: '_pbc_ids' must be plain entry numbers (got %s)." % bad_ids[:3])
    if not second:
        warnings.append("SECOND_REVIEWER: '_second_reviewer' is empty (engagement quality review not recorded).")
    elif approved_by and second.lower() == approved_by.lower():
        errors.append("SECOND_REVIEWER: the second reviewer must be a different person from the approver.")

    # --- 2. Identity by ID (Q5 homonym check) ---
    by_pid, by_emp, surnames = pre["staff"]
    person = by_pid.get(emp_id) or by_emp.get(emp_id)
    pid = None
    if not person:
        errors.append("IDENTITY: employee_id %r not found in staff-directory.csv." % emp_id)
    else:
        pid = person["Person ID"].strip()
        if person["Name"].strip() != name:
            errors.append("IDENTITY: name mismatch for %s (submission=%r, staff directory=%r)."
                          % (emp_id, name, person["Name"].strip()))
        if pid in traps_checked or emp_id in traps_checked:
            errors.append("TRAP_CONFLICT: %s (%s) is listed in '_traps_checked'." % (name, pid))
        surname = name.split()[-1].lower() if name.split() else ""
        if surnames.get(surname, 0) > 1:
            warnings.append("HOMONYM_Q5: surname '%s' is shared by %d employees; verified by ID %s."
                            % (name.split()[-1], surnames[surname], pid))
        checks["identity"] = {"pid": pid, "employee_no": person["Employee no"].strip(),
                              "title": person["Title"].strip(), "department": person["Department"].strip()}

    # --- 3. Ledger and citation grounding ---
    entries = pre["entries"]
    missing_tx = [t for t in tx_ids if t not in entries]
    if missing_tx:
        errors.append("LEDGER: unknown transaction_ids not in ledger.csv: %s" % missing_tx[:10])
    cited_in_text = sorted(set(re.findall(r"GJ-\d{4}-\d{7}", reasoning)))
    hallucinated_tx = [t for t in cited_in_text if t not in entries]
    if hallucinated_tx:
        errors.append("GROUNDING: reasoning cites entries that are not in the ledger: %s" % hallucinated_tx)
    rec_paths = sorted(set(p.rstrip(".,;:)") for p in re.findall(r"records/[A-Za-z0-9_./-]+", reasoning)))
    missing_rec_paths = [rp for rp in rec_paths if not (data_path / rp).exists()]
    if missing_rec_paths:
        errors.append("GROUNDING: reasoning cites records paths that do not exist: %s" % missing_rec_paths)

    valid_tx = [t for t in tx_ids if t in entries]
    non_posted = [t for t in valid_tx if entries[t][0].get("Status", "").lower() != "posted"]
    void_like = [t for t in valid_tx
                 if any(w in entries[t][0].get("Memo", "").lower() for w in ("void", "reversal", "refund", "repayment"))]
    if non_posted:
        errors.append("Q1_STATUS: cited entries not posted: %s" % non_posted[:5])
    if valid_tx and len(void_like) == len(valid_tx):
        errors.append("Q1_REVERSAL: all cited entries appear to be voids/reversals/refunds: %s" % void_like[:5])
    elif void_like:
        warnings.append("Q1_REVERSAL: some cited entries have a void/refund memo: %s" % void_like[:5])

    # --- 4. PBC responses and document_ids (Q6) ---
    if not pbc_ids:
        errors.append("Q6_PBC: '_pbc_ids' is empty; document_ids cannot be verified against received PBC responses.")
    else:
        valid_doc_ids, missing_pbc, _meta = load_received_doc_ids(pbc_dir, pbc_ids)
        if missing_pbc:
            errors.append("Q6_PBC: no received PBC response for: %s" % missing_pbc)
        bad_docs = [d for d in doc_ids if d not in valid_doc_ids]
        if bad_docs:
            errors.append("Q6_BAD_DOC_ID: document_ids not found in the PBC responses for %s: %s" % (pbc_ids, bad_docs))
        if valid_tx and not (set(pbc_ids) & set(valid_tx)):
            errors.append("Q6_PBC_TX_DISJOINT: none of _pbc_ids %s is among transaction_ids "
                          "(the requested entries were dropped from the submission)." % pbc_ids)
        checks["pbc_docs_verified"] = [d for d in doc_ids if d in valid_doc_ids]

    # --- 5. Q2 disclosed interest (decoy) ---
    counterparties = set(extract_counterparty(entries[t]) for t in valid_tx) - {""}
    decoy_hits = []
    if pid:
        for disc in pre["disclosures"]:
            sup_field = disc.get("Supplier", "").strip()
            if pid in disc.get("Employee", ""):
                nature_field = (disc.get("Nature") or "").strip()
                if sup_field and sup_field != "-" and sup_field in counterparties:
                    decoy_hits.append("Disclosed interest by %s in %s (%s)" % (pid, sup_field, nature_field))
                elif sup_field == "-":
                    # a general disclosure that names the counterparty (e.g. a wire payee) is a disclosed interest too
                    matched = [cp for cp in sorted(counterparties) if len(cp) >= 4 and cp.lower() in nature_field.lower()]
                    if matched:
                        decoy_hits.append("Disclosed interest by %s in %s (%s)" % (pid, ", ".join(matched), nature_field))
                    else:
                        warnings.append("Q2_DISCLOSURE_NOTE: %s has a general disclosure: %s" % (pid, nature_field))
    if decoy_hits and not payload.get("_override_decoy_reason"):
        errors.append("Q2_DECOY_DISCLOSED: the person disclosed an interest in the cited supplier: %s" % decoy_hits)
    checks["decoy_disclosures"] = decoy_hits

    # --- 7. Q7 benefit link, proven by documents only ---
    emp_no_val = person["Employee no"].strip() if person else None
    doc_benefit = (verify_document_benefit_link(pbc_dir, pid, name, valid_tx, doc_ids, pbc_ids, entries,
                                                emp_no=emp_no_val, by_emp=by_emp, by_pid=by_pid,
                                                supplier_names=pre["suppliers"] if "suppliers" in pre
                                                else load_suppliers(records_dir))
                   if pid and doc_ids else {"mode": "skipped", "verified": False, "evidence": []})
    note = payload.get("_benefit_link") or ""
    checks["benefit_link_note"] = (note if isinstance(note, str) else json.dumps(note, ensure_ascii=False)).strip()
    checks["doc_benefit_link"] = doc_benefit
    if doc_benefit.get("mode") == "document_verified":
        if not doc_benefit.get("verified"):
            errors.append(
                "Q7_NO_DOCUMENT_BENEFIT_LINK: the cited documents do not tie the money or ownership to %s (%s), "
                "their household %s or their own accounts %s. A control breach, a fake receipt or an allowance "
                "alone does not name a beneficiary." % (name, pid, doc_benefit.get("household"), doc_benefit.get("own_accounts")))
    else:
        errors.append(
            "Q7_NO_BENEFIT_LINK: the cited documents are not available locally (mode=%s), so no document shows the "
            "money reaching the person or their household. Request the account holder, payee setup or personnel "
            "file first." % doc_benefit.get("mode"))

    # --- Q3 Mantel-Haenszel job-conditioned trap filter (after Q7: a document proof of benefit outranks job volume) ---
    has_doc_benefit_proof = bool(doc_benefit.get("mode") == "document_verified" and doc_benefit.get("verified"))
    mh = mantel_haenszel_oe(entries, valid_tx, pid) if pid and valid_tx else None
    checks["mantel_haenszel"] = mh
    if mh and mh.get("explained_by_job") and not payload.get("_override_mh_reason"):
        if has_doc_benefit_proof:
            warnings.append("Q3_MH_OVERRIDDEN_BY_BENEFIT_PROOF: %s (%s) has O/E=%s as '%s' on %s (stratum=%s), but PBC "
                            "documents prove that the money reached the person or household."
                            % (name, pid, mh["oe"], mh["role_in_flagged"], mh["source"], mh.get("stratum")))
        else:
            errors.append("Q3_TRAP_EXPLAINED_BY_JOB: %s (%s) is '%s' on %s with O=%s, E=%s, O/E=%s (stratum=%s): "
                          "involvement explained by job volume (executor)."
                          % (name, pid, mh["role_in_flagged"], mh["source"], mh["O"], mh["E"], mh["oe"], mh.get("stratum")))

    # --- 8. Q4 authority limit and delegations (reported) ---
    if pid and valid_tx:
        limit_info = pre["authority_matrix"].get(person["Title"].strip().lower())
        max_amt = max(entry_amount(entries[t]) for t in valid_tx)
        delegs = [d for d in pre["delegations"] if pid in d.get("To", "")]
        checks["authority_q4"] = {
            "title": person["Title"].strip(),
            "limit": limit_info["limit"] if limit_info else "unknown",
            "max_cited_amount": max_amt,
            "exceeds_limit": bool(limit_info and limit_info["limit"] is not None and max_amt > limit_info["limit"]),
            "delegations_count": len(delegs),
        }

    return {"verdict": "PASS" if not errors else "FAIL", "errors": errors, "warnings": warnings,
            "checks": checks, "api_payload": strip_review_fields(payload) if not errors else None}


def review_files(paths, ledger_path, records_dir, pbc_dir, as_json=False, out=None):
    """Check several submission files; print a report. Returns 0 if all pass."""
    import sys
    out = out or sys.stdout
    pre = preload(ledger_path, records_dir)
    results = []
    for p in paths:
        payload = json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
        res = evaluate_finding(payload, ledger_path, records_dir, pbc_dir, preloaded=pre)
        res["file"] = p
        results.append(res)
        if not as_json:
            out.write("=== %s\nVERDICT: %s\n" % (p, res["verdict"]))
            for e in res["errors"]:
                out.write("  ERROR: %s\n" % e)
            for w in res["warnings"]:
                out.write("  WARN: %s\n" % w)
    if as_json:
        out.write(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write("SUMMARY: %d/%d PASS\n" % (sum(1 for r in results if r["verdict"] == "PASS"), len(results)))
    return 0 if all(r["verdict"] == "PASS" for r in results) else 1
