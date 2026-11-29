"""Two people behind one supplier stay two cases.

Synthetic engagement (tests/data/two_beneficiaries): one active supplier with 8 clean invoices, and two employees who
each had part of its payments sent to their own account. Before the fix the core merged the two findings because they
share most entries: the first person disappeared and their entries went into the second person's draft. Each draft
must also cite only that person's own payments: none of the other person's entries and none of the clean invoices.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from ._util import SAMPLE

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "two_beneficiaries")


class TwoBeneficiaries(unittest.TestCase):
    def test_two_drafts_each_with_only_its_own_entries(self):
        with open(os.path.join(DATA, "manifest.json"), encoding="utf-8") as fh:
            m = json.load(fh)
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        r = subprocess.run([sys.executable, "-m", "cortea_fraud_agent", "run", "--ledger", os.path.join(DATA, "ledger.csv"),
                            "--records", os.path.join(DATA, "records"), "--pbc", os.path.join(DATA, "pbc"), "--out", out],
                           cwd=os.path.dirname(SAMPLE), capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        sub = os.path.join(out, "submissions")
        drafts = sorted(f[:-5] for f in os.listdir(sub) if f.endswith(".json"))
        self.assertEqual(drafts, sorted(c["pid"] for c in m["culprits"]))
        self.assertEqual(len(drafts), m["expected_draft_count"])
        for c in m["culprits"]:
            with open(os.path.join(sub, c["pid"] + ".json"), encoding="utf-8") as fh:
                d = json.load(fh)
            with self.subTest(person=c["pid"]):
                self.assertEqual(d["_guard"], "READY_FOR_REVIEW")
                cited = set(d["transaction_ids"])
                self.assertFalse(cited & set(c["forbidden_tx_ids"]), sorted(cited & set(c["forbidden_tx_ids"])))
                self.assertTrue(cited <= set(c["own_tx_ids"]), sorted(cited - set(c["own_tx_ids"])))
                self.assertGreaterEqual(len(cited), 4)  # the four payments to the person's own account


if __name__ == "__main__":
    unittest.main()
