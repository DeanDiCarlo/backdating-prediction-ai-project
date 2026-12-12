"""Walk-forward comparison of feature sets on identical stock-quarter rows."""
import json

from finsight.sp500.features import HORIZONS, QUANT
from finsight.sp500.text import TEXT
from scripts.study.retrieval import hash_file, write_json

FIRST_TEST_YEAR = 2019
SEED = 20261201
BOOTSTRAPS = 5000
MINIMUM_INDUSTRY_ROWS = 200
LEARNERS = ("logistic", "boosted_trees")


def learner(name):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    if name == "logistic":
        return LogisticRegression(C=1.0, max_iter=1000)
    return HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, min_samples_leaf=50,
                                          l2_regularization=1.0, random_state=SEED)


def prepare(frame, columns):
    """Cross-sectional percentile rank within each decision; a missing value becomes the middle rank plus a flag."""
    ranked = frame.groupby("quarter")[columns].rank(pct=True)
    flags = frame[columns].isna().astype(float).add_suffix("_missing")
    flags = flags.loc[:, flags.sum() > 0]
    return ranked.fillna(0.5).join(flags)


def walk_forward(frame, matrix, months, name):
    """Score each test decision with a model fitted only on decisions whose outcome window had already closed."""
    import pandas as pd

    label, exit_day = f"excess_{months}m", f"exit_{months}m"
    scores = pd.Series(float("nan"), index=frame.index)
    for quarter, test in frame[frame.quarter.str[:4].astype(int) >= FIRST_TEST_YEAR].groupby("quarter"):
        train = frame[(frame[exit_day] < test.date.iloc[0]) & frame[label].notna()]
        fitted = learner(name).fit(matrix.loc[train.index], train[label] > 0)
        scores.loc[test.index] = fitted.predict_proba(matrix.loc[test.index])[:, 1]
    return scores


