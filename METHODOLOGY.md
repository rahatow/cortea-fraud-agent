# Methodology

How the Cortea fraud-risk agent screens an engagement, which auditing standards each step supports, and where its
limits are. Every step is deterministic and reproducible: the same ledger, records and PBC documents give the same
`engagement.json`. No step uses AI. **AI supports. Auditors decide.**

| Step | Standard | Code |
|---|---|---|
| Full-population screening for 12 fraud schemes | ISA 240 | `cortea_fraud_agent/detectors.py`, `detectors_extra.py` |
| Materiality and severity | ISA 320 / ISA 450 | `cortea_fraud_agent/materiality.py` |
| Evidence hierarchy and the benefit rule | ISA 500 | `cortea_fraud_agent/audit.py` (`Docs.links`), `review_gate.py` (Q7) |
| Targeted selection of PBC requests | ISA 530 | `cortea_fraud_agent/audit.py` (`next_request`) |
| Pre-submission review of a named finding | ISQM 2 (engagement quality review) | `cortea_fraud_agent/review_gate.py` |

---

## 1. ISA 240: fraud risk and scheme coverage

ISA 240 asks the engagement team to test journal entries and to respond to the risks of management override and
misappropriation of assets. ISA 240 (Revised) applies to audits of financial statements for periods beginning on or after 15 December 2026 (IAASB, July 2025; ISA (UK) 240 (Revised) has the same effective date, FRC, March 2026). Paragraph numbers cited in this package (for example ISA 240 §27 and §32–33 in
`research/audit_protocols.md`) refer to the edition in force today, not to the revised standard. The detectors read every entry of the ledger (no sampling) together with the company
records. Each detector is one or two linear passes over the ledger.

| # | Scheme | Main signals |
|---:|---|---|
| 1 | Supplier owned by an employee | declared interests, early payment, shared address or account |
| 2 | Invoice paid twice / into another account | duplicate invoice numbers, a second payment, a remittance-account change |
| 3 | Inflated expense claims | claims clustered under the receipt limit, outliers, duplicate receipts |
| 4 | Supplier nobody can find | payees not in the supplier list, self-approval, amounts above the approval limit |
| 5 | Payroll to someone who isn't there | payroll after the leave date, records created by the same person, shared accounts |
| 6 | Purchases split under a limit | several invoices of one supplier just under a limit within a short window |
| 7 | Prices drifting up | sustained unit-price rise against the supplier's own baseline |
| 8 | Sales booked in the wrong period | year-end revenue followed by credit notes after the cut-off |
| 9 | Stock or assets disappearing | write-offs and disposals without matching movements |
| 10 | Stock counted but not there | manual count adjustments that raise the closing balance |
| 11 | Costs recorded as assets | manual journals that move operating costs to asset accounts |
| 12 | Sales that aren't real | round-trip or uncollected sales with unusual customer and payment patterns |

A control breach is a finding, not an attribution. Self-approval or an amount above the limit creates a finding with no
beneficiary until documents show where the money went (section 3).

Detectors filter out cases where a matching reversal, refund or repayment is linked in the ledger. A correction that
the ledger does not link to the original entry is not recognised, so such a case can still appear as a finding.

## 2. ISA 320: materiality and severity

`materiality.py` reads the trial balance (`records/trial_balance/`), loan agreements and covenant certificates. It
computes the ISA 320 benchmarks (5% of pre-tax income, 1% and 0.5% of revenue, 1% of total assets, 5% of EBITDA),
selects one with a stated reason, and derives:

- overall materiality (OM);
- performance materiality (PM), 75% of OM;
- clearly trivial threshold, 5% of OM.

`run` computes these values unless `--materiality` gives a file. Each finding gets `severity.level`
(`high`: amount ≥ PM; `medium`: ≥ 5% of PM; else `low`) and `materiality_pct` (amount as % of PM).
`materiality --findings` also recalculates EBITDA, leverage and interest cover with and without each finding, to show
covenant headroom.

On the sample: OM 209,369.48, PM 157,027.11 (5% of pre-tax income 4,187,389.54).

