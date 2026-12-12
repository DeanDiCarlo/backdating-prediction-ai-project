"""Price features known before each decision open, and forward excess-return labels."""
import json

from src.common.dates import shift_months

SESSIONS = {"mom_1m": 21, "mom_3m": 63, "mom_6m": 126, "mom_12m": 252}
QUANT = ["mom_1m", "mom_3m", "mom_6m", "mom_12m", "mom_12_1", "volatility_60d", "log_dollar_volume_60d", "max_drawdown_252d"]
HORIZONS = (3, 12)
BENCHMARK = "SPY"


def build(output, universe_path, prices_path):
    import numpy as np
    import pandas as pd

    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    prices = pd.read_csv(prices_path)
    prices["adj_open"] = prices.open * prices.adj_close / prices.close
    close = prices.pivot(index="date", columns="ticker", values="adj_close")
    opens = prices.pivot(index="date", columns="ticker", values="adj_open")
    dollars = (prices.close * prices.volume).groupby([prices.date, prices.ticker]).first().unstack()
    days = close.index[close[BENCHMARK].notna()]
    close, opens, dollars = close.loc[days], opens.loc[days], dollars.loc[days]
    daily = close.pct_change(fill_method=None)
    rows = []
    for decision in universe["decisions"]:
        day = decision["cutoff"][:10]
        entry = days.searchsorted(day)  # first session on or after the decision day
        if days[entry] != day:
            raise ValueError(f"Decision {day} is not a price session")
        last = entry - 1  # every feature uses closes strictly before the decision open
        tickers = [m["ticker"] for m in decision["members"]]
        frame = pd.DataFrame({"quarter": decision["quarter"], "date": day, "ticker": tickers,
                              "cik": [m["cik"] for m in decision["members"]]}).set_index("ticker", drop=False)
        now = close.iloc[last].reindex(tickers)
        for name, sessions in SESSIONS.items():
            frame[name] = now / close.iloc[last - sessions].reindex(tickers) - 1
        frame["mom_12_1"] = close.iloc[last - 21].reindex(tickers) / close.iloc[last - 252].reindex(tickers) - 1
        window = daily.iloc[last - 59:last + 1][tickers]
        frame["volatility_60d"] = window.std().where(window.notna().sum() >= 50)
        frame["log_dollar_volume_60d"] = np.log(dollars.iloc[last - 59:last + 1][tickers].median().where(lambda s: s > 0))
        year = close.iloc[last - 251:last + 1][tickers]
        frame["max_drawdown_252d"] = (year / year.cummax() - 1).min()
        for months in HORIZONS:
            target = shift_months(pd.Timestamp(day).date(), months).isoformat()
            at = days.searchsorted(target)
            if at >= len(days):
                frame[f"excess_{months}m"] = np.nan
                continue
            gross = opens.iloc[at] / opens.iloc[entry] - 1
            frame[f"exit_{months}m"] = days[at]
            frame[f"excess_{months}m"] = (gross.reindex(tickers) - gross[BENCHMARK]).to_numpy()
        rows.append(frame)
    panel = pd.concat(rows, ignore_index=True)
    panel["complete"] = panel[QUANT].notna().all(axis=1)
    output.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(output, index=False, float_format="%.8g")
