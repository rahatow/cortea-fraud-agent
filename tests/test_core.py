"""The core on the sample engagement: findings, evidence that points to real entries, no beneficiary without documents."""
import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest

import sys  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests._util import LEDGER, RECORDS, read  # noqa: F401  (sets sys.path)
from cortea_fraud_agent import audit
from cortea_fraud_agent.ledger_lib import load_ledger


def options(out, **kw):
    a = dict(ledger=LEDGER, records=RECORDS, out=out, pbc=None, materiality=None, company="Sample client",
             engagement_id="ENG-TEST", min_score=0.6, max_findings=60, per_scheme=3, floor=0.15, max_per_scheme=12)
    a.update(kw)
    return argparse.Namespace(**a)


class CoreOnSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            audit.run(options(cls.tmp.name))
        cls.stderr = err.getvalue()
        cls.eng = json.loads(read(os.path.join(cls.tmp.name, "engagement.json")))
        cls.ledger = load_ledger(LEDGER)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_detector_fails(self):
        self.assertNotIn("failed", self.stderr)

    def test_findings_cover_several_schemes(self):
        f = self.eng["findings"]
        self.assertGreaterEqual(len(f), 20)
        self.assertGreaterEqual(len({x["scheme_id"] for x in f}), 6)

    def test_every_finding_cites_ledger_entries_that_exist(self):
        for f in self.eng["findings"]:
            self.assertTrue(f["entries"], f["id"])
            for e in f["entries"]:
                self.assertIn(e, self.ledger, f["id"])
            refs = [ev["ref"] for ev in f["evidence"] if ev["kind"] == "ledger"]
            self.assertTrue(refs, f["id"])

    def test_no_beneficiary_without_pbc_documents(self):
        for f in self.eng["findings"]:
            self.assertIsNone(f["beneficiary"], f["id"])
            link = [c for c in f["checks"] if c["name"] == "benefit_link"][0]
            self.assertEqual(link["result"], "fail")
            self.assertIsNotNone(f["next_request"], f["id"])  # the auditor gets one document to request

    def test_findings_are_drafts_for_review(self):
        for f in self.eng["findings"]:
            self.assertEqual(f["status"], "draft")
            self.assertIsNone(f["review"]["by"])

    def test_materiality_from_trial_balance(self):
        levels = {f["severity"]["level"] for f in self.eng["findings"]}
        self.assertIn("high", levels)
        self.assertTrue(all(f["severity"]["materiality_pct"] is not None for f in self.eng["findings"]))


if __name__ == "__main__":
    unittest.main()
