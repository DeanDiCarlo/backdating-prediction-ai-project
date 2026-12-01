# Eight-company filing benchmark

The fixed cohort is AAPL, MSFT, NVDA, JPM, XOM, JNJ, COST, and CAT. These familiar large firms were chosen retrospectively and all survived the period. The results concern this cohort and do not establish performance for historical index constituents. The decision grid contains the first XNYS regular open in each quarter of 2021–2024, for 128 planned observations.

## Acquisition and reproduction

Use Python 3.12 with `pip install ".[dev,study,quant]"`. Set `SEC_USER_AGENT` to a descriptive application name and a monitored contact email in the shell. Use the pinned model files documented in the [NVIDIA study](evidence/nvda-cross-filing-study.md).

```sh
python -m finsight benchmark prices --output data/raw/cohort-prices.csv
python -m finsight benchmark acquire --output outputs/cohort
python -m finsight benchmark freeze --output outputs/cohort
python -m finsight benchmark rank --output outputs/cohort
python -m finsight benchmark generate --output outputs/cohort
python -m finsight benchmark publish --output outputs/cohort
```

The SEC stage caches submissions by CIK and original EDGAR HTML by accession. It records the reported period, acceptance and eligible open, URL, source hash, and extraction status for each filing. A local fallback JSON file maps accession to an issuer PDF record with `path`, `url`, and `sha256`. Supply it with `--fallback`. The extractor checks the accession in the PDF metadata and records page ranges. HTML passages use section-relative word spans. The acquisition log retains failed attempts even after successful retries. Keep the input tree and generated outputs outside Git.

The versioned question spec has six questions per company. Freeze it with the corpus before ranking. A source requirement with no eligible matching span blocks its case. Review the frozen evidence spans against the filings before treating evidence coverage as gold. The benchmark labels all blocked cases and reports the original denominator of 48 cases. Candidate selection uses a 24-month lookback based on the first eligible regular open and applies company and time filters before ranking. Copy the frozen corpus and manifest into a separate local directory to check reproducibility. Compare the ranked IDs and candidate hashes for each case and method. Wall-clock timings will vary.

The price command freezes unadjusted and adjusted inputs for December 2019 through December 2025, with the source version, SHA-256, and per-ticker coverage. The portfolio uses adjusted opens and closes to carry provider adjustments for splits and distributions.

## Review and presentation

Open `replay.html` from disk. The company and cutoff selectors show the passages and recorded responses. The coverage heatmap shows usable filings out of known filings and marks incomplete submissions. `scorecard.json` reports retrieval and structural answer validation using their own denominators. It records each contributor’s reviewed denominator separately.

Give Dean the blind packets and primary CSV. Give Nicholas the same packets and secondary CSV, which assigns one single-filing, one cross-filing, and one abstention case per company across the three generation methods when available. Keep the method key private until both reviews are entered. Record fully supported correctness and supported claim counts in each CSV, then rerun publish to retain and tally disagreements. A complete run has 192 retrieval evaluations, 144 primary answer reviews, and 72 secondary answer reviews. Acquisition or answer failures may reduce the relevant denominators.
