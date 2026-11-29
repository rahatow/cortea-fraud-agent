"""Extra detectors covering additional fraud schemes and bank payment-method shift findings.

Exports ALL_EXTRA (list of callables fn(E, C) -> list[Finding]) matching the
exact signature and Finding dict schema of the core detectors module so
it can be plugged into the core in one line:
    ALL += ALL_EXTRA

Python 3.9 stdlib only.
"""
import bisect
import math
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

from .ledger_lib import ap_key
from .detectors import ap_index, finding, gross, refunds, thresholds


# ---------- shared helpers ----------

_WIRE_REASON_PATS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\s+settlement of account$",
        r"\s+settlement instalment$",
        r"\s+per agreement$",
        r"\s+monthly retainer$",
        r"\s+membership dues$",
        r"\s+service fee$",
        r"\s+payroll withholdings$",
        r"\s+sales tax$",
        r"\s+property tax$",
        r"\s+rent$",
        r"\s+premium\b.*$",
        r"\s+relocation.*$",
        r"\s+purchase\b.*$",
        r"\s+dividend\b.*$",
        r"\s+consulting.*$",
        r"\s+advisory.*$",
        r"\s+legal.*$",
        r"\s+retainer.*$",
    )
]

_WIRE_PREFIX = re.compile(r"^Wire payment\s*-\s*(.+)$", re.IGNORECASE)
_DEPOSIT_PREFIX = re.compile(r"^(?:Deposit|Receipt|Customer payment)\s*-\s*(.+)$", re.IGNORECASE)
_SC_QUARTERLY = re.compile(r"\bSC-\d{4}-Q[1-4](?:-SITE-\d+)?\b", re.IGNORECASE)
_SITE_RE = re.compile(r"\b(SITE-\d+)\b", re.IGNORECASE)
_WRITEOFF_RE = re.compile(
    r"write-?off|scrap|obsolete|damaged|lost|missing|shrinkage|spoil|theft|disappear",
    re.IGNORECASE,
)
_CAP_ASSET_WORDS = ("FIXED ASSET", "BUILDINGS", "LAND ", "INTANGIBLE", "CIP", "CONSTRUCTION IN PROGRESS")
_EXPENSE_WORDS = (
    "REPAIRS", "OFFICE", "MARKETING", "PROF FEES", "CONSULTING", "WAGES",
    "RENT", "UTILITIES", "TRAVEL", "INSURANCE", "MAINTENANCE", "EXPENSE",
    "ADMIN", "SUPPLIES", "CLEANING", "SECURITY", "IT ", "TELECOM", "COGS",
)
_RECLASS_WORDS = re.compile(r"reclass|repair|maint|expense|consumable|supplies", re.IGNORECASE)


def _is_void_or_fix(e):
    m = e.memo.lower()
    return (
        m.startswith("void")
        or m.startswith("correction")
        or "reversal of" in m
        or m.startswith("reverse")
    )


def _extract_wire_payee(memo, known_suppliers=None):
    m = _WIRE_PREFIX.match(memo.strip())
    if not m:
        return None
    rest = m.group(1).strip()
    if known_suppliers:
        # Longest prefix match against known supplier names if exact
        for pat in _WIRE_REASON_PATS:
            rm = pat.search(rest)
            if rm:
                cand = rest[: rm.start()].strip()
                if cand in known_suppliers:
                    return cand
    for pat in _WIRE_REASON_PATS:
        rm = pat.search(rest)
        if rm:
            return rest[: rm.start()].strip()
    return rest


def _is_disclosed_supplier(name, C):
    sup = C.supplier_by_name.get(name)
    if sup:
        sid = sup.get("Supplier ID", "")
        if sid and C.disclosed_supplier.get(sid):
            return True
    name_low = name.lower()
    for d in C.disclosures:
        dsup = (d.get("Supplier") or "").strip().lower()
        nat = (d.get("Nature") or "").strip().lower()
        if (dsup and dsup != "-" and (name_low == dsup or name_low in dsup)) or (
            name_low and name_low in nat
        ):
            return True
    return False


