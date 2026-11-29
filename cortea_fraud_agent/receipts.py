"""Deterministic expense claim and receipt parser (no AI).

Reads claim_form-*.html and expense_receipt-* (HTML or text PDF) from a PBC folder: claimed line amounts, receipt
totals, receipt numbers and merchants. Image receipts are flagged `needs_vision` (an optional AI module can read
them, see ai_gemini.py). Used by the review gate for the benefit rule (b): reimbursement above the receipt.
Python 3.9 standard library only.
"""
import glob
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import entities as ep

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"}

MONEY_RE = re.compile(
    r"(?:USD|EUR|GBP|CHF|\$|€|£)?\s*([0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2}|[0-9]+\.[0-9]{2})"
)

RECEIPT_NO_RE = re.compile(
    r"(?:receipt\s*(?:no\.?|number|#)|ref(?:erence)?\s*(?:no\.?|#)?|invoice\s*(?:no\.?|#))\s*[\|:\s]*([A-Z0-9][A-Z0-9\-]{3,})",
    re.IGNORECASE,
)

RECEIPT_LINE_RE = re.compile(r"expense_receipt-\d+\.(\d+)\.", re.IGNORECASE)


def _parse_money(text: str) -> Optional[float]:
    m = MONEY_RE.search(text or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _fmt_money(val: float) -> str:
    if abs(val) < 0.005:
        val = 0.0
    return f"{val:.2f}"


def _find_doc_file(docs_dir: str, doc_meta: Dict[str, Any]) -> Optional[str]:
    doc_id = doc_meta.get("document_id", "") or doc_meta.get("id", "")
    if not doc_id:
        return None
    matches = sorted(glob.glob(os.path.join(docs_dir, f"{doc_id}__*")))
    return matches[0] if matches else None


def parse_claim_form(path: str, fallback_claim: str) -> Dict[str, Any]:
    """Parse an expense claim_form-*.html into claim ID, total claimed, and lines."""
    lines = ep.parse_html_file(path)
    claim_id = fallback_claim
    total_claimed: Optional[float] = None
    claim_lines: List[Dict[str, Any]] = []

    in_table = False
    n = len(lines)
    for i, line in enumerate(lines):
        low = ep.norm_str(line)

        if low == "claim" and i + 1 < n:
            nxt = lines[i + 1].strip()
            if nxt:
                claim_id = nxt
            continue
        if low.startswith("claim |") or low.startswith("claim:"):
            parts = re.split(r"\||:", line, maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                claim_id = parts[1].strip()
            continue

        if "total claimed" in low:
            amt = _parse_money(line)
            if amt is None and i + 1 < n:
                amt = _parse_money(lines[i + 1])
            if amt is not None:
                total_claimed = amt
            in_table = False
            continue

        if "line" in low and "claimed" in low and "|" in line:
            in_table = True
            continue

        if in_table and "|" in line:
            cols = [c.strip() for c in line.split("|")]
            if len(cols) >= 5 and cols[0].isdigit():
                line_no = int(cols[0])
                category = cols[1]
                merchant = cols[2]
                exp_date = cols[3]
                claimed_amt = _parse_money(cols[4])
                note = cols[5] if len(cols) >= 6 else ""
                claim_lines.append(
                    {
                        "line_no": line_no,
                        "category": category,
                        "merchant": merchant,
                        "expense_date": exp_date,
                        "claimed": claimed_amt,
                        "note": note,
                    }
                )

    return {
        "claim_id": claim_id,
        "total_claimed": total_claimed,
        "lines": claim_lines,
    }


def parse_receipt(path: str) -> Dict[str, Any]:
    """Parse a receipt file (HTML, PDF, or image).

    Returns dict with keys:
      - needs_vision: bool
      - receipt_total: Optional[float]
      - receipt_no: str
      - merchant: str
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        return {
            "needs_vision": True,
            "receipt_total": None,
            "receipt_no": "",
            "merchant": "",
        }

    lines: List[str] = []
    if ext == ".html" or ext == ".htm":
        lines = ep.parse_html_file(path)
    elif ext == ".pdf":
        lines, is_image_only = ep.parse_pdf_file(path)
        if is_image_only or not lines:
            return {
                "needs_vision": True,
                "receipt_total": None,
                "receipt_no": "",
                "merchant": "",
            }
    else:
        return {
            "needs_vision": True,
            "receipt_total": None,
            "receipt_no": "",
            "merchant": "",
        }

    receipt_no = ""
    receipt_total: Optional[float] = None
    merchant = ""

    for line in lines:
        low = ep.norm_str(line)

        # Merchant: first informative header line
        if not merchant:
            if (
                low
                and "synthetic challenge" not in low
                and low not in ("receipt", "tax invoice", "invoice")
                and len(low) > 2
                and not re.match(r"^\d+\s+", low)
                and not RECEIPT_NO_RE.search(line)
                and "|" not in line
            ):
                merchant = line.strip()

        # Receipt number
        if not receipt_no:
            rm = RECEIPT_NO_RE.search(line)
            if rm:
                receipt_no = rm.group(1).strip()

        # Total amount (prefer explicit Total / Grand Total / Amount Paid, skip Subtotal)
        if (
            ("total" in low or "amount paid" in low or "amount due" in low)
            and "subtotal" not in low
            and "sub-total" not in low
            and "sub total" not in low
        ):
            # If HTML pipe-separated, inspect value side first
            val_part = line.split("|")[-1] if "|" in line else line
            amt = _parse_money(val_part)
            if amt is not None:
                receipt_total = amt

    return {
        "needs_vision": False,
        "receipt_total": receipt_total,
        "receipt_no": receipt_no,
        "merchant": merchant,
    }


def _match_receipt_to_line(
    filename: str,
    receipt_info: Dict[str, Any],
    claim_lines: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Pair a receipt file with its corresponding line on the claim form."""
    m = RECEIPT_LINE_RE.search(filename)
    if m:
        target_no = int(m.group(1))
        for cl in claim_lines:
            if cl["line_no"] == target_no:
                return cl

    # Fallback: match by merchant name
    r_merch = ep.norm_str(receipt_info.get("merchant", ""))
    if r_merch:
        for cl in claim_lines:
            c_merch = ep.norm_str(cl.get("merchant", ""))
            if c_merch and (c_merch in r_merch or r_merch in c_merch):
                return cl

    # Fallback: single-line claim
    if len(claim_lines) == 1:
        return claim_lines[0]

    return None
