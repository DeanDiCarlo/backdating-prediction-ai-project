"""Quarterly top-fifth portfolios built from saved walk-forward scores, held open to open and compared with SPY."""
from finsight.sp500.features import BENCHMARK
from finsight.sp500.model import BOOTSTRAPS, SEED, interval
from scripts.study.retrieval import hash_file, write_json

RISK_FREE_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3&cosd=2018-12-01&coed=2025-01-31"
COST = 0.001  # one-way, charged on names sold and names bought
HORIZON = 3  # the score horizon that matches the quarterly holding period


def path(opens, close, tickers, start, stop):
    """Daily value of 1 split equally at the `start` open and sold at the `stop` open; a halted stock keeps its last price."""
    import pandas as pd

    entry = opens.iloc[start][tickers]
    held = close.iloc[start:stop][tickers]
    held = pd.concat([held, opens.iloc[[stop]][tickers]]).ffill().fillna(entry) / entry
    return held.mean(axis=1), held.iloc[-1]


def measure(values, quarterly, benchmark, risk_free, rng):
    import numpy as np

    daily = values.pct_change().dropna()
    years = len(daily) / 252
    extra = quarterly - benchmark
    return {"total_return": float(values.iloc[-1] - 1), "annual_return": float(values.iloc[-1] ** (1 / years) - 1),
            "annual_volatility": float(daily.std() * np.sqrt(252)),
            "sharpe": float((daily - risk_free.reindex(daily.index)).mean() / daily.std() * np.sqrt(252)),
            "max_drawdown": float((values / values.cummax() - 1).min()),
            "quarterly_excess_over_spy": interval(extra, rng), "quarters_beating_spy": int((extra > 0).sum())}


def run(output, scores_path, prices_path, risk_free_path):
    import numpy as np
    import pandas as pd

    scores = pd.read_csv(scores_path)
    prices = pd.read_csv(prices_path)
    prices["adj_open"] = prices.open * prices.adj_close / prices.close
    close = prices.pivot(index="date", columns="ticker", values="adj_close")
    opens = prices.pivot(index="date", columns="ticker", values="adj_open")
    days = close.index[close[BENCHMARK].notna()]
    close, opens = close.loc[days], opens.loc[days]
    rate = pd.read_csv(risk_free_path, index_col=0).iloc[:, 0].reindex(days).ffill() / 100 / 252
    models = [c[:-len(f"_{HORIZON}m")] for c in scores.columns if c.endswith(f"_{HORIZON}m") and not c.startswith("excess")]
    tested = scores.dropna(subset=[f"{models[0]}_{HORIZON}m"])
    dates = tested.groupby("quarter").date.first()
    stops = list(dates.iloc[1:]) + [pd.read_csv(scores_path.with_name("panel.csv"), usecols=["quarter", f"exit_{HORIZON}m"])
                                    .groupby("quarter")[f"exit_{HORIZON}m"].first()[dates.index[-1]]]
    names = [BENCHMARK, "equal_weight_all", *models]
    series, quarterly, held, hits, turnover = ({n: [] for n in names} for _ in range(5))
    last = {}
    for (quarter, day), stop in zip(dates.items(), stops):
        group = tested[tested.quarter == quarter]
        start, stop = days.get_loc(day), days.get_loc(stop)
        market = opens[BENCHMARK].iloc[stop] / opens[BENCHMARK].iloc[start]
        picks = {BENCHMARK: [BENCHMARK], "equal_weight_all": list(group.ticker)}
        for model in models:
            order = group.sort_values([f"{model}_{HORIZON}m", "ticker"], ascending=[False, True])
            picks[model] = list(order.ticker.iloc[:max(1, len(order) // 5)])
        for name, tickers in picks.items():
            values, final = path(opens, close, tickers, start, stop)
            series[name].append(values)
            quarterly[name].append(values.iloc[-1] - 1)
            held[name].append(len(tickers))
            hits[name].append(float((final > market).mean()))
            if name in last:
                turnover[name].append(1 - len(set(tickers) & last[name]) / len(tickers))
            last[name] = set(tickers)
    rng = np.random.default_rng(SEED)
    benchmark = np.array(quarterly[BENCHMARK])
    results, curves = {}, {}
    for name in names:
        value, pieces = 1.0, [pd.Series([1.0], index=[days[days.get_loc(dates.iloc[0]) - 1]])]
        for piece in series[name]:
            pieces.append(piece * value)
            value = pieces[-1].iloc[-1]
        curves[name] = pd.concat(pieces)
        curves[name] = curves[name][~curves[name].index.duplicated(keep="last")]
        churn = float(np.mean(turnover[name])) if turnover[name] else 0.0
        results[name] = {**measure(curves[name], np.array(quarterly[name]), benchmark, rate, rng),
                         "average_holdings": float(np.mean(held[name])), "share_of_holdings_beating_spy": float(np.mean(hits[name])),
                         "turnover_per_rebalance": churn,
                         "annual_cost_drag": float(2 * COST * churn * 4) if name not in (BENCHMARK, "equal_weight_all") else 0.0}
        if name != BENCHMARK:
            results[name]["quarterly_excess_over_equal_weight"] = interval(
                np.array(quarterly[name]) - np.array(quarterly["equal_weight_all"]), rng)
    pd.DataFrame(curves).to_csv(output.with_suffix(".csv"), float_format="%.6g")
    write_json(output, {"scores_sha256": hash_file(scores_path), "prices_sha256": hash_file(prices_path),
                        "risk_free": "3-month Treasury bill (FRED DTB3), daily rate = annual / 252",
                        "rule": f"each quarter buy the top fifth by the {HORIZON}-month score at the decision open, equal weight, "
                                "sell at the next decision open; gross of costs",
                        "one_way_cost_for_drag": COST, "quarters": len(dates), "first": dates.iloc[0], "last": stops[-1],
                        "seed": SEED, "bootstraps": BOOTSTRAPS, "results": results})
