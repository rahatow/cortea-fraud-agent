#!/usr/bin/env python3
"""Optional assistant for the working papers: draft PBC letter, draft memo, questions about the engagement.

Off by default: enabled only when GEMINI_API_KEY (or GOOGLE_API_KEY) is set in the environment; never reads files
for keys. Uses Google Gemini (see ai_gemini.py, `store: false`). Every answer comes with citations; a deterministic
verifier checks each citation (the entry, records file or PBC document exists and the quote, 15 characters or more,
is in it) and rejects IDs in the text that do not exist. The text is a draft; the auditor decides.

    python3 -m cortea_fraud_agent.assistant --status        -> {"enabled", "model", "reason"}
    python3 -m cortea_fraud_agent.assistant --json < req    -> {"kind", "text", "citations", "verified", "rejected", "model"}

Request: {"kind": "pbc_letter"|"memo"|"ask", "engagement": <engagement.json>, "pbc_cache": <PBC folder>,
"ledger": <ledger.csv>, "records": <records/>, "finding_id": "F-003"|null, "question": str|null}.
`serve` calls it when CORTEA_ASSIST_CMD names it or this module is installed, and checks the citations again.
"""

import argparse
import csv
import glob
import html
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))

from . import ai_gemini as gemini_adapter  # noqa: E402

# ledger.csv and records/ given by the caller (serve); found next to the engagement otherwise
_SOURCES = {"ledger": None, "records": None}

DEFAULT_MODEL = gemini_adapter.DEFAULT_MODEL
DEFAULT_API_URL = gemini_adapter.DEFAULT_API_URL
DEFAULT_TIMEOUT = gemini_adapter.DEFAULT_TIMEOUT

VALID_KINDS = ("pbc_letter", "memo", "ask")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_MISSING_KEY = 2

MIN_QUOTE_LEN = 15

DISABLED_REASON = "GEMINI_API_KEY not set (optional AI assistant disabled by default)"
ENABLED_REASON = "GEMINI_API_KEY configured (optional AI assistant enabled)"

RE_GJ_ID = re.compile(r"\bGJ-\d{4}-\d{4,10}\b")
RE_FINDING_ID = re.compile(r"\bF-\d{3}\b")
RE_PERSON_ID = re.compile(r"\bp-\d{5}\b")
RE_DATE_MDY = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")

ASSISTANT_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["ref", "quote"],
            },
        },
    },
    "required": ["text", "citations"],
}


