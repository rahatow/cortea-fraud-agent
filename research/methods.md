# Methods with theory and a test on Practice (research by a research sub-agent, 2026-11-28)

Translated from the team's internal research notes (2026-11-28). Numbers come from private development runs unless a file in this package is cited.

Markers: Fact, Estimate, Unknown. The checks were written in the Python 3.9 standard library. The experiment scripts are not included.

Context: I read the challenge brief, the challenge documentation (data description, API reference, overview page), the team plan, the top of the team log, the internal Practice findings notes, the internal detector findings table and the second (reviewing) agent's ideas list. The PBC cache was empty (Fact): nobody had seen a PBC document yet, and no findings had been submitted in Practice yet.

Important caveats:
- numpy and pandas were not installed (Fact). All checks are written in the Python 3.9 standard library.
- "Known cases" are the shared conclusion of the agents, not confirmed labels. The sets of duplicate payments and of Corbridge come from the internal detector findings table, that is, from the same detectors. So the numbers below are (Fact), and each "hit / miss" is (Estimate).
- In 3 of the 5 Practice cases the beneficiary is not in the Preparer or Approver fields: payroll after leave, duplicate payments, Corbridge. Statistics on the free data can name at most about 2 people of 6 (Estimate). Only PBC documents will give the others.
- I did not check the traps Jordan, Laura, Dev and Vera: there is no ready set of suspicious entries for them.

---

## 1. Trap filter: job-conditioned enrichment (Mantel–Haenszel)
**What it is.** The method checks whether a person appears on suspicious entries more often than their job requires. The expected count (E) is computed inside "strata". A stratum is a group of entries that the job assigns to the same people: a supplier is assigned to an AP specialist, an amount falls into an approver's limit tier, a claim is filed by a specific employee. Source: Mantel & Haenszel, 1959, JNCI 22(4):719–748 ([PDF](https://jhanley.biostat.mcgill.ca/bios602/b-d-II-ch-1-2-3/MantelandHaenszel-1959.pdf)).

**How we apply it.** This is the theory behind three of the second (reviewing) agent's ideas: peer-group normalization by role, the indirect-benefit graph and the devil's-advocate gate.
1. F is the suspicious entries of a scheme, U is all entries of the same Source.
2. We choose the stratum in advance, from how work is assigned: authority_matrix (amount tier), supplier assignment, claimant. Choosing the stratum after the results are visible is not allowed.
3. For each person we compute O/E. O/E ≈ 1 means "explained by the job": this is an executor or a trap.

**Test on Practice (Fact).**
- Mei P. Hartson, second invoices of the duplicates: without strata O/E = 1.98. With the "supplier" stratum O/E = 1.00 (63 of 63).
- Aisha V. Blackwick: O/E = 1.00 (5 of 5).
- Morgan T. Fairbrook: with the "amount tier" stratum O/E = 1.00 (45 of 45). Conclusion: fully explained by the job.
- Signe H. Marlcombe, claims 450–499: without strata O/E = 3.97 (z = 15). With the "claimant" stratum O/E = 1.06.
- Emil K. Merwood: O/E 2.62 without strata, 1.06 with the "claimant" stratum.
- Leslie K. Dunman as claimant: O/E = 12.9 (73 of 103).

**Weak points (Fact).**
- Kofi on the duplicates depends on the choice of strata: z changes from 5.6 to 3.4 and to 2.0. So the strata must be fixed in advance.
- The per-person test did not single out Kofi on wire payments (O = 29, E = 23.4, z = 1.2). Only the edge test (method 2) found Kofi.
- The value `z=inf` in the script output is a code artifact (variance 0 when O = E). Read it as O/E = 1.00.

**What it gives (Estimate).** About 0 false submissions against executors. In the demo, a strong "explained by the job" chart. **Cost:** 2 h.

