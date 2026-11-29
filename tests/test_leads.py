"""Leads for review on unfamiliar document layouts.

The 21 PBC responses the core requests on Practice starting from an empty cache are copied three times: as received;
with the field labels renamed; with the labels and the document types renamed. The core reads documents by their
labels and types, so it drafts 6, 1 and 0 of the six people the Practice API confirmed. The leads layer reads values
and keeps all six among its leads in every copy.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from ._util import LEDGER, RECORDS, SAMPLE

from cortea_fraud_agent import leads as L  # noqa: E402  (after _util puts the package on sys.path)

PBC = os.path.join(SAMPLE, "pbc")
CONFIRMED = ["p-00019", "p-00105", "p-00293", "p-00326", "p-00339", "p-00343"]
COLD_RUN = ["GJ-2025-0000167", "GJ-2025-0002062", "GJ-2025-0002100", "GJ-2025-0009923", "GJ-2025-0015702",
            "GJ-2025-0015788", "GJ-2025-0017409", "GJ-2025-0020869", "GJ-2025-0024512", "GJ-2025-0026101",
            "GJ-2025-0029611", "GJ-2025-0029907", "GJ-2025-0031348", "GJ-2025-0032912", "GJ-2025-0035807",
            "GJ-2025-0036629", "GJ-2025-0037100", "GJ-2025-0039329", "GJ-2025-0039831", "GJ-2026-0044274",
            "GJ-2026-0044463"]
LABELS = {"Accepted by": "Received by", "Account holder": "Account owner", "Holder address": "Owner address",
          "Stores log entry": "Warehouse journal", "Home address": "Residential address", "Payroll account": "Salary account",
          "Paid to account": "Credited account", "Requested by": "Ordered by", "Set up from": "Created from",
          "Account entered on that payment by": "Account captured by", "Changed by": "Edited by", "Changed at": "Edited at",
          "Supplier onboarded by": "Vendor introduced by", "Claimant": "Submitted by",
          "Payee name as keyed": "Beneficiary name entered", "Address as keyed": "Beneficiary address entered",
          "Person ID": "Staff ID", "Approved by": "Authorised by", "Prepared by": "Drafted by", "Claimed": "Requested amount",
          "Total claimed": "Total requested", "Shareholders": "Owners of record", "Members": "Owners of record",
          "Entity": "Legal entity"}
TYPES = {"account_holder": "bank_details", "goods_receipt": "grn", "payee_setup": "beneficiary_record",
         "personnel_file": "hr_file", "payslip": "salary_slip", "purchase_order": "po",
         "entry_change_history": "audit_trail", "vendor_change_history": "supplier_bank_log", "claim_form": "expense_form",
         "expense_receipt": "voucher_receipt", "registry_extract": "company_register", "bank_change_history": "salary_bank_log"}


def _retype(fname):
    for a, b in TYPES.items():
        if fname.startswith(a + "-"):
            return b + fname[len(a):]
    return fname


def make_variant(dst, variant):
    """Copy the 21 responses: 'orig' as received, 'L' labels renamed, 'LT' labels and document types renamed."""
    os.makedirs(os.path.join(dst, "pbc"))
    os.makedirs(os.path.join(dst, "docs"))
    for tx in COLD_RUN:
        with open(os.path.join(PBC, "pbc", tx + ".json"), encoding="utf-8") as fh:
            resp = json.load(fh)
        for d in resp["documents"]:
            for src in glob.glob(os.path.join(PBC, "docs", d["document_id"] + "__*")):
                name = _retype(d["filename"]) if variant == "LT" else d["filename"]
                out = os.path.join(dst, "docs", d["document_id"] + "__" + name)
                if variant != "orig" and src.endswith((".html", ".csv", ".txt")):
                    with open(src, encoding="utf-8", errors="replace") as fh:
                        txt = fh.read()
                    for a, b in sorted(LABELS.items(), key=lambda kv: -len(kv[0])):
                        txt = txt.replace(a, b)
                    with open(out, "w", encoding="utf-8") as fh:
                        fh.write(txt)
                else:
                    shutil.copy(src, out)
            if variant == "LT":
                d["filename"] = _retype(d["filename"])
        with open(os.path.join(dst, "pbc", tx + ".json"), "w", encoding="utf-8") as fh:
            json.dump(resp, fh)


class Leads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.var = {}
        for v in ("orig", "L", "LT"):
            cls.var[v] = os.path.join(cls.tmp, v)
            make_variant(cls.var[v], v)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ranks(self, v):
        res = L.build_leads(RECORDS, self.var[v], ledger=LEDGER)
        self.assertTrue(res["leads"])
        return [i + 1 for i, r in enumerate(res["summary"]) if r["pid"] in CONFIRMED]

    def test_leads_keep_the_six_in_every_layout(self):
        orig, lab, lab_type = self.ranks("orig"), self.ranks("L"), self.ranks("LT")
        # measured: orig 1, 2, 3, 5, 6, 7; renamed labels and renamed labels + types 1, 2, 3, 4, 6, 11
        self.assertEqual(len(orig), 6)
        self.assertLessEqual(max(orig), 7)
        for r in (lab, lab_type):
            self.assertEqual(len(r), 6)
            self.assertLessEqual(max(r), 11)

    def test_core_depends_on_labels_and_types(self):
        drafted = {}
        for v in ("orig", "L", "LT"):
            out = os.path.join(self.tmp, "core_" + v)
            r = subprocess.run([sys.executable, "-m", "cortea_fraud_agent", "run", "--ledger", LEDGER, "--records", RECORDS,
                                "--pbc", self.var[v], "--out", out], cwd=os.path.dirname(SAMPLE),
                               capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            sub = os.path.join(out, "submissions")
            drafted[v] = len([f for f in os.listdir(sub) if f.endswith(".json")]) if os.path.isdir(sub) else 0
        self.assertEqual(drafted, {"orig": 6, "L": 1, "LT": 0})

    def test_cli_writes_leads_not_findings(self):
        out = os.path.join(self.tmp, "cli")
        atlas = os.path.join(self.tmp, "atlas.json")
        r = subprocess.run([sys.executable, "-m", "cortea_fraud_agent", "leads", "--records", RECORDS, "--pbc",
                            self.var["LT"], "--ledger", LEDGER, "--out", out, "--atlas-out", atlas],
                           cwd=os.path.dirname(SAMPLE), capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        with open(os.path.join(out, "leads.md"), encoding="utf-8") as fh:
            md = fh.read()
        self.assertIn("Leads for review (not findings)", md)
        with open(os.path.join(out, "leads.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["kind"], "leads for review")
        self.assertNotIn("findings", data)
        with open(atlas, encoding="utf-8") as fh:
            self.assertTrue(json.load(fh)["slots"])


if __name__ == "__main__":
    unittest.main()
