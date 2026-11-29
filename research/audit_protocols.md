# Audit protocols and the Practice coverage matrix (Anron Manufacturing)

Translated from the team's internal research notes (2026-11-28). Numbers come from private development runs unless a file in this package is cited.

Author: a methodology subagent of the core developer, 2026-11-28. The statuses in the matrix were counted from the PBC cache at the time of writing (775 packages, 3,752 documents). They were not copied from reports.

## 0. The distinguishing question: the answer

**Fact (at the time of writing, when five of the six were confirmed; all six are in [METHODOLOGY.md](../METHODOLOGY.md), section 4):** Five confirmed people cover schemes 2, 3, 4 (two people) and 5 of the challenge description. Schemes 1 and 8 were taken as far as documents, with a negative result: 6 and 3 rejected submissions. **Six scheme types have neither a guilty person nor a procedure taken as far as documents across the population:**

| # | Scheme (challenge description) | What is in the cache | What is missing |
|---|---|---|---|
| 6 | Purchases split under a limit | 21 `purchase_order` out of 7,336 AP invoices; 2 samples from wave 9 were checked for "the warehouse is real", not for splitting | orders of one week, one supplier, one requester; who the requester is |
| 7 | Prices drifting up at one supplier | 21 `supplier_invoice` with lines; in the ledger only a "date vs invoice amount" correlation, not the unit price | unit price by line against `item_master`; who approved |
| 9 | Stock and assets "disappear" (write-offs) | 2 `stock_count_sheet` out of 24, 1 `asset_record` out of 99 | 22 count sheets; who counted, who explained the shortage |
| 10 | Stock counted but not there | 2 `stock_movements`, both only page 1 (200 lines); page 2 is not requested through the API | reconciliation "counted = per books" against movements; only the size of the variance was checked, but the sign of this scheme is a zero variance with no movements |
| 11 | Costs recorded as assets | 1 `asset_record` (`asset_record-40161`) for 99 fixed-asset additions (7.78 million) | asset description, requester, capitalisation threshold; 7 additions with no approver |
| 12 | Sales that aren't real | 26 `customer_master` out of 666 customers, 4 `receipt_advice` out of 7,069 receipts | the customer's payer account against the payee accounts of outgoing payments; customer owners against employees and their families |

**Schemes where "nobody takes money" (the books are improved to meet a target): 8, 10, 11, 12** (and part of 9, if a write-off is hidden). Of these, only 8 was taken as far as documents. **Estimate:** the criterion "money → account of a person or a family" does not fire for 10 and 11 by construction: there is no money. There, the document shows who signed the count, who coded the invoice as an asset, and who approved. All five team tools (the core, the review gate `cortea_fraud_agent/review_gate.py`, the cache reconciliation script, wave selection) rank by the money link, so these schemes did not get into the purchases. This is the main gap of the method.

**Caveat (fact, team log 16:36):** Cortea said "the guilty are only the main participants, the beneficiaries". For schemes without money, the benefit is a target: the AE bonus (4% × Booked Q4 when Booked ≥ Target), a covenant, a plan. The covenant in Q4 was met with a large margin (TL-01: leverage 2.57 against a limit of 3.5; interest cover 7.51 against a minimum of 4.0), so the "covenant" motive is weak. **Unknown:** whether `personnel_file` or `bonus_plan_statement` holds targets for the warehouse, production or finance.

**Structural facts of the ledger that narrow the search:**
1. There is one write-off account: `INVENTORY ADJ 001`, 24 entries `SC-2025-Qn-SITE-0m` (6 sites × 4 quarters). Cyrus or Clara prepares them, Kofi D. Mercombe approves. Schemes 9 and 10 live only here and in the count sheets. 2 of 24 were purchased.
2. `FIXED ASSET 001` receives only AP invoices: 99 entries, 17–18 suppliers. There are no manual journals to assets. Scheme 11 lives in the coding of these 99 invoices.
3. General = accruals 1,169, reclasses 429 (expense ↔ expense, they do not change profit), wires 588, depreciation 13. There are no manual journals to revenue, COGS or inventory.
4. Customers never get money back: 0 refunds in Cash Receipts. "Refund" and "lapping" schemes are impossible per the ledger (a receipt always equals one invoice).

