#!/bin/sh
# Reproduce our Practice result from the files in this repository, offline:
#   sh reproduce_practice.sh [out_dir]
#   docker run --rm --network none --entrypoint sh cortea-fraud-agent reproduce_practice.sh
# Expected: 8 findings with a beneficiary and 6 submission drafts, one per culprit the evaluation service confirmed
# (Callum, Clara, Cyrus, Emil, Lucas, Nora), all passing the review gate. Nothing is sent: `accuse` is a dry run.
set -eu
cd "$(dirname "$0")"
OUT="${1:-${TMPDIR:-/tmp}/cortea-practice}"
DATA="--ledger sample/ledger.csv --records sample/records"

echo "== 1. Screen the ledger with the received PBC documents (sample/pbc)"
python3 -m cortea_fraud_agent run $DATA --pbc sample/pbc --out "$OUT" \
    --company "Anron Manufacturing, Inc." --engagement-id ENG-PRACTICE --accuracy-report sample/accuracy_report.json

echo "== 2. Record approvals (in a real engagement: the auditor, after reading each draft)"
for f in "$OUT"/submissions/*.json; do
    python3 -m cortea_fraud_agent approve "$f" --by "${REPRODUCE_APPROVER:-Reproduction run}" \
        --second-reviewer "${REPRODUCE_REVIEWER:-Second reviewer}"
done

echo "== 3. Review gate"
python3 -m cortea_fraud_agent review "$OUT"/submissions/*.json $DATA --pbc sample/pbc

echo "== 4. Submission, dry run (add --send and CORTEA_API_KEY to submit for real)"
python3 -m cortea_fraud_agent accuse --dataset practice "$OUT"/submissions/*.json $DATA --pbc sample/pbc

echo "== 5. Check against the expected result"
python3 - "$OUT" <<'PY'
import glob, json, os, sys
out = sys.argv[1]
eng = json.load(open(os.path.join(out, "engagement.json"), encoding="utf-8"))
subs = sorted(json.load(open(p, encoding="utf-8"))["name"] for p in glob.glob(os.path.join(out, "submissions", "*.json")))
n_find = len(eng["findings"])
got = (sum(1 for f in eng["findings"] if f["beneficiary"]), subs)
want = (8, ['Callum E. Northwood', 'Clara N. Merwell', 'Cyrus C. Halworth', 'Emil K. Merwood', 'Lucas K. Fairmore', 'Nora S. Keston'])
print("findings %d (the number of screened findings changes with detector versions), with beneficiary %d, drafts %s"
      % ((n_find,) + got))
if got != want:
    sys.exit("DIFFERENT FROM EXPECTED: with beneficiary %d, drafts %r" % want)
print("REPRODUCED: same result as our Practice run")
PY
