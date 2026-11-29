"""Detectors for the fraud-scheme catalogue. Each detector is a function (E, C) -> list[Finding].

Finding — dict:
  detector, case (case key), score (0..1, rough signal strength), amount (estimated amount),
  entries (Entry numbers, ordered by evidential value for PBC requests), suspects (pid -> role/reason),
  traps (pid -> reason the person is most likely innocent), honest (True if already corrected), note.
Every detector makes one or two linear passes; on 1M ledger lines each runs in seconds.
"""
import re
import statistics
from collections import Counter, defaultdict

from .ledger_lib import ap_key

# ---------- shared helpers ----------

def gross(e):
    """Entry amount: the maximum over accounts of the debit or credit total (avoids double counting)."""
    d = defaultdict(float)
    c = defaultdict(float)
    for a, dr, cr, *_ in e.lines:
        d[a] += dr
        c[a] += cr
    return round(max(max(d.values() or [0]), max(c.values() or [0])), 2)


def finding(detector, case, score, amount, entries, suspects=None, traps=None, honest=False, note=""):
    return {"detector": detector, "case": case, "score": round(float(score), 3),
            "amount": round(float(amount), 2), "entries": list(entries),
            "suspects": suspects or {}, "traps": traps or {}, "honest": honest, "note": note}


def is_void_or_fix(e):
    m = e.memo.lower()
    return m.startswith("void") or m.startswith("correction") or "reversal of" in m or m.startswith("reverse")


def ap_index(E):
    """AP invoices and CD payments keyed by (supplier, invoice number)."""
    inv, pay, fix = defaultdict(list), defaultdict(list), defaultdict(list)
    for e in E.values():
        k = ap_key(e)
        if not k:
            continue
        if is_void_or_fix(e):
            fix[k].append(e)
        elif e.source == "Accounts Payable":
            inv[k].append(e)
        elif e.source == "Cash Disbursements":
            pay[k].append(e)
    return inv, pay, fix


def refunds(E):
    """Refunds of duplicate payments from suppliers (Cash Receipts 'Refund - X duplicate pymt inv N')."""
    out = {}
    for e in E.values():
        m = re.match(r"Refund - (.+?) duplicate pymt inv (\S+)", e.memo)
        if m:
            out[(m.group(1), m.group(2))] = e
    return out


def norm_inv(n):
    """Invoice number without duplicate prefixes/suffixes: R-, A-, CR-, R, /2, -1, -A."""
    n = re.sub(r"^(CR-|R-|A-|DUP-)", "", n)
    n = re.sub(r"(R|/\d+|-\d|-[A-Z])$", "", n)
    return n


def digits(n):
    return re.sub(r"\D", "", n)


def is_transposition(a, b):
    if len(a) != len(b) or a == b:
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


# ---------- 1. Approval: self-approval, over limit, no delegation ----------

def d_self_approval(E, C):
    groups = defaultdict(list)
    for e in E.values():
        if e.pid and e.pid == e.aid:
            deleg = C.delegated(e.pid, e.date)
            pays = e.cr("CASH") > 0
            tmpl = re.sub(r"\d", "#", e.memo)
            tmpl = re.sub(r"^Wire payment - (.+?) (per agreement|monthly retainer|service fee|settlement.*)$",
                          r"Wire payment - \1 \2", tmpl)
            groups[(e.pid, tmpl, bool(deleg), pays)].append(e)
    out = []
    for (pid, tmpl, deleg, pays), v in groups.items():
        amt = sum(gross(e) for e in v)
        if not deleg:
            score = 0.8 if pays else 0.5
            note = "self-approved outside the delegation window"
        elif pays and not tmpl.startswith(("Accrual", "Reversal", "Reclass")):
            score = (0.6 if len(v) >= 3 else 0.3) if "settlement of account" not in tmpl else 0.15
            note = "self-approved a payment (delegation exists, but segregation of duties is breached)"
        else:
            continue  # period close under policy POL-DOA is normal
        if C.title(pid) in ("Chief executive officer", "Chief financial officer"):
            score = min(score, 0.3)
            note += "; CEO/CFO - no approval limit"
        out.append(finding("self_approval", f"{C.name(pid)} | {tmpl}", score, amt,
                           [e.id for e in sorted(v, key=gross, reverse=True)],
                           {pid: "preparer=approver"}, note=f"{note}; {len(v)} entries"))
    return out


