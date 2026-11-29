# Open data for testing (research by a research sub-agent, 2026-11-28)

Translated from the team's internal research notes (2026-11-28).

Fact = checked on the dataset page. Estimate = our estimate. Nothing was downloaded.

## Main conclusion
- No open dataset is real, labelled and includes company records (approver, limits, delegations, declarations of interest) at the same time. (Fact for the pages checked. Estimate: such a dataset most likely does not exist at all.)
- The labelled datasets are synthetic: VynFi, ERPsim Würzburg, deepAD. The real datasets have no labels: Chicago and Philadelphia payments, UK spend, NYC and Chicago payroll, BPI 2019.
- Real data tests the detectors on real distributions: duplicates, split purchases, price drift, payroll matched against the staff list. Open data cannot test how we name a beneficiary from documents: the records folder must be generated.

## Ranking (Fact = checked on the page, Estimate = our estimate)

| # | Dataset, URL | Real? | Licence | Size | Schemes it tests | Labels | Conversion | Risks |
|---|---|---|---|---|---|---|---|---|
| 1 | VynFi JE 1M — huggingface.co/datasets/VynFi/vynfi-journal-entries-1m | synthetic (DataSynth 5.29 generator) (Fact) | Apache-2.0 (Fact) | 1,093,555 rows, 10 companies, 12 months (Fact) | split purchases (SplitTransaction), fictitious sales (FictitiousTransaction, RevenueManipulation), cut-off (LatePosting anomaly); 20 fraud_type values in total, only 4 are named (Fact) | is_fraud, fraud_type, is_anomaly, anomaly_type (Fact) | 3–5 h (Estimate) | publisher unknown; the fraud share in the documentation is contradictory (5.82% / 6.92%) (Fact); no approver (Fact) |
| 2 | ERPsim Würzburg — informatik.uni-wuerzburg.de/…/erp-fraud-data/ (paper arXiv 2206.04460) | synthetic, from the SAP game ERPsim (Fact) | not stated (Fact) | ~190 MB; 5 runs of 32–55 thousand entries each, fraud 24/50/86 (Fact) | 12 scenarios: kickback (price increase, similar to price drift), larceny (false invoices, write-off as scrap = missing stock, excess purchases, delivery to a private address) (Fact) | yes, at entry level, plus feature labels by experts (Fact) | 6–10 h (Estimate) | the combined table drops the ID columns and the O2C schemes (Fact), so the raw BKPF/BSEG tables are needed (Estimate); columns not checked |
| 3 | Philadelphia City Payments FY2017 — opendataphilly.org/datasets/city-payments | real (Fact) | City of Philadelphia License, "as is" (Fact) | ~$4.2 billion in payments; row count not checked | duplicate payment, split purchases, supplier concentration; price drift only weakly (no unit price) (Estimate) | no | 2 h (Estimate) | FY2017 only; no salaries (Fact) |
| 4 | Chicago Payments — data.cityofchicago.org (s4vu-giwb) | real (Fact) | "See Terms of Use" (Fact) | 490,813 rows, 1996–2026 (Fact) | duplicates, split purchases by contract, supplier frequency | no | 2–3 h (Estimate) | data older than 2 years is aggregated by vendor+contract (Fact): only recent rows work for duplicates; no invoice number, only voucher (Fact) |
| 5 | UK "spend over £25,000" (gov.uk / data.gov.uk, per department) | real (Fact) | probably OGL v3, not checked | monthly CSV files | duplicates by Transaction number, amount drift per supplier; splits below £25k are not visible (Estimate) | no | 3–4 h (columns differ between departments (Fact)) | check the licence for each file |
| 6 | NYC Citywide Payroll — data.cityofnewyork.us (k397-673e) | real (Fact) | not stated on the page | ~7.34 million rows, FY2014–2026, 17 columns (Fact) | ghost employee (payroll matched against the staff list, plus injected fictitious employees) (Estimate) | no | 2 h (Estimate) | full names of real people |
| 7 | Chicago Employees — data.cityofchicago.org (xzkq-xp2w) | real (Fact) | "See Terms of Use" (Fact) | ~31,744 rows, 8 columns (Fact) | staff list for ghost employee | no | 1–2 h (Estimate) | full names; no managers and no bank accounts |
| 8 | BPI Challenge 2019 — data.4tu.nl/articles/dataset/BPI_Challenge_2019/12715853 | real, anonymised (Fact) | CC BY 4.0 (Fact) | XES 728.6 MB; 251,734 line items, 1.6 million events, 627 users (Fact) | price drift (price change), payment without goods receipt, 2-way/3-way match (Estimate) | **no fraud labels** | 6–10 h (Estimate) | amounts are shifted linearly (Fact); the value fields are not described on the page |
| 9 | deepAD fraud_dataset_v2.csv — raw.githubusercontent.com/GitiHubi/deepAD/master/data/fraud_dataset_v2.csv | synthetic (according to the paper, a sample from PaySim) (Estimate) | GPL v3 (repository) (Fact) | 27 MB (Fact); 533,009 rows, 70 global + 30 local anomalies (according to the paper) (Estimate) | only "unusual amount and account"; no dates, users or memo (Estimate) | yes (Estimate) | 1 h | weak fit; the real SAP dataset A from the paper is not public (Fact) |
| 10 | SEC AAER — sec.gov/enforcement-litigation/accounting-auditing-enforcement-releases | real cases (Fact) | public documents | 3,349 records, PDF complaints and orders (Fact) | qualitative tests: cut-off, round-tripping, capitalisation of expenses (Estimate) | as text | 1–2 h per case | manual review |