## 1. Protocol template (after the organizers' example in the challenge description)

The Dorway/Pemwood example sets 7 steps. Every procedure below reduces to them:

| Step | What | Source |
|---|---|---|
| 1 | A lead in the ledger (a pattern, not a verdict) | `ledger.csv` |
| 2 | The norm for this pattern (terms, policy, limit) | `records/policy`, `vendor_master`, contract |
| 3 | The document of the action: who ordered, received, entered, approved, signed | PBC for the entry |
| 4 | An independent source against the action (warehouse, bank, registry, receipt, movements) | PBC, `records/` |
| 5 | The link from the person to the benefit (account, ownership, bonus, target) | `account_holder`, `registry_extract`, `personnel_file`, `incentive_statement` |
| 6 | Disclosed or hidden | `records/disclosures/all.csv` |
| 7 | Behaviour: pressure, explanations, refusal to correct | `entry_correspondence` |
| Look-alike | the same pattern, but disclosed, corrected or allowed by policy | — |
| Trap | a performer whose name is in the ledger because of the job role | Preparer / Approver |

A conclusion is stated only with steps 3 + 4 + (5, or, for schemes without money, "who signed the wrong document" + whose target it is).

## 2. Procedure catalogue

### 2.1 Standards: what is required

| Standard | Requirement | Procedure on the Practice data |
|---|---|---|
| ISA 240 §32–33, PCAOB AS 2401 §58–67 | Management override of controls: (a) journal entry test, (b) accounting estimates for bias, (c) unusual significant transactions | 2.3; year-end accruals; purchase of warehouse SITE-07, dividend 900,000, RCF |
| ISA 240 §27, AS 2401 §41 | Presumed risk in revenue recognition | 2.5: cut-off, bill-and-hold, credit notes after the period, fictitious customer |
| ISA 315, AS 2110 | Understand processes and controls, find places with no control | `access_rights`, `authority_matrix`, `delegations`, policies; covered by a separate note on controls |
| ISA 330 | Response to risk: test of controls + substantive test | for each pattern, the documents of steps 3 and 4 |
| ISA 500 | Reliability: external document > internal; original > copy | registry, bank, receipt > voucher, memo |
| ISA 505 | External confirmations | `bank_statement`, `account_holder`, `registry_extract`, `receipt_advice`, `loan_statement` |
| ISA 520 | Analytical procedures: expectation → variance → explanation | margin, turnover, DSO / DPO, expense by month |
| ISA 530 | Sampling: stratification, targeted selection, error projection to the population | one sample per transaction type (wave 20) is a selection to understand the process, not a population test |
| ISA 550 | Related parties: identify, reconcile with disclosures, transactions outside the normal course of business | owners of suppliers AND customers AND landlords against employees and their families |

### 2.2 The ACFE tree: scheme → test → evidence → look-alike