def d_over_limit(E, C):
    groups = defaultdict(list)
    for e in E.values():
        if not e.aid or e.aid == "" or e.source == "Cash Disbursements":
            continue
        lim = C.limit(e.aid)
        g = gross(e)
        if g > lim and lim != float("inf"):
            d = C.delegated(e.aid, e.date)
            groups[(e.aid, e.source, d[1] if d else "")].append((e, g))
    out = []
    for (aid, src, deleg), v in groups.items():
        amt = sum(g for _, g in v)
        score = 0.25 if deleg else (0.3 if src in ("Property", "Treasury") else 0.55)
        out.append(finding("over_limit", f"{C.name(aid)} | {src} | delegation: {deleg or 'none'}",
                           score, amt, [e.id for e, _ in sorted(v, key=lambda x: -x[1])],
                           {aid: f"approved above limit {C.limit(aid):.0f}"},
                           note=f"{len(v)} entries; check board resolution / delegation"))
    return out


# ---------- 2. Payments outside AP: unknown payees, employees ----------

WIRE = re.compile(r"^Wire payment - (.+?) (per agreement|monthly retainer|service fee|settlement instalment|"
                  r"settlement of account|membership dues|rent|premium|relocation allowance|purchase|"
                  r"property tax|payroll withholdings|sales tax|dividend)\b(.*)$")


def d_offbook_payees(E, C):
    """General/Property/Treasury payments made directly from CASH to payees not on the supplier list."""
    staff_names = set(C.by_name)
    related = {}
    for d in C.disclosures:
        m = re.search(r"owns (.+?), which", d.get("Nature", ""))
        if m:
            related[m.group(1)] = d["_pid"]
    groups = defaultdict(list)
    for e in E.values():
        if e.source not in ("General", "Property", "Treasury"):
            continue
        m = WIRE.match(e.memo)
        if not m or e.cr("CASH") <= 0:
            continue
        payee, kind = m.group(1), m.group(2)
        groups[payee].append((e, kind))
    out = []
    for payee, v in groups.items():
        es = [e for e, _ in v]
        kinds = Counter(k for _, k in v)
        known = payee in C.supplier_by_name or payee in C.customer_by_name
        amt = sum(e.cr("CASH") for e in es)
        selfapp = [e for e in es if e.pid and e.pid == e.aid]
        accts = Counter(l[0] for e in es for l in e.lines if l[1] > 0)
        sus, traps, score, note = {}, {}, 0.1, []
        if payee in staff_names:
            pid = C.by_name[payee][0]["Person ID"]
            score = 0.5
            note.append(f"payee is employee {C.label(pid)}, payment outside payroll ({kinds.most_common(1)[0][0]})")
            for e in es:
                if e.preparer.split()[-1] == payee.split()[-1]:
                    score = 0.7
                    sus[e.pid] = f"surname matches payee {payee}"
                    note.append(f"preparer {e.preparer} shares the payee's surname")
            sus.setdefault(pid, "recipient of the funds")
        elif not known:
            outside = [e for e in selfapp if not C.delegated(e.pid, e.date)]
            if selfapp and (len(selfapp) / len(es) >= 0.5 or outside):
                score = 0.85 if len(selfapp) >= 3 and len(selfapp) / len(es) >= 0.8 else 0.5
                if outside:
                    score = max(score, 0.6)
                for e in selfapp:
                    sus[e.pid] = "prepares and approves payments to an unknown payee"
                note.append(f"not in supplier list; {len(selfapp)} of {len(es)} self-approved, outside delegation {len(outside)}")
            elif selfapp:
                note.append(f"not in supplier list; {len(selfapp)} of {len(es)} self-approved in the close window")
            if payee in related:
                note.append(f"interest disclosed: {C.label(related[payee])} (look-alike, probably legitimate)")
                score = min(score, 0.1)
        if score < 0.2 and not sus:
            continue
        for e in es:
            if e.aid and e.aid != e.pid and e.aid not in sus:
                traps.setdefault(e.aid, "approved as part of the role")
        out.append(finding("offbook_payee", payee, score, amt,
                           [e.id for e in sorted(es, key=lambda x: -x.cr('CASH'))], sus, traps,
                           note="; ".join(note) + f"; accounts: {dict(accts.most_common(3))}"))
    return out


# ---------- 3. Duplicate payment ----------

