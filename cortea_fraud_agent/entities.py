#!/usr/bin/env python3
"""Deterministic, zero-AI PBC Document Entity Extractor & Fellegi-Sunter Linker.

Reads received PBC responses (<pbc>/pbc/<TX_ID>.json) and their documents
(<pbc>/docs/<doc_id>__*), extracts structured entities and exact quotes from
HTML, CSV, and PDF files, links them against company records
(staff-directory.csv, supplier-list.csv, disclosures/all.csv) and across all
received PBC documents using Fellegi-Sunter log-likelihood ratios, and writes
<out>/<TX_ID>.json.

    python3 -m cortea_fraud_agent entities --pbc <pbc_dir> --records <records> --out <out_dir>

Python 3.9 stdlib only. AI is disabled by default (see cortea_fraud_agent/ai_adapter.py).
"""

import argparse
import csv
import glob
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import zipfile
import zlib
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Constants & Regexes
# ---------------------------------------------------------------------------

PID_RE = re.compile(r"\bp-\d{5}\b")
ACCT_RE = re.compile(r"\bACCT-\d{6,20}\b")
REG_RE = re.compile(r"\bREG-\d{4,16}\b")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
SUPPLIER_ID_RE = re.compile(r"\bsupplier-\d{5}\b")
GJ_RE = re.compile(r"\bGJ-\d{4}-\d{7}\b")

# Monetary amounts like "USD 17,001.47" or "54,638.34" or "4,967.37"
AMOUNT_WITH_CCY_RE = re.compile(
    r"\b(?:USD|EUR|GBP|CHF|\$|€|£)\s*[0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{2})\b"
)
PLAIN_AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9\-/\.])[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{2}\b"
    r"|(?<![A-Za-z0-9\-/\.])[0-9]{2,6}\.[0-9]{2}\b"
)

STREET_ADDR_RE = re.compile(
    r"\b\d{1,5}\s+[A-Z][A-Za-z0-9.\-']+(?:\s+[A-Z][A-Za-z0-9.\-']+){0,3}\s+"
    r"(?:Avenue|Ave|Road|Rd|Street|St|Lane|Ln|Drive|Dr|Way|Court|Ct|Place|Pl|"
    r"Boulevard|Blvd|Close|Terrace|Square|Crescent|Parkway|Row|Hill|Walk|Mews)\b"
    r"(?:[;,]\s*[A-Z][A-Za-z\-']+(?:\s+[A-Z][A-Za-z\-']+){0,2})?"
)

PERSON_NAME_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z]\.)?\s+[A-Z][a-z]+(?:-[A-Z][a-z]+)?)\b"
)

BOILERPLATE_NAMES = {
    "synthetic challenge record",
    "none recorded",
    "name",
    "holding",
    "since",
    "role",
    "appointed on",
    "contact",
    "relationship",
    "address",
    "employee",
    "person id",
    "employee number",
    "account holder",
    "payee name as keyed",
    "beneficiary name",
    "registered address",
    "home address",
    "holder address",
    "address as keyed",
    "further messages",
    "messages found",
    "regular pay",
    "gross pay",
    "net pay",
    "total deductions",
    "total claimed",
    "total due",
    "payment terms",
    "purchase order",
    "bill to",
    "legal form",
    "limited liability company",
    "state of brannock",
    "state of tessaly",
    "registrar of companies",
    "company registry extract",
    "bank details on file",
    "payee setup record",
    "expense claim form",
    "personnel file",
    "correspondence about a ledger entry",
    "bank payment confirmation",
    "supplier master",
    "personal card",
    "paid by personal card",
    "marlow national bank",
    "dunmore credit bank",
    "vacuum test facility",
    "head office",
    "field service",
    "office and supplies",
    "harmonic drive",
    "stepper motor",
    "heavy duty",
    "freight and handling",
    "production technician",
    "machine operator",
    "process engineer",
    "operations director",
    "hr actions",
    "emergency contacts and household",
    "directors and officers",
    "managers and officers",
    "shareholders",
    "members",
}

ORG_SUFFIXES = (
    " inc",
    " inc.",
    " llc",
    " ltd",
    " ltd.",
    " co",
    " co.",
    " corp",
    " corp.",
    " plc",
    " gmbh",
    " ag",
    " bank",
    " agency",
    " counsel",
    " planning",
    " realty",
    " fasteners",
    " actuators",
    " electronics",
    " systems",
    " logistics",
    " manufacturing",
    " services",
    " supplies",
)


