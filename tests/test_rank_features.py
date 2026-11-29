"""Ranking model for the next PBC request: off without a model file, transparent when present."""
import os
import sys
import json
import datetime
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cortea_fraud_agent import rank_features as RF  # noqa: E402
from cortea_fraud_agent.ledger_lib import Entry  # noqa: E402


def entry(eid, src, day, amt, memo=""):
    e = Entry(eid, datetime.date(2025, 1, day), src, "D", memo, "A", "B", "p-1", "p-2", "posted")
    e.lines.append(("CASH 001 Cash" if src == "Cash Disbursements" else "AP 001 Accounts payable", 0.0, amt, "", ""))
    e.lines.append(("EXP 001", amt, 0.0, "", ""))
    return e


class Rank(unittest.TestCase):
    def setUp(self):
        self.E = {"GJ-1": entry("GJ-1", "Accounts Payable", 1, 100.0), "GJ-2": entry("GJ-2", "Cash Disbursements", 2, 100.0, "Wire payment")}
        self.f = {"scheme_id": 2, "entries": ["GJ-1", "GJ-2"], "suspects": {}}

    def test_features_use_known_names(self):
        x = RF.features(self.f, "GJ-2", self.E, ["GJ-1", "GJ-2"])
        self.assertTrue(set(x) <= set(RF.FEATURE_NAMES))
        self.assertEqual((x["scheme_2"], x["src_cd"], x["outflow"], x["is_last"]), (1.0, 1.0, 1.0, 1.0))

    def test_no_model_file_means_rules(self):
        self.assertIsNone(RF.load_model(os.path.join(tempfile.mkdtemp(), "missing.json")))

    def test_model_ranks_and_explains(self):
        p = os.path.join(tempfile.mkdtemp(), "m.json")
        with open(p, "w") as fh:
            json.dump({"version": "t", "bias": -1.0, "weights": {"src_cd": 2.0, "outflow": 1.0}}, fh)
        ranked = RF.rank(self.f, self.E, ["GJ-1", "GJ-2"], RF.load_model(p))
        self.assertEqual(ranked[0][0], "GJ-2")
        self.assertGreater(ranked[0][1], ranked[1][1])
        self.assertEqual([k for k, _ in ranked[0][2]], ["src_cd", "outflow"])


if __name__ == "__main__":
    unittest.main()
