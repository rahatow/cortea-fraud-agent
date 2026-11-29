"""Cortea API client against a local fake API: dry runs send nothing, paid calls need the key, answers are cached."""
import os
import sys
import json
import tempfile
import threading
import unittest
import http.server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cortea_fraud_agent import cortea_api as A  # noqa: E402

SEEN = []
FAIL_CODE = []  # set [403] to make the fake API refuse


class FakeApi(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization"),
                     "idem": self.headers.get("Idempotency-Key")})
        if self.path.endswith("/pbc"):
            ans = {"documents": [{"document_id": "doc-0123456789abcdef", "filename": "payslip-1.html",
                                  "download_path": "/api/practice/documents/doc-0123456789abcdef"}],
                   "unavailable": [], "metered": {"transaction_units": 1}}
        else:
            ans = {"correct": True, "message": "Correct."}
        if FAIL_CODE:
            self._send(FAIL_CODE[0], json.dumps({"detail": "Team disabled"}).encode())
            return
        self._send(200, json.dumps(ans).encode())

    def do_GET(self):
        SEEN.append({"path": self.path, "auth": self.headers.get("Authorization")})
        self._send(200, b"<p>Paid to account</p><p>ACCT-1</p>", "text/html")

    def log_message(self, *a):
        pass


class CorteaApi(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        del FAIL_CODE[:]
        self.saved = {k: os.environ.get(k) for k in ("CORTEA_API_KEY", "CORTEA_API_URL")}
        os.environ.pop("CORTEA_API_KEY", None)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        os.environ["CORTEA_API_URL"] = "http://127.0.0.1:%d" % self.srv.server_address[1]
        A.MIN_INTERVAL = 0.0
        self.pbc = tempfile.mkdtemp()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_dry_run_sends_nothing(self):
        data, how = A.request_pbc("practice", "GJ-1", "", self.pbc, spend=False)
        self.assertIsNone(data)
        self.assertTrue(how.startswith("dry-run"))
        status, body = A.submit("practice", {"name": "X", "_approved_by": "A"}, self.pbc, send=False)
        self.assertEqual((status, body), (None, {"name": "X"}))
        self.assertEqual(SEEN, [])

    def test_spend_needs_key(self):
        with self.assertRaises(A.ApiError):
            A.request_pbc("practice", "GJ-1", "why", self.pbc, spend=True)
        self.assertEqual(SEEN, [])

    def test_spend_requests_caches_and_logs(self):
        os.environ["CORTEA_API_KEY"] = "test-key-not-real"
        data, how = A.request_pbc("practice", "GJ-1", "why", self.pbc, spend=True)
        self.assertEqual(how, "spent")
        post = SEEN[0]
        self.assertEqual((post["path"], post["body"]), ("/api/practice/pbc", {"transaction_ids": ["GJ-1"]}))
        self.assertEqual(post["auth"], "Bearer test-key-not-real")
        self.assertEqual(post["idem"], A.idempotency_key("practice", "GJ-1"))
        self.assertTrue(os.path.exists(os.path.join(self.pbc, "docs", "doc-0123456789abcdef__payslip-1.html")))
        with open(os.path.join(self.pbc, "requests.jsonl")) as fh:
            log = [json.loads(l) for l in fh]
        self.assertEqual((log[0]["txid"], log[0]["units"], log[0]["reason"]), ("GJ-1", 1, "why"))
        n = len(SEEN)
        self.assertEqual(A.request_pbc("practice", "GJ-1", "why", self.pbc, spend=True)[1], "cache")
        self.assertEqual(len(SEEN), n)  # a cached entry is never requested again

    def test_send_strips_review_fields_and_logs(self):
        os.environ["CORTEA_API_KEY"] = "test-key-not-real"
        status, ans = A.submit("practice", {"name": "X", "employee_id": "1", "_approved_by": "A"}, self.pbc, "x.json", send=True)
        self.assertEqual(status, 200)
        self.assertEqual(SEEN[0]["body"], {"name": "X", "employee_id": "1"})
        with open(os.path.join(self.pbc, "accusations.jsonl")) as fh:
            rec = json.loads(fh.read())
        self.assertEqual(rec["response"]["correct"], True)


    def test_repeat_submission_is_refused(self):
        os.environ["CORTEA_API_KEY"] = "test-key-not-real"
        A.submit("practice", {"name": "X", "employee_id": "1"}, self.pbc, "x.json", send=True)
        with self.assertRaises(A.AlreadySubmitted):
            A.submit("practice", {"name": "X", "employee_id": "1"}, self.pbc, "x2.json", send=True)
        self.assertEqual(len([s for s in SEEN if s["path"].endswith("/accuse")]), 1)
        status, _ = A.submit("practice", {"name": "X", "employee_id": "1"}, self.pbc, "x3.json", send=True,
                             allow_repeat=True)
        self.assertEqual(status, 200)

    def test_403_stops_the_pbc_batch(self):
        from cortea_fraud_agent import __main__ as M
        os.environ["CORTEA_API_KEY"] = "test-key-not-real"
        FAIL_CODE.append(403)
        rc = M.main(["pbc", "--dataset", "practice", "--ids", "GJ-9", "GJ-8", "--reason", "test", "--pbc", self.pbc,
                     "--spend"])
        self.assertEqual(rc, 2)
        self.assertEqual(len([s for s in SEEN if s["path"].endswith("/pbc")]), 1)  # the second entry is not requested


if __name__ == "__main__":
    unittest.main()
