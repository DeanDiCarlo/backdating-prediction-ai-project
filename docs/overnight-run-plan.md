# Overnight GPU run plan (night of 2026-12-01)

## What is being tested, fixed before the run

- Prompt: `finsight/sp500/llm2.py` exactly as used on the first 100 issuers. No wording changes.
- Sample: the 425 issuers with a filing pair that were not in the first 100 (3,346 filing pairs, 3,279 with a passage to read). None of their
  readings or model results have been seen.
- Feature: one, `llm_mda_mean` (mean of the cited MD&A scores). Risk labels are recorded but not used.
- Comparison: A + feature vs A, and B + feature vs B, industry controls on, same walk-forward split.
- Primary result: logistic, 12-month, masked text, rank IC gain over B. Everything else is secondary.
- Called a pass only if the 95% interval of the primary result excludes zero. Otherwise reported as no effect.

## Run

| Phase | Calls | Estimate at 4.5 s per call | Needed for the result |
| --- | --- | --- | --- |
| 1. Masked | 3,346 | 4.2 hours | Yes |
| 2. Named | 3,346 | 4.2 hours | No, leakage check only |

The reader is resumable: it skips readings already written, so a restart loses at most one call.

## Roles

| Role | What it is | What it does |
| --- | --- | --- |
| Runner | Shell loop in WSL | Runs the reader; restarts Ollama and the reader if no reading is written for 5 minutes |
| Heartbeat | Shell loop in WSL | Every 10 minutes pushes `status.json` and the newest readings to branch `devin/overnight-status` |
| Observer | Separate Devin session | Reads the status branch every 30 minutes; checks the gates below; writes a verdict (OK, WARN, STOP) with evidence |
| Admin | This session | Wakes every 30 minutes, reads the observer's verdict, checks the machine directly, decides, logs each decision in `docs/overnight-run-log.md` |

Why the split: only this session can reach the laptop, so only the admin can act. The observer works from the pushed
branch, so it keeps reporting even if the connection to the laptop drops, and it never sees returns.

## Gates the observer checks

| Gate | WARN | STOP |
| --- | --- | --- |
| Heartbeat age | over 20 minutes | over 40 minutes |
| Pace | under 8 readings a minute for 20 minutes | no new reading in 30 minutes after a restart |
| Whole readings rejected | over 2% | over 10% |
| MD&A scores dropped (uncited or bad citation) | over 30% of scores (first 100 issuers: 17%) | over 50% |
| Filings with no usable MD&A score | over 25% (first 100: 11.5%) | over 40% |
| Most common score profile | over 30% of filings | over 60% (the first prompt's failure) |
| GPU temperature | over 85 C | over 92 C |

The observer never looks at prices or returns. Gates use answers only.

## Admin decisions

- WARN: note it, look at 10 raw answers, continue.
- STOP caused by the machine (server down, GPU, disk): fix and resume. Nothing is lost.
- STOP caused by reading quality: pause, diagnose from raw answers only. A fix to validation or the runner is
  allowed. A change to prompt wording makes it a new experiment: allowed once, recorded in the log, and the run
  restarts from zero.
- Re-run budget: a restart of phase 1 needs 4.2 hours plus 30 minutes. With a 08:00 deadline the last moment to
  restart phase 1 is 03:15. After that the admin keeps what exists and reports a partial sample.
- Phase 2 starts only if phase 1 finished and at least 4.5 hours remain; otherwise it is skipped or left partial.
- Scoring (joining to returns) happens once, after phase 1 is complete, and never before.

## Morning deliverable

Result table for the primary and secondary comparisons, counts of dropped parts, the decision log, an updated
`docs/sp500-three-model.md` and deck, pushed to PR #26.

## Risks

- The laptop sleeps after 2 hours idle on AC power. Sleep must be turned off for the night.
- If the editor connection to the laptop closes, the admin cannot intervene; the runner and heartbeat continue alone.
- The status branch is pushed from the laptop with Dean's GitHub credentials.
