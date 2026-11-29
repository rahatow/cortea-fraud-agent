"""Protocol: the whole engagement workflow in one resumable command, with two human stops.

    python3 -m cortea_fraud_agent protocol --config engagement.json            # walk until the next stop
    python3 -m cortea_fraud_agent protocol status --config engagement.json
    python3 -m cortea_fraud_agent protocol approve-batch 1 --by "A. Auditor" --config engagement.json
    python3 -m cortea_fraud_agent protocol decline-batch 1 --by "A. Auditor" --config engagement.json
    python3 -m cortea_fraud_agent protocol approve-finding p-00105 --by "A. Auditor" --second-reviewer "B. Reviewer" --config ...
    python3 -m cortea_fraud_agent protocol reject-finding p-00105 --by "A. Auditor" --reason "..." --config ...
    python3 -m cortea_fraud_agent protocol submit --config engagement.json [--send]

Steps (state in <out>/state.json; every step can be re-run):
  1. screen            the rule-based core (`run`) on ledger, records and the PBC documents received so far
  2. look-alike checks free checks from the innocent look-alike catalogue: delegation valid on the date (demotes
                       only: a delegation covers the right to approve, not the money), disclosure filed before the
                       first transaction, policy allowance (per diem), reversal or void in the ledger
  3. evidence score    step-wise score E per case (x10 / x3 / x1 / /3 / /10 per observation), stop/buy rule
  4. purchase batch    at most `batch_size` entries, within `units_ceiling`, only cases with a distinguishing free clue
                       and no clearing record; optional AI judge can only hold entries back
     STOP 1            <out>/pending_approval/batch-N.json until a named approver runs approve-batch / decline-batch
  5. buy               the existing PBC client, one entry per request, ceiling re-checked before every request;
                       then back to 1 with the new documents
  6. drafts            the core's submission drafts that pass the review gate on substance
  7. AI roles          reader (leads only), defender (can block or flag), writer (text only; amounts checked;
                       severity sentence added by the software) -- skipped in ai.mode "none"
     STOP 2            <out>/findings/<pid>.json until a named approver runs approve-finding
  8. submit            only approved findings, through the review gate again; dry run unless --send

Exit codes: 0 done, 10 waiting for a person (or for the client's MCP agent), 2 error.
The Cortea token is never in the config: the config names an environment variable or a file that holds it.
Python 3.9, standard library only.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import time

from . import roles as R

WAIT = 10
W = {"++": 10.0, "+": 3.0, "0": 1.0, "-": 1.0 / 3.0, "--": 0.1}
DEFAULTS = {"dataset": "practice", "units_ceiling": 30, "batch_size": 8, "approvers": [], "out": "protocol-out",
            "cortea_token_env": "CORTEA_API_KEY", "cortea_token_file": None, "cortea_api_url": None,
            "clue_min_score": 0.6, "max_rounds": 6, "company": "", "engagement_id": "ENG-001",
            "ai": {"mode": "none", "provider": "gemini", "model": "gemini-4-hydrogen", "fallback_model": "gemini-4-argon"},
            "run": {"min_score": 0.6, "max_findings": 60, "per_scheme": 3, "floor": 0.15, "max_per_scheme": 12}}


class ProtocolError(RuntimeError):
    pass


# ------------------------------------------------------------------ config and state
def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    out = dict(DEFAULTS)
    out.update({k: v for k, v in cfg.items() if k not in ("ai", "run")})
    out["ai"] = dict(DEFAULTS["ai"], **(cfg.get("ai") or {}))
    out["run"] = dict(DEFAULTS["run"], **(cfg.get("run") or {}))
    for k in ("ledger", "records", "pbc_cache", "out", "cortea_token_file"):
        if out.get(k):
            out[k] = os.path.normpath(os.path.join(base, os.path.expanduser(out[k])))
    for k in ("ledger", "records", "pbc_cache"):
        if not out.get(k):
            raise ProtocolError("config: %r is required" % k)
    if "token" in cfg or "api_key" in cfg or "cortea_token" in cfg:
        raise ProtocolError("config: do not put the token in the config; name an env var (cortea_token_env) or a file")
    if out["ai"]["mode"] not in ("none", "api", "mcp"):
        raise ProtocolError("config: ai.mode must be none, api or mcp")
    if not out["approvers"]:
        raise ProtocolError("config: 'approvers' must name at least one auditor")
    out["units_ceiling"] = int(out["units_ceiling"])
    out["batch_size"] = max(1, int(out["batch_size"]))
    return out


def _p(cfg, *parts):
    return os.path.join(cfg["out"], *parts)


def load_state(cfg):
    p = _p(cfg, "state.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"stage": "screen", "round": 0, "batches": [], "purchases_closed": False, "findings": {}}


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def journal(cfg, action, **kw):
    rec = {"ts": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "action": action}
    rec.update(kw)
    os.makedirs(cfg["out"], exist_ok=True)
    with open(_p(cfg, "journal.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def say(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


# ------------------------------------------------------------------ units
def units_spent(pbc):
    """Units charged so far, from the PBC client's own log (<pbc>/requests.jsonl, answered requests only)."""
    p = os.path.join(pbc, "requests.jsonl")
    n = 0
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("http") == 200:
                    n += int(r.get("units") or 1)
    return n


def cached(pbc, tx):
    return os.path.exists(os.path.join(pbc, "pbc", "%s.json" % tx))


