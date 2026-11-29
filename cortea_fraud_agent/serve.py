"""Local server for the working-papers UI. Python 3.9, standard library only. Binds to 127.0.0.1 by default.

Serves the static files in ui/ and, read-only, only what the auditor points it to:
  /engagement/<name>.json, /sample/engagement.practice.json -> the engagement.json given with --engagement / --out
  /drafts/<name>.json         -> submission drafts (<submissions>/*.json) with the file name of every cited document
  /documents/<name>/<doc_id>  -> a received PBC document from <pbc>/docs/ (HTML sandboxed: no scripts, no requests)
  GET  /assist/status         -> is the optional assistant available (assistant command --status)
  POST /assist/<name>         -> run the optional assistant (command --json); every citation of its answer is checked
                                 again here against the ledger, the records and the PBC folder
Nothing else on disk is reachable. The page never sends anything outside; the assistant command (off by default,
CORTEA_ASSIST_CMD) is the only optional component that may call an external model, with the client's own key.

Optional runtime protection with Aikido Zen (open source, `pip install aikido_zen`; included in the Docker image):
switched on by `--aikido` or by the environment variable AIKIDO_BLOCK (true = block attacks, false = detect only).
Without an Aikido account key Zen runs only locally and reports nothing. Zen has no built-in integration for
http.server, so every request gets a Zen WSGI request context here; Zen then checks file, shell, SQL and outgoing
HTTP calls made while serving the request against that request's input.
"""
import base64
import functools
import glob
import hmac
import html as htmlmod
import http.server
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import time

PKG = os.path.dirname(os.path.abspath(__file__))
NAME = r"([a-z0-9_-]{1,40})"
R_ENG = re.compile(r"^/(engagement/%s|sample/engagement\.practice)\.json$" % NAME)
R_DRAFTS = re.compile(r"^/drafts/%s\.json$" % NAME)
R_DOC = re.compile(r"^/documents/%s/(doc-[0-9a-f]{8,40})$" % NAME)
R_ASSIST = re.compile(r"^/assist/%s$" % NAME)
ASSIST_KINDS = ("pbc_letter", "memo", "ask")
ASSIST_TIMEOUT = 90


def assist_cmd():
    """The optional assistant command: CORTEA_ASSIST_CMD, else the package module if it is installed."""
    raw = os.environ.get("CORTEA_ASSIST_CMD", "").strip()
    if raw:
        return shlex.split(raw)
    if os.path.isfile(os.path.join(PKG, "assistant.py")):
        return [sys.executable, "-m", "cortea_fraud_agent.assistant"]
    return None


_STATUS = {"at": 0.0, "value": None}
_STATUS_LOCK = threading.Lock()


def assist_status():
    with _STATUS_LOCK:
        if _STATUS["value"] is not None and time.time() - _STATUS["at"] < 30:
            return _STATUS["value"]
        cmd = assist_cmd()
        if not cmd:
            val = {"enabled": False, "reason": "assistant module not installed"}
        else:
            try:
                out = subprocess.run(cmd + ["--status"], capture_output=True, timeout=20, cwd=os.path.dirname(PKG))
                val = json.loads(out.stdout.decode("utf-8") or "{}")
                val = {"enabled": bool(val.get("enabled")), "model": str(val.get("model") or ""),
                       "reason": str(val.get("reason") or "")}
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                val = {"enabled": False, "reason": "status check failed: %s" % e.__class__.__name__}
        _STATUS.update(at=time.time(), value=val)
        return val


def _norm(t):
    return re.sub(r"\s+", " ", t).strip().lower()


def _doc_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        t = f.read()
    if path.endswith(".html"):
        t = re.sub(r"(?s)<(script|style).*?</\1>", " ", t)
        t = re.sub(r"<[^>]+>", " ", t)
        t = htmlmod.unescape(t)
    return _norm(t)


def ui_dir():
    for d in (os.environ.get("CORTEA_UI_DIR"), os.path.join(os.path.dirname(PKG), "ui"), os.path.join(PKG, "ui")):
        if d and os.path.isfile(os.path.join(d, "index.html")):
            return d
    raise SystemExit("UI files not found (set CORTEA_UI_DIR to the folder with index.html)")


