# Research and evaluation notes

Background for the methodology in [../METHODOLOGY.md](../METHODOLOGY.md). These are working notes of the team that
built this package for the Cortea "Audit Clue" challenge, translated into English. They describe how the rules were
found, what was measured and where the approach is weak. The tool does not depend on them.

| File | What it is |
|---|---|
| [EVALUATION.md](EVALUATION.md) | What was measured, on what, and how far each number can be trusted: the 19 Practice answers, look-alikes, blind rounds (including the failures), 1-million-line rehearsals, synthetic regression |
| [independent_review.md](independent_review.md) | A critical review of the approach by a reviewer without the team's context, with the status after the fixes |
| [methods.md](methods.md) | Statistical methods tried on Practice (job-volume filter, edge tests, decision rule, decoy-based false-discovery estimate) and what not to build |
| [audit_protocols.md](audit_protocols.md) | Audit protocols per scheme (ISA, ACFE tree) and the coverage matrix of the Practice engagement |
| [real_data.md](real_data.md) | Open datasets that could test the tool outside the challenge data |

How to read the numbers: only the answers of the Cortea Practice evaluation service (`../sample/pbc/accusations.jsonl`)
are an external ground truth. Numbers marked "private development run" come from the team's internal runs; scripts
and data of those runs are not part of this package. Synthetic data and blind-round scenarios were written by the same
team that wrote the tool: they are consistency tests, not proof of accuracy.