| Branch | Scheme | Ledger test | Evidence document | Typical false signal |
|---|---|---|---|---|
| Corruption | Conflict of interest (purchasing) | payment faster than terms, new supplier, one requester | owner registry + personnel file + PO + goods receipt with no warehouse record | disclosed interest; matching address or name |
| Corruption | Conflict of interest (sales) | discounts, credit notes, long terms to one customer | `customer_master`, customer registry, credit note, who approved | market discount under a contract |
| Corruption | Kickback, overpricing | unit price rises at one supplier with one approver | invoice lines against `item_master`, PO, correspondence | indexation under a contract |
| Corruption | Bid rigging | one winner, no competitors | PO, contract_file, onboarding | single source |
| Asset misappropriation, cash receipts | Skimming, cash larceny, lapping | receipt ≠ invoice, shifted allocations, bad-debt write-offs | `receipt_advice`, `bank_statement` | partial payment |
| Billing | Shell company | payee not on the list, no address, account = employee's account | `payee_setup`, `account_holder`, `personnel_file` | one-off lawyer or notary |
| Billing | Pay-and-return, double payment | one invoice twice, suffixes R / -1, transposed digits | `vendor_change_history`, `bank_notice`, refund in Cash Receipts | a duplicate that was reversed |
| Billing | Personal purchases | OFFICE, REPAIRS invoices with no order, delivery to a home address | PO, delivery address, goods receipt | — |
| Payroll | Ghost, falsified hours, rate, commission | employee with no timesheet, pay jump, bonus | `payslip`, `timesheet`, `personnel_file`, `incentive_statement` | severance pay, holiday pay |
| Expense reimbursement | Mischaracterized, overstated, fictitious, multiple | round amounts, under the threshold with no receipt, repeated amount and date | `claim_form` against `expense_receipt` | per diems under policy |
| Payments | Payee substitution, forged approval | account change before a payment, "approved as" another person's ID | `entry_change_history`, `wire_instruction` | factoring |
| Inventory and assets | Theft, fictitious write-off, fictitious shipment | shortage on one item, shipment with no invoice | `stock_count_sheet`, `stock_movements`, `dispatch_record` | natural shrinkage ±2% |
| Financial statements | Fictitious revenue | customer with no payment, payment from company money | customer's bank, customer registry, `dispatch_record` | long payment terms |
| Financial statements | Cut-off, bill-and-hold, channel stuffing | invoice in the last days, shipment later, credit later | `sales_order` (release override), `dispatch_record`, `credit_note`, contract | advance billing contract |
| Financial statements | Concealed liabilities | January invoices for December services with no accrual | supplier invoice (service period), accrual | immaterial delay |
| Financial statements | Asset valuation | stock per books with no movements, zero count variance | count sheet against movements | — |
| Financial statements | Capitalising expenses | repairs, maintenance, software, training on `FIXED ASSET` | `asset_record`, invoice (description), PO | an upgrade that extends useful life |
| Financial statements | Reserves (cookie jar) | accrual → reversal in the chosen quarter | `journal_voucher` (Reason, Reverses entry) | normal accrual reversal |
| Financial statements | Disclosures | covenant certificate ≠ calculation from the TB | `covenant_certificate` against `trial_balance` | a different EBITDA definition |

### 2.3 Journal entry test (ISA 240)

Order: (1) completeness: the ledger total = the trial balance; (2) selection by criteria; (3) documents for the selected entries; (4) who prepared, who approved, when it was changed.

| Selection criterion | Field | What to look for in the document |
|---|---|---|
| Manual (not SYSTEM) | Preparer | `journal_voucher`: Reason, Approval route (workflow / override) |
| Self-approved | Preparer ID = Approver ID | `entry_change_history`: "approved as p-…" |
| End of period, after close | Posting date, last 3 days | Reason, reversal in the next period |
| Rare account pair | Account | the only entries of their kind |
| Round amounts, under a limit | Debit | `authority_matrix` |
| Rare preparer for the source | Preparer × Source | role in `access_rights` |
| Reversal, void, correction | Memo | what was corrected, by whom, whether it was noticed before payment |
| Reclasses | Memo "Reclass … per account review" | whether it changes profit, an asset, a covenant |
| Changes after posting | — | `entry_change_history` is not empty |

### 2.4 Reconciliations and confirmations

