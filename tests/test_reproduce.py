"""reproduce_practice.sh gives our Practice result offline: 8 findings with a beneficiary and the same 6 drafts."""
import os
import subprocess
import sys
import tempfile
import unittest

PRODUCT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Reproduce(unittest.TestCase):
    def test_reproduce_practice(self):
        out = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("CORTEA_API_KEY", "CORTEA_API_URL")}
        env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
        r = subprocess.run(["sh", os.path.join(PRODUCT, "reproduce_practice.sh"), out], capture_output=True, text=True,
                           timeout=600, env=env)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("SUMMARY: 6/6 PASS", r.stdout)
        self.assertIn("REPRODUCED", r.stdout)
        self.assertEqual(sorted(os.listdir(os.path.join(out, "submissions"))), ["p-00019.json", "p-00105.json", "p-00293.json", "p-00326.json",
                                                                              "p-00339.json", "p-00343.json"])


if __name__ == "__main__":
    unittest.main()