## 3. ISA 500: evidence hierarchy and the benefit rule

Two tiers of evidence:

1. **Screening evidence**: ledger entries and company records. It shows what happened and who acted. It is never
   enough to name a beneficiary.
2. **Corroborating evidence**: documents received from the client on a PBC request, identified by `document_id`:
   `account_holder-*`, `payee_setup-*`, `personnel_file-*`, `payslip-*`, `bank_change_history-*`,
   `entry_change_history-*`, `registry_extract-*`.

**Benefit rule.** The core names a beneficiary only when a PBC document shows (a) the money reaching the person or
a household member listed in their personnel file **and** an act of that person (an account they keyed; an account
they hold or sign for under another payee name; goods they accepted that stores never logged), or (b) an expense claim
above its own receipt. Salary or reimbursement paid to a
person's own account is not a benefit. A matching name, address or ownership alone is a lead, not a beneficiary.

An account match on someone else's payment counts only when the payment is disguised: the bank details were changed to
that account (`vendor_change_history`, a bank notice in `entry_change_history`), or the payee was keyed by hand and is
not on the supplier list; and the entry does not openly name the employee. An old payroll account that is also the
master account of a real supplier, or an allowance paid openly to the employee, is not a benefit. The review gate (Q7)
applies the same rule to the cited documents.

- In `engagement.json` the check `benefit_link` is `pass` (with the document reference) or `fail`
  ("no document ties the money to an employee or household account yet"). The page shows it as
  "Money reaches the person or household: Linked / Not shown". "Not shown" is not an exculpatory result.
- The review gate repeats the check on the cited documents themselves (Q7) and rejects a submission when the
  documents are not available locally. A text claim in `_benefit_link` is never enough.

## 4. Why the benefit rule: 19 Practice outcomes

The rule comes from nineteen findings submitted to the evaluation service of the Cortea "Audit Clue" Practice
engagement: 6 confirmed, 13 rejected. Each confirmed finding cites a document that shows the money reaching the
person or household **and** an act of that person (an account they keyed, goods they accepted that stores never
logged), or a claim above its own receipt. Each rejected finding lacked that, even when the pattern looked strong:
a control breach, a matching address, an undisclosed ownership, a partner as owner of a supplier. Several rejected
findings were probes sent on purpose to test whether such patterns count.

