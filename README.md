# Clinical Data Quality Evidence Workbench

[![Offline verification](https://github.com/sakshianil/clinical-data-quality-workbench/workflows/Offline%20verification/badge.svg?branch=main)](https://github.com/sakshianil/clinical-data-quality-workbench/actions/workflows/ci.yml)

**A deterministic review queue for synthetic clinical trial operations data.**

Disconnected registry and visit records make it difficult for reviewers to see what requires reconciliation and why. This original portfolio project converts a fictional patient-free trial-operations dataset into a traceable, read-only evidence report. Every candidate includes a rule identifier, stable issue ID, source row reference, observation, review priority and human action proposal.

> AI-assisted prototype for demonstrating data quality engineering. Entirely synthetic data. Not clinical validation, GCP compliance evidence, an approved medical device, or an automated clinical decision system.

## Inspect the working example

- [Self-contained HTML evidence report](demo/report.html) — download and open locally in a browser; no network or external assets.
- [Machine-readable findings](demo/findings.json) — same results and evidence IDs in JSON.

The fabricated example contains **5 registry rows and 15 visit rows**. As of 10 February 2026, the rule engine identifies **11 expected findings** (7 P1, 4 P2) against manually labelled source evidence. Of 13 closed synthetic visit windows, **2 have no record**, while 2 open/future windows are excluded from missing-record findings. A record counts as present even when it contains other findings, so the two measures are not conflated.

## Architecture

```mermaid
flowchart LR
    A["Synthetic subject registry CSV"] --> C["Strict schema & ID validation"]
    B["Synthetic visit records CSV"] --> C
    C --> D["Deterministic rules + source joins"]
    D --> E["Evidence IDs + review proposals"]
    E --> F["HTML review report"]
    E --> G["JSON findings"]
    H["Explicit as-of date & fictional schedule"] --> D
    I["Exact known fixture expectations"] --> J["Offline assertions"]
    E --> J
```

| File | Purpose |
|---|---|
| `workbench.py` | Input validation, deterministic rules, coverage, stable IDs, safe HTML rendering, CLI |
| `fixtures/subjects.csv` | Fabricated registry including synthetic baseline dates |
| `fixtures/visits.csv` | Fabricated recorded visits containing deliberate exceptions |
| `tests/test_workbench.py` | Gold fixture with exact rule, subject, visit and source-line expectations; edge-case tests |
| `demo/report.html` | Actual generated, responsive, self-contained evidence overview |
| `demo/findings.json` | Actual generated results and input text fingerprints |

## Reproduce the report

Python 3.10+; no package installation, API key, external service, or database.

```bash
git clone https://github.com/sakshianil/clinical-data-quality-workbench.git
cd clinical-data-quality-workbench
python3 workbench.py --as-of 2026-02-10
python3 -m unittest discover -s tests -v
```

The generated files are `demo/report.html` and `demo/findings.json`. To inspect the demo, open the HTML file locally. The CLI supports separate `--subjects`, `--visits`, `--html`, and `--json` paths and guards against overwriting inputs or using the same output path. Use only synthetic data.

## Data contract and rules

The fictional registry defines each subject's site and baseline date. The visit dataset records subject, site, visit code, date and an arbitrary non-medical integer activity score (0–10). An explicit as-of date keeps runs reproducible. Schedule: BASE day 0 ± 0, W2 day 14 ± 2, W4 day 28 ± 3. The missing-record rule triggers only when the inclusive window end has passed. These invented windows are not a real clinical protocol.

| Rule(s) | Review candidate |
|---|---|
| REG_ID, REG_SITE, REG_BASELINE, REG_DUPLICATE | Invalid registry information or repeated subject |
| VISIT_ID, VISIT_REGISTRY, VISIT_SITE, SITE_MISMATCH | Invalid visit identifiers or registry mismatch |
| VISIT_CODE, DATE_INVALID, DATE_FUTURE | Unknown visit or problematic date |
| WINDOW, VALUE_RANGE | Synthetic window/score exceptions |
| DUPLICATE_VISIT | Multiple records for one usable subject and planned visit |
| MISSING_VISIT | No record for a closed synthetic visit window |

Missing or incorrect headers and field counts stop the run; an ambiguous registry never generates fabricated scheduled data. Each finding cites CSV record-ending line numbers (or the registry row and synthetic plan). Input text SHA-256 fingerprints identify the exact decoded data used; identical inputs and date yield stable outputs.

P1/P2 are arbitrary review queue priorities, not medical urgency. Review proposals explain how to seek source reconciliation; the engine does not mutate data, send queries, adjudicate clinical events, assign deviations, or automatically clear exceptions.

## Verified testing

| Evidence | Actual result |
|---|---:|
| Exact expected synthetic findings | 11 / 11 (all rule/subject/visit/source keys) |
| Standard-library test methods | 12 / 12 passed |
| External requests | 0 |
| Real patient or sponsor records | 0 |

The test suite was executed against the source in Python 3.12.16 on 29 December 2026, with fixtures loaded in memory and mocked filesystem writes for the CLI tests. Coverage includes malformed schemas, boundary dates, missing versus invalid records, duplicate/ambiguous registry, unusable identifiers, date and score edges, escaping malicious HTML text, reproducibility, table markup and input-overwrite protection. The demonstration HTML and JSON were generated by the actual rule engine. The HTML structure was programmatically checked; a rendered browser screenshot was not verified. R reconciliation was omitted because R was unavailable.

## Limitations and next iteration

This is a small illustrative rule engine, not a standardized trial-data model. The rules, priority labels, identifiers and schedule are invented. The test corpus is synthetic, intentionally narrow and not a statistical validation or measure of clinical performance. Production use would require protocol-specific rule ownership, formal validation, controlled audit trails, data privacy, reviewer workflow and change control. No clinical deployment is claimed.
