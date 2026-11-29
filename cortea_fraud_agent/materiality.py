#!/usr/bin/env python3
"""
Deterministic Covenant & ISA 320 Materiality What-If Engine.

Zero-AI, Python 3.9 stdlib-only product module reusable across Practice and Final
datasets and directly consumable by the working-papers UI.

Capabilities:
1. Parses Trial Balance (records/trial_balance/YYYY.csv) into exact financial totals
   (Revenue, COGS, Depreciation, Interest Expense, EBIT, EBITDA, Net Income / EBT,
   Total Assets, Liabilities, Equity, Total Debt, Cash) with accounting identity check.
2. Parses Loan Agreements (records/loan_agreement/*.md) and Covenant Compliance
   Certificates (records/covenant_certificate/*.md) for exact covenant formulas,
   required limits, quarterly reported history, and TB-vs-certificate reconciliation.
3. Computes ISA 320 materiality benchmarks (5% Pre-tax Income, 1% Revenue, 0.5% Revenue,
   1% Total Assets, 5% EBITDA), Overall Materiality (OM), Performance Materiality (75% OM),
   and Clearly Trivial Threshold (5% OM).
4. Evaluates each finding, consolidated scheme, and combined portfolio:
   - Income Statement, Balance Sheet, and Cash dollar impacts
   - ISA 320 severity tier (Critical / Material / Significant / Below Trivial)
   - Counterfactual What-If recalculation of EBITDA, Net Income, Leverage, and Interest
     Cover (Before vs After removing the scheme) on both Trial Balance and
     Certificate-Reported bases, including covenant breach / tightening flags and
     EBITDA headroom to breach.
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _round2(val: float) -> float:
    r = round(float(val), 2)
    return 0.0 if r == 0.0 else r


def _round4(val: float) -> float:
    r = round(float(val), 4)
    return 0.0 if r == 0.0 else r


def _safe_float(text: str, default: float = 0.0) -> float:
    if text is None:
        return default
    cleaned = re.sub(r"[^0-9.\-]", "", str(text))
    if not cleaned or cleaned in ("-", ".", "-."):
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _parse_entries_field(val: Any) -> List[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        return [tok.strip() for tok in re.split(r"[\s,;]+", val) if tok.strip()]
    return []


# ---------------------------------------------------------------------------
# 1. Trial Balance Parser
# ---------------------------------------------------------------------------

def _classify_account(account_name: str) -> str:
    """Classify a trial balance account into a standard financial category."""
    upper = account_name.upper()

    # Revenue
    if any(k in upper for k in ("REVENUE", "SALES ")) and "TAX" not in upper:
        return "revenue"
    if "INTEREST INCOME" in upper or (upper.startswith("INTEREST ") and "EXPENSE" not in upper and "ACCRUED" not in upper):
        return "interest_income"

    # Expenses
    if "COGS" in upper or "COST OF GOODS" in upper or "COST OF SALES" in upper:
        return "cogs"
    if "DEPR EXPENSE" in upper or "DEPRECIATION EXPENSE" in upper or "AMORTIZATION EXPENSE" in upper:
        return "depreciation"
    if "INTEREST EXPENSE" in upper:
        return "interest_expense"
    if any(k in upper for k in (
        "BANK FEES", "FREIGHT", "INSURANCE", "INVENTORY ADJ", "MARKETING",
        "MEALS", "OFFICE", "PAYROLL TAX", "PROF FEES", "PROPERTY TAX",
        "RENT ", "REPAIRS", "TRAVEL", "UTILITIES", "WAGES", "SALARIES",
        "EXPENSE", "BAD DEBT", "LOSS", "PENALT",
    )) and "ACCRUED" not in upper and "PAYABLE" not in upper:
        return "opex"

    # Assets (incl. contra-asset accumulated depreciation)
    if "ACCUM DEPR" in upper or "ACCUMULATED DEPRECIATION" in upper:
        return "accum_depr"
    if upper.startswith("CASH ") or "BANK ACCOUNT" in upper:
        return "cash"
    if upper.startswith("AR ") or "ACCOUNTS RECEIVABLE" in upper:
        return "ar"
    if upper.startswith("INVENTORY ") and "ADJ" not in upper:
        return "inventory"
    if any(k in upper for k in ("FIXED ASSET", "BUILDINGS", "LAND ", "EQUIPMENT", "PROPERTY", "PREPAID")):
        return "fixed_other_asset"

    # Liabilities
    if upper.startswith("LOAN ") or "TERM LOAN" in upper or "REVOLVING CREDIT" in upper or "DEBT" in upper or "BORROWING" in upper:
        return "debt"
    if any(k in upper for k in ("AP ", "ACCOUNTS PAYABLE", "ACCRUED", "PAYABLE", "DEFERRED REV", "UNEARNED")):
        return "other_liability"

    # Equity
    if any(k in upper for k in ("CAPITAL", "RETAINED EARNINGS", "SHARE ", "EQUITY", "RESERVE", "TREASURY")):
        return "equity"

    return "other"


def find_trial_balance_file(data_dir: Path) -> Optional[Path]:
    tb_dir = data_dir / "records" / "trial_balance"
    if not tb_dir.is_dir():
        return None
    annual = sorted(
        [p for p in tb_dir.glob("*.csv") if re.match(r"^\d{4}\.csv$", p.name)]
    )
    if annual:
        return annual[-1]
    all_csv = sorted(tb_dir.glob("*.csv"))
    return all_csv[-1] if all_csv else None


def parse_trial_balance(tb_path: Path) -> Dict[str, Any]:
    """Parse trial balance CSV (debit balances positive, credit balances negative)."""
    metadata: Dict[str, str] = {}
    accounts: List[Dict[str, Any]] = []
    totals: Dict[str, float] = {}

    with tb_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        in_table = False
        for row in reader:
            if not row or all(not c.strip() for c in row):
                continue
            first = row[0].strip()
            if first == "Account" and len(row) >= 5:
                in_table = True
                continue
            if not in_table:
                if len(row) >= 2:
                    metadata[first] = row[1].strip()
                continue
            if first.startswith("Total ") or first.startswith("Net of "):
                if len(row) >= 2:
                    totals[first] = _safe_float(row[1])
                continue
            if len(row) >= 5:
                acct_name = first
                opening = _safe_float(row[1])
                debits = _safe_float(row[2])
                credits = _safe_float(row[3])
                closing = _safe_float(row[4])
                cat = _classify_account(acct_name)
                accounts.append({
                    "account": acct_name,
                    "category": cat,
                    "opening": _round2(opening),
                    "debits": _round2(debits),
                    "credits": _round2(credits),
                    "closing": _round2(closing),
                })

    cat_sum: Dict[str, float] = defaultdict(float)
    for a in accounts:
        cat_sum[a["category"]] += a["closing"]

    # Credit-normal accounts are negative in the TB -> negate to express as positive magnitudes
    revenue = -cat_sum["revenue"]
    interest_income = -cat_sum["interest_income"]
    cogs = cat_sum["cogs"]
    depreciation = cat_sum["depreciation"]
    interest_expense = cat_sum["interest_expense"]
    opex_excl_da = cat_sum["opex"]

    total_operating_expenses = cogs + opex_excl_da + depreciation
    total_expenses = total_operating_expenses + interest_expense
    gross_profit = revenue - cogs
    ebitda = revenue - cogs - opex_excl_da
    ebitda_incl_other_income = ebitda + interest_income
    ebit = ebitda - depreciation
    net_income = revenue + interest_income - total_expenses

    cash = cat_sum["cash"]
    ar = cat_sum["ar"]
    inventory = cat_sum["inventory"]
    gross_fixed_and_other = cat_sum["fixed_other_asset"]
    accum_depr = cat_sum["accum_depr"]  # negative
    total_assets = cash + ar + inventory + gross_fixed_and_other + accum_depr

    total_debt = -cat_sum["debt"]
    other_liabilities = -cat_sum["other_liability"]
    total_liabilities = total_debt + other_liabilities
    opening_equity_plus_capital = -cat_sum["equity"]
    total_equity = opening_equity_plus_capital + net_income
    balance_diff = total_assets - (total_liabilities + total_equity)

    debt_accounts = [
        {"account": a["account"], "closing_balance": _round2(-a["closing"])}
        for a in accounts if a["category"] == "debt"
    ]

    return {
        "source_file": str(tb_path),
        "company": metadata.get("Source", "Unknown"),
        "period": metadata.get("Period", tb_path.stem),
        "basis": metadata.get("Basis", "debit balances positive"),
        "income_statement": {
            "revenue": _round2(revenue),
            "cogs": _round2(cogs),
            "gross_profit": _round2(gross_profit),
            "operating_expenses_excl_da": _round2(opex_excl_da),
            "depreciation": _round2(depreciation),
            "ebitda": _round2(ebitda),
            "ebitda_incl_other_income": _round2(ebitda_incl_other_income),
            "ebit": _round2(ebit),
            "interest_income": _round2(interest_income),
            "interest_expense": _round2(interest_expense),
            "total_expenses": _round2(total_expenses),
            "net_income_ebt": _round2(net_income),
        },
        "balance_sheet": {
            "cash_and_equivalents": _round2(cash),
            "accounts_receivable": _round2(ar),
            "inventory": _round2(inventory),
            "gross_fixed_and_other_assets": _round2(gross_fixed_and_other),
            "accumulated_depreciation": _round2(accum_depr),
            "total_assets": _round2(total_assets),
            "total_debt": _round2(total_debt),
            "net_debt": _round2(total_debt - cash),
            "other_liabilities": _round2(other_liabilities),
            "total_liabilities": _round2(total_liabilities),
            "total_equity": _round2(total_equity),
            "accounting_identity_diff": _round2(balance_diff),
            "accounting_identity_ok": abs(balance_diff) < 0.05,
        },
        "debt_facilities_ledger": debt_accounts,
        "account_count": len(accounts),
    }


# ---------------------------------------------------------------------------
# 2. Loan Agreements & Covenant Certificates Parser
# ---------------------------------------------------------------------------

def _extract_kv_from_md(text: str) -> Dict[str, str]:
    """Extract key/value pairs from Markdown tables (single-col or two-col) or aligned text."""
    kv: Dict[str, str] = {}
    lines = [ln.strip() for ln in text.splitlines()]
    i = 0
    while i < len(lines):
        ln = lines[i]
        # Pattern 1: | Key | on line i, Value | on line i+1 (from html->md converter)
        m_key = re.match(r"^\|\s*([^|]+?)\s*\|$", ln)
        if m_key and i + 1 < len(lines):
            nxt = lines[i + 1]
            if not nxt.startswith("|") and nxt.endswith("|"):
                kv[m_key.group(1).strip().lower()] = nxt[:-1].strip()
                i += 2
                continue
        # Pattern 2: | Key | Value |
        m_two = re.match(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$", ln)
        if m_two:
            k = m_two.group(1).strip().lower()
            v = m_two.group(2).strip()
            if k and v and not set(k) <= set("-: "):
                kv[k] = v
        # Pattern 3: Plain text "Key   Value" (PDF text dumps)
        m_plain = re.match(r"^([A-Za-z][A-Za-z0-9 /\-]{2,32}?)\s{2,}(.+?)\s*$", ln)
        if m_plain:
            k = m_plain.group(1).strip().lower()
            v = m_plain.group(2).strip()
            if k not in kv:
                kv[k] = v
        i += 1
    return kv


def parse_loan_agreements(data_dir: Path) -> List[Dict[str, Any]]:
    loan_dir = data_dir / "records" / "loan_agreement"
    if not loan_dir.is_dir():
        return []
    agreements: List[Dict[str, Any]] = []
    for md_path in sorted(loan_dir.glob("*.md")):
        text = md_path.read_text(encoding="utf-8", errors="replace")
        kv = _extract_kv_from_md(text)
        fac_match = re.search(r"Facility\s+([A-Z0-9\-]+)", text)
        fac_id = fac_match.group(1) if fac_match else md_path.stem

        lev_max = _safe_float(kv.get("leverage max", ""), default=0.0)
        ic_min = _safe_float(kv.get("interest cover min", ""), default=0.0)
        if lev_max == 0.0:
            m = re.search(r"Leverage\s+max[^\d]*([\d.]+)", text, re.IGNORECASE)
            if m:
                lev_max = float(m.group(1))
        if ic_min == 0.0:
            m = re.search(r"Interest\s+cover\s+min[^\d]*([\d.]+)", text, re.IGNORECASE)
            if m:
                ic_min = float(m.group(1))

        agreements.append({
            "facility_id": fac_id,
            "source_file": str(md_path),
            "facility_type": kv.get("facility type", ""),
            "signed_on": kv.get("signed on", ""),
            "facility_limit": _round2(_safe_float(kv.get("facility limit", "0"))),
            "interest_rate_pct": _round2(_safe_float(kv.get("interest rate", "0"))),
            "maturity": kv.get("maturity", ""),
            "opening_balance": _round2(_safe_float(kv.get("balance at 1 january", "0"))),
            "repayment": kv.get("repayment", ""),
            "covenants": {
                "leverage_max": _round2(lev_max) if lev_max > 0 else None,
                "interest_cover_min": _round2(ic_min) if ic_min > 0 else None,
                "reporting": kv.get("reporting", ""),
            },
        })
    return agreements


def parse_covenant_certificates(data_dir: Path) -> List[Dict[str, Any]]:
    cert_dir = data_dir / "records" / "covenant_certificate"
    if not cert_dir.is_dir():
        return []
    certs: List[Dict[str, Any]] = []
    for md_path in sorted(cert_dir.glob("*.md")):
        text = md_path.read_text(encoding="utf-8", errors="replace")
        kv = _extract_kv_from_md(text)

        facility = kv.get("facility", "")
        quarter = kv.get("quarter", "")
        if not facility or not quarter:
            m_name = re.match(r"^([A-Z]+-\d+)-(\d{4}-Q\d)$", md_path.stem)
            if m_name:
                facility = facility or m_name.group(1)
                quarter = quarter or m_name.group(2)

        date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
        cert_date = date_match.group(1) if date_match else ""

        lev_req: Optional[float] = None
        lev_rep: Optional[float] = None
        ic_req: Optional[float] = None
        ic_rep: Optional[float] = None

        # Table format: | Leverage | at most 3.5 | 2.57 |
        m_lev = re.search(r"\|\s*Leverage\s*\|\s*at\s+most\s+([\d.]+)\s*\|\s*([\d.]+)\s*\|", text, re.IGNORECASE)
        if m_lev:
            lev_req = float(m_lev.group(1))
            lev_rep = float(m_lev.group(2))
        m_ic = re.search(r"\|\s*Interest\s+cover\s*\|\s*at\s+least\s+([\d.]+)\s*\|\s*([\d.]+)\s*\|", text, re.IGNORECASE)
        if m_ic:
            ic_req = float(m_ic.group(1))
            ic_rep = float(m_ic.group(2))

        # PDF text fallback (like TL-01-2025-Q3.md where REPORTED column floats at top right)
        if lev_req is None:
            m_lr = re.search(r"Leverage\s+at\s+most\s+([\d.]+)", text, re.IGNORECASE)
            if m_lr:
                lev_req = float(m_lr.group(1))
        if ic_req is None:
            m_ir = re.search(r"Interest\s+cover\s+at\s+least\s+([\d.]+)", text, re.IGNORECASE)
            if m_ir:
                ic_req = float(m_ir.group(1))
        if lev_rep is None or ic_rep is None:
            m_rep_block = re.search(r"REPORTED[\s\S]{0,400}?(\d+\.\d{2})\s+(\d+\.\d{2})", text)
            if m_rep_block:
                lev_rep = lev_rep if lev_rep is not None else float(m_rep_block.group(1))
                ic_rep = ic_rep if ic_rep is not None else float(m_rep_block.group(2))

        certs.append({
            "facility_id": facility or md_path.stem,
            "quarter": quarter,
            "certificate_date": cert_date,
            "facility_type": kv.get("facility type", ""),
            "covenants_complied_reported": kv.get("covenants complied with", "").lower() == "yes",
            "certified_by": kv.get("certified by", ""),
            "leverage_required_max": lev_req,
            "leverage_reported": lev_rep,
            "interest_cover_required_min": ic_req,
            "interest_cover_reported": ic_rep,
            "source_file": str(md_path),
        })
    return certs


# ---------------------------------------------------------------------------
# 3. ISA 320 Materiality Engine
# ---------------------------------------------------------------------------

def compute_isa320(financials: Dict[str, Any]) -> Dict[str, Any]:
    inc = financials["income_statement"]
    bs = financials["balance_sheet"]

    revenue = inc["revenue"]
    ebt = inc["net_income_ebt"]
    ebitda = inc["ebitda"]
    total_assets = bs["total_assets"]

    benchmarks = {
        "pre_tax_income_5pct": {
            "label": "5.0% of Pre-tax Income (Net Income / EBT)",
            "base_metric": "net_income_ebt",
            "base_amount": _round2(ebt),
            "rate_pct": 5.0,
            "amount": _round2(max(0.0, ebt * 0.05)),
            "isa_note": "Primary ISA 320 benchmark for profit-oriented entities with stable positive earnings.",
        },
        "revenue_1pct": {
            "label": "1.0% of Total Revenue",
            "base_metric": "revenue",
            "base_amount": _round2(revenue),
            "rate_pct": 1.0,
            "amount": _round2(max(0.0, revenue * 0.01)),
            "isa_note": "Alternative revenue-based benchmark (upper end of 0.5%-1.0% range).",
        },
        "revenue_0_5pct": {
            "label": "0.5% of Total Revenue",
            "base_metric": "revenue",
            "base_amount": _round2(revenue),
            "rate_pct": 0.5,
            "amount": _round2(max(0.0, revenue * 0.005)),
            "isa_note": "Conservative revenue-based benchmark for low-margin manufacturing entities.",
        },
        "total_assets_1pct": {
            "label": "1.0% of Total Assets",
            "base_metric": "total_assets",
            "base_amount": _round2(total_assets),
            "rate_pct": 1.0,
            "amount": _round2(max(0.0, total_assets * 0.01)),
            "isa_note": "Asset-based benchmark for capital-intensive entities.",
        },
        "ebitda_5pct": {
            "label": "5.0% of EBITDA",
            "base_metric": "ebitda",
            "base_amount": _round2(ebitda),
            "rate_pct": 5.0,
            "amount": _round2(max(0.0, ebitda * 0.05)),
            "isa_note": "Debt-covenant-aligned earnings benchmark.",
        },
    }

    # Select primary benchmark per ISA 320: 5% of EBT if profitable & margin >= 1%, else 1% Revenue
    if ebt > 0 and (revenue <= 0 or (ebt / revenue) >= 0.01):
        selected_key = "pre_tax_income_5pct"
        rationale = (
            "Entity is profit-oriented with positive pre-tax income "
            "({:.2f}% EBT margin); ISA 320 primary benchmark is 5% of Pre-tax Income."
        ).format((ebt / revenue * 100.0) if revenue > 0 else 0.0)
    else:
        selected_key = "revenue_1pct"
        rationale = (
            "Pre-tax income is negative or below 1% of revenue; falling back to "
            "1.0% of Total Revenue per ISA 320."
        )

    om = benchmarks[selected_key]["amount"]
    pm = _round2(om * 0.75)
    ctt = _round2(om * 0.05)

    return {
        "standard": "ISA 320 / ISA 450",
        "selected_benchmark": selected_key,
        "selection_rationale": rationale,
        "overall_materiality": om,
        "performance_materiality": pm,
        "performance_materiality_pct_of_om": 75.0,
        "clearly_trivial_threshold": ctt,
        "clearly_trivial_pct_of_om": 5.0,
        "benchmarks": benchmarks,
        "tier_definitions": {
            "Critical": "Dollar impact >= Overall Materiality (${:,.2f}) OR triggers a loan covenant breach.".format(om),
            "Material": "Dollar impact >= Performance Materiality (${:,.2f}) and < Overall Materiality.".format(pm),
            "Significant": "Dollar impact >= Clearly Trivial Threshold (${:,.2f}) and < Performance Materiality.".format(ctt),
            "Below Trivial": "Dollar impact < Clearly Trivial Threshold (${:,.2f}).".format(ctt),
        },
    }


def classify_severity(amount: float, isa320: Dict[str, Any], causes_breach: bool = False) -> str:
    abs_amt = abs(amount)
    if causes_breach or abs_amt >= isa320["overall_materiality"]:
        return "Critical"
    if abs_amt >= isa320["performance_materiality"]:
        return "Material"
    if abs_amt >= isa320["clearly_trivial_threshold"]:
        return "Significant"
    return "Below Trivial"


# ---------------------------------------------------------------------------
# 4. Covenant What-If Counterfactual Calculator
# ---------------------------------------------------------------------------

def build_covenant_baseline(
    financials: Dict[str, Any],
    loans: List[Dict[str, Any]],
    certs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    inc = financials["income_statement"]
    bs = financials["balance_sheet"]

    ebitda = inc["ebitda"]
    ebit = inc["ebit"]
    interest_exp = inc["interest_expense"]
    total_debt = bs["total_debt"]

    # Determine tightest limits across facilities
    lev_limits = [l["covenants"]["leverage_max"] for l in loans if l["covenants"]["leverage_max"]]
    ic_limits = [l["covenants"]["interest_cover_min"] for l in loans if l["covenants"]["interest_cover_min"]]
    for c in certs:
        if c.get("leverage_required_max"):
            lev_limits.append(c["leverage_required_max"])
        if c.get("interest_cover_required_min"):
            ic_limits.append(c["interest_cover_required_min"])

    leverage_max = min(lev_limits) if lev_limits else 3.50
    interest_cover_min = max(ic_limits) if ic_limits else 4.00

    # Trial Balance derived ratios
    tb_leverage = (total_debt / ebitda) if ebitda > 0 else None
    tb_ic_ebitda = (ebitda / interest_exp) if interest_exp > 0 else None
    tb_ic_ebit = (ebit / interest_exp) if interest_exp > 0 else None

    min_ebitda_for_lev = (total_debt / leverage_max) if leverage_max > 0 else 0.0
    min_ebitda_for_ic = interest_cover_min * interest_exp
    tb_ebitda_headroom_lev = ebitda - min_ebitda_for_lev
    tb_ebitda_headroom_ic = ebitda - min_ebitda_for_ic

    # Latest quarter certificate reported ratios
    latest_certs_by_fac: Dict[str, Dict[str, Any]] = {}
    for c in sorted(certs, key=lambda x: (x.get("quarter", ""), x.get("certificate_date", ""))):
        latest_certs_by_fac[c["facility_id"]] = c

    latest_cert_list = list(latest_certs_by_fac.values())
    cert_lev_reported: Optional[float] = None
    cert_ic_reported: Optional[float] = None
    latest_quarter = ""
    if latest_cert_list:
        latest_quarter = max(c.get("quarter", "") for c in latest_cert_list)
        q_certs = [c for c in latest_cert_list if c.get("quarter", "") == latest_quarter]
        lev_vals = [c["leverage_reported"] for c in q_certs if c.get("leverage_reported") is not None]
        ic_vals = [c["interest_cover_reported"] for c in q_certs if c.get("interest_cover_reported") is not None]
        if lev_vals:
            cert_lev_reported = max(lev_vals)
        if ic_vals:
            cert_ic_reported = min(ic_vals)

    cert_lev_pct_drop_to_breach = (
        _round2((1.0 - (cert_lev_reported / leverage_max)) * 100.0)
        if (cert_lev_reported is not None and leverage_max > 0)
        else None
    )
    cert_ic_pct_drop_to_breach = (
        _round2((1.0 - (interest_cover_min / cert_ic_reported)) * 100.0)
        if (cert_ic_reported is not None and cert_ic_reported > 0)
        else None
    )

    discrepancy_note = None
    if tb_leverage is not None and cert_lev_reported is not None and abs(tb_leverage - cert_lev_reported) > 0.25:
        discrepancy_note = (
            "Trial Balance Leverage ({:.2f}x = ${:,.2f} Debt / ${:,.2f} EBITDA) and Interest Cover "
            "({:.2f}x EBITDA/Int) differ materially from CFO-certified {} ratios ({:.2f}x / {:.2f}x). "
            "Both bases are evaluated in all What-If counterfactuals."
        ).format(
            tb_leverage, total_debt, ebitda,
            tb_ic_ebitda if tb_ic_ebitda is not None else 0.0,
            latest_quarter, cert_lev_reported,
            cert_ic_reported if cert_ic_reported is not None else 0.0,
        )

    return {
        "effective_limits": {
            "leverage_max": _round2(leverage_max),
            "interest_cover_min": _round2(interest_cover_min),
            "leverage_formula": "Total Financial Debt / EBITDA <= {:.2f}x".format(leverage_max),
            "interest_cover_formula": "EBITDA / Interest Expense >= {:.2f}x".format(interest_cover_min),
        },
        "facilities": loans,
        "latest_certificate_quarter": latest_quarter,
        "latest_certificates": latest_cert_list,
        "quarterly_history": certs,
        "trial_balance_basis": {
            "total_debt": _round2(total_debt),
            "ebitda": _round2(ebitda),
            "ebit": _round2(ebit),
            "interest_expense": _round2(interest_exp),
            "leverage_ratio": _round4(tb_leverage) if tb_leverage is not None else None,
            "interest_cover_ebitda": _round4(tb_ic_ebitda) if tb_ic_ebitda is not None else None,
            "interest_cover_ebit": _round4(tb_ic_ebit) if tb_ic_ebit is not None else None,
            "leverage_headroom_x": _round4(leverage_max - tb_leverage) if tb_leverage is not None else None,
            "interest_cover_headroom_x": _round4(tb_ic_ebitda - interest_cover_min) if tb_ic_ebitda is not None else None,
            "ebitda_cushion_to_leverage_breach": _round2(tb_ebitda_headroom_lev),
            "ebitda_cushion_to_interest_cover_breach": _round2(tb_ebitda_headroom_ic),
            "in_compliance": (
                (tb_leverage is not None and tb_leverage <= leverage_max)
                and (tb_ic_ebitda is not None and tb_ic_ebitda >= interest_cover_min)
            ),
        },
        "certificate_reported_basis": {
            "quarter": latest_quarter,
            "leverage_reported": cert_lev_reported,
            "interest_cover_reported": cert_ic_reported,
            "leverage_headroom_x": _round4(leverage_max - cert_lev_reported) if cert_lev_reported is not None else None,
            "interest_cover_headroom_x": _round4(cert_ic_reported - interest_cover_min) if cert_ic_reported is not None else None,
            "ebitda_pct_drop_to_leverage_breach": cert_lev_pct_drop_to_breach,
            "ebitda_pct_drop_to_interest_cover_breach": cert_ic_pct_drop_to_breach,
            "implied_ebitda_drop_dollars_to_leverage_breach": (
                _round2(ebitda * cert_lev_pct_drop_to_breach / 100.0)
                if cert_lev_pct_drop_to_breach is not None else None
            ),
            "in_compliance": (
                (cert_lev_reported is not None and cert_lev_reported <= leverage_max)
                and (cert_ic_reported is not None and cert_ic_reported >= interest_cover_min)
            ),
        },
        "reconciliation_note": discrepancy_note,
    }


def compute_whatif_metrics(
    financials: Dict[str, Any],
    covenant_baseline: Dict[str, Any],
    ebitda_delta: float,
    net_income_delta: float,
    debt_delta: float = 0.0,
    interest_delta: float = 0.0,
) -> Dict[str, Any]:
    """Recalculate EBITDA, Net Income, Leverage, and Interest Cover after removing a scheme."""
    inc = financials["income_statement"]
    bs = financials["balance_sheet"]
    limits = covenant_baseline["effective_limits"]
    lev_max = limits["leverage_max"]
    ic_min = limits["interest_cover_min"]

    ebitda_before = inc["ebitda"]
    ni_before = inc["net_income_ebt"]
    debt_before = bs["total_debt"]
    int_before = inc["interest_expense"]

    ebitda_after = ebitda_before + ebitda_delta
    ni_after = ni_before + net_income_delta
    debt_after = debt_before + debt_delta
    int_after = int_before + interest_delta

    lev_before = (debt_before / ebitda_before) if ebitda_before > 0 else None
    lev_after = (debt_after / ebitda_after) if ebitda_after > 0 else None
    ic_before = (ebitda_before / int_before) if int_before > 0 else None
    ic_after = (ebitda_after / int_after) if int_after > 0 else None

    tb_lev_breach = lev_after is None or lev_after > lev_max
    tb_ic_breach = ic_after is None or ic_after < ic_min

    # Certificate-reported proportional scaling: apply % EBITDA shift to certified ratios
    cert_base = covenant_baseline["certificate_reported_basis"]
    cert_lev_before = cert_base.get("leverage_reported")
    cert_ic_before = cert_base.get("interest_cover_reported")
    scale_factor = (ebitda_after / ebitda_before) if ebitda_before > 0 else 1.0

    cert_lev_after = (
        _round4(cert_lev_before / scale_factor)
        if (cert_lev_before is not None and scale_factor > 0) else None
    )
    cert_ic_after = (
        _round4(cert_ic_before * scale_factor)
        if cert_ic_before is not None else None
    )
    cert_lev_breach = (cert_lev_after is not None and cert_lev_after > lev_max)
    cert_ic_breach = (cert_ic_after is not None and cert_ic_after < ic_min)

    if ebitda_delta < 0:
        covenant_effect = "breaches" if (tb_lev_breach or tb_ic_breach or cert_lev_breach or cert_ic_breach) else "tightens"
    elif ebitda_delta > 0:
        covenant_effect = "improves"
    else:
        covenant_effect = "neutral"

    return {
        "ebitda": {
            "before": _round2(ebitda_before),
            "after": _round2(ebitda_after),
            "delta": _round2(ebitda_delta),
            "delta_pct": _round4((ebitda_delta / ebitda_before * 100.0) if ebitda_before else 0.0),
        },
        "net_income_ebt": {
            "before": _round2(ni_before),
            "after": _round2(ni_after),
            "delta": _round2(net_income_delta),
            "delta_pct": _round4((net_income_delta / ni_before * 100.0) if ni_before else 0.0),
        },
        "trial_balance_covenants": {
            "leverage_before": _round4(lev_before) if lev_before is not None else None,
            "leverage_after": _round4(lev_after) if lev_after is not None else None,
            "leverage_delta": _round4(lev_after - lev_before) if (lev_before is not None and lev_after is not None) else None,
            "leverage_breach_after": tb_lev_breach,
            "interest_cover_before": _round4(ic_before) if ic_before is not None else None,
            "interest_cover_after": _round4(ic_after) if ic_after is not None else None,
            "interest_cover_delta": _round4(ic_after - ic_before) if (ic_before is not None and ic_after is not None) else None,
            "interest_cover_breach_after": tb_ic_breach,
        },
        "certificate_scaled_covenants": {
            "leverage_before": cert_lev_before,
            "leverage_after": cert_lev_after,
            "leverage_delta": _round4(cert_lev_after - cert_lev_before) if (cert_lev_before is not None and cert_lev_after is not None) else None,
            "leverage_breach_after": cert_lev_breach,
            "interest_cover_before": cert_ic_before,
            "interest_cover_after": cert_ic_after,
            "interest_cover_delta": _round4(cert_ic_after - cert_ic_before) if (cert_ic_before is not None and cert_ic_after is not None) else None,
            "interest_cover_breach_after": cert_ic_breach,
        },
        "covenant_effect": covenant_effect,
        "any_breach_after": bool(tb_lev_breach or tb_ic_breach or cert_lev_breach or cert_ic_breach),
    }


# ---------------------------------------------------------------------------
# 5. Findings Loader, Accounting Impact Mapper & Deduplicator
# ---------------------------------------------------------------------------

DETECTOR_PRIORITY: Dict[str, int] = {
    "offbook_payee": 1,
    "payroll_ghost": 2,
    "expense_claims": 3,
    "duplicate_payment_supplier": 4,
    "revenue_cutoff": 5,
    "round_tripping": 6,
    "improper_capitalization": 7,
    "inventory_adjust": 8,
    "early_payment": 9,
    "payroll_spike": 10,
    "supplier_interest": 11,
    "self_approval": 12,
    "over_limit": 13,
    "duplicate_payment": 14,
}


def map_accounting_impact(detector: str, amount: float) -> Dict[str, Any]:
    """
    Map a detector's dollar amount to Income Statement, Balance Sheet, and Cash
    counterfactual adjustments (removing the scheme).
    """
    det = detector.lower().strip()
    amt = abs(float(amount))

    # 1. Revenue-inflating schemes (removing fraud REDUCES revenue, EBITDA, Net Income, AR)
    if det in ("revenue_cutoff", "round_tripping", "premature_revenue", "fictitious_revenue", "channel_stuffing"):
        return {
            "direction": "revenue_overstatement",
            "earnings_effect_of_removal": "decreases_earnings",
            "income_statement": {
                "revenue_delta": _round2(-amt),
                "expense_delta": 0.0,
                "ebitda_delta": _round2(-amt),
                "net_income_delta": _round2(-amt),
            },
            "balance_sheet": {
                "assets_delta": _round2(-amt),
                "liabilities_delta": 0.0,
                "equity_delta": _round2(-amt),
                "primary_bs_account": "Accounts Receivable (AR 001)",
            },
            "cash_impact": 0.0,
            "explanation": "Reversing premature/fictitious revenue reduces Revenue, EBITDA, Net Income, and AR; tightens debt covenants.",
        }

    # 2. Improper capitalization / omitted accrual (removing fraud REDUCES EBITDA, Assets)
    if det in ("improper_capitalization", "capex_misclassification", "omitted_accrual", "expense_deferral"):
        return {
            "direction": "expense_understatement",
            "earnings_effect_of_removal": "decreases_earnings",
            "income_statement": {
                "revenue_delta": 0.0,
                "expense_delta": _round2(amt),
                "ebitda_delta": _round2(-amt),
                "net_income_delta": _round2(-amt),
            },
            "balance_sheet": {
                "assets_delta": _round2(-amt),
                "liabilities_delta": 0.0,
                "equity_delta": _round2(-amt),
                "primary_bs_account": "Property & Equipment (FIXED ASSET 001)",
            },
            "cash_impact": 0.0,
            "explanation": "Reclassifying improperly capitalized opex back to P&L reduces EBITDA, Net Income, and Fixed Assets; tightens debt covenants.",
        }

    # 3. Inventory shrinkage / stock theft (removing theft restores Inventory & EBITDA, non-cash)
    if det in ("inventory_adjust", "inventory_shrinkage", "stock_variance"):
        return {
            "direction": "expense_overstatement",
            "earnings_effect_of_removal": "increases_earnings",
            "income_statement": {
                "revenue_delta": 0.0,
                "expense_delta": _round2(-amt),
                "ebitda_delta": _round2(amt),
                "net_income_delta": _round2(amt),
            },
            "balance_sheet": {
                "assets_delta": _round2(amt),
                "liabilities_delta": 0.0,
                "equity_delta": _round2(amt),
                "primary_bs_account": "Inventory (INVENTORY 001)",
            },
            "cash_impact": 0.0,
            "explanation": "Removing inventory shrinkage restores Inventory asset and increases EBITDA / Net Income.",
        }

    # 4. Default: Cash-outflow / Asset misappropriation (fictitious vendor, duplicate pay, ghost payroll, inflated expenses, kickbacks)
    return {
        "direction": "expense_overstatement",
        "earnings_effect_of_removal": "increases_earnings",
        "income_statement": {
            "revenue_delta": 0.0,
            "expense_delta": _round2(-amt),
            "ebitda_delta": _round2(amt),
            "net_income_delta": _round2(amt),
        },
        "balance_sheet": {
            "assets_delta": _round2(amt),
            "liabilities_delta": 0.0,
            "equity_delta": _round2(amt),
            "primary_bs_account": "Cash (CASH 001)",
        },
        "cash_impact": _round2(amt),
        "explanation": "Removing fictitious/improper cash disbursement lowers expenses and restores Cash, EBITDA, and Net Income.",
    }


def load_findings(findings_path: Path) -> List[Dict[str, Any]]:
    if not findings_path.is_file():
        return []
    if findings_path.suffix.lower() == ".json":
        raw = json.loads(findings_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("findings", [])
        if not isinstance(raw, list):
            return []
        out: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            out.append({
                "id": str(item.get("id") or "F-{:04d}".format(idx + 1)),
                "detector": str(item.get("detector") or item.get("scheme") or ""),
                "case": str(item.get("case") or item.get("title") or ""),
                "score": _safe_float(item.get("score"), 0.0),
                "amount": _safe_float(item.get("amount"), 0.0),
                "honest": bool(item.get("honest", False)),
                "entries": _parse_entries_field(item.get("entries", [])),
                "suspects": item.get("suspects", {}),
                "traps": item.get("traps", {}),
                "note": str(item.get("note") or ""),
            })
        return out

    # CSV fallback
    out_csv: List[Dict[str, Any]] = []
    with findings_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for idx, row in enumerate(reader):
            honest_str = str(row.get("honest", "False")).strip().lower()
            out_csv.append({
                "id": "F-{:04d}".format(idx + 1),
                "detector": str(row.get("detector", "")).strip(),
                "case": str(row.get("case", "")).strip(),
                "score": _safe_float(row.get("score", "0")),
                "amount": _safe_float(row.get("amount", "0")),
                "honest": honest_str in ("true", "1", "yes"),
                "entries": _parse_entries_field(row.get("entries", "")),
                "suspects": row.get("suspects", ""),
                "traps": row.get("traps", ""),
                "note": str(row.get("note", "")),
            })
    return out_csv


def deduplicate_and_evaluate_findings(
    raw_findings: List[Dict[str, Any]],
    financials: Dict[str, Any],
    covenant_baseline: Dict[str, Any],
    isa320: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    Evaluate every finding individually, deduplicate overlapping detectors,
    build consolidated scheme rollups, and compute combined portfolio What-If scenarios.
    """
    # Sort by detector priority, then descending score, then descending amount for dedup
    indexed = list(enumerate(raw_findings))
    indexed.sort(key=lambda pair: (
        DETECTOR_PRIORITY.get(pair[1]["detector"], 99),
        -pair[1]["score"],
        -pair[1]["amount"],
    ))

    claimed_entries: Dict[str, str] = {}  # entry_id -> primary finding id
    dup_suppliers_claimed: Dict[str, str] = {}  # supplier name -> primary finding id
    dedup_meta: Dict[str, Tuple[str, Optional[str]]] = {}  # fid -> (status, parent_id)

    for _, f in indexed:
        fid = f["id"]
        det = f["detector"]
        entries = set(f["entries"])

        if f["honest"]:
            dedup_meta[fid] = ("excluded_honest", None)
            continue

        # Special rule: duplicate_payment pair is covered by duplicate_payment_supplier rollup
        if det == "duplicate_payment":
            supplier = f["case"].split("|")[0].strip()
            if supplier in dup_suppliers_claimed:
                dedup_meta[fid] = ("duplicate_of_primary", dup_suppliers_claimed[supplier])
                continue

        # Entry-overlap check (>= 50% overlap with already-claimed primary findings)
        overlapping_parents: Dict[str, int] = defaultdict(int)
        for eid in entries:
            if eid in claimed_entries:
                overlapping_parents[claimed_entries[eid]] += 1

        if entries and overlapping_parents:
            top_parent, overlap_cnt = max(overlapping_parents.items(), key=lambda x: x[1])
            if (overlap_cnt / float(len(entries))) >= 0.5:
                dedup_meta[fid] = ("duplicate_of_primary", top_parent)
                continue

        # Otherwise, mark as primary
        dedup_meta[fid] = ("primary", None)
        for eid in entries:
            if eid not in claimed_entries:
                claimed_entries[eid] = fid
        if det == "duplicate_payment_supplier":
            dup_suppliers_claimed[f["case"].strip()] = fid

    # Evaluate every finding in original order
    evaluated: List[Dict[str, Any]] = []
    om = isa320["overall_materiality"]
    pm = isa320["performance_materiality"]

    for f in raw_findings:
        fid = f["id"]
        amt = _round2(f["amount"])
        impact = map_accounting_impact(f["detector"], amt)
        whatif = compute_whatif_metrics(
            financials=financials,
            covenant_baseline=covenant_baseline,
            ebitda_delta=impact["income_statement"]["ebitda_delta"],
            net_income_delta=impact["income_statement"]["net_income_delta"],
        )
        severity = classify_severity(amt, isa320, causes_breach=whatif["any_breach_after"])
        status, parent_id = dedup_meta.get(fid, ("primary", None))

        evaluated.append({
            "id": fid,
            "detector": f["detector"],
            "case": f["case"],
            "score": _round4(f["score"]),
            "amount": amt,
            "honest": f["honest"],
            "n_entries": len(f["entries"]),
            "entries": f["entries"][:12],
            "suspects": f["suspects"],
            "note": f["note"],
            "dedup_status": status,
            "dedup_parent_id": parent_id,
            "materiality": {
                "severity_tier": severity,
                "pct_of_overall_materiality": _round2((amt / om * 100.0) if om > 0 else 0.0),
                "pct_of_performance_materiality": _round2((amt / pm * 100.0) if pm > 0 else 0.0),
                "pct_of_revenue": _round4((amt / financials["income_statement"]["revenue"] * 100.0) if financials["income_statement"]["revenue"] else 0.0),
                "pct_of_net_income": _round4((amt / financials["income_statement"]["net_income_ebt"] * 100.0) if financials["income_statement"]["net_income_ebt"] else 0.0),
            },
            "accounting_impact": impact,
            "what_if": whatif,
        })

    # Build consolidated scheme rollups by detector (primary findings only)
    by_detector: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ev in evaluated:
        if ev["dedup_status"] == "primary":
            by_detector[ev["detector"]].append(ev)

    schemes: List[Dict[str, Any]] = []
    for det, items in sorted(by_detector.items(), key=lambda kv: -sum(x["amount"] for x in kv[1])):
        tot_amt = _round2(sum(x["amount"] for x in items))
        rev_d = _round2(sum(x["accounting_impact"]["income_statement"]["revenue_delta"] for x in items))
        exp_d = _round2(sum(x["accounting_impact"]["income_statement"]["expense_delta"] for x in items))
        ebitda_d = _round2(sum(x["accounting_impact"]["income_statement"]["ebitda_delta"] for x in items))
        ni_d = _round2(sum(x["accounting_impact"]["income_statement"]["net_income_delta"] for x in items))
        assets_d = _round2(sum(x["accounting_impact"]["balance_sheet"]["assets_delta"] for x in items))
        cash_d = _round2(sum(x["accounting_impact"]["cash_impact"] for x in items))

        whatif = compute_whatif_metrics(
            financials=financials,
            covenant_baseline=covenant_baseline,
            ebitda_delta=ebitda_d,
            net_income_delta=ni_d,
        )
        sev = classify_severity(tot_amt, isa320, causes_breach=whatif["any_breach_after"])

        schemes.append({
            "scheme_detector": det,
            "primary_finding_count": len(items),
            "max_score": _round4(max(x["score"] for x in items)),
            "total_amount": tot_amt,
            "top_cases": [
                {"id": x["id"], "case": x["case"], "score": x["score"], "amount": x["amount"], "severity_tier": x["materiality"]["severity_tier"]}
                for x in sorted(items, key=lambda z: (-z["score"], -z["amount"]))[:5]
            ],
            "materiality": {
                "severity_tier": sev,
                "pct_of_overall_materiality": _round2((tot_amt / om * 100.0) if om > 0 else 0.0),
                "pct_of_performance_materiality": _round2((tot_amt / pm * 100.0) if pm > 0 else 0.0),
            },
            "accounting_impact": {
                "direction": items[0]["accounting_impact"]["direction"],
                "revenue_delta": rev_d,
                "expense_delta": exp_d,
                "ebitda_delta": ebitda_d,
                "net_income_delta": ni_d,
                "assets_delta": assets_d,
                "cash_impact": cash_d,
            },
            "what_if": whatif,
        })

    # Combined portfolio scenarios (primary findings only, zero double-counting)
    primaries = [ev for ev in evaluated if ev["dedup_status"] == "primary"]

    def _summarize_portfolio(label: str, desc: str, subset: List[Dict[str, Any]]) -> Dict[str, Any]:
        tot_abs = _round2(sum(x["amount"] for x in subset))
        rev_d = _round2(sum(x["accounting_impact"]["income_statement"]["revenue_delta"] for x in subset))
        exp_d = _round2(sum(x["accounting_impact"]["income_statement"]["expense_delta"] for x in subset))
        ebitda_d = _round2(sum(x["accounting_impact"]["income_statement"]["ebitda_delta"] for x in subset))
        ni_d = _round2(sum(x["accounting_impact"]["income_statement"]["net_income_delta"] for x in subset))
        assets_d = _round2(sum(x["accounting_impact"]["balance_sheet"]["assets_delta"] for x in subset))
        cash_d = _round2(sum(x["accounting_impact"]["cash_impact"] for x in subset))

        whatif = compute_whatif_metrics(
            financials=financials,
            covenant_baseline=covenant_baseline,
            ebitda_delta=ebitda_d,
            net_income_delta=ni_d,
        )
        sev = classify_severity(tot_abs, isa320, causes_breach=whatif["any_breach_after"])
        return {
            "label": label,
            "description": desc,
            "finding_count": len(subset),
            "gross_dollar_exposure": tot_abs,
            "severity_tier": sev,
            "pct_of_overall_materiality": _round2((tot_abs / om * 100.0) if om > 0 else 0.0),
            "income_statement_impact": {
                "revenue_delta": rev_d,
                "expense_delta": exp_d,
                "ebitda_delta": ebitda_d,
                "net_income_delta": ni_d,
            },
            "balance_sheet_impact": {
                "assets_delta": assets_d,
                "equity_delta": ni_d,
                "cash_impact": cash_d,
            },
            "what_if": whatif,
        }

    high_conf = [x for x in primaries if x["score"] >= 0.70]
    earnings_inflating = [x for x in primaries if x["accounting_impact"]["income_statement"]["ebitda_delta"] < 0]
    earnings_depressing = [x for x in primaries if x["accounting_impact"]["income_statement"]["ebitda_delta"] > 0]

    tier_counts: Dict[str, int] = defaultdict(int)
    for x in primaries:
        tier_counts[x["materiality"]["severity_tier"]] += 1

    combined = {
        "deduplication_summary": {
            "total_input_findings": len(evaluated),
            "primary_deduplicated_findings": len(primaries),
            "duplicate_overlapping_findings": sum(1 for x in evaluated if x["dedup_status"] == "duplicate_of_primary"),
            "excluded_honest_findings": sum(1 for x in evaluated if x["dedup_status"] == "excluded_honest"),
            "primary_severity_counts": {
                "Critical": tier_counts.get("Critical", 0),
                "Material": tier_counts.get("Material", 0),
                "Significant": tier_counts.get("Significant", 0),
                "Below Trivial": tier_counts.get("Below Trivial", 0),
            },
        },
        "all_findings_combined": _summarize_portfolio(
            "All Deduplicated Findings Combined",
            "Net counterfactual impact of removing all primary (deduplicated, non-honest) findings.",
            primaries,
        ),
        "high_confidence_combined": _summarize_portfolio(
            "High-Confidence Schemes (score >= 0.70)",
            "Net counterfactual impact of removing high-confidence primary findings (score >= 0.70).",
            high_conf,
        ),
        "earnings_inflating_stress_test": _summarize_portfolio(
            "Earnings-Inflating Schemes Only (Covenant Tightening Stress Test)",
            "Counterfactual impact of reversing only revenue-overstatement / expense-understatement schemes (reduces EBITDA).",
            earnings_inflating,
        ),
        "asset_misappropriation_recovery": _summarize_portfolio(
            "Asset Misappropriation / Cash Outflow Schemes Only",
            "Counterfactual impact of removing cash-outflow / expense-overstatement schemes (restores Cash & EBITDA).",
            earnings_depressing,
        ),
    }

    return evaluated, schemes, combined


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------