| # | Person (ID) | Case | Service result | Document link |
|---:|---|---|---|---|
| 1 | Callum E. Northwood (p-00019) | Vexford Security LLC payments redirected, GJ-2025-0035807 | correct | account ACCT-785719231206 held by partner Maria A. Weswell, same home address |
| 2 | Kofi D. Mercombe (p-00197) | self-approved Cambar Agency wire above his 50,000 limit, GJ-2025-0017409 | wrong | none: control breach only |
| 3 | Clara N. Merwell (p-00293) | off-list Lorford Counsel wire she approved, GJ-2025-0009923 | correct | the wire account ACCT-608757243969 is her own payroll account |
| 4 | Leslie K. Dunman (p-00115) | 73 daily allowance claims just under 500, GJ-2025-0032912 | wrong | none: own reimbursement, no claim above a receipt |
| 5 | Lucas K. Fairmore (p-00343) | payroll of Wei T. Cromwood, GJ-2025-0015788 | correct | account ACCT-952754772559 held by partner Mei V. Elmson |
| 6 | Emil K. Merwood (p-00339) | goods receipt with no stores-log entry for Pellwell Fasteners Ltd, GJ-2025-0013887 | wrong | none: no link to the registered owner |
| 7 | Mei P. Hartson (p-00169) | overrode the duplicate check on 10 supplier invoices paid twice | wrong | none: the money went to the real supplier |
| 8 | Leslie K. Dunman (p-00115) | year-end sales with a 0.14% margin over the bonus target | wrong | none: no credit after the period, bonus earned |
| 9 | Omar F. Carrman (p-00053) | four invoices before year end credited after it | wrong | none: no bonus was paid |
| 10 | Jonas G. Aldcombe (p-00213) | holder of the account that receives Mei T. Winwood's salary | wrong | none: a shared family account at her home address, never changed |
| 11 | Vera D. Cromton (p-00277) | onboarded the largest supplier, confirmed "delivered direct to site" and pressed for fast payment | wrong | none: no link between the supplier and her or her household |
| 12 | Emil K. Merwood (p-00339) | own expense claims above their receipts, EC-7047, GJ-2025-0039329 | correct | claim form and receipts: 185.15 claimed against a 158.93 receipt, 126.54 against 74.13, paid to his own account |
| 13 | Cyrus C. Halworth (p-00326) | seven off-list wires to "Jorbrook Architects", GJ-2025-0039831 | correct | payee setup ACCT-314404213645: address is his home address, account keyed by him on the first payment |
| 14 | Kofi P. Pemley (p-00083) | Merrmark Security Co bank details at his home address, GJ-2025-0011992 | wrong | address match only: set up from the supplier master, no act of his recorded |
| 15 | Omar V. Aldson (p-00128) | undisclosed 50% owner of supplier Quorport Consulting Inc | wrong | ownership only: no document shows an act of his on the entries |
| 16 | Aisha E. Carrmore (p-00295) | undisclosed 50% owner of supplier Havwood Launch Brokers LLC | wrong | ownership only, as in 15 |
| 17 | Lucas F. Marlworth (p-00081) | onboarded Holfield Thermal Materials Inc, owned by his partner | wrong | household ownership and onboarding only: no document shows goods not delivered or money diverted |
| 18 | Mateo Y. Thornley (p-00262) | onboarded Monland Test Labs Co, 50% owned by his spouse | wrong | as in 17 |
| 19 | Nora S. Keston (p-00105) | Ostmark Actuators Inc deliveries she accepted that stores never logged, GJ-2025-0010262 | correct | goods receipts "Accepted by Nora S. Keston" with no stores-log entry; supplier account at her home address |

The "Document link" column gives what our documents showed; the service answers only correct or "Not established"
(`sample/pbc/accusations.jsonl`). The review gate and Evidence Gate in this package give the same separation on all
nineteen when run against the Practice PBC responses in `sample/pbc/`: 6 of 6 confirmed pass, 13 of 13 rejected are
stopped (`tests/test_mcp_server.py`). The gate rule was refined on these same answers, so this is a replay, not a
blind test. To repeat the whole Practice result offline: [REPRODUCE.md](REPRODUCE.md).

This is evidence from nineteen findings of one engagement, not a measured error rate.

## 5. ISA 530: selecting the next PBC request

Requests cost the client time, so the agent proposes one entry per open finding: the entry whose documents most
likely show the payee account and its holder. Examples:

- duplicate payment: the second payment (beneficiary account and any bank-detail change);
- off-list payee: the largest payment (wire instruction, payee setup, account holder);
- supplier owned by an employee: the first supplier invoice (requester, goods receipt, supplier registry);
- payroll: the first payment after the event, or the payslip of a same-surname colleague (personnel file, household).

`next_request` holds the entry, the reason, the expected document and up to three alternatives.

Optional ranking model (off by default; `run --rank-model default`): a logistic regression over 34
transparent features (scheme, ledger source, cash outflow, amount and date rank, self-approval, whether the preparer or
approver is a suspect, ...; `rank_features.py`) picks the candidate with the highest chance that its documents name
the beneficiary, and shows `p_success` and the three features that contributed most. The model (version 1.1) was
trained on 25,000 simulated request episodes. On 2,500 held-out simulated episodes: accuracy 0.83, ROC-AUC 0.89.
Trained without any Practice data and tested on the 53 Practice requests: ROC-AUC 0.87; leave-one-out on Practice:
0.79. Its probabilities are not well calibrated on Practice (mean p 0.37 against a 13% success rate).
It is off by default because, on 15 simulated companies with the same PBC budget (350 units), the rules led to 133
confirmed cases and the model to 116; with a minimum-probability cut-off the model spent 250 units and found 100
(fewer units per case, but fewer cases). Budget is spent best with the rules until the model beats them at equal
budget. This is targeted
selection of specific items, not statistical sampling; conclusions about the rest of the population still need
the auditor's own procedures.

