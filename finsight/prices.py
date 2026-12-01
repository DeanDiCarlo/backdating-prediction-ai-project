"""Freeze a date-bounded adjusted-open and adjusted-close snapshot."""
from datetime import datetime, timezone

from finsight.corpus import UNIVERSE
from scripts.study.retrieval import hash_file, write_json


def download(path):
    import pandas as pd
    import yfinance as yf

    tickers = [*UNIVERSE, "SPY"]
    params = dict(start="2019-12-01", end="2026-01-01", interval="1d", auto_adjust=False,
                  actions=True, threads=False, progress=False, repair=False, keepna=True)
    if path.exists() or path.with_suffix(".json").exists():
        raise ValueError("Choose a new snapshot path")
    raw = yf.download(tickers, **params)
    frames = []
    coverage = {}
    for ticker in tickers:
        group = raw.xs(ticker, axis=1, level="Ticker").copy() if ticker in raw.columns.get_level_values("Ticker") else pd.DataFrame()
        if group.empty:
            coverage[ticker] = {"status": "missing", "rows": 0}
            continue
        group.index = group.index.strftime("%Y-%m-%d")
        group.index.name = "date"
        group = group.reset_index().rename(columns={"Open": "open", "Close": "close", "Adj Close": "adj_close",
                                                    "Dividends": "dividends", "Stock Splits": "splits"})
        group["ticker"] = ticker
        group["adj_open"] = group["open"] * group["adj_close"] / group["close"]
        usable = group.dropna(subset=["adj_open", "adj_close"])
        coverage[ticker] = {"status": "available" if len(usable) else "missing", "rows": len(usable),
                            "first": usable.date.min() if len(usable) else None,
                            "last": usable.date.max() if len(usable) else None}
        frames.append(group)
    if not all(row["status"] == "available" for row in coverage.values()):
        raise ValueError(f"Price snapshot incomplete: {coverage}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    pd.concat(frames, ignore_index=True).sort_values(["ticker", "date"]).to_csv(temp, index=False, float_format="%.12g")
    temp.replace(path)
    write_json(path.with_suffix(".json"), {"sha256": hash_file(path), "provider": "Yahoo Finance",
               "parameters": params, "version": yf.__version__, "coverage": coverage,
               "retrieved_at": datetime.now(timezone.utc).isoformat()})
