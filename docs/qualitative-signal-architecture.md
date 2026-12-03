# How filing text could improve stock picks

Status: design notes. Nothing here is a measured result unless it cites `docs/sp500-three-model.md`.

## What the first two runs showed

- Filing word statistics (Model B) add a little rank information, mostly through industry.
- One overall verdict per filing (first LLM prompt) did not vary: 82% of answers were "worse, severity 2".
- A signal can only help selection if it (1) differs between companies, (2) is not already in the price features,
  and (3) is known before the market has finished reacting to it. Every idea below is judged on those three.

## Where an LLM plausibly beats word counting

| Idea | What the LLM extracts | Why it might add information | Cost on a 3080 Ti |
| --- | --- | --- | --- |
| 1. Realized vs hypothetical risk (running now) | Per changed Risk Factors passage: already happened, hypothetical, boilerplate | Word counts cannot tell "we may be sued" from "we were sued" | 1 call per filing |
| 2. MD&A direction scores (running now) | Revenue, profitability, liquidity, outlook, each -2..+2 with citations | Management's own account does get better or worse year to year | same call |
| 3. Surprise against momentum | Idea 2 score minus what the price trend implies | Good news in a falling stock, or bad news in a rising one, is the part not yet priced | no extra calls |
| 4. Sector-relative reading | Each score ranked within its industry and quarter | Removes the industry effect that explained most of Model B's gain | no extra calls |
| 5. Tone change, not tone level | This year's scores minus last year's for the same company | A company's own baseline wording cancels out | no extra calls |
| 6. Guidance and capital actions | Raised/lowered guidance, buyback, dividend change, new debt, covenant waiver, going-concern wording | Discrete facts with a known sign; easy to verify by hand | 1 more call |
| 7. Quarterly reports and 8-Ks | Same extraction on 10-Q and event filings | Four to twelve fresher observations a year instead of one stale one | 4-10x calls |
| 8. Earnings-call style Q&A | Not in SEC filings; would need transcripts | Analysts' questions expose what management avoids | new data source |

Ideas 3 to 5 are free: they reuse readings already made and only change how features enter the model.

## How the features should enter the model

- Rank every LLM feature within the quarter (already done), then also within industry.
- Add interaction terms with momentum for the logistic model; boosted trees find these themselves but need more rows
  than 100 companies provide.
- Keep a missing reading as missing. An invalid or uncited answer must not become a neutral score.
- Judge on rank IC gain over Model B, not over Model A, so the LLM is credited only for what word counts miss.

## Checks that keep a result believable

- Named vs masked text on every prompt.
- Filings dated after the model's training cutoff (2025-2026 for Qwen 2.5) as the only clean out-of-sample test.
- A prompt may be revised after a pilot that looks at answer spread only. Once returns have been joined, the prompt
  is frozen; any later change is a new experiment with its own name.
- Human review of a sample of labels (target 50 passages) to measure how often "already happened" is correct.

## Toward an investing agent

The harness is the reusable part: any agent signal can be dropped in as a feature file keyed by quarter and issuer
and scored on the same stock-dates. A reasonable order of work:

1. Full 561-issuer run of whichever prompt survives the 100-issuer test.
2. Ideas 3 to 6 on the same readings.
3. Quarterly filings (idea 7), which also shorten the gap between information and decision.
4. A frozen-prediction live test: commit this quarter's rankings, score them next quarter.
5. Only then portfolio construction, costs and position limits.

Nothing in this document is investment advice.
