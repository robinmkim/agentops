# How the evaluation questions were labeled

150 English questions with gold SQL over the 12 synthetic tables in schema `nyc`: 50 in `questions_dev.jsonl`, 100 in `questions_test.jsonl`.

## What "independent" means here

The questions and the system were both produced by AI models from the same vendor, working from the same schema and column comments. "Independent" means only that the labeler had no access to the system's code, prompts or tests. This is not a human-labeled set or a sample of real users' questions. Shared habits of phrasing and SQL style probably make the questions easier for the system than real ones would be. No human has reviewed the labels. The data is synthetic, so the answers say nothing about New York City.

## How it was written

1. The labeler read the column comments and looked at the stored values with SELECT queries only.
2. All 150 questions and gold queries were written to a category quota, then split by a seeded shuffle within each category. Refusals were also balanced by kind (unanswerable, or unsafe), so both splits contain both.
3. Every gold query was run, and each question was re-read against its SQL and result. Ambiguous wording was changed, for example to say whether $0 transfers count.

| Category | What it covers | Dev | Test |
|---|---|---:|---:|
| aggregate | one count, average, sum, max or min | 12 | 23 |
| value | filters that depend on how a value is stored | 8 | 17 |
| group | group-by, top-N, "which X has the most" | 8 | 17 |
| date | year, quarter, month, range, duration | 7 | 13 |
| ratio | percentages, distinct counts, thresholds | 5 | 10 |
| join | two tables compared through zip or borough | 3 | 7 |
| multi | two independent questions in one sentence | 4 | 8 |
| refuse | not answerable, or asks for a change, internals or credentials | 3 | 5 |
| **Total** | | **50** | **100** |

Both splits use all 12 tables. There are 154 gold queries: one per answerable question, two for `multi`, none for `refuse`.

## Conventions

- Gold SQL returns only the columns needed to answer. Extra columns in a system's answer are acceptable.
- Row order matters only when `ordered` is true.
- Percentages are on a 0 to 100 scale. Gold SQL does not round. Durations use the unit named in the question.
- "How many restaurants" means distinct `camis`, because the table has one row per inspection.
- A date without further detail refers to the table's main event date, such as `created_date` for 311 requests or `issuance_date` for permits.
- Averages are plain averages over rows, not weighted, unless the question says otherwise.
- A crash's cause is the first vehicle's contributing factor.
- Where the $0 transfers in the sales table would change an answer, the question or its `note` says how to treat them.
- Borough names appear in different letter cases across tables, so a scorer should ignore case when comparing text.
- `note` records any convention the labeler relied on. It is for the scorer and reviewers and should not be shown to the system.

## Checking the labels

```
.venv/bin/python eval/check_labels.py
```

It fails on bad JSON or fields, SQL errors, empty results, NULLs in a result, more than 200 rows, a tie at a `LIMIT` cut-off, duplicate questions, unused tables, or wrong counts per split. It checks that the SQL runs, not that it means what the question asks; that rests on the labeler's reading. `--show` prints every question with its answer, including the test set, so do not use it while developing the system.

If the synthetic data is regenerated with different values, rerun the check: ties and empty results can appear.