| Procedure | Steps | Evidence |
|---|---|---|
| Bank | each outgoing payment → `bank_statement` → account holder | `account_holder` |
| AP / AR subledger to the general ledger | invoice ↔ payment 1:1, balances = `opening_items` + movements | ledger, `trial_balance` (covered by a separate note on balance reconciliations) |
| Three-way match | PO (who ordered, price) ↔ goods receipt (who received, warehouse record) ↔ invoice (price, terms) | 3 documents of one AP package |
| Master data | supplier, payee, employee, customer: address, account, owner, who created it, when it was changed | `vendor_master`, `payee_setup`, `customer_master`, `*_change_history` |
| Payroll-to-HR | payroll register ↔ personnel file ↔ timesheet ↔ account | covered by a separate note on balance reconciliations |
| Inventory roll-forward | opening balance + receipts − shipments ± count = closing balance, in quantity by item | `stock_movements`, `stock_count_sheet`, `item_master` |
| Fixed-asset roll-forward | opening + additions − disposals; depreciation by recalculation | `asset_record`, ledger |
| Cut-off | last and first 10 days: invoice ↔ shipment ↔ goods receipt | `dispatch_record`, `goods_receipt` |
| Unrecorded liabilities | January payments and invoices → service period → was there an accrual | `supplier_invoice` |
| Analytics | margin, DSO, DPO, turnover, expense by account by month; Benford; Beneish (needs 2 years; here there is 1, so it does not apply) | ledger |

### 2.5 Segregation of duties and access rights

Covered by a separate note on controls. Protocol: role → rights (`access_rights`) → actual actions in the documents → conflict "created + ordered + received" or "prepared + approved" → limit (`authority_matrix`) → delegation on the date.

### 2.6 What audit products do

| Product | Standard tests |
|---|---|
| MindBridge | risk score for each entry: rare account pair, unusual amount for the account, manual, end of period, weekends, reversals, duplicates, Benford, outlier preparer, "flow analysis" of rare flows |
| Caseware IDEA, ACL / Galvanize | invoice duplicates (fuzzy), number gaps, employee = supplier (address, account, phone), splitting under a limit, weekend payments, stratification, Benford, ageing, master-data reconciliation |
| DataSnipper | matching a document to the ledger: amount, date, counterparty from the PDF against the line (three-way match, vouching) |
| Inflo | full population: revenue-to-cash (invoice → payment → bank), JET under ISA 240, analysis by preparer |

From this list, these were not done on Practice: **revenue-to-cash up to the customer's bank**, **customer master-data reconciliation**, **quantity roll-forward of inventory**, **vouching of assets**.

## 3. Coverage matrix

Status: **D**: taken as far as documents across the population or for all selected items; **L**: ledger only (or 1–2 samples); **N**: not done. The source of the status is in brackets.

