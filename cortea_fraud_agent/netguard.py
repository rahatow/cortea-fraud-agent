"""Outgoing HTTP guard for the optional network modules (Cortea API client, ClickHouse store, Gemini reader).

Every URL comes from the auditor's own configuration (environment or command line), never from client documents. This
guard still refuses anything but http(s) URLs with a host, and API paths that could point to another host, so that a
mistaken or injected value cannot turn a request into file:// access or a call to an unexpected server.
"""
import urllib.parse


class UnsafeUrl(ValueError):
    pass


def http_url(url):
    """Return url when it is an http(s) URL with a host; raise UnsafeUrl otherwise."""
    p = urllib.parse.urlsplit(url or "")
    if p.scheme not in ("http", "https") or not p.netloc:
        raise UnsafeUrl("only http(s) URLs with a host are allowed: %r" % (url,))
    return url


def api_path(path):
    """Return path when it is a path on the configured server ('/api/...'); raise UnsafeUrl otherwise."""
    p = urllib.parse.urlsplit(path or "")
    if p.scheme or p.netloc or not (path or "").startswith("/") or (path or "").startswith("//") or ".." in (path or ""):
        raise UnsafeUrl("only paths on the configured API server are allowed: %r" % (path,))
    return path
