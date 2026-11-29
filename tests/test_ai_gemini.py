"""Optional Gemini reader: off by default, needs a key, and its answer lands as draft AI-read evidence.

The Gemini API is replaced by a local fake server (GEMINI_API_URL); no request leaves this computer.
"""
import os
import sys
import json
import tempfile
import threading
import unittest
import http.server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cortea_fraud_agent import ai_adapter, ai_gemini, entities  # noqa: E402

SEEN = []
ANSWER = {"amount": 482.5, "currency": "USD", "date": "2025-03-04", "vendor": "Harbour Diner", "receipt_no": "R-77",
          "names": ["A. Person"], "accounts": [], "quotes": ["TOTAL 482.50"]}


class FakeGemini(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append({"body": body, "key": self.headers.get("x-goog-api-key")})
        out = json.dumps({"steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(ANSWER)}]}]})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out.encode())

    def log_message(self, *a):
        pass


class Gemini(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        self.saved = {k: os.environ.get(k) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_URL", "CORTEA_AI_ADAPTER")}
        for k in self.saved:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_off_by_default(self):
        self.assertFalse(ai_adapter.load().enabled)

    def test_needs_key(self):
        with self.assertRaises(ai_gemini.MissingApiKeyError):
            ai_adapter.load("gemini")

    def test_reads_photo_as_draft_evidence(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeGemini)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        os.environ["GEMINI_API_KEY"] = "test-key-not-real"
        os.environ["GEMINI_API_URL"] = "http://127.0.0.1:%d/v1beta/interactions" % srv.server_address[1]
        tmp = tempfile.mkdtemp()
        with open(os.path.join(tmp, "doc-abc__expense_receipt-1.jpg"), "wb") as f:
            f.write(b"\xff\xd8\xff\xe0fakejpeg")
        res = entities.extract_document({"document_id": "doc-abc", "filename": "expense_receipt-1.jpg"}, tmp,
                                        entities.CompanyRecords(), ai_adapter.load("gemini"))
        self.assertEqual(SEEN[0]["key"], "test-key-not-real")
        self.assertIs(SEEN[0]["body"]["store"], False)  # the provider keeps no copy
        self.assertEqual(res["ai_reading"]["vendor"], "Harbour Diner")
        self.assertIn("USD 482.5", res["amounts"])
        q = [x for x in res["quotes"] if x["field"] == "ai_quote"]
        self.assertEqual(q[0]["text"], "TOTAL 482.50")
        self.assertIn("draft", q[0]["loc"])

    def test_photo_without_adapter_is_not_sent(self):
        tmp = tempfile.mkdtemp()
        with open(os.path.join(tmp, "doc-abc__expense_receipt-1.jpg"), "wb") as f:
            f.write(b"\xff\xd8")
        res = entities.extract_document({"document_id": "doc-abc", "filename": "expense_receipt-1.jpg"}, tmp,
                                        entities.CompanyRecords(), None)
        self.assertNotIn("ai_reading", res)
        self.assertEqual(SEEN, [])


if __name__ == "__main__":
    unittest.main()
