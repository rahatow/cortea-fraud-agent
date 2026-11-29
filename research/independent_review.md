# Independent review of the approach to Final (2026-11-29, 01:45 CET)

Translated from the team's internal notes (2026-11-29).

An outside reviewer (forensic audit + engineering). Read only; nothing was sent to the API. The reviewer kept the
check scripts and their outputs in a separate working folder (a false-positive check script, a script that builds test
claims, two folders of test claims, a Practice run output and synthetic data). They are not included.

Markers: **Fact** — checked in a file or by a run; **Estimate** — the reviewer's estimate; **Not checked** — not verified.

## 1. Verdict

The approach is correct, with reservations.
- The principle "name a person only if a document shows their act and the path of the money to them" is correct. It is
  the ACFE standard (benefit + opportunity) and ISA 240 (do not confuse the person who acted with the beneficiary).
- The implementation of the principle is fitted to the templates of one company. The last line of defence (the review
  gate, check Q7) passes innocent people on the Practice data itself (section 2, item 1).
- By design the approach cannot name the guilty in schemes where no money goes to a person's account. On Final this is,
  by estimate, 5–10 of 20 (**Estimate**).
- The rehearsal numbers prove internal consistency, not transfer to a new company.

## 2. Findings, most important first

### 2.1 The review gate and `check_claim` pass innocent people: an old payroll account = the main account of a real supplier (CRITICAL)
**Fact:** On Practice the reviewer found 3 innocent people (all 6 of 6 guilty were already found, so these people are
not guilty) for whom the review gate gives `PASS`:
| Person | Entry | Why the gate says ACCOUNT_MATCH | What is really there |
|---|---|---|---|
| Tara K. Northford (p-00263) | GJ-2025-0039585, GJ-2025-0028444 (Yarmere Insurance Brokers LLC) | `bank_change_history-p-00263`: 2025-02-11 old account ACCT-839916025774 | `vendor_master-supplier-00177`: this is the Yarmere remittance account since 2017-06-26; `vendor_change_history`: no changes; `account_holder` = Yarmere; the supplier is in `supplier-list.csv` |
| Zara T. Everbrook (p-00141) | GJ-2026-0043670 (Kelport Propellant Systems Corp) | old account ACCT-984405167130 (change on 2025-01-19) | Kelport's account, the supplier is on the list, no changes |
| Robin C. Greenmore (p-00018) | GJ-2025-0027123 (relocation allowance) | Robin's own payroll account | a lawful HR allowance; the team's journal at 22:30 itself calls this a look-alike |

- Check: `python3 cortea_fraud_agent/review_gate.py --batch <review>/fp --data-dir data/practice --cache-dir <pbc-cache> --json`
  → `PASS`, 0 errors, evidence `ACCOUNT_MATCH`. The same for `<review>/fp2` (Robin).
