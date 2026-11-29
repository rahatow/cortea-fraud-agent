# Reproduce our Practice result

Everything needed is in this folder: the Practice ledger and records (`sample/`), the 923 PBC answers with their
documents that the Cortea API returned to us, and the 19 findings we submitted (`sample/pbc/`). No key, no network, no AI.

```bash
sh reproduce_practice.sh
# or, fully offline in Docker:
docker build -t cortea-fraud-agent . && docker run --rm --network none --entrypoint sh cortea-fraud-agent reproduce_practice.sh
```

The script screens the ledger with the received documents, records an approval on each submission draft, runs the
review gate and a dry run of the submission, then compares the result with the expected one:

| Step | Expected |
|---|---|
| `run --pbc sample/pbc` | 53 findings, 8 with a beneficiary, 923 PBC requests in the journal |
| submission drafts (`<out>/submissions/`) | 6, all `READY_FOR_REVIEW`: Callum E. Northwood (p-00019), Clara N. Merwell (p-00293), Cyrus C. Halworth (p-00326), Emil K. Merwood (p-00339), Lucas K. Fairmore (p-00343), Nora S. Keston (p-00105) |
| `review` after approval | 6/6 PASS |
| `accuse` (dry run) | 6 payloads; nothing is sent |

The six drafts are the six culprits the evaluation service confirmed. The script checks the people and the number of
findings with a beneficiary; the total number of screened findings changes with detector versions.

## What the Cortea API answered us on Practice

We submitted 19 findings (`sample/pbc/accusations.jsonl`; the payloads are in `sample/pbc/submitted/`):
6 were confirmed, 13 rejected. Every confirmed finding cites a document that shows the person directing the money
to themselves or their household (an account they changed or keyed, an expense claim above its receipt, a payee they
set up at their own address, goods they signed for that stores never logged). Every rejected finding lacked that,
even when the pattern looked strong: a control breach, a matching address, a matching surname or registry name, a
related owner who really delivered, a self-signed delivery that stores did record.

| # | Person | Entries cited | Entries matched | API answer |
|---:|---|---:|---:|---|
| 1 | Callum E. Northwood | 67 | 10 | correct: Correct. 10 of 67 cited entries are part of what this person did. |
| 2 | Kofi D. Mercombe | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 3 | Clara N. Merwell | 5 | 5 | correct: Correct. 5 of 5 cited entries are part of what this person did. |
| 4 | Leslie K. Dunman | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 5 | Lucas K. Fairmore | 18 | 18 | correct: Correct. 18 of 18 cited entries are part of what this person did. |
| 6 | Emil K. Merwood | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 7 | Mei P. Hartson | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 8 | Leslie K. Dunman | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 9 | Omar F. Carrman | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 10 | Jonas G. Aldcombe | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 11 | Vera D. Cromton | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 12 | Emil K. Merwood | 79 | 24 | correct: Correct. 24 of 79 cited entries are part of what this person did. |
| 13 | Cyrus C. Halworth | 7 | 7 | correct: Correct. 7 of 7 cited entries are part of what this person did. |
| 14 | Kofi P. Pemley | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 15 | Omar V. Aldson | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 16 | Aisha E. Carrmore | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 17 | Lucas F. Marlworth | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 18 | Mateo Y. Thornley | — | — | wrong: Not established. Either this person is not responsible, or none of the entries you cited is part of what they did. |
| 19 | Nora S. Keston | 6 | 6 | correct: Correct. 6 of 6 cited entries are part of what this person did. |

Evidence Gate replays all 19 answers through its `check_claim` tool: 6 of 6 confirmed findings pass,
13 of 13 rejected ones are stopped (`tests/test_mcp_server.py`). The gate rule was built from these same answers,
so this is a replay, not a blind test.

## Units

923 units for 923 PBC requests (one entry per request), no repeated entry. The answers are cached, so running the
reproduction costs nothing.

## Repeat the PBC requests yourself

With your own API key, into an empty folder (each request costs one unit; entries already in the folder are skipped):

```bash
export CORTEA_API_KEY=...            # your key; never written to any file by this tool
python3 -m cortea_fraud_agent pbc --dataset practice --pbc my_pbc --spend --reason "repeat of the Practice run" \
    --ids <entries from the table below>
python3 -m cortea_fraud_agent run --ledger sample/ledger.csv --records sample/records --pbc my_pbc --out out/practice
```

Without `--spend` the `pbc` command only shows which entries are cached and which would be requested.
Submitting a draft for real: `approve` it, then `accuse --dataset practice <draft> --ledger ... --records ... --pbc ... --send`
(the review gate must PASS first).