Weak fit:
- Bao et al. JAR 2020 (jarfraud.github.io/FraudDetection): AAER labels at firm-year level, 146,045 records, no journal entries (Fact).
- PaySim and credit card data: outside accounting.

Not checked (pages did not open or were not found):
- DataSynth (mivertowski/SyntheticData, Apache-2.0 according to a search snippet). All pages returned 404. According to the snippet, it has the packages `payroll_ghost` and `vendor_kickback`. The generator can also create company records (the VynFi config has 300 suppliers and 200 employees (Fact)), but it is a generator, not real data.
- DIB General Ledger (Gronewald 2026, 256,232 rows, 850 labelled entries, 8 labels M1–M8; Fact from arXiv 2610.06133): the dataset URL was not found.
- Not searched: SAP IDES and ERP demo data, a direct Kaggle search, USAspending, EU FTS beneficiaries, ACFE cases.

## Top 3 to test first (as of 2026-11-28)

**1. VynFi JE 1M: labels, GL and trial balance in one dataset.**
- Files (Fact: names from the HF API. Estimate: the `resolve/main` path is built by the standard HF pattern):
  - `https://huggingface.co/datasets/VynFi/vynfi-journal-entries-1m/resolve/main/data/train-00000-of-00003.parquet` (and also `-00001`, `-00002`);
  - `…/resolve/main/trial_balances.parquet`, `chart_of_accounts.parquet`, `star_schema/dim_preparer.csv`.
- Column mapping:
  - entry number ← `document_id`;
  - posting date ← `posting_date`;
  - source ← `source` (or `document_type`);
  - memo ← `header_text` + `line_text`;
  - account ← `gl_account`;
  - debit / credit ← `debit_amount` / `credit_amount`;
  - preparer ← `created_by`;
  - approver ← **none**, leave empty or generate.
- Records:
  - trial balances ← `trial_balances.parquet`;
  - staff list ← `dim_preparer.csv`;
  - suppliers ← `trading_partner`;
  - limits, delegations, declarations — generate.
- How to test: recall by `fraud_type` (SplitTransaction, Fictitious, Revenue, LatePosting). Find out the other 16 fraud_type values after download.

**2. Philadelphia Payments FY2017: real AP data for duplicates and split purchases.**
- URL (Fact): `https://phl.carto.com/api/v2/sql?q=SELECT+*+FROM+city_payments_fy2017&filename=city_payments_fy2017&format=csv&skipfields=cartodb_id,the_geom,the_geom_webmercator`
- Fields (Fact): fy, fm, check_date, document_no, dept, department_title, char_, character_title, sub_obj, sub_obj_title, vendor_name, doc_ref_no_prefix, doc_ref_no_prefix_definition, contract_number, contract_description, transaction_amount.
- Column mapping:
  - entry number ← `document_no`;
  - posting date ← `check_date`;
  - source ← `doc_ref_no_prefix` (for example, PVXX = payment voucher);
  - memo ← `sub_obj_title` + `contract_description`;
  - debit: expense account ← `char_`-`sub_obj` (per `dept`);
  - credit: bank account, amount ← `transaction_amount`;
  - preparer and approver ← none.
- Records: suppliers.csv from `vendor_name`.
- How to test:
  - precision on a "clean" background: how many false alarms the detector gives on a real distribution;
  - recall: inject 20–50 duplicates and split purchases.
- Fallback: Chicago Payments, `https://data.cityofchicago.org/api/views/s4vu-giwb/rows.csv?accessType=DOWNLOAD` (Estimate: standard Socrata address). Mapping: VOUCHER NUMBER, CHECK DATE, AMOUNT, VENDOR NAME, CONTRACT NUMBER, DEPARTMENT NAME (Fact).

**3. Chicago Employees: staff list and payroll for ghost employee.**
- URL (Estimate: standard Socrata address): `https://data.cityofchicago.org/api/views/xzkq-xp2w/rows.csv?accessType=DOWNLOAD`
- Fields (Fact): Name, Job Titles, Department, Full or Part-Time, Salary or Hourly, Typical Hours, Annual Salary, Hourly Rate.
- How to build:
  - records/staff ← Name, Job Titles, Department;
  - ledger: monthly salary entries (Annual Salary / 12), memo ← Name, account ← salary account per Department;
  - inject 10–20 "ghosts": payroll rows with no record in staff, and also duplicates.
- For more volume, use NYC payroll instead of Chicago: Payroll Number, Agency Start Date, Leave Status (Fact).

ERPsim Würzburg has the best labels (12 expert schemes), but it is not in the top 3. Its columns are not checked. Its licence is not stated. The raw tables most likely must be built from BKPF/BSEG. It is the first candidate for tomorrow.

Nothing was downloaded. No files were created.
