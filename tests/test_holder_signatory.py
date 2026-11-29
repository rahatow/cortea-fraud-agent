"""Review gate: an account held or signed for by the person under another payee name.

Each case adds one synthetic document to a real Practice PBC response (tests/data/holder_signatory.json):
a new account whose account holder is the person (HOLDER_MATCH) or whose authorized signatory is the person
(SIGNATORY_MATCH) on someone else's payment must pass; an allowance paid openly to the person's own new account
must fail Q7.
"""
import glob
import json
import os
import shutil
import tempfile
import unittest

from ._util import LEDGER, RECORDS, SAMPLE

from cortea_fraud_agent import review_gate as G  # noqa: E402  (after _util puts the package on sys.path)

PBC = os.path.join(SAMPLE, "pbc")
CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "holder_signatory.json")


class HolderSignatory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pre = G.preload(LEDGER, RECORDS)
        with open(CASES, encoding="utf-8") as fh:
            cls.cases = json.load(fh)["cases"]

    def pbc_with(self, case):
        """A PBC folder with the real response for the entry plus the synthetic documents."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        os.makedirs(os.path.join(t, "pbc"))
        os.makedirs(os.path.join(t, "docs"))
        tx = case["pbc_tx_id"]
        with open(os.path.join(PBC, "pbc", tx + ".json"), encoding="utf-8") as fh:
            resp = json.load(fh)
        for d in resp["documents"]:
            for src in glob.glob(os.path.join(PBC, "docs", d["document_id"] + "__*")):
                shutil.copy(src, os.path.join(t, "docs"))
        for sd in case["synthetic_docs"]:
            with open(os.path.join(t, "docs", sd["document_id"] + "__" + sd["filename"]), "w", encoding="utf-8") as fh:
                fh.write(sd["html"])
            resp["documents"].append({"document_id": sd["document_id"], "filename": sd["filename"]})
        with open(os.path.join(t, "pbc", tx + ".json"), "w", encoding="utf-8") as fh:
            json.dump(resp, fh)
        return t

    def test_cases(self):
        self.assertEqual(len(self.cases), 3)
        for c in self.cases:
            with self.subTest(case=c["id"]):
                p = dict(c["payload"])
                p["_approval_digest"] = G.approval_digest(p)  # as `approve` records it
                res = G.evaluate_finding(p, LEDGER, RECORDS, self.pbc_with(c), preloaded=self.pre)
                self.assertEqual(res["verdict"], c["expected_verdict"], res["errors"])
                if c["expected_verdict"] == "PASS":
                    ev = res["checks"]["doc_benefit_link"]["evidence"]
                    self.assertTrue(any(e.startswith(c["expected"]) for e in ev), ev)
                else:
                    self.assertIn(c["expected"], [e.split(":", 1)[0] for e in res["errors"]])
                    self.assertNotIn("IDENTITY", [e.split(":", 1)[0] for e in res["errors"]])


if __name__ == "__main__":
    unittest.main()