# ------------------------------------------------------------------ 1. screen
def screen(cfg, state):
    from . import audit
    state["round"] = int(state.get("round", 0)) + 1
    out = _p(cfg, "screen-%d" % state["round"])
    os.makedirs(cfg["pbc_cache"], exist_ok=True)
    a = argparse.Namespace(ledger=cfg["ledger"], records=cfg["records"], out=out, pbc=cfg["pbc_cache"],
                           materiality=None, company=cfg.get("company", ""), rank_model=None, store=None,
                           accuracy_report=None, request_reasons=None, engagement_id=cfg.get("engagement_id", "ENG-001"),
                           **cfg["run"])
    audit.run(a)
    state["screen_dir"] = out
    journal(cfg, "screen", round=state["round"], out=out)
    return read_json(os.path.join(out, "engagement.json"))


# ------------------------------------------------------------------ 2. free look-alike checks
_REV = re.compile(r"Reversal of (GJ-\d{4}-\d+)", re.I)
_VOID = re.compile(r"Void duplicate entry.*?\b(INV-\d+)", re.I)


class Free(object):
    """Free data for the look-alike checks: ledger entries and company records."""

    def __init__(self, cfg):
        from .ledger_lib import load_ledger, Company
        self.E = load_ledger(cfg["ledger"])
        self.C = Company(cfg["records"])
        self.reversed_entries, self.voided_docs = set(), set()
        for e in self.E.values():
            m = _REV.search(e.memo or "")
            if m:
                self.reversed_entries.add(m.group(1))
            m = _VOID.search(e.memo or "")
            if m:
                self.voided_docs.add(m.group(1))


def lookalike_checks(f, free):
    """Observations for one case from the free checks. Each: {who, w, src, obs, h0, check}."""
    from .ledger_lib import parse_date
    E, C = free.E, free.C
    ents = [E[x] for x in f.get("entries", []) if x in E]
    pids = []
    if f.get("beneficiary"):
        pids.append(f["beneficiary"]["pid"])
    pids += [p["pid"] for p in f.get("people", []) if p.get("role_in_case") != "executor" and p.get("pid") and p["pid"] not in pids]
    obs = []
    first = min((e.date for e in ents if e.date), default=None)
    for pid in pids:
        who = "%s (%s)" % (C.name(pid) or pid, pid)
        # A. delegation valid on the date of a self-approved entry: demote only
        own = [e for e in ents if e.aid == pid]
        dl = [e for e in own if e.date and C.delegated(pid, e.date)]
        if own and len(dl) == len(own):
            fp, sc = C.delegated(pid, dl[0].date)
            obs.append({"who": who, "w": "-", "src": "records:delegations", "check": "A delegation",
                        "obs": "delegation from %s (%s) valid on the dates of %d approved entries" % (fp, sc, len(dl)),
                        "h0": "delegation covers the approval (not the money)"})
        # H. disclosure filed before the first transaction
        for d in C.disclosed.get(pid, []):
            try:
                filed = parse_date(d.get("Filed on", ""))
            except Exception:
                filed = None
            sup = (d.get("Supplier") or "").strip()
            related = sup and (sup in f.get("title", "") or any(sup in (e.memo or "") for e in ents))
            if related and filed and first and filed <= first:
                obs.append({"who": who, "w": "--", "src": "records:disclosures", "check": "H disclosure",
                            "obs": "interest in %s disclosed on %s, before the first entry %s" % (sup, filed, first),
                            "h0": "disclosed interest"})
            elif related and filed:
                obs.append({"who": who, "w": "+", "src": "records:disclosures", "check": "H disclosure",
                            "obs": "interest in %s disclosed only on %s, after the first entry %s" % (sup, filed, first),
                            "h0": "late disclosure"})
        # C. policy allowance (per diem without receipt)
        if f.get("scheme_id") == 3 and own is not None:
            pd = [e for e in ents if re.search(r"per diem|daily allowance", e.memo or "", re.I)]
            if ents and len(pd) == len(ents):
                obs.append({"who": who, "w": "-", "src": "records:policy", "check": "C policy",
                            "obs": "all %d claims are per-diem lines the expense policy allows without receipt" % len(pd),
                            "h0": "policy allowance"})
    # M. reversal or void in the ledger (whole case)
    rev = [e.id for e in ents if e.id in free.reversed_entries or (e.doc and e.doc in free.voided_docs)]
    if ents and rev:
        w = "--" if len(rev) == len(ents) else "-"
        for pid in pids or ["?"]:
            obs.append({"who": "%s (%s)" % (C.name(pid) or pid, pid), "w": w, "src": "ledger", "check": "M reversal",
                        "obs": "%d of %d entries reversed or voided later in the ledger" % (len(rev), len(ents)),
                        "h0": "error corrected"})
    return obs


def base_observations(f, clue_min):
    """Observations the core already made: a ledger clue (score) and a document tying the money to a person."""
    obs = []
    b = f.get("beneficiary")
    who = "%s (%s)" % (b["name"], b["pid"]) if b else None
    if not who:
        sus = [p for p in f.get("people", []) if p.get("role_in_case") != "executor" and p.get("pid")]
        who = "%s (%s)" % (sus[0].get("name") or sus[0]["pid"], sus[0]["pid"]) if sus else "case %s" % f["id"]
    if (f.get("score") or 0) >= clue_min:
        obs.append({"who": who, "w": "+", "src": "ledger", "check": "core", "obs": "detector score %.2f: %s"
                    % (f["score"], f.get("title", "")[:90]), "h0": ""})
    if b and any(ev.get("kind") == "pbc" for ev in f.get("evidence", [])):
        obs.append({"who": who, "w": "++", "src": "pbc", "check": "core", "obs": "; ".join(b.get("why", []))[:200], "h0": ""})
    return obs


