"""Optional ClickHouse store: the HTTP calls it makes, checked against a local fake server (no ClickHouse needed)."""
import os
import sys
import json
import threading
import unittest
import urllib.parse
import http.server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cortea_fraud_agent import store_clickhouse as SC  # noqa: E402
from cortea_fraud_agent.ledger_lib import Entry  # noqa: E402
import datetime  # noqa: E402

CALLS = []


class Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        n = int(self.headers.get("Content-Length") or 0)
        CALLS.append({"query": q.get("query", [""])[0], "params": {k: v[0] for k, v in q.items()},
                      "body": self.rfile.read(n).decode("utf-8"), "auth": self.headers.get("Authorization")})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"")

    def log_message(self, *a):
        pass


def engagement():
    e = Entry("GJ-1", datetime.date(2025, 1, 2), "Cash Disbursements", "D1", "Wire payment - X", "A B", "C D", "p-1", "p-2", "posted")
    e.lines.append(("CASH 001 Cash", 0.0, 100.0, "L1", "L1"))
    eng = {"engagement": {"id": "ENG-T", "company": "Co", "period_from": "2025-01-01", "period_to": "2025-12-31",
                          "entries": 1, "ledger_rows": 1, "generated_at": "x", "tool_version": "0"},
           "findings": [{"id": "F-001", "scheme_id": 4, "scheme": "Supplier nobody can find", "title": "t", "detector": "d",
                         "score": 0.9, "amount": 100.0, "severity": {"level": "high", "materiality_pct": 1.0},
                         "status": "draft", "beneficiary": None, "checks": [{"name": "benefit_link", "result": "fail"}],
                         "next_request": {"tx_id": "GJ-1"}, "entries": ["GJ-1"],
                         "people": [{"pid": "p-1", "name": "A B", "title": "Clerk", "role_in_case": "executor", "oe": 1.0}],
                         "evidence": [{"ref": "ledger:GJ-1", "kind": "ledger", "loc": "2025-01-02", "quote": "Wire"}]}],
           "requests": [], "journal": [{"at": "2025", "actor": "system", "action": "x", "target": "GJ-1", "detail": "d"}]}
    return eng, {"GJ-1": e}


class Store(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_parse_store(self):
        self.assertIsNone(SC.parse_store("clickhouse"))
        self.assertEqual(SC.parse_store("clickhouse=http://h:8123"), "http://h:8123")
        with self.assertRaises(ValueError):
            SC.parse_store("postgres")

    def test_store_creates_schema_replaces_and_inserts(self):
        os.environ["CLICKHOUSE_USER"], os.environ["CLICKHOUSE_PASSWORD"] = "auditor", "pw"
        try:
            eng, E = engagement()
            counts = SC.store(eng, E, self.url)
        finally:
            os.environ.pop("CLICKHOUSE_USER"), os.environ.pop("CLICKHOUSE_PASSWORD")
        self.assertEqual(counts["ledger_lines"], 1)
        self.assertEqual(counts["findings"], 1)
        queries = [c["query"] for c in CALLS]
        self.assertTrue(queries[0].startswith("CREATE DATABASE IF NOT EXISTS cortea"))
        self.assertEqual(sum(q.startswith("CREATE TABLE IF NOT EXISTS") for q in queries), len(SC.TABLES))
        deletes = [c for c in CALLS if c["query"].startswith("DELETE FROM")]
        self.assertEqual(len(deletes), len(SC.TABLES))
        self.assertTrue(all(c["params"]["param_eid"] == "ENG-T" for c in deletes))  # bound parameter, not in SQL text
        ins = [c for c in CALLS if c["query"] == "INSERT INTO findings FORMAT JSONEachRow"][0]
        row = json.loads(ins["body"])
        self.assertEqual((row["finding_id"], row["scheme_id"], row["benefit_link"]), ("F-001", 4, "fail"))
        self.assertTrue(all(c["auth"] and c["auth"].startswith("Basic ") for c in CALLS))


if __name__ == "__main__":
    unittest.main()
