"""Document layouts with dot leaders ("Account holder .... : name"), as in the Cortea Final case: the core, the
review gate and the entity extractor must read the value, not ".... : name"."""
import os
import tempfile
import unittest

from ._util import write

from cortea_fraud_agent import audit as A  # noqa: E402  (after _util puts the package on sys.path)
from cortea_fraud_agent import entities as EN  # noqa: E402
from cortea_fraud_agent import review_gate as G  # noqa: E402

DOC = ("<html><body><h1>Bank details on file ACCT-606424153575</h1>"
       "<div>Account ........... : ACCT-606424153575</div><div>Account holder .... : Leslie P. Langley</div>"
       "<div>Holder address .... : 5187 Linden Lane; Brightwater</div><div>Bank .............. : Marlow National Bank</div>"
       "</body></html>")


class DotLeaders(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "doc-1__account_holder-ACCT-606424153575.html")
        write(self.path, DOC)

    def test_core(self):
        t = A._text(self.path)
        self.assertEqual(A._after(t, "Account holder"), "Leslie P. Langley")
        self.assertEqual(A._after(t, "Holder address"), "5187 Linden Lane; Brightwater")

    def test_review_gate(self):
        txt = G._strip_html(DOC)
        self.assertIn("Account holder Leslie P. Langley Holder address 5187 Linden Lane", txt)

    def test_entities(self):
        res = EN.extract_from_lines("doc-1", "account_holder", EN.parse_html_file(self.path), EN.CompanyRecords())
        self.assertIn("Leslie P. Langley", res["names"])


if __name__ == "__main__":
    unittest.main()