## 6. "Why not the neighbours": job-volume filter

Clerks and approvers appear on many flagged entries because of their job. For each person in a case the core and the
gate compute an observed/expected ratio within strata (ledger source × amount tier):

- O: flagged entries where the person had the role (preparer or approver);
- E: flagged entries expected from the person's share of all entries in the same stratum;
- the gate treats a person as an executor when the role is not claimant, O ≥ 3 and O/E ≤ 1.25 (error Q3), unless
  the reviewer records `_override_mh_reason`.

Executors are listed in the finding with the reason (`role_in_case: executor`, `why_not`), so the reviewer can see why
they were not named.

## 7. Review gate (engagement quality review of one finding)

`python3 -m cortea_fraud_agent review` checks a submission before it leaves the engagement:

| Check | Fails when |
|---|---|
| SCHEMA | fields missing; 1–100 entries, 1–20 documents, reasoning 50–4000 characters |
| IDENTITY (Q5) | the Person ID / Employee no is unknown or the name differs; warns on shared surnames |
| GROUNDING | the reasoning cites an entry or a `records/` path that does not exist |
| Q1 | cited entries are not posted, or all are voids, reversals or refunds |
| Q6 | a `document_id` is not in a received PBC response |
| Q2 | the person declared an interest in the cited supplier (`records/disclosures/`) |
| Q3 | the person's involvement is explained by job volume (section 6) |
| Q7 | no cited document shows the money reaching the person or household together with an act of the person (an account they keyed, hold or sign for; goods they accepted that stores never logged), or an expense claim above its receipt; a matching address or ownership alone is a lead, not a benefit (section 3) |
| APPROVAL | no named approving auditor; the second reviewer is the same person |
| Q4 (reported) | amount against the person's approval limit and active delegations |

Only a PASS produces `api_payload`: the submission without the review fields. Q6_PBC_TX_DISJOINT also fails a
submission whose requested entries are not among its `transaction_ids`.

`run` writes a draft for each beneficiary to `<out>/submissions/<person-id>.json` and runs the gate on it. A draft
whose only open check is APPROVAL is marked `READY_FOR_REVIEW`; the page lists it under "Ready for approval", where a
named auditor approves or overrides it.

## 8. Entity linkage across documents

`entities` extracts typed identifiers from received documents (Person IDs, `ACCT-*` accounts, registry numbers,
supplier IDs, entries, addresses, amounts, names) with exact quotes, and links them to the company records and to each
other with Fellegi–Sunter log-likelihood weights (shared accounts, addresses, household names, payee-setup trails).
It shows related-party chains for the reviewer; it does not name a beneficiary by itself.

## 9. Limits

- Detectors use fixed rules and score cut-offs (`--min-score 0.6`, at least the best 3 cases of each scheme above
  `--floor 0.15`, at most 12 per scheme). A scheme with weak signals can stay below the cut-off: on the sample,
  schemes 6, 9 and 11 give no finding with the default settings. On large ledgers (about 1 million lines) raise the
  caps, for example `--max-per-scheme 30 --max-findings 150`: with 12 per scheme, large regular suppliers can fill
  a scheme's places and push other cases out (seen on a public city payments ledger with planted cases).
- Synthetic regression suite (`sample/accuracy_report.json`, shown on the Accuracy tab): 205 generated companies
  (200 at Practice size, 5 with about 1 million ledger lines) with 2,500 planted cases; the detectors found 2,499,
  1,250 submission drafts were produced, 0 named the wrong person, 0 traps leaked. The generator was written by the
  same team as the detectors, so this measures regressions, not accuracy on real ledgers.
- The rules were built and checked on synthetic companies. Real ledgers have other memo conventions and document
  formats; expect to adapt column names and document parsers.
- Scans and photos (image-only PDFs, receipt images) are read only by the optional AI module; the core without AI does
  not read them and skips them (the `leads` command reports how many documents it could not read).
- No automated check replaces professional scepticism (ISA 200, ISA 240). All findings, PBC requests and attributions
  remain subject to review and approval by qualified auditors.