class Sources(object):
    def __init__(self, engagement=None, pbc=None, submissions=None, ledger=None, records=None):
        ab = lambda p: os.path.abspath(p) if p else None  # noqa: E731
        self.engagement, self.pbc, self.submissions = ab(engagement), ab(pbc), ab(submissions)
        self.ledger, self.records = ab(ledger), ab(records)

    def check_citations(self, citations):
        """Deterministic second check of an assistant answer: each ref exists and its quote is in the source."""
        problems, entries = [], {}
        for c in citations:
            ref, quote = str(c.get("ref") or ""), _norm(str(c.get("quote") or ""))
            if len(quote) < 15:
                problems.append("%s: quote too short to verify (needs 15 characters or more)" % (ref or "(empty ref)"))
                continue
            if ref.startswith("ledger:"):
                entries.setdefault(ref[7:], []).append(quote)
            elif ref == "pbc:requests.jsonl":  # the PBC request log of the engagement
                path = os.path.join(self.pbc or "", "requests.jsonl")
                if not self.pbc or not os.path.isfile(path):
                    problems.append("%s: request log not in the PBC folder" % ref)
                elif quote not in _doc_text(path):
                    problems.append("%s: quote not found in the request log" % ref)
            elif ref.startswith("pbc:"):
                path, _ = self.find_doc(ref[4:])
                if not path:
                    problems.append("%s: document not in the PBC folder" % ref)
                elif quote not in _doc_text(path):
                    problems.append("%s: quote not found in the document" % ref)
            elif ref.startswith("records:"):
                rel = ref[8:].split("#", 1)[0]
                base = os.path.realpath(self.records) if self.records else ""
                path = os.path.realpath(os.path.join(base, rel))  # symlinks resolved before the containment check
                if not base or not path.startswith(base + os.sep) or not os.path.isfile(path):
                    problems.append("%s: records file not found" % ref)
                elif quote not in _doc_text(path):
                    problems.append("%s: quote not found in the records file" % ref)
            else:
                problems.append("%s: unknown source type" % (ref or "(empty ref)"))
        if entries:
            seen = {}
            if self.ledger and os.path.isfile(self.ledger):
                with open(self.ledger, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        k = line.split(",", 1)[0]
                        if k in entries:
                            seen[k] = seen.get(k, "") + " " + _norm(line)
            for k, quotes in entries.items():
                if k not in seen:
                    problems.append("ledger:%s: entry not in the ledger" % k)
                else:
                    problems += ["ledger:%s: quote not found on the entry" % k for q in quotes if q not in seen[k]]
        return problems

    def run_assist(self, name, req):
        cmd = assist_cmd()
        if not cmd or not assist_status().get("enabled"):
            return 409, {"error": "The assistant is not enabled."}
        kind = req.get("kind")
        if kind not in ASSIST_KINDS:
            return 400, {"error": "Unknown kind."}
        fid = req.get("finding_id")
        if fid is not None and not re.match(r"^F-\d{1,5}$", str(fid)):
            return 400, {"error": "Bad finding id."}
        question = req.get("question")
        if question is not None:
            question = str(question)[:500]
        payload = {"kind": kind, "dataset": name, "finding_id": fid, "question": question,
                   "engagement": self.engagement, "pbc_cache": self.pbc, "ledger": self.ledger, "records": self.records}
        try:
            out = subprocess.run(cmd + ["--json"], input=json.dumps(payload).encode("utf-8"), capture_output=True,
                                 timeout=ASSIST_TIMEOUT, cwd=os.path.dirname(PKG))
        except subprocess.TimeoutExpired:
            return 504, {"error": "The assistant did not answer within %d seconds." % ASSIST_TIMEOUT}
        except OSError as e:
            return 500, {"error": "The assistant could not start: %s" % e.__class__.__name__}
        try:
            ans = json.loads(out.stdout.decode("utf-8") or "{}")
        except ValueError:
            return 502, {"error": "The assistant returned no valid JSON."}
        if out.returncode != 0 or ans.get("error"):
            return 502, {"error": str(ans.get("error") or "The assistant failed (exit %d)." % out.returncode)}
        cites = [c for c in (ans.get("citations") or []) if isinstance(c, dict)]
        problems = self.check_citations(cites)
        return 200, {"kind": kind, "text": str(ans.get("text") or ""), "citations": cites,
                     "verified": bool(ans.get("verified")) and not problems and bool(cites),
                     "rejected": [str(x) for x in (ans.get("rejected") or [])] + problems,
                     "assistant_verified": bool(ans.get("verified")),
                     "server_check": {"ok": not problems, "problems": problems}, "model": str(ans.get("model") or "")}

    def find_doc(self, doc_id):
        """A received document by id: a regular file inside <pbc>/docs (symlinks and anything outside are refused)."""
        if not self.pbc or not doc_id or not re.match(r"^[A-Za-z0-9_.-]+$", doc_id):
            return None, None
        d = os.path.realpath(os.path.join(self.pbc, "docs"))
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.startswith(doc_id + "__"):
                    p = os.path.join(d, fn)
                    if os.path.islink(p) or not os.path.isfile(p) or not os.path.realpath(p).startswith(d + os.sep):
                        return None, None
                    return p, fn[len(doc_id) + 2:]
        return None, None

    def doc_index(self):
        idx = {}
        for p in glob.glob(os.path.join(self.pbc or "", "pbc", "*.json")) if self.pbc else []:
            try:
                with open(p, encoding="utf-8") as f:
                    ans = json.load(f)
            except (OSError, ValueError):
                continue
            for doc in ans.get("documents", []):
                idx[doc.get("document_id")] = {"filename": doc.get("filename"), "tx_id": os.path.basename(p)[:-5]}
        return idx

    def drafts(self, name):
        out, cited = [], set()
        files = sorted(glob.glob(os.path.join(self.submissions, "*.json"))) if self.submissions else []
        # one card per person: <pid>.json (the version sent or approved) wins over <pid>.draft.json
        by_pid = {}
        for p in files:
            pid = os.path.basename(p).split(".")[0]
            if pid not in by_pid or by_pid[pid].endswith(".draft.json"):
                by_pid[pid] = p
        files = [by_pid[k] for k in sorted(by_pid)]
        for p in files:
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError) as e:
                out.append({"_file": os.path.basename(p), "_error": str(e)})
                continue
            d["_file"] = os.path.basename(p)
            d["_pid"] = os.path.basename(p).split(".")[0]
            out.append(d)
            cited.update(d.get("document_ids") or [])
        idx, docs = self.doc_index(), {}
        for doc_id in sorted(cited):
            meta = dict(idx.get(doc_id) or {})
            path, fn = self.find_doc(doc_id)
            meta["available"] = bool(path)
            meta.setdefault("filename", fn)
            docs[doc_id] = meta
        return {"dataset": name, "drafts": out, "documents": docs}


