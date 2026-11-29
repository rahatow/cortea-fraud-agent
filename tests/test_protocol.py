"""Protocol end to end on the Practice sample against a local fake Cortea API (127.0.0.1) and a fake AI backend.

Checks: both human stops, the units ceiling (counted on the fake server), only approved findings are submitted,
the MCP write tool rejects results that cite documents not received, and ai.mode none completes.
"""
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import http.server
import contextlib
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import _util  # noqa: E402
from tests import fake_ai
from cortea_fraud_agent import protocol as P
from cortea_fraud_agent import cortea_api as A
from cortea_fraud_agent import mcp_server

SAMPLE_PBC = os.path.join(_util.SAMPLE, "pbc")
DOCS = {fn.split("__", 1)[0]: fn for fn in os.listdir(os.path.join(SAMPLE_PBC, "docs")) if "__" in fn}
POSTS = []


class FakeCortea(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        POSTS.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
        if self.path.endswith("/pbc"):
            tx = body["transaction_ids"][0]
            p = os.path.join(SAMPLE_PBC, "pbc", "%s.json" % tx)
            ans = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"documents": [], "unavailable": [tx]}
            ans["metered"] = {"transaction_units": 1}
            self._send(200, json.dumps(ans).encode())
        else:
            self._send(200, json.dumps({"correct": True}).encode())

    def do_GET(self):
        did = self.path.rstrip("/").split("/")[-1]
        fn = DOCS.get(did)
        if not fn:
            self._send(404, b"{}")
            return
        with open(os.path.join(SAMPLE_PBC, "docs", fn), "rb") as f:
            self._send(200, f.read(), "application/octet-stream")

    def log_message(self, *a):
        pass


def quiet(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = fn(*a, **kw)
    return rc, buf.getvalue()


class Base(unittest.TestCase):
    MODE = "none"
    CEILING = 3
    COPY_CACHE = False
    PROVIDER = "gemini"

    @classmethod
    def setUpClass(cls):
        del POSTS[:]
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeCortea)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        A.MIN_INTERVAL = 0.0
        cls.tmp = tempfile.mkdtemp()
        pbc = os.path.join(cls.tmp, "pbc")
        if cls.COPY_CACHE:
            shutil.copytree(SAMPLE_PBC, pbc, ignore=shutil.ignore_patterns("accusations.jsonl", "submitted"))
        cls.cfg_path = os.path.join(cls.tmp, "engagement.json")
        with open(cls.cfg_path, "w") as f:
            json.dump({"dataset": "practice", "ledger": _util.LEDGER, "records": _util.RECORDS, "pbc_cache": pbc,
                       "out": os.path.join(cls.tmp, "out"), "units_ceiling": cls.CEILING, "batch_size": 8,
                       "approvers": ["Ann Auditor", "Bob Reviewer"], "cortea_token_env": "TEST_PROTOCOL_TOKEN",
                       "cortea_api_url": "http://127.0.0.1:%d" % cls.srv.server_address[1],
                       "ai": {"mode": cls.MODE, "provider": cls.PROVIDER}}, f)
        os.environ["TEST_PROTOCOL_TOKEN"] = "fake-token-for-tests"
        cls.saved_url = os.environ.get("CORTEA_API_URL")
        cls.saved_key = os.environ.get("CORTEA_API_KEY")
        cls.cfg = P.load_config(cls.cfg_path)
        cls.log = []
        cls.walk()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for k, v in (("CORTEA_API_URL", cls.saved_url), ("CORTEA_API_KEY", cls.saved_key)):
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def cli(cls, *args):
        rc, out = quiet(P.main, list(args[:1]) + ["--config", cls.cfg_path] + list(args[1:]))
        cls.log.append((args, rc, out))
        return rc, out

    def state(self):
        return P.load_state(self.cfg)

    def pbc_posts(self):
        return [p for p in POSTS if p["path"].endswith("/pbc")]