def d_duplicate_payments(E, C, window=60):
    inv, pay, fix = ap_index(E)
    ref = refunds(E)
    by_sa = defaultdict(list)
    sup_cnt = Counter()
    sup_amt = defaultdict(float)
    for (s, n), v in inv.items():
        for e in v:
            amt = round(e.cr("AP"), 2)
            sup_cnt[s] += 1
            sup_amt[s] += amt
            by_sa[(s, amt)].append((e, n))
    out = []
    for (s, a), v in by_sa.items():
        if len(v) < 2 or a < 50:
            continue
        if len(v) >= 3 and len({norm_inv(n) for _, n in v}) == len(v):
            continue  # fixed monthly amount (cleaning, rent): separate invoices, not a duplicate
        v.sort(key=lambda x: x[0].date)
        for i in range(1, len(v)):
            e2, n2 = v[i]
            for j in range(i):
                e1, n1 = v[j]
                days = (e2.date - e1.date).days
                if days > window:
                    continue
                exact = norm_inv(n1) == norm_inv(n2)
                transp = (not exact) and is_transposition(digits(n1), digits(n2))
                same = exact or transp
                strong_same = exact or (transp and days >= 1)
                p1, p2 = pay.get((s, n1)), pay.get((s, n2))
                voided = bool(fix.get((s, n1)) or fix.get((s, n2)))
                refunded = (s, n2) in ref or (s, n1) in ref
                both_paid = bool(p1 and p2)
                honest = voided or refunded or not both_paid
                if honest:
                    score = 0.05
                elif strong_same:
                    score = 0.75
                elif transp:
                    score = 0.50  # 0-day digit transposition in sequential batch IDs
                else:
                    score = 0.35
                ents = []
                if p2:
                    ents.append(p2[0].id)
                ents.append(e2.id)
                if p1:
                    ents.append(p1[0].id)
                ents.append(e1.id)
                if refunded:
                    ents.append(ref.get((s, n2), ref.get((s, n1))).id)
                for f in fix.get((s, n1), []) + fix.get((s, n2), []):
                    ents.append(f.id)
                traps = {e2.pid: "AP clerk: entered the invoice as part of the job"} if e2.pid else {}
                if p2 and p2[0].aid:
                    traps[p2[0].aid] = "approved the payment run as part of the job"
                note = (f"{n1} -> {n2}, {days} days; "
                        + ("reversal/void" if voided else "") + (" refund from supplier" if refunded else "")
                        + ("" if both_paid else " second one unpaid"))
                f = finding("duplicate_payment", f"{s} | {norm_inv(n1)}", score, a if not honest else 0,
                            ents, {}, traps, honest, note)
                f["_same"] = same
                f["_exact"] = exact
                f["_strong_same"] = strong_same
                f["_days"] = days
                f["_supplier"] = s
                out.append(f)
                break
    # same amount under a different number at a supplier that already has clear duplicates: same scheme
    sus_sup = Counter(f["_supplier"] for f in out if f["_strong_same"] and not f["honest"])
    for f in out:
        if not f["honest"] and not f["_same"] and sus_sup[f["_supplier"]] >= 2:
            f["score"] = 0.6
            f["note"] += " different number, but the supplier has clear duplicates"
    # per-supplier summary: one finding = one case for PBC requests and for people
    agg = defaultdict(list)
    for f in out:
        if not f["honest"]:
            agg[f["_supplier"]].append(f)
    for s, fs in agg.items():
        if len(fs) >= 2 and max(x["score"] for x in fs) >= 0.6:
            fs.sort(key=lambda x: (-x["score"], -x["amount"]))
            preps = Counter(p for x in fs for p in x["traps"])
            # score by the share of duplicates in the supplier's turnover, not by the number of pairs: a large regular
            # supplier with many small coincidences must not outrank a supplier whose payments are mostly duplicates
            same_fs = [x for x in fs if x["_same"]]
            strong_n = sum(1 for x in fs if x["_strong_same"])
            exact_n = sum(1 for x in fs if x["_exact"])
            tot_invs = max(sup_cnt[s], 1)
            tot_spend = max(sup_amt[s], 1.0)
            dup_ratio = sum(x["amount"] for x in same_fs) / tot_spend
            dup_entry_share = min(1.0, (2.0 * len(same_fs)) / tot_invs)
            same_purity = len(same_fs) / len(fs)
            non_zero_day_share = sum(1 for x in fs if x["_days"] >= 1) / len(fs)
            share_sig = min(0.18, 0.45 * dup_entry_share) + min(0.16, 0.75 * dup_ratio)
            purity_sig = 0.10 * same_purity
            exact_sig = min(0.10, 0.02 * exact_n) + min(0.14, 0.02 * strong_n)
            cadence_sig = 0.06 * non_zero_day_share
            sup_score = min(0.95, max(0.45, 0.22 + share_sig + purity_sig + exact_sig + cadence_sig))
            out.append(finding("duplicate_payment_supplier", s, sup_score,
                               sum(x["amount"] for x in fs), [e for x in fs[:3] for e in x["entries"][:2]],
                               {}, {p: "entry/approval as part of the job" for p in preps},
                               note=(f"{len(fs)} invoice pairs paid twice ({exact_n} exact, "
                                     f"share {dup_entry_share:.0%}/{dup_ratio:.0%}), no void or refund; "
                                     f"check the bank details of the second payment")))
    for f in out:
        f.pop("_same", None)
        f.pop("_exact", None)
        f.pop("_strong_same", None)
        f.pop("_days", None)
        f.pop("_supplier", None)
    return out


