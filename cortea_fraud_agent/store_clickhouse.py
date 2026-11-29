"""Optional engagement store in ClickHouse (off by default).

    python3 -m cortea_fraud_agent run ... --store clickhouse                      # http://localhost:8123
    python3 -m cortea_fraud_agent run ... --store clickhouse=http://clickhouse:8123

Writes the ledger lines, findings (with people and evidence), PBC requests and the journal of one engagement into
ClickHouse over its HTTP interface. Standard library only (urllib). Nothing is sent unless --store is given.
The server is the audit firm's or the client's own; credentials come from the environment, never from code:
CLICKHOUSE_USER, CLICKHOUSE_PASSWORD, CLICKHOUSE_DATABASE (default "cortea").
A new run of the same engagement id replaces that engagement's rows.
"""
import base64
import json
import os
import sys
import urllib.parse
import urllib.request

DEFAULT_URL = "http://localhost:8123"
BATCH = 20000

TABLES = {
    "engagements": """
        engagement_id String, company String, period_from Date, period_to Date, entries UInt32, ledger_rows UInt32,
        generated_at String, tool_version String""",
    "ledger_lines": """
        engagement_id String, entry String, line_id String, parent_line_id String, posting_date Date, source String,
        document String, memo String, account String, debit Float64, credit Float64, preparer String,
        preparer_id String, approver String, approver_id String, status String""",
    "findings": """
        engagement_id String, finding_id String, scheme_id UInt8, scheme String, title String, detector String,
        score Float64, amount Float64, severity String, materiality_pct Nullable(Float64), status String,
        beneficiary_pid String, beneficiary_name String, benefit_link String, next_request_tx String,
        entries Array(String)""",
    "finding_people": """
        engagement_id String, finding_id String, pid String, name String, title String, role String,
        oe Nullable(Float64), why_not String""",
    "finding_evidence": """
        engagement_id String, finding_id String, ref String, kind String, loc String, quote String""",
    "requests": """
        engagement_id String, tx_id String, reason String, units Float64, status String, documents Array(String),
        at String""",
    "journal": """
        engagement_id String, at String, actor String, action String, target String, detail String""",
}
ORDER = {"engagements": "engagement_id", "ledger_lines": "(engagement_id, entry, line_id)",
         "findings": "(engagement_id, finding_id)", "finding_people": "(engagement_id, finding_id, pid)",
         "finding_evidence": "(engagement_id, finding_id)", "requests": "(engagement_id, tx_id)",
         "journal": "(engagement_id, at)"}


class ClickHouse(object):
    def __init__(self, url=None, database=None, user=None, password=None, timeout=60):
        from .netguard import http_url
        self.url = http_url((url or os.environ.get("CORTEA_CLICKHOUSE_URL") or DEFAULT_URL).rstrip("/"))
        host = urllib.parse.urlsplit(self.url).hostname or ""
        if self.url.startswith("http://") and host not in ("localhost", "127.0.0.1", "::1", "clickhouse"):
            sys.stderr.write("WARN ClickHouse over plain http to %s: credentials and ledger data are not encrypted; "
                             "use https or a private network\n" % host)
        self.database = database or os.environ.get("CLICKHOUSE_DATABASE") or "cortea"
        self.user = user if user is not None else os.environ.get("CLICKHOUSE_USER", "")
        self.password = password if password is not None else os.environ.get("CLICKHOUSE_PASSWORD", "")
        self.timeout = timeout

    def query(self, sql, body=None, params=None, database=True):
        q = {"query": sql}
        if database:
            q["database"] = self.database
        for k, v in (params or {}).items():
            q["param_" + k] = v
        req = urllib.request.Request(self.url + "/?" + urllib.parse.urlencode(q), data=body if body is not None else b"",
                                     method="POST")
        if self.user:
            basic = base64.b64encode(("%s:%s" % (self.user, self.password)).encode("utf-8")).decode("ascii")
            req.add_header("Authorization", "Basic " + basic)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return r.read().decode("utf-8")

    def insert(self, table, rows):
        for i in range(0, len(rows), BATCH):
            body = "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in rows[i:i + BATCH]).encode("utf-8")
            self.query("INSERT INTO %s FORMAT JSONEachRow" % table, body)

    def create_schema(self):
        self.query("CREATE DATABASE IF NOT EXISTS %s" % self.database, database=False)
        for name, cols in TABLES.items():
            self.query("CREATE TABLE IF NOT EXISTS %s (%s) ENGINE = MergeTree ORDER BY %s" % (name, cols.strip(), ORDER[name]))