def action(e, strong_doc, strong_against):
    if strong_against and e <= 1:
        return "drop: a record makes the action legitimate"
    if e <= 1:
        return "drop: the simple explanation is as good"
    if e >= 30 and strong_doc:
        return "stop buying: to review gate and defender"
    if e >= 30:
        return "needs a document with decisive evidence (ledger only so far)"
    if e > 3:
        return "one more distinguishing document"
    return "queue"


def tally(obs):
    e, strong_doc, strong_against = 1.0, False, False
    for o in obs:
        e *= W[o["w"]]
        if o["w"] == "++" and o["src"] not in ("ledger",) and not o["src"].startswith("records"):
            strong_doc = True
        if o["w"] == "--":
            strong_against = True
    return {"E": round(e, 3), "strong_doc": strong_doc, "strong_against": strong_against,
            "action": action(e, strong_doc, strong_against)}


def assess(cfg, eng, free):
    cases = []
    for f in eng["findings"]:
        obs = base_observations(f, cfg["clue_min_score"]) + lookalike_checks(f, free)
        t = tally(obs)
        nr = f.get("next_request") or {}
        cases.append({"id": f["id"], "scheme_id": f.get("scheme_id"), "title": f.get("title", ""),
                      "score": f.get("score"), "observations": obs, "E": t["E"], "action": t["action"],
                      "strong_doc": t["strong_doc"], "strong_against": t["strong_against"],
                      "next_request": nr.get("tx_id"), "why": nr.get("why", "")})
    cases.sort(key=lambda c: (-c["E"], -(c["score"] or 0), c["id"]))
    save_json(_p(cfg, "evidence.json"), cases)
    return cases


# ------------------------------------------------------------------ 3-4. purchase batch
def remaining_units(cfg):
    return cfg["units_ceiling"] - units_spent(cfg["pbc_cache"])


def propose_batch(cfg, state, cases):
    left = remaining_units(cfg)
    if left <= 0:
        return None
    tried = {t for b in state["batches"] for t in b["entry_ids"] + b.get("held", [])}
    picks, seen = [], set()
    for c in cases:
        tx = c["next_request"]
        if not tx or tx in seen or tx in tried or cached(cfg["pbc_cache"], tx):
            continue
        if c["strong_against"] or c["action"].startswith(("drop", "stop buying")):
            continue  # a free record clears it, or there is already enough
        if not any(o["w"] in ("+", "++") for o in c["observations"]):
            continue  # no distinguishing free clue: do not buy blind
        seen.add(tx)
        picks.append({"entry_id": tx, "case": c["id"], "E": c["E"], "reason": "%s: %s" % (c["id"], c["why"] or c["title"])})
        if len(picks) >= min(cfg["batch_size"], left):
            break
    for tx in state.get("reader_requests", []):  # AI reader leads come after the rule-based picks
        if len(picks) >= min(cfg["batch_size"], left):
            break
        if tx in seen or tx in tried or cached(cfg["pbc_cache"], tx):
            continue
        seen.add(tx)
        picks.append({"entry_id": tx, "case": "reader lead", "E": None,
                      "reason": "AI reader lead from a received packet (a lead, not a finding)"})
    if not picks:
        return None
    n = len(state["batches"]) + 1
    batch = {"batch": n, "status": "proposed", "entry_ids": [p["entry_id"] for p in picks], "items": picks,
             "units_ceiling": cfg["units_ceiling"], "units_spent_before": units_spent(cfg["pbc_cache"]),
             "proposed_at": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "held": [], "judge": None}
    return batch


def batch_path(cfg, n):
    return _p(cfg, "pending_approval", "batch-%d.json" % n)


def ids_digest(ids):
    return hashlib.sha256(json.dumps(list(ids)).encode("utf-8")).hexdigest()


def token_into_env(cfg):
    """Put the Cortea token into this process's environment for the PBC client. Never printed or stored."""
    if cfg.get("cortea_api_url"):
        os.environ["CORTEA_API_URL"] = cfg["cortea_api_url"]
    tok = ""
    if cfg.get("cortea_token_file"):
        with open(cfg["cortea_token_file"], encoding="utf-8") as f:
            tok = f.read().strip()
    else:
        tok = os.environ.get(cfg.get("cortea_token_env") or "CORTEA_API_KEY", "").strip()
    if not tok:
        raise ProtocolError("no Cortea token: set the environment variable %s or cortea_token_file in the config"
                            % (cfg.get("cortea_token_env") or "CORTEA_API_KEY"))
    os.environ["CORTEA_API_KEY"] = tok


