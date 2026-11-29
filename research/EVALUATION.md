# Evaluation summary

What we measured and what it does not show. **AI supports. Auditors decide.** Two kinds of numbers appear below:

- **Reproducible**: the file in this package that gives the number (`tests/...`, `REPRODUCE.md`, `sample/...`).
- **(private development run)**: an internal test report that is not in this package. These runs used development
  versions of the same components (core, review gate, leads layer), at the code state of that time. Some gaps they
  found were fixed later; not every round was re-run on the current version.

Components: core (`audit.py`), review gate (`review_gate.py`), leads layer (`leads.py`, command `leads`), Evidence
Gate (`mcp_server.py`, command `mcp`), all in `cortea_fraud_agent/`.

## 1. What counts as evidence here

Only one source is an external ground truth: the 19 answers of the Cortea Practice evaluation API to our 19
submitted findings. 6 were confirmed and 13 rejected (`sample/pbc/accusations.jsonl`, payloads in
`sample/pbc/submitted/`, table in `REPRODUCE.md`).

A rejection means "Not established": either the person is not responsible, or none of the cited entries is part of
what they did. It is not proof of innocence. A confirmation can also cite entries outside the scheme: 10 of 67 cited
entries matched for one confirmed person, 24 of 79 for another (`REPRODUCE.md`).

Everything else here is internal: our team wrote the scenarios, the synthetic generator and the tool.

## 2. Measured on the 19 Practice answers

| Test | Confirmed (6) | Rejected (13) | Source |
|---|---:|---:|---|
| Evidence Gate `check_claim`, replay over MCP | 6 of 6 `ready_for_human_review` | 13 of 13 `not_supported` | `tests/test_mcp_server.py` |
| `reproduce_practice.sh` from the 923 cached PBC answers | 6 drafts, 6/6 PASS after approval | only these 6 drafts | `REPRODUCE.md` |
| Model alone (`gemini-4-hydrogen`, temperature 0), case summary and full PBC text | 4 named | 4 wrongly named | (private development run) |
| Same model with the `check_claim` result | 6 named | 0 wrongly named | (private development run) |

**Caveat.** The gate rule was built from these same 19 answers, so every row that uses the gate is a replay, not a
blind test. The informative row is the model alone. The blind test is the Final case.

## 3. Look-alikes and an independent review

`tests/test_practice_lookalikes.py` holds 29 Practice submissions that must fail the review gate with a substantive
error:

- the rejected Practice findings and look-alikes found while screening (shared home addresses, undisclosed
  ownership, a partner as owner of a supplier, disclosed interests);
- 3 cases from an independent review;
- 7 cases from a sweep of every employee against every PBC response.

The same test checks that a wide run drafts only the 6 confirmed people.

**Sweep** (private development run). 350 employees against 923 cached PBC responses: 323,050 combinations, 500
candidate pairs plus 7 multi-claim checks.

| | Result |
|---|---|
| Before the fix | 7 innocent PASS pairs across 5 innocent employees, plus 1 PASS outside the scheme on a confirmed person's old account and 1 multi-claim leak; 3 loopholes |
| After the fix | 0 innocent PASS; 21 PASS pairs, all on the 6 confirmed people; 479 FAIL |

**Independent review** (README, "Known limit"). The gate used to pass 3 people the records do not support. Two had
an old payroll account that is also a real supplier's master account. One received an allowance paid openly to
them. The core and the gate now count an account match on someone else's payment only when the payment is disguised
(see `METHODOLOGY.md`, section 3). A replay on 19 answers does not show such cases. Other unseen patterns may exist.

## 4. Blind rounds on hidden schemes

Our team wrote these scenarios, so they are internal tests, not external validation. The tools ran before the
answer key was opened. All rounds are (private development run).

