"""Test stand-in for the optional assistant command (same contract: --status, --json on stdin/stdout)."""
import json
import sys

if "--status" in sys.argv:
    print(json.dumps({"enabled": True, "model": "stub", "reason": ""}))
    sys.exit(0)
req = json.loads(sys.stdin.read())
quote = req.get("question") or "Opening balances carried forward from prior-year close"
print(json.dumps({"kind": req["kind"], "text": "Draft text.", "verified": True, "rejected": [], "model": "stub",
                  "citations": [{"ref": "ledger:GJ-2025-0000001", "quote": quote}]}))