The 923 requests, in the order we made them (# is the order), with the reason we wrote at the time:

| # | Entry | Units | Documents | Reason |
|---:|---|---:|---:|---|
| 1 | `GJ-2025-0017409` | 1 | 7 | Cambar Agency wire 100,964.63 above the 50,000 limit, self-approved — beneficiary account |
| 2 | `GJ-2025-0032912` | 1 | 8 | expense claim EC-6759 499.00 just below the 500 threshold — receipt |
| 3 | `GJ-2025-0026101` | 1 | 9 | first salary after final pay (Clara Y. Whitson) — who restored the status, whose account |
| 4 | `GJ-2025-0024512` | 1 | 11 | second payment of duplicate invoice IN612394R (Holwood) — payee account and override |
| 5 | `GJ-2025-0029611` | 1 | 15 | Corbridge invoice 707514 paid fast — PO, goods receipt, owners |
| 6 | `GJ-2025-0005760` | 1 | 9 | personnel file of Kofi D. Mercombe — household vs Cambar owner |
| 7 | `GJ-2025-0000995` | 1 | 9 | personnel file of Emil K. Merwood — household vs Corbridge co-owner |
| 8 | `GJ-2025-0029907` | 1 | 9 | first salary after final pay (Alex R. Thornton) |
| 9 | `GJ-2025-0035807` | 1 | 11 | second payment of a Vexford duplicate — payee account and who changed it |
| 10 | `GJ-2025-0000167` | 1 | 9 | personnel file of Callum E. Northwood — link to Vexford account holder |
| 11 | `GJ-2025-0009923` | 1 | 7 | Lorford Counsel retainer wire, self-approved — beneficiary account |
| 12 | `GJ-2025-0002545` | 1 | 8 | expense claim EC-5297 491.00 — same pattern as the 499.00 claim |
| 13 | `GJ-2025-0002100` | 1 | 9 | payslip of Clara N. Merwell — her account vs the Lorford account |
| 14 | `GJ-2025-0010637` | 1 | 11 | second payment of a Quorview duplicate — payee account |
| 15 | `GJ-2025-0000753` | 1 | 11 | expense claim with receipts (Diego C. Blackley) — receipt vs claim |
| 16 | `GJ-2025-0001207` | 1 | 11 | expense claim with receipts (Aisha A. Langwell) — receipt vs claim |
| 17 | `GJ-2025-0000511` | 1 | 15 | Zimdale invoice paid in 1 day — PO, receipt, owners |
| 18 | `GJ-2025-0001478` | 1 | 15 | Terniton fast-paid invoice — PO, receipt, owners |
| 19 | `GJ-2025-0036914` | 1 | 15 | Kilview invoice after a 6.45x price jump — order lines |
| 20 | `GJ-2025-0011992` | 1 | 8 | Merrmark wire after a shift from AP to wires — payee account |
| 21 | `GJ-2025-0041828` | 1 | 5 | Q4 stock count variance at SITE-07 — count sheet and movements |
| 22 | `GJ-2025-0001245` | 1 | 10 | personnel file of Quinn K. Pemworth — household vs Zimdale co-owner |
| 23 | `GJ-2025-0013117` | 1 | 8 | largest Dellgate wire after a shift from AP to wires — payee account |
| 24 | `GJ-2025-0015788` | 1 | 9 | salary of Wei T. Cromwood (pay outlier, hired May) — payee account, record creator |
| 25 | `GJ-2025-0013887` | 1 | 16 | Pellwell invoice paid in 1 day — PO, receipt, owners |
| 26 | `GJ-2025-0027450` | 1 | 9 | expense claim with a repeated 88.00 line (Robin P. Fenfield) — receipts |
| 27 | `GJ-2025-0002360` | 1 | 9 | payslip of Peter G. Elmson — household vs the account holder of Wei T. Cromwood's salary |
| 28 | `GJ-2025-0015702` | 1 | 9 | first salary of Kenji W. Everford — payee account |
| 29 | `GJ-2025-0002062` | 1 | 9 | payslip of Lucas K. Fairmore — household vs the account holder |
| 30 | `GJ-2025-0002037` | 1 | 9 | personnel file of Wei H. Fenton — household vs supplier owners |
| 31 | `GJ-2025-0002098` | 1 | 9 | personnel file of Peter L. Pemmore — household vs supplier owners |
| 32 | `GJ-2025-0002180` | 1 | 9 | personnel file of Tara C. Hartwood — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 33 | `GJ-2025-0002081` | 1 | 9 | personnel file of Aisha V. Blackwick — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 34 | `GJ-2025-0002203` | 1 | 9 | personnel file of Mei P. Hartson — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 35 | `GJ-2025-0002237` | 1 | 9 | personnel file of Morgan T. Fairbrook — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 36 | `GJ-2025-0002357` | 1 | 9 | personnel file of Vera H. Marlcombe — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 37 | `GJ-2025-0002104` | 1 | 9 | personnel file of Jordan G. Thornbrook — household vs owners of Pellwell/Zimdale/Terniton/Corbridge |
| 38 | `GJ-2025-0021790` | 1 | 11 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 39 | `GJ-2025-0003038` | 1 | 11 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 40 | `GJ-2025-0009208` | 1 | 10 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 41 | `GJ-2026-0045125` | 1 | 11 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 42 | `GJ-2025-0004523` | 1 | 11 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 43 | `GJ-2026-0042519` | 1 | 9 | itemized receipts vs claimed amounts (scheme 3: inflated or duplicated receipts) |
| 44 | `GJ-2025-0025081` | 1 | 15 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 45 | `GJ-2025-0027087` | 1 | 15 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 46 | `GJ-2025-0041383` | 1 | 10 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 47 | `GJ-2026-0042076` | 1 | 8 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 48 | `GJ-2025-0038146` | 1 | 8 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 49 | `GJ-2025-0041762` | 1 | 5 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 50 | `GJ-2025-0040161` | 1 | 16 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 51 | `GJ-2025-0007992` | 1 | 8 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 52 | `GJ-2025-0040173` | 1 | 9 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 53 | `GJ-2025-0040259` | 1 | 11 | document samples for schemes 6, 8, 9, 11, 12 — template coverage and lead check |
| 54 | `GJ-2026-0042888` | 1 | 8 | Verify Q4 incentive statement, sales bonus threshold, and credit note support for CN-40852 reversing December 2025 invoice INV-40354 (account rep Rafael N. Blackmore) |
| 55 | `GJ-2026-0042152` | 1 | 8 | Verify Q4 incentive statement, sales bonus threshold, and credit note support for CN-40719 reversing December 2025 invoice INV-40424 (account rep Diego T. Stanwood) |
| 56 | `GJ-2025-0040644` | 1 | 11 | Verify payee account holder, vendor change history and duplicate-check override on duplicate payment A133530 (7,661.08, paid 7 days after A133503) to Yarview Consulting Ltd, which has 11 unreversed duplicate payment pairs |
| 57 | `GJ-2025-0040858` | 1 | 10 | Verify year-end revenue cutoff, actual shipment date in the dispatch record and any billing-release override for invoice INV-40541 (account rep Leslie K. Dunman, Q4 target margin 0.14%) |
| 58 | `GJ-2025-0040744` | 1 | 12 | Verify Q4 revenue cutoff, dispatch record shipment timing, billing-release overrides and Q4 bonus target margin for invoice INV-40517 (account rep Anton L. Thornwick) |
| 59 | `GJ-2025-0037347` | 1 | 9 | Verify payslip bank account, account holder, bank change history and HR termination and severance authorization for the third post-termination severance payment to Mei T. Winwood (employee 166947) |
| 60 | `GJ-2025-0030006` | 1 | 9 | Verify payslip bank account, account holder, bank change history and HR termination and severance authorization for the third post-termination severance payment to Esme A. Evercombe (employee 942837) |
| 61 | `GJ-2025-0036629` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Torwick Power Systems Inc |
| 62 | `GJ-2025-0026814` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Estmont Castings Co |
| 63 | `GJ-2025-0028997` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Estmont Castings Co |
| 64 | `GJ-2025-0036855` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Iskvard Actuators Co |
| 65 | `GJ-2025-0010442` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Iskvard Actuators Co |
| 66 | `GJ-2025-0006519` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Paxbridge Legal Services Co |
| 67 | `GJ-2025-0031348` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Paxbridge Legal Services Co |
| 68 | `GJ-2025-0032875` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Northfield Radiation Electronics Inc |
| 69 | `GJ-2025-0021671` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Northfield Radiation Electronics Inc |
| 70 | `GJ-2025-0015474` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Quorview Staffing Co |
| 71 | `GJ-2025-0009118` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Quorview Staffing Co |
| 72 | `GJ-2025-0008097` | 1 | 11 | Verify beneficiary account, whether it was keyed manually and by whom, account holder, supplier bank detail changes and duplicate-check result for the second payment of a duplicated invoice to Holwood Fasteners Inc |
| 73 | `GJ-2025-0032510` | 1 | 9 | Verify expense claim form and itemized receipts for the claim of Emil K. Merwood that precedes the accounts payable query of 2025-10-11 about a receipt lower than the claim |
| 74 | `GJ-2025-0039329` | 1 | 11 | Verify expense claim form and itemized receipts for the claim of Emil K. Merwood that precedes the accounts payable query of 2025-12-11 about a receipt lower than the claim |
| 75 | `GJ-2025-0017876` | 1 | 8 | Verify payee account holder, personnel file and approval for the relocation allowance wire to Quinn D. Halworth prepared by Cyrus C. Halworth |
| 76 | `GJ-2025-0039831` | 1 | 7 | Verify payee account holder and payee setup for the manual wire to Jorbrook Architects, not in the supplier list, booked to freight |
| 77 | `GJ-2026-0043435` | 1 | 7 | Verify payee account holder and payee setup for the manual wire to Lumway Cleaning LLC paid outside accounts payable |
| 78 | `GJ-2025-0035044` | 1 | 8 | Verify payee account holder and payee setup for the wire to Torham Capital, not in the supplier list |
| 79 | `GJ-2025-0039084` | 1 | 8 | Verify payee account holder and payee setup for the wire to Varcrest Research, not in the supplier list |
| 80 | `GJ-2025-0039602` | 1 | 8 | Verify payee account holder and payee setup for the wire to Elkstone Advisors, not in the supplier list |
| 81 | `GJ-2025-0040375` | 1 | 8 | Verify payee account holder and payee setup for the wire to Northford Agency, not in the supplier list |
| 82 | `GJ-2026-0041897` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Ostridge Properties LLC, paid outside accounts payable |
| 83 | `GJ-2026-0041904` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Paxcliff Properties LLC, paid outside accounts payable |
| 84 | `GJ-2026-0041901` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Aldergate Properties LLC, paid outside accounts payable |
| 85 | `GJ-2026-0041980` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Braxington Properties LLC, paid outside accounts payable |
| 86 | `GJ-2026-0044274` | 1 | 9 | Verify payroll account, personnel file with household and bank change history of Cyrus C. Halworth, who prepared and recorded the approval of wires to Jorbrook Architects |
| 87 | `GJ-2025-0040205` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Ulham Estates, paid outside accounts payable |
| 88 | `GJ-2025-0037100` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Ostside Realty, paid outside accounts payable |
| 89 | `GJ-2025-0035968` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Nevley Agency, paid outside accounts payable |
| 90 | `GJ-2025-0039510` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Iskvard Brokers, paid outside accounts payable |
| 91 | `GJ-2025-0039351` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Havmere Agency, paid outside accounts payable |
| 92 | `GJ-2025-0039687` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Ternfield Studio, paid outside accounts payable |
| 93 | `GJ-2025-0035260` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Lorfield Brokers, paid outside accounts payable |
| 94 | `GJ-2025-0038612` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Zimvard Insurance Corp, paid outside accounts payable |
| 95 | `GJ-2025-0040210` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Lormont Planning, paid outside accounts payable |
| 96 | `GJ-2025-0036984` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Greniton Counsel, paid outside accounts payable |
| 97 | `GJ-2025-0029114` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Campoint Planning, paid outside accounts payable |
| 98 | `GJ-2025-0041522` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Arbview Leasing, paid outside accounts payable |
| 99 | `GJ-2025-0032740` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Moncrest Ventures, paid outside accounts payable |
| 100 | `GJ-2025-0039613` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Havford Surveyors, paid outside accounts payable |
| 101 | `GJ-2025-0019657` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Nevridge Recruitment, paid outside accounts payable |
| 102 | `GJ-2025-0035588` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Pellhaven Surveyors, paid outside accounts payable |
| 103 | `GJ-2026-0044229` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rafael N. Blackmore (Account executive) as part of the full reconciliation of payees against staff |
| 104 | `GJ-2025-0040074` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Orlmere Realty, paid outside accounts payable |
| 105 | `GJ-2026-0044263` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Omar S. Stockwick (Stores supervisor) as part of the full reconciliation of payees against staff |
| 106 | `GJ-2026-0044791` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Zenside Translations, paid outside accounts payable |
| 107 | `GJ-2026-0044480` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rafael B. Radson (HR business partner) as part of the full reconciliation of payees against staff |
| 108 | `GJ-2025-0025568` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Anton E. Stanmore, paid outside accounts payable |
| 109 | `GJ-2026-0044222` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Peter T. Greenmore (Department manager) as part of the full reconciliation of payees against staff |
| 110 | `GJ-2026-0044364` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lucas F. Marlworth (HR business partner) as part of the full reconciliation of payees against staff |
| 111 | `GJ-2025-0027123` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Robin C. Greenmore, paid outside accounts payable |
| 112 | `GJ-2026-0044427` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Helen B. Oakfield (Payroll administrator) as part of the full reconciliation of payees against staff |
| 113 | `GJ-2025-0036919` | 1 | 8 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Paxbrook Holdings, paid outside accounts payable |
| 114 | `GJ-2026-0044212` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Signe H. Marlcombe (Regional sales manager) as part of the full reconciliation of payees against staff |
| 115 | `GJ-2026-0044463` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nora S. Keston (Department manager) as part of the full reconciliation of payees against staff |
| 116 | `GJ-2025-0039310` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Havford Security Inc, paid outside accounts payable |
| 117 | `GJ-2026-0044250` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Andre P. Hartwood (Payroll manager) as part of the full reconciliation of payees against staff |
| 118 | `GJ-2025-0041855` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Norcrest Cleaning Co, paid outside accounts payable |
| 119 | `GJ-2026-0044466` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha T. Pemson (HR business partner) as part of the full reconciliation of payees against staff |
| 120 | `GJ-2026-0044950` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Grenwick Facilities Ltd, paid outside accounts payable |
| 121 | `GJ-2026-0044296` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor R. Cromstead (Payroll administrator) as part of the full reconciliation of payees against staff |
| 122 | `GJ-2026-0044391` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jonas W. Caldfield (Payroll administrator) as part of the full reconciliation of payees against staff |
| 123 | `GJ-2026-0043207` | 1 | 7 | Verify payee account holder, payee setup, who entered the account and the approval route for the wire payment to Grenstone Energy Corp, paid outside accounts payable |
| 124 | `GJ-2026-0044248` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Grace M. Drayford (Account executive) as part of the full reconciliation of payees against staff |
| 125 | `GJ-2026-0044255` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Laura E. Winwood (Accounts receivable specialist) as part of the full reconciliation of payees against staff |
| 126 | `GJ-2026-0044239` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dana H. Radton (Stores operative) as part of the full reconciliation of payees against staff |
| 127 | `GJ-2026-0044310` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico D. Garfield (Department manager) as part of the full reconciliation of payees against staff |
| 128 | `GJ-2026-0044264` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor N. Cromley (Payroll administrator) as part of the full reconciliation of payees against staff |
| 129 | `GJ-2026-0044201` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nora L. Oakford (Buyer) as part of the full reconciliation of payees against staff |
| 130 | `GJ-2026-0044196` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Fatima W. Winwick (Stores operative) as part of the full reconciliation of payees against staff |
| 131 | `GJ-2026-0044270` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev B. Greenley (Account executive) as part of the full reconciliation of payees against staff |
| 132 | `GJ-2026-0044188` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Vera D. Cromton (Department manager) as part of the full reconciliation of payees against staff |
| 133 | `GJ-2026-0044313` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev K. Mercombe (Accounts receivable specialist) as part of the full reconciliation of payees against staff |
| 134 | `GJ-2026-0044400` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bruno L. Caldworth (Buyer) as part of the full reconciliation of payees against staff |
| 135 | `GJ-2026-0044299` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Diego T. Stanwood (Account executive) as part of the full reconciliation of payees against staff |
| 136 | `GJ-2026-0044203` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Riley A. Whitton (Payroll administrator) as part of the full reconciliation of payees against staff |
| 137 | `GJ-2026-0044341` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Maria S. Thornman (HR business partner) as part of the full reconciliation of payees against staff |
| 138 | `GJ-2026-0044393` | 1 | 9 | Verify payroll account, account holder, household and home address in the personnel file of Robin C. Greenmore |
| 139 | `GJ-2026-0044181` | 1 | 9 | Verify payroll account, account holder, household and home address in the personnel file of Alex N. Blackton |
| 140 | `GJ-2026-0044312` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anya N. Stockford (HR business partner) as part of the full reconciliation of payees against staff |
| 141 | `GJ-2026-0044210` | 1 | 9 | Verify payroll account, account holder, household and home address in the personnel file of Quinn D. Halworth |
| 142 | `GJ-2026-0044425` | 1 | 9 | Verify payroll account, account holder, household and home address in the personnel file of Anton E. Stanmore |
| 143 | `GJ-2026-0044373` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena T. Winley (Department manager) as part of the full reconciliation of payees against staff |
| 144 | `GJ-2025-0029804` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anton P. Caldridge (Machine operator) as part of the full reconciliation of payees against staff |
| 145 | `GJ-2026-0044465` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Priya L. Everridge (Process engineer) as part of the full reconciliation of payees against staff |
| 146 | `GJ-2026-0044482` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jude N. Bradcombe (Machine operator) as part of the full reconciliation of payees against staff |
| 147 | `GJ-2026-0044411` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Maria K. Radman (Production technician) as part of the full reconciliation of payees against staff |
| 148 | `GJ-2026-0044223` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jude B. Fairridge (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 149 | `GJ-2025-0033603` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca A. Elmfield (Planner) as part of the full reconciliation of payees against staff |
| 150 | `GJ-2026-0044347` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Casey N. Thornman (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 151 | `GJ-2026-0044426` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Cyrus G. Stockley (Machine operator) as part of the full reconciliation of payees against staff |
| 152 | `GJ-2026-0044205` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico J. Stockson (Production technician) as part of the full reconciliation of payees against staff |
| 153 | `GJ-2025-0017488` | 1 | 10 | Verify expense claim form, itemized receipts and correspondence for the claim EC-5949 of Lena T. Winley |
| 154 | `GJ-2026-0044418` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Petra L. Ashton (Machine operator) as part of the full reconciliation of payees against staff |
| 155 | `GJ-2026-0044395` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rafael W. Northwood (Production technician) as part of the full reconciliation of payees against staff |
| 156 | `GJ-2025-0013853` | 1 | 10 | Verify expense claim form and itemized receipts for the same-day claims EC-5786 and EC-5787 of Lena T. Winley |
| 157 | `GJ-2026-0044396` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila C. Langcombe (Planner) as part of the full reconciliation of payees against staff |
| 158 | `GJ-2025-0033735` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Callum G. Mercombe (Planner) as part of the full reconciliation of payees against staff |
| 159 | `GJ-2026-0044330` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Petra Y. Fenby (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 160 | `GJ-2025-0034500` | 1 | 10 | Verify expense claim form and itemized receipts for claim EC-6833 of Lena T. Winley (amount just below the 500 threshold) |
| 161 | `GJ-2026-0044242` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Priya K. Garton (Planner) as part of the full reconciliation of payees against staff |
| 162 | `GJ-2025-0038251` | 1 | 10 | Verify expense claim form and itemized receipts for claim EC-7007 of Lena T. Winley (amount just below the 500 threshold) |
| 163 | `GJ-2026-0044323` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Chloe N. Caldbrook (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 164 | `GJ-2026-0044185` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Idris V. Halwell (Process engineer) as part of the full reconciliation of payees against staff |
| 165 | `GJ-2025-0002721` | 1 | 11 | Verify expense claim form and itemized receipts for claim EC-5309 of Lena T. Winley (amount just below the 500 threshold) |
| 166 | `GJ-2025-0008500` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Pavel N. Bradman (Machine operator) as part of the full reconciliation of payees against staff |
| 167 | `GJ-2025-0004841` | 1 | 11 | Verify expense claim form and itemized receipts for claim EC-5400 of Lena T. Winley (amount just below the 500 threshold) |
| 168 | `GJ-2026-0044218` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor D. Pemwick (Process engineer) as part of the full reconciliation of payees against staff |
| 169 | `GJ-2026-0044259` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robin P. Ashridge (Planner) as part of the full reconciliation of payees against staff |
| 170 | `GJ-2026-0044357` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Odile B. Elmworth (Process engineer) as part of the full reconciliation of payees against staff |
| 171 | `GJ-2026-0044285` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Samuel W. Bexton (Production technician) as part of the full reconciliation of payees against staff |
| 172 | `GJ-2026-0044447` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha N. Stanford (Machine operator) as part of the full reconciliation of payees against staff |
| 173 | `GJ-2026-0044363` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert S. Fenley (Planner) as part of the full reconciliation of payees against staff |
| 174 | `GJ-2026-0044444` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Marcus K. Bradbrook (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 175 | `GJ-2026-0044478` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca J. Marlstead (Machine operator) as part of the full reconciliation of payees against staff |
| 176 | `GJ-2026-0044284` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie N. Dunford (Machine operator) as part of the full reconciliation of payees against staff |
| 177 | `GJ-2026-0044446` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robin V. Carrman (Machine operator) as part of the full reconciliation of payees against staff |
| 178 | `GJ-2026-0044289` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robin H. Garstead (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 179 | `GJ-2026-0044258` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mateo C. Dunby (Machine operator) as part of the full reconciliation of payees against staff |
| 180 | `GJ-2026-0044382` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn C. Aldcombe (Production technician) as part of the full reconciliation of payees against staff |
| 181 | `GJ-2026-0044321` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn W. Weswick (Machine operator) as part of the full reconciliation of payees against staff |
| 182 | `GJ-2026-0044340` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor N. Cromton (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 183 | `GJ-2026-0044288` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor G. Fairworth (Machine operator) as part of the full reconciliation of payees against staff |
| 184 | `GJ-2026-0044358` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Felix R. Ashton (Machine operator) as part of the full reconciliation of payees against staff |
| 185 | `GJ-2026-0044204` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kofi T. Elmfield (Machine operator) as part of the full reconciliation of payees against staff |
| 186 | `GJ-2026-0044456` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie T. Marlmore (Production technician) as part of the full reconciliation of payees against staff |
| 187 | `GJ-2026-0044386` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert Y. Fairman (Production technician) as part of the full reconciliation of payees against staff |
| 188 | `GJ-2026-0044487` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha R. Garcombe (Sales director) as part of the full reconciliation of payees against staff |
| 189 | `GJ-2026-0044389` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jordan B. Garcombe (Process engineer) as part of the full reconciliation of payees against staff |
| 190 | `GJ-2026-0044399` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Helen D. Marlman (Production technician) as part of the full reconciliation of payees against staff |
| 191 | `GJ-2026-0044381` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tariq Y. Northcombe (Process engineer) as part of the full reconciliation of payees against staff |
| 192 | `GJ-2026-0044307` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Callum D. Langford (Production technician) as part of the full reconciliation of payees against staff |
| 193 | `GJ-2025-0037350` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Priya B. Everbrook (Production technician) as part of the full reconciliation of payees against staff |
| 194 | `GJ-2026-0044452` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn E. Northley (Production technician) as part of the full reconciliation of payees against staff |
| 195 | `GJ-2026-0044362` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ivan D. Carrworth (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 196 | `GJ-2026-0044423` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila W. Kesford (Machine operator) as part of the full reconciliation of payees against staff |
| 197 | `GJ-2026-0044268` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leslie R. Langworth (Machine operator) as part of the full reconciliation of payees against staff |
| 198 | `GJ-2026-0044244` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Susan K. Cromley (Machine operator) as part of the full reconciliation of payees against staff |
| 199 | `GJ-2026-0044280` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Clara Y. Halton (Production technician) as part of the full reconciliation of payees against staff |
| 200 | `GJ-2026-0044275` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tessa M. Whitcombe (Machine operator) as part of the full reconciliation of payees against staff |
| 201 | `GJ-2026-0044282` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn M. Wesley (Machine operator) as part of the full reconciliation of payees against staff |
| 202 | `GJ-2025-0015983` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Victor Y. Merbrook (Production technician) as part of the full reconciliation of payees against staff |
| 203 | `GJ-2026-0044271` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jonas C. Langson (Production technician) as part of the full reconciliation of payees against staff |
| 204 | `GJ-2026-0044209` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jonas L. Wesridge (Production technician) as part of the full reconciliation of payees against staff |
| 205 | `GJ-2026-0044474` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Alex D. Everman (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 206 | `GJ-2026-0044286` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Alex L. Carrstead (Production technician) as part of the full reconciliation of payees against staff |
| 207 | `GJ-2026-0044225` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Cyrus D. Draywick (Planner) as part of the full reconciliation of payees against staff |
| 208 | `GJ-2025-0033784` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Emil C. Blackbrook (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 209 | `GJ-2026-0044440` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Pavel N. Blackbrook (Quality inspector) as part of the full reconciliation of payees against staff |
| 210 | `GJ-2026-0044401` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kenji B. Thornstead (Production technician) as part of the full reconciliation of payees against staff |
| 211 | `GJ-2026-0044260` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Arjun V. Stanridge (Production technician) as part of the full reconciliation of payees against staff |
| 212 | `GJ-2026-0044319` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mateo H. Bradbrook (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 213 | `GJ-2026-0044461` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico W. Carrworth (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 214 | `GJ-2026-0044305` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tara W. Everson (Production technician) as part of the full reconciliation of payees against staff |
| 215 | `GJ-2026-0044371` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie M. Garwell (Quality inspector) as part of the full reconciliation of payees against staff |
| 216 | `GJ-2026-0044240` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia G. Garbrook (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 217 | `GJ-2025-0037498` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha N. Thornmore (Machine operator) as part of the full reconciliation of payees against staff |
| 218 | `GJ-2026-0044233` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Grace B. Elmwood (Machine operator) as part of the full reconciliation of payees against staff |
| 219 | `GJ-2026-0044448` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Alex T. Hartby (Machine operator) as part of the full reconciliation of payees against staff |
| 220 | `GJ-2026-0044217` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Felix C. Langwood (Machine operator) as part of the full reconciliation of payees against staff |
| 221 | `GJ-2026-0044365` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha K. Drayford (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 222 | `GJ-2026-0044221` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert E. Langman (Chief executive officer) as part of the full reconciliation of payees against staff |
| 223 | `GJ-2026-0044317` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Fatima K. Oakwick (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 224 | `GJ-2026-0044467` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kofi K. Pemfield (Machine operator) as part of the full reconciliation of payees against staff |
| 225 | `GJ-2026-0044303` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hannah T. Hartwell (Quality inspector) as part of the full reconciliation of payees against staff |
| 226 | `GJ-2026-0044484` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dana B. Northcombe (Process engineer) as part of the full reconciliation of payees against staff |
| 227 | `GJ-2026-0044422` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Odile E. Kesson (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 228 | `GJ-2026-0044234` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila C. Carrson (Machine operator) as part of the full reconciliation of payees against staff |
| 229 | `GJ-2026-0044195` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bruno Y. Winson (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 230 | `GJ-2026-0044191` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo R. Garwick (Planner) as part of the full reconciliation of payees against staff |
| 231 | `GJ-2026-0044407` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leslie V. Hartwick (Planner) as part of the full reconciliation of payees against staff |
| 232 | `GJ-2026-0044459` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ingrid R. Northley (Quality inspector) as part of the full reconciliation of payees against staff |
| 233 | `GJ-2026-0044450` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Omar C. Thornridge (Machine operator) as part of the full reconciliation of payees against staff |
| 234 | `GJ-2026-0044294` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Diego R. Oakmore (Process engineer) as part of the full reconciliation of payees against staff |
| 235 | `GJ-2026-0044384` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Yuki J. Marlwell (Production technician) as part of the full reconciliation of payees against staff |
| 236 | `GJ-2026-0044485` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Arjun D. Kesford (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 237 | `GJ-2026-0044318` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mei M. Marlson (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 238 | `GJ-2026-0044462` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Arjun D. Dunridge (Production technician) as part of the full reconciliation of payees against staff |
| 239 | `GJ-2026-0044277` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert J. Everwick (Production technician) as part of the full reconciliation of payees against staff |
| 240 | `GJ-2026-0044249` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila V. Northton (Production technician) as part of the full reconciliation of payees against staff |
| 241 | `GJ-2025-0012322` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Elena D. Halwood (Machine operator) as part of the full reconciliation of payees against staff |
| 242 | `GJ-2026-0044213` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie H. Ashton (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 243 | `GJ-2026-0044291` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Yuki C. Bradstead (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 244 | `GJ-2025-0037505` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nadia R. Ashwell (Quality inspector) as part of the full reconciliation of payees against staff |
| 245 | `GJ-2026-0044405` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kofi P. Pemley (Production technician) as part of the full reconciliation of payees against staff |
| 246 | `GJ-2026-0044190` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas P. Caldbrook (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 247 | `GJ-2026-0044470` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Esme Y. Hartman (Production technician) as part of the full reconciliation of payees against staff |
| 248 | `GJ-2026-0044257` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Chloe B. Fairridge (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 249 | `GJ-2026-0044320` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie P. Whitcombe (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 250 | `GJ-2025-0026250` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Signe B. Whitby (Production technician) as part of the full reconciliation of payees against staff |
| 251 | `GJ-2025-0033524` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Casey F. Greenmore (Machine operator) as part of the full reconciliation of payees against staff |
| 252 | `GJ-2026-0044457` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anton T. Keswell (Machine operator) as part of the full reconciliation of payees against staff |
| 253 | `GJ-2026-0044232` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico N. Merley (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 254 | `GJ-2026-0044193` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia R. Winridge (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 255 | `GJ-2026-0044351` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev S. Elmwood (Production technician) as part of the full reconciliation of payees against staff |
| 256 | `GJ-2026-0044472` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ivan N. Ashwood (Process engineer) as part of the full reconciliation of payees against staff |
| 257 | `GJ-2026-0044254` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo G. Faircombe (Production technician) as part of the full reconciliation of payees against staff |
| 258 | `GJ-2026-0044231` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mei D. Ashmore (Production technician) as part of the full reconciliation of payees against staff |
| 259 | `GJ-2026-0044278` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Odile K. Stockbrook (Machine operator) as part of the full reconciliation of payees against staff |
| 260 | `GJ-2025-0019320` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jordan K. Oakford (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 261 | `GJ-2026-0044486` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena A. Fenstead (Planner) as part of the full reconciliation of payees against staff |
| 262 | `GJ-2026-0044403` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mateo D. Garwick (Field service technician) as part of the full reconciliation of payees against staff |
| 263 | `GJ-2026-0044354` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Peter Y. Bradwell (Machine operator) as part of the full reconciliation of payees against staff |
| 264 | `GJ-2026-0044494` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Fatima W. Oakmore (Production technician) as part of the full reconciliation of payees against staff |
| 265 | `GJ-2026-0044488` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nadia Y. Halby (Production technician) as part of the full reconciliation of payees against staff |
| 266 | `GJ-2026-0044325` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ingrid H. Radford (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 267 | `GJ-2026-0044331` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Wei G. Elmby (Production technician) as part of the full reconciliation of payees against staff |
| 268 | `GJ-2026-0044252` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hannah F. Fairridge (Production technician) as part of the full reconciliation of payees against staff |
| 269 | `GJ-2026-0044408` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Idris T. Bexley (Production technician) as part of the full reconciliation of payees against staff |
| 270 | `GJ-2025-0008587` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Chloe B. Fenford (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 271 | `GJ-2026-0044409` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jordan A. Northford (Process engineer) as part of the full reconciliation of payees against staff |
| 272 | `GJ-2026-0044243` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Peter Y. Fenridge (Production technician) as part of the full reconciliation of payees against staff |
| 273 | `GJ-2026-0044339` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jonas C. Fairley (Machine operator) as part of the full reconciliation of payees against staff |
| 274 | `GJ-2026-0044378` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nadia M. Everbrook (Production technician) as part of the full reconciliation of payees against staff |
| 275 | `GJ-2026-0044361` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca C. Caldford (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 276 | `GJ-2026-0044421` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Odile C. Garley (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 277 | `GJ-2026-0044415` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ines L. Whitford (Machine operator) as part of the full reconciliation of payees against staff |
| 278 | `GJ-2026-0044295` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena N. Bexson (Planner) as part of the full reconciliation of payees against staff |
| 279 | `GJ-2026-0044215` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena Y. Ashford (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 280 | `GJ-2026-0044309` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tessa S. Oakford (Production technician) as part of the full reconciliation of payees against staff |
| 281 | `GJ-2026-0044200` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tara K. Winman (Quality inspector) as part of the full reconciliation of payees against staff |
| 282 | `GJ-2026-0044335` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas H. Everman (Machine operator) as part of the full reconciliation of payees against staff |
| 283 | `GJ-2025-0022877` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Emil H. Merworth (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 284 | `GJ-2025-0005482` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Petra A. Radmore (Quality inspector) as part of the full reconciliation of payees against staff |
| 285 | `GJ-2026-0044276` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kenji D. Blackman (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 286 | `GJ-2026-0044342` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Pavel A. Thornstead (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 287 | `GJ-2026-0044322` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Helen J. Marlstead (Machine operator) as part of the full reconciliation of payees against staff |
| 288 | `GJ-2026-0044290` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Oskar M. Winwood (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 289 | `GJ-2026-0044226` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert C. Garworth (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 290 | `GJ-2026-0044266` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Avery V. Northson (Process engineer) as part of the full reconciliation of payees against staff |
| 291 | `GJ-2026-0044327` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mei C. Blackfield (Production technician) as part of the full reconciliation of payees against staff |
| 292 | `GJ-2026-0044433` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha E. Carrmore (Machine operator) as part of the full reconciliation of payees against staff |
| 293 | `GJ-2026-0044324` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena P. Elmridge (Production technician) as part of the full reconciliation of payees against staff |
| 294 | `GJ-2026-0044182` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila W. Bexwell (Machine operator) as part of the full reconciliation of payees against staff |
| 295 | `GJ-2026-0044311` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo J. Winridge (Machine operator) as part of the full reconciliation of payees against staff |
| 296 | `GJ-2026-0044406` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jordan E. Carrwick (Quality inspector) as part of the full reconciliation of payees against staff |
| 297 | `GJ-2025-0029898` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Marcus N. Fairwick (Production technician) as part of the full reconciliation of payees against staff |
| 298 | `GJ-2026-0044238` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Ines E. Langridge (Machine operator) as part of the full reconciliation of payees against staff |
| 299 | `GJ-2025-0026375` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lucas H. Radfield (Production technician) as part of the full reconciliation of payees against staff |
| 300 | `GJ-2026-0044416` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Cyrus D. Langbrook (Machine operator) as part of the full reconciliation of payees against staff |
| 301 | `GJ-2026-0044404` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert E. Radford (Production technician) as part of the full reconciliation of payees against staff |
| 302 | `GJ-2026-0044269` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kofi L. Aldridge (Production technician) as part of the full reconciliation of payees against staff |
| 303 | `GJ-2026-0044481` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila P. Fairridge (Machine operator) as part of the full reconciliation of payees against staff |
| 304 | `GJ-2026-0044199` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Pavel V. Cromworth (Machine operator) as part of the full reconciliation of payees against staff |
| 305 | `GJ-2026-0044273` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia B. Radcombe (Machine operator) as part of the full reconciliation of payees against staff |
| 306 | `GJ-2026-0044328` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Elena S. Keswick (Production technician) as part of the full reconciliation of payees against staff |
| 307 | `GJ-2026-0044370` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Omar V. Aldson (Machine operator) as part of the full reconciliation of payees against staff |
| 308 | `GJ-2026-0044272` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo K. Radson (Machine operator) as part of the full reconciliation of payees against staff |
| 309 | `GJ-2026-0044460` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Marcus W. Stockwood (Production technician) as part of the full reconciliation of payees against staff |
| 310 | `GJ-2026-0044489` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas N. Blackstead (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 311 | `GJ-2026-0044306` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tariq S. Langford (Process engineer) as part of the full reconciliation of payees against staff |
| 312 | `GJ-2026-0044349` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha B. Blackman (Planner) as part of the full reconciliation of payees against staff |
| 313 | `GJ-2026-0044430` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Taylor P. Blackmore (Production technician) as part of the full reconciliation of payees against staff |
| 314 | `GJ-2026-0044379` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena N. Langman (Production technician) as part of the full reconciliation of payees against staff |
| 315 | `GJ-2026-0044336` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha Y. Keston (Quality inspector) as part of the full reconciliation of payees against staff |
| 316 | `GJ-2026-0044345` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie M. Wesman (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 317 | `GJ-2026-0044394` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Lena R. Northwell (Production technician) as part of the full reconciliation of payees against staff |
| 318 | `GJ-2026-0044348` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anya C. Greenton (Production technician) as part of the full reconciliation of payees against staff |
| 319 | `GJ-2026-0044515` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 320 | `GJ-2025-0026223` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Peter M. Dunwick (Quality inspector) as part of the full reconciliation of payees against staff |
| 321 | `GJ-2026-0044438` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anya J. Langman (Machine operator) as part of the full reconciliation of payees against staff |
| 322 | `GJ-2026-0044235` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Emil F. Winbrook (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 323 | `GJ-2025-0041419` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 324 | `GJ-2025-0040369` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 325 | `GJ-2026-0044387` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Amara N. Bexbrook (Production technician) as part of the full reconciliation of payees against staff |
| 326 | `GJ-2026-0044237` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Morgan D. Weswick (Machine operator) as part of the full reconciliation of payees against staff |
| 327 | `GJ-2026-0044860` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 328 | `GJ-2026-0044479` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Freya G. Greenford (Production technician) as part of the full reconciliation of payees against staff |
| 329 | `GJ-2026-0044262` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rahul F. Hartwood (Field service technician) as part of the full reconciliation of payees against staff |
| 330 | `GJ-2026-0044471` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kofi A. Marlridge (Process engineer) as part of the full reconciliation of payees against staff |
| 331 | `GJ-2026-0043912` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 332 | `GJ-2026-0044368` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Zara T. Everbrook (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 333 | `GJ-2026-0042875` | 1 | 10 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment |
| 334 | `GJ-2026-0044397` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Samuel W. Cromwood (Planner) as part of the full reconciliation of payees against staff |
| 335 | `GJ-2025-0033750` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nora D. Aldwell (Production technician) as part of the full reconciliation of payees against staff |
| 336 | `GJ-2025-0000085` | 1 | 15 | Verify purchase order requester, goods receipt, stores log and approval for a Zimgate Bearings LLC invoice |
| 337 | `GJ-2025-0029957` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Petra F. Aldford (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 338 | `GJ-2026-0044333` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert R. Dunworth (Machine operator) as part of the full reconciliation of payees against staff |
| 339 | `GJ-2026-0044297` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha C. Bradton (Machine operator) as part of the full reconciliation of payees against staff |
| 340 | `GJ-2026-0044230` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev D. Elmby (Machine operator) as part of the full reconciliation of payees against staff |
| 341 | `GJ-2025-0005564` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Amara Y. Pemson (Machine operator) as part of the full reconciliation of payees against staff |
| 342 | `GJ-2026-0044211` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Helen E. Garson (Machine operator) as part of the full reconciliation of payees against staff |
| 343 | `GJ-2025-0035078` | 1 | 12 | Verify sales order release, billing release override, dispatch record and contract for a goods invoice raised before shipment (prepared by the second AR specialist) |
| 344 | `GJ-2026-0044197` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas S. Whitbrook (Machine operator) as part of the full reconciliation of payees against staff |
| 345 | `GJ-2026-0044464` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila H. Kesmore (Production technician) as part of the full reconciliation of payees against staff |
| 346 | `GJ-2025-0022928` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico C. Evermore (Planner) as part of the full reconciliation of payees against staff |
| 347 | `GJ-2026-0044429` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Odile Y. Stanfield (Production technician) as part of the full reconciliation of payees against staff |
| 348 | `GJ-2025-0012243` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico F. Northley (Machine operator) as part of the full reconciliation of payees against staff |
| 349 | `GJ-2026-0044315` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Susan W. Bexwood (Production technician) as part of the full reconciliation of payees against staff |
| 350 | `GJ-2026-0044246` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Wei H. Ashson (Process engineer) as part of the full reconciliation of payees against staff |
| 351 | `GJ-2026-0044402` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tara K. Drayfield (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 352 | `GJ-2026-0044412` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev Y. Ashby (Machine operator) as part of the full reconciliation of payees against staff |
| 353 | `GJ-2026-0044398` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anton C. Bexmore (Process engineer) as part of the full reconciliation of payees against staff |
| 354 | `GJ-2026-0044253` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila Y. Stanman (Machine operator) as part of the full reconciliation of payees against staff |
| 355 | `GJ-2026-0044283` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tariq P. Halwood (Machine operator) as part of the full reconciliation of payees against staff |
| 356 | `GJ-2026-0044360` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Victor B. Bexwell (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 357 | `GJ-2026-0044224` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jude F. Fairmore (Quality inspector) as part of the full reconciliation of payees against staff |
| 358 | `GJ-2026-0044483` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Clara A. Greencombe (Planner) as part of the full reconciliation of payees against staff |
| 359 | `GJ-2026-0044256` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mei G. Drayford (Field service technician) as part of the full reconciliation of payees against staff |
| 360 | `GJ-2026-0044359` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jude C. Aldstead (Production technician) as part of the full reconciliation of payees against staff |
| 361 | `GJ-2026-0044441` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca G. Whitstead (Production technician) as part of the full reconciliation of payees against staff |
| 362 | `GJ-2026-0044298` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tara K. Northford (Production technician) as part of the full reconciliation of payees against staff |
| 363 | `GJ-2026-0043751` | 1 | 10 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Yarmont Belt Resources LLC |
| 364 | `GJ-2025-0037613` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Zara V. Garworth (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 365 | `GJ-2025-0036102` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Braxham Metals Inc |
| 366 | `GJ-2026-0044442` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mateo Y. Thornley (Chief financial officer) as part of the full reconciliation of payees against staff |
| 367 | `GJ-2026-0044187` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rafael J. Halson (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 368 | `GJ-2026-0044783` | 1 | 10 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Pellway Mining Consortium Corp |
| 369 | `GJ-2026-0044451` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tariq N. Hartton (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 370 | `GJ-2026-0044477` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Riley M. Elmstead (Machine operator) as part of the full reconciliation of payees against staff |
| 371 | `GJ-2025-0038949` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Havstone Extraction Inc |
| 372 | `GJ-2026-0044198` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Oskar A. Elmby (Quality inspector) as part of the full reconciliation of payees against staff |
| 373 | `GJ-2025-0036034` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Selford Deep Space Mining Ltd |
| 374 | `GJ-2026-0044449` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tara T. Langstead (Production technician) as part of the full reconciliation of payees against staff |
| 375 | `GJ-2026-0044287` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Emil P. Northton (Production technician) as part of the full reconciliation of payees against staff |
| 376 | `GJ-2025-0037884` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Zenmill Minerals Ltd |
| 377 | `GJ-2026-0044437` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Diego L. Carrson (Process engineer) as part of the full reconciliation of payees against staff |
| 378 | `GJ-2025-0035690` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Wexstone Extraction Corp |
| 379 | `GJ-2026-0044476` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Felix F. Aldman (Production technician) as part of the full reconciliation of payees against staff |
| 380 | `GJ-2026-0044473` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Avery D. Aldbrook (Production technician) as part of the full reconciliation of payees against staff |
| 381 | `GJ-2025-0039396` | 1 | 12 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Zimbrook Belt Resources Ltd |
| 382 | `GJ-2026-0044413` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn P. Kesley (Process engineer) as part of the full reconciliation of payees against staff |
| 383 | `GJ-2026-0043756` | 1 | 10 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Merrmere Deep Space Mining LLC |
| 384 | `GJ-2026-0044390` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bruno C. Aldwell (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 385 | `GJ-2026-0043705` | 1 | 10 | Verify the advance billing contract term, billing release override and dispatch for a goods invoice raised before shipment to Belwell Belt Resources LLC |
| 386 | `GJ-2026-0044346` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nora B. Halton (Planner) as part of the full reconciliation of payees against staff |
| 387 | `GJ-2026-0044366` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Laura C. Crommore (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 388 | `GJ-2026-0044388` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leslie V. Keswick (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 389 | `GJ-2026-0044220` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Freya S. Blackcombe (Planner) as part of the full reconciliation of payees against staff |
| 390 | `GJ-2025-0019562` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Emil V. Fenridge (Planner) as part of the full reconciliation of payees against staff |
| 391 | `GJ-2026-0044216` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha Y. Greenmore (Production technician) as part of the full reconciliation of payees against staff |
| 392 | `GJ-2026-0044367` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Kenji H. Stanman (Process engineer) as part of the full reconciliation of payees against staff |
| 393 | `GJ-2026-0044219` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Yuki L. Halwood (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 394 | `GJ-2026-0044337` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia W. Carrby (Machine operator) as part of the full reconciliation of payees against staff |
| 395 | `GJ-2026-0044431` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia C. Carrton (Planner) as part of the full reconciliation of payees against staff |
| 396 | `GJ-2026-0044302` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leila Y. Fairley (Machine operator) as part of the full reconciliation of payees against staff |
| 397 | `GJ-2026-0044375` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Amara S. Cromley (Test and qualification engineer) as part of the full reconciliation of payees against staff |
| 398 | `GJ-2026-0044417` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Freya B. Winley (Production technician) as part of the full reconciliation of payees against staff |
| 399 | `GJ-2026-0044186` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Omar W. Stockridge (Machine operator) as part of the full reconciliation of payees against staff |
| 400 | `GJ-2026-0044475` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jamie M. Dunman (Planner) as part of the full reconciliation of payees against staff |
| 401 | `GJ-2026-0044443` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas K. Aldwood (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 402 | `GJ-2026-0044214` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hannah B. Halstead (Machine operator) as part of the full reconciliation of payees against staff |
| 403 | `GJ-2026-0044419` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Riley A. Draymore (Process engineer) as part of the full reconciliation of payees against staff |
| 404 | `GJ-2026-0044432` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Susan J. Dunworth (Production technician) as part of the full reconciliation of payees against staff |
| 405 | `GJ-2026-0044376` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila L. Northford (Quality inspector) as part of the full reconciliation of payees against staff |
| 406 | `GJ-2026-0044436` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo H. Everridge (Process engineer) as part of the full reconciliation of payees against staff |
| 407 | `GJ-2026-0044493` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Marcus E. Elmton (Process engineer) as part of the full reconciliation of payees against staff |
| 408 | `GJ-2026-0044385` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca T. Elmbrook (Quality inspector) as part of the full reconciliation of payees against staff |
| 409 | `GJ-2026-0044490` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rahul L. Draywell (Machine operator) as part of the full reconciliation of payees against staff |
| 410 | `GJ-2025-0029977` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila A. Dunby (Machine operator) as part of the full reconciliation of payees against staff |
| 411 | `GJ-2026-0044267` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anya W. Ashby (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 412 | `GJ-2026-0044183` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Yuki Y. Blackford (Machine operator) as part of the full reconciliation of payees against staff |
| 413 | `GJ-2026-0044414` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Fatima L. Fenstead (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 414 | `GJ-2026-0044491` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca N. Greenridge (Production technician) as part of the full reconciliation of payees against staff |
| 415 | `GJ-2026-0044455` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Yuki V. Draywick (Process engineer) as part of the full reconciliation of payees against staff |
| 416 | `GJ-2026-0044439` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Quinn G. Aldwell (Production technician) as part of the full reconciliation of payees against staff |
| 417 | `GJ-2026-0044206` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rahul T. Drayworth (Production technician) as part of the full reconciliation of payees against staff |
| 418 | `GJ-2026-0044469` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico B. Drayby (Planner) as part of the full reconciliation of payees against staff |
| 419 | `GJ-2026-0044304` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Bianca E. Dunwell (Production technician) as part of the full reconciliation of payees against staff |
| 420 | `GJ-2026-0044435` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tariq N. Wesridge (Machine operator) as part of the full reconciliation of payees against staff |
| 421 | `GJ-2026-0044261` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Andre F. Langfield (Production technician) as part of the full reconciliation of payees against staff |
| 422 | `GJ-2026-0044428` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo K. Whitworth (Production technician) as part of the full reconciliation of payees against staff |
| 423 | `GJ-2026-0044180` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Susan G. Fenwell (Machine operator) as part of the full reconciliation of payees against staff |
| 424 | `GJ-2026-0044189` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Aisha N. Wesby (Machine operator) as part of the full reconciliation of payees against staff |
| 425 | `GJ-2026-0044468` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Priya M. Fenwood (Machine operator) as part of the full reconciliation of payees against staff |
| 426 | `GJ-2026-0044338` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tomas S. Everton (Production technician) as part of the full reconciliation of payees against staff |
| 427 | `GJ-2026-0044316` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Grace P. Fenman (Production technician) as part of the full reconciliation of payees against staff |
| 428 | `GJ-2026-0044343` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Cyrus W. Merby (Machine operator) as part of the full reconciliation of payees against staff |
| 429 | `GJ-2026-0044454` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tessa D. Thornworth (Production technician) as part of the full reconciliation of payees against staff |
| 430 | `GJ-2025-0008491` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Mila F. Bradton (Field service technician) as part of the full reconciliation of payees against staff |
| 431 | `GJ-2026-0044369` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Arjun K. Everley (Machine operator) as part of the full reconciliation of payees against staff |
| 432 | `GJ-2026-0044392` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Victor B. Draycombe (Machine operator) as part of the full reconciliation of payees against staff |
| 433 | `GJ-2026-0044301` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nico J. Draywood (Production technician) as part of the full reconciliation of payees against staff |
| 434 | `GJ-2025-0022886` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Chloe A. Oakworth (Machine operator) as part of the full reconciliation of payees against staff |
| 435 | `GJ-2026-0044496` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Jonas G. Aldcombe (Process engineer) as part of the full reconciliation of payees against staff |
| 436 | `GJ-2026-0044308` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Amara K. Northmore (Planner) as part of the full reconciliation of payees against staff |
| 437 | `GJ-2026-0044424` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Robert S. Langridge (Production technician) as part of the full reconciliation of payees against staff |
| 438 | `GJ-2026-0044334` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Casey C. Bradley (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 439 | `GJ-2026-0044281` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Hugo A. Merwell (Production technician) as part of the full reconciliation of payees against staff |
| 440 | `GJ-2026-0044355` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Morgan A. Garley (Machine operator) as part of the full reconciliation of payees against staff |
| 441 | `GJ-2026-0044595` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Varview Vacuum Chambers LLC as part of the full reconciliation of suppliers against staff and their households |
| 442 | `GJ-2026-0044228` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Felix L. Elmmore (Planner) as part of the full reconciliation of payees against staff |
| 443 | `GJ-2026-0044326` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dev P. Aldridge (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 444 | `GJ-2026-0043890` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskbridge Freight Co as part of the full reconciliation of suppliers against staff and their households |
| 445 | `GJ-2026-0044434` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Diego P. Greenwell (Production technician) as part of the full reconciliation of payees against staff |
| 446 | `GJ-2026-0044453` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Sofia A. Langwick (Production technician) as part of the full reconciliation of payees against staff |
| 447 | `GJ-2026-0042304` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quixport Test Rigs Ltd as part of the full reconciliation of suppliers against staff and their households |
| 448 | `GJ-2026-0044314` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Nora L. Fenfield (Quality inspector) as part of the full reconciliation of payees against staff |
| 449 | `GJ-2026-0044352` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Anton D. Everby (Machine operator) as part of the full reconciliation of payees against staff |
| 450 | `GJ-2026-0044194` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Rafael G. Blackwood (Production technician) as part of the full reconciliation of payees against staff |
| 451 | `GJ-2026-0043667` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexhaven Cleaning LLC as part of the full reconciliation of suppliers against staff and their households |
| 452 | `GJ-2026-0044236` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Tessa D. Wescombe (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 453 | `GJ-2026-0043632` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenmont Facilities Co as part of the full reconciliation of suppliers against staff and their households |
| 454 | `GJ-2026-0044420` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Dana F. Kesridge (Machine operator) as part of the full reconciliation of payees against staff |
| 455 | `GJ-2026-0044265` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Victor M. Thornridge (Machine operator) as part of the full reconciliation of payees against staff |
| 456 | `GJ-2025-0037761` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monburn Machine Tools LLC as part of the full reconciliation of suppliers against staff and their households |
| 457 | `GJ-2026-0044374` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Morgan J. Halwood (Maintenance engineer) as part of the full reconciliation of payees against staff |
| 458 | `GJ-2025-0022938` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Leslie E. Bradwell (Machine operator) as part of the full reconciliation of payees against staff |
| 459 | `GJ-2026-0043891` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskport Vacuum Chambers Inc as part of the full reconciliation of suppliers against staff and their households |
| 460 | `GJ-2026-0044458` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Esme Y. Pemley (Planner) as part of the full reconciliation of payees against staff |
| 461 | `GJ-2026-0044344` | 1 | 9 | Verify payroll account, account holder, household and bank detail changes in the personnel file of Petra T. Stanworth (Mission-integration specialist) as part of the full reconciliation of payees against staff |
| 462 | `GJ-2026-0043279` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorbar Machine Tools Ltd as part of the full reconciliation of suppliers against staff and their households |
| 463 | `GJ-2025-0031346` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravcrest Machine Tools Ltd as part of the full reconciliation of suppliers against staff and their households |
| 464 | `GJ-2026-0042393` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estview Alloys Co as part of the full reconciliation of suppliers against staff and their households |
| 465 | `GJ-2025-0039926` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Holstone Machine Tools LLC as part of the full reconciliation of suppliers against staff and their households |
| 466 | `GJ-2025-0036657` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dormill Vacuum Chambers Ltd as part of the full reconciliation of suppliers against staff and their households |
| 467 | `GJ-2025-0041640` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Rinhaven Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 468 | `GJ-2025-0033991` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Yarwick Test Rigs Co as part of the full reconciliation of suppliers against staff and their households |
| 469 | `GJ-2026-0043286` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Arbhaven Radiation Electronics LLC as part of the full reconciliation of suppliers against staff and their households |
| 470 | `GJ-2025-0041595` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Galdale Machine Tools LLC as part of the full reconciliation of suppliers against staff and their households |
| 471 | `GJ-2026-0045017` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lorington Radiation Electronics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 472 | `GJ-2025-0040673` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havford Security Inc as part of the full reconciliation of suppliers against staff and their households |
| 473 | `GJ-2026-0044629` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Holport Energy Ltd as part of the full reconciliation of suppliers against staff and their households |
| 474 | `GJ-2026-0044639` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belford Actuators Inc as part of the full reconciliation of suppliers against staff and their households |
| 475 | `GJ-2025-0034983` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenhaven Machine Tools Co as part of the full reconciliation of suppliers against staff and their households |
| 476 | `GJ-2026-0043282` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilside Fasteners Ltd as part of the full reconciliation of suppliers against staff and their households |
| 477 | `GJ-2025-0038855` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxmere Test Rigs Ltd as part of the full reconciliation of suppliers against staff and their households |
| 478 | `GJ-2025-0034300` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Junford Castings LLC as part of the full reconciliation of suppliers against staff and their households |
| 479 | `GJ-2026-0043877` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenside Legal Services Corp as part of the full reconciliation of suppliers against staff and their households |
| 480 | `GJ-2025-0040287` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Nevstone Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 481 | `GJ-2026-0042566` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilvard Actuators LLC as part of the full reconciliation of suppliers against staff and their households |
| 482 | `GJ-2026-0042342` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estshire Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 483 | `GJ-2026-0045010` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ostiton Seals Inc as part of the full reconciliation of suppliers against staff and their households |
| 484 | `GJ-2026-0043293` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lumhaven Cleaning Co as part of the full reconciliation of suppliers against staff and their households |
| 485 | `GJ-2026-0045009` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zimland Optics Corp as part of the full reconciliation of suppliers against staff and their households |
| 486 | `GJ-2025-0039960` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kelridge Test Labs Inc as part of the full reconciliation of suppliers against staff and their households |
| 487 | `GJ-2026-0042356` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Elkmark Staffing Inc as part of the full reconciliation of suppliers against staff and their households |
| 488 | `GJ-2025-0038879` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lumiton Power Systems Corp as part of the full reconciliation of suppliers against staff and their households |
| 489 | `GJ-2025-0029409` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravley Automation LLC as part of the full reconciliation of suppliers against staff and their households |
| 490 | `GJ-2026-0043000` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Elkham Castings LLC as part of the full reconciliation of suppliers against staff and their households |
| 491 | `GJ-2025-0040682` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorford Facilities Co as part of the full reconciliation of suppliers against staff and their households |
| 492 | `GJ-2026-0042571` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellhaven Actuators LLC as part of the full reconciliation of suppliers against staff and their households |
| 493 | `GJ-2026-0043861` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Paxcrest Legal Services Inc as part of the full reconciliation of suppliers against staff and their households |
| 494 | `GJ-2025-0037804` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Orlwell Security Corp as part of the full reconciliation of suppliers against staff and their households |
| 495 | `GJ-2025-0038497` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxford Propellant Systems Corp as part of the full reconciliation of suppliers against staff and their households |
| 496 | `GJ-2026-0042386` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zimshire Staffing Inc as part of the full reconciliation of suppliers against staff and their households |
| 497 | `GJ-2025-0033996` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quormere Optics Inc as part of the full reconciliation of suppliers against staff and their households |
| 498 | `GJ-2026-0043686` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxley Insurance Brokers Co as part of the full reconciliation of suppliers against staff and their households |
| 499 | `GJ-2026-0045011` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estway Radiation Electronics Inc as part of the full reconciliation of suppliers against staff and their households |
| 500 | `GJ-2026-0043277` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Cormere Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 501 | `GJ-2025-0041638` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lorside Legal Services Co as part of the full reconciliation of suppliers against staff and their households |
| 502 | `GJ-2026-0043679` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quixwell Actuators Corp as part of the full reconciliation of suppliers against staff and their households |
| 503 | `GJ-2025-0036866` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dorham Staffing LLC as part of the full reconciliation of suppliers against staff and their households |
| 504 | `GJ-2026-0044633` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Northmill Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 505 | `GJ-2026-0044969` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenwick Facilities Ltd as part of the full reconciliation of suppliers against staff and their households |
| 506 | `GJ-2026-0043887` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ulwell Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 507 | `GJ-2026-0043652` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Northiton Launch Brokers Corp as part of the full reconciliation of suppliers against staff and their households |
| 508 | `GJ-2026-0044614` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Varbrook Test Rigs LLC as part of the full reconciliation of suppliers against staff and their households |
| 509 | `GJ-2026-0043886` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Pellmont Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 510 | `GJ-2025-0041625` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Falcrest Machine Tools Co as part of the full reconciliation of suppliers against staff and their households |
| 511 | `GJ-2026-0044642` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kelridge Radiation Electronics Co as part of the full reconciliation of suppliers against staff and their households |
| 512 | `GJ-2026-0044983` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenstone Energy Corp as part of the full reconciliation of suppliers against staff and their households |
| 513 | `GJ-2025-0040695` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quixbrook Test Rigs Inc as part of the full reconciliation of suppliers against staff and their households |
| 514 | `GJ-2026-0043677` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lorford Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 515 | `GJ-2026-0044976` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Norcrest Cleaning Co as part of the full reconciliation of suppliers against staff and their households |
| 516 | `GJ-2026-0043691` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ostmill Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 517 | `GJ-2026-0044627` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Paxgate Launch Brokers LLC as part of the full reconciliation of suppliers against staff and their households |
| 518 | `GJ-2026-0044638` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravridge Propellant Systems Ltd as part of the full reconciliation of suppliers against staff and their households |
| 519 | `GJ-2026-0043639` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Selvard Consulting Co as part of the full reconciliation of suppliers against staff and their households |
| 520 | `GJ-2026-0043657` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Fenridge Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 521 | `GJ-2026-0043885` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havvard Composites Inc as part of the full reconciliation of suppliers against staff and their households |
| 522 | `GJ-2026-0044988` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havburn Freight LLC as part of the full reconciliation of suppliers against staff and their households |
| 523 | `GJ-2026-0042366` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexford Bearings Co as part of the full reconciliation of suppliers against staff and their households |
| 524 | `GJ-2026-0044987` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belmont Cleaning Ltd as part of the full reconciliation of suppliers against staff and their households |
| 525 | `GJ-2026-0042999` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Vexshire Fasteners Co as part of the full reconciliation of suppliers against staff and their households |
| 526 | `GJ-2026-0042331` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravgate Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 527 | `GJ-2026-0043258` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellport Staffing Inc as part of the full reconciliation of suppliers against staff and their households |
| 528 | `GJ-2025-0040692` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ternvard Fasteners Inc as part of the full reconciliation of suppliers against staff and their households |
| 529 | `GJ-2026-0042320` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilside Facilities Co as part of the full reconciliation of suppliers against staff and their households |
| 530 | `GJ-2026-0043870` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ulmark Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 531 | `GJ-2026-0042962` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belham Cleaning LLC as part of the full reconciliation of suppliers against staff and their households |
| 532 | `GJ-2026-0045015` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravford Power Systems Co as part of the full reconciliation of suppliers against staff and their households |
| 533 | `GJ-2026-0042391` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estington Legal Services LLC as part of the full reconciliation of suppliers against staff and their households |
| 534 | `GJ-2026-0042547` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Vexway Freight LLC as part of the full reconciliation of suppliers against staff and their households |
| 535 | `GJ-2025-0038866` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxley Bearings Co as part of the full reconciliation of suppliers against staff and their households |
| 536 | `GJ-2026-0043290` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quorport Consulting Inc as part of the full reconciliation of suppliers against staff and their households |
| 537 | `GJ-2026-0043879` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Nevmont Fasteners Corp as part of the full reconciliation of suppliers against staff and their households |
| 538 | `GJ-2025-0038474` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Cormere Cleaning Ltd as part of the full reconciliation of suppliers against staff and their households |
| 539 | `GJ-2025-0039951` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellbridge Fasteners LLC as part of the full reconciliation of suppliers against staff and their households |
| 540 | `GJ-2026-0044998` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lorview Cleaning Co as part of the full reconciliation of suppliers against staff and their households |
| 541 | `GJ-2025-0038502` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Cammill Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 542 | `GJ-2026-0044990` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estiton Consulting Inc as part of the full reconciliation of suppliers against staff and their households |
| 543 | `GJ-2026-0043664` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ostmark Cleaning LLC as part of the full reconciliation of suppliers against staff and their households |
| 544 | `GJ-2026-0042994` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Osthaven Actuators LLC as part of the full reconciliation of suppliers against staff and their households |
| 545 | `GJ-2026-0042969` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Merrmark Security Co as part of the full reconciliation of suppliers against staff and their households |
| 546 | `GJ-2026-0043685` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilpoint Actuators Co as part of the full reconciliation of suppliers against staff and their households |
| 547 | `GJ-2026-0043676` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellgate Cleaning Co as part of the full reconciliation of suppliers against staff and their households |
| 548 | `GJ-2026-0044989` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Merrstone Cleaning Inc as part of the full reconciliation of suppliers against staff and their households |
| 549 | `GJ-2026-0044643` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Camdale Composites LLC as part of the full reconciliation of suppliers against staff and their households |
| 550 | `GJ-2025-0036854` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Galbridge Facilities Co as part of the full reconciliation of suppliers against staff and their households |
| 551 | `GJ-2026-0043687` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Coriton Seals Ltd as part of the full reconciliation of suppliers against staff and their households |
| 552 | `GJ-2026-0042560` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Rinmere Consulting Co as part of the full reconciliation of suppliers against staff and their households |
| 553 | `GJ-2026-0042545` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorfield Launch Brokers Inc as part of the full reconciliation of suppliers against staff and their households |
| 554 | `GJ-2026-0042555` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorport Propellant Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 555 | `GJ-2026-0042043` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Selmill Laboratories, not in the supplier list |
| 556 | `GJ-2026-0042328` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexmont Freight Co as part of the full reconciliation of suppliers against staff and their households |
| 557 | `GJ-2026-0042569` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Paxmill Composites Ltd as part of the full reconciliation of suppliers against staff and their households |
| 558 | `GJ-2025-0014214` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Kelvard Leasing, not in the supplier list |
| 559 | `GJ-2026-0045013` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Galmark Freight Ltd as part of the full reconciliation of suppliers against staff and their households |
| 560 | `GJ-2025-0039355` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Arbhaven Translations, not in the supplier list |
| 561 | `GJ-2026-0044637` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lumway Power Systems Corp as part of the full reconciliation of suppliers against staff and their households |
| 562 | `GJ-2026-0044647` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dorfield Freight LLC as part of the full reconciliation of suppliers against staff and their households |
| 563 | `GJ-2025-0025135` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ixham Valuers, not in the supplier list |
| 564 | `GJ-2026-0043287` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monpoint Propellant Systems Ltd as part of the full reconciliation of suppliers against staff and their households |
| 565 | `GJ-2026-0042986` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellridge Software Inc as part of the full reconciliation of suppliers against staff and their households |
| 566 | `GJ-2025-0027752` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Wexport Studio, not in the supplier list |
| 567 | `GJ-2025-0041644` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexley Consulting Co as part of the full reconciliation of suppliers against staff and their households |
| 568 | `GJ-2025-0008223` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ixington Surveyors, not in the supplier list |
| 569 | `GJ-2025-0041637` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lorland Castings LLC as part of the full reconciliation of suppliers against staff and their households |
| 570 | `GJ-2026-0043288` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskfield Staffing Inc as part of the full reconciliation of suppliers against staff and their households |
| 571 | `GJ-2025-0037258` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Lorgate Research, not in the supplier list |
| 572 | `GJ-2025-0041623` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilington Optics LLC as part of the full reconciliation of suppliers against staff and their households |
| 573 | `GJ-2026-0044626` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havwood Launch Brokers LLC as part of the full reconciliation of suppliers against staff and their households |
| 574 | `GJ-2025-0034491` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Coriton Laboratories, not in the supplier list |
| 575 | `GJ-2026-0042557` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Torway Bearings LLC as part of the full reconciliation of suppliers against staff and their households |
| 576 | `GJ-2026-0044649` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quixwell Legal Services Corp as part of the full reconciliation of suppliers against staff and their households |
| 577 | `GJ-2025-0018325` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Marridge Valuers, not in the supplier list |
| 578 | `GJ-2026-0043882` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Norington Consulting LLC as part of the full reconciliation of suppliers against staff and their households |
| 579 | `GJ-2025-0014093` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Orlport Capital, not in the supplier list |
| 580 | `GJ-2026-0045004` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ixbridge Optics LLC as part of the full reconciliation of suppliers against staff and their households |
| 581 | `GJ-2025-0011537` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Elkgate Estates, not in the supplier list |
| 582 | `GJ-2026-0043873` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dellway Legal Services Ltd as part of the full reconciliation of suppliers against staff and their households |
| 583 | `GJ-2026-0043682` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monside Fasteners Co as part of the full reconciliation of suppliers against staff and their households |
| 584 | `GJ-2025-0040534` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Tormark Advisors, not in the supplier list |
| 585 | `GJ-2026-0044999` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilbridge Freight Corp as part of the full reconciliation of suppliers against staff and their households |
| 586 | `GJ-2025-0041628` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ternport Composites Co as part of the full reconciliation of suppliers against staff and their households |
| 587 | `GJ-2025-0008972` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Grenington Leasing, not in the supplier list |
| 588 | `GJ-2026-0042397` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Galcliff Facilities Ltd as part of the full reconciliation of suppliers against staff and their households |
| 589 | `GJ-2025-0024781` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Iskstone Planning, not in the supplier list |
| 590 | `GJ-2026-0042978` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskmont Software Ltd as part of the full reconciliation of suppliers against staff and their households |
| 591 | `GJ-2026-0042389` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jundale Power Systems Ltd as part of the full reconciliation of suppliers against staff and their households |
| 592 | `GJ-2025-0021453` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Northland Holdings, not in the supplier list |
| 593 | `GJ-2026-0043275` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorway Launch Brokers Co as part of the full reconciliation of suppliers against staff and their households |
| 594 | `GJ-2026-0045003` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zenford Fasteners LLC as part of the full reconciliation of suppliers against staff and their households |
| 595 | `GJ-2025-0037690` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Paxley Advisors, not in the supplier list |
| 596 | `GJ-2026-0043888` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havbar Staffing Co as part of the full reconciliation of suppliers against staff and their households |
| 597 | `GJ-2025-0028417` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Yarington Laboratories, not in the supplier list |
| 598 | `GJ-2026-0043004` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenwell Radiation Electronics Co as part of the full reconciliation of suppliers against staff and their households |
| 599 | `GJ-2026-0045000` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Falbrook Test Labs Inc as part of the full reconciliation of suppliers against staff and their households |
| 600 | `GJ-2026-0042757` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Elkham Capital, not in the supplier list |
| 601 | `GJ-2026-0043871` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Moncliff Cleaning Ltd as part of the full reconciliation of suppliers against staff and their households |
| 602 | `GJ-2026-0043878` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belwell Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 603 | `GJ-2025-0017266` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Rindale Associates, not in the supplier list |
| 604 | `GJ-2026-0044650` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Elkridge Staffing LLC as part of the full reconciliation of suppliers against staff and their households |
| 605 | `GJ-2025-0039964` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kelmere Radiation Electronics Co as part of the full reconciliation of suppliers against staff and their households |
| 606 | `GJ-2025-0017356` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Jorridge Ventures, not in the supplier list |
| 607 | `GJ-2026-0043660` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monstone Software LLC as part of the full reconciliation of suppliers against staff and their households |
| 608 | `GJ-2026-0043456` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Elkmont Planning, not in the supplier list |
| 609 | `GJ-2026-0045008` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monwick Actuators LLC as part of the full reconciliation of suppliers against staff and their households |
| 610 | `GJ-2026-0043674` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monwick Staffing Co as part of the full reconciliation of suppliers against staff and their households |
| 611 | `GJ-2025-0020662` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Belmont Associates, not in the supplier list |
| 612 | `GJ-2026-0042988` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Alderford Optics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 613 | `GJ-2025-0039585` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Yarmere Insurance Brokers LLC as part of the full reconciliation of suppliers against staff and their households |
| 614 | `GJ-2025-0009424` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ixiton Trading, not in the supplier list |
| 615 | `GJ-2025-0039944` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Arbcrest Consulting LLC as part of the full reconciliation of suppliers against staff and their households |
| 616 | `GJ-2026-0043002` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexfield Actuators Corp as part of the full reconciliation of suppliers against staff and their households |
| 617 | `GJ-2025-0018664` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Junburn Ventures, not in the supplier list |
| 618 | `GJ-2025-0032409` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Camwick Energy Ltd as part of the full reconciliation of suppliers against staff and their households |
| 619 | `GJ-2025-0039364` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Raviton Partners, not in the supplier list |
| 620 | `GJ-2026-0042394` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskmill Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 621 | `GJ-2026-0043893` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxgate Energy Corp as part of the full reconciliation of suppliers against staff and their households |
| 622 | `GJ-2025-0030454` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Orlview Ventures, not in the supplier list |
| 623 | `GJ-2026-0043884` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havfield Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 624 | `GJ-2026-0044619` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Selridge Energy Corp as part of the full reconciliation of suppliers against staff and their households |
| 625 | `GJ-2025-0010559` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Corfield Analytics, not in the supplier list |
| 626 | `GJ-2026-0042398` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Juncrest Facilities Co as part of the full reconciliation of suppliers against staff and their households |
| 627 | `GJ-2025-0032308` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Arbiton Surveyors, not in the supplier list |
| 628 | `GJ-2026-0045012` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Aldervard Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 629 | `GJ-2026-0042364` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ostview Software Ltd as part of the full reconciliation of suppliers against staff and their households |
| 630 | `GJ-2025-0008930` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Monland Valuers, not in the supplier list |
| 631 | `GJ-2026-0043880` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Killey Bearings LLC as part of the full reconciliation of suppliers against staff and their households |
| 632 | `GJ-2026-0044630` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monland Test Labs Co as part of the full reconciliation of suppliers against staff and their households |
| 633 | `GJ-2025-0008896` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Moncrest Capital, not in the supplier list |
| 634 | `GJ-2026-0042343` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Junington Castings Ltd as part of the full reconciliation of suppliers against staff and their households |
| 635 | `GJ-2026-0045065` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Kilbar Agency, not in the supplier list |
| 636 | `GJ-2026-0043675` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havbridge Insurance Brokers Inc as part of the full reconciliation of suppliers against staff and their households |
| 637 | `GJ-2025-0027940` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Holside Surveyors, not in the supplier list |
| 638 | `GJ-2026-0045018` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belmere Freight LLC as part of the full reconciliation of suppliers against staff and their households |
| 639 | `GJ-2026-0043269` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zenbridge Castings Corp as part of the full reconciliation of suppliers against staff and their households |
| 640 | `GJ-2025-0039734` | 1 | 8 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Monland Estates, not in the supplier list |
| 641 | `GJ-2025-0021999` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lumway Cleaning LLC as part of the full reconciliation of suppliers against staff and their households |
| 642 | `GJ-2026-0044631` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havham Seals Inc as part of the full reconciliation of suppliers against staff and their households |
| 643 | `GJ-2025-0016862` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Dorcrest Counsel, not in the supplier list |
| 644 | `GJ-2026-0043684` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quormont Consulting Corp as part of the full reconciliation of suppliers against staff and their households |
| 645 | `GJ-2026-0044624` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexhaven Optics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 646 | `GJ-2025-0019297` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Kelridge Partners, not in the supplier list |
| 647 | `GJ-2025-0039591` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havmark Test Labs Ltd as part of the full reconciliation of suppliers against staff and their households |
| 648 | `GJ-2025-0028101` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Junham Ventures, not in the supplier list |
| 649 | `GJ-2026-0043690` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dorway Propellant Systems Inc as part of the full reconciliation of suppliers against staff and their households |
| 650 | `GJ-2026-0043875` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxhaven Thermal Materials Inc as part of the full reconciliation of suppliers against staff and their households |
| 651 | `GJ-2025-0032707` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Belwell Architects, not in the supplier list |
| 652 | `GJ-2026-0044597` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Junbar Optics LLC as part of the full reconciliation of suppliers against staff and their households |
| 653 | `GJ-2026-0044618` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Varpoint Radiation Electronics Inc as part of the full reconciliation of suppliers against staff and their households |
| 654 | `GJ-2025-0029328` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Galiton Architects, not in the supplier list |
| 655 | `GJ-2026-0044979` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Iskiton Propellant Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 656 | `GJ-2026-0042365` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Camwell Fasteners Co as part of the full reconciliation of suppliers against staff and their households |
| 657 | `GJ-2025-0031929` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ostington Holdings, not in the supplier list |
| 658 | `GJ-2026-0044602` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Fenshire Seals Ltd as part of the full reconciliation of suppliers against staff and their households |
| 659 | `GJ-2026-0043011` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ixgate Recruitment, not in the supplier list |
| 660 | `GJ-2026-0044994` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Falbrook Composites LLC as part of the full reconciliation of suppliers against staff and their households |
| 661 | `GJ-2026-0044991` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Cambridge Alloys Ltd as part of the full reconciliation of suppliers against staff and their households |
| 662 | `GJ-2025-0006933` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Yarfield Trading, not in the supplier list |
| 663 | `GJ-2026-0044995` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Esthaven Propellant Systems Co as part of the full reconciliation of suppliers against staff and their households |
| 664 | `GJ-2026-0042562` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Holfield Thermal Materials Inc as part of the full reconciliation of suppliers against staff and their households |
| 665 | `GJ-2025-0035096` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Northmill Surveyors, not in the supplier list |
| 666 | `GJ-2026-0044622` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Pellbar Power Systems Ltd as part of the full reconciliation of suppliers against staff and their households |
| 667 | `GJ-2025-0032477` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Holridge Estates, not in the supplier list |
| 668 | `GJ-2026-0045001` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Nevgate Optics Inc as part of the full reconciliation of suppliers against staff and their households |
| 669 | `GJ-2026-0042982` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Yargate Seals Ltd as part of the full reconciliation of suppliers against staff and their households |
| 670 | `GJ-2025-0016928` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Vargate Agency, not in the supplier list |
| 671 | `GJ-2026-0044628` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zimport Fasteners LLC as part of the full reconciliation of suppliers against staff and their households |
| 672 | `GJ-2026-0045014` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Jorbar Power Systems Co as part of the full reconciliation of suppliers against staff and their households |
| 673 | `GJ-2025-0021144` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Camham Laboratories, not in the supplier list |
| 674 | `GJ-2026-0042346` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Yarington Bearings Co as part of the full reconciliation of suppliers against staff and their households |
| 675 | `GJ-2026-0043876` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexbridge Optics Co as part of the full reconciliation of suppliers against staff and their households |
| 676 | `GJ-2026-0043488` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Varview Laboratories, not in the supplier list |
| 677 | `GJ-2025-0040698` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravmark Optics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 678 | `GJ-2026-0044925` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Fenford Translations, not in the supplier list |
| 679 | `GJ-2026-0042554` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Braxbrook Propellant Systems Co as part of the full reconciliation of suppliers against staff and their households |
| 680 | `GJ-2025-0039967` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Quorington Bearings Ltd as part of the full reconciliation of suppliers against staff and their households |
| 681 | `GJ-2025-0010008` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Estdale Ventures, not in the supplier list |
| 682 | `GJ-2026-0043670` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kelport Propellant Systems Corp as part of the full reconciliation of suppliers against staff and their households |
| 683 | `GJ-2026-0045007` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zenmont Actuators LLC as part of the full reconciliation of suppliers against staff and their households |
| 684 | `GJ-2025-0007498` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Elkdale Surveyors, not in the supplier list |
| 685 | `GJ-2026-0043283` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Vexmont Propellant Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 686 | `GJ-2025-0019269` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Belmark Advisors, not in the supplier list |
| 687 | `GJ-2025-0039577` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Merrshire Radiation Electronics Co as part of the full reconciliation of suppliers against staff and their households |
| 688 | `GJ-2026-0043881` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Varpoint Thermal Materials LLC as part of the full reconciliation of suppliers against staff and their households |
| 689 | `GJ-2025-0008289` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Elkbar Architects, not in the supplier list |
| 690 | `GJ-2026-0044997` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Orlridge Alloys Co as part of the full reconciliation of suppliers against staff and their households |
| 691 | `GJ-2025-0035364` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Mardale Advisors, not in the supplier list |
| 692 | `GJ-2025-0039592` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenwell Alloys Corp as part of the full reconciliation of suppliers against staff and their households |
| 693 | `GJ-2026-0045002` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ternmere Radiation Electronics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 694 | `GJ-2025-0009184` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Braxstone Brokers, not in the supplier list |
| 695 | `GJ-2026-0044625` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Falvard Propellant Systems Inc as part of the full reconciliation of suppliers against staff and their households |
| 696 | `GJ-2025-0035167` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Yarvard Studio, not in the supplier list |
| 697 | `GJ-2026-0042373` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belfield Optics Inc as part of the full reconciliation of suppliers against staff and their households |
| 698 | `GJ-2026-0042997` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Elkvard Bearings Corp as part of the full reconciliation of suppliers against staff and their households |
| 699 | `GJ-2025-0019956` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Fenridge Architects, not in the supplier list |
| 700 | `GJ-2026-0044636` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenway Castings Co as part of the full reconciliation of suppliers against staff and their households |
| 701 | `GJ-2026-0043662` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monbrook Alloys Inc as part of the full reconciliation of suppliers against staff and their households |
| 702 | `GJ-2025-0013530` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Merrwick Partners, not in the supplier list |
| 703 | `GJ-2026-0042399` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ixwick Propellant Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 704 | `GJ-2026-0043865` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenport Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 705 | `GJ-2025-0017369` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ravwood Capital, not in the supplier list |
| 706 | `GJ-2026-0043658` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grencliff Thermal Materials LLC as part of the full reconciliation of suppliers against staff and their households |
| 707 | `GJ-2025-0012677` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Aldermont Trading, not in the supplier list |
| 708 | `GJ-2026-0044993` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zimside Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 709 | `GJ-2026-0043678` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ulwell Alloys Inc as part of the full reconciliation of suppliers against staff and their households |
| 710 | `GJ-2025-0036515` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Lorwick Advisors, not in the supplier list |
| 711 | `GJ-2026-0043692` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Falshire Propellant Systems Inc as part of the full reconciliation of suppliers against staff and their households |
| 712 | `GJ-2026-0042352` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilside Power Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 713 | `GJ-2026-0041934` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Quixington Brokers, not in the supplier list |
| 714 | `GJ-2025-0041604` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estshire Composites Ltd as part of the full reconciliation of suppliers against staff and their households |
| 715 | `GJ-2025-0032525` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Rinvard Holdings, not in the supplier list |
| 716 | `GJ-2026-0043669` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Camgate Seals Inc as part of the full reconciliation of suppliers against staff and their households |
| 717 | `GJ-2025-0040300` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Monwell Optics Co as part of the full reconciliation of suppliers against staff and their households |
| 718 | `GJ-2025-0035248` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Braxvard Partners, not in the supplier list |
| 719 | `GJ-2025-0040697` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Nevshire Seals Corp as part of the full reconciliation of suppliers against staff and their households |
| 720 | `GJ-2025-0028051` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estham Optics Co as part of the full reconciliation of suppliers against staff and their households |
| 721 | `GJ-2026-0043982` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Paxburn Planning, not in the supplier list |
| 722 | `GJ-2026-0044992` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lummark Thermal Materials Ltd as part of the full reconciliation of suppliers against staff and their households |
| 723 | `GJ-2026-0044616` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Selbar Power Systems Inc as part of the full reconciliation of suppliers against staff and their households |
| 724 | `GJ-2025-0008353` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Northwell Agency, not in the supplier list |
| 725 | `GJ-2026-0044634` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Cammere Actuators Inc as part of the full reconciliation of suppliers against staff and their households |
| 726 | `GJ-2025-0021027` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Iskham Architects, not in the supplier list |
| 727 | `GJ-2026-0043663` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Northbrook Seals Ltd as part of the full reconciliation of suppliers against staff and their households |
| 728 | `GJ-2026-0044646` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havford Actuators Inc as part of the full reconciliation of suppliers against staff and their households |
| 729 | `GJ-2025-0020063` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Uldale Agency, not in the supplier list |
| 730 | `GJ-2026-0044613` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Lumhaven Thermal Materials LLC as part of the full reconciliation of suppliers against staff and their households |
| 731 | `GJ-2026-0044648` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilham Radiation Electronics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 732 | `GJ-2025-0017422` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Camridge Research, not in the supplier list |
| 733 | `GJ-2025-0039276` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Estridge Power Systems LLC as part of the full reconciliation of suppliers against staff and their households |
| 734 | `GJ-2025-0035005` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Ixfield Leasing, not in the supplier list |
| 735 | `GJ-2026-0044644` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Orlside Castings Inc as part of the full reconciliation of suppliers against staff and their households |
| 736 | `GJ-2026-0042371` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Dorburn Bearings Corp as part of the full reconciliation of suppliers against staff and their households |
| 737 | `GJ-2025-0005801` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Pellford Counsel, not in the supplier list |
| 738 | `GJ-2026-0042546` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ravmill Composites LLC as part of the full reconciliation of suppliers against staff and their households |
| 739 | `GJ-2025-0027412` | 1 | 7 | Verify payee account holder, payee setup, who entered the account, registry owners and approval route for the one-off wire payment to Torley Brokers, not in the supplier list |
| 740 | `GJ-2026-0043689` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Camvard Composites Inc as part of the full reconciliation of suppliers against staff and their households |
| 741 | `GJ-2026-0043289` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ulwell Radiation Electronics Inc as part of the full reconciliation of suppliers against staff and their households |
| 742 | `GJ-2025-0034988` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Wexbrook Seals LLC as part of the full reconciliation of suppliers against staff and their households |
| 743 | `GJ-2026-0042971` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Havway Optics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 744 | `GJ-2026-0043849` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Varburn Alloys LLC as part of the full reconciliation of suppliers against staff and their households |
| 745 | `GJ-2026-0044984` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zimiton Bearings Ltd as part of the full reconciliation of suppliers against staff and their households |
| 746 | `GJ-2026-0044974` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Rinport Fasteners LLC as part of the full reconciliation of suppliers against staff and their households |
| 747 | `GJ-2026-0044980` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grencliff Optics Ltd as part of the full reconciliation of suppliers against staff and their households |
| 748 | `GJ-2026-0043647` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Elkwood Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 749 | `GJ-2026-0044975` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Ostmark Actuators Inc as part of the full reconciliation of suppliers against staff and their households |
| 750 | `GJ-2026-0042402` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Kilway Bearings Inc as part of the full reconciliation of suppliers against staff and their households |
| 751 | `GJ-2026-0044981` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Selwell Composites Co as part of the full reconciliation of suppliers against staff and their households |
| 752 | `GJ-2026-0044606` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Zenhaven Fasteners Corp as part of the full reconciliation of suppliers against staff and their households |
| 753 | `GJ-2026-0044612` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Belley Seals Co as part of the full reconciliation of suppliers against staff and their households |
| 754 | `GJ-2026-0043646` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Holcliff Radiation Electronics LLC as part of the full reconciliation of suppliers against staff and their households |
| 755 | `GJ-2026-0044985` | 1 | 11 | Verify registry owners, registered address, bank details and bank detail changes of supplier Grenbridge Thermal Materials Ltd as part of the full reconciliation of suppliers against staff and their households |
| 756 | `GJ-2025-0021376` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 757 | `GJ-2025-0033426` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 758 | `GJ-2025-0031296` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 759 | `GJ-2025-0029475` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 760 | `GJ-2025-0028511` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 761 | `GJ-2025-0025429` | 1 | 15 | Verify who onboarded the supplier, purchase order requester, goods receipt, registry owners and correspondence for a supplier first used in 2025 |
| 762 | `GJ-2025-0007500` | 1 | 15 | Verify purchase order requester, service receipt, approval and correspondence for an invoice of Monland Test Labs Co, onboarded by the chief financial officer |
| 763 | `GJ-2025-0024613` | 1 | 15 | Verify purchase order requester, goods receipt, stores log, approval and correspondence for an invoice of Holfield Thermal Materials Inc |
| 764 | `GJ-2025-0014904` | 1 | 15 | Zimgate AP May: who signed the goods receipt when stores logged no deliveries |
| 765 | `GJ-2025-0006429` | 1 | 15 | Zimgate AP March: purchase order requester and goods receipt |
| 766 | `GJ-2025-0019828` | 1 | 15 | Zimgate AP June: goods receipt signer |
| 767 | `GJ-2026-0044356` | 1 | 9 | Anton L. Thornwick January payroll with bonus: payslip, HR action, who authorised |
| 768 | `GJ-2026-0044332` | 1 | 9 | Diego C. Blackley January payroll with bonus |
| 769 | `GJ-2025-0005891` | 1 | 7 | wire to Selvard Consulting Co outside AP: account holder and payee setup |
| 770 | `GJ-2025-0003611` | 1 | 8 | wire to Ravgate Legal Services Ltd outside AP |
| 771 | `GJ-2025-0006023` | 1 | 7 | wire to Belmere Freight LLC outside AP |
| 772 | `GJ-2025-0038963` | 1 | 10 | Grace M. Drayford incentive statement and the Ternwood invoice later credited |
| 773 | `GJ-2025-0041665` | 1 | 12 | Grace M. Drayford year-end invoice: dispatch record and release |
| 774 | `GJ-2025-0031755` | 1 | 3 | blind spot |
| 775 | `GJ-2025-0002936` | 1 | 15 | AP invoice of Jundale Power Systems Ltd, onboarded 2025: requester, receipt, onboarding |
| 776 | `GJ-2025-0006459` | 1 | 3 | blind spot |
| 777 | `GJ-2025-0040024` | 1 | 3 | blind spot |
| 778 | `GJ-2025-0004663` | 1 | 15 | AP invoice of Grenmont Facilities Co, onboarded 2025 |
| 779 | `GJ-2025-0034576` | 1 | 3 | blind spot |
| 780 | `GJ-2025-0003724` | 1 | 3 | blind spot |
| 781 | `GJ-2025-0006571` | 1 | 15 | AP invoice of Orlwell Security Corp, onboarded 2025 |
| 782 | `GJ-2025-0027912` | 1 | 3 | blind spot |
| 783 | `GJ-2025-0011930` | 1 | 3 | blind spot |
| 784 | `GJ-2025-0015393` | 1 | 15 | AP invoice of Elkmark Staffing Inc, onboarded 2025 |
| 785 | `GJ-2025-0014556` | 1 | 3 | blind spot |
| 786 | `GJ-2025-0018989` | 1 | 3 | blind spot |
| 787 | `GJ-2025-0022515` | 1 | 15 | AP invoice of Paxcrest Legal Services Inc, onboarded 2025 |
| 788 | `GJ-2025-0013253` | 1 | 3 | blind spot |
| 789 | `GJ-2025-0010547` | 1 | 4 | blind spot |
| 790 | `GJ-2025-0032943` | 1 | 15 | AP invoice of Dorham Staffing LLC, onboarded 2025 |
| 791 | `GJ-2025-0025732` | 1 | 3 | blind spot |
| 792 | `GJ-2025-0029474` | 1 | 3 | blind spot |
| 793 | `GJ-2025-0008480` | 1 | 9 | Nora L. Oakford payroll after bank change: old account holder |
| 794 | `GJ-2025-0031111` | 1 | 7 | blind spot |
| 795 | `GJ-2025-0009430` | 1 | 10 | self-approved expense claim of Mateo Y. Thornley: claim form against receipts |
| 796 | `GJ-2026-0045163` | 1 | 7 | blind spot |
| 797 | `GJ-2025-0011342` | 1 | 3 | blind spot |
| 798 | `GJ-2025-0027034` | 1 | 11 | self-approved expense claim of Robert E. Langman: claim form against receipts |
| 799 | `GJ-2025-0021889` | 1 | 3 | blind spot |
| 800 | `GJ-2025-0035697` | 1 | 3 | blind spot |
| 801 | `GJ-2025-0024102` | 1 | 8 | largest credit note of the year, Orlcliff: reason and correspondence |
| 802 | `GJ-2025-0010754` | 1 | 7 | blind spot |
| 803 | `GJ-2025-0041417` | 1 | 8 | second largest credit note, Ternwood: reason and correspondence |
| 804 | `GJ-2025-0005029` | 1 | 3 | blind spot |
| 805 | `GJ-2025-0035195` | 1 | 11 | self-approved expense claim: claim form against receipts |
| 806 | `GJ-2025-0009484` | 1 | 3 | blind spot |
| 807 | `GJ-2025-0023960` | 1 | 15 | blind spot |
| 808 | `GJ-2025-0032432` | 1 | 3 | blind spot |
| 809 | `GJ-2025-0039353` | 1 | 3 | blind spot |
| 810 | `GJ-2025-0035761` | 1 | 16 | blind spot |
| 811 | `GJ-2025-0003083` | 1 | 3 | blind spot |
| 812 | `GJ-2025-0006373` | 1 | 7 | blind spot |
| 813 | `GJ-2025-0035530` | 1 | 15 | blind spot |
| 814 | `GJ-2025-0037926` | 1 | 3 | blind spot |
| 815 | `GJ-2025-0011999` | 1 | 7 | blind spot |
| 816 | `GJ-2025-0041645` | 1 | 10 | blind spot |
| 817 | `GJ-2025-0014114` | 1 | 7 | blind spot |
| 818 | `GJ-2025-0017860` | 1 | 15 | blind spot |
| 819 | `GJ-2025-0017445` | 1 | 7 | blind spot |
| 820 | `GJ-2025-0033435` | 1 | 8 | blind spot |
| 821 | `GJ-2025-0031455` | 1 | 15 | blind spot |
| 822 | `GJ-2025-0027193` | 1 | 3 | blind spot |
| 823 | `GJ-2025-0041821` | 1 | 7 | blind spot |
| 824 | `GJ-2025-0028444` | 1 | 15 | blind spot |
| 825 | `GJ-2025-0000001` | 1 | 3 | blind spot |
| 826 | `GJ-2025-0025419` | 1 | 7 | blind spot |
| 827 | `GJ-2025-0000184` | 1 | 3 | blind spot |
| 828 | `GJ-2025-0013350` | 1 | 7 | blind spot |
| 829 | `GJ-2025-0000822` | 1 | 7 | blind spot |
| 830 | `GJ-2025-0021361` | 1 | 16 | blind spot |
| 831 | `GJ-2025-0001096` | 1 | 7 | blind spot |
| 832 | `GJ-2025-0003125` | 1 | 7 | blind spot |
| 833 | `GJ-2025-0005878` | 1 | 16 | blind spot |
| 834 | `GJ-2025-0005643` | 1 | 7 | blind spot |
| 835 | `GJ-2025-0004393` | 1 | 7 | blind spot |
| 836 | `GJ-2025-0006574` | 1 | 8 | blind spot |
| 837 | `GJ-2025-0028949` | 1 | 16 | blind spot |
| 838 | `GJ-2025-0007707` | 1 | 7 | blind spot |
| 839 | `GJ-2025-0028564` | 1 | 16 | blind spot |
| 840 | `GJ-2025-0013798` | 1 | 7 | blind spot |
| 841 | `GJ-2025-0014184` | 1 | 8 | blind spot |
| 842 | `GJ-2025-0028954` | 1 | 16 | blind spot |
| 843 | `GJ-2025-0014542` | 1 | 7 | blind spot |
| 844 | `GJ-2025-0009527` | 1 | 16 | blind spot |
| 845 | `GJ-2025-0015237` | 1 | 7 | blind spot |
| 846 | `GJ-2025-0018214` | 1 | 7 | blind spot |
| 847 | `GJ-2025-0013525` | 1 | 16 | blind spot |
| 848 | `GJ-2025-0018363` | 1 | 7 | blind spot |
| 849 | `GJ-2025-0014572` | 1 | 7 | blind spot |
| 850 | `GJ-2025-0020596` | 1 | 7 | blind spot |
| 851 | `GJ-2025-0016038` | 1 | 11 | blind spot |
| 852 | `GJ-2025-0020671` | 1 | 7 | blind spot |
| 853 | `GJ-2025-0021024` | 1 | 7 | blind spot |
| 854 | `GJ-2025-0017141` | 1 | 7 | blind spot |
| 855 | `GJ-2025-0018987` | 1 | 7 | blind spot |
| 856 | `GJ-2025-0021793` | 1 | 3 | blind spot |
| 857 | `GJ-2025-0023304` | 1 | 16 | blind spot |
| 858 | `GJ-2025-0022638` | 1 | 3 | blind spot |
| 859 | `GJ-2025-0028438` | 1 | 3 | blind spot |
| 860 | `GJ-2025-0024711` | 1 | 16 | blind spot |
| 861 | `GJ-2025-0029266` | 1 | 7 | blind spot |
| 862 | `GJ-2025-0032221` | 1 | 3 | blind spot |
| 863 | `GJ-2025-0025614` | 1 | 16 | blind spot |
| 864 | `GJ-2025-0036988` | 1 | 3 | blind spot |
| 865 | `GJ-2025-0037298` | 1 | 7 | blind spot |
| 866 | `GJ-2025-0032070` | 1 | 7 | blind spot |
| 867 | `GJ-2025-0038701` | 1 | 7 | blind spot |
| 868 | `GJ-2025-0039130` | 1 | 7 | blind spot |
| 869 | `GJ-2025-0006085` | 1 | 4 | blind spot |
| 870 | `GJ-2025-0004568` | 1 | 4 | blind spot |
| 871 | `GJ-2025-0006667` | 1 | 8 | blind spot |
| 872 | `GJ-2025-0025004` | 1 | 4 | blind spot |
| 873 | `GJ-2025-0041819` | 1 | 8 | blind spot |
| 874 | `GJ-2026-0044179` | 1 | 5 | blind spot |
| 875 | `GJ-2025-0041854` | 1 | 5 | blind spot |
| 876 | `GJ-2025-0026478` | 1 | 11 | blind spot |
| 877 | `GJ-2025-0031322` | 1 | 11 | blind spot |
| 878 | `GJ-2025-0025037` | 1 | 8 | blind spot |
| 879 | `GJ-2025-0013178` | 1 | 11 | blind spot |
| 880 | `GJ-2025-0007745` | 1 | 5 | blind spot |
| 881 | `GJ-2025-0019843` | 1 | 7 | blind spot |
| 882 | `GJ-2025-0007928` | 1 | 5 | blind spot |
| 883 | `GJ-2025-0000513` | 1 | 11 | blind spot |
| 884 | `GJ-2025-0014748` | 1 | 6 | blind spot |
| 885 | `GJ-2025-0009382` | 1 | 5 | SC-2025-Q1-SITE-03: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 886 | `GJ-2025-0009466` | 1 | 5 | SC-2025-Q1-SITE-07: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 887 | `GJ-2025-0009502` | 1 | 5 | SC-2025-Q1-SITE-06: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 888 | `GJ-2025-0009508` | 1 | 5 | SC-2025-Q1-SITE-02: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 889 | `GJ-2025-0009511` | 1 | 5 | SC-2025-Q1-SITE-04: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 890 | `GJ-2025-0009557` | 1 | 5 | SC-2025-Q1-SITE-05: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 891 | `GJ-2025-0020039` | 1 | 5 | SC-2025-Q2-SITE-04: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 892 | `GJ-2025-0020055` | 1 | 5 | SC-2025-Q2-SITE-05: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 893 | `GJ-2025-0020076` | 1 | 5 | SC-2025-Q2-SITE-06: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 894 | `GJ-2025-0002592` | 1 | 15 | Ostmark Actuators AP invoice: PO requester, goods receipt signer, stores log (remittance account at home address of Nora S. Keston who onboarded the supplier) |
| 895 | `GJ-2025-0020078` | 1 | 5 | SC-2025-Q2-SITE-03: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 896 | `GJ-2025-0041317` | 1 | 15 | Ostmark Actuators AP invoice: PO requester, goods receipt, stores log |
| 897 | `GJ-2025-0020102` | 1 | 5 | SC-2025-Q2-SITE-02: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 898 | `GJ-2025-0020161` | 1 | 5 | SC-2025-Q2-SITE-07: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 899 | `GJ-2025-0000861` | 1 | 15 | Ostmark Actuators AP invoice: PO requester, goods receipt, stores log |
| 900 | `GJ-2025-0030463` | 1 | 5 | SC-2025-Q3-SITE-02: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 901 | `GJ-2025-0029597` | 1 | 10 | Nora L. Oakford expense claim: claim form against receipts (she set her old payroll account as expense account) |
| 902 | `GJ-2025-0030606` | 1 | 5 | SC-2025-Q3-SITE-04: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 903 | `GJ-2025-0030624` | 1 | 5 | SC-2025-Q3-SITE-06: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 904 | `GJ-2025-0040550` | 1 | 10 | Nora L. Oakford expense claim: claim form against receipts |
| 905 | `GJ-2025-0030641` | 1 | 5 | SC-2025-Q3-SITE-05: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 906 | `GJ-2025-0035623` | 1 | 11 | Nora L. Oakford expense claim: claim form against receipts |
| 907 | `GJ-2025-0030654` | 1 | 5 | SC-2025-Q3-SITE-07: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 908 | `GJ-2025-0012014` | 1 | 11 | Nora L. Oakford expense claim: claim form against receipts |
| 909 | `GJ-2025-0030682` | 1 | 5 | SC-2025-Q3-SITE-03: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 910 | `GJ-2025-0023139` | 1 | 9 | Quinn K. Pemworth expense claim EC-6249: paid to partner account, claim form against receipts |
| 911 | `GJ-2025-0041714` | 1 | 5 | SC-2025-Q4-SITE-05: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 912 | `GJ-2025-0020070` | 1 | 11 | Quinn K. Pemworth expense claim EC-6090: claim form against receipts |
| 913 | `GJ-2025-0041785` | 1 | 5 | SC-2025-Q4-SITE-04: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 914 | `GJ-2025-0041788` | 1 | 5 | SC-2025-Q4-SITE-03: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 915 | `GJ-2025-0041824` | 1 | 5 | SC-2025-Q4-SITE-06: stock count sheet - who counted, book vs counted quantity, movements (schemes 9 and 10 never taken to a document) |
| 916 | `GJ-2025-0013048` | 1 | 15 | Ostmark Actuators AP invoice April 2025 (largest): stores wrote 'no delivery booked through stores this month', Nora S. Keston replied 'I signed the receipts myself' - goods receipt signer and stores  |
| 917 | `GJ-2025-0012862` | 1 | 15 | Ostmark Actuators AP invoice April 2025: goods receipt signer and stores log |
| 918 | `GJ-2025-0011495` | 1 | 15 | Ostmark Actuators AP invoice April 2025 (median): goods receipt signer and stores log |
| 919 | `GJ-2025-0015238` | 1 | 15 | Ostmark INV-504891, Nora S. Keston chased its payment: goods receipt signer and stores log |
| 920 | `GJ-2025-0010262` | 1 | 16 | Ostmark INV-909549 paid 1 day after entry (terms 30 days): goods receipt signer and stores log |
| 921 | `GJ-2025-0012132` | 1 | 16 | Ostmark INV-851359 paid 4 days after entry: goods receipt signer and stores log |
| 922 | `GJ-2025-0020869` | 1 | 16 | Ostmark INV-985805 paid 1 day after entry: goods receipt signer and stores log |
| 923 | `GJ-2025-0030313` | 1 | 15 | Ostmark INV-361194 paid 1 day after entry: goods receipt signer and stores log |