| Round | What was hidden | Culprits / look-alikes | Core | Leads layer | Review gate | False positives |
|---|---|---|---|---|---|---|
| 1 | 8 schemes outside our 12 (refunds, fees, rent, benefits, asset sale, rebate, severance, insurance) | 8 / 8 | 0 of 8 (entries not in the ledger) | all 8 ranked among 5–6 people; rank 1 in 2 of 8, top 2 in 7 of 8; in 5 of 8 an innocent approver ranked first | 0 of 8 culprits pass (no benefit link; signatory field not read then) | 0 |
| 2 | 8 contradictions between documents (amounts, dates, quantities, accounts, contract terms, role-only naming) | 8 / 8 | **0 of 8** (entries not in the ledger) | **0 of 8** | not run | no lead on any planted person or look-alike |
| 3 | Schemes 6–12 | 7 / 7 | 0 of 7 (entries not in the ledger) | 6 of 7 at rank 1, 1 tied (rank 2 of 3); look-alikes listed at rank 2 or 3 | 0 of 7 culprits pass | 0 of 7 look-alikes pass |
| 4 | Multi-culprit company (50,188 lines): collusion, one person in two schemes, two people on one supplier, same-surname homonym | 20 / 2 controls | 15 of 20 drafted | 20 of 20 in a 22-person list; 15 of 20 in the top 16; homonym absent | 12 of 20 ready for review | 0 drafts on the 2 controls |
| 5 | Unseen variants of schemes 1–5 (8,124 lines) | 6 / 9 | 5 of 6 drafted, blind | 5 of 6 in top 10 (6 of 6 in top 12) | 4 of 6 ready on core drafts, blind | 0 of 9 drafted; 4 of 9 in the leads top 10, 2 planted people ranked below look-alikes |

**Failures and limits in these rounds:**

- Rounds 1–3: the planted cases were added to PBC documents only, not to the ledger, so the core could not see them.
  In rehearsal B (section 5) 6 of these cases had ledger entries and still got no core draft; they appear as leads only.
- Round 2: neither the core nor the leads layer compared two documents then. The leads layer now does (README); in
  rehearsal B (section 5), 2 round-2 patterns appeared as leads.
- Round 4: one culprit was lost when two findings on one supplier were merged. The surviving draft cited 4 entries of
  the other culprit plus 12 clean entries. A first re-check after the fix only partly passed: both people got drafts and
  passed the gate, but both drafts shared one 14-entry list. A second fix keeps only each person's own entries when a
  supplier has several accounts; on that engagement each draft now cites 4 own payments and 0 others
  (`tests/test_two_beneficiaries.py`, reproducible). The 4 non-money schemes (8–11) got no draft.