def buy(cfg, batch):
    from . import cortea_api as A
    b = read_json(batch_path(cfg, batch["batch"]))
    if b.get("status") != "approved" or b.get("approved_digest") != ids_digest(b["entry_ids"]):
        raise ProtocolError("batch %d changed after approval or is not approved; nothing bought" % batch["batch"])
    token_into_env(cfg)
    got = []
    for it in b["items"]:
        tx = it["entry_id"]
        if cached(cfg["pbc_cache"], tx):
            got.append({"entry_id": tx, "how": "cache"})
            continue
        if units_spent(cfg["pbc_cache"]) + 1 > cfg["units_ceiling"]:
            got.append({"entry_id": tx, "how": "not requested: units ceiling reached"})
            continue
        try:
            data, how = A.request_pbc(cfg["dataset"], tx, "protocol batch %d (approved by %s): %s"
                                      % (b["batch"], b["approved_by"], it["reason"]), cfg["pbc_cache"], spend=True)
        except A.ApiError as ex:
            raise ProtocolError(str(ex))
        got.append({"entry_id": tx, "how": how, "documents": len((data or {}).get("documents", []))})
        if how in ("error %d" % c for c in A.STOP_CODES):
            break
    b["status"], b["bought"] = "bought", got
    b["units_spent_after"] = units_spent(cfg["pbc_cache"])
    save_json(batch_path(cfg, b["batch"]), b)
    journal(cfg, "pbc_batch_bought", batch=b["batch"], result=got, units_spent=b["units_spent_after"],
            ceiling=cfg["units_ceiling"])
    return b


# ------------------------------------------------------------------ AI backends
class NoAI(object):
    mode = "none"


class ApiAI(object):
    """The client's own model over its API. Provider "gemini" (key in GEMINI_API_KEY) or "module:Class" with
    run_role(role, prompt, task) -> dict|str."""
    mode = "api"

    def __init__(self, ai):
        self.ai = ai
        self.impl = None
        spec = ai.get("provider") or "gemini"
        if spec != "gemini":
            import importlib
            mod, _, cls = spec.partition(":")
            self.impl = getattr(importlib.import_module(mod), cls or "Backend")()

    def run(self, role, task):
        prompt = "%s\n\nJSON schema of your answer:\n%s\n\nMATERIAL (JSON):\n%s" % (
            R.BRIEFS[role], json.dumps(R.SCHEMAS[role]), json.dumps(task["material"], ensure_ascii=False)[:120000])
        if self.impl is not None:
            return self.impl.run_role(role, prompt, task)
        last = None
        for model in [self.ai.get("model"), self.ai.get("fallback_model")]:
            if not model:
                continue
            try:
                return gemini_text(prompt, model, R.SCHEMAS[role])
            except Exception as ex:  # fallback model on any provider error
                last = ex
        raise RuntimeError("model call failed: %s" % last)


def gemini_text(prompt, model, schema, timeout=180):
    import urllib.request
    import urllib.error
    from . import ai_gemini as G
    from .netguard import http_url
    key = G.resolve_api_key()
    url = http_url(os.environ.get("GEMINI_API_URL") or G.DEFAULT_API_URL)
    body = {"model": model, "store": False, "input": [{"type": "text", "text": prompt}],
            "response_format": {"type": "text", "mime_type": "application/json"}}
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP %s" % e.code)
    return G.extract_text_from_response(data)


class McpAI(object):
    """The client's own agent does the thinking over MCP (`mcp --protocol <out>`); the protocol waits for results."""
    mode = "mcp"


def backend(cfg):
    m = cfg["ai"]["mode"]
    return ApiAI(cfg["ai"]) if m == "api" else McpAI() if m == "mcp" else NoAI()


def task_path(cfg, role, case):
    return _p(cfg, "ai", "tasks", "%s__%s.json" % (role, case))


def result_path(cfg, role, case):
    return _p(cfg, "ai", "results", "%s__%s.json" % (role, case))


def ledger_lines(free, ids, limit=40):
    out = []
    for x in ids[:limit]:
        e = free.E.get(x)
        if e:
            out.append({"entry": x, "date": str(e.date), "source": e.source, "document": e.doc, "memo": e.memo,
                        "preparer": e.preparer, "approver": e.approver, "preparer_id": e.pid, "approver_id": e.aid,
                        "lines": [[l[0], l[1], l[2]] for l in e.lines]})
    return out


def records_about(free, pids):
    C = free.C
    out = {"staff": [C.by_pid[p] for p in pids if p in C.by_pid],
           "delegations": [d for d in C.delegations if any(p in json.dumps(d) for p in pids)],
           "disclosures": [d for d in C.disclosures if any(p in json.dumps(d) for p in pids)]}
    return out


def doc_material(ctx, dids, limit_each=5000, max_docs=14):
    out, seen = [], set()
    for d in dids:
        if d in ctx.docs() and d not in seen and len(out) < max_docs:
            seen.add(d)
            out.append({"document_id": d, "file": os.path.basename(ctx.docs()[d]), "text": ctx.doc_plain(d, limit_each)})
    return out


def make_task(cfg, role, case, material, extra=None):
    t = {"role": role, "case_id": case, "brief": R.BRIEFS[role], "schema": R.SCHEMAS[role], "material": material}
    t.update(extra or {})
    save_json(task_path(cfg, role, case), t)
    return t


def run_role(cfg, ai, ctx, role, case, material, extra=None):
    """Return (accepted result or None, status). api: call now; mcp: task file and wait; none: skipped."""
    if ai.mode == "none":
        return None, "skipped (ai.mode none)"
    rp = result_path(cfg, role, case)
    if os.path.exists(rp):
        return read_json(rp)["result"], "accepted"
    task = make_task(cfg, role, case, material, extra)
    if ai.mode == "mcp":
        return None, "waiting"
    try:
        res = R.parse_result(ai.run(role, task))
    except Exception as ex:
        journal(cfg, "ai_error", role=role, case=case, error=str(ex)[:300])
        return None, "error: %s" % str(ex)[:200]
    errs = R.validate(role, res, ctx, task)
    if errs:
        journal(cfg, "ai_rejected", role=role, case=case, errors=errs[:10])
        save_json(_p(cfg, "ai", "rejected", "%s__%s.json" % (role, case)), {"result": res, "errors": errs})
        return None, "rejected: %s" % "; ".join(errs[:3])
    accept_result(cfg, role, case, res, source="api")
    return res, "accepted"