def norm_str(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def norm_addr(s: str) -> str:
    s = norm_str(s)
    s = re.sub(r"[;,]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_boilerplate(val: str) -> bool:
    n = norm_str(val)
    if not n or n in ("-", "n/a", "none", "none recorded", "no", "yes"):
        return True
    if n in BOILERPLATE_NAMES:
        return True
    if "anron manufacturing" in n:
        return True
    if n.startswith("registrar of companies") or n.startswith("state of "):
        return True
    return False


def looks_like_org(val: str) -> bool:
    n = norm_str(val)
    for suf in ORG_SUFFIXES:
        if n.endswith(suf) or (suf + " ") in n:
            return True
    return False


def clean_person_value(val: str) -> str:
    """Strip trailing '(p-00123)' or extra pipe columns from a name value."""
    v = re.sub(r"\(p-\d{5}\)", "", val)
    v = v.split("|")[0].strip()
    v = re.sub(r"\s+", " ", v)
    return v


# ---------------------------------------------------------------------------
# Optional AI adapter stub (disabled by default)
# ---------------------------------------------------------------------------


class OptionalAIAdapter:
    """Pluggable adapter interface for OCR / unstructured document extraction.

    Disabled by default. Core pipeline runs 100% deterministically with zero AI.
    """

    def __init__(self, provider: Optional[str] = None) -> None:
        self.provider = provider

    def extract_from_image(self, path: str) -> str:
        raise NotImplementedError(
            "The AI adapter is a disabled stub by default. "
            "Configure a client-approved local OCR or EU-hosted adapter to enable."
        )


# ---------------------------------------------------------------------------
# Document Parsers: HTML, CSV, PDF (pdftotext + pure-Python fallback)
# ---------------------------------------------------------------------------


class _HTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("style", "script", "head"):
            self._skip = True
        elif t in (
            "tr", "div", "p", "li", "h1", "h2", "h3", "h4", "h5", "h6",
            "br", "dt", "dd", "section", "article", "header", "footer",
        ):
            self._parts.append("\n")
        elif t in ("td", "th"):
            self._parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("style", "script", "head"):
            self._skip = False
        elif t in ("tr", "div", "p", "li", "h1", "h2", "h3", "h4", "section"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            txt = data.replace("\xa0", " ").strip()
            if txt:
                self._parts.append(txt + " ")

    def get_lines(self) -> List[str]:
        raw = "".join(self._parts)
        out: List[str] = []
        for line in raw.splitlines():
            cleaned = re.sub(r"[ \t]+", " ", line).strip()
            cleaned = re.sub(r"^\|+\s*", "", cleaned).strip()
            cleaned = re.sub(r"\s*\|+$", "", cleaned).strip()
            if cleaned:
                out.append(cleaned)
        return out


def parse_html_file(path: str) -> List[str]:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    parser = _HTMLTextParser()
    parser.feed(raw)
    return parser.get_lines()


def parse_csv_file(path: str) -> Tuple[Dict[str, str], List[str], List[Dict[str, str]], List[str]]:
    """Parse Cortea CSV format: key-value metadata header, blank line, table(s).

    Returns (meta_kv, table_headers, table_rows, raw_lines).
    """
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read().replace("\x00", "")
    raw_lines = [l.rstrip("\r\n") for l in raw_text.splitlines()]
    reader = list(csv.reader(io.StringIO(raw_text)))

    meta_kv: Dict[str, str] = {}
    table_headers: List[str] = []
    table_rows: List[Dict[str, str]] = []

    in_meta = True
    cur_headers: Optional[List[str]] = None
    for row in reader:
        if not row or all(not c.strip() for c in row):
            in_meta = False
            cur_headers = None
            continue
        if in_meta:
            if len(row) >= 2 and row[0].strip():
                meta_kv[row[0].strip()] = row[1].strip()
        else:
            if cur_headers is None:
                # Could be a section title line (single column) or table header
                if len(row) == 1:
                    continue
                cur_headers = [c.strip() for c in row]
                if not table_headers:
                    table_headers = cur_headers
            else:
                if len(row) == 1 and len(cur_headers) > 1:
                    cur_headers = None
                    continue
                row_dict: Dict[str, str] = {}
                for idx, h in enumerate(cur_headers):
                    row_dict[h] = row[idx].strip() if idx < len(row) else ""
                table_rows.append(row_dict)

    return meta_kv, table_headers, table_rows, raw_lines


# --- Pure-Python PDF Text Extractor (with pdftotext fallback) ---


def _decompress_pdf_stream(header: bytes, data: bytes) -> bytes:
    # Trim to /Length if explicitly given as an integer
    lm = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)", header)
    candidates = [data]
    if lm:
        length = int(lm.group(1))
        if 0 < length <= len(data):
            candidates.insert(0, data[:length])
    if b"/FlateDecode" in header or data[:2] in (b"x\x9c", b"x\xda", b"x\x01"):
        for cand in candidates:
            for trim in (cand, cand.rstrip(b"\r\n")):
                try:
                    return zlib.decompress(trim)
                except Exception:
                    pass
                try:
                    return zlib.decompressobj().decompress(trim)
                except Exception:
                    pass
    return data


def _parse_pdf_objects(raw: bytes) -> Dict[int, Tuple[bytes, Optional[bytes]]]:
    objs: Dict[int, Tuple[bytes, Optional[bytes]]] = {}
    pos = 0
    obj_re = re.compile(rb"(\d+)\s+\d+\s+obj\b")
    while True:
        m = obj_re.search(raw, pos)
        if not m:
            break
        oid = int(m.group(1))
        body_start = m.end()
        # Look for stream or endobj
        end_m = re.search(rb"\bendobj\b", raw[body_start:])
        if not end_m:
            break
        # Check if there is a stream before endobj, respecting /Length
        chunk = raw[body_start : body_start + end_m.start()]
        sm = re.search(rb"\bstream\r?\n", chunk)
        if sm:
            header = chunk[: sm.start()]
            s_start = body_start + sm.end()
            lm = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)", header)
            if lm:
                slen = int(lm.group(1))
                sdata = raw[s_start : s_start + slen]
                after = raw.find(b"endobj", s_start + slen)
                pos = (after + 6) if after != -1 else (s_start + slen)
            else:
                es = raw.find(b"endstream", s_start)
                if es == -1:
                    pos = body_start + end_m.end()
                    continue
                sdata = raw[s_start:es].rstrip(b"\r\n")
                after = raw.find(b"endobj", es)
                pos = (after + 6) if after != -1 else (es + 9)
            dec = _decompress_pdf_stream(header, sdata)
            objs[oid] = (header, dec)
        else:
            objs[oid] = (chunk, None)
            pos = body_start + end_m.end()

    # Unpack ObjStm (compressed object streams)
    for oid, (hdr, sdata) in list(objs.items()):
        if sdata and (b"/Type /ObjStm" in hdr or b"/Type/ObjStm" in hdr):
            nm = re.search(rb"/N\s+(\d+)", hdr)
            fm = re.search(rb"/First\s+(\d+)", hdr)
            if nm and fm:
                n = int(nm.group(1))
                first = int(fm.group(1))
                try:
                    nums = [int(x) for x in sdata[:first].split()]
                    pairs = [(nums[2 * i], nums[2 * i + 1]) for i in range(n)]
                    for i, (sub_id, off) in enumerate(pairs):
                        start = first + off
                        end = first + pairs[i + 1][1] if i + 1 < len(pairs) else len(sdata)
                        objs[sub_id] = (sdata[start:end], None)
                except Exception:
                    pass
    return objs


def _parse_pdf_cmap(data: bytes) -> Dict[str, str]:
    cmap: Dict[str, str] = {}
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for k, v in re.findall(rb"<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>", blk):
            k_hex = k.decode("ascii").lower()
            try:
                val = bytes.fromhex(v.decode("ascii")).decode("utf-16-be", errors="replace")
            except Exception:
                val = ""
            cmap[k_hex] = val
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for s_hex, e_hex, dst_hex in re.findall(
            rb"<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>", blk
        ):
            s_val = int(s_hex, 16)
            e_val = int(e_hex, 16)
            d_val = int(dst_hex, 16)
            w = len(s_hex)
            for c in range(s_val, e_val + 1):
                cmap[f"{c:0{w}x}"] = chr(d_val + (c - s_val))
    return cmap


def _pure_python_pdf_text(path: str) -> Tuple[List[str], bool]:
    """Return (lines, is_image_only)."""
    with open(path, "rb") as f:
        raw = f.read()
    objs = _parse_pdf_objects(raw)
    has_images = (b"/Subtype /Image" in raw) or (b"/Subtype/Image" in raw)

    # Map font resource names -> ToUnicode CMap
    font_cmaps: Dict[str, Dict[str, str]] = {}
    for oid, (hdr, _) in objs.items():
        for fm in re.finditer(rb"/([A-Za-z0-9_+.-]+)\s+(\d+)\s+0\s+R", hdr):
            fname = fm.group(1).decode("latin1")
            foid = int(fm.group(2))
            if foid in objs:
                fhdr = objs[foid][0]
                tm = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", fhdr)
                if tm:
                    toid = int(tm.group(1))
                    if toid in objs and objs[toid][1]:
                        font_cmaps[fname] = _parse_pdf_cmap(objs[toid][1])  # type: ignore

    pdf_op_re = re.compile(
        rb"/([A-Za-z0-9_+.-]+)\s+[0-9.]+\s+Tf"
        rb"|([0-9.-]+)\s+([0-9.-]+)\s+([0-9.-]+)\s+([0-9.-]+)\s+([0-9.-]+)\s+([0-9.-]+)\s+Tm"
        rb"|\[(.*?)\]\s*TJ"
        rb"|<([0-9a-fA-F]+)>\s*Tj"
        rb"|\(([^)]*)\)\s*Tj",
        re.S,
    )

    lines_out: List[str] = []
    for oid, (hdr, sdata) in sorted(objs.items()):
        if not sdata or b"BT" not in sdata:
            continue
        if b"/Type /ObjStm" in hdr or b"/Type/ObjStm" in hdr or b"begincmap" in sdata:
            continue
        cur_font: Optional[str] = None
        cur_y: Optional[float] = None
        cur_line: List[str] = []
        for op in pdf_op_re.findall(sdata):
            if op[0]:
                cur_font = op[0].decode("latin1")
            elif op[6]:
                y = round(float(op[6]), 1)
                if cur_y is not None and abs(y - cur_y) > 3.0 and cur_line:
                    txt = "".join(cur_line).replace("\xa0", " ").strip()
                    if txt:
                        lines_out.append(txt)
                    cur_line = []
                elif cur_y is not None and cur_line and not cur_line[-1].endswith(" "):
                    cur_line.append(" ")
                cur_y = y
            elif op[7]:
                arr = op[7]
                cmap = font_cmaps.get(cur_font or "", {})
                for item in re.findall(rb"<([0-9a-fA-F]+)>|(-?[0-9.]+)", arr):
                    if item[0]:
                        h = item[0].decode("ascii").lower()
                        if h in cmap:
                            cur_line.append(cmap[h])
                        elif cmap and len(h) > 4 and len(h) % 4 == 0:
                            for i in range(0, len(h), 4):
                                ch = cmap.get(h[i : i + 4], "")
                                if ch:
                                    cur_line.append(ch)
                        elif not cmap:
                            try:
                                dec = bytes.fromhex(h).decode("latin1")
                                if all(32 <= ord(c) < 127 for c in dec):
                                    cur_line.append(dec)
                            except Exception:
                                pass
                    elif item[1]:
                        try:
                            if float(item[1]) < -180.0:
                                cur_line.append(" ")
                        except ValueError:
                            pass
            elif op[8]:
                cmap = font_cmaps.get(cur_font or "", {})
                h = op[8].decode("ascii").lower()
                if h in cmap:
                    cur_line.append(cmap[h])
                elif len(h) > 4 and len(h) % 4 == 0:
                    for i in range(0, len(h), 4):
                        cur_line.append(cmap.get(h[i : i + 4], ""))
            elif op[9]:
                cur_line.append(op[9].decode("latin1", errors="replace"))
        if cur_line:
            txt = "".join(cur_line).replace("\xa0", " ").strip()
            if txt:
                lines_out.append(txt)

    # Filter out lines with mostly non-printable chars
    clean_lines: List[str] = []
    for l in lines_out:
        printable = "".join(c for c in l if c.isprintable()).strip()
        printable = re.sub(r"[ \t]+", " ", printable)
        if printable:
            clean_lines.append(printable)

    is_image_only = (len(clean_lines) == 0) and has_images
    return clean_lines, is_image_only


def parse_pdf_file(path: str) -> Tuple[List[str], bool]:
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            res = subprocess.run(
                [pdftotext_bin, "-layout", path, "-"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=15,
                check=False,
            )
            if res.returncode == 0:
                txt = res.stdout.decode("utf-8", errors="replace")
                lines = [
                    re.sub(r"[ \t]+", " ", l).strip()
                    for l in txt.splitlines()
                    if l.strip()
                ]
                if lines:
                    return lines, False
        except Exception:
            pass
    return _pure_python_pdf_text(path)


# ---------------------------------------------------------------------------
# Company Records Loader (directory or records.zip)
# ---------------------------------------------------------------------------


class CompanyRecords:
    def __init__(self) -> None:
        self.staff_by_pid: Dict[str, Dict[str, str]] = {}
        self.staff_by_name: Dict[str, List[Dict[str, str]]] = {}
        self.staff_by_surname: Dict[str, List[Dict[str, str]]] = {}
        self.suppliers_by_id: Dict[str, Dict[str, str]] = {}
        self.suppliers_by_name: Dict[str, Dict[str, str]] = {}
        self.disclosures: List[Dict[str, str]] = []
        self.company_name: str = ""
        self.company_hq_addrs: Set[str] = set()
        self.company_regs: Set[str] = set()
        self.company_cash_accts: Set[str] = set()

    def _read_csv_rows(self, text: str) -> List[Dict[str, str]]:
        reader = list(csv.reader(io.StringIO(text)))
        headers: Optional[List[str]] = None
        rows: List[Dict[str, str]] = []
        in_meta = True
        for row in reader:
            if not row or all(not c.strip() for c in row):
                in_meta = False
                continue
            if in_meta:
                if len(row) >= 2 and row[0].strip() == "Source" and not self.company_name:
                    self.company_name = row[1].strip()
                continue
            if headers is None:
                headers = [c.strip() for c in row]
            else:
                d = {
                    headers[i]: (row[i].strip() if i < len(row) else "")
                    for i in range(len(headers))
                }
                rows.append(d)
        return rows

    def load(self, records_dir: Optional[str], records_zip: Optional[str] = None) -> None:
        def read_rel(rel_path: str) -> Optional[str]:
            if records_dir:
                full = os.path.join(records_dir, rel_path)
                if os.path.isfile(full):
                    with open(full, "r", encoding="utf-8", errors="replace") as f:
                        return f.read()
            if records_zip and os.path.isfile(records_zip):
                with zipfile.ZipFile(records_zip, "r") as zf:
                    for name in zf.namelist():
                        if name.endswith(rel_path):
                            return zf.read(name).decode("utf-8", errors="replace")
            return None

        staff_txt = read_rel("company/staff-directory.csv")
        if staff_txt:
            for r in self._read_csv_rows(staff_txt):
                pid = r.get("Person ID", "").strip()
                name = r.get("Name", "").strip()
                if not pid:
                    continue
                self.staff_by_pid[pid] = r
                if name:
                    self.staff_by_name.setdefault(norm_str(name), []).append(r)
                    parts = name.split()
                    if parts:
                        self.staff_by_surname.setdefault(norm_str(parts[-1]), []).append(r)

        sup_txt = read_rel("company/supplier-list.csv")
        if sup_txt:
            for r in self._read_csv_rows(sup_txt):
                sid = r.get("Supplier ID", "").strip()
                name = r.get("Name", "").strip()
                if sid:
                    self.suppliers_by_id[sid] = r
                if name:
                    self.suppliers_by_name[norm_str(name)] = r

        disc_txt = read_rel("disclosures/all.csv")
        if disc_txt:
            self.disclosures = self._read_csv_rows(disc_txt)


# ---------------------------------------------------------------------------
# Entity & Quote Extraction per Document
# ---------------------------------------------------------------------------

# Key-value labels in HTML/PDF documents that carry evidentiary entities
LABEL_MAP = {
    "employee": ("employee", "name"),
    "claimant": ("claimant", "name"),
    "manager": ("manager", "name"),
    "approved by": ("approved_by", "name"),
    "prepared by": ("prepared_by", "name"),
    "account holder": ("account_holder", "name"),
    "payee name as keyed": ("payee_name", "name"),
    "beneficiary name": ("beneficiary_name", "name"),
    "entity": ("entity", "name"),
    "supplier": ("supplier", "name"),
    "vendor": ("supplier", "name"),
    "account entered on that payment by": ("account_entered_by", "name"),
    "authorized signer": ("signatory", "name"),
    "signed by": ("signatory", "name"),
    "home address": ("home_address", "address"),
    "registered address": ("registered_address", "address"),
    "holder address": ("holder_address", "address"),
    "address as keyed": ("payee_address", "address"),
    "invoicing address": ("invoicing_address", "address"),
    "payroll account": ("payroll_account", "account"),
    "reimbursed to account": ("reimbursed_to_account", "account"),
    "expense reimbursement account": ("reimbursement_account", "account"),
    "paid to account": ("paid_to_account", "account"),
    "beneficiary account": ("beneficiary_account", "account"),
    "debited account": ("debited_account", "account"),
    "account": ("account", "account"),
    "remittance account": ("remittance_account", "account"),
    "leave date": ("leave_date", "date"),
    "hire date": ("hire_date", "date"),
    "approval limit": ("approval_limit", "amount"),
    "monthly gross pay": ("monthly_gross_pay", "amount"),
    "total claimed": ("total_claimed", "amount"),
    "total due": ("total_due", "amount"),
    "net pay": ("net_pay", "amount"),
    "gross pay": ("gross_pay", "amount"),
    "amount debited": ("amount_debited", "amount"),
    "later adjustments": ("later_adjustments", "note"),
}

SECTION_TABLE_ROLES = {
    "shareholders": "shareholder",
    "members": "member",
    "partners": "partner",
    "general partners": "partner",
    "owners": "owner",
    "beneficial owners": "beneficial_owner",
    "directors and officers": "director",
    "managers and officers": "manager",
    "officers": "officer",
    "directors": "director",
    "emergency contacts and household": "emergency_contact",
    "hr actions": "hr_action",
}


def extract_from_lines(
    doc_id: str,
    doc_type: str,
    lines: List[str],
    records: CompanyRecords,
    is_pdf: bool = False,
) -> Dict[str, Any]:
    pids: Set[str] = set()
    names: Set[str] = set()
    ibans: Set[str] = set()
    addresses: Set[str] = set()
    amounts: Set[str] = set()
    quotes: List[Dict[str, str]] = []
    seen_quotes: Set[Tuple[str, str]] = set()

    # Structured role annotations for downstream linkage
    role_facts: List[Dict[str, str]] = []

    def add_quote(field: str, text: str, loc: str) -> None:
        t = re.sub(r"\s+", " ", text).strip()
        if not t or t in ("-", "None recorded") or t.lower().startswith("none recorded"):
            return
        key = (field, t)
        if key not in seen_quotes:
            seen_quotes.add(key)
            quotes.append({"field": field, "text": t, "loc": loc})

    full_text = "\n".join(lines)

    # 1. Global regex extraction
    for m in PID_RE.findall(full_text):
        pids.add(m)
    for m in ACCT_RE.findall(full_text):
        ibans.add(m)
    for m in REG_RE.findall(full_text):
        ibans.add(m)
    for m in IBAN_RE.findall(full_text):
        if not m.startswith("ACCT") and not m.startswith("REG") and not m.startswith("PAYREF"):
            ibans.add(m)
    for m in AMOUNT_WITH_CCY_RE.findall(full_text):
        amounts.add(re.sub(r"\s+", " ", m.strip()))
    for m in PLAIN_AMOUNT_RE.findall(full_text):
        # Skip years/dates/zip-like numbers; keep decimal amounts
        amounts.add(m.strip())
    for m in STREET_ADDR_RE.findall(full_text):
        addresses.add(m.strip())

    # 2. Match known staff names from staff-directory.csv anywhere in text
    full_lower = full_text.lower()
    for s_norm, staff_list in records.staff_by_name.items():
        if s_norm in full_lower:
            canonical = staff_list[0]["Name"]
            names.add(canonical)

    # 3. Line-by-line structured extraction (key-value pairs + section tables)
    cur_section: Optional[str] = None
    n_lines = len(lines)
    i = 0
    while i < n_lines:
        line = re.sub(r"\s*\.{2,}\s*:\s*", " ", lines[i]).strip()  # dot-leader label "Account holder .... : name"
        l_norm = norm_str(line)
        loc = f"{'pdf' if is_pdf else 'html'}:L{i + 1}"

        # Detect company HQ header (e.g. "7751 Birch Road · Wexcombe · REG-13394393")
        if "anron manufacturing" in l_norm and i + 1 < n_lines:
            nxt = lines[i + 1]
            for reg in REG_RE.findall(nxt):
                records.company_regs.add(reg)
            for addr in STREET_ADDR_RE.findall(nxt):
                records.company_hq_addrs.add(norm_addr(addr))

        # Section header detection
        if l_norm in SECTION_TABLE_ROLES:
            cur_section = SECTION_TABLE_ROLES[l_norm]
            i += 1
            continue

        # End section on footer / new major heading
        if cur_section and (
            l_norm.startswith("registrar of companies")
            or l_norm.startswith("synthetic challenge")
            or l_norm in LABEL_MAP
        ):
            cur_section = None

        # Inside a section table (Shareholders, Members, Directors, Emergency contacts, HR actions)
        if cur_section:
            # Skip table header row
            if any(
                hdr in l_norm
                for hdr in (
                    "name | holding",
                    "name holding",
                    "name | role",
                    "name role",
                    "contact | relationship",
                    "hr action | effective on",
                )
            ):
                i += 1
                continue

            if cur_section == "hr_action":
                add_quote("hr_action", line, f"{cur_section}:L{i + 1}")
                role_facts.append({"role": "hr_action", "value": line, "loc": loc})
                i += 1
                continue

            # Parse pipe-delimited or space-delimited table row
            cols = [c.strip() for c in line.split("|")] if "|" in line else [line]
            first_col = cols[0]
            if cur_section in (
                "shareholder", "member", "partner", "owner", "beneficial_owner",
                "director", "manager", "officer", "emergency_contact",
            ):
                # Extract person name from first_col (in PDF it might be "Felix Y. Greenbrook 100 percent 06 Jul 2022")
                cand_name = first_col
                if "|" not in line:
                    pm = PERSON_NAME_RE.search(first_col)
                    if pm:
                        cand_name = pm.group(1)
                cand_name = clean_person_value(cand_name)
                if cand_name and not is_boilerplate(cand_name):
                    names.add(cand_name)
                    add_quote(cur_section, line, f"{cur_section}:L{i + 1}")
                    role_facts.append(
                        {"role": cur_section, "value": cand_name, "raw": line, "loc": loc}
                    )
                # Emergency contact often has an address in column 3
                if cur_section == "emergency_contact" and len(cols) >= 3:
                    ec_addr = cols[2].strip()
                    if ec_addr and not is_boilerplate(ec_addr):
                        addresses.add(ec_addr)
                        role_facts.append(
                            {
                                "role": "emergency_contact_address",
                                "value": ec_addr,
                                "person": cand_name,
                                "loc": loc,
                            }
                        )
            i += 1
            continue

        # Key-value matching: either "Label" on line i and value on line i+1, OR "Label Value" on same line
        matched_label = None
        val_str = None
        if l_norm in LABEL_MAP and i + 1 < n_lines:
            matched_label = LABEL_MAP[l_norm]
            val_str = lines[i + 1].strip()
            # Avoid consuming another label as value
            if norm_str(val_str) in LABEL_MAP or norm_str(val_str) in SECTION_TABLE_ROLES:
                val_str = None
        else:
            # Check inline "Label Value" (common in PDFs like "Entity Cambar Agency" or "Beneficiary name Holwood Fasteners Inc")
            # Skip headings/labels that are prefixes of other labels (e.g. "Employee number", "Supplier contract file")
            skip_prefixes = (
                "employee number", "employee no", "supplier contract", "supplier id",
                "supplier bank", "supplier master", "account details", "account entered",
                "account statement", "payee setup", "beneficiary bank",
            )
            if not any(l_norm.startswith(sp) for sp in skip_prefixes):
                for lbl, meta in sorted(LABEL_MAP.items(), key=lambda kv: -len(kv[0])):
                    if l_norm.startswith(lbl + " ") or l_norm.startswith(lbl + ":") or l_norm.startswith(lbl + " | "):
                        rest = line[len(lbl) :].lstrip(":| ").strip()
                        if rest and (meta[1] != "name" or rest[0].isupper()):
                            matched_label = meta
                            val_str = rest
                            break

        if matched_label and val_str and not is_boilerplate(val_str):
            field_name, kind = matched_label
            if kind == "name":
                cleaned = clean_person_value(val_str)
                if cleaned and not is_boilerplate(cleaned):
                    names.add(cleaned)
                    add_quote(field_name, val_str, loc)
                    role_facts.append(
                        {"role": field_name, "value": cleaned, "raw": val_str, "loc": loc}
                    )
            elif kind == "address":
                addresses.add(val_str)
                add_quote(field_name, val_str, loc)
                role_facts.append({"role": field_name, "value": val_str, "loc": loc})
            elif kind == "account":
                for ac in ACCT_RE.findall(val_str):
                    ibans.add(ac)
                    add_quote(field_name, ac, loc)
                    role_facts.append({"role": field_name, "value": ac, "loc": loc})
                if field_name == "debited_account":
                    for ac in ACCT_RE.findall(val_str):
                        records.company_cash_accts.add(ac)
            elif kind in ("date", "amount", "note"):
                add_quote(field_name, val_str, loc)
                role_facts.append({"role": field_name, "value": val_str, "loc": loc})

        # Correspondence messages: lines starting with "To:" or containing "(p-XXXXX)"
        if doc_type == "entry_correspondence":
            if line.startswith("To:") or PID_RE.search(line):
                if not l_norm.startswith("mail archive search"):
                    add_quote("correspondence", line, loc)
            elif i > 0 and lines[i - 1].startswith("To:") and not is_boilerplate(line):
                # Subject + body preview
                snippet = line
                if i + 1 < n_lines and not lines[i + 1].startswith("To:") and not PID_RE.search(lines[i + 1]):
                    snippet = f"{line} — {lines[i + 1]}"
                add_quote("correspondence_body", snippet[:240], loc)

        i += 1

    return {
        "document_id": doc_id,
        "type": doc_type,
        "pids": sorted(pids),
        "names": sorted(names),
        "ibans": sorted(ibans),
        "addresses": sorted(addresses),
        "amounts": sorted(amounts),
        "quotes": quotes,
        "_role_facts": role_facts,
    }


def extract_from_csv(
    doc_id: str,
    doc_type: str,
    path: str,
    records: CompanyRecords,
) -> Dict[str, Any]:
    meta_kv, headers, rows, raw_lines = parse_csv_file(path)
    full_text = "\n".join(raw_lines)

    pids: Set[str] = set(PID_RE.findall(full_text))
    names: Set[str] = set()
    ibans: Set[str] = set(ACCT_RE.findall(full_text))
    ibans.update(REG_RE.findall(full_text))
    for m in IBAN_RE.findall(full_text):
        if not m.startswith("ACCT") and not m.startswith("REG") and not m.startswith("PAYREF"):
            ibans.add(m)
    addresses: Set[str] = set(STREET_ADDR_RE.findall(full_text))
    amounts: Set[str] = set(AMOUNT_WITH_CCY_RE.findall(full_text))
    for m in PLAIN_AMOUNT_RE.findall(full_text):
        amounts.add(m.strip())

    quotes: List[Dict[str, str]] = []
    seen_quotes: Set[Tuple[str, str]] = set()
    role_facts: List[Dict[str, str]] = []

    def add_quote(field: str, text: str, loc: str) -> None:
        t = re.sub(r"\s+", " ", text).strip()
        if not t or t in ("-", "None recorded") or t.lower().startswith("none recorded"):
            return
        key = (field, t)
        if key not in seen_quotes:
            seen_quotes.add(key)
            quotes.append({"field": field, "text": t, "loc": loc})

    # Match known staff names
    full_lower = full_text.lower()
    for s_norm, staff_list in records.staff_by_name.items():
        if s_norm in full_lower:
            names.add(staff_list[0]["Name"])

    # Extract from metadata key-values
    for k, v in meta_kv.items():
        if not v or is_boilerplate(v):
            continue
        kn = norm_str(k)
        loc = f"csv:meta:{k}"
        if kn in ("name", "prepared by", "approved by", "supplier", "employee"):
            cleaned = clean_person_value(v)
            if cleaned and not is_boilerplate(cleaned):
                names.add(cleaned)
                add_quote(kn.replace(" ", "_"), v, loc)
                role_facts.append({"role": kn.replace(" ", "_"), "value": cleaned, "raw": v, "loc": loc})
        elif kn in ("account",):
            if doc_type == "bank_statement":
                for ac in ACCT_RE.findall(v):
                    records.company_cash_accts.add(ac)
            add_quote("account", v, loc)
        elif kn in ("purpose", "reason", "supplier id"):
            add_quote(kn.replace(" ", "_"), v, loc)

    # Extract from tabular rows
    for idx, r in enumerate(rows, start=1):
        loc = f"csv:row:{idx}"
        # Skip empty/placeholder rows
        vals = [v for v in r.values() if v and v not in ("-", "None recorded")]
        if not vals:
            continue
        if doc_type == "vendor_master":
            vname = r.get("Name", "")
            vacct = r.get("Remittance account", "")
            vreg = r.get("Registry no", "")
            vaddr = r.get("Registered address", "")
            if vname:
                names.add(vname)
                add_quote("vendor_master", f"{r.get('Supplier ID','')} {vname} acct={vacct} reg={vreg}", loc)
                role_facts.append({"role": "supplier", "value": vname, "loc": loc})
            if vacct:
                role_facts.append({"role": "remittance_account", "value": vacct, "loc": loc})
            if vaddr and vaddr != "-":
                addresses.add(vaddr)
                role_facts.append({"role": "registered_address", "value": vaddr, "loc": loc})
        elif doc_type in ("bank_change_history", "vendor_change_history", "entry_change_history"):
            summary = " | ".join(f"{k}={v}" for k, v in r.items() if v and v != "-")
            add_quote(doc_type, summary, loc)
            role_facts.append({"role": doc_type, "value": summary, "loc": loc})
        elif doc_type == "bank_statement":
            cp = r.get("Counterparty", "") or r.get("Description", "")
            amt = r.get("Amount", "") or r.get("Debit", "") or r.get("Credit", "")
            summary = " | ".join(f"{k}={v}" for k, v in r.items() if v and v != "-")
            add_quote("bank_statement_row", summary[:240], loc)
            if cp and not is_boilerplate(cp):
                names.add(clean_person_value(cp))
        elif doc_type == "expense_claims_list":
            # Only quote up to 5 sample rows so JSON stays concise
            if idx <= 5:
                summary = f"{r.get('Claim','')} {r.get('Submitted on','')} amt={r.get('Amount','')} by={r.get('Approved by','')} {r.get('Journal entry','')}"
                add_quote("expense_claim_row", summary, loc)
        elif doc_type == "timesheet":
            if idx <= 15:
                summary = f"{r.get('Period','')} reg={r.get('Regular hours','')} ot={r.get('Overtime hours','')} abs={r.get('Days absent','')} {r.get('Payslip journal','')}"
                add_quote("timesheet_row", summary, loc)

    return {
        "document_id": doc_id,
        "type": doc_type,
        "pids": sorted(pids),
        "names": sorted(names),
        "ibans": sorted(ibans),
        "addresses": sorted(addresses),
        "amounts": sorted(amounts),
        "quotes": quotes,
        "_role_facts": role_facts,
    }


def _ai_read(res: Dict[str, Any], path: str, ai_adapter: Any) -> None:
    """Add an optional AI reading of a scan or photo. Marked as a draft: never used to name a beneficiary."""
    loc = "ai:%s (draft, verify against the document)" % getattr(ai_adapter, "name", "adapter")
    try:
        r = ai_adapter.read_document(path)
    except Exception as exc:  # no key, network error, bad answer: the document stays unread
        res["quotes"].append({"field": "parse_note", "text": "ai_read_failed: %s" % exc, "loc": loc})
        return
    res["ai_reading"] = {k: r.get(k) for k in ("amount", "currency", "date", "vendor", "receipt_no", "names", "accounts")}
    res["ai_reading"]["model"] = r.get("model")
    for q in r.get("quotes") or []:
        res["quotes"].append({"field": "ai_quote", "text": str(q), "loc": loc})
    if isinstance(r.get("amount"), (int, float)):
        res["amounts"].append(("%s %s" % (r.get("currency") or "", r["amount"])).strip())


def extract_document(
    doc_meta: Dict[str, Any],
    docs_dir: str,
    records: CompanyRecords,
    ai_adapter: Optional[OptionalAIAdapter] = None,
) -> Dict[str, Any]:
    doc_id = doc_meta.get("document_id", "")
    filename = os.path.basename(doc_meta.get("filename", "") or "")  # PBC metadata names a file, never a path
    if not re.match(r"^[A-Za-z0-9_.-]+$", doc_id or ""):
        doc_id = ""
    doc_type = filename.split("-", 1)[0] if "-" in filename else os.path.splitext(filename)[0]

    # Locate cached file
    expected = os.path.join(docs_dir, f"{doc_id}__{filename}")
    if not os.path.isfile(expected):
        matches = glob.glob(os.path.join(docs_dir, f"{doc_id}__*"))
        expected = matches[0] if matches else ""

    if expected and (os.path.islink(expected)
                     or not os.path.realpath(expected).startswith(os.path.realpath(docs_dir) + os.sep)):
        expected = ""  # a symlink or a file outside the PBC folder is not a received document
    if not expected or not os.path.isfile(expected):
        return {
            "document_id": doc_id,
            "type": doc_type,
            "pids": [],
            "names": [],
            "ibans": [],
            "addresses": [],
            "amounts": [],
            "quotes": [{"field": "parse_note", "text": f"file_not_found_in_cache: {filename}", "loc": "cache"}],
            "_role_facts": [],
        }

    ext = os.path.splitext(expected)[1].lower()
    try:
        if ext in (".html", ".htm"):
            lines = parse_html_file(expected)
            return extract_from_lines(doc_id, doc_type, lines, records, is_pdf=False)
        elif ext == ".csv":
            return extract_from_csv(doc_id, doc_type, expected, records)
        elif ext == ".pdf":
            lines, is_image_only = parse_pdf_file(expected)
            res = extract_from_lines(doc_id, doc_type, lines, records, is_pdf=True)
            if is_image_only:
                res["quotes"].append(
                    {
                        "field": "parse_note",
                        "text": "image_only_pdf (no embedded text layer; OCR or optional AI adapter required)",
                        "loc": "pdf:page1",
                    }
                )
                if ai_adapter is not None:
                    _ai_read(res, expected, ai_adapter)
            return res
        elif ext in (".jpg", ".jpeg", ".png") and ai_adapter is not None:
            res = {"document_id": doc_id, "type": doc_type, "pids": [], "names": [], "ibans": [], "addresses": [],
                   "amounts": [], "quotes": [], "_role_facts": []}
            _ai_read(res, expected, ai_adapter)
            return res
    except Exception as exc:
        return {
            "document_id": doc_id,
            "type": doc_type,
            "pids": [],
            "names": [],
            "ibans": [],
            "addresses": [],
            "amounts": [],
            "quotes": [
                {
                    "field": "parse_error",
                    "text": f"corrupted_or_unreadable_file ({ext}): {exc}",
                    "loc": "file",
                }
            ],
            "_role_facts": [],
        }
    return {
        "document_id": doc_id,
        "type": doc_type,
        "pids": [],
        "names": [],
        "ibans": [],
        "addresses": [],
        "amounts": [],
        "quotes": [
            {
                "field": "parse_note",
                "text": f"binary_or_image_file ({ext}; requires OCR or optional AI adapter)",
                "loc": "file",
            }
        ],
        "_role_facts": [],
    }


# ---------------------------------------------------------------------------
# Fellegi-Sunter Likelihood-Ratio Linkage
# ---------------------------------------------------------------------------


def llr_weight(m_prob: float, u_prob: float) -> float:
    u_safe = max(u_prob, 1e-6)
    return round(math.log2(m_prob / u_safe), 2)


def llr_to_posterior(llr: float, prior: float = 0.01) -> float:
    prior_odds = prior / (1.0 - prior)
    post_odds = prior_odds * (2.0 ** llr)
    return round(post_odds / (1.0 + post_odds), 4)


def build_cross_doc_index(
    all_tx_docs: Dict[str, List[Dict[str, Any]]],
    records: CompanyRecords,
) -> Dict[str, Any]:
    """Index persons, accounts, addresses, and emergency contacts across all PBC docs."""
    idx: Dict[str, Any] = {
        "person_roles": {},   # norm_name -> list of (tx_id, doc_id, doc_type, role, owner_pid, raw)
        "accounts": {},       # acct -> list of (tx_id, doc_id, doc_type, role, owner_pid, holder_name)
        "addresses": {},      # norm_addr -> list of (tx_id, doc_id, doc_type, role, owner_pid, label)
    }

    for tx_id, docs in all_tx_docs.items():
        for d in docs:
            doc_id = d["document_id"]
            doc_type = d["type"]
            # Infer primary employee pid for personnel_file / payslip / claim_form
            primary_pid = ""
            if doc_type in ("personnel_file", "payslip", "claim_form", "bank_change_history"):
                if d["pids"]:
                    # Prefer pid from Employee/Person ID line if personnel_file
                    for rf in d.get("_role_facts", []):
                        if rf["role"] in ("employee", "claimant"):
                            m = PID_RE.search(rf.get("raw", ""))
                            if m:
                                primary_pid = m.group(0)
                    if not primary_pid:
                        # Look for pid in filename or first pid not manager
                        for q in d.get("quotes", []):
                            if q["field"] in ("employee", "claimant"):
                                s_list = records.staff_by_name.get(norm_str(clean_person_value(q["text"])), [])
                                if s_list:
                                    primary_pid = s_list[0]["Person ID"]
                                    break
                    if not primary_pid:
                        primary_pid = d["pids"][0]

            holder_name = ""
            for rf in d.get("_role_facts", []):
                if rf["role"] in ("account_holder", "payee_name", "entity", "employee", "claimant"):
                    holder_name = rf["value"]
                    break

            for rf in d.get("_role_facts", []):
                role = rf["role"]
                val = rf["value"]
                if role in (
                    "shareholder", "member", "partner", "owner", "beneficial_owner",
                    "director", "manager", "officer",
                    "emergency_contact", "account_holder", "payee_name",
                    "beneficiary_name", "employee", "claimant", "signatory",
                ):
                    n = norm_str(val)
                    if n and not is_boilerplate(val):
                        idx["person_roles"].setdefault(n, []).append(
                            {
                                "tx_id": tx_id,
                                "doc_id": doc_id,
                                "doc_type": doc_type,
                                "role": role,
                                "owner_pid": primary_pid,
                                "raw": val,
                            }
                        )
                elif role in (
                    "payroll_account", "reimbursed_to_account", "reimbursement_account",
                    "paid_to_account", "beneficiary_account", "account", "remittance_account",
                ):
                    if val not in records.company_cash_accts:
                        idx["accounts"].setdefault(val, []).append(
                            {
                                "tx_id": tx_id,
                                "doc_id": doc_id,
                                "doc_type": doc_type,
                                "role": role,
                                "owner_pid": primary_pid,
                                "holder": holder_name,
                            }
                        )
                elif role in (
                    "home_address", "registered_address", "holder_address",
                    "payee_address", "emergency_contact_address",
                ):
                    na = norm_addr(val)
                    if na and na not in records.company_hq_addrs:
                        idx["addresses"].setdefault(na, []).append(
                            {
                                "tx_id": tx_id,
                                "doc_id": doc_id,
                                "doc_type": doc_type,
                                "role": role,
                                "owner_pid": primary_pid,
                                "person": rf.get("person", holder_name),
                                "raw": val,
                            }
                        )
    return idx


def link_tx_documents(
    tx_id: str,
    docs: List[Dict[str, Any]],
    records: CompanyRecords,
    cross_idx: Dict[str, Any],
) -> List[Dict[str, Any]]:
    links: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, str, str, str]] = set()

    n_staff = max(len(records.staff_by_pid), 100)
    n_sup = max(len(records.suppliers_by_id), 100)

    def add_link(link: Dict[str, Any]) -> None:
        key = (
            link["link_type"],
            link["source_doc"],
            link["source_value"],
            f"{link['target_id']}:{link.get('target_ref', '')}",
        )
        if key not in seen_keys:
            seen_keys.add(key)
            links.append(link)

    # Collect suppliers mentioned in this TX for disclosure lookup
    tx_suppliers: Dict[str, Tuple[str, str]] = {}  # sup_id -> (doc_id, sup_name)

    for d in docs:
        doc_id = d["document_id"]
        doc_type = d["type"]

        # 1. Exact PID -> staff-directory.csv
        for pid in d["pids"]:
            st = records.staff_by_pid.get(pid)
            if st:
                w = llr_weight(0.999, 1.0 / n_staff)
                add_link(
                    {
                        "link_type": "staff_pid",
                        "source_doc": doc_id,
                        "source_field": "pid",
                        "source_value": pid,
                        "target_type": "staff",
                        "target_id": pid,
                        "target_name": st["Name"],
                        "target_ref": "records/company/staff-directory.csv",
                        "llr": w,
                        "posterior": llr_to_posterior(w),
                        "features": [f"exact_pid:{pid}"],
                        "detail": f"{st['Name']} ({pid}, {st.get('Title','')}, {st.get('Department','')})",
                    }
                )

        # 2. Names -> staff-directory.csv, supplier-list.csv, disclosures, and cross-doc index
        for rf in d.get("_role_facts", []):
            role = rf["role"]
            val = rf["value"]
            n_val = norm_str(val)

            # 2a. Exact staff name match (for roles where PID might not be printed)
            if role in (
                "shareholder", "member", "partner", "owner", "beneficial_owner",
                "director", "manager", "officer", "emergency_contact",
                "account_holder", "payee_name", "beneficiary_name", "signatory",
                "employee", "claimant",
            ):
                staff_hits = records.staff_by_name.get(n_val, [])
                for st in staff_hits:
                    w = llr_weight(0.98, 1.0 / n_staff)
                    add_link(
                        {
                            "link_type": "staff_name",
                            "source_doc": doc_id,
                            "source_field": role,
                            "source_value": val,
                            "target_type": "staff",
                            "target_id": st["Person ID"],
                            "target_name": st["Name"],
                            "target_ref": "records/company/staff-directory.csv",
                            "llr": w,
                            "posterior": llr_to_posterior(w),
                            "features": [f"exact_name:{n_val}", f"doc_role:{role}"],
                            "detail": f"{val} ({role} in {doc_type}) matches staff {st['Name']} ({st['Person ID']}, {st.get('Title','')})",
                        }
                    )

                # 2b. Non-employee person in key ownership/beneficiary role:
                # Check cross-document linkage (e.g. Cambar Agency member Felix Y. Greenbrook -> emergency contact of Kofi p-00197!)
                if not staff_hits and not looks_like_org(val):
                    other_hits = cross_idx["person_roles"].get(n_val, [])
                    for oh in other_hits:
                        if oh["doc_id"] == doc_id:
                            continue
                        # Avoid trivial same-TX repetition between payee_setup/account_holder/registry_extract
                        if oh["tx_id"] == tx_id and {role, oh["role"]}.issubset(
                            {"payee_name", "account_holder", "beneficiary_name", "shareholder", "member", "director", "manager"}
                        ):
                            continue
                        # High-value cross-document bridge (e.g. member/shareholder <-> emergency_contact)
                        w = llr_weight(0.98, 1.0 / 1000.0)
                        owner_pid = oh.get("owner_pid", "")
                        owner_name = (
                            records.staff_by_pid[owner_pid]["Name"]
                            if owner_pid in records.staff_by_pid
                            else oh.get("raw", "")
                        )
                        target_id = owner_pid if owner_pid else oh["doc_id"]
                        add_link(
                            {
                                "link_type": "cross_doc_person",
                                "source_doc": doc_id,
                                "source_field": role,
                                "source_value": val,
                                "target_type": "staff" if owner_pid else "pbc_doc",
                                "target_id": target_id,
                                "target_name": owner_name,
                                "target_ref": f"{oh['doc_id']} ({oh['tx_id']})",
                                "llr": w,
                                "posterior": llr_to_posterior(w),
                                "features": [
                                    f"exact_name:{n_val}",
                                    f"role_bridge:{role}->{oh['role']}",
                                ],
                                "detail": (
                                    f"{val} ({role} in {doc_type}) matches {oh['role']} "
                                    f"of {owner_name} ({owner_pid}) in {oh['doc_id']} ({oh['tx_id']})"
                                    if owner_pid
                                    else f"{val} ({role} in {doc_type}) also appears as {oh['role']} in {oh['doc_id']} ({oh['tx_id']})"
                                ),
                            }
                        )

                    # 2c. Surname-only weak linkage against staff-directory (for possible relatives)
                    parts = val.split()
                    if len(parts) >= 2 and role in (
                        "shareholder", "member", "partner", "owner", "beneficial_owner",
                        "director", "manager", "officer", "account_holder", "beneficiary_name",
                    ):
                        surname = norm_str(parts[-1])
                        s_hits = records.staff_by_surname.get(surname, [])
                        if 0 < len(s_hits) <= 5:
                            u_sur = len(s_hits) / float(n_staff)
                            w_sur = llr_weight(0.25, u_sur)
                            if w_sur > 2.0:
                                for st in s_hits:
                                    add_link(
                                        {
                                            "link_type": "surname_candidate",
                                            "source_doc": doc_id,
                                            "source_field": role,
                                            "source_value": val,
                                            "target_type": "staff",
                                            "target_id": st["Person ID"],
                                            "target_name": st["Name"],
                                            "target_ref": "records/company/staff-directory.csv",
                                            "llr": w_sur,
                                            "posterior": llr_to_posterior(w_sur, prior=0.005),
                                            "features": [f"surname_only:{surname}", f"surname_freq:{len(s_hits)}/{n_staff}"],
                                            "detail": f"Surname match only (verify address/relationship): {val} ({role}) vs {st['Name']} ({st['Person ID']})",
                                        }
                                    )

            # 2d. Supplier name match
            if role in ("entity", "supplier", "account_holder", "payee_name", "beneficiary_name"):
                sup = records.suppliers_by_name.get(n_val)
                if sup:
                    sid = sup["Supplier ID"]
                    tx_suppliers[sid] = (doc_id, sup["Name"])
                    w = llr_weight(0.98, 1.0 / n_sup)
                    add_link(
                        {
                            "link_type": "supplier_match",
                            "source_doc": doc_id,
                            "source_field": role,
                            "source_value": val,
                            "target_type": "supplier",
                            "target_id": sid,
                            "target_name": sup["Name"],
                            "target_ref": "records/company/supplier-list.csv",
                            "llr": w,
                            "posterior": llr_to_posterior(w),
                            "features": [f"exact_supplier_name:{n_val}"],
                            "detail": f"{sup['Name']} ({sid}, {sup.get('Category','')}, {sup.get('City','')})",
                        }
                    )

            # 2e. Cross-document account linkage
            if role in (
                "payroll_account", "reimbursed_to_account", "reimbursement_account",
                "paid_to_account", "beneficiary_account", "account", "remittance_account",
            ):
                if val not in records.company_cash_accts:
                    for oh in cross_idx["accounts"].get(val, []):
                        if oh["tx_id"] == tx_id and oh["doc_id"] == doc_id:
                            continue
                        if oh["tx_id"] == tx_id:
                            continue  # Same TX routinely repeats account across payslip/payee_setup/account_holder
                        w = llr_weight(0.99, 1.0 / 1000.0)
                        owner_pid = oh.get("owner_pid", "")
                        owner_name = (
                            records.staff_by_pid[owner_pid]["Name"]
                            if owner_pid in records.staff_by_pid
                            else oh.get("holder", "")
                        )
                        add_link(
                            {
                                "link_type": "cross_doc_account",
                                "source_doc": doc_id,
                                "source_field": role,
                                "source_value": val,
                                "target_type": "staff" if owner_pid else "pbc_doc",
                                "target_id": owner_pid if owner_pid else oh["doc_id"],
                                "target_name": owner_name,
                                "target_ref": f"{oh['doc_id']} ({oh['tx_id']})",
                                "llr": w,
                                "posterior": llr_to_posterior(w),
                                "features": [f"exact_account:{val}"],
                                "detail": f"Account {val} shared with {oh['doc_type']} ({oh['tx_id']}, {owner_name or oh['doc_id']})",
                            }
                        )

            # 2f. Cross-document address linkage (non-HQ)
            if role in (
                "home_address", "registered_address", "holder_address",
                "payee_address", "emergency_contact_address",
            ):
                na = norm_addr(val)
                if na and na not in records.company_hq_addrs:
                    for oh in cross_idx["addresses"].get(na, []):
                        if oh["tx_id"] == tx_id:
                            continue
                        w = llr_weight(0.95, 1.0 / 500.0)
                        owner_pid = oh.get("owner_pid", "")
                        owner_name = (
                            records.staff_by_pid[owner_pid]["Name"]
                            if owner_pid in records.staff_by_pid
                            else oh.get("person", "")
                        )
                        add_link(
                            {
                                "link_type": "cross_doc_address",
                                "source_doc": doc_id,
                                "source_field": role,
                                "source_value": val,
                                "target_type": "staff" if owner_pid else "pbc_doc",
                                "target_id": owner_pid if owner_pid else oh["doc_id"],
                                "target_name": owner_name,
                                "target_ref": f"{oh['doc_id']} ({oh['tx_id']})",
                                "llr": w,
                                "posterior": llr_to_posterior(w),
                                "features": [f"exact_address:{na}"],
                                "detail": f"Address '{val}' shared with {oh['role']} ({owner_name}) in {oh['doc_id']} ({oh['tx_id']})",
                            }
                        )

    # 3. Disclosures check for any supplier matched in this TX
    for sid, (doc_id, sup_name) in tx_suppliers.items():
        for disc in records.disclosures:
            if disc.get("Supplier ID", "").strip() == sid or norm_str(disc.get("Supplier", "")) == norm_str(sup_name):
                emp_str = disc.get("Employee", "")
                pm = PID_RE.search(emp_str)
                ep = pm.group(0) if pm else ""
                w = llr_weight(0.99, 1.0 / n_sup)
                add_link(
                    {
                        "link_type": "disclosed_interest",
                        "source_doc": doc_id,
                        "source_field": "supplier",
                        "source_value": f"{sup_name} ({sid})",
                        "target_type": "disclosure",
                        "target_id": ep or emp_str,
                        "target_name": clean_person_value(emp_str),
                        "target_ref": "records/disclosures/all.csv",
                        "llr": w,
                        "posterior": llr_to_posterior(w),
                        "features": [f"disclosed_supplier:{sid}", f"filed_on:{disc.get('Filed on','')}"],
                        "detail": f"Disclosed interest: {emp_str} -> {sup_name} ({sid}), nature='{disc.get('Nature','')}', filed {disc.get('Filed on','')}",
                    }
                )

    # Sort links by LLR descending
    links.sort(key=lambda x: (-x["llr"], x["link_type"], x["target_id"]))
    return links


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------


