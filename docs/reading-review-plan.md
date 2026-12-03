# Checking the LLM readings by hand

Nobody has yet checked whether Qwen's readings are right. This plan has Dean and Nick each score 25 filings
without seeing the model's answers, then compares the three. Budget about two hours each.

## What it answers

1. When a person reads the same passages, do they give the same MD&A scores as the model?
2. Do the model's risk labels hold up? It called 45% of changed risk passages "already happened", which looks high.
3. Do two people agree with each other? If not, the task itself is ambiguous and the model cannot be blamed.

## The sample

- 40 filings drawn at random (seed 20261202) from the 425 held-out companies, masked text, among filings that
  have MD&A passages.
- 10 filings go to both of you, to measure agreement between people. 15 more go to each of you alone.
- Each filing has up to 6 MD&A passages and the first 3 changed risk passages.
- Company names and years are masked, exactly as the model saw them. Do not look the company up.

## Files (in `docs/evidence/review/`)

| File | Purpose |
| --- | --- |
| `packet-dean.md`, `packet-nick.md` | The passages to read, one "Item" per filing |
| `sheet-dean.csv`, `sheet-nick.csv` | Where you type answers, one row per question |
| `key.csv` | The model's answers. **Do not open until both sheets are finished** |

## Steps

1. Open your packet and your sheet side by side. Work one item at a time.
2. For each item, fill the `your_answer` column for the four MD&A rows, using only the M passages:

   | Row | Question | Answer |
   | --- | --- | --- |
   | `revenue` | Did revenue get better or worse this year? | -2, -1, 0, 1, 2 or `none` |
   | `profitability` | Did margins or earnings get better or worse? | same |
   | `liquidity` | Did cash, debt or borrowing capacity get better or worse? | same |
   | `outlook` | What does management say about the period ahead? | same |

   -2 is much worse, -1 worse, 0 unchanged or mixed, +1 better, +2 much better. Answer `none` when the passages do
   not say. A passage that only describes what *could* happen is `none`, not a negative score.
3. For rows `R1` to `R3`, label the risk passage:

   | Label | Meaning |
   | --- | --- |
   | `adverse_event` | Something bad that has already happened to this company |
   | `favorable_event` | Something good that has already happened |
   | `hypothetical` | Something that could happen, specific to this company |
   | `boilerplate` | Generic wording that could appear in any company's filing |

4. Use the `note` column for anything odd: a passage that is a table fragment, cut off mid-sentence, or not really
   about results.
5. Do not discuss the 10 shared items with each other until both sheets are done.
6. Commit your sheet, then run:

   ```
   python -m finsight.sp500 review-compare
   ```

   It writes `docs/evidence/review/agreement.json`.

## Reading the result

- **MD&A scores:** exact agreement with the model, agreement within one point, and how often the model and a person
  disagree on direction (one positive, one negative). Opposite direction is the serious error.
- **`none` answers:** if you often answer `none` where the model gave a score, the model is scoring passages that
  contain no result. The Hilton case in `docs/sp500-three-model.md` is an example.
- **Risk labels:** the share of the model's `adverse_event` labels that you also call `adverse_event`.
- **Between people:** agreement on the 10 shared filings. Model-versus-person agreement cannot be expected to
  exceed this.

## What to report

State the counts as they come out, for example "the model matched a reviewer exactly on X of Y scores and took the
opposite direction on Z". 40 filings is a small sample: it can show that the readings are often wrong, but it cannot
show that they are reliable.

## Regenerating the sample

`python -m finsight.sp500 review-sample` rebuilds the packets, sheets and key from the held-out packet and readings.
It overwrites the sheets, so do not run it after you have started answering.