# ---------- 4. Early payment ----------

def d_early_payment(E, C, min_median=25):
    inv, pay, _ = ap_index(E)
    by_sup = defaultdict(list)
    for k, v in inv.items():
        p = pay.get(k)
        if p:
            by_sup[k[0]].append(((p[0].date - v[0].date).days, v[0], p[0]))
    all_fast, all_n = 0, 0
    stats = {}
    for s, l in by_sup.items():
        md = statistics.median(x[0] for x in l)
        if md < min_median:
            continue
        thr = max(5, 0.35 * md)
        fast = [x for x in l if x[0] <= thr]
        stats[s] = (md, fast, l)
        all_fast += len(fast)
        all_n += len(l)
    base = all_fast / all_n if all_n else 0
    out = []
    for s, (md, fast, l) in stats.items():
        # invented deliveries inside a real supplier: a few small invoices approved by hand and paid within days
        manual = [x for x in fast if x[1].aid]
        if len(fast) < 2 and not manual:
            continue
        share = len(fast) / len(l)
        lift = share / base if base else 0
        sid = C.supplier_by_name.get(s, {}).get("Supplier ID", "")
        disc = C.disclosed_supplier.get(sid, [])
        score = min(0.9, 0.1 * len(fast) + 0.02 * lift) if lift >= 2 else 0.1
        if manual:
            score = max(score, min(0.9, 0.55 + 0.1 * len(manual)) if len(manual) >= 2 else 0.45)
        traps = {}
        for _, i, p in fast:
            if i.pid:
                traps[i.pid] = "AP clerk: entry and payment are part of the job"
            if p.aid:
                traps[p.aid] = "treasurer: releases the payment run"
        note = (f"median {md:.0f} days, fast {len(fast)}/{len(l)} (baseline {base:.1%}, lift {lift:.1f}); "
                f"interest disclosed: {', '.join(C.label(p) for p in disc) or 'none'}")
        ents = []
        for d, i, p in sorted(fast, key=lambda x: (0 if x[1].aid else 1, -x[1].cr("AP"))):
            ents += [i.id, p.id]
        if manual:
            note += f"; approved by hand and paid early: {len(manual)}"
        out.append(finding("early_payment", f"{s} ({sid})", score,
                           sum(i.cr('AP') for _, i, _ in fast), ents, {}, traps, note=note))
    return out


# ---------- 5. Splitting below the limit ----------

def thresholds(C):
    t = {v for v in C.limit_by_title.values() if 0 < v < float("inf")}
    return sorted(t)


def d_split_purchases(E, C, days=14, min_n=3, band=0.85):
    th = thresholds(C)
    inv, _, _ = ap_index(E)
    by_sup = defaultdict(list)
    for (s, n), v in inv.items():
        for e in v:
            by_sup[s].append(e)
    out = []
    for s, v in by_sup.items():
        v.sort(key=lambda e: e.date)
        for t in th:
            near = [e for e in v if band * t <= e.cr("AP") < t]
            above = sum(1 for e in v if t <= e.cr("AP") < t * (2 - band))
            if len(near) < min_n or len(near) < 3 * (above + 1):
                continue  # amounts above the threshold are just as common for this supplier: not splitting
            i = 0
            while i < len(near):
                j = i
                while j < len(near) and (near[j].date - near[i].date).days <= days:
                    j += 1
                cl = near[i:j]
                if len(cl) >= min_n:
                    appr = Counter(x.approver for x in cl)
                    out.append(finding("split_purchase", f"{s} | threshold {t:.0f} | {cl[0].date}", min(0.85, 0.4 + 0.08 * (len(cl) - min_n)),
                                       sum(x.cr('AP') for x in cl), [x.id for x in cl],
                                       {}, {}, note=f"{len(cl)} invoices within {days} days at {band:.0%}-100% of the threshold; approved by {dict(appr)}"))
                    i += len(cl)
                else:
                    i += 1
    return out


