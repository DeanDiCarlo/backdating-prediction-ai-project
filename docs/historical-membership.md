# Historical S&P 500 membership validation

This replication covers quarterly decisions from 2016 through 2024 and excludes the eight pilot issuers by historical ticker or CIK. Membership and identity resolve on the decision date using the licensed export. Each decision screens up to 50 members by median daily dollar volume over the 60 prior XNYS sessions. It uses the frozen momentum and filing weights to select the top quartile, rounding the number of holdings up. Both strategies and SPY use the next session's close. The simulation applies the pilot trading cost and carries a delisting's final proceeds in cash until the next rebalance.

## Authorized inputs

Keep normalized CSVs and detailed run output in local ignored directories. The membership file uses these columns.

```text
security_id,membership_start,membership_end,mapping_start,mapping_end,ticker,cik,source_version
```

Use the stable CRSP security ID for `security_id`. Use ISO dates and inclusive starts and ends, with an empty end for an open interval. Repeat the membership interval for each successive ticker or CIK mapping. Distinct membership intervals and distinct identity mappings for one security must be disjoint. The selected identity is the one in effect at the decision date. Capture the provider release and export version in `source_version`. [WRDS historical constituents](https://wrds-www.wharton.upenn.edu/pages/grid-items/downloading-the-sp-500-constituents/)

Normalize the daily security export with one row per security and trading date.

```text
security_id,date,total_return,dollar_volume,delisted
```

Include returns from December 2014 through the first execution after 2024. Give the SPY daily total-return series the local ID `SPY`. Dollar volume must use information available by the corresponding session close. Use decimal daily total returns with the provider's delisting treatment already included. Mark the terminal observation with `delisted=1`, retain its return, and map provider missing codes to empty cells. Use `0` for other observations. Reapplying the delisting return would double count it. [CRSP CIZ cross-reference guide](https://www.crsp.org/wp-content/uploads/guides/CRSP_Cross_Reference_Guide_1.0_to_2.0.pdf)

## Local run

```sh
python -m finsight historical screen --membership data/raw/wrds-membership.csv --daily data/raw/crsp-daily.csv --output outputs/historical/screen.json
python -m finsight historical acquire --screen outputs/historical/screen.json --output outputs/historical/corpus
python -m finsight historical signal-prepare --screen outputs/historical/screen.json --input outputs/historical/corpus/corpus.json --output outputs/historical/signal-run
python -m finsight portfolio signal-generate --output outputs/historical/signal-run
python -m finsight portfolio signal-publish --input outputs/historical/signal-run --output outputs/historical/signals.json
python -m finsight historical evaluate --screen outputs/historical/screen.json --input outputs/historical/signals.json --daily data/raw/crsp-daily.csv --output outputs/historical/validation
```

The result records dates, source version, membership and filing coverage, missing outcome windows, exclusions and delistings. The detailed frozen file preserves the dated selections and input digests for authorized reproductions. The checked-in fixture verifies a membership addition, removal, ticker change and a held position's delisting. Empirical results require the licensed historical export.