ZEN = None  # aikido_zen module when runtime protection is on


def aikido_requested(flag=False):
    return bool(flag) or "AIKIDO_BLOCK" in os.environ


def enable_aikido():
    """Start Aikido Zen. Raises SystemExit when protection was asked for but Zen is not installed."""
    global ZEN
    try:
        import aikido_zen
    except ImportError:
        raise SystemExit("Runtime protection was requested (--aikido or AIKIDO_BLOCK), but aikido_zen is not installed. "
                         "Install it (pip install aikido_zen==1.2.38) or use the Docker image.")
    aikido_zen.protect()
    ZEN = aikido_zen
    return aikido_zen


def new_access_key():
    """Random access key for one run of the local server (printed in the URL; sent back as a same-site cookie)."""
    return base64.urlsafe_b64encode(os.urandom(18)).decode("ascii").rstrip("=")


class Handler(http.server.SimpleHTTPRequestHandler):
    src = Sources()
    access_key = None  # None: no key check (tests); serve() always sets one
    _set_cookie = False

    def key_ok(self):
        """Every request must carry the access key: in the URL once (?key=...), then in a same-site cookie."""
        if not self.access_key:
            return True
        q = self.path.partition("?")[2]
        for part in q.split("&"):
            k, _, v = part.partition("=")
            if k == "key" and hmac.compare_digest(v, self.access_key):
                self._set_cookie = True
                return True
        for c in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = c.strip().partition("=")
            if k == "cortea_key" and hmac.compare_digest(v, self.access_key):
                return True
        return False

    def deny(self):
        body = b"Open the address printed by `serve`: it carries the access key of this run.\n"
        self.send_response(401)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def zen_context(self):
        """Give Zen the current request (WSGI-style environ) and apply its IP / user-agent block lists."""
        from aikido_zen.context import Context
        import aikido_zen.sources.functions.request_handler as zen_req
        path, _, query = self.path.partition("?")
        environ = {"REQUEST_METHOD": self.command, "PATH_INFO": path, "QUERY_STRING": query,
                   "REMOTE_ADDR": self.client_address[0], "wsgi.url_scheme": "http",
                   "SERVER_NAME": self.server.server_address[0], "SERVER_PORT": str(self.server.server_address[1])}
        for k, v in self.headers.items():
            environ["HTTP_" + k.upper().replace("-", "_")] = v
        Context(req=environ, source="flask").set_as_current_context()
        zen_req.request_handler(stage="init")
        try:  # IP / user-agent block lists come from the Aikido cloud; without an account there are none
            return zen_req.pre_response()
        except Exception:
            return None

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except Exception as ex:  # an attack blocked by Zen inside a file or network call
            if ZEN is not None and type(ex).__module__.startswith("aikido_zen"):
                self.send_error(403, "Request blocked by runtime protection")
            else:
                raise

    def send_response(self, code, message=None):
        if ZEN is not None:
            try:
                import aikido_zen.sources.functions.request_handler as zen_req
                zen_req.request_handler(stage="post_response", status_code=code)
            except Exception:
                pass
        super().send_response(code, message)

    def send_body(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.key_ok():
            return self.deny()
        if ZEN is not None:
            blocked = self.zen_context()
            if blocked:
                return self.send_error(blocked[1], blocked[0])
        m = R_ASSIST.match(self.path.split("?", 1)[0])
        if not m:
            return self.send_error(404)
        # Only this page may call it: JSON body, own origin, custom header (blocks cross-site form posts).
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            return self.send_error(403, "Cross-origin request")
        if self.headers.get("X-Requested-With") != "cortea-ui" or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.send_error(400, "Bad request")
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 10000)
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return self.send_error(400, "Bad JSON")
        code, body = self.src.run_assist(m.group(1), req if isinstance(req, dict) else {})
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.key_ok():
            return self.deny()
        if ZEN is not None:
            blocked = self.zen_context()
            if blocked:
                return self.send_error(blocked[1], blocked[0])
        path = self.path.split("?", 1)[0]
        if path == "/assist/status":
            return self.send_body(json.dumps(assist_status()).encode("utf-8"), "application/json; charset=utf-8")
        if R_ENG.match(path):
            p = self.src.engagement
            if not p or not os.path.isfile(p):
                return self.send_error(404, "No engagement.json: run `python3 -m cortea_fraud_agent run ...` first")
            with open(p, "rb") as f:
                return self.send_body(f.read(), "application/json; charset=utf-8")
        m = R_DRAFTS.match(path)
        if m:
            body = json.dumps(self.src.drafts(m.group(1)), ensure_ascii=False).encode("utf-8")
            return self.send_body(body, "application/json; charset=utf-8")
        m = R_DOC.match(path)
        if m:
            p, fn = self.src.find_doc(m.group(2))
            if not p:
                return self.send_error(404, "Document not in the PBC folder")
            ctype = mimetypes.guess_type(fn)[0] or "application/octet-stream"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            if fn.endswith(".csv"):
                ctype = "text/plain; charset=utf-8"  # show in the browser instead of downloading
            extra = {"Content-Disposition": 'inline; filename="%s"' % fn.replace('"', "")}
            # client documents are data: no scripts and no requests from any of them (HTML, SVG, PDF ...)
            extra["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'"
            with open(p, "rb") as f:
                return self.send_body(f.read(), ctype, extra)
        return super().do_GET()

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        if self._set_cookie:
            self.send_header("Set-Cookie", "cortea_key=%s; Path=/; HttpOnly; SameSite=Strict" % self.access_key)
            self._set_cookie = False
        super().end_headers()


def make_server(engagement, host="127.0.0.1", port=8765, pbc=None, submissions=None, ledger=None, records=None,
                access_key=None):
    handler = type("EngagementHandler", (Handler,), {"src": Sources(engagement, pbc, submissions, ledger, records),
                                                     "access_key": access_key})
    return http.server.ThreadingHTTPServer((host, port), functools.partial(handler, directory=ui_dir()))


def serve(engagement, host="127.0.0.1", port=8765, pbc=None, submissions=None, aikido=False, ledger=None, records=None):
    if aikido_requested(aikido):
        enable_aikido()
        print("Runtime protection: Aikido Zen %s, %s" % (getattr(ZEN, "PKG_VERSION", ""),
              "blocking" if os.environ.get("AIKIDO_BLOCK", "").lower() in ("1", "true") else "detection only"))
    key = new_access_key()
    srv = make_server(engagement, host, port, pbc, submissions, ledger, records, access_key=key)
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print("Working papers: http://%s:%d/?key=%s  (engagement: %s)" % (shown, srv.server_address[1], key, engagement))
    print("The key is new for every run; requests without it get 401.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