class ColdStartCeiling(Base):
    """Empty PBC cache, ceiling 3 units, batch size 8: stop 1, approval, purchase never above the ceiling."""
    CEILING = 3

    @classmethod
    def walk(cls):
        cls.rc1, cls.out1 = cls.cli("run")
        cls.posts_before = len(POSTS)
        cls.batch1 = P.read_json(P.batch_path(cls.cfg, 1))
        cls.rc_bad, _ = cls.cli("approve-batch", "1", "--by", "Mallory")
        cls.rc_ok, _ = cls.cli("approve-batch", "1", "--by", "Ann Auditor")
        cls.rc2, cls.out2 = cls.cli("run")
        cls.rc3, cls.out3 = cls.cli("run")  # resumable: nothing is bought twice

    def test_stops_for_batch_approval_before_any_request(self):
        self.assertEqual(self.rc1, P.WAIT)
        self.assertIn("STOP 1", self.out1)
        self.assertEqual(self.posts_before, 0)
        self.assertEqual(self.batch1["status"], "proposed")
        self.assertEqual(len(self.batch1["entry_ids"]), 3)  # min(batch size 8, ceiling 3)

    def test_only_named_approver(self):
        self.assertEqual(self.rc_bad, 2)
        self.assertEqual(self.rc_ok, 0)

    def test_never_exceeds_ceiling(self):
        self.assertEqual(len(self.pbc_posts()), 3)
        self.assertLessEqual(P.units_spent(self.cfg["pbc_cache"]), 3)
        self.assertFalse(os.path.exists(P.batch_path(self.cfg, 2)))
        for p in self.pbc_posts():
            self.assertEqual(p["auth"], "Bearer fake-token-for-tests")
            self.assertIn(p["body"]["transaction_ids"][0], self.batch1["entry_ids"])

    def test_completes_in_none_mode(self):
        self.assertIn(self.rc2, (0, P.WAIT))
        self.assertEqual(self.state()["stage"], "approval")
        self.assertEqual(self.state()["batches"][0]["status"], "bought")

    def test_token_not_written(self):
        for root, _, files in os.walk(self.cfg["out"]):
            for fn in files:
                with open(os.path.join(root, fn), "rb") as f:
                    self.assertNotIn(b"fake-token-for-tests", f.read())


class FullCacheNone(Base):
    """Full Practice cache, ai.mode none: decline the batch, stop 2, approve one finding, submit only that one."""
    CEILING = 930  # 923 units already logged in the sample cache: 7 left
    COPY_CACHE = True

    @classmethod
    def walk(cls):
        cls.rc1, cls.out1 = cls.cli("run")
        cls.batch1 = P.read_json(P.batch_path(cls.cfg, 1))
        cls.cli("decline-batch", "1", "--by", "Bob Reviewer")
        cls.rc2, cls.out2 = cls.cli("run")
        cls.st2 = P.load_state(cls.cfg)
        cls.rc_bad, _ = cls.cli("approve-finding", "p-00105", "--by", "Mallory")
        cls.rc_same, _ = cls.cli("approve-finding", "p-00105", "--by", "Ann Auditor", "--second-reviewer", "Ann Auditor")
        cls.rc_ok, _ = cls.cli("approve-finding", "p-00105", "--by", "Ann Auditor", "--second-reviewer", "Bob Reviewer")
        cls.rc_dry, cls.out_dry = cls.cli("submit")
        cls.posts_after_dry = len(POSTS)
        cls.rc_send, cls.out_send = cls.cli("submit", "--send")

    def test_batch_within_remaining_units(self):
        self.assertEqual(self.rc1, P.WAIT)
        self.assertLessEqual(len(self.batch1["entry_ids"]), 7)
        self.assertEqual(self.pbc_posts(), [])

    def test_stop_two_waits_for_auditor(self):
        self.assertEqual(self.rc2, P.WAIT)
        self.assertIn("STOP 2", self.out2)
        pend = [p for p, s in self.st2["findings"].items() if s["status"] == "pending_approval"]
        self.assertIn("p-00105", pend)
        self.assertGreaterEqual(len(pend), 5)

    def test_approval_rules(self):
        self.assertEqual(self.rc_bad, 2)
        self.assertEqual(self.rc_same, 2)
        self.assertEqual(self.rc_ok, 0)

    def test_submits_only_approved(self):
        self.assertEqual(self.rc_dry, 0)
        self.assertIn("dry run", self.out_dry)
        self.assertEqual(self.posts_after_dry, 0)
        acc = [p for p in POSTS if p["path"].endswith("/accuse")]
        self.assertEqual(len(acc), 1, self.out_send)
        self.assertEqual(acc[0]["body"]["name"], "Nora S. Keston")
        self.assertFalse(any(k.startswith("_") for k in acc[0]["body"]))
        self.assertIn("Severity:", acc[0]["body"]["reasoning"])
        self.assertEqual(self.state()["findings"]["p-00105"]["status"], "submitted")


