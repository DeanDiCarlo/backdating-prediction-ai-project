# S&P 500 three-model study

**Question.** Across S&P 500 companies, does information from annual reports improve the prediction of which
stocks beat SPY, beyond a model that sees only prices? Every input is restricted to what was public before each
decision's market open.

| Model | Inputs | Purpose |
| --- | --- | --- |
| A | Eight price features | Baseline |
| B | A + seven Risk Factors statistics, no language model | Do filings matter at all? |
| C | A + a local LLM's cited reading of changed Risk Factors passages | Does an LLM add anything over B? |

Each has an `_industry` variant that adds two-digit SIC indicators, because risk language differs by industry.
C is run on a 100-issuer subset, with `D` = B + the LLM reading; see "Results for C".

## Data

| Item | Count |
| --- | --- |
| Quarterly decisions, 2016Q1–2024Q4 | 36 |
| Listed constituent-quarters | 18,165 |
| Resolved to a current SEC ticker (one row per issuer) | 16,138 (1,885 unresolved, 142 duplicate share classes) |
| With all price features | 15,963 |
| With an eligible annual report, used by every model | 15,034 |
| Issuers / 10-K filings downloaded / with a Risk Factors section | 561 / 5,747 / 5,526 |
| Test decisions (2019Q1–2024Q4) / test rows | 24 / 10,426 |