def run_analysis(
    data_dir: Path,
    findings_path: Optional[Path] = None,
    tb_path: Optional[Path] = None,
) -> Dict[str, Any]:
    resolved_tb = tb_path or find_trial_balance_file(data_dir)
    if resolved_tb is None or not resolved_tb.is_file():
        raise FileNotFoundError("Could not find trial balance CSV under {}".format(data_dir))

    financials = parse_trial_balance(resolved_tb)
    loans = parse_loan_agreements(data_dir)
    certs = parse_covenant_certificates(data_dir)
    isa320 = compute_isa320(financials)
    covenant_baseline = build_covenant_baseline(financials, loans, certs)

    raw_findings: List[Dict[str, Any]] = []
    if findings_path is not None and findings_path.is_file():
        raw_findings = load_findings(findings_path)

    evaluated_findings, schemes, combined = deduplicate_and_evaluate_findings(
        raw_findings=raw_findings,
        financials=financials,
        covenant_baseline=covenant_baseline,
        isa320=isa320,
    )

    return {
        "schema_version": "1.0",
        "generated_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": data_dir.name,
        "inputs": {
            "data_dir": str(data_dir),
            "trial_balance": str(resolved_tb),
            "findings_file": str(findings_path) if findings_path else None,
        },
        "financial_summary": financials,
        "isa_320_materiality": isa320,
        "covenant_baseline": covenant_baseline,
        "combined_what_if": combined,
        "schemes": schemes,
        "findings": evaluated_findings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic Covenant & ISA 320 Materiality What-If Engine"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        required=True,
        help="Path to dataset directory (e.g., data/practice or data/final)",
    )
    parser.add_argument(
        "--findings",
        type=Path,
        default=None,
        help="Path to findings.json or findings.csv",
    )
    parser.add_argument(
        "--tb",
        type=Path,
        default=None,
        help="Optional explicit path to trial balance CSV",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output JSON path (e.g., out/materiality.json)",
    )
    args = parser.parse_args(argv)

    result = run_analysis(
        data_dir=args.data_dir,
        findings_path=args.findings,
        tb_path=args.tb,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
