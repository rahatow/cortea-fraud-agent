"""Review gate: a finding that names a person passes only with a document that ties the money to that person.

The PBC documents here are small synthetic files written to a temporary folder; the ledger and records are the sample.
"""
import os
import json
import pathlib
import tempfile
import unittest

import sys  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests._util import LEDGER, RECORDS, write
from cortea_fraud_agent import review_gate as G

PERSON = ("Jude B. Fairridge", "p-00006")
HOUSEHOLD = "Nina Q. Testwell"
ACCOUNT = "ACCT-000000000777"

PERSONNEL = """<html><body><h1>Personnel file</h1><p>Employee {name}</p><p>Person ID {pid}</p>
<p>Home address</p><p>12 Test Street; Sampleton</p><p>Payroll account</p><p>ACCT-000000000111</p>
<p>Expense reimbursement account</p><p>None recorded</p><p>Monthly gross pay</p><p>5,000.00</p>
<h2>Emergency contacts and household</h2><table><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr>
<tr><td>{hh}</td><td>partner</td><td>12 Test Street; Sampleton</td></tr></table><h2>HR actions</h2></body></html>"""
HOLDER = """<html><body><h1>Bank details on file</h1><p>Account</p><p>{acct}</p><p>Account holder</p><p>{holder}</p>
<p>Holder address</p><p>{addr}</p></body></html>"""


def wire_entry(entries):
    for k, v in entries.items():
        r = v[0]
        if (r["Source"] == "Cash Disbursements" and r.get("Status", "").lower() == "posted"
                and PERSON[1] not in (r.get("Preparer ID"), r.get("Approver ID"))):
            return k
    raise AssertionError("no payment entry in sample")


class ReviewGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pre = G.preload(LEDGER, RECORDS)
        cls.tx = wire_entry(cls.pre["entries"])

    def make_pbc(self, holder, addr="12 Test Street; Sampleton", docs_dir=True):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        root = pathlib.Path(tmp)
        (root / "pbc").mkdir()
        (root / "pbc" / (self.tx + ".json")).write_text(json.dumps({"documents": [
            {"document_id": "doc-test-holder", "filename": "account_holder-%s.html" % ACCOUNT},
            {"document_id": "doc-test-person", "filename": "personnel_file-%s.html" % PERSON[1]}]}), encoding="utf-8")
        if docs_dir:
            (root / "docs").mkdir()
            (root / "docs" / ("doc-test-holder__account_holder-%s.html" % ACCOUNT)).write_text(
                HOLDER.format(acct=ACCOUNT, holder=holder, addr=addr), encoding="utf-8")
            (root / "docs" / ("doc-test-person__personnel_file-%s.html" % PERSON[1])).write_text(
                PERSONNEL.format(name=PERSON[0], pid=PERSON[1], hh=HOUSEHOLD), encoding="utf-8")
        return tmp

    def submission(self, **kw):
        p = {"name": PERSON[0], "employee_id": PERSON[1], "transaction_ids": [self.tx],
             "document_ids": ["doc-test-holder", "doc-test-person"],
             "reasoning": "Payment %s went to %s held by %s, partner of %s per the personnel file." % (self.tx, ACCOUNT, HOUSEHOLD, PERSON[0]),
             "_pbc_ids": [self.tx], "_traps_checked": [], "_approved_by": "Auditor A", "_second_reviewer": "Reviewer B"}
        p.update(kw)
        p.setdefault("_approval_digest", G.approval_digest(p))  # as `approve` records it
        return p

    def check(self, payload, pbc):
        return G.evaluate_finding(payload, LEDGER, RECORDS, pbc, preloaded=self.pre)

    def test_passes_when_household_holds_the_account(self):
        r = self.check(self.submission(), self.make_pbc(HOUSEHOLD))
        self.assertEqual(r["verdict"], "PASS", r["errors"])
        self.assertTrue(any(e.startswith("HOUSEHOLD_MATCH") for e in r["checks"]["doc_benefit_link"]["evidence"]))
        self.assertNotIn("_approved_by", r["api_payload"])  # review metadata is never sent

    def test_rejects_control_breach_without_money_link(self):
        r = self.check(self.submission(), self.make_pbc("Omar Z. Stranger", addr="1 Other Road; Elsewhere"))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(r["errors"])
        self.assertTrue(all(e.startswith("Q7_") for e in r["errors"]), r["errors"])

    def test_rejects_text_claim_when_documents_are_not_local(self):
        r = self.check(self.submission(_benefit_link="the supplier belongs to his family"), self.make_pbc(HOUSEHOLD, docs_dir=False))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(all(e.startswith("Q7_NO_BENEFIT_LINK") for e in r["errors"]), r["errors"])

    def test_rejects_without_named_approver(self):
        r = self.check(self.submission(_approved_by=""), self.make_pbc(HOUSEHOLD))
        self.assertEqual([e.split(":")[0] for e in r["errors"]], ["APPROVAL"])

    def test_rejects_a_finding_changed_after_approval(self):
        p = self.submission()
        p["transaction_ids"] = p["transaction_ids"] + ["GJ-2025-0000001"]
        r = self.check(p, self.make_pbc(HOUSEHOLD))
        self.assertIn("APPROVAL", [e.split(":")[0] for e in r["errors"]])
        r = self.check(dict(self.submission(), _approval_digest=None), self.make_pbc(HOUSEHOLD))
        self.assertIn("APPROVAL", [e.split(":")[0] for e in r["errors"]])

    def test_benefit_note_may_be_structured(self):
        r = self.check(self.submission(_benefit_link={"kind": "bonus", "doc": "doc-test-holder"}), self.make_pbc(HOUSEHOLD))
        self.assertIn("bonus", r["checks"]["benefit_link_note"])  # a dict note is kept as text, not a crash

    def test_rejects_unsafe_pbc_ids(self):
        r = self.check(self.submission(_pbc_ids=["../../etc/passwd", self.tx]), self.make_pbc(HOUSEHOLD))
        self.assertIn("SCHEMA", [e.split(":")[0] for e in r["errors"]])

    def test_rejects_same_person_as_second_reviewer(self):
        r = self.check(self.submission(_second_reviewer="auditor a"), self.make_pbc(HOUSEHOLD))
        self.assertEqual([e.split(":")[0] for e in r["errors"]], ["SECOND_REVIEWER"])

    def test_rejects_entries_that_are_not_in_the_ledger(self):
        r = self.check(self.submission(reasoning="Also GJ-2099-9999999 was paid to %s held by %s, the partner." % (ACCOUNT, HOUSEHOLD)),
                       self.make_pbc(HOUSEHOLD))
        self.assertIn("GROUNDING", [e.split(":")[0] for e in r["errors"]])


if __name__ == "__main__":
    unittest.main()


class BrokenPbcFiles(unittest.TestCase):
    """Damaged PBC responses or logs must not stop the run and must not count as evidence."""

    def test_core_skips_unreadable_files(self):
        import contextlib
        import io
        from cortea_fraud_agent import audit
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        os.makedirs(os.path.join(tmp, "pbc"))
        os.makedirs(os.path.join(tmp, "docs"))
        write(os.path.join(tmp, "pbc", "GJ-2025-0000001.json"), "{not json")
        write(os.path.join(tmp, "pbc", "GJ-2025-0000002.json"), "[1, 2]")
        write(os.path.join(tmp, "requests.jsonl"), '{"txid": "GJ-2025-0000001", "http": 200}\n{broken\n')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            docs = audit.Docs(tmp)
            rows = audit.read_jsonl(os.path.join(tmp, "requests.jsonl"))
        self.assertEqual(docs.by_tx, {})
        self.assertEqual(len(rows), 1)
        self.assertIn("skipped", err.getvalue())

    def test_gate_treats_unreadable_response_as_missing(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp))
        os.makedirs(os.path.join(tmp, "pbc"))
        write(os.path.join(tmp, "pbc", "GJ-2025-0000001.json"), "[1, 2]")
        valid, missing, _ = G.load_received_doc_ids(tmp, ["GJ-2025-0000001"])
        self.assertEqual((valid, missing), (set(), ["GJ-2025-0000001"]))
