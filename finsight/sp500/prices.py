"""Freeze a Yahoo daily price snapshot for every resolved member and SPY."""
from datetime import datetime, timezone
import json

from scripts.study.retrieval import hash_file, write_json

START, END = "2014-12-01", "2026-11-28"


def download(path, universe_path, *, batch=40):
    import pandas as pd
    import yfinance as yf

    if path.exists():
        raise ValueError("Choose a new snapshot path")
    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    tickers = sorted({row["ticker"] for d in universe["decisions"] for row in d["members"]} | {"SPY"})
    params = dict(start=START, end=END, interval="1d", auto_adjust=False, actions=False, threads=True,
                  progress=False, repair=False)
    frames, coverage = [], {}
    for at in range(0, len(tickers), batch):
        group = tickers[at:at + batch]
        raw = yf.download(group, group_by="ticker", **params)
        for ticker in group:
            frame = raw[ticker].dropna(subset=["Open", "Close", "Adj Close"]) if ticker in raw.columns.get_level_values(0) else None
            if frame is None or frame.empty:
                coverage[ticker] = {"rows": 0}
                continue
            frame = frame.rename(columns={"Open": "open", "Close": "close", "Adj Close": "adj_close", "Volume": "volume"})
            frame = frame[["open", "close", "adj_close", "volume"]].copy()
            frame.insert(0, "date", frame.index.strftime("%Y-%m-%d"))
            frame.insert(0, "ticker", ticker)
            coverage[ticker] = {"rows": len(frame), "first": frame.date.iloc[0], "last": frame.date.iloc[-1]}
            frames.append(frame)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames, ignore_index=True).to_csv(path, index=False, float_format="%.10g")
    write_json(path.with_suffix(".json"), {"sha256": hash_file(path), "provider": "Yahoo Finance", "parameters": params,
               "version": yf.__version__, "universe_sha256": hash_file(universe_path), "coverage": coverage,
               "missing": sorted(t for t, row in coverage.items() if not row["rows"]),
               "retrieved_at": datetime.now(timezone.utc).isoformat()})


def splits(path, universe_path, *, batch=40):
    """Split dates and ratios, needed to restate reported share counts in the share units of the price snapshot."""
    import pandas as pd
    import yfinance as yf

    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    tickers = sorted({row["ticker"] for d in universe["decisions"] for row in d["members"]})
    rows = []
    for at in range(0, len(tickers), batch):
        group = tickers[at:at + batch]
        raw = yf.download(group, group_by="ticker", start=START, end=END, interval="1d", auto_adjust=False, actions=True,
                          threads=True, progress=False, repair=False)
        for ticker in group:
            if ticker in raw.columns.get_level_values(0):
                found = raw[ticker]["Stock Splits"]
                rows += [(ticker, day.strftime("%Y-%m-%d"), ratio) for day, ratio in found[found > 0].items()]
    pd.DataFrame(rows, columns=["ticker", "date", "ratio"]).to_csv(path, index=False)