def accept_result(cfg, role, case, res, source):
    save_json(result_path(cfg, role, case), {"role": role, "case_id": case, "result": res, "source": source,
                                             "at": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")})
    journal(cfg, "ai_accepted", role=role, case=case, source=source)


def submit_role_result(cfg, role, case, result):
    """Entry point for the MCP write tool: validate and store. Returns {status, errors}."""
    tp = task_path(cfg, role, case)
    if not os.path.exists(tp):
        return {"status": "rejected", "errors": ["TASK: no open task %s for case %s" % (role, case)]}
    task = read_json(tp)
    try:
        res = R.parse_result(result)
    except ValueError as ex:
        return {"status": "rejected", "errors": ["SCHEMA: %s" % ex]}
    ctx = R.Context(cfg["ledger"], cfg["records"], cfg["pbc_cache"])
    errs = R.validate(role, res, ctx, task)
    if errs:
        journal(cfg, "ai_rejected", role=role, case=case, errors=errs[:10], source="mcp")
        return {"status": "rejected", "errors": errs}
    accept_result(cfg, role, case, res, source="mcp")
    return {"status": "accepted", "errors": [],
            "note": "Accepted as a draft. The auditor decides; run `protocol` again to continue."}


def open_tasks(cfg):
    d = _p(cfg, "ai", "tasks")
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            role, case = fn[:-5].split("__", 1)
            out.append({"role": role, "case_id": case, "done": os.path.exists(result_path(cfg, role, case))})
    return out


# ------------------------------------------------------------------ 6-7. drafts and AI roles
def pre_gate(cfg, payload, pre):
    from . import review_gate as G
    res = G.evaluate_finding(payload, cfg["ledger"], cfg["records"], cfg["pbc_cache"], preloaded=pre)
    errs = [e for e in res["errors"] if not e.startswith("APPROVAL") and not e.startswith("SECOND_REVIEWER")]
    return errs, res


def severity_sentence(payload, eng, free):
    f = next((x for x in eng["findings"] if x["id"] == payload.get("_case_id")), None)
    pm = (((eng.get("engagement") or {}).get("materiality") or {}).get("performance"))
    out = 0.0
    for x in payload.get("transaction_ids", []):
        e = free.E.get(x)
        if e:
            out += e.dr("WAGES") if e.source == "Payroll" else e.cr("CASH")
    if not out:
        return ""
    s = "Severity: payments out of the company on the cited entries total {:,.2f}".format(out)
    if pm:
        s += ", {:.1f}% of performance materiality ({:,.2f})".format(100.0 * out / pm, pm)
    if f and (f.get("severity") or {}).get("level"):
        s += "; level %s" % f["severity"]["level"]
    return s + "."


def build_drafts(cfg, state, eng, free, ai):
    from . import review_gate as G
    ctx = R.Context(cfg["ledger"], cfg["records"], cfg["pbc_cache"])
    pre = G.preload(cfg["ledger"], cfg["records"])
    sub_dir = os.path.join(state["screen_dir"], "submissions")
    fdir = _p(cfg, "findings")
    os.makedirs(fdir, exist_ok=True)
    waiting = 0
    for fn in sorted(os.listdir(sub_dir)) if os.path.isdir(sub_dir) else []:
        if not fn.endswith(".json"):
            continue
        pid = fn[:-5]
        dst = os.path.join(fdir, fn)
        st = state["findings"].get(pid) or {}
        if st.get("status") in ("approved", "rejected", "submitted"):
            continue
        d = read_json(os.path.join(sub_dir, fn))
        if not str(d.get("_guard", "")).startswith("READY"):
            state["findings"][pid] = {"status": "not_ready", "guard": d.get("_guard")}
            continue
        errs, _ = pre_gate(cfg, d, pre)
        if errs:
            state["findings"][pid] = {"status": "gate_fail", "errors": errs[:5]}
            continue
        case = pid
        pids = [pid]
        material = {"draft": {k: v for k, v in d.items() if not k.startswith("_") or k in ("_pbc_ids", "_benefit_link")},
                    "ledger": ledger_lines(free, d["transaction_ids"]), "records": records_about(free, pids),
                    "documents": doc_material(ctx, d["document_ids"] + [x for t in d.get("_pbc_ids", [])
                                                                       for x in _packet_docs(cfg, t)])}
        st = {"status": "pending_approval", "ai": {}}
        # reader: leads only, recorded next to the finding
        rres, rs = run_role(cfg, ai, ctx, "reader", case, material)
        st["ai"]["reader"] = rs
        if rres:
            st["reader_leads"] = rres.get("people", [])
        # defender: can block or flag
        dres, ds = run_role(cfg, ai, ctx, "defender", case, material)
        st["ai"]["defender"] = ds
        if dres:
            st["defender"] = dres
            if dres["verdict"] == "objection":
                st["status"] = "blocked_by_defender"
            elif dres["verdict"] == "doubt":
                st["flag"] = "defender has doubt: decide in review"
        # writer: replaces only the reasoning text and narrows the documents
        amounts = sorted({"%.2f" % v for l in material["ledger"] for ln in l["lines"] for v in (ln[1], ln[2]) if v} |
                         {"%.2f" % sum(x[1] for x in l["lines"]) for l in material["ledger"]} |
                         {m.replace(",", "") for m in re.findall(r"\d[\d,]*\.\d{2}\b", d.get("reasoning", ""))})
        wres, ws = run_role(cfg, ai, ctx, "writer", case, material, {"document_ids": d["document_ids"], "amounts": amounts})
        st["ai"]["writer"] = ws
        sev = severity_sentence(d, eng, free)
        if wres:
            core = dict(d)
            d["_core_reasoning"] = d["reasoning"]
            d["reasoning"] = wres["reasoning"].strip()
            d["document_ids"] = [x for x in d["document_ids"] if x in set(wres["document_ids"])]
            d["_writer"] = cfg["ai"].get("provider") if ai.mode == "api" else "mcp client agent"
            if sev and sev not in d["reasoning"]:
                d["reasoning"] = (d["reasoning"].rstrip() + " " + sev)[:4000]
            if pre_gate(cfg, d, pre)[0]:  # the shorter text or document list no longer passes: keep the core's
                d = core
                st["ai"]["writer"] = "reverted: the rewritten finding did not pass the review gate"
        if sev and sev not in d["reasoning"]:
            d["reasoning"] = (d["reasoning"].rstrip() + " " + sev)[:4000]
        if any(s == "waiting" for s in st["ai"].values()):
            waiting += 1
            st["status"] = "waiting_ai"
        errs, _ = pre_gate(cfg, d, pre)
        if errs and st["status"] == "pending_approval":
            st["status"], st["errors"] = "gate_fail", errs[:5]
        d["_protocol_status"] = st["status"]
        save_json(dst, d)
        st["file"] = dst
        state["findings"][pid] = st
    return waiting


def _packet_docs(cfg, tx):
    p = os.path.join(cfg["pbc_cache"], "pbc", "%s.json" % tx)
    if not os.path.exists(p):
        return []
    return [d["document_id"] for d in read_json(p).get("documents", [])]


def apply_judge(cfg, ai, b, free):
    """Run (api) or pick up (mcp) the judge on a proposed batch. The judge can only hold proposed entries back."""
    ctx = R.Context(cfg["ledger"], cfg["records"], cfg["pbc_cache"])
    ids = b["entry_ids"] + b.get("held", [])
    mat = {"proposed": b["items"], "ledger": ledger_lines(free, ids),
           "units_spent": units_spent(cfg["pbc_cache"]), "units_ceiling": cfg["units_ceiling"]}
    jres, js = run_role(cfg, ai, ctx, "judge", "batch-%d" % b["batch"], mat, {"entry_ids": ids})
    b["judge"] = js
    if jres:
        hold = {it["entry_id"] for it in jres["items"] if it["verdict"] == "hold"}
        b["judge_items"] = jres["items"]
        b["held"] = [x for x in ids if x in hold]
        b["items"] = [it for it in b["items"] if it["entry_id"] not in hold]
        b["entry_ids"] = [x for x in b["entry_ids"] if x not in hold]
    if not b["entry_ids"]:
        b["status"] = "held_by_judge"


def read_packets(cfg, state, ai, free, b):
    """AI reader on the packets just bought: leads only (never a finding). Its suggested entries can go into the
    next proposed batch, which still needs a person's approval."""
    ctx = R.Context(cfg["ledger"], cfg["records"], cfg["pbc_cache"])
    got = [g["entry_id"] for g in b.get("bought", []) if cached(cfg["pbc_cache"], g["entry_id"])]
    if not got or ai.mode == "none":
        return
    dids = [d for t in got for d in _packet_docs(cfg, t)]
    mat = {"entries": got, "ledger": ledger_lines(free, got), "documents": doc_material(ctx, dids, 4000, 30)}
    collect_reader(cfg, state, ai, ctx, "packets-%d" % b["batch"], mat)


def collect_reader(cfg, state, ai, ctx, case, mat=None):
    if mat is None:
        if not os.path.exists(task_path(cfg, "reader", case)):
            return
        mat = read_json(task_path(cfg, "reader", case))["material"]
    res, rs = run_role(cfg, ai, ctx, "reader", case, mat)
    state.setdefault("packet_reads", {})[case] = rs
    if res and not state.get("leads_from_%s" % case):
        state["leads_from_%s" % case] = True
        for p in res.get("people", []):
            state.setdefault("leads", []).append(dict(p, source=case))
        for x in res.get("next_requests", []) or []:
            if x not in state.setdefault("reader_requests", []):
                state["reader_requests"].append(x)


# ------------------------------------------------------------------ the walk
def walk(cfg):
    state = load_state(cfg)
    ai = backend(cfg)
    free = None
    eng = None
    while True:
        stage = state["stage"]
        if stage == "screen":
            eng = screen(cfg, state)
            free = free or Free(cfg)
            cases = assess(cfg, eng, free)
            state["stage"] = "purchase"
            state["cases"] = len(cases)
            save_json(_p(cfg, "state.json"), state)
        elif stage == "purchase":
            if ai.mode == "mcp":  # packet readings the client's agent handed in since the last run
                ctx = R.Context(cfg["ledger"], cfg["records"], cfg["pbc_cache"])
                for bb in state["batches"]:
                    if bb["status"] == "bought":
                        collect_reader(cfg, state, ai, ctx, "packets-%d" % bb["batch"])
            last = state["batches"][-1] if state["batches"] else None
            if last and last["status"] == "proposed":
                b = read_json(batch_path(cfg, last["batch"]))
                if b["status"] == "proposed" and b.get("judge") == "waiting":
                    free = free or Free(cfg)
                    apply_judge(cfg, ai, b, free)  # the client's MCP agent may have answered since
                    save_json(batch_path(cfg, b["batch"]), b)
                    last.update(entry_ids=b["entry_ids"], held=b["held"])
                if b["status"] == "approved":
                    b = buy(cfg, b)
                    last.update(status="bought", units_spent_after=b["units_spent_after"])
                    free = free or Free(cfg)
                    read_packets(cfg, state, ai, free, b)
                    state["stage"] = "screen" if state["round"] < cfg["max_rounds"] else "drafts"
                    save_json(_p(cfg, "state.json"), state)
                    continue
                if b["status"] == "declined":
                    last["status"] = "declined"
                    state["purchases_closed"] = True
                    save_json(_p(cfg, "state.json"), state)
                    continue
                say("STOP 1: PBC batch %d waits for approval (%d entries, %d units spent of %d): %s"
                    % (b["batch"], len(b["entry_ids"]), units_spent(cfg["pbc_cache"]), cfg["units_ceiling"],
                       batch_path(cfg, b["batch"])))
                say("  approve: python3 -m cortea_fraud_agent protocol approve-batch %d --by NAME --config CONFIG" % b["batch"])
                say("  decline: python3 -m cortea_fraud_agent protocol decline-batch %d --by NAME --config CONFIG" % b["batch"])
                return WAIT
            if state.get("purchases_closed"):
                state["stage"] = "drafts"
                continue
            free = free or Free(cfg)
            cases = read_json(_p(cfg, "evidence.json"))
            b = propose_batch(cfg, state, cases)
            if not b:
                journal(cfg, "no_purchase", units_spent=units_spent(cfg["pbc_cache"]), ceiling=cfg["units_ceiling"])
                state["stage"] = "drafts"
                save_json(_p(cfg, "state.json"), state)
                continue
            apply_judge(cfg, ai, b, free)  # optional judge: can only hold entries back
            save_json(batch_path(cfg, b["batch"]), b)
            state["batches"].append({"batch": b["batch"], "status": b["status"], "entry_ids": b["entry_ids"], "held": b["held"]})
            journal(cfg, "pbc_batch_proposed", batch=b["batch"], entry_ids=b["entry_ids"], held=b["held"], judge=b["judge"])
            save_json(_p(cfg, "state.json"), state)
        elif stage == "drafts":
            if eng is None:
                eng = read_json(os.path.join(state["screen_dir"], "engagement.json"))
            free = free or Free(cfg)
            waiting = build_drafts(cfg, state, eng, free, ai)
            save_json(_p(cfg, "state.json"), state)
            if waiting:
                say("waiting for the client's MCP agent: %d finding(s) have open AI tasks; start "
                    "`python3 -m cortea_fraud_agent mcp --protocol-config CONFIG` in the MCP client, then run protocol again"
                    % waiting)
                return WAIT
            state["stage"] = "approval"
            save_json(_p(cfg, "state.json"), state)
        elif stage == "approval":
            return report_findings(cfg, state)
        else:
            raise ProtocolError("unknown stage %r" % stage)


def report_findings(cfg, state):
    pend = [p for p, s in state["findings"].items() if s.get("status") == "pending_approval"]
    appr = [p for p, s in state["findings"].items() if s.get("status") == "approved"]
    for p, s in sorted(state["findings"].items()):
        say("  %s: %s%s" % (p, s.get("status"), (" (%s)" % s["flag"]) if s.get("flag") else ""))
    if pend:
        say("STOP 2: %d finding(s) wait for a named auditor: python3 -m cortea_fraud_agent protocol approve-finding PID "
            "--by NAME --second-reviewer NAME --config CONFIG (files in %s)" % (len(pend), _p(cfg, "findings")))
        return WAIT
    say("all findings decided: %d approved; submit with: python3 -m cortea_fraud_agent protocol submit --config CONFIG "
        "[--send]" % len(appr))
    return 0


# ------------------------------------------------------------------ human decisions
def _approver(cfg, name):
    if (name or "").strip() not in [a.strip() for a in cfg["approvers"]]:
        raise ProtocolError("%r is not an approver of this engagement (config 'approvers')" % name)
    return name.strip()


def decide_batch(cfg, n, by, approve):
    by = _approver(cfg, by)
    p = batch_path(cfg, n)
    if not os.path.exists(p):
        raise ProtocolError("no batch %d" % n)
    b = read_json(p)
    if b["status"] != "proposed":
        raise ProtocolError("batch %d is %s, not proposed" % (n, b["status"]))
    if approve:
        left = remaining_units(cfg)
        if len(b["entry_ids"]) > left:
            raise ProtocolError("batch %d has %d entries but only %d units are left under the ceiling"
                                % (n, len(b["entry_ids"]), left))
        b.update(status="approved", approved_by=by, approved_digest=ids_digest(b["entry_ids"]))
    else:
        b.update(status="declined", declined_by=by)
    b["decided_at"] = dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    save_json(p, b)
    journal(cfg, "pbc_batch_" + ("approved" if approve else "declined"), batch=n, by=by, entry_ids=b["entry_ids"])
    say("batch %d %s by %s; run protocol again to continue" % (n, b["status"], by))
    return 0


def decide_finding(cfg, pid, by, approve, second="", reason=""):
    from . import review_gate as G
    by = _approver(cfg, by)
    state = load_state(cfg)
    st = state["findings"].get(pid)
    if not st or not st.get("file"):
        raise ProtocolError("no finding %s waiting for a decision" % pid)
    if st["status"] != "pending_approval":
        raise ProtocolError("finding %s is %s; only pending_approval findings can be decided" % (pid, st["status"]))
    d = read_json(st["file"])
    if approve:
        if second and second.strip().lower() == by.lower():
            raise ProtocolError("the second reviewer must be a different person")
        d["_approved_by"], d["_second_reviewer"] = by, second
        d["_approved_at"] = dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        d["_approval_digest"] = G.approval_digest(d)
        save_json(st["file"], d)
        st.update(status="approved", approved_by=by)
    else:
        st.update(status="rejected", rejected_by=by, reason=reason)
    save_json(_p(cfg, "state.json"), state)
    journal(cfg, "finding_" + st["status"], person=pid, by=by, second_reviewer=second, reason=reason)
    say("%s: %s by %s" % (pid, st["status"], by))
    return 0


def submit_all(cfg, send=False):
    from . import cortea_api as A
    from . import review_gate as G
    state = load_state(cfg)
    pre = G.preload(cfg["ledger"], cfg["records"])
    if send:
        token_into_env(cfg)
    rc = 0
    n = 0
    for pid, st in sorted(state["findings"].items()):
        if st.get("status") != "approved":
            continue
        d = read_json(st["file"])
        if (d.get("_approved_by") or "").strip() not in cfg["approvers"]:
            say("%s: NOT SENT, approver is not in the config" % pid)
            rc = 1
            continue
        res = G.evaluate_finding(d, cfg["ledger"], cfg["records"], cfg["pbc_cache"], preloaded=pre)
        if res["verdict"] != "PASS":
            say("%s: NOT SENT, review gate FAIL: %s" % (pid, "; ".join(e.split(":")[0] for e in res["errors"])))
            rc = 1
            continue
        n += 1
        try:
            status, ans = A.submit(cfg["dataset"], d, cfg["pbc_cache"], os.path.basename(st["file"]), send=send)
        except A.ApiError as ex:
            say("%s: NOT SENT, %s" % (pid, ex))
            rc = 1
            continue
        if status is None:
            say("%s: review PASS, dry run (add --send to submit): %d entries, %d documents"
                % (pid, len(ans["transaction_ids"]), len(ans["document_ids"])))
        else:
            say("%s: HTTP %s" % (pid, status))
            journal(cfg, "finding_submitted", person=pid, http=status)
            if status == 200:
                st["status"] = "submitted"
            rc = rc or (0 if status == 200 else 1)
            if status in A.STOP_CODES:
                break
    save_json(_p(cfg, "state.json"), state)
    if not n:
        say("nothing to submit: no approved finding passes the review gate")
    return rc


def status(cfg):
    state = load_state(cfg)
    say("stage: %s, round %s, units spent %d of %d (ai.mode %s)" % (state["stage"], state.get("round"),
        units_spent(cfg["pbc_cache"]), cfg["units_ceiling"], cfg["ai"]["mode"]))
    for b in state["batches"]:
        say("  batch %d: %s, %d entries%s" % (b["batch"], b["status"], len(b["entry_ids"]),
                                             (", %d held by judge" % len(b["held"])) if b.get("held") else ""))
    for p, s in sorted(state["findings"].items()):
        say("  finding %s: %s" % (p, s.get("status")))
    for l in state.get("leads", []):
        say("  AI reader lead (not a finding): %s %s, entries %s" % (l.get("person_id"), l.get("verdict"),
                                                                     ", ".join(l.get("entry_ids", [])[:5])))
    for t in open_tasks(cfg):
        if not t["done"]:
            say("  open AI task: %s %s" % (t["role"], t["case_id"]))
    return 0


def main(argv=None):
    argv = list(argv or [])
    acts = ("run", "status", "approve-batch", "decline-batch", "approve-finding", "reject-finding", "submit")
    act = argv.pop(0) if argv and argv[0] in acts else "run"
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent protocol " + act,
                                 description="The engagement protocol in one resumable command, with two human stops.")
    ap.add_argument("--config", required=True, help="engagement config JSON (paths, dataset, ceiling, approvers, ai)")
    if act in ("approve-batch", "decline-batch"):
        ap.add_argument("batch", type=int)
        ap.add_argument("--by", required=True)
    if act in ("approve-finding", "reject-finding"):
        ap.add_argument("person", help="person id of the finding, e.g. p-00105")
        ap.add_argument("--by", required=True)
        ap.add_argument("--second-reviewer", default="")
        ap.add_argument("--reason", default="")
    if act == "submit":
        ap.add_argument("--send", action="store_true", help="really submit (irreversible; needs the Cortea token)")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
        os.makedirs(cfg["out"], exist_ok=True)
        if act == "run":
            return walk(cfg)
        if act == "status":
            return status(cfg)
        if act in ("approve-batch", "decline-batch"):
            return decide_batch(cfg, a.batch, a.by, act == "approve-batch")
        if act in ("approve-finding", "reject-finding"):
            return decide_finding(cfg, a.person, a.by, act == "approve-finding", a.second_reviewer, a.reason)
        if act == "submit":
            return submit_all(cfg, send=a.send)
    except ProtocolError as ex:
        sys.stderr.write("protocol: %s\n" % ex)
        return 2
    return 0