## 2. Edge test "person × counterparty" + BH / e-BH
**What it is.** An edge is a "person — counterparty" pair. For each edge we compute a binomial p-value (the probability of seeing such a skew by chance) against the company-wide rate. Then the list of edges goes through false discovery rate (FDR) control: Benjamini–Hochberg (BH) or e-BH. e-BH works under any dependence between the tests. Source for e-BH: Wang & Ramdas, 2022, JRSSB 84(3):822–852 ([arXiv](https://arxiv.org/abs/2009.02824)).

**Test on Practice (Fact).**
- Wire payments: 588 "Wire payment" entries, base self-approval rate 0.131, 55 payees with ≥3 wires.
  - Ostside Realty: p = 3.3e-12.
  - Lormont Planning: p = 1.5e-9.
  - Cambar Agency: p = 5.0e-6 (all three are Kofi, 100 % self-approval).
  - Lorford Counsel (Clara N. Merwell): p = 3.9e-5, total 1 869.30.
  - BH, q = 0.05 → 4 findings. The twins Nevley and Campoint (interest disclosed) were not singled out.
- Expense claims (whole-dollar 450–499, 312 claimants), BH → 4 findings:
  - Leslie: p = 9e-98;
  - Kenji D. Oakley: p = 6.5e-17;
  - Mateo D. Garwick: p = 4.9e-8;
  - Rafael N. Blackmore: p = 9.5e-5.
- e-BH with alternative 0.3 → 3 findings, without Rafael. I chose the alternative 0.3 after I saw the data, so this is not an honest choice made in advance.
- Conformal p-values within a job title → 0 findings. The minimum p is 1/(n+1) = 0.125 with 8 account executives.

**Conclusion (Estimate).** The power of the test comes from the number of entries per person, not from the number of peers. FDR controls "the pattern differs from the background", not guilt. Of the 4 claim findings, only Leslie matches the shared conclusion of the agents, and the team has refuted Rafael. Lorford / Clara N. Merwell is (Unknown). **Cost:** 1.5 h.

## 3. Decision rule: when to request an ID and when to submit a finding
**What it is.**
- Pandora's problem (Weitzman, 1979, Econometrica 47(3):641–654, [PDF](https://scholar.harvard.edu/sites/scholar.harvard.edu/files/weitzman/files/optimalsearchbestalternative.pdf)): which "box" to open for a fee and when to stop. With correlated boxes, Weitzman's rule also works (Gergatsouli & Tzamos, NeurIPS 2023, [arXiv](https://arxiv.org/abs/2301.13534)).
- Chow's reject threshold (Chow, 1970, IEEE TIT 16(1):41–46): decide only if the posterior probability (the probability after the evidence is taken into account) is above a threshold set by the cost of an error.

**How we apply it.**
1. If the judges measure only "correct / units", the optimum is 1 submission. The mean over the best k falls as k grows (Fact, arithmetic). So we need an explicit price of a unit, λ, in "culprits".
2. Request an ID if P(the ID gives a new provable culprit) ≥ λ (Estimate: λ ≈ 0.3–0.5).
3. Submit a finding if P(guilty) ≥ c_F / (c_F + c_T). Here c_F is the cost of a false submission and c_T is the gain from a correct one. If a false one costs 2 times more → threshold 2/3.
4. We calibrate P by entry type on Practice Wave 1: Beta(1,1) + outcomes, Laplace's rule.

**What it gives (Estimate).** It protects against "second IDs just in case". Each decision in the demo can be explained by a number. **Cost:** 1 h. Without PBC documents all probabilities are (Unknown).

## 4. Twins as decoys: estimating the false rate (target-decoy)
**What it is.** In proteomics (the science of proteins), the false discovery rate is estimated from hits in a database of decoys that are known to be false: Elias & Gygi, 2007, Nat Methods 4:207–214 ([doi](https://doi.org/10.1038/nmeth1019)). A close idea is knockoffs (artificial twins of variables): Barber & Candès, 2015, Ann. Statist. 43(5):2055–2085 ([doi](https://www.doi.org/10.1214/15-AOS1337)). The data generator itself adds an "innocent twin" to each scheme (challenge data documentation). These are free decoys.

**How we apply it.**
1. Decoys are records that exonerate: disclosures, delegations, void/refund.
2. The share of decoys among a detector's findings is an estimate of its false rate.
3. The decoy count goes into the review gate (`cortea_fraud_agent/review_gate.py`) and into the demo.

**Test on Practice (Fact).**
- Early payments: 159 suppliers, base rate of early payments 1.81 %. BH gives 1 finding: Corbridge, 7 of 32, p = 1.45e-6. But Corbridge is a supplier with a disclosed interest.
- The second by p is also disclosed: Dorway Propellant, p = 0.008. Another 7 disclosed suppliers show no skew.
- Conclusion: the test finds a case, not a person. A person who disclosed an interest cannot be the subject of a submission based on the ledger.
- In the edge test (method 2) the decoys Nevley and Campoint were not singled out: 0 hits on decoys.

**Cost:** 1 h.

## 5. ID selection with entity coverage (adaptive submodularity)
**What it is.** Greedy selection of the steps with the largest expected gain is close to optimal if the gain diminishes (adaptive submodularity): Golovin & Krause, JAIR 42:427–486, 2011 ([JAIR](https://jair.org/index.php/jair/article/view/10731)). A close work is cost-effective search for rare positives: Jiang, Garnett & Moseley, NeurIPS 2019 ([paper](https://papers.nips.cc/paper/8734-cost-effective-active-search)).

**How we apply it.** This is the theory behind the second (reviewing) agent's ideas of an information-gain selector for one ID and of cross-linking document details across cases. PBC returns "records of people and companies" for an entry. The value of an ID = Σ over unresolved entities (person, supplier, bank), multiplied by P(the entity is revealed). We select IDs greedily.

**Test on Practice (Fact).** Entries of different cases do not overlap: 0 shared. Kofi is on 28 of 272 duplicate entries and on 1 Corbridge entry (GJ-2025-0014650). Whether PBC returns the approver's records is (Unknown).

**What it gives (Estimate):** a saving of 1–3 units on Final. **Cost:** 1.5 h.

## 6. What not to build: autoencoders and general anomaly detection
**What it is.**
- Schreyer et al., 2017 ([arXiv 1709.05254](https://arxiv.org/abs/1709.05254)): an autoencoder (a neural network that learns to reconstruct normal entries) for anomaly detection in journal entries.
- Gronewald, Scherer, Mehdiyev, Oct. 2026 ([arXiv 2610.06133](https://arxiv.org/abs/2610.06133)): for PCA, AE and VAE, ≥ 95.8 of ~98 findings in the top 100 are one anomaly type. The authors propose to measure "type coverage" within the review budget. I took these numbers from a summary of the abstract; I did not read the full text.

**Test on Practice (Fact).** I built an HBOS-like score (the sum of the "rarities" of an entry's features; HBOS is a histogram-based anomaly detector) on 13 features over 45 165 entries.
- None of the 5 types reached the top 1000.
- Kofi: first hit at rank 156.
- Duplicates: first hit at rank 2 262.
- Payroll after leave: at rank 20 703.
- Corbridge: at rank 13 622.
- The top 20 are Treasury and Property.

**Conclusion (Estimate).** Do not spend time on a general anomaly detector. In the demo, show a "type coverage" table. **Cost:** 0.5 h.

## 7. An LLM ensemble as a check: model errors are correlated
**What it is.**
- Kim et al., ICML 2025 ([PMLR](https://proceedings.mlr.press/v267/kim25e.html)): when two models are wrong, in 60 % of cases they give the same wrong answer. Model votes are not independent.
- Khan et al., ICML 2024, Best Paper ([PMLR](https://proceedings.mlr.press/v235/khan24a.html)): a debate between two models raised judge accuracy from 48 % to 76 %.
- AuditCopilot, 2025 ([arXiv 2512.02726](https://arxiv.org/abs/2512.02726)): an LLM for journal entries. The abstract claims more than the text of the paper.

**How we apply it.** This is the theory behind the second (reviewing) agent's devil's-advocate gate idea.
1. The "Defender" must name the record that exonerates (disclosure, delegation, void, O/E ≈ 1).
2. The "Prosecutor" must name a `document_id`.
3. Diversity comes from different input evidence, not from different models. We do not add up model votes as if they were independent.

**Cost:** 1–2 h. It cannot be checked without PBC documents (Unknown).

Also suitable for parsing PBC documents (the second (reviewing) agent's idea of cross-linking document details): record linkage after Fellegi–Sunter (JASA 64(328):1183–1210, 1969). The likelihood ratio (how much more likely a match of details is for "the same person" than for "different people") is compared with two thresholds: "link", "manual review", "no link". This is how we match the bank, address and name from a PBC document against the staff directory. **Cost:** 1.5 h.

Sources I did not check: Benford / Nigrini, group testing. Group testing does not suit us in any case: the fee is charged per ID, not per request (Fact, challenge API documentation).

---

## Top 3 before the final
1. **Method 1 + method 2 in one module**, "explained by the job / edge test + e-BH", 3 h. The module gives a list of candidates and a trap filter before PBC.
2. **Method 3**, the λ and Chow rule, 1 h. Calibration on Practice Wave 1. This wave is the only way to learn how often documents name the beneficiary.
3. **Method 4**, decoys, 1 h. It gives input for the review gate and the "estimated false rate" number in the demo.

Almost none of the other teams will treat traps and twins statistically. The usual stack is "detector → LLM reads the document". We use the fact that the generator itself adds a twin and a trap to each scheme. The twins work as a free decoy database: from them we estimate the false rate before the first submission. Traps are cut off by the number "O/E = 1.00 with a job-based stratum": Mei 63 of 63, Morgan 45 of 45, Signe 1.06. This is visible on one chart, and an auditor-judge can check it by hand. This needs knowledge of proteomics and of epidemiology tests from 1959, not only ML. So few teams have this approach (Estimate).
