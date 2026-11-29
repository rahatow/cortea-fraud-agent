# Cortea fraud-risk agent

A fraud-risk assistant for audit engagements. It reads the client's general ledger and company records, flags cases
with risk indicators across 12 fraud-risk schemes for auditor review, suggests the one document to request from the
client (PBC request) for each case, and shows the chain from every finding to its evidence.
**AI supports. Auditors decide.**

## Results at a glance

| Case | What happened |
|---|---|
| Practice (45,165 entries, 6 people to find) | All 6 named. 20 PBC requests from an empty start. The review gate stops all 13 look-alikes the API rejected. |
| Final (Bnron Manufacturing: 1,077,766 lines, 460,795 entries, 20 people to find) | 14 findings submitted, 100 PBC units. Results are announced after the event. |
| Same model with and without the gate (19 Practice answers, `gemini-4-hydrogen`) | Alone: 4 of 6 found, 4 of 13 cleared people named. Behind Evidence Gate: 6 of 6, 0 of 13. In-sample: the gate rule was built on these answers. |
| Tests | 81 tests, 3 runs with identical results. |
| Partner technologies | Cortea, Google Gemini, ClickHouse and Aikido, each with what we used it for: [Partner technologies](#partner-technologies). |

## How it works

```mermaid
flowchart TD
    A[Ledger + company records] --> B[12 scheme detectors]
    B --> C["Opportunity: rights, limits, delegations"]
    C --> D[Free look-alike checks]
    D --> E[Evidence score]
    E --> F{{"STOP: auditor approves the PBC batch"}}
    F --> G[PBC documents from the client]
    G --> H["AI roles: judge, reader, defender, writer<br/>mode: api | mcp | none"]
    H --> I["Review gate: 8 checks"]
    I --> J{{"STOP: auditor approves the finding"}}
    J --> K[Cortea API]
```

AI roles cannot name a person; only the review gate can.

## What we learned (for audit teams)

- **A control breach alone proves nothing.** On Practice we sent 13 wrong findings before all 6 were found.
- **The change history of a record is the most valuable single document.** 3 of the last 4 Final findings came from "record created by".
- **Match addresses and accounts across documents, not names.** Weswell, Garworth, Radman: a supplier or payee account at the employee's home address. Every surname match was false.
- **Buying documents on a pattern alone finds look-alikes.** 0 of 15 in three Final batches in a row. Buy only when a free clue separates the case from its look-alike.
- **The client's policy text decides legitimacy.** Own labour with signed timesheets (POL-CAP) and unit-of-measure fixes (POL-STK) were innocent.
- **The person who posted the entry is rarely the one who benefits.** GL and AP staff were executors; the beneficiaries sat in HR and payroll, sales, and department management.

- Runs on the auditor's machine or inside the client's infrastructure. Client data does not leave it.
- The core has no AI, no network access and no API keys. Python 3.9 standard library only, no `pip install`.
- Partner technologies are optional modules, off by default (see [Partner technologies](#partner-technologies)).
- Our Practice result can be repeated offline with one command: [REPRODUCE.md](REPRODUCE.md).
- How the rules were found, what was measured and where the approach is weak: [research/](research/README.md).
- Every statement in a finding cites its source: a ledger entry, a file in `records/`, or a PBC document.

## Run in 5 minutes

You need Docker, or Python 3.9+. Commands below run in this folder.

**Docker**

```bash
docker build -t cortea-fraud-agent .
docker run --rm --network none cortea-fraud-agent run --ledger sample/ledger.csv --records sample/records --out /tmp/out
```

This first run writes inside the container; the result is removed with it. Your own engagement (the container sees only the two folders you mount):

```bash
mkdir -p out
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD/client:/data:ro" -v "$PWD/out:/out" \
    cortea-fraud-agent run --ledger /data/ledger.csv --records /data/records --out /out
docker run --rm -p 127.0.0.1:8765:8765 -v "$PWD/out:/out:ro" cortea-fraud-agent serve --out /out --host 0.0.0.0
```

Open the address that `serve` prints: http://127.0.0.1:8765/?key=... (a new access key on every run).

**Python**

```bash
python3 -m cortea_fraud_agent run --ledger sample/ledger.csv --records sample/records --out out
python3 -m cortea_fraud_agent serve --out out
```

The sample (`sample/`, about 108,000 ledger lines) takes about 10 seconds and gives 45 findings in 9 schemes from the
ledger and records alone. With the received PBC documents (`--pbc sample/pbc`) it gives 53 findings, 8 with a
beneficiary, and 6 submission drafts. `sample/engagement.json` and `sample/submissions/` are that second result, so
`serve` without `--out` shows it at once.

## Protocol (one command)

`protocol` walks the whole engagement workflow we used on Practice and Final, so that anyone with the same inputs
gets the same decisions. It is resumable: state is in `<out>/state.json`, every step is logged in
`<out>/journal.jsonl`, and a re-run continues where it stopped.

```
python3 -m cortea_fraud_agent protocol --config protocol.example.json          # walk until the next stop
python3 -m cortea_fraud_agent protocol status --config protocol.example.json
python3 -m cortea_fraud_agent protocol approve-batch 1 --by "Ann Auditor" --config protocol.example.json
python3 -m cortea_fraud_agent protocol decline-batch 1 --by "Ann Auditor" --config protocol.example.json
python3 -m cortea_fraud_agent protocol approve-finding p-00105 --by "Ann Auditor" --second-reviewer "Bob Reviewer" --config ...
python3 -m cortea_fraud_agent protocol reject-finding p-00105 --by "Ann Auditor" --reason "..." --config ...
python3 -m cortea_fraud_agent protocol submit --config protocol.example.json [--send]
```

**Inputs** (config JSON, see `protocol.example.json`; paths are relative to the config file): `ledger`, `records`,
`pbc_cache` (received PBC documents; purchases are cached here and never bought twice), `out`, `dataset`,
`units_ceiling` (all units charged to this engagement, counted from `<pbc_cache>/requests.jsonl`), `batch_size`,
`approvers` (named auditors; only they can approve), `ai`. The Cortea token is never in the config: `cortea_token_env`
names an environment variable (default `CORTEA_API_KEY`) or `cortea_token_file` names a file. The token is read only
at the moment of a purchase or a submission and is never written to state, journal or output.

**Steps**
1. Screen: the rule-based core (`run`) on ledger, records and the PBC documents received so far.
2. Free look-alike checks from the catalogue of innocent look-alikes: delegation valid on the date (demotes only: a
   delegation covers the right to approve, not money reaching the approver), interest disclosed before the first
   transaction, policy allowance (per diem without receipt), reversal or void later in the ledger.
3. Evidence score E per case: each observation multiplies E (decisive for x10, for x3, neutral x1, against /3,
   decisive against /10). E orders the queue and gives the stop rule (E >= 30 with a document: stop buying).
   It is not a probability of anything; `<out>/evidence.json` shows every observation with its source.
4. Purchase batch: at most `batch_size` entries, never more than the units left under `units_ceiling`, only cases with
   a distinguishing free clue and no clearing record. **Stop 1:** `<out>/pending_approval/batch-N.json` waits for
   `approve-batch N --by NAME` (or `decline-batch`, which closes purchasing). The approval stores a digest of the
   entry list; a changed batch is not bought. The ceiling is checked again before every single request.
5. Buy through the existing PBC client (one entry per request, idempotency key, cache), then screen again.
6. Drafts: the core's submission drafts that pass the review gate on substance.
7. AI roles (skipped in mode `none`): reader (leads only, never a finding), defender (can block a finding or flag a
   doubt, nothing else), writer (can only replace the reasoning text and narrow the cited documents; every amount it
   writes must be an amount of the cited entries; if the rewritten finding fails the gate, the core's text is kept).
   The severity sentence (cash out on the cited entries, % of performance materiality) is computed by the software.
   Before a batch, an optional judge can only hold entries back. **Stop 2:** `<out>/findings/<pid>.json` waits for
   `approve-finding PID --by NAME --second-reviewer NAME` (a different person) or `reject-finding`.
8. Submit: only approved findings, through the review gate again. Dry run unless `--send`.

**AI modes** (`ai.mode`)
- `none` (default): rules only. The protocol completes; the core's text is the finding text.
- `api`: the client's own model over its API. `ai.provider` `gemini` (key from `GEMINI_API_KEY`, `store: false`,
  `ai.model` with `ai.fallback_model`), or `module:Class` for any other provider (a class with
  `run_role(role, prompt, task)` returning the JSON result).
- `mcp`: the client's own agent (Claude Desktop, Antigravity, any MCP client) does the thinking. The protocol writes
  tasks and exits as waiting; start `python3 -m cortea_fraud_agent mcp --protocol-config CONFIG` in the client. Next to
  the Evidence Gate tools it offers `list_tasks`, `get_task(role, case_id)` (role brief, answer schema, material) and
  `submit_role_result(role, case_id, result)`. Then run `protocol` again.

In both `api` and `mcp` a role result is accepted only if it matches the role schema, every entry number exists in the
ledger, every cited document was received in this engagement and every quote is found word for word in that document.
Rejected results are kept in `<out>/ai/rejected/` with the reasons. No role can name a new person, add an entry or a
document, or pass the review gate.

**Reproduce Practice**
```
mkdir -p work && cp -a sample/pbc work/pbc                 # the same PBC documents we received (923 entries)
python3 -m cortea_fraud_agent protocol --config protocol.example.json
```
With the full cache and `units_ceiling` at or below 923 nothing is bought; the protocol stops at stop 2 with the six
Practice findings waiting for approval (Callum E. Northwood, Nora S. Keston, Clara N. Merwell, Cyrus C. Halworth,
Emil K. Merwood, Lucas K. Fairmore; checked 29.11 with `ai.mode none`, 17 s). With an
empty `work/pbc` it starts from a cold cache and stops at stop 1 with the first batch.

**What is and is not reproducible.** The rules, the same inputs and the same PBC cache give the same batches, the same
scores and the same drafts every time. Live model text (api or mcp) varies from run to run; it never changes a decision
on its own, because a finding passes only with documents that the gate checks, and only a named auditor approves it.
The protocol never calls the Cortea API except for an approved purchase batch or `submit --send`.

**Limits of this version (honest list).**
- Use `protocol approve-finding`, not the older `approve` command: `approve` signs the file but does not update the
  protocol state, so `protocol submit` would skip that finding.
- The free look-alike checks cover 4 of the 13 look-alike types (delegation, disclosure, policy allowance, reversal);
  the other types need PBC documents and are left to the core, the review gate and the defender.
- The "rule not verified" route (a person named only by an AI reader, without a core draft) is not automated: reader
  results are leads in `protocol status` and suggested entries for the next batch, never findings.
- A defender objection that cites a records file or a ledger entry is checked for existence of the source; word-for-word
  quote checks apply to received documents.
- The AI reader reads each purchased batch and the drafted cases; in `mcp` mode the packet reading and the judge are
  advisory and do not block the protocol.

## What it does

| Step | What you get |
|---|---|
| Screen | 12 scheme detectors pass over the full ledger population (no sampling): duplicate payments, off-list payees, self-approval and limit overrides, split purchases, price drift, revenue cut-off, payroll after leave, expense claims under a limit, stock and capitalisation entries, round-trip sales. |
| Rights and limits | Each case is checked against the authority matrix, delegations, access rights and declared interests in `records/`. |
| Severity | ISA 320 materiality is computed from the trial balance in `records/trial_balance/`. Each finding shows its amount as % of performance materiality. |
| Next PBC request | For each open finding: the one entry whose documents most likely show where the money went, why, and alternatives. An optional transparent ranking model (`--rank-model default`, off by default) gives the chance and the three main reasons. |
| Beneficiary | Named **only** when a received PBC document ties the money to the person's own account or a household member's account (account holder, personnel file, payslip, bank-detail change). Otherwise the finding stays open with no name. |
| "Why not the neighbours" | People who only processed the entries as part of their job (observed/expected ratio by source and amount tier) are shown as executors, with the reason. |
| Review gate | Before a finding that names a person leaves the engagement, `review` checks it (see below). |
| Working papers | Local page: ready for approval, overview, findings, PBC requests, screened items, journal, accuracy, export (JSON, CSV, printable HTML/PDF). Review decisions (draft → reviewed → approved) stay in the browser and go into the export. |

## What it does not do

- It does not decide that someone committed fraud. It drafts findings; a named auditor reviews and approves them.
- It does not name a beneficiary from ledger patterns or control breaches alone.
- It does not send requests or findings anywhere. Requesting documents from the client is your step.
- It does not read scans or photos. The core reads HTML, CSV, PDF with a text layer and Markdown; scans and photos
  (image-only PDFs, receipt images) are read only by the optional AI module (`entities --ai gemini`), off by default.
- It does not replace professional scepticism (ISA 200, ISA 240) or the engagement quality review. ISA 240 (Revised) applies to audits of financial statements for periods beginning on or after 15 December 2026 (IAASB, July 2025; ISA (UK) 240 (Revised) has the same effective date, FRC, March 2026). The
  methodology cites paragraph numbers of the edition in force today ([METHODOLOGY.md](METHODOLOGY.md)).

## Commands

```
python3 -m cortea_fraud_agent run          --ledger L --records R --out O [--pbc P] [--company NAME] [--store clickhouse[=URL]]
                                           [--rank-model default|PATH]
python3 -m cortea_fraud_agent serve        [--out O | --engagement FILE] [--pbc P] [--submissions DIR] [--ledger L --records R]
                                           [--aikido] [--host 127.0.0.1] [--port 8765]
python3 -m cortea_fraud_agent review       SUBMISSION.json --ledger L --records R --pbc P
python3 -m cortea_fraud_agent entities     --pbc P --records R --out O [--ai gemini]
python3 -m cortea_fraud_agent materiality  --data-dir D --out FILE.json
python3 -m cortea_fraud_agent approve      SUBMISSION.json --by NAME [--second-reviewer NAME]
python3 -m cortea_fraud_agent pbc          --dataset DS --ids GJ-... --pbc P [--reason TEXT] [--spend]
python3 -m cortea_fraud_agent usage        --dataset DS
python3 -m cortea_fraud_agent accuse       --dataset DS SUBMISSION.json --ledger L --records R --pbc P [--send]
python3 -m cortea_fraud_agent mcp          --engagement FILE --ledger L --records R --pbc P [--journal FILE.jsonl]
python3 -m cortea_fraud_agent leads        --records R --pbc P [--ledger L] --out O [--atlas-out FILE.json]
python3 -m cortea_fraud_agent protocol     [status|approve-batch N|decline-batch N|approve-finding PID|reject-finding PID|submit]
                                           --config CONFIG.json [--by NAME] [--second-reviewer NAME] [--send]
python3 -m cortea_fraud_agent mcp          --protocol-config CONFIG.json     # Evidence Gate + protocol role tools
```

### Inputs

- **Ledger CSV**: one row per debit/credit line, columns `Entry number, Line, Posting date, Source, Document number,
  Memo, Account, Debit, Credit, Preparer, Approver, Status, Preparer ID, Approver ID` (see `sample/ledger.csv`).
- **Records folder**: `company/staff-directory.csv`, `company/supplier-list.csv`, `authority_matrix/`, `delegations/`,
  `access_rights/`, `disclosures/`, `trial_balance/`, and others (see `sample/records/index.csv`).
- **PBC folder** (optional, `--pbc`): documents received from the client, one response per requested entry:
  `pbc/<entry>.json` (`{"documents": [{"document_id", "filename"}]}`) and `docs/<document_id>__<filename>`.
  Add new responses and run `run` again: findings get beneficiaries only where documents show the link, and
  `<out>/submissions/<person-id>.json` gets a submission draft for each beneficiary, already checked by the review gate.

### Output

`<out>/engagement.json`: engagement, findings (scheme, amount, severity, entries, people with roles, next PBC request,
evidence with references, checks, review state), PBC requests and journal. The working-papers page reads this file.

`serve --pbc P` lets the page open received documents (HTML is sandboxed). `--submissions DIR` (default
`<out>/submissions`) fills "Ready for approval" with submission drafts (`<person-id>.json`, same fields as `review`).

### Review gate

`review` takes a submission JSON: `name`, `employee_id`, `transaction_ids`, `document_ids`, `reasoning`, plus review
fields that are never sent: `_pbc_ids`, `_traps_checked`, `_approved_by`, `_second_reviewer`, `_benefit_link`.
It returns PASS only when all checks hold: identity by ID, every cited entry and `records/` path exists, entries are
posted and not only reversals, every document is in a received PBC response, no disclosed interest, the person is not
explained by job volume, a document ties the money to the person or household, and a named auditor approved
(the second reviewer, if named, is someone else). Details: [METHODOLOGY.md](METHODOLOGY.md).

## Unfamiliar document layouts

The core reads PBC documents by their document types and field labels. When a client's documents use other names,
`leads` gives **leads for review** (not findings, and no names of wrongdoers). It reads every received document as
"label | value" rows and looks at the values: a personal identifier of an employee (account, home address, household
member) in a document about someone else; an exception field of a document template (a field that is empty in normal
operation, such as "Duplicate check overridden by") that names an employee; one employee in a rare pair of roles on
one entry; an employee named in the documents of an entry they neither prepared nor approved; a table that is
usually filled in documents of the same kind (a stores log, say) is empty in a document that names an employee;
documents of one entry that disagree with each other (the quantity of one item code; a purchase unit price more
than 5 % above the item master; the account paid against the counterparty's account in the master or invoice, with
no factoring or bank-change notice; a supporting order, contract, receipt or delivery dated after the payment: 21
leads on 8 of the 923 Practice entries: 18 account mismatches, all in the responses of one confirmed case, and 3 prices). An employee is recognised by person ID, full name, or a title (or title and
department) that only one person holds. The known exception
fields come from an atlas of the Practice templates (`cortea_fraud_agent/models/slot_prior_practice.json`, 21 fields
of 5,116 documents); `--atlas-out` lists candidate exception fields of a new client's documents for a reviewer.
Measured on the 21 PBC responses the core requests on Practice from an empty cache (`tests/test_leads.py`): with
the documents as received, the core drafts all 6 people the Practice API confirmed and the leads put them at places
1, 2, 3, 5, 6 and 7; with the field labels renamed, the core drafts 1 and the leads keep the six at places 1, 2, 3,
4, 6 and 11; with labels and document types renamed, the core drafts 0 and the leads keep the same places. On all
5,116 Practice documents the six are among the first 15 of 350 people. Limits: the layer reads only documents already
received (it does not choose what to request), it compares only item quantities and prices against the item master
(a claim above its receipt is not seen),
and scans without a text layer are not read. A lead becomes a finding only through the review gate and the approval
of an auditor. Off by default: it runs only with the `leads` command.

## Evidence Gate (for AI agents of the auditor)

**One job:** an AI agent that helps an auditor may name a person only when a document shows both what that person
did and how the money reached them. Evidence Gate gives any agent five tools to find the case, open the source and
check the claim. The agent talks; the documents decide; the auditor approves.

- Works with any agent that speaks the Model Context Protocol (MCP, JSON-RPC over stdio). No model is built in.
- Read-only. It requests nothing from the client and submits nothing.
- Same rule-based core and review gate as the working papers. Python 3.9 standard library, no network, no keys.

Connect in one line (run `run` first; the server reads its `engagement.json` and reloads it when `run` writes a new one):

```bash
python3 -m cortea_fraud_agent mcp --engagement out/engagement.json --ledger client/ledger.csv --records client/records --pbc client/pbc
```

MCP client configuration (any client that reads `mcpServers`; start it from this folder or install the package):

```json
{"mcpServers": {"evidence-gate": {"command": "python3", "args": ["-m", "cortea_fraud_agent", "mcp",
  "--engagement", "out/engagement.json", "--ledger", "client/ledger.csv",
  "--records", "client/records", "--pbc", "client/pbc"]}}}
```

Add `--journal out/agent_calls.jsonl` to keep every tool call as a working-paper trail.

| Tool | What the agent gets | What it cannot do |
|---|---|---|
| `list_findings` | cases flagged by the core, best first; which ones already have a document tying the money to a person | add or change a case |
| `get_finding` | entries, amount, people with the reason each one is or is not the beneficiary, evidence references, the one document worth requesting next | send the request (advice only; the auditor requests) |
| `get_source` | the source word for word: ledger entry, company record, received PBC document | read outside the engagement folders |
| `check_claim` | `ready_for_human_review` or `not_supported`, with reasons from the review gate | approve or submit |
| `list_leads` | leads for review from documents of any layout (see [Unfamiliar document layouts](#unfamiliar-document-layouts)): employee id, title and signals, no names | turn a lead into a finding |

At connection the server gives the agent its rules: quote only what `get_source` returned; name nobody unless
`check_claim` says `ready_for_human_review`; a control breach, a matching address or a matching surname is a lead,
not a finding. `check_claim` runs the review gate in-process and ignores only the checks that belong to submission
(named approver, second reviewer, length of the reasoning).

**Measured.** `tests/test_mcp_server.py` drives the server over the real protocol and replays every finding we sent
to the Cortea Practice API (19 answers, `sample/pbc/accusations.jsonl`):

| | Practice API said | Gate result |
|---|---:|---|
| Findings the API confirmed | 6 | 6 of 6 `ready_for_human_review` |
| Findings the API rejected | 13 | 13 of 13 `not_supported` |

The 13 rejected findings were written by AI agents and each read as convincing prose. The gate does not read the
wording of a claim; it reads the cited documents.

The same 19 cases, given to a frontier model (`gemini-4-hydrogen`, temperature 0) with the written case summary and
the full text of the cited PBC documents, asked whether to name the person:

| | Responsible people named (of 6) | Cleared people wrongly named (of 13) |
|---|---:|---:|
| Model alone, without the gate | 4 | 4 |
| Same model with the Evidence Gate result (`check_claim`) | 6 | 0 |

The gate rule was built from these same 19 answers, so the second row is a replay, not a blind test. The informative
number is the first row: what a strong model does alone on cases with a known answer. The blind test is the Final
case.

**Known limit**, found by an independent review: the gate used to pass three people the records do not support (an
employee's old payroll account that is also a real supplier's master account, twice; an allowance paid openly to the
employee). Both the core and the gate now count an account match on someone else's payment only when the payment is
disguised: the bank details were changed to that account, or the payee was keyed by hand and is not on the supplier
list, and the entry does not openly name the employee. `tests/test_practice_lookalikes.py` keeps these three and 26
other Practice look-alikes stopped (including seven from a sweep of every employee against every PBC response). A replay on 19 answers does not show such cases; other unseen patterns may exist.

**Data.** With an AI agent connected, the model the client chose sees what the tools return (findings, quoted
entries and documents). The server itself sends nothing anywhere. Off by default: nothing changes for an engagement
that does not start the server. For client data, use a model inside the client's own infrastructure.

| Who | Surface | Command |
|---|---|---|
| AI agent of the auditor | Evidence Gate (MCP) | `mcp` |
| Auditor | working papers in the browser | `serve` |
| Pipeline, CI | command line | `run`, `review` |

## Partner technologies

| Technology | How the product uses it | Default |
|---|---|---|
| **Cortea** | The engagement workflow this tool is built for: PBC requests (File requests) for the documents behind an entry, and the findings API that receives findings an auditor approved. Terms follow Cortea: finding, evidence, PBC request, engagement, review / approve. | Used for the engagement. The tool itself sends nothing: requesting documents and submitting approved findings are the auditor's steps. |
| **Aikido** | [Aikido Zen](https://github.com/AikidoSec/firewall-python) (open source, `aikido_zen` 1.2.38) protects the working-papers server at run time; Aikido's cloud scan checks the repository (see [Security](#security)). | Off. `serve --aikido` or `AIKIDO_BLOCK=true`. No ledger data goes to Aikido. |
| **Google Gemini** | Optional reader for scans and photos (receipts, image-only PDFs) in `entities --ai gemini`. Its reading is marked as a draft and never names a beneficiary. | Off. Needs the firm's or client's own `GEMINI_API_KEY`; only the documents it reads are sent, with `store: false`. |
| **ClickHouse** | Optional engagement store (`run --store clickhouse`): ledger lines, findings, people, evidence, PBC requests and journal as SQL tables, for ledgers with millions of lines and for queries across engagements. | Off. Runs in the firm's or client's own infrastructure; `docker-compose.yml` keeps it on an internal network. |

The core (detectors, benefit rule, PBC request choice, review gate, journal) works without any of them.

**How we used it**

| Technology | How we used it |
|---|---|
| **Cortea** | PBC File requests and the findings API on both cases. Final: 100 PBC units, 14 findings, each sent only after a named human approval. Practice: 6 of 6 people found. |
| **Google Gemini** | In the product: the optional reader for scans (receipt totals read on 25 of 25 Practice receipts; local OCR without AI 16 of 25), the AI roles of `protocol` in `api` mode (judge, reader, defender, writer) and the assistant in the working papers. In our work: a second, independent reviewer (a Google Antigravity agent on Gemini) cross-checked every finding before it was sent, and blind judges on Gemini checked PBC batches before purchase. The comparison "alone 4 of 13 cleared people named, behind Evidence Gate 0 of 13" ran on `gemini-4-hydrogen` with `store: false`. |
| **ClickHouse** | Engagement store for million-line ledgers (`run --store clickhouse`; `docker-compose.yml` runs `clickhouse/clickhouse-server:26.3.74.3` on an internal network). Checked against a local fake ClickHouse HTTP server in `tests/test_store_clickhouse.py`. |
| **Aikido** | Zen protects the working-papers server at run time (`serve --aikido`; a path-traversal attempt is blocked in `tests/test_aikido.py`). The cloud scan of this repository and what we fixed: [Security](#security). |

### Optional AI module

The core never calls it. Besides Gemini, a firm can plug in its own adapter (its model, on its machine or in its EU
infrastructure): see `cortea_fraud_agent/ai_adapter.py`. Model output is a draft; it never names a beneficiary and never
passes the review gate on its own. The Gemini model defaults to `gemini-4-hydrogen` (`GEMINI_MODEL` to change it).
Checked live on the three Practice receipt scans: 277.11 USD, 147.40 USD and 52.16 USD, each to the cent; the tests use
a local fake server.

### Optional assistant in the working papers

"Draft PBC letter", "Draft memo" and "Ask the engagement" appear only when the assistant is on: the module
`cortea_fraud_agent/assistant.py` (Gemini) with `GEMINI_API_KEY` set for `serve`, or another command in
`CORTEA_ASSIST_CMD` (contract: `--status` and `--json` on stdin/stdout, see `tests/assist_stub.py`). The key stays on
the server, never in the browser. The module verifies its own citations and rejects IDs in the text that do not exist. `serve` checks every citation of an answer again (the entry, records file or PBC
document exists and the quote is in it; `--ledger` and `--records` give the sources) and marks the answer
"Facts verified" only when both the assistant and this check agree. The text is a draft; the auditor decides.

### Engagement store (ClickHouse)

```bash
export CLICKHOUSE_PASSWORD='<choose one>'
docker compose up --build --abort-on-container-exit agent
```

`docker-compose.yml` starts `clickhouse/clickhouse-server:26.3.74.3` and the agent on a network with no internet
access, screens `sample/` and writes it to the database `cortea`. A second run of the same `--engagement-id` replaces
its rows. Without Docker: `run ... --store clickhouse=http://<host>:8123` with `CLICKHOUSE_USER` and
`CLICKHOUSE_PASSWORD` in the environment. Tables: `engagements`, `ledger_lines`, `findings`, `finding_people`,
`finding_evidence`, `requests`, `journal` (all keyed by `engagement_id`).

Queries (`docker compose exec clickhouse clickhouse-client --user auditor --password "$CLICKHOUSE_PASSWORD" --database cortea`):

```sql
-- 1. Findings and amounts by scheme
SELECT scheme_id, scheme, count() AS findings, round(sum(amount), 2) AS amount, countIf(severity = 'high') AS high
FROM findings WHERE engagement_id = 'ENG-SAMPLE'
GROUP BY scheme_id, scheme ORDER BY amount DESC;

-- 2. People in findings and their role: suspects vs. executors explained by job volume (O/E near 1)
SELECT name, title, role, count() AS findings, round(avg(oe), 2) AS avg_oe
FROM finding_people WHERE engagement_id = 'ENG-SAMPLE'
GROUP BY name, title, role ORDER BY findings DESC LIMIT 20;

-- 3. The cash lines behind one finding, with who prepared and approved them
SELECT f.finding_id, l.entry, l.posting_date, l.account, l.credit, l.preparer, l.approver
FROM findings AS f ARRAY JOIN f.entries AS e
INNER JOIN ledger_lines AS l ON l.engagement_id = f.engagement_id AND l.entry = e
WHERE f.engagement_id = 'ENG-SAMPLE' AND f.finding_id = 'F-001' AND l.account LIKE 'CASH%'
ORDER BY l.posting_date;

-- 4. Journal and PBC requests of the engagement (filled when a PBC folder is given with --pbc)
SELECT at, actor, action, target, detail FROM journal WHERE engagement_id = 'ENG-SAMPLE' ORDER BY at;
SELECT tx_id, status, units, length(documents) AS documents, reason FROM requests WHERE engagement_id = 'ENG-SAMPLE';
```

On the sample without PBC documents: 107,930 ledger lines, 45 findings, 63 people rows and 174 evidence rows.

## Security

- **No network in the core.** `run`, `review`, `entities` (without `--ai`) and `materiality` make no network calls;
  the Docker examples use `--network none`. Network use is opt-in: `--store clickhouse`, `--ai gemini`.
- **No keys in code.** ClickHouse and Gemini credentials come only from environment variables of the firm or client.
- **Local UI server.** `serve` binds to 127.0.0.1 by default, serves only the UI files, the engagement file, submission
  drafts and the PBC documents it is pointed to; client HTML documents are served in a sandbox (no scripts).
- **Runtime protection (Aikido Zen).** `serve --aikido` or `AIKIDO_BLOCK=true` (block) / `AIKIDO_BLOCK=false`
  (detect only). Zen has no built-in integration for Python's `http.server`, so `serve` gives Zen a WSGI request
  context for every request; Zen then blocks path traversal, shell, SQL and SSRF attempts that carry request input
  into file, process, database or outgoing HTTP calls. Tested: a path-traversal attempt from a query parameter is
  blocked (`AikidoPathTraversal`) while pages load normally (`tests/test_aikido.py`, runs in the Docker image).
  Without an Aikido account key Zen runs only locally and reports nothing; IP and bot block lists need the account.
- **Repository scan (Aikido cloud), 2026-11-29.** Code, dependencies, Dockerfile and leaked credentials. The
  first scan found 4 medium issues; the AI code analysis that followed found 14 groups (1 high). What we did:

  | Finding (severity) | What we did |
  |---|---|
  | Unauthenticated remote access to the working papers (high, `serve.py`) | Fixed: every run of `serve` makes a new random access key and prints the address with it; requests without it get 401; the browser keeps it in an HttpOnly, SameSite=Strict cookie (`tests/test_serve_access.py`) |
  | Caller-controlled metadata bypasses the auditor approval (`review_gate.py`) | Fixed: `approve` stores a SHA-256 digest of the approved draft; the gate refuses a draft without it or changed after it (`tests/test_review_gate.py`). The approval is a record, not a login: protect the drafts folder like other working papers |
  | Path traversal: PBC metadata, `_pbc_ids`, person IDs as file names, symlinked documents, records references (`entities.py`, `review_gate.py`, `audit.py`, `serve.py`, `mcp_server.py`, `assistant.py`) | Fixed: file names from PBC metadata are reduced to a base name; `_pbc_ids` and person IDs must be plain identifiers; symlinks are resolved before every containment check and symlinked documents are refused; records are opened without following a final symlink |
  | Hidden folders and documents outside the received responses (`mcp_server.py`) | Fixed: Evidence Gate refuses any hidden path component and opens only documents listed in a received PBC response |
  | Untrusted SVG documents run script when opened (`serve.py`) | Fixed: every client document is served with `Content-Security-Policy: sandbox` (no scripts, no requests) |
  | Client field labels as HTML in the leads report (`leads.py`) | Fixed: values from client documents are escaped in `leads.md` |
  | SSRF in HTTP requests (`cortea_api.py`, `store_clickhouse.py`, `ai_gemini.py`, `assistant.py`) | Fixed: `netguard.py` allows only http(s) URLs with a host and only paths on the configured API server (`tests/test_netguard.py`) |
  | Credentials over plain HTTP to a remote ClickHouse (`store_clickhouse.py`) | Fixed: a warning for plain http to any host other than localhost or the compose service; use https or a private network |
  | Output files world-readable under a permissive umask (`audit.py`) | Fixed: the command line sets umask 077, so outputs are readable by the running user only |
  | Leads list employee identities (`leads.py`) | Accepted: naming who appears in the documents is the purpose of an audit lead; the report is local working paper and says that a lead is not a finding |
  | File inclusion via reading a file (12 places) | Accepted: command-line tools read the files the auditor names; the server and Evidence Gate read only inside their configured folders (above) |
  | Business logic bypass, cross-tenant isolation, data authenticity, input validation, resource consumption, discarded journal results | Under review: details are in the scan; none of them sends data out or names a person without the review gate |
  | `wrapt` 1.17.3 and `regex` 2024.11.6 (optional Aikido Zen dependencies) | Accepted: `aikido_zen` 1.2.38 pins `wrapt<2.0` and `regex<2025` on Python 3.9; OSV lists no advisory for these versions; used only with `serve --aikido` |

  `requirements.txt` pins every package of the optional Zen module (the scan asked for a lockfile).

  Re-scan of this public repository on 29 Nov 2026: 10 issues fixed that day; 16 open, 15 medium and 1 low, none
  critical or high (the rows above marked "Accepted" and "Under review").

  ![Aikido scan of cortea-fraud-agent, 29 Nov 2026](docs/aikido-scan-2026-11-29.webp)

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

81 tests, 18 of them for `protocol` on the sample with a local fake Cortea API and a fake AI backend (`tests/test_protocol.py`: both human stops, the units ceiling counted on the fake server, only approved findings sent, MCP results citing documents not received are rejected, `none` mode end to end) (also `python3 -m unittest discover -s tests` or `python3 -m unittest`; one Aikido test runs only where `aikido_zen` is installed, as in the Docker image): the core on the sample gives findings in at least 6 schemes, every finding cites ledger entries that exist,
no beneficiary is named without PBC documents; damaged PBC files are skipped; the review gate rejects a finding without a money-to-person document
link and accepts one with a household account holder; the local server serves only the UI and the engagement file; the ClickHouse store and the Gemini reader are checked against local fake servers; Evidence Gate over the real MCP protocol passes 6 of 6 API-confirmed findings and stops 13 of 13 rejected ones; the review gate stops 29 Practice look-alikes, passes a new account held or signed for by the person under another payee name and stops the same account on an allowance paid openly to them; two people behind one supplier stay two cases with two drafts, each citing only its own payments and a wide run drafts only the 6 confirmed people; `reproduce_practice.sh` gives the 6 drafts; the leads layer keeps the six confirmed people on renamed document layouts where the core drafts 1 and 0.

## Data in `sample/`

`sample/ledger.csv` and `sample/records/` are the synthetic Practice company of the Cortea "Audit Clue" challenge
(Anron Manufacturing, Inc.). `sample/pbc/` holds the 923 PBC answers and documents the Cortea API returned to us on
Practice, our request log (`requests.jsonl`), the API's answers to our nineteen submissions (`accusations.jsonl`) and
the submitted payloads (`submitted/`); no key.
`sample/engagement.json` and `sample/submissions/` are the result of `run --pbc sample/pbc`.

## Cortea API (PBC requests and submissions)

`pbc`, `usage` and `accuse` talk to the Cortea API with the engagement's key from `CORTEA_API_KEY` (base URL
`CORTEA_API_URL`). `pbc` sends one entry per request with a fixed Idempotency-Key, caches the answer and documents in
the PBC folder and logs the request; it is a dry run unless `--spend`. `accuse` submits only drafts that pass the review
gate (named approving auditor included) and is a dry run unless `--send`. Fields starting with `_` are never sent.

## Research and evaluation

[research/](research/README.md) holds the team's working notes in English: what was measured and how far each number
can be trusted ([EVALUATION.md](research/EVALUATION.md), failures included), an independent critical review with the
status after the fixes, the statistical methods tried, audit protocols per scheme, and open datasets for further
tests. Only the 19 answers of the Cortea Practice evaluation service are an external ground truth; the rest are
internal tests.

## Roadmap

Plans, not implemented in this package:

- Sampling and the error bound under ISA 530 for the populations the detectors do not cover in full (the `jfa` method).
- Fuzzy record linkage of names, addresses and accounts across records and documents (Splink; check the GPL licence of
  `python-igraph` before adding it as a dependency).
- Local OCR and a perceptual hash of receipt images, so that scans and reused receipts are read without a cloud model.
- Open beneficial-ownership registers (GLEIF, OpenSanctions; OpenSanctions data is paid for business use).
- DuckDB as an optional engine for ledgers of 1 million lines and more.
- Change-point detection for price drift (CUSUM, PELT).

## Licence

MIT, see [LICENSE](LICENSE).
