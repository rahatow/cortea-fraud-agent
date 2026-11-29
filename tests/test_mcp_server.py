"""Evidence Gate over the real protocol (stdio JSON-RPC) on the sample engagement.

1. Handshake, tool list, list_findings, get_finding, get_source; paths outside records are refused.
2. check_claim on every finding we submitted to the Cortea Practice evaluation service (sample/pbc/accusations.jsonl):
   the gate passes the ones the service confirmed and stops the ones it rejected.
"""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT = os.path.dirname(HERE)
sys.path.insert(0, PRODUCT)
from tests._util import LEDGER, RECORDS, SAMPLE  # noqa: E402

PBC = os.path.join(SAMPLE, "pbc")


class Client(object):
    def __init__(self, cmd):
        self.p = subprocess.Popen(cmd, cwd=PRODUCT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
        self.n = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        return None if notify else json.loads(self.p.stdout.readline())

    def call(self, name, args):
        res = self.send("tools/call", {"name": name, "arguments": args})["result"]
        text = res["content"][0]["text"]
        return res.get("isError"), (json.loads(text) if not res.get("isError") else text)

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=30)


class EvidenceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = Client([sys.executable, "-m", "cortea_fraud_agent", "mcp", "--engagement",
                        os.path.join(SAMPLE, "engagement.json"), "--ledger", LEDGER, "--records", RECORDS, "--pbc", PBC])
        r = cls.c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "0"}})
        cls.init = r["result"]
        cls.c.send("notifications/initialized", notify=True)

    @classmethod
    def tearDownClass(cls):
        cls.c.close()

    def test_handshake_and_tools(self):
        self.assertEqual(self.init["serverInfo"]["name"], "evidence-gate")
        self.assertIn("instructions", self.init)
        names = [t["name"] for t in self.c.send("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["list_findings", "get_finding", "get_source", "check_claim", "list_leads"])
        self.assertEqual(self.c.send("no/such").get("error", {}).get("code"), -32601)

    def test_read_tools(self):
        err, lf = self.c.call("list_findings", {"with_beneficiary_only": True, "limit": 50})
        self.assertFalse(err)
        self.assertGreaterEqual(lf["returned"], 6)
        err, gf = self.c.call("get_finding", {"id": lf["findings"][0]["id"]})
        self.assertFalse(err)
        self.assertTrue(gf["beneficiary"] and gf["evidence"])
        err, src = self.c.call("get_source", {"ref": gf["entries"][0]})
        self.assertFalse(err)
        self.assertIn(gf["entries"][0], src["text"])
        err, src = self.c.call("get_source", {"ref": "records:company/staff-directory.csv", "max_chars": 300})
        self.assertIn("Person ID", src["text"])
        err, _ = self.c.call("get_source", {"ref": "records:../../.env"})
        self.assertTrue(err)
        err, res = self.c.call("check_claim", {"person": "Nobody Atall", "entry_ids": ["GJ-2025-0000001"], "document_ids": ["doc-00"]})
        self.assertEqual(res["status"], "not_supported")

    def test_list_leads_names_nobody(self):
        err, res = self.c.call("list_leads", {"limit": 15})
        self.assertFalse(err, res)
        self.assertEqual(res["returned"], 15)
        self.assertIn("not findings", res["note"])
        top = [r["person"] for r in res["leads"]]
        # the six people the Practice API confirmed are among the first 15 leads of 350 on all 5,116 documents
        for pid in ("p-00019", "p-00105", "p-00293", "p-00326", "p-00339", "p-00343"):
            self.assertIn(pid, top)
        self.assertFalse(any("name" in r for r in res["leads"]))
        err, one = self.c.call("list_leads", {"person": top[0]})
        self.assertFalse(err, one)
        self.assertTrue(one["signals"])
        self.assertTrue(all(s["signal"][0] in "ABCDEX" for s in one["signals"]))

    def test_replay_of_all_evaluation_service_answers(self):
        rows = []
        with open(os.path.join(PBC, "accusations.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                rec = json.loads(line)
                resp = rec.get("response") or {}
                path = os.path.join(PBC, rec["accusation"])
                if "correct" in resp and os.path.exists(path):
                    rows.append((path, bool(resp["correct"])))
        seen, tp, fn, tn, fp = set(), 0, 0, 0, 0
        for path, correct in rows:
            with open(path, encoding="utf-8") as fh:
                p = json.load(fh)
            key = (p["name"], tuple(sorted(p["transaction_ids"])), correct)
            if key in seen:
                continue
            seen.add(key)
            err, res = self.c.call("check_claim", {"person": p["name"], "entry_ids": p["transaction_ids"],
                                                   "document_ids": p.get("document_ids", [])})
            ok = (not err) and res["status"] == "ready_for_human_review"
            tp += ok and correct
            fn += (not ok) and correct
            tn += (not ok) and (not correct)
            fp += ok and (not correct)
        self.assertEqual((tp, fn, tn, fp), (6, 0, 13, 0))


if __name__ == "__main__":
    unittest.main()