| # | Scheme | Standard procedure | Status | Result | Who |
|---|---|---|---|---|---|
| 1 | Supplier owned by an employee | ISA 550: registry × personnel files × disclosures; PO, goods receipt, onboarding | D (276 registry extracts, 350 personnel files; team log 23:00, 23:15) | 6 rejected submissions: Pellwell, Zimgate, Merrmark, Quorport, Havwood, Holfield, Monland. **Gap:** `goods_receipt` exists for 20 invoices out of 7,336, so the step "received it personally, the warehouse did not record it" was checked only there | core developer, second (reviewing) agent |
| 2 | Invoice paid twice, sometimes into another account | duplicates (fuzzy), `vendor_change_history`, `bank_notice` | D (wave 13, 249 supplier histories) | Callum: confirmed; Mei P. Hartson (flag removal): rejected | core developer |
| 3 | Claims larger than receipts, a receipt used twice | `claim_form` × `expense_receipt` | D for 23 claims out of 2,069 (1.1%); in the ledger: per diems, repeated amounts | Emil: confirmed; Leslie: rejected. **Gap:** apart from the 23 purchased, the "claim vs receipt" match is impossible from the ledger | core developer, second (reviewing) agent |
| 4 | Supplier nobody can find; employee's account | `payee_setup`, `account_holder` × personnel files | D for 108 off-list payees (waves 14–15) except ~22 one-off ones | Clara, Cyrus: confirmed; Kofi D. Mercombe, Kofi P. Pemley: rejected | core developer, second (reviewing) agent |
| 5 | "Ghost employees" | payroll-to-HR, account holder | D (337 of 350 payroll accounts) | Lucas K. Fairmore: confirmed; Jonas: rejected | core developer |
| 6 | Splitting under a limit | groups "supplier + week + requester" under the threshold; PO | **L** (statistical sweep notes, section 4: best p = 0.004, which is noise; wave 9: 2 samples, the warehouse was checked, not splitting) | no conclusion | statistical sweep |
| 7 | Price rise at a supplier | unit price by invoice line × `item_master` × approver | **L** (statistical sweep notes, section 4: "date vs invoice amount" correlation, z ≤ 2.1; unit price was not checked) | no conclusion | statistical sweep |
| 8 | Sales in the wrong period | cut-off, `sales_order` release override, `dispatch_record`, credit after the period, bonus | D (waves 9, 10, 18–19; 22 `sales_order`, 8 `incentive_statement`) | 3 rejected: Leslie (sales), Omar F. Carrman; 92 manual invoices = advance billing contracts | core developer, second (reviewing) agent |
| 9 | Stock and assets disappear | count sheets, write-offs, fixed-asset disposals | **L** (2 sheets out of 24; inventory and assets notes, section A: "variances of ±2% are noise") | no conclusion. Fixed-asset disposals in the ledger: 0 | second (reviewing) agent |
| 10 | Counted, but not there | count sheet × `stock_movements` × ledger | **N** (movements in the cache: 2 files of 200 lines, page 1; the "book = counted" match against movements was not done) | — | — |
| 11 | Costs as assets | vouching of fixed-asset additions: description, PO, threshold, useful life | **L** (statistical sweep notes, section 4: "99 entries from 18 equipment suppliers"; 1 `asset_record`) | no conclusion | statistical sweep, second (reviewing) agent |
| 12 | Sales that aren't real | revenue-to-cash up to the payer's bank; customer owners | **L** (team log 16:10: matching amounts and name roots; 26 `customer_master` out of 666) | "unknown: money through accounts outside the ledger" | core developer, second (reviewing) agent |
| — | Other: kickbacks, customer as a related party, landlord as a related party, accruals and concealed liabilities, covenant and disclosures, bonus and commission, treasury | 2.2–2.4 | **L** / **N**: Treasury and Bank had 0 documents before wave 20; accruals: 1,169 entries, cut-off recalculation not done; covenant certificates not recalculated from the TB | — | — |
| — | Journal entry test, ISA 240 | 2.3 | **L** (self-approval and limits: the opportunity (rights and limits) notes; reclasses and accruals with documents: only from wave 20) | — | second (reviewing) agent |

## 4. Work cells for phase 2

| Cell | Schemes | Report |
|---|---|---|
| A | reading the wave 20 packages: General (101) | phase 2 report on wave 20, General |
| B | reading the wave 20 packages: AP, Treasury, Bank, CD, EC, CR, Property (45) + wave 21 (22) | phase 2 report on wave 20, AP and treasury |
| C | 9, 10: counts, movements, quantity roll-forward | phase 2 report on inventory counts |
| D | 11: capitalisation, vouching of 99 fixed-asset additions, depreciation | phase 2 report on capitalisation |
| E | ISA 240 JET, accruals and liability cut-off, covenant recalculation | phase 2 report on JET and accruals |
| F | 6, 7: splitting and unit price from documents | phase 2 report on splitting and price |
| G | 12 + customer as a related party, credit notes, AE bonus | phase 2 report on customers and round-trips |
| H | 3 (second line): claims by ACFE family, `expense_claims_list` | phase 2 report on expense claims |

The phase 2 results are collected in one internal summary (not part of this package).