def by_quarter(frame, score, label):
    import pandas as pd
    from scipy.stats import spearmanr

    rows = {}
    for quarter, group in frame.assign(score=score).dropna(subset=["score", label]).groupby("quarter"):
        order = group.sort_values(["score", "ticker"], ascending=[False, True])
        fifth = max(1, len(order) // 5)
        rows[quarter] = {"n": len(order), "ic": spearmanr(order.score, order[label]).statistic,
                         "top": order[label].iloc[:fifth].mean(), "bottom": order[label].iloc[-fifth:].mean(),
                         "hit": (order[label].iloc[:fifth] > 0).mean(), "base": (order[label] > 0).mean()}
    table = pd.DataFrame(rows).T
    table["spread"] = table.top - table.bottom
    return table


def interval(values, rng):
    import numpy as np

    values = np.asarray(values, dtype=float)
    draws = rng.choice(values, (BOOTSTRAPS, len(values))).mean(axis=1)
    return [float(values.mean()), *map(float, np.quantile(draws, [0.025, 0.975]))]


def summarize(table, rng):
    return {"quarters": len(table), "rows": int(table.n.sum()), "rank_ic": interval(table.ic, rng),
            "top_quintile_excess": interval(table.top, rng), "top_minus_bottom": interval(table.spread, rng),
            "top_quintile_hit_rate": float(table.hit.mean()), "base_rate": float(table.base.mean())}


def run(output, panel_path, text_path, llm_path=None, fundamentals_path=None):
    import numpy as np
    import pandas as pd
    from sklearn.metrics import roc_auc_score

    panel = pd.read_csv(panel_path, dtype={"cik": str})
    panel = panel[panel.complete]
    text = pd.read_csv(text_path, dtype={"cik": str, "sic2": str})
    panel = panel.merge(text, on=["quarter", "cik"], how="left")
    sets = {"A_quant": QUANT, "B_quant_text": QUANT + TEXT, "A_industry": QUANT, "B_industry_text": QUANT + TEXT}
    baselines = {"B_quant_text": "A_quant", "B_industry_text": "A_industry"}
    if fundamentals_path:
        from finsight.sp500.fundamentals import FUND
        panel = panel.merge(pd.read_csv(fundamentals_path, dtype={"cik": str})[["quarter", "cik", *FUND]], on=["quarter", "cik"], how="left")
        sets |= {"F_fund": QUANT + FUND, "F_industry_fund": QUANT + FUND, "G_industry_fund_text": QUANT + FUND + TEXT,
                 "H_industry_fund_only": FUND}
        baselines |= {"F_fund": "A_quant", "F_industry_fund": "A_industry", "G_industry_fund_text": "F_industry_fund"}
    llm = []
    if llm_path and llm_path.exists():
        readings = pd.read_csv(llm_path, dtype={"cik": str})
        llm = [c for c in readings.columns if c.startswith("llm_")]
        panel = panel.merge(readings[["quarter", "cik", *llm]], on=["quarter", "cik"], how="left")
        sets |= {"C_industry_llm": QUANT + llm, "D_industry_text_llm": QUANT + TEXT + llm}
        baselines |= {"C_industry_llm": "A_industry", "D_industry_text_llm": "B_industry_text"}
    # Every model is trained and tested on the same rows: those with an eligible annual report (and a reading for C).
    keep = panel.accession.notna() & (panel[llm].notna().any(axis=1) if llm else True)
    frame = panel[keep].reset_index(drop=True)
    groups = pd.get_dummies(frame.sic2, prefix="sic").astype(float)
    groups = groups.loc[:, groups.sum() >= MINIMUM_INDUSTRY_ROWS]  # smaller industries share the reference group
    matrices = {name: prepare(frame, columns).join(groups) if "industry" in name else prepare(frame, columns)
                for name, columns in sets.items()}
    rng = np.random.default_rng(SEED)
    results, scores = {}, frame[["quarter", "date", "ticker", "cik", "accession", *(f"excess_{m}m" for m in HORIZONS)]].copy()
    for months in HORIZONS:
        label = f"excess_{months}m"
        for name in LEARNERS:
            tables = {}
            for model, matrix in matrices.items():
                score = walk_forward(frame, matrix, months, name)
                scores[f"{model}_{name}_{months}m"] = score
                tables[model] = by_quarter(frame, score, label)
                done = score.notna() & frame[label].notna()
                results[f"{months}m/{name}/{model}"] = {
                    **summarize(tables[model], rng), "auc": float(roc_auc_score(frame[label][done] > 0, score[done])),
                    "per_quarter": tables[model][["n", "ic", "top", "spread"]].round(5).T.to_dict()}
            for model, base in baselines.items():
                gain = tables[model] - tables[base]
                results[f"{months}m/{name}/{model}_minus_{base}"] = {
                    "rank_ic": interval(gain.ic, rng), "top_minus_bottom": interval(gain.spread, rng),
                    "top_quintile_excess": interval(gain.top, rng), "quarters_better": int((gain.ic > 0).sum()),
                    "quarters": len(gain)}
        momentum = by_quarter(frame, frame.mom_12_1.where(frame.quarter.str[:4].astype(int) >= FIRST_TEST_YEAR), label)
        results[f"{months}m/rule/momentum_12_1"] = summarize(momentum, rng)
    scores.to_csv(output.with_name(output.stem.replace("results", "scores") + ".csv"), index=False, float_format="%.6g")
    write_json(output, {"panel_sha256": hash_file(panel_path), "text_sha256": hash_file(text_path),
                        "industry_groups": list(groups.columns), "rows_with_quant_features": len(panel), "rows_modeled": len(frame),
                        "first_test_year": FIRST_TEST_YEAR, "seed": SEED, "bootstraps": BOOTSTRAPS,
                        "interval": "mean, then 2.5% and 97.5% quantiles of a bootstrap over test quarters",
                        "feature_sets": sets, "results": results})
