"""Practice look-alikes: people the Cortea Practice API cleared, or who only look like a beneficiary.

29 submissions (tests/data/practice_lookalikes.json): the rejected Practice findings, look-alikes found while
screening (shared home addresses, undisclosed ownership, a partner as owner of a supplier, disclosed interests),
three cases from an independent review (an old payroll account that is also a real supplier's account, an allowance
paid openly to the employee) and seven from a sweep of every employee against every received PBC response (open
allowances, own expense claims paid to a partner's account on file, payroll paid to a reused old account). The review gate must stop every one of them with a substantive error, and a wide
screening run must still draft only the six people the Practice API confirmed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from ._util import LEDGER, RECORDS, SAMPLE

from cortea_fraud_agent import review_gate as G  # noqa: E402  (after _util puts the package on sys.path)

PBC = os.path.join(SAMPLE, "pbc")
CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "practice_lookalikes.json")
CONFIRMED = ["p-00019", "p-00105", "p-00293", "p-00326", "p-00339", "p-00343"]


class PracticeLookalikes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pre = G.preload(LEDGER, RECORDS)
        with open(CASES, encoding="utf-8") as fh:
            cls.cases = json.load(fh)

    def test_gate_stops_every_lookalike(self):
        self.assertEqual(len(self.cases), 29)
        passed = []
        for c in self.cases:
            res = G.evaluate_finding(dict(c["payload"]), LEDGER, RECORDS, PBC, preloaded=self.pre)
            codes = [e.split(":", 1)[0] for e in res["errors"]]
            with self.subTest(case=c["id"]):
                self.assertEqual(res["verdict"], "FAIL", c["id"])
                self.assertTrue(any(code in codes for code in c["expected_codes"]),
                                "%s: expected one of %s, got %s" % (c["id"], c["expected_codes"], codes))
            if res["verdict"] == "PASS":
                passed.append(c["id"])
        self.assertEqual(passed, [])

    def test_wide_run_drafts_only_confirmed(self):
        out = tempfile.mkdtemp()
        try:
            r = subprocess.run([sys.executable, "-m", "cortea_fraud_agent", "run", "--ledger", LEDGER, "--records", RECORDS,
                                "--pbc", PBC, "--out", out, "--max-findings", "400", "--per-scheme", "100",
                                "--max-per-scheme", "100"],
                               cwd=os.path.dirname(SAMPLE), capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            drafts = sorted(f[:-5] for f in os.listdir(os.path.join(out, "submissions")) if f.endswith(".json"))
            self.assertEqual(drafts, CONFIRMED)
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
