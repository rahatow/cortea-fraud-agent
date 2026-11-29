"""Bridge to the optional assistant in `serve`: off without a module; answers are re-checked against the sources."""
import os
import sys
import json
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from cortea_fraud_agent import serve  # noqa: E402
from tests._util import LEDGER, RECORDS, SAMPLE  # noqa: E402


class Bridge(unittest.TestCase):
    def start(self, cmd):
        if cmd:
            os.environ["CORTEA_ASSIST_CMD"] = cmd
        else:
            os.environ.pop("CORTEA_ASSIST_CMD", None)
        serve._STATUS.update(at=0.0, value=None)
        self.srv = serve.make_server(os.path.join(SAMPLE, "engagement.json"), "127.0.0.1", 0,
                                     pbc=os.path.join(SAMPLE, "pbc"), ledger=LEDGER, records=RECORDS)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(lambda: os.environ.pop("CORTEA_ASSIST_CMD", None))
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def post(self, body, headers=None):
        h = {"Content-Type": "application/json", "X-Requested-With": "cortea-ui"}
        h.update(headers or {})
        req = urllib.request.Request(self.base + "/assist/practice", data=json.dumps(body).encode(), headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_off_without_module(self):
        self.start(None)
        with urllib.request.urlopen(self.base + "/assist/status") as r:
            self.assertFalse(json.loads(r.read())["enabled"])
        self.assertEqual(self.post({"kind": "ask", "question": "x"})[0], 409)

    def test_answer_is_rechecked(self):
        self.start("%s %s" % (sys.executable, os.path.join(HERE, "assist_stub.py")))
        code, ans = self.post({"kind": "ask"})
        self.assertEqual(code, 200)
        self.assertTrue(ans["verified"], ans)
        code, ans = self.post({"kind": "ask", "question": "a quote that is not in the ledger at all"})
        self.assertFalse(ans["verified"])
        self.assertTrue(any("quote not found" in p for p in ans["server_check"]["problems"]))
        self.assertEqual(self.post({"kind": "ask"}, {"X-Requested-With": ""})[0], 400)
        self.assertEqual(self.post({"kind": "ask"}, {"Origin": "http://evil.example"})[0], 403)


if __name__ == "__main__":
    unittest.main()