class McpMode(Base):
    """ai.mode mcp: the protocol waits for the client's agent; the write tool validates every result."""
    CEILING = 923  # nothing left to buy
    COPY_CACHE = True
    MODE = "mcp"

    @classmethod
    def walk(cls):
        cls.rc1, cls.out1 = cls.cli("run")
        cls.tasks = P.open_tasks(cls.cfg)

    def call(self, name, args):
        a = mcp_server.argparse.Namespace(engagement=None, ledger=None, records=None, pbc=None, dataset=None,
                                          journal=None, protocol_config=self.cfg_path)
        st = P.load_state(self.cfg)
        a.engagement = os.path.join(st["screen_dir"], "engagement.json")
        a.ledger, a.records, a.pbc, a.dataset = self.cfg["ledger"], self.cfg["records"], self.cfg["pbc_cache"], "practice"
        E = mcp_server.Engagement(a)
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": args}}]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mcp_server.serve(E, io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"))
        lines = [json.loads(x) for x in buf.getvalue().splitlines()]
        names = [t["name"] for t in lines[0]["result"]["tools"]]
        return names, json.loads(lines[1]["result"]["content"][0]["text"])

    def test_waits_for_agent(self):
        self.assertEqual(self.rc1, P.WAIT)
        roles = {t["role"] for t in self.tasks}
        self.assertEqual(roles, {"reader", "defender", "writer"})

    def test_rejects_document_not_received(self):
        names, res = self.call("submit_role_result", {"role": "defender", "case_id": "p-00105", "result": {
            "verdict": "objection", "objections": [{"text": "x", "document_id": "doc-00000000000000000000", "quote": "x"}]}})
        self.assertIn("submit_role_result", names)
        self.assertEqual(res["status"], "rejected")
        self.assertTrue(any(e.startswith("DOCUMENT") for e in res["errors"]))

    def test_rejects_unknown_entry_and_bad_quote(self):
        _, task = self.call("get_task", {"role": "defender", "case_id": "p-00105"})
        did = task["material"]["documents"][0]["document_id"]
        _, res = self.call("submit_role_result", {"role": "defender", "case_id": "p-00105", "result": {
            "verdict": "doubt", "objections": [{"text": "x", "document_id": did, "quote": "words that are not there zzq"}],
            "extra_entries": ["GJ-0000-0000000"]}})
        self.assertEqual(res["status"], "rejected")
        codes = {e.split(":")[0] for e in res["errors"]}
        self.assertTrue({"QUOTE", "ENTRY"} <= codes, res["errors"])

    def test_writer_cannot_add_documents(self):
        _, task = self.call("get_task", {"role": "writer", "case_id": "p-00105"})
        other = [d for d in sorted(P.R.Context(self.cfg["ledger"], self.cfg["records"], self.cfg["pbc_cache"]).docs())
                 if d not in task["document_ids"]][0]
        _, res = self.call("submit_role_result", {"role": "writer", "case_id": "p-00105", "result": {
            "reasoning": "A long enough reasoning text that cites one more document than the draft did.",
            "document_ids": task["document_ids"] + [other]}})
        self.assertEqual(res["status"], "rejected")
        self.assertTrue(any(e.startswith("SCOPE") for e in res["errors"]))

    def test_zz_valid_results_let_protocol_continue(self):
        for t in P.open_tasks(self.cfg):
            _, task = self.call("get_task", {"role": t["role"], "case_id": t["case_id"]})
            if t["role"] == "reader":
                r = {"people": [], "next_requests": []}
            elif t["role"] == "defender":
                r = {"verdict": "no_objection", "objections": []}
            else:
                r = {"reasoning": task["material"]["draft"]["reasoning"][:3000], "document_ids": task["document_ids"]}
            _, res = self.call("submit_role_result", {"role": t["role"], "case_id": t["case_id"], "result": r})
            self.assertEqual(res["status"], "accepted", (t, res))
        rc, out = self.cli("run")
        self.assertEqual(rc, P.WAIT)
        self.assertIn("STOP 2", out)
        self.assertEqual(self.state()["stage"], "approval")


