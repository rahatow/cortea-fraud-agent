"""Command line and local server: help text, and the UI page plus engagement file over 127.0.0.1."""
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
import contextlib

import sys  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests._util import PRODUCT, write  # noqa: F401
from cortea_fraud_agent import __main__ as cli
from cortea_fraud_agent import serve, ai_adapter


class Cli(unittest.TestCase):
    def test_help_lists_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--help"]), 0)
        for c in ("run", "serve", "review", "entities", "materiality"):
            self.assertIn(c, out.getvalue())

    def test_ai_module_is_off_by_default(self):
        os.environ.pop("CORTEA_AI_ADAPTER", None)
        a = ai_adapter.load()
        self.assertFalse(a.enabled)
        with self.assertRaises(NotImplementedError):
            a.extract_text("x.jpg")

    def test_serve_ui_and_engagement_on_loopback(self):
        tmp = tempfile.mkdtemp()
        eng = os.path.join(tmp, "engagement.json")
        write(eng, json.dumps({"engagement": {"id": "ENG-T"}, "findings": []}))
        os.makedirs(os.path.join(tmp, "pbc", "docs"))
        os.makedirs(os.path.join(tmp, "subs"))
        write(os.path.join(tmp, "pbc", "docs", "doc-0123456789ab__account_holder-ACCT-1.html"), "<p>Account holder</p><script>alert(1)</script>")
        write(os.path.join(tmp, "subs", "p-00001.json"), json.dumps({"name": "X", "document_ids": ["doc-0123456789ab"]}))
        srv = serve.make_server(eng, "127.0.0.1", 0, pbc=os.path.join(tmp, "pbc"), submissions=os.path.join(tmp, "subs"))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d" % srv.server_address[1]
            self.assertIn(b"Fraud-risk review", urllib.request.urlopen(base + "/").read())
            body = json.loads(urllib.request.urlopen(base + "/engagement/practice.json").read())
            self.assertEqual(body["engagement"]["id"], "ENG-T")
            r = urllib.request.urlopen(base + "/documents/practice/doc-0123456789ab")
            self.assertIn("sandbox", r.headers["Content-Security-Policy"])
            d = json.loads(urllib.request.urlopen(base + "/drafts/practice.json").read())
            self.assertEqual(d["drafts"][0]["_pid"], "p-00001")
            self.assertTrue(d["documents"]["doc-0123456789ab"]["available"])
            with self.assertRaises(Exception):
                urllib.request.urlopen(base + "/../cortea_fraud_agent/audit.py")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