def run_extraction(
    dataset: str,
    cache_dir: str,
    records_dir: Optional[str],
    records_zip: Optional[str],
    out_dir: str,
    tx_filter: Optional[Set[str]] = None,
    ai_adapter: Optional[OptionalAIAdapter] = None,
) -> Dict[str, Any]:
    pbc_dir = os.path.join(cache_dir, "pbc")
    docs_dir = os.path.join(cache_dir, "docs")
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.isdir(pbc_dir):
        sys.stderr.write(f"WARN: PBC responses directory not found (no documents yet): {pbc_dir}\n")
        return {}

    records = CompanyRecords()
    records.load(records_dir, records_zip)

    pbc_files = sorted(glob.glob(os.path.join(pbc_dir, "*.json")))
    pbc_payloads: Dict[str, Dict[str, Any]] = {}
    all_tx_docs: Dict[str, List[Dict[str, Any]]] = {}

    # Pass 1: extract entities from all cached PBC documents (needed for cross-doc linkage)
    for pf in pbc_files:
        tx_id = os.path.basename(pf).replace(".json", "")
        try:
            with open(pf, "r", encoding="utf-8", errors="replace") as f:
                payload = json.load(f)
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"WARN: skipping corrupted PBC JSON {pf}: {exc}\n")
            continue
        if not isinstance(payload, dict):
            sys.stderr.write(f"WARN: skipping non-object PBC JSON {pf}\n")
            continue
        pbc_payloads[tx_id] = payload
        extracted_docs: List[Dict[str, Any]] = []
        raw_docs = payload.get("documents", [])
        if not isinstance(raw_docs, list):
            raw_docs = []
        for doc_meta in raw_docs:
            if isinstance(doc_meta, dict):
                extracted_docs.append(extract_document(doc_meta, docs_dir, records, ai_adapter))
        all_tx_docs[tx_id] = extracted_docs

    # Build cross-document index across all cached TX_IDs
    cross_idx = build_cross_doc_index(all_tx_docs, records)

    os.makedirs(out_dir, exist_ok=True)
    summary: Dict[str, Any] = {}

    # Pass 2: link & write output JSON per TX_ID
    for tx_id, payload in sorted(pbc_payloads.items()):
        if tx_filter and tx_id not in tx_filter:
            continue
        docs = all_tx_docs[tx_id]
        links = link_tx_documents(tx_id, docs, records, cross_idx)

        # Strip internal _role_facts before writing the public schema
        public_docs: List[Dict[str, Any]] = []
        for d in docs:
            public_docs.append(
                {
                    "document_id": d["document_id"],
                    "type": d["type"],
                    "pids": d["pids"],
                    "names": d["names"],
                    "ibans": d["ibans"],
                    "addresses": d["addresses"],
                    "amounts": d["amounts"],
                    "quotes": d["quotes"],
                }
            )

        out_obj = {
            "tx_id": tx_id,
            "documents": public_docs,
            "unavailable": payload.get("unavailable", []),
            "links": links,
        }

        out_path = os.path.join(out_dir, f"{tx_id}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(out_obj, f, indent=2, ensure_ascii=False)

        summary[tx_id] = {
            "out_path": out_path,
            "doc_count": len(public_docs),
            "unavailable_count": len(out_obj["unavailable"]),
            "link_count": len(links),
        }

    return summary


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cortea_fraud_agent entities",
        description="Deterministic PBC document entity extractor and Fellegi-Sunter linker",
    )
    ap.add_argument("--pbc", required=True, help="PBC documents folder: pbc/<TX_ID>.json and docs/<doc_id>__<file>")
    ap.add_argument("--records", required=True, help="Company records folder (records/)")
    ap.add_argument("--out", required=True, help="Output folder for <TX_ID>.json")
    ap.add_argument("--tx-id", action="extend", nargs="+", default=None,
                    help="Only write these TX_IDs (all received documents are still indexed for linkage)")
    ap.add_argument("--ai", default=None, metavar="gemini",
                    help="optional: read scans and photos with an AI module (off by default; gemini needs GEMINI_API_KEY)")
    args = ap.parse_args(argv)
    ai_adapter = None
    if args.ai:
        from .ai_adapter import load as load_ai
        try:
            ai_adapter = load_ai(args.ai)
        except RuntimeError as exc:
            sys.stderr.write("%s\n" % exc)
            return 2
    summary = run_extraction(
        dataset=os.path.basename(os.path.abspath(args.pbc)),
        cache_dir=args.pbc,
        records_dir=args.records,
        records_zip=None,
        out_dir=args.out,
        tx_filter=set(args.tx_id) if args.tx_id else None,
        ai_adapter=ai_adapter,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
