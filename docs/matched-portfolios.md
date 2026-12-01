# Matched filing-signal portfolio pilot

The frozen rule uses 2021 for development, skips 2022, and evaluates eight quarterly decisions in 2023–2024. Both strategies share the same decision-time price-eligible universe and next regular open. A decision needs at least four names. Each strategy selects its top two in equal weights. Momentum ranks the trailing 12-month adjusted close return. The hybrid adds a 25% weight on the filing score to a 75% momentum rank weight. Ties break alphabetically.

The signal compares the most recent eligible report to the prior-year report of the same form with a period end 350–380 days earlier. The model answers each of two questions about operational and liquidity risk using evidence from both reports. It returns one direction and two verbatim, cited quotes or abstains. Assembly checks the date, company, accession, quote and response structure. Those checks do not establish that a model interpreted the quoted evidence correctly. The directions map improved, unchanged and worsened to +1, 0 and −1. The mean of supported directions maps to [0, 1]. A wholly missing signal stays null in the dataset and receives 0.5 at ranking.

Run on the price snapshot and filing corpus from the [cohort benchmark](cohort-benchmark.md).

```sh
python -m finsight portfolio signal-prepare --input outputs/cohort/corpus.json --output outputs/pilot/signal-run
python -m finsight portfolio signal-generate --output outputs/pilot/signal-run
python -m finsight portfolio signal-publish --input outputs/pilot/signal-run --output outputs/pilot/signals.json
python -m finsight portfolio freeze --input outputs/pilot/signals.json --prices data/raw/cohort-prices.csv --output outputs/pilot/frozen.json
python -m finsight portfolio evaluate --input outputs/pilot/frozen.json --prices data/raw/cohort-prices.csv --output outputs/pilot/results.json
```

The frozen file records source digests, the ex-ante universe, scores, abstentions, execution dates and selected weights before the outcome stage reads adjusted opens. The primary path rebalances quarterly until the next regular open after the first quarter's opening decision in 2025. Each buy or sell costs 10 basis points of traded dollars, including entry and liquidation. Turnover sums dollars traded divided by pre-trade NAV at each trade. SPY is held from first entry to liquidation and pays the same entry and exit rate. The adjusted-open series already accounts for provider adjustments. Drawdown is marked at each regular open. The forward-year cohorts overlap and appear separately as gross and net excess returns. Missing held-price paths are flagged with the affected ticker and window.

The initial execution verified eight holdout decisions and retained all 64 filing abstentions after SEC access returned HTTP 403. The hybrid and momentum portfolios selected the same holdings at every decision. This execution verifies portfolio mechanics. A cited-signal comparison requires verified filing inputs.

Related to [#14](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/14) and [#11](https://github.com/DeanDiCarlo/backdating-prediction-ai-project/issues/11).
