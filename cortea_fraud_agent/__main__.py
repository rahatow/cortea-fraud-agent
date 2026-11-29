"""Command line: python3 -m cortea_fraud_agent {run,serve,review,entities,materiality}."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_ENG = os.path.join(os.path.dirname(HERE), "sample", "engagement.json")


def _run(argv):
    from . import audit
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent run",
                                 description="Screen a ledger for the 12 fraud schemes and write engagement.json.")
    ap.add_argument("--ledger", required=True, help="general ledger CSV (one line per debit/credit)")
    ap.add_argument("--records", required=True, help="company records folder (staff, suppliers, authority matrix, ...)")
    ap.add_argument("--out", required=True, help="output folder; engagement.json is written here")
    ap.add_argument("--pbc", "--pbc-cache", dest="pbc", default=None,
                    help="optional folder with received PBC documents: pbc/<TX_ID>.json and docs/<doc_id>__<file>")
    ap.add_argument("--materiality", default=None, help="optional materiality JSON; default: computed from records/trial_balance")
    ap.add_argument("--company", default="", help="client name shown in the working papers")
    ap.add_argument("--rank-model", default=None, metavar="default|PATH",
                    help="optional: choose the next PBC request with the ranking model (default = the shipped model); off by default")
    ap.add_argument("--store", default=None, metavar="clickhouse[=URL]",
                    help="optional: also write the engagement to ClickHouse (default URL http://localhost:8123; "
                         "credentials from CLICKHOUSE_USER / CLICKHOUSE_PASSWORD)")
    ap.add_argument("--accuracy-report", default=None, help="optional accuracy report JSON (synthetic regression) for the Accuracy tab")
    ap.add_argument("--request-reasons", default=None, help="optional JSON {entry: reason} for logged PBC requests; default <pbc>/request_reasons.json")
    ap.add_argument("--engagement-id", default="ENG-001")
    ap.add_argument("--min-score", type=float, default=0.6)
    ap.add_argument("--max-findings", type=int, default=60)
    ap.add_argument("--per-scheme", type=int, default=3, help="best cases per scheme kept below --min-score")
    ap.add_argument("--floor", type=float, default=0.15, help="cases below this score are never kept")
    ap.add_argument("--max-per-scheme", type=int, default=12, help="at most this many cases per scheme")
    a = ap.parse_args(argv)
    if a.rank_model:
        os.environ["CORTEA_RANK_MODEL"] = a.rank_model
    audit.run(a)
    return 0


def _serve(argv):
    from . import serve
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent serve", description="Open the working papers in a local browser page.")
    ap.add_argument("--engagement", default=None,
                    help="engagement.json to show (default: <out>/engagement.json if --out is given, else the sample)")
    ap.add_argument("--out", default=None, help="output folder of a run")
    ap.add_argument("--pbc", default=None, help="folder with received PBC documents, to open them from the page")
    ap.add_argument("--submissions", default=None,
                    help="folder with submission drafts (*.json) for the Ready-for-approval list; default <out>/submissions")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (in Docker: 0.0.0.0 and publish to 127.0.0.1 only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--ledger", default=None, help="ledger CSV, to check citations of the optional assistant")
    ap.add_argument("--records", default=None, help="records folder, to check citations of the optional assistant")
    ap.add_argument("--aikido", action="store_true",
                    help="runtime protection with Aikido Zen (also on when AIKIDO_BLOCK is set; needs aikido_zen)")
    a = ap.parse_args(argv)
    sample = not (a.engagement or a.out)
    eng = a.engagement or (os.path.join(a.out, "engagement.json") if a.out else SAMPLE_ENG)
    subs = a.submissions or (os.path.join(a.out, "submissions") if a.out else
                             (os.path.join(os.path.dirname(SAMPLE_ENG), "submissions") if sample else None))
    pbc = a.pbc or (os.path.join(os.path.dirname(SAMPLE_ENG), "pbc") if sample else None)
    sd = os.path.dirname(SAMPLE_ENG)
    ledger = a.ledger or (os.path.join(sd, "ledger.csv") if sample else None)
    records = a.records or (os.path.join(sd, "records") if sample else None)
    serve.serve(eng, a.host, a.port, pbc=pbc, submissions=subs, aikido=a.aikido, ledger=ledger, records=records)
    return 0


def _review(argv):
    from . import review_gate
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent review",
                                 description="Pre-submission review gate for findings that name a person.")
    ap.add_argument("submission", nargs="+", help="submission JSON file(s)")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--records", required=True)
    ap.add_argument("--pbc", required=True, help="folder with received PBC documents (pbc/ and docs/)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    return review_gate.review_files(a.submission, a.ledger, a.records, a.pbc, as_json=a.json)


def _materiality(argv):
    from . import materiality
    return materiality.main(argv)


def _mcp(argv):
    from . import mcp_server
    return mcp_server.main(argv)


def _protocol(argv):
    from . import protocol
    return protocol.main(argv)


def _leads(argv):
    from . import leads
    return leads.main(argv)


def _entities(argv):
    from . import entities
    return entities.main(argv)


def _pbc(argv):
    from . import cortea_api as A
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent pbc",
                                 description="PBC requests to the Cortea API, one entry each. Dry run unless --spend.")
    ap.add_argument("--dataset", required=True, help="engagement dataset on the Cortea API, e.g. practice or final")
    ap.add_argument("--ids", nargs="+", required=True, help="entry numbers (GJ-...)")
    ap.add_argument("--reason", default="", help="why these entries are requested (required with --spend)")
    ap.add_argument("--pbc", required=True, help="PBC folder: answers are cached and logged here")
    ap.add_argument("--spend", action="store_true", help="really request (costs units; needs CORTEA_API_KEY)")
    a = ap.parse_args(argv)
    rc = 0
    for t in a.ids:
        try:
            data, how = A.request_pbc(a.dataset, t, a.reason, a.pbc, spend=a.spend)
        except A.ApiError as ex:
            sys.stderr.write("%s\n" % ex)
            return 2
        print("%s: %s, documents=%d" % (t, how, len((data or {}).get("documents", []))))
        if how in ("error %d" % c for c in A.STOP_CODES):
            sys.stderr.write("stopped: the API refused the key or the team (%s); remaining entries not requested\n" % how)
            return 2
        rc = rc or (1 if how.startswith("error") else 0)
    return rc


def _usage(argv):
    from . import cortea_api as A
    import json
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent usage", description="Units used on the Cortea API.")
    ap.add_argument("--dataset", required=True)
    a = ap.parse_args(argv)
    try:
        print(json.dumps(A.usage(a.dataset), indent=1))
    except A.ApiError as ex:
        sys.stderr.write("%s\n" % ex)
        return 2
    return 0


def _approve(argv):
    import datetime as dt
    import json
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent approve",
                                 description="Record the auditor's approval (and second reviewer) in a submission draft.")
    ap.add_argument("submission")
    ap.add_argument("--by", required=True, help="approving auditor")
    ap.add_argument("--second-reviewer", default="", help="engagement quality reviewer (a different person)")
    a = ap.parse_args(argv)
    with open(a.submission, encoding="utf-8") as f:
        d = json.load(f)
    from . import review_gate
    d["_approved_by"], d["_second_reviewer"] = a.by, a.second_reviewer
    d["_approved_at"] = dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    d["_approval_digest"] = review_gate.approval_digest(d)  # the gate refuses the draft if it changes afterwards
    with open(a.submission, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    print("%s: approved by %s%s" % (a.submission, a.by, (", second reviewer " + a.second_reviewer) if a.second_reviewer else ""))
    return 0


def _accuse(argv):
    from . import cortea_api as A
    from . import review_gate
    import json
    ap = argparse.ArgumentParser(prog="cortea_fraud_agent accuse",
                                 description="Submit approved findings to the Cortea API after the review gate. Dry run unless --send.")
    ap.add_argument("submission", nargs="+")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--records", required=True)
    ap.add_argument("--pbc", required=True)
    ap.add_argument("--send", action="store_true", help="really submit (irreversible; needs CORTEA_API_KEY)")
    ap.add_argument("--allow-repeat", action="store_true",
                    help="send even if the same person already has an accepted submission in <pbc>/accusations.jsonl")
    a = ap.parse_args(argv)
    pre = review_gate.preload(a.ledger, a.records)
    rc = 0
    for p in a.submission:
        with open(p, encoding="utf-8") as f:
            payload = json.load(f)
        res = review_gate.evaluate_finding(payload, a.ledger, a.records, a.pbc, preloaded=pre)
        if res["verdict"] != "PASS":
            print("%s: NOT SENT, review gate FAIL: %s" % (p, "; ".join(e.split(":")[0] for e in res["errors"])))
            rc = 1
            continue
        try:
            status, answer = A.submit(a.dataset, payload, a.pbc, os.path.basename(p), send=a.send,
                                      allow_repeat=a.allow_repeat)
        except A.AlreadySubmitted as ex:
            print("%s: NOT SENT, %s" % (p, ex))
            rc = 1
            continue
        except A.ApiError as ex:
            sys.stderr.write("%s\n" % ex)
            return 2
        if status is None:
            prev = A.previous_submission(a.pbc, answer.get("name"), answer.get("employee_id"))
            print("%s: review PASS, dry run (add --send to submit): %s, %d entries, %d documents%s"
                  % (p, answer["name"], len(answer["transaction_ids"]), len(answer["document_ids"]),
                     "; already submitted earlier, --send would refuse without --allow-repeat" if prev else ""))
        else:
            print("%s: HTTP %s %s" % (p, status, json.dumps(answer, ensure_ascii=False)))
            if status in A.STOP_CODES:
                sys.stderr.write("stopped: the API refused the key or the team (HTTP %s); remaining submissions not sent\n"
                                 % status)
                return 2
            rc = rc or (0 if status == 200 else 1)
    return rc


COMMANDS = {"run": _run, "serve": _serve, "review": _review, "entities": _entities, "materiality": _materiality,
            "pbc": _pbc, "usage": _usage, "approve": _approve, "accuse": _accuse, "mcp": _mcp,
            "leads": _leads, "protocol": _protocol}

USAGE = """usage: python3 -m cortea_fraud_agent <command> [options]

  protocol     the whole engagement protocol in one resumable command (two human stops; ai.mode none|api|mcp)
  run          screen ledger + records for 12 fraud schemes, write <out>/engagement.json
  serve        local working-papers page (http://127.0.0.1:8765/)
  review       pre-submission review gate for a finding that names a person
  entities     extract names, accounts and addresses from received PBC documents
  materiality  ISA 320 materiality and covenant what-if from the trial balance
  leads        leads for review from received PBC documents of any layout (not findings; off by default)
  mcp          Evidence Gate: read-only evidence tools for an auditor's AI agent (MCP over stdio)
  approve      record the auditor's approval of a submission draft
  pbc          PBC requests to the Cortea API (dry run unless --spend)
  usage        units used on the Cortea API
  accuse       submit approved findings to the Cortea API after the review gate (dry run unless --send)

The core needs no AI, no network and no API keys; pbc, usage and accuse with --spend/--send call the Cortea API.
`<command> --help` for options.
"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    os.umask(0o077)  # outputs hold client data: readable by the running user only
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0
    cmd = COMMANDS.get(argv[0])
    if not cmd:
        sys.stderr.write("unknown command: %s\n\n%s" % (argv[0], USAGE))
        return 2
    return cmd(argv[1:]) or 0


if __name__ == "__main__":
    sys.exit(main())