# ---------- 6. Expense claims ----------

EC = re.compile(r"(EC-\d+) employee (\d+)")


def d_expense_claims(E, C, policy_thresholds=(500.0, 60.0)):
    by_emp = defaultdict(list)
    repaid = set()
    for e in E.values():
        if e.source != "Expense Claims":
            continue
        m = EC.search(e.memo)
        if not m:
            continue
        if "repayment" in e.memo.lower() or "overclaim" in e.memo.lower():
            repaid.add(m.group(1))
            continue
        by_emp[m.group(2)].append(e)
    tot = sum(len(v) for v in by_emp.values())
    flagged_all = 0
    feats = {}
    for emp, v in by_emp.items():
        rnd = [e for e in v if abs(e.cr("CASH") - round(e.cr("CASH"))) < 0.001]
        near = [e for e in v if any(0.9 * t <= e.cr("CASH") < t for t in policy_thresholds)]
        both = [e for e in v if e in rnd and e in near]
        dup = Counter(round(e.cr("CASH"), 2) for e in v)
        dups = [e for e in v if dup[round(e.cr('CASH'), 2)] > 1 and e.cr('CASH') > 50]
        feats[emp] = (v, rnd, near, both, dups)
        flagged_all += len(both)
    base = flagged_all / tot if tot else 0
    out = []
    for emp, (v, rnd, near, both, dups) in feats.items():
        if len(both) < 3:
            continue
        s = C.by_empno.get(emp, {})
        pid = s.get("Person ID", emp)
        appr = Counter(e.aid for e in both)
        traps = {a: "approver: amounts below the second-approval threshold" for a in appr if a}
        score = min(0.9, 0.3 + 0.01 * len(both))
        out.append(finding("expense_claims", f"{s.get('Name', emp)} ({emp})", score,
                           sum(e.cr('CASH') for e in both),
                           [e.id for e in sorted(both, key=lambda e: -e.cr('CASH'))],
                           {pid: "claimant: round amounts just below the threshold"}, traps,
                           note=(f"{len(both)} round claims at 90-100% of the threshold out of {len(v)}; duplicate amounts {len(dups)}; "
                                 f"approved by {dict((C.name(a), c) for a, c in appr.items())}")))
    # honest cases: overpayment repaid
    for ec in repaid:
        out.append(finding("expense_claims", f"{ec} overpayment repaid", 0.02, 0, [], honest=True,
                           note="Repayment of overclaimed amount - corrected"))
    return out


# ---------- 7. Payroll ----------

PAY = re.compile(r"Payroll (\d{4}-\d{2}) employee (\d+)(.*)")