def _spearman_rho(xs, ys):
    """Pure-stdlib Spearman rank correlation with average-rank tie handling."""
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0

    def _ranks(vals):
        order = sorted(range(n), key=lambda i: vals[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = 0.5 * (i + j) + 1.0
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx = _ranks(xs)
    ry = _ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    dx = math.sqrt(sum((rx[i] - mx) ** 2 for i in range(n)))
    dy = math.sqrt(sum((ry[i] - my) ** 2 for i in range(n)))
    if dx == 0.0 or dy == 0.0:
        return 0.0
    return num / (dx * dy)


def _inv_asset_delta(e):
    """Signed change to Inventory asset account (excluding INVENTORY ADJ)."""
    dr = 0.0
    cr = 0.0
    for acct, d, c, *_ in e.lines:
        au = acct.upper()
        if "INVENTORY" in au and "INVENTORY ADJ" not in au:
            dr += d
            cr += c
    return round(dr - cr, 2)


# ---------- 1. AP -> General Wire payment-method shift (bank payment-method shift) ----------

def d_ap_to_wire_shift(E, C, min_ap=3, min_wires=4, min_wire_amt=25000.0):
    """Abrupt shift from Accounts Payable to direct General/Treasury wires per supplier.

    Excludes suppliers with disclosed related-party interests.
    """
    inv, _, _ = ap_index(E)
    ap_by_sup = defaultdict(list)
    for (s, _n), es in inv.items():
        for e in es:
            ap_by_sup[s].append(e)

    known_sups = set(ap_by_sup.keys()) | set(C.supplier_by_name.keys())
    wires_by_sup = defaultdict(list)
    for e in E.values():
        if e.source not in ("General", "Treasury", "Property"):
            continue
        if _is_void_or_fix(e):
            continue
        cash_out = e.cr("CASH")
        if cash_out <= 0:
            continue
        payee = _extract_wire_payee(e.memo, known_sups)
        if not payee or payee not in ap_by_sup:
            continue
        wires_by_sup[payee].append((e, cash_out))

    out = []
    for s, wlist in wires_by_sup.items():
        if _is_disclosed_supplier(s, C):
            continue
        ap_es = ap_by_sup[s]
        if len(ap_es) < min_ap or len(wlist) < min_wires:
            continue
        wire_amt = sum(a for _, a in wlist)
        if wire_amt < min_wire_amt:
            continue
        ap_amt = sum(e.cr("AP") for e in ap_es)
        wire_spend_share = wire_amt / (wire_amt + ap_amt) if (wire_amt + ap_amt) > 0 else 0.0
        if wire_spend_share < 0.35:
            continue

        # Categorical shift test across candidate split dates (AP vs WIRE)
        events = [(e.date, "AP") for e in ap_es] + [(e.date, "WIRE") for e, _ in wlist]
        events.sort(key=lambda x: x[0])
        dates = sorted({d for d, _ in events})
        best = None
        for sd in dates:
            b = [k for d, k in events if d < sd]
            a = [k for d, k in events if d >= sd]
            if len(b) < min_ap or len(a) < min_wires:
                continue
            wb = sum(1 for k in b if k == "WIRE") / float(len(b))
            wa = sum(1 for k in a if k == "WIRE") / float(len(a))
            delta_w = wa - wb
            if delta_w < 0.40:
                continue
            # 2x2 chi2
            nb, na = float(len(b)), float(len(a))
            tot = nb + na
            w_tot = sum(1 for _, k in events if k == "WIRE")
            ap_tot = tot - w_tot
            chi2 = 0.0
            for obs, exp in (
                (wb * nb, w_tot * nb / tot),
                ((1.0 - wb) * nb, ap_tot * nb / tot),
                (wa * na, w_tot * na / tot),
                ((1.0 - wa) * na, ap_tot * na / tot),
            ):
                if exp > 0:
                    chi2 += ((obs - exp) ** 2) / exp
            if best is None or (delta_w, chi2) > (best[0], best[1]):
                best = (delta_w, chi2, sd, wb, wa, len(b), len(a))

        if best is None:
            continue
        delta_w, chi2, sd, wb, wa, nb_cnt, na_cnt = best
        if chi2 < 5.0 and wb > 0.15:
            continue

        w_sorted = sorted(wlist, key=lambda x: -x[1])
        first_wire = min(wlist, key=lambda x: x[0].date)[0]
        ents = [e.id for e, _ in w_sorted[:6]]
        if first_wire.id not in ents:
            ents.append(first_wire.id)

        accts = Counter(l[0] for e, _ in wlist for l in e.lines if l[1] > 0)
        appr = Counter(e.aid for e, _ in wlist if e.aid)
        prep = Counter(e.pid for e, _ in wlist if e.pid)
        sus = {}
        if appr:
            top_a, cnt_a = appr.most_common(1)[0]
            if cnt_a / len(wlist) >= 0.6:
                sus[top_a] = f"approved {cnt_a}/{len(wlist)} direct wires bypassing AP"
        if prep:
            top_p, cnt_p = prep.most_common(1)[0]
            if cnt_p / len(wlist) >= 0.7 and top_p not in sus:
                sus[top_p] = f"prepared {cnt_p}/{len(wlist)} direct wires bypassing AP"

        score = min(0.88, 0.45 + 0.30 * delta_w + min(0.15, 0.01 * len(wlist)))
        if w_sorted[0][1] >= 100000.0:
            score = min(0.90, score + 0.05)

        out.append(
            finding(
                "ap_to_wire_shift",
                f"{s} | shift {sd}",
                score,
                wire_amt,
                ents,
                sus,
                {},
                note=(
                    f"abrupt move from AP to General Wire from {sd}: wire share {wb:.0%}->{wa:.0%} "
                    f"(chi2={chi2:.1f}), {len(wlist)} wires = {wire_spend_share:.0%} of spend, "
                    f"max={w_sorted[0][1]:.2f}, accounts: {dict(accts.most_common(2))}"
                ),
            )
        )
    return out


# ---------- 2. Split purchases under approval threshold (Scheme 6) ----------

def d_split_purchases_v2(E, C, days=7):
    """2+ invoices in <= 7 days below approval thresholds summing above threshold.

    Uses approver's actual authority threshold when available (plus 10k/25k/50k)
    without the over-strict 3*(above+1) global veto.
    """
    auth_th = {t for t in thresholds(C) if 5000.0 <= t <= 100000.0}
    inv, _, _ = ap_index(E)
    by_sup_aid = defaultdict(list)
    by_sup_all = defaultdict(list)
    for (s, _n), es in inv.items():
        for e in es:
            amt = e.cr("AP")
            if amt <= 0:
                continue
            by_sup_aid[(s, e.aid)].append((e, amt))
            by_sup_all[s].append((e, amt))

    out = []
    seen_cases = set()
    for (s, aid), items in by_sup_aid.items():
        if len(items) < 2:
            continue
        lim = C.limit(aid) if aid else 0.0
        if 5000.0 <= lim <= 100000.0:
            cand_th = [lim]
        else:
            cand_th = [10000.0, 25000.0, 50000.0]

        items.sort(key=lambda x: x[0].date)
        aid_amts = [a for _, a in items]
        sup_amts = [a for _, a in by_sup_all[s]]

        for t in cand_th:
            # Cluster high-band invoices [80%, 100%) below threshold t directly so routine
            # smaller invoices do not dilute or shift the split-purchase window.
            sub_hi = [(e, a) for e, a in items if 0.80 * t <= a < t]
            if len(sub_hi) < 2:
                continue

            clusters = []
            i = 0
            while i < len(sub_hi):
                j = i
                while j < len(sub_hi) and (sub_hi[j][0].date - sub_hi[i][0].date).days <= days:
                    j += 1
                cl = sub_hi[i:j]
                cl_sum = sum(a for _, a in cl)
                if len(cl) >= 2 and cl_sum > t:
                    clusters.append((cl, cl_sum))
                    i = j
                else:
                    i += 1

            if not clusters:
                continue

            # Equal-width local threshold-bunching test on THIS approver's invoices:
            # compare [0.85*t, t) vs adjacent control band [0.70*t, 0.85*t) (both width 0.15*t).
            # Scale-invariant even on 1M-row ledgers where higher-limit managers approve >= t.
            near_aid = sum(1 for a in aid_amts if 0.85 * t <= a < t)
            below_aid = sum(1 for a in aid_amts if 0.70 * t <= a < 0.85 * t)
            total_below_t = sum(1 for a in aid_amts if a < t)
            near_share = near_aid / float(max(total_below_t, 1))
            z_bunch = (near_aid - below_aid) / math.sqrt(float(max(near_aid + below_aid, 1)))
            above_eq = sum(1 for a in sup_amts if t <= a < 1.15 * t)

            if not aid:
                if near_aid < 3 or z_bunch < 1.8 or near_aid < 2 * below_aid or near_aid < 2 * (above_eq + 1):
                    continue
            else:
                if near_aid < 3:
                    tight_all = all(a >= 0.85 * t for cl, _ in clusters for _, a in cl)
                    if not (near_aid >= 2 and below_aid == 0 and near_share >= 0.50 and tight_all):
                        continue
                else:
                    if z_bunch < 1.8 or near_aid < 2 * below_aid:
                        continue

            key = (s, aid, t)
            if key in seen_cases:
                continue
            seen_cases.add(key)

            all_cl_es = [e for cl, _ in clusters for e, _ in cl]
            total_amt = sum(cs for _, cs in clusters)
            n_cl = len(clusters)
            n_inv = len(all_cl_es)

            # Continuous 3-decimal statistical score in [0.55, 0.96]:
            # prioritize threshold concentration (near_share), band purity (below==0),
            # single-cluster invoice density/tightness, and authority-limit alignment
            # ahead of raw repeated-window count n_cl.
            best_cl, _ = max(
                clusters,
                key=lambda item: (
                    len(item[0]),
                    -((item[0][-1][0].date - item[0][0][0].date).days),
                ),
            )
            max_cl_len = len(best_cl)
            best_span = max(0, (best_cl[-1][0].date - best_cl[0][0].date).days)
            purity = near_aid / float(max(near_aid + below_aid, 1))
            cl_density = min(1.0, max(0.0, (max_cl_len - 1) / 3.0))
            span_tight = max(0.0, 1.0 - best_span / float(max(days, 1)))
            z_term = min(max(z_bunch - 1.5, 0.0), 3.0) / 3.0
            w_term = min(math.log2(max(n_cl, 1)), 2.5) / 2.5

            if aid and 5000.0 <= lim <= 100000.0 and abs(lim - t) < 1.0:
                th_bonus = 0.06
            elif any(abs(at - t) < 1.0 for at in auth_th):
                th_bonus = 0.05
            else:
                th_bonus = 0.0

            score = (
                0.55
                + 0.13 * min(near_share, 1.0)
                + 0.06 * purity
                + (0.04 if below_aid == 0 else 0.0)
                + 0.10 * cl_density
                + 0.04 * span_tight
                + 0.03 * z_term
                + 0.02 * w_term
                + th_bonus
            )
            score = round(max(0.55, min(0.96, score)), 3)

            sus = {}
            if aid:
                sus[aid] = f"approved {n_cl} clusters ({n_inv} invoices) just under limit {t:.0f}"
            traps = {}
            preps = Counter(e.pid for e in all_cl_es if e.pid and e.pid != aid)
            for p, _cnt in preps.most_common(1):
                traps[p] = "AP clerk: invoice entry"

            out.append(
                finding(
                    "split_purchase_v2",
                    f"{s} | threshold {t:.0f} | {C.name(aid) or 'no-approver'}",
                    score,
                    total_amt,
                    [e.id for e in all_cl_es],
                    sus,
                    traps,
                    note=(
                        f"{n_cl} windows <= {days} days ({n_inv} invoices at 80-100% of limit {t:.0f}, "
                        f"each window total > {t:.0f}); bunching [85-100%]: {near_aid} vs [70-85%]: {below_aid} "
                        f"(z={z_bunch:.2f}, share={near_share:.0%})"
                    ),
                )
            )
    return out


# ---------- 3. Price drift v2: H2/H1 median + Spearman rank trend (Scheme 7) ----------

def d_price_drift_v2(E, C, min_n=8):
    """Detects upward invoice price drift per supplier (and per supplier+account) via H2/H1 & Spearman rho."""
    inv, _, _ = ap_index(E)
    by_sup = defaultdict(list)
    by_sup_acct = defaultdict(list)
    for (s, _n), es in inv.items():
        for e in es:
            a = e.cr("AP")
            if a > 0:
                by_sup[s].append((e, a))
                dr_accts = [l[0] for l in e.lines if l[1] > 0]
                if dr_accts:
                    by_sup_acct[(s, dr_accts[0])].append((e, a))

    def _eval_series(label, items, strict_rho=0.70):
        n = len(items)
        if n < min_n:
            return None
        items = sorted(items, key=lambda x: x[0].date)
        amts = [a for _, a in items]
        mid = n // 2
        h1_med = statistics.median(amts[:mid])
        h2_med = statistics.median(amts[mid:])
        if h1_med <= 0:
            return None
        ratio = h2_med / h1_med
        rho = _spearman_rho(list(range(n)), amts)

        hit_ratio = ratio >= 2.5 and rho >= 0.45
        hit_trend = rho >= strict_rho and ratio >= 1.35 and (max(amts) / max(min(amts), 1e-6) >= 1.5)
        if not (hit_ratio or hit_trend):
            return None

        appr = Counter(e.aid for e, _ in items if e.aid)
        top_a, cnt_a = appr.most_common(1)[0] if appr else ("", 0)
        appr_share = cnt_a / float(n) if top_a else 0.0

        excess = max(0.0, sum(max(0.0, a - h1_med) for a in amts[mid:]))

        # Continuous 3-decimal statistical score in [0.55, 0.96]:
        # strongly reward Spearman monotonicity (rho), cap log2(ratio) so noisy
        # mixed-scale municipal jumps do not drown out monotonic drift, penalize
        # non-monotonic volatility/drops, and reward single-approver concentration.
        rho_norm = max(0.0, min(1.0, (rho - 0.45) / 0.55))
        rho_hi = max(0.0, min(1.0, (rho - 0.85) / 0.15))
        ratio_term = min(math.log2(max(ratio, 1.0)), 3.0) / 3.0
        span_ratio = max(amts) / max(min(amts), 1e-6)
        drop_frac = sum(1 for k in range(1, n) if amts[k] < 0.85 * amts[k - 1]) / float(max(n - 1, 1))
        vol_pen = 0.0
        if rho < 0.92 and span_ratio > 50.0:
            vol_pen = min(0.10, 0.04 + 0.03 * math.log10(span_ratio / 50.0))
        appr_term = 0.06 * max(0.0, (appr_share - 0.50) / 0.50) if top_a else 0.0

        score = (
            0.55
            + 0.22 * rho_norm
            + 0.08 * rho_hi
            + 0.09 * ratio_term
            + appr_term
            - vol_pen
            - 0.06 * drop_frac
        )
        score = round(max(0.55, min(0.96, score)), 3)

        sus = {}
        if top_a and appr_share >= 0.70:
            sus[top_a] = f"approved {cnt_a}/{n} rising invoices (rho={rho:.2f})"

        ents = [items[-1][0].id, items[mid][0].id, items[0][0].id]
        for e, _ in reversed(items[:-1]):
            if e.id not in ents and len(ents) < 6:
                ents.append(e.id)

        return finding(
            "price_drift_v2",
            f"{label} (n={n}, H2/H1={ratio:.2f}x)",
            score,
            excess,
            ents,
            sus,
            {},
            note=(
                f"H1 median {h1_med:.2f} -> H2 {h2_med:.2f} ({ratio:.2f}x), "
                f"Spearman rho={rho:.2f}, min={min(amts):.2f}, max={max(amts):.2f}"
            ),
        )

    out = []
    hit_sups = set()
    for s, items in by_sup.items():
        f = _eval_series(s, items, strict_rho=0.70)
        if f:
            out.append(f)
            hit_sups.add(s)

    # Also check per (supplier, debit_account) for suppliers not already flagged, with stricter rho>=0.80
    for (s, acct), items in by_sup_acct.items():
        if s in hit_sups or len(items) == len(by_sup[s]):
            continue
        f = _eval_series(f"{s} [{acct.split()[0]}]", items, strict_rho=0.80)
        if f:
            out.append(f)
            hit_sups.add(s)
    return out


# ---------- 4. Ad-hoc inventory write-offs / disappearing stock (Scheme 9) ----------

def d_stock_disappear(E, C):
    """Ad-hoc inventory write-offs, scrap, or lost-item entries outside quarterly stock counts."""
    groups = defaultdict(list)
    for e in E.values():
        if _is_void_or_fix(e):
            continue
        # Exclude routine quarterly stock counts (handled by d_phantom_stock_count)
        if _SC_QUARTERLY.search(e.memo) or _SC_QUARTERLY.search(e.doc):
            continue

        inv_delta = _inv_asset_delta(e)
        has_inv_adj_dr = e.dr("INVENTORY ADJ") > 0
        memo_hit = bool(_WRITEOFF_RE.search(e.memo))

        is_inv_writeoff = (inv_delta < 0 and (has_inv_adj_dr or memo_hit)) or (
            has_inv_adj_dr and not e.memo.lower().startswith("stock count")
        )
        # Also catch fixed-asset write-offs/disposals with zero cash proceeds
        fa_cr = e.cr("FIXED ASSET")
        is_asset_disappear = (
            fa_cr > 0
            and e.dr("CASH") == 0
            and e.source in ("General", "Property", "Inventory")
            and memo_hit
            and "depreciation" not in e.memo.lower()
        )
        if not (is_inv_writeoff or is_asset_disappear):
            continue

        amt = abs(inv_delta) if is_inv_writeoff and inv_delta < 0 else (
            e.dr("INVENTORY ADJ") if has_inv_adj_dr else fa_cr
        )
        if amt <= 0:
            amt = gross(e)

        sm = _SITE_RE.search(e.memo) or _SITE_RE.search(e.doc)
        site = sm.group(1).upper() if sm else "NO-SITE"
        key = (site, e.pid or "UNKNOWN")
        groups[key].append((e, amt))

    out = []
    for (site, pid), items in groups.items():
        items.sort(key=lambda x: -x[1])
        total_amt = sum(a for _, a in items)
        n = len(items)
        self_app = sum(1 for e, _ in items if e.pid and e.pid == e.aid)
        score = min(0.92, 0.55 + 0.07 * min(n, 4) + (0.12 if self_app else 0.0))
        if total_amt < 2000.0 and n == 1:
            score = min(score, 0.35)

        sus = {}
        if pid and pid != "UNKNOWN":
            role = "self-approved " if self_app else ""
            sus[pid] = f"{role}unplanned inventory write-offs ({n} items, {site})"

        out.append(
            finding(
                "stock_disappear",
                f"{site} | {C.name(pid) or pid}",
                score,
                total_amt,
                [e.id for e, _ in items],
                sus,
                {},
                note=(
                    f"{n} unplanned write-offs outside quarterly stock counts "
                    f"(self-approved: {self_app}/{n}); example: {items[0][0].memo[:60]}"
                ),
            )
        )
    return out


# ---------- 5. Phantom stock count / large Q4 shortage (Scheme 10) ----------

def d_phantom_stock_count(E, C):
    """Positive Dr INVENTORY stock count adjustments or outlier Q4 warehouse shortages."""
    sc_entries = []
    for e in E.values():
        if _is_void_or_fix(e):
            continue
        has_adj = any("INVENTORY ADJ" in l[0].upper() for l in e.lines)
        is_sc = has_adj or bool(_SC_QUARTERLY.search(e.memo)) or "stock count" in e.memo.lower()
        if not is_sc:
            continue
        delta = _inv_asset_delta(e)
        if abs(delta) < 1.0:
            continue
        sc_entries.append((e, delta))

    if not sc_entries:
        return []

    abs_vals = [abs(d) for _, d in sc_entries]
    med_abs = statistics.median(abs_vals) if abs_vals else 0.0

    out = []
    for e, delta in sc_entries:
        sm = _SITE_RE.search(e.memo) or _SITE_RE.search(e.doc)
        site = sm.group(1).upper() if sm else e.doc or e.id
        is_q4 = e.date.month in (11, 12) or "Q4" in e.memo.upper() or "Q4" in e.doc.upper()

        # Signal A: Material positive upward inventory adjustment (Dr INVENTORY)
        if delta > 0 and (delta >= 10000.0 or (med_abs > 0 and delta >= 3.0 * med_abs and delta >= 5000.0)):
            score = 0.70
            if delta >= 50000.0:
                score += 0.15
            elif delta >= 20000.0:
                score += 0.08
            if is_q4:
                score += 0.05
            score = min(0.95, score)
            sus = {}
            if e.pid:
                sus[e.pid] = "prepared a large positive inventory adjustment (Dr INVENTORY)"
            traps = {e.aid: "approved the stock count adjustment"} if e.aid and e.aid != e.pid else {}
            out.append(
                finding(
                    "phantom_stock_count",
                    f"{site} | +Dr INVENTORY ({e.date})",
                    score,
                    delta,
                    [e.id],
                    sus,
                    traps,
                    note=(
                        f"positive inventory adjustment +{delta:.2f} "
                        f"(median |adj|={med_abs:.2f}, Q4={is_q4}); {e.memo}"
                    ),
                )
            )
        # Signal B: Outlier Q4 warehouse shortage (Cr INVENTORY)
        elif delta < 0 and is_q4 and abs(delta) >= 10000.0 and (med_abs == 0 or abs(delta) >= 3.0 * med_abs):
            ratio = abs(delta) / max(med_abs, 1.0)
            score = min(0.75, 0.45 + 0.04 * min(ratio, 7.5))
            sus = {}
            if e.pid:
                sus[e.pid] = f"large Q4 shortage at {site}"
            out.append(
                finding(
                    "phantom_stock_count",
                    f"{site} | Q4 shortage ({e.date})",
                    score,
                    abs(delta),
                    [e.id],
                    sus,
                    {},
                    note=(
                        f"large Q4 shortage -{abs(delta):.2f} ({ratio:.1f}x median |adj|={med_abs:.2f}); "
                        f"{e.memo}"
                    ),
                )
            )
    return out


# ---------- 6. Improper cost capitalization v2 (Scheme 11) ----------

def d_cost_capitalization_v2(E, C):
    """General reclasses from expense into capital assets, or non-equipment AP -> Fixed Asset."""
    gen_groups = defaultdict(list)
    ap_groups = defaultdict(list)

    for e in E.values():
        if _is_void_or_fix(e) or e.memo.lower().startswith("opening"):
            continue
        cap_dr = 0.0
        cap_acct = ""
        for acct, d, _c, *_ in e.lines:
            au = acct.upper()
            if d > 0 and any(w in au for w in _CAP_ASSET_WORDS):
                cap_dr += d
                if not cap_acct:
                    cap_acct = acct
        if cap_dr <= 0:
            continue

        if e.source == "General":
            exp_crs = [
                acct
                for acct, _d, c, *_ in e.lines
                if c > 0 and any(w in acct.upper() for w in _EXPENSE_WORDS)
            ]
            memo_reclass = bool(_RECLASS_WORDS.search(e.memo))
            if exp_crs or memo_reclass:
                cr_lbl = exp_crs[0] if exp_crs else "memo-reclass"
                gen_groups[(e.pid or "UNKNOWN", cap_acct, cr_lbl, True)].append((e, cap_dr))
            else:
                gen_groups[(e.pid or "UNKNOWN", cap_acct, "non-expense", False)].append((e, cap_dr))
        elif e.source == "Accounts Payable":
            k = ap_key(e)
            if not k:
                continue
            sup = k[0]
            cat = (C.supplier_by_name.get(sup, {}).get("Category") or "").strip().lower()
            is_non_equip = bool(cat) and cat not in (
                "equipment", "property", "real estate", "construction", "machinery",
            )
            is_repair_memo = bool(re.search(r"repair|maint|service", e.memo, re.IGNORECASE))
            if is_non_equip or is_repair_memo:
                ap_groups[(sup, cat or "unknown")].append((e, cap_dr))

    out = []
    for (pid, cap_acct, cr_lbl, is_exp_reclass), items in gen_groups.items():
        items.sort(key=lambda x: -x[1])
        total_amt = sum(a for _, a in items)
        n = len(items)
        self_app = sum(1 for e, _ in items if e.pid and e.pid == e.aid)
        if is_exp_reclass:
            score = min(0.92, 0.72 + 0.05 * min(n, 3) + (0.08 if self_app else 0.0))
            sus = {pid: f"reclassification of expenses ({cr_lbl}) to fixed assets ({n} items)"} if pid != "UNKNOWN" else {}
            note = f"General reclass from expense ({cr_lbl}) to {cap_acct}; {n} entries (self-approved {self_app}/{n})"
        else:
            score = 0.40
            sus = {pid: f"manual capitalization in {cap_acct}"} if pid != "UNKNOWN" else {}
            note = f"manual General entry in {cap_acct}; {n} entries; check board resolution"

        out.append(
            finding(
                "cost_capitalization_v2",
                f"General -> {cap_acct} | {C.name(pid) or pid}",
                score,
                total_amt,
                [e.id for e, _ in items],
                sus,
                {},
                note=note,
            )
        )

    for (sup, cat), items in ap_groups.items():
        items.sort(key=lambda x: -x[1])
        total_amt = sum(a for _, a in items)
        appr = Counter(e.aid for e, _ in items if e.aid)
        sus = {}
        if appr:
            top_a, cnt_a = appr.most_common(1)[0]
            sus[top_a] = f"approved capitalization of non-equipment invoices ({sup}, {cat})"
        out.append(
            finding(
                "cost_capitalization_v2",
                f"AP {sup} ({cat}) -> FIXED ASSET",
                min(0.85, 0.60 + 0.05 * len(items)),
                total_amt,
                [e.id for e, _ in items],
                sus,
                {},
                note=f"{len(items)} invoices from a '{cat}' supplier capitalized as fixed assets",
            )
        )
    return out


# ---------- 7. Round-tripped / company-funded sales (Scheme 12) ----------

def d_roundtrip_sales(E, C, tol=0.02, max_days=10, min_amt=1000.0, min_pairs=2):
    """Company Cash outflow matching Cash Receipts customer deposit within +-2% and 0-10 days >= 2x."""
    known_sups = set(C.supplier_by_name.keys())
    # Index outflows by date ordinal -> sorted list of (amount, eid, payee, entry)
    outflows_by_day = defaultdict(list)
    inflows = []
    # Track sales rep per customer from Sales entries (for suspect attribution)
    cust_reps = defaultdict(Counter)

    for e in E.values():
        if _is_void_or_fix(e):
            continue
        if e.source == "Sales" and " inv " in e.memo:
            cust = e.memo.split(" inv ")[0].strip()
            rep = e.memo.split()[-1].strip()
            rs = C.by_empno.get(rep)
            if rs:
                cust_reps[cust][rs["Person ID"]] += 1
            continue

        if e.source == "Cash Receipts":
            if "refund" in e.memo.lower():
                continue
            cash_in = e.dr("CASH")
            if cash_in < min_amt or e.cr("AR") <= 0:
                continue
            dm = _DEPOSIT_PREFIX.match(e.memo.strip())
            cust = dm.group(1).strip() if dm else e.memo.strip()[:50]
            inflows.append((e.date.toordinal(), cash_in, cust, e))
        elif e.source in ("General", "Treasury", "Property", "Cash Disbursements"):
            cash_out = e.cr("CASH")
            if cash_out < min_amt:
                continue
            if e.source == "Cash Disbursements":
                k = ap_key(e)
                payee = k[0] if k else e.memo.strip()[:50]
            else:
                payee = _extract_wire_payee(e.memo, known_sups) or e.memo.strip()[:50]
            outflows_by_day[e.date.toordinal()].append((cash_out, e.id, payee, e))

    # Track total outflows per payee and inflows per customer to filter random collisions
    payee_out_cnt = Counter()
    cust_in_cnt = Counter()
    for _day, lst in outflows_by_day.items():
        for _amt, _eid, payee, _e in lst:
            payee_out_cnt[payee] += 1
    for _day, _amt, cust, _e in inflows:
        cust_in_cnt[cust] += 1

    # Estimate calendar span for random collision baseline
    all_days = [d for d, _, _, _ in inflows]
    span_days = float(max(30, (max(all_days) - min(all_days) + 1))) if all_days else 365.0

    # Sort each day's outflows by amount for O(log k) range search
    outflows_amts = {}
    for day, lst in outflows_by_day.items():
        lst.sort(key=lambda x: x[0])
        outflows_amts[day] = [x[0] for x in lst]

    pair_matches = defaultdict(list)
    for in_day, in_amt, cust, in_e in inflows:
        lo = in_amt * (1.0 - tol)
        hi = in_amt * (1.0 + tol)
        best_for_payee = {}
        for d in range(in_day - max_days, in_day + 1):
            lst = outflows_by_day.get(d)
            if not lst:
                continue
            amts = outflows_amts[d]
            idx_l = bisect.bisect_left(amts, lo)
            idx_r = bisect.bisect_right(amts, hi)
            for idx in range(idx_l, idx_r):
                out_amt, _eid, payee, out_e = lst[idx]
                rel_diff = abs(out_amt - in_amt) / in_amt
                lag = in_day - d
                prev = best_for_payee.get(payee)
                if prev is None or (rel_diff, lag) < (prev[0], prev[1]):
                    best_for_payee[payee] = (rel_diff, lag, out_amt, out_e)
        for payee, (rel_diff, lag, out_amt, out_e) in best_for_payee.items():
            pair_matches[(payee, cust)].append((rel_diff, lag, in_amt, out_e, in_e))

    out = []
    for (payee, cust), ms in pair_matches.items():
        # Deduplicate by distinct outflow entry so 1 outflow can't match 2 deposits to inflate count
        used_out = set()
        clean = []
        for item in sorted(ms, key=lambda x: (x[0], x[1])):
            if item[3].id not in used_out:
                used_out.add(item[3].id)
                clean.append(item)
        if len(clean) < min_pairs:
            continue

        exact_cnt = sum(1 for r, _, _, _, _ in clean if r <= 0.0005)
        avg_diff = sum(r for r, _, _, _, _ in clean) / len(clean)
        off_book = payee not in known_sups

        n_out = payee_out_cnt[payee]
        n_in = cust_in_cnt[cust]
        match_rate_out = len(clean) / float(max(n_out, 1))
        # Rough expected random matches in 11-day window for +-2% band and +-0.05% exact band
        exp_rand = n_out * n_in * ((max_days + 1.0) / span_days) * (2.0 * tol)
        lift = len(clean) / max(exp_rand, 0.01)
        exp_rand_exact = n_out * n_in * ((max_days + 1.0) / span_days) * (2.0 * 0.0005)
        exact_lift = exact_cnt / max(exp_rand_exact, 0.01)
        exact_rate_out = exact_cnt / float(max(n_out, 1))

        # Require observed matches to be well above random collision expectation (scale-invariant)
        if exact_cnt >= 2:
            if exact_lift < 5.0:
                continue
            if exact_rate_out < 0.20 and match_rate_out < 0.40 and exact_lift < 20.0:
                continue
        else:
            if match_rate_out < 0.50:
                continue
            if off_book:
                if lift < 1.2 or (len(clean) < 3 and lift < 5.0):
                    continue
            else:
                if len(clean) < 3 or lift < 10.0:
                    continue

        total_amt = sum(a for _, _, a, _, _ in clean)
        score = 0.50
        if exact_cnt >= 2 and exact_lift >= 10.0:
            score += 0.15
        elif exact_cnt >= 2:
            score += 0.08
        if match_rate_out >= 0.75:
            score += 0.12
        elif match_rate_out >= 0.40:
            score += 0.06
        if off_book:
            score += 0.10
        if len(clean) >= 4:
            score += 0.08
        elif len(clean) >= 3:
            score += 0.04
        score = min(0.95, score)

        sus = {}
        if cust_reps.get(cust):
            top_rep, rcnt = cust_reps[cust].most_common(1)[0]
            sus[top_rep] = f"account executive for customer {cust} ({rcnt} invoices)"
        out_preps = Counter(oe.pid for _, _, _, oe, _ in clean if oe.pid)
        if out_preps:
            tp, _ = out_preps.most_common(1)[0]
            sus.setdefault(tp, f"prepared outgoing payments to {payee}")

        ents = []
        for _, _, _, oe, ie in sorted(clean, key=lambda x: -x[2])[:4]:
            ents.append(oe.id)
            ents.append(ie.id)

        out.append(
            finding(
                "roundtrip_sales",
                f"{payee} -> {cust}",
                score,
                total_amt,
                ents,
                sus,
                {},
                note=(
                    f"{len(clean)}/{n_out} outflows matched inflows within 0-{max_days} days "
                    f"(exact: {exact_cnt}, exact_lift={exact_lift:.1f}, avg. deviation {avg_diff:.2%}, lift={lift:.1f}, off-book={off_book})"
                ),
            )
        )
    return out


# ---------- 8. Fast-pay sparse vendor / intermediary-owned supplier (scheme 1) ----------

_FIN_AP_DEPT_WORDS = ("finance", "accounting", "treasury", "accounts payable")
_FIN_AP_TITLE_WORDS = (
    "accounts payable", "ap clerk", "ap specialist", "finance manager",
    "controller", "cfo", "chief financial", "treasurer", "accountant", "bookkeeper",
)


def _is_finance_or_ap_person(pid, C):
    st = C.by_pid.get(pid) or {}
    dept = (st.get("Department") or "").strip().lower()
    title = (st.get("Title") or "").strip().lower()
    if any(w in dept for w in _FIN_AP_DEPT_WORDS):
        return True
    if any(w in title for w in _FIN_AP_TITLE_WORDS):
        return True
    return False


def d_adv2_fast_pay_sparse_vendor(E, C, min_inv=3, max_inv=8, min_total=30000.0, max_med_lag=5):
    """Sparse high-value newly active vendor paid unusually fast with single non-Finance approver.

    Targets Scheme 1 (employee-owned / multi-hop intermediary-owned supplier) where all
    invoices are fast-paid (median <= 5 days vs normal 15-35 day terms), which standard
    d_early_payment misses because it requires supplier median lag >= 25 days.
    Emits detector='early_payment' (Scheme 1) with AP entries first so audit.py next_request
    fetches registry_extract + payee_setup + account_holder + personnel_file.
    """
    inv, pay, fix = ap_index(E)
    opening_sups = set()
    for e in E.values():
        if e.memo.lower().startswith("opening"):
            k = ap_key(e)
            if k:
                opening_sups.add(k[0])

    by_sup = defaultdict(list)
    inv_cnt = Counter()
    all_lags = []
    for (s, inv_no), es in inv.items():
        if fix.get((s, inv_no)):
            continue
        inv_cnt[s] += len(es)
        p = pay.get((s, inv_no))
        if not p:
            continue
        e_ap = min(es, key=lambda x: x.date)
        e_cd = min(p, key=lambda x: x.date)
        lag = (e_cd.date - e_ap.date).days
        amt = e_ap.cr("AP")
        if amt > 0 and lag >= 0:
            by_sup[s].append((lag, amt, e_ap, e_cd))
            all_lags.append(lag)

    if not all_lags:
        return []
    comp_med = statistics.median(all_lags)
    if comp_med < 10:
        return []

    out = []
    for s, items in by_sup.items():
        if s in opening_sups or _is_disclosed_supplier(s, C):
            continue
        n_inv = inv_cnt[s]
        if n_inv < min_inv or n_inv > max_inv or len(items) < min_inv:
            continue
        total_amt = sum(a for _, a, _, _ in items)
        if total_amt < min_total:
            continue

        lags = [lag for lag, _, _, _ in items]
        med_lag = statistics.median(lags)
        fast_share = sum(1 for lag in lags if lag <= max_med_lag) / float(len(lags))
        if med_lag > max_med_lag or fast_share < 0.75:
            continue

        apprs = Counter(e_ap.aid for _, _, e_ap, _ in items if e_ap.aid)
        if not apprs:
            continue
        top_a, cnt_a = apprs.most_common(1)[0]
        appr_share = cnt_a / float(len(items))
        if appr_share < 0.75 or _is_finance_or_ap_person(top_a, C):
            continue

        items_sorted = sorted(items, key=lambda x: -x[1])
        ents = []
        for _lag, _amt, e_ap, e_cd in items_sorted:
            ents.append(e_ap.id)
            ents.append(e_cd.id)

        sus = {
            top_a: (
                f"approved {cnt_a}/{len(items)} invoices of a sparse supplier paid early "
                f"(median {med_lag:.0f} days vs {comp_med:.0f} days)"
            )
        }
        traps = {}
        preps = Counter(e_ap.pid for _, _, e_ap, _ in items if e_ap.pid and e_ap.pid != top_a)
        for p, _ in preps.most_common(1):
            traps[p] = "AP specialist: enters invoices as part of the job"
        pay_apprs = Counter(e_cd.aid for _, _, _, e_cd in items if e_cd.aid and e_cd.aid != top_a)
        for p, _ in pay_apprs.most_common(1):
            traps.setdefault(p, "treasury/finance: releases the payment run")

        score = 0.78
        if med_lag <= 3:
            score += 0.05
        if appr_share >= 0.99:
            score += 0.05
        score = min(0.88, score)

        sid = C.supplier_by_name.get(s, {}).get("Supplier ID", "")
        case_lbl = f"{s} ({sid}) | fast-pay sparse vendor" if sid else f"{s} | fast-pay sparse vendor"
        out.append(
            finding(
                "early_payment",
                case_lbl,
                score,
                total_amt,
                ents,
                sus,
                traps,
                note=(
                    f"sparse supplier ({n_inv} invoices, {total_amt:,.2f}), fast payment: "
                    f"median {med_lag:.0f} days vs company baseline {comp_med:.0f} days ({fast_share:.0%} <= {max_med_lag} days); "
                    f"one non-finance approver {C.name(top_a) or top_a} ({cnt_a}/{len(items)})"
                ),
            )
        )
    return out


# ---------- 9. Temporary duplicate Cash Disbursement redirect (scheme 2) ----------

def d_adv3_temp_duplicate_redirect(E, C, max_gap_days=5, min_dup_invs=2, min_amt=100.0):
    """Multiple distinct AP invoices each paid twice via Cash Disbursements within <= 5 days.

    Targets Scheme 2 (bank account switch-and-revert) where a single AP invoice receives two
    Cash Disbursements (regular + hijacked leg by a different preparer) and later payments
    may revert to single disbursements. Standard d_duplicate_payments misses this because it
    only checks duplicate AP invoice entries.
    Emits detector='duplicate_payment_supplier' (Scheme 2) with anomalous duplicate CD legs
    placed last so audit.py next_request (which picks pays[-1]) requests the hijacked leg.
    """
    inv, pay, fix = ap_index(E)
    ref = refunds(E)

    dup_invs = defaultdict(list)
    single_invs = defaultdict(list)
    for (s, inv_no), cds in pay.items():
        if fix.get((s, inv_no)) or (s, inv_no) in ref:
            continue
        cds_sorted = sorted(cds, key=lambda x: (x.date, x.id))
        if len(cds_sorted) == 1:
            e0 = cds_sorted[0]
            if e0.cr("CASH") >= min_amt:
                single_invs[s].append((e0.date, e0.pid))
            continue

        # Find closest duplicate-amount pair within max_gap_days
        best_pair = None
        for i in range(len(cds_sorted)):
            e1 = cds_sorted[i]
            a1 = e1.cr("CASH")
            if a1 < min_amt:
                continue
            for j in range(i + 1, len(cds_sorted)):
                e2 = cds_sorted[j]
                gap = (e2.date - e1.date).days
                if gap > max_gap_days:
                    break
                a2 = e2.cr("CASH")
                if abs(a1 - a2) <= max(1.0, 0.01 * max(a1, a2)):
                    best_pair = (inv_no, a2, e1, e2, gap)
                    break
            if best_pair is not None:
                break

        if best_pair is not None:
            inv_es = inv.get((s, inv_no)) or []
            e_ap = min(inv_es, key=lambda x: x.date) if inv_es else None
            dup_invs[s].append((best_pair[0], best_pair[1], e_ap, best_pair[2], best_pair[3], best_pair[4]))

    out = []
    for s, pairs in dup_invs.items():
        if len(pairs) < min_dup_invs:
            continue

        # Identify regular AP preparer for this supplier
        reg_counts = Counter(p for _dt, p in single_invs[s] if p)
        if not reg_counts:
            reg_counts = Counter(e1.pid for _, _, _, e1, _, _ in pairs if e1.pid)
        reg_prep = reg_counts.most_common(1)[0][0] if reg_counts else ""

        norm_anom = []
        for inv_no, amt, e_ap, e1, e2, gap in pairs:
            if e1.pid != e2.pid and reg_prep:
                if e1.pid == reg_prep:
                    nl, al = e1, e2
                elif e2.pid == reg_prep:
                    nl, al = e2, e1
                else:
                    nl, al = e1, e2
            else:
                nl, al = e1, e2
            norm_anom.append((inv_no, amt, e_ap, nl, al, gap))

        diff_prep_cnt = sum(1 for _, _, _, nl, al, _ in norm_anom if al.pid and al.pid != nl.pid)
        last_dup_dt = max(max(nl.date, al.date) for _, _, _, nl, al, _ in norm_anom)
        reverted = any(dt > last_dup_dt for dt, _ in single_invs[s])

        # Order entries so AP + normal CD come first, anomalous duplicate CD legs come LAST
        # (audit.py next_request for scheme 2 picks pays[-1]).
        norm_anom.sort(key=lambda x: (-x[1], x[4].date))
        ents = []
        for _, _, e_ap, nl, _al, _ in norm_anom:
            if e_ap and e_ap.id not in ents:
                ents.append(e_ap.id)
            if nl.id not in ents:
                ents.append(nl.id)
        for _, _, _e_ap, _nl, al, _ in norm_anom:
            if al.id not in ents:
                ents.append(al.id)

        sus = {}
        if diff_prep_cnt >= 1:
            anom_preps = Counter(al.pid for _, _, _, nl, al, _ in norm_anom if al.pid and al.pid != nl.pid)
            top_p, cnt_p = anom_preps.most_common(1)[0]
            sus[top_p] = f"prepared the duplicate payment on {cnt_p}/{len(norm_anom)} invoices (outside the regular AP run)"

        traps = {}
        norm_preps = Counter(nl.pid for _, _, _, nl, _, _ in norm_anom if nl.pid and nl.pid not in sus)
        for p, _ in norm_preps.most_common(1):
            traps[p] = "AP specialist: regular payment as part of the job"
        pay_apprs = Counter(al.aid for _, _, _, _, al, _ in norm_anom if al.aid and al.aid not in sus)
        for p, _ in pay_apprs.most_common(1):
            traps.setdefault(p, "approved the payment run as part of the job")

        dup_amt = sum(amt for _, amt, _, _, _, _ in norm_anom)
        score = 0.82
        if diff_prep_cnt >= 2:
            score += 0.05
        if reverted:
            score += 0.05
        score = min(0.92, score)

        out.append(
            finding(
                "duplicate_payment_supplier",
                f"{s} | duplicate CD redirect",
                score,
                dup_amt,
                ents,
                sus,
                traps,
                note=(
                    f"{len(norm_anom)} invoices paid twice in Cash Disbursements within <= {max_gap_days} days "
                    f"without void/refund (different preparer: {diff_prep_cnt}/{len(norm_anom)}, "
                    f"back to single payments afterwards: {'yes' if reverted else 'no'})"
                ),
            )
        )
    return out


# ---------- 10. Inflated Expense Claims v2 (scheme 3) ----------

_EC_V2_RE = re.compile(r"(EC-\d+)\s+employee\s+(\d+)", re.IGNORECASE)
_POL_SECOND_APPR_RE = re.compile(
    r"Second approval from[\s\S]{0,60}?(?:USD|\$|EUR|GBP)\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
    re.IGNORECASE,
)


def _detect_expense_second_threshold(C):
    """Read second-approval threshold from POL-EXP if present (default 500.0)."""
    second_appr = 500.0
    if not C or not getattr(C, "dir", None):
        return second_appr
    for rel in ("policy/POL-EXP.md", "policy/POL-EXP.html"):
        p = os.path.join(C.dir, rel)
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                m1 = _POL_SECOND_APPR_RE.search(txt)
                if m1:
                    return float(m1.group(1).replace(",", ""))
            except OSError:
                pass
    return second_appr


def _is_round_policy_allowance(amount, min_allowance=50.0):
    """True for whole-dollar amounts >= $50 (.00 cents) typical of receipt-free per-diems."""
    return amount >= min_allowance and abs(amount - round(amount)) < 0.001


def _expense_debit_lines(e):
    return sum(1 for l in e.lines if l[1] > 0)


def _select_s3_probe_txs(claims, threshold=500.0, max_txs=3):
    """Pick optimal PBC probe transactions: multi-line (<threshold, non-round) under tier-1 approver."""
    non_round = [
        e for e in claims
        if e.cr("CASH") > 0 and not _is_round_policy_allowance(e.cr("CASH"))
    ]
    sub_t = [e for e in non_round if e.cr("CASH") < threshold]
    pool = sub_t if sub_t else (non_round if non_round else list(claims))
    if not pool:
        return []

    aid_counts = Counter(e.aid for e in sub_t if e.aid)
    dom_tier1_aid = aid_counts.most_common(1)[0][0] if aid_counts else ""

    def _rank_key(e):
        amt = e.cr("CASH")
        n_dr = _expense_debit_lines(e)
        is_tier1 = 1 if (dom_tier1_aid and e.aid == dom_tier1_aid) else 0
        ml_bucket = 2 if n_dr >= 3 else (1 if n_dr == 2 else 0)
        band_bucket = 2 if (0.85 * threshold <= amt < threshold) else (
            1 if (0.60 * threshold <= amt < threshold) else 0
        )
        return (is_tier1, ml_bucket, band_bucket, n_dr, amt, e.id)

    ranked = sorted(pool, key=_rank_key, reverse=True)
    chosen = []
    seen_months = set()
    for e in ranked:
        if len(chosen) >= max_txs:
            break
        ym = (e.date.year, e.date.month) if e.date else None
        if len(chosen) == 0 or ym not in seen_months:
            chosen.append(e)
            if ym is not None:
                seen_months.add(ym)
    if len(chosen) < max_txs:
        for e in ranked:
            if e not in chosen:
                chosen.append(e)
                if len(chosen) >= max_txs:
                    break
    return chosen[:max_txs]


def d_expense_claims_v2(E, C, min_score=0.45):
    """Non-round sub-threshold bunching + multi-line density detector for Scheme 3.

    Excludes whole-dollar policy allowances (>= $50, .00 cents) so receipt-free per-diem
    decoys do not outrank inflated multi-line claims. Emits detector='expense_claims'
    (Scheme 3) with the best multi-line <threshold claim first so audit.py next_request
    fetches it directly. O(N), zero hardcoded names/PIDs/dates.
    """
    T = _detect_expense_second_threshold(C)
    tight_lo = 0.94 * T
    broad_lo = 0.90 * T
    above_hi = 1.10 * T

    by_emp = defaultdict(list)
    for e in E.values():
        if e.source != "Expense Claims":
            continue
        m = _EC_V2_RE.search(e.memo)
        if not m:
            continue
        ml = e.memo.lower()
        if "repayment" in ml or "overclaim" in ml:
            continue
        by_emp[m.group(2)].append(e)

    out = []
    for emp, claims in by_emp.items():
        staff = C.by_empno.get(emp, {})
        pid = staff.get("Person ID", emp)
        name = staff.get("Name", emp)

        round_cnt = 0
        nr_claims = []
        for e in claims:
            if _is_round_policy_allowance(e.cr("CASH")):
                round_cnt += 1
            else:
                nr_claims.append(e)

        n_tight = sum(1 for e in nr_claims if tight_lo <= e.cr("CASH") < T)
        n_broad = sum(1 for e in nr_claims if broad_lo <= e.cr("CASH") < T)
        n_above_band = sum(1 for e in nr_claims if T <= e.cr("CASH") < above_hi)

        sub_t = [e for e in nr_claims if e.cr("CASH") < T]
        n_ml2_uT = sum(1 for e in sub_t if _expense_debit_lines(e) >= 2)
        n_ml3_uT = sum(1 for e in sub_t if _expense_debit_lines(e) >= 3)
        vol_uT = round(sum(e.cr("CASH") for e in sub_t), 2)

        cliff_ratio = n_broad / float(n_above_band + 1)

        s_tight = min(1.0, n_tight / 15.0)
        s_cliff = min(1.0, math.log1p(cliff_ratio) / math.log1p(15.0))
        s_ml = min(1.0, (0.6 * n_ml3_uT + 0.4 * n_ml2_uT) / 25.0)
        s_vol = min(1.0, vol_uT / (35.0 * T))

        raw_score = 0.38 * s_tight + 0.22 * s_cliff + 0.20 * s_ml + 0.20 * s_vol
        if n_broad == 0:
            score = min(0.18, 0.35 * raw_score)
        elif n_broad < 3 and n_tight < 2:
            score = min(0.35, 0.65 * raw_score)
        else:
            score = min(0.98, raw_score)

        if score < min_score:
            continue

        probe_txs = _select_s3_probe_txs(claims, threshold=T, max_txs=3)
        if not probe_txs:
            continue

        aid_cnt = Counter(e.aid for e in sub_t if e.aid)
        dom_aid = aid_cnt.most_common(1)[0][0] if aid_cnt else ""
        traps = {}
        if dom_aid:
            traps[dom_aid] = "tier-1 approver: claims stayed below second-approval threshold"

        note = (
            f"v2 non-round [{tight_lo:.0f},{T:.0f})={n_tight}, [{broad_lo:.0f},{T:.0f})={n_broad} "
            f"vs [{T:.0f},{above_hi:.0f})={n_above_band} (cliff={cliff_ratio:.2f}x); "
            f"ml3<T={n_ml3_uT}, ml2<T={n_ml2_uT}, vol<T=${vol_uT:,.2f}; "
            f"excluded {round_cnt} round allowances"
        )
        out.append(
            finding(
                "expense_claims",
                f"{name} ({emp})",
                score,
                vol_uT,
                [e.id for e in probe_txs],
                {pid: "claimant: non-round sub-threshold bunching & multi-line density"},
                traps,
                note=note,
            )
        )
    return out


# ---------- 11. Off-AP Wires / Ghost Payees v2 (scheme 4) ----------

_GOV_TAX_V2_RE = re.compile(
    r"\b(?:department of revenue|tax deposit|revenue service|internal revenue|treasury|"
    r"hmrc|customs|municipal|city of |state of |county of |social security|pension|"
    r"sales tax|property tax|payroll withholdings)\b",
    re.IGNORECASE,
)
_SERVICE_NAME_V2_RE = re.compile(
    r"\b(?:architects?|counsel|law|legal|advisors?|advisory|consulting|consultants?|"
    r"studio|agency|capital|ventures|brokers?|research|planning|recruitment|surveyors?|"
    r"translations?|accounting|audit)\b",
    re.IGNORECASE,
)
_LOGISTICS_GOODS_V2_RE = re.compile(
    r"\b(?:FREIGHT|LOGISTICS|SHIPPING|INVENTORY|COGS|RAW MATERIAL|MANUFACTURING)\b",
    re.IGNORECASE,
)


def _extract_wire_payee_and_reason_v2(memo):
    m = _WIRE_PREFIX.match(memo.strip())
    if not m:
        return None, ""
    rest = m.group(1).strip()
    for pat in _WIRE_REASON_PATS:
        rm = pat.search(rest)
        if rm:
            return rest[: rm.start()].strip(), rest[rm.start() :].strip()
    return rest, ""


def _select_s4_probe_txs(entries, C, max_txs=3):
    """Prefer unauthorized self-approved wires, then largest amount across distinct months."""
    if not entries:
        return []

    def _rank_key(e):
        is_od = 1 if (e.pid and e.pid == e.aid and not C.delegated(e.pid, e.date)) else 0
        return (is_od, e.cr("CASH"), e.id)

    ranked = sorted(entries, key=_rank_key, reverse=True)
    chosen = []
    seen_months = set()
    for e in ranked:
        if len(chosen) >= max_txs:
            break
        ym = (e.date.year, e.date.month) if e.date else None
        if len(chosen) == 0 or ym not in seen_months:
            chosen.append(e)
            if ym is not None:
                seen_months.add(ym)
    if len(chosen) < max_txs:
        for e in ranked:
            if e not in chosen:
                chosen.append(e)
                if len(chosen) >= max_txs:
                    break
    return chosen[:max_txs]


def d_off_ap_wires_v2(E, C, min_score=0.45):
    """Sole-preparer concentration + zero-limit + GL mismatch + unauthorized self-approval for Scheme 4.

    Catches off-AP ghost payees initiated by junior/AP clerks (who bypass self-approval by routing
    to a routine manager) as well as unauthorized self-approved wires. Emits detector='offbook_payee'
    (Scheme 4) so audit.py maps it cleanly and deduplicates against legacy d_offbook_payees.
    O(N), zero hardcoded names/PIDs/dates.
    """
    by_payee = defaultdict(list)
    for e in E.values():
        if e.source not in ("General", "Bank", "Property", "Treasury"):
            continue
        if _is_void_or_fix(e):
            continue
        if e.cr("CASH") <= 0:
            continue
        payee, reason = _extract_wire_payee_and_reason_v2(e.memo)
        if not payee:
            continue
        if payee in C.supplier_by_name or payee in C.customer_by_name:
            continue
        by_payee[payee].append((e, reason))

    # Pass 1: preparer sharing baseline across multi-wire off-AP payees
    prep_sole_cnt = Counter()
    prep_shared_cnt = Counter()
    for _payee, items in by_payee.items():
        if len(items) < 2:
            continue
        pids = {e.pid for e, _ in items if e.pid}
        for p in pids:
            if len(pids) == 1:
                prep_sole_cnt[p] += 1
            else:
                prep_shared_cnt[p] += 1

    staff_names = set(C.by_name.keys())
    out = []
    for payee, items in by_payee.items():
        if _is_disclosed_supplier(payee, C):
            continue
        es = [e for e, _ in items]
        reasons = Counter(r for _, r in items)
        top_reason = reasons.most_common(1)[0][0] if reasons else ""
        if _GOV_TAX_V2_RE.search(payee) or _GOV_TAX_V2_RE.search(top_reason):
            continue

        n = len(es)
        amts = [e.cr("CASH") for e in es]
        tot_amt = round(sum(amts), 2)
        uniq_amts = len({round(a, 2) for a in amts})
        cv = (
            statistics.stdev(amts) / statistics.mean(amts)
            if n >= 2 and statistics.mean(amts) > 0
            else 0.0
        )

        pids = Counter(e.pid for e in es if e.pid)
        n_preparers = len(pids)
        sole_pid = next(iter(pids)) if n_preparers == 1 else ""

        n_od = sum(1 for e in es if e.pid and e.pid == e.aid and not C.delegated(e.pid, e.date))
        od_ratio = n_od / float(n) if n else 0.0

        dr_accts = Counter(l[0] for e in es for l in e.lines if l[1] > 0)
        top_acct = dr_accts.most_common(1)[0][0] if dr_accts else ""

        is_staff = payee in staff_names
        is_fixed_contract = (n >= 4 and uniq_amts <= max(2, n // 4))

        peer_share_rate = 0.0
        sole_surprise = 0.0
        junior_sole = False
        if sole_pid:
            sh = prep_shared_cnt[sole_pid]
            so = prep_sole_cnt[sole_pid]
            if sh + so > 0:
                peer_share_rate = sh / float(sh + so)
            if n >= 3 and sh >= 2 and peer_share_rate >= 0.5:
                sole_surprise = min(1.0, (n - 1) / 6.0) * peer_share_rate
            if n >= 3 and C.limit(sole_pid) == 0.0:
                junior_sole = True

        acct_mismatch = bool(
            _SERVICE_NAME_V2_RE.search(payee) and _LOGISTICS_GOODS_V2_RE.search(top_acct)
        )

        score = 0.0
        flags = []
        if is_staff:
            surname_match = any(
                e.preparer and e.preparer.split()[-1] == payee.split()[-1]
                and e.pid != C.by_name[payee][0]["Person ID"]
                for e in es
            )
            score = 0.40 if surname_match else (0.35 if n_od > 0 else 0.12)
            flags.append("staff_payee")
        elif n == 1:
            score = 0.55 if n_od > 0 else 0.05
            flags.append("single_wire")
        elif is_fixed_contract:
            score = 0.06
            flags.append("fixed_recurring_contract")
        else:
            if n_od > 0:
                score += 0.45 * od_ratio
                if n_od >= 3:
                    score += 0.10
                flags.append(f"self_approved_outside_deleg({n_od}/{n})")
            if sole_surprise > 0:
                score += 0.55 * sole_surprise
                flags.append(f"sole_prep_surprise(rate={peer_share_rate:.2f},n={n})")
            if junior_sole:
                score += 0.18
                flags.append("zero_limit_sole_prep")
            if acct_mismatch:
                score += 0.12
                flags.append("name_account_mismatch")
            if uniq_amts == n and cv >= 0.30:
                score += 0.08 * min(1.0, cv)
                flags.append(f"variable_amounts(cv={cv:.2f})")
            if tot_amt >= 1000.0:
                score += min(0.06, 0.015 * math.log10(tot_amt / 1000.0 + 1.0))
            score = min(0.98, score)

        if score < min_score:
            continue

        probe_txs = _select_s4_probe_txs(es, C, max_txs=3)
        if not probe_txs:
            continue

        sus = {}
        if sole_pid:
            sus[sole_pid] = "sole preparer of anomalous off-AP wire payee"
        traps = {}
        for e in es:
            if e.aid and e.aid != e.pid and e.aid not in sus:
                traps.setdefault(e.aid, "routine approver by title")

        note = (
            f"v2 n={n} wires (${tot_amt:,.2f}), sole_prep={C.name(sole_pid) if sole_pid else '-'} "
            f"({sole_pid or '-'}), od={n_od}/{n}, peer_share={peer_share_rate:.0%}, "
            f"acct={top_acct}, flags={','.join(flags)}"
        )
        out.append(
            finding(
                "offbook_payee",
                payee,
                score,
                tot_amt,
                [e.id for e in probe_txs],
                sus,
                traps,
                note=note,
            )
        )
    return out


ALL_EXTRA = [
    d_ap_to_wire_shift,
    d_split_purchases_v2,
    d_price_drift_v2,
    d_stock_disappear,
    d_phantom_stock_count,
    d_cost_capitalization_v2,
    d_roundtrip_sales,
    d_adv2_fast_pay_sparse_vendor,
    d_adv3_temp_duplicate_redirect,
    d_expense_claims_v2,
    d_off_ap_wires_v2,
]
