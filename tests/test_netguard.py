"""Outgoing HTTP guard: only http(s) URLs with a host, only paths on the configured API server."""
import unittest

from ._util import SAMPLE  # noqa: F401  (puts the package on sys.path)

from cortea_fraud_agent import netguard as N  # noqa: E402


class NetGuard(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(N.http_url("https://example.org/api"), "https://example.org/api")
        self.assertEqual(N.http_url("http://127.0.0.1:8123"), "http://127.0.0.1:8123")
        for bad in ("file:///etc/passwd", "ftp://x", "gopher://x", "localhost:8123", "", None):
            with self.assertRaises(N.UnsafeUrl):
                N.http_url(bad)

    def test_api_paths(self):
        self.assertEqual(N.api_path("/api/practice/documents/doc-1"), "/api/practice/documents/doc-1")
        for bad in ("http://evil.example/x", "//evil.example/x", "api/x", "/api/../../x", "file:///x"):
            with self.assertRaises(N.UnsafeUrl):
                N.api_path(bad)


if __name__ == "__main__":
    unittest.main()