- Round 5: 2 of 6 look-alikes passed the review gate when submitted to it directly (a repaid duplicate receipt, a
  spouse's payroll account at a shared home); the core did not draft them. Patches written after the key was opened
  gave 6 of 6 drafts and 6 of 6 ready; that result is not blind.

**Detector-free probes on Practice** (private development run):

- Rare-entry probe: 4 entries picked, no benchmark reported. None of the 4 is cited in a submitted Practice finding
  (our check against `sample/pbc/submitted/`); two confirmed people appear only as preparers of ordinary entries.
- Template-deviation probe: 0 of 6 confirmed cases in the top 6 and the top 30; 2 of 6 in the full 204-entry list.
  Confirmed people appear on entries outside their scheme (1 of 6 in the top 6, 2 of 6 in the top 30).

**Other internal stress tests** (private development run):

| Test | Core | Leads layer | Review gate | Look-alikes |
|---|---|---|---|---|
| 12 mutations of real Practice packets (schemes 1–12, plus typo, PDF-only receipt, collusion, 2-hop owner) | 5 of 12 | 12 of 12 in top 15 (11 in top 4, 7 in top 2) | 8 of 12 pass | 0 of 12 drafted or passed; 1 of 12 ranked at or above the culprit (tied score); the second colluding person not drafted or passed (leads rank 12) |
| 20 culprits, labels and file names renamed | 15 of 20 drafts, then 0 of 20 | 17 of 20 in top 30, then 16 of 20 | not run | 4 look-alikes with a money signal in both |

Reproducible on Practice (`tests/test_leads.py`): with documents as received, renamed labels, and renamed labels
and types, the core drafts 6, 1 and 0 of the 6 confirmed people; the leads layer keeps all 6 (README).

## 5. Scale

Two rehearsals on synthetic companies, from an empty PBC cache (private development run). Units come from a local
PBC simulator, not the real API.

| | Rehearsal A | Rehearsal B |
|---|---|---|
| Ledger | 1,026,142 lines, 453,146 entries | 1,005,109 lines (12 cases from the 5 blind rounds added) |
| Planted | 29 culprits, 19 traps, 14 look-alikes | 32 culprits, 25 traps, look-alikes, decoys and controls |
| Machine time | 752.45 s (12 m 32 s), four runs | 676.12 s (11 m 16 s), four runs; 858.87 s with a top-up run |
| Peak memory | 1,801.7 MB | 1,881.1 MB |
| Simulated units | 47 of 52 | 41 of 52, then 52 of 52 after an 11-unit top-up |
| Drafts ready for review | 23 of 29, 0 on traps or look-alikes | 19, 0 on traps or decoys |
| Not drafted | 6, all non-money schemes; all 6 in the leads top 30 | 13 only as leads |

Rehearsal B repeated the round-4 problem: one draft carried 3 entries of another culprit plus 4 clean entries, and
that culprit got no draft. The round-4 homonym culprit also got no draft. Rehearsal B started at about the time of the second
round-4 fix above; whether it ran with that fix is not recorded, and it was not re-run after it.

## 6. Synthetic regression

**Caveat.** The generator and the core were written by the same authors with the same templates. Some generator
scenarios were modelled on Practice cases. This is a consistency test, not proof of accuracy.

| Suite | Companies | Culprits | Found by the core | Drafts | Wrong drafts | Traps leaked | Source |
|---|---:|---:|---:|---:|---:|---:|---|
| Regression suite | 205 | 2,500 | 2,499 | 1,250 | 0 | 0 | `sample/accuracy_report.json` |

The second synthetic version, with a simulated PBC service (private development run):

| Suite | Companies | Culprits | Found in ledger | Proven by PBC | Passed review gate | False positives | Traps and look-alikes rejected | Units |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base, 12 schemes | 10 | 120 | 120 | 68 | 57 | 0 | 70/70 | 200 |
| Adversarial | 5 | 90 | 80 | 55 | 50 | 0 | 50/50 | 150 |
| Total | 15 | 210 | 200 (95.2 %) | 123 | 107 | 0 | 120/120 | 350 |

In that run schemes 3, 6, 8, 9, 10 and 11 had 0 of 15 passed; two adversarial scenarios (multi-hop ownership,
bank switch-and-revert) had 0 of 5. An earlier 20-company run of the core found 200 of 240 planted schemes
(83.3 %), with 20 unmatched findings and 12 trap leaks as suspect (private development run).

## 7. Two AI reviewers (optional)

A packet reader and a defence reviewer were tested blind on 8 Practice cases with known answers (4 culprits, 4
look-alikes), using a Gemini model (private development run). The substance was right in 8 of 8, with 0 false
positives. In one case the defence reviewer confirmed the evidence against a confirmed person and asked to remove 2
cited entries whose receipts match the claims, that is, entries the documents show as clean.

8 cases is a small sample. These roles are not in this package, and the product does not depend on any model.

## 8. What is not known

- Results on the Final case are not known yet.
- Schemes without a money path to a person (for example revenue cut-off, stock count, capitalised costs) have no
  rule confirmed by the evaluation API. All 6 confirmed Practice cases are money schemes.
- The Practice evidence is 19 findings of one engagement, not a measured error rate (`METHODOLOGY.md`). A "Not
  established" answer does not say which of its two reasons applies.
- The core reads the document types and field labels of one company's templates. On renamed layouts it drafts 1 or 0
  of 6 (`tests/test_leads.py`). Scans are not read without an AI module.
- The 0 false-positive figures come from look-alikes our team designed.