def get_status(
    model: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Return status JSON dict. NEVER reads .env; inspects env/os.environ only."""
    source = os.environ if env is None else env
    key = (source.get("GEMINI_API_KEY") or source.get("GOOGLE_API_KEY") or "").strip()
    resolved_model = gemini_adapter.resolve_model(model=model, env=source)
    if key:
        return {
            "enabled": True,
            "model": resolved_model,
            "reason": ENABLED_REASON,
        }
    return {
        "enabled": False,
        "model": resolved_model,
        "reason": DISABLED_REASON,
    }


def _repo_root_from_engagement(engagement_path: str) -> str:
    """Best-effort repository root discovery from engagement.json path or this script."""
    abs_eng = os.path.abspath(engagement_path) if engagement_path else ""
    cur = os.path.dirname(abs_eng) if abs_eng else _THIS_DIR
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "data")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.dirname(_THIS_DIR)


def _infer_dataset(
    engagement_path: str,
    engagement_data: Optional[Dict[str, Any]] = None,
    dataset: Optional[str] = None,
) -> str:
    if dataset and dataset.strip():
        return dataset.strip()
    if engagement_data and isinstance(engagement_data.get("engagement"), dict):
        eng_id = str(engagement_data["engagement"].get("id") or "").lower()
        if "practice" in eng_id:
            return "practice"
        if "final" in eng_id:
            return "final"
    if engagement_path:
        parts = os.path.normpath(engagement_path).split(os.sep)
        for idx, part in enumerate(parts):
            if part == "out" and idx + 1 < len(parts):
                return parts[idx + 1]
    return "practice"


def _resolve_ledger_path(
    engagement_path: str,
    dataset: str,
    ledger_path: Optional[str] = None,
) -> Optional[str]:
    ledger_path = ledger_path or _SOURCES["ledger"]
    if ledger_path and os.path.isfile(ledger_path):
        return ledger_path
    root = _repo_root_from_engagement(engagement_path)
    candidates = [
        os.path.join(root, "data", dataset, "ledger.csv"),
        os.path.join(root, "sample", "ledger.csv"),
        os.path.join(os.path.dirname(os.path.abspath(engagement_path)), "ledger.csv")
        if engagement_path
        else "",
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    return None


def _resolve_records_dir(
    engagement_path: str,
    dataset: str,
    records_dir: Optional[str] = None,
) -> Optional[str]:
    records_dir = records_dir or _SOURCES["records"]
    if records_dir and os.path.isdir(records_dir):
        return records_dir
    root = _repo_root_from_engagement(engagement_path)
    candidates = [
        os.path.join(root, "data", dataset, "records"),
        os.path.join(root, "sample", "records"),
        os.path.join(os.path.dirname(os.path.abspath(engagement_path)), "records")
        if engagement_path
        else "",
    ]
    for cand in candidates:
        if cand and os.path.isdir(cand):
            return cand
    return None


def _candidate_pbc_docs_dirs(pbc_cache_dir: Optional[str], dataset: str) -> List[str]:
    dirs: List[str] = []
    if pbc_cache_dir:
        for sub in (
            os.path.join(pbc_cache_dir, "docs"),
            os.path.join(pbc_cache_dir, dataset, "docs"),
            pbc_cache_dir,
        ):
            if os.path.isdir(sub) and sub not in dirs:
                dirs.append(sub)
    return dirs


def _find_pbc_requests_log(
    pbc_cache_dir: Optional[str],
    dataset: str,
) -> Optional[str]:
    if not pbc_cache_dir:
        return None
    for cand in (
        os.path.join(pbc_cache_dir, "requests.jsonl"),
        os.path.join(pbc_cache_dir, dataset, "requests.jsonl"),
    ):
        if os.path.isfile(cand):
            return cand
    return None


def _find_pbc_doc_file(
    doc_id: str,
    pbc_cache_dir: Optional[str],
    dataset: str,
) -> Optional[str]:
    if not doc_id:
        return None
    if doc_id == "requests.jsonl":
        return _find_pbc_requests_log(pbc_cache_dir, dataset)
    if not doc_id.startswith("doc-"):
        return None
    for d in _candidate_pbc_docs_dirs(pbc_cache_dir, dataset):
        matches = sorted(glob.glob(os.path.join(d, doc_id + "__*")))
        for m in matches:
            if os.path.isfile(m):
                return m
    return None


def extract_document_text(file_path: str) -> str:
    """Deterministically extract plain text from HTML, CSV, TXT, JSON, or PDF."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext in (".html", ".htm"):
        with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
        cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = html.unescape(cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()
    if ext in (".csv", ".txt", ".json", ".jsonl", ".md", ".log"):
        with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    if ext == ".pdf":
        try:
            proc = subprocess.run(
                ["pdftotext", file_path, "-"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass
        with open(file_path, "rb") as fh:
            raw_bytes = fh.read()
        chunks = re.findall(rb"[ -~]{4,}", raw_bytes)
        return " ".join(c.decode("ascii", errors="ignore") for c in chunks)
    # Fallback for unknown text-like files
    with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _normalize_soft(text: str) -> str:
    # Remove thousands commas between digits, then normalize CSV/label punctuation
    s = re.sub(r"(?<=\d),(?=\d)", "", text or "")
    s = re.sub(r"[,;:|\"']+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _quote_matches(quote: str, source_text: str) -> bool:
    """Deterministic substring verification (case-insensitive whitespace-normalized verbatim match)."""
    if not quote or not source_text:
        return False
    if len(quote.strip()) < MIN_QUOTE_LEN:
        return False
    q_norm = _normalize_ws(quote)
    if len(q_norm) < MIN_QUOTE_LEN:
        return False
    src_norm = _normalize_ws(source_text)
    return q_norm in src_norm


def _load_ledger_entries(
    ledger_path: Optional[str],
    target_ids: Set[str],
) -> Dict[str, List[Dict[str, str]]]:
    """Fast scan of ledger.csv for only the requested GJ-* entry IDs."""
    result: Dict[str, List[Dict[str, str]]] = {}
    if not ledger_path or not os.path.isfile(ledger_path) or not target_ids:
        return result
    with open(ledger_path, "r", encoding="utf-8", errors="replace") as fh:
        header_line = fh.readline()
        if not header_line:
            return result
        headers = next(csv.reader([header_line]))
        for raw_line in fh:
            entry_id = raw_line.split(",", 1)[0].strip().strip('"')
            if entry_id in target_ids:
                row_vals = next(csv.reader([raw_line]))
                row_dict: Dict[str, str] = {}
                for idx, h in enumerate(headers):
                    row_dict[h] = row_vals[idx] if idx < len(row_vals) else ""
                result.setdefault(entry_id, []).append(row_dict)
    return result


def _format_ledger_entry_text(entry_id: str, rows: List[Dict[str, str]]) -> str:
    """Build searchable text representation of a ledger entry's rows."""
    parts: List[str] = [entry_id]
    for row in rows:
        pdate = row.get("Posting date", "")
        m = RE_DATE_MDY.match(pdate.strip())
        iso_date = "{}-{}-{}".format(m.group(3), m.group(1), m.group(2)) if m else ""
        for k in (
            "Posting date",
            "Source",
            "Document number",
            "Memo",
            "Account",
            "Debit",
            "Credit",
            "Preparer",
            "Approver",
            "Status",
            "Company",
            "Preparer ID",
            "Approver ID",
        ):
            val = row.get(k, "")
            if val:
                parts.append(val)
        if iso_date:
            parts.append(iso_date)
    return " | ".join(parts)


def _collect_engagement_ids(
    engagement_data: Dict[str, Any],
) -> Tuple[Set[str], Set[str], Dict[str, List[str]]]:
    """Collect all valid GJ-* IDs, F-* IDs, and per-entry evidence strings from engagement.json."""
    raw_json = json.dumps(engagement_data, ensure_ascii=False)
    gj_ids: Set[str] = set(RE_GJ_ID.findall(raw_json))
    finding_ids: Set[str] = set()
    entry_evidence: Dict[str, List[str]] = {}

    for finding in engagement_data.get("findings") or []:
        if not isinstance(finding, dict):
            continue
        fid = finding.get("id")
        if isinstance(fid, str) and fid:
            finding_ids.add(fid)
        for ev in finding.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            ref = str(ev.get("ref") or "")
            if ref.startswith("ledger:"):
                eid = ref[len("ledger:"):].strip()
                gj_ids.add(eid)
                snippet = " ".join(
                    str(x)
                    for x in (eid, ev.get("quote") or "", ev.get("loc") or "")
                    if x
                )
                entry_evidence.setdefault(eid, []).append(snippet)

    return gj_ids, finding_ids, entry_evidence


def verify_citations(
    citations: Any,
    engagement_path: str,
    pbc_cache_dir: Optional[str],
    ledger_path: Optional[str] = None,
    records_dir: Optional[str] = None,
    text: Optional[str] = None,
    dataset: Optional[str] = None,
) -> Tuple[bool, List[str]]:
    """Deterministic fact verifier.

    Returns (verified, rejected):
      - verified is True ONLY if len(citations) >= 1, EVERY citation resolves to
        a real local source AND its quote matches that source, AND no GJ-*/F-* ID
        mentioned in `text` is absent from engagement.json.
    """
    rejected: List[str] = []

    if not engagement_path or not os.path.isfile(engagement_path):
        return False, ["Engagement file not found: {}".format(engagement_path)]

    try:
        with open(engagement_path, "r", encoding="utf-8") as fh:
            engagement_data = json.load(fh)
    except Exception as exc:
        return False, ["Failed to load engagement.json: {}".format(exc)]

    ds = _infer_dataset(engagement_path, engagement_data, dataset=dataset)
    resolved_ledger = _resolve_ledger_path(engagement_path, ds, ledger_path=ledger_path)
    resolved_records = _resolve_records_dir(engagement_path, ds, records_dir=records_dir)

    known_gj_ids, known_finding_ids, entry_evidence = _collect_engagement_ids(engagement_data)

    if not isinstance(citations, list) or len(citations) < 1:
        rejected.append("No citations provided (at least 1 verified citation is required)")
        citations_list: List[Any] = []
    else:
        citations_list = citations

    # Pre-scan ledger.csv once for all cited ledger:GJ-* entries
    cited_ledger_ids: Set[str] = set()
    for item in citations_list:
        if isinstance(item, dict):
            ref = str(item.get("ref") or "").strip()
            if ref.startswith("ledger:"):
                cited_ledger_ids.add(ref[len("ledger:"):].strip())
    ledger_rows_map = _load_ledger_entries(resolved_ledger, cited_ledger_ids)

    # Cache extracted PBC docs and record files within this verification call
    pbc_text_cache: Dict[str, Optional[str]] = {}
    record_lines_cache: Dict[str, Optional[List[str]]] = {}

    for idx, item in enumerate(citations_list):
        if not isinstance(item, dict):
            rejected.append("Citation #{} is not an object".format(idx + 1))
            continue
        ref = str(item.get("ref") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not ref:
            rejected.append("Citation #{} missing ref".format(idx + 1))
            continue
        if len(quote) < MIN_QUOTE_LEN:
            rejected.append(
                "Citation {} has quote shorter than {} chars ({!r})".format(
                    ref, MIN_QUOTE_LEN, quote
                )
            )
            continue

        if ref.startswith("ledger:"):
            entry_id = ref[len("ledger:"):].strip()
            in_engagement = entry_id in known_gj_ids
            rows = ledger_rows_map.get(entry_id) or []
            if not in_engagement and not rows:
                rejected.append(
                    "Unverified ledger ref {}: entry ID not found in engagement.json or ledger.csv".format(
                        ref
                    )
                )
                continue
            source_parts: List[str] = []
            if rows:
                source_parts.append(_format_ledger_entry_text(entry_id, rows))
            if entry_id in entry_evidence:
                source_parts.extend(entry_evidence[entry_id])
            source_blob = "\n".join(source_parts)
            if not _quote_matches(quote, source_blob):
                rejected.append(
                    "Mismatched quote for {}: quote {!r} not found in ledger entry".format(
                        ref, quote[:120]
                    )
                )

        elif ref.startswith("records:"):
            spec = ref[len("records:"):].strip()
            line_no: Optional[int] = None
            if "#" in spec:
                rel_path, line_str = spec.rsplit("#", 1)
                if not line_str.isdigit():
                    rejected.append("Invalid line number in records ref {}".format(ref))
                    continue
                line_no = int(line_str)
            else:
                rel_path = spec

            rel_path = rel_path.lstrip("/")
            if not rel_path or ".." in rel_path.split("/"):
                rejected.append("Invalid records path in ref {}".format(ref))
                continue
            if not resolved_records:
                rejected.append(
                    "Unverified records ref {}: records directory not found".format(ref)
                )
                continue

            full_path = os.path.realpath(os.path.join(resolved_records, rel_path))  # symlinks resolved first
            base_abs = os.path.realpath(resolved_records)
            if not (full_path == base_abs or full_path.startswith(base_abs + os.sep)):
                rejected.append("Records path escapes records directory: {}".format(ref))
                continue

            if full_path not in record_lines_cache:
                if os.path.isfile(full_path):
                    with open(full_path, "r", encoding="utf-8", errors="replace") as fh:
                        record_lines_cache[full_path] = fh.read().splitlines()
                else:
                    record_lines_cache[full_path] = None

            lines = record_lines_cache[full_path]
            if lines is None:
                rejected.append("Unverified records ref {}: file not found".format(ref))
                continue

            if line_no is not None:
                if line_no < 1 or line_no > len(lines):
                    rejected.append(
                        "Unverified records ref {}: line {} out of range (1..{})".format(
                            ref, line_no, len(lines)
                        )
                    )
                    continue
                target_text = lines[line_no - 1]
            else:
                target_text = "\n".join(lines)

            if not _quote_matches(quote, target_text):
                rejected.append(
                    "Mismatched quote for {}: quote {!r} not found in record".format(
                        ref, quote[:120]
                    )
                )

        elif ref.startswith("pbc:"):
            doc_id = ref[len("pbc:"):].strip()
            if doc_id not in pbc_text_cache:
                doc_path = _find_pbc_doc_file(doc_id, pbc_cache_dir, ds)
                if doc_path:
                    pbc_text_cache[doc_id] = extract_document_text(doc_path)
                else:
                    pbc_text_cache[doc_id] = None

            doc_text = pbc_text_cache[doc_id]
            if doc_text is None:
                rejected.append(
                    "Unverified pbc ref {}: document not found in pbc_cache".format(ref)
                )
                continue
            if not _quote_matches(quote, doc_text):
                rejected.append(
                    "Mismatched quote for {}: quote {!r} not found in document text".format(
                        ref, quote[:120]
                    )
                )

        else:
            rejected.append(
                "Unsupported citation ref {} (expected ledger:*, records:*, or pbc:*)".format(
                    ref
                )
            )

    # Anti-hallucination check on output text itself
    if text:
        for gj in sorted(set(RE_GJ_ID.findall(text))):
            if gj not in known_gj_ids:
                rejected.append(
                    "Hallucinated GJ ID in text: {} (not in engagement.json)".format(gj)
                )
        for fid in sorted(set(RE_FINDING_ID.findall(text))):
            if fid not in known_finding_ids:
                rejected.append(
                    "Hallucinated finding ID in text: {} (not in engagement.json)".format(fid)
                )

    verified = (len(citations_list) >= 1) and (len(rejected) == 0)
    return verified, rejected


def _find_staff_directory_lines(
    records_dir: Optional[str],
    pids: Set[str],
) -> List[Tuple[str, str]]:
    """Return list of (records:company/staff-directory.csv#<line>, raw_line) for given person IDs."""
    out: List[Tuple[str, str]] = []
    if not records_dir or not pids:
        return out
    staff_path = os.path.join(records_dir, "company", "staff-directory.csv")
    if not os.path.isfile(staff_path):
        return out
    with open(staff_path, "r", encoding="utf-8", errors="replace") as fh:
        for line_no, raw in enumerate(fh, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            first_col = stripped.split(",", 1)[0].strip()
            if first_col in pids:
                out.append(("records:company/staff-directory.csv#{}".format(line_no), stripped))
    return out


def _select_findings_for_ask(
    engagement_data: Dict[str, Any],
    finding_id: Optional[str],
    question: Optional[str],
) -> List[Dict[str, Any]]:
    findings = [f for f in (engagement_data.get("findings") or []) if isinstance(f, dict)]
    if finding_id:
        for f in findings:
            if f.get("id") == finding_id:
                return [f]
        raise ValueError("Finding ID not found in engagement.json: {}".format(finding_id))

    if not question:
        return findings[:3]

    q_lower = question.lower()
    mentioned_fids = set(RE_FINDING_ID.findall(question))
    mentioned_pids = set(RE_PERSON_ID.findall(question))

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for f in findings:
        score = 0
        if f.get("id") in mentioned_fids:
            score += 100
        blob = json.dumps(f, ensure_ascii=False).lower()
        for pid in mentioned_pids:
            if pid in blob:
                score += 50
        for word in re.findall(r"[a-z0-9_-]{4,}", q_lower):
            if word in ("what", "which", "where", "when", "about", "there", "their", "these", "those", "explain", "show", "tell", "finding"):
                continue
            if word in blob:
                score += 2
        if score > 0:
            scored.append((score, f))

    scored.sort(key=lambda x: x[0], reverse=True)
    if scored:
        return [item[1] for item in scored[:3]]
    return findings[:3]


def build_grounded_context(
    kind: str,
    engagement_data: Dict[str, Any],
    engagement_path: str,
    pbc_cache_dir: Optional[str],
    dataset: str,
    finding_id: Optional[str] = None,
    question: Optional[str] = None,
    ledger_path: Optional[str] = None,
    records_dir: Optional[str] = None,
) -> str:
    """Assemble strictly grounded source snippets labeled with exact ref IDs."""
    eng_meta = engagement_data.get("engagement") or {}
    resolved_ledger = _resolve_ledger_path(engagement_path, dataset, ledger_path=ledger_path)
    resolved_records = _resolve_records_dir(engagement_path, dataset, records_dir=records_dir)

    findings = [f for f in (engagement_data.get("findings") or []) if isinstance(f, dict)]
    if kind in ("pbc_letter", "memo"):
        if not finding_id:
            raise ValueError("finding_id is required for kind={!r}".format(kind))
        selected = [f for f in findings if f.get("id") == finding_id]
        if not selected:
            raise ValueError("Finding ID not found in engagement.json: {}".format(finding_id))
    else:
        selected = _select_findings_for_ask(engagement_data, finding_id, question)

    lines: List[str] = []
    lines.append("=== ENGAGEMENT METADATA ===")
    eng_reqs = engagement_data.get("requests") or []
    eng_metrics = engagement_data.get("metrics") or {}
    eng_units = eng_metrics.get("units_spent")
    if eng_units is None:
        eng_units = sum(
            int(r.get("units", 0)) for r in eng_reqs if isinstance(r, dict)
        )
    lines.append(
        "Engagement ID: {id} | Company: {co} | Period: {pf} to {pt} | Total Findings: {nf} | Generated At: {gen}".format(
            id=eng_meta.get("id", ""),
            co=eng_meta.get("company", ""),
            pf=eng_meta.get("period_from", ""),
            pt=eng_meta.get("period_to", ""),
            nf=len(findings),
            gen=eng_meta.get("generated_at", ""),
        )
    )
    lines.append(
        "PBC Requests (engagement.json): {nr} requests, {nu} units spent".format(
            nr=len(eng_reqs),
            nu=eng_units,
        )
    )
    req_log_path = _find_pbc_requests_log(pbc_cache_dir, dataset)
    req_log_lines: List[str] = []
    if req_log_path:
        with open(req_log_path, "r", encoding="utf-8", errors="replace") as fh:
            req_log_lines = [ln.strip() for ln in fh if ln.strip()]
        log_units = 0
        for ln in req_log_lines:
            try:
                log_units += int(json.loads(ln).get("units", 0))
            except Exception:
                pass
        lines.append(
            "PBC Cache Log (pbc:requests.jsonl): {nr} requests logged, {nu} units spent total (includes any waves fetched after engagement.json was generated)".format(
                nr=len(req_log_lines),
                nu=log_units,
            )
        )

    if kind == "ask" and not finding_id:
        lines.append("\n=== FINDINGS OVERVIEW ===")
        for f in findings[:25]:
            ben = f.get("beneficiary") or {}
            ben_str = "{} ({})".format(ben.get("name", ""), ben.get("pid", "")) if ben else "none"
            lines.append(
                "- {id} [{status}] amount={amt} scheme={sch} beneficiary={ben} title={title}".format(
                    id=f.get("id"),
                    status=f.get("status"),
                    amt=f.get("amount"),
                    sch=f.get("scheme"),
                    ben=ben_str,
                    title=f.get("title"),
                )
            )

    # Gather referenced ledger entries, PBC docs, and records for selected findings
    target_gj_ids: List[str] = []
    per_finding_doc_ids: List[List[str]] = []
    target_record_refs: List[str] = []
    target_pids: Set[str] = set()

    for f in selected:
        f_doc_ids: List[str] = []
        lines.append("\n=== FINDING {} ===".format(f.get("id")))
        compact_f = {
            "id": f.get("id"),
            "scheme_id": f.get("scheme_id"),
            "scheme": f.get("scheme"),
            "title": f.get("title"),
            "status": f.get("status"),
            "amount": f.get("amount"),
            "severity": f.get("severity"),
            "beneficiary": f.get("beneficiary"),
            "people": f.get("people"),
            "next_request": f.get("next_request"),
            "checks": f.get("checks"),
            "entry_count": len(f.get("entries") or []),
            "sample_entries": (f.get("entries") or [])[:12],
            "related_entries": (f.get("related_entries") or [])[:8],
        }
        lines.append(json.dumps(compact_f, ensure_ascii=False, indent=2))

        ben = f.get("beneficiary")
        if isinstance(ben, dict) and ben.get("pid"):
            target_pids.add(str(ben["pid"]))
        for p in f.get("people") or []:
            if isinstance(p, dict):
                if p.get("pid"):
                    target_pids.add(str(p["pid"]))
                for r in p.get("refs") or []:
                    if isinstance(r, str):
                        if r.startswith("pbc:"):
                            did = r[4:]
                            if did not in f_doc_ids:
                                f_doc_ids.append(did)
                        elif r.startswith("records:") and r not in target_record_refs:
                            target_record_refs.append(r)

        nr = f.get("next_request")
        if isinstance(nr, dict) and nr.get("tx_id"):
            tx = str(nr["tx_id"])
            if tx not in target_gj_ids:
                target_gj_ids.append(tx)

        for ev in f.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            ref = str(ev.get("ref") or "")
            if ref.startswith("ledger:"):
                eid = ref[7:]
                if eid not in target_gj_ids:
                    target_gj_ids.append(eid)
            elif ref.startswith("pbc:"):
                did = ref[4:]
                if did not in f_doc_ids:
                    f_doc_ids.append(did)
            elif ref.startswith("records:") and ref not in target_record_refs:
                target_record_refs.append(ref)

        for eid in (f.get("entries") or [])[:6]:
            if isinstance(eid, str) and eid not in target_gj_ids:
                target_gj_ids.append(eid)

        per_finding_doc_ids.append(f_doc_ids)

    # Round-robin PBC doc IDs across selected findings so multi-finding asks cover every finding
    target_doc_ids: List[str] = []
    max_len = max((len(lst) for lst in per_finding_doc_ids), default=0)
    for i in range(max_len):
        for lst in per_finding_doc_ids:
            if i < len(lst) and lst[i] not in target_doc_ids:
                target_doc_ids.append(lst[i])

    # Load ledger rows for target GJ IDs (cap at 10)
    target_gj_slice = target_gj_ids[:10]
    ledger_map = _load_ledger_entries(resolved_ledger, set(target_gj_slice))
    if target_gj_slice:
        lines.append("\n=== CITABLE LEDGER ENTRIES (use ref `ledger:<GJ-ID>`) ===")
        for eid in target_gj_slice:
            rows = ledger_map.get(eid) or []
            if rows:
                r0 = rows[0]
                debits = [r.get("Debit") for r in rows if r.get("Debit")]
                credits = [r.get("Credit") for r in rows if r.get("Credit")]
                accts = [r.get("Account") for r in rows if r.get("Account")]
                lines.append(
                    "ref: ledger:{eid} | Date: {dt} | Memo: {memo} | Debit: {deb} | Credit: {cred} | Accounts: {accts} | Preparer: {prep} ({pid}) | Approver: {app} ({aid})".format(
                        eid=eid,
                        dt=r0.get("Posting date", ""),
                        memo=r0.get("Memo", ""),
                        deb=", ".join(debits[:3]),
                        cred=", ".join(credits[:3]),
                        accts="; ".join(accts[:3]),
                        prep=r0.get("Preparer", ""),
                        pid=r0.get("Preparer ID", ""),
                        app=r0.get("Approver", ""),
                        aid=r0.get("Approver ID", ""),
                    )
                )
            else:
                # Fallback to evidence quote from engagement.json
                for f in selected:
                    for ev in f.get("evidence") or []:
                        if ev.get("ref") == "ledger:" + eid:
                            lines.append(
                                "ref: ledger:{eid} | Date: {loc} | Memo: {q}".format(
                                    eid=eid, loc=ev.get("loc", ""), q=ev.get("quote", "")
                                )
                            )
                            break

    # Load PBC document texts (cap at 8 docs, 1800 chars each)
    q_low = (question or "").lower()
    want_req_log = bool(
        req_log_lines
        and any(
            kw in q_low
            for kw in ("pbc", "unit", "units", "spent", "budget", "how many", "requests")
        )
    )
    if target_doc_ids or want_req_log:
        lines.append("\n=== CITABLE PBC DOCUMENTS (use ref `pbc:<doc-id>`) ===")
        if want_req_log:
            lines.append("ref: pbc:requests.jsonl (file: requests.jsonl, {} lines)".format(len(req_log_lines)))
            sample_log = req_log_lines[:2] + (req_log_lines[-2:] if len(req_log_lines) > 2 else [])
            lines.append("\n".join(sample_log))
            lines.append("---")
        for doc_id in target_doc_ids[:8]:
            doc_path = _find_pbc_doc_file(doc_id, pbc_cache_dir, dataset)
            if not doc_path:
                continue
            txt = extract_document_text(doc_path)
            lines.append("ref: pbc:{} (file: {})".format(doc_id, os.path.basename(doc_path)))
            lines.append(txt[:1800])
            lines.append("---")

    # Load referenced records + staff directory lines for involved people
    record_entries: List[Tuple[str, str]] = []
    for rref in target_record_refs[:6]:
        spec = rref[len("records:"):]
        if "#" in spec and resolved_records:
            rel_p, lno_s = spec.rsplit("#", 1)
            full_p = os.path.join(resolved_records, rel_p.lstrip("/"))
            if os.path.isfile(full_p) and lno_s.isdigit():
                with open(full_p, "r", encoding="utf-8", errors="replace") as fh:
                    all_l = fh.read().splitlines()
                idx = int(lno_s)
                if 1 <= idx <= len(all_l):
                    record_entries.append((rref, all_l[idx - 1]))
    for rref, raw_l in _find_staff_directory_lines(resolved_records, target_pids)[:6]:
        if all(existing[0] != rref for existing in record_entries):
            record_entries.append((rref, raw_l))

    if record_entries:
        lines.append("\n=== CITABLE RECORDS (use ref `records:<path>#<line>`) ===")
        for rref, raw_l in record_entries:
            lines.append("ref: {} | {}".format(rref, raw_l))

    return "\n".join(lines)


def build_prompt(
    kind: str,
    context_text: str,
    finding_id: Optional[str] = None,
    question: Optional[str] = None,
) -> str:
    """Build strict grounded prompt for Gemini Interactions API."""
    common_rules = (
        "CRITICAL GROUNDING RULES (enforced by a deterministic fact verifier and UI verifier):\n"
        "1. Return ONLY a single valid JSON object with keys \"text\" (string) and \"citations\" (array of {\"ref\": string, \"quote\": string}).\n"
        "2. You MUST include at least 2 citations using ONLY the exact `ref` values shown under the CITABLE sections below (`ledger:GJ-...`, `pbc:doc-...`, or `records:<path>#<line>`).\n"
        "3. Every citation's \"quote\" MUST be AT LEAST 15 CHARACTERS LONG and an EXACT VERBATIM SUBSTRING copied character-for-character from that specific `ref`'s text shown below. Do NOT paraphrase, do NOT change commas/colons/punctuation, do NOT merge text from two different sources into one quote, and do NOT invent any text.\n"
        "   - For `ledger:GJ-...`, copy an exact substring of the Memo (e.g. \"AP pymt - Vexford Security LLC inv IN437435\") or Account field.\n"
        "   - For `pbc:doc-...`, copy an exact verbatim substring >= 15 chars from the document text shown under that doc ID.\n"
        "   - For `records:<path>#<line>`, copy an exact verbatim substring >= 15 chars from that CSV line (including commas if spanning columns).\n"
        "4. NEVER invent or mention any `GJ-*` or `F-*` ID that is not explicitly present in the context below.\n"
        "5. Keep the response concise, factual, and strictly grounded in the provided evidence.\n"
    )

    if kind == "pbc_letter":
        task = (
            "TASK: Draft a concise, professional auditor PBC (Prepared By Client) request email to the client "
            "regarding finding {fid}. Name the exact GJ-* entry IDs, dates, amounts, and requested supporting "
            "documents (use `next_request` if present; otherwise request confirmation/supporting documentation "
            "for the cited entries and bank/approval records). Keep the tone objective and professional (do not accuse the client in a PBC email)."
        ).format(fid=finding_id or "")
    elif kind == "memo":
        task = (
            "TASK: Draft a structured ISA 240 / ISA 500 working paper memorandum for finding {fid} with these exact sections:\n"
            "1. Summary\n"
            "2. Evidence Chain\n"
            "3. Why Not Neighbors (explain why other people or innocent explanations are excluded or still require verification)\n"
            "4. Auditor Sign-off Prompt (must explicitly include the line: \"AI supports. Auditors decide.\")"
        ).format(fid=finding_id or "")
    elif kind == "ask":
        task = (
            "TASK: Answer the auditor's question strictly grounded in the engagement data, ledger entries, PBC documents, "
            "and company records below. If the evidence does not answer part of the question, explicitly state what is unknown.\n"
            "QUESTION: {q}"
        ).format(q=question or "")
    else:
        raise ValueError("Unknown kind: {!r}".format(kind))

    return "{}\n\n{}\n\n=== GROUNDED CONTEXT ===\n{}".format(task, common_rules, context_text)


def call_gemini_assistant(
    prompt: str,
    model: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    api_url: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[str, List[Dict[str, str]], str]:
    """Call Gemini Interactions API (store=False, x-goog-api-key) and parse {text, citations}."""
    api_key = gemini_adapter.resolve_api_key(env=env)
    resolved_model = gemini_adapter.resolve_model(model=model, env=env)
    source_env = os.environ if env is None else env
    from .netguard import http_url
    target_url = http_url(api_url or source_env.get("GEMINI_API_URL") or DEFAULT_API_URL)

    payload: Dict[str, Any] = {
        "model": resolved_model,
        "store": False,
        "input": [
            {
                "type": "text",
                "text": prompt,
            }
        ],
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": ASSISTANT_RESPONSE_SCHEMA,
        },
    }
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(
        url=target_url,
        data=body_bytes,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            err_body = ""
        raise RuntimeError(
            "Gemini API HTTP {} error: {}".format(exc.code, err_body[:500] or exc.reason)
        )
    except urllib.error.URLError as exc:
        raise RuntimeError("Gemini API connection error: {}".format(exc.reason))

    try:
        response_data = json.loads(resp_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Invalid JSON response from Gemini API: {}".format(exc))

    raw_text = gemini_adapter.extract_text_from_response(response_data)
    if not raw_text:
        raise RuntimeError("Empty text response from Gemini Interactions API")

    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("Model response did not contain valid JSON: {}".format(raw_text[:300]))
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from model, got {}".format(type(parsed).__name__))

    out_text = str(parsed.get("text") or "").strip()
    raw_cites = parsed.get("citations")
    citations: List[Dict[str, str]] = []
    if isinstance(raw_cites, list):
        for c in raw_cites:
            if isinstance(c, dict):
                citations.append(
                    {
                        "ref": str(c.get("ref") or "").strip(),
                        "quote": str(c.get("quote") or "").strip(),
                    }
                )
    return out_text, citations, resolved_model


def handle_request(
    req_data: Dict[str, Any],
    model: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    api_url: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Process one --json request end-to-end with deterministic citation verification."""
    if not isinstance(req_data, dict):
        raise ValueError("Request body must be a JSON object")

    kind = str(req_data.get("kind") or "").strip()
    if kind not in VALID_KINDS:
        raise ValueError(
            "Invalid kind {!r}; expected one of {}".format(kind, ", ".join(VALID_KINDS))
        )

    engagement_path = str(req_data.get("engagement") or "").strip()
    if not engagement_path or not os.path.isfile(engagement_path):
        raise ValueError("Engagement file not found: {!r}".format(engagement_path))

    with open(engagement_path, "r", encoding="utf-8") as fh:
        engagement_data = json.load(fh)

    dataset = _infer_dataset(
        engagement_path,
        engagement_data,
        dataset=req_data.get("dataset"),
    )
    pbc_cache = req_data.get("pbc_cache")
    _SOURCES["ledger"] = str(req_data.get("ledger") or "") or None
    _SOURCES["records"] = str(req_data.get("records") or "") or None
    finding_id = req_data.get("finding_id")
    if finding_id is not None:
        finding_id = str(finding_id).strip() or None
    question = req_data.get("question")
    if question is not None:
        question = str(question).strip() or None

    if kind == "ask" and not question:
        raise ValueError("question is required for kind='ask'")

    context_text = build_grounded_context(
        kind=kind,
        engagement_data=engagement_data,
        engagement_path=engagement_path,
        pbc_cache_dir=pbc_cache,
        dataset=dataset,
        finding_id=finding_id,
        question=question,
    )
    prompt = build_prompt(
        kind=kind,
        context_text=context_text,
        finding_id=finding_id,
        question=question,
    )

    text, citations, resolved_model = call_gemini_assistant(
        prompt=prompt,
        model=model,
        timeout=timeout,
        api_url=api_url,
        env=env,
    )

    verified, rejected = verify_citations(
        citations=citations,
        engagement_path=engagement_path,
        pbc_cache_dir=pbc_cache,
        text=text,
        dataset=dataset,
    )

    return {
        "kind": kind,
        "text": text,
        "citations": citations,
        "verified": verified,
        "rejected": rejected,
        "model": resolved_model,
    }


def main(
    argv: Optional[List[str]] = None,
    env: Optional[Dict[str, str]] = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m cortea_fraud_agent.assistant",
        description="Optional assistant (Gemini, off by default) with a deterministic citation verifier."
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print JSON status {enabled, model, reason} and exit 0.",
    )
    parser.add_argument(
        "--json",
        dest="json_mode",
        action="store_true",
        help="Read JSON request from stdin and write verified JSON response to stdout.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override Gemini model (default: GEMINI_MODEL env or {}).".format(DEFAULT_MODEL),
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help="HTTP timeout in seconds (default: {}).".format(DEFAULT_TIMEOUT),
    )
    parser.add_argument(
        "--api-url",
        default=None,
        help="Override Gemini Interactions REST API URL.",
    )
    args = parser.parse_args(argv)

    if args.status:
        st = get_status(model=args.model, env=env)
        sys.stdout.write(json.dumps(st, ensure_ascii=False) + "\n")
        return EXIT_OK

    if args.json_mode:
        try:
            raw_in = sys.stdin.read()
            if not raw_in.strip():
                raise ValueError("Empty stdin; expected JSON request")
            req_data = json.loads(raw_in)
            result = handle_request(
                req_data=req_data,
                model=args.model,
                timeout=args.timeout,
                api_url=args.api_url,
                env=env,
            )
        except gemini_adapter.MissingApiKeyError as exc:
            sys.stdout.write(json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n")
            return EXIT_MISSING_KEY
        except Exception as exc:
            sys.stdout.write(json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n")
            return EXIT_ERROR

        sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
        return EXIT_OK

    sys.stdout.write(
        json.dumps(
            {"error": "Specify --status or --json"},
            ensure_ascii=False,
        )
        + "\n"
    )
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
