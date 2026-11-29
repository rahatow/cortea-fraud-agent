"""Optional assistant module: off without a key; answers from a fake Gemini API are verified against the sample."""
import os
import sys
import json
import threading
import subprocess
import unittest
import http.server

HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT = os.path.dirname(HERE)
sys.path.insert(0, PRODUCT)
from tests._util import LEDGER, RECORDS, SAMPLE  # noqa: E402

ANSWER = {}


class FakeGemini(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        out = {"steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(ANSWER["value"])}]}]}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())

    def log_message(self, *a):
        pass


def run(args, req=None, env=None):
    e = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_URL")}
    e.update(env or {})
    r = subprocess.run([sys.executable, "-m", "cortea_fraud_agent.assistant"] + args, cwd=PRODUCT, env=e,
                       input=json.dumps(req) if req else None, capture_output=True, text=True, timeout=120)
    return r.returncode, json.loads(r.stdout)


class Assistant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(SAMPLE, "engagement.json"), encoding="utf-8") as f:
            eng = json.load(f)
        cls.f = [x for x in eng["findings"] if x["beneficiary"]][0]
        cls.entry = cls.f["entries"][0]
        with open(LEDGER, encoding="utf-8") as f:
            memo = [l.split(",")[7] for l in f if l.startswith(cls.entry + ",")][0]
        cls.memo = memo
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeGemini)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.env = {"GEMINI_API_KEY": "test-key-not-real",
                   "GEMINI_API_URL": "http://127.0.0.1:%d/v1beta/interactions" % cls.srv.server_address[1]}
        cls.req = {"kind": "memo", "engagement": os.path.join(SAMPLE, "engagement.json"), "pbc_cache": os.path.join(SAMPLE, "pbc"),
                   "ledger": LEDGER, "records": RECORDS, "finding_id": cls.f["id"], "question": None}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_off_without_key(self):
        code, st = run(["--status"])
        self.assertEqual(code, 0)
        self.assertFalse(st["enabled"])

    def test_true_citation_is_verified(self):
        ANSWER["value"] = {"text": "Draft memo about %s." % self.entry,
                           "citations": [{"ref": "ledger:" + self.entry, "quote": self.memo}]}
        code, ans = run(["--json"], self.req, self.env)
        self.assertEqual(code, 0, ans)
        self.assertTrue(ans["verified"], ans)

    def test_invented_entry_is_rejected(self):
        ANSWER["value"] = {"text": "Also GJ-2099-0000001 was paid.",
                           "citations": [{"ref": "ledger:" + self.entry, "quote": self.memo}]}
        code, ans = run(["--json"], self.req, self.env)
        self.assertFalse(ans["verified"])
        self.assertTrue(ans["rejected"])


if __name__ == "__main__":
    unittest.main()
