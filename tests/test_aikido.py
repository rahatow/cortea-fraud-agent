"""Optional runtime protection (Aikido Zen) for the UI server.

Without aikido_zen installed: protection stays off, and asking for it stops with a clear message.
With aikido_zen (the Docker image): a path-traversal attempt from request input is blocked, normal pages still load.
Zen patches Python built-ins, so the protected part runs in a separate process.
"""
import os
import sys
import json
import subprocess
import tempfile
import unittest

PRODUCT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PRODUCT)
from cortea_fraud_agent import serve  # noqa: E402

try:
    import importlib.util
    HAVE_ZEN = importlib.util.find_spec("aikido_zen") is not None
except Exception:  # pragma: no cover
    HAVE_ZEN = False

PROBE = r'''
import json, os, sys, threading, urllib.request
sys.path.insert(0, sys.argv[1])
os.environ["AIKIDO_BLOCK"] = "true"
from cortea_fraud_agent import serve
serve.enable_aikido()
from aikido_zen.context import Context
out = {}
env = {"REQUEST_METHOD": "GET", "PATH_INFO": "/", "QUERY_STRING": "f=../../../etc/passwd", "REMOTE_ADDR": "127.0.0.1",
       "wsgi.url_scheme": "http", "SERVER_NAME": "127.0.0.1", "SERVER_PORT": "8765"}
Context(req=env, source="flask").set_as_current_context()
try:
    open(os.path.join(sys.argv[1], "ui", "../../../etc/passwd")).read()
    out["traversal"] = "allowed"
except Exception as e:
    out["traversal"] = type(e).__name__
srv = serve.make_server(sys.argv[2], "127.0.0.1", 0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % srv.server_address[1]
out["index"] = urllib.request.urlopen(base + "/").status
out["engagement"] = json.loads(urllib.request.urlopen(base + "/engagement/practice.json").read())["engagement"]["id"]
print("RESULT " + json.dumps(out))
'''


class Aikido(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(serve.aikido_requested(False), "AIKIDO_BLOCK" in os.environ)
        self.assertTrue(serve.aikido_requested(True))
        self.assertIsNone(serve.ZEN)  # nothing in this process switched it on

    @unittest.skipIf(HAVE_ZEN, "aikido_zen is installed")
    def test_requested_without_package_stops_with_message(self):
        with self.assertRaises(SystemExit) as cm:
            serve.enable_aikido()
        self.assertIn("aikido_zen", str(cm.exception))

    @unittest.skipUnless(HAVE_ZEN, "aikido_zen not installed (it is in the Docker image)")
    def test_blocks_path_traversal_and_serves_pages(self):
        tmp = tempfile.mkdtemp()
        eng = os.path.join(tmp, "engagement.json")
        with open(eng, "w") as f:
            json.dump({"engagement": {"id": "ENG-Z"}, "findings": []}, f)
        env = {k: v for k, v in os.environ.items() if k != "AIKIDO_BLOCK"}
        r = subprocess.run([sys.executable, "-c", PROBE, PRODUCT, eng], capture_output=True, text=True, timeout=120, env=env)
        line = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        self.assertTrue(line, r.stdout + r.stderr)
        res = json.loads(line[0][7:])
        self.assertEqual(res, {"traversal": "AikidoPathTraversal", "index": 200, "engagement": "ENG-Z"})


if __name__ == "__main__":
    unittest.main()