- **Membership:** the public [fja05680/sp500](https://github.com/fja05680/sp500) history; the list in force strictly
  before each decision day.
- **Prices:** Yahoo Finance daily adjusted prices. **Filings:** SEC EDGAR 10-K primary documents.
- **Dictionary:** Loughran-McDonald negative and uncertainty word lists.

**Survivorship bias remains.** About 10% of constituent-quarters (20% in 2016, 5% in 2024) are companies that were
later acquired or delisted. They have no current SEC ticker and no Yahoo history, so they are excluded. Absolute
returns here are therefore optimistic. The comparison between models uses identical rows, but a CRSP rerun
(`docs/historical-membership.md`) is needed before any return level is quoted as investable.

## Method

- **Features (A):** 1, 3, 6, 12-month and 12-minus-1-month momentum, 60-session volatility, 60-session median
  dollar volume, 252-session maximum drawdown. All use closes strictly before the decision day.
- **Features (B):** Risk Factors word count, negative and uncertainty word shares, cosine similarity to the prior
  year's section, change in length, change in negative share, and days since the report became public. The report
  is the newest 10-K whose first eligible market open is at or before the decision.
- **Features (C):** up to eight paragraphs with word-set overlap below 0.5 against every paragraph of the prior
  report are shown to the model, which returns `worse | same | better`, a 0–3 severity and passage citations.
  Answers that are not valid JSON, or cite a passage that was not shown, are discarded. A `masked` variant replaces
  the company name, ticker and all years, to test whether the model relies on memorised history.
- **Label:** return from the decision-day open to the open 3 or 12 months later, minus SPY over the same window.
- **Training:** for each test quarter, fit on every earlier decision whose outcome window had already closed.
  Features are percentile-ranked within each quarter. Logistic regression and gradient-boosted trees, fixed
  hyperparameters, no tuning on test years.
- **Metrics:** rank IC (Spearman correlation between score and realised excess return, per quarter), and the mean
  excess return of the top fifth minus the bottom fifth. Intervals are a 95% bootstrap over the 24 test quarters.

## Results for A and B


**3-month horizon**

| Learner | Model | Rank IC | Top minus bottom fifth, pp | Top-fifth hit rate |
| --- | --- | --- | --- | --- |
| logistic | A_quant | +0.031 (-0.012 to +0.076) | +1.7 (-0.3 to +3.8) | 47.7% |
| logistic | B_quant_text | +0.044 (+0.001 to +0.088) | +1.8 (+0.1 to +3.8) | 48.2% |
| logistic | A_industry | +0.054 (-0.015 to +0.120) | +1.7 (-1.0 to +4.3) | 48.8% |
| logistic | B_industry_text | +0.054 (-0.011 to +0.118) | +1.6 (-1.2 to +4.1) | 48.9% |
| boosted_trees | A_quant | +0.015 (-0.024 to +0.054) | +0.8 (-0.7 to +2.5) | 45.8% |
| boosted_trees | B_quant_text | +0.025 (-0.013 to +0.065) | +1.0 (-0.6 to +2.7) | 47.1% |
| boosted_trees | A_industry | +0.026 (-0.028 to +0.080) | +1.2 (-0.9 to +3.2) | 46.9% |
| boosted_trees | B_industry_text | +0.043 (-0.008 to +0.097) | +1.9 (-0.2 to +4.1) | 50.2% |
| rule | momentum_12_1 | -0.034 (-0.112 to +0.040) | -1.1 (-4.3 to +2.0) | 43.9% |

| Learner | Comparison | Rank IC gain | Quarters better |
| --- | --- | --- | --- |
| logistic | B_quant_text − A_quant | +0.014 (-0.003 to +0.031) | 17/24 |
| logistic | B_industry_text − A_industry | +0.000 (-0.007 to +0.007) | 12/24 |
| boosted_trees | B_quant_text − A_quant | +0.010 (-0.006 to +0.026) | 15/24 |
| boosted_trees | B_industry_text − A_industry | +0.016 (+0.002 to +0.031) | 18/24 |

**12-month horizon**

| Learner | Model | Rank IC | Top minus bottom fifth, pp | Top-fifth hit rate |
| --- | --- | --- | --- | --- |
| logistic | A_quant | -0.030 (-0.096 to +0.042) | -0.3 (-6.6 to +6.9) | 40.9% |
| logistic | B_quant_text | +0.028 (-0.020 to +0.077) | +2.4 (-2.0 to +7.3) | 45.2% |
| logistic | A_industry | +0.014 (-0.059 to +0.086) | +1.0 (-5.1 to +7.2) | 41.2% |
| logistic | B_industry_text | +0.030 (-0.035 to +0.095) | +1.7 (-4.1 to +7.9) | 41.6% |
| boosted_trees | A_quant | +0.011 (-0.038 to +0.067) | +2.0 (-2.8 to +7.8) | 44.5% |
| boosted_trees | B_quant_text | +0.040 (-0.006 to +0.085) | +3.7 (-0.7 to +8.5) | 46.3% |
| boosted_trees | A_industry | +0.027 (-0.044 to +0.097) | +2.2 (-3.7 to +8.8) | 43.1% |
| boosted_trees | B_industry_text | +0.042 (-0.017 to +0.102) | +2.9 (-2.7 to +8.8) | 44.8% |
| rule | momentum_12_1 | -0.016 (-0.107 to +0.075) | -1.3 (-11.1 to +7.5) | 40.5% |

| Learner | Comparison | Rank IC gain | Quarters better |
| --- | --- | --- | --- |
| logistic | B_quant_text − A_quant | +0.058 (+0.026 to +0.090) | 19/24 |
| logistic | B_industry_text − A_industry | +0.016 (+0.003 to +0.028) | 18/24 |
| boosted_trees | B_quant_text − A_quant | +0.029 (+0.006 to +0.053) | 17/24 |
| boosted_trees | B_industry_text − A_industry | +0.015 (-0.004 to +0.033) | 17/24 |

**Reading.**
- Price features alone barely rank stocks in 2019–2024; every Model A interval includes zero, and the plain
  12-minus-1 momentum rule has a negative rank IC.
- Adding filing statistics raises rank IC in all four learner/horizon combinations, in 15–19 of 24 quarters.
- Most of that gain is industry. With industry indicators in both models, the logistic gain falls from +0.014 to
  0.000 at 3 months and from +0.058 to +0.016 at 12 months.
- The gain comes from the level of negative and uncertain language, not from year-over-year change: quant plus the
  three change features scores the same as quant alone.
- No top-minus-bottom return spread is distinguishable from zero.

**Limits on these numbers.** 12-month windows from consecutive quarters overlap, so the 24 quarters are not
independent and the 12-month intervals are too narrow. Six test years is one market regime. Survivorship bias is
described above. Nothing here is investment advice.

## Results for C (100-issuer subset)

Readings: `qwen2.5:7b-instruct` through Ollama on one RTX 3080 Ti, temperature 0, 806 filing pairs, 1,532 calls
(named and masked), about 35 minutes. Six answers were rejected (five judgments without a citation, one citation
to a passage not shown). The raw readings are in `docs/evidence/sp500-llm-readings.jsonl`.

Rows: 2,871 modeled, 1,953 test stock-quarters from 94 issuers over the same 24 test quarters. All models below
include industry indicators and are refit on this subset, so A and B differ from the full-universe tables.

Rank IC gain, masked readings:

| Learner | Comparison | 3-month | Quarters | 12-month | Quarters |
| --- | --- | --- | --- | --- | --- |
| logistic | B − A | -0.001 (-0.022 to +0.020) | 13/24 | +0.028 (+0.003 to +0.053) | 15/24 |
| logistic | C − A | +0.001 (-0.010 to +0.012) | 14/24 | +0.013 (+0.003 to +0.023) | 17/24 |
| logistic | D − B | +0.004 (-0.005 to +0.012) | 14/24 | +0.021 (+0.006 to +0.037) | 18/24 |
| boosted_trees | B − A | -0.040 (-0.075 to -0.003) | 6/24 | -0.033 (-0.071 to +0.004) | 9/24 |
| boosted_trees | C − A | -0.022 (-0.051 to +0.007) | 10/24 | -0.014 (-0.034 to +0.006) | 9/24 |
| boosted_trees | D − B | -0.003 (-0.020 to +0.013) | 11/24 | +0.004 (-0.014 to +0.022) | 14/24 |

With named readings the logistic 12-month gains are C − A +0.008 (-0.003 to +0.019) and D − B +0.015 (-0.000 to
+0.030); the boosted-tree D − B is -0.025 (-0.044 to -0.008).

**Reading.**
- The LLM reading adds a small 12-month rank-IC gain under logistic regression and nothing at 3 months. Boosted
  trees do not reproduce it and are sometimes worse. No absolute rank IC on this subset is distinguishable from
  zero. This is not evidence of a robust LLM advantage.
- The reading barely varies: 82% of valid named answers are `worse`, severity 2 (623 of 762), and one answer in
  1,526 is `better`. Changed Risk Factors paragraphs almost always describe a new or larger risk, so the prompt
  measures the section's genre more than the company.
- Leakage check: named and masked answers agree on the outlook for 728 of 760 pairs (96%) and on outlook plus
  severity for 698 (92%). Masked gains are not smaller than named gains, so names and years are not what drives
  the result. This does not rule out the model recognising a company from the passage content.
- Ablation (masked): dropping the changed-passage count from C leaves the logistic 12-month gain at +0.011
  (+0.004 to +0.017, 19/24); the count alone gives +0.003 (-0.006 to +0.012). The gain is from the judgment.
- Twelve gain intervals per variant were examined and none was corrected for multiple comparisons.

## Results for the second prompt (same 100 issuers)

The second prompt (`finsight/sp500/llm2.py`) replaces the single verdict with a label for each changed Risk Factors
passage (adverse event, favorable event, hypothetical, boilerplate) and scores from -2 to +2, each with citations,
for revenue, profitability, liquidity and outlook, read from up to six MD&A paragraphs. Design notes:
`docs/qualitative-signal-architecture.md`.

- Readings: 785 filings per variant from Qwen 2.5 7B on a 3080 Ti, 1,570 in total, none rejected outright. 21 of the
  806 pairs had no passage to show. Evidence: `docs/evidence/sp500-llm2-readings.jsonl`.
- Dropped parts (masked): 534 individual scores, 457 for having no citation and 77 for citing a passage not shown.
  No risk list was dropped; 19 filings had no changed risk passage to label. A dropped part is missing, not neutral.
- The prompt was revised once after a 38-filing pilot in which 18 answers were rejected
  (`docs/evidence/sp500-llm2-pilot1-readings.jsonl`). The pilot looked at answers only, before any join to returns.
- Spread (masked): revenue -2/-1/0/+1/+2 = 56/109/71/211/208, profitability 20/178/133/246/74,
  outlook 0/78/137/307/22; liquidity was scored for only 263 filings. Risk labels: 45% adverse event, 33%
  hypothetical, 21% boilerplate, 24 favorable events in 4,827 passages. The 45% share looks too high to be right
  and has not been checked by hand.
- Named vs masked: the same score on 78% to 86% of filings per dimension, the same label on 85% of passages. That is
  lower than the first prompt's 96%, which is expected when answers are no longer nearly constant.

Test set: 1,930 stock-quarters, 24 quarters, industry controls on. Rank IC gain, mean and 95% interval:

| Comparison | Variant | 3-month | 12-month |
| --- | --- | --- | --- |
| Logistic C - A | masked | -0.035 (-0.072 to +0.003), 9/24 | -0.032 (-0.056 to -0.009), 7/24 |
| Logistic D - B | masked | -0.029 (-0.062 to +0.007), 7/24 | -0.022 (-0.040 to -0.005), 8/24 |
| Boosted trees C - A | masked | -0.001 (-0.041 to +0.040), 12/24 | -0.028 (-0.065 to +0.007), 9/24 |
| Logistic C - A | named | -0.040 (-0.074 to -0.004), 9/24 | -0.009 (-0.042 to +0.024), 12/24 |
| Logistic D - B | named | -0.031 (-0.063 to +0.004), 5/24 | -0.010 (-0.043 to +0.024), 9/24 |
| Boosted trees C - A | named | -0.009 (-0.051 to +0.034), 12/24 | -0.033 (-0.071 to +0.004), 9/24 |

- The answers now differ between companies, and the model ranks stocks worse with them than without them. Adding
  nine noisy features to about 900 training rows is the likely cause; that explanation is not tested.
- Exploratory, after the result was seen, so not evidence: taken one at a time, the risk-label counts have no
  relation to later returns (mean quarterly rank IC within +/-0.02), while the mean MD&A score has +0.061 (masked)
  and +0.045 (named) at 12 months and about +0.03 at 3 months. Overlapping 12-month windows overstate how
  reliable those figures are.
- The test this suggests, on issuers not yet read so that it is not fitted to this sample: one feature, the mean
  MD&A score, added to A and to B. It was fixed in `docs/overnight-run-plan.md` before the run; results follow.

## Held-out test of the mean MD&A score (425 other issuers)

Same prompt, unchanged, on every issuer outside the first 100: 3,346 filing pairs, 3,279 with a passage to read,
masked text, read in 3 h 43 min with no restart. No reading was rejected; 18.0% of individual scores were dropped
and 7.5% of filings kept no score. Readings were not joined to returns until the run had finished. The only LLM
feature is `llm_mda_mean`; the risk labels are recorded but unused. Test set: 7,735 stock-quarters, 402 issuers, 24
quarters, industry controls on. Evidence: `docs/evidence/sp500-llm2-rest-readings.jsonl`.

| Rank IC gain from adding the mean MD&A score | 3-month | 12-month |
| --- | --- | --- |
| Logistic, over B (**primary at 12 months**) | -0.000 (-0.001 to +0.001), 7/24 | **+0.002 (-0.000 to +0.004), 13/24** |
| Logistic, over A | +0.000 (-0.001 to +0.002), 13/24 | +0.003 (-0.000 to +0.007), 16/24 |
| Boosted trees, over B | +0.000 (-0.008 to +0.009), 9/24 | +0.001 (-0.007 to +0.009), 12/24 |
| Boosted trees, over A | +0.001 (-0.006 to +0.008), 13/24 | +0.002 (-0.009 to +0.013), 10/24 |

- Primary result: the interval includes zero, so by the rule set in advance this is reported as no effect.
- The score on its own, not through a model: mean quarterly rank IC with the 12-month excess return is +0.037
  (-0.002 to +0.076), positive in 13 of 24 quarters, and +0.026 (-0.011 to +0.061) at 3 months. The exploratory
  +0.061 on the first 100 issuers shrank and no longer excludes zero.
- No top-minus-bottom return spread improves; with boosted trees over B it falls by 1.3 points at 12 months
  (-2.4 to -0.2).

Leakage check, named text: the same 3,279 filings read with company names and years left in (3 h 45 min, none
rejected, 18.4% of scores dropped). Test set: 7,732 stock-quarters.

| Rank IC gain from adding the mean MD&A score, named text | 3-month | 12-month |
| --- | --- | --- |
| Logistic, over B | +0.001 (-0.000 to +0.003), 18/24 | +0.003 (+0.000 to +0.005), 15/24 |
| Logistic, over A | +0.002 (-0.001 to +0.004), 15/24 | +0.005 (+0.001 to +0.008), 17/24 |
| Boosted trees, over B | -0.007 (-0.014 to -0.000), 10/24 | -0.003 (-0.010 to +0.004), 9/24 |
| Boosted trees, over A | -0.004 (-0.015 to +0.008), 11/24 | -0.009 (-0.018 to -0.000), 11/24 |

- Named and masked readings give the same score on 83% of revenue, 81% of profitability, 85% of liquidity and 76% of
  outlook answers; the two mean scores correlate at 0.91. The named score on its own has a 12-month rank IC of
  +0.038 (-0.004 to +0.081), against +0.037 masked.
- With names, the logistic gains are slightly larger and two intervals just exclude zero, while boosted trees get
  worse. The gains are a few thousandths either way; names and years are not producing an effect that masking hides,
  and the named run is not the primary test.

## Portfolio backtest

`python -m finsight.sp500 portfolio` turns the saved walk-forward scores into portfolios. At each of the 24 test
decisions (2019-01-02 to 2024-10-01) it buys the top fifth of stocks by the 3-month score at the open, equal weight,
and sells at the next decision's open (last exit 2025-01-02). SPY is bought and sold at the same opens. Returns use
dividend-adjusted Yahoo prices and are gross of costs. Sharpe uses the 3-month Treasury bill rate (FRED DTB3).
Output: `outputs/sp500/portfolio*.json` and the daily value of each portfolio in the matching `.csv`.

Full universe, logistic scores, about 86 holdings per quarter out of about 434:

| Portfolio | Annual return | Volatility | Sharpe | Max drawdown | Mean quarterly return minus SPY (95% interval) | Quarters ahead of SPY |
| --- | --- | --- | --- | --- | --- | --- |
| SPY | 17.5% | 19.8% | 0.79 | -33.7% | | |
| All modeled stocks, equal weight | 14.6% | 21.0% | 0.64 | -38.7% | -0.5 pts (-1.8 to +0.8) | 10 of 24 |
| A, top fifth | 19.2% | 23.8% | 0.76 | -32.9% | +0.5 pts (-1.1 to +2.4) | 12 of 24 |
| B, top fifth | 19.2% | 23.2% | 0.77 | -33.7% | +0.5 pts (-0.9 to +2.1) | 12 of 24 |
| A with industry, top fifth | 16.5% | 22.3% | 0.69 | -32.3% | -0.1 pts (-1.4 to +1.3) | 12 of 24 |
| B with industry, top fifth | 16.8% | 22.3% | 0.70 | -33.4% | +0.0 pts (-1.3 to +1.4) | 12 of 24 |

- No portfolio is distinguishable from SPY. The A and B portfolios end with a higher return, with more volatility
  and a slightly lower Sharpe ratio, and they beat SPY in exactly half of the quarters.
- Equal-weighting the whole universe trailed SPY by 2.9 points a year, because SPY is weighted by company size and
  the largest companies led this period. Against that fairer yardstick the A and B portfolios earned about 1.0 point
  more per quarter; only B's interval excludes zero (+0.06 to +2.1 pts), and it is one of eight such comparisons.
- 49% of the stocks held by B beat SPY over their quarter, against 47% of all modeled stocks.
- Turnover is 59% to 67% of names per rebalance without industry controls. At 0.1% per trade that costs about
  0.5 points a year, which is not deducted above.
- Boosted-tree portfolios are in `portfolio.json`; none is distinguishable from SPY either.

Held-out LLM sample (425 issuers, about 64 holdings per quarter out of about 322, logistic, industry controls):

| Portfolio | Annual return | Volatility | Sharpe | Max drawdown | Mean quarterly return minus SPY (95% interval) |
| --- | --- | --- | --- | --- | --- |
| B, top fifth | 18.9% | 22.3% | 0.78 | -32% | +0.4 pts (-0.9 to +1.8) |
| B plus the mean MD&A score, top fifth | 18.5% | 22.3% | 0.76 | -32% | +0.4 pts (-1.1 to +1.8) |

Adding the LLM score changes almost none of the holdings, so the two portfolios are nearly the same.

Limits: one six-year period that was mostly a rising market; stocks without Yahoo prices are missing, which
flatters every stock portfolio relative to SPY; a stock that stops trading mid-quarter is held at its last price.

## Fundamentals

The proposal's quantitative model used company fundamentals. `python -m finsight.sp500 fundamentals` downloads SEC
XBRL company facts for all 560 issuer CIKs and builds 12 features from the newest annual report **filed before the
decision day**: revenue growth, asset growth, change in net income over assets, net margin, operating margin,
return on assets, liabilities over assets, earnings yield, free-cash-flow yield, book-to-market, sales-to-price and
the age of the report. Market value is diluted shares times the last close before the decision, with the share
count restated for later splits (Yahoo closes are in today's share units).

- Coverage: 15,773 of 16,138 stock-quarters have a fiscal year to read; single features are present for 88% to 98%
  of rows, except operating margin at 71%. A missing value becomes the middle rank plus a flag, as for other features.
- Same 10,426 test stock-quarters and 24 quarters as A and B. Rank IC gain, mean and 95% interval:

| Comparison | Learner | 3-month | 12-month |
| --- | --- | --- | --- |
| Price + fundamentals minus price (A) | logistic | -0.009 (-0.043 to +0.023) | -0.001 (-0.034 to +0.031) |
| Same, with industry controls | logistic | -0.009 (-0.023 to +0.005) | +0.004 (-0.008 to +0.015) |
| Same, with industry controls | boosted trees | +0.002 (-0.018 to +0.023) | -0.017 (-0.032 to -0.004) |
| Filing statistics on top of price + fundamentals + industry | logistic | +0.002 (-0.005 to +0.009) | +0.010 (+0.000 to +0.020) |
| Filing statistics on top of price + fundamentals + industry | boosted trees | +0.007 (-0.004 to +0.018) | +0.012 (-0.000 to +0.024) |

- Fundamentals did not improve the ranking in this sample, and with boosted trees at 12 months they made it worse.
- The small 12-month gain from filing word statistics survives the addition of fundamentals with the logistic
  model (+0.010, better in 18 of 24 quarters), at about two thirds of its size without them (+0.016).
- A top-fifth portfolio from price + fundamentals returned 18.5% a year (Sharpe 0.76) against 19.2% for price
  alone and 17.5% for SPY; its quarterly return minus SPY is +0.4 pts (-1.2 to +1.9).
- Limits: annual figures only, so they are up to 15 months old when used; quarterly reports would be fresher. Tags
  differ between issuers: revenue takes the largest of five candidate tags, banks and REITs fit the margins poorly,
  and 57 rows (0.4%) still have an implausible sales-to-price ratio. Share counts below one million are treated as
  filed in thousands and market value is left missing. Exxon and BlackRock have no facts under their current CIK.
  No value was checked against a second data provider.

## Human review of the readings (first reviewer)

Nick reviewed his 25 held-out filings blind, following `docs/reading-review-plan.md`; Dean's sheet is not filled in
yet, so there is no agreement between reviewers to report. `python -m finsight.sp500 review-compare` writes
`docs/evidence/review/agreement.json`.

- MD&A scores (100 answers): the model gave a score on 71. Nick's direction (better, same, worse) matched the
  model's on 50 of those 71 and was opposite on 2; in 17 the model saw a change where he saw none. On the 29 where
  the model's score had been dropped for lack of a citation, he answered "same" 27 times.
- By dimension, same direction: profitability 22 of 24, revenue 15 of 24, outlook 9 of 18, liquidity 4 of 5.
- Risk labels (66 passages): exact agreement on 19. Nick called 55 of 66 hypothetical. The model called 28
  "adverse_event" (already happened); he agreed on 4 of them, and called 19 hypothetical.
- Limits: one reviewer and 25 filings. He answered many scores in words (better, same, worse), which are read as
  +1, 0 and -1, so size cannot be compared, only direction. He never answered "none", so his "same" may cover both
  "unchanged" and "not supported". Three misspelled labels were matched to the nearest valid label.
- Reading: this supports the earlier doubt that 45% of changed risk passages describe events that already
  happened, and it fits the Hilton case. The profitability score looks the most trustworthy part of the reading.

## Two LLM case studies

Both come from the held-out sample (masked text, logistic, industry controls, 12-month horizon). They were picked
after returns were known, from the 12 filings whose rank the LLM score moved the most in each direction, so they
illustrate the mechanism and are not evidence of an effect. "Rank" is the percentile within that quarter's stocks;
higher means the model thinks the stock is more likely to beat SPY. Passages are quoted as the model saw them.

### Where the reading helped: VF Corp, decision 2023-07-03

- Filing: 10-K for the year ended 2023-04-01, accession `0000103379-23-000006`, public from 2023-05-26.
  <https://www.sec.gov/Archives/edgar/data/103379/000010337923000006/vfc-20230401.htm>
- Reading: revenue -1 (cites M3, M4), profitability -2 (cites M5, M6); liquidity and outlook were dropped for
  having no citation. Mean score -1.5.
- M5: "Gross margin decreased 200 basis points to 52.5% ... primarily driven by higher promotional activity, and
  higher material and labor costs".
- M6: "Earnings per share decreased to $0.31 ... from $3.10 ... The most significant individual driver of the
  decrease was the Supreme reporting unit goodwill and intangible asset impairment charges, which totaled $735.0
  million".
- Effect: rank fell from the 65th to the 56th percentile. Over the next 12 months the stock trailed SPY by 56 points.
- Why it worked: the passages state results in numbers, and the scores follow from them.

### Where the reading hurt: Hilton, decision 2023-01-03

- Filing: 10-K for 2021, accession `0001585689-22-000013`, public from 2022-02-17, so 10 months old when used.
  <https://www.sec.gov/Archives/edgar/data/1585689/000158568922000013/hlt-20211231.htm>
- Reading: revenue -2 (cites M2), profitability -2 (cites M2, M4), outlook -1 (cites M1, M3). Mean score -1.67.
- M2, the only support for "revenue fell sharply": "declines in consumer demand due to adverse general economic
  conditions ... can reduce the amount of management and franchise fee revenues we are able to generate ... As a
  result of the COVID-19 pandemic, several of these factors ... had a significant effect on global economic
  conditions and consumer demand".
- M4: "If we are unable to decrease these costs significantly or rapidly when demand for our hotels decreases, the
  resulting decline in our revenues can have an adverse effect on our net cash flows, margins and profits."
- Effect: rank fell from the 60th to the 50th percentile, the largest move in the sample. Over the next 12 months
  the stock beat SPY by 17 points.
- Why it failed, in two steps. The passage picker chose Hilton's general "factors affecting our business" text,
  which contains no result for the year. The model then scored descriptions of what could reduce revenue as if
  revenue had fallen, and its citations passed validation because the passages exist. Validation checks that a cited
  passage was shown, not that it supports the score. The filing was also 10 months old.

Even these largest cases move a stock by about 10 percentile points, which fits the finding that the score changes
rankings very little.

## Reproduce

```
python -m pip install ".[dev,sp500]"
export SEC_USER_AGENT="FinSight Research you@example.edu"
python -m finsight.sp500 universe      # data/raw/sp500/universe.json
python -m finsight.sp500 prices        # about 1 minute
python -m finsight.sp500 filings       # about 35 minutes, 5,747 documents
python -m finsight.sp500 features
python -m finsight.sp500 text
python -m finsight.sp500 fundamentals  # optional; adds results-fund.json to the model stage
python -m finsight.sp500 model         # outputs/sp500/results.json, scores.csv
python -m finsight.sp500 portfolio     # outputs/sp500/portfolio*.json
```

Model C, on a machine with a GPU and an OpenAI-compatible local server such as Ollama:

```
python -m finsight.sp500 llm-packet                      # where the filings are; writes outputs/sp500/llm-packet.jsonl
ollama pull qwen2.5:7b-instruct
python -m finsight.sp500 llm-read --limit 5              # smoke test; resumable, rerun without --limit
python -m finsight.sp500 llm-features --variant named    # and --variant masked
python -m finsight.sp500 model --variant named           # adds outputs/sp500/results-llm-named.json
```

`llm-read` needs the packet file and the package installed with `.[dev]`. Start the server with
`OLLAMA_CONTEXT_LENGTH=8192` so the longest prompts are not truncated.