def rows_from(eng, E):
    """Engagement dict (+ ledger entries) -> {table: [row]}."""
    eid = eng["engagement"]["id"]
    e = eng["engagement"]
    out = {k: [] for k in TABLES}
    out["engagements"].append({"engagement_id": eid, "company": e.get("company") or "", "period_from": e.get("period_from"),
                               "period_to": e.get("period_to"), "entries": e.get("entries") or 0,
                               "ledger_rows": e.get("ledger_rows") or 0, "generated_at": e.get("generated_at") or "",
                               "tool_version": e.get("tool_version") or ""})
    for x in (E or {}).values():
        for (acct, dr, cr, lid, plid) in x.lines:
            out["ledger_lines"].append({
                "engagement_id": eid, "entry": x.id, "line_id": lid, "parent_line_id": plid,
                "posting_date": str(x.date), "source": x.source, "document": x.doc, "memo": x.memo, "account": acct,
                "debit": dr, "credit": cr, "preparer": x.preparer, "preparer_id": x.pid or "", "approver": x.approver,
                "approver_id": x.aid or "", "status": x.status})
    for f in eng.get("findings", []):
        b = f.get("beneficiary") or {}
        link = [c for c in f.get("checks", []) if c.get("name") == "benefit_link"]
        out["findings"].append({
            "engagement_id": eid, "finding_id": f["id"], "scheme_id": f["scheme_id"], "scheme": f["scheme"],
            "title": f["title"], "detector": f.get("detector") or "", "score": f.get("score") or 0.0,
            "amount": f.get("amount") or 0.0, "severity": (f.get("severity") or {}).get("level") or "",
            "materiality_pct": (f.get("severity") or {}).get("materiality_pct"), "status": f.get("status") or "",
            "beneficiary_pid": b.get("pid") or "", "beneficiary_name": b.get("name") or "",
            "benefit_link": link[0]["result"] if link else "", "next_request_tx": (f.get("next_request") or {}).get("tx_id") or "",
            "entries": f.get("entries") or []})
        for p in f.get("people", []):
            oe = p.get("oe")
            out["finding_people"].append({
                "engagement_id": eid, "finding_id": f["id"], "pid": p.get("pid") or "", "name": p.get("name") or "",
                "title": p.get("title") or "", "role": p.get("role_in_case") or "",
                "oe": oe if isinstance(oe, (int, float)) else None, "why_not": p.get("why_not") or ""})
        for ev in f.get("evidence", []):
            out["finding_evidence"].append({
                "engagement_id": eid, "finding_id": f["id"], "ref": ev.get("ref") or "", "kind": ev.get("kind") or "",
                "loc": str(ev.get("loc") or ""), "quote": str(ev.get("quote") or "")})
    for r in eng.get("requests", []):
        out["requests"].append({"engagement_id": eid, "tx_id": r.get("tx_id") or "", "reason": r.get("reason") or "",
                                "units": r.get("units") or 0, "status": r.get("status") or "",
                                "documents": r.get("documents") or [], "at": r.get("at") or ""})
    for j in eng.get("journal", []):
        out["journal"].append({"engagement_id": eid, "at": j.get("at") or "", "actor": j.get("actor") or "",
                               "action": j.get("action") or "", "target": str(j.get("target") or ""),
                               "detail": str(j.get("detail") or "")})
    return out


def store(eng, E, url=None):
    """Write one engagement. Returns {table: rows written}."""
    ch = ClickHouse(url)
    ch.create_schema()
    eid = eng["engagement"]["id"]
    rows = rows_from(eng, E)
    counts = {}
    for table, data in rows.items():
        ch.query("DELETE FROM %s WHERE engagement_id = {eid:String}" % table, params={"eid": eid})
        ch.insert(table, data)
        counts[table] = len(data)
    return counts


def parse_store(value):
    """'clickhouse' or 'clickhouse=<url>' -> url; anything else is an error."""
    kind, _, url = (value or "").partition("=")
    if kind != "clickhouse":
        raise ValueError("--store supports only 'clickhouse' or 'clickhouse=<http url>'")
    return url or None
