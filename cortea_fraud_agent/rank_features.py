"""Features of a PBC request candidate and a transparent ranking model for the next PBC request.

The core (audit.next_request) and model training compute features with the SAME function `features()`, so a model
trained on synthetic engagements and the product on Cortea data see the same inputs.

The model is a logistic regression stored as JSON (no numpy):
    {"version": "...", "bias": -1.2, "weights": {"scheme_2": 0.8, "src_cd": 1.1, ...}, "trained_on": "...", "eval": {...}}
Off by default: switch it on with `run --rank-model default` (the shipped cortea_fraud_agent/models/
next_request_model.json) or `--rank-model <path>`, or CORTEA_RANK_MODEL=default|<path>. Otherwise the core uses its
rules: on simulated engagements with the same PBC budget the rules found more cases than this model (METHODOLOGY.md
section 5). Python 3.9, standard library only.
"""
import json
import math
import os
import re

DEFAULT_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "next_request_model.json")

SOURCES = {"Accounts Payable": "ap", "Cash Disbursements": "cd", "General": "gj", "Payroll": "payroll",
           "Expense Claims": "exp", "Sales": "sales", "Accounts Receivable": "ar", "Cash Receipts": "cr",
           "Inventory": "inv"}
_BANK = re.compile(r"bank|account|iban|remit|wire", re.I)

FEATURE_NAMES = (["scheme_%d" % i for i in range(1, 13)]
                 + ["src_%s" % s for s in sorted(set(SOURCES.values()))] + ["src_other",
                 "outflow", "amount_rank", "date_pos", "is_last", "is_first", "self_approved",
                 "memo_bank", "preparer_suspect", "approver_suspect", "related", "log_cands", "log_amount"])


def features(f, eid, E, cands):
    """Features of candidate `eid` in finding `f`. `cands`: all candidates of this finding (no document yet)."""
    e = E[eid]
    x = {}
    sid = f.get("scheme_id")
    if isinstance(sid, int) and 1 <= sid <= 12:
        x["scheme_%d" % sid] = 1.0
    src = SOURCES.get(e.source)
    x["src_%s" % src if src else "src_other"] = 1.0
    try:
        out = e.cr("CASH")
    except Exception:
        out = 0.0
    x["outflow"] = 1.0 if out else 0.0
    by_amt = sorted(cands, key=lambda c: -E[c].amount)
    by_date = sorted(cands, key=lambda c: (E[c].date, c))
    n = len(cands)
    x["amount_rank"] = by_amt.index(eid) / max(1, n - 1)
    x["date_pos"] = by_date.index(eid) / max(1, n - 1)
    x["is_last"] = 1.0 if by_date[-1] == eid else 0.0
    x["is_first"] = 1.0 if by_date[0] == eid else 0.0
    x["self_approved"] = 1.0 if e.preparer and e.preparer == e.approver else 0.0
    x["memo_bank"] = 1.0 if _BANK.search(e.memo or "") else 0.0
    susp = set((f.get("suspects") or {}).keys()) | {p.get("pid") for p in f.get("people", []) if isinstance(p, dict)}
    x["preparer_suspect"] = 1.0 if e.preparer in susp else 0.0
    x["approver_suspect"] = 1.0 if e.approver in susp else 0.0
    x["related"] = 1.0 if eid in set(f.get("related_entries") or []) else 0.0
    x["log_cands"] = math.log1p(n)
    x["log_amount"] = math.log1p(max(0.0, e.amount)) / 15.0
    return x


_CACHE = {}


def load_model(path=None):
    env = os.environ.get("CORTEA_RANK_MODEL")
    path = path or (DEFAULT_MODEL if env == "default" else env)
    if not path:
        return None
    if path in _CACHE:
        return _CACHE[path]
    m = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                m = json.load(fh)
            if not isinstance(m.get("weights"), dict):
                m = None
        except (ValueError, OSError):
            m = None
    _CACHE[path] = m
    return m


def score(model, x):
    """p(the document names the beneficiary) and the 3 features with the largest contribution (shown to the auditor)."""
    w = model["weights"]
    contrib = [(k, w.get(k, 0.0) * v) for k, v in x.items() if w.get(k)]
    z = model.get("bias", 0.0) + sum(c for _, c in contrib)
    p = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
    top = sorted(contrib, key=lambda kv: -abs(kv[1]))[:3]
    return p, top


def rank(f, E, cands, model):
    """Candidates by decreasing p. Returns [(eid, p, top_features)]."""
    out = []
    for c in cands:
        p, top = score(model, features(f, c, E, cands))
        out.append((c, p, top))
    out.sort(key=lambda t: (-t[1], t[0]))
    return out