class ApiModeFakeBackend(Base):
    """ai.mode api with a pluggable provider: judge holds, defender blocks, writer with a made-up amount is rejected."""
    CEILING = 930
    COPY_CACHE = True
    MODE = "api"
    PROVIDER = "tests.fake_ai:Backend"

    @classmethod
    def walk(cls):
        del fake_ai.CALLS[:]
        fake_ai.BLOCK.clear()
        fake_ai.BLOCK.add("p-00326")
        cls.rc1, _ = cls.cli("run")
        cls.batch1 = P.read_json(P.batch_path(cls.cfg, 1))
        cls.cli("approve-batch", "1", "--by", "Ann Auditor")
        cls.rc_b2, _ = cls.cli("run")
        cls.batch2 = P.read_json(P.batch_path(cls.cfg, 2))
        cls.cli("decline-batch", "2", "--by", "Ann Auditor")
        cls.rc2, cls.out2 = cls.cli("run")
        cls.st = P.load_state(cls.cfg)

    def test_judge_can_only_hold(self):
        self.assertEqual(len(self.batch1["held"]), 1)
        self.assertNotIn(self.batch1["held"][0], self.batch1["entry_ids"])
        bought = [p["body"]["transaction_ids"][0] for p in self.pbc_posts()]
        self.assertNotIn(self.batch1["held"][0], bought)

    def test_ceiling_and_packet_reader_leads(self):
        self.assertLessEqual(len(self.pbc_posts()), 7)
        self.assertLessEqual(P.units_spent(self.cfg["pbc_cache"]), 930)
        self.assertLessEqual(len(self.batch2["entry_ids"]), 930 - P.units_spent(self.cfg["pbc_cache"]))
        self.assertEqual(self.st["packet_reads"]["packets-1"], "accepted")
        self.assertIn("GJ-2025-0000002", self.st.get("reader_requests", []))

    def test_defender_blocks(self):
        self.assertEqual(self.st["findings"]["p-00326"]["status"], "blocked_by_defender")

    def test_writer_amount_check_keeps_core_text(self):
        d = P.read_json(self.st["findings"]["p-00019"]["file"])
        self.assertNotIn("999,999.99", d["reasoning"])
        self.assertTrue(self.st["findings"]["p-00019"]["ai"]["writer"].startswith("rejected"))
        ok = P.read_json(self.st["findings"]["p-00105"]["file"])
        self.assertTrue(ok["reasoning"].startswith("Rewritten by the fake writer."))
        self.assertEqual(self.st["findings"]["p-00105"]["status"], "pending_approval")
        for pid, s in self.st["findings"].items():  # a writer result never turns a ready finding into a failing one
            self.assertIn(s["status"], ("pending_approval", "blocked_by_defender"), (pid, s))


if __name__ == "__main__":
    unittest.main()