def d_payroll(E, C, spike=3.0):
    by_emp = defaultdict(list)
    for e in E.values():
        if e.source != "Payroll":
            continue
        m = PAY.match(e.memo)
        if m:
            tail = m.group(3).strip()
            is_final = bool(re.search(r"final|leaver|terminat", tail, re.I))  # a tail such as "EUR" is not a leaver
            by_emp[m.group(2)].append((m.group(1), e, tail if is_final else ""))
    out = []
    for emp, v in by_emp.items():
        s = C.by_empno.get(emp)
        pid = s["Person ID"] if s else emp
        name = s["Name"] if s else f"not in staff directory ({emp})"
        if not s:
            out.append(finding("payroll_ghost", f"{emp} not in staff directory", 0.8,
                               sum(e.dr('WAGES') for _, e, _ in v), [e.id for _, e, _ in v], {}, {},
                               note="salary paid to an employee who is not in the staff directory"))
            continue
        if not s.get("Manager") or s.get("Manager") in ("", "-"):
            if s["Title"] not in ("Chief executive officer",):
                out.append(finding("payroll_ghost", f"{name}: no manager", 0.5,
                                   sum(e.dr('WAGES') for _, e, _ in v), [e.id for _, e, _ in v[:3]], note=""))
        months = Counter(p for p, _, _ in v)
        dupm = [p for p, c in months.items() if c > 1 and not any(t for pp, _, t in v if pp == p)]
        fin = [p for p, _, t in v if t]
        if fin:
            last = max(fin)
            after = [(p, e) for p, e, t in v if p > last]
            if after:
                ents = [e.id for _, e in after]
                fin_e = [e.id for p, e, t in v if p == last and t]
                out.append(finding("payroll_ghost", f"{name} ({emp}) paid after final pay {last}", 0.85,
                                   sum(e.dr('WAGES') for _, e in after), ents + fin_e,
                                   {}, {}, note=f"{len(after)} payments after termination; the responsible person is whoever changed status/bank details (HR/payroll), see PBC"))
        if dupm:
            out.append(finding("payroll_ghost", f"{name} ({emp}) two payslips in one month", 0.5,
                               0, [e.id for p, e, _ in v if p in dupm], note=str(dupm)))
        reg = [e.dr("WAGES") for _, e, t in v if not t]
        if len(reg) >= 3:
            md = statistics.median(reg)
            hi = [(p, e) for p, e, t in v if not t and e.dr("WAGES") > spike * md]
            if hi:
                out.append(finding("payroll_spike", f"{name} ({emp}, {s['Title']})", 0.2,
                                   sum(e.dr('WAGES') - md for _, e in hi), [e.id for _, e in hi],
                                   {}, {}, note=f"median {md:.0f}; spikes {[(p, round(e.dr('WAGES'))) for p, e in hi]}"))
    # Ghost employees without a leave date: the record is created mid-period, the pay is flat from the first month and well
    # above the median for the title. A real new hire gets a partial first month and pay near the median.
    all_months = sorted({p for v in by_emp.values() for p, _, _ in v})
    med_by_emp, by_title = {}, defaultdict(list)
    for emp, v in by_emp.items():
        s = C.by_empno.get(emp)
        reg = [e.dr("WAGES") for _, e, t in v if not t]
        if s and reg:
            med_by_emp[emp] = statistics.median(reg)
            by_title[s["Title"]].append(med_by_emp[emp])
    for emp, v in by_emp.items():
        s = C.by_empno.get(emp)
        if not s or emp not in med_by_emp or not all_months:
            continue
        months = sorted(p for p, _, _ in v)
        peers = by_title[s["Title"]]
        if months[0] <= all_months[0] or len(months) < 2 or len(peers) < 4:
            continue
        tmd = statistics.median(peers)
        ratio = med_by_emp[emp] / tmd if tmd else 0
        reg = [round(e.dr("WAGES"), 2) for _, e, t in v if not t]
        flat = len(set(reg)) == 1
        if ratio >= 1.4:
            ents = [e.id for _, e, _ in sorted(v, key=lambda x: x[0])]
            out.append(finding("payroll_ghost", f"{s['Name']} ({emp}) new record from {months[0]}, pay {ratio:.1f}× the median for the title",
                               0.85 if flat else 0.6, sum(e.dr('WAGES') for _, e, _ in v), ents, {}, {},
                               note=f"first payment {months[0]}; pay {med_by_emp[emp]:.0f} against a title median of {tmd:.0f}"
                                    + ("; same amount from the first month" if flat else "")
                                    + "; who created the record and whose account receives the pay: see the requested documents"))
    return out


# ---------- 8. Revenue in the wrong period ----------

def d_revenue_cutoff(E, C, fy_end=None, days=10, back=45):
    sales = [e for e in E.values() if e.source == "Sales"]
    if not sales:
        return []
    if fy_end is None:
        yrs = Counter(e.date.year for e in sales)
        y = yrs.most_common(1)[0][0]
        import datetime as dt
        fy_end = dt.date(y, 12, 31)
    inv_by_cust = defaultdict(list)
    for e in sales:
        if " inv " in e.memo:
            inv_by_cust[e.memo.split(" inv ")[0]].append(e)
    out = []
    for e in sales:
        if "credit note" not in e.memo or not (0 < (e.date - fy_end).days <= back):
            continue
        cust = e.memo.split(" credit note")[0]
        a = e.dr("REVENUE")
        m = [i for i in inv_by_cust[cust] if abs(i.cr("REVENUE") - a) < 0.01 and 0 <= (fy_end - i.date).days <= days]
        if m:
            i = m[0]
            rep = i.memo.split()[-1]
            sus = {}
            rs = C.by_empno.get(rep)
            if rs:
                sus[rs["Person ID"]] = "sales rep (SR) on the invoice"
            out.append(finding("revenue_cutoff", f"{cust} {i.doc}", 0.4, a, [i.id, e.id], sus,
                               {e.pid: "AR issued the credit note"} if e.pid else {},
                               note=f"invoice {i.date}, credit note {e.date}"))
            out[-1]["_rep"] = rep
    return _revenue_bonus_rank(out, E, sales, fy_end)


