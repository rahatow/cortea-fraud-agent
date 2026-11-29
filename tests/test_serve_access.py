"""Local server hardening: an access key per run, no symlinked documents, client documents in a sandbox (SVG too)."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from ._util import write

from cortea_fraud_agent import serve  # noqa: E402  (after _util puts the package on sys.path)


class ServeAccess(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        eng = os.path.join(self.tmp, "engagement.json")
        write(eng, json.dumps({"engagement": {"id": "ENG-T"}, "findings": []}))
        docs = os.path.join(self.tmp, "pbc", "docs")
        os.makedirs(docs)
        write(os.path.join(docs, "doc-00000000000a__receipt.svg"),
              '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        outside = os.path.join(self.tmp, "outside.txt")
        write(outside, "not a client document")
        os.symlink(outside, os.path.join(docs, "doc-00000000000b__notes.txt"))
        self.srv = serve.make_server(eng, "127.0.0.1", 0, pbc=os.path.join(self.tmp, "pbc"), access_key="k-123")
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def code(self, path, cookie=None):
        req = urllib.request.Request(self.base + path, headers={"Cookie": cookie} if cookie else {})
        try:
            r = urllib.request.urlopen(req)
            return r.status, r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.headers

    def test_key_required(self):
        self.assertEqual(self.code("/")[0], 401)
        self.assertEqual(self.code("/engagement/practice.json")[0], 401)
        self.assertEqual(self.code("/?key=wrong")[0], 401)
        st, h = self.code("/?key=k-123")
        self.assertEqual(st, 200)
        self.assertIn("cortea_key=k-123", h["Set-Cookie"])
        self.assertIn("HttpOnly", h["Set-Cookie"])
        self.assertEqual(self.code("/engagement/practice.json", cookie="cortea_key=k-123")[0], 200)
        self.assertEqual(self.code("/engagement/practice.json", cookie="cortea_key=nope")[0], 401)

    def test_documents_sandboxed_and_no_symlinks(self):
        ck = "cortea_key=k-123"
        st, h = self.code("/documents/practice/doc-00000000000a", cookie=ck)
        self.assertEqual(st, 200)
        self.assertIn("sandbox", h["Content-Security-Policy"])  # an SVG cannot run its script
        self.assertEqual(self.code("/documents/practice/doc-00000000000b", cookie=ck)[0], 404)


    def test_one_card_per_person(self):
        subs = os.path.join(self.tmp, "subs")
        os.makedirs(subs)
        write(os.path.join(subs, "p-00001.draft.json"), json.dumps({"name": "Draft", "document_ids": []}))
        write(os.path.join(subs, "p-00001.json"), json.dumps({"name": "Sent", "document_ids": []}))
        write(os.path.join(subs, "p-00002.draft.json"), json.dumps({"name": "Only draft", "document_ids": []}))
        d = serve.Sources(submissions=subs).drafts("final")["drafts"]
        self.assertEqual([(x["_pid"], x["name"]) for x in d], [("p-00001", "Sent"), ("p-00002", "Only draft")])


if __name__ == "__main__":
    unittest.main()
