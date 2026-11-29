"""Client for the Cortea engagement API: PBC requests (File requests) and submission of approved findings.

    python3 -m cortea_fraud_agent pbc    --dataset practice --ids GJ-2025-0035807 --reason "..." --pbc sample/pbc [--spend]
    python3 -m cortea_fraud_agent usage  --dataset practice
    python3 -m cortea_fraud_agent accuse --dataset practice SUBMISSION.json --ledger L --records R --pbc P [--send]

Both paid / irreversible calls are dry runs unless --spend (PBC request, costs units) or --send (submission) is given.
Standard library only (urllib). The API key comes only from the environment variable CORTEA_API_KEY; base URL from
CORTEA_API_URL (default: the Audit Clue API). One entry per PBC request, deterministic Idempotency-Key (a retry after a
network error is free), answers cached in <pbc>/pbc/<entry>.json, documents in <pbc>/docs/, every paid call logged in
<pbc>/requests.jsonl, every submission in <pbc>/accusations.jsonl. Entries already in the cache are never requested again.
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "https://audit-clue.exe.xyz"
MIN_INTERVAL = 1.1  # under 60 requests a minute
_last = [0.0]


class ApiError(RuntimeError):
    pass


class AlreadySubmitted(ApiError):
    """The person was already submitted with an HTTP 200 answer; a repeat would be a second submission."""


STOP_CODES = (401, 403)  # key refused or team disabled: stop the whole batch, do not try the next item


def previous_submission(pbc_dir, name, employee_id=None):
    """The logged answer of an earlier accepted submission of the same person, or None."""
    path = os.path.join(pbc_dir, "accusations.jsonl")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            same = rec.get("name") == name or (employee_id and rec.get("employee_id") == employee_id)
            if same and rec.get("http") == 200:
                return rec
    return None


def api_key():
    key = os.environ.get("CORTEA_API_KEY", "").strip()
    if not key:
        raise ApiError("CORTEA_API_KEY is not set. Paid calls need the engagement's own Cortea API key in the environment.")
    return key


def base_url():
    from .netguard import http_url
    return http_url((os.environ.get("CORTEA_API_URL") or DEFAULT_URL).rstrip("/"))


def call(method, path, body=None, headers=None, raw=False):
    """HTTP call with rate limit and retry on 429/503. Returns (status, json-or-bytes, headers)."""
    hdr = {"Authorization": "Bearer " + api_key(), "Accept": "application/json"}
    hdr.update(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdr["Content-Type"] = "application/json"
    for attempt in range(6):
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        from .netguard import api_path
        req = urllib.request.Request(base_url() + api_path(path), data=data, headers=hdr, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                content, status, rh = r.read(), r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            content, status, rh = e.read(), e.code, dict(e.headers or {})
        if status in (429, 503) and attempt < 5:
            time.sleep(float(rh.get("Retry-After") or 2 ** attempt))
            continue
        if raw:
            return status, content, rh
        try:
            return status, json.loads(content.decode("utf-8") or "{}"), rh
        except ValueError:
            return status, {"raw": content[:500].decode("utf-8", "replace")}, rh
    return status, {}, rh


def _dirs(pbc_dir):
    for sub in ("pbc", "docs"):
        os.makedirs(os.path.join(pbc_dir, sub), exist_ok=True)


def _log(path, rec):
    rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def idempotency_key(dataset, txid):
    return hashlib.sha256(("cortea-fraud-agent|%s|%s" % (dataset, txid)).encode("utf-8")).hexdigest()[:64]


def request_pbc(dataset, txid, reason, pbc_dir, spend=False):
    """One PBC request. Returns (answer or None, how): cache | dry-run | spent | error <code>."""
    _dirs(pbc_dir)
    cached = os.path.join(pbc_dir, "pbc", "%s.json" % txid)
    if os.path.exists(cached):
        with open(cached, encoding="utf-8") as f:
            return json.load(f), "cache"
    if not spend:
        return None, "dry-run (add --spend to request it; costs units)"
    if not reason:
        raise ApiError("--reason is required: why this entry is requested (it goes into the journal)")
    status, data, _ = call("POST", "/api/%s/pbc" % dataset, {"transaction_ids": [txid]},
                           {"Idempotency-Key": idempotency_key(dataset, txid)})
    _log(os.path.join(pbc_dir, "requests.jsonl"),
         {"txid": txid, "reason": reason, "http": status, "units": (data.get("metered") or {}).get("transaction_units"),
          "docs": len(data.get("documents", [])), "unavailable": len(data.get("unavailable", []))})
    if status != 200:
        return data, "error %d" % status
    with open(cached, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for doc in data.get("documents", []):
        fetch_document(doc, pbc_dir)
    return data, "spent"


def fetch_document(doc, pbc_dir):
    out = os.path.join(pbc_dir, "docs", "%s__%s" % (doc["document_id"], os.path.basename(doc["filename"])))
    if os.path.exists(out):
        return out
    status, content, rh = call("GET", doc["download_path"], raw=True)
    if status != 200:
        sys.stderr.write("WARN download %s -> %s\n" % (doc["document_id"], status))
        return None
    sha = rh.get("X-Content-SHA256") or rh.get("x-content-sha256")
    if sha and hashlib.sha256(content).hexdigest() != sha:
        sys.stderr.write("WARN checksum mismatch %s\n" % doc["document_id"])
    with open(out, "wb") as f:
        f.write(content)
    return out


def submit(dataset, payload, pbc_dir, source_name="", send=False, allow_repeat=False):
    """Send one submission (fields without '_'). Returns (status, answer) or (None, payload) on a dry run.
    With send, raises AlreadySubmitted when the same person already has an accepted submission in
    <pbc>/accusations.jsonl, unless allow_repeat."""
    body = {k: v for k, v in payload.items() if not k.startswith("_")}
    if not send:
        return None, body
    prev = previous_submission(pbc_dir, body.get("name"), body.get("employee_id"))
    if prev and not allow_repeat:
        raise AlreadySubmitted("%s was already submitted (%s, %s); not sent again (--allow-repeat to override)"
                               % (body.get("name"), prev.get("accusation"), prev.get("ts", "")))
    status, data, _ = call("POST", "/api/%s/accuse" % dataset, body)
    os.makedirs(pbc_dir, exist_ok=True)
    _log(os.path.join(pbc_dir, "accusations.jsonl"),
         {"accusation": source_name, "name": body.get("name"), "employee_id": body.get("employee_id"),
          "http": status, "response": data})
    return status, data


def usage(dataset):
    return call("GET", "/api/%s/usage" % dataset)[1]