def _revenue_bonus_rank(out, E, sales, fy_end):
    """Order scheme 8 findings by the sales rep's benefit (rule from five Practice incentive statements):
    the bonus is a share of quarter revenue once a target is met; an invoice credited after the period matters only if
    the rep received a bonus and the credits are comparable with the margin over the target. The target is not in the
    ledger, so the score grows with "credited after the period / quarter revenue" and drops when no bonus was paid in
    payroll after the period."""
    import datetime as dt
    if not out:
        return out
    q_start = dt.date(fy_end.year, fy_end.month - 2, 1) if fy_end.month >= 3 else fy_end - dt.timedelta(days=91)
    booked, credited = defaultdict(float), defaultdict(float)
    for e in sales:
        if " inv " in e.memo and " SR " in e.memo and q_start <= e.date <= fy_end:
            booked[e.memo.split()[-1]] += e.cr("REVENUE")
    for f in out:
        credited[f["_rep"]] += f["amount"]
    pay = defaultdict(list)  # emp -> [(date, wages)]
    for e in E.values():
        if e.source == "Payroll":
            m = re.search(r"employee (\d+)", e.memo)
            if m and m.group(1) in booked:
                pay[m.group(1)].append((e.date, e.dr("WAGES")))
    for f in out:
        rep = f.pop("_rep")
        b = booked.get(rep, 0.0)
        ratio = credited[rep] / b if b else 0.0
        ws = sorted(w for d, w in pay.get(rep, []) if d <= fy_end and w > 0)
        base = ws[len(ws) // 2] if ws else 0.0
        after = max([w for d, w in pay.get(rep, []) if 0 < (d - fy_end).days <= 62] or [0.0])
        bonus = after - base if base and after > 3 * base else 0.0
        score = 0.4 + min(0.5, 10.0 * ratio)
        if pay.get(rep) and not bonus:
            score = min(score, 0.25)
        f["score"] = round(score, 3)
        f["note"] += f"; sales rep quarter revenue {b:.2f}, credited after the period {credited[rep]:.2f} ({ratio:.2%}), bonus paid after the period {bonus:.2f}"
    return out


# ---------- 9. Inventory, capitalization, manual entries near close ----------

def d_inventory_adjust(E, C, min_amt=5000):
    out = []
    for e in E.values():
        if "INVENTORY ADJ" in " ".join(e.accounts()) or re.search(r"write-?off|scrap|obsolete", e.memo, re.I):
            g = gross(e)
            if g >= min_amt:
                out.append(finding("inventory_adjust", e.memo, 0.2, g, [e.id], {}, {},
                                   note=f"{e.preparer} / {e.approver}"))
    return out


def d_capitalisation(E, C):
    out = []
    for e in E.values():
        if not any("FIXED ASSET" in l[0] and l[1] > 0 for l in e.lines):
            continue
        k = ap_key(e)
        if e.source == "Accounts Payable" and k:
            cat = C.supplier_by_name.get(k[0], {}).get("Category", "")
            if cat and cat != "equipment":
                out.append(finding("capitalisation", f"{k[0]} ({cat})", 0.6, e.dr("FIXED ASSET"), [e.id],
                                   note="fixed asset from a non-equipment supplier"))
        elif e.source == "General" and not e.memo.startswith("Opening"):
            out.append(finding("capitalisation", e.memo[:60], 0.5, e.dr("FIXED ASSET"), [e.id],
                               {e.pid: "manual capitalization"} if e.pid else {}, note=f"{e.preparer}/{e.approver}"))
    return out


def d_period_end_manual(E, C, min_amt=50000):
    """Large manual General entries in the last 3 days of a quarter, excluding accrual/reversal/reclass/wire."""
    out = []
    for e in E.values():
        if e.source != "General" or e.preparer == "SYSTEM":
            continue
        d = e.date
        qend = d.month in (3, 6, 9, 12)
        import calendar
        last = calendar.monthrange(d.year, d.month)[1]
        if not (qend and d.day >= last - 2):
            continue
        if e.memo.startswith(("Accrual", "Reversal", "Reclass", "Wire payment", "Monthly depreciation")):
            continue
        g = gross(e)
        if g >= min_amt:
            out.append(finding("period_end_manual", e.memo[:60], 0.5, g, [e.id],
                               {e.pid: "manual entry near period close"} if e.pid else {}, note=f"{e.preparer}/{e.approver}"))
    return out


def d_accrual_reversals(E, C):
    acc, rev = {}, defaultdict(list)
    for e in E.values():
        if e.memo.startswith("Accrual -"):
            acc[e.id] = e
        m = re.match(r"Reversal of (\S+) accrual", e.memo)
        if m:
            rev[m.group(1)].append(e)
    last = max(e.date for e in E.values())
    out = []
    for k, a in acc.items():
        r = rev.get(k, [])
        if not r and (last - a.date).days > 45:
            out.append(finding("accrual_unreversed", a.memo, 0.3, gross(a), [a.id], note="no reversal"))
        for x in r:
            if abs(gross(x) - gross(a)) > 0.01 or len(r) > 1:
                out.append(finding("accrual_mismatch", a.memo, 0.4, abs(gross(x) - gross(a)), [a.id, x.id]))
    for k, v in rev.items():
        if k not in acc:
            out.append(finding("accrual_mismatch", f"reversal without original {k}", 0.4, sum(gross(x) for x in v), [x.id for x in v]))
    return out


# ---------- 10. Suppliers and disclosed interests ----------

def d_supplier_interests(E, C, opening_payables=None):
    """Disclosed interests: when disclosed relative to the first invoice; new suppliers without disclosure."""
    inv, pay, _ = ap_index(E)
    first = {}
    tot = defaultdict(float)
    for (s, n), v in inv.items():
        for e in v:
            first[s] = min(first.get(s, e.date), e.date)
            tot[s] += e.cr("AP")
    out = []
    import datetime as dt
    for d in C.disclosures:
        sid = d.get("Supplier ID", "-")
        if not sid or sid == "-":
            continue
        sup = next((x for x in C.suppliers if x["Supplier ID"] == sid), None)
        if not sup:
            continue
        nm = sup["Name"]
        filed = dt.date.fromisoformat(d["Filed on"])
        f = first.get(nm)
        late = f is not None and filed > f
        out.append(finding("supplier_interest", f"{nm} ({sid}) — {d['Employee']}", 0.25 if late else 0.05,
                           tot.get(nm, 0), [], {} if not late else {d["_pid"]: "interest disclosed after work started"},
                           {d["_pid"]: "disclosed an interest (look-alike)"} if not late else {},
                           honest=not late,
                           note=f"disclosed {filed}, first invoice {f}, {d.get('Nature')}"))
    return out


# ---------- 11. Supplier price increase ----------

def d_price_drift(E, C, min_n=6):
    inv, _, _ = ap_index(E)
    by_sup = defaultdict(list)
    for (s, n), v in inv.items():
        for e in v:
            by_sup[s].append(e)
    out = []
    for s, v in by_sup.items():
        if len(v) < min_n:
            continue
        v.sort(key=lambda e: e.date)
        a = [e.cr("AP") for e in v]
        inc = sum(1 for i in range(1, len(a)) if a[i] > a[i - 1]) / (len(a) - 1)
        if inc >= 0.8 and a[-1] > 1.2 * a[0]:
            appr = Counter(e.aid for e in v)
            top, cnt = appr.most_common(1)[0]
            out.append(finding("price_drift", s, 0.5 if cnt / len(v) > 0.7 else 0.3, a[-1] * len(a) - sum(a),
                               [e.id for e in v[-3:]], {top: "approved almost all of the rising invoices"} if top else {},
                               note=f"{inc:.0%} of invoices cost more than the previous one, {a[0]:.0f} -> {a[-1]:.0f}"))
    return out


ALL = [d_self_approval, d_over_limit, d_offbook_payees, d_duplicate_payments, d_early_payment,
       d_split_purchases, d_expense_claims, d_payroll, d_revenue_cutoff, d_inventory_adjust,
       d_capitalisation, d_period_end_manual, d_accrual_reversals, d_supplier_interests, d_price_drift]