- The MCP tool `check_claim` answers `ready_for_human_review` for Tara (run over stdio, output in the reviewer's report).
- Cause in the code:
  - `cortea_fraud_agent/review_gate.py` takes every ACCT from `bank_change_history` as the person's account, old ones
    included.
  - `cortea_fraud_agent/review_gate.py`: any such ACCT in a payment document gives ACCOUNT_MATCH; the gate does not
    compare the account holder or the supplier master.
  - `cortea_fraud_agent/audit.py`: the core also puts the old account into `accounts`, and it skips the link only when
    `keyed == owner`. For Tara keyed = "Yarmere …", so the core will name her as the beneficiary.
- Why the core gave no draft on Practice: these entries did not get into any finding (checked against `engagement.json`
  of the reviewer's Practice run). On Final a draft will appear if: (1) a payment to such a supplier gets into a finding
  (duplicate, early payment, wire); (2) this employee's personnel file was bought (wave F2 buys them first).
- Difference from the guilty Clara N. Merwell (the same pattern "old payroll account"): her payee Lorford Counsel is not
  in the supplier list and has no master record. For Tara and Zara the account is the supplier's main account from the
  onboarding date, with no changes.
- **Fix (a general principle, not fitting):** count ACCOUNT_MATCH on someone else's payment only if (a) the payee is not
  in the supplier master with this account since onboarding, or (b) there is a change of the supplier's bank details
  (`vendor_change_history`, `bank_notice`) to this account; and (c) the payment does not go openly in the employee's own
  name (the memo names them: an HR payment). Check on Practice (the reviewer's false-positive script with this filter):
  the 3 innocent people drop out, Callum, Clara and Cyrus stay. Time: 40–60 min in the review gate and in the account
  check of `cortea_fraud_agent/audit.py`, plus a run of `--self-test-practice`.

### 2.2 "Different problem": the Practice rules may not transfer
- **Fact:** The challenge site, index page: "Final: A much larger company and a different problem". Docs page: "In some
  of these nobody takes money: the books are made to look better, usually to reach a target".
- **Fact:** Check Q7 in the review gate has no path to `PASS` without money to the account of the person or the
  household. Schemes 6–12 pass only with such a link.
- **Fact:** All 6 guilty people in Practice are money schemes 1–5. The rule "6 of 6" comes from a sample with no other
  schemes.
- **Estimate:** If Final shifts towards schemes that "adjust the reporting to reach a target", the core will give few
  drafts, and units will go to a search for money that is not there.
- **Fix (ISA 240 paras 32–33, application material on incentives):** a rule "benefit through a bonus". A person is
  named if (1) they posted, approved or removed a block on the entries themselves (`journal_voucher` Approved by / route
  override, `sales_order` "Billing release overridden by"); (2) their `incentive_statement` / `bonus_plan_statement`
  shows a payout > 0; (3) without these entries Booked < Target; (4) the entries were reversed or credited after the
  period end. `Docs` does not read these documents now (its reader in `cortea_fraud_agent/audit.py` has no branch for
  them). On Practice the rule must give FAIL for Grace M. Drayford (Booked < Target, bonus 0) and Omar F. Carrman (no
  bonus). Time: 2–3 h. Send such drafts only with a separate approval from the team lead.

### 2.3 The rules are fitted to the document templates of one company
**Fact:** The core looks for exact labels and file names. A different layout → silently 0 links, with no error:
- file names in `cortea_fraud_agent/audit.py` (`account_holder-`, `payee_setup-`, `personnel_file-`, `goods_receipt-` …);
- labels in `audit.py` ("Account holder", "Holder address", "Payee name as keyed", "Set up from", "Account entered on
  that payment by");
- `audit.py` reads the lines of a claim in steps of exactly 6 lines after "Note";
- `audit.py`: the receipt total is only `Total` in USD;
- `audit.py`: the household is only between "Emergency contacts and household" and "HR actions";
- `audit.py`: registry owners only by the pattern "N percent";
- `audit.py`: "None recorded" in a window of 6 lines after "Stores log entry"; with a different column order the value
  `Carrier: None recorded` will give a false "stores did not log it";
- `audit.py`: the phrases "supplier master", "payee setup form";
- `audit.py`: `"employee %s"` in the memo; `INV-\d+`; the number `goods_receipt-<n>` = the tail of the entry number;
- `cortea_fraud_agent/detectors.py`: `EC-\d+ employee`, `Payroll YYYY-MM employee N`;
- thresholds in `detectors.py`: payment ≤ max(5, 0.35·median); a score raised from one case (Nora); ≥ 1.4 medians (one
  case, Lucas K. Fairmore); ≥ 4 colleagues.

**Fact:** The core skips PDF and JPG (`audit.py`). In the Practice cache this is 57 of 368 `registry_extract`, 44 of
70 `expense_receipt`, 29 of 144 `wire_instruction`. The review gate also reads only `.html`/`.csv`.

**Estimate:** General principles: "benefit + act", "reversal before the conclusion", "a declared interest = a
look-alike". Fitting: the exact phrases, the 6-line step, 1.4 medians, "payee setup form", the early_payment score. If
Final was made by the same Cortea generator (site: "Same API"), most labels will match (**Not checked**).

**Fix:** before 09:00, check coverage on the Final ledger (section 3, item 3). After the first documents are
downloaded, compare the labels on one file of each type.

### 2.4 Negative rules come from answers that do not tell cases apart
- **Fact:** The challenge site, API page: `false` = "person is not responsible **or** none of the entries you cited is
  part". The first `false` for Emil K. Merwood came from the wrong entries (the team's journal, 22:12).
- **Estimate:** Rules such as "a matching address is not guilt" (Kofi P. Pemley), "owner is the spouse + the employee
  brought the supplier in themselves is not guilt" (Lucas F. Marlworth, Mateo Y. Thornley) rest on 1–2 `false` answers
  each. They made the core stricter. This is safe against false submissions, but not for completeness. Keep them as they
  are; in the report to the team lead call them a "limit", not a "law".

### 2.5 Rehearsals: a consistency test, not proof
- **Fact:** The team's synthetic data generator (not included) names ADV13–ADV15 after Practice cases (Kofi/Merrmark,
  Nora/Ostmark, Lucas/Wei), the 1.4 threshold included.
- **Fact:** The same authors wrote the generator and the core from the same templates. In my run of the generator (seed
  710, Final scale, adversarial mode) only 294 entries have documents (1 895 documents). The traps are only the classes
  the authors already knew. The class from 2.1 is absent: the generator writes `bank_change_history` only for ghost
  employees.
- **Fact:** Rehearsal no. 8 ran on the same seed 710 as no. 7 (rehearsal no. 8 notes, line 5); the core fixes were
  tuned on this seed.
- **Fact:** "6 of 6 for 21 units" (the Practice cold-replay notes) is a repeat on the data the rules came from (923
  bought Practice entries, API answers known).
- **Estimate:** What you can trust: the core does not lose known cases and does not break on 1 million rows. What you
  cannot: "Final will have 0 false" or "2 units per guilty person".

### 2.6 Unit economics
- **Fact:** Practice: the search for the 6 guilty cost 923 units; the repeat with the finished rules cost 21.
- **Fact:** Site: "The one question that matters is who"; units are a second criterion with no scale.
- **Estimate:** The main risk on Final is missing guilty people, not overspending. One missed guilty person out of 20
  costs, by estimate, more than 10–20 units. A ceiling of 52 is reasonable for money schemes at 2 units each, if the
  rules transferred. If after F1 the share of findings with a name is low, the ceiling of 52 will close the search
  before the rules are checked.
- **Estimate:** Where units go to waste: probing look-alikes of the Pellwell type (1 unit each, rehearsal no. 8 notes);
  the fallback by entries after `next_request = None` (rehearsal no. 8 notes; reported fixed by a later commit —
  **Not checked**, I did not re-check). No entry is paid for twice: the cache is keyed by ID and the `Idempotency-Key`
  is deterministic (the team's PBC client).
- **Recommendation:** ask the team lead in advance for a conditional approval: +20–30 units above 60, only for schemes
  6–12 with the rule from 2.2, if F1–F2 gave fewer than 10 drafts.

### 2.7 Engineering at 1 million rows
- **Fact: memory.** The core holds a ledger of 1 million rows in 0.69 GB; the review gate reads the ledger through
  `csv.DictReader` — 1.79 GB (measured on synthetic data, seed 710, 453 146 entries). The core starts the gate as a
  subprocess while it holds its own ledger (`audit.py`). Free memory on the shared server at 01:42: 2.4 GB.
  **Estimate:** Rehearsal no. 8 passed on this machine, but the margin is thin: two parallel runs (the core developer +
  the second (reviewing) agent, morning plan, 09:30) or a spike from another service on the server can give OOM.
- **Fact: encoding.** The review gate opens the ledger as `utf-8`, the core as `utf-8-sig`
  (`cortea_fraud_agent/ledger_lib.py`). The schema check in the team's Final start script is also `utf-8-sig`. If
  Final has a BOM: the core works, the gate fails on `row["Entry number"]`, and every draft gets `error`. Fix: 2 lines,
  2 min.
- **Fact: format.** The Final start script compares only the column header. It does not check the memo format; on a
  different memo the detectors silently give 0 findings.
- **Fact: MCP at 1 million.** `check_claim` runs the review gate again on each call (`mcp_server.py`); this is ≈ 8 s
  and 1.8 GB for reading the ledger alone. "Median 0.8 s" in the Evidence Gate documentation is for the 45 165 entries
  of Practice. For a demo on Final: warm it up in advance or show it on Practice.
- **Fact: API.** 429/503: a retry with `Retry-After` (the team's PBC client). 401/403 are not cached and not retried —
  good. `status` counts units from the local log, not from the API: call `usage` before each wave.
- **Fact: two run sheets disagree.** The Final playbook: F1 at 10:15, ceiling 52, `--max-per-scheme 3`. The morning
  plan: F1 at 09:08, "≤ 60", `--max-per-scheme 4`, F3–F5 up to 60. One is needed.

### 2.8 Evidence Gate (`cortea_fraud_agent/mcp_server.py`)
- **Fact: protocol.** `initialize`, `tools/list`, `tools/call`, `ping`; notifications get no answer. This is enough
  for a stdio MCP. `resources/list` answers although capabilities do not declare it — harmless.
- **Fact: paths.** `records:` — a `realpath` check inside the folder; `doc-` — a strict regex. I found no way out of
  the folder.
- **Fact: the launch example in the docs does not work.** `--pbc client/pbc` → dataset = `pbc` → review gate:
  `META: '_dataset' must be 'practice' or 'final'` → every claim is `not_supported`. Checked on Cyrus C. Halworth
  (guilty) through a symlink `client/pbc`. Fix: `--dataset` in the docs, or the gate accepts any name.
- **Fact: honesty of the claims.** The line "this is a replay, not a blind test" in the Evidence Gate documentation is
  correct. Overstated: "documents decide" — the gate gives `ready_for_human_review` for the innocent Tara (2.1);
  "median 0.8 s" without the ledger size.

### 2.9 Other (less impact)
- **Fact:** `HOUSEHOLD_MATCH` is a substring of a name in the text (`review_gate.py`): the name of a household member in
  any field of a payment document gives a match.
- **Fact:** Check Q1 catches a reversal only by memo words and only if all entries are reversals (`review_gate.py`).
  There is no check "the error was caught and returned" by an offsetting entry, except for returned claims
  (`cortea_fraud_agent/detectors.py`). The challenge site, docs page: "Check whether it was caught and reversed". Add: an
  offsetting entry with the same document number or amount after the payment date → FAIL. 1 h.
- **Fact:** The address of a supplier's account holder matches an employee's home for 7 of 244 supplier accounts in the
  Practice cache: 1 guilty (Ostmark), 3 rejected by the API (Holfield, Monland, Merrmark), 3 not sent (Estham, Iskmill,
  Dorway). A matching address is frequent noise; the Nora rule holds only through its link to a goods receipt with no
  stores entry.

## 3. To do before 09:00 (by impact on the result)
1. Close 2.1 in the review gate and the core (60 min). Add Tara, Zara and Robin to `--self-test-practice` as expected
   FAIL.
2. Set `encoding="utf-8-sig"` in the review gate where it opens the ledger (2 min).
3. In the Final start script, after the download: the share of Payroll rows by `PAY`, Expense Claims by `EC`, Cash
   Disbursements by "AP pymt - … inv …"; below 80 %: stop and ask the team lead (15 min).
4. One run sheet instead of two (wave times, ceiling, `--max-per-scheme`). One run of the core and the review gate at a
   time, `free -m` before the run (15 min).
5. If time is left: the rule "benefit through a bonus" (2.2) only as a draft for the team lead, with a separate check
   before sending (2–3 h).

## 4. Not checked
- The format and schemes of Final (not released).
- A full run of `audit.py` on 1 million rows with a peak memory measurement: not done, so as not to load the shared
  server. Only the ledger reading by the core and by the review gate was measured.
- The team's automatic wave script in full and one of its later fixes: read only in parts.
- `cortea_fraud_agent/detectors_extra.py` (schemes 6–12, by the second (reviewing) agent): not read.
- One collision "old account = supplier account" found in the synthetic data, seed 710; its meaning was not analysed.

## Status after the review
- The core and the review gate now count an account match on someone else's payment only when the payment is
  disguised: the bank details were changed to that account, or the payee was keyed by hand and is not on the supplier
  list, and the entry does not openly name the employee.
- The three cases from 2.1 are part of `tests/test_practice_lookalikes.py`, which keeps them stopped.
- See README, "Known limit".
